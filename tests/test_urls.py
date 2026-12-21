"""Tests for generic YouTube playlist, video, and artist/channel URL classification and CLI."""

import json
import subprocess

import pytest

from music_magnet.catalog import CatalogSyncRunner
from music_magnet.cli import main as cli_main
from music_magnet.config import SyncConfig
from music_magnet.metadata_providers import ExternalCatalog, ExternalMetadataProvider
from music_magnet.youtube import YouTubeClient, classify_youtube_url


def test_classify_youtube_url_playlists_and_channels():
    assert classify_youtube_url("https://www.youtube.com/playlist?list=PL12345") == (
        "playlist",
        "https://www.youtube.com/playlist?list=PL12345",
    )
    assert classify_youtube_url("https://music.youtube.com/playlist?list=OLAK5uy_abc") == (
        "playlist",
        "https://www.youtube.com/playlist?list=OLAK5uy_abc",
    )
    assert classify_youtube_url("https://www.youtube.com/watch?v=xyz&list=PL999&index=2") == (
        "playlist",
        "https://www.youtube.com/playlist?list=PL999",
    )
    assert classify_youtube_url("https://www.youtube.com/@SomeArtist/releases") == (
        "channel",
        "https://www.youtube.com/@SomeArtist",
    )
    assert classify_youtube_url("https://music.youtube.com/channel/UCabc123/featured") == (
        "channel",
        "https://www.youtube.com/channel/UCabc123",
    )
    assert classify_youtube_url("youtube.com/c/CustomArtist/playlists") == (
        "channel",
        "https://youtube.com/c/CustomArtist",
    )
    assert classify_youtube_url("https://www.youtube.com/watch?v=abc123XYZ") == (
        "video",
        "https://www.youtube.com/watch?v=abc123XYZ",
    )
    assert classify_youtube_url("https://youtu.be/abc123XYZ?si=foo") == (
        "video",
        "https://www.youtube.com/watch?v=abc123XYZ",
    )
    assert classify_youtube_url("https://www.youtube.com/shorts/short99") == (
        "video",
        "https://www.youtube.com/shorts/short99",
    )


