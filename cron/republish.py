"""Lists the kept originals, or puts one of them back into queue/ with a new cut. The next run of process.py publishes it.

    python3 republish.py
    python3 republish.py 3 --start 0:05:00 --end 1:02:30

It runs as the user of the cron job, sends nothing to Mixcloud and publishes nothing itself.
"""

import argparse
import fcntl
import math
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

from process import check_folders
from publisher import files, originals, records
from publisher.records import text_of, time_of
from publisher.run import SHARED, Run
from publisher.settings import Settings, load
from publisher.shows import TOLERANCE

PLACES = {"mixcloud": "on Mixcloud", "archive": "in the restream archive"}


def seconds_of(text: str) -> float:
    """1:02:30 or 2:30, also with a part of a second."""
    found = re.fullmatch(r"(?:(\d{1,3}):)?([0-5]?\d):([0-5]?\d(?:\.\d{1,3})?)", text, re.ASCII)
    if not found:
        raise SystemExit(f"Stopped: {text} is not a time like 1:02:30.")
    hours, minutes, seconds = found.groups()
    return int(hours or 0) * 3600 + int(minutes) * 60 + float(seconds)


def time_text(seconds: float) -> str:
    return f"{int(seconds) // 3600}:{int(seconds) // 60 % 60:02}:{int(seconds) % 60:02}"


def show_list(run: Run) -> None:
    found = originals.listed(run)
    if not found:
        print("No originals are kept at the moment.")
    for original in found:
        record, published = original["record"], time_of(original["published"])
        left = max(0, math.ceil((published + timedelta(days=run.settings.keep_originals_days) - run.now()) / timedelta(days=1)))
        print(
            f"{original['number']}: \"{record['name']}\" by {record['host']}, published {published:%Y-%m-%d %H:%M} UTC, "
            f"length {time_text(original['length'])}, {left} {'day' if left == 1 else 'days'} left"
        )


def choose(run: Run, wanted: str) -> dict:
    """Finds an original by its number or by the name of the show."""
    found = originals.listed(run)
    chosen = [original for original in found if str(original["number"]) == wanted]
    chosen = chosen or [original for original in found if original["record"]["name"] == wanted]
    if not chosen:
        raise SystemExit(f"Stopped: no original \"{wanted}\" is kept. It may have been removed already.")
    if len(chosen) > 1:
        raise SystemExit(f"Stopped: {len(chosen)} originals have this name. Give the number from the list.")
    return chosen[0]


def check_cut(settings: Settings, length: float, start: float | None, end: float | None) -> None:
    first, last = start or 0, length if end is None else end
    if max(first, last) > length + TOLERANCE:
        raise SystemExit(f"Stopped: the cut is not inside the file. The file is {time_text(length)} long.")
    if first >= last:
        raise SystemExit("Stopped: the end of the cut has to be after its start.")
    if last - first < settings.min_seconds - TOLERANCE:
        raise SystemExit(f"Stopped: the show is too short. At least {settings.min_seconds:g} seconds are needed after cutting.")
    if last - first > settings.max_hours * 3600 + TOLERANCE:
        raise SystemExit(f"Stopped: the show is too long. At most {settings.max_hours:g} hours are possible.")


def queue(run: Run, original: dict, start: float | None, end: float | None) -> dict:
    """Moves an original to queue/ as a new show and returns its record."""
    if places := original["record"]["places"]:
        where = " and ".join(PLACES[place] for place in places)
        raise SystemExit(f"Stopped: this show is still {where}. It has to be deleted first, with a delete request of the host.")
    check_cut(run.settings, original["length"], start, end)
    upload, now = secrets.token_hex(16), text_of(run.now())
    record = records.read_record({
        **original["record"], "id": upload, "reference": None, "created": now, "finished": now, "queued": now, "since": now, "state": "waiting",
        "edit": {**original["record"]["edit"], "start": start, "end": end},
    })
    records.clear_results(record)
    files.write_json(run.store.originals / original["id"] / "meta.json", record, SHARED)
    files.move(run.store.originals / original["id"], run.folder / "queue" / upload)
    run.write_status(record)
    run.store.remove(run.store.originals, original["id"])
    return record


def main(arguments: list[str] | None = None, settings: Settings | None = None, clock=lambda: datetime.now(timezone.utc)) -> None:
    parser = argparse.ArgumentParser(description="Lists the kept originals, or puts one back into the queue. The next run publishes it.")
    parser.add_argument("original", nargs="?", help="number from the list, or name of the show")
    parser.add_argument("--start", type=seconds_of, help="where the show starts in the file, like 0:05:00")
    parser.add_argument("--end", type=seconds_of, help="where the show ends in the file, like 1:02:30")
    chosen = parser.parse_args(arguments)
    settings = settings or load()
    if not settings.keep_originals_dir:
        raise SystemExit("Stopped: no originals are kept, KEEP_ORIGINALS_DIR is not set.")
    if os.geteuid() != os.stat(settings.state_dir).st_uid:
        raise SystemExit("Stopped: run this as the user of the cron job.")
    os.umask(0o007)
    check_folders(settings)
    if not files.is_folder(settings.keep_originals_dir):
        raise SystemExit("Stopped: the folder KEEP_ORIGINALS_DIR does not exist.")
    run = Run(settings, clock)
    if chosen.original is None:
        if chosen.start is not None or chosen.end is not None:
            raise SystemExit("Stopped: give the number of an original from the list.")
        return show_list(run)
    with open(settings.state_dir / "run.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Stopped: the cron job is running right now. Try again in a few minutes.") from None
        original = choose(run, chosen.original)
        record = queue(run, original, chosen.start, chosen.end)
    start, end = chosen.start or 0, original["length"] if chosen.end is None else chosen.end
    print(
        f"Queued: \"{record['name']}\" by {record['host']}, from {time_text(start)} to {time_text(end)} of {time_text(original['length'])}. "
        "The next run publishes it."
    )


if __name__ == "__main__":
    main()
