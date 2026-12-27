"""The handover to the restream archive: jingles, archive files, night window, refused shows, additional playlist, deletions."""

import hashlib
import json
import os
import shutil
import stat
from collections import namedtuple
from datetime import time

import pytest
from conftest import seconds_of, tones_in
from publisher import archive, audio, files
from publisher.mixcloud import Mixcloud
from publisher.settings import AudioFormat
from test_outcomes import Interrupted, interrupted_runs

deletes = pytest.mark.deletes
NAME = "Fog Horn Hour @ Example FM 2026-12-21"
SLUG = "fog-horn-hour-example-fm-2026-12-21"
FILE, LINE = f"example-account_{SLUG}.mp3", f"mixcloud example-account_{SLUG}"
OLD_LINES = ["mixcloud example-account_old-show", "mixcloud example-account_older"]
OLD_FILES = ["example-account_old-show.mp3", "notes.txt"]


def contents(folder) -> dict[str, str]:
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in folder.iterdir()}


def done(world, upload) -> dict:
    return json.loads((world.done / f"{upload}.json").read_text())


def lines(world) -> list[str]:
    return world.archive_list.read_text().splitlines()


def add_jingles(world) -> None:
    shutil.copy(world.sounds.tone("intro.wav", 4), world.root / "jingles/Station ID.wav")
    shutil.copy(world.sounds.tone("outro.mp3", 3), world.root / "jingles/Bye.mp3")


def edit(**changes) -> dict:
    return {"start": None, "end": None, "jingle_start": None, "jingle_end": None, **changes}


def refused(world, **changes) -> str:
    world.mock.uploads = ["invalid"]
    upload = world.upload(**changes)
    world.run()
    return upload


def entry(world, upload, name=NAME, file=None) -> str:
    return f"\n#EXTINF:60,{name},null,null\n{world.archive / (file or f'chuntfm-upload_{upload}.mp3')}\n\n"


@pytest.fixture
def on(world):
    """The world with the handover switched on."""
    world.hand_over()
    return world


# Switched off

def test_nothing_happens_while_the_handover_is_off(world):
    world.hand_over(archive_handover=False, quiet_hours=(time(12), time(13)))
    add_jingles(world)
    (world.upload_dir / "jingles/left over.mp3").write_bytes(b"x")
    before = contents(world.archive), world.archive_list.read_bytes()
    upload = world.published(edit=edit(jingle_start="Station ID"))
    assert (contents(world.archive), world.archive_list.read_bytes()) == before and not world.playlist.exists()
    assert world.names("upload/jingles") == [] and world.status(upload)["places"] == ["mixcloud"]
    assert json.loads((world.upload_dir / "status/cron.json").read_text())["manages_archive"] is False


def test_switched_off_while_the_archive_step_waits(on):
    on.archive_list.rename(on.root / "away")
    upload = on.published()
    on.configure(archive_handover=False)
    on.run()
    assert (on.status(upload)["places"], on.status(upload)["attention"]) == (["mixcloud"], None) and not on.names("work")


# Jingles

def test_the_mirror_of_the_jingles(on, monkeypatch):
    source, target = on.root / "jingles", on.upload_dir / "jingles"
    for name in ("One.mp3", "Two.WAV", "Two.mp3", "v1.2.ogg", "_hidden.mp3", ".mp3", ".dot.mp3", "text.txt", "none", "line\nbreak.mp3"):
        (source / name).write_bytes(name.encode())
    (source / "folder.mp3").mkdir()
    (source / "link.mp3").symlink_to(on.root / "token")
    with open(source / "limit.mp3", "wb") as at_limit, open(source / "large.mp3", "wb") as too_large:
        at_limit.truncate(20_000_000)
        too_large.truncate(20_000_001)
    (target / "old.mp3").write_bytes(b"old")
    (target / "One.mp3").symlink_to(on.root / "token")
    on.run()
    assert on.names("upload/jingles") == ["One.mp3", "Two.WAV", "limit.mp3", "v1.2.ogg"]
    assert (target / "One.mp3").read_bytes() == b"One.mp3" and not (target / "One.mp3").is_symlink()
    assert stat.S_IMODE((target / "One.mp3").stat().st_mode) == 0o660
    assert "token" in on.names("") and not on.alerts()
    # Only what changed is copied again
    copied, real = [], files.copy
    monkeypatch.setattr(files, "copy", lambda source, *more: (copied.append(source.name), real(source, *more))[1])
    on.run()
    assert not copied
    (source / "One.mp3").write_bytes(b"changed")
    os.utime(source / "v1.2.ogg", (1, 1))
    (source / "Two.WAV").unlink()
    on.run()
    assert sorted(copied) == ["One.mp3", "Two.mp3", "v1.2.ogg"]
    assert (target / "One.mp3").read_bytes() == b"changed" and on.names("upload/jingles") == ["One.mp3", "Two.mp3", "limit.mp3", "v1.2.ogg"]
    on.configure(archive_handover=False)
    on.run()
    assert on.names("upload/jingles") == []


