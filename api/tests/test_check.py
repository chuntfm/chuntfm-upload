"""check.py: what it counts, and when it sends the mail to the station."""

import asyncio
import json

import pytest

import check

MAIL = """Hello,

the upload system has something for the station.

{lines}

The details are on the admin page.

This mail comes at most once a day, and only while something waits.
"""


@pytest.fixture
def run(world, monkeypatch, capsys):
    """Starts one check. It runs in a thread, because the stand-in needs the event loop of the test."""
    world.configure(alert_to="station@example.org")
    monkeypatch.setattr("station.settings.load", lambda: world.settings)
    monkeypatch.setattr("station.times.now", world.clock)

    async def start() -> str:
        await asyncio.to_thread(check.main)
        printed = capsys.readouterr().out
        assert printed.count("\n") == 1
        return printed.strip()

    return start


def text_of(mail: dict) -> tuple[str, str]:
    head, _, body = mail["text"].partition("\n\n")
    [subject] = [line.removeprefix("Subject: ") for line in head.splitlines() if line.startswith("Subject: ")]
    return subject, body


async def test_nothing_waits(world, run):
    world.ran()
    assert await run() == "2026-12-26T12:00:00Z requests 0, shows 0, messages 0, problems 0, no mail needed"
    assert not world.mails()


async def test_everything_is_counted(world, run):
    host = world.host()
    published, failed = await host.published(), await host.upload()
    await host.post(f"/uploads/{published}/delete", {"mixcloud": True, "archive": True})
    world.write_status(failed, state="failed")
    world.alert(f"failed-{failed}", "Not published.")
    world.ran(last_check="2026-12-24T06:00:00Z")
    line = await run()
    assert line == "2026-12-26T12:00:00Z requests 1, shows 1, messages 1, problems 1 (late_check), mail sent"
    [mail] = world.mails()
    assert mail["arguments"] == ["station@example.org"] and "\nTo: station@example.org\n" in mail["text"]
    assert text_of(mail) == ("ChuntFM uploads: 4 things need the station", MAIL.format(
        lines="Requests that wait for a decision: 1\nShows that need attention: 1\nMessages and problems of the servers: 2",
    ))
    for secret in ("Pola", "Fog Horn", published, failed, host.key, "http", "#"):
        assert secret not in mail["text"] and secret not in line


async def test_one_thing(world, run):
    world.ran()
    world.alert("space", "Little space.")
    assert (await run()).endswith("messages 1, problems 0, mail sent")
    assert text_of(world.mails()[0]) == ("ChuntFM uploads: 1 thing needs the station", MAIL.format(lines="Messages and problems of the servers: 1"))


async def test_at_most_one_mail_in_24_hours(world, run):
    world.alert("space", "Little space.")
    for forward, result in [({}, "mail sent"), ({"minutes": 15}, "mail already sent"), ({"hours": 23, "minutes": 44}, "mail already sent"),
                            ({"minutes": 1}, "mail sent"), ({"minutes": 15}, "mail already sent")]:
        world.clock.forward(**forward)
        world.ran()
        assert (await run()).endswith(result)
    assert len(world.mails()) == 2
    assert world.state.mails_sent(world.clock()) == 0  # the limit for mails with a link


async def test_no_address(world, run):
    world.configure(alert_to="")
    world.ran()
    world.alert("space", "Little space.")
    assert (await run()).endswith("no address for a mail")
    assert not world.mails()
    world.configure(alert_to="station@example.org")
    assert (await run()).endswith("mail sent")


async def test_failing_mail_command(world, run):
    world.ran()
    world.alert("space", "Little space.")
    broken = world.folder / "mail/broken"
    broken.touch()
    assert (await run()).endswith("mail failed")
    world.clock.forward(minutes=15)
    assert (await run()).endswith("mail failed")
    broken.unlink()
    assert (await run()).endswith("mail sent")
    assert (await run()).endswith("mail already sent")
    # A failure does not forget the last mail that was sent
    world.clock.forward(days=1)
    world.ran()
    broken.touch()
    assert (await run()).endswith("mail failed")
    assert json.loads(world.state.read("check.json"))["mailed"] == "2026-12-26T12:15:00Z"


async def test_unreachable_counts_from_the_second_time(world, run):
    world.ran()
    await world.stand_in.stop()
    assert (await run()).endswith("problems 0, second server not reached for the first time, no mail needed")
    await world.stand_in.start()
    assert (await run()).endswith("problems 0, no mail needed")
    await world.stand_in.stop()
    assert "problems 0, second server" in await run()
    assert not world.mails()
    assert (await run()).endswith("problems 1 (unreachable), mail sent")
    assert len(world.mails()) == 1


async def test_late_run_and_low_space(world, run):
    world.configure(min_free_gb=10**9)
    assert "problems 2 (low_space, late_run)" in await run()


async def test_a_broken_script_is_noticed(world, run):
    world.state.write("check.json", "{")
    with pytest.raises(ValueError):
        await run()


async def test_the_file_of_the_check_is_private(world, run):
    await run()
    assert (world.settings.state_dir / "check.json").stat().st_mode & 0o777 == 0o600
