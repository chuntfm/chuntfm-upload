"""The hosts and their keys. The key file holds one host per line, as JSON."""

import hmac
import json
import re
import secrets
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace

from station.state import State

FILE = "keys.txt"
KEY = re.compile(r"[A-Za-z0-9_-]{22,64}")
MAIL = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._+-]{0,63}@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
MAX_NAME = 100


class NameTaken(Exception):
    pass


class UnknownHost(Exception):
    pass


@dataclass(frozen=True)
class Host:
    name: str
    key: str | None  # None after the link was revoked
    key_ids: tuple[str, ...]  # the current key first, then the earlier ones of the same person
    link_date: str
    mail: str | None
    needs_approval: bool

    @property
    def revoked(self) -> bool:
        return self.key is None


def clean_name(text: str) -> str | None:
    """Returns the name with single spaces, or None if it cannot be used."""
    name = " ".join(text.split())
    return name if 0 < len(name) <= MAX_NAME and not CONTROL.search(name) else None


def is_mail(text: str) -> bool:
    return len(text) <= 254 and ".." not in text and bool(MAIL.fullmatch(text))


class Hosts:
    def __init__(self, state: State):
        self.state = state

    def all(self) -> list[Host]:
        lines = self.state.read(FILE).splitlines()
        return [Host(**{**(entry := json.loads(line)), "key_ids": tuple(entry["key_ids"])}) for line in lines if line.strip()]

    def by_key(self, key: str) -> Host | None:
        if not KEY.fullmatch(key):
            return None
        found = None
        for host in self.all():
            if host.key and hmac.compare_digest(host.key, key):
                found = host
        return found

    def by_name(self, name: str) -> Host:
        for host in self.all():
            if host.name == name:
                return host
        raise UnknownHost

    def _save(self, hosts: list[Host]) -> None:
        lines = [json.dumps(asdict(host), ensure_ascii=False) + "\n" for host in sorted(hosts, key=lambda host: host.name.casefold())]
        self.state.write(FILE, "".join(lines))

    def _change(self, name: str, change: Callable[[Host], Host]) -> Host:
        with self.state.lock():
            changed = change(self.by_name(name))
            self._save([changed if host.name == name else host for host in self.all()])
            return changed

    def add(self, name: str, mail: str | None, needs_approval: bool, today: str) -> Host:
        host = Host(name, secrets.token_hex(16), (secrets.token_hex(6),), today, mail, needs_approval)
        with self.state.lock():
            hosts = self.all()
            if any(other.name.casefold() == name.casefold() for other in hosts):
                raise NameTaken
            self._save([*hosts, host])
        return host

    def update(self, name: str, mail: str | None, needs_approval: bool) -> Host:
        return self._change(name, lambda host: replace(host, mail=mail, needs_approval=needs_approval))

    def renew(self, name: str, today: str) -> Host:
        def change(host: Host) -> Host:
            if host.revoked:
                raise UnknownHost
            return replace(host, key=secrets.token_hex(16), key_ids=(secrets.token_hex(6), *host.key_ids), link_date=today)

        return self._change(name, change)

    def disable(self, name: str) -> Host:
        """The link stops working. The host stays in the file until the waiting uploads are stopped."""
        return self._change(name, lambda host: replace(host, key=None))

    def remove(self, name: str) -> None:
        with self.state.lock():
            self._save([host for host in self.all() if host.name != name])
