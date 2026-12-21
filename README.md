# Music Magnet

A Python CLI tool (`music_magnet`) that incrementally downloads, organizes, and enriches **any YouTube channel/artist page, playlist, or video** for offline playback and optional cloud sync.

## Features

- **Any YouTube Channel, Playlist, or Video URL**:
  - Pass any artist/channel URL (`@Handle`, `/channel/UC...`, `/c/...`, `music.youtube.com/channel/...`) to discover `/releases`, `/playlists`, `/videos`, and `/shorts`.
  - Pass any playlist URL (`youtube.com/playlist?list=...`, `music.youtube.com/playlist?list=...`, or `watch?v=...&list=...`) to archive the playlist's audio and video tracks.
  - Pass any single video or short URL (`youtube.com/watch?v=...`, `youtu.be/...`, or `youtube.com/shorts/...`) to archive that individual item.
  - Automatically detects the artist/playlist name and creates `<current directory>\<Artist or Playlist>` when `--output-dir` is omitted.
- **Smart Organization & Deduplication**:
  - `Releases/<Album>/`: 320 kbps MP3 tracks (`01 - Title.mp3`), `cover.jpg` album art, per-song `.jpg` art, `.lrc` synced lyrics, `.txt` plain lyrics, `album.json`, and per-track `.json`.
  - `Singles/`: Songs missing an album assignment (neither in YouTube `/releases` nor matched to a multi-track album externally), stored with MP3, song art, lyrics, and metadata. If a single is later added to an album, incremental sync migrates its files into `Releases/<Album>/` without re-downloading.
  - `Videos/`: Full `.mp4` videos with thumbnails, `.srt` subtitles, `.txt` transcripts, and `.json` metadata.
  - `Shorts/`: Full `.mp4` shorts with thumbnails, `.srt` subtitles, and `.json` metadata.
- **External Identifier & Metadata Search**: Queries and caches **iTunes**, **Deezer**, and **MusicBrainz** to backfill missing album assignments, track/disc numbers, release dates, genres, explicit ratings, high-res cover art, **ISRC**, **UPC/barcodes**, and **MBIDs**.
- **Lyrics Retrieval**: Resolves manual YouTube subtitles → LRCLIB → YouTube auto-captions (`json3`) into `.lrc`, `.txt`, `.srt`, and embedded ID3 `USLT`/`SYLT` frames.
- **Engagement Ratings**: Captures YouTube `view_count`, `like_count`, `like_ratio`, optional account `user_liked` status (when browser/file cookies are used), and writes a calibrated `0–255` ID3 `POPM` rating plus `TXXX` frames.
- **Master Catalog Exports**: Generates `<output-dir>\catalog.json` and `<output-dir>\catalog.csv`.

## Requirements

- Python 3.10+
- `ffmpeg` available on `PATH` (e.g., `winget install -e --id Gyan.FFmpeg`)
- Python packages in `requirements.txt` (`mutagen`, `requests`, `pillow`, `yt-dlp[default]`)

## Installation

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Once installed, you can run Music Magnet via the `music-magnet` console script, `python -m music_magnet`, or `python sync_music_magnet.py`.

## Local Web App UI (Recommended on Windows)

Double-click **`Launch_Music_Magnet.bat`** (or run `music-magnet-ui`) to start Music Magnet's local engine and open the standalone desktop app window:

