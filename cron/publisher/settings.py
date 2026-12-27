"""Settings from a file with lines like NAME=value. The path of the file is in the environment variable below."""

import os
from dataclasses import MISSING, dataclass, fields
from pathlib import Path
from urllib.parse import urlsplit

VARIABLE = "CHUNT_CRON_SETTINGS"
GB = 1_000_000_000
ENCODERS = ("mp3", "aac", "flac")


@dataclass(frozen=True)
class AudioFormat:
    codec: str
    kbits: int | None


@dataclass(frozen=True)
class Settings:
    station_name: str
    upload_dir: Path
    work_dir: Path
    failed_dir: Path
    done_dir: Path
    state_dir: Path
    mixcloud_user: str
    mixcloud_token_file: Path
    approval_secret_file: Path
    jingles_dir: Path | None = None
    mixcloud_api: str = "https://api.mixcloud.com"
    mixcloud_upload_api: str = "https://upload-api.mixcloud.com"
    http_timeout: float = 300
    archive_handover: bool = False
    archive_format: AudioFormat = AudioFormat("mp3", 320)
    mixcloud_format: AudioFormat = AudioFormat("mp3", 320)
    max_file_gb: float = 4
    max_hours: float = 8
    min_seconds: float = 30
    max_name_chars: int = 100
    max_uploads_per_day: int = 20
    max_edits_per_day: int = 40
    max_deletions_per_day: int = 10


def _boolean(text: str) -> bool:
    return {"true": True, "false": False}[text.lower()]


def _path(text: str) -> Path:
    path = Path(text)
    if not path.is_absolute():
        raise ValueError(text)
    return path


def _address(text: str) -> str:
    """Only encrypted connections, except to this computer."""
    parts = urlsplit(text)
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname == "127.0.0.1"):
        raise ValueError(text)
    return text.rstrip("/")


def _format(text: str) -> AudioFormat:
    """mp3:320, aac:256 or flac"""
    codec, _, kbits = text.partition(":")
    if codec not in ENCODERS or (codec == "flac") != (kbits == ""):
        raise ValueError(text)
    return AudioFormat(codec, int(kbits) if kbits else None)


PARSERS = {
    "jingles_dir": lambda text: _path(text) if text else None,
    "mixcloud_api": _address,
    "mixcloud_upload_api": _address,
}
TYPE_PARSERS = {bool: _boolean, Path: _path, AudioFormat: _format}


def parse(text: str) -> Settings:
    lines = [line.strip() for line in text.splitlines()]
    values = dict(line.partition("=")[::2] for line in lines if line and not line.startswith("#"))
    known = {field.name.upper(): field for field in fields(Settings)}
    required = {name for name, field in known.items() if field.default is MISSING}
    if wrong := (values.keys() - known.keys()) | (required - values.keys()):
        raise SystemExit(f"Settings that are missing or not known: {', '.join(sorted(wrong))}")
    parsed = {}
    for name, value in values.items():
        field = known[name]
        try:
            parsed[field.name] = PARSERS.get(field.name, TYPE_PARSERS.get(field.type, field.type))(value.strip())
        except (KeyError, ValueError):
            raise SystemExit(f"The setting {name} is not valid.") from None
    return Settings(**parsed)


def load() -> Settings:
    path = os.environ.get(VARIABLE)
    if not path:
        raise SystemExit(f"Set {VARIABLE} to the path of the settings file.")
    return parse(Path(path).read_text(encoding="utf-8"))
