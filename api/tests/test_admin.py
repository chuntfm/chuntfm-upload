"""The requests of the admin page."""

import json
import re

import pytest
from conftest import BASE, VECTORS, details, problem

from station.admin import MAX_PUBLISHED
from station.login import proof_of, store_key

NOW = "2026-12-26T12:00:00Z"
SIGNATURE = VECTORS[0]["signature"]


def decision(number: int, /, **changes) -> dict:
    return {"number": number, "decision": "approve", "reason": None, "time": 1798200000, "signature": SIGNATURE, **changes}


@pytest.mark.parametrize("vector", VECTORS)
async def test_login(world, vector):
    world.use_login(vector)
    assert proof_of(vector["password"], vector["admin_key"]) == vector["proof"]
    answer = await world.try_login(vector["admin_key"], vector["proof"])
    assert answer.status_code == 200
    assert set(answer.json()) == {"session", "expires"} and answer.json()["expires"] == "2026-12-27T00:00:00Z"
    stored = (world.settings.state_dir / "admin.json").read_text()
    for secret in ("admin_key", "proof", "approval_secret", "password", "salt"):
        assert vector[secret] not in stored


async def test_wrong_login_does_not_say_what_was_wrong(world):
    right, other = VECTORS
    answers = [
        await world.try_login(other["admin_key"]), await world.try_login(proof=other["proof"]), await world.try_login("", ""),
        await world.try_login(other["admin_key"], other["proof"]),
    ]
    assert {answer.text for answer in answers} == {answers[0].text}
    assert problem(answers[0]) == (401, "login_failed")
    assert problem(await world.http.post(f"{BASE}/admin/login", json={}, headers={"X-Admin-Key": right["admin_key"]})) == (422, "validation")


async def test_no_login_before_the_password_is_set(world):
    (world.settings.state_dir / "admin.json").unlink()
    assert problem(await world.try_login()) == (401, "login_failed")
    store_key(world.state, VECTORS[0]["admin_key"])
    assert problem(await world.try_login()) == (401, "login_failed")


async def test_block(world):
    for _ in range(5):
        assert problem(await world.try_login(proof="x")) == (401, "login_failed")
        world.clock.forward(minutes=1)
    answer = await world.try_login()  # also the right login is blocked
    assert problem(answer) == (429, "blocked") and answer.json()["retry_after"] == 59 * 60
    assert (await world.try_login(http=world.client("192.0.2.2"))).status_code == 200
    world.clock.forward(minutes=58, seconds=59)
    assert problem(await world.try_login()) == (429, "blocked")
    world.clock.forward(seconds=1)
    for _ in range(4):
        assert problem(await world.try_login(proof="x")) == (401, "login_failed")
    assert (await world.try_login()).status_code == 200  # and the count starts again
    for _ in range(4):
        assert problem(await world.try_login(proof="x")) == (401, "login_failed")


async def test_block_uses_the_address_from_the_proxy(world):
    for number in range(5):
        # What the browser itself writes into the header is in front and does not count
        await world.try_login(proof="x", **{"X-Forwarded-For": f"203.0.113.{number}, 198.51.100.7"})
    assert problem(await world.try_login(**{"X-Forwarded-For": "198.51.100.7"})) == (429, "blocked")
    assert (await world.try_login(**{"X-Forwarded-For": "198.51.100.8"})).status_code == 200
    for number in range(5):
        await world.try_login(proof="x", **{"X-Forwarded-For": f"2001:db8:1:2::{number}"})
    assert problem(await world.try_login(**{"X-Forwarded-For": "2001:db8:1:2:ffff::1"})) == (429, "blocked")
    assert (await world.try_login(**{"X-Forwarded-For": "2001:db8:1:3::1"})).status_code == 200


