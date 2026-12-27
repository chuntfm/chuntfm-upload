"""New shows from queue/ to Mixcloud."""

import hashlib
import json
import os
import stat
from datetime import timedelta

import pytest
from conftest import PNG, seconds_of, tones_in
from publisher import shows
from publisher.mixcloud import Mixcloud


def sent_file(world, folder, index=0):
    path = folder / f"sent-{index}.bin"
    path.write_bytes(world.mock.sent()[index].files["mp3"])
    return path


def test_an_unedited_mp3_is_sent_unchanged(world):
    upload = world.upload(cover=PNG)
    assert world.run() == 0
    [seen] = world.mock.sent()
    assert seen.files["mp3"] == world.sounds.mp3.read_bytes()
    assert seen.files["picture"] == PNG
    assert seen.fields == {
        "name": "Fog Horn Hour @ Example FM 2026-12-21", "description": "Horns.\nAnd fog.", "tags-0-tag": "ambient", "tags-1-tag": "dub",
        "sections-0-artist": "A", "sections-0-song": "One", "sections-1-artist": "B", "sections-1-song": "Two", "sections-1-start_time": "12",
    }
    status = world.status(upload)
    key = world.mock.shows[0]["key"]
    assert (status["state"], status["places"], status["mixcloud_key"], status["length"]) == ("published", ["mixcloud"], key, 60)
    assert status["url"] == f"https://www.mixcloud.com{key}"
    done = json.loads((world.done / f"{upload}.json").read_text())
    assert done["record"] == status
    assert world.names("work") == world.names("failed") == world.names("upload/queue") == world.alerts() == []


def test_status_keeps_what_the_api_wrote(world):
    upload = world.upload()
    before = world.status(upload)
    world.run()
    after = world.status(upload)
    changed = {name for name in before if before[name] != after[name]}
    assert changed == {"state", "since", "length", "url", "mixcloud_key", "places", "hosts_tagged"}


def test_cut_and_tracklist(world, tmp_path):
    tracks = [{"start": start, "artist": "A", "title": f"at {start}"} for start in (0, 4.9, 5, 20.7, None, 50, 58)]
    details = {**world.meta(world.sounds.mp3)["details"], "tracklist": tracks}
    upload = world.upload(edit={"start": 5, "end": 50.0, "jingle_start": None, "jingle_end": None}, details=details)
    world.run()
    path = sent_file(world, tmp_path)
    assert seconds_of(path) == pytest.approx(45, abs=0.2)
    assert tones_in(path) == pytest.approx([5, 40], abs=0.2)
    fields = world.mock.sent()[0].fields
    assert [(fields[f"sections-{n}-song"], fields.get(f"sections-{n}-start_time")) for n in range(3)] == [("at 5", "0"), ("at 20.7", "15"), ("at None", None)]
    assert "sections-3-song" not in fields
    assert world.status(upload)["length"] == 45


def test_the_track_playing_at_the_cut_starts_with_the_show():
    tracks = [{"start": start, "artist": "A", "title": f"at {start}"} for start in (0, 3, 20, 55)]
    cut = {"start": 5.0, "end": 50.0, "length": 60.0, "intro": 4}
    assert [(track["title"], track["start"]) for track in shows.shifted_tracks(tracks, cut)] == [("at 3", 4), ("at 20", 19)]


def test_jingles_shift_the_tracklist(world, tmp_path):
    world.configure(jingles_dir=world.root / "jingles")
    (world.root / "jingles/Station ID.wav").write_bytes(world.sounds.tone("intro.wav", 4).read_bytes())
    (world.root / "jingles/Bye.mp3").write_bytes(world.sounds.tone("outro.mp3", 3).read_bytes())
    upload = world.upload(edit={"start": 5, "end": 50, "jingle_start": "Station ID", "jingle_end": "Bye"})
    world.run()
    assert seconds_of(sent_file(world, tmp_path)) == pytest.approx(52, abs=0.3)
    assert world.mock.sent()[0].fields["sections-1-start_time"] == "11"
    assert world.status(upload)["length"] == 45
    assert world.names("upload/jingles") == []


def test_a_missing_jingle_is_not_left_out(world):
    upload = world.upload(edit={"start": None, "end": None, "jingle_start": "../token", "jingle_end": None})
    world.run()
    assert world.status(upload)["state"] == "failed" and not world.mock.sent()


