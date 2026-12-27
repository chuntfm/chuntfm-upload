import array
import json
import os
import re
import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import process
import pytest
from mock_mixcloud import REQUESTS, MockMixcloud
from publisher import signing
from publisher.records import text_of
from publisher.settings import parse

PROJECT = Path(__file__).parents[2]
VECTORS = json.loads((PROJECT / "tests/fixtures/admin-vectors.json").read_text(encoding="utf-8"))["vectors"]
SECRET = VECTORS[0]["approval_secret"]
TOKEN = "test-token-that-must-not-leak"
USER = "example-account"
FORBIDDEN = re.compile(r"unpublish|unlisted|publish|publish_date|hosts-(?![01]-username$).*|disable_comments|hide_stats|method")
ALLOWED = re.compile(r"mp3|name|picture|description|tags-[0-4]-tag|sections-\d+-(artist|song|start_time)|hosts-[01]-username")
PNG = b"\x89PNG\r\n\x1a\n" + bytes(100)


@pytest.fixture(scope="session", autouse=True)
def only_allowed_fields():
    """Looks at every request that any test sent."""
    yield
    assert REQUESTS
    for seen in REQUESTS:
        names = {*seen.fields, *seen.files}
        assert all(ALLOWED.fullmatch(name) and not FORBIDDEN.fullmatch(name) for name in names), names
        assert "mp3" not in names or seen.path == "/"
        assert seen.method in ("GET", "POST", "DELETE")
        assert TOKEN not in seen.path
        assert not re.search(FORBIDDEN.pattern.replace("|method", ""), seen.path.split("?")[-1] if "?" in seen.path else "")


def ffmpeg(*arguments) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, arguments)], check=True, stdin=subprocess.DEVNULL)


class Sounds:
    """Test audio: silence with short tones at 10 and 45 seconds, 60 seconds long."""

    def __init__(self, folder: Path):
        self.folder = folder
        tones = "0.5*sin(2*PI*1000*t)*(between(t,10,10.5)+between(t,45,45.5))"
        self.wav = folder / "show.wav"
        ffmpeg("-f", "lavfi", "-i", f"aevalsrc='{tones}':d=60:s=44100", self.wav)

    def make(self, name: str, *options) -> Path:
        path = self.folder / name
        if not path.exists():
            ffmpeg("-i", self.wav, *options, path)
        return path

    @property
    def mp3(self) -> Path:
        return self.make("show.mp3", "-b:a", "64k")

    @property
    def vbr(self) -> Path:
        """Variable bitrate, without the header that names the length."""
        return self.make("vbr.mp3", "-q:a", "5", "-write_xing", "0")

    @property
    def uneven(self) -> Path:
        """Like vbr, but loud only at the start, so that its length cannot be estimated."""
        path = self.folder / "uneven.mp3"
        if not path.exists():
            noise = "aevalsrc='(random(0)-0.5)*lt(t,5)':d=60:s=44100"
            ffmpeg("-f", "lavfi", "-i", noise, "-q:a", "5", "-write_xing", "0", path)
        return path

    def tone(self, name: str, seconds: float) -> Path:
        path = self.folder / name
        if not path.exists():
            ffmpeg("-f", "lavfi", "-i", f"sine=300:d={seconds}", path)
        return path


@pytest.fixture(scope="session")
def sounds(tmp_path_factory) -> Sounds:
    return Sounds(tmp_path_factory.mktemp("sounds"))