async def test_session(world):
    admin, second = await world.admin(), await world.admin()
    handle = world.alert("space", "Little space.")
    requests = [
        ("GET", "overview", None), ("GET", "hosts", None), ("POST", "decisions", decision(1)),
        ("POST", "messages/dismiss", {"handle": handle}),
        ("POST", "hosts", {"name": "x", "mail": None, "needs_approval": False}),
        ("PUT", "hosts", {"name": "x", "mail": None, "needs_approval": False}),
        ("POST", "hosts/link", {"name": "x"}), ("POST", "hosts/renew", {"name": "x"}), ("POST", "hosts/revoke", {"name": "x"}),
        ("POST", "hosts/send", {"name": "x", "mail": "x@example.org"}),
    ]
    assert (await admin.call("GET", "hosts")).status_code == 200
    assert (await admin.call("POST", "logout")).json() == {}
    assert (await admin.call("POST", "logout")).json() == {}
    for method, path, body in requests:
        assert problem(await admin.call(method, path, body)) == (401, "session_expired")
        assert problem(await world.http.request(method, f"{BASE}/admin/{path}", json=body)) == (401, "session_expired")
    assert (await world.http.post(f"{BASE}/admin/logout")).json() == {}
    assert not world.hosts.all() and world.alerts() == ["space.txt"]
    world.clock.forward(hours=11, minutes=59)
    assert (await second.call("GET", "hosts")).status_code == 200
    world.clock.forward(minutes=1)
    assert problem(await second.call("GET", "hosts")) == (401, "session_expired")


async def test_new_link_or_password_ends_sessions(world):
    admin = await world.admin()
    world.use_login(VECTORS[1])
    assert problem(await admin.call("GET", "overview")) == (401, "session_expired")
    assert problem(await world.try_login()) == (401, "login_failed")


async def test_deletion_is_decided(world):
    host, admin = world.host(), await world.admin()
    upload = await host.published()
    await host.post(f"/uploads/{upload}/delete", {"mixcloud": True, "archive": True})
    overview = await admin.overview()
    assert overview["requests"] == [{
        "number": 1, "kind": "deletion", "name": "Fog Horn Hour @ ChuntFM 2026-12-21", "host": "Pola",
        "mixcloud_key": world.read_status(upload)["mixcloud_key"], "places": ["mixcloud", "archive"], "length": None, "asked": NOW,
    }]
    assert overview["counts"]["requests"] == 1
    before = world.read_status(upload)
    assert problem(await admin.call("POST", "decisions", decision(2))) == (410, "gone")
    sent = decision(1)
    assert (await admin.call("POST", "decisions", sent)).json() == {}
    assert json.loads((world.remote / "decisions/1.json").read_text()) == sent
    assert [path.name for path in (world.remote / "decisions").iterdir()] == ["1.json"]
    assert world.read_status(upload) == before
    assert problem(await admin.call("POST", "decisions", decision(1, decision="refuse"))) == (410, "gone")
    assert (await admin.overview())["requests"] == []
    assert (await host.status(upload))["state"] == "deleting"
    # The cron job did not accept the signature: the request is open again
    (world.remote / "decisions/1.json").unlink()
    assert len((await admin.overview())["requests"]) == 1
    assert (await host.status(upload))["state"] == "requested"


async def test_refusal_with_reason(world):
    host, admin = world.host(), await world.admin()
    upload = await host.published()
    await host.post(f"/uploads/{upload}/delete", {"mixcloud": True, "archive": False})
    for wrong in (
        {"reason": "x" * 501, "decision": "refuse"}, {"reason": "a\u0000", "decision": "refuse"}, {"reason": " ", "decision": "refuse"},
        {"reason": "No"}, {"signature": "x" * 64}, {"signature": SIGNATURE.upper()}, {"decision": "delete"}, {"time": 1.5}, {"time": "1"},
        {"number": "1"}, {"number": 0}, {"number": -1}, {"number": True}, {"upload": upload},
    ):
        answer = await admin.call("POST", "decisions", decision(1, **wrong))
        assert problem(answer) == (422, "validation")
        assert ("reason" in answer.json()["fields"]) == ("reason" in wrong)
    sent = decision(1, decision="refuse", reason="Part of a series.\nÄ")
    assert (await admin.call("POST", "decisions", sent)).json() == {}
    assert json.loads((world.remote / "decisions/1.json").read_text()) == sent
    assert (await host.status(upload))["state"] == "requested"  # until the cron job has written the answer


