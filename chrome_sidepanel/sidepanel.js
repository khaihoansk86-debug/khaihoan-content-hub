// Content Hub v3.9 — Minimal Quick Page Switcher + Context-Aware Threads Bar + Collapsible Settings
const $ = id => document.getElementById(id);

const LOCAL_API_BASE = "http://127.0.0.1:8897";
const COMPOSER_URLS = {
  fb: "https://business.facebook.com/latest/composer",
  threads: "https://www.threads.com/",
  ig: "https://www.instagram.com/",
  tiktok: "https://www.tiktok.com/tiktokstudio/upload",
};

let CONFIG = {
  hub_url: "https://hub.khaihoanderma.com",
  auth_token: "",
  device_id: "",
  bound_profile_id: "",
  machine_name: "",
  machine_info: {},
  machine_label: "",
  chrome_profile_dir: "",
  chrome_profile_name: "",
  chrome_profile_email: "",
  auto_scrape: false,
};

let LOCAL_PROFILES = [];
let CURRENT_LOCAL_CHANNELS = [];
let SELECTED_PROFILE_DIR = "";

function toast(msg, err = false) {
  const el = $("toast");
  if (!el) return;
  el.textContent = msg;
  el.style.display = "block";
  el.style.borderColor = err ? "var(--red)" : "var(--accent)";
  el.style.color = err ? "var(--red)" : "var(--accent)";
  clearTimeout(el._t);
  el._t = setTimeout(() => (el.style.display = "none"), 3200);
}

function esc(s) {
  return String(s || "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function saveConfig() {
  await chrome.storage.local.set({ ch_v2_config: CONFIG });
}

async function loadCurrentProfileChannels() {
  const res = await chrome.storage.local.get("ch_v3_local_channels");
  CURRENT_LOCAL_CHANNELS = Array.isArray(res.ch_v3_local_channels?.channels)
    ? res.ch_v3_local_channels.channels
    : [];
  if (CONFIG.chrome_profile_dir && CURRENT_LOCAL_CHANNELS.length) {
    fetch(`${LOCAL_API_BASE}/_local/profile-channels`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        chrome_profile_dir: CONFIG.chrome_profile_dir,
        channels: CURRENT_LOCAL_CHANNELS,
      }),
    }).catch(() => {});
  }
}

async function refreshLocalProfiles() {
  for (const base of [LOCAL_API_BASE, "http://127.0.0.1:8896"]) {
    try {
      const allRes = await fetch(`${base}/_local/chrome-profiles`, { cache: "no-store" });
      if (allRes.ok) {
        const all = await allRes.json();
        if (Array.isArray(all.profiles) && all.profiles.length) {
          LOCAL_PROFILES = all.profiles;
          renderProfileDropdown();
          renderSelectedProfileChannels();
          return true;
        }
      }
    } catch (_) {}
  }
  renderProfileDropdown();
  renderSelectedProfileChannels();
  return false;
}

