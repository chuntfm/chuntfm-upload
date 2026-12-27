"""The state folder on the web host: key file, admin file, counters, notes of check.py and the log of admin actions."""

import fcntl
import json
import os
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from station.times import text_of


class State:
    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if folder.stat().st_mode & 0o077:
            raise SystemExit("Only the owner may have access to the state folder (mode 700).")

    @contextmanager
    def lock(self):
        """Keeps the API, keys.py and check.py from writing at the same time."""
        with open(self._open("lock", os.O_RDWR | os.O_CREAT), "r+") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            yield

    def _open(self, name: str, flags: int) -> int:
        return os.open(self.folder / name, flags | os.O_NOFOLLOW, 0o600)

    def read(self, name: str) -> str:
        """Returns the content of a file, or an empty text if it does not exist yet."""
        try:
            return (self.folder / name).read_text(encoding="utf-8")
        except FileNotFoundError:
            return ""

    def write(self, name: str, text: str) -> None:
        """Replaces a file in one step. The caller holds the lock."""
        temporary = f"{name}.tmp"
        with open(self._open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC), "w", encoding="utf-8") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.rename(self.folder / temporary, self.folder / name)

    # Counters

    def _counters(self) -> dict:
        return json.loads(self.read("counters.json") or '{"last_request": 0, "mail_day": "", "mails": 0}')

    def next_request_number(self, highest: int) -> int:
        """Returns a number above all earlier ones and above the highest one in the upload folder."""
        with self.lock():
            counters = self._counters()
            counters["last_request"] = max(counters["last_request"], highest) + 1
            self.write("counters.json", json.dumps(counters))
            return counters["last_request"]

    def mails_sent(self, now: datetime) -> int:
        counters = self._counters()
        return counters["mails"] if counters["mail_day"] == now.date().isoformat() else 0

    def count_mail(self, now: datetime, limit: int) -> bool:
        """Counts one mail for the UTC day. Returns False if the limit is reached."""
        with self.lock():
            sent = self.mails_sent(now)
            if sent >= limit:
                return False
            self.write("counters.json", json.dumps({**self._counters(), "mail_day": now.date().isoformat(), "mails": sent + 1}))
            return True

    # Log

    def log(self, now: datetime, action: str) -> None:
        with open(self._open("admin.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND), "a", encoding="utf-8") as file:
            file.write(f"{text_of(now)} {action}\n")
