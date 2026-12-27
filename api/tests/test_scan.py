"""What must never be in the source."""

import re

import pytest
from conftest import API

from station.settings import parse

FILES = [
    path for path in sorted(API.rglob("*"))
    if path.is_file() and path.suffix in (".py", ".env", ".toml") and not {".venv", "tests"} & set(path.relative_to(API).parts)
]


def routes(app):
    return [(route.path, method) for route in app.app.routes for method in route.methods]


async def test_methods(world):
    found = routes(world.app)
    assert len(found) == 21
    assert {method for _, method in found} == {"GET", "POST", "PUT"}
    assert all(path.startswith("/upload/") for path, _ in found)


def test_words_and_addresses():
    assert len(FILES) > 15
    for path in FILES:
        text = path.read_text()
        for word in ("DELETE", "unpub" + "lish", "unlis" + "ted", "method=" + "delete"):
            assert word not in text, path
        for address in re.findall(r"https?://([\w.\-{]+)", text) + re.findall(r"[\w.-]+@([\w-]+\.[\w.-]+)", text):
            assert address == "127.0.0.1" or address.endswith("example.org"), path
        for address in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text):
            assert address == "127.0.0.1", path
        assert not re.search(r"chunt\.org|uberspace|tigerserv|/home/|/Users/|/srv/|mixcloud\.com", text, re.IGNORECASE), path


def test_only_one_module_opens_connections():
    clients = re.compile(r"\basyncssh\.connect|(import|from) (httpx|requests|socket|urllib|aiohttp|http\.client)")
    for path in FILES:
        assert path.name in ("remote.py", "standin.py") or not clients.search(path.read_text()), path


def test_settings():
    text = (API / "settings.example.env").read_text()
    settings = parse(text)
    assert (settings.max_file_bytes, settings.part_bytes, settings.path_prefix) == (4_000_000_000, 20_000_000, "/upload")
    for wrong in (text + "\nNEW=1", text.replace("MAX_HOURS=8", ""), text.replace("ALLOW_EDITS=true", "ALLOW_EDITS=maybe")):
        with pytest.raises(SystemExit):
            parse(wrong)
