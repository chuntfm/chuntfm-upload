"""The daily check."""

import fcntl
import json
import os
import re
from collections import namedtuple

import daily
import pytest
from publisher.mixcloud import Mixcloud, Unavailable
from publisher.records import text_of
from test_archive import FILE, LINE, NAME, OLD_LINES, contents, done, entry, lines, on, refused  # noqa: F401
from test_basics import SOURCES, code_without_comments
from test_outcomes import Interrupted

deletes = pytest.mark.deletes
MIXCLOUD, ARCHIVE, BOTH = ["mixcloud"], ["archive"], ["mixcloud", "archive"]
GB = 1_000_000_000
Usage = namedtuple("Usage", "total used free")


def check(world, **forward) -> int:
    """One daily check. It only reads from Mixcloud and never changes the archive or its list."""
    world.clock.forward(**(forward or {"days": 1}))
    seen = len(world.mock.requests)
    before = (contents(world.archive), world.archive_list.read_bytes()) if world.archive.exists() else None
    result = daily.main(world.settings, world.clock, world.clock.wait)
    assert {request.method for request in world.mock.requests[seen:]} <= {"GET"}
    assert before is None or before == (contents(world.archive), world.archive_list.read_bytes())
    return result


def add(world, count: int) -> list[str]:
    """Shows that did not come through this system."""
    return [world.mock.add(f"Old show {number}", 60) for number in range(count)]


def remove(world, key: str) -> None:
    """Somebody deletes a show on Mixcloud."""
    world.mock.shows = [show for show in world.mock.shows if show["key"] != key]


def listed(world) -> dict | None:
    path = world.state / "shows.json"
    return json.loads(path.read_text()) if path.exists() else None


def cron_json(world) -> dict:
    return json.loads((world.upload_dir / "status/cron.json").read_text())


def alert(world, name: str) -> list[str]:
    """The lines of an alert without its time."""
    return (world.upload_dir / f"alerts/{name}.txt").read_text().splitlines()[1:]


def known_alerts(world) -> dict:
    """The alerts that are not given again."""
    path = world.state / "alerts.json"
    return json.loads(path.read_text()) if path.exists() else {}


def pages(world) -> list[str]:
    return [seen.path for seen in world.mock.requests if "/cloudcasts/" in seen.path]


# The code

def test_the_scans_cover_the_daily_check():
    """The rules for all files are in test_basics.py. This one is stricter: no request but reading, and no file is removed."""
    [path] = [path for path in SOURCES if path.name == "daily.py"]
    code = code_without_comments(path)
    for word in ("delete_show", "DELETE", "POST", "unpublish", "unlisted", "edit_show", ".upload(", "deletions", "archive_dir"):
        assert word not in code, word
    assert not re.search(r"\b(remove|unlink|rmtree|remove_folder|replace|rename|move)\(", code)
    assert set(re.findall(r"mixcloud\.(\w+)\(", code)) == {"all_shows", "show"}


# The list of the account

def test_a_list_with_several_pages(world):
    keys = add(world, 250)
    assert check(world) == 0
    assert set(listed(world)) == set(keys) and listed(world)[keys[7]] == "Old show 7"
    assert [path.partition("?")[2] for path in pages(world)] == ["limit=100", "limit=100&offset=100", "limit=100&offset=200"]
    assert not world.alerts()


def test_the_first_run_only_stores_the_list(world):
    [key] = add(world, 1)
    assert check(world) == 0 and listed(world) == {key: "Old show 0"} and not world.alerts()


def test_an_account_without_shows(world):
    assert check(world) == 0 and listed(world) == {} and not world.alerts()


@pytest.mark.parametrize("how", ["500", "answer_lost", "garbage", "rate_limit"])
def test_a_page_that_fails(on, how):
    keys, upload = add(on, 250), on.published()
    check(on)
    before, status, last = listed(on), on.status(upload), cron_json(on)["last_check"]
    remove(on, keys[0])
    remove(on, status["mixcloud_key"])
    on.mock.lists = ["ok", how]
    assert check(on) == 1
    assert listed(on) == before and on.status(upload) == status and done(on, upload)["record"] == status
    assert on.alerts() == ["list-incomplete.txt"] and cron_json(on)["last_check"] == last
    # The next complete list is compared with the old one, and the next failure gives a new alert
    (on.upload_dir / "alerts/list-incomplete.txt").unlink()
    assert check(on) == 0
    assert on.alerts() == [f"gone-{text_of(on.clock())[:10]}.txt", f"gone-show-{upload}.txt"]
    on.mock.lists = ["500"]
    check(on)
    assert "list-incomplete.txt" in on.alerts()


