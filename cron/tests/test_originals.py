"""Uploaded originals that are kept after publishing, and republish.py."""

import fcntl
import json
import logging
import os
import re
import stat
from collections import namedtuple

import pytest
import republish
from conftest import PNG, seconds_of, tones_in
from publisher import files, originals
from publisher.settings import GB
from test_archive import NAME, add_jingles, done, edit, on, refused  # noqa: F401
from test_outcomes import interrupted_runs

deletes = pytest.mark.deletes
Usage = namedtuple("Usage", "total used free")
BOTH = ["mixcloud", "archive"]


def switch_on(world) -> None:
    folder = world.root / "originals"
    folder.mkdir(mode=0o700)
    world.configure(keep_originals_dir=folder, keep_originals_free_gb=0)


@pytest.fixture
def keeping(world):
    switch_on(world)
    return world


@pytest.fixture
def keeping_on(on):  # noqa: F811
    """With the handover to the archive."""
    switch_on(on)
    return on


def kept(world) -> list[str]:
    return [name for name in world.names("originals") if not name.endswith(".json")]


def original(world, upload) -> dict:
    return json.loads((world.root / f"originals/{upload}.json").read_text())


def command(world, *arguments) -> None:
    republish.main(list(arguments), world.settings, world.clock)


def refusal(world, *arguments) -> str:
    """The message of a command that changes nothing."""
    before = world.names("originals"), world.names("upload/queue"), world.names("upload/status")
    with pytest.raises(SystemExit) as stopped:
        command(world, *arguments)
    assert (world.names("originals"), world.names("upload/queue"), world.names("upload/status")) == before
    assert "\n" not in stopped.value.code
    return stopped.value.code


def delete(world, upload, places=("mixcloud",)) -> None:
    world.decide(world.ask_deletion(upload, places))
    world.run()


def queued(world) -> str:
    [upload] = world.names("upload/queue")
    return upload


# Keeping

def test_an_original_is_kept_with_its_record(keeping):
    cut = edit(start=5, end=50)
    upload = keeping.published(cover=PNG, edit=cut)
    folder = keeping.root / "originals"
    assert keeping.names("originals") == [upload, f"{upload}.json"] and keeping.names("work") == []
    assert (folder / upload / "audio.mp3").read_bytes() == keeping.sounds.mp3.read_bytes()
    assert (folder / upload / "cover.png").read_bytes() == PNG
    found = original(keeping, upload)
    assert found["record"] == keeping.status(upload) and found["record"]["edit"] == cut
    assert (found["id"], found["number"], found["published"]) == (upload, 1, done(keeping, upload)["published"])
    assert found["length"] == pytest.approx(60, abs=0.2) and found["record"]["size"] == keeping.sounds.mp3.stat().st_size
    assert stat.S_IMODE((folder / f"{upload}.json").stat().st_mode) == 0o600 and keeping.alerts() == []


def test_nothing_is_kept_without_the_setting(world):
    upload = world.published()
    assert world.names("work") == [] and not list(world.root.rglob("audio.*"))
    assert world.status(upload)["state"] == "published"


def test_it_is_a_move(keeping):
    upload = keeping.upload()
    before = (keeping.upload_dir / f"queue/{upload}/audio.mp3").stat().st_ino
    keeping.run()
    assert (keeping.root / f"originals/{upload}/audio.mp3").stat().st_ino == before


@pytest.mark.parametrize("targets", [BOTH, ["mixcloud"], ["archive"]])
def test_originals_of_all_places(keeping_on, targets):
    upload = keeping_on.published(targets=targets)
    assert keeping_on.status(upload)["places"] == targets and kept(keeping_on) == [upload]
    assert keeping_on.names("work") == keeping_on.alerts() == []


def test_the_original_of_a_show_that_mixcloud_refused(keeping_on):
    upload = refused(keeping_on)
    assert keeping_on.status(upload)["places"] == ["archive"] and kept(keeping_on) == [upload]


def test_only_published_shows_are_kept(keeping):
    keeping.withdraw(keeping.upload())
    keeping.upload(edit=edit(start=50))
    keeping.run()
    upload = keeping.published()
    keeping.correct(upload, cover=PNG)
    keeping.run()
    assert kept(keeping) == [upload] and keeping.names("work") == []