@pytest.mark.parametrize("label", ["_hidden", "link", "large", ".dot"])
def test_a_jingle_that_is_not_offered_cannot_be_selected(on, label):
    tone = on.sounds.tone("intro.wav", 4)
    for name in ("_hidden.wav", ".dot.wav", "large.wav"):
        shutil.copy(tone, on.root / "jingles" / name)
    os.truncate(on.root / "jingles/large.wav", 20_000_001)
    (on.root / "jingles/link.wav").symlink_to(tone)
    shutil.copy(tone, on.upload_dir / "jingles" / f"{label}.wav")
    upload = on.upload(edit=edit(jingle_start=label))
    on.run()
    assert on.status(upload)["state"] == "failed" and not on.mock.sent()


def test_the_same_file_is_offered_and_rendered(world):
    folder = world.root / "jingles"
    shutil.copy(world.sounds.tone("intro.wav", 4), folder / "Same.wav")
    shutil.copy(world.sounds.tone("outro.mp3", 3), folder / "Same.mp3")
    assert audio.jingle(folder, "Same").path == audio.jingles(folder)["Same"] == folder / "Same.mp3"


# Archiving

@pytest.mark.parametrize(("jingles", "extra", "start"), [
    ({"jingle_start": "Station ID"}, 4, 9), ({"jingle_end": "Bye"}, 3, 5), ({"jingle_start": "Station ID", "jingle_end": "Bye"}, 7, 9),
])
def test_only_mixcloud_gets_the_jingles(on, tmp_path, jingles, extra, start):
    add_jingles(on)
    upload = on.published(edit=edit(start=5, end=50, **jingles))
    sent = tmp_path / "sent.mp3"
    sent.write_bytes(on.mock.sent()[0].files["mp3"])
    assert seconds_of(sent) == pytest.approx(45 + extra, abs=0.3) and tones_in(sent) == pytest.approx([start, start + 35], abs=0.2)
    kept = on.archive / FILE
    assert seconds_of(kept) == pytest.approx(45, abs=0.2) and tones_in(kept) == pytest.approx([5, 40], abs=0.2)
    status = on.status(upload)
    assert (status["state"], status["places"], status["archive_file"], status["length"]) == ("published", ["mixcloud", "archive"], FILE, 45)
    assert done(on, upload)["record"] == status and done(on, upload)["archive_size"] == kept.stat().st_size
    assert lines(on) == [*OLD_LINES, LINE]
    assert stat.S_IMODE(kept.stat().st_mode) == 0o644
    assert on.names("work") == on.names("failed") == on.alerts() == [] and on.names("archive") == sorted([*OLD_FILES, FILE])


def test_a_show_without_jingles(on):
    on.published()
    assert (on.archive / FILE).read_bytes() == on.mock.sent()[0].files["mp3"] == on.sounds.mp3.read_bytes()


def test_another_format_for_the_archive(on):
    on.configure(archive_format=AudioFormat("mp3", 96))
    on.published()
    on.published(show="Cut", edit=edit(start=5))
    first, second = on.archive / FILE, on.archive / FILE.replace("fog-horn-hour", "cut")
    assert first.stat().st_size == pytest.approx(60 * 12_000, rel=0.05) and seconds_of(second) == pytest.approx(55, abs=0.2)
    assert on.mock.sent()[0].files["mp3"] == on.sounds.mp3.read_bytes() and not on.names("work")


