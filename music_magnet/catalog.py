"""Catalog planning, deduplication, incremental sync, migration, and manifest export."""

from __future__ import annotations

import csv
import logging
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import requests

from .aimp import export_m3u8_playlists
from .config import SyncConfig
from .lyrics import LyricsResult, parse_lrc, resolve_lyrics
from .metadata_providers import ExternalMetadataProvider
from .tagging import compute_ratings, tag_mp3
from .utils import (
    atomic_write_json,
    clean_track_title,
    format_release_date,
    normalize_title,
    read_json,
    sanitize_filename,
    title_similarity,
)
from .vlc import export_video_m3u8_playlist
from .youtube import YouTubeClient

logger = logging.getLogger("music_magnet")


@dataclass(slots=True)
class PlannedTrack:
    """Represents a planned MP3 track in Releases/<Album>/ or Singles/."""

    youtube_id: str
    raw_title: str
    title: str
    kind: str  # "release_track" | "single"
    album: str
    album_dir: Path
    track_number: int | None = None
    track_count: int | None = None
    disc_number: int | None = None
    disc_count: int | None = None
    playlist_id: str | None = None
    playlist_url: str | None = None
    duration_sec: float | None = None
    ext_meta: dict[str, Any] = field(default_factory=dict)
    album_art_path: Path | None = None
    base_name: str = ""

    @property
    def mp3_path(self) -> Path:
        return self.album_dir / f"{self.base_name}.mp3"

    @property
    def art_path(self) -> Path:
        return self.album_dir / f"{self.base_name}.jpg"

    @property
    def lrc_path(self) -> Path:
        return self.album_dir / f"{self.base_name}.lrc"

    @property
    def txt_path(self) -> Path:
        return self.album_dir / f"{self.base_name}.txt"

    @property
    def json_path(self) -> Path:
        return self.album_dir / f"{self.base_name}.json"


@dataclass(slots=True)
class PlannedAlbum:
    """Represents an album/release folder under Releases/<Album>/."""

    title: str
    safe_dir_name: str
    album_dir: Path
    playlist_id: str | None = None
    playlist_url: str | None = None
    yt_thumbnails: list[str] = field(default_factory=list)
    ext_meta: dict[str, Any] = field(default_factory=dict)
    tracks: list[PlannedTrack] = field(default_factory=list)

    @property
    def cover_path(self) -> Path:
        return self.album_dir / "cover.jpg"

    @property
    def json_path(self) -> Path:
        return self.album_dir / "album.json"


@dataclass(slots=True)
class PlannedVideo:
    """Represents a video or short under Videos/ or Shorts/."""

    youtube_id: str
    raw_title: str
    title: str
    kind: str  # "video" | "short"
    dest_dir: Path
    duration_sec: float | None = None
    linked_album: str | None = None
    ext_meta: dict[str, Any] = field(default_factory=dict)
    base_name: str = ""

    @property
    def mp4_path(self) -> Path:
        return self.dest_dir / f"{self.base_name}.mp4"

    @property
    def art_path(self) -> Path:
        return self.dest_dir / f"{self.base_name}.jpg"

    @property
    def srt_path(self) -> Path:
        return self.dest_dir / f"{self.base_name}.srt"

    @property
    def txt_path(self) -> Path:
        return self.dest_dir / f"{self.base_name}.txt"

    @property
    def json_path(self) -> Path:
        return self.dest_dir / f"{self.base_name}.json"


@dataclass(slots=True)
class SyncPlan:
    """Complete execution plan built from YouTube channel + external music databases."""

    channel_url: str
    albums: list[PlannedAlbum] = field(default_factory=list)
    singles: list[PlannedTrack] = field(default_factory=list)
    videos: list[PlannedVideo] = field(default_factory=list)
    shorts: list[PlannedVideo] = field(default_factory=list)
    liked_ids: set[str] | None = None


def _assign_unique_basenames_in_dir(items: list[Any], name_fn) -> None:
    """Assign deterministic filenames, appending [youtube_id] only on collisions."""
    counts: dict[str, int] = {}
    proposed: list[str] = []
    for item in items:
        cand = name_fn(item)
        proposed.append(cand)
        key = cand.lower()
        counts[key] = counts.get(key, 0) + 1
    for item, cand in zip(items, proposed):
        if counts[cand.lower()] > 1:
            item.base_name = sanitize_filename(f"{cand} [{item.youtube_id}]", max_length=130)
        else:
            item.base_name = cand


def _strip_leading_track_num(title: str, track_number: int | None) -> str:
    """Strip a redundant leading track number like '1. ' or '01 - ' when prepending '01 - '."""
    if not track_number:
        return title
    m = re.match(r"^\s*0*(\d{1,3})\s*(?:[.)\-–—:])\s+(.+)$", title)
    if m and int(m.group(1)) == int(track_number):
        return m.group(2).strip()
    return title


def _append_segment_if_needed(base: Path, segment: str) -> Path:
    """Append sanitized folder segment unless base already ends with the same folder name."""
    safe = sanitize_filename(segment)
    if not safe or base.name.lower() == safe.lower():
        return base
    return base / safe