@pytest.mark.parametrize("cause", ["missing", "open to others", "other file system", "record", "move"])
def test_publishing_succeeds_if_keeping_fails(keeping, monkeypatch, cause):
    folder = keeping.root / "originals"
    if cause == "missing":
        folder.rmdir()
    elif cause == "open to others":
        folder.chmod(0o750)
    elif cause == "other file system":
        real = os.stat
        monkeypatch.setattr(originals.os, "stat", lambda path: namedtuple("Entry", "st_mode st_dev")(0o40700, -1) if path == folder else real(path))
    elif cause == "record":
        folder.chmod(0o500)
    else:
        real_move = files.move

        def move(source, target):
            if target.parent == folder:
                raise OSError("no")
            real_move(source, target)

        monkeypatch.setattr(files, "move", move)
    upload = keeping.published()
    general = ["originals.txt"] if cause in ("missing", "open to others", "other file system") else []
    assert keeping.alerts() == [f"original-{upload}.txt", *general]
    assert "could not be kept" in (keeping.upload_dir / f"alerts/original-{upload}.txt").read_text()
    keeping.run()
    assert len(keeping.mock.sent()) == 1 and keeping.names("work") == [] and keeping.status(upload)["state"] == "published"
    folder.exists() and folder.chmod(0o700)


@pytest.mark.parametrize("has_archive", [False, True])
@pytest.mark.parametrize("after", [False, True])
def test_an_interrupted_run_keeps_the_original(keeping, after, has_archive):
    keeping.configure(max_uploads_per_day=1000)
    if has_archive:
        keeping.hand_over(quiet_hours=None)
    shows = 0

    def prepare():
        nonlocal shows
        shows += 1
        return keeping.upload(show=f"Show {shows}")

    for upload, change in interrupted_runs(keeping, prepare, after):
        for _ in range(7):
            keeping.run()
        if keeping.status(upload)["state"] == "published":
            assert upload in kept(keeping) and original(keeping, upload)["id"] == upload, change
        assert keeping.names("work") == []


# Removing

def test_originals_are_removed_after_the_days(keeping, caplog):
    caplog.set_level(logging.INFO)
    first = keeping.published(show="First")
    keeping.run(days=3)
    second = keeping.published(show="Second")
    keeping.run(days=3, hours=23)
    assert kept(keeping) == [first, second]
    keeping.run(hours=1)
    assert keeping.names("originals") == [second, f"{second}.json"]
    keeping.run(days=7)
    assert keeping.names("originals") == []
    lines = [message for message in caplog.messages if "original" in message]
    assert lines == [f"{upload}: the original was removed, it was kept for 7 days" for upload in (first, second)]


