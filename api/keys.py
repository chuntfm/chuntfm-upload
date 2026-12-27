"""Manages the links of the hosts and the admin login. Run it on the web host, next to the API."""

import argparse
import asyncio
import secrets
from collections.abc import Awaitable, Callable
from getpass import getpass

from station import login, settings, times
from station.admin import revoke
from station.errors import ApiError
from station.folder import Folder, Snapshot
from station.hosts import Host, Hosts, NameTaken, UnknownHost, clean_name, is_mail
from station.records import Record
from station.remote import Remote
from station.state import State

UNREACHABLE = "The second server cannot be reached."


def shows_of(host: Host, snapshot: Snapshot) -> list[Record]:
    shows = [
        record for record in snapshot.records.values()
        if record.type == "upload" and record.key_id in host.key_ids and snapshot.state(record) != "uploading"
    ]
    return sorted(shows, key=lambda record: record.created)


def print_shows(shows: list[Record]) -> None:
    for record in shows:
        parts = [record.details.date, record.name, record.state, record.url, record.archive_file and f"archive file {record.archive_file}"]
        print("; ".join(part for part in parts if part))


class Keys:
    def __init__(self, chosen: settings.Settings):
        self.settings = chosen
        self.state = State(chosen.state_dir)
        self.hosts = Hosts(self.state)

    def _today(self) -> str:
        return times.text_of(times.now())[:10]

    def _with_folder[Result](self, work: Callable[[Folder], Awaitable[Result]]) -> Result:
        async def run() -> Result:
            remote = Remote(self.settings)
            try:
                return await work(Folder(remote, self.state))
            finally:
                await remote.close()

        return asyncio.run(run())

    def _snapshot(self) -> Snapshot:
        return self._with_folder(lambda folder: folder.snapshot())

    # Hosts

    def add(self, name: str, mail: str | None, needs_approval: bool) -> None:
        cleaned = clean_name(name)
        if cleaned is None:
            raise SystemExit("This name cannot be used.")
        if mail is not None and not is_mail(mail):
            raise SystemExit("This is not a complete mail address.")
        host = self.hosts.add(cleaned, mail, needs_approval, self._today())
        print(self.settings.host_link(host.key))

    def list(self) -> None:
        try:
            snapshot = self._snapshot()
        except ApiError:
            snapshot = None
            print(f"{UNREACHABLE} The uploads are not shown.")
        for host in self.hosts.all():
            parts = [host.name, "link revoked, waiting uploads not stopped yet" if host.revoked else f"link of {host.link_date}"]
            if snapshot:
                shows = shows_of(host, snapshot)
                parts.append(f"{len(shows)} uploads" + (f", last {shows[-1].finished}" if shows else ""))
            if host.needs_approval:
                parts.append("needs approval")
            print("; ".join(parts))

    def link(self, name: str) -> None:
        host = self.hosts.by_name(name)
        if host.revoked:
            raise SystemExit("The link of this host was revoked.")
        print(self.settings.host_link(host.key))

    def renew(self, name: str) -> None:
        print(self.settings.host_link(self.hosts.renew(name, self._today()).key))
        print("The old link and the edit links that the host saved no longer work.")

    def revoke(self, name: str) -> None:
        host = self.hosts.by_name(name)
        self.hosts.disable(name)

        async def work(folder: Folder) -> tuple[Snapshot | None, bool]:
            try:
                snapshot = await folder.snapshot()
            except ApiError:
                return None, False
            return snapshot, await revoke(self.hosts, folder, name)

        snapshot, stopped = self._with_folder(work)
        if not stopped:
            raise SystemExit(f"The link no longer works. {UNREACHABLE} Waiting uploads could NOT be stopped yet. Run this command again.")
        print("The link no longer works. Unfinished uploads were discarded, waiting uploads will not be published.")
        published = [record for record in shows_of(host, snapshot) if record.state == "published"]
        if published:
            print("Already published, remove by hand if needed:")
        print_shows(published)

    def shows(self, name: str) -> None:
        try:
            print_shows(shows_of(self.hosts.by_name(name), self._snapshot()))
        except ApiError:
            raise SystemExit(UNREACHABLE) from None

    # Admin login

    def admin_link(self) -> None:
        key = secrets.token_hex(16)
        login.store_key(self.state, key)
        print(self.settings.admin_link(key))
        print("This link is shown only once. The old link and the old password no longer work.")
        print("Now set the password here with admin-password, and on the second server.")

    def admin_password(self) -> None:
        key = getpass("Admin link: ").strip().split("#")[-1]
        if not login.is_admin_key(self.state, key):
            raise SystemExit("This is not the current admin link.")
        password = getpass("New password: ")
        if len(password) < login.MIN_PASSWORD:
            raise SystemExit(f"The password needs at least {login.MIN_PASSWORD} characters.")
        if getpass("New password again: ") != password:
            raise SystemExit("The two passwords are different. Nothing was changed.")
        login.store_proof(self.state, login.proof_of(password, key))
        print("The password was set. Set the same one on the second server.")


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add", help="add a host and print the link")
    add.add_argument("name")
    add.add_argument("--mail")
    add.add_argument("--needs-approval", action="store_true")
    commands.add_parser("list", help="all hosts with the date of the link and their uploads")
    for name, text in {
        "link": "print the link again", "renew": "new link, the old one stops working, waiting uploads continue",
        "revoke": "the link stops working, waiting uploads are not published", "shows": "all shows of this host",
    }.items():
        commands.add_parser(name, help=text).add_argument("name")
    commands.add_parser("admin-link", help="new admin link, ends the old link and password")
    commands.add_parser("admin-password", help="set the admin password")
    options = vars(parser.parse_args(arguments))
    command = options.pop("command").replace("-", "_")
    try:
        getattr(Keys(settings.load()), command)(**options)
    except UnknownHost:
        raise SystemExit("There is no host with this name.") from None
    except NameTaken:
        raise SystemExit("There is already a host with this name.") from None


if __name__ == "__main__":
    main()
