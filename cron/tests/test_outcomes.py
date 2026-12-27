"""Unclear outcomes, rate limits and interrupted runs. A show is never sent twice."""

import shutil

import pytest
from publisher import files
from publisher.mixcloud import Mixcloud


def retry(world, upload):
    shutil.move(world.failed / upload, world.upload_dir / "queue" / upload)


@pytest.mark.parametrize("how", ["500_stored", "answer_lost", "no_key", "garbage", "late"])
def test_a_show_that_arrived_is_found(world, how):
    world.mock.uploads = [how]
    upload = world.upload()
    for _ in range(6):
        world.run()
    assert len(world.mock.sent()) == 1 and len(world.mock.shows) == 1
    status = world.status(upload)
    assert status["state"] == "published" and status["mixcloud_key"] == world.mock.shows[0]["key"]
    assert not world.alerts() and not world.files()


@pytest.mark.parametrize("how", ["500", "drop", "timeout"])
def test_a_show_that_did_not_arrive_is_not_sent_again(world, how):
    world.mock.uploads = [how]
    upload = world.upload()
    world.run()
    for _ in range(2):
        world.run()
        assert world.status(upload)["state"] == "processing" and not world.alerts()
    for _ in range(5):
        world.run()
    status = world.status(upload)
    assert (status["state"], status["attention"]) == ("failed", "check") and world.alerts() == [f"failed-{upload}.txt"]
    assert len(world.mock.sent()) == 1 and world.files()
    # The station moves it back: it is looked for once more, and then sent
    retry(world, upload)
    world.run()
    status = world.status(upload)
    assert (status["state"], status["attention"], status["reason"]) == ("published", None, None)
    assert len(world.mock.sent()) == 2 and len(world.mock.shows) == 1


def test_a_show_that_appears_after_it_failed_is_not_sent_again(world):
    world.mock.uploads = ["drop"]
    upload = world.upload()
    world.run()
    created = world.clock()
    for _ in range(5):
        world.run()
    assert world.status(upload)["state"] == "failed"
    key = world.mock.add(world.status(upload)["name"], 60, created=created)
    retry(world, upload)
    world.run()
    assert world.status(upload)["mixcloud_key"] == key and len(world.mock.sent()) == 1


def test_other_shows_with_the_same_name_are_not_mistaken(world):
    name = world.meta(world.sounds.mp3)["name"]
    world.mock.add(name, 60)  # before the attempt
    first = world.published()
    world.mock.uploads = ["drop"]
    second = world.upload()
    world.run()
    world.mock.add(name, 500)  # another length
    for _ in range(5):
        world.run()
    assert world.status(first)["state"] == "published"
    assert world.status(second)["state"] == "failed" and world.status(second)["attention"] == "check"


def test_a_search_that_fails_is_not_an_absence(world):
    world.mock.uploads = ["answer_lost"]
    world.mock.listing_works = False
    upload = world.upload()
    for _ in range(6):
        world.run()
    assert world.status(upload)["state"] == "processing" and world.alerts() == [f"search-{upload}.txt"]
    world.mock.listing_works = True
    world.run()
    assert world.status(upload)["state"] == "published" and len(world.mock.sent()) == 1


def test_nothing_was_sent_without_a_connection(world):
    world.configure(mixcloud_upload_api="http://127.0.0.1:1")
    upload = world.upload()
    for _ in range(6):
        world.run()
    assert world.status(upload)["state"] == "processing"
    world.configure(mixcloud_upload_api=world.mock.address)
    world.run()
    assert world.status(upload)["state"] == "published" and len(world.mock.sent()) == 1


@pytest.mark.parametrize(("how", "message"), [("invalid", "The audio is not valid"), ("forbidden", "Not allowed")])
def test_a_refused_show_fails_at_once(world, how, message):
    world.mock.uploads = [how]
    upload = world.upload()
    world.run()
    status = world.status(upload)
    assert (status["state"], status["attention"], status["notice"]) == ("failed", None, None) and message in status["reason"]
    assert world.status(upload)["places"] == [] and world.alerts() == [f"failed-{upload}.txt"]
    world.run()
    assert len(world.mock.sent()) == 1
    retry(world, upload)
    world.run()
    assert world.status(upload)["state"] == "published"


