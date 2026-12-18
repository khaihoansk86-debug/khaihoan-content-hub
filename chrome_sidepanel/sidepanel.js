// Content Hub v3.2 — Local Machine Profile Dropdown + Preview Channels + Jump to Profile & Tab
const $ = id => document.getElementById(id);

const LOCAL_API_BASE = "http://127.0.0.1:8897";
const COMPOSER_URLS = {
  fb: "https://business.facebook.com/latest/composer",
  threads: "https://www.threads.com/",
  ig: "https://www.instagram.com/",
  tiktok: "https://www.tiktok.com/tiktokstudio/upload",
};

let CONFIG = {
  hub_url: "http://127.0.0.1:8896",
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
let SELECTED_PROFILE_DIR = ""; // Profile currently previewed in the dropdown

function toast(msg, err = false) {
  const el = $("toast");
  el.textContent = msg;
  el.style.display = "block";
  el.style.borderColor = err ? "var(--red)" : "var(--accent)";
  el.style.color = err ? "var(--red)" : "var(--accent)";
  clearTimeout(el._t);
  el._t = setTimeout(() => (el.style.display = "none"), 3500);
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
  // Mirror current profile's channels into local machine cache so other profiles can preview them too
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
  const res = await chrome.storage.local.get(["ch_v2_config", "ch_v3_telemetry", "ch_v3_local_channels"]);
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
  $("serverUrlInput").value = CONFIG.hub_url || "http://127.0.0.1:8896";
  $("autoScrapeChk").checked = !!CONFIG.auto_scrape;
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
    const prefix = isCur ? "● " : "";
    const suffix = isCur ? " (Đang mở)" : "";
    return `<option value="${esc(p.chrome_profile_dir)}">${prefix}${esc(p.chrome_profile_name)} · ${esc(p.chrome_profile_dir)}${suffix}</option>`;
  }).join("");

  if (SELECTED_PROFILE_DIR && list.some(p => p.chrome_profile_dir === SELECTED_PROFILE_DIR)) {
    sel.value = SELECTED_PROFILE_DIR;
  }

  const activeObj = list.find(p => p.chrome_profile_dir === sel.value);
  const isViewingCurrent = !activeObj || activeObj.chrome_profile_dir === CONFIG.chrome_profile_dir;
  $("profileMeta").textContent = activeObj
    ? (activeObj.email || `${activeObj.chrome_profile_dir} · ${isViewingCurrent ? "Profile hiện tại" : "Chọn trang bên dưới để nhảy sang"}`)
    : `ID: ${CONFIG.device_id}`;

  const scanBtn = $("btnDeepScan");
  if (isViewingCurrent) {
    scanBtn.textContent = "🔍 Quét kênh";
    scanBtn.title = "Quét Fanpage FB, Threads, TikTok, IG của Profile đang mở";
  } else {
    scanBtn.textContent = "🔍 Quét Profile này";
    scanBtn.title = `Tự mở Profile "${activeObj?.chrome_profile_name || SELECTED_PROFILE_DIR}", tự quét toàn bộ kênh và đồng bộ về đây`;
  }
}

