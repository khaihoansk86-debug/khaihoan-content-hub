// Content Hub v3 — Background Service Worker (AI Eyes, Ears & Hands Bridge)
// 1. Continuously scans open social tabs & reports online/auth state to Hub Server.
// 2. Polls /api/ext/commands/poll so Antigravity / GPT (via MCP) can inspect tabs,
//    read page DOM, open URLs, inject posts, and click buttons inside this real logged-in Chrome Profile!

chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(err => console.warn(err));

const SOCIAL_PATTERNS = [
  "*://*.facebook.com/*",
  "*://*.instagram.com/*",
  "*://*.threads.net/*",
  "*://*.threads.com/*",
  "*://*.tiktok.com/*",
];

let _syncDebounce = null;
let _pollBusy = false;

function scheduleSync(delayMs = 1500) {
  clearTimeout(_syncDebounce);
  _syncDebounce = setTimeout(() => scanAllTabsAndSync(""), delayMs);
}

async function getCfg() {
  const store = await chrome.storage.local.get("ch_v2_config");
  return store.ch_v2_config || null;
}

async function pingTab(tabId) {
  return new Promise(resolve => {
    try {
      chrome.tabs.sendMessage(tabId, { action: "PING" }, resp => {
        if (chrome.runtime.lastError || !resp) return resolve(null);
        resolve(resp);
      });
    } catch (_) {
      resolve(null);
    }
  });
}

async function sendTabMessage(tabId, msg) {
  return new Promise((resolve, reject) => {
    try {
      chrome.tabs.sendMessage(tabId, msg, resp => {
        if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
        resolve(resp || {});
      });
    } catch (e) {
      reject(e);
    }
  });
}

async function scanAllTabsAndSync(lastAction = "") {
  try {
    const cfg = await getCfg();
    if (!cfg || !cfg.auth_token || !cfg.hub_url || !cfg.device_id) return { skipped: true };

    const tabs = await chrome.tabs.query({ url: SOCIAL_PATTERNS });
    const accounts = {};
    const account_urls = {};
    let activePlatform = "";
    let activeUrl = "";
    let worstAuthState = "ok";

    for (const tab of tabs) {
      const resp = await pingTab(tab.id);
      if (!resp || !resp.platform) continue;
      if (tab.active) {
        activePlatform = resp.platform;
        activeUrl = resp.url || tab.url || "";
      } else if (!activePlatform) {
        activePlatform = resp.platform;
        activeUrl = resp.url || tab.url || "";
      }
      if (resp.account_name) {
        accounts[resp.platform] = resp.account_name;
        account_urls[resp.platform] = resp.url || tab.url || "";
      }
      if (resp.auth_state === "checkpoint") worstAuthState = "checkpoint";
      else if (resp.auth_state === "login_required" && worstAuthState === "ok") worstAuthState = "login_required";
    }

    const base = cfg.hub_url.replace(/\/+$/, "");
    const r = await fetch(base + "/api/devices/sync", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Authorization": `Bearer ${cfg.auth_token}`,
      },
      body: JSON.stringify({
        device_id: cfg.device_id,
        profile_id: cfg.bound_profile_id || "",
        machine_label: cfg.machine_label || "Chrome Profile",
        accounts,
        account_urls,
        active_platform: activePlatform,
        active_url: activeUrl,
        auth_state: worstAuthState,
        last_action: lastAction,
      }),
    });
    return { ok: r.ok, accounts, auth_state: worstAuthState };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
}