async function loadConfig() {
  const res = await chrome.storage.local.get(["ch_v2_config", "ch_v3_telemetry", "ch_v3_local_channels", "ch_gemini_gem_url"]);
  if (res.ch_v2_config) CONFIG = { ...CONFIG, ...res.ch_v2_config };
  try {
    const wdResp = await fetch(chrome.runtime.getURL("worker_defaults.json"));
    if (wdResp.ok) {
      const wd = await wdResp.json();
      if (wd && typeof wd === "object") {
        if (wd.hub_url) CONFIG.hub_url = wd.hub_url;
        if (wd.device_id) CONFIG.device_id = wd.device_id;
        if (wd.device_role) CONFIG.device_role = wd.device_role;
        if (wd.bound_profile_id && !CONFIG.bound_profile_id) CONFIG.bound_profile_id = wd.bound_profile_id;
        if (wd.machine_name) CONFIG.machine_name = wd.machine_name;
        if (wd.machine_label) CONFIG.machine_label = wd.machine_label;
        if (wd.auth_token && !CONFIG.auth_token) CONFIG.auth_token = wd.auth_token;
        if (wd.staff_name && !CONFIG.staff_name) CONFIG.staff_name = wd.staff_name;
        await saveConfig();
      }
    }
  } catch (_) {}

  if (!CONFIG.device_id) {
    CONFIG.device_id = "dev_" + Math.random().toString(36).slice(2, 10) + "_" + Date.now().toString(36);
    await saveConfig();
  }
  if ($("serverUrlInput")) $("serverUrlInput").value = CONFIG.hub_url || "https://hub.khaihoanderma.com";
  if ($("autoScrapeChk")) $("autoScrapeChk").checked = !!CONFIG.auto_scrape;
  if ($("gemUrlInput") && res.ch_gemini_gem_url) $("gemUrlInput").value = res.ch_gemini_gem_url;

  CURRENT_LOCAL_CHANNELS = Array.isArray(res.ch_v3_local_channels?.channels)
    ? res.ch_v3_local_channels.channels
    : [];

  const tryResolveProfile = async () => {
    for (const base of [LOCAL_API_BASE, "http://127.0.0.1:8896"]) {
      try {
        const pRes = await fetch(`${base}/_local/chrome-profile?device_id=${encodeURIComponent(CONFIG.device_id)}`, { cache: "no-store" });
        if (pRes.ok) {
          const p = await pRes.json();
          if (p?.found && p.chrome_profile_name) {
            CONFIG.device_id = p.stable_device_id || CONFIG.device_id;
            CONFIG.bound_profile_id = p.stable_device_id || CONFIG.device_id;
            CONFIG.machine_name = p.machine_name || CONFIG.machine_name;
            CONFIG.machine_info = p.machine_info || CONFIG.machine_info;
            CONFIG.chrome_profile_dir = p.chrome_profile_dir;
            CONFIG.chrome_profile_name = p.chrome_profile_name;
            CONFIG.chrome_profile_email = p.email || "";
            CONFIG.machine_label = p.machine_label;
            if (!SELECTED_PROFILE_DIR) SELECTED_PROFILE_DIR = p.chrome_profile_dir;
            await saveConfig();
            await loadCurrentProfileChannels();
            return true;
          }
        }
      } catch (_) {}
    }
    return false;
  };

  const resolved = await tryResolveProfile();
  if (!SELECTED_PROFILE_DIR && CONFIG.chrome_profile_dir) {
    SELECTED_PROFILE_DIR = CONFIG.chrome_profile_dir;
  }
  await refreshLocalProfiles();

  if (!resolved || !LOCAL_PROFILES.length) {
    setTimeout(async () => {
      await tryResolveProfile();
      await refreshLocalProfiles();
      sendHeartbeat("Tự nhận diện Profile máy");
    }, 1500);
  }

  if (res.ch_v3_telemetry) renderTelemetry(res.ch_v3_telemetry);
}

function renderProfileDropdown() {
  const sel = $("localProfileSelect");
  if (!sel) return;
  const list = LOCAL_PROFILES.length
    ? LOCAL_PROFILES
    : (CONFIG.chrome_profile_dir
        ? [{
            chrome_profile_dir: CONFIG.chrome_profile_dir,
            chrome_profile_name: CONFIG.chrome_profile_name || CONFIG.chrome_profile_dir,
            email: CONFIG.chrome_profile_email || "",
            channels: CURRENT_LOCAL_CHANNELS,
          }]
        : []);

  if (!SELECTED_PROFILE_DIR && list.length) {
    SELECTED_PROFILE_DIR = CONFIG.chrome_profile_dir || list[0].chrome_profile_dir;
  }

  sel.innerHTML = list.map(p => {
    const isCur = p.chrome_profile_dir === CONFIG.chrome_profile_dir;
    return `<option value="${esc(p.chrome_profile_dir)}">${isCur ? "● " : ""}${esc(p.chrome_profile_name)} (${esc(p.chrome_profile_dir)})</option>`;
  }).join("");

  if (SELECTED_PROFILE_DIR && list.some(p => p.chrome_profile_dir === SELECTED_PROFILE_DIR)) {
    sel.value = SELECTED_PROFILE_DIR;
  }

  const activeObj = list.find(p => p.chrome_profile_dir === sel.value);
  const isViewingCurrent = !activeObj || activeObj.chrome_profile_dir === CONFIG.chrome_profile_dir;
  if ($("profileMeta")) {
    $("profileMeta").textContent = activeObj
      ? (activeObj.email || `${activeObj.chrome_profile_dir} · ${isViewingCurrent ? "Đang mở" : "Bấm kênh để nhảy sang"}`)
      : `ID: ${CONFIG.device_id}`;
  }
  if ($("btnDeepScan")) {
    $("btnDeepScan").title = isViewingCurrent
      ? "Quét lại danh sách Fanpage FB, Threads, TikTok, IG của Profile đang mở"
      : `Mở & quét toàn bộ kênh của Profile "${activeObj?.chrome_profile_name || SELECTED_PROFILE_DIR}"`;
  }
}

