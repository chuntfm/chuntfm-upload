"""New shows: from queue/ through work/ to done/ or failed/.

work/<id>/ holds only the files of the upload, so that a failed folder can be moved back to queue/.
The own record is next to it in work/<id>.json. Its step says what is done:

taken       moved out of the upload folder
accepted    files, details and daily limit are checked
approval    measured, waits for a signed approval
measured    measured, may be published
ready       the file for Mixcloud exists, nothing was sent
sending     an upload was started and its outcome is not known
sent        Mixcloud accepted the upload, the show is not verified
verified    the show was found on Mixcloud
archiving   published, is placed in the archive or only noted in its list (only while ARCHIVE_HANDOVER is on)
placing     the host wants the show in the archive only, nothing is sent to Mixcloud
refused     Mixcloud refused the show, it goes to the archive only (only while ARCHIVE_HANDOVER is on)
failing     moves to failed/
withdrawing is removed
"""

import logging
import os
import stat
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

from publisher import archive, audio, files, originals, records
from publisher.files import Rejected
from publisher.mixcloud import NotConnected, RateLimited, Refused, Unavailable, Unclear, form_fields, host_fields
from publisher.records import ID, text_of, time_of
from publisher.run import Quiet, Run
from publisher.settings import GB, Settings

log = logging.getLogger("cron")
TOLERANCE = 0.1  # seconds, as on the page
MAX_COVER = 10_000_000
COVERS = {"cover.jpg": b"\xff\xd8\xff", "cover.png": b"\x89PNG\r\n\x1a\n"}
SEARCH = timedelta(hours=1)  # how long a show with an unclear outcome is looked for
SETTLE = timedelta(seconds=90)  # how long a run waits for a show that was just sent, before the next one is sent
LOOK_EVERY = 5  # seconds between two looks during that time
KEEP_FAILED = timedelta(days=14)
KEEP_UNFINISHED = timedelta(hours=24)
DAMAGED = "The upload did not arrive as expected. Please send the show again."
NOT_MANAGED = "The station's archive is not managed by the upload system at the moment, so the show can only go to both places."


class Failed(Exception):
    """The show is not published. reason is for the host, detail for the station."""

    def __init__(self, reason: str | None, detail: str = "", **end):
        super().__init__(detail or reason)
        self.end = {"reason": reason, "detail": detail or reason, "attention": None, "notice": None, "is_quiet": False, "keeps_files": True, **end}


class Withdrawn(Exception):
    pass


# Taking shows from the queue

def _peek(path: Path) -> dict:
    """meta.json of a folder that was not checked yet, only to sort and to recognize corrections."""
    try:
        with files.opened_folder(path) as folder:
            found = files.read_json("meta.json", folder)
    except (FileNotFoundError, Rejected):
        return {}
    return found if isinstance(found, dict) else {}


def _type(meta: dict) -> str:
    return "edit" if meta.get("type") == "edit" else "upload"


def is_correction(run: Run, upload: str) -> bool:
    """Whether a folder in queue/ is a correction."""
    return _type(_peek(run.folder / "queue" / upload)) == "edit"


def _is_known(run: Run, upload: str, kind: str) -> bool:
    """Whether the ID was used before. Only a failed show may come back, without its folder in failed/."""
    store = run.store
    if any(store.path(folder, upload).exists() or files.is_folder(folder / upload) for folder in (store.work, store.done)):
        return True
    earlier = store.load(store.failed, upload)
    return files.is_folder(store.failed / upload) or store.was_edit(upload) or bool(earlier and "edit" in (kind, earlier.get("type")))


def waiting(run: Run, kind: str = "upload") -> list[str]:
    """The new shows in queue/, or the corrections (kind "edit"), in order of finished."""
    found, names = [], files.names(run.folder / "queue")
    if all(ID.fullmatch(name) for name in names):
        run.solved("queue")
    else:
        run.alert("queue", "There is an entry in queue/ that is not an upload. It is ignored.")
    for name in filter(ID.fullmatch, names):
        meta = _peek(run.folder / "queue" / name)
        if _type(meta) != kind:
            continue
        if _is_known(run, name, kind):
            run.alert(f"known-{name}", f"queue/{name} has an ID that is already known. It is ignored.")
            continue
        finished = meta.get("finished")
        found.append((finished if isinstance(finished, str) else "", name))
    return [name for _, name in sorted(found)]


