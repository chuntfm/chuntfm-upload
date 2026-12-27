"""The delete path: removes a show from Mixcloud, from the archive or from both after a valid signed approval.

Nothing else may delete a show.
"""

import logging
import os

from publisher import archive, files
from publisher.files import Rejected
from publisher.mixcloud import Gone, NotConnected, RateLimited, Refused, Unavailable, Unclear
from publisher.records import text_of
from publisher.run import Run

log = logging.getLogger("cron")
GONE = "The show was already gone on Mixcloud."


def carry_out(run: Run, noted: dict) -> None:
    """noted: an own note of an approval. The show is found by the key that was stored when it was published."""
    job = run.store.load(run.store.done, noted["upload"])
    record = job["record"]
    noted.setdefault("places", ["mixcloud"])  # a note from before places were kept
    key = record["mixcloud_key"]
    if key != noted["mixcloud_key"]:
        return _failed(run, noted, job, "The show has changed since the approval.")
    if "mixcloud" not in noted["places"]:
        if not run.store.count_deletion(noted["number"], run.now(), run.settings.max_deletions_per_day):
            log.info("Request %s waits: the limit of deletions is reached today", noted["number"])
            return None
        return _remove_file(run, noted, job)
    if "mixcloud" not in record["places"]:  # it was removed, but the run was interrupted
        return _remove_file(run, noted, job)
    if not noted.get("sent"):
        if run.store.has_successor(job):
            return _removed(run, noted, job, was_gone=True)
        until = run.store.limited_until()
        if until and run.now() < until:
            return None
        if not run.store.count_deletion(noted["number"], run.now(), run.settings.max_deletions_per_day):
            log.info("Request %s waits: the limit of deletions is reached today", noted["number"])
            return None

        def before() -> None:
            noted["sent"] = text_of(run.now())
            run.store.note(noted)

        try:
            run.mixcloud.delete_show(key, before)
            return _removed(run, noted, job)
        except NotConnected as problem:
            log.warning("Request %s has to wait: %s", noted["number"], problem)
            return None
        except RateLimited as limit:
            run.store.limit(limit.until)
            noted["sent"] = None
            run.store.note(noted)
            return None
        except Refused as problem:
            return _failed(run, noted, job, f"Mixcloud did not accept the deletion: {problem}")
        except Gone:
            noted["was_gone"] = True
        except Unclear as problem:
            log.warning("Request %s: the outcome is not clear: %s", noted["number"], problem)
    # The delete request is not repeated, since another show could have the same address by now
    try:
        is_there = run.mixcloud.show(key) is not None
    except RateLimited as limit:
        return run.store.limit(limit.until)
    except Unavailable as problem:
        log.warning("Request %s has to wait: %s", noted["number"], problem)
        return None
    if is_there:
        return _failed(run, noted, job, "Mixcloud did not confirm the deletion, and the show is still there. Please ask for it again.")
    return _removed(run, noted, job, was_gone=noted.get("was_gone", False))


def _removed(run: Run, noted: dict, job: dict, was_gone: bool = False) -> None:
    left = [place for place in job["record"]["places"] if place != "mixcloud"]
    notes = {"notice": "gone", "reason": GONE} if was_gone else {}
    run.change(job["record"], "published" if left else "deleted", places=left, **notes)
    log.info("Request %s: %s was deleted on Mixcloud", noted["number"], job["record"]["mixcloud_key"])
    run.store.save(run.store.done, job)
    _remove_file(run, noted, job)


def _remove_file(run: Run, noted: dict, job: dict) -> None:
    """The archive side: removes the one file that this system wrote for the show. Its line in the list stays."""
    record = job["record"]
    if "archive" not in noted["places"] or "archive" not in record["places"]:
        return _finish(run, noted, job)
    try:
        if not run.settings.archive_handover:
            raise Rejected("this system does not manage the archive")
        name = archive.file_name(job)
        if record["archive_file"] != name:
            raise Rejected("the name of the file is not the one of this show")
        path = run.settings.archive_dir / name
        if os.path.lexists(path) and not files.is_file(path):
            raise Rejected("it is not a regular file")
        files.remove(path)
    except (OSError, Rejected) as problem:
        log.warning("Request %s: the archive file was not removed: %s", noted["number"], problem)
        return _failed(run, noted, job, "The file in the restream archive could not be removed.")
    log.info("Request %s: %s was removed from the archive", noted["number"], name)
    # A note about the Mixcloud side of the same request stays
    notes = {field: record[field] for field in ("notice", "reason")} if "mixcloud" in noted["places"] else {}
    archive.leave(run, job, **notes)
    _finish(run, noted, job)


def _failed(run: Run, noted: dict, job: dict, reason: str) -> None:
    run.change(job["record"], "published", notice="deletion_failed", reason=reason, attention=job["record"]["attention"])
    run.alert(f"deletion-{noted['number']}", f"\"{job['record']['name']}\" was not deleted.\n{reason}\nRequest: {noted['number']}")
    _finish(run, noted, job)


def refuse(run: Run, noted: dict) -> None:
    """The station did not approve the deletion."""
    job = run.store.load(run.store.done, noted["upload"])
    if job["record"]["places"]:
        run.change(job["record"], "published", notice="deletion_refused", reason=noted["reason"], attention=job["record"]["attention"])
    _finish(run, noted, job)


def _finish(run: Run, noted: dict, job: dict) -> None:
    run.store.save(run.store.done, job)
    run.write_status(job["record"])
    run.finish_request(noted["number"])
    archive.update_playlist(run)