function renderSelectedProfileChannels() {
  const targetDir = SELECTED_PROFILE_DIR || CONFIG.chrome_profile_dir;
  const isCurrent = !targetDir || targetDir === CONFIG.chrome_profile_dir;
  const profObj = LOCAL_PROFILES.find(p => p.chrome_profile_dir === targetDir);

  const channels = isCurrent
    ? (CURRENT_LOCAL_CHANNELS.length ? CURRENT_LOCAL_CHANNELS : (profObj?.channels || []))
    : (profObj?.channels || []);

  if ($("channelsTitle")) {
    $("channelsTitle").textContent = isCurrent
      ? "📌 Chuyển Nhanh Page & Kênh"
      : `📌 Kênh: ${profObj?.chrome_profile_name || targetDir}`;
  }

  const byPlat = { fb: [], threads: [], tiktok: [], ig: [] };
  for (const ch of channels) {
    if (byPlat[ch.platform]) byPlat[ch.platform].push(ch);
  }

  const metaGroups = [
    { key: "fb", title: `FACEBOOK (${byPlat.fb.length})`, empty: "Bấm 🔍 để quét danh sách Fanpage" },
    { key: "threads", title: "THREADS", empty: "Mở Threads" },
    { key: "tiktok", title: "TIKTOK", empty: "Mở TikTok" },
    { key: "ig", title: "INSTAGRAM", empty: "Mở Instagram" },
  ];

  // Hide empty IG/TikTok groups if not logged in & current profile has FB/Threads, keeping list ultra-tidy
  const hasAnyReal = channels.length > 0;
  const visibleGroups = metaGroups.filter(g => g.key === "fb" || g.key === "threads" || byPlat[g.key].length > 0 || !hasAnyReal);

  $("channelGroups").innerHTML = visibleGroups.map(g => {
    const list = g.key === "fb" ? byPlat.fb : byPlat[g.key].slice(0, 2);
    const rows = list.length
      ? list.map(ch => {
          const composeUrl = g.key === "fb" && ch.asset_id
            ? `https://business.facebook.com/latest/composer?asset_id=${encodeURIComponent(ch.asset_id)}`
            : COMPOSER_URLS[g.key];
          return `
            <div class="ch-row">
              <button class="ch-btn" data-open="${esc(ch.url || COMPOSER_URLS[g.key])}" title="Mở ${esc(ch.name)}">
                <span class="ch-dot ${g.key}"></span>
                <span class="ch-name">${esc(ch.name)}</span>
              </button>
              <button class="ch-compose" data-open="${esc(composeUrl)}" title="Mở trình đăng bài ${g.key.toUpperCase()}">✍</button>
            </div>`;
        }).join("")
      : `<div class="ch-row">
          <button class="ch-btn" data-open="${esc(COMPOSER_URLS[g.key])}" title="Mở ${g.title}">
            <span class="ch-dot off"></span>
            <span class="ch-name" style="color:var(--muted);font-weight:500;">${esc(g.empty)}</span>
          </button>
        </div>`;
    return `<div class="ch-group"><div class="ch-group-head"><span>${g.title}</span></div>${rows}</div>`;
  }).join("");

  $("channelGroups").querySelectorAll("button[data-open]").forEach(btn => {
    btn.onclick = async () => {
      const url = btn.dataset.open;
      if (!url) return;
      if (isCurrent) {
        chrome.runtime.sendMessage({ action: "SWITCH_CHANNEL", url });
      } else {
        try {
          await fetch(`${LOCAL_API_BASE}/_local/open-profile?dir=${encodeURIComponent(targetDir)}&url=${encodeURIComponent(url)}`, { cache: "no-store" });
          toast(`Đang chuyển sang "${profObj?.chrome_profile_name || targetDir}"...`);
        } catch (e) {
          toast("Không mở được Profile: " + e.message, true);
        }
      }
    };
  });
}

