"""One run of the cron job: carries out decisions and withdrawals, corrects published shows, and publishes the shows that wait in queue/."""

import fcntl
import logging
import os
import sys
import time
from datetime import datetime, timezone

from publisher import archive, corrections, decisions, files, shows
from publisher.mixcloud import RateLimited, Unavailable
from publisher.records import text_of
from publisher.run import SHARED, Run
from publisher.settings import Settings, load

log = logging.getLogger("cron")
FOLDERS = ("incoming", "queue", "status", "revoked", "jingles", "alerts", "requests", "decisions")


def check_folders(settings: Settings) -> None:
    """All folders exist, and shows can be moved between them in one step."""
    folders = [settings.upload_dir / name for name in FOLDERS] + [settings.work_dir, settings.failed_dir, settings.done_dir]
    if missing := [str(path) for path in [*folders, settings.state_dir] if not files.is_folder(path)]:
        raise SystemExit(f"Folders that are missing: {', '.join(missing)}")
    if len({os.stat(path).st_dev for path in folders}) > 1:
        raise SystemExit("The upload folder, WORK_DIR, FAILED_DIR and DONE_DIR have to be on one file system.")


def is_right_account(run: Run) -> bool:
    """Without a clear answer nothing is done."""
    try:
        account = run.mixcloud.account()
    except RateLimited:
        log.warning("Mixcloud's rate limit is reached. Nothing was done.")
        return False
    except Unavailable as problem:
        run.alert("mixcloud", f"Mixcloud did not say which account the token belongs to: {problem}. Nothing is processed until it does.")
        return False
    run.solved("mixcloud")
    if account is None or account.casefold() != run.settings.mixcloud_user.casefold():
        run.alert("account", "The Mixcloud token belongs to another account than the one in the settings. Nothing is processed.")
        return False
    run.solved("account")
    return True


def process(run: Run) -> bool:
    """Returns False if the account could not be confirmed. Then nothing was changed."""
    if not is_right_account(run):
        return False
    run.guard("jingles", archive.mirror_jingles, run)
    run.guard("archive", archive.remove_leftovers, run)
    for job in shows.unfinished(run):
        run.guard(job["id"], shows.advance, run, job)
    decisions.read_all(run)
    approved = decisions.carry_out(run)
    decisions.handle_requests(run)
    for upload in approved:
        if job := run.store.load(run.store.work, upload):
            run.guard(upload, shows.advance, run, job)
    corrections.carry_out(run)
    for upload in shows.waiting(run):
        run.guard(upload, shows.take, run, upload)
    shows.clean_incoming(run)
    shows.clean_failed(run)
    archive.update_playlist(run)
    status = {"last_run": text_of(run.now()), "manages_archive": run.settings.archive_handover}
    files.write_json(run.folder / "status" / "cron.json", status, SHARED)
    return True


def main(settings: Settings | None = None, clock=lambda: datetime.now(timezone.utc), pause=time.sleep) -> int:
    settings = settings or load()
    os.umask(0o007)
    check_folders(settings)
    with open(settings.state_dir / "run.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log.info("Another run is still active.")
            return 0
        return 0 if process(Run(settings, clock, pause)) else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    sys.exit(main())