def test_the_rate_limit_is_respected(world):
    add(world, 1)
    world.mock.retry_after = 7200
    world.mock.lists = ["rate_limit"]
    assert check(world) == 1 and len(pages(world)) == 1 and "rate limit" in alert(world, "list-incomplete")[0]
    assert check(world, hours=1) == 1 and len(pages(world)) == 1
    assert check(world, hours=2) == 0 and len(pages(world)) == 2


def test_a_rate_limit_for_the_account_request(world):
    world.mock.limits_account = True
    assert check(world) == 1 and world.alerts() == ["list-incomplete.txt"] and not pages(world)


@pytest.mark.parametrize("paging", [
    None, [], {"next": ""}, {"next": 5}, {"next": "https://example.org/no-query"}, {"next": "https://example.org/?a b"}, {"next": "https://[/?a=1"},
])
def test_paging_that_is_not_as_expected(world, monkeypatch, paging):
    client = Mixcloud(world.settings, world.clock)
    monkeypatch.setattr(client, "_get", lambda path: {"data": [], "paging": paging})
    with pytest.raises(Unavailable):
        client.all_shows()


def test_the_next_page_is_only_asked_at_mixcloud(world, monkeypatch):
    """The token would go to every other address in the answer. A circle of pages ends."""
    client, asked = Mixcloud(world.settings, world.clock), []
    monkeypatch.setattr(client, "_get", lambda path: (asked.append(path), {"data": [], "paging": {"next": "https://evil.example/x?offset=5"}})[1])
    with pytest.raises(Unavailable):
        client.all_shows()
    assert set(asked[1:]) == {"/example-account/cloudcasts/?offset=5"} and len(asked) == 100


@pytest.mark.parametrize("show", [None, {}, {"key": "/a/b/"}, {"key": "a", "name": "A"}, {"key": "/a/\ud800/", "name": "A"}, {"key": "/a/b/", "name": 1}])
def test_a_show_that_cannot_be_read(world, monkeypatch, show):
    client = Mixcloud(world.settings, world.clock)
    monkeypatch.setattr(client, "_get", lambda path: {"data": [show], "paging": {}})
    with pytest.raises(Unavailable):
        client.all_shows()


# Shows that disappeared

def test_disappeared_shows_of_others_and_of_ours(on):
    keys, upload = add(on, 3), on.published()
    check(on)
    remove(on, keys[1])
    remove(on, on.status(upload)["mixcloud_key"])
    assert check(on) == 0
    [name] = [name for name in on.alerts() if name.startswith("gone-2")]
    assert name == "gone-2026-12-28.txt"
    text = alert(on, "gone-2026-12-28")
    assert text[0].startswith("2 shows have disappeared") and set(text[1:3]) == {'"Old show 1"', f'"{NAME}"'} and len(text) == 4
    assert set(listed(on)) == {keys[0], keys[2]}
    before = on.alerts()
    check(on)
    assert on.alerts() == before


@pytest.mark.parametrize(("name", "most"), [("Show", 20), ("\u8056" * 90, 10)], ids=["short", "long"])
def test_many_names(world, name, most):
    """The web host reads at most 4,000 bytes of an alert."""
    for number in range(30):
        world.mock.add(f"{name} {number}", 60)
    check(world)
    world.mock.shows = []
    check(world)
    text = alert(world, "gone-2026-12-28")
    assert text[0].startswith("30 shows") and text[-2] == f"and {30 - most} more" and len(text) == most + 3
    assert (world.upload_dir / "alerts/gone-2026-12-28.txt").stat().st_size < 4000


def test_names_cannot_add_lines(world):
    key = world.mock.add("Fog\nID: x\ud800", 60)
    check(world)
    remove(world, key)
    check(world)
    assert alert(world, "gone-2026-12-28")[1] == '"Fog ID: x?"'


def test_more_shows_disappear_after_the_alert_of_the_day(world):
    first, second, _ = add(world, 3)
    check(world)
    remove(world, first)
    check(world)
    remove(world, second)
    check(world, hours=1)
    assert world.alerts() == ["gone-2026-12-28.txt"]
    check(world)
    assert world.alerts() == ["gone-2026-12-28.txt", "gone-2026-12-29.txt"]
    assert alert(world, "gone-2026-12-29")[1] == '"Old show 1"'