function updateServerAuthUI(serverOnline = false) {
  const loggedIn = !!CONFIG.auth_token;
  const userLabel = CONFIG.staff_name || "Admin";
  const gearBtn = $("btnToggleSettings");

  if (!loggedIn) {
    $("hubStatus").textContent = "Local";
    $("hubStatus").className = "badge";
    if ($("serverAuthText")) {
      $("serverAuthText").textContent = serverOnline ? "⚪ Chưa đăng nhập (Server Online)" : "⚪ Chưa đăng nhập";
      $("serverAuthText").style.color = "var(--muted)";
    }
    if ($("btnToggleAuth")) $("btnToggleAuth").textContent = "🔐 Đăng nhập";
    if ($("btnLogout")) $("btnLogout").style.display = "none";
    if ($("btnScrapeNow")) $("btnScrapeNow").style.display = "none";
    if ($("autoScrapeWrap")) $("autoScrapeWrap").style.display = "none";
    if (gearBtn) gearBtn.classList.add("needs-auth");
  } else {
    if ($("btnToggleAuth")) $("btnToggleAuth").textContent = "⚙ Đổi Server";
    if ($("btnLogout")) $("btnLogout").style.display = "inline-block";
    if ($("btnScrapeNow")) $("btnScrapeNow").style.display = "inline-block";
    if ($("autoScrapeWrap")) $("autoScrapeWrap").style.display = "flex";
    if (gearBtn) gearBtn.classList.remove("needs-auth");
    if (serverOnline) {
      $("hubStatus").textContent = "🟢 Online";
      $("hubStatus").className = "badge ok";
      if ($("serverAuthText")) {
        $("serverAuthText").textContent = `🟢 Online · ${userLabel}`;
        $("serverAuthText").style.color = "#34d399";
      }
    } else {
      $("hubStatus").textContent = "🟡 Offline";
      $("hubStatus").className = "badge warn";
      if ($("serverAuthText")) {
        $("serverAuthText").textContent = `🟡 Mất kết nối Server · ${userLabel}`;
        $("serverAuthText").style.color = "var(--amber)";
      }
    }
  }
}

function showAuthError(errMsg = "") {
  if ($("authBox")) $("authBox").style.display = "flex";
  if ($("authError")) {
    $("authError").textContent = errMsg;
    $("authError").style.display = errMsg ? "block" : "none";
  }
}

function renderTelemetry(snap) {
  if (!snap) return;
  const t = snap.scraped_at ? new Date(snap.scraped_at).toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" }) : "";
  const n = Number(snap.total_notifications || 0);
  const m = Number(snap.total_messages || 0);
  if ($("scrapeBadge")) {
    $("scrapeBadge").textContent = `${n} TB · ${m} TN (${t})`;
    $("scrapeBadge").className = (n > 0 || m > 0) ? "badge warn" : "badge ok";
  }
}