async def test_show_is_approved(world):
    host, admin = world.host(needs_approval=True), await world.admin()
    upload = await host.upload()
    assert (await admin.overview())["requests"] == []  # not measured yet
    assert problem(await admin.call("POST", "decisions", decision(1))) == (410, "gone")
    world.write_status(upload, length=7122)
    [request] = (await admin.overview())["requests"]
    assert request == {
        "number": 1, "kind": "show", "name": "Fog Horn Hour @ ChuntFM 2026-12-21", "host": "Pola", "mixcloud_key": None,
        "places": None, "length": 7122, "asked": NOW, "targets": ["mixcloud", "archive"],
    }
    await admin.call("POST", "decisions", decision(1))
    assert (await host.status(upload))["state"] == "waiting"


async def test_targets_of_a_show_to_approve(world):
    host, admin = world.host(needs_approval=True), await world.admin()
    world.ran()
    both, mixcloud, archive = ["mixcloud", "archive"], ["mixcloud"], ["archive"]
    for targets, changes in [(both, {}), (mixcloud, {}), (archive, {"hosts": []})]:
        world.write_status(await host.upload(targets=targets, **changes), length=60)
    old, empty = await host.upload(), await host.upload()
    world.write_status(empty, length=60, targets=None)
    record = {**world.read_status(old), "length": 60}
    del record["targets"]
    (world.remote / f"status/{old}.json").write_text(json.dumps(record))
    assert [request["targets"] for request in (await admin.overview())["requests"]] == [both, mixcloud, archive, both, both]


async def test_withdrawn_request_is_gone(world):
    host, admin = world.host(needs_approval=True), await world.admin()
    upload = await host.upload()
    world.write_status(upload, length=60)
    assert (await host.post(f"/uploads/{upload}/delete", {})).json() == {"state": "deleting"}
    assert (await admin.overview())["requests"] == []
    assert problem(await admin.call("POST", "decisions", decision(1))) == (410, "gone")
    assert problem(await admin.call("POST", "decisions", decision(2))) == (410, "gone")


async def test_shows_and_system(world):
    world.configure(max_uploads_per_key_per_day=50, max_uploads_per_day=50)
    world.stand_in.free_bytes = 10**12
    host, admin = world.host(), await world.admin()
    overview = await admin.overview()
    assert overview["system"]["free_bytes"] > 0 and overview["system"]["last_run"] is None
    assert overview["system"]["problems"] == ["late_run"] and overview["counts"] == {"requests": 0, "attention": 1}
    world.ran()

    cases = {
        "waiting": {}, "processing": {"state": "processing"}, "stuck": {"queued": "2026-12-26T08:59:59Z"},
        "failed": {"state": "failed", "reason": "Not readable"}, "check": {"state": "failed", "attention": "check"},
        "refused": {"state": "published", "places": ["archive"], "notice": "mixcloud_refused", "reason": "Known audio"},
        "deletion_failed": {"state": "published", "notice": "deletion_failed"},
        "archive_failed": {"state": "published", "attention": "archive_failed"},
        "keep_out_failed": {"state": "published", "attention": "archive_failed", "targets": ["mixcloud"]},
    }
    hidden = [
        {"state": "published"}, {"state": "deleted"}, {"state": "withdrawn"}, {"state": "failed", "notice": "approval_refused"},
        {"state": "failed", "since": "2026-12-12T11:59:59Z"}, {"state": "published", "notice": "gone"}, {"state": "approval"},
        {"state": "published", "places": ["archive"], "notice": "mixcloud_gone"}, {"state": "deleted", "notice": "mixcloud_gone"},
    ]
    for state, changes in cases.items():
        upload = await host.upload(show=f"Show {state}")
        world.write_status(upload, **changes)
    limited = await host.upload(show="Show rate")
    world.write_status(limited, queued="2026-12-26T01:00:00Z", rate_limited=True)
    for changes in hidden:
        world.write_status(await host.upload(show="Hidden"), **changes)
    await host.start()

    overview = await admin.overview()
    states = {show["name"].split(" ")[1]: show for show in overview["shows"]}
    assert states.pop("rate")["state"] == "waiting"
    assert {name: show["state"] for name, show in states.items()} == {name: name for name in cases}
    assert set(states["failed"]) == {"name", "host", "state", "since", "reason"} and states["failed"]["reason"] == "Not readable"
    assert overview["counts"]["attention"] == 7 and overview["system"]["problems"] == []
    assert overview["system"]["last_run"] == NOW
    world.clock.forward(minutes=61)
    assert (await admin.overview())["system"]["problems"] == ["late_run"]
    for last_check, problems in [("2026-12-25T01:01:00Z", []), ("2026-12-25T01:00:59Z", ["late_check"]), (None, [])]:
        world.ran(last_check=last_check)
        assert (await admin.overview())["system"]["problems"] == problems
    world.configure(min_free_gb=10**9)
    assert "low_space" in (await (await world.admin()).overview())["system"]["problems"]


