"""Corrections: new details for a show that this system published. From queue/ through work/, then only the record is left.

work/<id>/ and work/<id>.json are used as for shows. The steps:

taken       moved out of the upload folder
ready       files and details are checked, Mixcloud has not confirmed the changes
sent        Mixcloud accepted the changes, the records of the show are not updated
failing     ends, only its record goes to failed/
"""

import logging
from datetime import timedelta

from publisher import records, shows
from publisher.files import Rejected
from publisher.mixcloud import Gone, RateLimited, Refused, Unclear, edit_fields
from publisher.records import text_of, time_of
from publisher.run import Run
from publisher.shows import Failed

log = logging.getLogger("cron")
RETRY = timedelta(hours=1)  # how long changes without a clear answer are sent again
DAMAGED = "The changes did not arrive as expected. Please send them again."
GONE = "This show is no longer on Mixcloud."


def carry_out(run: Run) -> None:
    """Continues the corrections in work/, then takes those in queue/. Both in order of finished."""
    started = shows.unfinished(run, "edit")
    for job in sorted(started, key=lambda job: job["record"]["finished"] if "record" in job else ""):
        run.guard(job["id"], shows.advance, run, job, STEPS)
    for upload in shows.waiting(run, "edit"):
        run.guard(upload, shows.take, run, upload, "edit", STEPS)


def _taken(run: Run, job: dict) -> str:
    try:
        job["record"] = shows.check_files(run, job["id"], records.check_correction)
    except Rejected as problem:
        raise Failed(DAMAGED, f"The correction was rejected: {problem}") from None
    records.clear_results(job["record"])
    return "ready"


def _check_revoked(run: Run, job: dict) -> None:
    if run.is_revoked(job["record"]["key_id"]):
        raise Failed("The link was revoked, so the show was not changed.")


def _show(run: Run, job: dict) -> dict:
    """The own record of the show, if it is still on Mixcloud as far as this system knows."""
    show = run.store.load(run.store.done, job["record"]["upload"])
    if show is None:
        raise Failed("This show was not found.", "The correction is for a show that this system has not published.", notice="gone")
    if "mixcloud" not in show["record"]["places"] or run.store.has_successor(show):
        raise Failed(GONE, notice="gone", is_quiet=True)
    return show


def _ready(run: Run, job: dict) -> str | None:
    record = job["record"]
    _check_revoked(run, job)
    show = _show(run, job)
    if not run.store.count_edit(job["id"], run.now(), run.settings.max_edits_per_day):
        log.info("%s waits: the limit of corrections is reached today", job["id"])
        return None
    until = run.store.limited_until()
    if until and run.now() < until:
        shows.hold(run, job)
        return None
    run.change(record, "processing", rate_limited=False)
    run.write_status(record)

    def before() -> None:
        _check_revoked(run, job)
        job["attempts"].append(text_of(run.now()))
        run.store.save(run.store.work, job)

    details, earlier = record["details"], show["record"]["details"]
    tracks = shows.shifted_tracks(details["tracklist"], show["cut"])
    fields = edit_fields(
        record["name"], details["description"], details["tags"], tracks, had_tags=bool(earlier["tags"]), had_tracks=bool(earlier["tracklist"]),
    )
    cover = run.store.work / job["id"] / record["cover"] if record["new_cover"] else None
    try:
        run.mixcloud.edit_show(show["record"]["mixcloud_key"], fields, cover, before)
    except RateLimited as limit:
        run.store.limit(limit.until)
        job["attempts"].pop()
        shows.hold(run, job)
        return None
    except Gone:
        raise Failed(GONE, notice="gone", is_quiet=True) from None
    except Refused as problem:
        raise Failed(f"Mixcloud did not accept these changes: {problem}") from None
    except Unclear as problem:
        if time_of(job["attempts"][0]) + RETRY <= run.now():
            raise Failed(
                "Mixcloud did not confirm the changes. Please look at the show, and send them again if they are missing.",
                f"Mixcloud did not confirm the changes within an hour: {problem}. They may or may not be there.",
            ) from None
        log.warning("%s is sent again in the next run: %s", job["id"], problem)
        return None
    return "sent"


def _sent(run: Run, job: dict) -> None:
    """Takes name and details over into the records of the show. Nothing else in them changes."""
    record = job["record"]
    show = run.store.load(run.store.done, record["upload"])
    show["record"].update(name=record["name"], details=record["details"])
    run.store.save(run.store.done, show)
    run.write_status(show["record"])
    run.change(record, "published")
    run.write_status(record)
    shows.clear_work(run, job)
    log.info("%s: the changes to %s are published", job["id"], show["id"])


def _failing(run: Run, job: dict) -> None:
    upload, end = job["id"], job["end"]
    record = job.get("record") or run.read_status(upload)
    if record:
        run.change(record, "failed", reason=end["reason"], notice=end["notice"])
        job["record"] = record
    kept = {name: job[name] for name in ("id", "type", "record", "attempts") if name in job}
    run.store.save(run.store.failed, {**kept, "failed": text_of(run.now())})
    if record:
        run.write_status(record)
    if not end["is_quiet"]:
        name = f"\"{record['name']}\"" if record else "A show"
        run.alert(f"failed-{upload}", f"{name} was not corrected.\n{end['detail']}\nID: {upload}")
    shows.clear_work(run, job)


STEPS = {"taken": _taken, "ready": _ready, "sent": _sent, "failing": _failing}
