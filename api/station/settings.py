"""Settings from a file with lines like NAME=value. The path of the file is in the environment variable below."""

import os
import shlex
from dataclasses import dataclass, fields
from pathlib import Path

VARIABLE = "UPLOAD_API_SETTINGS"
GB = 1_000_000_000


@dataclass(frozen=True)
class Settings:
    station_name: str
    contact: str
    page_url: str
    allowed_origins: tuple[str, ...]
    path_prefix: str
    listen_host: str
    listen_port: int
    client_address_header: str
    state_dir: Path
    sftp_host: str
    sftp_port: int
    sftp_user: str
    sftp_key_file: Path
    sftp_known_hosts: Path
    mail_from: str
    mail_command: tuple[str, ...]
    max_link_mails_per_day: int
    alert_to: str  # empty: no mail
    max_file_gb: float
    max_name_chars: int
    max_hours: float
    min_seconds: int
    part_mb: float
    min_free_gb: float
    allow_edits: bool
    allow_edits_flagged_hosts: bool
    max_uploads_per_key_per_day: int
    max_uploads_per_day: int
    max_unfinished_per_key: int
    max_edits_per_key_per_day: int
    max_edits_per_day: int

    @property
    def max_file_bytes(self) -> int:
        return round(self.max_file_gb * GB)

    @property
    def part_bytes(self) -> int:
        return round(self.part_mb * 1_000_000)

    def host_link(self, key: str) -> str:
        return f"{self.page_url}/#{key}"

    def admin_link(self, key: str) -> str:
        return f"{self.page_url}/admin/#{key}"


def _boolean(text: str) -> bool:
    return {"true": True, "false": False}[text.lower()]


PARSERS = {
    bool: _boolean,
    Path: lambda text: Path(text).expanduser(),
    tuple[str, ...]: lambda text: tuple(shlex.split(text)),
}


def parse(text: str) -> Settings:
    lines = [line.strip() for line in text.splitlines()]
    values = dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))
    known = {field.name.upper(): field for field in fields(Settings)}
    if values.keys() != known.keys():
        raise SystemExit(f"Settings that are missing or not known: {', '.join(sorted(values.keys() ^ known.keys()))}")
    parsed = {}
    for name, field in known.items():
        try:
            parsed[field.name] = PARSERS.get(field.type, field.type)(values[name].strip())
        except (KeyError, ValueError):
            raise SystemExit(f"The setting {name} is not valid.") from None
    return Settings(**parsed)


def load() -> Settings:
    path = os.environ.get(VARIABLE)
    if not path:
        raise SystemExit(f"Set {VARIABLE} to the path of the settings file.")
    return parse(Path(path).read_text(encoding="utf-8"))
