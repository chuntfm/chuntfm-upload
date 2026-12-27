"""Where a show goes: Mixcloud, the restream archive, or both. The host chooses it at upload."""

import json
import os
from datetime import time

import pytest
from conftest import seconds_of, tones_in
from publisher import archive, audio, files, records
from test_archive import FILE, LINE, OLD_FILES, OLD_LINES, add_jingles, contents, done, edit, entry, lines, on, refused  # noqa: F401
from test_outcomes import Interrupted, interrupted_runs, retry

deletes = pytest.mark.deletes
MIXCLOUD, ARCHIVE, BOTH = ["mixcloud"], ["archive"], ["mixcloud", "archive"]


def own_file(upload) -> str:
    return f"chuntfm-upload_{upload}.mp3"


def nothing_reached_mixcloud(world) -> bool:
    """Only the account check at the start of each run."""
    return {(seen.method, seen.path.split("?")[0]) for seen in world.mock.requests} == {("GET", "/me/")}


# Both

@pytest.mark.parametrize("is_missing", [False, True])
def test_both_places_are_the_default(on, is_missing):
    meta = on.meta(on.sounds.mp3)
    assert meta["targets"] == BOTH
    if is_missing:
        del meta["targets"]
    on.last_id -= 1
    upload = on.published(raw=json.dumps(meta))
    assert (on.status(upload)["targets"], on.status(upload)["places"]) == (BOTH, BOTH) and lines(on) == [*OLD_LINES, LINE]


@deletes
def test_own_records_from_before_the_choice(on):
    """In work/ and in done/."""
    on.archive_list.rename(on.root / "away")
    upload = on.published()
    for path in (on.work / f"{upload}.json", on.done / f"{upload}.json"):
        job = json.loads(path.read_text())
        del job["record"]["targets"]
        path.write_text(json.dumps(job))
    (on.root / "away").rename(on.archive_list)
    on.run()
    assert (on.status(upload)["targets"], on.status(upload)["places"]) == (BOTH, BOTH) and (on.archive / FILE).exists()
    correction = on.correct(upload, show="New Hour")
    on.run()
    assert on.status(correction)["state"] == "published" and on.status(correction)["targets"] is None
    on.decide(on.ask_deletion(upload, BOTH))
    on.run()
    assert on.status(upload)["state"] == "deleted"


def test_a_show_from_before_the_choice_that_waits_to_be_sent(on):
    on.configure(quiet_hours=(time(12, 10), time(12, 50)))
    upload = on.upload()
    on.run()
    path = on.work / f"{upload}.json"
    job = json.loads(path.read_text())
    assert job["step"] == "ready"
    del job["record"]["targets"]
    path.write_text(json.dumps(job))
    on.run(hours=1)
    assert on.status(upload)["places"] == BOTH


def test_only_the_three_choices():
    for value in (BOTH, MIXCLOUD, ARCHIVE):
        assert records.targets(value) == value
    for value in (None, [], ["archive", "mixcloud"], ["archive"] * 2, ["mixcloud"] * 2, ["moon"], "archive", [None], {}, 1):
        with pytest.raises(ValueError):
            records.targets(value)


# Mixcloud only

def test_mixcloud_only(on, tmp_path):
    add_jingles(on)
    before = contents(on.archive)
    upload = on.published(targets=MIXCLOUD, edit=edit(start=5, end=50, jingle_start="Station ID"))
    sent = tmp_path / "sent.mp3"
    sent.write_bytes(on.mock.sent()[0].files["mp3"])
    assert seconds_of(sent) == pytest.approx(49, abs=0.3) and tones_in(sent) == pytest.approx([9, 44], abs=0.2)
    status = on.status(upload)
    assert (status["state"], status["targets"], status["places"], status["archive_file"]) == ("published", MIXCLOUD, MIXCLOUD, None)
    assert (status["notice"], status["reason"], status["attention"]) == (None, None, None) and status["mixcloud_key"]
    assert contents(on.archive) == before and lines(on) == [*OLD_LINES, LINE] and on.playlist.read_text() == "\n"
    assert done(on, upload)["record"] == status and "archive_size" not in done(on, upload)
    assert on.names("work") == on.names("failed") == on.alerts() == []
    on.run()
    assert lines(on) == [*OLD_LINES, LINE] and len(on.mock.sent()) == 1


