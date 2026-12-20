"""Engagement ratings calculation and MP3 ID3v2.3 metadata tagging with mutagen."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mutagen.id3 import (
    APIC,
    COMM,
    ID3,
    POPM,
    SYLT,
    TALB,
    TCON,
    TDRC,
    TIT2,
    TPE1,
    TPE2,
    TPOS,
    TRCK,
    TSRC,
    TXXX,
    USLT,
    WOAR,
    WOAS,
    Encoding,
    ID3NoHeaderError,
    PictureType,
)

from .lyrics import LyricsResult

POPM_EMAIL = "music_magnet@youtube.stats"


def normalize_content_rating(explicit_flag: Any) -> str:
    """Map provider explicitness values to Clean / Explicit / Unknown."""
    if explicit_flag is None:
        return "Unknown"
    if isinstance(explicit_flag, bool):
        return "Explicit" if explicit_flag else "Clean"
    val = str(explicit_flag).strip().lower()
    if val in {"explicit", "true", "1", "cleaned"}:
        return "Explicit" if val != "cleaned" else "Clean"
    if val in {"notexplicit", "not_explicit", "clean", "false", "0"}:
        return "Clean"
    return "Unknown"


def compute_ratings(
    view_count: int | None,
    like_count: int | None,
    user_liked: bool | None = None,
    explicit_flag: Any = None,
) -> dict[str, Any]:
    """Compute engagement metrics and calibrated ID3 POPM rating (0-255)."""
    views = max(0, int(view_count or 0))
    likes = max(0, int(like_count or 0))
    like_ratio = round(likes / views, 6) if views > 0 else 0.0

    if views == 0 and likes == 0:
        popm_rating = 0
    elif views > 0:
        # Calibrate 6% like-to-view ratio -> 255 (5 stars), keeping positive engagement >= 1
        popm_rating = min(255, max(1, round((like_ratio / 0.06) * 255)))
    else:
        popm_rating = 128

    stars_5 = round(popm_rating / 51.0, 2) if popm_rating > 0 else 0.0
    return {
        "view_count": views,
        "like_count": likes,
        "like_ratio": like_ratio,
        "popm_rating": popm_rating,
        "stars_5": stars_5,
        "user_liked": user_liked,
        "content_rating": normalize_content_rating(explicit_flag),
    }


def _guess_mime(img_path: Path) -> str:
    ext = img_path.suffix.lower()
    if ext == ".png":
        return "image/png"
    if ext == ".webp":
        return "image/webp"
    return "image/jpeg"


def tag_mp3(
    mp3_path: Path,
    metadata: dict[str, Any],
    song_art_path: Path | None = None,
    album_art_path: Path | None = None,
    lyrics: LyricsResult | None = None,
) -> None:
    """Write ID3v2.3 metadata, artwork, lyrics, ratings, and external IDs into an MP3 file."""
    try:
        tags = ID3(str(mp3_path))
    except ID3NoHeaderError:
        tags = ID3()

    # Clear frames we manage so incremental re-tags never leave duplicate frames
    for frame_id in (
        "TIT2", "TPE1", "TPE2", "TALB", "TRCK", "TPOS", "TDRC", "TYER", "TDAT",
        "TCON", "TSRC", "COMM", "WOAS", "WOAR", "POPM", "USLT", "SYLT", "APIC", "TXXX",
    ):
        tags.delall(frame_id)

    title = metadata.get("title") or "Untitled"
    artist = metadata.get("artist") or "Unknown Artist"
    album_artist = metadata.get("album_artist") or artist
    album = metadata.get("album") or "Singles"

    tags.add(TIT2(encoding=Encoding.UTF16, text=title))
    tags.add(TPE1(encoding=Encoding.UTF16, text=artist))
    tags.add(TPE2(encoding=Encoding.UTF16, text=album_artist))
    tags.add(TALB(encoding=Encoding.UTF16, text=album))

    track_num = metadata.get("track_number")
    track_count = metadata.get("track_count")
    if track_num:
        trck_str = f"{track_num}/{track_count}" if track_count else str(track_num)
        tags.add(TRCK(encoding=Encoding.UTF16, text=trck_str))

    disc_num = metadata.get("disc_number")
    disc_count = metadata.get("disc_count")
    if disc_num:
        tpos_str = f"{disc_num}/{disc_count}" if disc_count else str(disc_num)
        tags.add(TPOS(encoding=Encoding.UTF16, text=tpos_str))

    release_date = metadata.get("release_date")
    if release_date:
        tags.add(TDRC(encoding=Encoding.UTF16, text=str(release_date)))

    genre = metadata.get("genre")
    if genre:
        tags.add(TCON(encoding=Encoding.UTF16, text=str(genre)))

    identifiers = metadata.get("identifiers") or {}
    if identifiers.get("isrc"):
        tags.add(TSRC(encoding=Encoding.UTF16, text=str(identifiers["isrc"])))

    if metadata.get("youtube_url"):
        tags.add(WOAS(url=str(metadata["youtube_url"])))
    if metadata.get("channel_url"):
        tags.add(WOAR(url=str(metadata["channel_url"])))

    ratings = metadata.get("ratings") or {}
    popm_val = int(ratings.get("popm_rating") or 0)
    view_count = int(ratings.get("view_count") or 0)
    tags.add(POPM(email=POPM_EMAIL, rating=popm_val, count=view_count))

    comment_parts = []
    if metadata.get("youtube_url"):
        comment_parts.append(f"Source: {metadata['youtube_url']}")
    if ratings.get("view_count") is not None:
        comment_parts.append(
            f"Views: {ratings.get('view_count')}, Likes: {ratings.get('like_count')}, "
            f"LikeRatio: {ratings.get('like_ratio')}"
        )
    if comment_parts:
        tags.add(
            COMM(
                encoding=Encoding.UTF16,
                lang="eng",
                desc="YouTubeArchive",
                text=" | ".join(comment_parts),
            )
        )

    # Lyrics: USLT (unsynchronized) and SYLT (synchronized)
    if lyrics and lyrics.plain_text:
        tags.add(USLT(encoding=Encoding.UTF16, lang="eng", desc="", text=lyrics.plain_text))
    if lyrics and lyrics.synced_lines:
        tags.add(
            SYLT(
                encoding=Encoding.UTF16,
                lang="eng",
                format=2,  # milliseconds
                type=1,    # lyrics
                desc="",
                text=[(line, int(ms)) for ms, line in lyrics.synced_lines],
            )
        )

    # Artwork: prefer square album art as Cover Front when available, plus song art (or song art as front)
    front_art = album_art_path if (album_art_path and album_art_path.exists()) else song_art_path
    if front_art and front_art.exists():
        tags.add(
            APIC(
                encoding=Encoding.LATIN1,
                mime=_guess_mime(front_art),
                type=PictureType.COVER_FRONT,
                desc="Cover" if front_art == album_art_path else "Song Art",
                data=front_art.read_bytes(),
            )
        )
    if song_art_path and song_art_path.exists() and song_art_path != front_art:
        tags.add(
            APIC(
                encoding=Encoding.LATIN1,
                mime=_guess_mime(song_art_path),
                type=PictureType.MEDIA,
                desc="Song Art",
                data=song_art_path.read_bytes(),
            )
        )

    # Custom TXXX tags for complete identifier and engagement preservation
    txxx_map = {
        "YOUTUBE_ID": metadata.get("youtube_id"),
        "YOUTUBE_PLAYLIST_ID": metadata.get("youtube_playlist_id"),
        "YOUTUBE_UPLOAD_DATE": metadata.get("upload_date"),
        "YOUTUBE_VIEWS": ratings.get("view_count"),
        "YOUTUBE_LIKES": ratings.get("like_count"),
        "YOUTUBE_LIKE_RATIO": ratings.get("like_ratio"),
        "YOUTUBE_STARS_5": ratings.get("stars_5"),
        "USER_LIKED": ratings.get("user_liked"),
        "CONTENT_RATING": ratings.get("content_rating"),
        "UPC": identifiers.get("upc"),
        "MUSICBRAINZ_RECORDING_ID": identifiers.get("mb_recording_id"),
        "MUSICBRAINZ_RELEASE_ID": identifiers.get("mb_release_id"),
        "MUSICBRAINZ_ARTIST_ID": identifiers.get("mb_artist_id"),
        "ITUNES_TRACK_ID": identifiers.get("itunes_track_id"),
        "ITUNES_ALBUM_ID": identifiers.get("itunes_album_id"),
        "DEEZER_TRACK_ID": identifiers.get("deezer_track_id"),
        "DEEZER_ALBUM_ID": identifiers.get("deezer_album_id"),
        "LYRICS_SOURCE": lyrics.source if lyrics else None,
    }
    for desc, val in txxx_map.items():
        if val is not None and str(val) != "":
            tags.add(TXXX(encoding=Encoding.UTF16, desc=desc, text=str(val)))

    tags.save(str(mp3_path), v2_version=3)