def take(run: Run, upload: str, kind: str = "upload", steps: dict | None = None) -> None:
    files.move(run.folder / "queue" / upload, run.store.work / upload)
    advance(run, _new_job(run, upload, kind), steps)


def _new_job(run: Run, upload: str, kind: str) -> dict:
    """The own record of a folder that was just taken. A show that the station moved back keeps what is known about it."""
    job = {"id": upload, "type": kind, "step": "taken", "taken": text_of(run.now()), "attempts": []}
    if earlier := run.store.load(run.store.failed, upload):
        job.update(attempts=earlier["attempts"], approved=earlier.get("approved"), is_repeated=True)
        run.solved(f"failed-{upload}")
    run.store.save(run.store.work, job)
    run.store.remove(run.store.failed, upload)
    return job


def unfinished(run: Run, kind: str = "upload") -> list[dict]:
    """The shows in work/, or the corrections (kind "edit"), in the order in which they were taken."""
    jobs = [
        run.store.load(run.store.work, upload) or _new_job(run, upload, _type(_peek(run.store.work / upload)))
        for upload in run.store.uploads(run.store.work)
    ]
    return sorted((job for job in jobs if job.get("type", "upload") == kind), key=lambda job: job["taken"])


# Steps

def advance(run: Run, job: dict, steps: dict | None = None) -> None:
    """Takes a show as far as possible, or a correction with its own steps.

    Each step returns the next one, or None if the show has to wait or is done.
    """
    while True:
        try:
            following = (steps or STEPS)[job["step"]](run, job)
        except Failed as failed:
            following, job["end"] = "failing", failed.end
        except Withdrawn:
            following = "withdrawing"
        except RateLimited as limit:
            run.store.limit(limit.until)
            following = None
        except (Unavailable, NotConnected, Quiet) as problem:
            log.warning("%s has to wait: %s", job["id"], problem)
            following = None
        if following is None:
            return
        log.info("%s: %s", job["id"], following)
        job["step"] = following
        run.store.save(run.store.work, job)


def check_files(run: Run, upload: str, check: Callable[[dict, str, Settings], None]) -> dict:
    """Accepts only regular files with the expected names. check looks at the record. Returns the record."""
    path = run.store.work / upload
    if not files.is_folder(path):
        raise Rejected("not a folder")
    found = {name: os.lstat(path / name) for name in files.names(path)}
    if any(not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1 for entry in found.values()):
        raise Rejected("something in the folder is not a regular file")
    try:
        record = records.read_record(files.read_json(path / "meta.json"))
    except FileNotFoundError:
        raise Rejected("meta.json is missing") from None
    check(record, upload, run.settings)
    audio_name = record["ext"] and f"audio.{record['ext']}"  # a correction has none
    names = {"meta.json", *filter(None, (audio_name, record["cover"]))}
    if found.keys() != names:
        raise Rejected("the files in the folder are not the expected ones")
    if audio_name:
        size = found[audio_name].st_size
        if size != record["size"] or not 0 < size <= run.settings.max_file_gb * GB:
            raise Rejected("the size of the audio file is not as announced")
    if record["cover"]:
        with files.open_file(path / record["cover"]) as file:
            if found[record["cover"]].st_size > MAX_COVER or not file.read(8).startswith(COVERS[record["cover"]]):
                raise Rejected("the cover is not an image that is accepted")
    return record


def _taken(run: Run, job: dict) -> str:
    try:
        record = check_files(run, job["id"], records.check_upload)
    except Rejected as problem:
        raise Failed(DAMAGED, f"The upload was rejected: {problem}") from None
    records.clear_results(record)
    if job.get("is_repeated") and record["state"] == "waiting":
        record["queued"] = text_of(run.now())
    job["record"] = record
    if not job["attempts"]:
        _check_targets(run, job)
    most = run.settings.max_uploads_per_day
    if not run.store.count_upload(job["id"], record["created"], run.now(), most, job.get("is_repeated", False)):
        raise Failed(f"The station accepts at most {most} shows a day.", f"The daily limit of {most} shows was reached.")
    return "accepted"