def test_mixcloud_only_renders_no_version_for_the_archive(on, monkeypatch):
    outputs, real = [], audio.render
    monkeypatch.setattr(audio, "render", lambda *arguments: (outputs.append(arguments[6]), real(*arguments))[1])
    add_jingles(on)
    on.published(targets=MIXCLOUD, edit=edit(jingle_start="Station ID"))
    assert outputs == [None]


def test_mixcloud_only_has_its_hosts(on):
    meta = on.meta(on.sounds.mp3, targets=MIXCLOUD)
    on.last_id -= 1
    on.published(raw=json.dumps({**meta, "details": {**meta["details"], "hosts": ["pola"]}}))
    assert on.mock.sent()[0].fields["hosts-0-username"] == "pola"


def test_mixcloud_only_with_a_line_that_is_there(on):
    on.archive_list.write_text(f"{LINE}\n")
    on.published(targets=MIXCLOUD)
    assert lines(on) == [LINE]


@pytest.mark.parametrize("cause", ["missing", "permission", "slug"])
def test_the_line_is_tried_again_until_it_works(on, cause):
    away = on.root / "away"
    if cause == "missing":
        on.archive_list.rename(away)
    elif cause == "permission":
        on.archive_list.chmod(0o400)
    else:
        on.mock.slug = ".hidden"
    upload = on.published(targets=MIXCLOUD)
    for _ in range(2):
        on.run()
        status = on.status(upload)
        assert (status["state"], status["places"], status["attention"]) == ("published", MIXCLOUD, "archive_failed")
        assert on.alerts() == [f"archive-{upload}.txt"]
    if cause == "slug":  # stays like this, as for a show that goes to both places
        assert lines(on) == OLD_LINES
        return
    if cause == "missing":
        away.rename(on.archive_list)
    else:
        on.archive_list.chmod(0o600)
    on.run()
    status = on.status(upload)
    assert (status["state"], status["places"], status["attention"], status["archive_file"]) == ("published", MIXCLOUD, None, None)
    assert lines(on) == [*OLD_LINES, LINE] and on.names("archive") == sorted(OLD_FILES)
    assert not on.names("work") and len(on.mock.sent()) == 1


def test_the_line_is_added_in_the_night_window(on):
    """Otherwise the nightly job would download a show that was published shortly before it starts."""
    on.configure(quiet_hours=(time(12, 30), time(13)))
    on.mock.on_upload = lambda: on.clock.forward(minutes=15)
    upload = on.published(targets=MIXCLOUD)
    status = on.status(upload)
    assert lines(on) == [*OLD_LINES, LINE] and (status["places"], status["attention"]) == (MIXCLOUD, None)
    assert not on.alerts() and not on.names("work") and on.names("archive") == sorted(OLD_FILES)


def test_a_show_for_both_places_waits_in_the_night_window(on):
    on.configure(quiet_hours=(time(12, 30), time(13)))
    on.mock.on_upload = lambda: on.clock.forward(minutes=15)
    upload = on.published()
    assert lines(on) == OLD_LINES and on.names("archive") == sorted(OLD_FILES) and on.status(upload)["places"] == MIXCLOUD


@pytest.mark.parametrize("how", ["invalid", "forbidden"])
def test_mixcloud_only_and_refused(on, how):
    on.mock.uploads = [how]
    upload = on.upload(targets=MIXCLOUD)
    on.run()
    on.run()
    status = on.status(upload)
    assert (status["state"], status["places"], status["notice"], status["archive_file"]) == ("failed", [], None, None)
    assert {"invalid": "The audio is not valid", "forbidden": "Not allowed"}[how] in status["reason"]
    assert on.names("archive") == sorted(OLD_FILES) and lines(on) == OLD_LINES and on.playlist.read_text() == "\n"
    assert on.alerts() == [f"failed-{upload}.txt"] and len(on.mock.sent()) == 1


