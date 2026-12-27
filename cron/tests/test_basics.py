"""Signatures, password command, settings, and the schema shared with the API."""

import ast
import json
import re
import stat
from datetime import timedelta
from pathlib import Path

import pytest
import set_password
from conftest import PROJECT, VECTORS
from publisher import records, settings, signing
from publisher.mixcloud import Mixcloud

CRON = PROJECT / "cron"
SOURCES = [*CRON.glob("*.py"), *(CRON / "publisher").glob("*.py")]


@pytest.mark.parametrize("vector", VECTORS, ids=["deletion", "show"])
def test_vectors(vector):
    request = vector["request"]
    text = signing.canonical(
        request["number"], request["kind"], request["name"], request["mixcloud_key"], request["places"], request["length"],
        vector["decision"], vector["time"],
    )
    secret = signing.approval_secret(vector["password"], vector["admin_key"])
    assert (secret.hex(), text) == (vector["approval_secret"], vector["canonical"])
    assert signing.signature(secret, text) == vector["signature"]
    assert signing.is_valid(secret, text, vector["signature"]) and not signing.is_valid(secret, text, "0" * 64)


def ask(monkeypatch, *answers):
    left = list(answers)
    monkeypatch.setattr(set_password, "getpass", lambda _: left.pop(0))


def test_set_password(world, monkeypatch, capsys, tmp_path):
    vector = VECTORS[1]
    target = tmp_path / "new-secret"
    file = tmp_path / "settings.env"
    file.write_text("\n".join(
        f"{name}={value}" for name, value in {
            "STATION_NAME": "Example FM", "UPLOAD_DIR": "/u", "WORK_DIR": "/w", "FAILED_DIR": "/f", "DONE_DIR": "/d", "STATE_DIR": "/s",
            "MIXCLOUD_USER": "u", "MIXCLOUD_TOKEN_FILE": "/t", "APPROVAL_SECRET_FILE": target,
        }.items()
    ))
    monkeypatch.setenv(settings.VARIABLE, str(file))
    link = f"https://upload.example.org/admin/#{vector['admin_key']}"
    for answers in (["short"], [link, "too short"], [link, vector["password"], "another password here"]):
        ask(monkeypatch, *answers)
        with pytest.raises(SystemExit):
            set_password.main()
        assert not target.exists()
    ask(monkeypatch, link, vector["password"], vector["password"])
    set_password.main()
    assert target.read_text().strip() == vector["approval_secret"] and stat.S_IMODE(target.stat().st_mode) == 0o600
    printed = "".join(capsys.readouterr())
    assert not any(secret in printed for secret in (vector["password"], vector["admin_key"], vector["approval_secret"]))


def test_example_settings():
    text = (CRON / "config.example.env").read_text()
    parsed = settings.parse(text)
    everything = settings.parse(re.sub(r"^#([A-Z_]+=)", r"\1", text, flags=re.MULTILINE))
    assert parsed == everything  # the values in the comments are the defaults
    assert parsed.mixcloud_format == parsed.archive_format == settings.AudioFormat("mp3", 320) and not parsed.archive_handover
    named = set(re.findall(r"^#?([A-Z_]+)=", text, re.MULTILINE))
    assert named == {name.upper() for name in settings.Settings.__dataclass_fields__}


@pytest.mark.parametrize("line", [
    "UNKNOWN=1", "WORK_DIR=relative", "MIXCLOUD_API=http://example.org", "MIXCLOUD_API=ftp://127.0.0.1", "ARCHIVE_HANDOVER=yes",
    "MIXCLOUD_FORMAT=mp3", "MIXCLOUD_FORMAT=wma:320", "MAX_HOURS=many",
])
def test_wrong_settings(line):
    with pytest.raises(SystemExit):
        settings.parse(f"{(CRON / 'config.example.env').read_text()}\n{line}")


# The same schema as the API

