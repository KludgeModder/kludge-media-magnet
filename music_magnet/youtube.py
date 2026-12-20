"""yt-dlp and ffmpeg wrapper for inspecting and downloading YouTube content for Music Magnet."""

from __future__ import annotations

import http.cookiejar
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import requests
from PIL import Image

from .config import SyncConfig

_CHANNEL_TAB_SUFFIXES = (
    "/releases",
    "/playlists",
    "/videos",
    "/shorts",
    "/featured",
    "/streams",
    "/about",
    "/community",
)


def classify_youtube_url(url: str) -> tuple[str, str]:
    """Classify a YouTube URL as ('playlist', url), ('video', url), or ('channel', base_url)."""
    raw = (url or "").strip()
    if not raw:
        raise YouTubeError("A YouTube channel, playlist, or video URL is required.")

    parsed = urlparse(raw)
    if not parsed.scheme:
        raw = f"https://{raw}"
        parsed = urlparse(raw)

    host = (parsed.netloc or "").lower()
    path = parsed.path.rstrip("/")
    qs = parse_qs(parsed.query)

    # Any URL with a list= query param (playlist?list=... or watch?v=...&list=...)
    list_ids = qs.get("list")
    if list_ids and list_ids[0]:
        return "playlist", f"https://www.youtube.com/playlist?list={list_ids[0]}"

    # Single video / short URLs (watch?v=..., youtu.be/<id>, /shorts/<id>)
    video_ids = qs.get("v")
    if video_ids and video_ids[0]:
        return "video", f"https://www.youtube.com/watch?v={video_ids[0]}"
    if host in {"youtu.be", "www.youtu.be"} and path.lstrip("/"):
        vid = path.lstrip("/").split("/")[0]
        return "video", f"https://www.youtube.com/watch?v={vid}"
    shorts_match = re.match(r"^/shorts/([^/]+)$", path, flags=re.IGNORECASE)
    if shorts_match:
        return "video", f"https://www.youtube.com/shorts/{shorts_match.group(1)}"

    # Normalize music.youtube.com channel URLs to www.youtube.com for consistent tab support
    if "music.youtube.com" in host:
        host = "www.youtube.com"

    for suffix in _CHANNEL_TAB_SUFFIXES:
        if path.lower().endswith(suffix):
            path = path[: -len(suffix)]
            break

    scheme = parsed.scheme or "https"
    netloc = host or "www.youtube.com"
    base_url = f"{scheme}://{netloc}{path}"
    return "channel", base_url


def _strip_topic_suffix(name: str | None) -> str | None:
    if not name:
        return None
    cleaned = re.sub(r"\s*-\s*Topic\s*$", "", name.strip(), flags=re.IGNORECASE)
    return cleaned or name.strip()


class YouTubeError(RuntimeError):
    """Raised when yt-dlp or ffmpeg fails."""


def find_ytdlp_cmd() -> list[str]:
    """Locate yt-dlp executable or Python module fallback."""
    exe = shutil.which("yt-dlp")
    if exe:
        return [exe]
    try:
        import yt_dlp  # noqa: F401
        return [sys.executable, "-m", "yt_dlp"]
    except ImportError as exc:
        raise YouTubeError(
            "yt-dlp executable was not found on PATH and yt_dlp package is not installed."
        ) from exc


