"""The handover to the restream archive, used while ARCHIVE_HANDOVER is on.

A nightly job of another user downloads every show of the Mixcloud account that is not in ARCHIVE_LIST and builds the
playlist of the restream. This module places a version without jingles in the same folder under the same name, adds the
line to the list, and writes ADDITIONAL_PLAYLIST with the shows that are not on Mixcloud. A show that the host does not
want in the archive only gets the line. Files of the archive are removed only by publisher/deletions.py.
"""

import os
import re
import shutil
from pathlib import Path
from urllib.parse import unquote

from publisher import audio, files, records
from publisher.files import Rejected
from publisher.records import text_of
from publisher.run import SHARED, Quiet, Run
from publisher.settings import GB

TEMPORARY = ".chuntfm-upload-"
PUBLIC = 0o644


# Jingles

def mirror_jingles(run: Run) -> None:
    """Copies the station's jingles to jingles/, where the API reads them. The folder is empty while the handover is off."""
    target = run.folder / "jingles"
    wanted = {path.name: path for path in audio.jingles(run.settings.jingles_dir).values()} if run.settings.archive_handover else {}
    for name in os.listdir(target):
        if name not in wanted or not files.is_file(target / name):
            files.remove_folder(target / name)
    for name, source in wanted.items():
        times = os.lstat(source)
        if files.is_file(target / name):
            known = os.lstat(target / name)
            if (known.st_size, known.st_mtime_ns) == (times.st_size, times.st_mtime_ns):
                continue
        temporary = target / f"{name}.tmp"
        files.copy(source, temporary, SHARED)
        os.utime(temporary, ns=(times.st_atime_ns, times.st_mtime_ns), follow_symlinks=False)
        os.replace(temporary, target / name)


# Names

def _entry(key: str) -> str:
    """The name of a show in the nightly job: <user>_<slug>, with the slug decoded."""
    user, slug = key[1:-1].split("/")
    slug = unquote(slug)
    if not slug or slug.startswith(".") or "/" in slug or records.CONTROL.search(slug):
        raise Rejected("the address of the show on Mixcloud cannot be used as a file name")
    return f"{user}_{slug}"


def file_name(show: dict) -> str:
    """The name of the archive file of a show in done/. A show without a Mixcloud key is named by its ID."""
    key = show["record"]["mixcloud_key"]
    return f"{_entry(key)}.mp3" if key else f"chuntfm-upload_{show['id']}.mp3"


# Archiving

def remove_leftovers(run: Run) -> None:
    """Removes the temporary files of interrupted runs."""
    if run.settings.archive_handover and os.path.isdir(run.settings.archive_dir):
        for name in os.listdir(run.settings.archive_dir):
            if re.fullmatch(re.escape(TEMPORARY) + records.ID.pattern, name):
                files.remove(run.settings.archive_dir / name)


def place(run: Run, show: dict, source: Path) -> None:
    """Places the audio of a show in the archive and notes it in the list. Safe to repeat. Changes only show, in memory."""
    run.check_night()
    folder, name = run.settings.archive_dir, file_name(show)
    if shutil.disk_usage(folder).free <= os.lstat(source).st_size:
        raise Rejected("there is not enough free space in the archive")
    temporary = folder / f"{TEMPORARY}{show['id']}"
    files.remove(temporary)
    try:
        size = files.copy(source, temporary, PUBLIC)
        run.check_night()
        os.replace(temporary, folder / name)
    except (OSError, Quiet):
        files.remove(temporary)
        raise
    if show["record"]["mixcloud_key"]:
        _add_line(run.settings.archive_list, _line(show))
    _release(run, show["id"], name)
    show["record"].update(places=[*show["record"]["places"], "archive"], archive_file=name, attention=None)
    show["archive_size"] = size


def keep_out(run: Run, show: dict) -> None:
    """Notes a show in the list without placing a file, so that the nightly job does not download it. Safe to repeat.

    Also in the night window: the nightly job reads the list once at its start and only appends to it.
    """
    if not run.settings.archive_handover:
        raise Rejected("this system does not manage the archive")
    _add_line(run.settings.archive_list, _line(show))


def is_placed(run: Run, show: dict) -> bool:
    """Whether the file of a show is there, for example from an interrupted run."""
    return os.path.lexists(run.settings.archive_dir / file_name(show))


def _line(show: dict) -> bytes:
    return f"mixcloud {_entry(show['record']['mixcloud_key'])}".encode()


