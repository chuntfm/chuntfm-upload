"""Checks and renders audio with ffprobe and ffmpeg. Both get argument lists, may open local files only, and have a time limit."""

import json
import os
import re
import shutil
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path

from publisher import files, records
from publisher.settings import AudioFormat

PCM = r"pcm_\w+"
# Name of the container in ffprobe: name for -f, accepted codecs
CONTAINERS = {
    "mp3": ("mp3", "mp3"), "wav": ("wav", PCM), "aiff": ("aiff", PCM), "flac": ("flac", "flac"),
    "mov,mp4,m4a,3gp,3g2,mj2": ("mov", "aac|alac"), "ogg": ("ogg", "vorbis|opus"),
}
# Checked by ffmpeg before it reads the header, so a playlist is refused before it opens another file
ONLY_CONTAINERS = ("-format_whitelist", ",".join(name for name, _ in CONTAINERS.values()))
ONLY_FILES = ("-protocol_whitelist", "file")
ENCODERS = {"mp3": ("libmp3lame", "mp3", "mp3"), "aac": ("aac", "ipod", "m4a"), "flac": ("flac", "flac", "flac")}  # encoder, -f, ending
SAME_FORM = "aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo"

PROBE_SECONDS = 300
RUN_SECONDS = 3 * 3600
JINGLE_ENDINGS = ("mp3", "wav", "aiff", "aif", "flac", "m4a", "ogg")
MAX_JINGLE = 20_000_000


class AudioError(Exception):
    """The audio cannot be used. The message is for the log and the station."""


@dataclass(frozen=True)
class Source:
    path: Path
    container: str  # for -f

    def arguments(self) -> list[str]:
        return [*ONLY_FILES, "-f", self.container, "-i", f"file:{self.path}"]


@dataclass(frozen=True)
class Output:
    path: Path
    format: AudioFormat


def ending(audio_format: AudioFormat) -> str:
    return ENCODERS[audio_format.codec][2]


def _run(command: list[str], limit: int) -> str:
    """Runs a program with low priority and returns what it prints."""
    priority = ["nice", "-n", "19", *(["ionice", "-c", "3"] if shutil.which("ionice") else [])]
    environment = {"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C"}
    try:
        done = subprocess.run([*priority, *command], stdin=subprocess.DEVNULL, capture_output=True, timeout=limit, env=environment)
    except subprocess.TimeoutExpired:
        raise AudioError(f"{command[0]} took longer than {limit} seconds") from None
    if done.returncode:
        problem = done.stderr.decode("utf-8", "replace").strip()[-500:]
        raise AudioError(f"{command[0]} ended with {done.returncode}: {problem}")
    return done.stdout.decode("utf-8", "replace")


def _probe(path: Path, *arguments: str) -> dict:
    return json.loads(_run(["ffprobe", "-v", "error", *ONLY_FILES, *arguments, "-of", "json", f"file:{path}"], PROBE_SECONDS))


def probe(path: Path) -> Source:
    """Accepts only audio in a container and codec on the list."""
    with files.open_file(path):  # a regular file
        pass
    found = _probe(path, *ONLY_CONTAINERS, "-show_entries", "format=format_name:stream=codec_type,codec_name")
    name = found.get("format", {}).get("format_name")
    codecs = [stream.get("codec_name", "") for stream in found.get("streams", []) if stream.get("codec_type") == "audio"]
    if name not in CONTAINERS or not codecs or not re.fullmatch(CONTAINERS[name][1], codecs[0]):
        raise AudioError(f"not on the list: container {name}, codec {codecs[0] if codecs else 'none'}")
    return Source(path, CONTAINERS[name][0])


