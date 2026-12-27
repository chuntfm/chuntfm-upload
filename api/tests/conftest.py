import json
import struct
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from standin import StandIn
from station import login
from station.app import create_app
from station.hosts import Hosts
from station.settings import parse
from station.state import State
from station.uploads import handle_of

API = Path(__file__).parent.parent
VECTORS = json.loads((API.parent / "tests/fixtures/admin-vectors.json").read_text())["vectors"]
BASE = "http://api.example.org/upload"
FAKE_MAIL = """
import json, os, sys
folder = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(folder, "mails.jsonl"), "a") as file:
    file.write(json.dumps({"arguments": sys.argv[1:], "text": sys.stdin.read()}) + "\\n")
sys.exit(1 if os.path.exists(os.path.join(folder, "broken")) else 0)
"""


class Clock:
    def __init__(self):
        self.time = datetime(2026, 12, 26, 12, tzinfo=UTC)

    def __call__(self):
        return self.time

    def forward(self, **parts):
        self.time += timedelta(**parts)


def wav(size: int) -> bytes:
    """A WAV header followed by bytes that differ everywhere, so that a wrong position is noticed."""
    head = b"RIFF" + struct.pack("<I", size - 8) + b"WAVEfmt " + bytes(28)
    body = b"".join(struct.pack("<I", number * 2654435761 % 2**32) for number in range(size // 4 + 1))
    return (head + body)[:size]


def details(**changes) -> dict:
    return {
        "show": "Fog Horn Hour", "date": "2026-12-21", "description": "Horns.\nAnd fog.", "tags": ["ambient", "dub"],
        "tracklist": [{"start": None, "artist": "A", "title": "One"}, {"start": 12.5, "artist": "B", "title": "Two"}], **changes,
    }


class Host:
    """The upload page of one host."""

    def __init__(self, world: "World", name: str, key: str):
        self.world, self.name, self.key = world, name, key
        self.references = 0

    async def call(self, method: str, path: str, **options) -> httpx.Response:
        headers = {"X-Upload-Key": self.key, **options.pop("headers", {})}
        return await self.world.http.request(method, BASE + path, headers=headers, **options)

    async def post(self, path: str, body=None) -> httpx.Response:
        return await self.call("POST", path, **({} if body is None else {"json": body}))

    def body(self, size: int, **changes) -> dict:
        self.references += 1
        return {
            **details(), "reference": f"reference-{self.name.replace(' ', '-')}-{self.references:04}",
            "edit": {"start": None, "end": None, "jingle_start": None, "jingle_end": None},
            "size": size, "ext": "wav", "duration": 60.0, **changes,
        }

    async def start(self, size: int = 1000, **changes) -> str:
        answer = await self.post("/uploads", self.body(size, **changes))
        assert answer.status_code == 200, answer.text
        return answer.json()["id"]

    async def put(self, upload: str, content, offset: int = 0) -> httpx.Response:
        return await self.call("PUT", f"/uploads/{upload}/audio?offset={offset}", content=content)

    async def upload(self, size: int = 1000, **changes) -> str:
        """A complete upload."""
        upload = await self.start(size, **changes)
        assert (await self.put(upload, wav(size))).json() == {"size": size}
        assert (await self.post(f"/uploads/{upload}/finish")).status_code == 200
        return upload

    async def published(self, places=("mixcloud", "archive"), **changes) -> str:
        upload = await self.upload(**changes)
        self.world.publish(upload, places)
        return upload

    async def status(self, upload: str) -> dict:
        answer = await self.call("GET", f"/uploads/{upload}")
        assert answer.status_code == 200, answer.text
        return answer.json()


class AdminPage:
    def __init__(self, world: "World", session: str):
        self.world, self.session = world, session

    async def call(self, method: str, path: str, body=None) -> httpx.Response:
        options = {} if body is None else {"json": body}
        answer = await self.world.http.request(method, f"{BASE}/admin/{path}", headers={"X-Admin-Session": self.session}, **options)
        self.world.admin_answers.append((path, answer.text))
        return answer

    async def overview(self) -> dict:
        return (await self.call("GET", "overview")).json()


class World:
    """The API, the stand-in for the second server, and the part of the cron job."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.clock = Clock()
        self.stand_in = StandIn(folder / "remote", folder / "access")
        self.remote = self.stand_in.root
        self.admin_answers: list[tuple[str, str]] = []
        (folder / "mail").mkdir()
        (folder / "mail/fake.py").write_text(FAKE_MAIL)

    async def start(self, **changes) -> None:
        await self.stand_in.start()
        self.settings = replace(
            parse((API / "settings.example.env").read_text()), station_name="ChuntFM", state_dir=self.folder / "state",
            min_free_gb=0.001, mail_command=(sys.executable, str(self.folder / "mail/fake.py"), "{to}"), **self.stand_in.settings(),
        )
        self.state = State(self.settings.state_dir)
        self.hosts = Hosts(self.state)
        self.use_login(VECTORS[0])
        self.configure(**changes)

    def configure(self, **changes) -> None:
        """Starts the API again with other settings."""
        self.settings = replace(self.settings, **changes)
        self.app = create_app(self.settings, self.clock)
        self.http = self.client("192.0.2.1")

    def client(self, address: str) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.ASGITransport(self.app, raise_app_exceptions=False, client=(address, 1)))

    def use_login(self, vector: dict) -> None:
        login.store_key(self.state, vector["admin_key"])
        login.store_proof(self.state, vector["proof"])

    def host(self, name: str = "Pola", mail: str | None = None, needs_approval: bool = False) -> Host:
        return Host(self, name, self.hosts.add(name, mail, needs_approval, "2026-12-01").key)

    async def try_login(self, key=VECTORS[0]["admin_key"], proof=VECTORS[0]["proof"], http=None, **headers) -> httpx.Response:
        return await (http or self.http).post(f"{BASE}/admin/login", json={"proof": proof}, headers={"X-Admin-Key": key, **headers})

    async def admin(self) -> AdminPage:
        return AdminPage(self, (await self.try_login()).json()["session"])

    def mails(self) -> list[dict]:
        path = self.folder / "mail/mails.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    # The part of the cron job

    def read_status(self, upload: str) -> dict:
        return json.loads((self.remote / f"status/{upload}.json").read_text())

    def write_status(self, upload: str, **changes) -> None:
        (self.remote / f"status/{upload}.json").write_text(json.dumps({**self.read_status(upload), **changes}))

    def publish(self, upload: str, places=("mixcloud", "archive")) -> None:
        folder = self.remote / "queue" / upload
        for file in folder.iterdir():
            file.unlink()
        folder.rmdir()
        self.write_status(
            upload, state="published", places=list(places), url=f"https://example.org/station/show-{upload[:4]}/",
            mixcloud_key=f"/station/show-{upload[:4]}/", since=self.clock().strftime("%Y-%m-%dT%H:%M:%SZ"),
        )

    def requests(self) -> list[dict]:
        return [json.loads(path.read_text()) for path in sorted((self.remote / "requests").iterdir())]

    def alert(self, key: str, text: str, time: str = "2026-12-26T06:00:00Z") -> str:
        """Writes a message as the cron job does. Returns its handle."""
        (self.remote / f"alerts/{key}.txt").write_text(f"{time}\n{text}\n")
        return handle_of(f"{key}.txt")

    def alerts(self) -> list[str]:
        return sorted(path.name for path in (self.remote / "alerts").iterdir())

    def ran(self, manages_archive: bool = True, last_check: str | None = None) -> None:
        content = {"last_run": self.clock().strftime("%Y-%m-%dT%H:%M:%SZ"), "last_check": last_check, "manages_archive": manages_archive}
        (self.remote / "status/cron.json").write_text(json.dumps(content))


@pytest.fixture
async def world(tmp_path, monkeypatch):
    monkeypatch.setattr("station.remote.PAUSE_SECONDS", 0)
    world = World(tmp_path)
    await world.start()
    yield world
    await world.stand_in.stop()


def problem(answer: httpx.Response) -> tuple[int, str]:
    body = answer.json()
    assert set(body) >= {"error", "message", "fields"} and body["message"]
    return answer.status_code, body["error"]