def _add_line(path: Path, line: bytes) -> None:
    """Appends a line to an existing file, unless it is there. Never rewrites the file."""
    with files.open_file(path) as file:
        content = file.read()
    if line in content.split(b"\n"):
        return
    added = (b"\n" if content and not content.endswith(b"\n") else b"") + line + b"\n"
    descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW)
    try:
        if os.write(descriptor, added) != len(added):
            raise OSError("the line was not written completely")
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _release(run: Run, upload: str, name: str) -> None:
    """An earlier show whose archive file was just replaced is not in the archive any more."""
    for other in run.store.published():
        record = other["record"]
        if other["id"] != upload and record["archive_file"] == name and "archive" in record["places"]:
            leave(run, other)
            run.store.save(run.store.done, other)
            run.write_status(record)


def leave(run: Run, show: dict, **notes) -> None:
    """Notes in the record of a show that it is not in the archive any more."""
    left = [place for place in show["record"]["places"] if place != "archive"]
    run.change(show["record"], "published" if left else "deleted", places=left, archive_file=None, **notes)
    show.pop("archive_size", None)


def check_space(run: Run) -> None:
    """At most one alert a day."""
    if shutil.disk_usage(run.settings.archive_dir).free < run.settings.archive_alert_gb * GB:
        run.alert(f"archive-space-{text_of(run.now())[:10]}", f"Less than {run.settings.archive_alert_gb:g} GB are free in the restream archive.")


def check_files(run: Run) -> None:
    """Compares the files with the records of the shows. Changes nothing."""
    if not os.path.isdir(run.settings.archive_dir) or not any(os.scandir(run.settings.archive_dir)):
        raise FileNotFoundError("ARCHIVE_DIR")  # an empty folder is a disk that is not mounted, one alert instead of one per show
    shows = run.store.published()
    owned = {show["record"]["archive_file"] for show in shows}
    for show in shows:
        run.guard(f"check-{show['id']}", _check_file, run, show, owned)


def _check_file(run: Run, show: dict, owned: set[str]) -> None:
    record, upload = show["record"], show["id"]
    if record["archive_file"]:
        path, known = run.settings.archive_dir / record["archive_file"], show.get("archive_size")
        size = os.lstat(path).st_size if files.is_file(path) else None
        if size is not None and known in (None, size):
            return run.solved(f"archive-changed-{upload}")
        before = "unknown" if known is None else f"{known:,} bytes"
        if size is None:
            what = f"is missing in the restream archive.\nSize before: {before}. Size now: no file.\nIf nobody removed it on purpose, please put it back"
        else:
            what = (
                f"has another file in the restream archive than the one that was placed there.\nSize before: {before}. Size now: {size:,} bytes.\n"
                "It may be the version from Mixcloud, with jingles. Please listen to it and replace it if needed"
            )
        return run.alert(f"archive-changed-{upload}", f"\"{record['name']}\" {what}: {record['archive_file']}\nID: {upload}")
    if records.targets_of(record) == records.ONLY_MIXCLOUD:
        if record["state"] != "published":
            return run.solved(f"archive-older-{upload}")
        try:
            name = file_name(show)
        except Rejected:
            return None  # no file can have this name
        is_there = files.is_file(run.settings.archive_dir / name)
        if is_there and name in owned and not run.store.has_successor(show):
            run.alert(
                f"archive-older-{upload}",
                f"\"{record['name']}\" was uploaded again for Mixcloud only. The restream still plays an older version from its archive: {name}\n"
                f"To take it out, the host can ask to delete the older show from the restream.\nID: {upload}",
            )
        else:
            run.solved(f"archive-older-{upload}")
        if name in owned or not is_there:
            return run.solved(f"archive-unwanted-{upload}")
        run.alert(
            f"archive-unwanted-{upload}",
            f"\"{record['name']}\" is in the restream archive, but the host wanted it on Mixcloud only.\n"
            f"The nightly job probably downloaded it. Please remove this file from the archive: {name}\nID: {upload}",
        )
    return None


# Additional playlist

def update_playlist(run: Run) -> None:
    if run.settings.archive_handover:
        run.guard("playlist", _write_playlist, run)


def _write_playlist(run: Run) -> None:
    """Writes the shows that are in the archive but not on Mixcloud, in order of their IDs.

    The nightly job adds the text right after a marker, so it starts with an empty line and has no header.
    """
    text = "\n"
    for show in run.store.published():
        record = show["record"]
        if "archive" in record["places"] and "mixcloud" not in record["places"] and record["archive_file"]:
            text += f"\n#EXTINF:{record['length']},{record['name']},null,null\n{run.settings.archive_dir / record['archive_file']}\n\n"
    files.write(run.settings.additional_playlist, text.encode("utf-8"), PUBLIC)
