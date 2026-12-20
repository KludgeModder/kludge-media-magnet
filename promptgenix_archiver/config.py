"""Configuration defaults and runtime options for YouTube Music & Channel Archiver."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CHANNEL_URL = "https://www.youtube.com/channel/UCVohDTn3JHRDlM3YDPCDm_Q"
DEFAULT_OUTPUT_DIR = Path(r"D:\promptgenix")
DEFAULT_ARTIST_NAME = "Promptgenix"


@dataclass(slots=True)
class SyncConfig:
    """Configuration controlling channel/playlist discovery, download, enrichment, and output."""

    channel_url: str = DEFAULT_CHANNEL_URL
    output_dir: Path = DEFAULT_OUTPUT_DIR
    artist_name: str = DEFAULT_ARTIST_NAME
    auto_output_dir: bool = False
    auto_artist_name: bool = False
    audio_bitrate: str = "320K"
    cookies_from_browser: str | None = None
    cookies_file: Path | None = None
    download_releases: bool = True
    download_singles: bool = True
    download_videos: bool = True
    download_shorts: bool = True
    extract_shorts_audio: bool = False
    assign_external_albums: bool = True
    refresh_metadata: bool = False
    refresh_external_db: bool = False
    force_redownload: bool = False
    dry_run: bool = False
    limit: int | None = None
    external_cache_ttl_hours: int = 24
    musicbrainz_user_agent: str = "PromptgenixArchiver/0.2.0 (https://github.com/KludgeModder/kludge-music-magnet)"
    extra_ytdlp_args: list[str] = field(default_factory=list)

    @property
    def releases_dir(self) -> Path:
        return self.output_dir / "Releases"

    @property
    def singles_dir(self) -> Path:
        return self.output_dir / "Singles"

    @property
    def videos_dir(self) -> Path:
        return self.output_dir / "Videos"

    @property
    def shorts_dir(self) -> Path:
        return self.output_dir / "Shorts"

    @property
    def cache_dir(self) -> Path:
        return self.output_dir / ".cache"

    @property
    def catalog_json_path(self) -> Path:
        return self.output_dir / "catalog.json"

    @property
    def catalog_csv_path(self) -> Path:
        return self.output_dir / "catalog.csv"

    @property
    def has_auth_cookies(self) -> bool:
        return bool(self.cookies_from_browser or self.cookies_file)

