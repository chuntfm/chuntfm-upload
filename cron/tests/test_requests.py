"""Signed decisions, deletions and withdrawals."""

import json
import shutil

import pytest
from conftest import VECTORS
from publisher.mixcloud import Mixcloud
from test_outcomes import interrupted_runs

deletes = pytest.mark.deletes


# Shows that need approval

def test_a_flagged_show_waits_for_a_valid_approval(world):
    upload, number = world.flagged(edit={"start": 5, "end": None, "jingle_start": None, "jingle_end": None})
    world.run()
    assert (world.status(upload)["state"], world.status(upload)["length"]) == ("approval", 55)
    assert world.names("upload/queue") == [] and world.names("upload/requests") == [f"{number}.json"]
    world.run(days=3)
    assert not world.mock.sent()
    world.decide(number)
    world.run()
    status = world.status(upload)
    assert status["state"] == "published" and status["queued"] == "2026-12-29T12:40:00Z" and len(world.mock.sent()) == 1
    assert world.names("upload/requests") == world.names("upload/decisions") == world.names("state/approvals") == world.alerts() == []


@pytest.mark.parametrize("wrong", [{"length": 61}, {"name": "Other"}, {"secret": VECTORS[1]["approval_secret"]}, {"decision": "refuse"}])
def test_a_wrong_approval_publishes_nothing(world, wrong):
    upload, number = world.flagged()
    world.run()
    world.decide(number, **wrong)
    if wrong.get("decision"):  # a signed refusal that was turned into an approval
        path = world.upload_dir / f"decisions/{number}.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "decision": "approve"}))
    world.run()
    assert world.status(upload)["state"] == "approval" and not world.mock.sent()
    assert world.names("upload/decisions") == [] and world.names("upload/requests") == [f"{number}.json"]
    assert world.alerts() == [f"decision-{number}.txt"]
    world.decide(number)
    world.run()
    assert world.status(upload)["state"] == "published"


def test_a_refused_show(world):
    upload, number = world.flagged()
    world.run()
    world.decide(number, "refuse", reason="Not\nthis time")
    world.run()
    status = world.status(upload)
    assert (status["state"], status["notice"], status["reason"]) == ("failed", "approval_refused", "Not this time")
    assert not world.files() and not world.mock.sent() and not world.alerts()
    assert world.names("upload/requests") == world.names("upload/decisions") == []


def test_a_flagged_show_over_the_limit_can_still_be_approved(world):
    world.configure(max_uploads_per_day=0)
    upload, number = world.flagged()
    world.run()
    assert world.status(upload)["state"] == "failed"
    world.configure(max_uploads_per_day=1)
    shutil.move(world.failed / upload, world.upload_dir / "queue" / upload)
    world.run()
    assert world.status(upload)["state"] == "approval"
    world.decide(number)
    world.run()
    assert world.status(upload)["state"] == "published"


def test_a_revoked_link_stops_publishing(world):
    waiting, (flagged, number) = world.upload(), world.flagged()
    other = world.upload(key_id="ba9876543210")
    (world.upload_dir / "revoked/0123456789ab").touch()
    world.run()
    world.decide(number)
    world.run()
    assert [world.status(upload)["state"] for upload in (waiting, flagged, other)] == ["failed", "failed", "published"]
    assert "revoked" in world.status(waiting)["reason"] and len(world.mock.sent()) == 1


def test_a_link_that_is_revoked_while_the_show_is_rendered(world, monkeypatch):
    from publisher import audio
    real = audio.render
    monkeypatch.setattr(audio, "render", lambda *a: ((world.upload_dir / "revoked/0123456789ab").touch(), real(*a))[1])
    upload = world.upload(world.sounds.wav)
    world.run()
    assert world.status(upload)["state"] == "failed" and not world.mock.sent()


# Withdrawals

def test_withdraw_before_processing(world):
    upload = world.upload()
    world.withdraw(upload)
    world.run()
    assert world.status(upload)["state"] == "withdrawn" and not world.mock.sent()
    assert world.names("upload/queue") == world.names("work") == world.names("failed") == world.names("upload/requests") == []


