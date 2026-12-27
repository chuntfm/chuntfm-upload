"""Corrections: new details for a show that is already published."""

import json
import os
import shutil

import pytest
from conftest import PNG
from publisher.mixcloud import Mixcloud
from test_outcomes import Interrupted, interrupted_runs

TRACKS = [{"start": 30, "artist": "C", "title": "Three"}, {"start": None, "artist": "D", "title": "Four"}]
OLD_NAME, NEW_NAME = "Fog Horn Hour @ Example FM 2026-12-21", "New Hour @ Example FM 2026-12-21"


def done(world, upload):
    return json.loads((world.done / f"{upload}.json").read_text())


def end(world, correction):
    status = world.status(correction)
    return status["state"], status["notice"]


def is_unchanged(world, upload):
    return world.mock.shows[0]["name"] == done(world, upload)["record"]["name"] == world.status(upload)["name"] == OLD_NAME


# What a correction changes

def test_a_correction_changes_the_show_everywhere(world):
    upload = world.published()
    before, show = world.status(upload), dict(world.mock.shows[0])
    correction = world.correct(upload, show="New Hour", description="Bells.", tags=["drone"], tracklist=TRACKS)
    details = world.status(correction)["details"]
    world.run()
    assert world.mock.shows == [{
        **show, "name": NEW_NAME, "description": "Bells.", "tags": ["drone"],
        "sections": [{"artist": "C", "song": "Three", "start_time": "30"}, {"artist": "D", "song": "Four"}],
    }]
    assert world.status(upload) == done(world, upload)["record"] == {**before, "name": NEW_NAME, "details": details}
    assert end(world, correction) == ("published", None) and world.status(correction)["places"] == []
    assert world.names("work") == world.names("failed") == world.names("upload/queue") == world.alerts() == []
    world.run()
    assert len(world.mock.edited()) == len(world.mock.sent()) == 1


def test_the_request_holds_only_allowed_fields(world):
    world.correct(world.published(cover=PNG), cover=PNG, tags=["a", "b"], tracklist=TRACKS)
    world.run()
    [seen] = world.mock.edited()
    assert list(seen.files) == ["picture"]
    assert seen.fields.keys() == {
        "name", "description", "tags-0-tag", "tags-1-tag", "sections-0-artist", "sections-0-song", "sections-0-start_time",
        "sections-1-artist", "sections-1-song",
    }


@pytest.mark.parametrize("name", ["publish", "unlisted", "hosts-2-username", "hosts-0-name", "tags-5-tag", "mp3", "picture"])
def test_the_client_refuses_other_fields(world, name):
    with pytest.raises(ValueError):
        Mixcloud(world.settings, world.clock).edit_show("/example-account/show/", [(name, "x")], None, lambda: None)
    assert not world.mock.requests


@pytest.mark.parametrize("key", ["/someone-else/show/", "/example-account/../", "/example-account/", "/example-account/a/b/", None])
def test_the_client_changes_only_shows_of_the_station(world, key):
    with pytest.raises(ValueError):
        Mixcloud(world.settings, world.clock).edit_show(key, [("name", "x")], None, lambda: None)
    assert not world.mock.requests


def test_a_new_cover_replaces_the_old_one(world):
    upload = world.published(cover=PNG)
    world.correct(upload, cover=PNG + b"new")
    world.run()
    assert world.mock.shows[0]["picture"] == PNG + b"new"


@pytest.mark.parametrize("forged", [None, {"new_cover": False}])
def test_without_a_new_cover_the_old_one_stays(world, forged):
    upload = world.published(cover=PNG)
    correction = world.correct(upload, cover=PNG + b"other" if forged else None, forged=forged)
    world.run()
    assert end(world, correction) == ("published", None)
    assert not world.mock.edited()[0].files and world.mock.shows[0]["picture"] == PNG


def test_times_are_shifted_by_the_cut_and_the_jingle(world):
    world.configure(jingles_dir=world.root / "jingles")
    (world.root / "jingles/Station ID.wav").write_bytes(world.sounds.tone("intro.wav", 4).read_bytes())
    upload = world.published(edit={"start": 5, "end": 50, "jingle_start": "Station ID", "jingle_end": None})
    tracks = [{"start": start, "artist": "A", "title": f"at {start}"} for start in (0, 3, 20.7, 55)]
    world.correct(upload, tracklist=tracks)
    world.run()
    assert [(section["song"], section["start_time"]) for section in world.mock.shows[0]["sections"]] == [("at 3", "4"), ("at 20.7", "19")]
    assert world.status(upload)["details"]["tracklist"] == tracks


