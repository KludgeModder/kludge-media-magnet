"""FastAPI local web server for Media Magnet UI with live SSE logs, AIMP, and VLC integration."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import mimetypes
import os
import queue
import re
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__
from ..aimp import AIMPError, aimp_control, find_aimp_exe, send_to_aimp
from ..catalog import CatalogSyncRunner
from ..config import SyncConfig
from ..metadata_providers import ExternalMetadataProvider
from ..utils import atomic_write_json, read_json
from ..vlc import VLCError, export_video_m3u8_playlist, find_vlc_exe, send_to_vlc
from ..youtube import (
    YouTubeClient,
    YouTubeError,
    classify_youtube_url,
    find_ffmpeg_exe,
    find_js_runtimes,
    find_ytdlp_cmd,
)
from .lifecycle import ServerLifecycle

PACKAGE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"
ASSETS_DIR = PACKAGE_DIR / "assets"
SETTINGS_PATH = Path.home() / ".media_magnet" / "ui_settings.json"
LEGACY_SETTINGS_PATH = Path.home() / ".music_magnet" / "ui_settings.json"

logger = logging.getLogger("media_magnet")


def _default_music_dir() -> str:
    home_music = Path.home() / "Music"
    if home_music.is_dir():
        return str(home_music)
    return str(Path.cwd())


def _default_settings() -> dict[str, Any]:
    detected_aimp = find_aimp_exe()
    detected_vlc = find_vlc_exe()
    return {
        "theme": "aimp",
        "output_dir": _default_music_dir(),
        "auto_subfolder": True,
        "cookies_mode": "none",
        "cookies_file": "",
        "cookies_browser": "firefox",
        "content_preset": "everything",
        "download_releases": True,
        "download_singles": True,
        "download_videos": True,
        "download_shorts": True,
        "extract_shorts_audio": False,
        "audio_bitrate": "320K",
        "assign_external_albums": True,
        "aimp_path": str(detected_aimp) if detected_aimp else "",
        "aimp_auto_send": True,
        "aimp_send_mode": "insert",
        "vlc_path": str(detected_vlc) if detected_vlc else "",
        "vlc_auto_send": False,
        "vlc_send_mode": "play",
        "recent": [],
    }


def load_settings(path: Path = SETTINGS_PATH) -> dict[str, Any]:
    defaults = _default_settings()
    stored = read_json(path, None)
    # Seamless one-time migration from legacy ~/.music_magnet/ui_settings.json
    if stored is None and path == SETTINGS_PATH and LEGACY_SETTINGS_PATH.is_file():
        stored = read_json(LEGACY_SETTINGS_PATH, {})
        if isinstance(stored, dict) and stored:
            atomic_write_json(path, stored)
    if isinstance(stored, dict):
        defaults.update(stored)
    # Refresh AIMP/VLC detection if saved path is empty or missing
    if not defaults.get("aimp_path") or not Path(defaults["aimp_path"]).is_file():
        detected = find_aimp_exe()
        if detected:
            defaults["aimp_path"] = str(detected)
    if not defaults.get("vlc_path") or not Path(defaults["vlc_path"]).is_file():
        detected_v = find_vlc_exe()
        if detected_v:
            defaults["vlc_path"] = str(detected_v)
    return defaults


def save_settings(data: dict[str, Any], path: Path = SETTINGS_PATH) -> dict[str, Any]:
    current = load_settings(path)
    current.update(data)
    atomic_write_json(path, current)
    return current


class _EventHub:
    """Thread-safe pub/sub queue broadcasting logs and progress to SSE clients."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[queue.Queue[dict[str, Any]]] = []
        self._recent_logs: list[dict[str, Any]] = []

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=500)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def active_clients(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def recent_logs(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._recent_logs)

    def clear_logs(self) -> None:
        with self._lock:
            self._recent_logs.clear()

    def publish(self, event_type: str, payload: dict[str, Any]) -> None:
        msg = {"type": event_type, "data": payload}
        with self._lock:
            if event_type == "log":
                self._recent_logs.append(payload)
                if len(self._recent_logs) > 400:
                    self._recent_logs = self._recent_logs[-400:]
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait(msg)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(msg)
                except Exception:
                    pass


class _UILogHandler(logging.Handler):
    """Forward media_magnet log records to the web SSE hub."""

    def __init__(self, hub: _EventHub) -> None:
        super().__init__()
        self.hub = hub

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.hub.publish(
                "log",
                {
                    "ts": datetime.now().strftime("%H:%M:%S"),
                    "level": record.levelname,
                    "message": record.getMessage(),
                },
            )
        except Exception:
            pass


class SyncRequest(BaseModel):
    url: str
    artist_name: str = ""
    output_dir: str = ""
    auto_subfolder: bool = True
    cookies_mode: str = "none"  # none | file | browser
    cookies_file: str = ""
    cookies_browser: str = "firefox"
    content_preset: str = "everything"  # everything | audio | video | custom
    download_releases: bool = True
    download_singles: bool = True
    download_videos: bool = True
    download_shorts: bool = True
    extract_shorts_audio: bool = False
    audio_bitrate: str = "320K"
    assign_external_albums: bool = True
    refresh_metadata: bool = False
    refresh_external_db: bool = False
    force_redownload: bool = False
    limit: int | None = None
    aimp_auto_send: bool = False
    aimp_send_mode: str = "insert"
    aimp_path: str = ""
    vlc_auto_send: bool = False
    vlc_send_mode: str = "play"
    vlc_path: str = ""


class PreviewRequest(BaseModel):
    url: str
    artist_name: str = ""
    output_dir: str = ""
    auto_subfolder: bool = True
    cookies_mode: str = "none"
    cookies_file: str = ""
    cookies_browser: str = "firefox"
    assign_external_albums: bool = True


class SettingsUpdate(BaseModel):
    theme: str | None = None
    output_dir: str | None = None
    auto_subfolder: bool | None = None
    cookies_mode: str | None = None
    cookies_file: str | None = None
    cookies_browser: str | None = None
    content_preset: str | None = None
    download_releases: bool | None = None
    download_singles: bool | None = None
    download_videos: bool | None = None
    download_shorts: bool | None = None
    extract_shorts_audio: bool | None = None
    audio_bitrate: str | None = None
    assign_external_albums: bool | None = None
    aimp_path: str | None = None
    aimp_auto_send: bool | None = None
    aimp_send_mode: str | None = None
    vlc_path: str | None = None
    vlc_auto_send: bool | None = None
    vlc_send_mode: str | None = None


class BrowseFileRequest(BaseModel):
    title: str = "Select File"
    initial_dir: str = ""
    filetypes: list[list[str]] = Field(default_factory=lambda: [["All files", "*.*"]])


class BrowseFolderRequest(BaseModel):
    title: str = "Select Destination Folder"
    initial_dir: str = ""


class OpenFolderRequest(BaseModel):
    path: str


class AIMPSendRequest(BaseModel):
    paths: list[str] = Field(default_factory=list)
    output_dir: str = ""
    mode: str = "insert"  # insert | add_play | open | launch
    aimp_path: str = ""


class AIMPControlRequest(BaseModel):
    action: str  # play | pause | playpause | stop | next | prev
    aimp_path: str = ""


class VLCSendRequest(BaseModel):
    paths: list[str] = Field(default_factory=list)
    output_dir: str = ""
    mode: str = "play"  # play | enqueue | loop | launch
    vlc_path: str = ""


def _build_sync_config(req: SyncRequest | PreviewRequest, *, dry_run: bool = False) -> SyncConfig:
    raw_url = (req.url or "").strip()
    if not raw_url:
        raise ValueError("Please enter a YouTube channel, playlist, or video URL.")

    base_out = Path(req.output_dir.strip()).expanduser() if req.output_dir.strip() else Path(_default_music_dir())
    auto_artist = not bool(req.artist_name.strip())
    cookies_file = None
    cookies_browser = None
    if req.cookies_mode == "file" and req.cookies_file.strip():
        cookies_file = Path(req.cookies_file.strip()).expanduser()
    elif req.cookies_mode == "browser" and req.cookies_browser.strip():
        cookies_browser = req.cookies_browser.strip()

    if isinstance(req, PreviewRequest):
        return SyncConfig(
            channel_url=raw_url,
            output_dir=base_out,
            artist_name=req.artist_name.strip(),
            auto_output_dir=req.auto_subfolder,
            auto_artist_name=auto_artist,
            cookies_from_browser=cookies_browser,
            cookies_file=cookies_file,
            assign_external_albums=req.assign_external_albums,
            dry_run=True,
        )

    return SyncConfig(
        channel_url=raw_url,
        output_dir=base_out,
        artist_name=req.artist_name.strip(),
        auto_output_dir=req.auto_subfolder,
        auto_artist_name=auto_artist,
        audio_bitrate=req.audio_bitrate or "320K",
        cookies_from_browser=cookies_browser,
        cookies_file=cookies_file,
        download_releases=req.download_releases,
        download_singles=req.download_singles,
        download_videos=req.download_videos,
        download_shorts=req.download_shorts,
        extract_shorts_audio=req.extract_shorts_audio,
        assign_external_albums=req.assign_external_albums,
        refresh_metadata=req.refresh_metadata,
        refresh_external_db=req.refresh_external_db,
        force_redownload=req.force_redownload,
        dry_run=dry_run,
        limit=req.limit if (req.limit and req.limit > 0) else None,
    )


def _open_native_dialog(kind: str, title: str, initial_dir: str, filetypes: list[tuple[str, str]] | None = None) -> str:
    """Open a native OS file or folder dialog using tkinter."""
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass

    init = initial_dir if (initial_dir and Path(initial_dir).exists()) else str(Path.home())
    try:
        if kind == "folder":
            selected = filedialog.askdirectory(parent=root, title=title, initialdir=init)
        else:
            selected = filedialog.askopenfilename(
                parent=root,
                title=title,
                initialdir=init,
                filetypes=filetypes or [("All files", "*.*")],
            )
        return str(Path(selected)) if selected else ""
    finally:
        root.destroy()


def _detect_environment(aimp_custom: str = "", vlc_custom: str = "") -> dict[str, Any]:
    ytdlp_ok = False
    ytdlp_info = ""
    try:
        cmd = find_ytdlp_cmd()
        ytdlp_ok = True
        ytdlp_info = " ".join(cmd)
    except YouTubeError as exc:
        ytdlp_info = str(exc)

    ffmpeg_ok = False
    ffmpeg_info = ""
    try:
        ffmpeg_info = find_ffmpeg_exe()
        ffmpeg_ok = True
    except YouTubeError as exc:
        ffmpeg_info = str(exc)

    aimp_exe = find_aimp_exe(aimp_custom or None)
    vlc_exe = find_vlc_exe(vlc_custom or None)
    js_rts = find_js_runtimes()
    return {
        "version": __version__,
        "ytdlp": {"ok": ytdlp_ok, "path": ytdlp_info},
        "ffmpeg": {"ok": ffmpeg_ok, "path": ffmpeg_info},
        "js_runtime": {
            "ok": len(js_rts) > 0,
            "path": ", ".join(f"{n}:{p}" for n, p in js_rts),
        },
        "aimp": {"ok": aimp_exe is not None, "path": str(aimp_exe) if aimp_exe else ""},
        "vlc": {"ok": vlc_exe is not None, "path": str(vlc_exe) if vlc_exe else ""},
    }


def _collect_aimp_targets_for_output(output_dir: Path) -> list[Path]:
    """Prefer generated audio .m3u8 playlist (excluding video-only playlists), else MP3s."""
    if not output_dir.exists():
        return []
    m3u8s = sorted(p for p in output_dir.glob("*.m3u8") if not p.stem.lower().endswith("- videos"))
    if m3u8s:
        return [m3u8s[0]]
    mp3s: list[Path] = sorted(output_dir.glob("*.mp3"))
    for sub in (output_dir / "Releases", output_dir / "Singles"):
        if sub.exists():
            mp3s.extend(sorted(sub.rglob("*.mp3")))
    return mp3s


def _collect_vlc_targets_for_output(output_dir: Path) -> list[Path]:
    """Return or generate a video-only .m3u8 playlist for VLC from an archive folder."""
    if not output_dir.exists():
        return []
    cat_file = output_dir / "catalog.json"
    cat_data = read_json(cat_file, {}) if cat_file.is_file() else {}
    video_pl = export_video_m3u8_playlist(output_dir, cat_data if isinstance(cat_data, dict) else None)
    if video_pl and video_pl.is_file():
        return [video_pl]
    return []


def create_app(*, settings_path: Path = SETTINGS_PATH, allow_auto_shutdown: bool = True) -> FastAPI:
    app = FastAPI(title="Media Magnet", version=__version__)

    @app.middleware("http")
    async def _no_cache_ui(request, call_next):
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
            response.headers["Pragma"] = "no-cache"
        return response
    hub = _EventHub()
    ui_log_handler = _UILogHandler(hub)
    if not any(isinstance(h, _UILogHandler) for h in logger.handlers):
        logger.addHandler(ui_log_handler)
    logger.setLevel(logging.INFO)

    state_lock = threading.Lock()
    job_state: dict[str, Any] = {
        "running": False,
        "phase": "idle",
        "message": "Ready",
        "current": 0,
        "total": 0,
        "percent": 0.0,
        "item_title": "",
        "kind": "",
        "url": "",
        "output_dir": "",
        "last_result": None,
        "last_error": None,
    }
    cancel_event = threading.Event()
    lifecycle = ServerLifecycle(allow_auto_shutdown=allow_auto_shutdown, cancel_event=cancel_event)
    app.state.lifecycle = lifecycle

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    if ASSETS_DIR.is_dir():
        app.mount("/assets", StaticFiles(directory=str(ASSETS_DIR)), name="assets")

    def _update_job(**kwargs: Any) -> dict[str, Any]:
        with state_lock:
            job_state.update(kwargs)
            snapshot = dict(job_state)
        hub.publish("status", snapshot)
        return snapshot

    @app.get("/", response_class=HTMLResponse)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/favicon.ico")
    def favicon() -> FileResponse:
        ico = ASSETS_DIR / "media_magnet.ico"
        if ico.is_file():
            return FileResponse(ico, media_type="image/x-icon")
        return FileResponse(ASSETS_DIR / "media_magnet.svg", media_type="image/svg+xml")

    @app.get("/api/state")
    def api_state() -> dict[str, Any]:
        settings = load_settings(settings_path)
        with state_lock:
            job = dict(job_state)
        return {
            "env": _detect_environment(settings.get("aimp_path", ""), settings.get("vlc_path", "")),
            "settings": settings,
            "job": job,
            "logs": hub.recent_logs(),
        }

    @app.post("/api/settings")
    def api_save_settings(payload: SettingsUpdate) -> dict[str, Any]:
        updates = {k: v for k, v in payload.model_dump().items() if v is not None}
        saved = save_settings(updates, settings_path)
        return {
            "settings": saved,
            "env": _detect_environment(saved.get("aimp_path", ""), saved.get("vlc_path", "")),
        }

    @app.get("/api/classify")
    def api_classify(url: str = Query("")) -> dict[str, Any]:
        if not url.strip():
            return {"valid": False, "source_type": None, "normalized_url": ""}
        try:
            source_type, norm = classify_youtube_url(url)
            return {"valid": True, "source_type": source_type, "normalized_url": norm}
        except YouTubeError as exc:
            return {"valid": False, "source_type": None, "error": str(exc)}

    @app.get("/api/check-cookies")
    def api_check_cookies(path: str = Query("")) -> dict[str, Any]:
        p = Path(path.strip()).expanduser() if path.strip() else None
        if not p or not p.is_file():
            return {"exists": False, "valid_format": False, "line_count": 0}
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
            lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
            has_yt = any("youtube.com" in ln.lower() for ln in lines)
            return {
                "exists": True,
                "valid_format": len(lines) > 0,
                "has_youtube": has_yt,
                "cookie_count": len(lines),
            }
        except OSError:
            return {"exists": False, "valid_format": False, "cookie_count": 0}

    @app.post("/api/browse/folder")
    def api_browse_folder(req: BrowseFolderRequest) -> dict[str, str]:
        selected = _open_native_dialog("folder", req.title, req.initial_dir)
        return {"path": selected}

    @app.post("/api/browse/file")
    def api_browse_file(req: BrowseFileRequest) -> dict[str, str]:
        ftypes = [(pair[0], pair[1]) for pair in req.filetypes if len(pair) == 2]
        selected = _open_native_dialog("file", req.title, req.initial_dir, ftypes)
        return {"path": selected}

    @app.post("/api/open-folder")
    def api_open_folder(req: OpenFolderRequest) -> dict[str, Any]:
        target = Path(req.path.strip()).expanduser()
        if not target.exists():
            raise HTTPException(status_code=404, detail=f"Folder does not exist: {target}")
        if os.name == "nt":
            os.startfile(str(target))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])
        return {"opened": str(target)}

    @app.post("/api/preview")
    def api_preview(req: PreviewRequest) -> dict[str, Any]:
        try:
            cfg = _build_sync_config(req, dry_run=True)
            yt = YouTubeClient(cfg)
            ext = ExternalMetadataProvider(cfg, session=yt.session)
            runner = CatalogSyncRunner(cfg, yt, ext, session=yt.session)
            result = runner.run()
            return result
        except (ValueError, YouTubeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.post("/api/sync/start")
    def api_sync_start(req: SyncRequest) -> dict[str, Any]:
        with state_lock:
            if job_state["running"]:
                raise HTTPException(status_code=409, detail="A sync job is already running.")

        try:
            cfg = _build_sync_config(req, dry_run=False)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        # Persist form preferences
        save_settings(
            {
                "output_dir": req.output_dir or _default_music_dir(),
                "auto_subfolder": req.auto_subfolder,
                "cookies_mode": req.cookies_mode,
                "cookies_file": req.cookies_file,
                "cookies_browser": req.cookies_browser,
                "content_preset": req.content_preset,
                "download_releases": req.download_releases,
                "download_singles": req.download_singles,
                "download_videos": req.download_videos,
                "download_shorts": req.download_shorts,
                "extract_shorts_audio": req.extract_shorts_audio,
                "audio_bitrate": req.audio_bitrate,
                "assign_external_albums": req.assign_external_albums,
                "aimp_auto_send": req.aimp_auto_send,
                "aimp_send_mode": req.aimp_send_mode,
                "aimp_path": req.aimp_path or load_settings(settings_path).get("aimp_path", ""),
                "vlc_auto_send": req.vlc_auto_send,
                "vlc_send_mode": req.vlc_send_mode,
                "vlc_path": req.vlc_path or load_settings(settings_path).get("vlc_path", ""),
            },
            settings_path,
        )

        cancel_event.clear()
        hub.clear_logs()
        _update_job(
            running=True,
            phase="starting",
            message="Initializing sync...",
            current=0,
            total=0,
            percent=0.0,
            item_title="",
            kind="",
            url=req.url.strip(),
            output_dir=str(cfg.output_dir),
            last_error=None,
            last_result=None,
        )

        def _worker() -> None:
            try:
                yt = YouTubeClient(cfg)
                ext = ExternalMetadataProvider(cfg, session=yt.session)
                runner = CatalogSyncRunner(
                    cfg,
                    yt,
                    ext,
                    session=yt.session,
                    progress_callback=lambda p: _update_job(
                        phase=p.get("phase", "syncing"),
                        message=p.get("message", ""),
                        current=p.get("current", 0),
                        total=p.get("total", 0),
                        percent=p.get("percent", 0.0),
                        item_title=p.get("item_title") or "",
                        kind=p.get("kind") or "",
                        output_dir=str(cfg.output_dir),
                    ),
                    cancel_event=cancel_event,
                )
                result = runner.run()

                # Record in recent history
                cur_settings = load_settings(settings_path)
                recent = [
                    r
                    for r in (cur_settings.get("recent") or [])
                    if r.get("output_dir") != str(cfg.output_dir)
                ]
                recent.insert(
                    0,
                    {
                        "url": req.url.strip(),
                        "artist": result.get("artist") or cfg.artist_name or cfg.output_dir.name,
                        "output_dir": str(cfg.output_dir),
                        "synced_at": result.get("synced_at") or datetime.now(timezone.utc).isoformat(),
                        "summary": result.get("summary") or {},
                    },
                )
                save_settings({"recent": recent[:15]}, settings_path)

                aimp_sent = None
                if req.aimp_auto_send and not result.get("cancelled"):
                    targets = _collect_aimp_targets_for_output(cfg.output_dir)
                    if targets:
                        try:
                            aimp_sent = send_to_aimp(
                                targets,
                                mode=req.aimp_send_mode or "insert",
                                custom_aimp_path=req.aimp_path or cur_settings.get("aimp_path") or None,
                            )
                            logger.info("Sent %d item(s) to AIMP (%s)", len(targets), req.aimp_send_mode)
                        except AIMPError as exc:
                            logger.warning("AIMP auto-send skipped: %s", exc)

                vlc_sent = None
                if req.vlc_auto_send and not result.get("cancelled"):
                    v_targets = _collect_vlc_targets_for_output(cfg.output_dir)
                    if v_targets:
                        try:
                            vlc_sent = send_to_vlc(
                                v_targets,
                                mode=req.vlc_send_mode or "play",
                                custom_vlc_path=req.vlc_path or cur_settings.get("vlc_path") or None,
                            )
                            logger.info("Sent video playlist to VLC (%s)", req.vlc_send_mode)
                        except VLCError as exc:
                            logger.warning("VLC auto-send skipped: %s", exc)

                result_summary = {
                    "output_dir": str(cfg.output_dir),
                    "artist": result.get("artist"),
                    "cancelled": bool(result.get("cancelled")),
                    "summary": result.get("summary") or {},
                    "playlists": result.get("playlists") or [],
                    "video_playlist": result.get("video_playlist"),
                    "aimp_sent": aimp_sent,
                    "vlc_sent": vlc_sent,
                }
                _update_job(
                    running=False,
                    phase="cancelled" if result.get("cancelled") else "complete",
                    message="Sync stopped by user." if result.get("cancelled") else "Sync complete!",
                    percent=100.0 if not result.get("cancelled") else job_state.get("percent", 0.0),
                    output_dir=str(cfg.output_dir),
                    last_result=result_summary,
                )
            except Exception as exc:
                logger.error("Sync failed: %s", exc)
                _update_job(
                    running=False,
                    phase="error",
                    message=f"Error: {exc}",
                    last_error=str(exc),
                )

        threading.Thread(target=_worker, name="media-magnet-sync", daemon=True).start()
        return {"started": True}

    @app.post("/api/sync/cancel")
    def api_sync_cancel() -> dict[str, Any]:
        cancel_event.set()
        logger.warning("Cancellation requested — finishing current item...")
        _update_job(message="Stopping after current item...")
        return {"cancelling": True}

    @app.post("/api/logs/clear")
    def api_clear_logs() -> dict[str, bool]:
        hub.clear_logs()
        return {"cleared": True}

    @app.get("/api/catalog")
    def api_catalog(output_dir: str = Query("")) -> dict[str, Any]:
        target_dir = Path(output_dir.strip()).expanduser() if output_dir.strip() else None
        if not target_dir:
            raise HTTPException(status_code=400, detail="output_dir is required.")
        cat_file = target_dir / "catalog.json"
        if not cat_file.is_file():
            return {"exists": False, "output_dir": str(target_dir), "releases": [], "items": []}
        data = read_json(cat_file, {})
        if not isinstance(data, dict):
            return {"exists": False, "output_dir": str(target_dir), "releases": [], "items": []}
        data["exists"] = True
        return data

    @app.get("/api/image")
    def api_image(path: str = Query("")) -> FileResponse:
        p = Path(path.strip()).expanduser() if path.strip() else None
        if not p or not p.is_file() or p.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
            raise HTTPException(status_code=404, detail="Image not found.")
        return FileResponse(p)

    @app.get("/api/media")
    def api_media(path: str = Query("")) -> FileResponse:
        p = Path(path.strip()).expanduser() if path.strip() else None
        allowed = {".mp4", ".webm", ".mkv", ".mov", ".mp3", ".m4a"}
        if not p or not p.is_file() or p.suffix.lower() not in allowed:
            raise HTTPException(status_code=404, detail="Media file not found.")
        media_type, _ = mimetypes.guess_type(str(p))
        return FileResponse(p, media_type=media_type or "application/octet-stream")

    @app.get("/api/subtitles")
    def api_subtitles(path: str = Query("")) -> PlainTextResponse:
        p = Path(path.strip()).expanduser() if path.strip() else None
        if not p or not p.is_file() or p.suffix.lower() not in {".srt", ".vtt"}:
            raise HTTPException(status_code=404, detail="Subtitle file not found.")
        raw = p.read_text(encoding="utf-8", errors="replace")
        if p.suffix.lower() == ".vtt":
            vtt = raw
        else:
            # Convert SRT timestamps (HH:MM:SS,mmm -> HH:MM:SS.mmm) to WebVTT
            converted = re.sub(
                r"(\d{2}:\d{2}:\d{2}),(\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}),(\d{3})",
                r"\1.\2 --> \3.\4",
                raw,
            )
            vtt = "WEBVTT\n\n" + converted.lstrip("\ufeff")
        return PlainTextResponse(vtt, media_type="text/vtt; charset=utf-8")

    @app.post("/api/open-file")
    def api_open_file(req: OpenFolderRequest) -> dict[str, Any]:
        target = Path(req.path.strip()).expanduser()
        if not target.is_file():
            raise HTTPException(status_code=404, detail=f"File does not exist: {target}")
        if os.name == "nt":
            os.startfile(str(target))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])
        return {"opened": str(target)}

    @app.post("/api/aimp/send")
    def api_aimp_send(req: AIMPSendRequest) -> dict[str, Any]:
        settings = load_settings(settings_path)
        aimp_path = req.aimp_path or settings.get("aimp_path") or None
        targets: list[Path] = [Path(p) for p in req.paths if p]
        if not targets and req.output_dir:
            targets = _collect_aimp_targets_for_output(Path(req.output_dir).expanduser())
        try:
            return send_to_aimp(targets, mode=req.mode, custom_aimp_path=aimp_path)
        except AIMPError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/aimp/control")
    def api_aimp_control(req: AIMPControlRequest) -> dict[str, Any]:
        settings = load_settings(settings_path)
        aimp_path = req.aimp_path or settings.get("aimp_path") or None
        try:
            return aimp_control(req.action, custom_aimp_path=aimp_path)
        except AIMPError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/vlc/send")
    def api_vlc_send(req: VLCSendRequest) -> dict[str, Any]:
        settings = load_settings(settings_path)
        vlc_path = req.vlc_path or settings.get("vlc_path") or None
        targets: list[Path] = [Path(p) for p in req.paths if p]
        if not targets and req.output_dir:
            targets = _collect_vlc_targets_for_output(Path(req.output_dir).expanduser())
            if not targets and req.mode != "launch":
                raise HTTPException(status_code=404, detail="No MP4 videos or shorts found in this folder.")
        try:
            return send_to_vlc(targets, mode=req.mode, custom_vlc_path=vlc_path)
        except VLCError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/health")
    def api_health() -> dict[str, Any]:
        return {"ok": not lifecycle.is_shutting_down(), "version": __version__}

    @app.get("/api/events")
    async def api_events() -> StreamingResponse:
        lifecycle.on_client_connect()
        sub_q = hub.subscribe()

        async def _stream():
            try:
                yield f"event: hello\ndata: {json.dumps({'ok': True})}\n\n"
                while not lifecycle.is_shutting_down():
                    try:
                        msg = await asyncio.to_thread(sub_q.get, True, 1.5)
                        yield f"event: {msg['type']}\ndata: {json.dumps(msg['data'])}\n\n"
                    except queue.Empty:
                        yield ": keepalive\n\n"
            finally:
                hub.unsubscribe(sub_q)
                lifecycle.on_client_disconnect(grace_seconds=3.5)

        return StreamingResponse(_stream(), media_type="text/event-stream")

    @app.post("/api/shutdown")
    def api_shutdown() -> dict[str, Any]:
        scheduled = lifecycle.schedule_shutdown(grace_seconds=1.5)
        return {"scheduled": scheduled}

    return app