@deletes
def test_an_approved_deletion_is_no_disappearance(on):
    upload = on.published()
    check(on)
    on.decide(on.ask_deletion(upload, BOTH))
    on.run()
    assert on.status(upload)["state"] == "deleted" and check(on) == 0
    assert not on.alerts() and listed(on) == {} and on.status(upload)["notice"] is None


# The second look

def test_a_gone_show_that_is_in_the_archive(on):
    upload = on.published()
    key = on.status(upload)["mixcloud_key"]
    remove(on, key)
    before = contents(on.archive)
    assert check(on) == 0
    status = on.status(upload)
    assert (status["state"], status["places"], status["url"], status["mixcloud_key"]) == ("published", ARCHIVE, None, key)
    assert (status["notice"], status["archive_file"]) == ("mixcloud_gone", FILE) and done(on, upload)["record"] == status
    assert contents(on.archive) == before and lines(on) == [*OLD_LINES, LINE]
    assert on.playlist.read_text() == "\n" + entry(on, upload, file=FILE)
    assert on.alerts() == [f"gone-show-{upload}.txt"]
    text = alert(on, f"gone-show-{upload}")
    assert text[0].startswith(f'"{NAME}" ') and "stays" in text[1] and text[-1] == f"ID: {upload}"
    # A second check and a run of process.py change nothing
    (on.upload_dir / f"alerts/gone-show-{upload}.txt").unlink()
    looks = [seen.path for seen in on.mock.requests].count(key)
    check(on)
    on.run()
    assert [seen.path for seen in on.mock.requests].count(key) == looks
    assert on.status(upload) == status and not on.alerts() and on.playlist.read_text() == "\n" + entry(on, upload, file=FILE)


def test_a_gone_show_that_is_nowhere_else(world):
    upload = world.published()
    remove(world, world.status(upload)["mixcloud_key"])
    check(world)
    status = world.status(upload)
    assert (status["state"], status["places"], status["url"], status["notice"]) == ("deleted", [], None, "mixcloud_gone")
    assert "not in the restream archive" in alert(world, f"gone-show-{upload}")[1]
    check(world)
    assert world.status(upload) == status and world.alerts() == [f"gone-show-{upload}.txt"]


def test_an_interrupted_mark_is_repeated(on, monkeypatch):
    upload = on.published()
    remove(on, on.status(upload)["mixcloud_key"])
    with monkeypatch.context() as patch:
        patch.setattr(daily.Run, "write_status", lambda *_: (_ for _ in ()).throw(Interrupted))
        with pytest.raises(Interrupted):
            check(on)
    assert done(on, upload)["record"]["places"] == BOTH
    check(on)
    assert on.status(upload) == done(on, upload)["record"] and on.status(upload)["notice"] == "mixcloud_gone"
    assert on.names("upload/alerts").count(f"gone-show-{upload}.txt") == 1


def test_a_correction_of_a_gone_show(on):
    upload = on.published()
    remove(on, on.status(upload)["mixcloud_key"])
    check(on)
    correction = on.correct(upload, show="New Hour")
    on.run()
    assert (on.status(correction)["state"], on.status(correction)["notice"]) == ("failed", "gone") and not on.mock.edited()


def test_a_show_that_is_only_missing_in_the_list(world):
    upload = world.published()
    status = world.status(upload)
    world.mock.shows[0]["key"] = status["mixcloud_key"].replace("-", "%2D")  # answers at the same address, but has another key in the list
    assert check(world) == 0
    assert status["mixcloud_key"] not in listed(world) and world.mock.requests[-1].path == status["mixcloud_key"]
    assert world.status(upload) == status and not world.alerts()


@pytest.mark.parametrize("how", ["500", "answer_lost", "garbage", "rate_limit"])
def test_no_clear_answer_about_a_show(world, how):
    upload = world.published()
    status = world.status(upload)
    remove(world, status["mixcloud_key"])
    world.mock.looks = [how]
    assert check(world) == 0
    assert world.status(upload) == status and not world.alerts()
    check(world)
    assert world.status(upload)["notice"] == "mixcloud_gone"