def build_sync_plan(
    config: SyncConfig,
    channel_data: dict[str, Any],
    ext_provider: ExternalMetadataProvider,
) -> SyncPlan:
    """Combine YouTube /releases, /videos, /shorts with external metadata into a unified plan."""
    source_type = (channel_data.get("source_type") or "channel").lower()
    plan = SyncPlan(
        channel_url=channel_data.get("channel_url") or config.channel_url,
        liked_ids=channel_data.get("liked_ids"),
    )

    albums_by_norm: dict[str, PlannedAlbum] = {}
    release_video_ids: set[str] = set()
    release_track_titles: list[tuple[str, str]] = []  # (title, album_title)

    # 1. Process all YouTube /releases playlists
    releases_list = channel_data.get("releases") or []
    for pl in releases_list:
        pl_id = pl.get("id")
        raw_album_title = (pl.get("title") or "Untitled Release").strip()
        ext_rel = ext_provider.match_release(raw_album_title)
        album_title = ext_rel.get("canonical_album") or raw_album_title
        safe_album = sanitize_filename(album_title)
        # For a standalone playlist URL, place audio tracks directly in output_dir
        # instead of duplicating <Playlist>\Releases\<Playlist>\
        if source_type == "playlist" and len(releases_list) == 1:
            album_dir = config.output_dir
        else:
            album_dir = config.releases_dir / safe_album

        entries = [e for e in (pl.get("entries") or []) if e.get("id")]
        yt_thumbs = YouTubeClient.candidate_thumbnail_urls(pl)

        album = PlannedAlbum(
            title=album_title,
            safe_dir_name=safe_album,
            album_dir=album_dir,
            playlist_id=pl_id,
            playlist_url=f"https://www.youtube.com/playlist?list={pl_id}" if pl_id else None,
            yt_thumbnails=yt_thumbs,
            ext_meta=ext_rel,
        )

        total_tracks = len(entries) or ext_rel.get("track_count")
        for idx, entry in enumerate(entries, start=1):
            vid = entry["id"]
            raw_t = (entry.get("title") or f"Track {idx}").strip()
            dur = entry.get("duration")
            ext_tr = ext_provider.match_track(
                raw_t, album_hint=album_title, duration_sec=dur, fetch_deezer_isrc=False
            )
            canonical_t = ext_tr.get("canonical_title") or clean_track_title(raw_t)
            track_num = ext_tr.get("track_number") or idx
            track_cnt = ext_tr.get("track_count") or total_tracks

            tr = PlannedTrack(
                youtube_id=vid,
                raw_title=raw_t,
                title=canonical_t,
                kind="release_track",
                album=album_title,
                album_dir=album_dir,
                track_number=int(track_num) if track_num else idx,
                track_count=int(track_cnt) if track_cnt else total_tracks,
                disc_number=ext_tr.get("disc_number") or 1,
                disc_count=ext_tr.get("disc_count") or 1,
                playlist_id=pl_id,
                playlist_url=album.playlist_url,
                duration_sec=dur,
                ext_meta=ext_tr,
                album_art_path=album.cover_path,
            )
            album.tracks.append(tr)
            release_video_ids.add(vid)
            release_track_titles.append((raw_t, album_title))
            if canonical_t != raw_t:
                release_track_titles.append((canonical_t, album_title))

        _assign_unique_basenames_in_dir(
            album.tracks,
            lambda t: sanitize_filename(
                f"{(t.track_number or 0):02d} - {_strip_leading_track_num(t.title, t.track_number)}"
                if t.track_number
                else t.title
            ),
        )
        plan.albums.append(album)
        albums_by_norm[normalize_title(album_title)] = album

    # Helper to check if a video already corresponds to a release track
    def find_matching_release_album(video_title: str) -> str | None:
        for rel_t, rel_alb in release_track_titles:
            if title_similarity(video_title, rel_t) >= 0.88:
                return rel_alb
        return None

    # 2. Process all YouTube /videos
    for entry in channel_data.get("videos") or []:
        vid = entry.get("id")
        if not vid:
            continue
        raw_t = (entry.get("title") or vid).strip()
        clean_t = clean_track_title(raw_t)
        dur = entry.get("duration")

        # Determine if this video belongs to a release track or is a standalone single
        matched_album_title: str | None = None
        if vid in release_video_ids:
            # Find exact album name for linking in video metadata
            for alb in plan.albums:
                if any(t.youtube_id == vid for t in alb.tracks):
                    matched_album_title = alb.title
                    break
            ext_tr = ext_provider.match_track(
                clean_t, album_hint=matched_album_title, duration_sec=dur, fetch_deezer_isrc=False
            )
        else:
            matched_album_title = find_matching_release_album(clean_t)
            if matched_album_title:
                ext_tr = ext_provider.match_track(
                    clean_t, album_hint=matched_album_title, duration_sec=dur, fetch_deezer_isrc=False
                )
            else:
                ext_tr = ext_provider.match_track(clean_t, duration_sec=dur, fetch_deezer_isrc=False)
                if config.assign_external_albums and ext_tr.get("is_album_release") and ext_tr.get("album"):
                    ext_album = str(ext_tr["album"])
                    ext_norm = normalize_title(ext_album)
                    target_alb = albums_by_norm.get(ext_norm)
                    if not target_alb:
                        # Fuzzy check against existing albums
                        for existing_alb in plan.albums:
                            if title_similarity(existing_alb.title, ext_album) >= 0.88:
                                target_alb = existing_alb
                                break
                    if target_alb:
                        matched_album_title = target_alb.title
                        already_in_alb = any(
                            t.youtube_id == vid or title_similarity(t.title, clean_t) >= 0.88
                            for t in target_alb.tracks
                        )
                        if not already_in_alb:
                            tr_num = ext_tr.get("track_number") or (len(target_alb.tracks) + 1)
                            new_tr = PlannedTrack(
                                youtube_id=vid,
                                raw_title=raw_t,
                                title=ext_tr.get("canonical_title") or clean_t,
                                kind="release_track",
                                album=target_alb.title,
                                album_dir=target_alb.album_dir,
                                track_number=int(tr_num),
                                track_count=ext_tr.get("track_count"),
                                disc_number=ext_tr.get("disc_number") or 1,
                                disc_count=ext_tr.get("disc_count") or 1,
                                duration_sec=dur,
                                ext_meta=ext_tr,
                                album_art_path=target_alb.cover_path,
                            )
                            target_alb.tracks.append(new_tr)
                            _assign_unique_basenames_in_dir(
                                target_alb.tracks,
                                lambda t: sanitize_filename(
                                    f"{(t.track_number or 0):02d} - {t.title}" if t.track_number else t.title
                                ),
                            )
                            release_video_ids.add(vid)
                            release_track_titles.append((new_tr.title, target_alb.title))
                    else:
                        # Create a new Release folder from external DB album assignment
                        ext_rel = ext_provider.match_release(ext_album)
                        safe_alb = sanitize_filename(ext_album)
                        alb_dir = config.releases_dir / safe_alb
                        new_alb = PlannedAlbum(
                            title=ext_album,
                            safe_dir_name=safe_alb,
                            album_dir=alb_dir,
                            ext_meta=ext_rel,
                        )
                        tr_num = ext_tr.get("track_number") or 1
                        new_tr = PlannedTrack(
                            youtube_id=vid,
                            raw_title=raw_t,
                            title=ext_tr.get("canonical_title") or clean_t,
                            kind="release_track",
                            album=ext_album,
                            album_dir=alb_dir,
                            track_number=int(tr_num),
                            track_count=ext_tr.get("track_count"),
                            disc_number=ext_tr.get("disc_number") or 1,
                            disc_count=ext_tr.get("disc_count") or 1,
                            duration_sec=dur,
                            ext_meta=ext_tr,
                            album_art_path=new_alb.cover_path,
                        )
                        new_alb.tracks.append(new_tr)
                        _assign_unique_basenames_in_dir(
                            new_alb.tracks,
                            lambda t: sanitize_filename(
                                f"{(t.track_number or 0):02d} - {t.title}" if t.track_number else t.title
                            ),
                        )
                        plan.albums.append(new_alb)
                        albums_by_norm[ext_norm] = new_alb
                        matched_album_title = ext_album
                        release_video_ids.add(vid)
                        release_track_titles.append((new_tr.title, ext_album))
                else:
                    # Missing album assignment (or single release only) -> organize under Singles/
                    single_title = ext_tr.get("canonical_title") or clean_t
                    single_album_tag = ext_tr.get("album") if ext_tr.get("album") else "Singles"
                    plan.singles.append(
                        PlannedTrack(
                            youtube_id=vid,
                            raw_title=raw_t,
                            title=single_title,
                            kind="single",
                            album=single_album_tag,
                            album_dir=config.singles_dir,
                            track_number=1,
                            track_count=1,
                            disc_number=1,
                            disc_count=1,
                            duration_sec=dur,
                            ext_meta=ext_tr,
                            album_art_path=None,
                        )
                    )
                    release_video_ids.add(vid)

        plan.videos.append(
            PlannedVideo(
                youtube_id=vid,
                raw_title=raw_t,
                title=clean_t,
                kind="video",
                dest_dir=config.videos_dir,
                duration_sec=dur,
                linked_album=matched_album_title,
                ext_meta=ext_tr,
                base_name=sanitize_filename(f"{clean_t} [{vid}]", max_length=130),
            )
        )

    _assign_unique_basenames_in_dir(plan.singles, lambda s: sanitize_filename(s.title))

    # 3. Process all YouTube /shorts
    for entry in channel_data.get("shorts") or []:
        vid = entry.get("id")
        if not vid:
            continue
        raw_t = (entry.get("title") or vid).strip()
        clean_t = clean_track_title(raw_t)
        dur = entry.get("duration")

        plan.shorts.append(
            PlannedVideo(
                youtube_id=vid,
                raw_title=raw_t,
                title=clean_t,
                kind="short",
                dest_dir=config.shorts_dir,
                duration_sec=dur,
                base_name=sanitize_filename(f"{clean_t} [{vid}]", max_length=130),
            )
        )

        if config.extract_shorts_audio and vid not in release_video_ids:
            ext_tr = ext_provider.match_track(clean_t, duration_sec=dur, fetch_deezer_isrc=False)
            plan.singles.append(
                PlannedTrack(
                    youtube_id=vid,
                    raw_title=raw_t,
                    title=ext_tr.get("canonical_title") or clean_t,
                    kind="single",
                    album="Singles",
                    album_dir=config.singles_dir,
                    track_number=1,
                    track_count=1,
                    disc_number=1,
                    disc_count=1,
                    duration_sec=dur,
                    ext_meta=ext_tr,
                )
            )
            _assign_unique_basenames_in_dir(plan.singles, lambda s: sanitize_filename(s.title))

    return plan