def test_tags_tracks_and_description_can_be_removed(world):
    upload = world.published()
    world.correct(upload, description="", tags=[], tracklist=[])
    world.run()
    show = world.mock.shows[0]
    assert (show["description"], show["tags"], show["sections"]) == ("", [], [])
    assert world.mock.edited()[0].fields == {
        "name": OLD_NAME, "description": "", "tags-0-tag": "", "sections-0-artist": "", "sections-0-song": "", "sections-0-start_time": "",
    }
    # The next correction has nothing to remove
    world.correct(upload, show="New Hour")
    world.run()
    assert world.mock.edited()[1].fields == {"name": NEW_NAME, "description": ""}


# Shows that are gone

def test_a_correction_of_an_unknown_show_fails(world):
    correction = world.correct("f" * 32)
    world.run()
    assert end(world, correction) == ("failed", "gone") and world.status(correction)["reason"]
    assert not world.mock.edited() and world.alerts() == [f"failed-{correction}.txt"]


@pytest.mark.deletes
def test_corrections_run_after_deletions(world):
    upload = world.published()
    world.decide(world.ask_deletion(upload))
    correction = world.correct(upload, cover=PNG, show="New Hour")
    world.run()
    assert world.status(upload)["state"] == "deleted" and world.status(upload)["name"] == OLD_NAME
    assert end(world, correction) == ("failed", "gone") and not world.mock.edited() and not world.alerts()
    assert world.names("work") == [] and world.names("failed") == [f"{correction}.json"]


def test_a_show_that_is_gone_on_mixcloud(world):
    upload = world.published()
    before = world.status(upload)
    world.mock.shows.clear()
    correction = world.correct(upload, show="New Hour")
    world.run()
    assert end(world, correction) == ("failed", "gone") and len(world.mock.edited()) == 1
    assert world.status(upload) == done(world, upload)["record"] == before


def test_a_later_show_with_the_same_address_is_not_changed(world):
    first = world.published()
    world.mock.shows.clear()
    second = world.published()
    assert world.status(first)["mixcloud_key"] == world.status(second)["mixcloud_key"]
    correction = world.correct(first, show="New Hour")
    world.run()
    assert end(world, correction) == ("failed", "gone") and not world.mock.edited()


# Outcomes

@pytest.mark.parametrize("how", ["refused", "refused_200"])
def test_a_refused_correction_fails_at_once(world, how):
    upload = world.published()
    world.mock.edits = [how]
    correction = world.correct(upload, cover=PNG, show="New Hour")
    world.run()
    world.run()
    assert end(world, correction) == ("failed", None) and len(world.mock.edited()) == 1
    assert world.status(correction)["reason"] == "Mixcloud did not accept these changes: The name is not valid"
    assert is_unchanged(world, upload) and world.alerts() == [f"failed-{correction}.txt"]
    assert world.names("work") == [] and world.names("failed") == [f"{correction}.json"]
    world.run(days=15)
    assert world.names("failed") == []


def test_a_correction_waits_for_the_rate_limit(world):
    upload = world.published()
    world.mock.edits, world.mock.retry_after = ["rate_limit"], 1800
    correction = world.correct(upload, show="New Hour")
    for _ in range(2):
        world.run()
        assert (world.status(correction)["state"], world.status(correction)["rate_limited"]) == ("waiting", True)
        assert len(world.mock.edited()) == 1
    world.run()
    assert end(world, correction) == ("published", None) and not world.status(correction)["rate_limited"]
    assert world.mock.shows[0]["name"] == NEW_NAME and not world.alerts()


@pytest.mark.parametrize("how", ["500", "500_done", "answer_lost"])
def test_a_correction_without_a_clear_answer_is_sent_again(world, how):
    upload = world.published()
    world.mock.edits = [how] * 2
    correction = world.correct(upload, show="New Hour")
    for _ in range(2):
        world.run()
        assert world.status(correction)["state"] == "processing" and world.status(upload)["name"] == OLD_NAME
    world.run()
    assert end(world, correction) == ("published", None) and len(world.mock.edited()) == 3
    assert world.mock.shows[0]["name"] == world.status(upload)["name"] == NEW_NAME and not world.alerts()


@pytest.mark.parametrize("how", ["500", "answer_lost"])
def test_a_correction_fails_after_an_hour_without_a_clear_answer(world, how):
    upload = world.published()
    world.mock.edits = [how] * 9
    correction = world.correct(upload, show="New Hour")
    for _ in range(3):
        world.run()
        assert world.status(correction)["state"] == "processing" and not world.alerts()
    for _ in range(3):
        world.run()
    assert end(world, correction) == ("failed", None) and "did not confirm" in world.status(correction)["reason"]
    assert len(world.mock.edited()) == 4 and world.alerts() == [f"failed-{correction}.txt"]
    assert world.status(upload)["name"] == OLD_NAME