def test_a_rate_limit_ends_the_second_look(world):
    for number in range(3):
        remove(world, world.status(world.published(show=f"Show {number}"))["mixcloud_key"])
    world.mock.looks = ["rate_limit"]
    seen = len(world.mock.requests)
    check(world)
    assert len(world.mock.requests) - seen == 3 and not world.alerts()  # account, list, one show


def test_shows_from_another_account_are_left_alone(world):
    upload = world.published()
    path = world.done / f"{upload}.json"
    path.write_text(path.read_text().replace("/example-account/", "/test-account/"))
    status = world.status(upload)
    assert check(world) == 0 and world.status(upload) == status and not world.alerts()


def test_an_open_deletion_request_is_left_to_the_delete_path(on):
    """The request could not be approved any more if the show lost a place."""
    upload = on.published()
    remove(on, on.status(upload)["mixcloud_key"])
    number = on.ask_deletion(upload)
    status = on.status(upload)
    check(on)
    assert on.status(upload) == status and not on.alerts()
    on.decide(number, "refuse")
    on.run()
    check(on)
    assert (on.status(upload)["places"], on.status(upload)["notice"]) == (ARCHIVE, "mixcloud_gone")


def test_a_show_that_still_has_to_go_to_the_archive(on):
    """Otherwise process.py would delete its audio."""
    on.archive_list.rename(on.root / "away")
    upload = on.published()
    (on.root / "away").rename(on.archive_list)
    remove(on, on.status(upload)["mixcloud_key"])
    check(on)
    assert on.status(upload)["places"] == MIXCLOUD
    on.run()
    check(on)
    assert (on.status(upload)["places"], on.status(upload)["notice"]) == (ARCHIVE, "mixcloud_gone") and (on.archive / FILE).exists()


# Archive files

def test_archive_files_that_are_as_they_were(on):
    on.published()
    refused(on, show="Refused")
    on.published(show="Only archive", targets=ARCHIVE)
    alerts = on.alerts()
    check(on)
    assert on.alerts() == alerts and len(on.names("archive")) == 5


def test_an_archive_file_with_another_size(on):
    upload = on.published()
    size = (on.archive / FILE).stat().st_size
    original = (on.archive / FILE).read_bytes()
    (on.archive / FILE).write_bytes(b"with jingles")
    check(on)
    text = alert(on, f"archive-changed-{upload}")
    assert text[0].startswith(f'"{NAME}" ') and text[1] == f"Size before: {size:,} bytes. Size now: 12 bytes." and text[-1] == f"ID: {upload}"
    (on.upload_dir / f"alerts/archive-changed-{upload}.txt").unlink()
    check(on)
    assert not on.alerts()
    # After it was repaired, the next change gets a new alert
    (on.archive / FILE).write_bytes(original)
    check(on)
    (on.archive / FILE).write_bytes(b"again")
    check(on)
    assert on.alerts() == [f"archive-changed-{upload}.txt"]


@pytest.mark.parametrize("is_link", [False, True])
def test_a_missing_archive_file(on, is_link):
    upload = on.published()
    (on.archive / FILE).rename(on.root / "away.mp3")
    if is_link:
        (on.archive / FILE).symlink_to(on.root / "away.mp3")
    check(on)
    text = alert(on, f"archive-changed-{upload}")
    assert "is missing" in text[0] and text[1].endswith("Size now: no file.")
    assert on.status(upload)["places"] == BOTH


def test_a_show_without_a_stored_size(on):
    upload = on.published()
    path = on.done / f"{upload}.json"
    show = json.loads(path.read_text())
    del show["archive_size"]
    path.write_text(json.dumps(show))
    check(on)
    assert not on.alerts()
    (on.archive / FILE).rename(on.root / "away.mp3")
    check(on)
    assert "Size before: unknown." in alert(on, f"archive-changed-{upload}")[1]


def test_a_file_that_the_host_did_not_want(on):
    upload = on.published(targets=MIXCLOUD)
    check(on)
    assert not on.alerts()
    (on.archive / FILE).write_bytes(b"downloaded")
    check(on)
    text = alert(on, f"archive-unwanted-{upload}")
    assert text[0].startswith(f'"{NAME}" ') and text[1].endswith(f": {FILE}") and text[-1] == f"ID: {upload}"
    (on.upload_dir / f"alerts/archive-unwanted-{upload}.txt").unlink()
    check(on)
    assert not on.alerts() and (on.archive / FILE).read_bytes() == b"downloaded"