class CatalogSyncRunner:
    """Executes the sync plan incrementally, downloading missing media and enriching metadata."""

    def __init__(
        self,
        config: SyncConfig,
        yt_client: YouTubeClient,
        ext_provider: ExternalMetadataProvider,
        session: requests.Session | None = None,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self.config = config
        self.yt = yt_client
        self.ext = ext_provider
        self.session = session or yt_client.session
        self.progress_callback = progress_callback
        self.cancel_event = cancel_event
        self._yt_info_cache: dict[str, dict[str, Any]] = {}
        self._lyrics_cache: dict[str, LyricsResult] = {}
        self._captions_rate_limited: bool = False
        self._total_work_items: int = 0
        self._done_work_items: int = 0

    def _is_cancelled(self) -> bool:
        return bool(self.cancel_event and self.cancel_event.is_set())

    def _emit_progress(
        self,
        phase: str,
        message: str,
        *,
        current: int | None = None,
        total: int | None = None,
        item_title: str | None = None,
        kind: str | None = None,
    ) -> None:
        if not self.progress_callback:
            return
        cur = self._done_work_items if current is None else current
        tot = self._total_work_items if total is None else total
        pct = round((cur / tot) * 100, 1) if tot > 0 else 0.0
        try:
            self.progress_callback(
                {
                    "phase": phase,
                    "message": message,
                    "current": cur,
                    "total": tot,
                    "percent": min(100.0, max(0.0, pct)),
                    "item_title": item_title,
                    "kind": kind,
                }
            )
        except Exception:
            pass

    def _resolve_cached_lyrics(
        self,
        youtube_id: str,
        yt_info: dict[str, Any],
        title: str,
        album: str | None,
        duration_sec: float | None,
    ) -> LyricsResult:
        cached = self._lyrics_cache.get(youtube_id)
        if cached is not None:
            return cached
        res = resolve_lyrics(
            yt_info,
            artist=self.config.artist_name,
            title=title,
            album=album,
            duration_sec=duration_sec,
            session=self.session,
            skip_youtube_captions=self._captions_rate_limited,
        )
        if res.rate_limited and not self._captions_rate_limited:
            self._captions_rate_limited = True
            logger.warning(
                "YouTube caption endpoint returned HTTP 429 (rate-limited). "
                "Skipping remaining YouTube caption fetches this run; re-run later to backfill."
            )
        if not res.rate_limited:
            self._lyrics_cache[youtube_id] = res
        return res

    def _get_video_info(self, video_id: str) -> dict[str, Any]:
        if video_id not in self._yt_info_cache:
            self._yt_info_cache[video_id] = self.yt.fetch_video_info(video_id)
        return self._yt_info_cache[video_id]

    @staticmethod
    def _migrate_audio_if_moved(old_mp3: Path, new_track: PlannedTrack) -> bool:
        """Move existing single/track files to new target path if album assignment changed."""
        if not old_mp3.exists() or old_mp3.resolve() == new_track.mp3_path.resolve():
            return False
        if new_track.mp3_path.exists():
            return False
        new_track.album_dir.mkdir(parents=True, exist_ok=True)
        moved = False
        for ext, target in (
            (".mp3", new_track.mp3_path),
            (".jpg", new_track.art_path),
            (".lrc", new_track.lrc_path),
            (".txt", new_track.txt_path),
            (".json", new_track.json_path),
        ):
            src = old_mp3.with_suffix(ext)
            if src.exists() and not target.exists():
                src.replace(target)
                logger.info("Migrated %s -> %s", src, target)
                moved = True
        return moved

    def _build_track_record(
        self,
        track: PlannedTrack,
        yt_info: dict[str, Any],
        lyrics: LyricsResult,
        liked_ids: set[str] | None,
    ) -> dict[str, Any]:
        ext = track.ext_meta or {}
        upload_date = format_release_date(yt_info.get("upload_date"))
        release_date = ext.get("release_date") or format_release_date(yt_info.get("release_date")) or upload_date
        user_liked = (track.youtube_id in liked_ids) if liked_ids is not None else None
        ratings = compute_ratings(
            view_count=yt_info.get("view_count"),
            like_count=yt_info.get("like_count"),
            user_liked=user_liked,
            explicit_flag=ext.get("explicit"),
        )
        artist_ids = ext.get("artist_ids") or {}
        identifiers = {
            "youtube_id": track.youtube_id,
            "youtube_playlist_id": track.playlist_id,
            "isrc": ext.get("isrc"),
            "upc": ext.get("upc"),
            "mb_recording_id": ext.get("mb_recording_id"),
            "mb_track_id": ext.get("mb_track_id"),
            "mb_release_id": ext.get("mb_release_id"),
            "mb_artist_id": artist_ids.get("musicbrainz"),
            "itunes_track_id": ext.get("itunes_track_id"),
            "itunes_album_id": ext.get("itunes_album_id"),
            "itunes_artist_id": artist_ids.get("itunes"),
            "deezer_track_id": ext.get("deezer_track_id"),
            "deezer_album_id": ext.get("deezer_album_id"),
            "deezer_artist_id": artist_ids.get("deezer"),
        }
        track_artist = self.config.artist_name
        if not track_artist or track_artist.strip().lower() in {"various artists", "unknown artist"}:
            track_artist = yt_info.get("artist") or yt_info.get("channel") or yt_info.get("uploader") or track_artist or "Unknown Artist"
        return {
            "kind": track.kind,
            "title": track.title,
            "raw_youtube_title": track.raw_title,
            "artist": track_artist,
            "album_artist": self.config.artist_name or track_artist,
            "album": track.album,
            "track_number": track.track_number,
            "track_count": track.track_count,
            "disc_number": track.disc_number,
            "disc_count": track.disc_count,
            "release_date": release_date,
            "upload_date": upload_date,
            "duration_sec": yt_info.get("duration") or track.duration_sec,
            "genre": ext.get("genre") or ((yt_info.get("categories") or [None])[0]),
            "youtube_id": track.youtube_id,
            "youtube_url": f"https://www.youtube.com/watch?v={track.youtube_id}",
            "youtube_playlist_id": track.playlist_id,
            "channel_url": self.config.channel_url,
            "description": yt_info.get("description"),
            "identifiers": identifiers,
            "ratings": ratings,
            "lyrics": {
                "checked": not lyrics.rate_limited,
                "rate_limited": lyrics.rate_limited,
                "has_lyrics": lyrics.has_lyrics,
                "has_synced": bool(lyrics.synced_lrc),
                "source": lyrics.source,
            },
            "files": {
                "mp3": str(track.mp3_path),
                "song_art": str(track.art_path) if track.art_path.exists() else None,
                "album_art": str(track.album_art_path)
                if (track.album_art_path and track.album_art_path.exists())
                else None,
                "lrc": str(track.lrc_path) if track.lrc_path.exists() else None,
                "txt": str(track.txt_path) if track.txt_path.exists() else None,
                "metadata": str(track.json_path),
            },
        }

    def _sync_audio_track(
        self,
        track: PlannedTrack,
        existing_audio_map: dict[str, Path],
        liked_ids: set[str] | None,
    ) -> dict[str, Any]:
        # Migrate from Singles -> Releases if newly assigned to an album
        old_path = existing_audio_map.get(track.youtube_id)
        migrated = self._migrate_audio_if_moved(old_path, track) if old_path else False

        existing_json = read_json(track.json_path, {})
        needs_download = self.config.force_redownload or not track.mp3_path.exists()
        missing_art = not track.art_path.exists()
        lyrics_checked = bool((existing_json.get("lyrics") or {}).get("checked"))
        missing_lyrics = (not track.txt_path.exists()) and not lyrics_checked
        missing_json = not track.json_path.exists()

        # Check if external DB enrichment found identifiers missing from the cached sidecar
        old_ids = existing_json.get("identifiers") or {}
        ext = track.ext_meta or {}
        if ext.get("deezer_track_id") and not ext.get("isrc") and not old_ids.get("isrc"):
            self.ext.enrich_track_isrc(ext)
        has_new_external_ids = any(
            ext.get(k) and not old_ids.get(k)
            for k in ("isrc", "upc", "mb_recording_id", "itunes_track_id", "deezer_track_id")
        )

        has_all_basic = not (needs_download or missing_art or missing_lyrics or missing_json)

        if has_all_basic and not self.config.refresh_metadata and not has_new_external_ids and not migrated:
            return existing_json

        if needs_download:
            logger.info("Downloading MP3: %s -> %s", track.youtube_id, track.mp3_path)
            self.yt.download_mp3(track.youtube_id, track.mp3_path)

        # Fast identifier-only or post-migration re-tag without re-querying YouTube
        if has_all_basic and (has_new_external_ids or migrated) and not self.config.refresh_metadata:
            logger.info("Updating tags & metadata for %s", track.title)
            plain = track.txt_path.read_text(encoding="utf-8") if track.txt_path.exists() else None
            lrc = track.lrc_path.read_text(encoding="utf-8") if track.lrc_path.exists() else None
            synced_lines = parse_lrc(lrc)[0] if lrc else []
            lyrics = LyricsResult(
                plain_text=plain,
                synced_lrc=lrc,
                synced_lines=synced_lines,
                source=(existing_json.get("lyrics") or {}).get("source"),
            )
            fake_yt_info = {
                "upload_date": existing_json.get("upload_date"),
                "release_date": existing_json.get("release_date"),
                "view_count": (existing_json.get("ratings") or {}).get("view_count"),
                "like_count": (existing_json.get("ratings") or {}).get("like_count"),
                "duration": existing_json.get("duration_sec"),
                "description": existing_json.get("description"),
                "categories": [existing_json.get("genre")] if existing_json.get("genre") else [],
            }
            record = self._build_track_record(track, fake_yt_info, lyrics, liked_ids)
            tag_mp3(
                track.mp3_path,
                record,
                song_art_path=track.art_path if track.art_path.exists() else None,
                album_art_path=track.album_art_path
                if (track.album_art_path and track.album_art_path.exists())
                else None,
                lyrics=lyrics,
            )
            atomic_write_json(track.json_path, record)
            return record

        yt_info = self._get_video_info(track.youtube_id)

        if missing_art or self.config.force_redownload:
            art_candidates = self.yt.candidate_thumbnail_urls(yt_info)
            if track.ext_meta.get("artwork_url"):
                art_candidates.append(str(track.ext_meta["artwork_url"]))
            self.yt.download_image_as_jpg(art_candidates, track.art_path)

        lyrics = LyricsResult()
        if missing_lyrics or self.config.refresh_metadata or self.config.force_redownload:
            lyrics = self._resolve_cached_lyrics(
                track.youtube_id,
                yt_info,
                title=track.title,
                album=track.album if track.kind == "release_track" else None,
                duration_sec=yt_info.get("duration") or track.duration_sec,
            )
            if lyrics.plain_text:
                track.txt_path.write_text(lyrics.plain_text, encoding="utf-8")
            if lyrics.synced_lrc:
                track.lrc_path.write_text(lyrics.synced_lrc, encoding="utf-8")
        else:
            plain = track.txt_path.read_text(encoding="utf-8") if track.txt_path.exists() else None
            lrc = track.lrc_path.read_text(encoding="utf-8") if track.lrc_path.exists() else None
            synced_lines = parse_lrc(lrc)[0] if lrc else []
            lyrics = LyricsResult(
                plain_text=plain,
                synced_lrc=lrc,
                synced_lines=synced_lines,
                source=(existing_json.get("lyrics") or {}).get("source"),
            )

        record = self._build_track_record(track, yt_info, lyrics, liked_ids)
        tag_mp3(
            track.mp3_path,
            record,
            song_art_path=track.art_path if track.art_path.exists() else None,
            album_art_path=track.album_art_path
            if (track.album_art_path and track.album_art_path.exists())
            else None,
            lyrics=lyrics,
        )
        atomic_write_json(track.json_path, record)
        return record

    def _sync_video_item(self, item: PlannedVideo, liked_ids: set[str] | None) -> dict[str, Any]:
        existing_json = read_json(item.json_path, {})
        needs_download = self.config.force_redownload or not item.mp4_path.exists()
        missing_art = not item.art_path.exists()
        missing_json = not item.json_path.exists()
        missing_captions = not item.srt_path.exists() and not existing_json.get("captions_checked")

        if not (needs_download or missing_art or missing_json or missing_captions) and not self.config.refresh_metadata:
            return existing_json

        if needs_download:
            logger.info("Downloading MP4 (%s): %s -> %s", item.kind, item.youtube_id, item.mp4_path)
            self.yt.download_mp4(item.youtube_id, item.mp4_path)

        yt_info = self._get_video_info(item.youtube_id)

        if missing_art or self.config.force_redownload:
            self.yt.download_image_as_jpg(self.yt.candidate_thumbnail_urls(yt_info), item.art_path)

        lyrics = LyricsResult()
        if missing_captions or self.config.refresh_metadata or self.config.force_redownload:
            lyrics = self._resolve_cached_lyrics(
                item.youtube_id,
                yt_info,
                title=item.title,
                album=item.linked_album,
                duration_sec=yt_info.get("duration") or item.duration_sec,
            )
            if lyrics.srt_text:
                item.srt_path.write_text(lyrics.srt_text, encoding="utf-8")
            if lyrics.plain_text:
                item.txt_path.write_text(lyrics.plain_text, encoding="utf-8")

        ext = item.ext_meta or {}
        if ext.get("deezer_track_id") and not ext.get("isrc"):
            self.ext.enrich_track_isrc(ext)
        upload_date = format_release_date(yt_info.get("upload_date"))
        user_liked = (item.youtube_id in liked_ids) if liked_ids is not None else None
        ratings = compute_ratings(
            view_count=yt_info.get("view_count"),
            like_count=yt_info.get("like_count"),
            user_liked=user_liked,
            explicit_flag=ext.get("explicit"),
        )
        record = {
            "kind": item.kind,
            "title": item.title,
            "raw_youtube_title": item.raw_title,
            "artist": self.config.artist_name,
            "linked_album": item.linked_album,
            "youtube_id": item.youtube_id,
            "youtube_url": f"https://www.youtube.com/watch?v={item.youtube_id}",
            "upload_date": upload_date,
            "duration_sec": yt_info.get("duration") or item.duration_sec,
            "description": yt_info.get("description"),
            "tags": yt_info.get("tags") or [],
            "identifiers": {
                "youtube_id": item.youtube_id,
                "isrc": ext.get("isrc"),
                "upc": ext.get("upc"),
                "mb_recording_id": ext.get("mb_recording_id"),
                "itunes_track_id": ext.get("itunes_track_id"),
                "deezer_track_id": ext.get("deezer_track_id"),
            },
            "ratings": ratings,
            "captions_checked": not lyrics.rate_limited,
            "captions_rate_limited": lyrics.rate_limited,
            "has_captions": bool(lyrics.srt_text or item.srt_path.exists()),
            "files": {
                "mp4": str(item.mp4_path),
                "thumbnail": str(item.art_path) if item.art_path.exists() else None,
                "srt": str(item.srt_path) if item.srt_path.exists() else None,
                "txt": str(item.txt_path) if item.txt_path.exists() else None,
                "metadata": str(item.json_path),
            },
        }
        atomic_write_json(item.json_path, record)
        return record

    def _sync_album(
        self,
        album: PlannedAlbum,
        existing_audio_map: dict[str, Path],
        liked_ids: set[str] | None,
        remaining_limit: int | None,
        errors: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], list[dict[str, Any]], int | None]:
        album.album_dir.mkdir(parents=True, exist_ok=True)
        cover_candidates: list[str] = []
        if album.ext_meta.get("artwork_url"):
            cover_candidates.append(str(album.ext_meta["artwork_url"]))
        cover_candidates.extend(album.yt_thumbnails)

        if (not album.cover_path.exists() or self.config.force_redownload) and cover_candidates:
            self.yt.download_image_as_jpg(cover_candidates, album.cover_path)

        track_records: list[dict[str, Any]] = []
        for idx, tr in enumerate(album.tracks, start=1):
            if self._is_cancelled():
                break
            if remaining_limit is not None and remaining_limit <= 0:
                break
            try:
                logger.info("Release '%s' [%d/%d]: %s", album.title, idx, len(album.tracks), tr.title)
                self._emit_progress(
                    "syncing",
                    f"Release '{album.title}' [{idx}/{len(album.tracks)}]: {tr.title}",
                    item_title=tr.title,
                    kind="release_track",
                )
                rec = self._sync_audio_track(tr, existing_audio_map, liked_ids)
                track_records.append(rec)
            except Exception as exc:
                logger.warning("Failed release track %s (%s): %s", tr.title, tr.youtube_id, exc)
                errors.append(
                    {
                        "kind": tr.kind,
                        "youtube_id": tr.youtube_id,
                        "title": tr.title,
                        "album": album.title,
                        "error": str(exc),
                    }
                )
            self._done_work_items += 1
            self._emit_progress("syncing", f"Finished {tr.title}", item_title=tr.title, kind="release_track")
            if remaining_limit is not None:
                remaining_limit -= 1

        album_record = {
            "title": album.title,
            "artist": self.config.artist_name,
            "youtube_playlist_id": album.playlist_id,
            "youtube_playlist_url": album.playlist_url,
            "release_date": album.ext_meta.get("release_date"),
            "genre": album.ext_meta.get("genre"),
            "record_type": album.ext_meta.get("record_type") or "album",
            "track_count": len(album.tracks),
            "identifiers": {
                "youtube_playlist_id": album.playlist_id,
                "upc": album.ext_meta.get("upc"),
                "mb_release_id": album.ext_meta.get("mb_release_id"),
                "mb_release_group_id": album.ext_meta.get("mb_release_group_id"),
                "itunes_album_id": album.ext_meta.get("itunes_album_id"),
                "deezer_album_id": album.ext_meta.get("deezer_album_id"),
            },
            "cover_art": str(album.cover_path) if album.cover_path.exists() else None,
            "tracks": [
                {
                    "track_number": r.get("track_number"),
                    "title": r.get("title"),
                    "youtube_id": r.get("youtube_id"),
                    "mp3": (r.get("files") or {}).get("mp3"),
                }
                for r in track_records
            ],
        }
        atomic_write_json(album.json_path, album_record)
        return album_record, track_records, remaining_limit

    def run(self) -> dict[str, Any]:
        """Discover channel/playlist & external metadata, execute sync plan, and write catalog exports."""
        logger.info("Fetching YouTube catalog from %s ...", self.config.channel_url)
        self._emit_progress("discovering", f"Inspecting YouTube source: {self.config.channel_url}", current=0, total=0)
        channel_data = self.yt.fetch_channel_tabs()

        if self.config.auto_artist_name:
            detected = channel_data.get("detected_artist") or "Various Artists"
            self.config.artist_name = detected
            self.ext.catalog.artist_name = detected
            logger.info("Detected artist/channel: %s", self.config.artist_name)

        if self.config.auto_output_dir:
            source_type = (channel_data.get("source_type") or "channel").lower()
            explicit_artist = (
                self.config.artist_name.strip()
                if (not self.config.auto_artist_name and self.config.artist_name.strip())
                else ""
            )
            if source_type == "playlist":
                playlist_label = (
                    channel_data.get("source_title")
                    or channel_data.get("detected_artist")
                    or explicit_artist
                    or "youtube_playlist"
                )
                target = self.config.output_dir
                if explicit_artist and explicit_artist.lower() != playlist_label.lower():
                    target = _append_segment_if_needed(target, explicit_artist)
                target = _append_segment_if_needed(target, playlist_label)
                self.config.output_dir = target
            else:
                folder_label = (
                    explicit_artist
                    or channel_data.get("source_title")
                    or channel_data.get("detected_artist")
                    or self.config.artist_name
                    or "youtube_archive"
                )
                self.config.output_dir = _append_segment_if_needed(self.config.output_dir, folder_label)
            logger.info("Resolved output directory: %s", self.config.output_dir)

        logger.info("Loading external music databases (iTunes, Deezer, MusicBrainz)...")
        self._emit_progress("metadata", "Loading external music databases (iTunes, Deezer, MusicBrainz)...", current=0, total=0)
        self.ext.load_or_refresh()

        plan = build_sync_plan(self.config, channel_data, self.ext)
        total_release_tracks = sum(len(a.tracks) for a in plan.albums)
        logger.info(
            "Planned: %d releases (%d tracks), %d singles, %d videos, %d shorts",
            len(plan.albums),
            total_release_tracks,
            len(plan.singles),
            len(plan.videos),
            len(plan.shorts),
        )

        if self.config.dry_run:
            return {
                "dry_run": True,
                "source_type": channel_data.get("source_type") or "channel",
                "detected_artist": self.config.artist_name or channel_data.get("detected_artist") or "",
                "source_title": channel_data.get("source_title") or self.config.artist_name or "",
                "output_dir": str(self.config.output_dir),
                "releases": len(plan.albums),
                "release_tracks": total_release_tracks,
                "singles": len(plan.singles),
                "videos": len(plan.videos),
                "shorts": len(plan.shorts),
            }

        planned_total = (
            (total_release_tracks if self.config.download_releases else 0)
            + (len(plan.singles) if self.config.download_singles else 0)
            + (len(plan.videos) if self.config.download_videos else 0)
            + (len(plan.shorts) if self.config.download_shorts else 0)
        )
        if self.config.limit is not None:
            planned_total = min(planned_total, self.config.limit)
        self._total_work_items = planned_total
        self._done_work_items = 0
        self._emit_progress("syncing", f"Starting sync ({planned_total} items)", current=0, total=planned_total)

        self.config.output_dir.mkdir(parents=True, exist_ok=True)
        prev_catalog = read_json(self.config.catalog_json_path, {})
        existing_audio_map: dict[str, Path] = {}
        for item in prev_catalog.get("items") or []:
            if item.get("kind") in {"release_track", "single"} and item.get("youtube_id"):
                mp3_str = (item.get("files") or {}).get("mp3")
                if mp3_str:
                    existing_audio_map[item["youtube_id"]] = Path(mp3_str)

        remaining = self.config.limit
        album_records: list[dict[str, Any]] = []
        all_items: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []

        if self.config.download_releases:
            for a_idx, album in enumerate(plan.albums, start=1):
                if self._is_cancelled():
                    break
                if remaining is not None and remaining <= 0:
                    break
                logger.info("Syncing release [%d/%d]: %s", a_idx, len(plan.albums), album.title)
                alb_rec, tr_recs, remaining = self._sync_album(
                    album, existing_audio_map, plan.liked_ids, remaining, errors
                )
                album_records.append(alb_rec)
                all_items.extend(tr_recs)
            self.ext.save_cache()

        if self.config.download_singles and not self._is_cancelled():
            self.config.singles_dir.mkdir(parents=True, exist_ok=True)
            for s_idx, single in enumerate(plan.singles, start=1):
                if self._is_cancelled():
                    break
                if remaining is not None and remaining <= 0:
                    break
                try:
                    logger.info("Syncing single [%d/%d]: %s", s_idx, len(plan.singles), single.title)
                    self._emit_progress("syncing", f"Single [{s_idx}/{len(plan.singles)}]: {single.title}", item_title=single.title, kind="single")
                    all_items.append(self._sync_audio_track(single, existing_audio_map, plan.liked_ids))
                except Exception as exc:
                    logger.warning("Failed single %s (%s): %s", single.title, single.youtube_id, exc)
                    errors.append(
                        {
                            "kind": "single",
                            "youtube_id": single.youtube_id,
                            "title": single.title,
                            "error": str(exc),
                        }
                    )
                self._done_work_items += 1
                self._emit_progress("syncing", f"Finished {single.title}", item_title=single.title, kind="single")
                if remaining is not None:
                    remaining -= 1
            self.ext.save_cache()

        if self.config.download_videos and not self._is_cancelled():
            self.config.videos_dir.mkdir(parents=True, exist_ok=True)
            for v_idx, vid in enumerate(plan.videos, start=1):
                if self._is_cancelled():
                    break
                if remaining is not None and remaining <= 0:
                    break
                try:
                    logger.info("Syncing video [%d/%d]: %s", v_idx, len(plan.videos), vid.title)
                    self._emit_progress("syncing", f"Video [{v_idx}/{len(plan.videos)}]: {vid.title}", item_title=vid.title, kind="video")
                    all_items.append(self._sync_video_item(vid, plan.liked_ids))
                except Exception as exc:
                    logger.warning("Failed video %s (%s): %s", vid.title, vid.youtube_id, exc)
                    errors.append(
                        {
                            "kind": "video",
                            "youtube_id": vid.youtube_id,
                            "title": vid.title,
                            "error": str(exc),
                        }
                    )
                self._done_work_items += 1
                self._emit_progress("syncing", f"Finished {vid.title}", item_title=vid.title, kind="video")
                if remaining is not None:
                    remaining -= 1

        if self.config.download_shorts and not self._is_cancelled():
            self.config.shorts_dir.mkdir(parents=True, exist_ok=True)
            for sh_idx, sh in enumerate(plan.shorts, start=1):
                if self._is_cancelled():
                    break
                if remaining is not None and remaining <= 0:
                    break
                try:
                    logger.info("Syncing short [%d/%d]: %s", sh_idx, len(plan.shorts), sh.title)
                    self._emit_progress("syncing", f"Short [{sh_idx}/{len(plan.shorts)}]: {sh.title}", item_title=sh.title, kind="short")
                    all_items.append(self._sync_video_item(sh, plan.liked_ids))
                except Exception as exc:
                    logger.warning("Failed short %s (%s): %s", sh.title, sh.youtube_id, exc)
                    errors.append(
                        {
                            "kind": "short",
                            "youtube_id": sh.youtube_id,
                            "title": sh.title,
                            "error": str(exc),
                        }
                    )
                self._done_work_items += 1
                self._emit_progress("syncing", f"Finished {sh.title}", item_title=sh.title, kind="short")
                if remaining is not None:
                    remaining -= 1

        cancelled = self._is_cancelled()
        if (self.config.limit is not None or cancelled) and prev_catalog.get("items"):
            seen_keys = {(i.get("kind"), i.get("youtube_id")) for i in all_items}
            for old_item in prev_catalog.get("items") or []:
                key = (old_item.get("kind"), old_item.get("youtube_id"))
                if key not in seen_keys:
                    all_items.append(old_item)
                    seen_keys.add(key)

        catalog_payload = {
            "synced_at": datetime.now(timezone.utc).isoformat(),
            "channel_url": plan.channel_url,
            "output_dir": str(self.config.output_dir),
            "artist": self.config.artist_name,
            "artist_ids": self.ext.catalog.artist_ids,
            "cancelled": cancelled,
            "summary": {
                "releases": len(album_records),
                "release_tracks": sum(1 for i in all_items if i.get("kind") == "release_track"),
                "singles": sum(1 for i in all_items if i.get("kind") == "single"),
                "videos": sum(1 for i in all_items if i.get("kind") == "video"),
                "shorts": sum(1 for i in all_items if i.get("kind") == "short"),
                "errors": len(errors),
            },
            "errors": errors,
            "releases": album_records,
            "items": all_items,
        }
        atomic_write_json(self.config.catalog_json_path, catalog_payload)
        self._write_catalog_csv(all_items)
        playlists = export_m3u8_playlists(self.config.output_dir, catalog_payload)
        video_playlist = export_video_m3u8_playlist(self.config.output_dir, catalog_payload)
        catalog_payload["playlists"] = [str(p) for p in playlists]
        catalog_payload["video_playlist"] = str(video_playlist) if video_playlist else None
        self.ext.save_cache()
        self._emit_progress(
            "cancelled" if cancelled else "complete",
            "Sync stopped by user." if cancelled else "Sync complete!",
        )
        return catalog_payload

    def _write_catalog_csv(self, items: list[dict[str, Any]]) -> None:
        fieldnames = [
            "kind",
            "title",
            "artist",
            "album",
            "track_number",
            "track_count",
            "release_date",
            "duration_sec",
            "genre",
            "youtube_id",
            "youtube_url",
            "isrc",
            "upc",
            "mb_recording_id",
            "itunes_track_id",
            "deezer_track_id",
            "views",
            "likes",
            "like_ratio",
            "popm_rating",
            "stars_5",
            "user_liked",
            "content_rating",
            "lyrics_source",
            "media_path",
        ]
        tmp_csv = self.config.catalog_csv_path.with_name(f".{self.config.catalog_csv_path.name}.tmp")
        with tmp_csv.open("w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=fieldnames)
            writer.writeheader()
            for item in items:
                ids = item.get("identifiers") or {}
                ratings = item.get("ratings") or {}
                files = item.get("files") or {}
                lyrics_info = item.get("lyrics") or {}
                writer.writerow(
                    {
                        "kind": item.get("kind"),
                        "title": item.get("title"),
                        "artist": item.get("artist"),
                        "album": item.get("album") or item.get("linked_album") or "",
                        "track_number": item.get("track_number") or "",
                        "track_count": item.get("track_count") or "",
                        "release_date": item.get("release_date") or item.get("upload_date") or "",
                        "duration_sec": item.get("duration_sec") or "",
                        "genre": item.get("genre") or "",
                        "youtube_id": item.get("youtube_id") or "",
                        "youtube_url": item.get("youtube_url") or "",
                        "isrc": ids.get("isrc") or "",
                        "upc": ids.get("upc") or "",
                        "mb_recording_id": ids.get("mb_recording_id") or "",
                        "itunes_track_id": ids.get("itunes_track_id") or "",
                        "deezer_track_id": ids.get("deezer_track_id") or "",
                        "views": ratings.get("view_count") if ratings.get("view_count") is not None else "",
                        "likes": ratings.get("like_count") if ratings.get("like_count") is not None else "",
                        "like_ratio": ratings.get("like_ratio") if ratings.get("like_ratio") is not None else "",
                        "popm_rating": ratings.get("popm_rating") if ratings.get("popm_rating") is not None else "",
                        "stars_5": ratings.get("stars_5") if ratings.get("stars_5") is not None else "",
                        "user_liked": ratings.get("user_liked") if ratings.get("user_liked") is not None else "",
                        "content_rating": ratings.get("content_rating") or "",
                        "lyrics_source": lyrics_info.get("source") or "",
                        "media_path": files.get("mp3") or files.get("mp4") or "",
                    }
                )
        tmp_csv.replace(self.config.catalog_csv_path)
