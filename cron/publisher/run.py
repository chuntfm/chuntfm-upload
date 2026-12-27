"""What all parts of a run share: settings, clock, own records, the upload folder and the Mixcloud client."""

import logging
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from publisher import files, records
from publisher.files import Rejected
from publisher.mixcloud import Mixcloud
from publisher.records import text_of
from publisher.settings import Settings
from publisher.store import Store

log = logging.getLogger("cron")
KEEP_ALERTS = timedelta(days=30)
SHARED = 0o660


class Quiet(Exception):
    """Nothing is sent or placed in the archive at this time of the day."""


class Run:
    def __init__(self, settings: Settings, clock: Callable[[], datetime], pause: Callable[[float], None] = time.sleep):
        self.settings = settings
        self.now = clock
        self.pause = pause  # waits this many seconds
        self.store = Store(settings)
        self.mixcloud = Mixcloud(settings, clock)
        self.folder = settings.upload_dir

    def check_night(self) -> None:
        """Raises Quiet inside QUIET_HOURS. The hours count only while this system manages the archive."""
        if not self.settings.archive_handover or not self.settings.quiet_hours:
            return
        (start, end), now = self.settings.quiet_hours, self.now().astimezone(timezone.utc).time()
        is_inside = start <= now < end if start < end else now >= start or now < end
        if is_inside:
            raise Quiet("night window")

    # Alerts

    def alert(self, key: str, text: str) -> None:
        """Writes one file per problem. key: lower case letters, digits and hyphens."""
        known = self.store.alerts()
        if key in known:
            return
        self.write_alert(key, text)
        oldest = text_of(self.now() - KEEP_ALERTS)
        self.store.save_alerts({**{name: time for name, time in known.items() if time > oldest}, key: text_of(self.now())})

    def write_alert(self, key: str, text: str) -> None:
        """Writes only the file of an alert, also if it was written before. Needs no lock."""
        log.warning("Alert %s: %s", key, text)
        files.write(self.folder / "alerts" / f"{key}.txt", f"{text_of(self.now())}\n{text}\n".encode("utf-8", "replace"), SHARED)

    def solved(self, key: str) -> None:
        """The next problem of this kind gets a new alert."""
        known = self.store.alerts()
        if known.pop(key, None):
            self.store.save_alerts(known)

    def guard(self, key: str, action: Callable, *arguments):
        """An error in one job or request does not stop the others. Returns the result of the action, or None after an error."""
        try:
            result = action(*arguments)
        except Exception as error:
            log.exception("Error in %s", key)
            self.alert(f"error-{key}", f"An error happened with {key}: {type(error).__name__}. It is tried again in the next run. Details are in the log.")
        else:
            self.solved(f"error-{key}")
            return result

    def note_time(self, name: str) -> None:
        """Notes now as last_run or last_check and writes status/cron.json. Both times come from the state folder."""
        times = {**self.store.times(), name: text_of(self.now())}
        self.store.save_times(times)
        if "last_run" in times:
            status = {"last_run": times["last_run"], "last_check": times.get("last_check"), "manages_archive": self.settings.archive_handover}
            files.write_json(self.folder / "status" / "cron.json", status, SHARED)

    # Status files

    def read_status(self, upload: str) -> dict | None:
        """The status file of the web host. It is not trusted."""
        try:
            record = records.read_record(files.read_json(self.folder / "status" / f"{upload}.json"))
        except (FileNotFoundError, Rejected):
            return None
        return record if record["id"] == upload else None

    def write_status(self, record: dict) -> None:
        """Writes the status file from the own record, if it differs."""
        record = records.read_record(record)
        path = self.folder / "status" / f"{record['id']}.json"
        try:
            if files.read_json(path) == record:
                return
        except (FileNotFoundError, Rejected):
            pass
        files.write_json(path, record, SHARED)

    def change(self, record: dict, state: str, **changes) -> None:
        """Sets a state in a record. A final state clears the notes of earlier ones."""
        if record["state"] != state or state in ("published", "failed", "deleted", "withdrawn"):
            record["since"] = text_of(self.now())
        if state in ("published", "failed", "deleted", "withdrawn"):
            record.update(notice=None, reason=None, attention=None, rate_limited=False)
        record.update(state=state, **changes)

    # Requests

    def numbers(self, folder: str) -> list[int]:
        """The numbers of the files in requests/ or decisions/."""
        found = [name.removesuffix(".json") for name in files.names(self.folder / folder) if name.endswith(".json")]
        return sorted(int(name) for name in found if records.NUMBER.fullmatch(name))

    def request(self, number: int) -> dict | None:
        """Returns None if there is no such request or if it is not valid."""
        try:
            request = records.read_request(files.read_json(self.folder / "requests" / f"{number}.json"))
        except (FileNotFoundError, Rejected):
            return None
        return request if request["number"] == number else None

    def requests(self) -> list[dict]:
        return [request for number in self.numbers("requests") if (request := self.request(number))]

    def finish_request(self, number: int) -> None:
        """After the status was written: first the request, then the decision, then the own note."""
        files.remove(self.folder / "requests" / f"{number}.json")
        files.remove(self.folder / "decisions" / f"{number}.json")
        self.store.forget(number)

    def is_withdrawn(self, upload: str) -> bool:
        return any(request["upload"] == upload and request["kind"] == "withdrawal" for request in self.requests())

    def is_revoked(self, key_id: str) -> bool:
        return key_id in files.names(self.folder / "revoked")
