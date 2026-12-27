"""The way over SFTP: broken connections, revoked links and unexpected files."""

import asyncio
import hashlib
import json
import tracemalloc

import asyncssh
import pytest
from conftest import BASE, details, problem, wav

from station.errors import ApiError
from station.remote import Remote

MB = 1_000_000


async def pieces(content: bytes, then=None, after: int = 0):
    """A body that arrives in pieces. Calls then() once this many bytes were sent."""
    for start in range(0, len(content), 50_000):
        if then and start >= after:
            then()
            then = None
        yield content[start:start + 50_000]


async def test_large_file_with_broken_connection(world):
    world.configure(part_mb=20)
    host = world.host()
    content = wav(64 * MB + 7)
    upload = await host.start(len(content))
    parts = [content[start:start + 20 * MB] for start in range(0, len(content), 20 * MB)]
    assert (await host.put(upload, pieces(parts[0]))).status_code == 200
    broken = await host.put(upload, pieces(parts[1], world.stand_in.cut, 11 * MB), 20 * MB)
    assert problem(broken) == (503, "unavailable")
    size = (await host.status(upload))["size"]
    assert 20 * MB < size < 40 * MB
    assert (world.remote / "incoming" / upload / "audio.wav").read_bytes() == content[:size]
    while size < len(content):
        size = (await host.put(upload, pieces(content[size:size + 20 * MB]), size)).json()["size"]
    assert (await host.post(f"/uploads/{upload}/finish")).json() == {"state": "waiting"}
    arrived = (world.remote / "queue" / upload / "audio.wav").read_bytes()
    assert hashlib.sha256(arrived).digest() == hashlib.sha256(content).digest()


async def test_browser_disappears(world):
    host = world.host()
    content = wav(2 * MB)
    upload = await host.start(len(content))
    messages = [{"type": "http.request", "body": content[:MB], "more_body": True}, {"type": "http.disconnect"}]
    path = f"/upload/uploads/{upload}/audio"
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "PUT", "scheme": "http", "path": path,
        "raw_path": path.encode(), "root_path": "", "query_string": b"offset=0", "client": ("192.0.2.1", 1), "server": ("x", 80),
        "headers": [(b"x-upload-key", host.key.encode()), (b"content-length", str(len(content)).encode())],
    }

    async def receive():
        return messages.pop(0)

    async def send(_):
        pass

    await world.app(scope, receive, send)
    size = (await host.status(upload))["size"]
    assert 0 < size <= MB
    assert (await host.put(upload, content[size:], size)).json() == {"size": len(content)}
    await host.post(f"/uploads/{upload}/finish")
    assert (world.remote / "queue" / upload / "audio.wav").read_bytes() == content


async def test_memory_stays_small(world):
    host = world.host()
    upload = await host.start(20 * MB)
    piece = wav(50_000)

    async def body():
        for _ in range(400):
            yield piece

    tracemalloc.start()
    assert (await host.put(upload, body())).json() == {"size": 20 * MB}
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 5 * MB
    assert {path.name for path in world.settings.state_dir.iterdir()} <= {"lock", "keys.txt", "admin.json", "admin.log", "counters.json"}


async def test_unreachable(world):
    host = world.host()
    upload, published = await host.start(), await host.published()
    await world.stand_in.stop()
    job = {**details(), "new_cover": False}
    for answer in [
        await host.call("GET", "/config"), await host.post("/uploads", host.body(1000)), await host.call("GET", f"/uploads/{upload}"),
        await host.put(upload, wav(1000)), await host.call("PUT", f"/uploads/{upload}/cover", content=b"x"),
        await host.post(f"/uploads/{upload}/finish"), await host.post(f"/uploads/{upload}/delete", {}),
        await host.post(f"/uploads/{published}/edit", job), await host.call("GET", "/jingles/x"),
    ]:
        assert problem(answer) == (503, "unavailable")
    assert problem(await host.call("GET", "/config", headers={"X-Upload-Key": "0" * 32})) == (401, "invalid_key")
    await world.stand_in.start()
    assert (await host.put(upload, wav(1000))).json() == {"size": 1000}