def test_withdraw_right_before_sending(world, monkeypatch):
    from publisher import audio
    real = audio.render
    upload = world.upload(world.sounds.wav)
    monkeypatch.setattr(audio, "render", lambda *a: (world.withdraw(upload), real(*a))[1])
    world.run()
    assert world.status(upload)["state"] == "withdrawn" and not world.mock.sent() and not world.files()
    assert world.names("upload/requests") == world.names("work") == []


@pytest.mark.parametrize("how", ["withdrawn", "failed"])
def test_a_stop_while_the_connection_is_made(world, monkeypatch, how):
    real, upload = Mixcloud.upload, world.upload()

    def stop_first(*arguments):
        world.withdraw(upload) if how == "withdrawn" else (world.upload_dir / "revoked/0123456789ab").touch()
        return real(*arguments)

    monkeypatch.setattr(Mixcloud, "upload", stop_first)
    world.run()
    assert world.status(upload)["state"] == how and not world.mock.sent()


def test_withdraw_a_show_that_waits(world):
    flagged, _ = world.flagged()
    world.mock.uploads = ["rate_limit"]
    limited = world.upload()
    world.run()
    world.withdraw(flagged)
    world.withdraw(limited)
    world.run()
    assert [world.status(upload)["state"] for upload in (flagged, limited)] == ["withdrawn"] * 2
    assert not world.status(limited)["rate_limited"]
    assert world.names("upload/requests") == [] and not world.files() and len(world.mock.sent()) == 1


def test_withdraw_a_failed_show(world):
    world.mock.uploads = ["invalid"]
    upload = world.upload()
    world.run()
    world.withdraw(upload)
    world.run()
    status = world.status(upload)
    assert (status["state"], status["places"], status["reason"]) == ("deleted", [], None)
    assert world.names("failed") == world.names("upload/requests") == []


def test_withdrawals_never_delete_on_mixcloud(world):
    """The fixture fails if this test sends a delete request."""
    published = world.published()
    world.withdraw(published)
    world.mock.uploads = ["answer_lost"]
    unclear = world.upload(show="Other")
    world.run()
    world.withdraw(unclear)
    for _ in range(3):
        world.run()
    for upload in (published, unclear):
        status = world.status(upload)
        assert (status["state"], status["notice"], status["places"]) == ("published", "withdrawn_too_late", ["mixcloud"])
    assert len(world.mock.shows) == 2 and world.names("upload/requests") == []


def test_requests_for_unknown_shows_are_removed(world):
    for kind in ("withdrawal", "show"):
        world.request("e" * 32, kind)
    deletion = world.request("e" * 32, "deletion", ["mixcloud"])
    world.run()
    assert world.names("upload/requests") == [] and world.alerts() == [f"request-{deletion}.txt"]


def test_a_withdrawal_of_an_upload_that_is_still_moving_waits(world):
    upload = world.upload()
    shutil.move(world.upload_dir / "queue" / upload, world.upload_dir / "incoming" / upload)
    show, withdrawal = world.request(upload, "show"), world.withdraw(upload)
    world.run()
    assert world.names("upload/requests") == [f"{show}.json", f"{withdrawal}.json"]


# Deletions

@deletes
def test_an_approved_deletion(world):
    upload, other = world.published(), world.published(show="Other")
    key = world.status(upload)["mixcloud_key"]
    number = world.ask_deletion(upload)
    world.run()
    assert not world.mock.deleted() and world.status(upload)["state"] == "published"
    world.decide(number)
    world.run()
    assert world.mock.deleted() == [key]
    status = world.status(upload)
    assert (status["state"], status["places"], status["notice"]) == ("deleted", [], None)
    assert world.status(other)["state"] == "published" and len(world.mock.shows) == 1
    assert world.names("upload/requests") == world.names("upload/decisions") == world.names("state/approvals") == world.alerts() == []
    world.run()
    assert len(world.mock.deleted()) == 1


