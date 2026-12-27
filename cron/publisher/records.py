"""The JSON files in the upload folder. Same schema as api/station/records.py, checked by hand."""

import re
from datetime import date, datetime, timezone

from publisher.files import Rejected
from publisher.settings import Settings

ID = re.compile(r"[0-9a-f]{32}")
NUMBER = re.compile(r"[1-9][0-9]{0,14}")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
TIME = "%Y-%m-%dT%H:%M:%SZ"
REQUIRED = object()

FORMATS = ("mp3", "wav", "aiff", "flac", "m4a", "ogg")
STATES = ("uploading", "approval", "waiting", "processing", "published", "failed", "deleted", "withdrawn")
NOTICES = ("deletion_refused", "deletion_failed", "withdrawn_too_late", "mixcloud_refused", "approval_refused", "gone", "mixcloud_gone")
PLACES = ("mixcloud", "archive")
BOTH, ONLY_MIXCLOUD, ONLY_ARCHIVE = ["mixcloud", "archive"], ["mixcloud"], ["archive"]  # where a host can want a show

MAX_DESCRIPTION, MAX_TAGS, MAX_TAG, MAX_TRACKS, MAX_TRACK_TEXT = 1000, 5, 100, 500, 300
MAX_HOSTS = 2
USERNAME = r"[A-Za-z0-9_-]{1,50}"


def text_of(time: datetime) -> str:
    return time.astimezone(timezone.utc).strftime(TIME)


def time_of(text: str) -> datetime:
    return datetime.strptime(text, TIME).replace(tzinfo=timezone.utc)


# Checks of single values. Each returns the value or raises ValueError.

def _need(condition) -> None:
    if not condition:
        raise ValueError


def text(most: int):
    def check(value):
        _need(isinstance(value, str) and len(value) <= most)
        value.encode("utf-8")
        return value
    return check


def line(value):
    _need(not CONTROL.search(text(1000)(value)))
    return value


def matching(pattern: str, most: int = 1000):
    def check(value):
        _need(re.fullmatch(pattern, text(most)(value)))
        return value
    return check


def one_of(*values):
    def check(value):
        _need(isinstance(value, str) and value in values)
        return value
    return check


def whole(low: int, below: int = 2**53):
    def check(value):
        _need(type(value) is int and low <= value < below)
        return value
    return check


def seconds(value):
    _need(type(value) in (int, float) and 0 <= value <= 1_000_000)
    return value


def boolean(value):
    _need(type(value) is bool)
    return value


def time(value):
    _need(text_of(time_of(text(20)(value))) == value)
    return value


def day(value):
    _need(date.fromisoformat(text(10)(value)).isoformat() == value)
    return value


def optional(check):
    return lambda value: None if value is None else check(value)


def list_of(check):
    def check_all(value):
        _need(isinstance(value, list))
        return [check(item) for item in value]
    return check_all


def fields(schema: dict, is_strict: bool = False):
    """schema: name -> (check, default). Fields that are not in the schema are left out, or refused if is_strict."""
    def check(value):
        _need(isinstance(value, dict) and not (is_strict and value.keys() - schema.keys()))
        found = {}
        for name, (check_value, default) in schema.items():
            _need(name in value or default is not REQUIRED)
            found[name] = check_value(value[name]) if name in value else default
        return found
    return check


identifier = matching(ID.pattern)
key_id = matching(r"[0-9a-f]{12}")
mixcloud_key = matching(r"/[^/\s]+/[^/\s]+/")
address = matching(r"https://\S+")


def hosts(value):
    """Usernames on Mixcloud, none of them twice."""
    found = list_of(matching(USERNAME))(value)
    _need(len(found) <= MAX_HOSTS and len({name.casefold() for name in found}) == len(found))
    return found


def targets(value):
    """One of the three choices, exactly as the API writes them."""
    _need(value in (BOTH, ONLY_MIXCLOUD, ONLY_ARCHIVE))
    return value