def test_switched_on_after_the_show_was_rendered(world):
    add_jingles(world)
    world.configure(jingles_dir=world.root / "jingles")
    world.mock.uploads = ["late"]
    upload = world.upload(edit=edit(start=5, jingle_start="Station ID"))
    world.run()
    world.hand_over()
    world.run()
    world.run()
    assert world.status(upload)["places"] == ["mixcloud", "archive"]
    assert seconds_of(world.archive / FILE) == pytest.approx(55, abs=0.2) and not world.names("work")


def test_a_slug_that_is_not_ascii(on):
    on.mock.slug = "%E8%81%96%E5%AE%89-w-sayanne"
    upload = on.published()
    assert on.status(upload)["mixcloud_key"] == "/example-account/%E8%81%96%E5%AE%89-w-sayanne/"
    assert on.status(upload)["archive_file"] == "example-account_\u8056\u5b89-w-sayanne.mp3" and (on.archive / "example-account_\u8056\u5b89-w-sayanne.mp3").exists()
    assert lines(on)[-1] == "mixcloud example-account_\u8056\u5b89-w-sayanne"


@pytest.mark.parametrize("slug", ["%2e%2e%2fevil", "a%2Fb", "a%00b", "a%0Ab", ".hidden", "%2Ehidden"])
def test_a_slug_that_cannot_be_a_file_name(on, slug):
    before = contents(on.archive), lines(on)
    on.mock.slug = slug
    upload = on.published()
    on.run()
    status = on.status(upload)
    assert (status["state"], status["places"], status["attention"]) == ("published", ["mixcloud"], "archive_failed")
    assert (contents(on.archive), lines(on)) == before and on.alerts() == [f"archive-{upload}.txt"] and on.files()


@pytest.mark.parametrize("key", ["/example-account//", "/example-account/%00/"])
def test_an_empty_slug(key):
    with pytest.raises(files.Rejected):
        archive.file_name({"id": "0" * 32, "record": {"mixcloud_key": key}})


def test_only_the_file_of_the_show_changes(on):
    (on.archive / FILE).write_bytes(b"downloaded with jingles")
    (on.archive / ".chuntfm-upload-other").write_bytes(b"not an ID")
    on.archive_list.write_bytes(b"mixcloud example-account_old-show\r\n\xff\nno line break at the end")
    before, list_before = contents(on.archive), on.archive_list.read_bytes()
    on.published()
    after = contents(on.archive)
    assert after.pop(FILE) == hashlib.sha256(on.sounds.mp3.read_bytes()).hexdigest() != before.pop(FILE)
    assert after == before and on.archive_list.read_bytes() == list_before + f"\n{LINE}\n".encode()


def test_a_line_that_is_there_is_not_added(on):
    on.archive_list.write_text(f"{LINE}\n{LINE}-2\n")
    on.published()
    assert lines(on) == [LINE, f"{LINE}-2"]


def test_links_in_the_archive_are_not_followed(on):
    victim = on.root / "victim"
    victim.write_text("untouched")
    (on.archive / FILE).symlink_to(victim)
    upload = on.upload()
    (on.archive / f".chuntfm-upload-{upload}").symlink_to(victim)
    on.run()
    assert victim.read_text() == "untouched" and files.is_file(on.archive / FILE) and FILE == on.status(upload)["archive_file"]
    # The list is not followed either
    on.archive_list.unlink()
    on.archive_list.symlink_to(victim)
    other = on.published(show="Other")
    assert victim.read_text() == "untouched" and on.status(other)["attention"] == "archive_failed"