def measure(source: Source, most: float) -> float:
    """The length in seconds, found by decoding. ffprobe only estimates it for some MP3 files. Stops at most seconds."""
    printed = _run([
        "ffmpeg", "-nostdin", "-v", "error", *source.arguments(), "-map", "0:a:0", "-t", f"{most:.3f}",
        "-progress", "pipe:1", "-f", "null", "-",
    ], RUN_SECONDS)
    times = re.findall(r"^out_time_us=(\d+)$", printed, re.MULTILINE)
    if not times:
        raise AudioError("no audio could be decoded")
    return int(times[-1]) / 1_000_000


def length_of(path: Path) -> float:
    """The length of a file that was rendered here, from its header."""
    return float(_probe(path, "-show_entries", "format=duration")["format"]["duration"])


def render_command(
    show: Source, start: float | None, end: float | None, intro: Source | None, outro: Source | None,
    mixcloud: Output, archive: Output | None = None,
) -> list[str]:
    """One pass for both versions. Only the version for Mixcloud gets the jingles."""
    steps = []
    if start is not None or end is not None:
        limits = [f"{name}={value:.3f}" for name, value in (("start", start), ("end", end)) if value is not None]
        steps = [f"atrim={':'.join(limits)}", "asetpts=PTS-STARTPTS"]
    show_steps = ",".join([*steps, SAME_FORM])
    jingles = [jingle for jingle in (intro, outro) if jingle]
    graph, outputs = [], [("[mixcloud]", mixcloud)]
    main = "[show]" if jingles else "[mixcloud]"
    if archive:
        graph.append(f"[0:a:0]{show_steps},asplit=2[archive]{main}")
        outputs.append(("[archive]", archive))
    else:
        graph.append(f"[0:a:0]{show_steps}{main}")
    if jingles:
        labels = [main]
        for index, jingle in enumerate(jingles, 1):
            graph.append(f"[{index}:a:0]{SAME_FORM}[jingle{index}]")
            labels.insert(0 if jingle is intro else len(labels), f"[jingle{index}]")
        graph.append(f"{''.join(labels)}concat=n={len(labels)}:v=0:a=1[mixcloud]")
    command = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
    for source in (show, *jingles):
        command += source.arguments()
    command += ["-filter_complex", ";".join(graph)]
    for label, output in outputs:
        encoder, container, _ = ENCODERS[output.format.codec]
        bitrate = [] if output.format.kbits is None else ["-b:a", f"{output.format.kbits}k"]
        command += [
            "-map", label, "-c:a", encoder, *bitrate, "-map_metadata", "-1", "-map_chapters", "-1", "-f", container, f"file:{output.path}",
        ]
    return command


def render(
    show: Source, start: float | None, end: float | None, intro: Source | None, outro: Source | None,
    mixcloud: Output, archive: Output | None = None,
) -> tuple[Path, Path | None]:
    """Returns the files for Mixcloud and for the archive. They are the same file if the versions do not differ."""
    if archive and not (intro or outro) and archive.format == mixcloud.format:
        return render(show, start, end, None, None, mixcloud)[0], mixcloud.path
    outputs = [mixcloud, *([archive] if archive else [])]
    for output in outputs:
        files.remove(output.path)
    _run(render_command(show, start, end, intro, outro, mixcloud, archive), RUN_SECONDS)
    return mixcloud.path, archive and archive.path


def _is_label(label: str) -> bool:
    try:
        label.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return bool(label) and not records.CONTROL.search(label)


def jingles(folder: Path) -> dict[str, Path]:
    """The jingles that can be used, by label. The label is the file name without the ending. Links are left out."""
    found = {}
    for name in sorted(os.listdir(folder)):
        label, _, name_ending = name.rpartition(".")
        if name.startswith(("_", ".")) or name_ending.lower() not in JINGLE_ENDINGS or not _is_label(label):
            continue
        entry = os.lstat(folder / name)
        if stat.S_ISREG(entry.st_mode) and entry.st_size <= MAX_JINGLE:
            found.setdefault(label, folder / name)
    return found


def jingle(folder: Path | None, label: str) -> Source | None:
    """Finds a jingle by its label."""
    path = jingles(folder).get(label) if folder else None
    return path and probe(path)
