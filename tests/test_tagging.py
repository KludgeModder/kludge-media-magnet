"""Unit tests for engagement ratings calculation and ID3v2.3 MP3 tagging."""

import subprocess
from io import BytesIO

import pytest
from mutagen.id3 import ID3, PictureType
from PIL import Image

from promptgenix_archiver.lyrics import LyricsResult
from promptgenix_archiver.tagging import POPM_EMAIL, compute_ratings, tag_mp3
from promptgenix_archiver.youtube import YouTubeError, find_ffmpeg_exe


def test_compute_ratings():
    zero = compute_ratings(0, 0)
    assert zero["popm_rating"] == 0
    assert zero["like_ratio"] == 0.0
    assert zero["content_rating"] == "Unknown"

    r = compute_ratings(view_count=50000, like_count=1500, user_liked=True, explicit_flag="notExplicit")
    assert r["like_ratio"] == 0.03
    assert r["popm_rating"] == 128
    assert r["user_liked"] is True
    assert r["content_rating"] == "Clean"

    high = compute_ratings(view_count=100, like_count=15, explicit_flag="explicit")
    assert high["popm_rating"] == 255
    assert high["content_rating"] == "Explicit"


def _make_tiny_jpg(path, color):
    img = Image.new("RGB", (64, 64), color=color)
    buf = BytesIO()
    img.save(buf, format="JPEG")
    path.write_bytes(buf.getvalue())


def test_tag_mp3_roundtrip(tmp_path):
    try:
        ffmpeg = find_ffmpeg_exe()
    except YouTubeError:
        pytest.skip("ffmpeg not available")

    mp3_path = tmp_path / "test.mp3"
    subprocess.run(
        [
            ffmpeg, "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
            "-t", "0.2", "-q:a", "9", str(mp3_path),
        ],
        check=True,
        capture_output=True,
    )

    song_art = tmp_path / "song.jpg"
    album_art = tmp_path / "cover.jpg"
    _make_tiny_jpg(song_art, (200, 30, 30))
    _make_tiny_jpg(album_art, (30, 30, 200))

    lyrics = LyricsResult(
        plain_text="Line one\nLine two",
        synced_lrc="[00:01.00] Line one\n[00:03.00] Line two",
        synced_lines=[(1000, "Line one"), (3000, "Line two")],
        source="youtube_auto_captions",
    )

    meta = {
        "title": "The Price of Nothing",
        "artist": "Promptgenix",
        "album_artist": "Promptgenix",
        "album": "Digital Delta: volume seven",
        "track_number": 1,
        "track_count": 10,
        "disc_number": 1,
        "disc_count": 1,
        "release_date": "2026-10-23",
        "upload_date": "2026-10-13",
        "genre": "Blues",
        "youtube_id": "LU8Vope15oo",
        "youtube_url": "https://www.youtube.com/watch?v=LU8Vope15oo",
        "youtube_playlist_id": "OLAK5uy_test",
        "channel_url": "https://www.youtube.com/channel/UCVohDTn3JHRDlM3YDPCDm_Q",
        "identifiers": {
            "isrc": "QZMEN2611580",
            "upc": "825353754277",
            "mb_recording_id": "rec-123",
            "itunes_track_id": "999",
            "deezer_track_id": "888",
        },
        "ratings": compute_ratings(50000, 1500, user_liked=True, explicit_flag="notExplicit"),
    }

    tag_mp3(mp3_path, meta, song_art_path=song_art, album_art_path=album_art, lyrics=lyrics)

    tags = ID3(str(mp3_path))
    assert str(tags["TIT2"]) == "The Price of Nothing"
    assert str(tags["TALB"]) == "Digital Delta: volume seven"
    assert str(tags["TRCK"]) == "1/10"
    assert str(tags["TSRC"]) == "QZMEN2611580"
    popm = tags.getall("POPM")[0]
    assert popm.email == POPM_EMAIL
    assert popm.rating == 128
    assert popm.count == 50000

    uslt = tags.getall("USLT")[0]
    assert "Line one" in uslt.text
    sylt = tags.getall("SYLT")[0]
    assert sylt.text == [("Line one", 1000), ("Line two", 3000)]

    apics = tags.getall("APIC")
    assert len(apics) == 2
    assert {a.type for a in apics} == {PictureType.COVER_FRONT, PictureType.MEDIA}

    txxx = {f.desc: f.text[0] for f in tags.getall("TXXX")}
    assert txxx["YOUTUBE_ID"] == "LU8Vope15oo"
    assert txxx["UPC"] == "825353754277"
    assert txxx["USER_LIKED"] == "True"
    assert txxx["LYRICS_SOURCE"] == "youtube_auto_captions"