def api_classes() -> dict[str, dict[str, ast.AnnAssign]]:
    tree = ast.parse((PROJECT / "api/station/records.py").read_text())
    return {
        node.name: {item.target.id: item for item in node.body if isinstance(item, ast.AnnAssign)}
        for node in tree.body if isinstance(node, ast.ClassDef)
    }


@pytest.mark.parametrize(("name", "schema"), [
    ("Track", records.TRACK), ("Details", records.DETAILS), ("Edit", records.EDIT), ("Record", records.RECORD),
    ("Request", records.REQUEST), ("Decision", records.DECISION),
])
def test_the_schema_is_the_one_of_the_api(name, schema):
    fields = api_classes()[name]
    assert fields.keys() == schema.keys()
    for field, node in fields.items():
        assert (node.value is None) == (schema[field][1] is records.REQUIRED), field
        accepts_none = "None" in ast.unparse(node.annotation)
        try:
            schema[field][0](None)
            assert accepts_none, field
        except (ValueError, TypeError):
            assert not accepts_none, field
        if "Literal" in ast.unparse(node.annotation):
            values = [item.value for item in ast.walk(node.annotation) if isinstance(item, ast.Constant) and isinstance(item.value, str)]
            for value in values:
                assert schema[field][0](value) == value
            with pytest.raises(ValueError):
                schema[field][0]("something else")


def test_constants_are_the_ones_of_the_api():
    text = (PROJECT / "api/station/records.py").read_text() + (PROJECT / "api/station/hosts.py").read_text()
    assert f'CONTROL = re.compile(r"{records.CONTROL.pattern}")' in text
    assert ", ".join(f'"{name}"' for name in records.FORMATS) in text
    forms = (PROJECT / "api/station/forms.py").read_text()
    for name in ("MAX_DESCRIPTION", "MAX_TAGS", "MAX_TAG", "MAX_TRACKS", "MAX_TRACK_TEXT"):
        assert f"\n{name} = {getattr(records, name)}\n" in forms


# Properties of the code

def code_without_comments(path: Path) -> str:
    """The code without docstrings and comments."""
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)) and ast.get_docstring(node, clean=False) is not None:
            node.body[0].value.value = ""
    return ast.unparse(tree)


def test_one_delete_request_with_one_caller():
    code = {path.name: code_without_comments(path) for path in SOURCES}
    assert {name: text.count("DELETE") for name, text in code.items() if "DELETE" in text} == {"mixcloud.py": 1}
    assert {name: text.count(".delete_show(") for name, text in code.items() if ".delete_show(" in text} == {"deletions.py": 1}


def test_forbidden_words_and_calls():
    for path in SOURCES:
        code = code_without_comments(path)
        assert not re.search(r"'(unpublish|unlisted|publish|publish_date|disable_comments|hide_stats|method|hosts-.*)'", code), path
        assert "shell=" not in code and "os.system" not in code, path


@pytest.mark.parametrize("name", ["publish", "unlisted", "hosts-0-username", "tags-5-tag", "sections-0-start", "name\r\n", "mp3"])
def test_the_client_refuses_other_fields(world, name):
    with pytest.raises(ValueError):
        Mixcloud(world.settings, world.clock).upload([(name, "x")], world.sounds.mp3, None, lambda: None)
    assert not world.mock.requests


def test_the_wait_after_a_rate_limit(world):
    client, now = Mixcloud(world.settings, world.clock), world.clock()
    assert client._until("120", None) == now + timedelta(seconds=120)
    assert client._until("120", 600) == now + timedelta(seconds=600)
    assert client._until("Sat, 26 Dec 2026 13:30:00 GMT", None) == now + timedelta(minutes=90)
    assert client._until(None, None) == client._until("soon", "x") == now + timedelta(hours=1)


def test_json_is_read_by_the_same_rules(world):
    """What a run writes passes the schema, which test_the_schema_is_the_one_of_the_api compares with the API."""
    upload = world.published()
    path = world.upload_dir / f"status/{upload}.json"
    assert records.read_record(json.loads(path.read_text())) == json.loads(path.read_text())