def test_rate_limit(world):
    world.mock.uploads, world.mock.retry_after = ["rate_limit"], 3000
    first, second = world.upload(show="First"), world.upload(show="Second")
    world.run()
    assert len(world.mock.sent()) == 1
    assert [(world.status(upload)["state"], world.status(upload)["rate_limited"]) for upload in (first, second)] == [("waiting", True)] * 2
    world.run()
    world.run()
    assert len(world.mock.sent()) == 1
    world.run()
    assert [(world.status(upload)["state"], world.status(upload)["rate_limited"]) for upload in (first, second)] == [("published", False)] * 2
    assert len(world.mock.sent()) == 3 and not world.alerts()


def test_rate_limit_for_the_account_request(world):
    world.mock.limits_account = True
    world.upload()
    assert world.run() == 1
    assert len(world.names("upload/queue")) == 1 and not world.alerts()


class Interrupted(BaseException):
    """Stops a run at once, like a signal or a power cut."""


def interrupt(monkeypatch, at: int, after: bool) -> list[str]:
    """Stops at a change of a file or folder: before or after it."""
    changes = []

    def watch(name):
        real = getattr(files, name)

        def change(*arguments, **more):
            changes.append(f"{name} {arguments[0]}")
            if len(changes) == at and not after:
                raise Interrupted
            result = real(*arguments, **more)
            if len(changes) == at and after:
                raise Interrupted
            return result

        monkeypatch.setattr(files, name, change)

    for name in ("write_json", "move", "remove", "remove_folder", "copy"):
        watch(name)
    return changes


def interrupted_runs(world, action, after):
    """Interrupts a run at each change in turn, until a run ends normally. action prepares something new each time."""
    at = 1
    while True:
        with pytest.MonkeyPatch.context() as patch:
            prepared = action()
            changes = interrupt(patch, at, after)
            try:
                world.run()
                return
            except Interrupted:
                pass
        yield prepared, changes[-1]
        at += 1


@pytest.mark.parametrize("has_archive", [False, True])
@pytest.mark.parametrize("after", [False, True])
def test_an_interrupted_run_continues_without_a_duplicate(world, after, has_archive):
    world.configure(max_uploads_per_day=1000)
    if has_archive:
        world.hand_over(quiet_hours=None)
    edit = {"start": 5, "end": 50, "jingle_start": None, "jingle_end": None}
    shows = 0

    def prepare():
        nonlocal shows
        shows += 1
        return world.upload(show=f"Show {shows}", edit=edit)

    steps = []
    for upload, change in interrupted_runs(world, prepare, after):
        steps.append(change)
        for _ in range(7):
            world.run()
        name = world.status(upload)["name"]
        sent = [seen for seen in world.mock.sent() if seen.fields["name"] == name]
        status = world.status(upload)
        if status["state"] == "published":
            assert len(sent) == 1
            assert status["places"] == (["mixcloud", "archive"] if has_archive else ["mixcloud"])
        else:  # stopped between the note that it is being sent and the sending
            assert (status["state"], status["attention"], len(sent)) == ("failed", "check", 0), change
        assert world.names("work") == [], change
        assert world.names("upload/queue") == []
    assert len(steps) > 12
    names = [show["name"] for show in world.mock.shows]
    assert len(names) == len(set(names))
    assert len(names) >= shows - 1
    if has_archive:
        lines = world.archive_list.read_text().splitlines()
        assert len(lines) == len(set(lines)) == len(names) + 2 == len(world.names("archive"))
        assert world.playlist.read_text() == "\n"


@pytest.mark.parametrize("how", ["ok", "500"])
def test_a_run_that_ends_before_the_answer_was_noted(world, how):
    real = Mixcloud.upload

    def upload_and_stop(*arguments):
        try:
            real(*arguments)
        finally:
            raise Interrupted

    world.mock.uploads = [how]
    upload = world.upload()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Mixcloud, "upload", upload_and_stop)
        with pytest.raises(Interrupted):
            world.run()
    for _ in range(6):
        world.run()
    assert len(world.mock.sent()) == 1
    assert world.status(upload)["state"] == ("published" if how == "ok" else "failed")
