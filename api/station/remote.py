"""The upload folder on the second server, reached over SFTP. No other module opens a connection."""

import asyncio
import json
import logging
import stat
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

import asyncssh

from station.errors import unavailable
from station.settings import Settings

log = logging.getLogger("station")
CONNECT_SECONDS = 10
ANSWER_SECONDS = 20
PAUSE_SECONDS = 2  # after a failed connection, other requests fail at once instead of waiting too
MAX_JSON = 2_000_000
LOST = (asyncssh.SFTPConnectionLost, asyncssh.SFTPNoConnection)


class Missing(Exception):
    """The file or folder does not exist."""


class Refused(Exception):
    """Something in the upload folder is not a regular file of the expected size."""


@dataclass(frozen=True)
class Entry:
    name: str
    kind: str  # "file", "folder" or "other", which includes symbolic links
    size: int
    changed: int = 0  # seconds since 1970


def _entry(name: str, attrs: asyncssh.SFTPAttrs) -> Entry:
    mode = attrs.permissions or 0
    kind = "file" if stat.S_ISREG(mode) else "folder" if stat.S_ISDIR(mode) else "other"
    return Entry(name, kind, attrs.size or 0, attrs.mtime or 0)


class Remote:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.connecting = asyncio.Lock()
        self.connection: asyncssh.SSHClientConnection | None = None
        self.client: asyncssh.SFTPClient | None = None
        self.failed_at = -PAUSE_SECONDS

    async def _connect(self) -> asyncssh.SFTPClient:
        async with self.connecting:
            if self.connection and not self.connection.is_closed():
                return self.client
            if time.monotonic() - self.failed_at < PAUSE_SECONDS:
                raise unavailable()
            settings = self.settings
            try:
                async with asyncio.timeout(CONNECT_SECONDS):
                    self.connection = await asyncssh.connect(
                        settings.sftp_host, settings.sftp_port, username=settings.sftp_user, config=None,
                        known_hosts=str(settings.sftp_known_hosts), client_keys=[str(settings.sftp_key_file)],
                        agent_path=None, preferred_auth="publickey", keepalive_interval=15,
                    )
                    self.client = await self.connection.start_sftp_client()
            except Exception:
                self.failed_at = time.monotonic()
                self._drop()
                raise
            return self.client

    def _drop(self) -> None:
        if self.connection:
            self.connection.abort()
        self.connection = self.client = None

    async def close(self) -> None:
        self._drop()

    @asynccontextmanager
    async def _sftp(self) -> AsyncIterator[asyncssh.SFTPClient]:
        """Gives the client of the shared connection. After a lost connection the next request opens a new one."""
        try:
            yield await self._connect()
        except asyncssh.SFTPNoSuchFile:
            raise Missing from None
        except (asyncssh.Error, OSError, TimeoutError) as error:
            log.warning("The upload folder does not answer as expected: %s", type(error).__name__)
            if isinstance(error, LOST) or not isinstance(error, asyncssh.SFTPError):
                self._drop()
            raise unavailable() from None

    # Reading

    async def entries(self, folder: str) -> list[Entry]:
        async with self._sftp() as sftp, asyncio.timeout(ANSWER_SECONDS):
            names = await sftp.readdir(folder)
        return [_entry(entry.filename, entry.attrs) for entry in names if entry.filename not in (".", "..")]

    async def listing(self, folder: str) -> list[Entry]:
        """The entries of a folder that always exists."""
        try:
            return await self.entries(folder)
        except Missing:
            log.warning("A folder is missing in the upload folder")
            raise unavailable() from None

    async def entry(self, path: str) -> Entry:
        """Describes the path itself. Symbolic links are not followed."""
        async with self._sftp() as sftp, asyncio.timeout(ANSWER_SECONDS):
            return _entry(path.rsplit("/", 1)[-1], await sftp.lstat(path))

    async def read(self, path: str, limit: int = MAX_JSON) -> bytes:
        """Reads a small regular file."""
        entry = await self.entry(path)
        if entry.kind != "file" or entry.size > limit:
            raise Refused
        async with self._sftp() as sftp, asyncio.timeout(ANSWER_SECONDS):
            async with sftp.open(path, "rb") as file:
                return await file.read(limit)

    async def free_bytes(self) -> int:
        async with self._sftp() as sftp, asyncio.timeout(ANSWER_SECONDS):
            answer = await sftp.statvfs("/")
        return answer.bavail * answer.frsize

    # Writing

    async def make_folder(self, path: str) -> None:
        async with self._sftp() as sftp, asyncio.timeout(ANSWER_SECONDS):
            await sftp.mkdir(path)

    async def rename(self, source: str, target: str) -> None:
        async with self._sftp() as sftp, asyncio.timeout(ANSWER_SECONDS):
            await sftp.posix_rename(source, target)

    async def remove(self, path: str) -> None:
        """Removes a file, or a symbolic link itself. Nothing happens if there is none."""
        try:
            async with self._sftp() as sftp, asyncio.timeout(ANSWER_SECONDS):
                await sftp.remove(path)
        except Missing:
            pass

    async def remove_folder(self, path: str) -> None:
        """Removes a folder with the files in it. Nothing happens if there is none."""
        try:
            for entry in await self.entries(path):
                await self.remove(f"{path}/{entry.name}")
            async with self._sftp() as sftp, asyncio.timeout(ANSWER_SECONDS):
                await sftp.rmdir(path)
        except Missing:
            pass

    async def create(self, path: str, content: bytes = b"") -> None:
        """Writes a new file. An earlier file or link of this name is removed, never written through."""
        await self.remove(path)
        async with self._sftp() as sftp, asyncio.timeout(ANSWER_SECONDS):
            async with sftp.open(path, "xb") as file:
                await file.write(content)

    async def write_json(self, path: str, content: dict) -> None:
        """Replaces a file in one step, so that nobody reads half of it."""
        await self.create(f"{path}.tmp", json.dumps(content, ensure_ascii=False, indent=1).encode())
        await self.rename(f"{path}.tmp", path)

    @asynccontextmanager
    async def writer(self, path: str) -> AsyncIterator["Writer"]:
        """Opens an existing regular file for writing at any position."""
        if (await self.entry(path)).kind != "file":
            raise Refused
        async with self._sftp() as sftp:
            async with asyncio.timeout(ANSWER_SECONDS):
                file = await sftp.open(path, "r+b", block_size=0)
            try:
                yield Writer(file)
            finally:
                async with asyncio.timeout(ANSWER_SECONDS):
                    await file.close()


class Writer:
    """Writes one block after the other. After a lost connection the file therefore never has a hole."""

    def __init__(self, file: asyncssh.SFTPClientFile):
        self.file = file

    async def write(self, block: bytes, position: int) -> None:
        async with asyncio.timeout(ANSWER_SECONDS):
            await self.file.write(block, position)