def _audio(run: Run, job: dict) -> Path:
    return run.store.work / job["id"] / f"audio.{job['record']['ext']}"


def _accepted(run: Run, job: dict) -> str:
    record, settings = job["record"], run.settings
    start, end = record["edit"]["start"] or 0, record["edit"]["end"]
    longest = settings.max_hours * 3600
    try:
        source = audio.probe(_audio(run, job))
        length = audio.measure(source, max(end or 0, start + longest) + 1)
    except (audio.AudioError, Rejected) as problem:
        raise Failed("This file is not audio of a kind that is accepted.", f"The audio was rejected: {problem}") from None
    end = None if end is None or end >= length else end
    kept = (length if end is None else end) - start
    if kept < settings.min_seconds - TOLERANCE:
        raise Failed(f"The show is too short. At least {settings.min_seconds:g} seconds are needed after cutting.")
    if kept > longest + TOLERANCE:
        raise Failed(f"The show is too long. At most {settings.max_hours:g} hours are possible.")
    job["audio"] = {"container": source.container, "length": length, "start": start or None, "end": end, "kept": kept}
    record["length"] = int(kept)
    if record["state"] == "approval":
        if job.get("approved") != _approvable(job):
            return "approval"
        record["queued"] = text_of(run.now())
    return "measured"


def _approvable(job: dict) -> dict:
    """What an approval is given for."""
    return {"name": job["record"]["name"], "length": job["record"]["length"]}


def approve(run: Run, job: dict) -> None:
    """After a valid signed approval."""
    job["approved"] = _approvable(job)
    run.change(job["record"], "waiting", queued=text_of(run.now()))
    job["step"] = "measured"
    run.store.save(run.store.work, job)
    run.write_status(job["record"])


def refuse(run: Run, job: dict, reason: str | None) -> None:
    """After a valid signed refusal."""
    job["end"] = Failed(reason, notice="approval_refused", is_quiet=True, keeps_files=False).end
    job["step"] = "failing"
    run.store.save(run.store.work, job)
    advance(run, job)


def _approval(run: Run, job: dict) -> None:
    run.write_status(job["record"])


def _check_targets(run: Run, job: dict) -> None:
    """A choice of one place needs the handover."""
    if records.targets_of(job["record"]) != records.BOTH and not run.settings.archive_handover:
        raise Failed(NOT_MANAGED)


def _check_stop(run: Run, job: dict) -> None:
    """Looks for a withdrawal, for a revoked link, and whether the choice of the host is still possible."""
    if run.is_withdrawn(job["id"]):
        raise Withdrawn
    if run.is_revoked(job["record"]["key_id"]):
        raise Failed("The link of this show was revoked, so it was not published.")
    _check_targets(run, job)


def _jingle(run: Run, label: str | None) -> tuple[audio.Source | None, float]:
    if label is None:
        return None, 0
    try:
        found = audio.jingle(run.settings.jingles_dir, label)
        if found:
            return found, audio.measure(found, 3600)
    except (audio.AudioError, Rejected) as problem:
        raise Failed("The selected jingle cannot be used.", f"The jingle cannot be used: {problem}") from None
    raise Failed("The selected jingle no longer exists. Please send the show again with another one.")