async def test_finish_is_repeated_after_a_lost_connection(world, monkeypatch):
    """The status is already written, but the folder was not moved."""
    host = world.host(needs_approval=True)
    upload = await host.start()
    await host.put(upload, wav(1000))
    rename = Remote.rename

    async def fail(self, source, target):
        if target.startswith("/queue/"):
            raise ApiError(503, "unavailable", "x")
        await rename(self, source, target)

    monkeypatch.setattr(Remote, "rename", fail)
    assert problem(await host.post(f"/uploads/{upload}/finish")) == (503, "unavailable")
    assert (await host.status(upload))["state"] == "uploading"
    monkeypatch.setattr(Remote, "rename", rename)
    assert (await host.post(f"/uploads/{upload}/finish")).json() == {"state": "approval"}
    assert len(world.requests()) == 1
    assert (world.remote / "queue" / upload / "audio.wav").exists()


@pytest.mark.parametrize("end", ["revoke", "renew", "cancel"])
async def test_running_transfer_ends(world, end):
    host = world.host()
    content = wav(4 * MB)
    upload = await host.start(len(content))
    reached, go_on = asyncio.Event(), asyncio.Event()

    async def body():
        yield content[:2 * MB]
        reached.set()
        await go_on.wait()
        yield content[2 * MB:]

    transfer = asyncio.create_task(host.put(upload, body()))
    await reached.wait()
    if end == "revoke":
        admin = await world.admin()
        assert (await admin.call("POST", "hosts/revoke", {"name": "Pola"})).json() == {"stopped": True}
    elif end == "renew":
        world.hosts.renew("Pola", "2026-12-26")
    else:
        assert (await host.post(f"/uploads/{upload}/delete", {})).json() == {"state": "withdrawn"}
    go_on.set()
    assert problem(await transfer) == ((409, "offset") if end == "cancel" else (401, "invalid_key"))
    folder = world.remote / "incoming" / upload
    if end == "renew":
        assert (folder / "audio.wav").stat().st_size <= 2 * MB
    else:
        assert not folder.exists() and not (world.remote / f"status/{upload}.json").exists()


async def test_newer_transfer_takes_over(world):
    host = world.host()
    content = wav(2 * MB)
    upload = await host.start(len(content))
    reached, go_on = asyncio.Event(), asyncio.Event()

    async def hanging():
        yield content[:MB]
        reached.set()
        await go_on.wait()
        yield bytes(MB)

    old = asyncio.create_task(host.put(upload, hanging()))
    await reached.wait()
    assert (await host.put(upload, content)).json() == {"size": len(content)}
    go_on.set()
    assert problem(await old) == (409, "offset")
    assert (world.remote / "incoming" / upload / "audio.wav").read_bytes() == content


async def test_links_and_unexpected_files(world, tmp_path):
    secret = tmp_path / "secret"
    secret.write_text("untouched")
    host = world.host()
    upload = await host.start()
    folder = world.remote / "incoming" / upload
    audio = folder / "audio.wav"

    audio.unlink()
    audio.symlink_to(secret)
    assert problem(await host.put(upload, wav(1000))) == (422, "validation")
    assert problem(await host.call("GET", f"/uploads/{upload}")) == (422, "validation")
    audio.unlink()
    audio.write_bytes(wav(1000))
    for add, take in [
        (lambda: (folder / "cover.jpg").symlink_to(secret), lambda: (folder / "cover.jpg").unlink()),
        (lambda: (folder / "meta.json.tmp").symlink_to(secret), lambda: (folder / "meta.json.tmp").unlink()),
        (lambda: (folder / "other.wav").write_bytes(b"x"), lambda: (folder / "other.wav").unlink()),
        (lambda: (folder / "cover.png").mkdir(), lambda: (folder / "cover.png").rmdir()),
    ]:
        add()
        assert problem(await host.post(f"/uploads/{upload}/finish")) == (422, "validation")
        take()
    # A link in the place of a file that the API writes is replaced, not written through
    (folder / "cover.part").symlink_to(secret)
    (world.remote / f"status/{upload}.json.tmp").symlink_to(secret)
    cover = b"\xff\xd8\xff" + bytes(9)
    assert (await host.call("PUT", f"/uploads/{upload}/cover", content=cover, headers={"Content-Type": "image/jpeg"})).status_code == 200
    assert (await host.post(f"/uploads/{upload}/finish")).json() == {"state": "waiting"}
    assert secret.read_text() == "untouched"
    assert not (world.remote / "queue" / upload / "cover.jpg").is_symlink()