// ---------------------------------------------------------------------------
// AI REMOTE COMMAND EXECUTOR (Tai - Mat - Tay - Chan for Anti & GPT)
// ---------------------------------------------------------------------------
async function executeRemoteCommand(cmd, cfg) {
  const action = cmd.action;
  const payload = cmd.payload || {};
  const base = cfg.hub_url.replace(/\/+$/, "");

  if (action === "list_tabs") {
    const tabs = await chrome.tabs.query({});
    return {
      tabs: tabs.map(t => ({
        tab_id: t.id,
        title: t.title || "",
        url: t.url || "",
        active: !!t.active,
      })),
    };
  }

  if (action === "open_url") {
    const url = payload.url;
    if (!url) throw new Error("Thiếu payload.url");
    if (payload.reuse_matching) {
      const existing = (await chrome.tabs.query({})).find(t => (t.url || "").includes(payload.reuse_matching));
      if (existing) {
        await chrome.tabs.update(existing.id, { active: true, url });
        return { tab_id: existing.id, url, reused: true };
      }
    }
    const created = await chrome.tabs.create({ url, active: payload.active !== false });
    return { tab_id: created.id, url, reused: false };
  }

  // Resolve target tab for page-level commands
  let targetTabId = payload.tab_id;
  if (!targetTabId) {
    const [activeTab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    if (activeTab) targetTabId = activeTab.id;
  }
  if (!targetTabId) throw new Error("Không tìm thấy tab Chrome đang mở.");

  if (action === "read_page") {
    try {
      return await sendTabMessage(targetTabId, { action: "READ_PAGE", payload });
    } catch (_) {
      // Fallback via chrome.scripting for non-social pages (e.g., Shopee, Web Admin)
      const [res] = await chrome.scripting.executeScript({
        target: { tabId: targetTabId },
        func: () => ({
          url: window.location.href,
          title: document.title,
          text_preview: (document.body?.innerText || "").replace(/\s+/g, " ").trim().slice(0, 3500),
          buttons: [...document.querySelectorAll("button, a[role='button'], div[role='button']")]
            .map(el => (el.innerText || el.getAttribute("aria-label") || "").trim())
            .filter(Boolean)
            .slice(0, 30),
        }),
      });
      return res?.result || {};
    }
  }

  if (action === "inject_post") {
    let caption = payload.caption || "";
    let media_files = payload.media_files || [];
    if (payload.post_id && !caption && !media_files.length) {
      const r = await fetch(`${base}/api/state`, {
        headers: { "Authorization": `Bearer ${cfg.auth_token}` },
      });
      const st = await r.json();
      const post = (st.all_posts || []).find(p => p.id === payload.post_id);
      if (!post) throw new Error(`Không tìm thấy bài viết ${payload.post_id}`);
      caption = post.caption || "";
      media_files = (post.media || []).map(m => ({
        url: m.url?.startsWith("http") ? m.url : (base + (m.url || "")),
        filename: m.filename || "media.jpg",
      }));
      if (!media_files.length && post.image_path) {
        media_files = [{ url: `${base}/api/image?path=${encodeURIComponent(post.image_path)}`, filename: "photo.jpg" }];
      }
    }
    return await sendTabMessage(targetTabId, {
      action: "INJECT_POST",
      payload: { caption, media_files, auth_token: cfg.auth_token },
    });
  }

  if (action === "click_or_type") {
    return await sendTabMessage(targetTabId, { action: "CLICK_OR_TYPE", payload });
  }

  throw new Error(`Lệnh không hỗ trợ: ${action}`);
}

async function pollRemoteCommands() {
  if (_pollBusy) return;
  _pollBusy = true;
  try {
    const cfg = await getCfg();
    if (!cfg || !cfg.auth_token || !cfg.hub_url || !cfg.device_id) return;
    const base = cfg.hub_url.replace(/\/+$/, "");
    const qs = `device_id=${encodeURIComponent(cfg.device_id)}&profile_id=${encodeURIComponent(cfg.bound_profile_id || "")}`;
    const r = await fetch(`${base}/api/ext/commands/poll?${qs}`, {
      headers: { "Authorization": `Bearer ${cfg.auth_token}` },
    });
    if (!r.ok) return;
    const data = await r.json();
    const cmd = data.command;
    if (!cmd || !cmd.id) return;

    let status = "done";
    let result = {};
    let error = "";
    try {
      result = await executeRemoteCommand(cmd, cfg);
    } catch (e) {
      status = "error";
      error = e?.message || String(e);
    }

    await fetch(`${base}/api/ext/commands/${cmd.id}/result`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Authorization": `Bearer ${cfg.auth_token}`,
      },
      body: JSON.stringify({ status, result, error }),
    });
  } catch (_) {
    // Silent retry on next tick
  } finally {
    _pollBusy = false;
  }
}

// Fast polling loop (every 3s while SW is active) + Chrome Alarm keepalive
setInterval(pollRemoteCommands, 3000);

chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create("ch_heartbeat", { periodInMinutes: 1 });
  scheduleSync(2000);
  pollRemoteCommands();
});

chrome.runtime.onStartup.addListener(() => {
  chrome.alarms.create("ch_heartbeat", { periodInMinutes: 1 });
  scheduleSync(2000);
  pollRemoteCommands();
});

chrome.alarms.onAlarm.addListener(alarm => {
  if (alarm.name === "ch_heartbeat") {
    scanAllTabsAndSync("");
    pollRemoteCommands();
  }
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.status === "complete" && tab?.url) {
    if (/facebook\.com|instagram\.com|threads\.(net|com)|tiktok\.com/i.test(tab.url)) {
      scheduleSync(1500);
    }
  }
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg?.action === "SYNC_ALL_TABS_NOW") {
    scanAllTabsAndSync(msg.lastAction || "").then(res => sendResponse(res));
    return true;
  }
});