async function pingActiveTab() {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab) return;
    const url = tab.url || "";
    let plat = "";
    if (url.includes("facebook.com")) plat = "fb";
    else if (url.includes("instagram.com")) plat = "ig";
    else if (url.includes("threads.net") || url.includes("threads.com")) plat = "threads";
    else if (url.includes("tiktok.com")) plat = "tiktok";
    else if (url.includes("gemini.google.com")) plat = "gemini";

    // Context-aware Threads toolbar: ONLY show when standing on a Threads tab!
    const thBar = $("threadsContextBar");
    if (thBar) {
      thBar.style.display = plat === "threads" ? "flex" : "none";
    }
    if ($("platBadge")) {
      $("platBadge").textContent = plat ? plat.toUpperCase() : "TAB";
    }

    if (plat) {
      chrome.tabs.sendMessage(tab.id, { action: "PING" }, resp => {
        if (!chrome.runtime.lastError && resp && $("syncStateBadge")) {
          if (resp.auth_state === "checkpoint") {
            $("syncStateBadge").textContent = "🔴 Checkpoint";
            $("syncStateBadge").className = "badge";
          } else if (resp.auth_state === "login_required") {
            $("syncStateBadge").textContent = "🟡 Chưa login";
            $("syncStateBadge").className = "badge warn";
          } else {
            $("syncStateBadge").textContent = "🟢 Sẵn sàng";
            $("syncStateBadge").className = "badge ok";
          }
        }
      });
    }
  } catch (_) {}
}

async function sendHeartbeat(lastAction = "") {
  if (!CONFIG.auth_token) return;
  await new Promise(resolve => chrome.runtime.sendMessage({ action: "SYNC_ALL_TABS_NOW", lastAction }, () => resolve()));
}

async function refreshLocalDbStatus() {
  try {
    const r = await fetch(`${LOCAL_API_BASE}/_local/hub/status`, { cache: "no-store" });
    if (!r.ok) return;
    const st = await r.json();
    const c = st.counts || {};
    const pending = Number(st.pending_outbox || 0) + Number(st.pending_media_outbox || 0);
    if ($("scrapeBadge")) {
      if (pending > 0) {
        $("scrapeBadge").textContent = `📦 ${pending} chờ sync`;
        $("scrapeBadge").className = "badge warn";
      } else if (c.posts) {
        $("scrapeBadge").textContent = `${st.sse_connected ? "⚡" : "💾"} ${c.posts} bài`;
        $("scrapeBadge").className = "badge ok";
      }
    }
    if ($("telemetryBox")) {
      const parts = [
        st.server_online ? (st.sse_connected ? "🟢 Xeon SSE" : "🟡 Xeon online") : "🟠 Offline DB",
        st.vision_mcp_online ? "👁️ Eagle :8898" : "📂 Eagle Local",
      ];
      if (st.last_pull_at) parts.push(`Sync ${String(st.last_pull_at).slice(11, 16)}`);
      $("telemetryBox").textContent = parts.join(" · ");
    }
  } catch (_) {}
}

async function checkServerAndSync() {
  const base = (CONFIG.hub_url || "https://hub.khaihoanderma.com").replace(/\/+$/, "");
  let online = false;
  try {
    const r = await fetch(`${base}/health`, { cache: "no-store" });
    online = r.ok;
  } catch (_) {
    online = false;
  }
  updateServerAuthUI(online);
  if (online && CONFIG.auth_token) {
    sendHeartbeat();
    fetch(`${LOCAL_API_BASE}/_local/hub/sync-now`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ auth_token: CONFIG.auth_token }),
    }).then(() => refreshLocalDbStatus()).catch(() => {});
  } else {
    refreshLocalDbStatus();
  }
}

// HEADER & DRAWER EVENTS
$("btnOpenHub").onclick = () => chrome.tabs.create({ url: (CONFIG.hub_url || "https://hub.khaihoanderma.com").replace(/\/+$/, "") + "/" });

