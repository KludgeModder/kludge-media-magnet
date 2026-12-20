"""Multi-source lyrics retrieval and caption parsing (.lrc, .txt, .srt, ID3 SYLT/USLT)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

import requests

from .utils import clean_track_title

_NOISE_LINE_RE = re.compile(
    r"^\s*(?:[\[\(]\s*(?:music|applause|laughter|cheering|instrumental|silence|inaudible|sighs)\s*[\]\)]|♪+|♫+)\s*$",
    re.IGNORECASE,
)
_SPEAKER_PREFIX_RE = re.compile(r"^\s*>>\s*")
_LRC_LINE_RE = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\](.*)")
_VTT_TIMESTAMP_RE = re.compile(
    r"(?:(\d{1,2}):)?(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*(?:(\d{1,2}):)?(\d{2}):(\d{2})[.,](\d{3})"
)
_TAG_RE = re.compile(r"<[^>]+>")


@dataclass(slots=True)
class LyricsResult:
    """Resolved lyrics with synced timestamps and plain text."""

    plain_text: str | None = None
    synced_lrc: str | None = None
    synced_lines: list[tuple[int, str]] = field(default_factory=list)
    srt_text: str | None = None
    source: str | None = None
    rate_limited: bool = False

    @property
    def has_lyrics(self) -> bool:
        return bool(self.plain_text and self.plain_text.strip())


def ms_to_lrc_tag(ms: int) -> str:
    """Format milliseconds as [mm:ss.xx]."""
    ms = max(0, int(ms))
    total_cs = round(ms / 10)
    minutes, rem_cs = divmod(total_cs, 6000)
    seconds, cs = divmod(rem_cs, 100)
    return f"[{minutes:02d}:{seconds:02d}.{cs:02d}]"


def ms_to_srt_timestamp(ms: int) -> str:
    """Format milliseconds as HH:MM:SS,mmm."""
    ms = max(0, int(ms))
    hours, rem = divmod(ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def _clean_caption_line(raw: str) -> str:
    text = _TAG_RE.sub("", raw or "")
    text = text.replace("\n", " ").replace("\r", " ")
    text = _SPEAKER_PREFIX_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text or _NOISE_LINE_RE.match(text):
        return ""
    return text


def build_synced_outputs(lines_with_dur: list[tuple[int, int, str]]) -> tuple[list[tuple[int, str]], str, str, str]:
    """Convert [(start_ms, end_ms, text)] into SYLT tuples, .lrc, .txt, and .srt strings."""
    synced_lines: list[tuple[int, str]] = []
    lrc_rows: list[str] = []
    plain_rows: list[str] = []
    srt_rows: list[str] = []

    last_text = ""
    for start_ms, end_ms, text in lines_with_dur:
        clean = _clean_caption_line(text)
        if not clean:
            continue
        # Deduplicate immediate rolling caption repeats
        if clean == last_text and synced_lines and abs(start_ms - synced_lines[-1][0]) < 1500:
            continue
        last_text = clean
        synced_lines.append((start_ms, clean))
        lrc_rows.append(f"{ms_to_lrc_tag(start_ms)} {clean}")
        plain_rows.append(clean)
        safe_end = max(end_ms, start_ms + 1500)
        idx = len(srt_rows) + 1
        srt_rows.append(
            f"{idx}\n{ms_to_srt_timestamp(start_ms)} --> {ms_to_srt_timestamp(safe_end)}\n{clean}\n"
        )

    return synced_lines, "\n".join(lrc_rows), "\n".join(plain_rows), "\n".join(srt_rows)


def parse_youtube_json3(payload: dict[str, Any]) -> tuple[list[tuple[int, str]], str, str, str]:
    """Parse YouTube json3 caption JSON into synced lines, LRC, plain text, and SRT."""
    events = payload.get("events") or []
    raw_cues: list[tuple[int, int, str]] = []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        segs = ev.get("segs")
        if not segs:
            continue
        text = "".join(str(s.get("utf8", "")) for s in segs if isinstance(s, dict))
        if not text.strip():
            continue
        start_ms = int(ev.get("tStartMs") or 0)
        dur_ms = int(ev.get("dDurationMs") or 2000)
        raw_cues.append((start_ms, start_ms + dur_ms, text))

    # Clamp overlapping cue end timestamps for clean SRT display
    adjusted: list[tuple[int, int, str]] = []
    for i, (s, e, txt) in enumerate(raw_cues):
        if i + 1 < len(raw_cues):
            next_s = raw_cues[i + 1][0]
            if next_s > s:
                e = min(e, next_s - 10)
        adjusted.append((s, max(e, s + 500), txt))
    return build_synced_outputs(adjusted)


def _parse_hms_to_ms(h: str | None, m: str, s: str, ms: str) -> int:
    hours = int(h or 0)
    return ((hours * 3600) + (int(m) * 60) + int(s)) * 1000 + int(ms)


def parse_vtt_or_srt(raw_text: str) -> tuple[list[tuple[int, str]], str, str, str]:
    """Parse WebVTT or SRT text into synced lines, LRC, plain text, and SRT."""
    lines = raw_text.splitlines()
    cues: list[tuple[int, int, str]] = []
    i = 0
    while i < len(lines):
        m = _VTT_TIMESTAMP_RE.search(lines[i])
        if not m:
            i += 1
            continue
        start_ms = _parse_hms_to_ms(m.group(1), m.group(2), m.group(3), m.group(4))
        end_ms = _parse_hms_to_ms(m.group(5), m.group(6), m.group(7), m.group(8))
        i += 1
        cue_parts: list[str] = []
        while i < len(lines) and lines[i].strip():
            cue_parts.append(lines[i])
            i += 1
        text = " ".join(cue_parts)
        cues.append((start_ms, end_ms, text))
    return build_synced_outputs(cues)


def parse_lrc(lrc_text: str) -> tuple[list[tuple[int, str]], str]:
    """Parse standard [mm:ss.xx] LRC text into (ms, line) tuples and plain text."""
    synced: list[tuple[int, str]] = []
    plain: list[str] = []
    for raw_line in lrc_text.splitlines():
        matches = list(_LRC_LINE_RE.finditer(raw_line))
        if not matches:
            stripped = raw_line.strip()
            if stripped and not re.match(r"^\[[a-zA-Z]+:.*\]$", stripped):
                plain.append(stripped)
            continue
        lyric_text = matches[-1].group(4).strip()
        if not lyric_text:
            continue
        plain.append(lyric_text)
        for m in matches:
            minutes = int(m.group(1))
            seconds = int(m.group(2))
            frac = m.group(3) or "0"
            if len(frac) == 2:
                ms = int(frac) * 10
            elif len(frac) == 1:
                ms = int(frac) * 100
            else:
                ms = int(frac[:3])
            ts_ms = (minutes * 60 + seconds) * 1000 + ms
            synced.append((ts_ms, lyric_text))
    synced.sort(key=lambda item: item[0])
    return synced, "\n".join(plain)


def _pick_caption_tracks(caption_dict: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(caption_dict, dict):
        return []
    for lang in ("en-orig", "en", "en-US", "en-GB"):
        entries = caption_dict.get(lang)
        if entries:
            return entries
    # Fall back to first language starting with en
    for lang, entries in caption_dict.items():
        if str(lang).lower().startswith("en") and entries:
            return entries
    return []


def _fetch_youtube_captions(
    caption_dict: dict[str, Any],
    source_name: str,
    session: requests.Session,
) -> LyricsResult | None:
    entries = _pick_caption_tracks(caption_dict)
    if not entries:
        return None
    by_ext = {str(e.get("ext", "")).lower(): e.get("url") for e in entries if e.get("url")}
    if "json3" in by_ext:
        try:
            resp = session.get(by_ext["json3"], timeout=15)
            if resp.status_code == 429:
                return LyricsResult(rate_limited=True)
            if resp.status_code == 200:
                synced, lrc, plain, srt = parse_youtube_json3(resp.json())
                if plain.strip():
                    return LyricsResult(
                        plain_text=plain,
                        synced_lrc=lrc or None,
                        synced_lines=synced,
                        srt_text=srt or None,
                        source=source_name,
                    )
        except Exception:
            pass
    for ext in ("vtt", "srt"):
        if ext in by_ext:
            try:
                resp = session.get(by_ext[ext], timeout=15)
                if resp.status_code == 429:
                    return LyricsResult(rate_limited=True)
                if resp.status_code == 200:
                    synced, lrc, plain, srt = parse_vtt_or_srt(resp.text)
                    if plain.strip():
                        return LyricsResult(
                            plain_text=plain,
                            synced_lrc=lrc or None,
                            synced_lines=synced,
                            srt_text=srt or None,
                            source=source_name,
                        )
            except Exception:
                pass
    return None


def _fetch_lrclib_lyrics(
    artist: str,
    title: str,
    album: str | None,
    duration_sec: float | None,
    session: requests.Session,
) -> LyricsResult | None:
    clean = clean_track_title(title)
    try:
        params: dict[str, Any] = {"artist_name": artist, "track_name": clean}
        if album:
            params["album_name"] = album
        if duration_sec:
            params["duration"] = int(round(duration_sec))
        resp = session.get("https://lrclib.net/api/get", params=params, timeout=10)
        candidates: list[dict[str, Any]] = []
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, dict):
                candidates.append(data)
        if not candidates:
            s_resp = session.get(
                "https://lrclib.net/api/search",
                params={"artist_name": artist, "track_name": clean},
                timeout=10,
            )
            if s_resp.status_code == 200 and isinstance(s_resp.json(), list):
                candidates.extend(s_resp.json())

        for item in candidates:
            synced_raw = item.get("syncedLyrics")
            plain_raw = item.get("plainLyrics")
            if synced_raw:
                synced_lines, parsed_plain = parse_lrc(synced_raw)
                return LyricsResult(
                    plain_text=(plain_raw or parsed_plain).strip() or None,
                    synced_lrc=synced_raw.strip(),
                    synced_lines=synced_lines,
                    source="lrclib",
                )
            if plain_raw and str(plain_raw).strip():
                return LyricsResult(
                    plain_text=str(plain_raw).strip(),
                    source="lrclib",
                )
    except Exception:
        pass
    return None


def resolve_lyrics(
    video_info: dict[str, Any],
    artist: str,
    title: str,
    album: str | None = None,
    duration_sec: float | None = None,
    session: requests.Session | None = None,
    skip_youtube_captions: bool = False,
) -> LyricsResult:
    """Resolve lyrics using manual YouTube subtitles -> LRCLIB -> YouTube auto-captions."""
    sess = session or requests.Session()
    saw_rate_limit = False

    # 1. Manual YouTube subtitles
    if not skip_youtube_captions:
        manual = _fetch_youtube_captions(
            video_info.get("subtitles") or {},
            "youtube_subtitles",
            sess,
        )
        if manual and manual.has_lyrics:
            return manual
        if manual and manual.rate_limited:
            saw_rate_limit = True

    # 2. LRCLIB synced/plain lyrics
    lrclib = _fetch_lrclib_lyrics(artist, title, album, duration_sec, sess)
    if lrclib and lrclib.has_lyrics:
        return lrclib

    # 3. YouTube automatic captions (converted to clean .lrc, .txt, .srt)
    if not skip_youtube_captions and not saw_rate_limit:
        auto = _fetch_youtube_captions(
            video_info.get("automatic_captions") or {},
            "youtube_auto_captions",
            sess,
        )
        if auto and auto.has_lyrics:
            return auto
        if auto and auto.rate_limited:
            saw_rate_limit = True

    return LyricsResult(rate_limited=saw_rate_limit)

