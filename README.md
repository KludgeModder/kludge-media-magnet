<p align="center">
  <img src="media_magnet/assets/media_magnet_logo.svg" alt="Media Magnet" width="380" />
</p>

<p align="center">
  <strong>Download, organize, tag, and play YouTube audio &amp; video offline — with built-in players plus 1-click AIMP &amp; custom-skinned VLC integration.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-2.0.0-f5a020?style=flat-square" alt="Version 2.0.0" />
  <img src="https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/platform-Windows%2011%20%2F%2010-0078d4?style=flat-square" alt="Windows" />
  <img src="https://img.shields.io/badge/players-Built--In%20%7C%20AIMP%20%7C%20VLC-c87419?style=flat-square" alt="Players" />
</p>

---

<p align="center">
  <img src="docs/media/media_magnet_tour.gif" alt="Media Magnet v2.0 Animated Tour" width="900" />
</p>

---

## What Is Media Magnet?

**Media Magnet** is a friendly desktop web app (and optional command-line tool) that turns **any YouTube channel, artist page, playlist, or single video/Short** into a clean, organized, offline media library on your computer.

Instead of typing terminal commands, just double-click the **Media Magnet** Desktop icon, paste a YouTube link, pick what you want (**Everything**, **All Audio**, **All Video**, or **Custom**), and click **Start Sync**.

### Key Highlights
- **Works with any YouTube link**: Artist/channel pages (`@Handle`, `/channel/...`), playlists (`playlist?list=...`, `music.youtube.com`), and single videos or Shorts (`watch?v=...`, `youtu.be/...`).
- **Two ways to play Audio (MP3)**:
  1. **Built-In Audio Player** right inside Media Magnet — with cover art, seek bar, Loop, Shuffle, and a floating **Pop-Out Mini-Player** (always-on-top Picture-in-Picture).
  2. **AIMP Integration** — auto-detects AIMP, generates UTF-8 `.m3u8` playlists, and queues or plays tracks directly in AIMP with a switchable `In-App | AIMP` transport bar.
- **Two ways to play Videos & Shorts (MP4)**:
  1. **Built-In Video & Shorts Player** — instant seeking, `.srt` closed captions, continuous **Loop** mode (great for ambient D&D / background animation loops), Auto-Next, Picture-in-Picture, and Fullscreen.
  2. **Custom-Skinned VLC Integration** — auto-detects VLC, exports video-only `.m3u8` playlists (`* - Videos.m3u8`), and launches VLC using our bundled **Media Magnet AIMP skin**.
- **Automatic Artwork, Lyrics & Tags**: Downloads high-res cover art, fetches synced/plain lyrics (YouTube subtitles → LRCLIB → auto-captions), writes clean ID3v2.3 tags, and enriches albums with **iTunes**, **Deezer**, and **MusicBrainz** (ISRC, UPC, genres, release dates).
- **3 Built-In Themes**: Switch anytime between **AIMP** (charcoal & burnt amber), **Windows 11 Dark**, and **Windows 11 Light**.
- **Smart Incremental Sync**: Re-run anytime to grab only new uploads without re-downloading existing files.

---

## Quick Start (Beginner Step-by-Step Guide)

> **Time required**: ~3 minutes on Windows 10/11. No coding experience needed!

### Step 1 — Install Prerequisites (One-Time Only)

Open **PowerShell** (press `Win + X` → click **Terminal** or **PowerShell**) and run these two commands to install **Python** and **FFmpeg** (used to convert audio to 320 kbps MP3 and merge HD MP4 videos):

```powershell
winget install -e --id Python.Python.3.14
winget install -e --id Gyan.FFmpeg
```

