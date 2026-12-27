"""What the files in the upload folder mean: shows, corrections, open requests and decisions."""

import asyncio
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic import ValidationError

from station.errors import ApiError, unavailable
from station.hosts import CONTROL
from station.records import ID, CronStatus, Decision, Record, Request, Stored
from station.remote import Entry, Missing, Refused, Remote
from station.state import State
from station.times import text_of, time_of

log = logging.getLogger("station")
AUDIO_TYPES = {
    "mp3": "audio/mpeg", "wav": "audio/wav", "aiff": "audio/aiff", "aif": "audio/aiff",
    "flac": "audio/flac", "m4a": "audio/mp4", "ogg": "audio/ogg",
}
MAX_JINGLE = 20_000_000
NUMBER = r"[1-9][0-9]{0,14}"
ALERT = r"[a-z0-9][a-z0-9-]{0,199}\.txt"
MAX_MESSAGES = 100
MAX_MESSAGE = 4_000
UNREADABLE = "This message cannot be read. Its file is in the folder alerts on the second server."
NOT_PUBLISHED = ("approval", "waiting", "processing", "failed")  # an empty delete request withdraws these


def hide_ids(text: str) -> str:
    return re.sub(r"[0-9a-f]{32,}", "(ID hidden)", text, flags=re.IGNORECASE)


@dataclass(frozen=True)
class Message:
    """A file in alerts/. The text holds no upload IDs, the name can."""

    name: str
    time: str
    text: str


@dataclass
class Snapshot:
    """The upload folder as it was when it was read."""

    unfinished: set[str]  # uploads whose folder is still in incoming/
    requests: list[Request]
    decisions: dict[int, Decision]
    records: dict[str, Record] = field(default_factory=dict)

    def request(self, record: Record, kind: str) -> Request | None:
        found = [request for request in self.requests if request.upload == record.id and request.kind == kind]
        return max(found, key=lambda request: request.number, default=None)

    def is_approved(self, request: Request) -> bool:
        decision = self.decisions.get(request.number)
        return decision is not None and decision.decision == "approve"

    def state(self, record: Record) -> str:
        """The state for host and station. Requests and decisions that the cron job has not handled yet count."""
        if record.id in self.unfinished:
            return "uploading"
        if record.state in NOT_PUBLISHED and self.request(record, "withdrawal"):
            return "deleting"
        if record.state == "published" and (request := self.request(record, "deletion")):
            return "deleting" if self.is_approved(request) else "requested"
        if record.state == "approval" and (request := self.request(record, "show")) and self.is_approved(request):
            return "waiting"
        return record.state

    def open_requests(self) -> list[tuple[Request, Record]]:
        """Requests that wait for the station. A show is listed once the cron job has measured its length."""
        found = []
        for request in sorted(self.requests, key=lambda request: request.number):
            record = self.records.get(request.upload)
            if record is None or request.number in self.decisions:
                continue
            state = self.state(record)
            is_open = state == "requested" if request.kind == "deletion" else state == "approval" and record.length is not None
            if is_open and self.request(record, request.kind) is request and request.kind != "withdrawal":
                found.append((request, record))
        return found