@pytest.mark.parametrize("point", ["during the copy", "after the copy", "after the rename", "after the line", "after the record"])
def test_an_interrupted_archive_step(on, point):
    before = contents(on.archive)
    real_copy, real_replace, real_line = files.copy, os.replace, archive._add_line

    def copy(source, target, mode):
        if target.parent != on.archive:
            return real_copy(source, target, mode)
        if point == "during the copy":
            target.write_bytes(b"half")
            raise Interrupted
        real_copy(source, target, mode)
        raise Interrupted

    def replace(source, target):
        real_replace(source, target)
        if target.parent == on.archive:
            raise Interrupted

    def add_line(*arguments):
        real_line(*arguments)
        raise Interrupted

    upload = on.upload()
    with pytest.MonkeyPatch.context() as patch:
        if point in ("during the copy", "after the copy"):
            patch.setattr(files, "copy", copy)
        elif point == "after the rename":
            patch.setattr(os, "replace", replace)
        elif point == "after the line":
            patch.setattr(archive, "_add_line", add_line)
        else:
            patch.setattr(archive, "check_space", lambda run: None)
            patch.setattr("publisher.shows.clear_work", lambda *_: (_ for _ in ()).throw(Interrupted))
        with pytest.raises(Interrupted):
            on.run()
    assert on.files()
    on.run()
    after = contents(on.archive)
    assert after.pop(FILE) and after == before and lines(on) == [*OLD_LINES, LINE]
    assert on.status(upload)["places"] == ["mixcloud", "archive"] and len(on.mock.sent()) == 1
    assert on.names("work") == on.alerts() == []


Usage = namedtuple("Usage", "total used free")


@pytest.mark.parametrize("cause", ["space", "permission", "list", "folder"])
def test_the_archive_step_is_repeated_until_it_works(on, cause):
    away = on.root / "away"
    broken = {"list": on.archive_list, "folder": on.archive}.get(cause)
    with pytest.MonkeyPatch.context() as patch:
        if cause == "space":
            patch.setattr(archive.shutil, "disk_usage", lambda _: Usage(1, 1, on.sounds.mp3.stat().st_size))
        elif cause == "permission":
            on.archive.chmod(0o500)
        else:
            broken.rename(away)
        upload = on.published()
        for _ in range(3):
            on.run()
            status = on.status(upload)
            assert (status["state"], status["places"], status["attention"]) == ("published", ["mixcloud"], "archive_failed")
            assert on.alerts() == [f"archive-{upload}.txt"] and on.files()
        on.withdraw(upload)
        on.run()
        assert (on.status(upload)["notice"], on.status(upload)["attention"]) == ("withdrawn_too_late", "archive_failed")
        assert not on.names("upload/requests")
    if cause == "permission":
        on.archive.chmod(0o700)
    elif broken:
        away.rename(broken)
    on.run()
    status = on.status(upload)
    assert (status["places"], status["attention"], status["archive_file"]) == (["mixcloud", "archive"], None, FILE)
    assert on.names("archive") == sorted([*OLD_FILES, FILE]) and lines(on) == [*OLD_LINES, LINE]
    assert not on.names("work") and len(on.mock.sent()) == 1


def test_a_copy_that_fails_leaves_nothing(on, monkeypatch):
    real = files.copy

    def copy(source, target, mode):
        if target.parent == on.archive:
            target.write_bytes(b"half")
            raise OSError(28, "No space left on device")
        return real(source, target, mode)

    monkeypatch.setattr(files, "copy", copy)
    upload = on.published()
    assert on.status(upload)["attention"] == "archive_failed" and on.names("archive") == sorted(OLD_FILES)


def test_the_alert_about_space_comes_once_a_day(on, monkeypatch):
    on.configure(archive_alert_gb=10)
    monkeypatch.setattr(archive.shutil, "disk_usage", lambda _: Usage(1, 1, 9_999_999_999))
    on.published()
    on.published(show="Other")
    assert on.alerts() == ["archive-space-2026-12-26.txt"]
    on.run(days=1)
    on.published(show="Third")
    assert on.alerts() == ["archive-space-2026-12-26.txt", "archive-space-2026-12-27.txt"]


def test_a_correction_while_the_archive_step_waits(on):
    on.archive_list.rename(on.root / "away")
    upload = on.published()
    on.correct(upload, show="New Hour")
    on.run()
    (on.root / "away").rename(on.archive_list)
    on.run()
    assert on.status(upload)["name"].startswith("New Hour") and on.status(upload)["places"] == ["mixcloud", "archive"]


# Night window

