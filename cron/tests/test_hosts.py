"""Tagging hosts on Mixcloud, in new shows and in corrections."""

import json

import pytest
from publisher.mixcloud import Mixcloud
from test_outcomes import Interrupted, interrupted_runs


@pytest.fixture
def tagging(world):
    world.mock.accepted = {"Pola", "deejay_2"}
    return world


def upload(world, *hosts, show="Fog Horn Hour", **changes) -> str:
    details = world.meta(world.sounds.mp3, show)["details"]
    return world.upload(show=show, details={**details, "hosts": list(hosts)}, **changes)


def published(world, *hosts, **changes) -> str:
    found = upload(world, *hosts, **changes)
    world.run()
    assert world.status(found)["state"] == "published"
    return found


def sent_hosts(seen) -> dict:
    return {name: value for name, value in seen.fields.items() if name.startswith("hosts-")}


def tagged(world, show) -> list[str] | None:
    """What the cron job noted, in both of its records."""
    status = world.status(show)
    assert json.loads((world.done / f"{show}.json").read_text())["record"] == status
    return status["hosts_tagged"]


def alert(world, show) -> str | None:
    """The text of the alert, or None if there is none or if it was cleared."""
    path = world.state / "alerts.json"
    if not path.exists() or f"hosts-{show}" not in json.loads(path.read_text()):
        return None
    return (world.upload_dir / f"alerts/hosts-{show}.txt").read_text()


def count_reads(world) -> int:
    """How often a single show was read."""
    return len([seen for seen in world.mock.requests if seen.method == "GET" and seen.path not in ("/me/",) and "cloudcasts" not in seen.path])


# New shows

def test_without_hosts_nothing_is_sent(tagging):
    show = published(tagging)
    assert sent_hosts(tagging.mock.sent()[0]) == {} and tagged(tagging, show) == []
    assert count_reads(tagging) == 1 and not tagging.alerts()


@pytest.mark.parametrize("is_old", ["details", "all"])
def test_a_record_from_before_hosts(tagging, is_old):
    meta = tagging.meta(tagging.sounds.mp3)
    tagging.last_id -= 1
    del meta["details"]["hosts"]
    if is_old == "all":
        del meta["hosts_tagged"]
    show = tagging.upload(raw=json.dumps(meta))
    tagging.run()
    assert tagging.status(show)["state"] == "published" and tagged(tagging, show) == []


def test_two_hosts(tagging):
    show = published(tagging, "deejay_2", "Pola")
    assert sent_hosts(tagging.mock.sent()[0]) == {"hosts-0-username": "deejay_2", "hosts-1-username": "Pola"}
    assert tagging.mock.shows[0]["hosts"] == tagged(tagging, show) == ["deejay_2", "Pola"]
    assert count_reads(tagging) == 1 and not tagging.alerts()


def test_one_host_did_not_accept_the_invitation(tagging):
    show = published(tagging, "stranger", "Pola")
    assert tagged(tagging, show) == ["Pola"] and tagging.alerts() == [f"hosts-{show}.txt"]
    text = alert(tagging, show)
    assert "Fog Horn Hour @ Example FM 2026-12-21" in text and "did not tag these hosts: stranger\n" in text
    assert "accepted the station's invitation (Hosts tab of the Mixcloud dashboard)" in text


def test_the_spelling_of_the_host_is_kept(tagging):
    show = published(tagging, "pOLA")
    assert tagging.mock.shows[0]["hosts"] == ["Pola"] and tagged(tagging, show) == ["pOLA"] and not tagging.alerts()


@pytest.mark.parametrize("hosts", [[], ["Pola"]])
def test_a_show_without_the_key_hosts(tagging, hosts):
    tagging.mock.reports_hosts = False
    show = published(tagging, *hosts)
    assert tagged(tagging, show) == [] and tagging.names("work") == []
    assert ("could not be checked" in alert(tagging, show)) if hosts else not tagging.alerts()