def test_other_formats_become_mp3(world, tmp_path):
    world.upload(world.sounds.make("show.flac"))
    world.upload(world.sounds.make("show.m4a"))
    world.upload(world.sounds.make("show.ogg", "-c:a", "libopus"))
    world.upload(world.sounds.wav)
    world.upload(world.sounds.make("show.aiff"))
    world.run()
    assert len(world.mock.sent()) == 5
    for index in range(5):
        path = sent_file(world, tmp_path, index)
        assert path.read_bytes()[:3] == b"ID3" or path.read_bytes()[0] == 0xFF
        assert tones_in(path) == pytest.approx([10, 45], abs=0.2)


def test_shows_are_sent_in_order_of_finished(world):
    world.upload(show="Second", finished="2026-12-26T11:00:00Z")
    world.upload(show="First", finished="2026-12-26T10:00:00Z")
    world.run()
    assert [seen.fields["name"][:5] for seen in world.mock.sent()] == ["First", "Secon"]


@pytest.mark.parametrize(("edit", "word"), [({"start": 0, "end": 20}, "short"), ({"start": 100, "end": None}, "short"), ({}, "long")])
def test_length_after_the_cut(world, edit, word):
    world.configure(max_hours=55 / 3600)
    upload = world.upload(edit={"start": None, "end": None, "jingle_start": None, "jingle_end": None, **edit})
    world.run()
    status = world.status(upload)
    assert status["state"] == "failed" and word in status["reason"] and not world.mock.sent()


def test_a_long_file_is_accepted_if_the_cut_is_short_enough(world):
    world.configure(max_hours=55 / 3600)
    upload = world.upload(edit={"start": 10, "end": None, "jingle_start": None, "jingle_end": None})
    world.run()
    assert world.status(upload)["state"] == "published"


def test_modes_and_no_temporary_files(world):
    upload, _ = world.flagged()
    other = world.upload(size=1)
    world.run()
    paths = [world.upload_dir / "status" / name for name in (f"{upload}.json", f"{other}.json", "cron.json")]
    paths += list((world.upload_dir / "alerts").iterdir())
    assert len(paths) == 4
    assert {stat.S_IMODE(path.stat().st_mode) for path in paths} == {0o660}
    assert stat.S_IMODE((world.failed / other).stat().st_mode) == 0o2770  # can be moved back and is still usable
    own = [*world.work.glob("*.json"), *world.failed.glob("*.json"), *world.state.glob("*.json")]
    assert len(own) >= 4 and {stat.S_IMODE(path.stat().st_mode) for path in own} == {0o600}
    assert not list(world.root.rglob("*.tmp"))


def test_files_appear_in_one_step(world, monkeypatch):
    """The final name is only ever the target of a rename from <name>.tmp."""
    renamed, real = [], os.replace
    monkeypatch.setattr(os, "replace", lambda source, target: (renamed.append((str(source), str(target))), real(source, target)))
    upload = world.upload()
    world.run()
    assert all(source == f"{target}.tmp" for source, target in renamed)
    targets = {target for _, target in renamed}
    assert {str(world.upload_dir / "status" / f"{upload}.json"), str(world.upload_dir / "status/cron.json")} <= targets


def test_cron_json(world):
    world.run()
    assert json.loads((world.upload_dir / "status/cron.json").read_text()) == {
        "last_run": "2026-12-26T12:20:00Z", "last_check": None, "manages_archive": False,
    }
    world.hand_over()
    upload = world.upload()
    world.run()
    assert json.loads((world.upload_dir / "status/cron.json").read_text())["manages_archive"] is True
    assert world.status(upload)["places"] == ["mixcloud", "archive"]


def test_audio_is_deleted_only_after_verification(world):
    world.mock.uploads = ["late"]
    upload = world.upload(edit={"start": 5, "end": None, "jingle_start": None, "jingle_end": None})
    world.run()
    assert len(world.files()) == 2 and world.status(upload)["state"] == "processing"
    assert not world.names("done")
    world.run()
    assert len(world.files()) == 2
    world.run()
    assert not world.files() and world.status(upload)["state"] == "published" and len(world.mock.sent()) == 1


def test_a_wrong_length_on_mixcloud_is_not_a_success(world):
    upload = world.upload()
    real = world.mock.add
    world.mock.add = lambda name, length, **more: real(name, length + 10, **more)
    for _ in range(5):
        world.run()
    assert world.status(upload)["attention"] == "check" and world.files() and len(world.mock.sent()) == 1


