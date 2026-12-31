"""The requests of the upload page, with their errors and limits."""

import asyncio
import hashlib
import json
import re

import pytest
from conftest import API, BASE, details, problem, wav

from station.forms import looks_like_audio
from station.naming import published_name

PNG = b"\x89PNG\r\n\x1a\n" + bytes(500)
JPEG = b"\xff\xd8\xff" + bytes(500)


async def test_config(world):
    host = world.host("Pola")
    (world.remote / "jingles/Station ID.wav").write_bytes(b"jingle")
    (world.remote / "jingles/notes.txt").write_text("no jingle")
    (world.remote / "jingles/Link.wav").symlink_to("/etc/hosts")
    answer = (await host.call("GET", "/config")).json()
    assert answer == {
        "station": "ChuntFM", "host": "Pola", "max_file_bytes": 4_000_000_000, "max_hours": 8, "min_seconds": 30,
        "max_name_chars": 100, "part_bytes": 20_000_000, "formats": ["mp3", "wav", "aiff", "flac", "m4a", "ogg"],
        "jingles": ["Station ID"], "allow_edits": True, "manages_archive": False,
    }
    world.ran()
    assert (await host.call("GET", "/config")).json()["manages_archive"] is True


async def test_jingle(world):
    host = world.host()
    (world.remote / "jingles/Station ID.wav").write_bytes(b"jingle")
    (world.remote / "jingles/Link.wav").symlink_to("/etc/hosts")
    answer = await host.call("GET", "/jingles/Station%20ID")
    assert (answer.content, answer.headers["content-type"]) == (b"jingle", "audio/wav")
    for name in ("Link", "Other", "..%2F..%2Fetc%2Fhosts", "Station%20ID.wav"):
        assert problem(await host.call("GET", f"/jingles/{name}")) == (404, "not_found")


async def test_complete_upload(world):
    host = world.host()
    upload = await host.start(1000, name=" A different name ", edit={"start": 1.5, "end": 50, "jingle_start": None, "jingle_end": None})
    status = await host.status(upload)
    assert status == {
        "id": upload, "state": "uploading", "size": 0, "name": "A different name", "url": None, "places": [],
        "targets": ["mixcloud", "archive"], "notice": None, "reason": None, "correction": None, "details": {**details(), "name": "A different name", "hosts": []}, "hosts_tagged": None,
        "uploaded": "2026-12-26T12:00:00Z", "length": None,
    }
    content = wav(1000)
    assert (await host.put(upload, content[:400])).json() == {"size": 400}
    assert (await host.status(upload))["size"] == 400
    assert problem(await host.post(f"/uploads/{upload}/finish")) == (409, "offset")
    assert (await host.put(upload, content[400:], 400)).json() == {"size": 1000}
    assert (await host.call("PUT", f"/uploads/{upload}/cover", content=JPEG, headers={"Content-Type": "image/jpeg"})).json() == {}
    assert (await host.call("PUT", f"/uploads/{upload}/cover", content=PNG, headers={"Content-Type": "image/png"})).json() == {}
    assert (await host.post(f"/uploads/{upload}/finish")).json() == {"state": "waiting"}
    assert (await host.post(f"/uploads/{upload}/finish")).json() == {"state": "waiting"}

    folder = world.remote / "queue" / upload
    assert sorted(path.name for path in folder.iterdir()) == ["audio.wav", "cover.png", "meta.json"]
    assert (folder / "audio.wav").read_bytes() == content and (folder / "cover.png").read_bytes() == PNG
    assert not list((world.remote / "incoming").iterdir())
    meta = json.loads((folder / "meta.json").read_text())
    assert meta == world.read_status(upload)
    assert (meta["host"], meta["state"], meta["cover"], meta["finished"]) == ("Pola", "waiting", "cover.png", "2026-12-26T12:00:00Z")
    assert host.key not in json.dumps(meta)
    assert problem(await host.put(upload, content)) == (422, "validation")

    world.publish(upload)
    status = await host.status(upload)
    assert (status["state"], status["places"], status["size"]) == ("published", ["mixcloud", "archive"], 1000)
    assert status["url"].startswith("https://example.org/station/")


async def test_key(world):
    host = world.host()
    upload = await host.start()
    for key in ("", "short", "x" * 32, host.key[:-1], host.key + "0", "ä" * 30):
        for method, path in [("GET", "/config"), ("GET", f"/uploads/{upload}"), ("PUT", f"/uploads/{upload}/audio?offset=0"),
                             ("PUT", f"/uploads/{upload}/cover"), ("POST", "/uploads"), ("POST", f"/uploads/{upload}/finish"),
                             ("POST", f"/uploads/{upload}/delete"), ("POST", f"/uploads/{upload}/edit"), ("GET", "/jingles/x")]:
            answer = await host.call(method, path, headers={"X-Upload-Key": key.encode()})
            assert problem(answer) == (401, "invalid_key")


async def test_other_host_has_no_access(world):
    host, other = world.host("Pola"), world.host("Kiosk")
    unfinished, published = await host.start(), await host.published()
    before = world.read_status(published)
    for upload in (unfinished, published, "0" * 32, "..", "..%2Fstatus", unfinished.upper(), unfinished + "0"):
        assert problem(await other.call("GET", f"/uploads/{upload}"))[1] == "not_found"
        assert problem(await other.put(upload, wav(1000)))[1] == "not_found"
        assert problem(await other.call("PUT", f"/uploads/{upload}/cover", content=PNG, headers={"Content-Type": "image/png"}))[1] == "not_found"
        assert problem(await other.post(f"/uploads/{upload}/finish"))[1] == "not_found"
        assert problem(await other.post(f"/uploads/{upload}/delete", {}))[1] == "not_found"
        assert problem(await other.post(f"/uploads/{upload}/delete", {"mixcloud": True, "archive": False}))[1] == "not_found"
        assert problem(await other.post(f"/uploads/{upload}/edit", {**details(), "new_cover": False}))[1] == "not_found"
    assert world.read_status(published) == before and not world.requests()
    assert (await host.status(unfinished))["size"] == 0