def test_hosts_are_read_from_the_show_if_the_list_does_not_have_them(tagging):
    tagging.mock.uploads, tagging.mock.lists_hosts = ["no_key", "no_key"], False
    show, other = published(tagging, "Pola"), published(tagging, show="Other")
    assert tagged(tagging, show) == ["Pola"] and tagged(tagging, other) == []
    assert count_reads(tagging) == 1 and not tagging.alerts()


@pytest.mark.parametrize("how", ["error", "rate_limit"])
def test_hosts_that_cannot_be_read_do_not_stop_a_show(tagging, monkeypatch, how):
    tagging.mock.uploads, tagging.mock.lists_hosts = ["no_key"], False
    answer = tagging.mock.limit if how == "rate_limit" else lambda handler: tagging.mock.answer(handler, 500, {})
    real = tagging.mock.handle
    monkeypatch.setattr(tagging.mock, "handle", lambda handler: answer(handler) if "/fog-horn" in handler.path else real(handler))
    show = published(tagging, "Pola")
    assert tagged(tagging, show) == [] and tagging.names("work") == [] and "could not be checked" in alert(tagging, show)
    assert (tagging.state / "rate-limit.json").exists() == (how == "rate_limit")


@pytest.mark.parametrize("has_archive", [False, True])
def test_a_refused_show_with_hosts_fails(tagging, has_archive):
    if has_archive:
        tagging.hand_over(quiet_hours=None)
    tagging.mock.uploads = ["invalid"]
    show = upload(tagging, "stranger")
    for _ in range(2):
        tagging.run()
    status = tagging.status(show)
    assert (status["state"], status["places"], status["notice"], status["hosts_tagged"]) == ("failed", [], None, None)
    assert "The audio is not valid" in status["reason"] and tagging.alerts() == [f"failed-{show}.txt"]
    assert len(tagging.mock.sent()) == 1 and tagging.names("done") == []


def test_hosts_and_the_archive(tagging):
    tagging.hand_over(quiet_hours=None)
    show = published(tagging, "Pola", "stranger")
    assert tagging.status(show)["places"] == ["mixcloud", "archive"] and tagged(tagging, show) == ["Pola"]


# Corrections

@pytest.mark.parametrize(("before", "after", "fields"), [
    ([], ["Pola"], {"hosts-0-username": "Pola"}),
    (["Pola"], ["Pola", "deejay_2"], {"hosts-0-username": "Pola", "hosts-1-username": "deejay_2"}),
    (["Pola"], ["deejay_2"], {"hosts-0-username": "deejay_2"}),
    (["Pola", "deejay_2"], ["deejay_2"], {"hosts-0-username": "deejay_2"}),
    (["Pola", "deejay_2"], [], {"hosts-0-username": ""}),
], ids=str)
def test_a_correction_changes_the_hosts(tagging, before, after, fields):
    show = published(tagging, *before)
    correction = tagging.correct(show, hosts=after)
    tagging.run()
    [seen] = tagging.mock.edited()
    assert sent_hosts(seen) == fields and tagging.mock.shows[0]["hosts"] == after
    assert tagging.status(show)["details"]["hosts"] == tagged(tagging, show) == after
    assert tagging.status(correction)["state"] == "published" and not tagging.alerts()


@pytest.mark.parametrize("after", [["Pola", "deejay_2"], ["deejay_2", "pola"]], ids=str)
def test_the_same_hosts_are_not_sent(tagging, after):
    show = published(tagging, "Pola", "deejay_2")
    reads = count_reads(tagging)
    tagging.correct(show, show="New Hour", hosts=after)
    tagging.run()
    assert sent_hosts(tagging.mock.edited()[0]) == {} and count_reads(tagging) == reads
    assert tagging.mock.shows[0]["hosts"] == ["Pola", "deejay_2"] and tagged(tagging, show) == after


