"""Everything in the upload folder can be wrong or forged."""

import json
import os
import shutil

import process
import pytest
from conftest import PNG, TOKEN
from publisher import files


@pytest.fixture
def opened(monkeypatch):
    """The real paths of all files that the cron job opens itself."""
    seen, real = [], os.open

    def watch(path, flags, mode=0o777, *, dir_fd=None):
        descriptor = real(path, flags, mode, dir_fd=dir_fd)
        seen.append(os.stat(descriptor).st_ino)
        return descriptor

    monkeypatch.setattr(os, "open", watch)
    return seen


def rejected(world, upload):
    assert not world.mock.sent()
    assert world.status(upload)["state"] == "failed"
    assert f"failed-{upload}.txt" in world.alerts()
    return True


@pytest.mark.parametrize("name", ["audio.mp3", "cover.png", "meta.json"])
def test_a_link_in_a_folder_is_never_read(world, opened, name):
    secret = world.root / "secret-target"
    secret.write_text(TOKEN)
    upload = world.upload(cover=PNG)
    path = world.upload_dir / "queue" / upload / name
    path.unlink()
    path.symlink_to(secret)
    world.run()
    assert rejected(world, upload)
    assert os.stat(secret).st_ino not in opened
    assert secret.read_text() == TOKEN


def test_a_link_to_the_token_as_cover_or_audio(world):
    upload = world.upload()
    audio = world.upload_dir / "queue" / upload / "audio.mp3"
    audio.unlink()
    audio.symlink_to(world.root / "token")
    world.run()
    assert rejected(world, upload) and (world.root / "token").exists()


def test_a_link_as_folder(world):
    upload = world.upload()
    folder = world.upload_dir / "queue" / upload
    outside = world.root / "outside"
    shutil.move(folder, outside)
    folder.symlink_to(outside)
    world.run()
    assert rejected(world, upload)
    assert sorted(os.listdir(outside)) == ["audio.mp3", "meta.json"]


def test_unexpected_things_in_a_folder(world):
    uploads = [world.upload() for _ in range(5)]
    folders = [world.upload_dir / "queue" / upload for upload in uploads]
    (folders[0] / "extra.txt").write_text("x")
    (folders[1] / "sub").mkdir()
    (folders[2] / "cover.jpg").write_bytes(PNG)  # not announced
    os.link(folders[3] / "audio.mp3", world.upload_dir / "incoming/second-name")
    (folders[4] / "audio.mp3").unlink()
    os.mkfifo(folders[4] / "audio.mp3")
    world.run()
    assert all(rejected(world, upload) for upload in uploads)


def test_strange_entries_in_the_folders(world):
    for folder in ("queue", "requests", "decisions", "incoming", "status"):
        (world.upload_dir / folder / "x y").mkdir()
        (world.upload_dir / folder / "1.json").symlink_to(world.root / "token")
    upload = world.upload()
    assert world.run() == 0
    assert world.status(upload)["state"] == "published"
    assert "queue.txt" in world.alerts()


HLS = "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:60\n#EXTINF:60,\n{}\n#EXT-X-ENDLIST\n"


@pytest.mark.parametrize("content", [HLS, "ffconcat version 1.0\nfile '{}'\n", "#EXTM3U\n#EXTINF:60,\nfile:{}\n", "just some text\n" * 500])
@pytest.mark.parametrize("ending", ["mp3", "m4a", "wav"])
def test_playlists_and_other_files(world, tmp_path, content, ending):
    fake = tmp_path / f"fake.{ending}"
    fake.write_text(content.format(world.sounds.mp3))
    upload = world.upload(fake)
    world.run()
    assert rejected(world, upload)
    assert "not audio" in world.status(upload)["reason"]


def test_other_codecs_and_containers(world, tmp_path):
    video = world.sounds.make("other.mkv", "-c:a", "libmp3lame")
    shutil.copy(video, tmp_path / "show.mp3")
    shutil.copy(world.sounds.make("layer2.mp2"), tmp_path / "two.mp3")
    uploads = [world.upload(tmp_path / name) for name in ("show.mp3", "two.mp3")]
    world.run()
    assert all(rejected(world, upload) for upload in uploads)


TRACK = {"start": 1, "artist": "A", "title": "B"}