@pytest.mark.parametrize("changes, field", [
    ({"show": "  "}, "show"), ({"show": "@ ChuntFM 2026-12-21"}, "show"), ({"show": "x" * 80}, "name"),
    ({"show": "a\u0000b"}, "show"), ({"show": 5}, "show"),
    ({"name": " "}, "name"), ({"name": "x" * 101}, "name"), ({"name": "a\nb"}, "name"), ({"name": "a\u2028b"}, "name"),
    ({"date": "2026-02-30"}, "date"), ({"date": "26-12-21"}, "date"), ({"date": "20261221"}, "date"),
    ({"description": "x" * 1001}, "description"), ({"description": "a\u0007b"}, "description"),
    ({"tags": list("abcdef")}, "tags"), ({"tags": [""]}, "tags"), ({"tags": "abc"}, "tags"),
    ({"tracklist": [{"start": -1, "artist": "a", "title": "b"}]}, "tracklist"),
    ({"tracklist": [{"start": 1, "artist": "", "title": "b"}]}, "tracklist"),
    ({"tracklist": [{"start": 1, "artist": "a", "title": "b\u0085"}] * 501}, "tracklist"),
    ({"hosts": ["anna", "bert", "cora"]}, "hosts"), ({"hosts": ["Anna", "anna"]}, "hosts"), ({"hosts": ["anna/show"]}, "hosts"),
    ({"hosts": [""]}, "hosts"), ({"hosts": ["@anna"]}, "hosts"), ({"hosts": ["anna\n"]}, "hosts"), ({"hosts": ["änna"]}, "hosts"),
    ({"hosts": ["x" * 51]}, "hosts"), ({"hosts": "anna"}, "hosts"), ({"hosts": None}, "hosts"), ({"hosts": [5]}, "hosts"),
    ({"size": 0}, "size"), ({"size": -1}, "size"), ({"ext": "m3u"}, "ext"), ({"ext": "../x"}, "ext"),
    ({"duration": 29}, "duration"), ({"duration": 8 * 3600 + 1}, "duration"),
    ({"edit": {"start": 40, "end": None, "jingle_start": None, "jingle_end": None}}, "end"),
    ({"edit": {"start": 61, "end": None, "jingle_start": None, "jingle_end": None}}, "start"),
    ({"edit": {"start": 10, "end": 39, "jingle_start": None, "jingle_end": None}}, "end"),
    ({"edit": {"start": None, "end": 61, "jingle_start": None, "jingle_end": None}}, "end"),
    ({"edit": {"start": None, "end": None, "jingle_start": "../meta", "jingle_end": None}}, "jingle_start"),
    ({"edit": {"start": None, "end": None}}, "edit"), ({"reference": "short"}, "reference"),
])
async def test_validation(world, changes, field):
    host = world.host()
    answer = await host.post("/uploads", {**host.body(1000), **changes})
    assert problem(answer) == (422, "validation")
    assert field in answer.json()["fields"]
    assert not list((world.remote / "incoming").iterdir()) and not list((world.remote / "status").iterdir())


async def test_strange_bodies(world):
    host = world.host()
    for content in (b"", b"[]", b"null", b"{", b"\xff", b'{"show": "\\ud800"}', b"[" * 100_000):
        assert problem(await host.call("POST", "/uploads", content=content)) == (422, "validation")
    assert problem(await host.post("/uploads", {**host.body(1000), "path": "/etc"})) == (422, "validation")
    assert problem(await host.call("POST", "/uploads", content=b" " * 600_000)) == (413, "too_large")
    assert problem(await host.post("/uploads", host.body(4_000_000_001))) == (413, "too_large")


async def test_accepted_edges(world):
    host = world.host()
    (world.remote / "jingles/ID.mp3").write_bytes(b"x")
    world.configure(max_unfinished_per_key=10)
    world.stand_in.free_bytes = 10**12
    for changes in (
        {"duration": None}, {"duration": 30}, {"duration": 8 * 3600}, {"tags": []}, {"tracklist": []}, {"name": None}, {"name": "x" * 100},
        {"edit": {"start": 10, "end": 40, "jingle_start": "ID", "jingle_end": "ID"}}, {"hosts": []}, {"hosts": ["x" * 50, "A_b-9"]},
    ):
        world.clock.forward(days=1)
        await host.start(**changes)


def test_names():
    cases = json.loads((API.parent / "tests/names.json").read_text())
    assert len(cases) > 30
    for case in cases:
        assert published_name(case["in"], case["date"], None, "ChuntFM") == case["out"]


def test_formats():
    frame = b"\xff\xfb\x90\x00" + bytes(413)  # MP3, 128 kbit/s, 44.1 kHz
    good = [b"ID3\x04", frame * 2, bytes(3000) + frame * 2, wav(100), b"fLaC", b"OggS", b"\0\0\0\x20ftypM4A ", b"FORM\0\0\0\0AIFFCOMM"]
    bad = [b"", b"#EXTM3U\n/etc/passwd\n", b"ffconcat version 1.0\nfile x", b"[playlist]", PNG, JPEG, b"RIFF\0\0\0\0AVI LIST", b"\xff" * 5000]
    assert [looks_like_audio(head) for head in good] == [True] * len(good)
    assert [looks_like_audio(head) for head in bad] == [False] * len(bad)