def test_nothing_is_sent_in_the_night_window(on):
    on.configure(quiet_hours=(time(12, 10), time(13)))
    upload = on.upload()
    on.run()
    on.run()
    assert on.status(upload)["state"] == "waiting" and not on.status(upload)["rate_limited"]
    assert not on.mock.sent() and on.names("archive") == sorted(OLD_FILES) and not on.alerts()
    on.run()  # 13:00
    assert on.status(upload)["places"] == ["mixcloud", "archive"] and len(on.mock.sent()) == 1


def test_the_window_can_begin_during_a_run(on):
    on.configure(quiet_hours=(time(12, 30), time(13)))
    on.mock.on_upload = lambda: on.clock.forward(minutes=15)
    first, second = on.upload(finished="2026-12-26T10:00:00Z"), on.upload(show="Other", finished="2026-12-26T11:00:00Z")
    on.run()
    status = on.status(first)
    assert (status["state"], status["places"], status["attention"]) == ("published", ["mixcloud"], None)
    assert len(on.mock.sent()) == 1 and on.names("archive") == sorted(OLD_FILES) and not on.alerts() and on.files()
    on.mock.on_upload = lambda: None
    on.run(minutes=30)
    assert [on.status(upload)["places"] for upload in (first, second)] == [["mixcloud", "archive"]] * 2


def test_the_window_can_begin_while_the_connection_is_made(on, monkeypatch):
    on.configure(quiet_hours=(time(12, 30), time(13)))
    real = Mixcloud.upload
    monkeypatch.setattr(Mixcloud, "upload", lambda *arguments: (on.clock.forward(minutes=11), real(*arguments))[1])
    upload = on.upload()
    on.run()
    assert not on.mock.sent()
    on.run(hours=1)
    assert on.status(upload)["places"] == ["mixcloud", "archive"] and len(on.mock.sent()) == 1


def test_the_window_can_begin_during_the_copy(on, monkeypatch):
    on.configure(quiet_hours=(time(12, 30), time(13)))
    real = files.copy
    monkeypatch.setattr(files, "copy", lambda *arguments: (on.clock.forward(minutes=11), real(*arguments))[1])
    upload = on.published()
    assert on.names("archive") == sorted(OLD_FILES) and lines(on) == OLD_LINES and on.status(upload)["attention"] is None
    on.run(hours=1)
    assert on.status(upload)["places"] == ["mixcloud", "archive"]


@pytest.mark.parametrize(("hours", "now", "is_quiet"), [
    ((time(23, 30), time(1)), 23, False), ((time(22, 30), time(1)), 23, True), ((time(22, 30), time(1)), 0, True),
    ((time(22, 30), time(1)), 1, False), ((time(2, 40), time(5)), 5, False), ((time(5), time(6)), 5, True), (None, 3, False),
])
def test_the_borders_of_the_window(on, hours, now, is_quiet):
    on.configure(quiet_hours=hours)
    on.clock.time = on.clock.time.replace(hour=now)
    upload = on.upload()
    on.run(seconds=0)
    assert on.status(upload)["state"] == ("waiting" if is_quiet else "published") and bool(on.mock.sent()) != is_quiet


@deletes
def test_other_work_goes_on_in_the_window(on):
    first, second = on.published(), on.published(show="Other")
    on.configure(quiet_hours=(time(12, 50), time(14)))
    on.decide(on.ask_deletion(first))
    correction = on.correct(second, show="New Hour")
    on.run()
    assert on.status(first)["places"] == ["archive"] and on.status(correction)["state"] == "published"


# Shows that Mixcloud refuses

def test_a_refused_show_is_archived(on):
    add_jingles(on)
    upload = refused(on, edit=edit(jingle_start="Station ID"))
    name = f"chuntfm-upload_{upload}.mp3"
    status = on.status(upload)
    assert (status["state"], status["places"], status["notice"], status["reason"]) == ("published", ["archive"], "mixcloud_refused", "The audio is not valid")
    assert (status["archive_file"], status["mixcloud_key"], status["url"], status["attention"]) == (name, None, None, None)
    assert seconds_of(on.archive / name) == pytest.approx(60, abs=0.2) and lines(on) == OLD_LINES
    assert on.alerts() == [f"refused-{upload}.txt"] and "The audio is not valid" in (on.upload_dir / f"alerts/refused-{upload}.txt").read_text()
    assert on.names("work") == on.names("failed") == []
    assert on.playlist.read_text() == "\n" + entry(on, upload)
    on.run()
    assert len(on.mock.sent()) == 1


