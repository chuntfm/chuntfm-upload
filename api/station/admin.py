"""Everything the station can do on the admin page. No answer contains an upload ID or an edit link."""

import re
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Annotated

from pydantic import Field

from station import mail
from station.errors import ApiError, invalid, not_found
from station.folder import Folder, Message, Snapshot, hide_ids
from station.forms import Form
from station.hosts import CONTROL, Host, Hosts, NameTaken, UnknownHost, clean_name, is_mail
from station.records import TARGETS, CronStatus, Decision, Record
from station.settings import GB, Settings
from station.state import State
from station.times import text_of, time_of
from station.uploads import Uploads, free_after, handle_of

STUCK = timedelta(hours=3)
LATE = timedelta(hours=1)  # the cron job runs every 20 minutes
LATE_CHECK = timedelta(hours=36)  # the daily check
MAX_PUBLISHED = 50
SHOWN = timedelta(days=14)  # how long a finished problem stays in the list. Failed shows are kept as long.


class LoginForm(Form):
    proof: Annotated[str, Field(max_length=200)]


class NameForm(Form):
    name: Annotated[str, Field(max_length=1000)]


class HostForm(NameForm):
    mail: Annotated[str, Field(max_length=1000)] | None
    needs_approval: bool


class SendForm(NameForm):
    mail: Annotated[str, Field(max_length=1000)]


class MessageForm(Form):
    handle: Annotated[str, Field(max_length=200)]


def no_host() -> ApiError:
    return not_found("There is no host with this name.")


def checked_mail(text: str | None) -> str | None:
    if text is not None and not is_mail(text):
        raise invalid({"mail": "Enter a complete mail address, or leave the field empty."})
    return text


async def revoke(hosts: Hosts, folder: Folder, name: str) -> bool:
    """Ends a link. Returns False if the second server could not be told, then it has to be repeated."""
    host = hosts.disable(name)
    try:
        await folder.stop_uploads(host.key_ids)
    except ApiError:
        return False
    hosts.remove(name)
    return True


def state_of(record: Record, snapshot: Snapshot, now: datetime) -> str | None:
    """The state in the list of the station, or None if the show is not listed."""
    state = snapshot.state(record)
    if state in ("waiting", "processing"):
        queued = record.queued or record.finished
        is_stuck = queued is not None and time_of(queued) + STUCK < now and not record.rate_limited
        return "stuck" if is_stuck else state
    if record.type != "upload" or state not in ("published", "failed"):
        return None
    if record.attention == "archive_failed":
        return "keep_out_failed" if record.targets == ["mixcloud"] else "archive_failed"
    if record.since is None or time_of(record.since) + SHOWN < now:
        return None
    if state == "failed":
        return None if record.notice == "approval_refused" else "check" if record.attention == "check" else "failed"
    return {"mixcloud_refused": "refused", "deletion_failed": "deletion_failed"}.get(record.notice)


def uploaded(record: Record) -> str:
    return record.finished or record.created


def published(snapshot: Snapshot) -> list[dict]:
    """The latest shows that are in at least one place, also while a deletion is requested or running. Newest upload first."""
    there = [record for record in snapshot.records.values() if record.type == "upload" and record.state == "published" and record.places]
    return [{
        "name": record.name, "host": record.host, "uploaded": uploaded(record), "places": record.places,
        "url": record.url if "mixcloud" in record.places else None, "length": record.length,
    } for record in sorted(there, key=uploaded, reverse=True)[:MAX_PUBLISHED]]