def _launch_app_window(url: str) -> str:
    """Open the Media Magnet URL in a standalone Chrome/Edge --app= window without flashing a console."""
    candidates = [
        ("Chrome", Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")),
        ("Chrome", Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe")),
        ("Edge", Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")),
        ("Edge", Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe")),
    ]
    for name, exe in candidates:
        if exe.is_file():
            subprocess.Popen([str(exe), f"--app={url}"], close_fds=True)
            return f"{name} (--app mode)"
    import webbrowser

    webbrowser.open(url)
    return "default browser"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="media-magnet-ui", description="Launch Media Magnet local web UI.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8766, help="Bind port (default: 8766)")
    parser.add_argument("--open-browser", action="store_true", help="Open the standalone Media Magnet app window once ready")
    parser.add_argument("--no-auto-shutdown", action="store_true", help="Keep server running after window closes")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    url = f"http://{args.host}:{args.port}"
    settings = load_settings()
    env = _detect_environment(settings.get("aimp_path", ""), settings.get("vlc_path", ""))
    logger.info("Media Magnet v%s local engine starting on %s", __version__, url)
    logger.info("  yt-dlp:     %s", env["ytdlp"]["path"] if env["ytdlp"]["ok"] else "NOT FOUND")
    logger.info("  FFmpeg:     %s", env["ffmpeg"]["path"] if env["ffmpeg"]["ok"] else "NOT FOUND")
    logger.info("  JS Runtime: %s", env["js_runtime"]["path"] if env["js_runtime"]["ok"] else "NOT FOUND")
    logger.info("  AIMP:       %s", env["aimp"]["path"] if env["aimp"]["ok"] else "Not detected")
    logger.info("  VLC:        %s", env["vlc"]["path"] if env["vlc"]["ok"] else "Not detected")

    app = create_app(allow_auto_shutdown=not args.no_auto_shutdown)
    config = uvicorn.Config(app, host=args.host, port=args.port, log_level="info")
    server = uvicorn.Server(config)
    app.state.lifecycle.register_server(server)

    if args.open_browser:
        def _open_when_ready() -> None:
            import time

            for _ in range(40):
                if server.started:
                    break
                time.sleep(0.1)
            mode = _launch_app_window(url)
            logger.info("Opened Media Magnet window via %s -> %s", mode, url)

        threading.Thread(target=_open_when_ready, name="media-magnet-browser", daemon=True).start()

    server.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