$("btnOpenGeminiTab").onclick = async () => {
  const s = await chrome.storage.local.get("ch_gemini_gem_url");
  const url = String(s.ch_gemini_gem_url || "").trim() || "https://gemini.google.com/app?hl=en";
  chrome.runtime.sendMessage({ action: "SWITCH_CHANNEL", url });
};

$("btnToggleSettings").onclick = () => {
  const dr = $("settingsDrawer");
  const open = dr.style.display === "none";
  dr.style.display = open ? "flex" : "none";
  $("btnToggleSettings").classList.toggle("active", open);
};

$("localProfileSelect").onchange = () => {
  SELECTED_PROFILE_DIR = $("localProfileSelect").value;
  renderProfileDropdown();
  renderSelectedProfileChannels();
};

$("btnToggleAuth").onclick = () => {
  const box = $("authBox");
  box.style.display = box.style.display === "none" ? "flex" : "none";
  $("authError").style.display = "none";
};

$("btnCancelAuth").onclick = () => {
  $("authBox").style.display = "none";
};

$("btnLogin").onclick = async () => {
  CONFIG.hub_url = ($("serverUrlInput").value || "https://hub.khaihoanderma.com").trim().replace(/\/+$/, "");
  try {
    const r = await fetch(CONFIG.hub_url + "/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: ($("loginUserInput").value || "").trim(),
        password: $("loginPassInput").value || "",
      }),
    });
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || "Đăng nhập thất bại");
    CONFIG.auth_token = data.token;
    CONFIG.staff_name = data.user?.display_name || data.user?.username || "admin";
    await saveConfig();
    $("authBox").style.display = "none";
    toast(`Đã kết nối Server (${data.user.display_name})`);
    await checkServerAndSync();
  } catch (e) {
    showAuthError(e.message);
  }
};

$("btnLogout").onclick = async () => {
  const base = (CONFIG.hub_url || "https://hub.khaihoanderma.com").replace(/\/+$/, "");
  fetch(base + "/api/auth/logout", {
    method: "POST",
    headers: { Authorization: `Bearer ${CONFIG.auth_token}` },
  }).catch(() => {});
  CONFIG.auth_token = "";
  await saveConfig();
  updateServerAuthUI(false);
  toast("Đã ngắt đồng bộ Server.");
};

$("btnSaveGemUrl").onclick = () => {
  const u = ($("gemUrlInput")?.value || "").trim();
  if (u && !/^https:\/\/gemini\.google\.com\//i.test(u)) {
    return toast("Link phải bắt đầu bằng https://gemini.google.com/...", true);
  }
  chrome.runtime.sendMessage({ action: "SAVE_GEMINI_GEM_URL", url: u }, () => {
    toast(u ? "✅ Đã lưu link Gemini Gem cố định!" : "✅ Đã đặt về Gemini mặc định.");
  });
};

$("autoScrapeChk").onchange = async () => {
  CONFIG.auto_scrape = $("autoScrapeChk").checked;
  await saveConfig();
  toast(CONFIG.auto_scrape ? "Bật tự cào nhẹ 15p" : "Tắt tự cào");
};

$("btnDeepScan").onclick = async () => {
  const targetDir = SELECTED_PROFILE_DIR || CONFIG.chrome_profile_dir;
  const isCurrent = !targetDir || targetDir === CONFIG.chrome_profile_dir;
  const btn = $("btnDeepScan");
  btn.disabled = true;
  btn.textContent = "⏳";

  if (!isCurrent) {
    try {
      const r = await fetch(`${LOCAL_API_BASE}/_local/auto-scan`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          dir: targetDir,
          hub_url: CONFIG.hub_url || "https://hub.khaihoanderma.com",
          auth_token: CONFIG.auth_token || "",
        }),
      });
      const res = await r.json();
      if (!res.ok) throw new Error(res.error || "Không quét được Profile");
      await refreshLocalProfiles();
      toast(res.count > 0 ? `✓ Đã quét ${res.count} kênh của "${targetDir}"!` : `Chưa thấy kênh MXH nào trong "${targetDir}".`);
    } catch (e) {
      toast("Lỗi quét Profile: " + e.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "🔍";
    }
    return;
  }

  chrome.runtime.sendMessage({ action: "DEEP_SCAN_CHANNELS", syncToProfile: false }, async resp => {
    btn.disabled = false;
    btn.textContent = "🔍";
    if (chrome.runtime.lastError || !resp?.ok) {
      return toast("Lỗi quét: " + (chrome.runtime.lastError?.message || resp?.error || ""), true);
    }
    await loadCurrentProfileChannels();
    await refreshLocalProfiles();
    toast(`✓ Đã quét ${resp.count} kênh thật!`);
  });
};