async def test_published_shows(world):
    world.configure(max_uploads_per_key_per_day=100, max_uploads_per_day=100)
    world.ran()
    host, admin = world.host(), await world.admin()
    both = ["mixcloud", "archive"]
    cases = {
        "both": {}, "archive": {"places": ["archive"], "notice": "mixcloud_gone"}, "mixcloud": {"places": ["mixcloud"], "length": 7122},
        "requested": {}, "deleting": {}, "unfinished": {"finished": None, "created": "2026-12-26T13:00:00Z"},
    }
    uploads = {}
    for name, changes in cases.items():
        uploads[name] = await host.published(show=f"Show {name}")
        world.write_status(uploads[name], **changes)
        world.clock.forward(minutes=1)
    for number, name in enumerate(("requested", "deleting"), 1):
        await host.post(f"/uploads/{uploads[name]}/delete", {"mixcloud": True, "archive": True})
        assert (await host.status(uploads[name]))["state"] == "requested"
        if name == "deleting":
            await admin.call("POST", "decisions", decision(number))
            assert (await host.status(uploads[name]))["state"] == "deleting"
    hidden = [await host.published() for _ in range(3)] + [await host.upload(), await host.start()]
    for upload, state in zip(hidden, ("deleted", "withdrawn", "published")):
        world.write_status(upload, state=state, places=[])
    job = (await host.post(f"/uploads/{uploads['both']}/edit", {**details(), "new_cover": False})).json()["id"]
    await host.post(f"/uploads/{job}/finish")
    world.write_status(job, state="published", places=both)

    overview = await admin.overview()
    shows = {show["name"].split(" ")[1]: show for show in overview["published"]}
    assert list(shows) == ["unfinished", "deleting", "requested", "mixcloud", "archive", "both"]
    assert shows["mixcloud"] == {
        "name": "Show mixcloud @ ChuntFM 2026-12-21", "host": "Pola", "uploaded": "2026-12-26T12:02:00Z", "places": ["mixcloud"],
        "url": world.read_status(uploads["mixcloud"])["url"], "length": 7122,
    }
    assert (shows["archive"]["places"], shows["archive"]["url"], shows["archive"]["length"]) == (["archive"], None, None)
    assert shows["unfinished"]["uploaded"] == "2026-12-26T13:00:00Z"
    assert overview["counts"] == {"requests": 1, "attention": 0}
    text = json.dumps(overview["published"])
    assert not re.search(r"[0-9a-f]{32}", text) and "mixcloud_key" not in text and "archive_file" not in text