@pytest.mark.parametrize("how", ["rate_limit", "500", "drop"])
def test_other_outcomes_are_not_a_refusal(on, how):
    on.mock.uploads, on.mock.retry_after = [how], 10_000
    upload = on.upload()
    for _ in range(5):
        on.run()
    assert on.status(upload)["state"] == ("waiting" if how == "rate_limit" else "failed")
    assert on.names("archive") == sorted(OLD_FILES) and on.playlist.read_text() == "\n"


def test_a_refused_show_waits_for_the_archive(on):
    on.archive.chmod(0o500)
    upload, other = refused(on), refused(on, show="Other")
    on.run()
    assert (on.status(upload)["state"], on.status(upload)["places"]) == ("processing", []) and on.files()
    assert sorted(on.alerts()) == sorted(f"{kind}-{name}.txt" for kind in ("archive", "refused") for name in (upload, other))
    on.withdraw(other)
    on.run()
    on.archive.chmod(0o700)
    on.run()
    assert on.status(upload)["places"] == ["archive"] and on.status(other)["state"] == "withdrawn"
    assert len(on.mock.sent()) == 2 and on.names("archive") == sorted([*OLD_FILES, f"chuntfm-upload_{upload}.mp3"]) and not on.names("work")


def test_switched_off_while_a_refused_show_waits(on):
    on.archive.chmod(0o500)
    upload = refused(on)
    on.archive.chmod(0o700)
    on.configure(archive_handover=False, archive_dir=None)
    on.run()
    assert on.status(upload)["state"] == "failed" and "The audio is not valid" in on.status(upload)["reason"] and len(on.mock.sent()) == 1


@pytest.mark.parametrize("after", [False, True])
def test_an_interrupted_refusal(on, after):
    on.configure(max_uploads_per_day=1000, quiet_hours=None)
    count = 0

    def prepare():
        nonlocal count
        count += 1
        on.mock.uploads = ["invalid"]
        return on.upload(show=f"Show {count}")

    for upload, change in interrupted_runs(on, prepare, after):
        # Stopped before the show was sent: nothing is refused then
        was_sent = len([seen for seen in on.mock.sent() if seen.fields["name"] == on.status(upload)["name"]])
        for _ in range(6):
            on.run()
        sent = len([seen for seen in on.mock.sent() if seen.fields["name"] == on.status(upload)["name"]])
        assert sent <= 1 and was_sent <= sent, change
        status = on.status(upload)
        assert (status["state"], status["places"]) in (("published", ["archive"]), ("failed", [])), change
        assert on.playlist.read_text().count(upload) == len(status["places"]) == on.names("archive").count(f"chuntfm-upload_{upload}.mp3"), change
        assert on.names("work") == [], change


# Additional playlist

def test_the_additional_playlist(on):
    on.published(show="Everywhere")
    assert on.playlist.read_bytes() == b"\n" and stat.S_IMODE(on.playlist.stat().st_mode) == 0o644
    first = refused(on)
    assert on.playlist.read_text() == "\n" + entry(on, first)
    second = refused(on, show="Horns, more; \u8056")
    assert on.playlist.read_text() == "\n" + entry(on, first) + entry(on, second, "Horns, more; \u8056 @ Example FM 2026-12-21")
    on.playlist.unlink()
    on.run()
    assert on.playlist.read_text().count("#EXTINF") == 2 and on.names("nightly") == ["additional.m3u", "downloaded.txt"]


# Deletions

@deletes
@pytest.mark.parametrize(("places", "left"), [(["mixcloud"], ["archive"]), (["archive"], ["mixcloud"]), (["mixcloud", "archive"], [])])
def test_deletions_from_each_place(on, places, left):
    before = contents(on.archive)
    upload = on.published()
    file = (on.archive / FILE).read_bytes()
    on.decide(on.ask_deletion(upload, places))
    on.run()
    status = on.status(upload)
    assert (status["state"], status["places"], status["notice"]) == ("published" if left else "deleted", left, None)
    assert bool(on.mock.shows) == ("mixcloud" in left) and len(on.mock.deleted()) == ("mixcloud" in places)
    after = contents(on.archive)
    assert after.pop(FILE, None) == (hashlib.sha256(file).hexdigest() if "archive" in left else None) and after == before
    assert status["archive_file"] == (FILE if "archive" in left else None) and ("archive_size" in done(on, upload)) == ("archive" in left)
    assert lines(on) == [*OLD_LINES, LINE]
    assert on.playlist.read_text() == "\n" + (entry(on, upload, file=FILE) if left == ["archive"] else "")
    assert on.names("upload/requests") == on.names("state/approvals") == on.alerts() == []