def test_a_length_that_is_not_reported_is_accepted(world):
    world.mock.reports_length = False
    upload = world.upload()
    world.run()
    assert world.status(upload)["state"] == "published"


def test_the_upload_is_not_read_into_memory(world, tmp_path, monkeypatch):
    """The file is read in blocks."""
    from publisher import mixcloud
    sizes, real = [], mixcloud.files.open_file

    class Watched:
        def __init__(self, file):
            self.file = file

        def __getattr__(self, name):
            return getattr(self.file, name)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.file.close()

        def read(self, size=-1):
            sizes.append(size)
            return self.file.read(size)

    monkeypatch.setattr(mixcloud.files, "open_file", lambda path, folder=None: Watched(real(path, folder)) if str(path).endswith("mp3") else real(path, folder))
    world.upload()
    world.run()
    assert len(world.mock.sent()) == 1 and sizes and set(sizes) == {mixcloud.BLOCK}
    assert hashlib.sha256(world.mock.sent()[0].files["mp3"]).digest() == hashlib.sha256(world.sounds.mp3.read_bytes()).digest()


def test_the_next_show_waits_until_mixcloud_lists_the_one_before(world):
    """Mixcloud keeps only one of two uploads that follow each other within seconds."""
    world.mock.settle = 11
    times = []
    world.mock.on_upload = lambda: times.append(world.clock())
    first = world.upload(show="First", finished="2026-12-26T10:00:00Z")
    second = world.upload(show="Second", finished="2026-12-26T11:00:00Z")
    world.run()
    assert [world.status(upload)["state"] for upload in (first, second)] == ["published", "published"]
    assert (times[1] - times[0]).total_seconds() >= 11
    assert [show["name"][:5] for show in world.mock.shows] == ["First", "Secon"]


def test_a_run_goes_on_if_a_sent_show_does_not_appear(world):
    world.mock.uploads = ["late"]
    times = []
    world.mock.on_upload = lambda: times.append(world.clock())
    missing = world.upload(show="First", finished="2026-12-26T10:00:00Z")
    following = world.upload(show="Second", finished="2026-12-26T11:00:00Z")
    world.run()
    assert world.status(missing)["state"] == "processing" and world.status(following)["state"] == "published"
    assert 90 <= (times[1] - times[0]).total_seconds() < 120 and len(world.mock.sent()) == 2


def capital(name: str) -> str:
    return name[:1].upper() + name[1:]


@pytest.mark.parametrize("how", ["ok", "no_key", "answer_lost"])
def test_mixcloud_writes_the_name_with_a_capital_letter(world, how):
    world.mock.rename, world.mock.uploads = capital, [how]
    upload = world.upload(show="winter walk")
    for _ in range(3):
        world.run()
    status = world.status(upload)
    assert status["state"] == "published" and status["name"].startswith("winter walk") and len(world.mock.sent()) == 1
    assert world.mock.shows[0]["name"].startswith("Winter walk")


def test_a_show_with_a_key_is_known_whatever_its_name(world):
    world.mock.rename = lambda name: "Another name"
    upload = world.upload()
    world.run()
    status = world.status(upload)
    assert status["state"] == "published" and status["mixcloud_key"] == world.mock.shows[0]["key"] and len(world.mock.sent()) == 1


def test_without_a_key_only_signs_may_differ_in_the_name(world):
    world.mock.rename = lambda name: name.replace("@", "at") if name.startswith("Fog") else name.replace(" @ ", "  -  ").upper()
    world.mock.uploads = ["no_key", "no_key"]
    other = world.upload()
    upload = world.upload(show="Second", finished="2026-12-26T11:00:00Z")
    for _ in range(3):
        world.run()
    assert world.status(upload)["state"] == "published" and world.status(other)["state"] == "processing"
    assert len(world.mock.sent()) == 2


@pytest.mark.parametrize("what", ["length", "created"])
def test_a_key_of_another_show_is_not_trusted(world, monkeypatch, what):
    first = world.published(show="First")
    older = world.mock.add("Old", 60, created=world.clock() - timedelta(hours=2))
    longer = world.mock.add("Long", 500)
    wrong = {"length": longer, "created": older}[what]
    monkeypatch.setattr(Mixcloud, "upload", lambda self, fields, audio, picture, before: before() or wrong)
    upload = world.upload(show="Second", finished="2026-12-26T11:00:00Z")
    world.run()
    assert world.status(upload)["state"] == "processing" and world.status(first)["state"] == "published"
