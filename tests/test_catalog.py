"""Integration tests for catalog planning, deduplication, incremental sync, and single->album migration."""

import csv
import subprocess
from io import BytesIO
from pathlib import Path

import pytest
from mutagen.id3 import ID3
from PIL import Image

from music_magnet.catalog import CatalogSyncRunner, build_sync_plan
from music_magnet.config import SyncConfig
from music_magnet.metadata_providers import ExternalCatalog, ExternalMetadataProvider
from music_magnet.youtube import YouTubeError, find_ffmpeg_exe


class FakeYouTubeClient:
    """In-memory YouTube client creating valid dummy MP3/MP4/JPG files for testing."""

    def __init__(self, channel_data, video_infos):
        self.channel_data = channel_data
        self.video_infos = video_infos
        self.session = None
        self.mp3_downloads = []
        self.mp4_downloads = []
        self.info_fetches = []

    def fetch_channel_tabs(self):
        return self.channel_data

    def fetch_video_info(self, video_id):
        self.info_fetches.append(video_id)
        return self.video_infos[video_id]

    @staticmethod
    def candidate_thumbnail_urls(info):
        return [info.get("thumbnail")] if info.get("thumbnail") else []

    def download_mp3(self, video_id, dest_mp3: Path):
        self.mp3_downloads.append(video_id)
        dest_mp3.parent.mkdir(parents=True, exist_ok=True)
        try:
            ffmpeg = find_ffmpeg_exe()
        except YouTubeError:
            pytest.skip("ffmpeg not available")
        subprocess.run(
            [
                ffmpeg, "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                "-t", "0.2", "-q:a", "9", str(dest_mp3),
            ],
            check=True,
            capture_output=True,
        )
        return dest_mp3

    def download_mp4(self, video_id, dest_mp4: Path):
        self.mp4_downloads.append(video_id)
        dest_mp4.parent.mkdir(parents=True, exist_ok=True)
        dest_mp4.write_bytes(b"ftypmp42dummy")
        return dest_mp4

    def download_image_as_jpg(self, urls, dest_jpg: Path):
        if not urls:
            return False
        dest_jpg.parent.mkdir(parents=True, exist_ok=True)
        img = Image.new("RGB", (64, 64), color=(50, 120, 180))
        buf = BytesIO()
        img.save(buf, format="JPEG")
        dest_jpg.write_bytes(buf.getvalue())
        return True


def _make_ext_provider(config: SyncConfig, ext_catalog: ExternalCatalog) -> ExternalMetadataProvider:
    prov = ExternalMetadataProvider(config)
    prov.catalog = ext_catalog
    prov.load_or_refresh = lambda force_refresh=False: prov.catalog  # type: ignore[method-assign]
    return prov