@deletes
def test_an_earlier_show_with_the_same_address_keeps_its_file(on):
    first = on.published()
    on.decide(on.ask_deletion(first))
    on.run()
    before = contents(on.archive), on.status(first), done(on, first), on.playlist.read_text()
    second = on.published(targets=MIXCLOUD, audio=on.sounds.wav)
    assert on.status(second)["mixcloud_key"] == on.status(first)["mixcloud_key"]
    assert (contents(on.archive), on.status(first), done(on, first), on.playlist.read_text()) == before
    assert on.status(first)["places"] == ARCHIVE and on.status(second)["places"] == MIXCLOUD
    assert (on.status(second)["archive_file"], lines(on)) == (None, [*OLD_LINES, LINE])


@deletes
def test_deleting_a_show_that_is_only_on_mixcloud(on):
    upload = on.published(targets=MIXCLOUD)
    number = on.ask_deletion(upload, ARCHIVE)
    on.decide(number)
    on.run()
    assert on.alerts() == [f"decision-{number}.txt"] and on.status(upload)["places"] == MIXCLOUD
    on.decide(on.ask_deletion(upload))
    on.run()
    assert (on.status(upload)["state"], on.status(upload)["places"]) == ("deleted", []) and on.playlist.read_text() == "\n"
    assert on.names("archive") == sorted(OLD_FILES) and lines(on) == [*OLD_LINES, LINE]


@pytest.mark.parametrize("after", [False, True])
def test_an_interrupted_show_for_mixcloud_only(on, after):
    on.configure(max_uploads_per_day=1000, quiet_hours=None)
    count = 0

    def prepare():
        nonlocal count
        count += 1
        return on.upload(show=f"Show {count}", targets=MIXCLOUD, edit=edit(start=5))

    for upload, change in interrupted_runs(on, prepare, after):
        for _ in range(7):
            on.run()
        status = on.status(upload)
        sent = [seen for seen in on.mock.sent() if seen.fields["name"] == status["name"]]
        # Stopped between the note that it is being sent and the sending
        assert (status["state"], status["places"], len(sent)) in (("published", MIXCLOUD, 1), ("failed", [], 0)), change
        assert on.names("work") == [], change
    assert count > 10
    assert len(lines(on)) == len(set(lines(on))) == len(on.mock.shows) + 2 and on.names("archive") == sorted(OLD_FILES)


def test_interrupted_after_the_line(on):
    real = archive._add_line

    def add_line(*arguments):
        real(*arguments)
        raise Interrupted

    upload = on.upload(targets=MIXCLOUD)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(archive, "_add_line", add_line)
        with pytest.raises(Interrupted):
            on.run()
    on.run()
    assert lines(on) == [*OLD_LINES, LINE] and on.status(upload)["places"] == MIXCLOUD and len(on.mock.sent()) == 1
    assert on.names("work") == on.alerts() == []


# Archive only

@pytest.mark.parametrize("has_cut", [False, True])
def test_archive_only(on, has_cut):
    upload = on.published(targets=ARCHIVE, **({"edit": edit(start=5, end=50)} if has_cut else {}))
    status, file, length = on.status(upload), on.archive / own_file(upload), 45 if has_cut else 60
    assert (status["state"], status["targets"], status["places"], status["archive_file"]) == ("published", ARCHIVE, ARCHIVE, file.name)
    assert [status[name] for name in ("url", "mixcloud_key", "hosts_tagged", "notice", "reason", "attention")] == [None] * 6
    assert status["length"] == length and seconds_of(file) == pytest.approx(length, abs=0.2)
    assert tones_in(file) == pytest.approx([5, 40] if has_cut else [10, 45], abs=0.2)
    assert on.playlist.read_text() == f"\n\n#EXTINF:{length},{status['name']},null,null\n{file}\n\n" and lines(on) == OLD_LINES
    assert done(on, upload)["record"] == status and done(on, upload)["archive_size"] == file.stat().st_size
    assert done(on, upload)["cut"]["intro"] == 0
    assert on.names("work") == on.names("failed") == on.alerts() == [] and on.names("archive") == sorted([*OLD_FILES, file.name])
    on.run()
    assert nothing_reached_mixcloud(on)


def test_archive_only_in_another_format(on):
    on.configure(archive_format=audio.AudioFormat("mp3", 96))
    upload = on.published(targets=ARCHIVE)
    assert (on.archive / own_file(upload)).stat().st_size == pytest.approx(60 * 12_000, rel=0.05) and not on.names("work")


