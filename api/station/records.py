"""The JSON files in the upload folder. Their content is not trusted: everything is checked when it is read."""

from datetime import date
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from station.hosts import CONTROL
from station.times import time_of

ID = r"[0-9a-f]{32}"
Place = Literal["mixcloud", "archive"]
Format = Literal["mp3", "wav", "aiff", "flac", "m4a", "ogg"]
FORMATS = ["mp3", "wav", "aiff", "flac", "m4a", "ogg"]
TARGETS = [["mixcloud", "archive"], ["mixcloud"], ["archive"]]  # where a host can want a show, the first one is the default
MAX_HOSTS = 2
USERNAME = r"[A-Za-z0-9_-]{1,50}"  # on Mixcloud


def _line(text: str) -> str:
    if CONTROL.search(text):
        raise ValueError("control character")
    return text


def _time(text: str) -> str:
    time_of(text)
    return text


def _date(text: str) -> str:
    if date.fromisoformat(text).isoformat() != text:
        raise ValueError("not a date")
    return text


def _hosts(names: list[str]) -> list[str]:
    if len(names) > MAX_HOSTS or len({name.casefold() for name in names}) != len(names):
        raise ValueError("too many or repeated usernames")
    return names


def _targets(places: list[str]) -> list[str]:
    if places not in TARGETS:
        raise ValueError("not one of the choices")
    return places


Id = Annotated[str, StringConstraints(pattern=rf"^{ID}$")]
KeyId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{12}$")]
Line = Annotated[str, Field(max_length=1000), AfterValidator(_line)]
Text = Annotated[str, Field(max_length=5000)]
Time = Annotated[str, AfterValidator(_time)]
Date = Annotated[str, AfterValidator(_date)]
Seconds = Annotated[float, Field(ge=0, le=1_000_000)]
Number = Annotated[int, Field(ge=1, lt=2**53)]
HostNames = Annotated[list[Annotated[str, StringConstraints(pattern=rf"^{USERNAME}$")]], AfterValidator(_hosts)]
Targets = Annotated[list[Place], AfterValidator(_targets)]


class Stored(BaseModel):
    """Files from the upload folder. Fields that the API does not know are left out."""

    model_config = ConfigDict(strict=True, extra="ignore", allow_inf_nan=False)


class Track(Stored):
    start: Seconds | None
    artist: Line
    title: Line


class Details(Stored):
    show: Line
    date: Date
    name: Line | None
    description: Text
    tags: list[Line]
    tracklist: list[Track]
    hosts: HostNames = []  # usernames on Mixcloud that are tagged as hosts of the show


class Edit(Stored):
    start: Seconds | None
    end: Seconds | None
    jingle_start: Line | None
    jingle_end: Line | None


class Record(Stored):
    """status/<id>.json and meta.json: one upload or one correction."""

    id: Id
    type: Literal["upload", "edit"]
    upload: Id | None = None  # for a correction: the show that it changes
    host: Line
    key_id: KeyId
    reference: Line | None = None
    created: Time
    finished: Time | None = None
    queued: Time | None = None  # since when the show can be processed
    since: Time | None = None  # time of the last change of the state
    state: Literal["uploading", "approval", "waiting", "processing", "published", "failed", "deleted", "withdrawn"]
    name: Line
    details: Details
    size: int = Field(default=0, ge=0)
    ext: Format | None = None
    duration: Seconds | None = None  # as the browser reported it
    edit: Edit | None = None
    cover: Literal["cover.jpg", "cover.png"] | None = None
    new_cover: bool = False
    targets: Targets | None = ["mixcloud", "archive"]  # where the host wants the show, None for a correction
    # Written by the cron job
    length: int | None = Field(default=None, ge=0)
    url: Annotated[str, Field(max_length=1000, pattern=r"^https://\S+$")] | None = None
    mixcloud_key: Annotated[str, Field(max_length=1000, pattern=r"^/[^/\s]+/[^/\s]+/$")] | None = None
    places: list[Place] = []
    notice: Literal["deletion_refused", "deletion_failed", "withdrawn_too_late", "mixcloud_refused", "approval_refused", "gone", "mixcloud_gone"] | None = None
    reason: Text | None = None
    attention: Literal["archive_failed", "check"] | None = None
    rate_limited: bool = False
    archive_file: Line | None = None
    hosts_tagged: HostNames | None = None  # those of details.hosts that Mixcloud shows, None until the cron job has looked

    @property
    def audio(self) -> str:
        return f"audio.{self.ext}"


class Request(Stored):
    """requests/<number>.json: what a host asked for."""

    number: Number
    kind: Literal["deletion", "show", "withdrawal"]
    upload: Id
    places: list[Place] | None
    asked: Time
    key_id: KeyId
    host: Line


class Decision(Stored):
    """decisions/<number>.json: what the admin page sent, unchanged."""

    model_config = ConfigDict(strict=True, extra="forbid")

    number: Number
    decision: Literal["approve", "refuse"]
    reason: Annotated[str, Field(max_length=500)] | None
    time: Annotated[int, Field(ge=0, lt=2**53)]
    signature: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class CronStatus(Stored):
    """status/cron.json: what the cron job says about itself."""

    last_run: Time | None = None
    last_check: Time | None = None  # last complete daily check
    manages_archive: bool = False