async def test_wrong_files_are_refused(world):
    host = world.host()
    upload = await host.start(1000, ext="mp3")
    playlist = b"#EXTM3U\n#EXTINF:1,x\nfile:///etc/passwd\n"
    answer = await host.put(upload, playlist)
    assert problem(answer) == (422, "validation") and "ext" in answer.json()["fields"]
    assert (await host.status(upload))["size"] == 0
    for content_type, content, code in [
        ("image/gif", b"GIF89a", 422), ("image/png", JPEG, 422), ("image/jpeg", PNG, 422), ("image/png", b"", 422),
        ("image/png", PNG + bytes(10_000_000), 413),
    ]:
        answer = await host.call("PUT", f"/uploads/{upload}/cover", content=content, headers={"Content-Type": content_type})
        assert answer.status_code == code

    async def endless():
        yield PNG
        for _ in range(200):
            yield bytes(100_000)

    answer = await host.call("PUT", f"/uploads/{upload}/cover", content=endless(), headers={"Content-Type": "image/png"})
    assert problem(answer) == (413, "too_large")
    assert not list((world.remote / "incoming" / upload).glob("cover.[jp][pn]g"))


async def test_parts(world):
    world.configure(part_mb=0.0005)
    host = world.host()
    content = wav(1000)
    upload = await host.start(1000)
    for offset in ("", "?offset=", "?offset=-1", "?offset=1.5", "?offset=x"):
        assert problem(await host.call("PUT", f"/uploads/{upload}/audio{offset}", content=b"x")) == (422, "validation")
    assert problem(await host.put(upload, content[:501])) == (413, "too_large")
    await host.put(upload, content[:500])
    gap = await host.put(upload, content[501:900], 501)
    assert problem(gap) == (409, "offset") and gap.json()["size"] == 500
    # A repeated part overwrites, and the answer is what has arrived in total
    assert (await host.put(upload, content[:300])).json() == {"size": 500}
    assert (await host.put(upload, content[400:900], 400)).json() == {"size": 900}
    assert problem(await host.put(upload, bytes(101), 900)) == (413, "too_large")

    async def unannounced():
        yield bytes(101)

    assert problem(await host.put(upload, unannounced(), 900)) == (413, "too_large")
    assert (await host.status(upload))["size"] == 900
    assert (await host.put(upload, content[900:], 900)).json() == {"size": 1000}
    await host.post(f"/uploads/{upload}/finish")
    assert (world.remote / "queue" / upload / "audio.wav").read_bytes() == content


async def test_same_reference_is_the_same_upload(world):
    host, other = world.host("Pola"), world.host("Kiosk")
    body = host.body(1000)
    answers = await asyncio.gather(*(host.post("/uploads", body) for _ in range(5)))
    ids = {answer.json()["id"] for answer in answers}
    assert len(ids) == 1
    assert (await other.post("/uploads", body)).json()["id"] not in ids
    # After a cancelled upload the reference is free again
    await host.post(f"/uploads/{ids.copy().pop()}/delete", {})
    assert (await host.post("/uploads", body)).json()["id"] not in ids


async def test_unfinished_limit(world):
    host, other = world.host("Pola"), world.host("Kiosk")
    first, _ = await host.start(), await host.start()
    assert problem(await host.post("/uploads", host.body(1000))) == (429, "limit_reached")
    await other.start()
    assert (await host.post(f"/uploads/{first}/delete", {})).json() == {"state": "withdrawn"}
    await host.start()


async def test_daily_limits(world):
    world.configure(max_uploads_per_key_per_day=2, max_uploads_per_day=3)
    host, other, third = world.host("Pola"), world.host("Kiosk"), world.host("Third")
    cancelled = await host.start()
    await host.post(f"/uploads/{cancelled}/delete", {})  # does not count
    await host.upload()
    await host.upload()
    assert problem(await host.post("/uploads", host.body(1000))) == (429, "limit_reached")
    host.key = world.hosts.renew("Pola", "2026-12-26").key  # a new link does not reset the limit
    assert problem(await host.post("/uploads", host.body(1000))) == (429, "limit_reached")
    await other.upload()
    assert problem(await third.post("/uploads", third.body(1000))) == (429, "limit_reached")
    world.clock.forward(hours=12)  # midnight in UTC
    await host.start()


async def test_space(world):
    host = world.host()
    one = 1000 + 8 * 288_000_000  # what is reserved for one upload
    world.configure(min_free_gb=25 - 2.5 * one / 1e9)
    await host.start()
    waiting = await host.upload()
    other = world.host("Kiosk")
    assert problem(await other.post("/uploads", other.body(1000))) == (507, "no_space")
    world.write_status(waiting, state="processing")
    assert problem(await other.post("/uploads", other.body(1000))) == (507, "no_space")
    world.publish(waiting)
    await other.start()


async def test_cancel(world):
    host = world.host()
    upload = await host.start()
    await host.put(upload, wav(400))
    await host.call("PUT", f"/uploads/{upload}/cover", content=PNG, headers={"Content-Type": "image/png"})
    assert problem(await host.post(f"/uploads/{upload}/delete", {"mixcloud": True})) == (422, "validation")
    assert (await host.post(f"/uploads/{upload}/delete", {})).json() == {"state": "withdrawn"}
    assert problem(await host.call("GET", f"/uploads/{upload}")) == (404, "not_found")
    assert problem(await host.post(f"/uploads/{upload}/delete", {})) == (404, "not_found")
    assert not list((world.remote / "incoming").iterdir()) and not world.requests()


