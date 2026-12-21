"""Unit tests for VLC media player discovery, video-only M3U8 export, and CLI dispatch."""

import pytest

from media_magnet.vlc import VLCError, export_video_m3u8_playlist, find_vlc_exe, get_vlc_skin_path, send_to_vlc


def test_find_vlc_exe_custom_path(tmp_path):
    fake_exe = tmp_path / "vlc.exe"
    fake_exe.write_bytes(b"MZ")
    assert find_vlc_exe(fake_exe) == fake_exe


def test_export_video_m3u8_playlist_includes_only_videos_and_shorts(tmp_path):
    vids = tmp_path / "Videos"
    shorts = tmp_path / "Shorts"
    vids.mkdir()
    shorts.mkdir()
    mp4_1 = vids / "Dungeon Loop [v1].mp4"
    mp4_2 = shorts / "Tavern Short [s1].mp4"
    mp3_1 = tmp_path / "01 - Track One.mp3"
    mp4_1.write_bytes(b"ftypmp42")
    mp4_2.write_bytes(b"ftypmp42")
    mp3_1.write_bytes(b"ID3")

    payload = {
        "items": [
            {"kind": "release_track", "title": "Track One", "files": {"mp3": str(mp3_1)}},
            {"kind": "video", "title": "Dungeon Loop", "duration_sec": 120.4, "files": {"mp4": str(mp4_1)}},
            {"kind": "short", "title": "Tavern Short", "duration_sec": 32.0, "files": {"mp4": str(mp4_2)}},
        ]
    }
    pl = export_video_m3u8_playlist(tmp_path, payload)
    assert pl is not None
    assert pl.name.endswith("- Videos.m3u8")
    text = pl.read_text(encoding="utf-8")
    assert "#EXTM3U" in text
    assert "#EXTINF:120,Dungeon Loop" in text
    assert "Dungeon Loop [v1].mp4" in text
    assert "Tavern Short [s1].mp4" in text
    assert "01 - Track One.mp3" not in text


def test_send_to_vlc_modes(tmp_path, monkeypatch):
    fake_exe = tmp_path / "vlc.exe"
    fake_exe.write_bytes(b"MZ")
    sample_pl = tmp_path / "Archive - Videos.m3u8"
    sample_pl.write_text("#EXTM3U\n", encoding="utf-8")

    launched = []
    monkeypatch.setattr("media_magnet.vlc.subprocess.Popen", lambda cmd, **kw: launched.append(cmd))

    res_play = send_to_vlc([sample_pl], mode="play", custom_vlc_path=fake_exe)
    assert res_play["mode"] == "play"
    assert launched[-1][0] == str(fake_exe)
    assert launched[-1][-1] == str(sample_pl.resolve())
    skin = get_vlc_skin_path()
    assert skin is not None and skin.is_file()
    assert "--intf" in launched[-1] and "skins2" in launched[-1]

    res_enq = send_to_vlc([sample_pl], mode="enqueue", custom_vlc_path=fake_exe)
    assert "--playlist-enqueue" in launched[-1]
    assert res_enq["mode"] == "enqueue"

    res_loop = send_to_vlc([sample_pl], mode="loop", custom_vlc_path=fake_exe)
    assert "--loop" in launched[-1]
    assert res_loop["mode"] == "loop"

    # Missing executable raises VLCError
    monkeypatch.setattr("media_magnet.vlc.find_vlc_exe", lambda custom=None: None)
    with pytest.raises(VLCError):
        send_to_vlc([sample_pl], mode="play")
