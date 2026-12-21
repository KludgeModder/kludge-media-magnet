"""Unit tests for AIMP player discovery, M3U8 playlist export, and CLI dispatch."""

from pathlib import Path

import pytest

from media_magnet.aimp import AIMPError, aimp_control, export_m3u8_playlists, find_aimp_exe, send_to_aimp


def test_find_aimp_exe_custom_path(tmp_path):
    fake_exe = tmp_path / "AIMP.exe"
    fake_exe.write_bytes(b"MZ")
    assert find_aimp_exe(fake_exe) == fake_exe


def test_export_m3u8_playlists_creates_album_and_master_playlists(tmp_path):
    alb_dir = tmp_path / "Releases" / "Night Sessions"
    alb_dir.mkdir(parents=True)
    mp3_1 = alb_dir / "01 - Track One.mp3"
    mp3_2 = alb_dir / "02 - Track Two.mp3"
    mp3_1.write_bytes(b"ID3")
    mp3_2.write_bytes(b"ID3")

    payload = {
        "artist": "Sample Artist",
        "releases": [
            {
                "title": "Night Sessions",
                "artist": "Sample Artist",
                "tracks": [
                    {"track_number": 1, "title": "Track One", "youtube_id": "v1", "mp3": str(mp3_1)},
                    {"track_number": 2, "title": "Track Two", "youtube_id": "v2", "mp3": str(mp3_2)},
                ],
            }
        ],
        "items": [
            {
                "kind": "release_track",
                "youtube_id": "v1",
                "title": "Track One",
                "artist": "Sample Artist",
                "duration_sec": 185.2,
                "files": {"mp3": str(mp3_1)},
            },
            {
                "kind": "release_track",
                "youtube_id": "v2",
                "title": "Track Two",
                "artist": "Sample Artist",
                "duration_sec": 210.0,
                "files": {"mp3": str(mp3_2)},
            },
        ],
    }

    written = export_m3u8_playlists(tmp_path, payload)
    names = {p.name for p in written}
    assert "Night Sessions.m3u8" in names
    assert "Sample Artist.m3u8" in names

    alb_text = (alb_dir / "Night Sessions.m3u8").read_text(encoding="utf-8")
    assert "#EXTM3U" in alb_text
    assert "#EXTINF:185,Sample Artist - Track One" in alb_text
    assert "01 - Track One.mp3" in alb_text


def test_send_to_aimp_and_control_switches(tmp_path, monkeypatch):
    fake_exe = tmp_path / "AIMP.exe"
    fake_exe.write_bytes(b"MZ")
    sample_mp3 = tmp_path / "song.mp3"
    sample_mp3.write_bytes(b"ID3")

    launched = []

    def fake_popen(cmd, **kwargs):
        launched.append(cmd)
        return None

    monkeypatch.setattr("media_magnet.aimp.subprocess.Popen", fake_popen)

    res_insert = send_to_aimp([sample_mp3], mode="insert", custom_aimp_path=fake_exe)
    assert res_insert["mode"] == "insert"
    assert launched[-1][:2] == [str(fake_exe), "/INSERT"]

    res_play = send_to_aimp([sample_mp3], mode="add_play", custom_aimp_path=fake_exe)
    assert res_play["mode"] == "add_play"
    assert launched[-1][:2] == [str(fake_exe), "/ADD_PLAY"]

    res_ctrl = aimp_control("play", custom_aimp_path=fake_exe)
    assert res_ctrl["switch"] == "/PLAY"
    assert launched[-1] == [str(fake_exe), "/PLAY"]

    with pytest.raises(AIMPError):
        aimp_control("invalid_action", custom_aimp_path=fake_exe)