@pytest.mark.parametrize(("case", "changes"), [
    ("another secret", {"secret": VECTORS[1]["approval_secret"]}), ("expired", {"age": 86_401}), ("future", {"age": -301}),
    ("another name", {"name": "Other"}), ("another key", {"mixcloud_key": "/example-account/other/"}),
    ("another place", {"places": ["archive", "mixcloud"]}), ("a length", {"length": 60}),
])
def test_a_wrong_signature_deletes_nothing(world, case, changes):
    upload = world.published()
    number = world.ask_deletion(upload)
    world.clock.forward(minutes=20)
    age = changes.pop("age", None)
    changes = changes if age is None else {"time": int(world.clock().timestamp()) - age}
    world.decide(number, **changes)
    world.run(seconds=0)
    assert world.status(upload)["state"] == "published" and world.alerts() == [f"decision-{number}.txt"]
    assert world.names("upload/decisions") == [] and world.names("upload/requests") == [f"{number}.json"]


@pytest.mark.parametrize("change", [
    {"signature": "0" * 64}, {"signature": "x"}, {"signature": None}, {"number": 99}, {"decision": "delete"}, {"time": "1"}, {"extra": 1},
])
def test_a_changed_decision_deletes_nothing(world, change):
    upload = world.published()
    number = world.ask_deletion(upload)
    world.write(f"decisions/{number}.json", {**world.decide(number), **change})
    world.run()
    assert world.status(upload)["state"] == "published" and world.alerts() == [f"decision-{number}.txt"]


@deletes
@pytest.mark.parametrize("age", [{"hours": 1}, {"hours": 30}])
def test_a_signature_works_only_once(world, age):
    """The web host sends an old request and its decision again, for a show that got the same address."""
    first = world.published()
    number = world.ask_deletion(first)
    request = (world.upload_dir / f"requests/{number}.json").read_text()
    decision = world.decide(number)
    world.run()
    second = world.published()
    assert world.status(second)["mixcloud_key"] == world.status(first)["mixcloud_key"]
    world.run(**age)
    world.write(f"requests/{number}.json", {**json.loads(request), "upload": second})
    world.write(f"decisions/{number}.json", decision)
    world.run()
    assert len(world.mock.deleted()) == 1 and world.status(second)["state"] == "published"
    assert world.alerts() == [f"decision-{number}.txt"]


@deletes
def test_a_second_signature_for_the_same_request_is_not_accepted(world):
    """The web host kept an approval that the station replaced by a refusal."""
    upload = world.published()
    number = world.ask_deletion(upload)
    request = json.loads((world.upload_dir / f"requests/{number}.json").read_text())
    kept = world.decide(number)
    world.clock.forward(minutes=1)
    world.decide(number, "refuse")
    world.run()
    assert world.status(upload)["notice"] == "deletion_refused"
    world.write(f"requests/{number}.json", request)
    world.write(f"decisions/{number}.json", kept)
    world.run()
    assert not world.mock.deleted() and world.alerts() == [f"decision-{number}.txt"]


def test_keys_from_request_and_status_are_never_used(world):
    """Only the status file names the station's other show. The admin saw and signed it."""
    victim = world.mock.add("Old Show", 60)
    upload = world.published()
    forged = {**world.status(upload), "mixcloud_key": victim, "name": "Old Show"}
    unknown = "d" * 32
    for number, target in ((world.ask_deletion(upload), upload), (world.ask_deletion(unknown), unknown)):
        world.write(f"status/{target}.json", {**forged, "id": target})
        path = world.upload_dir / f"requests/{number}.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "mixcloud_key": victim}))
        world.decide(number)
    world.run()
    assert len(world.mock.shows) == 2
    assert "decision-1.txt" in world.alerts() and "decision-2.txt" in world.alerts()


@deletes
def test_the_daily_cap_of_deletions(world):
    world.configure(max_deletions_per_day=2)
    uploads = [world.published(show=f"Show {number}") for number in range(5)]
    for upload in uploads:
        world.decide(world.ask_deletion(upload))
    world.run()
    world.run()
    assert len(world.mock.deleted()) == 2
    assert [world.status(upload)["state"] for upload in uploads] == ["deleted"] * 2 + ["published"] * 3
    assert len(world.names("upload/decisions")) == 3
    world.run(days=1)
    assert len(world.mock.deleted()) == 4
    world.run(days=1)
    assert len(world.mock.deleted()) == 5 and world.names("upload/requests") == [] and not world.alerts()