def tones_in(path: Path) -> list[float]:
    """The times at which a 1000 Hz tone starts after silence."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, check=True,
    ).stdout
    samples = array.array("h", raw)
    loud = [max(map(abs, samples[at:at + 80])) > 3000 for at in range(0, len(samples) - 80, 80)]
    return [index / 100 for index, value in enumerate(loud) if value and not any(loud[max(0, index - 20):index])]


def seconds_of(path: Path) -> float:
    command = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]
    return float(subprocess.run(command, capture_output=True, text=True, check=True).stdout)


class Clock:
    def __init__(self):
        self.time = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.time

    def forward(self, **parts) -> None:
        self.time += timedelta(**parts)

    def wait(self, seconds: float) -> None:
        """Stands in for time.sleep."""
        self.time += timedelta(seconds=seconds)


class World:
    """The folders of the second server, the part of the API, and the mock of Mixcloud."""

    def __init__(self, folder: Path, mock: MockMixcloud, clock: Clock, sounds: Sounds):
        self.root, self.mock, self.clock, self.sounds = folder, mock, clock, sounds
        self.upload_dir = folder / "upload"
        for name in process.FOLDERS:
            (self.upload_dir / name).mkdir(parents=True)
            (self.upload_dir / name).chmod(0o2770)
        for name in ("work", "failed", "done", "state", "jingles"):
            (folder / name).mkdir(mode=0o700)
        self.work, self.failed, self.done, self.state = (folder / name for name in ("work", "failed", "done", "state"))
        (folder / "token").write_text(f"{TOKEN}\n")
        (folder / "secret").write_text(f"{SECRET}\n")
        self.settings = parse(f"""
            STATION_NAME=Example FM
            UPLOAD_DIR={self.upload_dir}
            WORK_DIR={self.work}
            FAILED_DIR={self.failed}
            DONE_DIR={self.done}
            STATE_DIR={self.state}
            MIXCLOUD_USER={USER}
            MIXCLOUD_TOKEN_FILE={folder / 'token'}
            APPROVAL_SECRET_FILE={folder / 'secret'}
            MIXCLOUD_API={mock.address}
            MIXCLOUD_UPLOAD_API={mock.address}
            HTTP_TIMEOUT=0.5
        """)
        self.archive, self.archive_list = folder / "archive", folder / "nightly/downloaded.txt"
        self.playlist = folder / "nightly/additional.m3u"
        self.last_id = 0
        self.last_number = 0

    def configure(self, **changes) -> None:
        self.settings = replace(self.settings, **changes)

    def hand_over(self, **changes) -> None:
        """Switches the archive on, with files and lines of the nightly job. Its folders exist only after that."""
        self.archive.mkdir()
        self.archive_list.parent.mkdir()
        (self.archive / "example-account_old-show.mp3").write_bytes(b"old audio")
        (self.archive / "notes.txt").write_text("not ours")
        self.archive_list.write_text("mixcloud example-account_old-show\nmixcloud example-account_older\n")
        self.configure(**{
            "archive_handover": True, "archive_dir": self.archive, "archive_list": self.archive_list, "archive_alert_gb": 0,
            "additional_playlist": self.playlist, "jingles_dir": self.root / "jingles", **changes,
        })

    def run(self, **forward) -> int:
        self.clock.forward(**(forward or {"minutes": 20}))
        return process.main(self.settings, self.clock, self.clock.wait)

    # The part of the API

    def meta(self, audio: Path, show: str = "Fog Horn Hour", **changes) -> dict:
        self.last_id += 1
        now = text_of(self.clock())
        return {
            "id": f"{self.last_id:032x}", "type": "upload", "upload": None, "host": "Pola", "key_id": "0123456789ab",
            "reference": f"reference-{self.last_id:08}", "created": now, "finished": now, "queued": now, "since": now, "state": "waiting",
            "name": f"{show} @ Example FM 2026-12-21",
            "details": {"show": show, "date": "2026-12-21", "name": None, "description": "Horns.\nAnd fog.", "tags": ["ambient", "dub"],
                        "tracklist": [{"start": None, "artist": "A", "title": "One"}, {"start": 12.5, "artist": "B", "title": "Two"}], "hosts": []},
            "size": audio.stat().st_size, "ext": audio.suffix[1:], "duration": 60.0,
            "edit": {"start": None, "end": None, "jingle_start": None, "jingle_end": None}, "cover": None, "new_cover": False,
            "length": None, "url": None, "mixcloud_key": None, "targets": ["mixcloud", "archive"], "places": [], "notice": None, "reason": None, "attention": None,
            "rate_limited": False, "archive_file": None, "hosts_tagged": None, **changes,
        }

    def upload(self, audio: Path | None = None, cover: bytes | None = None, raw: str | None = None, **changes) -> str:
        """A finished upload in queue/. raw replaces the text of meta.json."""
        audio = audio or self.sounds.mp3
        meta = self.meta(audio, **({"cover": "cover.png"} if cover else {}), **changes)
        contents = {f"audio.{audio.suffix[1:]}": audio.read_bytes(), "meta.json": (raw or json.dumps(meta)).encode()}
        if cover:
            contents["cover.png"] = cover
        return self.queue(meta, contents)

    def queue(self, meta: dict, contents: dict[str, bytes]) -> str:
        folder = self.upload_dir / "queue" / meta["id"]
        folder.mkdir()
        folder.chmod(0o2770)
        for name, content in contents.items():
            (folder / name).write_bytes(content)
            (folder / name).chmod(0o660)
        self.write(f"status/{meta['id']}.json", meta)
        return meta["id"]

    def correct(self, upload: str, cover: bytes | None = None, forged: dict | None = None, **details) -> str:
        """A finished correction in queue/. details replace those in the status file of the show. forged changes only meta.json."""
        meta = self.meta(
            self.sounds.mp3, type="edit", upload=upload, reference=None, size=0, ext=None, duration=None, edit=None,
            cover="cover.png" if cover else None, new_cover=bool(cover), targets=None,
        )
        known = self.status(upload)["details"] if (self.upload_dir / f"status/{upload}.json").exists() else meta["details"]
        found = meta["details"] = {**known, **details}
        meta["name"] = found["name"] or f"{found['show']} @ Example FM {found['date']}"
        contents = {"meta.json": json.dumps({**meta, **(forged or {})}).encode(), **({"cover.png": cover} if cover else {})}
        return self.queue(meta, contents)

    def flagged(self, **changes) -> tuple[str, int]:
        """A show that needs approval, with its request."""
        upload = self.upload(state="approval", queued=None, **changes)
        return upload, self.request(upload, "show")

    def published(self, **changes) -> str:
        upload = self.upload(**changes)
        self.run()
        assert self.status(upload)["state"] == "published"
        return upload

    def write(self, path: str, content) -> None:
        target = self.upload_dir / path
        target.write_text(json.dumps(content))
        target.chmod(0o660)

    def request(self, upload: str, kind: str, places=None) -> int:
        self.last_number += 1
        self.write(f"requests/{self.last_number}.json", {
            "number": self.last_number, "kind": kind, "upload": upload, "places": places, "asked": text_of(self.clock()),
            "key_id": "0123456789ab", "host": "Pola",
        })
        return self.last_number

    def withdraw(self, upload: str) -> int:
        return self.request(upload, "withdrawal")

    def ask_deletion(self, upload: str, places=("mixcloud",)) -> int:
        return self.request(upload, "deletion", list(places))

    # The part of the admin page

    def decide(self, number: int, decision: str = "approve", reason: str | None = None, secret: str = SECRET, time: int | None = None, **shown) -> dict:
        """Signs what the admin page shows for this request: values from the status file, changed by shown."""
        request = json.loads((self.upload_dir / f"requests/{number}.json").read_text())
        status = self.status(request["upload"])
        is_show = request["kind"] == "show"
        values = {
            "name": status["name"], "mixcloud_key": None if is_show else status["mixcloud_key"],
            "places": request["places"], "length": status["length"] if is_show else None, **shown,
        }
        time = int(self.clock().timestamp()) if time is None else time
        text = signing.canonical(number, request["kind"], values["name"], values["mixcloud_key"], values["places"], values["length"], decision, time)
        content = {"number": number, "decision": decision, "reason": reason, "time": time, "signature": signing.signature(bytes.fromhex(secret), text)}
        self.write(f"decisions/{number}.json", content)
        return content

    # What the tests look at

    def status(self, upload: str) -> dict:
        return json.loads((self.upload_dir / f"status/{upload}.json").read_text())

    def names(self, folder: str) -> list[str]:
        return sorted(os.listdir(self.root / folder))

    def alerts(self) -> list[str]:
        return self.names("upload/alerts")

    def files(self) -> list[Path]:
        """All audio files outside the upload folder."""
        return [path for folder in (self.work, self.failed) for path in folder.rglob("*") if path.suffix in (".mp3", ".wav", ".m4a", ".flac")]


REMOVED: list[tuple[str, bool]] = []  # every file that was removed, and whether the delete path did it


def note_removal(event: str, arguments: tuple) -> None:
    if event == "os.remove":
        frame, callers = sys._getframe(1), set()
        while frame:
            callers.add((Path(frame.f_code.co_filename).name, frame.f_code.co_name))
            frame = frame.f_back
        REMOVED.append((os.fsdecode(arguments[0]), ("deletions.py", "_remove_file") in callers))


sys.addaudithook(note_removal)


@pytest.fixture
def world(tmp_path, sounds, request):
    REMOVED.clear()
    clock = Clock()
    mock = MockMixcloud(USER, TOKEN, clock)
    mock.start()
    world = World(tmp_path, mock, clock, sounds)
    yield world
    mock.stop()
    for path, is_deletion in REMOVED:
        if Path(path).parent == world.archive and not Path(path).name.startswith(".chuntfm-upload-"):
            assert is_deletion and request.node.get_closest_marker("deletes"), f"{path} was removed outside the delete path"
    stored = {json.loads(path.read_text())["record"]["mixcloud_key"] for path in world.done.iterdir()}
    assert {seen.path for seen in mock.edited()} <= {f"/upload{key}edit/" for key in stored}
    if mock.deleted():
        assert request.node.get_closest_marker("deletes"), "a delete request outside the tests of the delete path"
        assert set(mock.deleted()) <= stored
    for path in tmp_path.rglob("*"):
        if path.name != "token" and path.is_file() and not path.is_symlink() and path.suffix in (".json", ".txt"):
            assert TOKEN not in path.read_text(errors="replace"), path