def test_a_correction_waits_without_a_connection(world, monkeypatch):
    upload = world.published()
    correction = world.correct(upload, show="New Hour")
    real = Mixcloud.account

    def lose_connection(client):
        name = real(client)
        client.api = "http://127.0.0.1:1"
        return name

    with monkeypatch.context() as patch:
        patch.setattr(Mixcloud, "account", lose_connection)
        for _ in range(6):
            world.run()
    assert world.status(correction)["state"] == "processing" and not world.mock.edited() and not world.alerts()
    world.run()
    assert end(world, correction) == ("published", None)


# Checks

def rejected(world, upload, correction):
    assert world.status(correction)["state"] == "failed" and "did not arrive as expected" in world.status(correction)["reason"]
    assert world.alerts() == [f"failed-{correction}.txt"] and world.names("work") == []
    return not world.mock.edited() and is_unchanged(world, upload)


@pytest.mark.parametrize("name", ["audio.mp3", "audio.wav", "cover.jpg", "extra.txt"])
def test_a_folder_with_another_file_is_rejected(world, name):
    upload = world.published()
    correction = world.correct(upload, cover=PNG, show="New Hour")
    (world.upload_dir / "queue" / correction / name).write_bytes(b"\xff\xd8\xff")
    world.run()
    assert rejected(world, upload, correction)


@pytest.mark.parametrize("is_hard", [False, True])
def test_a_link_in_a_folder_is_rejected(world, is_hard):
    upload = world.published()
    correction = world.correct(upload, cover=PNG, show="New Hour")
    cover, target = world.upload_dir / "queue" / correction / "cover.png", world.root / "target.png"
    target.write_bytes(PNG)
    cover.unlink()
    os.link(target, cover) if is_hard else cover.symlink_to(target)
    world.run()
    assert rejected(world, upload, correction) and target.read_bytes() == PNG


@pytest.mark.parametrize("forged", [
    {"id": "a" * 32}, {"upload": None}, {"upload": "../x"}, {"name": "Other"}, {"state": "approval"}, {"state": "published"}, {"finished": None},
    {"ext": "mp3"}, {"edit": {"start": None, "end": None, "jingle_start": None, "jingle_end": None}}, {"key_id": "../token"},
    {"details": {}}, {"new_cover": True}, {"cover": "cover.png"}, {"cover": "../token"},
], ids=str)
def test_a_wrong_meta_is_rejected(world, forged):
    upload = world.published()
    correction = world.correct(upload, show="New Hour", forged=forged)
    world.run()
    assert rejected(world, upload, correction)


@pytest.mark.parametrize("details", [{"tags": ["a"] * 6}, {"tags": [""]}, {"description": "x" * 1001}, {"name": "x" * 101}], ids=str)
def test_wrong_details_are_rejected(world, details):
    upload = world.published()
    correction = world.correct(upload, **details)
    world.run()
    assert rejected(world, upload, correction)


@pytest.mark.parametrize("cover", [b"GIF89a", PNG + bytes(10_000_000)], ids=["kind", "size"])
def test_a_wrong_cover_is_rejected(world, cover):
    upload = world.published()
    correction = world.correct(upload, cover=cover)
    world.run()
    assert rejected(world, upload, correction)


def test_key_and_places_come_from_the_own_record(world):
    victim = world.mock.add("Old Show", 60)
    upload = world.published()
    world.write(f"status/{upload}.json", {**world.status(upload), "mixcloud_key": victim, "places": []})
    correction = world.correct(upload, show="New Hour", forged={"mixcloud_key": victim, "places": ["archive"], "notice": "gone"})
    world.run()
    assert [show["name"] for show in world.mock.shows] == ["Old Show", NEW_NAME]
    assert world.status(correction)["mixcloud_key"] is None and world.status(correction)["places"] == []


def test_the_id_of_a_show_or_of_an_earlier_correction_is_not_accepted(world):
    upload = world.published()
    earlier, failed = world.correct(upload), world.correct("f" * 32)
    world.run()
    before = {name: world.status(name) for name in (upload, earlier, failed)}
    for name in before:
        path = world.upload_dir / "queue" / world.correct(upload, show="New Hour", forged={"id": name})
        shutil.move(path, path.with_name(name))
    world.run()
    assert {name: world.status(name) for name in before} == before and len(world.mock.edited()) == 1
    assert world.alerts() == sorted([f"failed-{failed}.txt", *(f"known-{name}.txt" for name in before)])


# Stops and limits

def test_a_revoked_link_stops_a_correction(world):
    upload = world.published()
    correction, other = world.correct(upload, show="New Hour"), world.correct(upload, forged={"key_id": "ba9876543210"})
    (world.upload_dir / "revoked/0123456789ab").touch()
    world.run()
    assert end(world, correction) == ("failed", None) and "revoked" in world.status(correction)["reason"]
    assert end(world, other) == ("published", None) and is_unchanged(world, upload)