@pytest.mark.parametrize("state", ["waiting", "processing", "failed"])
async def test_withdraw(world, state):
    host = world.host()
    upload = await host.upload()
    world.write_status(upload, state=state, reason="Not readable" if state == "failed" else None)
    before = world.read_status(upload)
    assert problem(await host.post(f"/uploads/{upload}/delete", {"mixcloud": True, "archive": False})) == (422, "validation")
    assert (await host.post(f"/uploads/{upload}/delete", {})).json() == {"state": "deleting"}
    status = await host.status(upload)
    assert (status["state"], status["reason"]) == ("deleting", None)
    assert world.read_status(upload) == before
    assert world.requests() == [{
        "number": 1, "kind": "withdrawal", "upload": upload, "places": None, "asked": "2026-12-26T12:00:00Z",
        "key_id": before["key_id"], "host": "Pola",
    }]
    assert problem(await host.post(f"/uploads/{upload}/delete", {})) == (422, "validation")
    world.write_status(upload, state="withdrawn")
    assert (await host.status(upload))["state"] == "withdrawn"


async def test_deletion_request(world):
    host = world.host()
    upload = await host.published(places=["mixcloud"])
    world.write_status(upload, notice="deletion_refused", reason="No")
    before = world.read_status(upload)
    for body in ({}, {"mixcloud": False, "archive": False}, {"mixcloud": True, "archive": True}, {"mixcloud": 1}, {"places": ["mixcloud"]}):
        assert problem(await host.post(f"/uploads/{upload}/delete", body)) == (422, "validation")
    assert not world.requests()
    assert (await host.post(f"/uploads/{upload}/delete", {"mixcloud": True, "archive": False})).json() == {"state": "requested"}
    status = await host.status(upload)
    assert (status["state"], status["places"], status["notice"], status["reason"]) == ("requested", ["mixcloud"], None, None)
    assert world.read_status(upload) == before
    [request] = world.requests()
    assert (request["kind"], request["places"], request["upload"]) == ("deletion", ["mixcloud"], upload)
    assert problem(await host.post(f"/uploads/{upload}/delete", {"mixcloud": True, "archive": False})) == (422, "validation")
    # The cron job has carried it out
    (world.remote / "requests/1.json").unlink()
    world.write_status(upload, state="deleted", places=[], notice=None, reason=None)
    status = await host.status(upload)
    assert (status["state"], status["places"], status["url"]) == ("deleted", [], None)
    # Numbers are never used twice
    second = await host.published()
    await host.post(f"/uploads/{second}/delete", {"mixcloud": False, "archive": True})
    assert world.requests()[0]["number"] == 2


async def test_show_that_was_removed_on_mixcloud(world):
    host = world.host()
    kept, lost = await host.published(), await host.published(places=["mixcloud"])
    gone = {"url": None, "notice": "mixcloud_gone"}
    world.write_status(kept, places=["archive"], **gone)
    world.write_status(lost, state="deleted", places=[], **gone)
    fields = ("state", "places", "url", "notice", "reason")
    assert [(await host.status(kept))[name] for name in fields] == ["published", ["archive"], None, "mixcloud_gone", None]
    assert [(await host.status(lost))[name] for name in fields] == ["deleted", [], None, "mixcloud_gone", None]
    assert problem(await host.post(f"/uploads/{kept}/edit", {**details(), "new_cover": False})) == (410, "gone")
    assert (await host.post(f"/uploads/{kept}/delete", {"mixcloud": False, "archive": True})).json() == {"state": "requested"}


async def test_correction(world):
    host = world.host()
    upload = await host.published()
    before = world.read_status(upload)
    body = {**details(show="New name", tags=[]), "new_cover": True}
    job = (await host.post(f"/uploads/{upload}/edit", body)).json()["id"]
    assert (await host.status(upload))["correction"] is None
    assert problem(await host.post(f"/uploads/{job}/finish")) == (422, "validation")  # the cover is missing
    assert (await host.call("PUT", f"/uploads/{job}/cover", content=PNG, headers={"Content-Type": "image/png"})).json() == {}
    assert problem(await host.put(job, wav(100))) == (422, "validation")
    rival = (await host.post(f"/uploads/{upload}/edit", {**body, "new_cover": False})).json()["id"]
    assert (await host.post(f"/uploads/{job}/finish")).json() == {"state": "waiting"}
    assert problem(await host.post(f"/uploads/{rival}/finish")) == (409, "correction_waiting")
    assert problem(await host.post(f"/uploads/{upload}/edit", body)) == (409, "correction_waiting")
    assert problem(await host.post(f"/uploads/{job}/edit", body)) == (422, "validation")
    assert problem(await host.post(f"/uploads/{job}/delete", {})) == (422, "validation")
    assert (await host.status(upload))["correction"] == {"id": job, "state": "waiting", "reason": None, "notice": None}
    meta = json.loads((world.remote / "queue" / job / "meta.json").read_text())
    assert (meta["type"], meta["upload"], meta["cover"], meta["name"]) == ("edit", upload, "cover.png", "New name @ ChuntFM 2026-12-21")
    assert meta["details"]["tags"] == [] and world.read_status(upload) == before
    assert sorted(path.name for path in (world.remote / "queue" / job).iterdir()) == ["cover.png", "meta.json"]

    world.write_status(job, state="failed", reason="It is gone.", notice="gone")
    assert (await host.status(upload))["correction"] == {"id": job, "state": "failed", "reason": "It is gone.", "notice": "gone"}
    world.clock.forward(minutes=1)
    assert (await host.post(f"/uploads/{rival}/finish")).json() == {"state": "waiting"}
    assert (await host.status(upload))["correction"]["id"] == rival
    assert (await host.status(rival))["state"] == "waiting"