def _measured(run: Run, job: dict) -> str:
    """Makes the version for Mixcloud and the one for the archive, or one of them. An MP3 without changes is used as it is."""
    if not job["attempts"]:
        _check_stop(run, job)
    record, settings, found = job["record"], run.settings, job["audio"]
    targets = records.targets_of(record)
    for_archive = settings.archive_handover and "archive" in targets
    run.change(record, "processing", rate_limited=False)
    run.write_status(record)
    source = audio.Source(_audio(run, job), found["container"])
    intro, intro_length = _jingle(run, record["edit"]["jingle_start"])
    outro, outro_length = _jingle(run, record["edit"]["jingle_end"])
    if found["container"] == "mp3" and not (intro or outro) and found["start"] is None and found["end"] is None:
        path, length = source.path, found["length"]
        neutral = path if for_archive and settings.archive_format == settings.mixcloud_format else None
    elif targets == records.ONLY_ARCHIVE:
        neutral = None
    else:
        path = run.store.work / f"{job['id']}.mixcloud.{audio.ending(settings.mixcloud_format)}"
        second = _archive_output(run, job) if for_archive else None
        try:
            _, neutral = audio.render(source, found["start"], found["end"], intro, outro, audio.Output(path, settings.mixcloud_format), second)
            length = _checked_length(path, found["kept"] + intro_length + outro_length)
            if neutral and neutral != path:
                _checked_length(neutral, found["kept"])
        except audio.AudioError as problem:
            raise Failed("The show could not be processed.", f"Rendering failed: {problem}") from None
        if path.stat().st_size > settings.max_file_gb * GB:
            raise Failed("The show is too large for Mixcloud.")
    job["neutral"] = neutral and str(neutral)
    if targets == records.ONLY_ARCHIVE:
        try:
            _neutral(run, job)
        except audio.AudioError as problem:
            raise Failed("The show could not be processed.", f"Rendering failed: {problem}") from None
        return "placing"
    job["send"] = {"path": str(path), "length": length, "intro": intro_length}
    return "ready"


def _checked_length(path: Path, expected: float) -> float:
    length = audio.length_of(path)
    if abs(length - expected) > 1:
        raise audio.AudioError(f"the file has {length:.1f} instead of {expected:.1f} seconds")
    return length


def _archive_output(run: Run, job: dict) -> audio.Output:
    archive_format = run.settings.archive_format
    return audio.Output(run.store.work / f"{job['id']}.archive.{audio.ending(archive_format)}", archive_format)


def _neutral(run: Run, job: dict) -> Path:
    """The version without jingles. It is made here if the first pass did not make one."""
    if not job.get("neutral"):
        found, output = job["audio"], _archive_output(run, job)
        audio.render(audio.Source(_audio(run, job), found["container"]), found["start"], found["end"], None, None, output)
        _checked_length(output.path, found["kept"])
        job["neutral"] = str(output.path)
        run.store.save(run.store.work, job)
    return Path(job["neutral"])


def _cut(job: dict) -> dict:
    """What was cut off, and the length of the jingle at the start."""
    intro = job["send"]["intro"] if "send" in job else 0
    return {"start": job["audio"]["start"], "end": job["audio"]["end"], "length": job["audio"]["length"], "intro": intro}


def shifted_tracks(listed: list[dict], cut: dict) -> list[dict]:
    """The tracklist in the times of the published version.

    The track that is playing where the cut starts begins with the show. Tracks that ended before the cut
    or start after it are left out.
    """
    intro, start, end = cut["intro"], cut["start"] or 0, cut["length"] if cut["end"] is None else cut["end"]
    playing = max((track["start"] for track in listed if track["start"] is not None and track["start"] <= start), default=None)
    tracks = []
    for track in listed:
        if track["start"] is None:
            tracks.append(track)
        elif start <= track["start"] < end:
            tracks.append({**track, "start": int(track["start"] - start + intro)})
        elif track["start"] == playing:
            tracks.append({**track, "start": int(intro)})
    return tracks


