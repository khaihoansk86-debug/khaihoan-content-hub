// Content Hub v3.2 — Local-First Chrome Profile & Channel Switcher (Zero Server Profile Leakage)
const $ = id => document.getElementById(id);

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
  machine_label: "",
  chrome_profile_dir: "",
  chrome_profile_name: "",
  chrome_profile_email: "",
  auto_scrape: false,
};

let LOCAL_PROFILES = [];
let LOCAL_CHANNELS = [];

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

async function loadLocalChannels() {
  const res = await chrome.storage.local.get("ch_v3_local_channels");
  LOCAL_CHANNELS = Array.isArray(res.ch_v3_local_channels?.channels)
    ? res.ch_v3_local_channels.channels
    : [];
  renderLocalChannels();
}

const LOCAL_API_BASE = "http://127.0.0.1:8897";

async function refreshLocalProfiles() {
  for (const base of [LOCAL_API_BASE, "http://127.0.0.1:8896"]) {
    try {
      const allRes = await fetch(`${base}/_local/chrome-profiles`, { cache: "no-store" });
      if (allRes.ok) {
        const all = await allRes.json();
        if (Array.isArray(all.profiles) && all.profiles.length) {
          LOCAL_PROFILES = all.profiles;
          renderOtherProfiles();
          return true;
        }
      }
    } catch (_) {}
  }
  renderOtherProfiles();
  return false;
}

async function loadConfig() {
  const res = await chrome.storage.local.get(["ch_v2_config", "ch_v3_telemetry", "ch_v3_local_channels"]);
  if (res.ch_v2_config) CONFIG = { ...CONFIG, ...res.ch_v2_config };
  if (!CONFIG.device_id) {
    CONFIG.device_id = "dev_" + Math.random().toString(36).slice(2, 10) + "_" + Date.now().toString(36);
    await saveConfig();
  }
  $("serverUrlInput").value = CONFIG.hub_url || "http://127.0.0.1:8896";
  $("autoScrapeChk").checked = !!CONFIG.auto_scrape;

  LOCAL_CHANNELS = Array.isArray(res.ch_v3_local_channels?.channels)
    ? res.ch_v3_local_channels.channels
    : [];

  // Auto-resolve exact LOCAL Chrome Profile on THIS machine (dedicated port 8897 avoids HTTP keep-alive collision)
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
            await saveConfig();
            renderProfileHeader();
            renderOtherProfiles();
            return true;
          }
        }
      } catch (_) {}
    }
    return false;
  };

  await refreshLocalProfiles();
  const resolved = await tryResolveProfile();
  if (!resolved || !LOCAL_PROFILES.length) {
    setTimeout(async () => {
      await refreshLocalProfiles();
      if (await tryResolveProfile()) sendHeartbeat("Tự nhận diện Profile máy");
    }, 1500);
  }

  renderProfileHeader();
  renderLocalChannels();
  renderOtherProfiles();
  if (res.ch_v3_telemetry) renderTelemetry(res.ch_v3_telemetry);
}

function renderProfileHeader() {
  const name = CONFIG.chrome_profile_name || CONFIG.machine_label || "Chrome Profile";
  const dir = CONFIG.chrome_profile_dir ? ` · ${CONFIG.chrome_profile_dir}` : "";
  $("profileTitle").textContent = `${name}${dir}`;
  $("profileTitle").title = `${name}${dir} (${CONFIG.device_id})`;
  $("profileMeta").textContent = CONFIG.chrome_profile_email || `ID: ${CONFIG.device_id}`;
  $("profileMeta").title = CONFIG.chrome_profile_email || CONFIG.device_id;
}

function renderOtherProfiles() {
  const sec = $("otherProfilesSec");
  sec.style.display = "flex";
  if (!LOCAL_PROFILES.length) {
    $("otherProfilesList").innerHTML = '<span style="font-size:10.5px;color:var(--muted);">Chưa đọc được Profile máy — bấm 🔄 Sync để thử lại.</span>';
    return;
  }
  $("otherProfilesList").innerHTML = LOCAL_PROFILES.map(p => {
    const isCurrent = p.chrome_profile_dir === CONFIG.chrome_profile_dir;
    const style = isCurrent
      ? 'border-color:rgba(16,185,129,0.55);color:#34d399;background:rgba(16,185,129,0.12);'
      : '';
    const dot = isCurrent ? '● ' : '';
    return `<button class="prof-chip" style="${style}" data-dir="${esc(p.chrome_profile_dir)}" title="${esc(p.chrome_profile_name)} (${esc(p.chrome_profile_dir)})${p.email ? ' · ' + esc(p.email) : ''}">${dot}${esc(p.chrome_profile_name)}</button>`;
  }).join("");
  $("otherProfilesList").querySelectorAll("button[data-dir]").forEach(btn => {
    btn.onclick = async () => {
      try {
        await fetch(`${LOCAL_API_BASE}/_local/open-profile?dir=${encodeURIComponent(btn.dataset.dir)}`, { cache: "no-store" });
        toast(`Đang mở Profile "${btn.textContent.replace(/^●\s*/, "")}"...`);
      } catch (e) {
        toast("Không mở được Profile: " + e.message, true);
      }
    };
  });
}

