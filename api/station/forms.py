"""The bodies that the upload page sends, and the rules for them."""

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from station.errors import invalid, too_large
from station.hosts import CONTROL
from station.naming import clean_show, published_name, squeeze
from station.records import FORMATS, MAX_HOSTS, TARGETS, USERNAME, Date, Details, Edit
from station.settings import Settings

MAX_DESCRIPTION = 1000
MAX_TAGS = 5
MAX_TAG = 100
MAX_TRACKS = 500
MAX_TRACK_TEXT = 300
TOLERANCE = 0.1  # seconds, as on the page
NO_TARGET = "Choose Mixcloud, the station's restream, or both."


class Form(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class TrackForm(Form):
    start: Annotated[float, Field(ge=0, le=1_000_000)] | None
    artist: str
    title: str


class DetailsForm(Form):
    show: str
    date: Date
    name: str | None = None
    description: str
    tags: list[str]
    tracklist: list[TrackForm]
    hosts: list[str] = []


class EditForm(Form):
    start: Annotated[float, Field(ge=0)] | None
    end: Annotated[float, Field(ge=0)] | None
    jingle_start: str | None
    jingle_end: str | None


class StartForm(DetailsForm):
    reference: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{16,64}$")]
    edit: EditForm
    size: Annotated[int, Field(ge=0, lt=2**53)]
    ext: str
    duration: Annotated[float, Field(ge=0)] | None
    targets: list[str] = TARGETS[0]


class CorrectionForm(DetailsForm):
    new_cover: bool


class DeleteForm(Form):
    mixcloud: bool = False
    archive: bool = False


def is_line(text: str, limit: int) -> bool:
    return 0 < len(text) <= limit and not CONTROL.search(text)


def read_details(form: DetailsForm, settings: Settings) -> tuple[Details, str]:
    """Returns the cleaned details and the published name."""
    fields = {}
    station, limit = settings.station_name, settings.max_name_chars
    show = clean_show(form.show, station)
    name = None if form.name is None else form.name.strip()
    published = published_name(show, form.date, name, station)
    if not is_line(show, 1000):
        fields["show"] = "Enter the name of your show."
    if not published or CONTROL.search(published):
        fields["name"] = "Enter the complete name."
    elif len(published) > limit:
        fields["name"] = f"The name has {len(published)} characters. Shorten it to {limit}."
    description = form.description.strip()
    if len(description) > MAX_DESCRIPTION:
        fields["description"] = f"The description has {len(description)} characters. Shorten it to {MAX_DESCRIPTION}."
    elif CONTROL.search(description.translate(str.maketrans("", "", "\n\r\t"))):
        fields["description"] = "The description contains characters that cannot be used."
    tags = [squeeze(tag) for tag in form.tags]
    if len(tags) > MAX_TAGS:
        fields["tags"] = f"You entered {len(tags)} tags. At most {MAX_TAGS} are possible."
    elif not all(is_line(tag, MAX_TAG) for tag in tags):
        fields["tags"] = f"A tag has 1 to {MAX_TAG} characters."
    tracks = [{"start": track.start, "artist": squeeze(track.artist), "title": squeeze(track.title)} for track in form.tracklist]
    if len(tracks) > MAX_TRACKS:
        fields["tracklist"] = f"The tracklist has {len(tracks)} tracks. At most {MAX_TRACKS} are possible."
    elif not all(is_line(track["artist"], MAX_TRACK_TEXT) and is_line(track["title"], MAX_TRACK_TEXT) for track in tracks):
        fields["tracklist"] = f"Each track needs an artist and a title with at most {MAX_TRACK_TEXT} characters each."
    if len(form.hosts) > MAX_HOSTS:
        fields["hosts"] = f"You entered {len(form.hosts)} usernames. At most {MAX_HOSTS} are possible."
    elif not all(re.fullmatch(USERNAME, host) for host in form.hosts):
        fields["hosts"] = "A Mixcloud username has 1 to 50 characters: letters from a to z, numbers, hyphens and underscores."
    elif len({host.casefold() for host in form.hosts}) != len(form.hosts):
        fields["hosts"] = "You entered the same username twice."
    if fields:
        raise invalid(fields)
    details = Details(show=show, date=form.date, name=name, description=description, tags=tags, tracklist=tracks, hosts=form.hosts)
    return details, published


def read_audio(form: StartForm, settings: Settings, jingles: dict[str, str]) -> Edit:
    """Checks the file and the edit settings."""
    fields = {}
    edit, duration = form.edit, form.duration
    if form.size > settings.max_file_bytes:
        raise too_large(f"This file is too large. At most {settings.max_file_gb:g} GB are possible.")
    if form.size == 0:
        fields["size"] = "This file is empty. Select another file."
    if form.ext not in FORMATS:
        fields["ext"] = "This kind of file is not accepted. Select an MP3, WAV, AIFF, FLAC, M4A or Ogg file."
    longest = settings.max_hours * 3600
    if duration is not None and duration < settings.min_seconds:
        fields["duration"] = f"This show is too short. At least {settings.min_seconds} seconds are needed."
    elif duration is not None and duration > longest:
        fields["duration"] = f"This show is too long. At most {settings.max_hours:g} hours are possible."
    start = edit.start or 0
    end = edit.end if edit.end is not None else duration
    if start > (longest if duration is None else duration):
        fields["start"] = "The start is after the end of the file."
    elif edit.end is not None and edit.end > (longest if duration is None else duration + TOLERANCE):
        fields["end"] = "The end is after the end of the file."
    elif end is not None and "duration" not in fields and end - start < settings.min_seconds:
        fields["end"] = f"Keep at least {settings.min_seconds} seconds."
    for field in ("jingle_start", "jingle_end"):
        if getattr(edit, field) is not None and getattr(edit, field) not in jingles:
            fields[field] = "This jingle no longer exists. Select another one."
    if fields:
        raise invalid(fields)
    return Edit(**edit.model_dump())


def read_targets(form: StartForm, manages_archive: bool) -> list[str]:
    """Checks where the show should go. Without Mixcloud it has no jingles and no hosts."""
    fields = {}
    if form.targets not in TARGETS:
        fields["targets"] = NO_TARGET
    elif form.targets != TARGETS[0] and not manages_archive:
        fields["targets"] = "This choice is not possible at the moment. Select both places."
    elif "mixcloud" not in form.targets:
        for field in ("jingle_start", "jingle_end"):
            if getattr(form.edit, field) is not None:
                fields[field] = "Jingles exist only on Mixcloud. Remove the jingle, or choose Mixcloud as well."
        if form.hosts:
            fields["hosts"] = "Hosts are tagged only on Mixcloud. Remove them, or choose Mixcloud as well."
    if fields:
        raise invalid(fields)
    return form.targets


def _mp3_frame(head: bytes, at: int) -> int:
    """The length of the MP3 frame that starts at this position, or 0 if there is none."""
    if len(head) < at + 4 or head[at] != 0xFF or head[at + 1] & 0xE6 != 0xE2:
        return 0
    version, rate, sampling = head[at + 1] >> 3 & 3, head[at + 2] >> 4, head[at + 2] >> 2 & 3
    if version == 1 or rate in (0, 15) or sampling == 3:
        return 0
    kbits = ((32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320) if version == 3
             else (8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160))[rate - 1]
    hertz = (44100, 48000, 32000)[sampling] // {3: 1, 2: 2, 0: 4}[version]
    return (144 if version == 3 else 72) * kbits * 1000 // hertz + (head[at + 2] >> 1 & 1)


def _has_mp3_frames(head: bytes) -> bool:
    """Whether two MP3 frames follow each other. There may be other bytes in front of them."""
    at = head.find(0xFF)
    while at >= 0:
        if (length := _mp3_frame(head, at)) and _mp3_frame(head, at + length):
            return True
        at = head.find(0xFF, at + 1)
    return False


def looks_like_audio(head: bytes) -> bool:
    """Whether the start of a file belongs to an accepted format. The cron job checks the whole file."""
    return (
        head[:3] == b"ID3" or head[:4] in (b"fLaC", b"OggS") or head[4:8] == b"ftyp"
        or (head[:4] in (b"RIFF", b"RF64", b"BW64") and head[8:12] == b"WAVE")
        or (head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"))
        or _has_mp3_frames(head)
    )