def _ready(run: Run, job: dict) -> str | None:
    record = job["record"]
    if job["attempts"] and _look(run, job):
        return "verified"
    _check_stop(run, job)
    until = run.store.limited_until()
    if until and run.now() < until:
        hold(run, job)
        return None
    try:
        run.check_night()
    except Quiet:
        run.change(record, "waiting", rate_limited=False)
        run.store.save(run.store.work, job)
        run.write_status(record)
        raise
    run.change(record, "processing", rate_limited=False)
    run.write_status(record)

    def before() -> None:
        _check_stop(run, job)
        run.check_night()
        job["attempts"].append(text_of(run.now()))
        job.update(step="sending", unclear=None, key=None)
        run.store.save(run.store.work, job)

    details = record["details"]
    fields = form_fields(record["name"], details["description"], details["tags"], shifted_tracks(details["tracklist"], _cut(job)))
    hosts = host_fields(details.get("hosts", []))
    cover = run.store.work / job["id"] / record["cover"] if record["cover"] else None
    try:
        job["key"] = run.mixcloud.upload(fields + hosts, Path(job["send"]["path"]), cover, before)
    except RateLimited as limit:
        run.store.limit(limit.until)
        job["attempts"].pop()
        job["step"] = "ready"
        hold(run, job)
        return None
    except Refused as problem:
        job["attempts"].pop()
        # A username may be the reason, so a show with hosts can be sent again without them
        for_archive = run.settings.archive_handover and "archive" in records.targets_of(record)
        if for_archive and not problem.is_about_account and not hosts:
            job["refusal"] = str(problem)
            return "refused"
        raise Failed(f"Mixcloud did not accept this show: {problem}") from None
    except Unclear as problem:
        log.warning("%s: the outcome is not clear: %s", job["id"], problem)
        job["unclear"] = text_of(run.now())
        return "sending"
    job["unclear"] = text_of(run.now())
    return "sent"


def hold(run: Run, job: dict) -> None:
    """Waits for the end of the rate limit."""
    run.change(job["record"], "waiting", rate_limited=True)
    run.store.save(run.store.work, job)
    run.write_status(job["record"])


def _look(run: Run, job: dict) -> bool:
    """Looks for the show on Mixcloud: by the key of the upload if there is one, else by name. Length and time must fit."""
    name, length = job["record"]["name"], job["send"]["length"]
    known = {other["record"]["mixcloud_key"] for other in run.store.published()}
    since = time_of(job["attempts"][0])
    found = run.mixcloud.sent(job["key"], length, since) if job.get("key") else None
    if found is None:
        found = run.mixcloud.find(name, length, since, known)
    if found:
        job["found"] = {"key": found["key"], "url": found["url"], "hosts": found["hosts"]}
    return bool(found)


def _verify(run: Run, job: dict) -> str | None:
    """After an upload. The show is never sent again from here.

    Mixcloud keeps only one of two uploads that follow each other within seconds, and lists a show some seconds after
    it was sent. So a show that was sent less than SETTLE ago is looked for every few seconds before the run goes on.
    """
    if not job.get("unclear"):  # the run was interrupted
        job["unclear"] = text_of(run.now())
        run.store.save(run.store.work, job)
    sent = time_of(job["unclear"])
    while True:
        is_fresh = run.now() < sent + SETTLE
        is_late = sent + SEARCH <= run.now()
        try:
            if _look(run, job):
                return "verified"
        except Unavailable:
            if is_late:
                run.alert(f"search-{job['id']}", f"Mixcloud cannot be searched for \"{job['record']['name']}\" ({job['id']}). It may or may not be there.")
            if not is_fresh:
                raise
        if not is_fresh:
            break
        run.pause(LOOK_EVERY)
    if is_late:
        raise Failed(
            "It is not clear whether the show reached Mixcloud. The station has to look.",
            "The show was sent, but it was not found on Mixcloud with this name and length within an hour. Please look there. "
            "If it is not there, move the folder back to queue/ to send it again.", attention="check",
        )
    return None


def tagged(asked: list[str], listed: list[str]) -> list[str]:
    """The asked usernames that are in the list, as they were asked for."""
    known = {name.casefold() for name in listed}
    return [name for name in asked if name.casefold() in known]


def _read_hosts(run: Run, key: str) -> list[str] | None:
    """The hosts that Mixcloud shows, or None if they cannot be read."""
    try:
        return (run.mixcloud.show(key) or {}).get("hosts")
    except RateLimited as limit:
        run.store.limit(limit.until)
    except Unavailable as problem:
        log.warning("The hosts of %s cannot be read: %s", key, problem)
    return None