$("btnScrapeNow").onclick = () => {
  const btn = $("btnScrapeNow");
  btn.disabled = true;
  btn.textContent = "⏳ Cào...";
  chrome.runtime.sendMessage({ action: "SCRAPE_NOW", openBackground: true }, resp => {
    btn.disabled = false;
    btn.textContent = "🔔 Cào TB";
    if (chrome.runtime.lastError || !resp?.ok) {
      return toast("Lỗi cào: " + (chrome.runtime.lastError?.message || resp?.error || ""), true);
    }
    renderTelemetry(resp);
    toast(`✓ ${resp.total_notifications} TB · ${resp.total_messages} TN đã gửi lên Server!`);
  });
};

$("btnSyncNow").onclick = async () => {
  await loadCurrentProfileChannels();
  await refreshLocalProfiles();
  await pingActiveTab();
  await checkServerAndSync();
  toast("✓ Đã đồng bộ lên Server!");
};

// CONTEXT-AWARE THREADS ACTIONS (ONLY SHOWN ON THREADS TAB)
$("btnQuickPost").onclick = () => {
  const btn = $("btnQuickPost");
  btn.disabled = true;
  btn.textContent = "⏳ Đổ...";
  chrome.runtime.sendMessage({ action: "QUICK_INJECT_NEXT_POST" }, resp => {
    btn.disabled = false;
    btn.textContent = "⚡ Đổ bài";
    if (chrome.runtime.lastError || !resp?.ok) {
      return toast(chrome.runtime.lastError?.message || resp?.error || "Không đổ được bài", true);
    }
    toast(`✓ Đã đổ "${resp.title}" — kiểm tra rồi bấm Đăng!`);
  });
};

$("btnQuickRadar").onclick = () => {
  const btn = $("btnQuickRadar");
  btn.disabled = true;
  btn.textContent = "⏳ Săn...";
  chrome.runtime.sendMessage({
    action: "SCRAPE_HOT_FEED_NOW",
    payload: { use_current_tab: true, scroll_rounds: 1, limit: 20 },
  }, resp => {
    btn.disabled = false;
    btn.textContent = "🎯 Săn Thread";
    if (chrome.runtime.lastError || !resp?.ok) {
      return toast(chrome.runtime.lastError?.message || resp?.error || "Lỗi săn Thread", true);
    }
    const gold = (resp.items || []).filter(i => i.is_golden).length;
    toast(`🎯 Săn được ${resp.count || 0} bài (${gold} Thread Vàng) → đã gửi Hub!`);
  });
};

$("btnQuickReply").onclick = () => {
  const btn = $("btnQuickReply");
  btn.disabled = true;
  btn.textContent = "⏳ Dán...";
  chrome.runtime.sendMessage({ action: "QUICK_APPLY_DRAFTED_REPLY" }, resp => {
    btn.disabled = false;
    btn.textContent = "💬 Reply";
    if (chrome.runtime.lastError || !resp?.ok) {
      return toast(chrome.runtime.lastError?.message || resp?.error || "Chưa có Reply soạn sẵn", true);
    }
    toast(`💬 Đã điền Reply cho ${resp.author || "bài này"}!`);
  });
};

(async function init() {
  await loadConfig();
  await pingActiveTab();
  await checkServerAndSync();
  setInterval(pingActiveTab, 3500);
  setInterval(sendHeartbeat, 35000);
})();