function renderSelectedProfileChannels() {
  const targetDir = SELECTED_PROFILE_DIR || CONFIG.chrome_profile_dir;
  const isCurrent = !targetDir || targetDir === CONFIG.chrome_profile_dir;
  const profObj = LOCAL_PROFILES.find(p => p.chrome_profile_dir === targetDir);

  const channels = isCurrent
    ? (CURRENT_LOCAL_CHANNELS.length ? CURRENT_LOCAL_CHANNELS : (profObj?.channels || []))
    : (profObj?.channels || []);

  $("channelsTitle").textContent = isCurrent
    ? "📌 Kênh Trong Profile Này"
    : `📌 Kênh Của: ${profObj?.chrome_profile_name || targetDir}`;

  const byPlat = { fb: [], threads: [], tiktok: [], ig: [] };
  for (const ch of channels) {
    if (byPlat[ch.platform]) byPlat[ch.platform].push(ch);
  }

  const metaGroups = [
    { key: "fb", title: `FACEBOOK (${byPlat.fb.length} Page)`, empty: isCurrent ? "Bấm 🔍 Quét kênh để lấy Fanpage" : "Chưa quét — bấm vào đây mở FB ở Profile này" },
    { key: "threads", title: "THREADS", empty: isCurrent ? "Chưa quét / chưa đăng nhập" : "Mở Threads ở Profile này" },
    { key: "tiktok", title: "TIKTOK", empty: isCurrent ? "Chưa quét / chưa đăng nhập" : "Mở TikTok ở Profile này" },
    { key: "ig", title: "INSTAGRAM", empty: isCurrent ? "Chưa đăng nhập" : "Mở Instagram ở Profile này" },
  ];

  $("channelGroups").innerHTML = metaGroups.map(g => {
    const list = g.key === "fb" ? byPlat.fb : byPlat[g.key].slice(0, 1);
    const rows = list.length
      ? list.map(ch => {
          const composeUrl = g.key === "fb" && ch.asset_id
            ? `https://business.facebook.com/latest/composer?asset_id=${encodeURIComponent(ch.asset_id)}`
            : COMPOSER_URLS[g.key];
          const geminiBtn = g.key === "threads"
            ? `<button class="ch-compose" data-gemini-threads="${esc(ch.name)}" data-channel-id="${esc(ch.id || "")}" style="color:#c7d2fe;border-color:#6366f1;" title="Mở Gemini Web mới chuyên viết bài cho ${esc(ch.name)}">✨</button>`
            : "";
          return `
            <div class="ch-row">
              <button class="ch-btn" data-open="${esc(ch.url || COMPOSER_URLS[g.key])}" title="${esc(ch.name)}">
                <span class="ch-dot ${g.key}"></span>
                <span class="ch-name">${esc(ch.name)}</span>
              </button>
              ${geminiBtn}
              <button class="ch-compose" data-open="${esc(composeUrl)}" title="Mở nhanh Composer ${g.key.toUpperCase()}">✍</button>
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

  $("channelGroups").querySelectorAll("button[data-gemini-threads]").forEach(btn => {
    btn.onclick = () => {
      const handle = btn.dataset.geminiThreads || "";
      const chId = btn.dataset.channelId || "";
      triggerOpenGeminiForThreads({
        channel_name: handle,
        channel_id: chId,
        device_id: profObj?.stable_device_id || CONFIG.device_id || "",
        chrome_profile_name: profObj?.chrome_profile_name || CONFIG.chrome_profile_name || targetDir,
      }, btn, "✨");
    };
  });

  $("channelGroups").querySelectorAll("button[data-open]").forEach(btn => {
    btn.onclick = async () => {
      const url = btn.dataset.open;
      if (!url) return;
      if (isCurrent) {
        // Same profile -> focus or open tab right here
        chrome.runtime.sendMessage({ action: "SWITCH_CHANNEL", url });
      } else {
        // Different profile -> jump straight into THAT Chrome Profile WITH that exact tab!
        try {
          await fetch(`${LOCAL_API_BASE}/_local/open-profile?dir=${encodeURIComponent(targetDir)}&url=${encodeURIComponent(url)}`, { cache: "no-store" });
          toast(`Đang nhảy sang "${profObj?.chrome_profile_name || targetDir}" + mở trang...`);
        } catch (e) {
          toast("Không mở được Profile: " + e.message, true);
        }
      }
    };
  });
}

function updateServerAuthUI(serverOnline = false) {
  const loggedIn = !!CONFIG.auth_token;
  const userLabel = CONFIG.staff_name || "Đã đăng nhập";
  $("btnToggleAuth").style.display = "inline-block";

  if (!loggedIn) {
    $("hubStatus").textContent = serverOnline ? "Local · Server Online" : "Local Mode";
    $("hubStatus").className = serverOnline ? "badge ok" : "badge";
    $("serverAuthText").textContent = serverOnline ? "⚪ Chưa đăng nhập (Server Online)" : "⚪ Chưa đăng nhập · Server Offline";
    $("serverAuthText").style.color = "var(--muted)";
    $("btnToggleAuth").textContent = "🔐 Đăng nhập";
    $("btnLogout").style.display = "none";
    $("btnScrapeNow").style.display = "none";
    $("autoScrapeWrap").style.display = "none";
  } else {
    $("btnToggleAuth").textContent = "⚙ Đổi Server";
    $("btnLogout").style.display = "inline-block";
    $("btnScrapeNow").style.display = "inline-block";
    $("autoScrapeWrap").style.display = "flex";
    if (serverOnline) {
      $("hubStatus").textContent = "Server Online";
      $("hubStatus").className = "badge ok";
      $("serverAuthText").textContent = `🟢 Online · ${userLabel}`;
      $("serverAuthText").style.color = "#34d399";
    } else {
      $("hubStatus").textContent = "Server Offline";
      $("hubStatus").className = "badge warn";
      $("serverAuthText").textContent = `🟡 Mất kết nối Server · ${userLabel}`;
      $("serverAuthText").style.color = "var(--amber)";
    }
    const feedBox = $("serverLiveFeedBox");
    if (feedBox) feedBox.style.display = serverOnline ? "flex" : "none";
  }
}

async function refreshServerLiveSummary() {
  const feedBox = $("serverLiveFeedBox");
  if (!feedBox || !CONFIG.auth_token || !CONFIG.hub_url) {
    if (feedBox) feedBox.style.display = "none";
    return;
  }
  const base = CONFIG.hub_url.replace(/\/+$/, "");
  try {
    const qs = new URLSearchParams({
      device_id: CONFIG.device_id || "",
      profile_id: CONFIG.bound_profile_id || "",
    });
    const r = await fetch(`${base}/api/ext/summary?${qs.toString()}`, {
      headers: { Authorization: `Bearer ${CONFIG.auth_token}` },
      cache: "no-store",
    });
    if (!r.ok) return;
    const d = await r.json();
    feedBox.style.display = "flex";
    const roleBadge = $("roleModeBadge");
    if (roleBadge) {
      if (d.role_mode === "standby_yielding") {
        roleBadge.textContent = "🛡️ Xeon (Nhường Mac)";
        roleBadge.className = "badge";
      } else if (d.role_mode === "standby_active") {
        roleBadge.textContent = "🛡️ Xeon (Đang trực thay Mac)";
        roleBadge.className = "badge ok";
      } else {
        roleBadge.textContent = d.standby_online_count > 0 ? "🟢 Máy chính (+Xeon dự phòng)" : "🟢 Máy chính";
        roleBadge.className = "badge ok";
      }
    }
    const st = d.today_stats || {};
    const statsEl = $("serverStatsLine");
    if (statsEl) {
      const postedTot = Number(st.threads_posted_today || 0) + Number(st.fb_posted_today || 0);
      const cmtTot = Number(st.threads_comments_pending || 0) + Number(st.fb_comments_pending || 0);
      statsEl.textContent = `📤 Hôm nay: ${postedTot} đã đăng (${st.threads_approved_pending || 0} chờ giờ) · 🎯 ${st.batch_ready_count || 0} mẻ chờ · ⏳ ${st.drip_queued_count || 0} đang rải · 💬 ${cmtTot} comment`;
    }
    const listEl = $("serverFeedList");
    if (listEl) {
      const notifs = Array.isArray(d.recent_notifications) ? d.recent_notifications : [];
      listEl.innerHTML = notifs.length
        ? notifs.slice(0, 4).map(n => {
            const tm = n.created_at ? String(n.created_at).slice(11, 16) : "";
            return `<div style="font-size:10px;line-height:1.35;color:#e2e8f0;background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.06);border-radius:5px;padding:4px 6px;">
              <div style="font-weight:600;">${esc(n.title || "")} <span style="color:var(--muted);font-weight:400;">${esc(tm)}</span></div>
            </div>`;
          }).join("")
        : `<div style="font-size:10px;color:var(--muted);">Chưa có sự kiện mới từ Server.</div>`;
    }
  } catch (_) {}
}

function showAuthError(errMsg = "") {
  $("authBox").style.display = "flex";
  $("authError").textContent = errMsg;
  $("authError").style.display = errMsg ? "block" : "none";
}

function renderTelemetry(snap) {
  if (!snap) return;
  const t = snap.scraped_at ? new Date(snap.scraped_at).toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" }) : "";
  const n = Number(snap.total_notifications || 0);
  const m = Number(snap.total_messages || 0);
  $("scrapeBadge").textContent = `${n} TB · ${m} TN (${t})`;
  $("scrapeBadge").className = (n > 0 || m > 0) ? "badge warn" : "badge ok";

  const lines = [];
  for (const plat of ["fb", "threads", "tiktok", "ig"]) {
    const nf = snap.notifications?.[plat];
    const mt = snap.metrics?.[plat];
    if (!nf && !mt) continue;
    const parts = [];
    if (nf) parts.push(nf.auth_state === "login_required" ? "🔴 Chưa login" : `${nf.unread_notifications || 0} TB · ${nf.unread_messages || 0} TN`);
    if (mt?.followers) parts.push(`👥 ${mt.followers}`);
    if (mt?.pages_count) parts.push(`📄 ${mt.pages_count} page`);
    lines.push(`<div><strong style="color:var(--text);">${plat.toUpperCase()}:</strong> ${esc(parts.join(" · "))}</div>`);
  }
  if (lines.length) $("telemetryBox").innerHTML = lines.join("");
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
    $("platBadge").textContent = plat ? `Tab: ${plat.toUpperCase()}` : "Tab: Khác";
    if (plat) {
      chrome.tabs.sendMessage(tab.id, { action: "PING" }, resp => {
        if (!chrome.runtime.lastError && resp) {
          if (resp.auth_state === "checkpoint") {
            $("syncStateBadge").textContent = "🔴 Checkpoint";
            $("syncStateBadge").className = "badge";
          } else if (resp.auth_state === "login_required") {
            $("syncStateBadge").textContent = "🟡 Tab chưa login";
            $("syncStateBadge").className = "badge warn";
          } else {
            $("syncStateBadge").textContent = "🟢 Online";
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
    const pending = Number(st.pending_outbox || 0);
    const pendingMedia = Number(st.pending_media_outbox || 0);
    const pendingAnti = Number(st.pending_anti_tasks || 0);
    const conflicts = Number(st.conflicts_count || 0);
    const totalPending = pending + pendingMedia;
    const badge = $("scrapeBadge");
    if (pendingAnti > 0) {
      badge.textContent = `🔔 ${pendingAnti} việc Anti`;
      badge.className = "badge warn";
    } else if (totalPending > 0) {
      badge.textContent = `📦 ${pending} bài · ${pendingMedia} ảnh chờ sync`;
      badge.className = "badge warn";
    } else if (c.posts || c.skills) {
      badge.textContent = `${st.sse_connected ? "⚡" : "💾"} ${c.posts || 0} bài · ${c.skills || 0} skill`;
      badge.className = "badge ok";
    }
    const tel = $("telemetryBox");
    if (tel) {
      const parts = [
        st.server_online ? (st.sse_connected ? "🟢 Xeon SSE realtime" : "🟡 Xeon online") : "🟠 Offline (Local DB)",
        st.vision_mcp_online ? "👁️ Eagle Vision :8898" : "📂 Eagle Local",
      ];
      if (totalPending > 0) parts.push(`📦 Chờ sync: ${pending} lệnh + ${pendingMedia} ảnh`);
      if (pendingAnti > 0) parts.push(`🔔 Anti inbox: ${pendingAnti}`);
      if (conflicts > 0) parts.push(`⚠️ ${conflicts} xung đột`);
      if (st.last_pull_at) parts.push(`Sync: ${String(st.last_pull_at).slice(11, 16)}`);
      tel.textContent = parts.join(" · ");
    }
  } catch (_) {}
}

async function checkServerAndSync() {
  const base = (CONFIG.hub_url || "http://127.0.0.1:8896").replace(/\/+$/, "");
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
    refreshServerLiveSummary();
    fetch(`${LOCAL_API_BASE}/_local/hub/sync-now`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ auth_token: CONFIG.auth_token }),
    }).then(() => refreshLocalDbStatus()).catch(() => {});
  } else {
    refreshLocalDbStatus();
  }
}

// EVENTS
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
  CONFIG.hub_url = ($("serverUrlInput").value || "http://127.0.0.1:8896").trim().replace(/\/+$/, "");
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
  const base = (CONFIG.hub_url || "http://127.0.0.1:8896").replace(/\/+$/, "");
  fetch(base + "/api/auth/logout", {
    method: "POST",
    headers: { Authorization: `Bearer ${CONFIG.auth_token}` },
  }).catch(() => {});
  CONFIG.auth_token = "";
  await saveConfig();
  updateServerAuthUI(false);
  toast("Đã ngắt đồng bộ Server (vẫn dùng chuyển Profile bình thường).");
};

$("btnOpenHub").onclick = () => chrome.tabs.create({ url: CONFIG.hub_url + "/" });

$("autoScrapeChk").onchange = async () => {
  CONFIG.auto_scrape = $("autoScrapeChk").checked;
  await saveConfig();
  toast(CONFIG.auto_scrape ? "Bật tự cào nhẹ 15p" : "Tắt tự cào");
};

$("btnDeepScan").onclick = async () => {
  const targetDir = SELECTED_PROFILE_DIR || CONFIG.chrome_profile_dir;
  const isCurrent = !targetDir || targetDir === CONFIG.chrome_profile_dir;
  const btn = $("btnDeepScan");

  if (!isCurrent) {
    btn.disabled = true;
    btn.textContent = "⏳ Đang mở & quét...";
    try {
      const r = await fetch(`${LOCAL_API_BASE}/_local/auto-scan`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          dir: targetDir,
          hub_url: CONFIG.hub_url || "http://127.0.0.1:8896",
          auth_token: CONFIG.auth_token || "",
        }),
      });
      const res = await r.json();
      if (!res.ok) throw new Error(res.error || "Không quét được Profile");

      await refreshLocalProfiles();
      btn.disabled = false;
      renderProfileDropdown();
      if (res.count > 0) {
        toast(`✓ Quét tức thì ra ${res.count} kênh của "${targetDir}" (không cần cài Extension vào Profile đó)!`);
        sendHeartbeat(`Quét OS-level ${res.count} kênh cho ${targetDir}`);
      } else {
        toast(`Profile "${targetDir}" chưa có kênh MXH nào trong lịch sử Chrome.`);
      }
    } catch (e) {
      btn.disabled = false;
      renderProfileDropdown();
      toast("Lỗi tự quét Profile: " + e.message, true);
    }
    return;
  }

  btn.disabled = true;
  btn.textContent = "⏳ Quét...";
  chrome.runtime.sendMessage({ action: "DEEP_SCAN_CHANNELS", syncToProfile: false }, async resp => {
    btn.disabled = false;
    btn.textContent = "🔍 Quét kênh";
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
  btn.textContent = "⏳ Đang cào...";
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
  toast("Đã đồng bộ máy này lên Server!");
  refreshServerLiveSummary();
};

// 1-CLICK QUICK-START GEMINI WEB (FB PLAN / THREADS / BOTH + OPTIONAL SAVED GEM URL)
function triggerOpenGeminiQuickStart(mode, btnEl, defaultLabel) {
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.textContent = "⏳ Mở...";
  }
  chrome.runtime.sendMessage({
    action: "OPEN_GEMINI_QUICKSTART",
    payload: { mode, profile_id: CONFIG.bound_profile_id || "khai_hoan", auto_submit: true },
  }, resp => {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.textContent = defaultLabel;
    }
    if (chrome.runtime.lastError || !resp?.ok) {
      return toast(chrome.runtime.lastError?.message || resp?.error || "Không mở được Gemini Web", true);
    }
    toast(`🚀 Đã vào tư thế ${resp.mode_label} trên Gemini Web!`);
  });
}

function triggerOpenGeminiForThreads(payload, btnEl, defaultLabel) {
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.textContent = defaultLabel === "✨" ? "⏳" : "⏳ Mở...";
  }
  chrome.runtime.sendMessage({
    action: "OPEN_GEMINI_QUICKSTART",
    payload: { ...payload, mode: "threads", profile_id: CONFIG.bound_profile_id || "khai_hoan", auto_submit: true },
  }, resp => {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.textContent = defaultLabel;
    }
    if (chrome.runtime.lastError || !resp?.ok) {
      return toast(chrome.runtime.lastError?.message || resp?.error || "Không mở được Gemini Web", true);
    }
    toast(`🧵 Đã mở Gemini Web (${resp.mode_label})!`);
  });
}

if ($("btnQuickStartFb")) {
  $("btnQuickStartFb").onclick = () => triggerOpenGeminiQuickStart("fb_plan", $("btnQuickStartFb"), "📘 Kế hoạch FB");
}
if ($("btnOpenGeminiThreads")) {
  $("btnOpenGeminiThreads").onclick = () => triggerOpenGeminiQuickStart("threads", $("btnOpenGeminiThreads"), "🧵 Threads");
}
if ($("btnQuickStartBoth")) {
  $("btnQuickStartBoth").onclick = () => triggerOpenGeminiQuickStart("fb_threads", $("btnQuickStartBoth"), "⚡ Cả 2");
}

if ($("btnToggleGemUrl")) {
  chrome.runtime.sendMessage({ action: "GET_GEMINI_GEM_URL" }, resp => {
    if (resp?.url && $("gemUrlInput")) {
      $("gemUrlInput").value = resp.url;
      $("btnToggleGemUrl").textContent = "⚙️ Đã gắn Gem";
    }
  });
  $("btnToggleGemUrl").onclick = () => {
    const box = $("gemUrlBox");
    if (!box) return;
    box.style.display = box.style.display === "none" ? "flex" : "none";
  };
  $("btnSaveGemUrl").onclick = () => {
    const u = ($("gemUrlInput")?.value || "").trim();
    if (u && !/^https:\/\/gemini\.google\.com\//i.test(u)) {
      return toast("Link phải bắt đầu bằng https://gemini.google.com/...", true);
    }
    chrome.runtime.sendMessage({ action: "SAVE_GEMINI_GEM_URL", url: u }, () => {
      $("btnToggleGemUrl").textContent = u ? "⚙️ Đã gắn Gem" : "⚙️ Link Gem";
      $("gemUrlBox").style.display = "none";
      toast(u ? "✅ Đã lưu link Gemini Gem cố định!" : "✅ Đã chuyển về mở chat mới mặc định.");
    });
  };
  $("btnClearGemUrl").onclick = () => {
    if ($("gemUrlInput")) $("gemUrlInput").value = "";
    chrome.runtime.sendMessage({ action: "SAVE_GEMINI_GEM_URL", url: "" }, () => {
      $("btnToggleGemUrl").textContent = "⚙️ Link Gem";
      $("gemUrlBox").style.display = "none";
      toast("Đã đặt lại về mở Gemini Web chat mới mặc định.");
    });
  };
}

// 3 QUICK ACTION BUTTONS (Human Fast-Act)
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
    const notes = resp.result?.notes || [];
    toast(`✓ Đã đổ "${resp.title}" (${notes.length} bước) — kiểm tra rồi bấm Đăng!`);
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
    toast(`🎯 Đã săn ${resp.count || 0} bài (${gold} Thread Vàng) → gửi về Hub!`);
  });
};

$("btnQuickReply").onclick = () => {
  const btn = $("btnQuickReply");
  btn.disabled = true;
  btn.textContent = "⏳ Dán...";
  chrome.runtime.sendMessage({ action: "QUICK_APPLY_DRAFTED_REPLY" }, resp => {
    btn.disabled = false;
    btn.textContent = "💬 Dán Reply";
    if (chrome.runtime.lastError || !resp?.ok) {
      return toast(chrome.runtime.lastError?.message || resp?.error || "Chưa có Reply soạn sẵn", true);
    }
    toast(`💬 Đã điền Reply cho ${resp.author || "bài này"} — bấm Post để đăng!`);
  });
};

chrome.runtime.onMessage.addListener(msg => {
  if (msg?.action === "CH_SERVER_LIVE_PING") {
    refreshServerLiveSummary();
  }
});

(async function init() {
  await loadConfig();
  await pingActiveTab();
  await checkServerAndSync();
  setInterval(pingActiveTab, 5000);
  setInterval(() => {
    sendHeartbeat();
    refreshServerLiveSummary();
  }, 35000);
})();