@pytest.mark.parametrize("hosts", [[], ["Pola"]])
def test_a_correction_of_a_show_from_before_hosts(tagging, hosts):
    show = published(tagging)
    path = tagging.done / f"{show}.json"
    job = json.loads(path.read_text())
    del job["record"]["details"]["hosts"], job["record"]["hosts_tagged"]
    path.write_text(json.dumps(job))
    tagging.correct(show, show="New Hour", hosts=hosts)
    tagging.run()
    assert len(sent_hosts(tagging.mock.edited()[0])) == len(hosts)
    assert tagging.status(show)["name"].startswith("New Hour") and tagging.status(show)["hosts_tagged"] == (hosts or None)


@pytest.mark.parametrize("is_refused", [False, True])
def test_a_wrong_username_does_not_stop_the_other_changes(tagging, is_refused):
    tagging.mock.refuses_hosts = is_refused
    show = published(tagging, "Pola")
    correction = tagging.correct(show, show="New Hour", description="Bells.", tags=["drone"], hosts=["Pola", "stranger"])
    tagging.run()
    assert [len(sent_hosts(seen)) for seen in tagging.mock.edited()] == ([2, 0] if is_refused else [2])
    found = tagging.mock.shows[0]
    assert (found["name"][:8], found["description"], found["tags"], found["hosts"]) == ("New Hour", "Bells.", ["drone"], ["Pola"])
    assert tagging.status(correction)["state"] == "published" and tagging.status(show)["details"]["hosts"] == ["Pola", "stranger"]
    assert tagged(tagging, show) == ["Pola"] and "these hosts: stranger\n" in alert(tagging, show)
    tagging.run()
    assert len(tagging.mock.edited()) == (2 if is_refused else 1) and len(tagging.mock.sent()) == 1


def test_a_correction_that_is_refused_with_and_without_hosts(tagging):
    show = published(tagging)
    tagging.mock.edits = ["refused", "refused"]
    correction = tagging.correct(show, show="New Hour", hosts=["Pola"])
    tagging.run()
    tagging.run()
    assert tagging.status(correction)["state"] == "failed" and "The name is not valid" in tagging.status(correction)["reason"]
    assert len(tagging.mock.edited()) == 2 and tagging.status(show)["details"]["hosts"] == tagged(tagging, show) == []


@pytest.mark.parametrize("how", ["rate_limit", "500", "500_done", "answer_lost"])
def test_the_second_request_has_no_clear_answer(tagging, how):
    show = published(tagging)
    tagging.mock.edits = ["refused", how]
    correction = tagging.correct(show, show="New Hour", hosts=["Pola"])
    tagging.run()
    assert tagging.status(correction)["state"] == ("waiting" if how == "rate_limit" else "processing")
    assert tagging.status(show)["name"].startswith("Fog")
    tagging.run()
    assert tagging.status(correction)["state"] == "published" and tagged(tagging, show) == ["Pola"]
    assert len(tagging.mock.edited()) == 3 and not tagging.alerts()


def test_an_answer_that_was_clear_does_not_count_for_the_hour(tagging):
    show = published(tagging)
    tagging.mock.edits, tagging.mock.retry_after = ["refused", "rate_limit", "500"], 7200
    correction = tagging.correct(show, show="New Hour", hosts=["Pola"])
    tagging.run()
    tagging.run(hours=3)
    assert tagging.status(correction)["state"] == "processing"
    tagging.run()
    assert tagging.status(correction)["state"] == "published" and tagged(tagging, show) == ["Pola"]


@pytest.mark.parametrize("hosts", [["Pola"], []], ids=str)
def test_the_alert_is_cleared_by_a_later_correction(tagging, hosts):
    show = published(tagging, "stranger")
    assert "stranger" in alert(tagging, show)
    tagging.correct(show, hosts=["unknown"])
    tagging.run()
    assert "unknown" in alert(tagging, show) and "stranger" not in alert(tagging, show)
    tagging.correct(show, hosts=hosts)
    tagging.run()
    assert alert(tagging, show) is None and tagged(tagging, show) == hosts