def note_hosts(run: Run, record: dict, listed: list[str] | None = None) -> None:
    """Notes which of the asked hosts Mixcloud shows. Nothing here stops a show. listed: the hosts, if Mixcloud's answer had them."""
    upload, asked = record["id"], record["details"].get("hosts", [])
    if asked and listed is None:
        listed = _read_hosts(run, record["mixcloud_key"])
    record["hosts_tagged"] = tagged(asked, listed or [])
    missing = ", ".join(name for name in asked if name not in record["hosts_tagged"])
    run.solved(f"hosts-{upload}")
    if missing:
        problem = "Mixcloud did not tag these hosts" if listed is not None else "It could not be checked whether Mixcloud tagged these hosts"
        run.alert(
            f"hosts-{upload}",
            f"\"{record['name']}\" is on Mixcloud. {problem}: {missing}\n"
            f"Mixcloud tags only accounts that accepted the station's invitation (Hosts tab of the Mixcloud dashboard).\nID: {upload}",
        )


def _verified(run: Run, job: dict) -> str | None:
    record = job["record"]
    run.change(record, "published", places=["mixcloud"], url=job["found"]["url"], mixcloud_key=job["found"]["key"])
    note_hosts(run, record, job["found"].get("hosts"))
    run.store.save(run.store.done, {
        "id": job["id"], "record": record, "published": text_of(run.now()), "cut": _cut(job),
    })
    run.write_status(record)
    log.info("%s: published", job["id"])
    if run.settings.archive_handover or records.targets_of(record) == records.ONLY_MIXCLOUD:
        return "archiving"
    _finish_published(run, job)
    return None


def _place(run: Run, job: dict, show: dict) -> bool:
    """Places the version without jingles in the archive, or only notes the show in the list if the host does not want it there.

    After a failure the next run tries it again.
    """
    is_wanted = "archive" in records.targets_of(show["record"])
    try:
        if is_wanted:
            archive.place(run, show, _neutral(run, job))
        else:
            archive.keep_out(run, show)
    except (OSError, Rejected, audio.AudioError) as problem:
        what = "is not in the restream archive yet" if is_wanted else "should stay out of the restream, but could not be added to the list"
        run.alert(
            f"archive-{job['id']}",
            f"\"{show['record']['name']}\" {what}: {problem}\nIt is tried again in every run.\nID: {job['id']}",
        )
        return False
    run.solved(f"archive-{job['id']}")
    return True


def _archiving(run: Run, job: dict) -> None:
    """The record in done/ counts, since the show can be corrected or deleted while this step waits."""
    show = run.store.load(run.store.done, job["id"])
    record = show["record"]
    is_managed = run.settings.archive_handover or records.targets_of(record) == records.ONLY_MIXCLOUD
    is_open = is_managed and record["places"] == ["mixcloud"]
    if is_open:
        is_placed = _place(run, job, show)
        record["attention"] = None if is_placed else "archive_failed"
    elif record["attention"] == "archive_failed":
        record["attention"] = None
    run.store.save(run.store.done, show)
    run.write_status(record)
    if is_open and not is_placed:
        return
    _finish_published(run, job)
    if is_open:
        archive.check_space(run)


def _refused(run: Run, job: dict) -> None:
    """Mixcloud does not take this show. It is never sent again."""
    if not run.store.load(run.store.done, job["id"]) and not run.settings.archive_handover:
        raise Failed(f"Mixcloud did not accept this show: {job['refusal']}")
    run.alert(
        f"refused-{job['id']}",
        f"\"{job['record']['name']}\" is not on Mixcloud. It goes to the restream archive only.\n"
        f"Mixcloud's reason: {job['refusal']}\nID: {job['id']}",
    )
    _place_only(run, job, notice="mixcloud_refused", reason=job["refusal"])


def _placing(run: Run, job: dict) -> None:
    """The host does not want this show on Mixcloud."""
    if not run.store.load(run.store.done, job["id"]):
        _check_targets(run, job)
        if not archive.is_placed(run, job):  # otherwise the run was interrupted, and it is too late to stop
            _check_stop(run, job)
    _place_only(run, job)


def _place_only(run: Run, job: dict, **notes) -> None:
    """Publishes a show in the archive only."""
    record = job["record"]
    show = run.store.load(run.store.done, job["id"])
    if show is None:  # otherwise the run was interrupted after the show was noted
        show = {"id": job["id"], "record": record, "published": text_of(run.now()), "cut": _cut(job)}
        if not _place(run, job, show):
            return
        run.change(record, "published", **notes)
        run.store.save(run.store.done, show)
    run.write_status(show["record"])
    archive.update_playlist(run)
    _finish_published(run, job)
    archive.check_space(run)