async def test_hosts_on_mixcloud(world):
    host = world.host()
    upload = await host.start(hosts=["Anna_1", "bert-2"])
    assert world.read_status(upload)["details"]["hosts"] == ["Anna_1", "bert-2"] and world.read_status(upload)["hosts_tagged"] is None
    # The API keeps what the cron job has written when it writes the file again
    world.write_status(upload, hosts_tagged=["Anna_1"], archive_file="show.mp3")
    await host.put(upload, wav(1000))
    await host.post(f"/uploads/{upload}/finish")
    status = world.read_status(upload)
    assert (status["state"], status["hosts_tagged"], status["archive_file"]) == ("waiting", ["Anna_1"], "show.mp3")
    assert json.loads((world.remote / f"queue/{upload}/meta.json").read_text())["details"]["hosts"] == ["Anna_1", "bert-2"]
    world.publish(upload)
    for tagged in (None, [], ["Anna_1"], ["Anna_1", "bert-2"]):
        world.write_status(upload, hosts_tagged=tagged)
        by_handle = (await host.call("GET", f"/uploads/{handle_of(upload)}")).json()
        for answer in (await host.status(upload), by_handle, *await listed(host)):
            assert (answer["details"]["hosts"], answer["hosts_tagged"]) == (["Anna_1", "bert-2"], tagged)


async def test_hosts_in_a_correction(world):
    host = world.host()
    upload = await host.published(hosts=["Anna", "bert"])
    world.write_status(upload, hosts_tagged=["Anna"])
    before = world.read_status(upload)

    async def correct(name: str, **changes) -> list[str]:
        job = (await host.post(f"/uploads/{name}/edit", details(new_cover=False, **changes))).json()["id"]
        await host.post(f"/uploads/{job}/finish")
        meta = json.loads((world.remote / f"queue/{job}/meta.json").read_text())
        assert meta == world.read_status(job) and meta["hosts_tagged"] is None
        world.write_status(job, state="published")
        return meta["details"]["hosts"]

    # Without the field the hosts stay, also by handle. An empty list removes them. The same list can be sent again.
    assert await correct(upload) == await correct(handle_of(upload)) == ["Anna", "bert"]
    assert await correct(upload, hosts=["Anna", "bert"]) == ["Anna", "bert"]
    assert await correct(upload, hosts=[]) == []
    assert await correct(upload, hosts=["cora"]) == ["cora"]
    assert world.read_status(upload) == before
    for hosts in (["a", "b", "c"], ["a", "A"], ["a/b"], [""], "a", None):
        answer = await host.post(f"/uploads/{upload}/edit", details(new_cover=False, hosts=hosts))
        assert problem(answer) == (422, "validation") and set(answer.json()["fields"]) == {"hosts"}


async def test_records_from_before_the_hosts(world):
    host = world.host()
    upload = await host.published()
    record = world.read_status(upload)
    del record["hosts_tagged"], record["details"]["hosts"]
    (world.remote / f"status/{upload}.json").write_text(json.dumps(record))
    for answer in (await host.status(upload), *await listed(host)):
        assert (answer["details"]["hosts"], answer["hosts_tagged"]) == ([], None)
    assert (await host.post(f"/uploads/{upload}/edit", details(new_cover=False))).status_code == 200


BOTH, ONLY_MIXCLOUD, ONLY_ARCHIVE = ["mixcloud", "archive"], ["mixcloud"], ["archive"]
NO_CHANGES = {"start": None, "end": None, "jingle_start": None, "jingle_end": None}


@pytest.mark.parametrize(("sent", "stored"), [
    ({}, BOTH), ({"targets": BOTH}, BOTH), ({"targets": ONLY_MIXCLOUD}, ONLY_MIXCLOUD), ({"targets": ONLY_ARCHIVE}, ONLY_ARCHIVE),
])
async def test_targets(world, sent, stored):
    host = world.host()
    world.ran()
    upload = await host.upload(**sent)
    meta = json.loads((world.remote / f"queue/{upload}/meta.json").read_text())
    assert meta["targets"] == stored and meta == world.read_status(upload)
    world.publish(upload, stored)
    by_handle = (await host.call("GET", f"/uploads/{handle_of(upload)}")).json()
    for answer in (await host.status(upload), by_handle, *await listed(host)):
        assert (answer["targets"], answer["places"]) == (stored, stored)


async def test_wrong_targets(world):
    host = world.host()
    world.ran()
    for targets in (
        [], ["archive", "mixcloud"], ["mixcloud", "mixcloud"], ["mixcloud", "archive", "archive"], ["Mixcloud"], ["youtube"],
        "archive", None, [1], {},
    ):
        answer = await host.post("/uploads", host.body(1000, targets=targets))
        assert problem(answer) == (422, "validation"), targets
        assert answer.json()["fields"] == {"targets": "Choose Mixcloud, the station's restream, or both."}
    assert await listed(host) == []


async def test_targets_need_the_archive_of_this_system(world):
    host = world.host()
    for prepare in (lambda: None, lambda: world.ran(manages_archive=False)):
        prepare()
        for targets in (ONLY_MIXCLOUD, ONLY_ARCHIVE):
            answer = await host.post("/uploads", host.body(1000, targets=targets))
            assert problem(answer) == (422, "validation")
            assert answer.json()["fields"] == {"targets": "This choice is not possible at the moment. Select both places."}
    assert world.read_status(await host.start(targets=BOTH))["targets"] == BOTH


async def test_no_jingles_and_no_hosts_without_mixcloud(world):
    host = world.host()
    (world.remote / "jingles/ID.wav").write_bytes(b"jingle")
    for changes, field, text in (
        ({"edit": {**NO_CHANGES, "jingle_start": "ID"}}, "jingle_start", "Jingles exist only on Mixcloud."),
        ({"edit": {**NO_CHANGES, "jingle_end": "ID"}}, "jingle_end", "Jingles exist only on Mixcloud."),
        ({"hosts": ["anna"]}, "hosts", "Hosts are tagged only on Mixcloud."),
    ):
        world.ran()
        answer = await host.post("/uploads", host.body(1000, targets=ONLY_ARCHIVE, **changes))
        assert problem(answer) == (422, "validation") and set(answer.json()["fields"]) == {field}
        assert answer.json()["fields"][field].startswith(text)
        await host.upload(targets=ONLY_MIXCLOUD, **changes)
        world.clock.forward(days=1)
    await host.upload(targets=ONLY_ARCHIVE, hosts=[], edit={**NO_CHANGES, "start": 5, "end": 50})