@pytest.mark.parametrize("changes", [
    {"id": "../../state"}, {"id": "a" * 32}, {"name": "Other name"}, {"name": 5}, {"ext": "wav"}, {"ext": "../mp3"}, {"ext": None},
    {"key_id": "../../token"}, {"key_id": None}, {"cover": "../cover.png"}, {"cover": "cover.jpg"}, {"size": 1}, {"size": "9"}, {"size": True},
    {"state": "published"}, {"state": "done"}, {"created": "2026-12-26"}, {"created": "2026-1-6T1:1:1Z"}, {"finished": None}, {"edit": None},
    {"edit": {"start": -1, "end": None, "jingle_start": None, "jingle_end": None}}, {"type": "other"}, {"places": ["moon"]}, {"host": "a\nb"},
    {"details": {}}, {"details.tags": ["a"] * 6}, {"details.tags": [""]}, {"details.description": "x" * 1001}, {"details.description": "a\x00b"},
    {"details.date": "2026-02-30"}, {"details.tracklist": [TRACK] * 501}, {"details.tracklist": [{**TRACK, "start": "1"}]},
    {"details.tracklist": [{**TRACK, "title": "\ud800"}]}, {"details.name": "x" * 101, "name": "x" * 101},
    {"details.hosts": ["a", "b", "c"]}, {"details.hosts": ["pola", "Pola"]}, {"details.hosts": ["a b"]}, {"details.hosts": [""]},
    {"details.hosts": ["x" * 51]}, {"details.hosts": ["pola\n"]}, {"details.hosts": ["p\u00f6la"]}, {"details.hosts": ["../x"]},
    {"details.hosts": [5]}, {"details.hosts": "pola"}, {"details.hosts": None}, {"hosts_tagged": "pola"}, {"hosts_tagged": ["a", "b", "c"]},
    {"targets": None}, {"targets": []}, {"targets": "archive"}, {"targets": ["moon"]}, {"targets": ["archive", "mixcloud"]}, {"targets": [["archive"]]},
    {"targets": ["archive", "archive"]}, {"targets": ["mixcloud", "archive", "archive"]}, {"targets": {"archive": True}}, {"targets": True},
    {"targets": ["archive"], "details.hosts": ["pola"]},
    {"targets": ["archive"], "edit": {"start": None, "end": None, "jingle_start": "Station ID", "jingle_end": None}},
    {"targets": ["archive"], "edit": {"start": None, "end": None, "jingle_start": None, "jingle_end": "Bye"}},
], ids=str)
def test_forged_values(world, changes):
    meta = world.meta(world.sounds.mp3)
    world.last_id -= 1
    for name, value in changes.items():
        target = meta["details"] if name.startswith("details.") else meta
        target[name.removeprefix("details.")] = value
    upload = world.upload(raw=json.dumps(meta))
    world.run()
    assert rejected(world, upload)


@pytest.mark.parametrize("raw", ["", "[]", "{", "null", "[" * 100_000, '{"id": NaN}', "x" * 2_100_000])
def test_damaged_json(world, raw):
    upload = world.upload(raw=raw or " ")
    world.run()
    assert rejected(world, upload)


def test_unknown_fields_and_results_are_not_taken_over(world):
    meta = {**world.meta(world.sounds.mp3), "unlisted": True, "mixcloud_key": "/example-account/other/", "places": ["archive"], "length": 5,
            "url": "https://example.org/", "notice": "gone", "hosts_tagged": ["pola"]}
    meta["details"]["hosts-0-username"] = "x"
    world.last_id -= 1
    upload = world.upload(raw=json.dumps(meta))
    world.run()
    status = world.status(upload)
    assert "unlisted" not in status and "hosts-0-username" not in status["details"]
    assert (status["places"], status["length"], status["notice"]) == (["mixcloud"], 60, None)
    assert status["hosts_tagged"] == []
    assert status["mixcloud_key"] == world.mock.shows[0]["key"]


def test_a_forged_status_file_changes_nothing(world):
    upload = world.upload()
    world.write(f"status/{upload}.json", {**world.status(upload), "name": "Forged", "state": "published"})
    (world.upload_dir / "status" / f"{upload}.json.tmp").symlink_to(world.root / "token")
    world.run()
    assert world.status(upload)["name"] == "Fog Horn Hour @ Example FM 2026-12-21"
    assert (world.root / "token").read_text().strip() == TOKEN