class Folder:
    def __init__(self, remote: Remote, state: State):
        self.remote = remote
        self.state = state
        self.slots = asyncio.Semaphore(32)  # files that are read at the same time
        self.parents: dict[str, str | None] = {}  # id: the show that a correction belongs to. This never changes.

    async def _load[Model: Stored](self, path: str, model: type[Model]) -> Model | None:
        """Returns None if there is no such file. Raises Refused if it is not as expected."""
        async with self.slots:
            try:
                return model.model_validate_json(await self.remote.read(path))
            except Missing:
                return None
            except (Refused, ValidationError):
                log.warning("A file in the upload folder was rejected: %s", model.__name__)
                raise Refused from None

    async def _load_all[Model: Stored](self, folder: str, names: list[str], model: type[Model]) -> dict[str, Model]:
        """Reads files with the given names, without the ending. Files that are not as expected are left out."""
        async def load(name: str) -> tuple[str, Model | None]:
            try:
                return name, await self._load(f"{folder}/{name}.json", model)
            except Refused:
                return name, None

        return {name: found for name, found in await asyncio.gather(*map(load, names)) if found}

    async def _names(self, folder: str, pattern: str) -> list[str]:
        """The names of the JSON files in a folder, without the ending."""
        entries = await self.remote.listing(folder)
        return [entry.name.removesuffix(".json") for entry in entries if re.fullmatch(rf"{pattern}\.json", entry.name)]

    async def ids(self) -> list[str]:
        """The IDs of all shows and corrections."""
        return await self._names("/status", ID)

    async def _records(self, names: list[str]) -> list[Record]:
        return [record for name, record in (await self._load_all("/status", names, Record)).items() if record.id == name]

    async def record(self, upload: str) -> Record | None:
        try:
            record = await self._load(f"/status/{upload}.json", Record)
        except Refused:
            raise unavailable() from None
        return record if record and record.id == upload else None

    async def snapshot(self, upload: str | None = None) -> Snapshot:
        """Reads all shows and corrections, or only one of them."""
        async def records() -> list[Record]:
            if upload is None:
                return await self._records(await self.ids())
            return [record] if (record := await self.record(upload)) else []

        async def numbered(folder: str, model: type[Stored]) -> dict[int, Stored]:
            found = await self._load_all(folder, await self._names(folder, NUMBER), model)
            return {item.number: item for name, item in found.items() if str(item.number) == name}

        incoming, requests, decisions, found = await asyncio.gather(
            self.remote.listing("/incoming"), numbered("/requests", Request), numbered("/decisions", Decision), records(),
        )
        return Snapshot(
            unfinished={entry.name for entry in incoming if entry.kind == "folder"},
            requests=list(requests.values()), decisions=decisions, records={record.id: record for record in found},
        )

    async def corrections(self, upload: str) -> list[Record]:
        """All corrections of a show, also unfinished ones."""
        names = await self.ids()
        for record in await self._records([name for name in names if name not in self.parents]):
            self.parents[record.id] = record.upload
        return await self._records([name for name in names if self.parents.get(name) == upload])

    async def cron_status(self) -> CronStatus:
        try:
            return await self._load("/status/cron.json", CronStatus) or CronStatus()
        except Refused:
            return CronStatus()

    # Messages of the cron job

    async def _alerts(self) -> list[Entry]:
        return [entry for entry in await self.remote.listing("/alerts") if entry.kind == "file" and re.fullmatch(ALERT, entry.name)]

    async def alert_names(self) -> list[str]:
        return [entry.name for entry in await self._alerts()]

    async def messages(self) -> list[Message]:
        """The latest messages, newest first."""
        latest = sorted(await self._alerts(), key=lambda entry: entry.changed, reverse=True)[:MAX_MESSAGES]
        found = await asyncio.gather(*map(self._message, latest))
        return sorted(filter(None, found), key=lambda message: message.time, reverse=True)

    async def _message(self, entry: Entry) -> Message | None:
        """The first line of the file is the time. Returns None if the file is gone."""
        try:
            async with self.slots:
                content = await self.remote.read(f"/alerts/{entry.name}", MAX_MESSAGE)
            first, *rest = content.decode().splitlines()
            time = text_of(time_of(first))
        except Missing:
            return None
        except (Refused, ApiError, ValueError):
            return Message(entry.name, text_of(datetime.fromtimestamp(entry.changed, UTC)), UNREADABLE)
        lines = [CONTROL.sub("", line) for line in rest]
        text = "\n".join(line for line in lines if not line.strip().startswith("ID:")).strip()
        return Message(entry.name, time, hide_ids(text) or UNREADABLE)

    # Jingles

    async def jingles(self) -> dict[str, str]:
        """The label of each jingle and its file name."""
        found = {}
        for entry in await self.remote.listing("/jingles"):
            label, _, ending = entry.name.rpartition(".")
            if label and entry.kind == "file" and ending.lower() in AUDIO_TYPES and not CONTROL.search(label):
                found[label] = entry.name
        return dict(sorted(found.items()))

    async def jingle(self, label: str) -> tuple[bytes, str] | None:
        name = (await self.jingles()).get(label)
        if name is None:
            return None
        try:
            return await self.remote.read(f"/jingles/{name}", MAX_JINGLE), AUDIO_TYPES[name.rpartition(".")[2].lower()]
        except (Missing, Refused):
            return None

    # Changes

    async def save(self, record: Record) -> None:
        await self.remote.write_json(f"/status/{record.id}.json", record.model_dump())

    async def add_request(self, build: Callable[[int], Request]) -> None:
        numbers = [int(name) for folder in ("/requests", "/decisions") for name in await self._names(folder, NUMBER)]
        number = self.state.next_request_number(max(numbers, default=0))
        await self.remote.write_json(f"/requests/{number}.json", build(number).model_dump())

    async def discard(self, upload: str) -> None:
        """Removes an unfinished upload with everything that was sent."""
        await self.remote.remove_folder(f"/incoming/{upload}")
        await self.remote.remove(f"/status/{upload}.json")

    async def stop_uploads(self, key_ids: tuple[str, ...]) -> None:
        """After a link was revoked: waiting uploads are marked for the cron job, unfinished ones are discarded."""
        for key_id in key_ids:
            await self.remote.create(f"/revoked/{key_id}")
        snapshot = await self.snapshot()
        for record in snapshot.records.values():
            if record.key_id in key_ids and snapshot.state(record) == "uploading":
                await self.discard(record.id)