async def test_records_from_before_the_targets(world):
    host = world.host()
    upload = await host.published()
    record = world.read_status(upload)
    del record["targets"]
    (world.remote / f"status/{upload}.json").write_text(json.dumps(record))
    for answer in (await host.status(upload), *await listed(host)):
        assert answer["targets"] == BOTH
    assert (await host.post(f"/uploads/{upload}/edit", details(new_cover=False))).status_code == 200


async def test_targets_and_corrections(world):
    host = world.host()
    world.ran()
    body = details(new_cover=False)
    archived = await host.published(places=ONLY_ARCHIVE, targets=ONLY_ARCHIVE)
    for name in (archived, handle_of(archived)):
        answer = await host.post(f"/uploads/{name}/edit", body)
        assert problem(answer) == (410, "gone")
        assert answer.json()["message"] == "This show is not on Mixcloud, so it cannot be corrected."
    show = await host.published(places=ONLY_MIXCLOUD, targets=ONLY_MIXCLOUD)
    # The choice cannot be changed by a correction
    assert problem(await host.post(f"/uploads/{show}/edit", {**body, "targets": BOTH})) == (422, "validation")
    job = (await host.post(f"/uploads/{show}/edit", body)).json()["id"]
    await host.post(f"/uploads/{job}/finish")
    assert world.read_status(job)["targets"] is None and world.read_status(show)["targets"] == ONLY_MIXCLOUD


async def test_targets_count_for_the_limits(world):
    world.configure(max_uploads_per_key_per_day=2)
    host = world.host()
    world.ran()
    for targets in (ONLY_ARCHIVE, ONLY_MIXCLOUD):
        await host.upload(targets=targets)
    for targets in (BOTH, ONLY_MIXCLOUD, ONLY_ARCHIVE):
        assert problem(await host.post("/uploads", host.body(1000, targets=targets))) == (429, "limit_reached")


async def test_correction_is_refused(world):
    host = world.host()
    body = {**details(), "new_cover": False}
    waiting = await host.upload()
    assert problem(await host.post(f"/uploads/{waiting}/edit", body)) == (422, "validation")
    archived = await host.published(places=["archive"])
    assert problem(await host.post(f"/uploads/{archived}/edit", body)) == (410, "gone")
    asked = await host.published()
    assert problem(await host.post(f"/uploads/{asked}/edit", details())) == (422, "validation")
    await host.post(f"/uploads/{asked}/delete", {"mixcloud": True, "archive": True})
    assert problem(await host.post(f"/uploads/{asked}/edit", body)) == (422, "validation")
    world.configure(allow_edits=False)
    published = await host.published()
    assert problem(await host.post(f"/uploads/{published}/edit", body)) == (422, "validation")


async def test_flagged_hosts_correct_only_if_the_setting_allows_it(world):
    host = world.host("Nachtbus", needs_approval=True)
    published = await host.published()
    assert (await host.call("GET", "/config")).json()["allow_edits"] is True
    assert (await host.post(f"/uploads/{published}/edit", details(new_cover=False))).status_code == 200
    world.configure(allow_edits_flagged_hosts=False)
    other = await host.published()
    assert (await host.call("GET", "/config")).json()["allow_edits"] is False
    assert problem(await host.post(f"/uploads/{other}/edit", details(new_cover=False))) == (422, "validation")
    assert (await world.host("Pola").call("GET", "/config")).json()["allow_edits"] is True


async def test_correction_limits(world):
    world.configure(max_edits_per_key_per_day=2, max_edits_per_day=3)
    host, other = world.host("Pola"), world.host("Kiosk")
    body = {**details(), "new_cover": False}
    own, foreign = await host.published(), await other.published()
    for _ in range(2):
        await host.post(f"/uploads/{own}/edit", body)
    assert problem(await host.post(f"/uploads/{own}/edit", body)) == (429, "limit_reached")
    assert (await other.post(f"/uploads/{foreign}/edit", body)).status_code == 200
    assert problem(await other.post(f"/uploads/{foreign}/edit", body)) == (429, "limit_reached")
    await host.start()  # uploads have their own limit


async def test_show_that_needs_approval(world):
    host = world.host(needs_approval=True)
    upload = await host.upload()
    assert (await host.status(upload))["state"] == "approval"
    [request] = world.requests()
    assert (request["kind"], request["upload"], request["places"]) == ("show", upload, None)
    assert (world.remote / "queue" / upload / "meta.json").exists()


async def test_cors_and_unknown_addresses(world):
    host = world.host()
    ask = {"Access-Control-Request-Method": "PUT", "Access-Control-Request-Headers": "x-upload-key,x-admin-key,x-admin-session,content-type"}
    good = await world.http.options(f"{BASE}/config", headers={"Origin": "https://upload.example.org", **ask})
    assert good.status_code == 200
    assert good.headers["access-control-allow-origin"] == "https://upload.example.org"
    assert sorted(good.headers["access-control-allow-methods"].split(", ")) == ["GET", "POST", "PUT"]
    bad = await world.http.options(f"{BASE}/config", headers={"Origin": "https://other.example.org", **ask})
    assert "access-control-allow-origin" not in bad.headers
    refused = await host.call("GET", "/uploads/x", headers={"Origin": "https://upload.example.org"})
    assert refused.headers["access-control-allow-origin"] == "https://upload.example.org"
    for path in ("/docs", "/redoc", "/openapi.json", "/", "/admin"):
        assert (await world.http.get(BASE + path)).status_code == 404
        assert (await world.http.get("http://api.example.org" + path)).status_code == 404
    assert (await host.call("DEL" + "ETE", "/config")).status_code == 405


