"""Utility helpers for Windows-safe filenames, title normalization, fuzzy matching, and JSON IO."""

from __future__ import annotations

import json
import os
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

_VIDEO_SUFFIX_PATTERNS = [
    re.compile(r"\s*\|\s*(?:official\s+)?(?:music\s+)?video\s*$", re.IGNORECASE),
    re.compile(r"\s*\|\s*(?:official\s+)?lyric\s+video\s*$", re.IGNORECASE),
    re.compile(r"\s*\|\s*(?:official\s+)?visualizer\s*$", re.IGNORECASE),
    re.compile(r"\s*[\(\[]\s*(?:official\s+)?(?:music\s+)?video\s*[\)\]]\s*$", re.IGNORECASE),
    re.compile(r"\s*[\(\[]\s*(?:official\s+)?(?:lyric|audio|visualizer)\s*(?:video)?\s*[\)\]]\s*$", re.IGNORECASE),
    re.compile(r"^\s*full\s+song\s*(?:&|and)\s*lyrics\s*[-–—:]\s*", re.IGNORECASE),
]

_ALBUM_SINGLE_SUFFIX = re.compile(r"\s*[-–—]\s*(?:single|ep)\s*$", re.IGNORECASE)


def sanitize_filename(name: str, max_length: int = 120) -> str:
    """Convert an arbitrary string into a safe Windows/cross-platform filename component."""
    if not name:
        return "Untitled"

    text = unicodedata.normalize("NFKC", name).strip()
    # Replace colons cleanly for readability ("Digital Delta: volume seven" -> "Digital Delta - volume seven")
    text = re.sub(r"\s*:\s*", " - ", text)
    # Replace remaining forbidden path characters
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text)
    # Collapse whitespace and underscores around dashes
    text = re.sub(r"\s+", " ", text).strip(" .")

    if not text:
        text = "Untitled"

    if len(text) > max_length:
        text = text[:max_length].rstrip(" .-_")

    if not text:
        text = "Untitled"

    if text.upper() in _WINDOWS_RESERVED:
        text = f"_{text}"

    return text


def clean_track_title(title: str) -> str:
    """Strip common YouTube video qualifiers while preserving readable casing."""
    cleaned = unicodedata.normalize("NFKC", title or "").strip()
    # Remove decorative CJK brackets sometimes used on shorts/videos
    cleaned = re.sub(r"[〔〕]", " ", cleaned)
    # Remove trailing hashtags (including double-hash typos like ##newmusic)
    cleaned = re.sub(r"(?:\s+#+\S+)+\s*$", "", cleaned).strip()
    for pat in _VIDEO_SUFFIX_PATTERNS:
        cleaned = pat.sub("", cleaned).strip()
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or (title or "Untitled").strip()


def normalize_title(title: str) -> str:
    """Normalize a song or album title for robust matching across sources."""
    text = clean_track_title(title)
    text = _ALBUM_SINGLE_SUFFIX.sub("", text)
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower()
    # Replace punctuation with spaces except apostrophes inside contractions
    text = re.sub(r"['`]", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def title_similarity(a: str, b: str) -> float:
    """Return normalized similarity score in [0.0, 1.0] between two titles."""
    na = normalize_title(a)
    nb = normalize_title(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def format_release_date(raw: str | None) -> str | None:
    """Normalize YYYYMMDD or ISO-8601 dates to YYYY-MM-DD (or YYYY / YYYY-MM)."""
    if not raw:
        return None
    s = str(raw).strip()
    if re.fullmatch(r"\d{8}", s):
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", s)
    if m:
        return m.group(1)
    m_ym = re.match(r"^(\d{4}-\d{2})$", s)
    if m_ym:
        return m_ym.group(1)
    m_y = re.match(r"^(\d{4})$", s)
    if m_y:
        return m_y.group(1)
    return None


def read_json(path: Path, default: Any = None) -> Any:
    """Read JSON from disk, returning default if missing or unreadable."""
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def atomic_write_json(path: Path, data: Any) -> None:
    """Atomically write pretty-printed JSON using UTF-8 encoding."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    tmp_path.write_text(payload, encoding="utf-8")
    tmp_path.replace(path)