def test_build_sync_plan_dedup_and_external_assignment(tmp_path):
    cfg = SyncConfig(
        channel_url="https://www.youtube.com/@SampleArtist",
        output_dir=tmp_path,
        artist_name="Sample Artist",
    )
    ext_cat = ExternalCatalog(
        artist_name="Sample Artist",
        artist_ids={"itunes": "1000001", "deezer": "2000002", "musicbrainz": "mb-artist"},
        itunes_albums=[
            {
                "itunes_album_id": "alb1",
                "title": "First Light",
                "release_date": "2026-09-14",
                "track_count": 2,
                "genre": "Blues",
                "artwork_url": "https://example.com/first.jpg",
                "record_type": "album",
            },
            {
                "itunes_album_id": "alb2",
                "title": "Second Wave",
                "release_date": "2026-04-27",
                "track_count": 9,
                "genre": "Blues",
                "artwork_url": "https://example.com/second.jpg",
                "record_type": "album",
            },
        ],
        itunes_tracks=[
            {
                "itunes_track_id": "t1",
                "itunes_album_id": "alb1",
                "title": "Midnight Signal",
                "album": "First Light",
                "track_number": 1,
                "track_count": 2,
                "release_date": "2026-09-14",
                "genre": "Blues",
                "explicit": "notExplicit",
                "duration_sec": 177.0,
            },
            {
                "itunes_track_id": "t2",
                "itunes_album_id": "alb2",
                "title": "Solar Echo",
                "album": "Second Wave",
                "track_number": 1,
                "track_count": 9,
                "release_date": "2026-04-27",
                "genre": "Blues",
                "explicit": "notExplicit",
                "duration_sec": 191.0,
            },
        ],
        deezer_tracks=[
            {
                "deezer_track_id": "dz1",
                "deezer_album_id": "da1",
                "title": "Midnight Signal",
                "album": "First Light",
                "upc": "123456789012",
                "record_type": "album",
                "track_number": 1,
                "track_count": 2,
            }
        ],
        deezer_track_details={"dz1": {"isrc": "USXXX2600001"}},
    )
    ext = _make_ext_provider(cfg, ext_cat)

    channel_data = {
        "channel_url": cfg.channel_url,
        "liked_ids": {"vid_rel_1"},
        "releases": [
            {
                "id": "OLAK_first",
                "title": "First Light",
                "thumbnails": [{"url": "https://example.com/yt_alb.jpg", "width": 1200, "height": 1200}],
                "entries": [
                    {"id": "vid_rel_1", "title": "Midnite Signal", "duration": 177},
                ],
            }
        ],
        "videos": [
            # Fuzzy duplicate of release track "Midnite Signal" -> should NOT become a Single
            {"id": "vid_mv_dup", "title": "Midnight Signal", "duration": 177},
            # Not in YouTube /releases, but matched externally to multi-track album "Second Wave"
            {"id": "vid_ext_alb", "title": "SOLAR ECHO | Music Video", "duration": 191},
            # Missing album assignment everywhere -> organized under Singles/
            {"id": "vid_single", "title": "Drifting Stars", "duration": 259},
        ],
        "shorts": [
            {"id": "short_1", "title": "〔Moonlight Jam〕 sample artist", "duration": 35},
        ],
    }

    plan = build_sync_plan(cfg, channel_data, ext)
    album_titles = {a.title for a in plan.albums}
    assert album_titles == {"First Light", "Second Wave"}

    first_alb = next(a for a in plan.albums if a.title == "First Light")
    assert first_alb.tracks[0].title == "Midnight Signal"  # canonical spelling
    assert first_alb.tracks[0].ext_meta["isrc"] == "USXXX2600001"

    assert [s.youtube_id for s in plan.singles] == ["vid_single"]
    assert len(plan.videos) == 3
    assert len(plan.shorts) == 1
    assert plan.shorts[0].title == "Moonlight Jam sample artist"