@deletes
def test_one_place_after_the_other(on):
    upload, other = on.published(), refused(on, show="Other")
    on.decide(on.ask_deletion(upload))
    on.run()
    assert on.playlist.read_text().count("#EXTINF") == 2
    on.decide(on.ask_deletion(upload, ["archive"]))
    on.decide(on.ask_deletion(other, ["archive"]))
    on.run()
    assert [on.status(name)["state"] for name in (upload, other)] == ["deleted"] * 2 and on.playlist.read_text() == "\n"
    assert on.names("archive") == sorted(OLD_FILES) and len(on.mock.deleted()) == 1


@deletes
def test_a_file_that_is_already_gone_counts_as_removed(on):
    upload = on.published()
    (on.archive / FILE).rename(on.root / "away.mp3")
    on.decide(on.ask_deletion(upload, ["archive"]))
    on.run()
    assert on.status(upload)["places"] == ["mixcloud"] and not on.alerts()


@deletes
def test_the_daily_limit_counts_each_request_once(on):
    on.configure(max_deletions_per_day=2)
    uploads = [on.published(show=f"Show {number}") for number in range(3)]
    for upload, places in zip(uploads, (["mixcloud", "archive"], ["archive"], ["archive"])):
        on.decide(on.ask_deletion(upload, places))
    on.run()
    on.run()
    assert [on.status(upload)["places"] for upload in uploads] == [[], ["mixcloud"], ["mixcloud", "archive"]]
    on.run(days=1)
    assert on.status(uploads[2])["places"] == ["mixcloud"]


@pytest.mark.parametrize(("asked", "signed"), [
    (["archive"], ["mixcloud"]), (["mixcloud"], ["archive"]), (["mixcloud", "archive"], ["archive"]), (["archive"], ["mixcloud", "archive"]),
])
def test_an_approval_for_other_places(on, asked, signed):
    upload = on.published()
    before = contents(on.archive)
    number = on.ask_deletion(upload, asked)
    on.decide(number, places=signed)
    on.run()
    assert contents(on.archive) == before and on.status(upload)["places"] == ["mixcloud", "archive"] and on.alerts() == [f"decision-{number}.txt"]


def test_a_place_where_the_show_is_not(on):
    on.archive_list.rename(on.root / "away")
    upload = on.published()
    number = on.ask_deletion(upload, ["archive"])
    on.decide(number)
    on.run()
    assert f"decision-{number}.txt" in on.alerts() and on.status(upload)["places"] == ["mixcloud"]


def test_a_refused_deletion_from_the_archive(on):
    upload = refused(on)
    on.decide(on.ask_deletion(upload, ["archive"]), "refuse", reason="We need it")
    on.run()
    assert (on.status(upload)["notice"], on.status(upload)["places"]) == ("deletion_refused", ["archive"])


@pytest.mark.parametrize("case", ["../token", "/etc/hosts", "notes.txt", "example-account_old-show.mp3", None, "link", "folder"])
def test_only_the_own_file_is_ever_removed(on, case):
    upload = on.published()
    if case in ("link", "folder"):
        (on.archive / FILE).rename(on.root / "victim.mp3")
        (on.archive / FILE).symlink_to(on.root / "victim.mp3") if case == "link" else (on.archive / FILE).mkdir()
    else:
        path = on.done / f"{upload}.json"
        job = json.loads(path.read_text())
        job["record"]["archive_file"] = case
        path.write_text(json.dumps(job))
    names = on.names("archive")
    number = on.ask_deletion(upload, ["archive"])
    on.decide(number)
    on.run()
    status = on.status(upload)
    assert on.names("archive") == names and (on.root / "token").exists() and on.alerts() == [f"deletion-{number}.txt"]
    assert (status["state"], status["places"], status["notice"]) == ("published", ["mixcloud", "archive"], "deletion_failed")