*(If you don't already have Node.js or Deno installed for YouTube playback challenges, also run `winget install -e --id OpenJS.NodeJS.LTS`.)*

Close and reopen your terminal once those finish.

### Step 2 — Download & Set Up Media Magnet

```powershell
git clone https://github.com/KludgeModder/kludge-media-magnet.git "Media Magnet"
cd "Media Magnet"

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

### Step 3 — Launch Media Magnet

Double-click **`Launch_Media_Magnet.bat`** inside the project folder!

- A live **Local Engine** console window opens alongside the dedicated **Media Magnet** app window.
- Closing **either** window automatically shuts down both cleanly.

### Step 4 — Create Desktop Shortcuts (Optional, Recommended)

Want matching Desktop icons right next to AIMP? Run these two PowerShell scripts once:

```powershell
# Creates "Media Magnet" on your Desktop with the golden-amber Magnet icon
.\Create_Desktop_Shortcut.ps1

# Creates "VLC (Media Magnet)" on your Desktop with the matching Cone icon & AIMP skin
.\Create_VLC_Shortcut.ps1
```

---

## Visual Walkthrough

### 1. Grab & Sync Any YouTube Link
Paste any YouTube URL, click **Preview** to check what will be downloaded, pick your **Destination Folder** using the Windows **Browse…** dialog, choose a preset (**Everything**, **All Audio**, **All Video**, or **Custom**), and hit **Start Sync**. Hover over any button or `?` badge for helpful tooltips.

<p align="center">
  <img src="docs/media/grab_sync_aimp.png" alt="Media Magnet Grab and Sync Screen" width="880" />
</p>

---

### 2. Play Audio In-App (with Pop-Out Mini-Player) or Send to AIMP
Open the **Library & Players** tab to browse your downloaded archives with cover art. Click **▶** on any album or track to listen right inside Media Magnet, click **Pop Out** for a floating mini-player window, or click **+ AIMP** / **AIMP** to send tracks straight into AIMP.

<p align="center">
  <img src="docs/media/library_audio_player.png" alt="Media Magnet Built-In Audio Player and AIMP Integration" width="880" />
</p>

---

### 3. Play & Loop Videos/Shorts In-App or Launch Skinned VLC
Switch the filter bar to **Videos** or **Shorts** to play downloaded MP4s directly in Media Magnet with **Loop**, **Auto-Next**, **PiP**, and **Fullscreen** — or click **VLC Play** / **VLC Loop** to port a video-only playlist straight into our custom-skinned VLC player.

<p align="center">
  <img src="docs/media/library_video_player.png" alt="Media Magnet Built-In Video Player" width="880" />
</p>

---

### 4. Switch Themes Anytime (AIMP · Windows 11 Dark · Windows 11 Light)
Click the theme selector in the top-right corner to switch instantly — your choice is saved automatically.

<p align="center">
  <img src="docs/media/themes_showcase.gif" alt="Media Magnet Theme Switcher" width="880" />
</p>

---

### 5. Bundled AIMP-Style VLC Skin
Media Magnet includes a custom VLC Skins2 theme (`media_magnet/assets/vlc_skin/media_magnet_aimp.vlt`) styled to match AIMP and Media Magnet — complete with charcoal chrome, burnt-amber transport bar, and a matching dockable playlist window. Every **VLC** button in Media Magnet launches this skinned player automatically.

<p align="center">
  <img src="docs/media/vlc_skin_preview.png" alt="Custom Media Magnet AIMP VLC Skin" width="760" />
</p>

---

## How Your Downloads Are Organized

Media Magnet automatically creates a clean, predictable folder structure (and avoids duplicating folder names):

### Playlists
When you archive a YouTube playlist (e.g. *Midnight Sessions*):
```text
<Destination Folder>\
└── Midnight Sessions\
    ├── 01 - Neon Horizon.mp3          # 320 kbps tagged MP3 (with art & lyrics)
    ├── 01 - Neon Horizon.jpg          # Track artwork
    ├── 01 - Neon Horizon.lrc / .txt   # Synced & plain lyrics (when available)
    ├── 01 - Neon Horizon.json         # Complete metadata & identifiers
    ├── cover.jpg                      # Album/playlist cover art
    ├── Midnight Sessions.m3u8         # Audio playlist (ready for AIMP)
    ├── Midnight Sessions - Videos.m3u8# Video-only playlist (ready for VLC)
    ├── catalog.json / catalog.csv     # Master catalog exports
    └── Videos\                        # Full MP4 videos, thumbnails & .srt captions
```
*(If you enter an **Artist Name Override**, playlists organize neatly under `<Destination>\<Artist>\<Playlist>\`.)*

### Artist / Channel Pages
When you archive a full artist or channel page:
```text
<Destination Folder>\
└── <Artist Name>\
    ├── Releases\<Album>\              # Tagged MP3s, cover art, lyrics, album .m3u8
    ├── Singles\                       # Standalone tracks not on an album
    ├── Videos\                        # Full MP4 videos + .srt captions
    ├── Shorts\                        # YouTube Shorts MP4s
    ├── <Artist Name>.m3u8             # Master audio playlist for AIMP
    ├── <Artist Name> - Videos.m3u8    # Master video-only playlist for VLC
    └── catalog.json / catalog.csv     # Master catalog exports
```

---

## Optional: Using YouTube Cookies (Premium Audio & Liked Tracks)

You don't need cookies for public YouTube downloads. However, adding cookies lets `yt-dlp` access higher-bitrate YouTube Premium streams (when available on your account) and records which videos you've liked.

### Exporting Cookies from Chrome on Windows
Chrome 127+ encrypts its cookie database on disk, so reading directly from Chrome fails. Use a local cookie exporter instead:
1. Install **Get cookies.txt LOCALLY** from the Chrome Web Store.
2. *(Recommended for longer-lived sessions)* Open `chrome://extensions`, click **Details** on the extension, and enable **Allow in Incognito**.
3. Open a Chrome Incognito window, sign in to `https://www.youtube.com`, click the extension to export `cookies.txt`, and close the Incognito window (without signing out).
4. In Media Magnet, choose **cookies.txt File** under **YouTube Cookies** and click **Browse…** to select your file. *(Keep `cookies.txt` private — never upload or share it.)*

---

## Cloud Sync (Google Drive / OneDrive / Dropbox)

Media Magnet works seamlessly with **Google Drive for Desktop**, OneDrive, or Dropbox:
- Point **Destination Folder** directly to any synced folder (e.g. `D:\My Drive\Media\`).
- Audio/video transcoding runs in local temporary storage first and moves only finished files into your cloud folder to prevent sync locks.

---

## Troubleshooting & FAQ

| Question | Answer |
| :--- | :--- |
| **`Requested format is not available` error** | Make sure **Node.js** or **Deno** is installed (`winget install -e --id OpenJS.NodeJS.LTS`). Media Magnet auto-detects installed JS runtimes and passes them to `yt-dlp`. |
| **FFmpeg not detected** | Run `winget install -e --id Gyan.FFmpeg` and restart Media Magnet. Media Magnet checks both `PATH` and Windows WinGet folders automatically. |
| **VLC opens in its default look instead of the Media Magnet skin** | Close any already-open standard VLC window first (if VLC's single-instance setting is on, it reuses an already-open unskinned window), then click any **VLC** button in Media Magnet or launch **`VLC (Media Magnet)`** from your Desktop. |
| **Can I stop a large download partway through?** | Yes! Click **Stop** — Media Magnet finishes the current file, saves progress to `catalog.json`, and picks up right where it left off next time. |
| **Do I need to re-download everything when new videos come out?** | No — just click **Start Sync** again. Existing files are skipped automatically. |

---

<details>
<summary><strong>Advanced: Command-Line (CLI) Usage Reference</strong></summary>

Media Magnet can also be run from PowerShell or any terminal via `media-magnet`, `python -m media_magnet`, or `python sync_media_magnet.py`:

```powershell
# Launch the local Web UI from terminal
media-magnet-ui --open-browser

# Preview a channel or playlist without downloading
media-magnet "https://www.youtube.com/@SomeArtist" --dry-run

# Archive a full artist/channel page
media-magnet "https://www.youtube.com/@SomeArtist" --output-dir "D:\Media\SomeArtist"

# Archive a playlist (MP3 audio only, skip MP4 videos)
media-magnet "https://www.youtube.com/playlist?list=PL..." --output-dir "D:\Media" --skip-videos

# Archive a single video or Short
media-magnet "https://www.youtube.com/watch?v=VIDEO_ID" --output-dir "D:\Media\Downloads"

# Use cookies.txt and limit to first 5 items
media-magnet "https://www.youtube.com/@SomeArtist" --cookies "path\to\cookies.txt" --limit 5

# Refresh metadata/lyrics/ratings & re-tag existing MP3s without re-downloading audio
media-magnet "https://www.youtube.com/@SomeArtist" --output-dir "D:\Media\SomeArtist" --refresh-metadata
```

### Running Tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

</details>
