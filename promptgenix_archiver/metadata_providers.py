"""External music database queries and caching (iTunes, Deezer, MusicBrainz)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from .config import SyncConfig
from .utils import (
    atomic_write_json,
    format_release_date,
    normalize_title,
    read_json,
    title_similarity,
)


@dataclass(slots=True)
class ExternalCatalog:
    """Normalized cached index of releases and tracks across iTunes, Deezer, and MusicBrainz."""

    fetched_at: str = ""
    artist_name: str = "Promptgenix"
    artist_ids: dict[str, str] = field(default_factory=dict)
    itunes_albums: list[dict[str, Any]] = field(default_factory=list)
    itunes_tracks: list[dict[str, Any]] = field(default_factory=list)
    deezer_albums: list[dict[str, Any]] = field(default_factory=list)
    deezer_tracks: list[dict[str, Any]] = field(default_factory=list)
    deezer_track_details: dict[str, dict[str, Any]] = field(default_factory=dict)
    mb_releases: list[dict[str, Any]] = field(default_factory=list)
    mb_tracks: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "fetched_at": self.fetched_at,
            "artist_name": self.artist_name,
            "artist_ids": self.artist_ids,
            "itunes_albums": self.itunes_albums,
            "itunes_tracks": self.itunes_tracks,
            "deezer_albums": self.deezer_albums,
            "deezer_tracks": self.deezer_tracks,
            "deezer_track_details": self.deezer_track_details,
            "mb_releases": self.mb_releases,
            "mb_tracks": self.mb_tracks,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ExternalCatalog:
        return cls(
            fetched_at=data.get("fetched_at", ""),
            artist_name=data.get("artist_name", "Promptgenix"),
            artist_ids=data.get("artist_ids", {}),
            itunes_albums=data.get("itunes_albums", []),
            itunes_tracks=data.get("itunes_tracks", []),
            deezer_albums=data.get("deezer_albums", []),
            deezer_tracks=data.get("deezer_tracks", []),
            deezer_track_details=data.get("deezer_track_details", {}),
            mb_releases=data.get("mb_releases", []),
            mb_tracks=data.get("mb_tracks", []),
        )


def _scale_itunes_artwork(url: str | None, size: int = 1200) -> str | None:
    if not url:
        return None
    return url.replace("100x100bb", f"{size}x{size}bb").replace("60x60bb", f"{size}x{size}bb")


def _is_album_candidate(album_name: str | None, record_type: str | None, track_count: int | None) -> bool:
    if not album_name:
        return False
    low = album_name.strip().lower()
    if low.endswith("- single") or low == "singles":
        return False
    if record_type and str(record_type).lower() == "single":
        return False
    if track_count is not None and track_count <= 1:
        return False
    return True


class ExternalMetadataProvider:
    """Fetches, caches, and matches missing identifiers across iTunes, Deezer, and MusicBrainz."""

    def __init__(self, config: SyncConfig, session: requests.Session | None = None) -> None:
        self.config = config
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", config.musicbrainz_user_agent)
        self._last_mb_call: float = 0.0
        self._dirty: bool = False
        self.catalog: ExternalCatalog = ExternalCatalog(artist_name=config.artist_name)

    @property
    def cache_path(self) -> Path:
        return self.config.cache_dir / "external_metadata.json"

    def save_cache(self) -> None:
        """Persist cached external database index if modified."""
        if self._dirty and not self.config.dry_run:
            atomic_write_json(self.cache_path, self.catalog.to_dict())
            self._dirty = False

    def _mb_get(self, url: str, params: dict[str, Any]) -> dict[str, Any] | None:
        for attempt in range(3):
            elapsed = time.monotonic() - self._last_mb_call
            if elapsed < 1.1:
                time.sleep(1.1 - elapsed)
            try:
                resp = self.session.get(
                    url,
                    params=params,
                    headers={"User-Agent": self.config.musicbrainz_user_agent},
                    timeout=15,
                )
                self._last_mb_call = time.monotonic()
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code in (429, 503) and attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                return None
            except Exception:
                self._last_mb_call = time.monotonic()
                if attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
        return None

    def _safe_get_json(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        try:
            resp = self.session.get(url, params=params, timeout=15)
            if resp.status_code == 200:
                return resp.json()
        except Exception:
            pass
        return None

    def _cache_is_fresh(self, data: dict[str, Any] | None) -> bool:
        if not data or not data.get("fetched_at"):
            return False
        try:
            ts = datetime.fromisoformat(data["fetched_at"])
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            age = datetime.now(timezone.utc) - ts
            return age < timedelta(hours=self.config.external_cache_ttl_hours)
        except Exception:
            return False

    def load_or_refresh(self, force_refresh: bool = False) -> ExternalCatalog:
        """Load cached external database index or query APIs if stale/forced."""
        cached = read_json(self.cache_path)
        if not force_refresh and not self.config.refresh_external_db and self._cache_is_fresh(cached):
            self.catalog = ExternalCatalog.from_dict(cached)
            return self.catalog

        cat = ExternalCatalog(
            fetched_at=datetime.now(timezone.utc).isoformat(),
            artist_name=self.config.artist_name,
        )
        if self.config.artist_name and self.config.artist_name.strip().lower() not in {
            "various artists",
            "unknown artist",
        }:
            self._populate_itunes(cat)
            self._populate_deezer(cat)
            self._populate_musicbrainz(cat)
        self.catalog = cat
        if not self.config.dry_run:
            atomic_write_json(self.cache_path, cat.to_dict())
        return cat

    def _populate_itunes(self, cat: ExternalCatalog) -> None:
        artist_res = self._safe_get_json(
            "https://itunes.apple.com/search",
            {"term": self.config.artist_name, "entity": "musicArtist", "limit": 10},
        )
        artists = (artist_res or {}).get("results") or []
        chosen = None
        target_norm = normalize_title(self.config.artist_name)
        for a in artists:
            if normalize_title(a.get("artistName", "")) == target_norm:
                chosen = a
                break
        if not chosen and artists:
            chosen = artists[0]
        if not chosen:
            return

        artist_id = str(chosen.get("artistId"))
        cat.artist_ids["itunes"] = artist_id
        albums_res = self._safe_get_json(
            "https://itunes.apple.com/lookup",
            {"id": artist_id, "entity": "album", "limit": 200},
        )
        albums = [
            x for x in (albums_res or {}).get("results", []) if x.get("wrapperType") == "collection"
        ]
        collection_ids: list[str] = []
        for alb in albums:
            cid = str(alb.get("collectionId"))
            collection_ids.append(cid)
            cat.itunes_albums.append(
                {
                    "itunes_album_id": cid,
                    "title": alb.get("collectionName"),
                    "artist": alb.get("artistName"),
                    "release_date": format_release_date(alb.get("releaseDate")),
                    "track_count": alb.get("trackCount"),
                    "genre": alb.get("primaryGenreName"),
                    "explicit": alb.get("collectionExplicitness"),
                    "artwork_url": _scale_itunes_artwork(alb.get("artworkUrl100")),
                    "url": alb.get("collectionViewUrl"),
                    "record_type": "single"
                    if str(alb.get("collectionName", "")).lower().endswith("- single")
                    or (alb.get("trackCount") or 0) <= 1
                    else "album",
                }
            )

        # Batch lookup tracks in chunks of 10 collection IDs so we never hit the 200-item ceiling
        for idx in range(0, len(collection_ids), 10):
            chunk = ",".join(collection_ids[idx : idx + 10])
            songs_res = self._safe_get_json(
                "https://itunes.apple.com/lookup",
                {"id": chunk, "entity": "song", "limit": 200},
            )
            for tr in (songs_res or {}).get("results", []):
                if tr.get("wrapperType") != "track":
                    continue
                cat.itunes_tracks.append(
                    {
                        "itunes_track_id": str(tr.get("trackId")),
                        "itunes_album_id": str(tr.get("collectionId")),
                        "title": tr.get("trackName"),
                        "album": tr.get("collectionName"),
                        "artist": tr.get("artistName"),
                        "track_number": tr.get("trackNumber"),
                        "track_count": tr.get("trackCount"),
                        "disc_number": tr.get("discNumber"),
                        "disc_count": tr.get("discCount"),
                        "release_date": format_release_date(tr.get("releaseDate")),
                        "genre": tr.get("primaryGenreName"),
                        "explicit": tr.get("trackExplicitness"),
                        "duration_sec": (tr.get("trackTimeMillis") or 0) / 1000.0
                        if tr.get("trackTimeMillis")
                        else None,
                        "artwork_url": _scale_itunes_artwork(tr.get("artworkUrl100")),
                        "url": tr.get("trackViewUrl"),
                    }
                )

    def _populate_deezer(self, cat: ExternalCatalog) -> None:
        search = self._safe_get_json(
            "https://api.deezer.com/search/artist",
            {"q": self.config.artist_name},
        )
        artists = (search or {}).get("data") or []
        target_norm = normalize_title(self.config.artist_name)
        chosen = None
        for a in artists:
            if normalize_title(a.get("name", "")) == target_norm:
                chosen = a
                break
        if not chosen and artists:
            chosen = artists[0]
        if not chosen:
            return

        artist_id = str(chosen.get("id"))
        cat.artist_ids["deezer"] = artist_id

        next_url: str | None = f"https://api.deezer.com/artist/{artist_id}/albums?limit=100"
        album_stubs: list[dict[str, Any]] = []
        while next_url:
            page = self._safe_get_json(next_url)
            if not page:
                break
            album_stubs.extend(page.get("data") or [])
            next_url = page.get("next")

        for stub in album_stubs:
            aid = str(stub.get("id"))
            detail = self._safe_get_json(f"https://api.deezer.com/album/{aid}") or stub
            genres = [g.get("name") for g in (detail.get("genres", {}) or {}).get("data", []) if g.get("name")]
            track_list = (detail.get("tracks") or {}).get("data") or []
            alb_entry = {
                "deezer_album_id": aid,
                "title": detail.get("title") or stub.get("title"),
                "release_date": format_release_date(detail.get("release_date") or stub.get("release_date")),
                "upc": detail.get("upc"),
                "record_type": detail.get("record_type") or stub.get("record_type"),
                "track_count": detail.get("nb_tracks") or len(track_list) or None,
                "explicit": detail.get("explicit_lyrics"),
                "genre": genres[0] if genres else None,
                "artwork_url": detail.get("cover_xl") or detail.get("cover_big") or stub.get("cover_xl"),
                "url": detail.get("link") or stub.get("link"),
            }
            cat.deezer_albums.append(alb_entry)
            for idx, tr in enumerate(track_list, start=1):
                cat.deezer_tracks.append(
                    {
                        "deezer_track_id": str(tr.get("id")),
                        "deezer_album_id": aid,
                        "title": tr.get("title"),
                        "album": alb_entry["title"],
                        "upc": alb_entry["upc"],
                        "record_type": alb_entry["record_type"],
                        "track_number": tr.get("track_position") or idx,
                        "track_count": alb_entry["track_count"],
                        "disc_number": tr.get("disk_number") or 1,
                        "release_date": alb_entry["release_date"],
                        "explicit": tr.get("explicit_lyrics"),
                        "duration_sec": tr.get("duration"),
                        "artwork_url": alb_entry["artwork_url"],
                        "url": tr.get("link"),
                    }
                )

    def _populate_musicbrainz(self, cat: ExternalCatalog) -> None:
        search = self._mb_get(
            "https://musicbrainz.org/ws/2/artist/",
            {"query": f'artist:"{self.config.artist_name}"', "fmt": "json", "limit": 5},
        )
        artists = (search or {}).get("artists") or []
        if not artists:
            return
        target_norm = normalize_title(self.config.artist_name)
        chosen = None
        for a in artists:
            if normalize_title(a.get("name", "")) == target_norm:
                chosen = a
                break
        if not chosen and int(artists[0].get("score") or 0) >= 90:
            chosen = artists[0]
        if not chosen:
            return

        artist_mbid = chosen["id"]
        cat.artist_ids["musicbrainz"] = artist_mbid

        offset = 0
        while True:
            res = self._mb_get(
                "https://musicbrainz.org/ws/2/release",
                {
                    "artist": artist_mbid,
                    "inc": "recordings+isrcs+release-groups",
                    "limit": 100,
                    "offset": offset,
                    "fmt": "json",
                },
            )
            if not res:
                break
            releases = res.get("releases") or []
            for rel in releases:
                rg = rel.get("release-group") or {}
                primary_type = (rg.get("primary-type") or "").lower()
                media_list = rel.get("media") or []
                total_tracks = sum(int(m.get("track-count") or len(m.get("tracks") or [])) for m in media_list)
                rel_entry = {
                    "mb_release_id": rel.get("id"),
                    "mb_release_group_id": rg.get("id"),
                    "title": rel.get("title"),
                    "release_date": format_release_date(rel.get("date")),
                    "barcode": rel.get("barcode"),
                    "record_type": primary_type or None,
                    "track_count": total_tracks or None,
                }
                cat.mb_releases.append(rel_entry)
                for disc_idx, medium in enumerate(media_list, start=1):
                    disc_num = int(medium.get("position") or disc_idx)
                    disc_count = len(media_list)
                    for tr in medium.get("tracks") or []:
                        rec = tr.get("recording") or {}
                        isrcs = rec.get("isrcs") or []
                        dur_ms = tr.get("length") or rec.get("length")
                        cat.mb_tracks.append(
                            {
                                "mb_recording_id": rec.get("id"),
                                "mb_track_id": tr.get("id"),
                                "mb_release_id": rel.get("id"),
                                "title": tr.get("title") or rec.get("title"),
                                "album": rel.get("title"),
                                "barcode": rel.get("barcode"),
                                "record_type": primary_type or None,
                                "track_number": int(tr.get("position") or 0) or None,
                                "track_count": total_tracks or None,
                                "disc_number": disc_num,
                                "disc_count": disc_count,
                                "release_date": rel_entry["release_date"],
                                "isrc": isrcs[0] if isrcs else None,
                                "duration_sec": dur_ms / 1000.0 if dur_ms else None,
                            }
                        )
            total_count = int(res.get("release-count") or 0)
            offset += len(releases)
            if not releases or offset >= total_count:
                break

    def _get_deezer_track_detail(self, track_id: str) -> dict[str, Any]:
        if track_id in self.catalog.deezer_track_details:
            return self.catalog.deezer_track_details[track_id]
        detail = self._safe_get_json(f"https://api.deezer.com/track/{track_id}") or {}
        if detail:
            slim = {
                "isrc": detail.get("isrc"),
                "bpm": detail.get("bpm"),
                "rank": detail.get("rank"),
                "explicit_lyrics": detail.get("explicit_lyrics"),
                "track_position": detail.get("track_position"),
                "disk_number": detail.get("disk_number"),
                "release_date": format_release_date(detail.get("release_date")),
            }
            self.catalog.deezer_track_details[track_id] = slim
            self._dirty = True
            return slim
        return {}

    def enrich_track_isrc(self, ext_meta: dict[str, Any]) -> dict[str, Any]:
        """Populate ISRC/BPM/rank lazily from Deezer track endpoint when missing."""
        dz_id = ext_meta.get("deezer_track_id")
        if dz_id and not ext_meta.get("isrc"):
            detail = self._get_deezer_track_detail(str(dz_id))
            if detail:
                ext_meta["isrc"] = detail.get("isrc") or ext_meta.get("isrc")
                ext_meta["bpm"] = detail.get("bpm") or ext_meta.get("bpm")
                ext_meta["deezer_rank"] = detail.get("rank") or ext_meta.get("deezer_rank")
                ext_meta.setdefault("release_date", detail.get("release_date"))
        return ext_meta

    @staticmethod
    def _best_match(
        candidates: list[dict[str, Any]],
        title: str,
        album_hint: str | None = None,
        duration_sec: float | None = None,
        min_title_score: float = 0.82,
    ) -> dict[str, Any] | None:
        best: dict[str, Any] | None = None
        best_score = -1.0
        for cand in candidates:
            ctitle = cand.get("title") or ""
            tscore = title_similarity(title, ctitle)
            if tscore < min_title_score:
                continue
            score = tscore
            if album_hint and cand.get("album"):
                ascore = title_similarity(album_hint, cand["album"])
                if ascore >= 0.80:
                    score += 0.25 * ascore
            cdur = cand.get("duration_sec")
            if duration_sec and cdur:
                diff = abs(float(duration_sec) - float(cdur))
                if diff <= 6:
                    score += 0.08
                elif diff > 30:
                    score -= 0.15
            if score > best_score:
                best_score = score
                best = cand
        return best

    def match_release(self, album_title: str) -> dict[str, Any]:
        """Find matching external release metadata across iTunes, Deezer, and MusicBrainz."""
        it_match = self._best_match(self.catalog.itunes_albums, album_title, min_title_score=0.85)
        dz_match = self._best_match(self.catalog.deezer_albums, album_title, min_title_score=0.85)
        mb_match = self._best_match(self.catalog.mb_releases, album_title, min_title_score=0.85)

        merged: dict[str, Any] = {}
        if it_match:
            merged["itunes_album_id"] = it_match.get("itunes_album_id")
            merged["itunes_url"] = it_match.get("url")
            merged["genre"] = it_match.get("genre")
            merged["release_date"] = it_match.get("release_date")
            merged["track_count"] = it_match.get("track_count")
            merged["artwork_url"] = it_match.get("artwork_url")
            merged["explicit"] = it_match.get("explicit")
            merged["canonical_album"] = it_match.get("title")
        if dz_match:
            merged["deezer_album_id"] = dz_match.get("deezer_album_id")
            merged["deezer_url"] = dz_match.get("url")
            merged["upc"] = dz_match.get("upc") or merged.get("upc")
            merged.setdefault("release_date", dz_match.get("release_date"))
            merged.setdefault("track_count", dz_match.get("track_count"))
            merged.setdefault("genre", dz_match.get("genre"))
            merged.setdefault("artwork_url", dz_match.get("artwork_url"))
            merged["record_type"] = dz_match.get("record_type")
            if dz_match.get("explicit") is not None and not merged.get("explicit"):
                merged["explicit"] = "explicit" if dz_match["explicit"] else "notExplicit"
            merged.setdefault("canonical_album", dz_match.get("title"))
        if mb_match:
            merged["mb_release_id"] = mb_match.get("mb_release_id")
            merged["mb_release_group_id"] = mb_match.get("mb_release_group_id")
            merged["upc"] = mb_match.get("barcode") or merged.get("upc")
            merged.setdefault("release_date", mb_match.get("release_date"))
            merged.setdefault("track_count", mb_match.get("track_count"))
            merged.setdefault("record_type", mb_match.get("record_type"))
            merged.setdefault("canonical_album", mb_match.get("title"))
        return merged

    def match_track(
        self,
        title: str,
        album_hint: str | None = None,
        duration_sec: float | None = None,
        fetch_deezer_isrc: bool = True,
    ) -> dict[str, Any]:
        """Match a song across iTunes, Deezer, and MusicBrainz and merge identifiers."""
        it_match = self._best_match(
            self.catalog.itunes_tracks,
            title,
            album_hint=album_hint,
            duration_sec=duration_sec,
        )
        effective_album = album_hint or (it_match.get("album") if it_match else None)
        dz_match = self._best_match(
            self.catalog.deezer_tracks,
            title,
            album_hint=effective_album,
            duration_sec=duration_sec,
        )
        mb_match = self._best_match(
            self.catalog.mb_tracks,
            title,
            album_hint=effective_album,
            duration_sec=duration_sec,
        )

        merged: dict[str, Any] = {}
        if it_match:
            merged.update(
                {
                    "canonical_title": it_match.get("title"),
                    "album": it_match.get("album"),
                    "track_number": it_match.get("track_number"),
                    "track_count": it_match.get("track_count"),
                    "disc_number": it_match.get("disc_number"),
                    "disc_count": it_match.get("disc_count"),
                    "release_date": it_match.get("release_date"),
                    "genre": it_match.get("genre"),
                    "explicit": it_match.get("explicit"),
                    "artwork_url": it_match.get("artwork_url"),
                    "itunes_track_id": it_match.get("itunes_track_id"),
                    "itunes_album_id": it_match.get("itunes_album_id"),
                    "itunes_url": it_match.get("url"),
                }
            )
        if dz_match:
            dz_id = dz_match.get("deezer_track_id")
            dz_detail = (
                self._get_deezer_track_detail(str(dz_id))
                if (dz_id and fetch_deezer_isrc)
                else self.catalog.deezer_track_details.get(str(dz_id), {})
            )
            merged.setdefault("canonical_title", dz_match.get("title"))
            merged.setdefault("album", dz_match.get("album"))
            merged.setdefault("track_number", dz_detail.get("track_position") or dz_match.get("track_number"))
            merged.setdefault("track_count", dz_match.get("track_count"))
            merged.setdefault("disc_number", dz_detail.get("disk_number") or dz_match.get("disc_number"))
            merged.setdefault("release_date", dz_detail.get("release_date") or dz_match.get("release_date"))
            merged.setdefault("artwork_url", dz_match.get("artwork_url"))
            merged["deezer_track_id"] = dz_id
            merged["deezer_album_id"] = dz_match.get("deezer_album_id")
            merged["deezer_url"] = dz_match.get("url")
            merged["upc"] = dz_match.get("upc") or merged.get("upc")
            merged["isrc"] = dz_detail.get("isrc") or merged.get("isrc")
            merged["bpm"] = dz_detail.get("bpm") or None
            merged["deezer_rank"] = dz_detail.get("rank") or None
            merged["record_type"] = dz_match.get("record_type")
            if not merged.get("explicit") and dz_match.get("explicit") is not None:
                merged["explicit"] = "explicit" if dz_match["explicit"] else "notExplicit"
        if mb_match:
            merged.setdefault("canonical_title", mb_match.get("title"))
            merged.setdefault("album", mb_match.get("album"))
            merged.setdefault("track_number", mb_match.get("track_number"))
            merged.setdefault("track_count", mb_match.get("track_count"))
            merged.setdefault("disc_number", mb_match.get("disc_number"))
            merged.setdefault("disc_count", mb_match.get("disc_count"))
            merged.setdefault("release_date", mb_match.get("release_date"))
            merged["mb_recording_id"] = mb_match.get("mb_recording_id")
            merged["mb_track_id"] = mb_match.get("mb_track_id")
            merged["mb_release_id"] = mb_match.get("mb_release_id")
            merged["isrc"] = merged.get("isrc") or mb_match.get("isrc")
            merged["upc"] = merged.get("upc") or mb_match.get("barcode")
            merged.setdefault("record_type", mb_match.get("record_type"))

        merged["is_album_release"] = _is_album_candidate(
            merged.get("album"),
            merged.get("record_type"),
            merged.get("track_count"),
        )
        if self.catalog.artist_ids:
            merged["artist_ids"] = dict(self.catalog.artist_ids)
        return merged