def _finish_published(run: Run, job: dict) -> None:
    originals.keep(run, job)
    clear_work(run, job)


def clear_work(run: Run, job: dict) -> None:
    """Removes all files of a show or correction from work/, its own record last."""
    files.remove_folder(run.store.work / job["id"])
    _remove_rendered(run, job)
    run.store.remove(run.store.work, job["id"])


def _remove_rendered(run: Run, job: dict) -> None:
    for name in os.listdir(run.store.work):
        if name.startswith((f"{job['id']}.mixcloud.", f"{job['id']}.archive.")):
            files.remove(run.store.work / name)


def _failing(run: Run, job: dict) -> None:
    upload, end, folder = job["id"], job["end"], run.store.work / job["id"]
    record = job.get("record") or run.read_status(upload)
    if record:
        run.change(record, "failed", reason=end["reason"], notice=end["notice"], attention=end["attention"])
        job["record"] = record
    kept = {name: job[name] for name in ("id", "record", "attempts", "approved") if name in job}
    run.store.save(run.store.failed, {**kept, "failed": text_of(run.now())})
    if record:
        run.write_status(record)
    if not end["is_quiet"]:
        name = f"\"{record['name']}\"" if record else "An upload"
        run.alert(f"failed-{upload}", f"{name} was not published.\n{end['detail']}\nID: {upload}")
    if end["keeps_files"] and files.is_folder(folder):
        files.move(folder, run.store.failed / upload)
    clear_work(run, job)


def _withdrawing(run: Run, job: dict) -> None:
    files.remove_folder(run.store.work / job["id"])
    _remove_rendered(run, job)
    run.change(job["record"], "withdrawn", places=[])
    run.write_status(job["record"])
    finish_withdrawal(run, job["id"])
    clear_work(run, job)


def finish_withdrawal(run: Run, upload: str) -> None:
    """Removes the withdrawal, and the request for an approval that is not needed any more."""
    for kind in ("withdrawal", "show"):
        for request in run.requests():
            if request["upload"] == upload and request["kind"] == kind:
                run.finish_request(request["number"])


STEPS = {
    "taken": _taken, "accepted": _accepted, "approval": _approval, "measured": _measured, "ready": _ready, "sending": _verify,
    "sent": _verify, "verified": _verified, "archiving": _archiving, "placing": _placing, "refused": _refused, "failing": _failing,
    "withdrawing": _withdrawing,
}
NOT_SENT = ("taken", "accepted", "approval", "measured", "ready", "placing", "refused")  # not on Mixcloud


# Cleaning up

def clean_failed(run: Run) -> None:
    """Removes failed shows after 14 days."""
    for upload in run.store.uploads(run.store.failed):
        run.guard(upload, _clean_failed_one, run, upload)


def _clean_failed_one(run: Run, upload: str) -> None:
    job, folder = run.store.load(run.store.failed, upload), run.store.failed / upload
    failed = time_of(job["failed"]).timestamp() if job else os.lstat(folder).st_mtime
    if failed + KEEP_FAILED.total_seconds() < run.now().timestamp() and not (run.folder / "queue" / upload).exists():
        files.remove_folder(folder)
        run.store.remove(run.store.failed, upload)


def clean_incoming(run: Run) -> None:
    """Removes uploads that were not continued for 24 hours."""
    for name in files.names(run.folder / "incoming"):
        if ID.fullmatch(name):
            run.guard(name, _clean_incoming_one, run, name)


def _clean_incoming_one(run: Run, upload: str) -> None:
    folder = run.folder / "incoming" / upload
    paths = [folder, *([folder / name for name in os.listdir(folder)] if files.is_folder(folder) else [])]
    changed = max(os.lstat(path).st_mtime for path in paths)
    if changed + KEEP_UNFINISHED.total_seconds() >= run.now().timestamp():
        return
    files.remove_folder(folder)
    if not run.store.knows(upload) and not files.is_folder(run.folder / "queue" / upload):
        files.remove(run.folder / "status" / f"{upload}.json")