def find_ffmpeg_exe() -> str:
    """Locate ffmpeg executable on PATH or common Windows WinGet install locations."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe

    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            winget_root = Path(local_app_data) / "Microsoft" / "WinGet"
            link_exe = winget_root / "Links" / "ffmpeg.exe"
            if link_exe.is_file():
                return str(link_exe)
            packages_dir = winget_root / "Packages"
            if packages_dir.is_dir():
                for candidate in sorted(packages_dir.glob("Gyan.FFmpeg*/**/bin/ffmpeg.exe"), reverse=True):
                    if candidate.is_file():
                        return str(candidate)

    raise YouTubeError("ffmpeg executable was not found on PATH.")


def find_js_runtimes() -> list[tuple[str, str]]:
    """Locate installed JS runtimes (deno, node, bun, quickjs) for yt-dlp YouTube JS challenges."""
    candidates: list[tuple[str, list[str]]] = [
        ("deno", [str(Path.home() / ".deno" / "bin" / "deno.exe")]),
        ("node", [r"C:\Program Files\nodejs\node.exe", r"C:\Program Files (x86)\nodejs\node.exe"]),
        ("bun", [str(Path.home() / ".bun" / "bin" / "bun.exe")]),
        ("quickjs", []),
    ]
    found: list[tuple[str, str]] = []
    for name, win_fallbacks in candidates:
        exe = shutil.which(name)
        if not exe and os.name == "nt":
            for fb in win_fallbacks:
                if Path(fb).is_file():
                    exe = fb
                    break
        if exe:
            found.append((name, exe))
    return found


class YouTubeClient:
    """Thin, reliable wrapper around yt-dlp for catalog discovery and downloads."""

    def __init__(self, config: SyncConfig, session: requests.Session | None = None) -> None:
        self.config = config
        self.base_cmd = find_ytdlp_cmd()
        self.ffmpeg_exe = find_ffmpeg_exe()
        self.js_runtimes = find_js_runtimes()
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", config.musicbrainz_user_agent)
        if config.cookies_file and config.cookies_file.exists():
            try:
                jar = http.cookiejar.MozillaCookieJar(str(config.cookies_file))
                jar.load(ignore_discard=True, ignore_expires=True)
                self.session.cookies.update(jar)
            except Exception:
                pass

    def _auth_args(self) -> list[str]:
        args: list[str] = []
        has_custom_js = any(a == "--js-runtimes" or a.startswith("--js-runtimes=") for a in self.config.extra_ytdlp_args)
        if not has_custom_js:
            for rt_name, rt_path in self.js_runtimes:
                args.extend(["--js-runtimes", f"{rt_name}:{rt_path}"])
        if self.config.cookies_from_browser:
            args.extend(["--cookies-from-browser", self.config.cookies_from_browser])
        if self.config.cookies_file:
            args.extend(["--cookies", str(self.config.cookies_file)])
        if self.config.extra_ytdlp_args:
            args.extend(self.config.extra_ytdlp_args)
        return args

    def _run_ytdlp(self, args: list[str], allow_failure: bool = False) -> subprocess.CompletedProcess[str]:
        cmd = [*self.base_cmd, "--no-warnings", *self._auth_args(), *args]
        attempts = 1 if allow_failure else 2
        proc: subprocess.CompletedProcess[str] | None = None
        for attempt in range(attempts):
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if proc.returncode == 0 or allow_failure:
                return proc
            err = (proc.stderr or proc.stdout or "").strip()
            if "cookie" in err.lower() and self.config.has_auth_cookies:
                raise YouTubeError(
                    f"yt-dlp failed reading browser/file cookies: {err}\n"
                    "Tip: On Windows, Chrome/Edge may lock cookies while open; try closing the browser, "
                    "using Firefox, or exporting cookies.txt with --cookies."
                )
            if attempt < attempts - 1:
                time.sleep(2.0)
        assert proc is not None
        err = (proc.stderr or proc.stdout or "").strip()
        raise YouTubeError(f"yt-dlp exited with code {proc.returncode}: {err}")

    def fetch_flat_playlist(self, url: str, allow_failure: bool = False) -> dict[str, Any]:
        """Return parsed JSON metadata for a channel tab or playlist without downloading media."""
        proc = self._run_ytdlp(["--flat-playlist", "-J", url], allow_failure=allow_failure)
        if proc.returncode != 0 or not proc.stdout.strip():
            return {}
        try:
            return json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            if allow_failure:
                return {}
            raise YouTubeError(f"Invalid JSON from yt-dlp for {url}") from exc

    def fetch_channel_tabs(self) -> dict[str, Any]:
        """Fetch source catalog from either a YouTube playlist URL or a channel/artist home page."""
        source_type, normalized_url = classify_youtube_url(self.config.channel_url)

        liked_ids: set[str] | None = None
        if self.config.has_auth_cookies:
            ll_data = self.fetch_flat_playlist(
                "https://www.youtube.com/playlist?list=LL", allow_failure=True
            )
            entries = ll_data.get("entries") or []
            if entries:
                liked_ids = {e["id"] for e in entries if e.get("id")}

        if source_type == "playlist":
            pl_data = self.fetch_flat_playlist(normalized_url, allow_failure=False)
            entries = [e for e in (pl_data.get("entries") or []) if e.get("id")]
            detected_artist = _strip_topic_suffix(
                pl_data.get("channel") or pl_data.get("uploader")
            )
            if not detected_artist and entries:
                entry_channels = {
                    _strip_topic_suffix(e.get("channel") or e.get("uploader"))
                    for e in entries
                    if e.get("channel") or e.get("uploader")
                }
                if len(entry_channels) == 1:
                    detected_artist = next(iter(entry_channels))
                elif len(entry_channels) > 1:
                    detected_artist = "Various Artists"

            return {
                "source_type": "playlist",
                "channel_url": normalized_url,
                "detected_artist": detected_artist,
                "source_title": pl_data.get("title") or detected_artist,
                "releases": [pl_data] if pl_data else [],
                "videos": entries,
                "shorts": [],
                "liked_ids": liked_ids,
            }

        if source_type == "video":
            vid_data = self.fetch_flat_playlist(normalized_url, allow_failure=False)
            detected_artist = _strip_topic_suffix(
                vid_data.get("artist") or vid_data.get("channel") or vid_data.get("uploader")
            )
            entry = {
                "id": vid_data.get("id"),
                "title": vid_data.get("title"),
                "duration": vid_data.get("duration"),
                "channel": vid_data.get("channel") or vid_data.get("uploader"),
            }
            is_short = "/shorts/" in normalized_url.lower()
            return {
                "source_type": "video",
                "channel_url": normalized_url,
                "detected_artist": detected_artist,
                "source_title": detected_artist or vid_data.get("title"),
                "releases": [],
                "videos": [] if is_short else ([entry] if entry.get("id") else []),
                "shorts": [entry] if (is_short and entry.get("id")) else [],
                "liked_ids": liked_ids,
            }

        base = normalized_url
        releases_tab = self.fetch_flat_playlist(f"{base}/releases", allow_failure=True)
        playlists_tab = self.fetch_flat_playlist(f"{base}/playlists", allow_failure=True)
        videos_tab = self.fetch_flat_playlist(f"{base}/videos", allow_failure=True)
        shorts_tab = self.fetch_flat_playlist(f"{base}/shorts", allow_failure=True)

        detected_artist: str | None = None
        for tab in (releases_tab, videos_tab, playlists_tab, shorts_tab):
            cand = _strip_topic_suffix(tab.get("channel") or tab.get("uploader"))
            if cand:
                detected_artist = cand
                break

        releases: list[dict[str, Any]] = []
        seen_pids: set[str] = set()
        for tab in (releases_tab, playlists_tab):
            for entry in tab.get("entries") or []:
                pid = entry.get("id")
                if not pid or pid in seen_pids:
                    continue
                seen_pids.add(pid)
                pl_url = entry.get("url") or f"https://www.youtube.com/playlist?list={pid}"
                pl_data = self.fetch_flat_playlist(pl_url, allow_failure=True)
                if pl_data:
                    releases.append(pl_data)

        return {
            "source_type": "channel",
            "channel_url": base,
            "detected_artist": detected_artist,
            "source_title": detected_artist,
            "releases": releases,
            "videos": videos_tab.get("entries") or [],
            "shorts": shorts_tab.get("entries") or [],
            "liked_ids": liked_ids,
        }

    def fetch_video_info(self, video_id: str) -> dict[str, Any]:
        """Fetch complete metadata JSON for a single YouTube video/track."""
        url = f"https://www.youtube.com/watch?v={video_id}"
        proc = self._run_ytdlp(["-J", "--skip-download", "--no-playlist", url])
        try:
            return json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise YouTubeError(f"Invalid metadata JSON for video {video_id}") from exc

    def download_mp3(self, video_id: str, dest_mp3: Path) -> Path:
        """Download best audio stream and transcode to MP3 at configured bitrate."""
        dest_mp3.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://www.youtube.com/watch?v={video_id}"
        with tempfile.TemporaryDirectory(prefix="mm_audio_") as tmpdir:
            out_tpl = str(Path(tmpdir) / f"{video_id}.%(ext)s")
            self._run_ytdlp(
                [
                    "-f",
                    "bestaudio/best",
                    "-x",
                    "--audio-format",
                    "mp3",
                    "--audio-quality",
                    self.config.audio_bitrate,
                    "--ffmpeg-location",
                    self.ffmpeg_exe,
                    "--no-playlist",
                    "--no-part",
                    "-o",
                    out_tpl,
                    url,
                ]
            )
            produced = Path(tmpdir) / f"{video_id}.mp3"
            if not produced.exists():
                candidates = list(Path(tmpdir).glob("*.mp3"))
                if not candidates:
                    raise YouTubeError(f"Expected MP3 output missing for {video_id}")
                produced = candidates[0]
            shutil.move(str(produced), str(dest_mp3))
        return dest_mp3

    def download_mp4(self, video_id: str, dest_mp4: Path) -> Path:
        """Download best video + audio and remux/merge into MP4."""
        dest_mp4.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://www.youtube.com/watch?v={video_id}"
        with tempfile.TemporaryDirectory(prefix="mm_video_") as tmpdir:
            out_tpl = str(Path(tmpdir) / f"{video_id}.%(ext)s")
            self._run_ytdlp(
                [
                    "-f",
                    "bv*+ba/b",
                    "--merge-output-format",
                    "mp4",
                    "--ffmpeg-location",
                    self.ffmpeg_exe,
                    "--no-playlist",
                    "--no-part",
                    "-o",
                    out_tpl,
                    url,
                ]
            )
            produced = Path(tmpdir) / f"{video_id}.mp4"
            if not produced.exists():
                candidates = list(Path(tmpdir).glob("*.mp4"))
                if not candidates:
                    candidates = list(Path(tmpdir).glob("*.*"))
                if not candidates:
                    raise YouTubeError(f"Expected MP4 output missing for {video_id}")
                produced = candidates[0]
            shutil.move(str(produced), str(dest_mp4))
        return dest_mp4

    @staticmethod
    def candidate_thumbnail_urls(info: dict[str, Any]) -> list[str]:
        """Return candidate thumbnail URLs ordered from highest quality to lowest."""
        thumbs = info.get("thumbnails") or []
        urls: list[str] = []
        # Sort by resolution area descending when dimensions exist
        ranked = sorted(
            [t for t in thumbs if isinstance(t, dict) and t.get("url")],
            key=lambda t: (int(t.get("width") or 0) * int(t.get("height") or 0), int(t.get("preference") or 0)),
            reverse=True,
        )
        for t in ranked:
            u = str(t["url"])
            if u not in urls:
                urls.append(u)
        if info.get("thumbnail") and info["thumbnail"] not in urls:
            urls.insert(0, str(info["thumbnail"]))
        return urls

    def download_image_as_jpg(self, urls: list[str] | str, dest_jpg: Path) -> bool:
        """Download the first working candidate image URL and save it as a clean RGB JPEG."""
        url_list = [urls] if isinstance(urls, str) else [u for u in urls if u]
        if not url_list:
            return False
        dest_jpg.parent.mkdir(parents=True, exist_ok=True)
        for url in url_list:
            try:
                resp = self.session.get(url, timeout=15)
                if resp.status_code != 200 or not resp.content:
                    continue
                with Image.open(BytesIO(resp.content)) as img:
                    rgb = img.convert("RGB")
                    tmp_path = dest_jpg.with_name(f".{dest_jpg.name}.tmp")
                    rgb.save(tmp_path, format="JPEG", quality=95)
                    tmp_path.replace(dest_jpg)
                return True
            except Exception:
                continue
        return False

