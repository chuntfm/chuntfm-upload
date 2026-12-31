"""Uploaded originals, kept for some days after their show was published. Used while KEEP_ORIGINALS_DIR is set.

originals/<id>/ is the folder of the upload as it was in work/, with the audio and the cover. The own record is next to it
in originals/<id>.json. republish.py puts an original back into queue/. Nothing here is written to the upload folder
except alerts.
"""

import logging
import os
import shutil
import stat
from datetime import timedelta

from publisher import files
from publisher.files import Rejected
from publisher.records import time_of
from publisher.run import Run
from publisher.settings import GB

log = logging.getLogger("cron")


def check_folder(run: Run) -> None:
    """Raises Rejected if nothing can be kept in the folder."""
    folder = run.store.originals
    if not files.is_folder(folder):
        raise Rejected("the folder does not exist")
    entry = os.stat(folder)
    if stat.S_IMODE(entry.st_mode) & 0o077:
        raise Rejected("others than its owner can open the folder")
    if entry.st_dev != os.stat(run.store.work).st_dev:
        raise Rejected("the folder is not on the same file system as WORK_DIR")


def keep(run: Run, job: dict) -> None:
    """Moves the folder of a published show from work/. Never raises an error, since the show is published either way."""
    if not run.store.originals or not files.is_folder(run.store.work / job["id"]):  # the run was interrupted after the move
        return
    try:
        check_folder(run)
        _keep(run, job)
    except Exception as problem:
        log.exception("The original of %s was not kept", job["id"])
        run.alert(
            f"original-{job['id']}",
            f"The uploaded original of \"{job['record']['name']}\" could not be kept: {problem}\n"
            f"The show is published, but it cannot be published again from the server.\nID: {job['id']}",
        )


def _keep(run: Run, job: dict) -> None:
    show, upload = run.store.load(run.store.done, job["id"]), job["id"]
    earlier = run.store.load(run.store.originals, upload)
    number = earlier["number"] if earlier else 1 + max((original["number"] for original in _all(run)), default=0)
    run.store.save(run.store.originals, {
        "id": upload, "number": number, "published": show["published"], "length": show["cut"]["length"], "record": show["record"],
    })
    files.move(run.store.work / upload, run.store.originals / upload)


def _all(run: Run) -> list[dict]:
    """All records, the show that was published first comes first."""
    found = [run.store.load(run.store.originals, upload) for upload in run.store.uploads(run.store.originals)]
    return sorted(filter(None, found), key=lambda original: original["published"])


def listed(run: Run) -> list[dict]:
    """The originals whose audio is there, with the record of the show as it is now: with later corrections and its places."""
    found = []
    for original in _all(run):
        record = (run.store.load(run.store.done, original["id"]) or original)["record"]
        if files.is_file(run.store.originals / original["id"] / f"audio.{record['ext']}"):
            found.append({**original, "record": record})
    return found


def clean(run: Run) -> None:
    """Removes originals after KEEP_ORIGINALS_DAYS, and the oldest ones earlier while space is short."""
    if not run.store.originals:
        return
    try:
        check_folder(run)
    except Rejected as problem:
        run.alert("originals", f"Uploaded originals cannot be kept: {problem}. Please look at KEEP_ORIGINALS_DIR.")
        return
    run.solved("originals")
    for original in _all(run):
        if time_of(original["published"]) + timedelta(days=run.settings.keep_originals_days) < run.now():
            reason = f"it was kept for {run.settings.keep_originals_days} days"
        elif shutil.disk_usage(run.store.originals).free < run.settings.keep_originals_free_gb * GB:
            reason = f"less than {run.settings.keep_originals_free_gb:g} GB are free"
        else:
            continue
        files.remove_folder(run.store.originals / original["id"])
        run.store.remove(run.store.originals, original["id"])
        log.info("%s: the original was removed, %s", original["id"], reason)
