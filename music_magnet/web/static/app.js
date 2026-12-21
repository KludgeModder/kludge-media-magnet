(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const state = {
    settings: {},
    env: {},
    job: {},
    selectedCatalogDir: "",
    activeTab: "sync",
    detectedSourceType: "",
  };

  /* ---------------- Custom Themed Tooltip Engine ---------------- */
  const tooltipEl = $("mmTooltip");
  let tooltipTarget = null;
  let tooltipTimer = null;

  function positionTooltip(target) {
    const rect = target.getBoundingClientRect();
    const tipRect = tooltipEl.getBoundingClientRect();
    const margin = 8;
    let top = rect.top - tipRect.height - margin;
    if (top < 6) {
      top = rect.bottom + margin;
    }
    let left = rect.left + rect.width / 2 - tipRect.width / 2;
    left = Math.max(8, Math.min(window.innerWidth - tipRect.width - 8, left));
    tooltipEl.style.top = `${Math.round(top)}px`;
    tooltipEl.style.left = `${Math.round(left)}px`;
  }

  function showTooltip(target) {
    const text = target && target.getAttribute("data-tooltip");
    if (!text) return;
    tooltipTarget = target;
    tooltipEl.textContent = text;
    tooltipEl.setAttribute("aria-hidden", "false");
    tooltipEl.classList.add("visible");
    positionTooltip(target);
  }

  function hideTooltip() {
    clearTimeout(tooltipTimer);
    tooltipTarget = null;
    tooltipEl.classList.remove("visible");
    tooltipEl.setAttribute("aria-hidden", "true");
  }

  document.addEventListener("pointerover", (ev) => {
    const target = ev.target.closest("[data-tooltip]");
    if (!target) return;
    if (target === tooltipTarget) return;
    clearTimeout(tooltipTimer);
    tooltipTimer = setTimeout(() => showTooltip(target), 260);
  });

  document.addEventListener("pointerout", (ev) => {
    if (!tooltipTarget) return;
    const related = ev.relatedTarget;
    if (related && tooltipTarget.contains(related)) return;
    hideTooltip();
  });

  document.addEventListener("focusin", (ev) => {
    const target = ev.target.closest("[data-tooltip]");
    if (target) showTooltip(target);
  });

  document.addEventListener("focusout", hideTooltip);
  document.addEventListener("pointerdown", hideTooltip);
  window.addEventListener("scroll", hideTooltip, true);

  /* ---------------- Live Destination Path Preview ---------------- */
  function updatePathPreview() {
    const el = $("pathPreview");
    if (!el) return;
    const base = ($("inputOutputDir").value.trim() || "<Destination>").replace(/[\\/]+$/, "");
    const autoSub = $("chkAutoSubfolder").checked;
    const artist = $("inputArtist").value.trim();
    const st = state.detectedSourceType;

    let preview = base;
    if (autoSub) {
      if (st === "playlist") {
        preview = artist ? `${base}\\${artist}\\<Playlist>\\` : `${base}\\<Playlist>\\`;
      } else if (st === "video") {
        preview = `${base}\\${artist || "<Artist>"}\\Singles\\`;
      } else {
        preview = `${base}\\${artist || "<Artist / Playlist>"}\\`;
      }
    } else {
      preview = `${base}\\`;
    }
    el.textContent = `Target path: ${preview}`;
  }

  ["inputOutputDir", "inputArtist", "chkAutoSubfolder"].forEach((id) => {
    $(id).addEventListener("input", updatePathPreview);
    $(id).addEventListener("change", updatePathPreview);
  });

  /* ---------------- Toast Helper ---------------- */
  function toast(message, isError = false) {
    const el = document.createElement("div");
    el.className = "toast" + (isError ? " err" : "");
    el.textContent = message;
    $("toastContainer").appendChild(el);
    setTimeout(() => el.remove(), 3800);
  }

  /* ---------------- API Helper ---------------- */
  async function api(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      ...opts,
    });
    const text = await res.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { detail: text };
    }
    if (!res.ok) {
      throw new Error(data.detail || `Request failed (${res.status})`);
    }
    return data;
  }

  /* ---------------- Theme Handling ---------------- */
  function applyTheme(theme, persist = false) {
    const valid = ["aimp", "win11-dark", "win11-light"].includes(theme) ? theme : "aimp";
    document.documentElement.setAttribute("data-theme", valid);
    document.querySelectorAll(".theme-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.themeChoice === valid);
    });
    state.settings.theme = valid;
    if (persist) {
      api("/api/settings", { method: "POST", body: JSON.stringify({ theme: valid }) }).catch(() => {});
    }
  }

  /* ---------------- Tabs ---------------- */
  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab;
      state.activeTab = target;
      document.querySelectorAll(".nav-tab").forEach((b) => {
        const active = b.dataset.tab === target;
        b.classList.toggle("active", active);
        b.setAttribute("aria-selected", active ? "true" : "false");
      });
      document.querySelectorAll(".tab-panel").forEach((p) => {
        p.classList.toggle("active", p.id === `panel-${target}`);
      });
      if (target === "library" && !state.selectedCatalogDir) {
        const recent = state.settings.recent || [];
        if (recent.length > 0) {
          loadCatalog(recent[0].output_dir);
        }
      }
    });
  });

  document.querySelectorAll(".theme-btn").forEach((btn) => {
    btn.addEventListener("click", () => applyTheme(btn.dataset.themeChoice, true));
  });

  /* ---------------- Cookies Mode ---------------- */
  function setCookiesMode(mode) {
    state.settings.cookies_mode = mode;
    document.querySelectorAll("#cookiesModeGroup .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.cookiesMode === mode);
    });
    $("cookiesFilePanel").classList.toggle("hidden", mode !== "file");
    $("cookiesBrowserPanel").classList.toggle("hidden", mode !== "browser");
    if (mode === "file") {
      checkCookiesFile();
    }
  }

  document.querySelectorAll("#cookiesModeGroup .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => setCookiesMode(btn.dataset.cookiesMode));
  });

  async function checkCookiesFile() {
    const path = $("inputCookiesFile").value.trim();
    const statusEl = $("cookieStatus");
    if (!path) {
      statusEl.textContent = "Select an exported Netscape-format cookies.txt file.";
      return;
    }
    try {
      const info = await api(`/api/check-cookies?path=${encodeURIComponent(path)}`);
      if (!info.exists) {
        statusEl.textContent = "File not found at that path.";
        statusEl.style.color = "var(--err)";
      } else if (info.has_youtube) {
        statusEl.textContent = `Valid YouTube cookies detected (${info.cookie_count} entries).`;
        statusEl.style.color = "var(--ok)";
      } else {
        statusEl.textContent = `File found (${info.cookie_count} entries), but no youtube.com cookies detected.`;
        statusEl.style.color = "var(--warn)";
      }
    } catch {
      statusEl.textContent = "";
    }
  }

  let cookieTimer = null;
  $("inputCookiesFile").addEventListener("input", () => {
    clearTimeout(cookieTimer);
    cookieTimer = setTimeout(checkCookiesFile, 300);
  });

  /* ---------------- Content Presets ---------------- */
  function setContentPreset(preset, updateChecks = true) {
    state.settings.content_preset = preset;
    document.querySelectorAll("#contentPresetGroup .preset-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.preset === preset);
    });
    if (!updateChecks) return;
    if (preset === "everything") {
      $("chkReleases").checked = true;
      $("chkSingles").checked = true;
      $("chkVideos").checked = true;
      $("chkShorts").checked = true;
    } else if (preset === "audio") {
      $("chkReleases").checked = true;
      $("chkSingles").checked = true;
      $("chkVideos").checked = false;
      $("chkShorts").checked = false;
    } else if (preset === "video") {
      $("chkReleases").checked = false;
      $("chkSingles").checked = false;
      $("chkVideos").checked = true;
      $("chkShorts").checked = true;
      $("chkShortsAudio").checked = false;
    }
  }

  document.querySelectorAll("#contentPresetGroup .preset-btn").forEach((btn) => {
    btn.addEventListener("click", () => setContentPreset(btn.dataset.preset, true));
  });

  ["chkReleases", "chkSingles", "chkVideos", "chkShorts", "chkShortsAudio"].forEach((id) => {
    $(id).addEventListener("change", () => {
      const r = $("chkReleases").checked;
      const s = $("chkSingles").checked;
      const v = $("chkVideos").checked;
      const sh = $("chkShorts").checked;
      const sha = $("chkShortsAudio").checked;
      if (r && s && v && sh && !sha) setContentPreset("everything", false);
      else if (r && s && !v && !sh) setContentPreset("audio", false);
      else if (!r && !s && v && sh && !sha) setContentPreset("video", false);
      else setContentPreset("custom", false);
    });
  });

  /* ---------------- URL Live Classification ---------------- */
  let classifyTimer = null;
  $("inputUrl").addEventListener("input", () => {
    clearTimeout(classifyTimer);
    const val = $("inputUrl").value.trim();
    if (!val) {
      $("sourceBadge").classList.add("hidden");
      state.detectedSourceType = "";
      updatePathPreview();
      return;
    }
    classifyTimer = setTimeout(async () => {
      try {
        const res = await api(`/api/classify?url=${encodeURIComponent(val)}`);
        if (res.valid && res.source_type) {
          state.detectedSourceType = res.source_type;
          const labels = { channel: "Artist / Channel", playlist: "Playlist", video: "Single Video" };
          $("sourceBadge").textContent = labels[res.source_type] || res.source_type;
          $("sourceBadge").classList.remove("hidden");
        } else {
          state.detectedSourceType = "";
          $("sourceBadge").classList.add("hidden");
        }
        updatePathPreview();
      } catch {
        state.detectedSourceType = "";
        $("sourceBadge").classList.add("hidden");
        updatePathPreview();
      }
    }, 250);
  });

  /* ---------------- Native File/Folder Browsers ---------------- */
  $("btnBrowseOutput").addEventListener("click", async () => {
    try {
      const res = await api("/api/browse/folder", {
        method: "POST",
        body: JSON.stringify({
          title: "Select Music Magnet Destination Folder",
          initial_dir: $("inputOutputDir").value.trim(),
        }),
      });
      if (res.path) {
        $("inputOutputDir").value = res.path;
        updatePathPreview();
        api("/api/settings", { method: "POST", body: JSON.stringify({ output_dir: res.path }) }).catch(() => {});
      }
    } catch (err) {
      toast(err.message, true);
    }
  });

  $("btnBrowseCookies").addEventListener("click", async () => {
    try {
      const res = await api("/api/browse/file", {
        method: "POST",
        body: JSON.stringify({
          title: "Select YouTube cookies.txt",
          initial_dir: $("inputCookiesFile").value.trim() || $("inputOutputDir").value.trim(),
          filetypes: [["Cookie Files", "*.txt"], ["All Files", "*.*"]],
        }),
      });
      if (res.path) {
        $("inputCookiesFile").value = res.path;
        setCookiesMode("file");
        checkCookiesFile();
      }
    } catch (err) {
      toast(err.message, true);
    }
  });

  $("btnBrowseAimp").addEventListener("click", async () => {
    try {
      const res = await api("/api/browse/file", {
        method: "POST",
        body: JSON.stringify({
          title: "Locate AIMP.exe",
          initial_dir: "C:\\Program Files (x86)\\AIMP",
          filetypes: [["AIMP Executable", "AIMP.exe"], ["Executables", "*.exe"], ["All Files", "*.*"]],
        }),
      });
      if (res.path) {
        $("inputAimpPath").value = res.path;
        const saved = await api("/api/settings", {
          method: "POST",
          body: JSON.stringify({ aimp_path: res.path }),
        });
        renderEnv(saved.env);
        toast("AIMP path updated.");
      }
    } catch (err) {
      toast(err.message, true);
    }
  });

  async function openFolder(path) {
    if (!path) {
      toast("No folder selected yet.", true);
      return;
    }
    try {
      await api("/api/open-folder", { method: "POST", body: JSON.stringify({ path }) });
    } catch (err) {
      toast(err.message, true);
    }
  }

  $("btnOpenOutput").addEventListener("click", () => {
    const dir = (state.job && state.job.output_dir) || $("inputOutputDir").value.trim();
    openFolder(dir);
  });

  $("btnFooterOpenOut").addEventListener("click", () => {
    const dir = (state.job && state.job.output_dir) || $("inputOutputDir").value.trim();
    openFolder(dir);
  });

  /* ---------------- Preview (Dry Run) ---------------- */
  function collectPayload() {
    const limitRaw = $("inputLimit").value.trim();
    const activeCookiesBtn = document.querySelector("#cookiesModeGroup .seg-btn.active");
    const activePresetBtn = document.querySelector("#contentPresetGroup .preset-btn.active");
    return {
      url: $("inputUrl").value.trim(),
      artist_name: $("inputArtist").value.trim(),
      output_dir: $("inputOutputDir").value.trim(),
      auto_subfolder: $("chkAutoSubfolder").checked,
      cookies_mode: activeCookiesBtn ? activeCookiesBtn.dataset.cookiesMode : "none",
      cookies_file: $("inputCookiesFile").value.trim(),
      cookies_browser: $("selectCookiesBrowser").value,
      content_preset: activePresetBtn ? activePresetBtn.dataset.preset : "everything",
      download_releases: $("chkReleases").checked,
      download_singles: $("chkSingles").checked,
      download_videos: $("chkVideos").checked,
      download_shorts: $("chkShorts").checked,
      extract_shorts_audio: $("chkShortsAudio").checked,
      audio_bitrate: $("selectBitrate").value,
      assign_external_albums: $("chkAssignExternal").checked,
      refresh_metadata: $("chkRefreshMeta").checked,
      refresh_external_db: $("chkRefreshExt").checked,
      force_redownload: $("chkForceRedownload").checked,
      limit: limitRaw ? parseInt(limitRaw, 10) : null,
      aimp_auto_send: $("chkAimpAutoSend").checked,
      aimp_send_mode: $("selectAimpMode").value,
      aimp_path: $("inputAimpPath").value.trim(),
    };
  }

  $("btnPreview").addEventListener("click", async () => {
    const payload = collectPayload();
    if (!payload.url) {
      toast("Paste a YouTube URL first.", true);
      $("inputUrl").focus();
      return;
    }
    const btn = $("btnPreview");
    btn.disabled = true;
    btn.textContent = "Scanning…";
    try {
      const res = await api("/api/preview", { method: "POST", body: JSON.stringify(payload) });
      $("previewBox").classList.remove("hidden");
      $("previewTitle").textContent = res.source_title || res.detected_artist || "YouTube Source";
      $("previewDest").textContent = `Destination: ${res.output_dir || payload.output_dir}`;
      $("previewType").textContent = res.source_type || "channel";
      $("prevReleases").textContent = res.releases ?? 0;
      $("prevTracks").textContent = res.release_tracks ?? 0;
      $("prevSingles").textContent = res.singles ?? 0;
      $("prevVideos").textContent = res.videos ?? 0;
      $("prevShorts").textContent = res.shorts ?? 0;
      toast("Preview ready!");
    } catch (err) {
      toast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "Preview";
    }
  });

  /* ---------------- Start / Stop Sync ---------------- */
  $("btnStartSync").addEventListener("click", async () => {
    const payload = collectPayload();
    if (!payload.url) {
      toast("Paste a YouTube URL first.", true);
      $("inputUrl").focus();
      return;
    }
    try {
      $("consoleLog").innerHTML = "";
      $("resultStrip").classList.add("hidden");
      await api("/api/sync/start", { method: "POST", body: JSON.stringify(payload) });
    } catch (err) {
      toast(err.message, true);
    }
  });

  $("btnStopSync").addEventListener("click", async () => {
    try {
      await api("/api/sync/cancel", { method: "POST" });
      toast("Stopping after current item...");
    } catch (err) {
      toast(err.message, true);
    }
  });

  $("btnClearLogs").addEventListener("click", async () => {
    $("consoleLog").innerHTML = "";
    api("/api/logs/clear", { method: "POST" }).catch(() => {});
  });

  /* ---------------- AIMP Actions ---------------- */
  async function sendToAimp({ paths = [], output_dir = "", mode = "insert" }) {
    try {
      const res = await api("/api/aimp/send", {
        method: "POST",
        body: JSON.stringify({
          paths,
          output_dir,
          mode,
          aimp_path: $("inputAimpPath").value.trim(),
        }),
      });
      if (mode === "launch") {
        toast("AIMP launched.");
      } else {
        toast(`Sent ${res.count || 1} item(s) to AIMP.`);
      }
    } catch (err) {
      toast(err.message, true);
    }
  }

  $("btnLaunchAimp").addEventListener("click", () => sendToAimp({ mode: "launch" }));

  $("btnSendAimpQueue").addEventListener("click", () => {
    const dir = (state.job && state.job.output_dir) || $("inputOutputDir").value.trim();
    sendToAimp({ output_dir: dir, mode: "insert" });
  });

  $("btnSendAimpPlay").addEventListener("click", () => {
    const dir = (state.job && state.job.output_dir) || $("inputOutputDir").value.trim();
    sendToAimp({ output_dir: dir, mode: "add_play" });
  });

  document.querySelectorAll("[data-aimp-ctrl]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await api("/api/aimp/control", {
          method: "POST",
          body: JSON.stringify({
            action: btn.dataset.aimpCtrl,
            aimp_path: $("inputAimpPath").value.trim(),
          }),
        });
      } catch (err) {
        toast(err.message, true);
      }
    });
  });

  /* ---------------- Rendering State & Logs ---------------- */
  function renderEnv(env) {
    if (!env) return;
    state.env = env;
    const setPill = (id, obj, label) => {
      const el = $(id);
      el.classList.toggle("ok", Boolean(obj && obj.ok));
      el.classList.toggle("err", Boolean(obj && !obj.ok));
      const tip = obj && obj.ok ? `${label} ready: ${obj.path}` : `${label} not detected — check installation.`;
      el.setAttribute("data-tooltip", tip);
    };
    setPill("pillYtdlp", env.ytdlp, "yt-dlp");
    setPill("pillFfmpeg", env.ffmpeg, "FFmpeg");
    setPill("pillAimp", env.aimp, "AIMP");

    const dot = $("aimpDot");
    dot.classList.toggle("ok", Boolean(env.aimp && env.aimp.ok));
    dot.classList.toggle("err", Boolean(env.aimp && !env.aimp.ok));

    if (env.version) {
      $("versionBadge").textContent = `v${env.version}`;
    }
  }

  function appendLog(entry) {
    const container = $("consoleLog");
    if (container.children.length === 1 && container.firstElementChild.classList.contains("muted")) {
      container.innerHTML = "";
    }
    const row = document.createElement("div");
    row.className = `log-line log-${entry.level || "INFO"}`;
    row.innerHTML = `<span class="log-ts">${entry.ts || ""}</span><span></span>`;
    row.lastElementChild.textContent = entry.message || "";
    container.appendChild(row);
    container.scrollTop = container.scrollHeight;
  }

  function renderJob(job) {
    if (!job) return;
    const wasRunning = Boolean(state.job && state.job.running);
    state.job = job;

    const running = Boolean(job.running);
    $("btnStartSync").classList.toggle("hidden", running);
    $("btnStopSync").classList.toggle("hidden", !running);
    $("waveform").classList.toggle("active", running);

    const phase = (job.phase || "idle").toUpperCase();
    $("phaseTag").textContent = phase;
    $("progressMessage").textContent = job.message || "Ready";
    $("footerStatus").textContent = running
      ? `${job.message || "Syncing..."}`
      : job.phase === "complete"
      ? `Last sync complete → ${job.output_dir || ""}`
      : "Music Magnet Ready — Linked to AIMP";

    const pct = Number(job.percent || 0);
    $("progressFill").style.width = `${Math.min(100, Math.max(0, pct))}%`;
    $("progressNums").textContent =
      job.total > 0 ? `${job.current}/${job.total} (${Math.round(pct)}%)` : `${Math.round(pct)}%`;

    if (job.last_result && job.last_result.summary) {
      const s = job.last_result.summary;
      $("resReleases").textContent = s.releases ?? 0;
      $("resTracks").textContent = s.release_tracks ?? 0;
      $("resSingles").textContent = s.singles ?? 0;
      $("resVideos").textContent = s.videos ?? 0;
      $("resShorts").textContent = s.shorts ?? 0;
      $("resErrors").textContent = s.errors ?? 0;
      $("resultStrip").classList.remove("hidden");
    }

    if (wasRunning && !running) {
      // Refresh settings & recent list after sync ends
      refreshStateOnly();
      if (job.phase === "complete") {
        toast("Sync complete!");
      } else if (job.phase === "error") {
        toast(job.last_error || "Sync failed.", true);
      }
    }
  }

  /* ---------------- Library & Recent Archives ---------------- */
  function fmtDuration(sec) {
    if (!sec || isNaN(sec)) return "";
    const total = Math.round(Number(sec));
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${m}:${String(s).padStart(2, "0")}`;
  }

  function renderRecent(recent) {
    const list = $("recentList");
    if (!recent || recent.length === 0) {
      list.innerHTML =
        '<div class="empty-state">No archives synced yet. Run a sync or click Open… to browse an archive folder.</div>';
      return;
    }
    list.innerHTML = "";
    recent.forEach((item) => {
      const el = document.createElement("div");
      el.className = "recent-item" + (item.output_dir === state.selectedCatalogDir ? " active" : "");
      const s = item.summary || {};
      const counts = `${s.release_tracks || 0} tracks · ${s.singles || 0} singles · ${s.videos || 0} videos`;
      el.innerHTML = `
        <div class="recent-title"></div>
        <div class="recent-path"></div>
        <div class="muted small" style="margin-bottom:6px;">${counts}</div>
        <div class="recent-actions">
          <button type="button" class="btn btn-sm btn-secondary act-load" data-tooltip="Load this archive's URL and destination folder into the Grab &amp; Sync tab.">Use URL</button>
          <button type="button" class="btn btn-sm btn-secondary act-aimp" data-tooltip="Send this archive's playlist to AIMP and start playing.">Play in AIMP</button>
        </div>
      `;
      el.querySelector(".recent-title").textContent = item.artist || "Archive";
      el.querySelector(".recent-path").textContent = item.output_dir || "";
      el.querySelector(".recent-path").title = item.output_dir || "";

      el.addEventListener("click", (e) => {
        if (e.target.closest("button")) return;
        loadCatalog(item.output_dir);
      });
      el.querySelector(".act-load").addEventListener("click", () => {
        $("inputUrl").value = item.url || "";
        $("inputOutputDir").value = item.output_dir || "";
        $("chkAutoSubfolder").checked = false;
        updatePathPreview();
        document.querySelector('.nav-tab[data-tab="sync"]').click();
        toast("Loaded archive into Sync tab.");
      });
      el.querySelector(".act-aimp").addEventListener("click", () => {
        sendToAimp({ output_dir: item.output_dir, mode: "add_play" });
      });

      list.appendChild(el);
    });
  }

  async function loadCatalog(outputDir) {
    if (!outputDir) return;
    state.selectedCatalogDir = outputDir;
    renderRecent(state.settings.recent || []);
    try {
      const data = await api(`/api/catalog?output_dir=${encodeURIComponent(outputDir)}`);
      const container = $("libraryContent");
      $("libTitle").textContent = data.artist || outputDir;
      $("libSubtitle").textContent = outputDir;

      const hasData = Boolean(data.exists);
      $("btnLibQueueAll").classList.toggle("hidden", !hasData);
      $("btnLibPlayAll").classList.toggle("hidden", !hasData);
      $("btnLibOpenDir").classList.toggle("hidden", !hasData);

      if (!hasData) {
        container.innerHTML = `<div class="empty-state">No <code>catalog.json</code> found in <code>${outputDir}</code>.</div>`;
        return;
      }

      const itemsById = {};
      (data.items || []).forEach((it) => {
        if (it.kind === "release_track" || it.kind === "single") {
          itemsById[it.youtube_id] = it;
        }
      });

      container.innerHTML = "";

      // Releases / Albums
      (data.releases || []).forEach((rel) => {
        const block = document.createElement("div");
        block.className = "album-block";
        const mp3Paths = (rel.tracks || []).map((t) => t.mp3).filter(Boolean);
        const coverSrc = rel.cover_art
          ? `/api/image?path=${encodeURIComponent(rel.cover_art)}`
          : "/assets/music_magnet.svg";

        block.innerHTML = `
          <div class="album-head">
            <img class="album-cover" src="${coverSrc}" alt="" />
            <div class="album-info">
              <div class="album-title"></div>
              <div class="album-meta"></div>
            </div>
            <div class="btn-row">
              <button type="button" class="btn btn-sm btn-secondary alb-queue" data-tooltip="Add all tracks in this album to AIMP's active playlist.">Queue</button>
              <button type="button" class="btn btn-sm btn-primary alb-play" data-tooltip="Add and immediately play this album in AIMP.">Play</button>
            </div>
          </div>
          <table class="track-table"><tbody></tbody></table>
        `;
        block.querySelector(".album-title").textContent = rel.title || "Untitled Album";
        block.querySelector(".album-meta").textContent =
          `${rel.artist || ""} · ${rel.release_date || ""} · ${(rel.tracks || []).length} tracks`;
        block.querySelector(".alb-queue").addEventListener("click", () =>
          sendToAimp({ paths: mp3Paths, mode: "insert" })
        );
        block.querySelector(".alb-play").addEventListener("click", () =>
          sendToAimp({ paths: mp3Paths, mode: "add_play" })
        );

        const tbody = block.querySelector("tbody");
        (rel.tracks || []).forEach((tr, idx) => {
          const full = itemsById[tr.youtube_id] || {};
          const row = document.createElement("tr");
          row.innerHTML = `
            <td class="track-num">${tr.track_number || idx + 1}</td>
            <td class="track-title"></td>
            <td class="track-dur">${fmtDuration(full.duration_sec)}</td>
            <td class="track-actions">
              <button type="button" class="btn btn-sm btn-ghost tr-q" data-tooltip="Add this track to AIMP's active playlist.">+ AIMP</button>
              <button type="button" class="btn btn-sm btn-secondary tr-p" data-tooltip="Play this track immediately in AIMP.">▶</button>
            </td>
          `;
          row.querySelector(".track-title").textContent = tr.title || "Untitled";
          row.querySelector(".tr-q").addEventListener("click", () =>
            sendToAimp({ paths: [tr.mp3], mode: "insert" })
          );
          row.querySelector(".tr-p").addEventListener("click", () =>
            sendToAimp({ paths: [tr.mp3], mode: "add_play" })
          );
          tbody.appendChild(row);
        });
        container.appendChild(block);
      });

      // Singles
      const singles = (data.items || []).filter((i) => i.kind === "single");
      if (singles.length > 0) {
        const block = document.createElement("div");
        block.className = "album-block";
        const mp3Paths = singles.map((s) => (s.files || {}).mp3).filter(Boolean);
        block.innerHTML = `
          <div class="album-head">
            <img class="album-cover" src="/assets/music_magnet.svg" alt="" />
            <div class="album-info">
              <div class="album-title">Singles</div>
              <div class="album-meta">${singles.length} standalone track(s)</div>
            </div>
            <div class="btn-row">
              <button type="button" class="btn btn-sm btn-secondary alb-queue" data-tooltip="Add all tracks in this album to AIMP's active playlist.">Queue</button>
              <button type="button" class="btn btn-sm btn-primary alb-play" data-tooltip="Add and immediately play this album in AIMP.">Play</button>
            </div>
          </div>
          <table class="track-table"><tbody></tbody></table>
        `;
        block.querySelector(".alb-queue").addEventListener("click", () =>
          sendToAimp({ paths: mp3Paths, mode: "insert" })
        );
        block.querySelector(".alb-play").addEventListener("click", () =>
          sendToAimp({ paths: mp3Paths, mode: "add_play" })
        );
        const tbody = block.querySelector("tbody");
        singles.forEach((s, idx) => {
          const mp3 = (s.files || {}).mp3;
          const row = document.createElement("tr");
          row.innerHTML = `
            <td class="track-num">${idx + 1}</td>
            <td class="track-title"></td>
            <td class="track-dur">${fmtDuration(s.duration_sec)}</td>
            <td class="track-actions">
              <button type="button" class="btn btn-sm btn-ghost tr-q" data-tooltip="Add this track to AIMP's active playlist.">+ AIMP</button>
              <button type="button" class="btn btn-sm btn-secondary tr-p" data-tooltip="Play this track immediately in AIMP.">▶</button>
            </td>
          `;
          row.querySelector(".track-title").textContent = s.title || "Untitled";
          row.querySelector(".tr-q").addEventListener("click", () => sendToAimp({ paths: [mp3], mode: "insert" }));
          row.querySelector(".tr-p").addEventListener("click", () => sendToAimp({ paths: [mp3], mode: "add_play" }));
          tbody.appendChild(row);
        });
        container.appendChild(block);
      }

      if (!container.children.length) {
        container.innerHTML = '<div class="empty-state">No audio tracks recorded in this catalog yet.</div>';
      }
    } catch (err) {
      toast(err.message, true);
    }
  }

  $("btnBrowseCatalog").addEventListener("click", async () => {
    try {
      const res = await api("/api/browse/folder", {
        method: "POST",
        body: JSON.stringify({
          title: "Open Synced Archive Folder (containing catalog.json)",
          initial_dir: $("inputOutputDir").value.trim(),
        }),
      });
      if (res.path) {
        loadCatalog(res.path);
      }
    } catch (err) {
      toast(err.message, true);
    }
  });

  $("btnLibQueueAll").addEventListener("click", () =>
    sendToAimp({ output_dir: state.selectedCatalogDir, mode: "insert" })
  );
  $("btnLibPlayAll").addEventListener("click", () =>
    sendToAimp({ output_dir: state.selectedCatalogDir, mode: "add_play" })
  );
  $("btnLibOpenDir").addEventListener("click", () => openFolder(state.selectedCatalogDir));

  /* ---------------- Initial Bootstrap & SSE ---------------- */
  function hydrateForm(s) {
    applyTheme(s.theme || "aimp", false);
    $("inputOutputDir").value = s.output_dir || "";
    $("chkAutoSubfolder").checked = s.auto_subfolder !== false;
    $("inputCookiesFile").value = s.cookies_file || "";
    $("selectCookiesBrowser").value = s.cookies_browser || "firefox";
    setCookiesMode(s.cookies_mode || "none");

    $("chkReleases").checked = s.download_releases !== false;
    $("chkSingles").checked = s.download_singles !== false;
    $("chkVideos").checked = s.download_videos !== false;
    $("chkShorts").checked = s.download_shorts !== false;
    $("chkShortsAudio").checked = Boolean(s.extract_shorts_audio);
    setContentPreset(s.content_preset || "everything", false);

    $("selectBitrate").value = s.audio_bitrate || "320K";
    $("chkAssignExternal").checked = s.assign_external_albums !== false;

    $("inputAimpPath").value = s.aimp_path || "";
    $("chkAimpAutoSend").checked = s.aimp_auto_send !== false;
    $("selectAimpMode").value = s.aimp_send_mode || "insert";
    renderRecent(s.recent || []);
    updatePathPreview();
  }

  async function refreshStateOnly() {
    try {
      const data = await api("/api/state");
      state.settings = data.settings || {};
      renderEnv(data.env);
      renderRecent(state.settings.recent || []);
    } catch {
      /* ignore */
    }
  }

  async function init() {
    try {
      const data = await api("/api/state");
      state.settings = data.settings || {};
      renderEnv(data.env);
      hydrateForm(state.settings);
      renderJob(data.job);
      (data.logs || []).forEach(appendLog);
    } catch (err) {
      toast("Failed to connect to Music Magnet engine.", true);
    }

    let sseConnectedOnce = false;
    let disconnectCheckTimer = null;

    const es = new EventSource("/api/events");
    es.addEventListener("hello", () => {
      sseConnectedOnce = true;
      if (disconnectCheckTimer) {
        clearTimeout(disconnectCheckTimer);
        disconnectCheckTimer = null;
      }
    });
    es.addEventListener("log", (ev) => {
      try {
        appendLog(JSON.parse(ev.data));
      } catch {
        /* ignore */
      }
    });
    es.addEventListener("status", (ev) => {
      try {
        renderJob(JSON.parse(ev.data));
      } catch {
        /* ignore */
      }
    });

    // If the console window is closed, /api/events drops and /api/health fails -> close the app window cleanly
    es.onerror = () => {
      if (!sseConnectedOnce || disconnectCheckTimer) return;
      disconnectCheckTimer = setTimeout(async () => {
        disconnectCheckTimer = null;
        try {
          const r = await fetch("/api/health", { cache: "no-store" });
          if (r.ok) {
            const h = await r.json();
            if (h && h.ok) return;
          }
        } catch {
          /* Engine is down */
        }
        try {
          es.close();
        } catch {
          /* ignore */
        }
        $("footerStatus").textContent = "Local engine stopped — closing window...";
        window.close();
        // Fallback attempt for browsers requiring self-open before close
        setTimeout(() => {
          try {
            window.open("", "_self");
            window.close();
          } catch {
            /* ignore */
          }
        }, 150);
      }, 1500);
    };

    // Cleanly shut down the local engine + console window when the standalone app window closes
    let sentShutdown = false;
    const notifyShutdown = () => {
      if (sentShutdown) return;
      sentShutdown = true;
      if (navigator.sendBeacon) {
        navigator.sendBeacon("/api/shutdown");
      }
    };
    window.addEventListener("pagehide", notifyShutdown);
    window.addEventListener("beforeunload", notifyShutdown);
  }

  init();
})();
