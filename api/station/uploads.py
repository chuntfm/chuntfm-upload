"""Everything a host can do: upload, look up the status, correct, delete and withdraw."""

import asyncio
import hashlib
import re
import secrets
from collections.abc import AsyncIterable, Callable
from datetime import datetime

from station.errors import ApiError, invalid, invalid_key, limit_reached, not_found, too_large, wrong_offset
from station.folder import NOT_PUBLISHED, Folder, Snapshot
from station.forms import CorrectionForm, DeleteForm, StartForm, looks_like_audio, read_audio, read_details, read_targets
from station.hosts import Host, Hosts
from station.records import FORMATS, ID, Record, Request
from station.remote import Missing, Refused
from station.settings import GB, Settings
from station.times import text_of

BLOCK = 128 * 1024  # smaller than the largest write request of OpenSSH
MAX_COVER = 10_000_000
COVERS = {"image/jpeg": ("cover.jpg", b"\xff\xd8\xff"), "image/png": ("cover.png", b"\x89PNG\r\n\x1a\n")}
RENDERED_BYTES_PER_HOUR = 2 * 144_000_000  # both versions of a show
UNFINISHED_FILES = {"cover.part", "meta.json", "meta.json.tmp"}
BUSY = ("approval", "waiting", "processing")
MAX_LISTED = 200
HANDLE = r"[0-9a-f]{64}"


async def blocks(stream: AsyncIterable[bytes]) -> AsyncIterable[bytes]:
    """Cuts the body of a request into blocks of one size."""
    buffer = bytearray()
    async for chunk in stream:
        buffer += chunk
        while len(buffer) >= BLOCK:
            yield bytes(buffer[:BLOCK])
            del buffer[:BLOCK]
    if buffer:
        yield bytes(buffer)


def reserved(record: Record, settings: Settings) -> float:
    return record.size + RENDERED_BYTES_PER_HOUR * settings.max_hours


def free_after(snapshot: Snapshot, free: int, settings: Settings) -> float:
    """Free space when all uploads that are not done yet have taken what is reserved for them."""
    return free - sum(
        reserved(record, settings) for record in snapshot.records.values()
        if record.type == "upload" and snapshot.state(record) in ("uploading", *BUSY)
    )


def handle_of(name: str) -> str:
    """Names a show in the list, or a message by its file name. The ID, which a deletion needs, cannot be worked out from it."""
    return hashlib.sha256(name.encode()).hexdigest()


def without_ids(answer: dict) -> dict:
    """The answer for somebody who does not know the ID of the show."""
    correction = answer["correction"]
    return {
        "handle": handle_of(answer["id"]), **{name: value for name, value in answer.items() if name != "id"},
        "correction": correction and {name: value for name, value in correction.items() if name != "id"},
    }


def may_reach(host: Host, record: Record, snapshot: Snapshot) -> bool:
    """True if the upload was made with a link of this person and has not expired."""
    return record.key_id in host.key_ids and (record.id in snapshot.unfinished or snapshot.state(record) != "uploading")