def test_archive_only_does_not_wait_for_the_rate_limit(on):
    on.mock.uploads, on.mock.retry_after = ["rate_limit"], 10_000
    waits = on.upload(finished="2026-12-26T10:00:00Z")
    upload = on.upload(show="Other", targets=ARCHIVE)
    on.run()
    assert on.status(waits)["rate_limited"] and on.status(upload)["places"] == ARCHIVE and not on.status(upload)["rate_limited"]
    assert len(on.mock.sent()) == 1


def test_archive_only_in_the_night_window(on):
    on.configure(quiet_hours=(time(12, 10), time(13)))
    upload = on.upload(targets=ARCHIVE)
    on.run()
    on.run()
    assert (on.status(upload)["state"], on.status(upload)["places"]) == ("processing", [])
    assert on.names("archive") == sorted(OLD_FILES) and not on.alerts() and on.files()
    on.run()  # 13:00
    assert on.status(upload)["places"] == ARCHIVE and nothing_reached_mixcloud(on)


def test_archive_only_waits_for_the_archive(on):
    on.archive.chmod(0o500)
    upload, withdrawn, revoked = (on.upload(show=name, targets=ARCHIVE, key_id=key * 12) for name, key in (("One", "a"), ("Two", "b"), ("Three", "c")))
    for _ in range(3):
        on.run()
        assert (on.status(upload)["state"], on.status(upload)["places"]) == ("processing", []) and len(on.files()) == 3
        assert on.alerts() == [f"archive-{name}.txt" for name in (upload, withdrawn, revoked)]
    on.withdraw(withdrawn)
    (on.upload_dir / "revoked" / ("c" * 12)).touch()
    on.archive.chmod(0o700)
    on.run()
    assert on.status(upload)["places"] == ARCHIVE and on.status(withdrawn)["state"] == "withdrawn" and on.status(revoked)["state"] == "failed"
    assert on.names("archive") == sorted([*OLD_FILES, own_file(upload)]) and not on.names("work") and nothing_reached_mixcloud(on)


def test_archive_only_that_cannot_be_rendered(on, monkeypatch):
    def render(*_):
        raise audio.AudioError("broken")

    monkeypatch.setattr(audio, "render", render)
    upload = on.upload(targets=ARCHIVE, edit=edit(start=5))
    on.run()
    assert on.status(upload)["state"] == "failed" and on.alerts() == [f"failed-{upload}.txt"] and nothing_reached_mixcloud(on)


@pytest.mark.parametrize("after", [False, True])
def test_an_interrupted_show_for_the_archive_only(on, after):
    on.configure(max_uploads_per_day=1000, quiet_hours=None)
    uploads = []

    def prepare():
        uploads.append(on.upload(show=f"Show {len(uploads)}", targets=ARCHIVE, edit=edit(start=5)))
        return uploads[-1]

    for upload, change in interrupted_runs(on, prepare, after):
        on.run()
        on.run()
        assert (on.status(upload)["state"], on.status(upload)["places"]) == ("published", ARCHIVE), change
        assert on.playlist.read_text().count(own_file(upload)) == 1 and on.names("work") == [], change
    assert len(uploads) > 8
    assert on.names("archive") == sorted([*OLD_FILES, *map(own_file, uploads)]) and lines(on) == OLD_LINES
    assert nothing_reached_mixcloud(on) and not on.alerts()


def test_a_withdrawal_after_the_file_was_placed_is_too_late(on):
    real = os.replace

    def replace(source, target):
        real(source, target)
        if target.parent == on.archive:
            raise Interrupted

    upload = on.upload(targets=ARCHIVE)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "replace", replace)
        with pytest.raises(Interrupted):
            on.run()
    assert own_file(upload) in on.names("archive")
    on.withdraw(upload)
    on.run()
    assert (on.status(upload)["places"], on.status(upload)["notice"]) == (ARCHIVE, "withdrawn_too_late") and own_file(upload) in on.playlist.read_text()


def test_interrupted_during_the_copy(on):
    real = files.copy

    def copy(source, target, mode):
        real(source, target, mode)
        raise Interrupted

    upload = on.upload(targets=ARCHIVE)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(files, "copy", copy)
        with pytest.raises(Interrupted):
            on.run()
    assert f".chuntfm-upload-{upload}" in on.names("archive")
    on.run()
    assert on.names("archive") == sorted([*OLD_FILES, own_file(upload)]) and on.status(upload)["places"] == ARCHIVE