async def test_only_the_latest_published_shows_are_listed(world, monkeypatch):
    assert MAX_PUBLISHED == 50
    monkeypatch.setattr("station.admin.MAX_PUBLISHED", 2)
    host, admin = world.host(), await world.admin()
    # The order is that of the end of the upload, not of its start
    for name, finished in [("old", "10"), ("new", "12"), ("middle", "11")]:
        world.write_status(await host.published(show=name), finished=f"2026-12-26T{finished}:00:00Z")
    assert [show["name"].split(" ")[0] for show in (await admin.overview())["published"]] == ["new", "middle"]


async def test_hosts(world):
    admin = await world.admin()
    empty = (await admin.call("GET", "hosts")).json()
    assert empty == {"hosts": [], "mails_left": 20, "mails_per_day": 20}
    added = await admin.call("POST", "hosts", {"name": "  Kiosk   Kollektiv ", "mail": "kiosk@example.org", "needs_approval": True})
    view = {
        "name": "Kiosk Kollektiv", "mail": "kiosk@example.org", "link_date": "2026-12-26", "last_upload": None, "uploads": 0,
        "needs_approval": True, "revoked": False,
    }
    assert added.json() == view
    assert problem(await admin.call("POST", "hosts", {"name": "kiosk kollektiv", "mail": None, "needs_approval": False})) == (409, "name_taken")
    for name in ("", "  ", "x" * 101, "a\u0000b"):
        answer = await admin.call("POST", "hosts", {"name": name, "mail": None, "needs_approval": False})
        assert problem(answer) == (422, "validation") and "name" in answer.json()["fields"]
    changed = await admin.call("PUT", "hosts", {"name": "Kiosk Kollektiv", "mail": None, "needs_approval": False})
    assert changed.json() == {**view, "mail": None, "needs_approval": False}

    link = (await admin.call("POST", "hosts/link", {"name": "Kiosk Kollektiv"})).json()["link"]
    key = re.fullmatch(r"https://upload\.example\.org/#([\w-]{22,64})", link)[1]
    host = world.host("Pola")
    host.key = key
    upload = await host.upload()
    listed = (await admin.call("GET", "hosts")).json()["hosts"]
    assert [entry["name"] for entry in listed] == ["Kiosk Kollektiv", "Pola"]
    assert (listed[0]["uploads"], listed[0]["last_upload"]) == (1, NOW)

    world.clock.forward(days=1)
    assert problem(await admin.call("GET", "hosts")) == (401, "session_expired")
    admin = await world.admin()
    renewed = (await admin.call("POST", "hosts/renew", {"name": "Kiosk Kollektiv"})).json()
    assert renewed["link_date"] == "2026-12-27" and "link" not in renewed
    assert problem(await host.call("GET", "/config")) == (401, "invalid_key")
    host.key = (await admin.call("POST", "hosts/link", {"name": "Kiosk Kollektiv"})).json()["link"].split("#")[1]
    assert (await host.status(upload))["state"] == "waiting"  # still the same person
    assert not list((world.remote / "revoked").iterdir())

    for path, body in [
        ("hosts/link", {}), ("hosts/renew", {}), ("hosts/revoke", {}), ("hosts/send", {"mail": "a@example.org"}),
    ]:
        assert problem(await admin.call("POST", path, {"name": "Nobody", **body})) == (404, "not_found")
    assert problem(await admin.call("PUT", "hosts", {"name": "Nobody", "mail": None, "needs_approval": False})) == (404, "not_found")


