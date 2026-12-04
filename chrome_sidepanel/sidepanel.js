// Content Hub v3.1 — Minimalist Profile & Channel Switcher + AI Operator Sensor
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

let STATE = { user: null, profiles: [] };
let LOCAL_PROFILES = [];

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

async function loadConfig() {
  const res = await chrome.storage.local.get(["ch_v2_config", "ch_v3_telemetry"]);
  if (res.ch_v2_config) CONFIG = { ...CONFIG, ...res.ch_v2_config };
  if (!CONFIG.device_id) {
    CONFIG.device_id = "dev_" + Math.random().toString(36).slice(2, 10) + "_" + Date.now().toString(36);
    await saveConfig();
  }
  $("serverUrlInput").value = CONFIG.hub_url || "http://127.0.0.1:8896";
  $("autoScrapeChk").checked = !!CONFIG.auto_scrape;

  // Auto-resolve exact Mac Chrome Profile (with retry for fresh profiles flushing LevelDB)
  const base = (CONFIG.hub_url || "http://127.0.0.1:8896").replace(/\/+$/, "");
  const tryResolveProfile = async () => {
    try {
      const pRes = await fetch(`${base}/_local/chrome-profile?device_id=${encodeURIComponent(CONFIG.device_id)}`);
      if (pRes.ok) {
        const p = await pRes.json();
        if (p?.found && p.chrome_profile_name) {
          CONFIG.device_id = p.stable_device_id || CONFIG.device_id;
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
    return false;
  };

  try {
    const allRes = await fetch(`${base}/_local/chrome-profiles`);
    if (allRes.ok) {
      const all = await allRes.json();
      LOCAL_PROFILES = all.profiles || [];
    }
  } catch (_) {}

  const resolved = await tryResolveProfile();
  if (!resolved) {
    setTimeout(async () => {
      if (await tryResolveProfile()) sendHeartbeat("Tự nhận diện Profile");
      else setTimeout(async () => { if (await tryResolveProfile()) sendHeartbeat("Tự nhận diện Profile"); }, 2500);
    }, 1500);
  }

  renderProfileHeader();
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
  const others = LOCAL_PROFILES.filter(p => p.chrome_profile_dir !== CONFIG.chrome_profile_dir);
  if (!others.length) {
    $("otherProfilesSec").style.display = "none";
    return;
  }
  $("otherProfilesSec").style.display = "flex";
  $("otherProfilesList").innerHTML = others
    .map(p => `<button class="prof-chip" data-dir="${esc(p.chrome_profile_dir)}" title="Mở Chrome Profile: ${esc(p.chrome_profile_name)} (${esc(p.chrome_profile_dir)})">${esc(p.chrome_profile_name)}</button>`)
    .join("");
  $("otherProfilesList").querySelectorAll("button[data-dir]").forEach(btn => {
    btn.onclick = async () => {
      const base = (CONFIG.hub_url || "http://127.0.0.1:8896").replace(/\/+$/, "");
      try {
        await fetch(`${base}/_local/open-profile?dir=${encodeURIComponent(btn.dataset.dir)}`);
        toast(`Đang mở Profile "${btn.textContent}"...`);
      } catch (e) {
        toast("Không mở được Profile: " + e.message, true);
      }
    };
  });
}

async function req(path, opts = {}) {
  const base = (CONFIG.hub_url || "http://127.0.0.1:8896").replace(/\/+$/, "");
  const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
  if (CONFIG.auth_token) headers["Authorization"] = `Bearer ${CONFIG.auth_token}`;
  const r = await fetch(base + path, { ...opts, headers });
  let data = {};
  try { data = await r.json(); } catch (_) {}
  if (r.status === 401) {
    CONFIG.auth_token = "";
    await saveConfig();
    showAuthView("Phiên hết hạn. Đăng nhập lại.");
    throw new Error("Unauthorized");
  }
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}

function showAuthView(errMsg = "") {
  $("authSection").style.display = "flex";
  $("mainApp").style.display = "none";
  $("hubStatus").textContent = "Chưa đăng nhập";
  $("hubStatus").className = "badge";
  $("authError").textContent = errMsg;
  $("authError").style.display = errMsg ? "block" : "none";
}

function showMainApp() {
  $("authSection").style.display = "none";
  $("mainApp").style.display = "flex";
  $("hubStatus").textContent = "Server Online";
  $("hubStatus").className = "badge ok";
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

function renderProfilesAndChannels() {
  const sel = $("profileSelect");
  const profiles = STATE.profiles || [];
  sel.innerHTML = '<option value="">-- Chọn Tiệm trên Hub --</option>' +
    profiles.map(p => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
  if (CONFIG.bound_profile_id && profiles.some(p => p.id === CONFIG.bound_profile_id)) {
    sel.value = CONFIG.bound_profile_id;
  } else if (profiles.length && !CONFIG.bound_profile_id) {
    CONFIG.bound_profile_id = profiles[0].id;
    sel.value = CONFIG.bound_profile_id;
    saveConfig();
  }

  const prof = profiles.find(p => p.id === CONFIG.bound_profile_id);
  const rawChannels = (prof?.channels || []).filter(ch => !/^(instagram|home|\(\d+\)\s*home|tiktok - make your day)$/i.test(ch.name || ""));

  const byPlat = { fb: [], threads: [], tiktok: [], ig: [] };
  for (const ch of rawChannels) {
    if (byPlat[ch.platform]) byPlat[ch.platform].push(ch);
  }

  const metaGroups = [
    { key: "fb", title: `FACEBOOK (${byPlat.fb.length} Page)`, empty: "Chưa quét Fanpage" },
    { key: "threads", title: "THREADS", empty: "Chưa đăng nhập / chưa quét" },
    { key: "tiktok", title: "TIKTOK", empty: "Chưa đăng nhập / chưa quét" },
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

async function loadHubState() {
  if (!CONFIG.auth_token) return showAuthView();
  try {
    STATE = await req("/api/state");
    showMainApp();
    renderProfilesAndChannels();
    sendHeartbeat();
  } catch (_) {
    $("hubStatus").textContent = "Server Offline";
    $("hubStatus").className = "badge";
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
    await loadHubState();
  } catch (e) {
    showAuthView(e.message);
  }
};

$("btnLogout").onclick = async () => {
  try { await req("/api/auth/logout", { method: "POST" }); } catch (_) {}
  CONFIG.auth_token = "";
  await saveConfig();
  showAuthView();
};

$("btnOpenHub").onclick = () => chrome.tabs.create({ url: CONFIG.hub_url + "/" });

$("profileSelect").onchange = async () => {
  CONFIG.bound_profile_id = $("profileSelect").value;
  await saveConfig();
  renderProfilesAndChannels();
  sendHeartbeat("Gắn Tiệm");
};

$("autoScrapeChk").onchange = async () => {
  CONFIG.auto_scrape = $("autoScrapeChk").checked;
  await saveConfig();
  toast(CONFIG.auto_scrape ? "Bật tự cào nhẹ 15p" : "Tắt tự cào");
};

$("btnDeepScan").onclick = () => {
  const btn = $("btnDeepScan");
  btn.disabled = true;
  btn.textContent = "⏳ Quét...";
  chrome.runtime.sendMessage({ action: "DEEP_SCAN_CHANNELS", syncToProfile: true }, async resp => {
    btn.disabled = false;
    btn.textContent = "🔍 Quét kênh";
    if (chrome.runtime.lastError || !resp?.ok) {
      return toast("Lỗi quét: " + (chrome.runtime.lastError?.message || resp?.error || ""), true);
    }
    await loadHubState();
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
    toast(`✓ ${resp.total_notifications} TB · ${resp.total_messages} TN đã đẩy về Backend!`);
  });
};

$("btnSyncNow").onclick = async () => {
  await pingActiveTab();
  await loadHubState();
  toast("Đã đồng bộ!");
};

(async function init() {
  await loadConfig();
  await pingActiveTab();
  await loadHubState();
  setInterval(pingActiveTab, 5000);
  setInterval(() => sendHeartbeat(), 35000);
})();
