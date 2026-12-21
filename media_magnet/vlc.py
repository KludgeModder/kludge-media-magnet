"""VLC media player discovery, video-only M3U8 playlist export, and playback/queue integration."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .utils import sanitize_filename


class VLCError(RuntimeError):
    """Raised when VLC cannot be found or invoked."""


def find_vlc_exe(custom_path: str | Path | None = None) -> Path | None:
    """Locate vlc.exe from an explicit path, PATH, common install dirs, or Windows Registry."""
    if custom_path:
        p = Path(custom_path).expanduser()
        if p.is_file():
            return p

    on_path = shutil.which("vlc") or shutil.which("vlc.exe")
    if on_path:
        return Path(on_path)

    candidates: list[Path] = [
        Path(r"C:\Program Files\VideoLAN\VLC\vlc.exe"),
        Path(r"C:\Program Files (x86)\VideoLAN\VLC\vlc.exe"),
    ]
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        candidates.append(Path(local_app) / "Programs" / "VideoLAN" / "VLC" / "vlc.exe")
    program_files = os.environ.get("ProgramFiles")
    if program_files:
        candidates.append(Path(program_files) / "VideoLAN" / "VLC" / "vlc.exe")
    program_files_x86 = os.environ.get("ProgramFiles(x86)")
    if program_files_x86:
        candidates.append(Path(program_files_x86) / "VideoLAN" / "VLC" / "vlc.exe")

    for cand in candidates:
        if cand.is_file():
            return cand

    if os.name == "nt":
        try:
            import winreg

            for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                for subkey in (
                    r"SOFTWARE\VideoLAN\VLC",
                    r"SOFTWARE\WOW6432Node\VideoLAN\VLC",
                    r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\vlc.exe",
                ):
                    try:
                        with winreg.OpenKey(root, subkey) as key:
                            val, _ = winreg.QueryValueEx(key, None)
                            if val and Path(val).is_file():
                                return Path(val)
                    except OSError:
                        continue
        except ImportError:
            pass

    return None


def export_video_m3u8_playlist(output_dir: Path, catalog_payload: dict[str, Any] | None = None) -> Path | None:
    """Write a video-only UTF-8 .m3u8 playlist (<Name> - Videos.m3u8) for VLC."""
    base_dir = output_dir.resolve()
    entries: list[tuple[Path, int, str]] = []
    seen: set[Path] = set()

    if catalog_payload and isinstance(catalog_payload, dict):
        for item in catalog_payload.get("items") or []:
            if item.get("kind") not in {"video", "short"}:
                continue
            mp4_str = (item.get("files") or {}).get("mp4")
            if not mp4_str:
                continue
            mp4_path = Path(mp4_str)
            if not mp4_path.is_file():
                continue
            resolved = mp4_path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            dur = int(round(float(item.get("duration_sec") or -1)))
            title = item.get("title") or mp4_path.stem
            entries.append((resolved, dur, title))

    # Fallback: scan Videos/ and Shorts/ directly if catalog_payload had none or wasn't supplied
    if not entries:
        for sub in (output_dir / "Videos", output_dir / "Shorts"):
            if sub.is_dir():
                for mp4_path in sorted(sub.glob("*.mp4")):
                    resolved = mp4_path.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        entries.append((resolved, -1, mp4_path.stem))

    if not entries:
        return None

    lines = ["#EXTM3U"]
    for resolved, dur, title in entries:
        try:
            rel = os.path.relpath(resolved, base_dir)
        except ValueError:
            rel = str(resolved)
        lines.append(f"#EXTINF:{dur},{title}")
        lines.append(rel)

    label = sanitize_filename(output_dir.name or "Media Magnet")
    playlist_path = output_dir / f"{label} - Videos.m3u8"
    playlist_path.parent.mkdir(parents=True, exist_ok=True)
    playlist_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return playlist_path


def get_vlc_skin_path() -> Path | None:
    """Return the bundled Media Magnet / AIMP VLC skin (.vlt) path if present."""
    skin = Path(__file__).resolve().parent / "assets" / "vlc_skin" / "media_magnet_aimp.vlt"
    return skin if skin.is_file() else None


def send_to_vlc(
    paths: list[str | Path] | None = None,
    mode: str = "play",
    custom_vlc_path: str | Path | None = None,
    use_skin: bool = True,
) -> dict[str, Any]:
    """Launch VLC (with bundled Media Magnet AIMP skin) or send video files/playlists."""
    exe = find_vlc_exe(custom_vlc_path)
    if not exe:
        raise VLCError("vlc.exe was not found. Please browse to your VLC installation path.")

    resolved_paths = [str(Path(p).resolve()) for p in (paths or []) if p and Path(p).exists()]
    mode_norm = (mode or "play").strip().lower()

    skin_args: list[str] = []
    skin_path = get_vlc_skin_path() if use_skin else None
    if skin_path:
        skin_args = ["--intf", "skins2", "--skins2-last", str(skin_path)]

    if mode_norm == "launch" or not resolved_paths:
        cmd = [str(exe), *skin_args]
    elif mode_norm == "enqueue":
        cmd = [str(exe), *skin_args, "--started-from-file", "--playlist-enqueue", *resolved_paths]
    elif mode_norm == "loop":
        cmd = [str(exe), *skin_args, "--loop", *resolved_paths]
    else:
        # Default: play playlist/videos directly in VLC
        cmd = [str(exe), *skin_args, *resolved_paths]

    subprocess.Popen(cmd, close_fds=True)
    return {
        "vlc_exe": str(exe),
        "mode": mode_norm,
        "count": len(resolved_paths),
        "paths": resolved_paths,
        "skin": str(skin_path) if skin_path else None,
    }
