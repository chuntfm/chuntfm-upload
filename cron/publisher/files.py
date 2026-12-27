"""File access. Reads only regular files, never follows links, and writes files in one step."""

import json
import os
import shutil
import stat
from contextlib import contextmanager
from pathlib import Path

MAX_JSON = 2_000_000


class Rejected(Exception):
    """A file or its content is not as expected."""


@contextmanager
def opened_folder(path: Path):
    """A folder that is not a link, as a file descriptor."""
    try:
        folder = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise
    except OSError:
        raise Rejected("not a folder that can be read") from None
    try:
        yield folder
    finally:
        os.close(folder)


def open_file(path, folder: int | None = None):
    """Opens a regular file for reading. folder is the descriptor that a relative path belongs to."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except FileNotFoundError:
        raise
    except OSError:
        raise Rejected("not a file that can be read") from None
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise Rejected("not a regular file")
    return os.fdopen(descriptor, "rb")


def _no_constant(name: str):
    raise ValueError(name)


def read_json(path, folder: int | None = None):
    """Raises FileNotFoundError if there is no such file, and Rejected if it is not as expected."""
    with open_file(path, folder) as file:
        content = file.read(MAX_JSON + 1)
    if len(content) > MAX_JSON:
        raise Rejected("too large")
    try:
        return json.loads(content.decode("utf-8"), parse_constant=_no_constant)
    except (ValueError, RecursionError):
        raise Rejected("not valid JSON") from None


def write(path: Path, content: bytes, mode: int) -> None:
    """Writes a temporary file next to the target and renames it."""
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.unlink(missing_ok=True)
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(descriptor, "wb") as file:
        os.fchmod(descriptor, mode)
        file.write(content)
        file.flush()
        os.fsync(descriptor)
    os.replace(temporary, path)


def write_json(path: Path, content, mode: int = 0o600) -> None:
    write(path, json.dumps(content, ensure_ascii=False, allow_nan=False, indent=1).encode("utf-8"), mode)


def copy(source: Path, target: Path, mode: int) -> int:
    """Copies a regular file to a new one. Returns the size."""
    with open_file(source) as file:
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
        with os.fdopen(descriptor, "wb") as copied:
            os.fchmod(descriptor, mode)
            shutil.copyfileobj(file, copied, 1 << 20)
            copied.flush()
            os.fsync(descriptor)
            return copied.tell()


def move(source: Path, target: Path) -> None:
    os.rename(source, target)


def remove(path: Path) -> None:
    """Removes a file or a link. Nothing happens if there is none."""
    path.unlink(missing_ok=True)


def remove_folder(path: Path) -> None:
    """Removes a folder with its content. A link or a file in its place is removed itself."""
    if is_folder(path):
        shutil.rmtree(path)
    else:
        remove(path)


def is_folder(path: Path) -> bool:
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except FileNotFoundError:
        return False


def is_file(path: Path) -> bool:
    """Whether there is a regular file. A link is none."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except FileNotFoundError:
        return False


def names(path: Path) -> list[str]:
    """The names in a folder. Temporary files are left out."""
    return sorted(name for name in os.listdir(path) if not name.endswith(".tmp"))