def test_incremental_sync_and_single_to_album_migration(tmp_path):
    cfg = SyncConfig(
        channel_url="https://www.youtube.com/@SampleArtist",
        output_dir=tmp_path,
        artist_name="Sample Artist",
    )
    ext_empty = _make_ext_provider(cfg, ExternalCatalog())

    video_infos = {
        "vid_1": {
            "id": "vid_1",
            "title": "Drifting Stars",
            "upload_date": "20261110",
            "duration": 259,
            "view_count": 1000,
            "like_count": 30,
            "categories": ["Music"],
            "thumbnail": "https://example.com/thumb1.jpg",
            "description": "Test song",
            "subtitles": {},
            "automatic_captions": {},
        },
        "short_1": {
            "id": "short_1",
            "title": "Short Clip",
            "upload_date": "20261109",
            "duration": 30,
            "view_count": 500,
            "like_count": 20,
            "thumbnail": "https://example.com/thumb_s1.jpg",
            "subtitles": {},
            "automatic_captions": {},
        },
    }

    channel_run1 = {
        "channel_url": cfg.channel_url,
        "liked_ids": {"vid_1"},
        "releases": [],
        "videos": [{"id": "vid_1", "title": "Drifting Stars", "duration": 259}],
        "shorts": [{"id": "short_1", "title": "Short Clip", "duration": 30}],
    }
    yt = FakeYouTubeClient(channel_run1, video_infos)
    runner = CatalogSyncRunner(cfg, yt, ext_empty)
    res1 = runner.run()

    assert res1["summary"]["singles"] == 1
    assert res1["summary"]["videos"] == 1
    assert res1["summary"]["shorts"] == 1
    single_mp3 = cfg.singles_dir / "Drifting Stars.mp3"
    assert single_mp3.exists()
    assert (cfg.singles_dir / "Drifting Stars.jpg").exists()
    assert cfg.catalog_json_path.exists()
    assert cfg.catalog_csv_path.exists()
    with cfg.catalog_csv_path.open("r", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 3

    # Run 2: Incremental run with no changes should NOT re-download MP3/MP4 or re-fetch video info
    yt.mp3_downloads.clear()
    yt.mp4_downloads.clear()
    yt.info_fetches.clear()
    runner.run()
    assert yt.mp3_downloads == []
    assert yt.mp4_downloads == []
    assert yt.info_fetches == []

    # Run 3: Artist adds Drifting Stars to a new Release album on YouTube -> migrates cleanly!
    channel_run3 = {
        "channel_url": cfg.channel_url,
        "liked_ids": {"vid_1"},
        "releases": [
            {
                "id": "OLAK_new",
                "title": "Night Sessions: Volume Two",
                "thumbnails": [{"url": "https://example.com/cover2.jpg", "width": 1200, "height": 1200}],
                "entries": [{"id": "vid_1", "title": "Drifting Stars", "duration": 259}],
            }
        ],
        "videos": [{"id": "vid_1", "title": "Drifting Stars", "duration": 259}],
        "shorts": [{"id": "short_1", "title": "Short Clip", "duration": 30}],
    }
    yt.channel_data = channel_run3
    res3 = runner.run()

    migrated_mp3 = cfg.releases_dir / "Night Sessions - Volume Two" / "01 - Drifting Stars.mp3"
    assert migrated_mp3.exists()
    assert not single_mp3.exists()
    assert yt.mp3_downloads == []  # migrated without re-downloading!
    assert res3["summary"]["releases"] == 1
    assert res3["summary"]["singles"] == 0

    tags = ID3(str(migrated_mp3))
    assert str(tags["TALB"]) == "Night Sessions: Volume Two"
    assert str(tags["TRCK"]) == "1/1"


def test_per_item_error_does_not_abort_catalog(tmp_path):
    cfg = SyncConfig(
        channel_url="https://www.youtube.com/@SampleArtist",
        output_dir=tmp_path,
        artist_name="Sample Artist",
        download_videos=False,
        download_shorts=False,
    )
    ext_empty = _make_ext_provider(cfg, ExternalCatalog())

    channel_data = {
        "channel_url": cfg.channel_url,
        "liked_ids": None,
        "releases": [],
        "videos": [
            {"id": "bad_vid", "title": "Broken Track", "duration": 100},
            {"id": "good_vid", "title": "Working Track", "duration": 120},
        ],
        "shorts": [],
    }
    video_infos = {
        "good_vid": {
            "id": "good_vid",
            "title": "Working Track",
            "upload_date": "20261110",
            "duration": 120,
            "view_count": 100,
            "like_count": 5,
            "subtitles": {},
            "automatic_captions": {},
        }
    }

    class FlakyYouTubeClient(FakeYouTubeClient):
        def download_mp3(self, video_id, dest_mp3: Path):
            if video_id == "bad_vid":
                raise RuntimeError("Simulated stream failure")
            return super().download_mp3(video_id, dest_mp3)

    yt = FlakyYouTubeClient(channel_data, video_infos)
    res = CatalogSyncRunner(cfg, yt, ext_empty).run()

    assert res["summary"]["singles"] == 1
    assert res["summary"]["errors"] == 1
    assert res["errors"][0]["youtube_id"] == "bad_vid"
    assert (cfg.singles_dir / "Working Track.mp3").exists()