@deletes
def test_the_file_belongs_to_an_earlier_show(on):
    earlier = on.published()
    remove(on, on.status(earlier)["mixcloud_key"])
    later = on.published(targets=MIXCLOUD)
    assert on.status(later)["mixcloud_key"] == on.status(earlier)["mixcloud_key"] and on.status(earlier)["archive_file"] == FILE
    check(on)
    name = f"archive-older-{later}"
    assert on.alerts() == [f"{name}.txt"]
    text = alert(on, name)
    assert text[0].startswith(f'"{NAME}" ') and text[0].endswith(f": {FILE}") and text[-1] == f"ID: {later}" and len(text) == 3
    (on.upload_dir / f"alerts/{name}.txt").unlink()
    check(on)
    assert not on.alerts() and name in known_alerts(on)
    # The host asks for the deletion of the older show
    on.decide(on.ask_deletion(earlier, ARCHIVE))
    on.run()
    assert not (on.archive / FILE).exists()
    check(on)
    assert not on.alerts() and name not in known_alerts(on)
    assert on.status(later)["places"] == MIXCLOUD


def test_the_file_belongs_to_a_later_show(on):
    earlier = on.published(targets=MIXCLOUD)
    remove(on, on.status(earlier)["mixcloud_key"])
    later = on.published()
    assert on.status(later)["mixcloud_key"] == on.status(earlier)["mixcloud_key"] and on.status(later)["archive_file"] == FILE
    check(on)
    assert not on.alerts()


def test_the_later_show_is_gone_again(on):
    on.published()
    remove(on, on.mock.shows[0]["key"])
    later = on.published(targets=MIXCLOUD)
    check(on)
    assert f"archive-older-{later}" in known_alerts(on)
    remove(on, on.status(later)["mixcloud_key"])
    check(on)
    assert on.status(later)["state"] == "deleted" and f"archive-older-{later}" not in known_alerts(on)


def test_a_slug_that_cannot_be_a_file(on):
    on.mock.slug = "a%2Fb"
    upload = on.published(targets=MIXCLOUD)
    check(on)
    assert on.alerts() == [f"archive-{upload}.txt"]


def test_a_missing_archive_folder_gives_one_alert_for_all_files(on):
    for number in range(3):
        on.published(show=f"Show {number}")
    on.archive.rename(on.root / "away")
    on.clock.forward(days=1)
    assert daily.main(on.settings, on.clock, on.clock.wait) == 0
    assert on.alerts() == ["error-archive-files.txt", "error-archive-space.txt"]


def test_an_empty_archive_folder_gives_one_alert_for_all_files(on):
    """A disk that is not mounted leaves its empty folder behind."""
    for number in range(3):
        on.published(show=f"Show {number}")
    on.archive.rename(on.root / "away")
    on.archive.mkdir()
    on.clock.forward(days=1)
    assert daily.main(on.settings, on.clock, on.clock.wait) == 0
    assert "error-archive-files.txt" in on.alerts() and not [name for name in on.alerts() if name.startswith("archive-changed")]


def test_nothing_is_said_about_the_archive_while_the_handover_is_off(on):
    on.published()
    (on.archive / FILE).rename(on.root / "away.mp3")
    on.configure(archive_handover=False, archive_alert_gb=10**9)
    check(on)
    assert not on.alerts()


# Space

@pytest.mark.parametrize(("folder", "free", "is_low"), [("upload", 4.9, True), ("work", 4.9, True), ("work", 5, False)])
def test_the_space_for_uploads(world, monkeypatch, folder, free, is_low):
    space = {world.root / folder: free * GB}
    monkeypatch.setattr(daily.shutil, "disk_usage", lambda path: Usage(1, 1, space.get(path, 100 * GB)))
    check(world)
    check(world, hours=1)
    assert world.alerts() == (["space-2026-12-27.txt"] if is_low else [])
    check(world)
    assert len(world.alerts()) == (2 if is_low else 0)


def test_the_space_of_the_archive(on):
    on.configure(archive_alert_gb=10**9)
    check(on)
    assert on.alerts() == ["archive-space-2026-12-27.txt"]


# Cleaning up, times, lock, account