def test_the_daily_limit_holds_for_jobs_in_the_queue(world):
    world.configure(max_uploads_per_day=3)
    uploads = [world.upload(created=f"2026-12-{day}T10:00:00Z") for day in (20, 21, 22, 23, 24)]
    world.run()
    assert len(world.mock.sent()) == 3
    assert [world.status(upload)["state"] for upload in uploads] == ["published"] * 3 + ["failed"] * 2
    assert len(world.alerts()) == 2
    world.run()
    assert len(world.mock.sent()) == 3
    # The next day the station moves one back
    shutil.move(world.failed / uploads[3], world.upload_dir / "queue" / uploads[3])
    world.run(days=1)
    assert world.status(uploads[3])["state"] == "published" and len(world.mock.sent()) == 4


def test_the_daily_limit_counts_the_day_in_created(world):
    world.configure(max_uploads_per_day=2)
    created = "2026-12-24T10:00:00Z"
    states = []
    for _ in range(3):
        upload = world.upload(created=created)
        world.run(days=1)
        states.append(world.status(upload)["state"])
    assert states == ["published", "published", "failed"]


def test_an_id_that_is_known_is_not_processed_again(world):
    upload = world.published()
    copy = world.upload_dir / "queue" / upload
    world.last_id -= 1
    world.upload()
    world.run()
    assert copy.exists() and len(world.mock.sent()) == 1 and world.alerts() == [f"known-{upload}.txt"]


@pytest.mark.parametrize("user", ["someone-else", ""])
def test_a_wrong_account_stops_the_run(world, user):
    world.mock.user = user
    upload = world.upload()
    status = world.status(upload)
    number = world.withdraw(upload)
    assert world.run() == 1
    assert world.names("upload/queue") == [upload] and world.names("upload/requests") == [f"{number}.json"]
    assert world.status(upload) == status and world.names("upload/status") == [f"{upload}.json"]
    assert world.names("work") == [] and [seen.path for seen in world.mock.requests] == ["/me/"]
    assert world.alerts() == ["account.txt"]
    (world.upload_dir / "alerts/account.txt").unlink()  # the web host mailed it
    world.run()
    assert world.alerts() == []


def test_a_wrong_token_and_an_unreachable_account_stop_the_run(world):
    (world.root / "token").write_text("other")
    world.upload()
    assert world.run() == 1
    world.configure(mixcloud_api="http://127.0.0.1:1")
    assert world.run() == 1
    assert world.alerts() == ["mixcloud.txt"] and len(world.names("upload/queue")) == 1


def test_only_one_run_at_a_time(world):
    inner = []
    world.mock.on_upload = lambda: inner.append(process.main(world.settings, world.clock))
    world.upload()
    world.run()
    assert inner == [0] and [seen.path for seen in world.mock.requests].count("/me/") == 1


def test_an_error_in_one_show_does_not_stop_the_others(world, monkeypatch):
    first, second = world.upload(), world.upload()
    real = files.move

    def move(source, target):
        if source.name == first:
            raise PermissionError(first)
        real(source, target)

    monkeypatch.setattr(files, "move", move)
    assert world.run() == 0
    assert world.status(second)["state"] == "published" and world.alerts() == [f"error-{first}.txt"]


def test_incoming_is_cleaned_up(world):
    old, new, orphan = (world.upload() for _ in range(3))
    long_ago = world.clock().timestamp() - 90_000
    for upload in (old, new, orphan):
        folder = world.upload_dir / "incoming" / upload
        shutil.move(world.upload_dir / "queue" / upload, folder)
        if upload != new:
            for path in (*folder.iterdir(), folder):
                os.utime(path, (long_ago, long_ago))
        else:
            os.utime(folder / "audio.mp3", (world.clock().timestamp(),) * 2)
    (world.upload_dir / f"status/{orphan}.json").unlink()
    world.run()
    assert world.names("upload/incoming") == [new]
    assert world.names("upload/status") == [f"{new}.json", "cron.json"]


def test_incoming_does_not_remove_the_status_of_a_published_show(world):
    upload = world.published()
    folder = world.upload_dir / "incoming" / upload
    folder.mkdir()
    os.utime(folder, (0, 0))
    world.run()
    assert not folder.exists() and world.status(upload)["state"] == "published"


def test_failed_shows_are_kept_for_14_days(world):
    upload = world.upload(size=1)
    world.run()
    world.run(days=13)
    assert world.names("failed") == [upload, f"{upload}.json"]
    world.run(days=2)
    assert world.names("failed") == []