def test_an_invitation_that_was_accepted_later(tagging):
    show = published(tagging, "Pola", "stranger")
    assert tagged(tagging, show) == ["Pola"] and "stranger" in alert(tagging, show)
    tagging.mock.accepted.add("stranger")
    tagging.correct(show, hosts=["Pola", "stranger"])
    tagging.run()
    assert sent_hosts(tagging.mock.edited()[-1]) == {"hosts-0-username": "Pola", "hosts-1-username": "stranger"}
    assert tagged(tagging, show) == ["Pola", "stranger"] and alert(tagging, show) is None


@pytest.mark.parametrize("hosts", [["a", "b", "c"], ["pola", "Pola"], ["a/b"], [""], None], ids=str)
def test_a_correction_with_wrong_hosts_is_rejected(tagging, hosts):
    show = published(tagging, "Pola")
    correction = tagging.correct(show, forged={"details": {**tagging.status(show)["details"], "hosts": hosts}})
    tagging.run()
    status = tagging.status(correction)
    assert status["state"] == "failed" and "did not arrive as expected" in status["reason"]
    assert not tagging.mock.edited() and tagged(tagging, show) == ["Pola"]


# Interrupted runs

@pytest.mark.parametrize("after", [False, True])
def test_an_interrupted_show_with_hosts_is_not_sent_twice(tagging, after):
    tagging.configure(max_uploads_per_day=1000)
    count = 0

    def prepare():
        nonlocal count
        count += 1
        return upload(tagging, "Pola", "stranger", show=f"Show {count}")

    steps = []
    for show, change in interrupted_runs(tagging, prepare, after):
        steps.append(change)
        for _ in range(7):
            tagging.run()
        status = tagging.status(show)
        sent = [seen for seen in tagging.mock.sent() if seen.fields["name"] == status["name"]]
        if status["state"] == "published":
            assert len(sent) == 1 and tagged(tagging, show) == ["Pola"] and "stranger" in alert(tagging, show), change
        else:  # stopped between the note that it is being sent and the sending
            assert (status["attention"], len(sent)) == ("check", 0), change
        assert tagging.names("work") == [], change
    assert any("alerts.json" in step for step in steps)


@pytest.mark.parametrize("is_refused", [False, True])
@pytest.mark.parametrize("after", [False, True])
def test_an_interrupted_correction_of_hosts_continues(tagging, after, is_refused):
    tagging.configure(max_edits_per_day=1000)
    tagging.mock.refuses_hosts = is_refused
    show, count = published(tagging), 0

    def prepare():
        nonlocal count
        count += 1
        return tagging.correct(show, show=f"Show {count}", hosts=["Pola", f"stranger-{count}"]), count

    steps = []
    for (correction, number), change in interrupted_runs(tagging, prepare, after):
        steps.append(change)
        tagging.run()
        assert tagging.status(correction)["state"] == "published", change
        assert tagging.mock.shows[0]["name"].startswith(f"Show {number} ") and f"stranger-{number}\n" in alert(tagging, show), change
        assert tagged(tagging, show) == [] and tagging.names("work") == [], change
    assert len(steps) > 10 and len(tagging.mock.sent()) == 1


@pytest.mark.parametrize("refusals", [0, 1])
def test_a_run_that_ends_before_the_answer_to_new_hosts_was_noted(tagging, monkeypatch, refusals):
    show = published(tagging)
    tagging.mock.edits = ["refused"] * refusals
    tagging.correct(show, show="New Hour", hosts=["Pola"])
    real = Mixcloud.edit_show

    def edit_and_stop(*arguments):
        real(*arguments)
        raise Interrupted

    with monkeypatch.context() as patch:
        patch.setattr(Mixcloud, "edit_show", edit_and_stop)
        with pytest.raises(Interrupted):
            tagging.run()
    assert tagged(tagging, show) == []
    tagging.run()
    assert tagged(tagging, show) == tagging.mock.shows[0]["hosts"] == ["Pola"] and not tagging.alerts()