@deletes
@pytest.mark.parametrize(("how", "state", "notice"), [
    ("500", "published", "deletion_failed"), ("refused", "published", "deletion_failed"),
    ("500_done", "deleted", None), ("answer_lost", "deleted", None),
])
def test_deletions_that_do_not_go_smoothly(world, how, state, notice):
    upload = world.published()
    world.decide(number := world.ask_deletion(upload))
    world.mock.deletes = [how]
    world.run()
    world.run()
    status = world.status(upload)
    assert (status["state"], status["notice"]) == (state, notice) and len(world.mock.deleted()) == 1
    assert world.names("upload/requests") == [] and world.alerts() == ([f"deletion-{number}.txt"] if notice else [])


@deletes
def test_a_deletion_waits_for_the_rate_limit(world):
    upload = world.published()
    world.decide(world.ask_deletion(upload))
    world.mock.deletes, world.mock.retry_after = ["rate_limit"], 1800
    world.run()
    world.run()
    assert len(world.mock.deleted()) == 1 and world.status(upload)["state"] == "published"
    world.run(days=2)  # the signature is too old by now, the note is not
    assert len(world.mock.deleted()) == 2 and world.status(upload)["state"] == "deleted"


@deletes
def test_a_show_that_was_removed_by_hand(world):
    first = world.published()
    world.mock.shows.clear()
    world.decide(world.ask_deletion(first))
    world.run()
    assert (world.status(first)["state"], world.status(first)["notice"]) == ("deleted", "gone") and len(world.mock.deleted()) == 1
    # A later show has the same address
    second = world.published()
    world.mock.shows.clear()
    third = world.published()
    assert world.status(second)["mixcloud_key"] == world.status(third)["mixcloud_key"]
    world.decide(world.ask_deletion(second))
    world.run()
    assert len(world.mock.deleted()) == 1 and len(world.mock.shows) == 1 and world.status(third)["state"] == "published"


def test_a_refused_deletion(world):
    upload = world.published()
    world.decide(world.ask_deletion(upload), "refuse", reason="We need it")
    world.run()
    status = world.status(upload)
    assert (status["state"], status["notice"], status["reason"], status["places"]) == ("published", "deletion_refused", "We need it", ["mixcloud"])
    assert world.names("upload/requests") == world.names("upload/decisions") == []


def test_a_decision_without_a_secret_waits(world):
    upload = world.published()
    number = world.ask_deletion(upload)
    world.decide(number, "refuse")
    (world.root / "secret").unlink()
    world.run()
    assert world.alerts() == ["approval-secret.txt"] and world.names("upload/decisions") == [f"{number}.json"]


@deletes
@pytest.mark.parametrize("after", [False, True])
def test_an_interrupted_deletion_is_not_repeated(world, after):
    world.configure(max_uploads_per_day=1000, max_deletions_per_day=1000)
    count = 0

    def prepare():
        nonlocal count
        count += 1
        upload = world.published(show=f"Show {count}")
        world.decide(world.ask_deletion(upload))
        return upload

    steps = []
    for upload, change in interrupted_runs(world, prepare, after):
        steps.append(change)
        for _ in range(2):
            world.run()
        key = world.status(upload)["mixcloud_key"]
        deleted = world.mock.deleted().count(key)
        # Stopped between the note that it is being deleted and the request: the show stays, and the station is told
        assert (world.status(upload)["state"], deleted) in (("deleted", 1), ("published", 0)), change
        assert world.names("upload/requests") == world.names("upload/decisions") == world.names("state/approvals") == [], change
    assert len(steps) > 6


@pytest.mark.parametrize("after", [False, True])
def test_an_interrupted_approval_or_withdrawal(world, after):
    world.configure(max_uploads_per_day=1000)

    def prepare():
        approved, number = world.flagged()
        withdrawn, _ = world.flagged()
        world.run()
        world.decide(number)
        world.withdraw(withdrawn)
        return approved, withdrawn

    for (approved, withdrawn), change in interrupted_runs(world, prepare, after):
        sent = len(world.mock.sent())
        for _ in range(6):
            world.run()
        assert world.status(withdrawn)["state"] == "withdrawn", change
        assert world.status(approved)["state"] in ("published", "failed"), change
        assert len(world.mock.sent()) - sent <= 1
        assert world.names("upload/requests") == world.names("work") == [], change
    names = [show["key"] for show in world.mock.shows]
    assert len(names) == len(set(names))