def test_fetch_channel_tabs_for_playlist_and_channel(monkeypatch):
    def fake_run(self, args, allow_failure=False):
        url = args[-1]
        payload = {}
        if "list=PL_MIX" in url:
            payload = {
                "id": "PL_MIX",
                "title": "Roadtrip Mix",
                "entries": [
                    {"id": "v1", "title": "Song One", "channel": "Artist A"},
                    {"id": "v2", "title": "Song Two", "channel": "Artist B"},
                ],
            }
        elif url.endswith("/releases"):
            payload = {
                "channel": "SomeArtist - Topic",
                "entries": [{"id": "OLAK_1", "title": "Album One"}],
            }
        elif url.endswith("/playlists"):
            payload = {
                "channel": "SomeArtist",
                "entries": [
                    {"id": "OLAK_1", "title": "Album One"},
                    {"id": "PL_EXTRA", "title": "Live Sessions"},
                ],
            }
        elif url.endswith("/videos"):
            payload = {"channel": "SomeArtist", "entries": [{"id": "vid_99", "title": "Live Clip"}]}
        elif url.endswith("/shorts"):
            payload = {"channel": "SomeArtist", "entries": []}
        elif "list=OLAK_1" in url:
            payload = {"id": "OLAK_1", "title": "Album One", "entries": [{"id": "t1", "title": "Track 1"}]}
        elif "list=PL_EXTRA" in url:
            payload = {"id": "PL_EXTRA", "title": "Live Sessions", "entries": [{"id": "t2", "title": "Track 2"}]}

        return subprocess.CompletedProcess(args=args, returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(YouTubeClient, "_run_ytdlp", fake_run)

    # Playlist URL
    cfg_pl = SyncConfig(channel_url="https://www.youtube.com/playlist?list=PL_MIX")
    yt_pl = YouTubeClient(cfg_pl)
    data_pl = yt_pl.fetch_channel_tabs()
    assert data_pl["source_type"] == "playlist"
    assert data_pl["detected_artist"] == "Various Artists"
    assert data_pl["source_title"] == "Roadtrip Mix"
    assert len(data_pl["releases"]) == 1
    assert len(data_pl["videos"]) == 2

    # Channel / artist home page URL (deduplicates OLAK_1 across /releases and /playlists)
    cfg_ch = SyncConfig(channel_url="https://www.youtube.com/@SomeArtist")
    yt_ch = YouTubeClient(cfg_ch)
    data_ch = yt_ch.fetch_channel_tabs()
    assert data_ch["source_type"] == "channel"
    assert data_ch["detected_artist"] == "SomeArtist"
    assert [r["id"] for r in data_ch["releases"]] == ["OLAK_1", "PL_EXTRA"]

    # Single video URL
    def fake_run_video(self, args, allow_failure=False):
        payload = {"id": "solo1", "title": "Solo Track", "duration": 210, "channel": "Solo Artist - Topic"}
        return subprocess.CompletedProcess(args=args, returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(YouTubeClient, "_run_ytdlp", fake_run_video)
    cfg_vid = SyncConfig(channel_url="https://www.youtube.com/watch?v=solo1")
    yt_vid = YouTubeClient(cfg_vid)
    data_vid = yt_vid.fetch_channel_tabs()
    assert data_vid["source_type"] == "video"
    assert data_vid["detected_artist"] == "Solo Artist"
    assert [v["id"] for v in data_vid["videos"]] == ["solo1"]


def test_cli_requires_url():
    with pytest.raises(SystemExit) as exc:
        cli_main([])
    assert exc.value.code == 2


def test_youtube_client_includes_js_runtime_args():
    cfg = SyncConfig(channel_url="https://www.youtube.com/watch?v=solo1")
    yt = YouTubeClient(cfg)
    auth = yt._auth_args()
    if yt.js_runtimes:
        assert "--js-runtimes" in auth


def test_auto_artist_and_auto_output_dir_resolution(tmp_path):
    cfg = SyncConfig(
        channel_url="https://www.youtube.com/@CoolBand",
        output_dir=tmp_path,
        artist_name="",
        auto_output_dir=True,
        auto_artist_name=True,
        dry_run=True,
    )

    class StubYT:
        session = None

        def fetch_channel_tabs(self):
            return {
                "source_type": "channel",
                "channel_url": "https://www.youtube.com/@CoolBand",
                "detected_artist": "Cool Band",
                "source_title": "Cool Band",
                "releases": [],
                "videos": [{"id": "v1", "title": "Intro"}],
                "shorts": [],
                "liked_ids": None,
            }

    ext = ExternalMetadataProvider(cfg)
    ext.catalog = ExternalCatalog()
    ext.load_or_refresh = lambda force_refresh=False: ext.catalog  # type: ignore[method-assign]

    res = CatalogSyncRunner(cfg, StubYT(), ext).run()  # type: ignore[arg-type]
    assert cfg.artist_name == "Cool Band"
    assert cfg.output_dir == tmp_path / "Cool Band"
    assert res["singles"] == 1


def test_playlist_folder_layout_no_duplicate_releases_and_artist_override(tmp_path):
    from music_magnet.catalog import build_sync_plan

    playlist_data = {
        "source_type": "playlist",
        "channel_url": "https://www.youtube.com/playlist?list=PL_DND",
        "detected_artist": "CR Productions - Connor Ragas",
        "source_title": "The Lost Mines of Phandelver Soundtrack",
        "releases": [
            {
                "id": "PL_DND",
                "title": "The Lost Mines of Phandelver Soundtrack",
                "entries": [
                    {"id": "t1", "title": "1. Heroes on the Road", "duration": 180},
                    {"id": "t2", "title": "2. Goblin Ambush", "duration": 160},
                ],
            }
        ],
        "videos": [
            {"id": "t1", "title": "1. Heroes on the Road", "duration": 180},
        ],
        "shorts": [],
        "liked_ids": None,
    }

    class StubYT:
        session = None

        def fetch_channel_tabs(self):
            return playlist_data

    # 1. Playlist with no artist override -> <Base>\<Playlist>\01 - Heroes on the Road.mp3 (no Releases/<Playlist>!)
    cfg1 = SyncConfig(
        channel_url="https://www.youtube.com/playlist?list=PL_DND",
        output_dir=tmp_path,
        artist_name="",
        auto_output_dir=True,
        auto_artist_name=True,
        dry_run=True,
    )
    ext1 = ExternalMetadataProvider(cfg1)
    ext1.catalog = ExternalCatalog()
    ext1.load_or_refresh = lambda force_refresh=False: ext1.catalog  # type: ignore[method-assign]
    CatalogSyncRunner(cfg1, StubYT(), ext1).run()  # type: ignore[arg-type]
    assert cfg1.output_dir == tmp_path / "The Lost Mines of Phandelver Soundtrack"

    plan1 = build_sync_plan(cfg1, playlist_data, ext1)
    assert plan1.albums[0].album_dir == tmp_path / "The Lost Mines of Phandelver Soundtrack"
    assert plan1.albums[0].tracks[0].mp3_path == (
        tmp_path / "The Lost Mines of Phandelver Soundtrack" / "01 - Heroes on the Road.mp3"
    )

    # 2. Playlist with Artist Override -> <Base>\Connor Ragas\<Playlist>\01 - Heroes on the Road.mp3
    cfg2 = SyncConfig(
        channel_url="https://www.youtube.com/playlist?list=PL_DND",
        output_dir=tmp_path,
        artist_name="Connor Ragas",
        auto_output_dir=True,
        auto_artist_name=False,
        dry_run=True,
    )
    ext2 = ExternalMetadataProvider(cfg2)
    ext2.catalog = ExternalCatalog()
    ext2.load_or_refresh = lambda force_refresh=False: ext2.catalog  # type: ignore[method-assign]
    CatalogSyncRunner(cfg2, StubYT(), ext2).run()  # type: ignore[arg-type]
    assert cfg2.output_dir == tmp_path / "Connor Ragas" / "The Lost Mines of Phandelver Soundtrack"

    # 3. Does not duplicate if output_dir already ends in the playlist name
    existing_target = tmp_path / "The Lost Mines of Phandelver Soundtrack"
    cfg3 = SyncConfig(
        channel_url="https://www.youtube.com/playlist?list=PL_DND",
        output_dir=existing_target,
        artist_name="",
        auto_output_dir=True,
        auto_artist_name=True,
        dry_run=True,
    )
    ext3 = ExternalMetadataProvider(cfg3)
    ext3.catalog = ExternalCatalog()
    ext3.load_or_refresh = lambda force_refresh=False: ext3.catalog  # type: ignore[method-assign]
    CatalogSyncRunner(cfg3, StubYT(), ext3).run()  # type: ignore[arg-type]
    assert cfg3.output_dir == existing_target
