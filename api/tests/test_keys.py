"""The commands of keys.py. They run in a thread, because the stand-in needs the event loop of the test."""

import asyncio
import threading

import pytest
from conftest import VECTORS, Host, problem

import keys
from station.hosts import Hosts, NameTaken
from station.login import proof_of
from station.state import State


@pytest.fixture
def command(world, monkeypatch, capsys):
    monkeypatch.setattr("station.settings.load", lambda: world.settings)

    async def run(*arguments: str) -> str:
        await asyncio.to_thread(keys.main, list(arguments))
        return capsys.readouterr().out

    return run


async def test_add_link_renew(world, command):
    link = (await command("add", "Pola", "--mail", "pola@example.org", "--needs-approval")).strip()
    host = Host(world, "Pola", link.removeprefix("https://upload.example.org/#"))
    assert (await host.call("GET", "/config")).json()["host"] == "Pola"
    assert world.hosts.by_name("Pola").mail == "pola@example.org" and world.hosts.by_name("Pola").needs_approval
    assert (await command("link", "Pola")).strip() == link
    for arguments, text in [
        (["add", "pola"], "already"), (["add", " "], "cannot be used"), (["add", "New", "--mail", "-x"], ""),
        (["link", "Nobody"], "no host"), (["revoke", "Nobody"], "no host"),
    ]:
        with pytest.raises(SystemExit, match=text or None):
            await command(*arguments)
    upload = await host.upload()
    host.key = (await command("renew", "Pola")).splitlines()[0].split("#")[1]
    assert (await host.status(upload))["state"] == "approval"
    assert not list((world.remote / "revoked").iterdir())


async def test_list_shows_revoke(world, command):
    host = world.host()
    published, waiting, unfinished = await host.published(), await host.upload(), await host.start()
    world.write_status(published, archive_file="show.mp3")
    assert (await command("list")).strip() == "Pola; link of 2026-12-01; 2 uploads, last 2026-12-26T12:00:00Z"
    shows = await command("shows", "Pola")
    assert len(shows.splitlines()) == 2 and "https://example.org/station/" in shows
    assert not any(text in shows for text in (published, waiting, unfinished, host.key))

    await world.stand_in.stop()
    assert "not shown" in await command("list")
    with pytest.raises(SystemExit, match="could NOT be stopped"):
        await command("revoke", "Pola")
    assert problem(await host.call("GET", "/config")) == (401, "invalid_key")
    await world.stand_in.start()
    assert "link revoked" in await command("list")
    with pytest.raises(SystemExit, match="revoked"):
        await command("link", "Pola")
    answer = await command("revoke", "Pola")
    assert "archive file show.mp3" in answer and answer.count("ChuntFM 2026-12-21") == 1
    assert not (world.remote / "incoming" / unfinished).exists()
    assert len(list((world.remote / "revoked").iterdir())) == 1
    assert await command("list") == ""


async def test_admin_login(world, command, monkeypatch):
    def typed(*answers):
        waiting = list(answers)
        monkeypatch.setattr("keys.getpass", lambda _: waiting.pop(0))

    admin = await world.admin()
    link = (await command("admin-link")).splitlines()[0]
    key = link.removeprefix("https://upload.example.org/admin/#")
    assert len(key) == 32 and key not in (world.settings.state_dir / "admin.json").read_text()
    assert problem(await admin.call("GET", "hosts")) == (401, "session_expired")
    password = VECTORS[1]["password"]
    for answers, text in [
        (["https://upload.example.org/admin/#wrong"], "not the current"), ([link, "x" * 15], "at least 16"),
        ([link, password, password + "x"], "different"),
    ]:
        typed(*answers)
        with pytest.raises(SystemExit, match=text):
            await command("admin-password")
    typed(link, password, password)
    printed = await command("admin-password")
    assert password not in printed and key not in printed
    assert (await world.try_login(key, proof_of(password, key))).status_code == 200


def test_two_writers_at_the_same_time(tmp_path):
    folder = tmp_path / "state"

    def add(start: int) -> None:
        hosts = Hosts(State(folder))
        for number in range(start, start + 20):
            hosts.add(f"Host {number}", None, False, "2026-12-26")

    threads = [threading.Thread(target=add, args=(start,)) for start in (0, 100, 200)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    hosts = Hosts(State(folder))
    assert len(hosts.all()) == 60
    with pytest.raises(NameTaken):
        hosts.add("HOST 5", None, False, "2026-12-26")


def test_state_folder_that_others_can_read_is_refused(tmp_path):
    tmp_path.chmod(0o755)
    with pytest.raises(SystemExit):
        State(tmp_path)


async def test_removing_a_line_ends_a_link(world):
    host = world.host()
    assert (await host.call("GET", "/config")).status_code == 200
    (world.settings.state_dir / "keys.txt").write_text("")
    assert problem(await host.call("GET", "/config")) == (401, "invalid_key")
