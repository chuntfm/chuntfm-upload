"""The daily check: compares the shows on Mixcloud and in the archive with the own records, looks at the free space, and cleans up.

It only reads from Mixcloud and removes nothing there or in the archive.
"""

import fcntl
import logging
import os
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone

from process import check_folders, is_right_account
from publisher import archive, shows
from publisher.mixcloud import RateLimited, Unavailable
from publisher.records import text_of
from publisher.run import Run
from publisher.settings import GB, Settings, load

log = logging.getLogger("cron")
WAIT = timedelta(minutes=15)  # how long the check waits for a run of process.py
TRY_EVERY = 10  # seconds
MOST_NAMES, MOST_BYTES = 20, 3000  # of the names in one alert


# The list of the account

def fetch_list(run: Run) -> dict[str, str] | None:
    """Key and name of all shows on Mixcloud, or None if the list is not complete."""
    if not is_right_account(run):
        if not {"account", "mixcloud"} & run.store.alerts().keys():  # otherwise the station knows the reason
            _incomplete(run, "Mixcloud's rate limit is reached")
        return None
    if _is_limited(run):
        return _incomplete(run, "Mixcloud's rate limit is reached")
    try:
        listed = run.mixcloud.all_shows()
    except RateLimited as limit:
        run.store.limit(limit.until)
        return _incomplete(run, "Mixcloud's rate limit is reached")
    except Unavailable as problem:
        return _incomplete(run, str(problem))
    run.solved("list-incomplete")
    return listed


def _incomplete(run: Run, problem: str) -> None:
    run.alert(
        "list-incomplete",
        f"The list of all shows on Mixcloud could not be read completely: {problem}.\n"
        "Until it can, nobody notices if a show disappears there. It is tried again every day.",
    )


def _is_limited(run: Run) -> bool:
    until = run.store.limited_until()
    return bool(until and run.now() < until)


def compare(run: Run, listed: dict[str, str]) -> None:
    """Reports the shows that disappeared since the last complete list, then stores the new one."""
    records = [show["record"] for show in run.store.published()]
    there = {record["mixcloud_key"] for record in records if "mixcloud" in record["places"]}
    removed = {record["mixcloud_key"] for record in records} - there  # deleted after an approval, or reported before
    earlier = run.store.listed() or {}
    if gone := [name for key, name in earlier.items() if key not in listed and key not in removed]:
        key = f"gone-{text_of(run.now())[:10]}"
        if key in run.store.alerts():
            return  # the check of tomorrow compares with the old list and reports them
        run.alert(key, _gone_text(gone))
    run.store.save_listed(listed)


def _gone_text(gone: list[str]) -> str:
    named = []
    for name in gone[:MOST_NAMES]:
        named.append(f"\"{name}\"")
        if len("\n".join(named).encode()) > MOST_BYTES:
            named.pop()
            break
    if len(named) < len(gone):
        named.append(f"and {len(gone) - len(named)} more")
    what = "1 show has" if len(gone) == 1 else f"{len(gone)} shows have"
    return "\n".join([
        f"{what} disappeared from Mixcloud since the last daily check:", *named,
        "If nobody removed them on purpose, please look at the Mixcloud account.",
    ])


# The second look at the own shows

def look_again(run: Run, listed: dict[str, str]) -> None:
    """Marks the own shows that are not on Mixcloud any more.

    A show with an open deletion request is left to the delete path, and one in work/ to process.py, which still needs its audio.
    """
    asked = {request["upload"] for request in run.requests() if request["kind"] == "deletion"}
    for show in run.store.published():
        record = show["record"]
        if "mixcloud" not in record["places"] or record["mixcloud_key"] in listed:
            continue
        if show["id"] in asked or run.store.load(run.store.work, show["id"]):
            continue
        if _is_limited(run):
            break
        run.guard(f"look-{show['id']}", _look_at, run, show)
    archive.update_playlist(run)


def _look_at(run: Run, show: dict) -> None:
    record = show["record"]
    try:
        if run.mixcloud.show(record["mixcloud_key"]) is not None:
            return
    except RateLimited as limit:
        return run.store.limit(limit.until)
    except (Unavailable, ValueError) as problem:  # ValueError: a show of another account
        log.warning("%s is not in the list, and Mixcloud does not say whether it exists: %s", show["id"], problem)
        return
    left = [place for place in record["places"] if place != "mixcloud"]
    where = "It stays in the restream archive." if left else "It is not in the restream archive either."
    run.alert(
        f"gone-show-{show['id']}",
        f"\"{record['name']}\" is no longer on Mixcloud. Somebody removed it there, or Mixcloud did.\n{where}\n"
        f"Nothing was deleted or sent again. If the show should be on Mixcloud, the host has to upload it again.\nID: {show['id']}",
    )
    run.change(record, "published" if left else "deleted", places=left, url=None, notice="mixcloud_gone")
    run.write_status(record)
    run.store.save(run.store.done, show)


# Free space

def check_space(run: Run) -> None:
    """At most one alert a day."""
    free = min(shutil.disk_usage(folder).free for folder in (run.folder, run.settings.work_dir))
    if free < run.settings.space_alert_gb * GB:
        run.alert(
            f"space-{text_of(run.now())[:10]}",
            f"Less than {run.settings.space_alert_gb:g} GB are free on the disk for uploads. Without space, new shows cannot be published. "
            "Please free some space.",
        )


def check(run: Run) -> bool:
    """Returns False if the list of shows was not complete."""
    listed = run.guard("daily-list", fetch_list, run)
    if listed is not None:
        run.guard("daily-comparison", compare, run, listed)
        run.guard("daily-shows", look_again, run, listed)
    if run.settings.archive_handover:
        run.guard("archive-files", archive.check_files, run)
        run.guard("archive-space", archive.check_space, run)
    run.guard("space", check_space, run)
    run.guard("clean-incoming", shows.clean_incoming, run)
    run.guard("clean-failed", shows.clean_failed, run)
    if listed is not None:
        run.note_time("last_check")
    return listed is not None


def main(settings: Settings | None = None, clock=lambda: datetime.now(timezone.utc), pause=time.sleep) -> int:
    settings = settings or load()
    os.umask(0o007)
    check_folders(settings)
    run, end = Run(settings, clock, pause), clock() + WAIT
    with open(settings.state_dir / "run.lock", "w") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if clock() >= end:
                    run.write_alert(
                        "daily-check",
                        "The daily check did not run, because another run took longer than 15 minutes. It is tried again tomorrow. "
                        "If this message comes back, please look at the log of the cron job.",
                    )
                    return 1
                pause(TRY_EVERY)
        return 0 if check(run) else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    sys.exit(main())