def test_the_oldest_are_removed_while_space_is_short(keeping, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    uploads = [keeping.published(show=f"Show {number}") for number in range(3)]
    keeping.configure(keep_originals_free_gb=20)
    monkeypatch.setattr(originals.shutil, "disk_usage", lambda _: Usage(1, 1, (22 - 2 * len(kept(keeping))) * GB))
    keeping.run()
    assert kept(keeping) == uploads[2:]
    assert [message for message in caplog.messages if "removed" in message] == [
        f"{upload}: the original was removed, less than 20 GB are free" for upload in uploads[:2]
    ]
    monkeypatch.setattr(originals.shutil, "disk_usage", lambda _: Usage(1, 1, 0))
    keeping.run()
    assert keeping.names("originals") == [] and keeping.status(uploads[0])["state"] == "published"


@deletes
def test_an_original_survives_the_deletion_of_its_show(keeping_on):
    upload = keeping_on.published()
    delete(keeping_on, upload, BOTH)
    assert keeping_on.status(upload)["state"] == "deleted" and kept(keeping_on) == [upload]


# The command

def test_the_list(keeping, capsys):
    command(keeping)
    assert capsys.readouterr().out == "No originals are kept at the moment.\n"
    first = keeping.published()
    keeping.run(days=6)
    second = keeping.published(show="Other")
    command(keeping)
    printed = capsys.readouterr().out
    assert printed.splitlines() == [
        f'1: "{NAME}" by Pola, published 2026-12-26 12:20 UTC, length 0:01:00, 1 day left',
        '2: "Other @ Example FM 2026-12-21" by Pola, published 2027-01-01 12:40 UTC, length 0:01:00, 7 days left',
    ]
    assert first not in printed and second not in printed
    keeping.correct(first, show="New Hour")
    keeping.run()
    command(keeping)
    assert '1: "New Hour @ Example FM 2026-12-21"' in capsys.readouterr().out


@deletes
def test_republish_with_a_cut(keeping_on, capsys, tmp_path):
    add_jingles(keeping_on)
    first = keeping_on.published(cover=PNG, edit=edit(end=35, jingle_start="Station ID"))
    delete(keeping_on, first, BOTH)
    requests = len(keeping_on.mock.requests)
    command(keeping_on, "1", "--start", "0:05", "--end", "0:00:50")
    assert capsys.readouterr().out == f'Queued: "{NAME}" by Pola, from 0:00:05 to 0:00:50 of 0:01:00. The next run publishes it.\n'
    assert len(keeping_on.mock.requests) == requests and keeping_on.names("originals") == []
    upload = queued(keeping_on)
    before, earlier = keeping_on.status(upload), keeping_on.status(first)
    assert before == json.loads((keeping_on.upload_dir / f"queue/{upload}/meta.json").read_text())
    assert upload != first and (before["state"], before["places"], before["reference"]) == ("waiting", [], None)
    assert before["edit"] == edit(start=5, end=50, jingle_start="Station ID")
    for name in ("type", "host", "key_id", "name", "details", "targets", "cover", "size", "ext"):
        assert before[name] == earlier[name], name
    for path in (f"status/{upload}.json", f"queue/{upload}/meta.json"):
        assert stat.S_IMODE((keeping_on.upload_dir / path).stat().st_mode) == 0o660
    keeping_on.run()
    status = keeping_on.status(upload)
    assert (status["state"], status["places"], status["length"]) == ("published", BOTH, 45)
    assert keeping_on.status(first)["state"] == "deleted" and keeping_on.alerts() == []
    seen = keeping_on.mock.sent()[1]
    path = tmp_path / "sent.mp3"
    path.write_bytes(seen.files["mp3"])
    assert seconds_of(path) == pytest.approx(49, abs=0.3) and tones_in(path) == pytest.approx([9, 44], abs=0.2)
    assert seen.files["picture"] == PNG and kept(keeping_on) == [upload]


@deletes
def test_republish_without_a_cut_by_name(keeping):
    first = keeping.published(edit=edit(end=35))
    keeping.correct(first, description="Only horns.")
    keeping.run()
    delete(keeping, first)
    command(keeping, NAME)
    upload = queued(keeping)
    keeping.run()
    assert (keeping.status(upload)["state"], keeping.status(upload)["length"]) == ("published", 60)
    seen = keeping.mock.sent()[1]
    assert seen.files["mp3"] == keeping.sounds.mp3.read_bytes() and seen.fields["description"] == "Only horns."


@deletes
def test_refused_while_the_show_is_published(keeping_on):
    upload = keeping_on.published()
    end = "It has to be deleted first, with a delete request of the host."
    assert refusal(keeping_on, "1") == f"Stopped: this show is still on Mixcloud and in the restream archive. {end}"
    delete(keeping_on, upload)
    assert refusal(keeping_on, "1") == f"Stopped: this show is still in the restream archive. {end}"


def test_refused_without_the_original(keeping):
    gone = 'Stopped: no original "1" is kept. It may have been removed already.'
    assert refusal(keeping, "1") == gone
    upload = keeping.published()
    (keeping.root / f"originals/{upload}/audio.mp3").unlink()
    assert refusal(keeping, "1") == gone


def test_refused_if_the_name_is_not_clear(keeping):
    keeping.published()
    keeping.published()
    assert refusal(keeping, NAME) == "Stopped: 2 originals have this name. Give the number from the list."


@deletes
def test_refused_with_a_wrong_cut(keeping):
    delete(keeping, keeping.published())
    outside = "Stopped: the cut is not inside the file. The file is 0:01:00 long."
    assert refusal(keeping, "1", "--end", "1:02:30") == refusal(keeping, "1", "--start", "0:02:00") == outside
    assert refusal(keeping, "1", "--start", "0:50", "--end", "0:10") == "Stopped: the end of the cut has to be after its start."
    assert refusal(keeping, "1", "--start", "0:50") == "Stopped: the show is too short. At least 30 seconds are needed after cutting."
    for text in ("soon", "90", "1:75", "-1:00", "1:02:30:00"):
        assert refusal(keeping, "1", f"--start={text}") == f"Stopped: {text} is not a time like 1:02:30."
    assert refusal(keeping, "--start", "0:10") == "Stopped: give the number of an original from the list."
    keeping.configure(max_hours=0.01)
    assert refusal(keeping, "1") == "Stopped: the show is too long. At most 0.01 hours are possible."


@deletes
def test_refused_while_a_run_is_active(keeping):
    delete(keeping, keeping.published())
    with open(keeping.state / "run.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert refusal(keeping, "1") == "Stopped: the cron job is running right now. Try again in a few minutes."


def test_refused_for_another_user_or_without_the_folder(keeping, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(republish.os, "geteuid", lambda: -1)
        assert refusal(keeping) == "Stopped: run this as the user of the cron job."
    keeping.settings.keep_originals_dir.rmdir()
    for folder, text in ((keeping.settings.keep_originals_dir, "the folder KEEP_ORIGINALS_DIR does not exist."), (None, "no originals are kept, KEEP_ORIGINALS_DIR is not set.")):
        keeping.configure(keep_originals_dir=folder)
        with pytest.raises(SystemExit, match=re.escape(text)):
            command(keeping)
