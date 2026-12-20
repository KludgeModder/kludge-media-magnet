# YouTube Music & Channel Offline Archiver

A Python CLI tool that incrementally downloads and enriches **any YouTube playlist or artist/channel home page** (defaulting to [Promptgenix](https://www.youtube.com/channel/UCVohDTn3JHRDlM3YDPCDm_Q) at `D:\promptgenix`) for offline playback and optional Google Drive sync.

## Features

- **Any YouTube Playlist or Artist Home Page**:
  - Pass any artist/channel URL (`@Handle`, `/channel/UC...`, `/c/...`, `music.youtube.com/channel/...`) to discover `/releases`, `/playlists`, `/videos`, and `/shorts`.
  - Pass any playlist URL (`youtube.com/playlist?list=...`, `music.youtube.com/playlist?list=...`, or `watch?v=...&list=...`) to archive the playlist's audio and video tracks.
  - Automatically detects the artist/playlist name and creates `D:\<Artist or Playlist>` when `--output-dir` is omitted for custom URLs.
- **Smart Organization & Deduplication**:
  - `Releases/<Album>/`: 320 kbps MP3 tracks (`01 - Title.mp3`), `cover.jpg` album art, per-song `.jpg` art, `.lrc` synced lyrics, `.txt` plain lyrics, `album.json`, and per-track `.json`.
  - `Singles/`: Songs missing an album assignment (neither in YouTube `/releases` nor matched to a multi-track album externally), stored with MP3, song art, lyrics, and metadata. If a single is later added to an album, incremental sync migrates its files into `Releases/<Album>/` without re-downloading.
  - `Videos/`: Full `.mp4` videos with thumbnails, `.srt` subtitles, `.txt` transcripts, and `.json` metadata.
  - `Shorts/`: Full `.mp4` shorts with thumbnails, `.srt` subtitles, and `.json` metadata.
- **External Identifier & Metadata Search**: Queries and caches **iTunes**, **Deezer**, and **MusicBrainz** to backfill missing album assignments, track/disc numbers, release dates, genres, explicit ratings, high-res cover art, **ISRC**, **UPC/barcodes**, and **MBIDs**.
- **Lyrics Retrieval**: Resolves manual YouTube subtitles → LRCLIB → YouTube auto-captions (`json3`) into `.lrc`, `.txt`, `.srt`, and embedded ID3 `USLT`/`SYLT` frames.
- **Engagement Ratings**: Captures YouTube `view_count`, `like_count`, `like_ratio`, optional account `user_liked` status (when browser/file cookies are used), and writes a calibrated `0–255` ID3 `POPM` rating plus `TXXX` frames.
- **Master Catalog Exports**: Generates `D:\promptgenix\catalog.json` and `D:\promptgenix\catalog.csv`.

## Requirements

- Python 3.10+
- `ffmpeg` available on `PATH` (e.g., `winget install -e --id Gyan.FFmpeg`)
- Python packages in `requirements.txt` (`mutagen`, `requests`, `pillow`, `yt-dlp[default]`)

## Usage Examples

### Artist Home Page (Channel)
Auto-detects the artist name and saves to `D:\<Artist>`:

```powershell
# Preview what will be downloaded without writing media files
python sync_promptgenix.py "https://www.youtube.com/@SomeArtist" --dry-run

# Download the full artist catalog
python sync_promptgenix.py "https://www.youtube.com/@SomeArtist"
```

### YouTube Playlist (MP3s + MP4s)
Saves MP3s in `Releases\<Playlist>\` and MP4s in `Videos\`:

```powershell
python sync_promptgenix.py "https://www.youtube.com/playlist?list=PL..." --output-dir "D:\MyPlaylist"
```

### YouTube Playlist (Audio / MP3 Only)
Skip MP4 video downloads and keep only MP3s, artwork, lyrics, and metadata:

```powershell
python sync_promptgenix.py "https://www.youtube.com/playlist?list=PL..." --skip-videos
```

### Default Channel (Promptgenix → `D:\promptgenix`)

```powershell
python sync_promptgenix.py --dry-run
python sync_promptgenix.py

# Test a small batch first (e.g., first 5 items)
python sync_promptgenix.py --limit 5
```

## Using Browser Cookies (YouTube Premium Audio & Account Likes)

Pass your browser name or an exported `cookies.txt` file to enable higher-bitrate Premium streams (when available on your account) and record whether you liked each video:

```powershell
.\.venv\Scripts\python.exe sync_promptgenix.py --cookies path\to\cookies.txt
```

> **Using Chrome on Windows (No Second Browser Required)**: Chrome 127+ on Windows uses App-Bound Encryption on its cookie database, which prevents `yt-dlp --cookies-from-browser chrome` from decrypting cookies directly. To use your Chrome YouTube Premium session without switching browsers or lowering Chrome's security:
> 1. Install a local exporter extension in Chrome (such as **Get cookies.txt LOCALLY**).
> 2. *(Recommended for longer-lived cookies)* Enable the extension in Incognito (`chrome://extensions`), open a Chrome Incognito window, sign into `https://www.youtube.com`, export `cookies.txt`, and close the Incognito window (without signing out).
> 3. Run `sync_promptgenix.py --cookies D:\promptgenix\cookies.txt` (keep `cookies.txt` private).

## Common Incremental Options

- `sync_promptgenix.py` — Re-run anytime; downloads only new items and backfills missing metadata/identifiers.
- `--refresh-metadata` — Re-queries YouTube view/like stats, lyrics, and re-tags existing MP3s without re-downloading audio.
- `--refresh-external-db` — Refreshes cached iTunes, Deezer, and MusicBrainz lookups (default cache TTL is 24 hours).
- `--output-dir <PATH>` — Archive to another directory (e.g., a Google Drive for Desktop synced folder).

## Google Drive Access

Point **Google Drive for Desktop** to mirror `D:\promptgenix` (or set `--output-dir` directly inside your Google Drive local folder) to keep your offline PC library and Google Drive synchronized automatically.

