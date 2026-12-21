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
    libFilter: "all",
    audioQueue: [],
    audioIndex: -1,
    audioLoop: false,
    audioShuffle: false,
    transportTarget: "inapp",
    miniWin: null,
    videoQueue: [],
    videoIndex: -1,
    videoLoop: false,
    videoAutoNext: true,
    currentCatalog: null,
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

  $("btnBrowseVlc").addEventListener("click", async () => {
    try {
      const res = await api("/api/browse/file", {
        method: "POST",
        body: JSON.stringify({
          title: "Locate vlc.exe",
          initial_dir: "C:\\Program Files\\VideoLAN\\VLC",
          filetypes: [["VLC Executable", "vlc.exe"], ["Executables", "*.exe"], ["All Files", "*.*"]],
        }),
      });
      if (res.path) {
        $("inputVlcPath").value = res.path;
        const saved = await api("/api/settings", {
          method: "POST",
          body: JSON.stringify({ vlc_path: res.path }),
        });
        renderEnv(saved.env);
        toast("VLC path updated.");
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
      vlc_auto_send: $("chkVlcAutoSend").checked,
      vlc_send_mode: $("selectVlcMode").value,
      vlc_path: $("inputVlcPath").value.trim(),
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

  /* ---------------- AIMP & VLC Actions ---------------- */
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
        setTransportTarget("aimp");
        toast(`Sent ${res.count || 1} audio item(s) to AIMP.`);
      }
    } catch (err) {
      toast(err.message, true);
    }
  }

  async function sendToVlc({ paths = [], output_dir = "", mode = "play" }) {
    try {
      const res = await api("/api/vlc/send", {
        method: "POST",
        body: JSON.stringify({
          paths,
          output_dir,
          mode,
          vlc_path: $("inputVlcPath").value.trim(),
        }),
      });
      if (mode === "launch") {
        toast("VLC launched.");
      } else {
        toast(`Sent video playlist/file(s) to VLC (${res.mode}).`);
      }
    } catch (err) {
      toast(err.message, true);
    }
  }

  $("btnLaunchAimp").addEventListener("click", () => sendToAimp({ mode: "launch" }));
  $("btnLaunchVlc").addEventListener("click", () => sendToVlc({ mode: "launch" }));

  $("btnSendAimpQueue").addEventListener("click", () => {
    const dir = (state.job && state.job.output_dir) || $("inputOutputDir").value.trim();
    sendToAimp({ output_dir: dir, mode: "insert" });
  });

  $("btnSendAimpPlay").addEventListener("click", () => {
    const dir = (state.job && state.job.output_dir) || $("inputOutputDir").value.trim();
    sendToAimp({ output_dir: dir, mode: "add_play" });
  });

  $("btnSendVlcPlay").addEventListener("click", () => {
    const dir = (state.job && state.job.output_dir) || $("inputOutputDir").value.trim();
    sendToVlc({ output_dir: dir, mode: "play" });
  });

  $("btnSendVlcQueue").addEventListener("click", () => {
    const dir = (state.job && state.job.output_dir) || $("inputOutputDir").value.trim();
    sendToVlc({ output_dir: dir, mode: "enqueue" });
  });

  function setTransportTarget(target) {
    state.transportTarget = target === "aimp" ? "aimp" : "inapp";
    document.querySelectorAll("#transportTargetToggle .tt-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.transportTarget === state.transportTarget);
    });
  }

  document.querySelectorAll("#transportTargetToggle .tt-btn").forEach((btn) => {
    btn.addEventListener("click", () => setTransportTarget(btn.dataset.transportTarget));
  });

  document.querySelectorAll("[data-transport-ctrl]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const action = btn.dataset.transportCtrl;
      if (state.transportTarget === "inapp") {
        if (action === "play") {
          if (state.audioIndex < 0 && state.audioQueue.length > 0) {
            playAudioAt(0);
          } else if (audioEl.src) {
            audioEl.play().catch(() => {});
          } else {
            toast("Select a track in Library & Players or switch transport to AIMP.", true);
          }
        } else if (action === "pause") {
          audioEl.pause();
        } else if (action === "stop") {
          stopAudioPlayer();
        } else if (action === "next") {
          playNextAudio();
        } else if (action === "prev") {
          playPrevAudio();
        }
        return;
      }
      try {
        await api("/api/aimp/control", {
          method: "POST",
          body: JSON.stringify({
            action,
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
      if (!el) return;
      el.classList.toggle("ok", Boolean(obj && obj.ok));
      el.classList.toggle("err", Boolean(obj && !obj.ok));
      const tip = obj && obj.ok ? `${label} ready: ${obj.path}` : `${label} not detected — check installation.`;
      el.setAttribute("data-tooltip", tip);
    };
    setPill("pillYtdlp", env.ytdlp, "yt-dlp");
    setPill("pillFfmpeg", env.ffmpeg, "FFmpeg");
    setPill("pillAimp", env.aimp, "AIMP");
    setPill("pillVlc", env.vlc, "VLC");

    const dot = $("aimpDot");
    dot.classList.toggle("ok", Boolean(env.aimp && env.aimp.ok));
    dot.classList.toggle("err", Boolean(env.aimp && !env.aimp.ok));

    const vdot = $("vlcDot");
    if (vdot) {
      vdot.classList.toggle("ok", Boolean(env.vlc && env.vlc.ok));
      vdot.classList.toggle("err", Boolean(env.vlc && !env.vlc.ok));
    }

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

  /* ---------------- Built-in Audio Player & Break-Out Mini-Player ---------------- */
  const audioEl = $("audioPlayer");
  let isSeekingAudio = false;
  audioEl.volume = 0.9;

  const SVG_LOOP = `<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="17 2 21 6 17 10"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/><polyline points="7 22 3 18 7 14"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/></svg>`;
  const SVG_SHUFFLE = `<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="16 3 21 3 21 8"/><line x1="4" y1="20" x2="21" y2="3"/><polyline points="21 16 21 21 16 21"/><line x1="15" y1="15" x2="21" y2="21"/><line x1="4" y1="4" x2="9" y2="9"/></svg>`;
  const SVG_VOL_ON = `<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/></svg>`;
  const SVG_VOL_MUTE = `<svg class="ui-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><line x1="23" y1="9" x2="17" y2="15"/><line x1="17" y1="9" x2="23" y2="15"/></svg>`;

  function syncAudioToggleUI() {
    audioEl.loop = state.audioLoop;
    $("btnApLoop").classList.toggle("active-toggle", state.audioLoop);
    $("btnApShuffle").classList.toggle("active-toggle", state.audioShuffle);
    const playing = !audioEl.paused && Boolean(audioEl.src);
    $("btnApPlayPause").textContent = playing ? "⏸" : "▶";
    $("btnApMute").innerHTML = audioEl.muted || audioEl.volume === 0 ? SVG_VOL_MUTE : SVG_VOL_ON;
    if (!state.job || !state.job.running) {
      $("waveform").classList.toggle("active", playing);
    }
    syncMiniPlayerUI();
  }

  function highlightPlayingAudioRow() {
    const activeItem = state.audioQueue[state.audioIndex];
    const activePath = activeItem ? activeItem.mp3 : "";
    document.querySelectorAll("#libraryContent tr[data-audio-path]").forEach((tr) => {
      tr.classList.toggle("playing-row", Boolean(activePath) && tr.dataset.audioPath === activePath);
    });
  }

  function playAudioAt(index) {
    if (!state.audioQueue.length) {
      toast("No audio tracks found in this archive.", true);
      return;
    }
    const idx = ((index % state.audioQueue.length) + state.audioQueue.length) % state.audioQueue.length;
    const item = state.audioQueue[idx];
    if (!item || !item.mp3) {
      toast("MP3 file path missing for this track.", true);
      return;
    }
    state.audioIndex = idx;
    setTransportTarget("inapp");

    $("audioStage").classList.remove("hidden");
    $("apTitle").textContent = item.title || "Track";
    $("apSub").textContent = [item.artist, item.album].filter(Boolean).join(" · ") || "Audio Track";
    $("apCounter").textContent = `${idx + 1} / ${state.audioQueue.length}`;
    $("apCover").src = item.cover ? `/api/image?path=${encodeURIComponent(item.cover)}` : "/assets/music_magnet.svg";

    audioEl.src = `/api/media?path=${encodeURIComponent(item.mp3)}`;
    audioEl.load();
    audioEl.play().catch(() => {});
    highlightPlayingAudioRow();
    syncAudioToggleUI();
    $("footerStatus").textContent = `Playing Audio: ${item.title}`;
  }

  function playNextAudio() {
    if (!state.audioQueue.length) return;
    if (state.audioShuffle && state.audioQueue.length > 1) {
      let nextIdx = state.audioIndex;
      while (nextIdx === state.audioIndex) {
        nextIdx = Math.floor(Math.random() * state.audioQueue.length);
      }
      playAudioAt(nextIdx);
    } else {
      playAudioAt(state.audioIndex + 1);
    }
  }

  function playPrevAudio() {
    if (!state.audioQueue.length) return;
    if (audioEl.currentTime > 3) {
      audioEl.currentTime = 0;
      return;
    }
    playAudioAt(state.audioIndex - 1);
  }

  function stopAudioPlayer() {
    audioEl.pause();
    if (audioEl.src) {
      audioEl.currentTime = 0;
    }
    $("apSeek").value = 0;
    $("apCurrentTime").textContent = "0:00";
    syncAudioToggleUI();
  }

  function closeAudioPlayer() {
    stopAudioPlayer();
    audioEl.removeAttribute("src");
    audioEl.load();
    $("audioStage").classList.add("hidden");
    state.audioIndex = -1;
    highlightPlayingAudioRow();
    if (state.miniWin && !state.miniWin.closed) {
      try {
        state.miniWin.close();
      } catch {
        /* ignore */
      }
      state.miniWin = null;
    }
  }

  audioEl.addEventListener("play", syncAudioToggleUI);
  audioEl.addEventListener("pause", syncAudioToggleUI);
  audioEl.addEventListener("volumechange", syncAudioToggleUI);
  audioEl.addEventListener("ended", () => {
    if (!state.audioLoop && state.audioQueue.length > 1) {
      playNextAudio();
    } else {
      syncAudioToggleUI();
    }
  });
  audioEl.addEventListener("loadedmetadata", () => {
    $("apDuration").textContent = fmtDuration(audioEl.duration) || "0:00";
    syncMiniPlayerUI();
  });
  audioEl.addEventListener("timeupdate", () => {
    if (isSeekingAudio) return;
    const dur = audioEl.duration || 0;
    const cur = audioEl.currentTime || 0;
    $("apCurrentTime").textContent = fmtDuration(cur) || "0:00";
    $("apDuration").textContent = fmtDuration(dur) || "0:00";
    if (dur > 0) {
      $("apSeek").value = String(Math.round((cur / dur) * 1000));
    }
    syncMiniPlayerTime();
  });

  $("apSeek").addEventListener("input", () => {
    isSeekingAudio = true;
    const dur = audioEl.duration || 0;
    const pct = Number($("apSeek").value) / 1000;
    $("apCurrentTime").textContent = fmtDuration(dur * pct) || "0:00";
  });
  $("apSeek").addEventListener("change", () => {
    const dur = audioEl.duration || 0;
    if (dur > 0) {
      audioEl.currentTime = (Number($("apSeek").value) / 1000) * dur;
    }
    isSeekingAudio = false;
  });
  $("apVolume").addEventListener("input", () => {
    audioEl.volume = Number($("apVolume").value);
    if (audioEl.volume > 0 && audioEl.muted) audioEl.muted = false;
  });
  $("btnApMute").addEventListener("click", () => {
    audioEl.muted = !audioEl.muted;
    syncAudioToggleUI();
  });
  $("btnApPrev").addEventListener("click", playPrevAudio);
  $("btnApNext").addEventListener("click", playNextAudio);
  $("btnApStop").addEventListener("click", stopAudioPlayer);
  $("btnApPlayPause").addEventListener("click", () => {
    if (audioEl.paused) {
      if (state.audioIndex < 0 && state.audioQueue.length) playAudioAt(0);
      else audioEl.play().catch(() => {});
    } else {
      audioEl.pause();
    }
  });
  $("btnApLoop").addEventListener("click", () => {
    state.audioLoop = !state.audioLoop;
    syncAudioToggleUI();
    toast(state.audioLoop ? "Audio loop enabled." : "Audio loop disabled.");
  });
  $("btnApShuffle").addEventListener("click", () => {
    state.audioShuffle = !state.audioShuffle;
    syncAudioToggleUI();
    toast(state.audioShuffle ? "Audio shuffle enabled." : "Audio shuffle disabled.");
  });
  $("btnApToAimp").addEventListener("click", () => {
    const item = state.audioQueue[state.audioIndex];
    if (!item || !item.mp3) return;
    audioEl.pause();
    sendToAimp({ paths: [item.mp3], mode: "add_play" });
  });
  $("btnApClose").addEventListener("click", closeAudioPlayer);

  /* ---------------- Break-Out Floating Audio Mini-Player (Document PiP / Popup) ---------------- */
  function syncMiniPlayerTime() {
    const w = state.miniWin;
    if (!w || w.closed) return;
    const doc = w.document;
    const dur = audioEl.duration || 0;
    const cur = audioEl.currentTime || 0;
    const seek = doc.getElementById("mSeek");
    const tCur = doc.getElementById("mCur");
    const tDur = doc.getElementById("mDur");
    if (tCur) tCur.textContent = fmtDuration(cur) || "0:00";
    if (tDur) tDur.textContent = fmtDuration(dur) || "0:00";
    if (seek && !seek.dataset.dragging && dur > 0) {
      seek.value = String(Math.round((cur / dur) * 1000));
    }
  }

  function syncMiniPlayerUI() {
    const w = state.miniWin;
    if (!w || w.closed) return;
    const doc = w.document;
    const item = state.audioQueue[state.audioIndex] || {};
    const playing = !audioEl.paused && Boolean(audioEl.src);
    const titleEl = doc.getElementById("mTitle");
    const subEl = doc.getElementById("mSub");
    const covEl = doc.getElementById("mCover");
    const playBtn = doc.getElementById("mPlay");
    const loopBtn = doc.getElementById("mLoop");
    const shufBtn = doc.getElementById("mShuffle");
    const volEl = doc.getElementById("mVol");
    if (titleEl) titleEl.textContent = item.title || "No track loaded";
    if (subEl) subEl.textContent = [item.artist, item.album].filter(Boolean).join(" · ") || "Music Magnet";
    if (covEl) {
      covEl.src = item.cover ? `${location.origin}/api/image?path=${encodeURIComponent(item.cover)}` : `${location.origin}/assets/music_magnet.svg`;
    }
    if (playBtn) playBtn.textContent = playing ? "⏸" : "▶";
    if (loopBtn) loopBtn.classList.toggle("on", state.audioLoop);
    if (shufBtn) shufBtn.classList.toggle("on", state.audioShuffle);
    if (volEl) volEl.value = String(audioEl.volume);
    syncMiniPlayerTime();
  }

  async function openAudioMiniPlayer() {
    if (state.audioIndex < 0 && state.audioQueue.length > 0) {
      playAudioAt(0);
    }
    if (state.miniWin && !state.miniWin.closed) {
      state.miniWin.focus();
      syncMiniPlayerUI();
      return;
    }

    let win = null;
    if ("documentPictureInPicture" in window && window.documentPictureInPicture.requestWindow) {
      try {
        win = await window.documentPictureInPicture.requestWindow({ width: 420, height: 196 });
      } catch {
        win = null;
      }
    }
    if (!win) {
      win = window.open("", "MusicMagnetMiniPlayer", "width=430,height=210,popup=yes,resizable=yes");
    }
    if (!win) {
      toast("Pop-out window was blocked. Allow popups for 127.0.0.1.", true);
      return;
    }
    state.miniWin = win;

    const theme = document.documentElement.getAttribute("data-theme") || "aimp";
    const styles = getComputedStyle(document.documentElement);
    const bg = styles.getPropertyValue("--bg-app").trim() || "#141414";
    const card = styles.getPropertyValue("--bg-card").trim() || "#1e1e1e";
    const text = styles.getPropertyValue("--text").trim() || "#efefef";
    const muted = styles.getPropertyValue("--text-muted").trim() || "#9a9a9a";
    const accent = styles.getPropertyValue("--accent").trim() || "#d47d1e";
    const accentBright = styles.getPropertyValue("--accent-bright").trim() || "#f5a020";
    const onAccent = styles.getPropertyValue("--text-on-accent").trim() || "#141414";
    const border = styles.getPropertyValue("--border-strong").trim() || "#3a3a3a";
    const barBg = styles.getPropertyValue("--transport-bg").trim() || "#c87419";
    const barText = styles.getPropertyValue("--transport-text").trim() || "#ffffff";

    const doc = win.document;
    doc.open();
    doc.write(`<!DOCTYPE html><html data-theme="${theme}"><head><meta charset="utf-8"><title>Music Magnet — Mini Player</title>
    <style>
      *{box-sizing:border-box}
      body{margin:0;background:${bg};color:${text};font-family:"Segoe UI",system-ui,sans-serif;display:flex;flex-direction:column;height:100vh;overflow:hidden;user-select:none}
      .top{display:flex;align-items:center;gap:12px;padding:12px;flex:1;background:${card}}
      .cov{width:64px;height:64px;object-fit:cover;border-radius:4px;border:1px solid ${border};flex-shrink:0;background:${bg}}
      .meta{min-width:0;flex:1}
      .title{font-weight:700;font-size:14px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-bottom:3px}
      .sub{font-size:11.5px;color:${muted};white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      .scrub{display:flex;align-items:center;gap:8px;padding:6px 12px;background:${card};border-top:1px solid ${border}}
      .scrub span{font-size:11px;color:${muted};font-variant-numeric:tabular-nums;min-width:32px;text-align:center}
      .scrub input{flex:1;accent-color:${accentBright};cursor:pointer}
      .bar{display:flex;align-items:center;justify-content:space-between;padding:8px 12px;background:${barBg};color:${barText};gap:8px}
      .ctrls{display:flex;align-items:center;gap:6px}
      button{display:inline-flex;align-items:center;justify-content:center;background:rgba(0,0,0,.22);border:1px solid rgba(255,255,255,.24);color:${barText};border-radius:4px;padding:5px 9px;font-size:13px;font-weight:700;cursor:pointer}
      button:hover{background:rgba(0,0,0,.36)}
      button.play{background:${onAccent === "#ffffff" ? accent : "rgba(0,0,0,.32)"};border-width:2px;padding:5px 12px}
      button.on{background:${accentBright};color:${onAccent};border-color:${accentBright}}
      .ui-ico{width:14px;height:14px;display:block}
      .vol{width:70px;accent-color:${barText};cursor:pointer}
    </style></head><body>
      <div class="top">
        <img id="mCover" class="cov" src="${location.origin}/assets/music_magnet.svg" alt="">
        <div class="meta">
          <div id="mTitle" class="title">Music Magnet</div>
          <div id="mSub" class="sub">Ready</div>
        </div>
      </div>
      <div class="scrub">
        <span id="mCur">0:00</span>
        <input id="mSeek" type="range" min="0" max="1000" value="0">
        <span id="mDur">0:00</span>
      </div>
      <div class="bar">
        <div class="ctrls">
          <button id="mPrev" title="Previous">⏮</button>
          <button id="mPlay" class="play" title="Play/Pause">▶</button>
          <button id="mNext" title="Next">⏭</button>
          <button id="mLoop" title="Loop Track">${SVG_LOOP}</button>
          <button id="mShuffle" title="Shuffle">${SVG_SHUFFLE}</button>
        </div>
        <input id="mVol" class="vol" type="range" min="0" max="1" step="0.02" value="${audioEl.volume}" title="Volume">
      </div>
    </body></html>`);
    doc.close();

    doc.getElementById("mPrev").addEventListener("click", playPrevAudio);
    doc.getElementById("mNext").addEventListener("click", playNextAudio);
    doc.getElementById("mPlay").addEventListener("click", () => {
      if (audioEl.paused) {
        if (state.audioIndex < 0 && state.audioQueue.length) playAudioAt(0);
        else audioEl.play().catch(() => {});
      } else {
        audioEl.pause();
      }
    });
    doc.getElementById("mLoop").addEventListener("click", () => {
      state.audioLoop = !state.audioLoop;
      syncAudioToggleUI();
    });
    doc.getElementById("mShuffle").addEventListener("click", () => {
      state.audioShuffle = !state.audioShuffle;
      syncAudioToggleUI();
    });
    const mSeek = doc.getElementById("mSeek");
    mSeek.addEventListener("input", () => {
      mSeek.dataset.dragging = "1";
    });
    mSeek.addEventListener("change", () => {
      const dur = audioEl.duration || 0;
      if (dur > 0) audioEl.currentTime = (Number(mSeek.value) / 1000) * dur;
      delete mSeek.dataset.dragging;
    });
    doc.getElementById("mVol").addEventListener("input", (ev) => {
      audioEl.volume = Number(ev.target.value);
      $("apVolume").value = ev.target.value;
    });
    win.addEventListener("pagehide", () => {
      state.miniWin = null;
    });
    syncMiniPlayerUI();
  }

  $("btnApPopout").addEventListener("click", openAudioMiniPlayer);
  $("btnFooterPopout").addEventListener("click", openAudioMiniPlayer);

  /* ---------------- Built-in Video & Shorts Player ---------------- */
  const videoEl = $("videoPlayer");

  function syncVideoToggleUI() {
    videoEl.loop = state.videoLoop;
    $("btnVpLoop").classList.toggle("active-toggle", state.videoLoop);
    $("btnVpAutoNext").classList.toggle("active-toggle", state.videoAutoNext);
  }

  function highlightPlayingVideoRow() {
    const activeItem = state.videoQueue[state.videoIndex];
    const activePath = activeItem ? activeItem.mp4 : "";
    document.querySelectorAll("#libraryContent tr[data-video-path]").forEach((tr) => {
      tr.classList.toggle("playing-row", Boolean(activePath) && tr.dataset.videoPath === activePath);
    });
  }

  function playVideoAt(index, { forceLoop = null } = {}) {
    if (!state.videoQueue.length) {
      toast("No videos or shorts found in this archive.", true);
      return;
    }
    const idx = ((index % state.videoQueue.length) + state.videoQueue.length) % state.videoQueue.length;
    const item = state.videoQueue[idx];
    if (!item || !item.mp4) {
      toast("MP4 file path missing for this item.", true);
      return;
    }
    state.videoIndex = idx;
    if (forceLoop !== null) {
      state.videoLoop = Boolean(forceLoop);
    }
    syncVideoToggleUI();

    $("videoStage").classList.remove("hidden");
    $("vpKind").textContent = (item.kind || "video").toUpperCase();
    $("vpTitle").textContent = item.title || "Video";
    $("vpCounter").textContent = `${idx + 1} / ${state.videoQueue.length}`;

    Array.from(videoEl.querySelectorAll("track")).forEach((t) => t.remove());

    videoEl.poster = item.thumbnail ? `/api/image?path=${encodeURIComponent(item.thumbnail)}` : "";
    videoEl.src = `/api/media?path=${encodeURIComponent(item.mp4)}`;

    if (item.srt) {
      const track = document.createElement("track");
      track.kind = "subtitles";
      track.label = "Captions";
      track.srclang = "en";
      track.src = `/api/subtitles?path=${encodeURIComponent(item.srt)}`;
      videoEl.appendChild(track);
    }

    videoEl.load();
    videoEl.play().catch(() => {});
    highlightPlayingVideoRow();
    $("footerStatus").textContent = `Playing ${item.kind === "short" ? "Short" : "Video"}: ${item.title}`;
  }

  function closeVideoPlayer() {
    videoEl.pause();
    videoEl.removeAttribute("src");
    videoEl.load();
    $("videoStage").classList.add("hidden");
    state.videoIndex = -1;
    highlightPlayingVideoRow();
  }

  videoEl.addEventListener("ended", () => {
    if (!state.videoLoop && state.videoAutoNext && state.videoQueue.length > 1) {
      playVideoAt(state.videoIndex + 1);
    }
  });

  $("btnVpPrev").addEventListener("click", () => playVideoAt(state.videoIndex - 1));
  $("btnVpNext").addEventListener("click", () => playVideoAt(state.videoIndex + 1));
  $("btnVpLoop").addEventListener("click", () => {
    state.videoLoop = !state.videoLoop;
    syncVideoToggleUI();
    toast(state.videoLoop ? "Video loop enabled." : "Video loop disabled.");
  });
  $("btnVpAutoNext").addEventListener("click", () => {
    state.videoAutoNext = !state.videoAutoNext;
    syncVideoToggleUI();
  });
  $("btnVpPip").addEventListener("click", async () => {
    try {
      if (document.pictureInPictureElement) {
        await document.exitPictureInPicture();
      } else if (videoEl.requestPictureInPicture) {
        await videoEl.requestPictureInPicture();
      } else {
        toast("Picture-in-Picture is not supported in this browser.", true);
      }
    } catch (err) {
      toast(err.message || "Could not toggle Picture-in-Picture.", true);
    }
  });
  $("btnVpFullscreen").addEventListener("click", () => {
    if (document.fullscreenElement) {
      document.exitFullscreen().catch(() => {});
    } else if (videoEl.requestFullscreen) {
      videoEl.requestFullscreen().catch(() => {});
    }
  });
  $("btnVpVlc").addEventListener("click", () => {
    const item = state.videoQueue[state.videoIndex];
    if (!item || !item.mp4) return;
    videoEl.pause();
    sendToVlc({ paths: [item.mp4], mode: state.videoLoop ? "loop" : "play" });
  });
  $("btnVpExternal").addEventListener("click", async () => {
    const item = state.videoQueue[state.videoIndex];
    if (!item || !item.mp4) return;
    try {
      await api("/api/open-file", { method: "POST", body: JSON.stringify({ path: item.mp4 }) });
    } catch (err) {
      toast(err.message, true);
    }
  });
  $("btnVpClose").addEventListener("click", closeVideoPlayer);

  document.querySelectorAll("#libFilterBar .filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.libFilter = btn.dataset.libFilter || "all";
      document.querySelectorAll("#libFilterBar .filter-pill").forEach((b) => {
        b.classList.toggle("active", b.dataset.libFilter === state.libFilter);
      });
      if (state.currentCatalog) {
        renderCatalogItems(state.currentCatalog);
      }
    });
  });

  function renderVideoSection(container, title, subtitle, list) {
    if (!list.length) return;
    const block = document.createElement("div");
    block.className = "album-block";
    block.innerHTML = `
      <div class="album-head">
        <img class="album-cover" src="/assets/music_magnet.svg" alt="" />
        <div class="album-info">
          <div class="album-title"></div>
          <div class="album-meta"></div>
        </div>
        <div class="btn-row">
          <button type="button" class="btn btn-sm btn-primary sec-play-vids" data-tooltip="Play this video section inside Music Magnet's built-in video player.">▶ Play In-App</button>
          <button type="button" class="btn btn-sm btn-secondary sec-vlc-play" data-tooltip="Export video-only playlist (.m3u8) and play in VLC Media Player.">▶ VLC</button>
          <button type="button" class="btn btn-sm btn-secondary sec-vlc-loop" data-tooltip="Export video-only playlist (.m3u8) and play continuously on Loop in VLC.">${SVG_LOOP} VLC Loop</button>
        </div>
      </div>
      <table class="track-table"><tbody></tbody></table>
    `;
    block.querySelector(".album-title").textContent = title;
    block.querySelector(".album-meta").textContent = subtitle;
    block.querySelector(".sec-play-vids").addEventListener("click", () => {
      const firstIdx = state.videoQueue.findIndex((q) => q.mp4 === list[0].mp4);
      playVideoAt(firstIdx >= 0 ? firstIdx : 0, { forceLoop: false });
    });
    block.querySelector(".sec-vlc-play").addEventListener("click", () =>
      sendToVlc({ output_dir: state.selectedCatalogDir, mode: "play" })
    );
    block.querySelector(".sec-vlc-loop").addEventListener("click", () =>
      sendToVlc({ output_dir: state.selectedCatalogDir, mode: "loop" })
    );

    const tbody = block.querySelector("tbody");
    list.forEach((v) => {
      const qIdx = state.videoQueue.findIndex((q) => q.mp4 === v.mp4);
      const thumbSrc = v.thumbnail
        ? `/api/image?path=${encodeURIComponent(v.thumbnail)}`
        : "/assets/music_magnet.svg";
      const row = document.createElement("tr");
      row.dataset.videoPath = v.mp4;
      row.innerHTML = `
        <td class="track-thumb-cell"><img class="video-thumb" src="${thumbSrc}" alt="" /></td>
        <td class="track-title"></td>
        <td class="track-dur">${fmtDuration(v.duration_sec)}</td>
        <td class="video-actions">
          <button type="button" class="btn btn-sm btn-primary vid-play" data-tooltip="Play this MP4 inside Music Magnet.">▶ Play</button>
          <button type="button" class="btn btn-sm btn-secondary vid-loop" data-tooltip="Play this MP4 on continuous loop inside Music Magnet.">${SVG_LOOP}</button>
          <button type="button" class="btn btn-sm btn-secondary vid-vlc" data-tooltip="Open and play this MP4 directly in VLC Media Player.">VLC</button>
          <button type="button" class="btn btn-sm btn-ghost vid-ext" data-tooltip="Open this MP4 in your default Windows player.">↗</button>
        </td>
      `;
      row.querySelector(".track-title").textContent = v.title || "Untitled Video";
      row.querySelector(".vid-play").addEventListener("click", () =>
        playVideoAt(qIdx >= 0 ? qIdx : 0, { forceLoop: false })
      );
      row.querySelector(".vid-loop").addEventListener("click", () =>
        playVideoAt(qIdx >= 0 ? qIdx : 0, { forceLoop: true })
      );
      row.querySelector(".vid-vlc").addEventListener("click", () =>
        sendToVlc({ paths: [v.mp4], mode: "play" })
      );
      row.querySelector(".vid-ext").addEventListener("click", async () => {
        try {
          await api("/api/open-file", { method: "POST", body: JSON.stringify({ path: v.mp4 }) });
        } catch (err) {
          toast(err.message, true);
        }
      });
      tbody.appendChild(row);
    });
    container.appendChild(block);
  }

  function renderCatalogItems(data) {
    const container = $("libraryContent");
    container.innerHTML = "";
    const filter = state.libFilter || "all";
    const showAudio = filter === "all" || filter === "audio";
    const showVideos = filter === "all" || filter === "videos";
    const showShorts = filter === "all" || filter === "shorts";

    const itemsById = {};
    (data.items || []).forEach((it) => {
      if (it.kind === "release_track" || it.kind === "single") {
        itemsById[it.youtube_id] = it;
      }
    });

    if (showAudio) {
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
              <button type="button" class="btn btn-sm btn-primary alb-play-inapp" data-tooltip="Play this album inside Music Magnet (supports Pop-Out mini-player).">▶ In-App</button>
              <button type="button" class="btn btn-sm btn-secondary alb-queue" data-tooltip="Add all tracks in this album to AIMP's active playlist.">+ AIMP</button>
              <button type="button" class="btn btn-sm btn-secondary alb-play" data-tooltip="Add and immediately play this album in AIMP.">AIMP ▶</button>
            </div>
          </div>
          <table class="track-table"><tbody></tbody></table>
        `;
        block.querySelector(".album-title").textContent = rel.title || "Untitled Album";
        block.querySelector(".album-meta").textContent =
          `${rel.artist || ""} · ${rel.release_date || ""} · ${(rel.tracks || []).length} tracks`;
        block.querySelector(".alb-play-inapp").addEventListener("click", () => {
          const firstIdx = state.audioQueue.findIndex((q) => q.mp3 === mp3Paths[0]);
          playAudioAt(firstIdx >= 0 ? firstIdx : 0);
        });
        block.querySelector(".alb-queue").addEventListener("click", () =>
          sendToAimp({ paths: mp3Paths, mode: "insert" })
        );
        block.querySelector(".alb-play").addEventListener("click", () =>
          sendToAimp({ paths: mp3Paths, mode: "add_play" })
        );

        const tbody = block.querySelector("tbody");
        (rel.tracks || []).forEach((tr, idx) => {
          const full = itemsById[tr.youtube_id] || {};
          const aIdx = state.audioQueue.findIndex((q) => q.mp3 === tr.mp3);
          const row = document.createElement("tr");
          row.dataset.audioPath = tr.mp3 || "";
          row.innerHTML = `
            <td class="track-num">${tr.track_number || idx + 1}</td>
            <td class="track-title"></td>
            <td class="track-dur">${fmtDuration(full.duration_sec)}</td>
            <td class="track-actions">
              <button type="button" class="btn btn-sm btn-primary tr-inapp" data-tooltip="Play this track inside Music Magnet.">▶</button>
              <button type="button" class="btn btn-sm btn-ghost tr-q" data-tooltip="Add this track to AIMP's active playlist.">+ AIMP</button>
              <button type="button" class="btn btn-sm btn-secondary tr-p" data-tooltip="Play this track immediately in AIMP.">AIMP</button>
            </td>
          `;
          row.querySelector(".track-title").textContent = tr.title || "Untitled";
          row.querySelector(".tr-inapp").addEventListener("click", () => playAudioAt(aIdx >= 0 ? aIdx : 0));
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
              <button type="button" class="btn btn-sm btn-primary alb-play-inapp" data-tooltip="Play singles inside Music Magnet.">▶ In-App</button>
              <button type="button" class="btn btn-sm btn-secondary alb-queue" data-tooltip="Add all singles to AIMP's active playlist.">+ AIMP</button>
              <button type="button" class="btn btn-sm btn-secondary alb-play" data-tooltip="Play all singles in AIMP.">AIMP ▶</button>
            </div>
          </div>
          <table class="track-table"><tbody></tbody></table>
        `;
        block.querySelector(".alb-play-inapp").addEventListener("click", () => {
          const firstIdx = state.audioQueue.findIndex((q) => q.mp3 === mp3Paths[0]);
          playAudioAt(firstIdx >= 0 ? firstIdx : 0);
        });
        block.querySelector(".alb-queue").addEventListener("click", () =>
          sendToAimp({ paths: mp3Paths, mode: "insert" })
        );
        block.querySelector(".alb-play").addEventListener("click", () =>
          sendToAimp({ paths: mp3Paths, mode: "add_play" })
        );
        const tbody = block.querySelector("tbody");
        singles.forEach((s, idx) => {
          const mp3 = (s.files || {}).mp3;
          const aIdx = state.audioQueue.findIndex((q) => q.mp3 === mp3);
          const row = document.createElement("tr");
          row.dataset.audioPath = mp3 || "";
          row.innerHTML = `
            <td class="track-num">${idx + 1}</td>
            <td class="track-title"></td>
            <td class="track-dur">${fmtDuration(s.duration_sec)}</td>
            <td class="track-actions">
              <button type="button" class="btn btn-sm btn-primary tr-inapp" data-tooltip="Play this track inside Music Magnet.">▶</button>
              <button type="button" class="btn btn-sm btn-ghost tr-q" data-tooltip="Add this track to AIMP's active playlist.">+ AIMP</button>
              <button type="button" class="btn btn-sm btn-secondary tr-p" data-tooltip="Play this track immediately in AIMP.">AIMP</button>
            </td>
          `;
          row.querySelector(".track-title").textContent = s.title || "Untitled";
          row.querySelector(".tr-inapp").addEventListener("click", () => playAudioAt(aIdx >= 0 ? aIdx : 0));
          row.querySelector(".tr-q").addEventListener("click", () => sendToAimp({ paths: [mp3], mode: "insert" }));
          row.querySelector(".tr-p").addEventListener("click", () => sendToAimp({ paths: [mp3], mode: "add_play" }));
          tbody.appendChild(row);
        });
        container.appendChild(block);
      }
    }

    const videos = state.videoQueue.filter((v) => v.kind === "video");
    const shorts = state.videoQueue.filter((v) => v.kind === "short");

    if (showVideos && videos.length > 0) {
      renderVideoSection(container, "Videos (MP4)", `${videos.length} downloaded video(s) — in-app player & VLC playlist support`, videos);
    }
    if (showShorts && shorts.length > 0) {
      renderVideoSection(container, "Shorts (MP4)", `${shorts.length} downloaded short(s) — in-app player & VLC playlist support`, shorts);
    }

    if (!container.children.length) {
      container.innerHTML = '<div class="empty-state">No items match this filter in the selected archive.</div>';
    }
    highlightPlayingAudioRow();
    highlightPlayingVideoRow();
  }

  async function loadCatalog(outputDir) {
    if (!outputDir) return;
    state.selectedCatalogDir = outputDir;
    renderRecent(state.settings.recent || []);
    try {
      const data = await api(`/api/catalog?output_dir=${encodeURIComponent(outputDir)}`);
      state.currentCatalog = data;
      const container = $("libraryContent");
      $("libTitle").textContent = data.artist || outputDir;
      $("libSubtitle").textContent = outputDir;

      const hasData = Boolean(data.exists);
      const items = data.items || [];
      const itemsById = {};
      items.forEach((it) => {
        if ((it.kind === "release_track" || it.kind === "single") && it.youtube_id) {
          itemsById[it.youtube_id] = it;
        }
      });

      const audioQueue = [];
      (data.releases || []).forEach((rel) => {
        (rel.tracks || []).forEach((tr) => {
          if (!tr.mp3) return;
          const full = itemsById[tr.youtube_id] || {};
          audioQueue.push({
            title: tr.title || full.title || "Untitled",
            artist: full.artist || rel.artist || data.artist || "",
            album: rel.title || "",
            mp3: tr.mp3,
            cover: (full.files && (full.files.album_art || full.files.song_art)) || rel.cover_art || null,
          });
        });
      });
      items
        .filter((i) => i.kind === "single" && i.files && i.files.mp3)
        .forEach((s) => {
          audioQueue.push({
            title: s.title || "Untitled",
            artist: s.artist || data.artist || "",
            album: s.album || "Singles",
            mp3: s.files.mp3,
            cover: s.files.song_art || null,
          });
        });
      state.audioQueue = audioQueue;
      state.audioIndex = -1;

      const audioCount = audioQueue.length;
      const videoItems = items
        .filter((i) => (i.kind === "video" || i.kind === "short") && i.files && i.files.mp4)
        .map((i) => ({
          kind: i.kind,
          title: i.title || "Untitled Video",
          duration_sec: i.duration_sec,
          mp4: i.files.mp4,
          thumbnail: i.files.thumbnail || null,
          srt: i.files.srt || null,
        }));
      state.videoQueue = videoItems;
      state.videoIndex = -1;

      const vidCount = videoItems.filter((v) => v.kind === "video").length;
      const shortCount = videoItems.filter((v) => v.kind === "short").length;

      $("cntAudio").textContent = audioCount;
      $("cntVideos").textContent = vidCount;
      $("cntShorts").textContent = shortCount;
      $("libFilterBar").classList.toggle("hidden", !hasData);
      $("btnLibPlayAudioInApp").classList.toggle("hidden", !hasData || audioCount === 0);
      $("btnLibQueueAll").classList.toggle("hidden", !hasData || audioCount === 0);
      $("btnLibPlayAll").classList.toggle("hidden", !hasData || audioCount === 0);
      $("btnLibPlayVideos").classList.toggle("hidden", !hasData || videoItems.length === 0);
      $("btnLibVlcPlay").classList.toggle("hidden", !hasData || videoItems.length === 0);
      $("btnLibVlcQueue").classList.toggle("hidden", !hasData || videoItems.length === 0);
      $("btnLibOpenDir").classList.toggle("hidden", !hasData);

      if (!hasData) {
        closeAudioPlayer();
        closeVideoPlayer();
        container.innerHTML = `<div class="empty-state">No <code>catalog.json</code> found in <code>${outputDir}</code>.</div>`;
        return;
      }

      renderCatalogItems(data);
    } catch (err) {
      toast(err.message, true);
    }
  }

  $("btnLibPlayAudioInApp").addEventListener("click", () => playAudioAt(0));
  $("btnLibPlayVideos").addEventListener("click", () => playVideoAt(0, { forceLoop: false }));
  $("btnLibVlcPlay").addEventListener("click", () =>
    sendToVlc({ output_dir: state.selectedCatalogDir, mode: "play" })
  );
  $("btnLibVlcQueue").addEventListener("click", () =>
    sendToVlc({ output_dir: state.selectedCatalogDir, mode: "enqueue" })
  );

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

    $("inputVlcPath").value = s.vlc_path || "";
    $("chkVlcAutoSend").checked = Boolean(s.vlc_auto_send);
    $("selectVlcMode").value = s.vlc_send_mode || "play";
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