@pytest.mark.parametrize("is_refused", [False, True])
def test_a_correction_of_a_show_that_is_not_on_mixcloud(on, is_refused):
    upload = refused(on) if is_refused else on.published(targets=ARCHIVE)
    before, sent = on.status(upload), len(on.mock.sent())
    correction = on.correct(upload, show="New Hour")
    on.run()
    status = on.status(correction)
    assert (status["state"], status["notice"]) == ("failed", "gone") and "not on Mixcloud" in status["reason"]
    assert on.status(upload) == before and not on.mock.edited() and len(on.mock.sent()) == sent


@deletes
def test_deleting_a_show_that_is_only_in_the_archive(on):
    upload = on.published(targets=ARCHIVE)
    number = on.ask_deletion(upload, MIXCLOUD)
    on.decide(number)
    on.run()
    assert on.alerts() == [f"decision-{number}.txt"] and on.status(upload)["places"] == ARCHIVE
    on.decide(on.ask_deletion(upload, ARCHIVE))
    on.run()
    status = on.status(upload)
    assert (status["state"], status["places"], status["archive_file"]) == ("deleted", [], None)
    assert on.names("archive") == sorted(OLD_FILES) and on.playlist.read_text() == "\n" and nothing_reached_mixcloud(on)


# Shows that need approval

@pytest.mark.parametrize("targets", [BOTH, MIXCLOUD, ARCHIVE])
def test_the_approval_with_each_choice(on, targets):
    upload, number = on.flagged(targets=targets)
    on.run()
    assert (on.status(upload)["state"], on.status(upload)["length"]) == ("approval", 60)
    assert nothing_reached_mixcloud(on) and on.names("archive") == sorted(OLD_FILES) and lines(on) == OLD_LINES
    on.decide(number)
    on.run()
    status = on.status(upload)
    assert (status["state"], status["targets"], status["places"]) == ("published", targets, targets)
    assert len(on.mock.sent()) == ("mixcloud" in targets) and lines(on) == [*OLD_LINES, *([LINE] if "mixcloud" in targets else [])]
    assert len(on.names("archive")) == len(OLD_FILES) + ("archive" in targets)
    assert on.names("upload/requests") == on.names("work") == on.alerts() == []


# Handover off

@pytest.mark.parametrize("targets", [MIXCLOUD, ARCHIVE])
@pytest.mark.parametrize("is_flagged", [False, True])
def test_one_place_needs_the_handover(world, targets, is_flagged):
    upload = world.flagged(targets=targets)[0] if is_flagged else world.upload(targets=targets)
    world.run()
    status = world.status(upload)
    assert (status["state"], status["places"]) == ("failed", []) and "archive is not managed" in status["reason"]
    assert nothing_reached_mixcloud(world) and world.alerts() == [f"failed-{upload}.txt"]
    # The station switches the handover on and moves the show back
    if not is_flagged:
        world.hand_over()
        retry(world, upload)
        world.run()
        assert (world.status(upload)["state"], world.status(upload)["places"]) == ("published", targets)


@pytest.mark.parametrize("targets", [MIXCLOUD, ARCHIVE])
def test_switched_off_before_a_show_was_published(on, targets):
    on.configure(quiet_hours=(time(12, 10), time(12, 30)))
    upload = on.upload(targets=targets)
    on.run()
    on.configure(archive_handover=False, archive_dir=None)
    on.run()
    assert on.status(upload)["state"] == "failed" and "archive is not managed" in on.status(upload)["reason"] and nothing_reached_mixcloud(on)


def test_switched_off_before_the_line_was_added(on):
    """The choice of the host is not forgotten."""
    on.archive_list.rename(on.root / "away")
    upload = on.published(targets=MIXCLOUD)
    (on.root / "away").rename(on.archive_list)
    on.configure(archive_handover=False)
    on.run()
    assert on.status(upload)["attention"] == "archive_failed" and lines(on) == OLD_LINES and on.names("work")
    on.configure(archive_handover=True)
    on.run()
    assert on.status(upload)["attention"] is None and lines(on) == [*OLD_LINES, LINE] and not on.names("work")
