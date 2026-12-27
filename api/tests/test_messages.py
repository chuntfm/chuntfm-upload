"""Messages of the cron job on the admin page: what is shown of them, and how they are dismissed."""

import os

from conftest import problem

from station.folder import UNREADABLE
from station.uploads import handle_of

ID = "0123456789abcdef" * 2


async def shown(admin) -> list[dict]:
    return (await admin.overview())["messages"]


async def test_messages(world):
    admin = await world.admin()
    world.ran()
    assert await shown(admin) == []
    first = world.alert("space", "Little space.\nPlease free some.", "2026-12-26T06:00:00Z")
    second = world.alert(f"failed-{ID}", f"\"Fog\" was not published.\n\nNo audio.\nID: {ID}", "2026-12-26T07:00:00Z")
    overview = await admin.overview()
    assert overview["messages"] == [
        {"handle": second, "time": "2026-12-26T07:00:00Z", "text": "\"Fog\" was not published.\n\nNo audio."},
        {"handle": first, "time": "2026-12-26T06:00:00Z", "text": "Little space.\nPlease free some."},
    ]
    assert overview["counts"] == {"requests": 0, "attention": 2} and overview["system"]["problems"] == []


async def test_ids_and_control_characters_are_hidden(world):
    admin = await world.admin()
    halves = ID[:9] + "\x00\x1b" + ID[9:]
    world.alert("text", f"queue/{ID} is {ID.upper()}{ID}.\r\n ID: {ID}\n\x07ID: {ID}\n{halves}\x85\ta\u2028<b>b</b>")
    [message] = await shown(admin)
    assert message["text"] == "queue/(ID hidden) is (ID hidden).\n(ID hidden)\na\n<b>b</b>"


async def test_files_that_are_not_as_expected(world):
    admin, folder = await world.admin(), world.remote / "alerts"
    for name in ("UPPER.txt", "a b.txt", "a.txt.tmp", "a.json", "-a.txt", "ä.txt", ".txt", "a_b.txt", "x" * 201 + ".txt"):
        (folder / name).write_text("2026-12-26T06:00:00Z\nHidden\n")
    (folder / "folder.txt").mkdir()
    (world.remote / "status/secret.txt").write_text("2026-12-26T06:00:00Z\nSecret\n")
    (folder / "link.txt").symlink_to("../status/secret.txt")
    os.mkfifo(folder / "pipe.txt")
    assert await shown(admin) == []

    start = b"2026-12-26T06:00:00Z\n"
    unreadable = {
        "bytes": start + b"\xff\xfe", "empty": b"", "no-time": b"Hello\nyou\n", "only-time": start, "only-id": start + f"ID: {ID}".encode(),
        "large": start + b"x" * (4001 - len(start)),
    }
    for name, content in {**unreadable, "fits": start + b"x" * (4000 - len(start)), "locked": start + b"Text"}.items():
        (folder / f"{name}.txt").write_bytes(content)
        os.utime(folder / f"{name}.txt", (1798200000, 1798200000))
    (folder / "locked.txt").chmod(0)
    overview = await admin.overview()
    texts = {message["handle"]: message["text"] for message in overview["messages"]}
    assert texts.pop(handle_of("fits.txt")) == "x" * (4000 - len(start))
    assert texts == {handle_of(f"{name}.txt"): UNREADABLE for name in (*unreadable, "locked")}
    times = {message["handle"]: message["time"] for message in overview["messages"]}
    assert times[handle_of("no-time.txt")] == "2026-12-25T12:00:00Z"
    assert "unreachable" not in overview["system"]["problems"]


async def test_only_the_newest_are_shown(world):
    admin = await world.admin()
    for number in range(103):
        world.alert(f"m-{number}", str(number), f"2026-12-26T0{number // 60}:{number % 60:02}:00Z")
        os.utime(world.remote / f"alerts/m-{number}.txt", (1798200000 + number, 1798200000 + number))
    overview = await admin.overview()
    assert [message["text"] for message in overview["messages"]] == [str(number) for number in range(102, 2, -1)]
    # An older one can be dismissed too
    assert (await admin.call("POST", "messages/dismiss", {"handle": handle_of("m-0.txt")})).json() == {}
    assert len(world.alerts()) == 102 and "m-0.txt" not in world.alerts()


async def test_dismiss(world):
    admin = await world.admin()
    world.ran()
    handle, other = world.alert(f"failed-{ID}", "Not published."), world.alert("space", "Little space.")
    assert len(await shown(admin)) == 2
    assert (await admin.call("POST", "messages/dismiss", {"handle": handle})).json() == {}
    assert world.alerts() == ["space.txt"]
    overview = await admin.overview()
    assert [message["handle"] for message in overview["messages"]] == [other] and overview["counts"]["attention"] == 1
    answer = await admin.call("POST", "messages/dismiss", {"handle": handle})
    assert problem(answer) == (404, "not_found")
    log = (world.settings.state_dir / "admin.log").read_text()
    assert log.endswith("Z dismiss message failed-(ID hidden)\n") and log.count("dismiss") == 1 and ID not in log


async def test_dismiss_uses_no_name_or_path_of_the_client(world):
    host, admin = world.host(), await world.admin()
    upload = await host.published()
    world.alert("space", "Little space.")
    (world.remote / "alerts/UPPER.txt").write_text("x")
    (world.remote / "alerts/link.txt").symlink_to(f"../status/{upload}.json")
    before = sorted(path for path in world.remote.rglob("*"))
    for handle in (
        "space.txt", "space", "alerts/space.txt", f"../status/{upload}.json", upload, "", "*", handle_of("space"), handle_of("/alerts/space.txt"),
        handle_of(upload), handle_of(f"{upload}.json"), handle_of(f"../status/{upload}.json"), handle_of("UPPER.txt"), handle_of("link.txt"),
        handle_of("space.txt").upper(),
    ):
        assert problem(await admin.call("POST", "messages/dismiss", {"handle": handle})) == (404, "not_found"), handle
    for body in ({}, {"handle": None}, {"handle": 1}, {"handle": "x" * 201}, {"name": "space.txt"}, {"handle": handle_of("space.txt"), "name": "x"}):
        assert problem(await admin.call("POST", "messages/dismiss", body)) == (422, "validation"), body
    # The other actions of the station leave the messages alone
    for method, path, body in [
        ("GET", "overview", None), ("GET", "hosts", None), ("POST", "hosts/renew", {"name": "Pola"}), ("POST", "hosts/revoke", {"name": "Pola"}),
    ]:
        assert (await admin.call(method, path, body)).status_code == 200
    assert set(before) <= set(world.remote.rglob("*"))


async def test_second_server_unreachable(world):
    admin = await world.admin()
    world.ran()
    handle, other = world.alert("space", "Little space."), world.alert("queue", "Look there.")
    before = await shown(admin)
    await admin.call("POST", "messages/dismiss", {"handle": other})
    await world.stand_in.stop()
    overview = await admin.overview()
    assert overview["messages"] == [message for message in before if message["handle"] == handle]
    assert overview["system"]["problems"] == ["unreachable"] and overview["counts"]["attention"] == 2
    assert problem(await admin.call("POST", "messages/dismiss", {"handle": handle})) == (503, "unavailable")
    await world.stand_in.start()
    assert world.alerts() == ["space.txt"]
