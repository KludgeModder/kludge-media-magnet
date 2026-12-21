"""AIMP media player discovery, M3U8 playlist export, and playback/queue integration."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .utils import sanitize_filename


class AIMPError(RuntimeError):
    """Raised when AIMP cannot be found or invoked."""


def find_aimp_exe(custom_path: str | Path | None = None) -> Path | None:
    """Locate AIMP.exe from an explicit path, PATH, common install dirs, or Windows Registry."""
    if custom_path:
        p = Path(custom_path).expanduser()
        if p.is_file():
            return p

    on_path = shutil.which("AIMP") or shutil.which("AIMP.exe")
    if on_path:
        return Path(on_path)

    candidates: list[Path] = [
        Path(r"C:\Program Files\AIMP\AIMP.exe"),
        Path(r"C:\Program Files (x86)\AIMP\AIMP.exe"),
    ]
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        candidates.append(Path(local_app) / "Programs" / "AIMP" / "AIMP.exe")
        candidates.append(Path(local_app) / "AIMP" / "AIMP.exe")
    program_files = os.environ.get("ProgramFiles")
    if program_files:
        candidates.append(Path(program_files) / "AIMP" / "AIMP.exe")
    program_files_x86 = os.environ.get("ProgramFiles(x86)")
    if program_files_x86:
        candidates.append(Path(program_files_x86) / "AIMP" / "AIMP.exe")

    for cand in candidates:
        if cand.is_file():
            return cand

    if os.name == "nt":
        try:
            import winreg

            for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(
                        root,
                        r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\AIMP.exe",
                    ) as key:
                        val, _ = winreg.QueryValueEx(key, None)
                        if val and Path(val).is_file():
                            return Path(val)
                except OSError:
                    continue
        except ImportError:
            pass

    return None


def _write_m3u8(playlist_path: Path, entries: list[dict[str, Any]]) -> Path | None:
    """Write a UTF-8 M3U8 playlist with relative paths for AIMP."""
    valid_lines: list[str] = ["#EXTM3U"]
    count = 0
    base_dir = playlist_path.parent.resolve()
    for item in entries:
        media_str = item.get("mp3") or (item.get("files") or {}).get("mp3")
        if not media_str:
            continue
        media_path = Path(media_str)
        if not media_path.exists():
            continue
        try:
            rel = os.path.relpath(media_path.resolve(), base_dir)
        except ValueError:
            rel = str(media_path.resolve())
        dur = int(round(float(item.get("duration_sec") or -1)))
        artist = item.get("artist") or ""
        title = item.get("title") or media_path.stem
        display = f"{artist} - {title}" if artist else title
        valid_lines.append(f"#EXTINF:{dur},{display}")
        valid_lines.append(rel)
        count += 1

    if count == 0:
        return None

    playlist_path.parent.mkdir(parents=True, exist_ok=True)
    playlist_path.write_text("\n".join(valid_lines) + "\n", encoding="utf-8")
    return playlist_path


def export_m3u8_playlists(output_dir: Path, catalog_payload: dict[str, Any]) -> list[Path]:
    """Generate per-album and master UTF-8 .m3u8 playlists for seamless AIMP playback."""
    written: list[Path] = []
    items = catalog_payload.get("items") or []
    items_by_id = {
        i.get("youtube_id"): i
        for i in items
        if i.get("kind") in {"release_track", "single"} and i.get("youtube_id")
    }

    # Per-album playlists inside Releases/<Album>/<Album>.m3u8
    for rel in catalog_payload.get("releases") or []:
        tracks = rel.get("tracks") or []
        if not tracks:
            continue
        first_mp3 = next((t.get("mp3") for t in tracks if t.get("mp3")), None)
        if not first_mp3:
            continue
        album_dir = Path(first_mp3).parent
        album_name = sanitize_filename(rel.get("title") or album_dir.name)
        enriched = []
        for tr in tracks:
            full = items_by_id.get(tr.get("youtube_id"), {})
            enriched.append(
                {
                    "mp3": tr.get("mp3"),
                    "title": tr.get("title") or full.get("title"),
                    "artist": full.get("artist") or rel.get("artist"),
                    "duration_sec": full.get("duration_sec"),
                }
            )
        pl_path = _write_m3u8(album_dir / f"{album_name}.m3u8", enriched)
        if pl_path:
            written.append(pl_path)

    # Master playlist in <output_dir>/<Artist or Folder>.m3u8 (skip if an album playlist was already written directly in output_dir)
    audio_items = [i for i in items if i.get("kind") in {"release_track", "single"}]
    already_in_root = any(p.parent.resolve() == output_dir.resolve() for p in written)
    if audio_items and not already_in_root:
        master_label = sanitize_filename(catalog_payload.get("artist") or output_dir.name or "Music Magnet")
        master_path = _write_m3u8(output_dir / f"{master_label}.m3u8", audio_items)
        if master_path:
            written.append(master_path)

    return written


def send_to_aimp(
    paths: list[str | Path] | None = None,
    mode: str = "insert",
    custom_aimp_path: str | Path | None = None,
) -> dict[str, Any]:
    """Launch AIMP or send audio files/folders/playlists to AIMP via official CLI switches."""
    exe = find_aimp_exe(custom_aimp_path)
    if not exe:
        raise AIMPError("AIMP.exe was not found. Please browse to your AIMP installation path.")

    resolved_paths = [str(Path(p).resolve()) for p in (paths or []) if p and Path(p).exists()]
    mode_norm = (mode or "insert").strip().lower()

    if mode_norm == "launch" or not resolved_paths:
        cmd = [str(exe)]
    elif mode_norm == "add_play":
        cmd = [str(exe), "/ADD_PLAY", *resolved_paths]
    elif mode_norm == "file" or mode_norm == "open":
        cmd = [str(exe), "/FILE", *resolved_paths]
    else:
        # Default: /INSERT adds files/playlists to the active AIMP playlist
        cmd = [str(exe), "/INSERT", *resolved_paths]

    subprocess.Popen(cmd, close_fds=True)
    return {
        "aimp_exe": str(exe),
        "mode": mode_norm,
        "count": len(resolved_paths),
        "paths": resolved_paths,
    }


_CONTROL_SWITCHES = {
    "play": "/PLAY",
    "pause": "/PAUSE",
    "playpause": "/PLAYPAUSE",
    "stop": "/STOP",
    "next": "/NEXT",
    "prev": "/PREV",
}


def aimp_control(action: str, custom_aimp_path: str | Path | None = None) -> dict[str, Any]:
    """Send a playback control command (/PLAY, /PAUSE, /STOP, /NEXT, /PREV) to AIMP."""
    switch = _CONTROL_SWITCHES.get((action or "").strip().lower())
    if not switch:
        raise AIMPError(f"Unsupported AIMP control action: {action}")
    exe = find_aimp_exe(custom_aimp_path)
    if not exe:
        raise AIMPError("AIMP.exe was not found.")
    subprocess.Popen([str(exe), switch], close_fds=True)
    return {"aimp_exe": str(exe), "action": action.lower(), "switch": switch}