async def test_status_files_are_not_trusted(world, tmp_path):
    host = world.host()
    upload = await host.upload()
    path = world.remote / f"status/{upload}.json"
    good = json.loads(path.read_text())
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(good))
    for content in (
        "", "[]", "{", json.dumps({**good, "id": "../../x"}), json.dumps({**good, "ext": "../../x"}), json.dumps({**good, "state": "x"}),
        json.dumps({**good, "url": "javascript:alert(1)"}), json.dumps({**good, "name": "a\nb"}), json.dumps(good) + " " * 2_000_001,
    ):
        path.write_text(content)
        assert problem(await host.call("GET", f"/uploads/{upload}")) == (503, "unavailable")
    path.write_text(json.dumps({**good, "id": "0" * 32}))  # the file of another show
    assert problem(await host.call("GET", f"/uploads/{upload}")) == (404, "not_found")
    path.unlink()
    path.symlink_to(outside)
    assert problem(await host.call("GET", f"/uploads/{upload}")) == (503, "unavailable")
    # One bad file does not block the others
    (world.remote / "status/notes.txt").write_text("x")
    (world.remote / "requests/1.json").symlink_to(outside)
    (world.remote / "requests/01.json").write_text("{}")
    await host.start()
    assert (await (await world.admin()).overview())["shows"] == []


async def test_only_the_upload_folder_is_visible(world, tmp_path):
    (tmp_path / "token").write_text("secret")
    settings = world.settings
    async with asyncssh.connect(
        "127.0.0.1", settings.sftp_port, username="upload", known_hosts=str(settings.sftp_known_hosts),
        client_keys=[str(settings.sftp_key_file)], agent_path=None, config=None,
    ) as connection:
        async with connection.start_sftp_client() as sftp:
            assert "incoming" in await sftp.listdir("/../..")
            for path in ("../token", "/../token", str(tmp_path / "token")):
                with pytest.raises(asyncssh.SFTPNoSuchFile):
                    await sftp.open(path)
        with pytest.raises(asyncssh.ChannelOpenError):
            await connection.run("ls", check=True)
        with pytest.raises(asyncssh.ChannelOpenError):
            await connection.open_connection("127.0.0.1", 80)


async def test_wrong_host_key_is_refused(world):
    host = world.host()
    other = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode()
    world.settings.sftp_known_hosts.write_text(f"[127.0.0.1]:{world.settings.sftp_port} {other}")
    assert problem(await host.call("GET", "/config")) == (503, "unavailable")


async def test_logs_hold_no_secrets(world, caplog):
    caplog.set_level("DEBUG", logger="station")
    host = world.host(mail="pola@example.org")
    admin = await world.admin()
    upload = await host.upload()
    await admin.call("POST", "hosts/link", {"name": "Pola"})
    await admin.call("POST", "hosts/send", {"name": "Pola", "mail": "pola@example.org"})
    (world.remote / f"status/{upload}.json").write_text("{")
    await host.call("GET", f"/uploads/{upload}")
    await world.stand_in.stop()
    await host.call("GET", "/config")
    text = caplog.text + (world.settings.state_dir / "admin.log").read_text()
    assert "rejected" in text and "show link of Pola" in text
    for secret in (host.key, upload, admin.session, "pola@example.org", BASE, "https://"):
        assert secret not in text