def test_cleaning_up(world):
    failed = world.upload(size=1)
    world.run()
    old = world.upload()
    folder = world.upload_dir / "incoming" / old
    (world.upload_dir / "queue" / old).rename(folder)
    for path in (*folder.iterdir(), folder):
        os.utime(path, (0, 0))
    check(world, days=15)
    assert world.names("failed") == [] and world.names("upload/incoming") == []
    assert world.names("upload/status") == [f"{failed}.json", "cron.json"]


def test_last_check_is_kept(world):
    world.run()
    assert cron_json(world)["last_check"] is None
    ran = cron_json(world)["last_run"]
    check(world)
    checked = text_of(world.clock())
    assert cron_json(world) == {"last_run": ran, "last_check": checked, "manages_archive": False}
    # The file of the web host's folder is not where the time comes from
    world.write("status/cron.json", {"last_run": None, "last_check": "forged"})
    world.run()
    assert cron_json(world) == {"last_run": text_of(world.clock()), "last_check": checked, "manages_archive": False}
    world.mock.listing_works = False
    check(world)
    assert cron_json(world)["last_check"] == checked


def test_a_daily_check_before_the_first_run(world):
    check(world)
    assert not (world.upload_dir / "status/cron.json").exists()
    checked = text_of(world.clock())
    world.run()
    assert cron_json(world)["last_check"] == checked


def hold_lock(world):
    lock = open(world.state / "run.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return lock


def test_the_lock_is_held_for_too_long(world):
    before = world.clock()
    with hold_lock(world):
        assert check(world, minutes=0) == 1
    assert 900 <= (world.clock() - before).total_seconds() <= 910
    assert world.alerts() == ["daily-check.txt"] and not world.mock.requests and world.names("state") == ["run.lock"]


def test_the_check_waits_for_the_lock(world):
    lock, waited = hold_lock(world), []

    def pause(seconds):
        waited.append(seconds)
        world.clock.wait(seconds)
        if len(waited) == 3:
            lock.close()

    assert daily.main(world.settings, world.clock, pause) == 0
    assert len(waited) == 3 and not world.alerts() and listed(world) == {}


def test_process_does_not_run_during_the_check(world, monkeypatch):
    real, inner = daily.check, []
    monkeypatch.setattr(daily, "check", lambda run: (inner.append(world.run()), real(run))[1])
    upload = world.upload()
    check(world)
    assert inner == [0] and world.names("upload/queue") == [upload] and not world.mock.sent()


@pytest.mark.parametrize("cause", ["account", "token", "unreachable"])
def test_without_the_right_account_the_other_parts_still_run(on, monkeypatch, cause):
    upload = on.published()
    remove(on, on.status(upload)["mixcloud_key"])
    on.published(show="Other")
    status = on.status(upload)
    (on.archive / FILE).rename(on.root / "away.mp3")
    if cause == "account":
        monkeypatch.setattr(on.mock, "user", "someone-else")
    elif cause == "token":
        monkeypatch.setattr(on.mock, "token", "another")
    else:
        on.configure(mixcloud_api="http://127.0.0.1:1")
    monkeypatch.setattr(daily.shutil, "disk_usage", lambda path: Usage(1, 1, 1))
    assert check(on) == 1
    name = "account.txt" if cause == "account" else "mixcloud.txt"
    assert on.alerts() == sorted([name, f"archive-changed-{upload}.txt", "space-2026-12-27.txt"])
    assert on.status(upload) == status and listed(on) is None and not pages(on)[1:] and cron_json(on)["last_check"] is None


def test_a_part_that_fails_does_not_stop_the_others(on):
    upload = on.published()
    remove(on, on.status(upload)["mixcloud_key"])
    (on.state / "shows.json").write_text("damaged")
    assert check(on) == 0
    assert "error-daily-comparison.txt" in on.alerts() and on.status(upload)["notice"] == "mixcloud_gone"


def test_an_error_with_one_show_does_not_stop_the_second_look(world, monkeypatch):
    uploads = [world.published(show=f"Show {number}") for number in range(2)]
    world.mock.shows = []
    first = world.status(uploads[0])["mixcloud_key"]
    real = Mixcloud.show
    monkeypatch.setattr(Mixcloud, "show", lambda self, key: 1 / 0 if key == first else real(self, key))
    assert check(world) == 0
    assert [world.status(upload)["state"] for upload in uploads] == ["published", "deleted"]
    assert f"error-look-{uploads[0]}.txt" in world.alerts()
