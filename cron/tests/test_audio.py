"""Rendering, without a run around it."""

import shutil

import pytest
from conftest import seconds_of, tones_in
from publisher import audio
from publisher.settings import AudioFormat

MP3, FLAC, AAC = AudioFormat("mp3", 320), AudioFormat("flac", None), AudioFormat("aac", 256)


@pytest.mark.parametrize("name", ["wav", "mp3", "vbr"])
def test_cuts_land_within_0_2_seconds(sounds, tmp_path, name):
    source = audio.probe(getattr(sounds, name))
    path, _ = audio.render(source, 4.321, 51.5, None, None, audio.Output(tmp_path / "out.mp3", MP3))
    assert tones_in(path) == pytest.approx([5.679, 40.679], abs=0.2)
    assert seconds_of(path) == pytest.approx(47.179, abs=0.2)


def test_the_length_of_a_variable_bitrate_is_measured(sounds):
    assert abs(seconds_of(sounds.uneven) - 60) > 3  # the estimate of ffprobe
    assert audio.measure(audio.probe(sounds.uneven), 1000) == pytest.approx(60, abs=0.1)
    assert audio.measure(audio.probe(sounds.uneven), 20) == pytest.approx(20, abs=0.1)


def test_only_the_mixcloud_version_has_jingles(sounds, tmp_path):
    show, intro, outro = (audio.probe(path) for path in (sounds.mp3, sounds.tone("intro.wav", 4), sounds.tone("outro.mp3", 3)))
    outputs = audio.Output(tmp_path / "mixcloud.mp3", MP3), audio.Output(tmp_path / "archive.m4a", AAC)
    mixcloud, archive = audio.render(show, 5, 50, intro, outro, *outputs)
    assert seconds_of(mixcloud) == pytest.approx(52, abs=0.3) and tones_in(mixcloud) == pytest.approx([9, 44], abs=0.2)
    assert seconds_of(archive) == pytest.approx(45, abs=0.2) and tones_in(archive) == pytest.approx([5, 40], abs=0.2)


@pytest.mark.parametrize(("has_intro", "start"), [(True, 14), (False, 10)])
def test_one_jingle(sounds, tmp_path, has_intro, start):
    show, jingle = audio.probe(sounds.mp3), audio.probe(sounds.tone("intro.wav", 4))
    path, _ = audio.render(show, None, None, *((jingle, None) if has_intro else (None, jingle)), audio.Output(tmp_path / "out.mp3", MP3))
    assert seconds_of(path) == pytest.approx(64, abs=0.3) and tones_in(path)[0] == pytest.approx(start, abs=0.2)


def test_equal_versions_are_rendered_once(sounds, tmp_path):
    show = audio.probe(sounds.mp3)
    first, second = audio.render(show, 5, None, None, None, audio.Output(tmp_path / "a.mp3", MP3), audio.Output(tmp_path / "b.mp3", MP3))
    assert first == second and not (tmp_path / "b.mp3").exists()
    first, second = audio.render(show, 5, None, None, None, audio.Output(tmp_path / "a.mp3", MP3), audio.Output(tmp_path / "b.flac", FLAC))
    assert first != second and audio.probe(second).container == "flac"


def test_the_command(sounds, tmp_path):
    show = audio.probe(sounds.mp3)
    command = audio.render_command(show, 5, 50, None, None, audio.Output(tmp_path / "a.mp3", MP3))
    assert command[:command.index("-i") + 1] == ["ffmpeg", "-nostdin", "-v", "error", "-y", "-protocol_whitelist", "file", "-f", "mp3", "-i"]
    assert command[command.index("-b:a") + 1] == "320k"


def test_a_playlist_is_refused_before_it_is_read(tmp_path):
    playlist = tmp_path / "show.mp3"
    playlist.write_text("ffconcat version 1.0\nfile missing.mp3\n")
    with pytest.raises(audio.AudioError, match="not on whitelist") as problem:
        audio.probe(playlist)
    assert "missing" not in str(problem.value)


def test_names_cannot_become_options_or_addresses(sounds, tmp_path):
    for name in ("-i.mp3", "a:b.mp3", "%03d.mp3", "a;b'c.mp3"):
        shutil.copy(sounds.mp3, tmp_path / name)
        assert audio.measure(audio.probe(tmp_path / name), 100) == pytest.approx(60, abs=0.1)


def test_a_program_that_takes_too_long_is_stopped(sounds, monkeypatch):
    monkeypatch.setattr(audio, "RUN_SECONDS", 0.001)
    with pytest.raises(audio.AudioError, match="longer"):
        audio.measure(audio.probe(sounds.mp3), 100)