async def listed(host) -> list[dict]:
    answer = await host.call("GET", "/uploads")
    assert answer.status_code == 200, answer.text
    assert set(answer.json()) == {"uploads"}
    return answer.json()["uploads"]


def handle_of(upload: str) -> str:
    return hashlib.sha256(upload.encode()).hexdigest()


async def seen(host, upload: str) -> dict:
    """The status of a show as somebody sees it who does not know the ID."""
    status = await host.status(upload)
    assert status.pop("id") == upload
    if status["correction"]:
        del status["correction"]["id"]
    return {"handle": handle_of(upload), **status}


async def test_list_has_only_own_shows(world):
    host, other = world.host("Pola"), world.host("Kiosk")
    assert await listed(host) == []
    uploads = []
    for make in (host.published, host.upload, host.start):
        uploads.append(await make())
        world.clock.forward(minutes=1)
    foreign = await other.published()
    await host.put(uploads[2], wav(1000)[:400])
    # The same answers as for each show alone, but without IDs, newest first
    assert await listed(host) == [await seen(host, upload) for upload in reversed(uploads)]
    assert [show["size"] for show in await listed(host)] == [400, 1000, 1000]
    assert [show["handle"] for show in await listed(other)] == [handle_of(foreign)]
    text = (await host.call("GET", "/uploads")).text
    assert handle_of(foreign) not in text and "Kiosk" not in text and "Pola" not in text and host.key not in text


async def test_time_of_the_upload_and_length(world):
    host = world.host()
    upload = await host.start()
    world.clock.forward(minutes=5)
    for answer in (await host.status(upload), *await listed(host)):
        assert (answer["uploaded"], answer["length"]) == ("2026-12-26T12:00:00Z", None)  # the start, until everything has arrived
    await host.put(upload, wav(1000))
    await host.post(f"/uploads/{upload}/finish")
    for state, length in [("waiting", None), ("processing", 7122), ("published", 7122), ("failed", None)]:
        world.write_status(upload, state=state, length=length)
        for answer in (await host.status(upload), *await listed(host)):
            assert (answer["state"], answer["uploaded"], answer["length"]) == (state, "2026-12-26T12:05:00Z", length)
    [show] = await listed(host)
    assert "id" not in show and not ANY_ID.search(json.dumps(show))


async def test_list_needs_a_valid_key(world):
    host = world.host()
    await host.published()
    for key in ("", "short", "x" * 32, host.key[:-1]):
        answer = await host.call("GET", "/uploads", headers={"X-Upload-Key": key})
        assert problem(answer) == (401, "invalid_key")
    world.hosts.disable("Pola")
    assert problem(await host.call("GET", "/uploads")) == (401, "invalid_key")


async def test_list_after_a_renewed_link(world):
    host = world.host()
    earlier = await host.published()
    old_key = host.key
    host.key = world.hosts.renew("Pola", "2026-12-26").key
    world.clock.forward(minutes=1)
    later = await host.upload()
    assert [show["handle"] for show in await listed(host)] == [handle_of(later), handle_of(earlier)]
    assert (await host.status(earlier))["id"] == earlier
    assert problem(await host.call("GET", "/uploads", headers={"X-Upload-Key": old_key})) == (401, "invalid_key")
    # A new host with the same name is another person
    world.hosts.disable("Pola")
    world.hosts.remove("Pola")
    assert await listed(world.host("Pola")) == []


async def test_list_shows_corrections_only_at_their_show(world):
    host = world.host()
    upload, other = await host.published(), await host.published()
    job = (await host.post(f"/uploads/{upload}/edit", {**details(), "new_cover": False})).json()["id"]
    assert all(show["correction"] is None for show in await listed(host))
    await host.post(f"/uploads/{job}/finish")
    shows = {show["handle"]: show for show in await listed(host)}
    assert shows == {handle_of(upload): await seen(host, upload), handle_of(other): await seen(host, other)}
    assert shows[handle_of(upload)]["correction"] == {"state": "waiting", "reason": None, "notice": None}


async def test_list_has_a_limit(world, monkeypatch):
    monkeypatch.setattr("station.uploads.MAX_LISTED", 2)
    host = world.host()
    uploads = []
    for _ in range(3):
        uploads.append(await host.published())
        world.clock.forward(minutes=1)
    assert [show["handle"] for show in await listed(host)] == [handle_of(uploads[2]), handle_of(uploads[1])]


async def test_list_leaves_out_what_cannot_be_read(world):
    host = world.host()
    good, broken, expired, incomplete = await host.published(), await host.published(), await host.start(), await host.start()
    (world.remote / f"status/{broken}.json").write_text("{")
    (world.remote / f"incoming/{expired}/audio.wav").unlink()
    (world.remote / f"incoming/{expired}").rmdir()
    (world.remote / f"incoming/{incomplete}/audio.wav").unlink()
    assert [show["handle"] for show in await listed(host)] == [handle_of(good)]
    await world.stand_in.stop()
    assert problem(await host.call("GET", "/uploads")) == (503, "unavailable")


async def test_list_can_be_read_by_the_page(world):
    answer = await world.host().call("GET", "/uploads", headers={"Origin": "https://upload.example.org"})
    assert answer.headers["access-control-allow-origin"] == "https://upload.example.org"


ANY_ID = re.compile(r"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])")