def test_a_link_that_is_revoked_while_the_connection_is_made(world, monkeypatch):
    upload = world.published()
    correction, real = world.correct(upload, show="New Hour"), Mixcloud.edit_show
    monkeypatch.setattr(Mixcloud, "edit_show", lambda *a: ((world.upload_dir / "revoked/0123456789ab").touch(), real(*a))[1])
    world.run()
    assert end(world, correction) == ("failed", None) and not world.mock.edited()


def test_the_daily_limit_of_corrections(world):
    world.configure(max_edits_per_day=2)
    upload = world.published()
    corrections = [world.correct(upload, show=f"Show {number}") for number in range(5)]
    world.run()
    world.run()
    assert [world.status(correction)["state"] for correction in corrections] == ["published"] * 2 + ["waiting"] * 3
    world.run(days=1)
    assert len(world.mock.edited()) == 4
    world.run(days=1)
    assert len(world.mock.edited()) == 5 and world.status(upload)["name"].startswith("Show 4") and not world.alerts()


def test_corrections_run_in_order_of_finished(world):
    upload = world.published()
    world.correct(upload, show="Second", forged={"finished": "2026-12-26T11:00:00Z"})
    world.correct(upload, show="First", forged={"finished": "2026-12-26T10:00:00Z"})
    world.mock.edits = ["rate_limit"]
    world.run()
    world.run()
    assert [seen.fields["name"][:5] for seen in world.mock.edited()] == ["First", "First", "Secon"]
    assert world.status(upload)["name"].startswith("Second")


def test_corrections_run_before_new_shows(world):
    upload = world.published()
    world.upload(show="Other")
    world.correct(upload, show="New Hour")
    world.run()
    assert [seen.path == "/" for seen in world.mock.requests if seen.method == "POST"] == [True, False, True]


# Interrupted runs

@pytest.mark.parametrize("after", [False, True])
def test_an_interrupted_correction_continues(world, after):
    world.configure(max_edits_per_day=1000)
    upload, count = world.published(), 0

    def prepare():
        nonlocal count
        count += 1
        return world.correct(upload, cover=PNG, show=f"Show {count}"), f"Show {count} @ Example FM 2026-12-21"

    steps = []
    for (correction, name), change in interrupted_runs(world, prepare, after):
        steps.append(change)
        world.run()
        assert end(world, correction) == ("published", None), change
        assert world.mock.shows[0]["name"] == world.status(upload)["name"] == done(world, upload)["record"]["name"] == name, change
        assert world.names("work") == world.names("upload/queue") == world.names("failed") == world.alerts() == [], change
    assert len(steps) > 10


@pytest.mark.parametrize("after", [False, True])
def test_an_interrupted_failure_continues(world, after):
    for correction, change in interrupted_runs(world, lambda: world.correct("f" * 32, cover=PNG), after):
        world.run()
        assert end(world, correction) == ("failed", "gone"), change
        assert world.names("work") == world.names("upload/queue") == [], change


def test_a_run_that_ends_before_the_answer_was_noted(world, monkeypatch):
    upload = world.published()
    correction, real = world.correct(upload, show="New Hour"), Mixcloud.edit_show

    def edit_and_stop(*arguments):
        real(*arguments)
        raise Interrupted

    with monkeypatch.context() as patch:
        patch.setattr(Mixcloud, "edit_show", edit_and_stop)
        with pytest.raises(Interrupted):
            world.run()
    assert world.status(upload)["name"] == OLD_NAME
    world.run()
    assert end(world, correction) == ("published", None) and world.status(upload)["name"] == NEW_NAME


# Requests

@pytest.mark.deletes
def test_an_approval_has_to_name_the_new_name(world):
    upload = world.published()
    number = world.ask_deletion(upload)
    world.correct(upload, show="New Hour")
    world.run()
    world.decide(number, name=OLD_NAME)
    world.run()
    assert not world.mock.deleted() and world.status(upload)["state"] == "published"
    assert world.names("upload/requests") == [f"{number}.json"] and world.names("upload/decisions") == []
    assert world.alerts() == [f"decision-{number}.txt"]
    world.decide(number)
    world.run()
    assert len(world.mock.deleted()) == 1 and world.status(upload)["state"] == "deleted" and world.names("upload/requests") == []


def test_a_withdrawal_does_not_stop_a_correction(world):
    upload = world.published()
    world.mock.edits = ["500"]
    correction = world.correct(upload, show="New Hour")
    world.withdraw(correction)
    world.run()
    world.withdraw(correction)
    world.run()
    assert end(world, correction) == ("published", None) and world.names("upload/requests") == []
