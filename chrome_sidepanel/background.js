// Content Hub v2 — Background Service Worker
// Continuously scans ALL open social tabs (FB, IG, Threads, TikTok) in this Chrome Profile
// and reports detected accounts + online/auth state in realtime to the Hub Server,
// even when the SidePanel is closed!

chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(err => console.warn(err));

const SOCIAL_PATTERNS = [
  "*://*.facebook.com/*",
  "*://*.instagram.com/*",
  "*://*.threads.net/*",
  "*://*.threads.com/*",
  "*://*.tiktok.com/*",
];

let _syncDebounce = null;

function scheduleSync(delayMs = 1500) {
  clearTimeout(_syncDebounce);
  _syncDebounce = setTimeout(() => scanAllTabsAndSync(""), delayMs);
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

async function scanAllTabsAndSync(lastAction = "") {
  try {
    const store = await chrome.storage.local.get("ch_v2_config");
    const cfg = store.ch_v2_config;
    if (!cfg || !cfg.auth_token || !cfg.hub_url || !cfg.device_id) return { skipped: true };

    const tabs = await chrome.tabs.query({ url: SOCIAL_PATTERNS });
    const accounts = {};
    const account_urls = {};
    let activePlatform = "";
    let activeUrl = "";
    let worstAuthState = "ok"; // ok < login_required < checkpoint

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

chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create("ch_heartbeat", { periodInMinutes: 1 });
  scheduleSync(2000);
});

chrome.runtime.onStartup.addListener(() => {
  chrome.alarms.create("ch_heartbeat", { periodInMinutes: 1 });
  scheduleSync(2000);
});

chrome.alarms.onAlarm.addListener(alarm => {
  if (alarm.name === "ch_heartbeat") scanAllTabsAndSync("");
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