@deletes
def test_a_file_that_cannot_be_removed(on):
    upload = on.published()
    on.decide(on.ask_deletion(upload, ["mixcloud", "archive"]))
    on.archive.chmod(0o500)
    on.run()
    on.archive.chmod(0o700)
    assert (on.status(upload)["places"], on.status(upload)["notice"]) == (["archive"], "deletion_failed") and (on.archive / FILE).exists()


def test_no_archive_deletion_while_the_handover_is_off(on):
    upload = on.published()
    on.configure(archive_handover=False)
    on.decide(on.ask_deletion(upload, ["archive"]))
    on.run()
    assert on.status(upload)["notice"] == "deletion_failed" and (on.archive / FILE).exists() and not on.mock.deleted()


@deletes
def test_a_show_deleted_on_mixcloud_before_it_was_archived(on):
    on.archive_list.rename(on.root / "away")
    upload = on.published()
    on.decide(on.ask_deletion(upload))
    on.run()
    (on.root / "away").rename(on.archive_list)
    on.run()
    assert on.status(upload)["state"] == "deleted" and on.names("work") == [] and lines(on) == OLD_LINES
    assert on.playlist.read_text() == "\n"


@deletes
def test_a_later_show_with_the_same_address_takes_the_file_over(on):
    first = on.published()
    on.decide(on.ask_deletion(first))
    on.run()
    pending = on.ask_deletion(first, ["archive"])
    second = on.published(audio=on.sounds.wav)
    assert on.status(second)["mixcloud_key"] == on.status(first)["mixcloud_key"]
    assert (on.status(first)["state"], on.status(first)["places"]) == ("deleted", []) and on.status(second)["places"] == ["mixcloud", "archive"]
    assert on.playlist.read_text() == "\n" and lines(on) == [*OLD_LINES, LINE]
    on.run()
    assert f"{pending}.json" not in on.names("upload/requests") and (on.archive / FILE).exists()


@deletes
@pytest.mark.parametrize("after", [False, True])
def test_an_interrupted_deletion_from_both_places(on, after):
    on.configure(max_uploads_per_day=1000, max_deletions_per_day=1000, quiet_hours=None)
    count = 0

    def prepare():
        nonlocal count
        count += 1
        upload = on.published(show=f"Show {count}")
        on.decide(on.ask_deletion(upload, ["mixcloud", "archive"]))
        return upload

    for upload, change in interrupted_runs(on, prepare, after):
        for _ in range(2):
            on.run()
        status, key = on.status(upload), on.status(upload)["mixcloud_key"]
        name = f"example-account_{key.split('/')[2]}.mp3"
        # Stopped before the delete request was sent, but after it was noted: nothing is removed
        assert (status["state"], on.mock.deleted().count(key), name in on.names("archive")) in (("deleted", 1, False), ("published", 0, True)), change
        assert on.names("upload/requests") == on.names("state/approvals") == [], change


def test_a_refusal_of_the_login_is_no_refused_show(on):
    on.mock.uploads = ["forbidden"]
    upload = on.upload()
    on.run()
    status = on.status(upload)
    assert (status["state"], status["places"], status["archive_file"]) == ("failed", [], None)
    assert "Not allowed" in status["reason"]
    assert on.names("archive") == sorted(OLD_FILES) and lines(on) == OLD_LINES and on.playlist.read_text() == "\n"


@deletes
def test_a_note_from_before_places_were_kept(on):
    on.configure(max_deletions_per_day=0)
    upload = on.published()
    on.decide(on.ask_deletion(upload, ["mixcloud"]))
    on.run()
    (note,) = (on.root / "state/approvals").iterdir()
    content = json.loads(note.read_text())
    del content["places"]
    note.write_text(json.dumps(content))
    on.configure(max_deletions_per_day=10)
    on.run()
    status = on.status(upload)
    assert (status["state"], status["places"]) == ("published", ["archive"]) and on.mock.deleted() == [status["mixcloud_key"]]
    assert (on.archive / status["archive_file"]).exists()