TRACK = {"start": (optional(seconds), REQUIRED), "artist": (line, REQUIRED), "title": (line, REQUIRED)}
DETAILS = {
    "show": (line, REQUIRED), "date": (day, REQUIRED), "name": (optional(line), REQUIRED), "description": (text(5000), REQUIRED),
    "tags": (list_of(line), REQUIRED), "tracklist": (list_of(fields(TRACK)), REQUIRED),
    "hosts": (hosts, []),
}
EDIT = {
    "start": (optional(seconds), REQUIRED), "end": (optional(seconds), REQUIRED),
    "jingle_start": (optional(line), REQUIRED), "jingle_end": (optional(line), REQUIRED),
}
RECORD = {
    "id": (identifier, REQUIRED),
    "type": (one_of("upload", "edit"), REQUIRED),
    "upload": (optional(identifier), None),
    "host": (line, REQUIRED),
    "key_id": (key_id, REQUIRED),
    "reference": (optional(line), None),
    "created": (time, REQUIRED),
    "finished": (optional(time), None),
    "queued": (optional(time), None),
    "since": (optional(time), None),
    "state": (one_of(*STATES), REQUIRED),
    "name": (line, REQUIRED),
    "details": (fields(DETAILS), REQUIRED),
    "size": (whole(0), 0),
    "ext": (optional(one_of(*FORMATS)), None),
    "duration": (optional(seconds), None),
    "edit": (optional(fields(EDIT)), None),
    "cover": (optional(one_of("cover.jpg", "cover.png")), None),
    "new_cover": (boolean, False),
    "length": (optional(whole(0)), None),
    "url": (optional(address), None),
    "mixcloud_key": (optional(mixcloud_key), None),
    "targets": (optional(targets), BOTH),
    "places": (list_of(one_of(*PLACES)), []),
    "notice": (optional(one_of(*NOTICES)), None),
    "reason": (optional(text(5000)), None),
    "attention": (optional(one_of("archive_failed", "check")), None),
    "rate_limited": (boolean, False),
    "archive_file": (optional(line), None),
    "hosts_tagged": (optional(hosts), None),
}
REQUEST = {
    "number": (whole(1), REQUIRED),
    "kind": (one_of("deletion", "show", "withdrawal"), REQUIRED),
    "upload": (identifier, REQUIRED),
    "places": (optional(list_of(one_of(*PLACES))), REQUIRED),
    "asked": (time, REQUIRED),
    "key_id": (key_id, REQUIRED),
    "host": (line, REQUIRED),
}
DECISION = {
    "number": (whole(1), REQUIRED),
    "decision": (one_of("approve", "refuse"), REQUIRED),
    "reason": (optional(text(500)), REQUIRED),
    "time": (whole(0), REQUIRED),
    "signature": (matching(r"[0-9a-f]{64}"), REQUIRED),
}


def _read(check, value) -> dict:
    try:
        return check(value)
    except (ValueError, OverflowError):
        raise Rejected("the content does not fit the schema") from None


def read_record(value) -> dict:
    return _read(fields(RECORD), value)


def read_request(value) -> dict:
    return _read(fields(REQUEST), value)


def read_decision(value) -> dict:
    return _read(fields(DECISION, is_strict=True), value)


def clean_reason(reason: str | None) -> str | None:
    """The reason of a refusal is not signed, so control characters are removed here."""
    return " ".join(CONTROL.sub(" ", reason).split()) or None if reason else None


def targets_of(record: dict) -> list[str]:
    """Where the host wants the show. Own records from before the choice existed have no such field."""
    return record.get("targets") or BOTH


def clear_results(record: dict) -> None:
    """Empties the fields that only the cron job sets."""
    record.update(
        length=None, url=None, mixcloud_key=None, places=[], notice=None, reason=None, attention=None, rate_limited=False, archive_file=None,
        hosts_tagged=None,
    )


# The rules for finished uploads and corrections that go beyond the schema

def _must(condition, problem: str) -> None:
    if not condition:
        raise Rejected(problem)


def check_upload(record: dict, upload: str, settings: Settings) -> None:
    _must(record["id"] == upload, "the ID does not fit the folder")
    _must(record["type"] == "upload" and record["upload"] is None, "not an upload")
    _must(record["state"] in ("approval", "waiting"), "the state is not possible here")
    _must(record["finished"] and record["ext"] and record["edit"], "a value is missing")
    _must(record["targets"], "the places are missing")
    if record["targets"] == ONLY_ARCHIVE:
        _must(not (record["edit"]["jingle_start"] or record["edit"]["jingle_end"]), "a show for the archive only has no jingles")
        _must(not record["details"]["hosts"], "a show for the archive only has no hosts on Mixcloud")
    _check_details(record, settings)


def check_correction(record: dict, upload: str, settings: Settings) -> None:
    _must(record["id"] == upload, "the ID does not fit the folder")
    _must(record["type"] == "edit" and record["upload"], "not a correction")
    _must(record["state"] == "waiting", "the state is not possible here")
    _must(record["finished"], "a value is missing")
    _must(record["ext"] is None and record["edit"] is None, "a correction has no audio")
    _must(record["cover"] or not record["new_cover"], "the new cover is missing")
    _check_details(record, settings)


def _check_details(record: dict, settings: Settings) -> None:
    def is_line(value: str, most: int) -> bool:
        return 0 < len(value) <= most

    details = record["details"]
    name = details["name"] if details["name"] is not None else f"{details['show']} @ {settings.station_name} {details['date']}"
    _must(record["name"] == name.strip() and details["show"], "the name does not fit the details")
    _must(is_line(record["name"], settings.max_name_chars), "the name is empty or too long")
    description = details["description"]
    _must(len(description) <= MAX_DESCRIPTION, "the description is too long")
    _must(not CONTROL.search(re.sub(r"[\n\r\t]", "", description)), "the description has control characters")
    _must(len(details["tags"]) <= MAX_TAGS and all(is_line(tag, MAX_TAG) for tag in details["tags"]), "the tags are not valid")
    tracks = details["tracklist"]
    _must(len(tracks) <= MAX_TRACKS, "the tracklist is too long")
    _must(all(is_line(track[part], MAX_TRACK_TEXT) for track in tracks for part in ("artist", "title")), "a track is not valid")