class Uploads:
    def __init__(self, settings: Settings, hosts: Hosts, folder: Folder, clock: Callable[[], datetime]):
        self.settings = settings
        self.hosts = hosts
        self.folder = folder
        self.remote = folder.remote
        self.clock = clock
        self.lock = asyncio.Lock()  # one change of the upload folder at a time, except for the transfers
        self.transfers: dict[str, object] = {}  # the running transfer of an upload. A newer one replaces it.

    # Reading

    async def config(self, host: Host) -> dict:
        settings = self.settings
        jingles, cron = await asyncio.gather(self.folder.jingles(), self.folder.cron_status())
        return {
            "station": settings.station_name, "host": host.name, "max_file_bytes": settings.max_file_bytes,
            "max_hours": settings.max_hours, "min_seconds": settings.min_seconds, "max_name_chars": settings.max_name_chars,
            "part_bytes": settings.part_bytes, "formats": FORMATS, "jingles": list(jingles),
            "allow_edits": self._may_edit(host), "manages_archive": cron.manages_archive,
        }

    async def _own(self, host: Host, upload: str) -> tuple[Record, Snapshot, str]:
        """Returns an upload with its state, if it was made with a link of this person."""
        if not re.fullmatch(ID, upload):
            raise not_found()
        snapshot = await self.folder.snapshot(upload)
        record = snapshot.records.get(upload)
        if record is None or not may_reach(host, record, snapshot):
            raise not_found()
        return record, snapshot, snapshot.state(record)

    async def _id_of(self, name: str) -> str:
        """Finds the ID that belongs to a handle. Everything else stays as it is."""
        if not re.fullmatch(HANDLE, name):
            return name
        for upload in await self.folder.ids():
            if handle_of(upload) == name:
                return upload
        raise not_found()

    async def status(self, host: Host, name: str) -> dict:
        """Looks up an upload by its ID or its handle."""
        upload = await self._id_of(name)
        record, snapshot, _ = await self._own(host, upload)
        answer = await self._view(record, snapshot, await self.folder.corrections(upload) if record.type == "upload" else [])
        return answer if name == upload else without_ids(answer)

    async def shows(self, host: Host) -> dict:
        """The latest shows of this person, newest first and without IDs. Shows that cannot be read are left out."""
        snapshot = await self.folder.snapshot()
        records = snapshot.records.values()
        own = [record for record in records if record.type == "upload" and may_reach(host, record, snapshot)]
        latest = sorted(own, key=lambda record: record.created, reverse=True)[:MAX_LISTED]

        async def view(record: Record) -> dict | None:
            try:
                return without_ids(await self._view(record, snapshot, [item for item in records if item.upload == record.id]))
            except ApiError:
                return None

        return {"uploads": [found for found in await asyncio.gather(*map(view, latest)) if found]}

    async def _view(self, record: Record, snapshot: Snapshot, corrections: list[Record]) -> dict:
        """What the host sees of an upload."""
        state = snapshot.state(record)
        size = await self._received(record) if state == "uploading" and record.type == "upload" else record.size
        sent = [item for item in corrections if snapshot.state(item) != "uploading"]
        latest = max(sent, key=lambda item: (item.finished or "", item.created), default=None)
        is_leaving = state in ("requested", "deleting")
        return {
            "id": record.id, "state": state, "size": size, "name": record.name,
            "url": record.url if "mixcloud" in record.places else None, "places": record.places, "targets": record.targets,
            "notice": None if is_leaving else record.notice, "reason": None if is_leaving else record.reason,
            "correction": latest and {
                "id": latest.id, "state": snapshot.state(latest), "reason": latest.reason, "notice": latest.notice,
            },
            "details": record.details.model_dump(), "hosts_tagged": record.hosts_tagged,
            "uploaded": record.finished or record.created, "length": record.length,
        }

    async def _received(self, record: Record) -> int:
        """The number of bytes of the audio file that have arrived."""
        try:
            entry = await self.remote.entry(f"/incoming/{record.id}/{record.audio}")
        except Missing:
            raise not_found() from None
        if entry.kind != "file":
            raise invalid(message="The upload cannot be continued. Please cancel it and start again.")
        return entry.size

    # Starting

    async def start(self, host: Host, form: StartForm) -> dict:
        details, name = read_details(form, self.settings)
        jingles, cron = await asyncio.gather(self.folder.jingles(), self.folder.cron_status())
        edit = read_audio(form, self.settings, jingles)
        targets = read_targets(form, cron.manages_archive)
        async with self.lock:
            snapshot = await self.folder.snapshot()
            for record in snapshot.records.values():
                is_known = record.type == "upload" and record.key_id in host.key_ids and record.reference == form.reference
                if is_known and (record.state != "uploading" or record.id in snapshot.unfinished):
                    return {"id": record.id}
            self._check_limits(host, snapshot, "upload")
            free = free_after(snapshot, await self.remote.free_bytes(), self.settings)
            record = Record(
                id=secrets.token_hex(16), type="upload", host=host.name, key_id=host.key_ids[0], reference=form.reference,
                created=text_of(self.clock()), state="uploading", name=name, details=details, size=form.size, ext=form.ext,
                duration=form.duration, edit=edit, targets=targets,
            )
            if free - reserved(record, self.settings) < self.settings.min_free_gb * GB:
                raise ApiError(507, "no_space", "There is not enough space on the station's server at the moment. Please try again later.")
            return await self._create(record)

    def _may_edit(self, host: Host) -> bool:
        """Editing can be switched off for everybody, or for hosts whose shows need approval."""
        settings = self.settings
        return settings.allow_edits and (settings.allow_edits_flagged_hosts or not host.needs_approval)

    async def correct(self, host: Host, upload: str, form: CorrectionForm) -> dict:
        """Starts a correction of the show with this ID or handle. Returns only the ID of the correction."""
        details, name = read_details(form, self.settings)
        upload = await self._id_of(upload)
        async with self.lock:
            if not self._may_edit(host):
                await self._own(host, upload)
                raise invalid(message="Editing is switched off at the moment.")
            show = await self._check_correctable(host, upload)
            if "hosts" not in form.model_fields_set:  # an older page keeps the hosts
                details.hosts = show.details.hosts
            self._check_limits(host, await self.folder.snapshot(), "edit")
            return await self._create(Record(
                id=secrets.token_hex(16), type="edit", upload=upload, host=host.name, key_id=host.key_ids[0],
                created=text_of(self.clock()), state="uploading", name=name, details=details, new_cover=form.new_cover, targets=None,
            ))

    async def _create(self, record: Record) -> dict:
        path = f"/incoming/{record.id}"
        await self.remote.make_folder(path)
        if record.type == "upload":
            await self.remote.create(f"{path}/{record.audio}")
        await self.folder.save(record)
        return {"id": record.id}

    async def _check_correctable(self, host: Host, upload: str) -> Record:
        """Returns the show if it can be corrected now."""
        record, snapshot, state = await self._own(host, upload)
        if record.type != "upload" or state != "published":
            raise invalid(message="Only published shows can be corrected.")
        if "mixcloud" not in record.places:
            raise ApiError(410, "gone", "This show is not on Mixcloud, so it cannot be corrected.")
        if any(snapshot.state(item) in BUSY for item in await self.folder.corrections(upload)):
            raise ApiError(409, "correction_waiting", "Changes to this show are still waiting.")
        return record

    def _check_limits(self, host: Host, snapshot: Snapshot, kind: str) -> None:
        """Counts what was started today, in UTC, and the unfinished uploads of this person."""
        settings = self.settings
        today = text_of(self.clock())[:10]
        records = [record for record in snapshot.records.values() if record.type == kind]
        own = [record for record in records if record.key_id in host.key_ids]
        if kind == "upload":
            what, per_key, in_total = "shows", settings.max_uploads_per_key_per_day, settings.max_uploads_per_day
            if sum(snapshot.state(record) == "uploading" for record in own) >= settings.max_unfinished_per_key:
                raise limit_reached("You have other uploads that are not finished. Finish or cancel them first.")
        else:
            what, per_key, in_total = "corrections", settings.max_edits_per_key_per_day, settings.max_edits_per_day
        if sum(record.created.startswith(today) for record in own) >= per_key:
            raise limit_reached(f"You can send at most {per_key} {what} a day. Please try again tomorrow.")
        if sum(record.created.startswith(today) for record in records) >= in_total:
            raise limit_reached(f"The station accepts at most {in_total} {what} a day. Please try again tomorrow.")

    # Transfer

    async def put_audio(self, host: Host, upload: str, offset: int, length: int | None, stream: AsyncIterable[bytes]) -> dict:
        record, _, state = await self._own(host, upload)
        if state != "uploading" or record.type != "upload":
            raise invalid(message="This upload is already complete.")
        received = await self._received(record)
        if offset > received:
            raise wrong_offset(received)
        end = min(offset + self.settings.part_bytes, record.size)
        if length is not None and offset + length > end:
            raise too_large("This part is larger than announced.")
        path = f"/incoming/{upload}/{record.audio}"
        wrong_kind = invalid({"ext": "This is not an audio file of a kind that is accepted. Select another file."})
        is_accepted = looks_like_audio if offset == 0 else None
        written = await self._transfer(host, upload, path, stream, offset, end, is_accepted, wrong_kind)
        return {"size": max(received, written)}

    async def put_cover(self, host: Host, upload: str, content_type: str, length: int | None, stream: AsyncIterable[bytes]) -> dict:
        record, _, state = await self._own(host, upload)
        if state != "uploading":
            raise invalid(message="This upload is already complete.")
        if content_type not in COVERS:
            raise invalid({"cover": "This kind of image is not accepted. Select a JPEG or PNG image."})
        if length is not None and length > MAX_COVER:
            raise too_large("This image is too large. Select an image of at most 10 MB.")
        name, start = COVERS[content_type]
        folder = f"/incoming/{upload}"
        try:
            await self.remote.create(f"{folder}/cover.part")
            wrong_kind = invalid({"cover": "This is not a JPEG or PNG image. Select another one."})
            size = await self._transfer(host, upload, f"{folder}/cover.part", stream, 0, MAX_COVER, lambda head: head.startswith(start), wrong_kind)
            if not size:
                raise invalid({"cover": "This image is empty. Select another one."})
            for other, _ in COVERS.values():
                await self.remote.remove(f"{folder}/{other}")
            await self.remote.rename(f"{folder}/cover.part", f"{folder}/{name}")
        except Missing:
            raise not_found() from None
        return {}

    async def _transfer(
        self, host: Host, upload: str, path: str, stream: AsyncIterable[bytes],
        position: int, end: int, is_accepted: Callable[[bytes], bool] | None, wrong_kind: ApiError,
    ) -> int:
        """Passes the body on in small blocks. Checks the first one if asked to. Returns the position after the last one."""
        transfer = self.transfers[upload] = object()
        try:
            async with self.remote.writer(path) as file:
                async for block in blocks(stream):
                    self._check_transfer(host, upload, transfer, position)
                    if position + len(block) > end:
                        raise too_large("This part is larger than announced.")
                    if is_accepted and not is_accepted(block):
                        raise wrong_kind
                    is_accepted = None
                    await file.write(block, position)
                    position += len(block)
            return position
        except Missing:
            raise not_found() from None
        except Refused:
            raise invalid(message="The upload cannot be continued. Please cancel it and start again.") from None
        finally:
            if self.transfers.get(upload) is transfer:
                del self.transfers[upload]

    def _check_transfer(self, host: Host, upload: str, transfer: object, position: int) -> None:
        """Stops a transfer if the link was revoked or renewed, or if another request took over."""
        if self.hosts.by_key(host.key) is None:
            raise invalid_key()
        if self.transfers.get(upload) is not transfer:
            raise wrong_offset(position)

    # Finishing

    async def finish(self, host: Host, upload: str) -> dict:
        async with self.lock:
            record, snapshot, state = await self._own(host, upload)
            if state != "uploading":
                return {"state": state}
            if record.type == "edit":
                await self._check_correctable(host, record.upload)
            self.transfers.pop(upload, None)
            cover = await self._check_files(record)
            now = text_of(self.clock())
            needs_approval = record.type == "upload" and host.needs_approval
            record = record.model_copy(update={
                "state": "approval" if needs_approval else "waiting", "cover": cover,
                "finished": now, "since": now, "queued": None if needs_approval else now,
            })
            if needs_approval and snapshot.request(record, "show") is None:
                await self._request(record, host, "show", None)
            # The status is written first. The upload counts as unfinished until its folder is in queue/.
            await self.remote.write_json(f"/incoming/{upload}/meta.json", record.model_dump())
            await self.folder.save(record)
            await self.remote.rename(f"/incoming/{upload}", f"/queue/{upload}")
            return {"state": record.state}

    async def _check_files(self, record: Record) -> str | None:
        """Checks that the folder holds exactly what was announced. Returns the name of the cover."""
        path = f"/incoming/{record.id}"
        try:
            files = {entry.name: entry for entry in await self.remote.entries(path)}
        except Missing:
            raise not_found() from None
        covers = [name for name, _ in COVERS.values() if name in files]
        expected = {*UNFINISHED_FILES, *covers, *([record.audio] if record.type == "upload" else [])}
        if files.keys() - expected or any(entry.kind != "file" for entry in files.values()) or len(covers) > 1:
            raise invalid(message="The upload cannot be completed. Please cancel it and start again.")
        if record.type == "upload":
            size = files[record.audio].size if record.audio in files else 0
            if size != record.size:
                raise wrong_offset(size)
        if record.new_cover and not covers:
            raise invalid({"cover": "The new cover image has not arrived. Please send it again."})
        for name in UNFINISHED_FILES & files.keys():
            await self.remote.remove(f"{path}/{name}")
        return covers[0] if covers else None

    # Deleting and withdrawing

    async def delete(self, host: Host, upload: str, form: DeleteForm) -> dict:
        """Needs the ID of the show. A handle or the ID of a correction is refused."""
        places = [place for place in ("mixcloud", "archive") if getattr(form, place)]
        async with self.lock:
            record, _, state = await self._own(host, upload)
            changed = invalid(message="The status of this show has changed. Check it and try again.")
            if record.type != "upload":
                raise changed
            if state == "uploading" and not places:
                self.transfers.pop(upload, None)
                await self.folder.discard(upload)
                return {"state": "withdrawn"}
            if state == "published" and places and set(places) <= set(record.places):
                await self._request(record, host, "deletion", places)
                return {"state": "requested"}
            if state in NOT_PUBLISHED and not places:
                await self._request(record, host, "withdrawal", None)
                return {"state": "deleting"}
            raise changed

    async def _request(self, record: Record, host: Host, kind: str, places: list[str] | None) -> None:
        await self.folder.add_request(lambda number: Request(
            number=number, kind=kind, upload=record.id, places=places, asked=text_of(self.clock()),
            key_id=host.key_ids[0], host=host.name,
        ))

    async def jingle(self, name: str) -> tuple[bytes, str]:
        found = await self.folder.jingle(name)
        if found is None:
            raise not_found("This jingle does not exist.")
        return found

