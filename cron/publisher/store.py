"""The cron job's own records. All of them are outside the upload folder, and decisions are made by them only."""

from datetime import datetime, timedelta
from pathlib import Path

from publisher import files
from publisher.records import ID, NUMBER, text_of, time_of
from publisher.settings import Settings

KEEP_SIGNATURES = timedelta(days=3)
KEEP_COUNTS = timedelta(days=30)


class Store:
    """A job is a dictionary with the ID, the step and the record of the show. It is in work/, failed/ or done/ as <id>.json."""

    def __init__(self, settings: Settings):
        self.work, self.failed, self.done = settings.work_dir, settings.failed_dir, settings.done_dir
        self.originals = settings.keep_originals_dir  # None: originals are not kept
        self.state = settings.state_dir

    # Jobs

    @staticmethod
    def path(folder: Path, upload: str) -> Path:
        if not ID.fullmatch(upload):
            raise ValueError("not an upload ID")
        return folder / f"{upload}.json"

    def load(self, folder: Path, upload: str) -> dict | None:
        return self._read(self.path(folder, upload))

    def save(self, folder: Path, job: dict) -> None:
        files.write_json(self.path(folder, job["id"]), job)

    def remove(self, folder: Path, upload: str) -> None:
        files.remove(self.path(folder, upload))

    def uploads(self, folder: Path) -> list[str]:
        """The IDs of all jobs in a folder, also of those that have no file yet."""
        found = {name.removesuffix(".json") for name in files.names(folder)}
        return sorted(name for name in found if ID.fullmatch(name))

    def published(self) -> list[dict]:
        return [job for upload in self.uploads(self.done) if (job := self.load(self.done, upload))]

    def has_successor(self, job: dict) -> bool:
        """Whether a later show got the same address. Then this one was removed by hand."""
        return any(
            other["record"]["mixcloud_key"] == job["record"]["mixcloud_key"] and "mixcloud" in other["record"]["places"]
            and other["published"] >= job["published"] for other in self.published() if other["id"] != job["id"]
        )

    def knows(self, upload: str) -> bool:
        return any(self.path(folder, upload).exists() for folder in (self.work, self.failed, self.done))

    # State files. A damaged file is an error, since a limit could be lost otherwise.

    @staticmethod
    def _read(path: Path):
        try:
            return files.read_json(path)
        except FileNotFoundError:
            return None

    def _load_state(self, name: str, empty):
        found = self._read(self.state / name)
        return empty if found is None else found

    def _save_state(self, name: str, content) -> None:
        files.write_json(self.state / name, content)

    def count_upload(self, upload: str, created: str, now: datetime, most: int, is_repeated: bool) -> bool:
        """Counts a show by the day of its arrival and by the day it was started. Returns False if a limit is reached."""
        today, started = text_of(now)[:10], created[:10]
        entries = self._load_state("uploads.json", [])
        others = [entry for entry in entries if entry["id"] != upload]
        arrived = {entry["id"] for entry in others if entry["arrived"] == today}
        same_start = {entry["id"] for entry in others if entry["created"] == started}
        if len(arrived) >= most or (not is_repeated and len(same_start) >= most):
            return False
        entry = {"id": upload, "created": started, "arrived": today}
        if entry not in entries:
            oldest = text_of(now - KEEP_COUNTS)[:10]
            self._save_state("uploads.json", [*(entry for entry in entries if entry["arrived"] >= oldest), entry])
        return True

    def count_edit(self, upload: str, now: datetime, most: int) -> bool:
        """Counts a correction once, by the day of its arrival. Returns False if the limit of the day is reached."""
        today, entries = text_of(now)[:10], self._load_state("edits.json", [])
        if all(entry["id"] != upload for entry in entries):
            if sum(entry["arrived"] == today for entry in entries) >= most:
                return False
            oldest = text_of(now - KEEP_COUNTS)[:10]
            kept = [entry for entry in entries if entry["arrived"] >= oldest]
            self._save_state("edits.json", [*kept, {"id": upload, "arrived": today}])
        return True

    def was_edit(self, upload: str) -> bool:
        """Whether a correction with this ID was counted before."""
        return any(entry["id"] == upload for entry in self._load_state("edits.json", []))

    def count_deletion(self, number: int, now: datetime, most: int) -> bool:
        """Counts a delete request before it is sent. Returns False if the limit of the day is reached."""
        today = text_of(now)[:10]
        count = self._load_state("deletions.json", {"day": today, "requests": []})
        requests = count["requests"] if count["day"] == today else []
        if number not in requests:
            if len(requests) >= most:
                return False
            self._save_state("deletions.json", {"day": today, "requests": [*requests, number]})
        return True

    def limited_until(self) -> datetime | None:
        until = self._load_state("rate-limit.json", None)
        return until and time_of(until)

    def limit(self, until: datetime) -> None:
        self._save_state("rate-limit.json", text_of(until + timedelta(seconds=1)))

    def times(self) -> dict[str, str]:
        """When the last run and the last complete daily check ended."""
        return self._load_state("times.json", {})

    def save_times(self, times: dict[str, str]) -> None:
        self._save_state("times.json", times)

    def listed(self) -> dict[str, str] | None:
        """Key and name of all shows of the account at the last complete daily check."""
        return self._load_state("shows.json", None)

    def save_listed(self, shows: dict[str, str]) -> None:
        self._save_state("shows.json", shows)

    # Decisions

    def was_used(self, signature: str, number: int) -> bool:
        """Whether this signature or another one for the same request was accepted before."""
        used = self._load_state("signatures.json", {})
        return signature in used or number in (entry["number"] for entry in used.values())

    def remember_signature(self, signature: str, number: int, now: datetime) -> None:
        used = {
            text: entry for text, entry in self._load_state("signatures.json", {}).items() if time_of(entry["time"]) + KEEP_SIGNATURES > now
        }
        self._save_state("signatures.json", {**used, signature: {"number": number, "time": text_of(now)}})

    def _approval(self, number: int) -> Path:
        return self.state / "approvals" / f"{number}.json"

    def note(self, noted: dict) -> None:
        """Keeps a decision with a valid signature until it is carried out."""
        self._approval(noted["number"]).parent.mkdir(mode=0o700, exist_ok=True)
        files.write_json(self._approval(noted["number"]), noted)

    def noted(self, number: int) -> dict | None:
        return self._read(self._approval(number))

    def all_noted(self) -> list[dict]:
        folder = self.state / "approvals"
        numbers = [name.removesuffix(".json") for name in files.names(folder)] if folder.exists() else []
        return [noted for number in sorted(int(name) for name in numbers if NUMBER.fullmatch(name)) if (noted := self.noted(number))]

    def forget(self, number: int) -> None:
        files.remove(self._approval(number))

    # Alerts that were written

    def alerts(self) -> dict[str, str]:
        return self._load_state("alerts.json", {})

    def save_alerts(self, alerts: dict[str, str]) -> None:
        self._save_state("alerts.json", alerts)
