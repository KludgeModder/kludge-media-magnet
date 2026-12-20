"""Tests for generic YouTube playlist and artist/channel URL classification and discovery."""

import json
import subprocess

from promptgenix_archiver.catalog import CatalogSyncRunner
from promptgenix_archiver.config import SyncConfig
from promptgenix_archiver.metadata_providers import ExternalCatalog, ExternalMetadataProvider
from promptgenix_archiver.youtube import YouTubeClient, classify_youtube_url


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