class Admin:
    def __init__(self, settings: Settings, state: State, hosts: Hosts, folder: Folder, uploads: Uploads, clock: Callable[[], datetime]):
        self.settings = settings
        self.state = state
        self.hosts = hosts
        self.folder = folder
        self.uploads = uploads
        self.clock = clock
        # What was read last, for the time when the second server is not reachable
        self.last = Snapshot(set(), [], {})
        self.messages: list[Message] = []

    def _log(self, action: str) -> None:
        self.state.log(self.clock(), action)

    async def overview(self) -> dict:
        now = self.clock()
        free, cron, problems = None, CronStatus(), []
        try:
            snapshot, messages = await self.folder.snapshot(), await self.folder.messages()
            free, cron = await self.folder.remote.free_bytes(), await self.folder.cron_status()
            self.last, self.messages = snapshot, messages
            if free_after(snapshot, free, self.settings) < self.settings.min_free_gb * GB:
                problems.append("low_space")
            if cron.last_run is None or time_of(cron.last_run) + LATE < now:
                problems.append("late_run")
            if cron.last_check is not None and time_of(cron.last_check) + LATE_CHECK < now:
                problems.append("late_check")
        except ApiError:
            free, problems = None, ["unreachable"]
        snapshot = self.last
        requests = [{
            "number": request.number, "kind": request.kind, "name": record.name, "host": record.host,
            "mixcloud_key": record.mixcloud_key if request.kind == "deletion" else None,
            "places": request.places, "length": record.length if request.kind == "show" else None, "asked": request.asked,
            **({"targets": record.targets or TARGETS[0]} if request.kind == "show" else {}),
        } for request, record in snapshot.open_requests()]
        listed = [(record, state) for record in snapshot.records.values() if (state := state_of(record, snapshot, now))]
        shows = [{
            "name": record.name, "host": record.host, "state": state, "since": record.since or record.created,
            "reason": None if state in ("waiting", "processing", "stuck") else record.reason,
        } for record, state in sorted(listed, key=lambda entry: entry[0].since or "")]
        broken = sum(show["state"] not in ("waiting", "processing") for show in shows)
        return {
            "requests": requests, "shows": shows, "published": published(snapshot),
            "messages": [{"handle": handle_of(message.name), "time": message.time, "text": message.text} for message in self.messages],
            "system": {"free_bytes": free, "last_run": cron.last_run, "problems": problems},
            "counts": {"requests": len(requests), "attention": broken + len(problems) + len(self.messages)},
        }

    async def decide(self, form: Decision) -> dict:
        """Passes a decision on as it was sent. The signature is checked on the second server."""
        if form.reason is not None:
            if form.decision == "approve":
                raise invalid({"reason": "An approval has no reason."})
            if not form.reason.strip() or CONTROL.search(re.sub(r"[\n\r\t]", " ", form.reason)):
                raise invalid({"reason": "The reason contains characters that cannot be used."})
        async with self.uploads.lock:
            snapshot = await self.folder.snapshot()
            if form.number not in [request.number for request, _ in snapshot.open_requests()]:
                raise ApiError(410, "gone", "This request was already decided or withdrawn.")
            await self.folder.remote.write_json(f"/decisions/{form.number}.json", form.model_dump())
        self._log(f"{form.decision} request {form.number}")
        return {}

    async def dismiss(self, form: MessageForm) -> dict:
        """Removes the file of a message. Its name comes from the folder, never from the request."""
        async with self.uploads.lock:
            name = next((name for name in await self.folder.alert_names() if handle_of(name) == form.handle), None)
            if name is None:
                raise not_found("This message does not exist any more.")
            await self.folder.remote.remove(f"/alerts/{name}")
        self.messages = [message for message in self.messages if message.name != name]
        self._log(f"dismiss message {hide_ids(name.removesuffix('.txt'))}")
        return {}

    # Hosts

    def _view(self, host: Host) -> dict:
        shows = [
            record for record in self.last.records.values()
            if record.type == "upload" and record.key_id in host.key_ids and self.last.state(record) != "uploading"
        ]
        return {
            "name": host.name, "mail": host.mail, "link_date": host.link_date,
            "last_upload": max(map(uploaded, shows), default=None), "uploads": len(shows),
            "needs_approval": host.needs_approval, "revoked": host.revoked,
        }

    def _mails_left(self) -> int:
        return max(0, self.settings.max_link_mails_per_day - self.state.mails_sent(self.clock()))

    async def list_hosts(self) -> dict:
        try:
            self.last = await self.folder.snapshot()
        except ApiError:
            pass  # the numbers that were read last. The overview says that the second server is not reachable.
        return {
            "hosts": [self._view(host) for host in self.hosts.all()],
            "mails_left": self._mails_left(), "mails_per_day": self.settings.max_link_mails_per_day,
        }

    def add(self, form: HostForm) -> dict:
        name = clean_name(form.name)
        if name is None:
            raise invalid({"name": "Enter a name with at most 100 characters."})
        try:
            host = self.hosts.add(name, checked_mail(form.mail), form.needs_approval, self._today())
        except NameTaken:
            raise ApiError(409, "name_taken", "There is already a host with this name.") from None
        self._log(f"add host {name}")
        return self._view(host)

    def change(self, form: HostForm) -> dict:
        address = checked_mail(form.mail)
        host = self.hosts.update(form.name, address, form.needs_approval)
        self._log(f"change host {host.name}, needs approval: {'yes' if host.needs_approval else 'no'}")
        return self._view(host)

    def link(self, form: NameForm) -> dict:
        host = self._active(form.name)
        self._log(f"show link of {host.name}")
        return {"link": self.settings.host_link(host.key)}

    def renew(self, form: NameForm) -> dict:
        host = self.hosts.renew(form.name, self._today())
        self._log(f"renew link of {host.name}")
        return self._view(host)

    async def revoke(self, form: NameForm) -> dict:
        self.hosts.disable(form.name)  # at once, before waiting for other requests
        async with self.uploads.lock:
            stopped = await revoke(self.hosts, self.folder, form.name)
        self._log(f"revoke link of {form.name}, waiting uploads stopped: {'yes' if stopped else 'no'}")
        return {"stopped": stopped}

    async def send(self, form: SendForm) -> dict:
        host = self._active(form.name)
        if host.mail is None or form.mail != host.mail:
            raise invalid({"mail": "This is not the stored mail address of this host."})
        if not self.state.count_mail(self.clock(), self.settings.max_link_mails_per_day):
            raise ApiError(429, "mail_limit", "No more mails can be sent today.")
        self._log(f"send link to {host.name}")
        await mail.send(self.settings, host.mail, self.settings.host_link(host.key), len(host.key_ids) > 1)
        return {"mails_left": self._mails_left()}

    def _active(self, name: str) -> Host:
        host = self.hosts.by_name(name)
        if host.revoked:
            raise UnknownHost
        return host

    def _today(self) -> str:
        return text_of(self.clock())[:10]