async def test_the_key_alone_never_leads_to_an_id(world):
    world.configure(max_uploads_per_key_per_day=10)
    host = world.host()
    uploads = [await host.published(), await host.upload(), await host.start()]
    for state in ("processing", "failed", "deleted", "withdrawn"):
        uploads.append(await host.upload())
        world.write_status(uploads[-1], state=state, reason="Not readable")
    show, handle = uploads[0], handle_of(uploads[0])
    references = [world.read_status(upload)["reference"] for upload in uploads]
    texts = []

    async def look() -> None:
        texts.append((await host.call("GET", "/uploads")).text)
        for upload in uploads:
            answer = await host.call("GET", f"/uploads/{handle_of(upload)}")
            assert answer.json() == await seen(host, upload)
            texts.append(answer.text)

    await look()
    answer = await host.post(f"/uploads/{handle}/edit", {**details(), "new_cover": True})
    job = answer.json()["id"]
    assert answer.json() == {"id": job} and job not in uploads
    texts += [answer.text, (await host.call("GET", f"/uploads/{job}")).text, (await host.post(f"/uploads/{job}/finish")).text]
    texts.append((await host.call("PUT", f"/uploads/{job}/cover", content=PNG, headers={"Content-Type": "image/png"})).text)
    texts += [(await host.post(f"/uploads/{job}/finish")).text, (await host.call("GET", f"/uploads/{job}")).text]
    texts.append((await host.post(f"/uploads/{handle}/edit", {**details(), "new_cover": False})).text)
    assert problem(await host.post(f"/uploads/{handle}/edit", {**details(), "new_cover": False})) == (409, "correction_waiting")
    await look()
    everything = "".join(texts)
    assert set(ANY_ID.findall(everything)) == {job}
    assert not any(secret in everything for secret in (*uploads, *references))
    # The list does not even hold the ID of the correction
    for text in ((await host.call("GET", "/uploads")).text, (await host.call("GET", f"/uploads/{handle}")).text):
        assert not ANY_ID.search(text) and '"id"' not in text and '"upload"' not in text and "reference" not in text
    assert (await host.status(show))["correction"]["id"] == job


@pytest.mark.parametrize("state", ["uploading", "approval", "waiting", "processing", "failed", "published"])
async def test_deleting_needs_the_id_of_the_show(world, state):
    host = world.host(needs_approval=state == "approval")
    upload = await host.start() if state == "uploading" else await host.published() if state == "published" else await host.upload()
    if state in ("processing", "failed"):
        world.write_status(upload, state=state)
    before = world.read_status(upload), world.requests()
    bodies = ({}, {"mixcloud": True, "archive": True}, {"mixcloud": True, "archive": False})
    for body in bodies:
        assert problem(await host.post(f"/uploads/{handle_of(upload)}/delete", body)) == (404, "not_found")
    assert (world.read_status(upload), world.requests()) == before
    body = bodies[1] if state == "published" else {}
    assert (await host.post(f"/uploads/{upload}/delete", body)).status_code == 200


async def test_the_id_of_a_correction_deletes_nothing(world):
    host = world.host()
    upload = await host.published()
    job = (await host.post(f"/uploads/{handle_of(upload)}/edit", {**details(), "new_cover": False})).json()["id"]
    before = world.read_status(upload)

    async def refused() -> None:
        for name in (job, handle_of(job)):
            for body in ({}, {"mixcloud": True, "archive": True}):
                assert problem(await host.post(f"/uploads/{name}/delete", body)) == ((422, "validation") if name == job else (404, "not_found"))

    await refused()
    assert (await host.post(f"/uploads/{job}/finish")).json() == {"state": "waiting"}
    await refused()
    for state in ("processing", "failed", "published"):
        world.write_status(job, state=state)
        await refused()
    assert world.read_status(upload) == before and not world.requests()


async def test_handle_works_only_for_looking_and_correcting(world):
    host, other = world.host("Pola"), world.host("Kiosk")
    unfinished, published = await host.start(), await host.published()
    body = {**details(), "new_cover": False}
    handle = handle_of(unfinished)
    assert problem(await host.put(handle, wav(1000))) == (404, "not_found")
    assert problem(await host.call("PUT", f"/uploads/{handle}/cover", content=PNG, headers={"Content-Type": "image/png"})) == (404, "not_found")
    assert problem(await host.post(f"/uploads/{handle}/finish")) == (404, "not_found")
    for name in (handle_of(published), handle_of("0" * 32), handle_of(published).upper(), handle_of(published)[:-1]):
        assert problem(await other.call("GET", f"/uploads/{name}")) == (404, "not_found")
        assert problem(await other.post(f"/uploads/{name}/edit", body)) == (404, "not_found")


async def test_correction_by_handle_follows_the_rules(world):
    world.configure(max_edits_per_key_per_day=2)
    host = world.host("Nachtbus", needs_approval=True)
    body = {**details(show="New name"), "new_cover": False}

    async def edit(upload: str):
        return await host.post(f"/uploads/{handle_of(upload)}/edit", body)

    waiting, archived, published = await host.upload(), await host.published(places=["archive"]), await host.published()
    assert problem(await edit(waiting)) == (422, "validation")
    assert problem(await edit(archived)) == (410, "gone")
    assert problem(await host.post(f"/uploads/{handle_of(published)}/edit", {**body, "show": ""})) == (422, "validation")
    world.configure(allow_edits_flagged_hosts=False)
    assert problem(await edit(published)) == (422, "validation")
    world.configure(allow_edits_flagged_hosts=True)
    job = (await edit(published)).json()["id"]
    assert problem(await edit(job)) == (422, "validation")
    assert (await host.post(f"/uploads/{job}/finish")).json() == {"state": "waiting"}
    assert world.read_status(job)["upload"] == published
    assert problem(await edit(published)) == (409, "correction_waiting")
    world.write_status(job, state="published")
    assert (await edit(published)).status_code == 200
    assert problem(await edit(published)) == (429, "limit_reached")
    host.key = world.hosts.renew("Nachtbus", "2026-12-26").key
    assert (await host.call("GET", f"/uploads/{handle_of(published)}")).status_code == 200