function showAuthView(errMsg = "") {
  $("authSection").style.display = "flex";
  $("mainApp").style.display = "none";
  $("hubStatus").textContent = "Chưa đăng nhập";
  $("hubStatus").className = "badge";
  $("authError").textContent = errMsg;
  $("authError").style.display = errMsg ? "block" : "none";
}

function showMainApp(serverOnline = true) {
  $("authSection").style.display = "none";
  $("mainApp").style.display = "flex";
  $("hubStatus").textContent = serverOnline ? "Server Online" : "Server Offline";
  $("hubStatus").className = serverOnline ? "badge ok" : "badge";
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

function renderLocalChannels() {
  const byPlat = { fb: [], threads: [], tiktok: [], ig: [] };
  for (const ch of LOCAL_CHANNELS) {
    if (byPlat[ch.platform]) byPlat[ch.platform].push(ch);
  }

  const metaGroups = [
    { key: "fb", title: `FACEBOOK (${byPlat.fb.length} Page)`, empty: "Bấm 🔍 Quét kênh để lấy Fanpage" },
    { key: "threads", title: "THREADS", empty: "Chưa quét / chưa đăng nhập" },
    { key: "tiktok", title: "TIKTOK", empty: "Chưa quét / chưa đăng nhập" },
    { key: "ig", title: "INSTAGRAM", empty: "Chưa đăng nhập" },
  ];

  $("channelGroups").innerHTML = metaGroups.map(g => {
    const list = g.key === "fb" ? byPlat.fb : byPlat[g.key].slice(0, 1);
    const rows = list.length
      ? list.map(ch => {
          const composeUrl = g.key === "fb" && ch.asset_id
            ? `https://business.facebook.com/latest/composer?asset_id=${encodeURIComponent(ch.asset_id)}`
            : COMPOSER_URLS[g.key];
          return `
            <div class="ch-row">
              <button class="ch-btn" data-open="${esc(ch.url || COMPOSER_URLS[g.key])}" title="${esc(ch.name)}">
                <span class="ch-dot ${g.key}"></span>
                <span class="ch-name">${esc(ch.name)}</span>
              </button>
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

  $("channelGroups").querySelectorAll("button[data-open]").forEach(btn => {
    btn.onclick = () => {
      const url = btn.dataset.open;
      if (url) chrome.runtime.sendMessage({ action: "SWITCH_CHANNEL", url });
    };
  });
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

async function checkServerAndSync() {
  if (!CONFIG.auth_token) return showAuthView();
  const base = (CONFIG.hub_url || "http://127.0.0.1:8896").replace(/\/+$/, "");
  try {
    const r = await fetch(`${base}/health`);
    showMainApp(r.ok);
    if (r.ok) sendHeartbeat();
  } catch (_) {
    showMainApp(false);
  }
}

// EVENTS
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
    await saveConfig();
    toast(`Đã kết nối (${data.user.display_name})`);
    await checkServerAndSync();
  } catch (e) {
    showAuthView(e.message);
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
  showAuthView();
};

$("btnOpenHub").onclick = () => chrome.tabs.create({ url: CONFIG.hub_url + "/" });

$("autoScrapeChk").onchange = async () => {
  CONFIG.auto_scrape = $("autoScrapeChk").checked;
  await saveConfig();
  toast(CONFIG.auto_scrape ? "Bật tự cào nhẹ 15p" : "Tắt tự cào");
};

$("btnDeepScan").onclick = () => {
  const btn = $("btnDeepScan");
  btn.disabled = true;
  btn.textContent = "⏳ Quét...";
  chrome.runtime.sendMessage({ action: "DEEP_SCAN_CHANNELS", syncToProfile: false }, async resp => {
    btn.disabled = false;
    btn.textContent = "🔍 Quét kênh";
    if (chrome.runtime.lastError || !resp?.ok) {
      return toast("Lỗi quét: " + (chrome.runtime.lastError?.message || resp?.error || ""), true);
    }
    await loadLocalChannels();
    toast(`✓ Đã quét ${resp.count} kênh thật trên Profile này!`);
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
  await refreshLocalProfiles();
  await pingActiveTab();
  await loadLocalChannels();
  await checkServerAndSync();
  toast("Đã đồng bộ máy này lên Server!");
};

(async function init() {
  await loadConfig();
  await pingActiveTab();
  await checkServerAndSync();
  setInterval(pingActiveTab, 5000);
  setInterval(() => sendHeartbeat(), 35000);
})();