async def test_revoke(world):
    host, other, admin = world.host("Pola"), world.host("Kiosk"), await world.admin()
    first = await host.published()
    host.key = world.hosts.renew("Pola", "2026-12-26").key
    unfinished, waiting, foreign = await host.start(), await host.upload(), await other.start()
    key_ids = set(world.hosts.by_name("Pola").key_ids)
    assert (await admin.call("POST", "hosts/revoke", {"name": "Pola"})).json() == {"stopped": True}
    assert {path.name for path in (world.remote / "revoked").iterdir()} == key_ids and len(key_ids) == 2
    assert [path.name for path in (world.remote / "incoming").iterdir()] == [foreign]
    assert not (world.remote / f"status/{unfinished}.json").exists() and (world.remote / "queue" / waiting).exists()
    assert problem(await host.call("GET", "/config")) == (401, "invalid_key")
    assert "Pola" not in (world.settings.state_dir / "keys.txt").read_text()
    # The same name again has no rights on earlier shows
    again = world.host("Pola")
    for upload in (first, waiting):
        assert problem(await again.call("GET", f"/uploads/{upload}")) == (404, "not_found")
        assert problem(await again.post(f"/uploads/{upload}/delete", {"mixcloud": True})) == (404, "not_found")


async def test_second_server_unreachable(world):
    host, admin = world.host("Pola", mail="pola@example.org"), await world.admin()
    published, unfinished = await host.published(), await host.start()
    await host.post(f"/uploads/{published}/delete", {"mixcloud": True, "archive": False})
    world.ran()
    before = await admin.overview()
    await world.stand_in.stop()
    overview = await admin.overview()
    assert overview["system"] == {"free_bytes": None, "last_run": None, "problems": ["unreachable"]}
    assert overview["requests"] == before["requests"] and overview["counts"]["attention"] == 1
    assert problem(await admin.call("POST", "decisions", decision(1))) == (503, "unavailable")
    assert (await admin.call("GET", "hosts")).json()["hosts"][0]["uploads"] == 1
    assert (await admin.call("POST", "hosts/revoke", {"name": "Pola"})).json() == {"stopped": False}
    [entry] = (await admin.call("GET", "hosts")).json()["hosts"]
    assert entry["revoked"] is True
    assert problem(await host.call("GET", "/config")) == (401, "invalid_key")
    for path in ("link", "renew", "send"):
        body = {"name": "Pola", **({"mail": "pola@example.org"} if path == "send" else {})}
        assert problem(await admin.call("POST", f"hosts/{path}", body)) == (404, "not_found")
    assert problem(await admin.call("POST", "hosts", {"name": "Pola", "mail": None, "needs_approval": False})) == (409, "name_taken")
    await world.stand_in.start()
    assert (await admin.call("POST", "hosts/revoke", {"name": "Pola"})).json() == {"stopped": True}
    assert (await admin.call("GET", "hosts")).json()["hosts"] == []
    assert not (world.remote / "incoming" / unfinished).exists()


async def test_send(world):
    world.configure(max_link_mails_per_day=3)
    host, admin = world.host("Pola", mail="pola@example.org"), await world.admin()
    world.host("Kiosk")
    body = {"name": "Pola", "mail": "pola@example.org"}
    assert (await admin.call("POST", "hosts/send", body)).json() == {"mails_left": 2}
    [mail] = world.mails()
    assert mail["arguments"] == ["pola@example.org"]
    assert "To: pola@example.org\n" in mail["text"] and f"\nhttps://upload.example.org/#{host.key}\n" in mail["text"]
    assert "replaces" not in mail["text"]
    for wrong in ({"mail": "other@example.org"}, {"name": "Kiosk"}):
        answer = await admin.call("POST", "hosts/send", {**body, **wrong})
        assert problem(answer) == (422, "validation") and "mail" in answer.json()["fields"]
    world.hosts.renew("Pola", "2026-12-26")
    assert (await admin.call("POST", "hosts/send", body)).json() == {"mails_left": 1}
    assert "This link replaces your earlier one" in world.mails()[1]["text"]
    (world.folder / "mail/broken").touch()
    assert problem(await admin.call("POST", "hosts/send", body)) == (502, "mail_failed")
    assert problem(await admin.call("POST", "hosts/send", body)) == (429, "mail_limit")
    assert (await admin.call("GET", "hosts")).json()["mails_left"] == 0
    assert len(world.mails()) == 3
    world.clock.forward(hours=11, minutes=59)
    assert problem(await admin.call("POST", "hosts/send", body)) == (429, "mail_limit")
    world.clock.forward(minutes=1)  # midnight in UTC
    assert (await (await world.admin()).call("GET", "hosts")).json()["mails_left"] == 3


