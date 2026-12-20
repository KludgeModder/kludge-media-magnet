"""Command-line interface for Promptgenix Archiver."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .catalog import CatalogSyncRunner
from .config import DEFAULT_ARTIST_NAME, DEFAULT_CHANNEL_URL, DEFAULT_OUTPUT_DIR, SyncConfig
from .metadata_providers import ExternalMetadataProvider
from .youtube import YouTubeClient, YouTubeError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="promptgenix-sync",
        description=(
            "Incrementally archive any YouTube playlist or artist/channel home page "
            "(Releases, Playlists, Singles, Videos, Shorts, Artwork, Lyrics, "
            "Engagement Ratings, and External Identifiers). Defaults to Promptgenix."
        ),
    )
    parser.add_argument(
        "url",
        nargs="?",
        default=None,
        help=(
            "YouTube playlist URL or artist/channel home page URL "
            f"(default: {DEFAULT_CHANNEL_URL})"
        ),
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help=(
            f"Local destination folder (default: {DEFAULT_OUTPUT_DIR} for Promptgenix, "
            "or D:\\<Artist/Playlist> for other URLs)"
        ),
    )
    parser.add_argument(
        "--url",
        "--channel-url",
        dest="channel_url",
        default=None,
        help="YouTube playlist or channel URL (alternative to positional url)",
    )
    parser.add_argument(
        "--artist-name",
        default=None,
        help=(
            f"Artist name for external DB lookup & ID3 tags "
            f"(default: {DEFAULT_ARTIST_NAME} for Promptgenix, or auto-detected)"
        ),
    )
    parser.add_argument(
        "--audio-bitrate",
        default="320K",
        help="MP3 encoding quality/bitrate passed to yt-dlp/ffmpeg (default: 320K)",
    )
    parser.add_argument(
        "--cookies-from-browser",
        default=None,
        help="Browser name for yt-dlp cookie extraction (e.g. chrome, edge, firefox, brave)",
    )
    parser.add_argument(
        "--cookies",
        type=Path,
        default=None,
        help="Path to Netscape-format cookies.txt file for YouTube Premium/liked status",
    )
    parser.add_argument("--skip-releases", action="store_true", help="Skip downloading Releases MP3s")
    parser.add_argument("--skip-singles", action="store_true", help="Skip downloading Singles MP3s")
    parser.add_argument("--skip-videos", action="store_true", help="Skip downloading Videos MP4s")
    parser.add_argument("--skip-shorts", action="store_true", help="Skip downloading Shorts MP4s")
    parser.add_argument(
        "--extract-shorts-audio",
        action="store_true",
        help="Also extract MP3 audio from Shorts into Singles/",
    )
    parser.add_argument(
        "--no-external-album-assign",
        action="store_true",
        help="Only use YouTube /releases playlists to group albums (do not assign via external DBs)",
    )
    parser.add_argument(
        "--refresh-metadata",
        action="store_true",
        help="Re-fetch YouTube stats/ratings/lyrics and re-tag existing MP3s without re-downloading audio",
    )
    parser.add_argument(
        "--refresh-external-db",
        action="store_true",
        help="Force fresh queries to iTunes, Deezer, and MusicBrainz instead of using the 24h cache",
    )
    parser.add_argument(
        "--force-redownload",
        action="store_true",
        help="Re-download existing MP3/MP4 media files from scratch",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Process at most N items per run (useful for testing)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Discover catalog and print sync plan counts without downloading files",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable verbose debug logging")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    raw_url = args.url or args.channel_url
    is_default_source = raw_url is None or raw_url.rstrip("/") == DEFAULT_CHANNEL_URL.rstrip("/")
    effective_url = raw_url or DEFAULT_CHANNEL_URL

    if is_default_source:
        output_dir = args.output_dir or DEFAULT_OUTPUT_DIR
        artist_name = args.artist_name or DEFAULT_ARTIST_NAME
        auto_output_dir = False
        auto_artist_name = False
    else:
        auto_artist_name = args.artist_name is None
        artist_name = args.artist_name or ""
        if args.output_dir is not None:
            output_dir = args.output_dir
            auto_output_dir = False
        else:
            output_dir = (
                DEFAULT_OUTPUT_DIR.parent if DEFAULT_OUTPUT_DIR.parent.exists() else Path.cwd()
            )
            auto_output_dir = True

    config = SyncConfig(
        channel_url=effective_url,
        output_dir=output_dir,
        artist_name=artist_name,
        auto_output_dir=auto_output_dir,
        auto_artist_name=auto_artist_name,
        audio_bitrate=args.audio_bitrate,
        cookies_from_browser=args.cookies_from_browser,
        cookies_file=args.cookies,
        download_releases=not args.skip_releases,
        download_singles=not args.skip_singles,
        download_videos=not args.skip_videos,
        download_shorts=not args.skip_shorts,
        extract_shorts_audio=args.extract_shorts_audio,
        assign_external_albums=not args.no_external_album_assign,
        refresh_metadata=args.refresh_metadata,
        refresh_external_db=args.refresh_external_db,
        force_redownload=args.force_redownload,
        dry_run=args.dry_run,
        limit=args.limit,
    )

    try:
        yt = YouTubeClient(config)
        ext = ExternalMetadataProvider(config, session=yt.session)
        runner = CatalogSyncRunner(config, yt, ext, session=yt.session)
        result = runner.run()
    except YouTubeError as exc:
        logging.error("%s", exc)
        return 1
    except KeyboardInterrupt:
        logging.warning("Sync interrupted by user.")
        return 130

    if result.get("dry_run"):
        print(
            f"[Dry Run] Releases: {result['releases']} ({result['release_tracks']} tracks) | "
            f"Singles: {result['singles']} | Videos: {result['videos']} | Shorts: {result['shorts']}"
        )
    else:
        summary = result.get("summary", {})
        print(
            f"Sync complete -> {config.output_dir}\n"
            f"  Releases: {summary.get('releases', 0)} ({summary.get('release_tracks', 0)} tracks)\n"
            f"  Singles:  {summary.get('singles', 0)}\n"
            f"  Videos:   {summary.get('videos', 0)}\n"
            f"  Shorts:   {summary.get('shorts', 0)}\n"
            f"  Errors:   {summary.get('errors', 0)}\n"
            f"  Catalog:  {config.catalog_json_path} & {config.catalog_csv_path}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())