- **Visible Console + Dedicated App Window**: Keeps a live console window alongside a clean Chrome/Edge `--app=` window; closing either closes both cleanly.
- **Themes**: Switch between the **AIMP Studio** theme (dark charcoal & amber), **Windows 11 Dark**, and **Windows 11 Light**.
- **Dual Audio Playback (In-App + AIMP)**: Play MP3 albums, singles, or tracks directly inside Music Magnet (with cover art, seek scrubber, volume, Loop, Shuffle, and a floating **Pop-Out Mini-Player** via Document PiP / popup) **or** send audio `.m3u8` playlists directly to **AIMP** (`/INSERT`, `/ADD_PLAY`, `/FILE`) with a switchable `In-App | AIMP` bottom transport bar.
- **Dual Video Playback (In-App + VLC)**: Stream downloaded MP4 Videos and Shorts directly inside Music Magnet (seeking, `.srt` closed captions, continuous **Loop**, **Auto-Next**, **Picture-in-Picture**, **Fullscreen**) **or** export a video-only `.m3u8` playlist (`* - Videos.m3u8`) and play/enqueue/loop directly in **VLC Media Player**.
- **Native Pickers**: Browse directly for your destination folder, `cookies.txt`, and `AIMP.exe` via Windows Explorer dialogs.
- **Desktop Shortcut**: Run `.\Create_Desktop_Shortcut.ps1` to create a Desktop shortcut using the custom AIMP-styled Magnet icon (`music_magnet/assets/music_magnet.ico`).

## CLI Usage Examples

### Artist / Channel Home Page
Auto-detects the artist/channel name and saves to `.\<Artist>` (or pass `--output-dir`):

```powershell
# Preview what will be downloaded without writing media files
music-magnet "https://www.youtube.com/@SomeArtist" --dry-run

# Download the full artist catalog
music-magnet "https://www.youtube.com/@SomeArtist" --output-dir "D:\Music\SomeArtist"
```

### YouTube Playlist (MP3s + MP4s)
Saves MP3s in `Releases\<Playlist>\` and MP4s in `Videos\`:

```powershell
music-magnet "https://www.youtube.com/playlist?list=PL..." --output-dir "D:\Music\MyPlaylist"
```

### YouTube Playlist (Audio / MP3 Only)
Skip MP4 video downloads and keep only MP3s, artwork, lyrics, and metadata:

```powershell
music-magnet "https://www.youtube.com/playlist?list=PL..." --skip-videos
```

### Single Video or Short

```powershell
music-magnet "https://www.youtube.com/watch?v=VIDEO_ID" --output-dir "D:\Music\Downloads"
```

### Test a Small Batch First

```powershell
python sync_music_magnet.py "https://www.youtube.com/@SomeArtist" --limit 5
```

## Using Browser Cookies (YouTube Premium Audio & Account Likes)

Pass your browser name or an exported `cookies.txt` file to enable higher-bitrate Premium streams (when available on your account) and record whether you liked each video:

```powershell
.\.venv\Scripts\music-magnet.exe "https://www.youtube.com/@SomeArtist" --cookies path\to\cookies.txt
```

> **Using Chrome on Windows (No Second Browser Required)**: Chrome 127+ on Windows uses App-Bound Encryption on its cookie database, which prevents `yt-dlp --cookies-from-browser chrome` from decrypting cookies directly. To use your Chrome YouTube Premium session without switching browsers or lowering Chrome's security:
> 1. Install a local exporter extension in Chrome (such as **Get cookies.txt LOCALLY**).
> 2. *(Recommended for longer-lived cookies)* Enable the extension in Incognito (`chrome://extensions`), open a Chrome Incognito window, sign into `https://www.youtube.com`, export `cookies.txt`, and close the Incognito window (without signing out).
> 3. Run `music-magnet "<URL>" --cookies path\to\cookies.txt` (keep `cookies.txt` private).

## Common Incremental Options

- Re-run `music-magnet "<URL>"` anytime — downloads only new items and backfills missing metadata/identifiers.
- `--refresh-metadata` — Re-queries YouTube view/like stats, lyrics, and re-tags existing MP3s without re-downloading audio.
- `--refresh-external-db` — Refreshes cached iTunes, Deezer, and MusicBrainz lookups (default cache TTL is 24 hours).
- `--output-dir <PATH>` — Archive to any directory (e.g., a Google Drive for Desktop synced folder).

## Cloud / Google Drive Access

Point **Google Drive for Desktop** (or OneDrive/Dropbox) to mirror your output folder — or pass `--output-dir` directly inside your synced folder — to keep your offline PC library and cloud storage synchronized automatically.