@pytest.mark.parametrize("address", [
    "", "x", "x@y", "a@example.org,b@example.org", "a@example.org b@example.org", "a@example.org\nBcc: b@example.org", "-oQ/tmp@example.org",
    "a@-example.org", "a..b@example.org", "<a@example.org>", "|sh@example.org", "a@example.org\n", "a" * 65 + "@example.org",
    "a@" + "b" * 60 + ".example.org" * 20,
])
async def test_wrong_addresses(world, address):
    world.host()
    admin = await world.admin()
    for method, name in (("POST", "New"), ("PUT", "Pola")):
        answer = await admin.call(method, "hosts", {"name": name, "mail": address, "needs_approval": False})
        assert problem(answer) == (422, "validation") and "mail" in answer.json()["fields"]
    assert [host.mail for host in world.hosts.all()] == [None]


async def test_no_answer_contains_upload_ids_or_edit_links(world):
    host, admin = world.host("Pola", mail="pola@example.org", needs_approval=True), await world.admin()
    published = await host.published()
    await host.post(f"/uploads/{published}/delete", {"mixcloud": True, "archive": True})
    approval, unfinished = await host.upload(), await host.start()
    world.write_status(approval, length=60)
    failed = await host.upload()
    world.write_status(failed, state="failed")
    handle = world.alert(f"failed-{failed}", f"queue/{failed} was not published.\nID: {failed}")
    numbers = [request["number"] for request in (await admin.overview())["requests"]]
    assert len(numbers) == 2
    for method, path, body in [
        ("GET", "hosts", None), ("POST", "decisions", decision(numbers[0])), ("POST", "decisions", decision(numbers[0])),
        ("PUT", "hosts", {"name": "Pola", "mail": "pola@example.org", "needs_approval": False}), ("POST", "hosts/link", {"name": "Pola"}),
        ("POST", "hosts/send", {"name": "Pola", "mail": "pola@example.org"}), ("POST", "hosts/renew", {"name": "Pola"}),
        ("GET", "overview", None), ("POST", "hosts/revoke", {"name": "Pola"}),
        ("POST", "messages/dismiss", {"handle": handle}), ("POST", "messages/dismiss", {"handle": handle}),
    ]:
        await admin.call(method, path, body)
    assert len(world.admin_answers) == 12
    for path, text in world.admin_answers:
        assert not any(upload in text for upload in (published, approval, unfinished, failed)), path
        assert path == "hosts/link" or host.key not in text
        assert not re.search(r"#[\w-]+/[\w-]+", text)


async def test_actions_are_logged(world):
    admin = await world.admin()
    host = {"name": "Pola", "mail": "pola@example.org", "needs_approval": False}
    await admin.call("POST", "hosts", host)
    await admin.call("PUT", "hosts", {**host, "needs_approval": True})
    for path in ("link", "renew", "revoke"):
        await admin.call("POST", f"hosts/{path}", {"name": "Pola"})
    await admin.call("POST", "logout")
    assert (world.settings.state_dir / "admin.log").read_text() == "".join(f"{NOW} {action}\n" for action in [
        "login", "add host Pola", "change host Pola, needs approval: yes", "show link of Pola", "renew link of Pola",
        "revoke link of Pola, waiting uploads stopped: yes", "logout",
    ])


async def test_state_folder_is_private(world):
    await (await world.admin()).overview()
    await world.host().upload()
    folder = world.settings.state_dir
    assert folder.stat().st_mode & 0o777 == 0o700
    assert {path.stat().st_mode & 0o777 for path in folder.iterdir()} == {0o600}
