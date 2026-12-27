// Content Hub v3 — Background Service Worker
// 1. Profile & Channel Switcher + Live Heartbeat
// 2. Platform Script Runner (FB / Threads / IG / TikTok) via MCP & SidePanel
// 3. Notification & Channel Data Scraper -> Backend Telemetry Sync

chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(err => console.warn(err));

const SOCIAL_PATTERNS = [
  "*://*.facebook.com/*",
  "*://*.instagram.com/*",
  "*://*.threads.net/*",
  "*://*.threads.com/*",
  "*://*.tiktok.com/*",
];

const COMPOSER_URLS = {
  fb: "https://business.facebook.com/latest/composer",
  threads: "https://www.threads.com/",
  ig: "https://www.instagram.com/",
  tiktok: "https://www.tiktok.com/tiktokstudio/upload",
};

let _syncDebounce = null;
let _pollBusy = false;
let _pollBusySince = 0;
let _autoScanBusy = false;

function waitMs(ms) {
  return new Promise(r => setTimeout(r, ms));
}

function scheduleSync(delayMs = 1500) {
  clearTimeout(_syncDebounce);
  _syncDebounce = setTimeout(() => scanAllTabsAndSync(""), delayMs);
}

async function getCfg() {
  const store = await chrome.storage.local.get("ch_v2_config");
  let cfg = store.ch_v2_config || null;
  if (!cfg || !cfg.auth_token || !cfg.device_role) {
    try {
      const r = await fetch(chrome.runtime.getURL("worker_defaults.json"));
      if (r.ok) {
        const wd = await r.json();
        if (wd && typeof wd === "object") {
          cfg = { ...(cfg || {}), ...wd };
          await chrome.storage.local.set({ ch_v2_config: cfg });
        }
      }
    } catch (_) {}
  }
  return cfg;
}

async function resolveLocalChromeProfile(cfg) {
  if (!cfg?.device_id) return cfg;
  for (const base of ["http://127.0.0.1:8897", (cfg.hub_url || "").replace(/\/+$/, "")].filter(Boolean)) {
    try {
      const r = await fetch(`${base}/_local/chrome-profile?device_id=${encodeURIComponent(cfg.device_id)}`, { cache: "no-store" });
      if (!r.ok) continue;
      const data = await r.json();
      if (data?.found && data.chrome_profile_name) {
        const updated = {
          ...cfg,
          device_id: data.stable_device_id || cfg.device_id,
          bound_profile_id: data.stable_device_id || cfg.device_id,
          machine_name: data.machine_name || cfg.machine_name || "Mac",
          machine_info: data.machine_info || cfg.machine_info || {},
          chrome_profile_dir: data.chrome_profile_dir,
          chrome_profile_name: data.chrome_profile_name,
          chrome_profile_email: data.email || "",
          machine_label: data.machine_label,
        };
        await chrome.storage.local.set({ ch_v2_config: updated });
        return updated;
      }
    } catch (_) {}
  }
  return cfg;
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

async function sendTabMessageRaw(tabId, msg) {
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

async function sendTabMessage(tabId, msg) {
  try {
    return await sendTabMessageRaw(tabId, msg);
  } catch (err) {
    const em = String(err?.message || err);
    if (/Receiving end does not exist|Could not establish connection/i.test(em)) {
      try {
        const tab = await chrome.tabs.get(tabId);
        const u = tab?.url || "";
        if (/^https?:\/\/[^/]*(facebook\.com|instagram\.com|threads\.(com|net)|tiktok\.com|gemini\.google\.com)/i.test(u)) {
          await chrome.scripting.executeScript({
            target: { tabId },
            files: [
              "drivers/common.js",
              "drivers/fb.js",
              "drivers/threads.js",
              "drivers/ig.js",
              "drivers/tiktok.js",
              "drivers/gemini.js",
              "content.js",
            ],
          });
          await waitMs(400);
          return await sendTabMessageRaw(tabId, msg);
        }
      } catch (_) {}
    }
    throw err;
  }
}

async function waitForTabComplete(tabId, timeoutMs = 12000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      const tab = await chrome.tabs.get(tabId);
      if (tab.status === "complete") return true;
    } catch (_) {
      return false;
    }
    await waitMs(400);
  }
  return false;
}

async function switchOrOpenUrl(url, matchPrefix) {
  const tabs = await chrome.tabs.query({});
  const existing = tabs.find(t => {
    if (!t.url) return false;
    if (matchPrefix instanceof RegExp) return matchPrefix.test(t.url);
    const needle = matchPrefix || url.split("?")[0];
    return t.url.startsWith(needle);
  });
  if (existing) {
    await chrome.tabs.update(existing.id, { active: true });
    if (existing.windowId) {
      await chrome.windows.update(existing.windowId, { focused: true }).catch(() => {});
    }
    return { tab_id: existing.id, url: existing.url, reused: true };
  }
  const created = await chrome.tabs.create({ url, active: true });
  return { tab_id: created.id, url, reused: false };
}

async function scanAllTabsAndSync(lastAction = "", extraTelemetry = null) {
  try {
    let cfg = await getCfg();
    if (!cfg || !cfg.auth_token || !cfg.hub_url || !cfg.device_id) return { skipped: true };
    if (!cfg.chrome_profile_dir || !cfg.machine_label || cfg.machine_label === "Chrome Profile") {
      cfg = await resolveLocalChromeProfile(cfg);
    }

    const tabs = await chrome.tabs.query({ url: SOCIAL_PATTERNS });
    const accounts = {};
    const account_urls = {};
    const passiveMetrics = {};
    const passiveChannelMetrics = [];
    let activePlatform = "";
    let activeUrl = "";
    let okCount = 0;
    let loginReqCount = 0;
    let hasCheckpoint = false;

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
      if (resp.auth_state === "ok") {
        okCount++;
        if (resp.account_name) {
          accounts[resp.platform] = resp.account_name;
          account_urls[resp.platform] = resp.url || tab.url || "";
        }
        if (!extraTelemetry) {
          const met = await sendTabMessage(tab.id, { action: "SCRAPE_METRICS" }).catch(() => null);
          if (met?.platform && (Number(met.followers || 0) > 0 || Number(met.views || 0) > 0 || Number(met.likes || 0) > 0 || (Array.isArray(met.pages) && met.pages.some(pg => Number(pg.followers || 0) > 0 || Number(pg.likes || 0) > 0)))) {
            passiveMetrics[met.platform] = met;
            passiveChannelMetrics.push(met);
          }
        }
      } else if (resp.auth_state === "checkpoint") {
        hasCheckpoint = true;
      } else if (resp.auth_state === "login_required") {
        loginReqCount++;
      }
    }

    let worstAuthState = "ok";
    if (hasCheckpoint) worstAuthState = "checkpoint";
    else if (okCount === 0 && loginReqCount > 0) worstAuthState = "login_required";

    const localStore = await chrome.storage.local.get("ch_v3_local_channels");
    const savedChannels = Array.isArray(localStore.ch_v3_local_channels?.channels)
      ? localStore.ch_v3_local_channels.channels
      : [];

    let machineProfiles = [];
    for (const base of ["http://127.0.0.1:8897", cfg.hub_url.replace(/\/+$/, "")]) {
      try {
        const mpRes = await fetch(`${base}/_local/chrome-profiles`, { cache: "no-store" });
        if (mpRes.ok) {
          const mpData = await mpRes.json();
          if (Array.isArray(mpData.profiles) && mpData.profiles.length) {
            machineProfiles = mpData.profiles;
            break;
          }
        }
      } catch (_) {}
    }

    const liveMinfo = machineProfiles[0]?.machine_info || cfg.machine_info || {};
    const liveMname = liveMinfo.computer_name || machineProfiles[0]?.machine_name || cfg.machine_name || "Mac";

    const resolvedRole = (cfg.device_role === "standby" || cfg.device_role === "primary")
      ? cfg.device_role
      : (String(cfg.device_id || "").toLowerCase().startsWith("xeon_") || /xeon/i.test(liveMname) ? "standby" : "primary");

    const base = cfg.hub_url.replace(/\/+$/, "");
    const body = {
      device_id: cfg.device_id,
      device_role: resolvedRole,
      profile_id: cfg.bound_profile_id || "",
      machine_name: liveMname,
      machine_info: { ...liveMinfo, device_role: resolvedRole },
      machine_label: cfg.machine_label || "Chrome Profile",
      chrome_profile_dir: cfg.chrome_profile_dir || "",
      chrome_profile_name: cfg.chrome_profile_name || "",
      accounts,
      account_urls,
      discovered_channels: savedChannels,
      machine_profiles: machineProfiles,
      active_platform: activePlatform,
      active_url: activeUrl,
      auth_state: worstAuthState,
      last_action: lastAction,
      ...(passiveChannelMetrics.length && !extraTelemetry ? { metrics: { ...passiveMetrics, channel_metrics: passiveChannelMetrics } } : {}),
      ...(extraTelemetry || {}),
    };
    try {
      const r = await fetch(base + "/api/devices/sync", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Authorization": `Bearer ${cfg.auth_token}`,
        },
        body: JSON.stringify(body),
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return { ok: true, accounts, auth_state: worstAuthState };
    } catch (syncErr) {
      // Server offline -> durably queue into local_hub.db outbox so nothing is lost!
      fetch("http://127.0.0.1:8897/_local/hub/enqueue", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          method: "POST",
          path: "/api/devices/sync",
          payload: body,
          auth_token: cfg.auth_token,
          note: lastAction || "sync_offline",
        }),
      }).catch(() => {});
      return { ok: false, queued_offline: true, error: String(syncErr) };
    }
  } catch (err) {
    return { ok: false, error: String(err) };
  }
}

// ---------------------------------------------------------------------------
// DEEP SCAN: Discovers FB Pages (with asset_id) + Threads + TikTok + IG
// ---------------------------------------------------------------------------
async function deepScanAllChannels(cfg, syncToProfile = true) {
  const targets = [
    { key: "fb", url: "https://www.facebook.com/pages/?category=your_pages" },
    { key: "threads", url: "https://www.threads.com/", clickProfile: 'a[href^="/@"], a[aria-label="Profile"], a[aria-label="Trang cá nhân"]', clickText: "Profile" },
    { key: "tiktok", url: "https://www.tiktok.com/", clickProfile: 'a[data-e2e="nav-profile"]', clickText: "Hồ sơ" },
    { key: "ig", url: "https://www.instagram.com/" },
  ];

  const tempTabs = [];
  const discovered = [];
  const summary = { fb_pages: [], threads: null, tiktok: null, ig: null };

  try {
    for (const t of targets) {
      const tab = await chrome.tabs.create({ url: t.url, active: false });
      tempTabs.push({ ...t, tabId: tab.id });
    }
    await Promise.all(tempTabs.map(t => waitForTabComplete(t.tabId, 12000)));
    await waitMs(2800);

    for (const t of tempTabs) {
      let info = await sendTabMessage(t.tabId, { action: "EXTRACT_CHANNEL_INFO" }).catch(() => null);

      if (info && info.auth_state === "ok" && !info.account_name && (t.clickProfile || t.clickText)) {
        const clk = await sendTabMessage(t.tabId, {
          action: "CLICK_OR_TYPE",
          payload: { selector: t.clickProfile, button_text: t.clickText },
        }).catch(() => null);
        if (!clk?.ok && t.clickText) {
          await sendTabMessage(t.tabId, {
            action: "CLICK_OR_TYPE",
            payload: { button_text: t.clickText },
          }).catch(() => {});
        }
        await waitMs(3200);
        info = await sendTabMessage(t.tabId, { action: "EXTRACT_CHANNEL_INFO" }).catch(() => info);
      }

      if (!info) continue;

      if (t.key === "fb") {
        if (info.auth_state === "ok" && Array.isArray(info.fb_pages) && info.fb_pages.length) {
          summary.fb_pages = info.fb_pages;
          for (const pg of info.fb_pages) {
            const urlSlug = String(pg.url || "").split("/").filter(Boolean).pop() || pg.name;
            const cleanSlug = urlSlug.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 42);
            discovered.push({
              id: "ch_fb_" + (cleanSlug || Math.random().toString(36).slice(2, 8)),
              platform: "fb",
              name: pg.name,
              url: pg.url,
              asset_id: pg.asset_id || "",
              active: true,
            });
          }
        }
      } else {
        summary[t.key] = {
          auth_state: info.auth_state,
          account_name: info.account_name || "",
          url: info.url || t.url,
        };
        if (info.auth_state === "ok" && info.account_name) {
          discovered.push({
            id: `ch_${t.key}_${info.account_name.replace(/[^a-zA-Z0-9_]+/g, "_").slice(0, 24)}`,
            platform: t.key,
            name: info.account_name,
            url: info.url || t.url,
            active: true,
          });
        }
      }
    }
  } finally {
    for (const t of tempTabs) {
      chrome.tabs.remove(t.tabId).catch(() => {});
    }
  }

  // Save discovered channels locally to THIS Chrome Profile + shared machine cache (port 8897)
  await chrome.storage.local.set({
    ch_v3_local_channels: {
      scanned_at: new Date().toISOString(),
      chrome_profile_dir: cfg?.chrome_profile_dir || "",
      chrome_profile_name: cfg?.chrome_profile_name || "",
      channels: discovered,
      summary,
    },
  });
  if (cfg?.chrome_profile_dir) {
    fetch("http://127.0.0.1:8897/_local/profile-channels", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        chrome_profile_dir: cfg.chrome_profile_dir,
        channels: discovered,
      }),
    }).catch(() => {});
  }

  // Push ONLY this machine/profile's telemetry & channels upward to Backend (1-way report)
  const accounts = {};
  const account_urls = {};
  for (const ch of discovered) {
    if (!accounts[ch.platform]) {
      accounts[ch.platform] = ch.name;
      account_urls[ch.platform] = ch.url;
    }
  }
  await scanAllTabsAndSync(`Quét ${discovered.length} kênh máy này`, {
    accounts,
    account_urls,
    discovered_channels: discovered,
  });
  return { ok: true, count: discovered.length, discovered, summary, synced: true };
}

// ---------------------------------------------------------------------------
// SCRAPER: Collects Notifications + Unread Messages + Channel Metrics -> Backend
// ---------------------------------------------------------------------------
async function scrapeNotificationsAndData(cfg, opts = {}) {
  const openBackground = opts.open_background !== false;
  const openTabs = await chrome.tabs.query({ url: SOCIAL_PATTERNS });
  const tempTabs = [];
  const notifications = {};
  const metrics = {};
  let totalNotifs = 0;
  let totalMsgs = 0;

  try {
    // 1. Scrape already open social tabs first (zero disruption)
    const covered = new Set();
    const channelMetricsList = [];
    for (const tab of openTabs) {
      const notif = await sendTabMessage(tab.id, { action: "SCRAPE_NOTIFICATIONS" }).catch(() => null);
      const met = await sendTabMessage(tab.id, { action: "SCRAPE_METRICS" }).catch(() => null);
      if (notif?.platform) {
        covered.add(notif.platform);
        notifications[notif.platform] = notif;
        totalNotifs += Number(notif.unread_notifications || 0);
        totalMsgs += Number(notif.unread_messages || 0);
      }
      if (met?.platform) {
        metrics[met.platform] = met;
        channelMetricsList.push(met);
      }
    }

    // 2. Optionally open missing key platforms in background to get fresh notifications/metrics
    if (openBackground) {
      const focusPlat = opts.focus_platform || "";
      const checkUrls = [
        { key: "fb", url: "https://www.facebook.com/pages/?category=your_pages" },
        { key: "threads", url: "https://www.threads.com/activity" },
        { key: "tiktok", url: "https://www.tiktok.com/" },
        { key: "ig", url: "https://www.instagram.com/" },
      ].filter(t => (!focusPlat || t.key === focusPlat) && (!covered.has(t.key) || focusPlat === t.key));

      for (const t of checkUrls) {
        const tab = await chrome.tabs.create({ url: t.url, active: false });
        tempTabs.push({ ...t, tabId: tab.id });
      }
      if (tempTabs.length) {
        await Promise.all(tempTabs.map(t => waitForTabComplete(t.tabId, 11000)));
        await waitMs(2200);
        for (const t of tempTabs) {
          const notif = await sendTabMessage(t.tabId, { action: "SCRAPE_NOTIFICATIONS" }).catch(() => null);
          const met = await sendTabMessage(t.tabId, { action: "SCRAPE_METRICS" }).catch(() => null);
          if (notif?.platform) {
            notifications[notif.platform] = notif;
            totalNotifs += Number(notif.unread_notifications || 0);
            totalMsgs += Number(notif.unread_messages || 0);
          }
          if (met?.platform) {
            metrics[met.platform] = met;
            channelMetricsList.push(met);
          }
        }
      }
    }
    if (channelMetricsList.length) {
      metrics.channel_metrics = channelMetricsList;
    }
  } finally {
    for (const t of tempTabs) {
      chrome.tabs.remove(t.tabId).catch(() => {});
    }
  }

  const snapshot = {
    scraped_at: new Date().toISOString(),
    total_notifications: totalNotifs,
    total_messages: totalMsgs,
    notifications,
    metrics,
  };
  await chrome.storage.local.set({ ch_v3_telemetry: snapshot });

  const summaryText = `Cào TB: ${totalNotifs} thông báo · ${totalMsgs} tin nhắn (${Object.keys(notifications).join(", ") || "0 kênh"})`;
  await scanAllTabsAndSync(summaryText, { notifications, metrics });
  return { ok: true, ...snapshot };
}

// ---------------------------------------------------------------------------
// AI / BACKEND REMOTE COMMAND EXECUTOR
// ---------------------------------------------------------------------------
async function executeRemoteCommand(cmd, cfg) {
  const action = cmd.action;
  const payload = cmd.payload || {};
  const base = cfg.hub_url.replace(/\/+$/, "");

  if (action === "reload_extension") {
    setTimeout(() => {
      try { chrome.runtime.reload(); } catch (_) {}
    }, 350);
    return { ok: true, reloading: true, version: chrome.runtime.getManifest?.().version || "3.6.0" };
  }

  if (action === "list_tabs") {
    const tabs = await chrome.tabs.query({});
    return {
      version: chrome.runtime.getManifest?.().version || "3.6.0",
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

  if (action === "switch_channel") {
    const plat = payload.platform || "";
    let url = payload.url || COMPOSER_URLS[plat] || "";
    if (payload.open_composer) {
      if (plat === "fb" && payload.asset_id) {
        url = `https://business.facebook.com/latest/composer?asset_id=${encodeURIComponent(payload.asset_id)}`;
      } else if (COMPOSER_URLS[plat]) {
        url = COMPOSER_URLS[plat];
      }
    }
    if (!url) throw new Error("Thiếu url hoặc platform để chuyển kênh");
    return await switchOrOpenUrl(url);
  }

  if (action === "deep_scan_channels") {
    return await deepScanAllChannels(cfg, payload?.sync_to_profile !== false);
  }

  if (action === "sweep_all_machine_profiles") {
    // 1. Deep-scan current open Chrome Profile DOM first
    const curScan = await deepScanAllChannels(cfg, false).catch(() => ({ channels: [] }));
    // 2. Ask local bridge (:8897) to sweep ALL Chrome Profiles (Threads/TikTok/FB) on this machine in 1 batch
    let batchProfiles = [];
    for (const lb of ["http://127.0.0.1:8897", base]) {
      try {
        const br = await fetch(`${lb}/_local/batch-scan-all`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            open_extension_profiles: Boolean(payload?.open_extension_profiles),
            hub_url: base,
            auth_token: cfg.auth_token,
          }),
        });
        if (br.ok) {
          const bData = await br.json();
          if (Array.isArray(bData.profiles) && bData.profiles.length) {
            batchProfiles = bData.profiles;
            break;
          }
        }
      } catch (_) {}
    }
    if (!batchProfiles.length) {
      batchProfiles = [{
        stable_device_id: cfg.device_id,
        chrome_profile_dir: cfg.chrome_profile_dir || "Default",
        chrome_profile_name: cfg.chrome_profile_name || cfg.machine_label || "Chrome Profile",
        machine_name: cfg.machine_name || "Máy Content",
        channels: curScan.channels || [],
      }];
    }
    // 3. Push the entire multi-profile batch to Server so AI splits & routes channels across Projects!
    const ingestRes = await fetch(`${base}/api/routing/ingest-fleet-scan`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Authorization": `Bearer ${cfg.auth_token}`,
      },
      body: JSON.stringify({ profiles: batchProfiles }),
    });
    const ingestJson = await ingestRes.json().catch(() => ({}));
    await scanAllTabsAndSync(`Quét hàng loạt ${batchProfiles.length} Chrome Profile`);
    return { ok: true, profiles_swept: batchProfiles.length, server_routing: ingestJson };
  }

  if (action === "scrape_notifications" || action === "scrape_channel_data") {
    return await scrapeNotificationsAndData(cfg, {
      open_background: payload?.open_background !== false,
      focus_platform: payload?.focus_platform || "",
    });
  }

  // Gemini Web orchestrator commands work even when Chrome currently has 0 open windows!
  if (action === "gemini_publish_to_threads") {
    return await publishFromGeminiToThreads(cfg, payload);
  }

  if (action === "open_gemini_for_threads") {
    return await openGeminiForThreadsChannel(cfg, payload);
  }

  if (action === "open_gemini_quickstart") {
    return await openGeminiQuickStart(cfg, payload);
  }

  if (action === "gemini_send_prompt") {
    return await sendPromptToGeminiTab(payload);
  }

  if (action === "read_gemini_response") {
    return await readGeminiResponseTab(payload);
  }

  // Resolve target tab for page-level commands
  let targetTabId = payload.tab_id;
  if (!targetTabId) {
    const [activeTab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    if (activeTab) targetTabId = activeTab.id;
  }
  if (!targetTabId) throw new Error("Không tìm thấy tab Chrome đang mở.");

  if (action === "inspect_dom") {
    let tid = targetTabId;
    if (payload.url) {
      const sw = await switchOrOpenUrl(payload.url);
      tid = sw.tab_id;
      await waitForTabComplete(tid, 12000);
      await waitMs(2000);
    }
    return await sendTabMessage(tid, { action: "INSPECT_DOM", payload });
  }

  if (action === "stage_eagle_media") {
    const postId = String(payload?.post_id || "").trim();
    const items = Array.isArray(payload?.items) ? payload.items : [];
    if (!postId || !items.length) return { ok: false, error: "Thiếu post_id hoặc danh sách Eagle items." };
    const rState = await fetch(`${base}/api/state`, {
      headers: { "Authorization": `Bearer ${cfg.auth_token}` },
    });
    const st = await rState.json();
    const post = (st.all_posts || []).find(p => p.id === postId);
    if (!post) throw new Error(`Không tìm thấy bài ${postId}`);

    const stagedMap = {};
    const errors = [];
    for (const it of items) {
      const eid = String(it?.eagle_id || "").trim();
      if (!eid) continue;
      try {
        const locUrl = `http://127.0.0.1:8897/_local/eagle/file?id=${encodeURIComponent(eid)}`;
        const locResp = await fetch(locUrl);
        if (!locResp.ok) throw new Error(`Eagle local HTTP ${locResp.status}`);
        const blob = await locResp.blob();
        const fname = it.filename || (it.type === "video" || (blob.type || "").startsWith("video/") ? `${eid}.mp4` : `${eid}.jpg`);
        const fd = new FormData();
        fd.append("file", blob, fname);
        const upResp = await fetch(`${base}/api/media/upload`, {
          method: "POST",
          headers: { "Authorization": `Bearer ${cfg.auth_token}` },
          body: fd,
        });
        const upJson = await upResp.json();
        if (!upResp.ok || !upJson?.items?.length) throw new Error(upJson?.error || "Upload lên Xeon thất bại");
        stagedMap[eid] = upJson.items[0];
      } catch (e) {
        errors.push(`${eid}: ${e?.message || e}`);
      }
    }

    const stagedCount = Object.keys(stagedMap).length;
    if (stagedCount > 0) {
      const curMedia = Array.isArray(post.media) && post.media.length
        ? post.media
        : (post.eagle_id ? [{ eagle_id: post.eagle_id, type: post.post_format === "video_reels" ? "video" : "image" }] : []);
      const nextMedia = curMedia.map(m => {
        const hit = m?.eagle_id ? stagedMap[String(m.eagle_id)] : null;
        if (!hit) return m;
        return { ...m, url: hit.url, rel_path: hit.rel_path || "", filename: hit.filename || m.filename, type: hit.type || m.type };
      });
      await fetch(`${base}/api/posts/${encodeURIComponent(postId)}`, {
        method: "PATCH",
        headers: { "Authorization": `Bearer ${cfg.auth_token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ media: nextMedia }),
      });
    }
    return { ok: stagedCount > 0, post_id: postId, staged_count: stagedCount, errors };
  }

  if (action === "read_page") {
    try {
      return await sendTabMessage(targetTabId, { action: "READ_PAGE", payload });
    } catch (_) {
      const maxC = Math.min(Number(payload?.max_chars) || 4000, 12000);
      const fromEnd = Boolean(payload?.from_end);
      const [res] = await chrome.scripting.executeScript({
        target: { tabId: targetTabId },
        args: [maxC, fromEnd],
        func: (limitChars, tail) => {
          const full = (document.body?.innerText || "").replace(/\s+/g, " ").trim();
          return {
            url: window.location.href,
            title: document.title,
            total_chars: full.length,
            text_preview: tail ? full.slice(-limitChars) : full.slice(0, limitChars),
            buttons: [...document.querySelectorAll("button, a[role='button'], div[role='button']")]
              .map(el => (el.innerText || el.getAttribute("aria-label") || "").trim())
              .filter(Boolean)
              .slice(0, 30),
          };
        },
      });
      return res?.result || {};
    }
  }

  if (action === "run_platform_script" && payload?.task) {
    const delegated = new Set([
      "view_page", "inspect_dom", "scrape_comments", "scrape_hot_feed", "reply_comment",
      "scrape_post_metrics", "patrol_threads_round", "gemini_publish_to_threads", "open_gemini_for_threads",
      "open_gemini_quickstart", "gemini_send_prompt", "read_gemini_response",
      "check_scheduled_posts", "schedule_post",
      "deep_scan_channels", "scrape_notifications", "switch_channel"
    ]);
    if (delegated.has(payload.task)) {
      return await executeRemoteCommand({ ...cmd, action: payload.task, payload }, cfg);
    }
  }

  if (action === "inject_post" || action === "schedule_post" || action === "run_platform_script") {
    let caption = payload.caption || "";
    let media_files = payload.media_files || [];
    let platform_meta = payload.platform_meta || {};
    let postPlatform = payload.platform || "";
    let channelAssetId = payload.asset_id || "";
    let channelName = payload.channel_name || "";
    let schedule_date = payload.schedule_date || "";
    let schedule_time = payload.schedule_time || "";
    if (payload.post_id && !caption && !media_files.length) {
      const r = await fetch(`${base}/api/state`, {
        headers: { "Authorization": `Bearer ${cfg.auth_token}` },
      });
      const st = await r.json();
      const post = (st.all_posts || []).find(p => p.id === payload.post_id);
      if (!post) throw new Error(`Không tìm thấy bài viết ${payload.post_id}`);
      caption = post.caption || "";
      platform_meta = post.platform_meta || platform_meta || {};
      postPlatform = post.platform || postPlatform;
      if (action === "schedule_post") {
        schedule_date = schedule_date || post.scheduled_date || "";
        schedule_time = schedule_time || post.scheduled_time || "";
      }
      const prof = (st.profiles || []).find(pr => pr.id === post.profile_id);
      const ch = (prof?.channels || []).find(c => c.id === post.channel_id);
      if (ch?.asset_id || ch?.page_id) channelAssetId = ch.asset_id || ch.page_id;
      if (ch?.name) channelName = channelName || ch.name;
      const _hydrateMediaEntry = m => {
        const rawUrl = m.url || (m.path ? `/api/image?path=${encodeURIComponent(m.path)}` : "");
        const remoteUrl = rawUrl ? (rawUrl.startsWith("http") ? rawUrl : (base + rawUrl)) : "";
        const localEagleUrl = m.eagle_id
          ? `http://127.0.0.1:8897/_local/eagle/file?id=${encodeURIComponent(m.eagle_id)}`
          : "";
        return {
          url: remoteUrl,
          local_eagle_url: localEagleUrl,
          eagle_id: m.eagle_id || "",
          type: m.type || "image",
          filename: m.filename || (m.type === "video" ? "video.mp4" : "media.jpg"),
        };
      };
      media_files = (post.media || []).map(_hydrateMediaEntry);
      if (Array.isArray(platform_meta?.thread_part_media)) {
        platform_meta = {
          ...platform_meta,
          thread_part_media: platform_meta.thread_part_media.map(slot =>
            Array.isArray(slot) ? slot.map(_hydrateMediaEntry) : []
          ),
        };
      }
      if (!media_files.length && (post.eagle_id || post.image_path)) {
        media_files = [{
          url: post.image_path ? `${base}/api/image?path=${encodeURIComponent(post.image_path)}` : "",
          local_eagle_url: post.eagle_id ? `http://127.0.0.1:8897/_local/eagle/file?id=${encodeURIComponent(post.eagle_id)}` : "",
          eagle_id: post.eagle_id || "",
          filename: "photo.jpg",
        }];
      }
    }
    // Auto-open or switch to target platform composer when current tab does not match
    if ((action === "inject_post" || action === "schedule_post") && postPlatform && COMPOSER_URLS[postPlatform]) {
      const curTab = await chrome.tabs.get(targetTabId).catch(() => null);
      const curUrl = curTab?.url || "";
      const domainMatchers = { fb: /facebook\.com/i, threads: /threads\.(net|com)/i, ig: /instagram\.com/i, tiktok: /tiktok\.com/i };
      const re = domainMatchers[postPlatform];
      const needBizComposer = postPlatform === "fb" && (channelAssetId || action === "schedule_post") && !/business\.facebook\.com\/latest\/composer/i.test(curUrl);
      if (!re || !re.test(curUrl) || needBizComposer) {
        let compUrl = COMPOSER_URLS[postPlatform];
        let reuseMatcher = re;
        if (postPlatform === "fb" && channelAssetId) {
          compUrl = `https://business.facebook.com/latest/composer?asset_id=${encodeURIComponent(channelAssetId)}`;
          reuseMatcher = /business\.facebook\.com\/latest\/composer/i;
        }
        const sw = await switchOrOpenUrl(compUrl, reuseMatcher);
        targetTabId = sw.tab_id;
        if (sw.reused) {
          await waitMs(550);
        } else {
          await waitForTabComplete(targetTabId, 16000);
          await waitMs(2200);
        }
      } else if (curTab && !curTab.active) {
        // Bring target composer tab to foreground so Chrome never clamps setTimeout to 60s during media upload!
        try {
          await chrome.tabs.update(targetTabId, { active: true });
          if (curTab.windowId) await chrome.windows.update(curTab.windowId, { focused: true }).catch(() => {});
          await waitMs(450);
        } catch (_) {}
      }
    }
    const msgAction = action === "run_platform_script" ? "RUN_PLATFORM_SCRIPT" : (action === "schedule_post" ? "SCHEDULE_POST" : "INJECT_POST");
    return await sendTabMessage(targetTabId, {
      action: msgAction,
      payload: { ...payload, caption, media_files, platform_meta, channel_name: channelName, schedule_date, schedule_time, auth_token: cfg.auth_token },
    });
  }

  if (action === "click_or_type") {
    return await sendTabMessage(targetTabId, { action: "CLICK_OR_TYPE", payload });
  }

  if (action === "view_page") {
    let tid = targetTabId;
    if (payload.url) {
      const sw = await switchOrOpenUrl(payload.url);
      tid = sw.tab_id;
      await waitForTabComplete(tid, 12000);
      await waitMs(2200);
    }
    const page = await sendTabMessage(tid, { action: "READ_PAGE", payload }).catch(() => ({}));
    const metrics = await sendTabMessage(tid, { action: "SCRAPE_METRICS" }).catch(() => ({}));
    return { tab_id: tid, page, metrics };
  }

  if (action === "scrape_comments") {
    let tid = targetTabId;
    if (payload.url) {
      const sw = await switchOrOpenUrl(payload.url);
      tid = sw.tab_id;
      await waitForTabComplete(tid, 12000);
      await waitMs(2500);
    }
    return await sendTabMessage(tid, { action: "SCRAPE_COMMENTS", payload });
  }

  if (action === "scrape_hot_feed") {
    return await runThreadsHotFeedRadar(cfg, payload);
  }

  if (action === "scrape_post_metrics") {
    const url = String(payload.post_url || payload.url || "").trim();
    if (!url) throw new Error("Thiếu post_url để đo chỉ số bài viết.");
    const bgTab = await chrome.tabs.create({ url, active: false });
    try {
      await waitForTabComplete(bgTab.id, 14000);
      await waitMs(2600);
      const m = await sendTabMessage(bgTab.id, { action: "SCRAPE_POST_METRICS" });
      if (Array.isArray(m?.comments) && m.comments.length && cfg?.hub_url && cfg?.auth_token) {
        const base = cfg.hub_url.replace(/\/+$/, "");
        await fetch(`${base}/api/threads/comments/ingest`, {
          method: "POST",
          headers: { "Content-Type": "application/json", "Authorization": `Bearer ${cfg.auth_token}` },
          body: JSON.stringify({ device_id: cfg.device_id || "", profile_id: payload.profile_id || "auto", items: m.comments }),
        }).catch(() => {});
      }
      return {
        ok: true,
        post_metrics: [{
          post_id: payload.post_id || "",
          post_url: url,
          views: Number(m?.views || 0),
          likes: Number(m?.likes || 0),
          replies: Number(m?.replies || 0),
          reposts: Number(m?.reposts || 0),
        }],
        comments_ingested: (m?.comments || []).length,
      };
    } finally {
      chrome.tabs.remove(bgTab.id).catch(() => {});
    }
  }

  if (action === "patrol_threads_round") {
    const base = (cfg?.hub_url || "").replace(/\/+$/, "");
    const tempTabs = [];
    const postMetrics = [];
    let activityCommentsCount = 0;

    try {
      // 1. Quietly patrol `/activity` in a background tab to catch new customer comments on our own posts!
      if (payload.check_activity !== false && base && cfg?.auth_token) {
        const actTab = await chrome.tabs.create({ url: "https://www.threads.com/activity", active: false });
        tempTabs.push(actTab.id);
        await waitForTabComplete(actTab.id, 14000);
        await waitMs(2800);
        const notif = await sendTabMessage(actTab.id, { action: "SCRAPE_NOTIFICATIONS" }).catch(() => null);
        if (Array.isArray(notif?.replies) && notif.replies.length) {
          activityCommentsCount = notif.replies.length;
          await fetch(`${base}/api/threads/comments/ingest`, {
            method: "POST",
            headers: { "Content-Type": "application/json", "Authorization": `Bearer ${cfg.auth_token}` },
            body: JSON.stringify({
              device_id: cfg.device_id || "",
              profile_id: payload.profile_id || "auto",
              items: notif.replies.map(r => ({ ...r, source: "auto_patrol_activity" })),
            }),
          }).catch(() => {});
        }
        chrome.tabs.remove(actTab.id).catch(() => {});
      }

      // 2. Measure Views / Likes / Replies (+ direct post comments) on recent `status='posted'` Threads URLs!
      const trackPosts = Array.isArray(payload.track_posts) ? payload.track_posts.slice(0, 3) : [];
      for (const tp of trackPosts) {
        if (!tp?.post_url) continue;
        const pTab = await chrome.tabs.create({ url: tp.post_url, active: false });
        tempTabs.push(pTab.id);
        await waitForTabComplete(pTab.id, 14000);
        await waitMs(2600);
        const pm = await sendTabMessage(pTab.id, { action: "SCRAPE_POST_METRICS" }).catch(() => null);
        if (pm) {
          postMetrics.push({
            post_id: tp.post_id || "",
            ref_code: tp.ref_code || "",
            post_url: tp.post_url,
            views: Number(pm.views || 0),
            likes: Number(pm.likes || 0),
            replies: Number(pm.replies || 0),
            reposts: Number(pm.reposts || 0),
          });
          if (Array.isArray(pm.comments) && pm.comments.length && base && cfg?.auth_token) {
            await fetch(`${base}/api/threads/comments/ingest`, {
              method: "POST",
              headers: { "Content-Type": "application/json", "Authorization": `Bearer ${cfg.auth_token}` },
              body: JSON.stringify({
                device_id: cfg.device_id || "",
                profile_id: payload.profile_id || "auto",
                items: pm.comments.map(c => ({ ...c, post_id: tp.post_id || "", source: "auto_patrol_own_post" })),
              }),
            }).catch(() => {});
          }
        }
        chrome.tabs.remove(pTab.id).catch(() => {});
      }
    } finally {
      for (const tid of tempTabs) {
        chrome.tabs.remove(tid).catch(() => {});
      }
    }

    // 3. Proactively hunt fresh niche Hot Threads (background search tabs -> auto-ingest & auto-curate 3-4 batch on Server!)
    let hotRes = { count: 0 };
    const kws = Array.isArray(payload.keywords) ? payload.keywords.filter(Boolean) : [];
    if (kws.length) {
      hotRes = await runThreadsHotFeedRadar(cfg, {
        keywords: kws.slice(0, 2),
        limit: Number(payload.limit) || 16,
        scroll_rounds: 1,
      }).catch(() => ({ count: 0 }));
    }

    return {
      ok: true,
      activity_comments_found: activityCommentsCount,
      hot_threads_found: Number(hotRes?.count || 0),
      post_metrics: postMetrics,
    };
  }

  if (action === "reply_comment") {
    let tid = targetTabId;
    if (payload.url) {
      const sw = await switchOrOpenUrl(payload.url);
      tid = sw.tab_id;
      await waitForTabComplete(tid, 12000);
      await waitMs(2500);
    }
    return await sendTabMessage(tid, { action: "REPLY_COMMENT", payload });
  }

  if (action === "check_scheduled_posts") {
    const mode = payload.mode === "drafts" ? "draft_posts" : "scheduled_posts";
    const assetQs = payload.asset_id ? `?asset_id=${encodeURIComponent(payload.asset_id)}` : "";
    const url = payload.url || `https://business.facebook.com/latest/posts/${mode}${assetQs}`;
    const sw = await switchOrOpenUrl(url);
    await waitForTabComplete(sw.tab_id, 14000);
    await waitMs(3000);
    return await sendTabMessage(sw.tab_id, { action: "CHECK_SCHEDULED_POSTS", payload });
  }

  if (action === "schedule_post") {
    let tid = targetTabId;
    if (payload.asset_id || payload.url) {
      const url = payload.url || `https://business.facebook.com/latest/composer?asset_id=${encodeURIComponent(payload.asset_id)}`;
      const sw = await switchOrOpenUrl(url);
      tid = sw.tab_id;
      await waitForTabComplete(tid, 14000);
      await waitMs(3000);
    }
    return await sendTabMessage(tid, {
      action: "SCHEDULE_POST",
      payload: { ...payload, auth_token: cfg.auth_token },
    });
  }

  throw new Error(`Lệnh không hỗ trợ: ${action}`);
}

async function pollRemoteCommands() {
  if (_pollBusy && (Date.now() - _pollBusySince) < 45000) return;
  _pollBusy = true;
  _pollBusySince = Date.now();
  try {
    const cfg = await getCfg();
    if (!cfg || !cfg.auth_token || !cfg.hub_url || !cfg.device_id) return;
    const base = cfg.hub_url.replace(/\/+$/, "");
    const qs = `device_id=${encodeURIComponent(cfg.device_id)}&profile_id=${encodeURIComponent(cfg.bound_profile_id || "")}`;
    const r = await fetch(`${base}/api/ext/commands/poll?${qs}`, {
      headers: { "Authorization": `Bearer ${cfg.auth_token}` },
      signal: AbortSignal.timeout ? AbortSignal.timeout(10000) : undefined,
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
      signal: AbortSignal.timeout ? AbortSignal.timeout(10000) : undefined,
    });
  } catch (_) {
  } finally {
    _pollBusy = false;
    _pollBusySince = 0;
  }
}

async function ensureTabDriversInjected(tabId, driverFiles = ["drivers/common.js", "drivers/threads.js", "drivers/gemini.js", "content.js"]) {
  const alive = await pingTab(tabId);
  if (alive && alive.platform) return true;
  try {
    await chrome.scripting.executeScript({ target: { tabId }, files: driverFiles });
    await waitMs(350);
    return true;
  } catch (_) {
    return false;
  }
}

async function syncGeminiPostToServer(cfg, draft, injectResult, autoSubmit) {
  if (!cfg?.hub_url || !cfg?.auth_token) return { ok: false, skipped: true };
  const base = cfg.hub_url.replace(/\/+$/, "");
  const now = new Date();
  const pad = n => String(n).padStart(2, "0");
  const today = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  const hhmm = `${pad(now.getHours())}:${pad(now.getMinutes())}`;

  // Resolve real profile_id on Server (avoid passing "mac_profile_1" as profile_id)
  let profileId = "khai_hoan";
  let channelId = "ch_threads_khsk";
  try {
    const stRes = await fetch(`${base}/api/state`, {
      headers: { Authorization: `Bearer ${cfg.auth_token}` },
      signal: AbortSignal.timeout ? AbortSignal.timeout(5000) : undefined,
    });
    if (stRes.ok) {
      const st = await stRes.json();
      const prof = (st.profiles || []).find(p => p.id === cfg.bound_profile_id) || (st.profiles || [])[0];
      if (prof?.id) profileId = prof.id;
      const thCh = (prof?.channels || []).find(c => c.platform === "threads");
      if (thCh?.id) channelId = thCh.id;
    }
  } catch (_) {}

  const body = {
    profile_id: profileId,
    platform: "threads",
    channel_id: channelId,
    title: draft.title || (draft.caption || "").slice(0, 70),
    caption: draft.caption || "",
    pillar: "knowledge",
    post_format: draft.total_images > 1 ? "carousel" : (draft.total_images === 1 ? "single_image" : "text_only"),
    scheduled_date: today,
    scheduled_time: hhmm,
    status: (autoSubmit && injectResult?.submitted) ? "posted" : "approved",
    owner_agent: "gemini_web",
    notes: `Đăng trực tiếp từ Gemini Web → Threads (${draft.total_images || 0} ảnh, ${1 + (draft.thread_parts?.length || 0)} tầng) · nguồn: ${draft.source_url || ""}`,
    platform_meta: {
      topic_tag: draft.topic_tag || "Skin Care Threads",
      thread_parts: draft.thread_parts || [],
    },
  };

  try {
    const r = await fetch(`${base}/api/posts`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${cfg.auth_token}`,
      },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout ? AbortSignal.timeout(8000) : undefined,
    });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const saved = await r.json().catch(() => ({}));
    return { ok: true, post_id: saved.id || "", ref_code: saved.ref_code || "", status: body.status };
  } catch (err) {
    fetch("http://127.0.0.1:8897/_local/hub/enqueue", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        method: "POST",
        path: "/api/posts",
        payload: body,
        auth_token: cfg.auth_token,
        note: `gemini_threads_sync_${body.status}`,
      }),
    }).catch(() => {});
    return { ok: false, queued_offline: true, error: String(err) };
  }
}

async function openGeminiForThreadsChannel(cfg, opts = {}) {
  const safeCfg = cfg || (await getCfg()) || { hub_url: "http://127.0.0.1:8896", auth_token: "" };
  const base = (safeCfg.hub_url || "http://127.0.0.1:8896").replace(/\/+$/, "");

  // 1. Resolve target Threads @handle (from button click -> local profile cache -> active tab)
  let handle = String(opts.channel_name || "").trim();
  if (!handle) {
    const localStore = await chrome.storage.local.get("ch_v3_local_channels");
    const th = (localStore.ch_v3_local_channels?.channels || []).find(c => c.platform === "threads" && c.name);
    if (th?.name) handle = th.name;
  }
  if (!handle && safeCfg.accounts?.threads) handle = safeCfg.accounts.threads;
  if (handle && !handle.startsWith("@")) handle = "@" + handle.replace(/^@+/, "");

  // 2. Match real profile_id + channel_id on Server (or fallback local Shadow DB :8897)
  let profileId = "khai_hoan";
  let profileName = "";
  let channelId = String(opts.channel_id || "").trim();
  let profiles = [];
  try {
    const stRes = await fetch(`${base}/api/state`, {
      headers: safeCfg.auth_token ? { Authorization: `Bearer ${safeCfg.auth_token}` } : {},
      signal: AbortSignal.timeout ? AbortSignal.timeout(4500) : undefined,
    });
    if (stRes.ok) {
      const st = await stRes.json();
      profiles = st.profiles || [];
    }
  } catch (_) {}
  if (!profiles.length) {
    try {
      const lr = await fetch("http://127.0.0.1:8897/_local/hub/state", { cache: "no-store" });
      if (lr.ok) {
        const lst = await lr.json();
        profiles = lst.profiles || [];
      }
    } catch (_) {}
  }

  const normHandle = handle.toLowerCase().replace(/^@/, "");
  let matchedProf = null;
  let matchedCh = null;
  if (normHandle && profiles.length) {
    for (const p of profiles) {
      const ch = (p.channels || []).find(c =>
        c.platform === "threads" && (
          String(c.name || "").toLowerCase().replace(/^@/, "").includes(normHandle) ||
          String(c.url || "").toLowerCase().includes(normHandle)
        )
      );
      if (ch) {
        matchedProf = p;
        matchedCh = ch;
        break;
      }
    }
  }
  if (!matchedProf && profiles.length) {
    matchedProf = profiles.find(p => p.id === safeCfg.bound_profile_id) || profiles[0];
    matchedCh = (matchedProf?.channels || []).find(c => c.platform === "threads") || null;
  }
  if (matchedProf?.id) profileId = matchedProf.id;
  if (matchedProf?.name) profileName = matchedProf.name;
  // ALWAYS prefer canonical Server channel_id (e.g. ch_threads_khsk) over local profile_channels slug
  // (e.g. ch_threads__nhathuockhaihoan_skinca), otherwise posts disappear from Hub channel filter!
  if (matchedCh?.id) {
    channelId = matchedCh.id;
  } else if (channelId && profiles.length) {
    const existsOnServer = profiles.some(p => (p.channels || []).some(c => c.id === channelId));
    if (!existsOnServer) channelId = "";
  }
  if (!handle && matchedCh?.name) {
    handle = matchedCh.name.startsWith("@") ? matchedCh.name : ("@" + matchedCh.name);
  }

  const deviceId = String(opts.device_id || safeCfg.device_id || "mac_profile_1");
  const chromeProfLabel = String(opts.chrome_profile_name || safeCfg.chrome_profile_name || safeCfg.chrome_profile_dir || "Chrome");
  const targetLabel = handle || `kênh Threads của ${chromeProfLabel}`;

  // 3. Build clean Threads kickoff prompt invoking @Content Hub Mac with exact IDs
  const kickoffPrompt = [
    `@Content Hub Mac — Bắt đầu phiên làm nội dung cho kênh Threads: ${targetLabel}`,
    "",
    "Thông tin định danh kênh (dùng chính xác khi gọi tool Content Hub Mac):",
    `- Dự án (profile_id): ${profileId}${profileName ? ` (${profileName})` : ""}`,
    `- Kênh Threads: ${targetLabel}${channelId ? ` (channel_id: ${channelId})` : ""}`,
    `- Chrome thực thi (device_id): ${deviceId} (${chromeProfLabel})`,
    "",
    "QUY TẮC LÀM VIỆC PHIÊN NÀY (BẮT BUỘC):",
    `1. Gọi ngay hub_list_skills (platform="threads"), hub_list_posts (hôm nay) và hub_list_hot_threads của dự án "${profileId}" để nắm đúng giọng văn, lịch bài và Thread nóng mới nhất (bỏ qua bài tiếng Mã Lai nếu còn sót).`,
    '2. KHÔNG gọi hub_eagle_fetch_images và KHÔNG dùng công cụ vẽ ảnh nội bộ của Gemini. MẶC ĐỊNH MỌI BÀI ĐỀU CẦN ẢNH/CLIP THẬT TỪ KHO EAGLE MÁY MAC:',
    '   - Khi tôi yêu cầu lên bài (kể cả nói ngắn "lên bài hôm nay"), TUYỆT ĐỐI KHÔNG tự ý đặt publish_now=true khi chưa có ảnh! Để tiết kiệm lượt gọi tool:',
    '     (a) Lưu bài bằng 1 lệnh `hub_one_shot_threads_post` với `publish_now=false, status="review"` (kèm `caption`, `topic_tag`, `thread_parts`, `photo_brief` / `handoff_note` mô tả ảnh cần lấy nếu tool có hỗ trợ).',
    '     (b) Nếu kết quả trả về chưa có `next_actor="anti"` -> gọi thêm duy nhất 1 lệnh `hub_handoff_work(post_id=..., next_actor="anti", status="review", handoff_note="📸 [Cần ảnh Eagle]: <mô tả ảnh>")` (KHÔNG cần gọi thêm `agent_post_message` — Mac Companion Backend tự bắt SSE & phát tiếng BEEP gọi Anti chọn ảnh Eagle ngay lập tức!).',
    '   - CHỈ được đặt publish_now=true (post_format="text_only") khi tôi nói rõ chữ "đăng chỉ chữ / không cần ảnh".',
    '3. Mỗi tầng Threads < 480 ký tự, KHÔNG lặp câu Tầng 1 vào thread_parts[0], chỉ gắn đúng 1 topic_tag không có dấu "#".',
    '4. Khi tôi hỏi "Anti gắn ảnh xong chưa?" hoặc muốn kiểm tra bài -> gọi hub_check_anti_task hoặc hub_get_post_context để báo ảnh Anti vừa gắn; chỉ bắn publish_now=true sau khi bài đã có media và tôi chốt đăng.',
    "",
    `Hãy tóm tắt ngắn tình trạng hôm nay của ${targetLabel} (bài đang chờ + 3 Hot Thread skincare tiếng Việt mới nhất nếu có) rồi chờ tôi chọn chủ đề triển khai!`,
  ].join("\n");

  // 4. Open brand-new Gemini Web chat (?hl=en so Custom MCP @Content Hub Mac is always active!)
  const gemUrl = String(opts.gem_url || "https://gemini.google.com/app?hl=en");
  const tab = await chrome.tabs.create({ url: gemUrl, active: true });
  await waitForTabComplete(tab.id, 15000);
  await waitMs(2200);
  await ensureTabDriversInjected(tab.id, ["drivers/common.js", "drivers/gemini.js", "content.js"]);

  // 5. Fill prompt & auto-send so Gemini Web immediately loads channel context!
  const fillRes = await sendTabMessage(tab.id, {
    action: "GEMINI_FILL_PROMPT",
    payload: {
      prompt: kickoffPrompt,
      auto_submit: opts.auto_submit !== false,
    },
  });

  return {
    ok: Boolean(fillRes?.ok),
    submitted: Boolean(fillRes?.submitted),
    tab_id: tab.id,
    handle: targetLabel,
    profile_id: profileId,
    channel_id: channelId,
    device_id: deviceId,
    error: fillRes?.error || "",
  };
}

async function resolveGeminiTabId(preferredTabId) {
  if (preferredTabId) {
    const t = await chrome.tabs.get(preferredTabId).catch(() => null);
    if (t && /gemini\.google\.com/i.test(t.url || "")) return t.id;
  }
  const [active] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (active?.url && /gemini\.google\.com/i.test(active.url)) return active.id;
  const gemTabs = await chrome.tabs.query({ url: ["*://gemini.google.com/*"] });
  if (gemTabs.length) return gemTabs[gemTabs.length - 1].id;
  return null;
}

async function readGeminiResponseTab(opts = {}) {
  const tabId = await resolveGeminiTabId(opts.tab_id);
  if (!tabId) {
    return { ok: false, error: "Không tìm thấy tab Gemini Web (gemini.google.com) nào đang mở." };
  }
  await ensureTabDriversInjected(tabId, ["drivers/common.js", "drivers/gemini.js", "content.js"]);
  const res = await sendTabMessage(tabId, {
    action: "READ_GEMINI_RESPONSE",
    payload: {
      all_turns: Boolean(opts.all_turns),
      last_n: Number(opts.last_n) || 1,
      max_chars: Number(opts.max_chars) || 120000,
    },
  });
  return { ...(res || { ok: false, error: "Không đọc được phản hồi từ Gemini." }), tab_id: tabId };
}

async function sendPromptToGeminiTab(opts = {}) {
  const prompt = String(opts.prompt || "").trim();
  if (!prompt) return { ok: false, error: "Thiếu nội dung prompt gửi sang Gemini." };

  const stored = await chrome.storage.local.get("ch_gemini_gem_url");
  const savedGemUrl = String(stored.ch_gemini_gem_url || "").trim();
  const targetUrl = String(opts.url || opts.gem_url || savedGemUrl || "https://gemini.google.com/app?hl=en").trim();

  let tabId = null;
  let openedNew = false;
  if (!opts.new_tab) {
    tabId = await resolveGeminiTabId(opts.tab_id);
  }
  if (tabId) {
    const cur = await chrome.tabs.get(tabId).catch(() => null);
    await chrome.tabs.update(tabId, { active: true }).catch(() => {});
    if (cur?.windowId) await chrome.windows.update(cur.windowId, { focused: true }).catch(() => {});
    await waitMs(450);
  } else {
    const normalWins = await chrome.windows.getAll({ windowTypes: ["normal"] }).catch(() => []);
    if (normalWins && normalWins.length > 0) {
      const created = await chrome.tabs.create({ url: targetUrl, active: true });
      tabId = created.id;
    } else {
      const win = await chrome.windows.create({ url: targetUrl, focused: true });
      tabId = win?.tabs?.[0]?.id;
    }
    if (!tabId) return { ok: false, error: "Không mở được cửa sổ/tab Gemini Web mới." };
    openedNew = true;
    await waitForTabComplete(tabId, 16000);
    await waitMs(2300);
  }

  await ensureTabDriversInjected(tabId, ["drivers/common.js", "drivers/gemini.js", "content.js"]);
  const fillRes = await sendTabMessage(tabId, {
    action: "GEMINI_FILL_PROMPT",
    payload: {
      prompt,
      auto_submit: opts.auto_submit !== false,
    },
  });

  const finalTab = await chrome.tabs.get(tabId).catch(() => null);
  return {
    ok: Boolean(fillRes?.ok),
    submitted: Boolean(fillRes?.submitted),
    opened_new: openedNew,
    tab_id: tabId,
    url: finalTab?.url || fillRes?.url || targetUrl,
    prompt_len: fillRes?.prompt_len || prompt.length,
    inserted_len: fillRes?.inserted_len || 0,
    error: fillRes?.error || "",
  };
}

async function openGeminiQuickStart(cfg, opts = {}) {
  const safeCfg = cfg || (await getCfg()) || { hub_url: "http://127.0.0.1:8896", auth_token: "" };
  const mode = String(opts.mode || "fb_plan").trim().toLowerCase();

  // Pull live project/channels fast from Mac Shadow DB (:8897) first (<30ms), fallback Xeon
  let profiles = [];
  try {
    const lr = await fetch("http://127.0.0.1:8897/_local/hub/state", { cache: "no-store", signal: AbortSignal.timeout ? AbortSignal.timeout(2000) : undefined });
    if (lr.ok) {
      const lst = await lr.json();
      profiles = lst.profiles || [];
    }
  } catch (_) {}
  if (!profiles.length) {
    try {
      const base = (safeCfg.hub_url || "http://127.0.0.1:8896").replace(/\/+$/, "");
      const sr = await fetch(`${base}/api/state`, {
        headers: safeCfg.auth_token ? { Authorization: `Bearer ${safeCfg.auth_token}` } : {},
        signal: AbortSignal.timeout ? AbortSignal.timeout(4500) : undefined,
      });
      if (sr.ok) {
        const st = await sr.json();
        profiles = st.profiles || [];
      }
    } catch (_) {}
  }

  const prof = profiles.find(p => p.id === (opts.profile_id || safeCfg.bound_profile_id || "khai_hoan")) || profiles[0] || { id: "khai_hoan", name: "Khải Hoàn Skincare & Spa", channels: [] };
  const fbPages = (prof.channels || []).filter(c => c.platform === "fb" && c.active !== false);
  const thPages = (prof.channels || []).filter(c => c.platform === "threads" && c.active !== false);

  const fbListText = fbPages.length
    ? fbPages.map((c, idx) => `${idx + 1}. \`${c.id}\` — ${c.name}${c.has_token ? " (API Token tự đăng)" : " (Chrome)"}`).join("\n")
    : [
        "1. `ch_fb_khsk_pt` — Nhà thuốc Khải Hoàn Skincare - Chăm sóc da chuẩn y khoa Phan Thiết",
        "2. `ch_fb_clinic` — Nhà thuốc Khải Hoàn Skincare - Chăm sóc da chuẩn y khoa Spa Clinic",
        "3. `ch_fb_derma` — Dược mỹ phẩm-Khải Hoàn Derma",
        "4. `ch_fb_nhathuoc_pt` — Nhà thuốc Khải Hoàn Phan Thiết",
      ].join("\n");

  const thListText = thPages.length
    ? thPages.map(c => `- \`${c.id}\` — ${c.name}`).join("\n")
    : "- `ch_threads_khsk` — @nhathuockhaihoan.skincare";

  const todayIso = new Date().toISOString().slice(0, 10);
  let prompt = "";
  let modeLabel = "Kế hoạch FB";

  if (mode === "threads") {
    modeLabel = "Săn Trend & Threads";
    prompt = [
      `🚀 BẮT ĐẦU PHIÊN LÀM VIỆC THREADS — ${prof.name} (Ngày ${todayIso})`,
      "",
      "Kênh Threads phụ trách:",
      thListText,
      "",
      "QUY TẮC VẬN HÀNH PHIÊN NÀY (BẮT BUỘC):",
      "1. KHÔNG gọi lệnh MCP ghi bài vào Hub (tránh popup hỏi quyền & ẩn chữ) và KHÔNG tự vẽ ảnh AI. Anti máy Mac sẽ trực tiếp đọc bài từ khung chat này, lọc/xử lý ảnh thật từ kho Eagle và đẩy lên Hub.",
      "2. NHỊP 1 (BÀN TREND & GÓC ĐÁNH TRƯỚC): Chưa viết bài vội! Hãy đề xuất 4–5 góc/nỗi đau skincare/da liễu đang nóng hôm nay hợp thuật toán Interest Graph của Threads (câu mở đầu đánh thẳng vào nỗi đau thật, chuỗi 2–3 tầng giữ chân, gắn đúng 1 Topic Tag không dấu #), rồi DỪNG LẠI hỏi tôi chốt góc + giọng văn.",
      "3. NHỊP 2 (SAU KHI TÔI CHỐT): Viết NGUYÊN VĂN ra khung chat theo từng Tầng (mỗi tầng <480 ký tự, không lặp Tầng 1 vào Tầng 2) + 1 dòng `PHOTO_BRIEF:` mô tả ảnh thật cần Anti lấy từ Eagle.",
      "",
      "Bắt đầu Nhịp 1 ngay: gợi ý 4–5 góc Threads nóng hôm nay và hỏi tôi chọn hướng đánh!",
    ].join("\n");
  } else if (mode === "fb_threads") {
    modeLabel = "Tổng hợp FB + Threads";
    prompt = [
      `⚡ BẮT ĐẦU PHIÊN LÀM VIỆC TỔNG HỢP (FACEBOOK + THREADS) — ${prof.name} (Ngày ${todayIso})`,
      "",
      "Danh sách Fanpage Facebook:",
      fbListText,
      "Kênh Threads:",
      thListText,
      "",
      "QUY TẮC VẬN HÀNH CHUẨN 2 NHỊP (BẮT BUỘC):",
      "1. KHÔNG gọi lệnh MCP ghi bài vào Hub (tránh popup hỏi quyền & giấu chữ) và KHÔNG tự vẽ ảnh AI. Sau khi tôi và bạn chốt xong, tôi sẽ gọi Anti máy Mac vào đọc thẳng khung chat này để đưa lên Hub + tự lọc & xử lý ảnh thật từ kho Eagle.",
      "2. NHỊP 1 (HỌP KẾ HOẠCH & VĂN PHONG): KHÔNG tự viết bài ngay! Trước tiên hãy hỏi nhanh tôi 3 câu cốt lõi (dịch vụ/sản phẩm mũi nhọn đợt này, ưu đãi/case thực tế muốn lồng, và tông giọng mong muốn cho từng Page + Threads) đồng thời gợi ý khung chủ đề phân vai riêng để các Page KHÔNG bị trùng văn mẫu.",
      "3. Khi chốt bảng kế hoạch, xuất dạng Bảng Markdown rõ cột: `| Ngày | Giờ | channel_id | Nền tảng | Trụ cột | Tiêu đề / Góc đánh | Nỗi đau & CTA |` để Anti đọc đưa lên Hub chính xác 100%.",
      "",
      "Bắt đầu Nhịp 1: vào tư thế họp kế hoạch với tôi ngay!",
    ].join("\n");
  } else {
    modeLabel = "Họp Kế hoạch FB";
    prompt = [
      `📘 BẮT ĐẦU PHIÊN LẬP KẾ HOẠCH FACEBOOK — ${prof.name} (Ngày ${todayIso})`,
      "",
      "Danh sách Fanpage phụ trách (MỖI PAGE 1 NHÂN VẬT & GÓC NHÌN RIÊNG — CẤM XÀO CHUNG VĂN MẪU):",
      fbListText,
      "",
      "Định vị nhân vật từng Page:",
      "- `ch_fb_khsk_pt`: Dược sĩ gần gũi khách địa phương Phan Thiết, chuyện chăm da thực tế nắng gió biển.",
      "- `ch_fb_clinic`: Chuyên nghiệp chuẩn y khoa Clinic — soi da, quy trình vô khuẩn, phác đồ & ca thực tế.",
      "- `ch_fb_derma`: Chuyên sâu hoạt chất dược mỹ phẩm — bóc tách BHA/Retinol/B5/Ceramide/Peel, so sánh & routine.",
      "- `ch_fb_nhathuoc_pt`: Dược sĩ đứng quầy tại 01 Vạn Thuỷ Tú, Phan Thiết (Hotline 0964.787.144) — hỏi-đáp, cảnh báo sai lầm tại nhà.",
      "",
      "QUY TẮC VẬN HÀNH PHIÊN NÀY (BẮT BUỘC):",
      "1. KHÔNG gọi lệnh MCP ghi bài vào Hub (tránh popup hỏi quyền & ẩn chữ) và KHÔNG tự vẽ ảnh AI. Sau khi tôi và bạn chốt xong, tôi sẽ gọi Anti máy Mac vào đọc thẳng khung chat này để đẩy toàn bộ kế hoạch lên Hub, rồi chia lô viết bài + xử lý ảnh thật từ Eagle.",
      "2. NHỊP 1 (HỌP KẾ HOẠCH TRƯỚC — CẤM VIẾT BÀI NGAY): Hãy hỏi tôi mục tiêu tháng/tuần này (số bài/page, dịch vụ mũi nhọn, ưu đãi/sự kiện, tông giọng muốn nhấn) và gợi ý 3–4 trụ cột chủ đề nóng để hai bên bàn chốt trước.",
      "3. Khi chốt xong kế hoạch, xuất Bảng Markdown gọn đầy đủ cột: `| Ngày (YYYY-MM-DD) | Giờ | channel_id | Trụ cột | Tiêu đề / Góc đánh | Ghi chú nỗi đau & CTA |` để Anti hút thẳng lên Hub làm các thẻ draft.",
      "",
      "Bắt đầu Nhịp 1: chào gọn và bắt đầu họp kế hoạch tháng/tuần với tôi ngay!",
    ].join("\n");
  }

  const sendRes = await sendPromptToGeminiTab({
    new_tab: true,
    url: opts.gem_url || "",
    prompt: opts.custom_prompt || prompt,
    auto_submit: opts.auto_submit !== false,
  });

  return {
    ...sendRes,
    mode,
    mode_label: modeLabel,
    profile_id: prof.id,
  };
}

async function publishFromGeminiToThreads(cfg, opts = {}) {
  // 1. Locate Gemini Web tab (active tab first, else any open gemini.google.com tab)
  let gemTabId = opts.gemini_tab_id;
  if (!gemTabId) {
    const [active] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    if (active?.url && /gemini\.google\.com/i.test(active.url)) {
      gemTabId = active.id;
    } else {
      const gemTabs = await chrome.tabs.query({ url: ["*://gemini.google.com/*"] });
      if (gemTabs.length) gemTabId = gemTabs[0].id;
    }
  }
  if (!gemTabId) {
    return { ok: false, error: "Không tìm thấy tab Gemini Web (gemini.google.com) nào đang mở." };
  }

  // Ensure Gemini driver is injected even if tab was opened before Extension reload!
  await ensureTabDriversInjected(gemTabId, ["drivers/common.js", "drivers/gemini.js", "content.js"]);

  // 2. Extract latest Threads chain + generated images directly from Gemini Web DOM
  const draft = await sendTabMessage(gemTabId, {
    action: "EXTRACT_GEMINI_DRAFT",
    payload: {
      media_mode: opts.media_mode || "carousel",
      topic_tag: opts.topic_tag || "",
    },
  });
  if (!draft?.ok || !draft.caption) {
    return { ok: false, error: draft?.error || "Không tách được bài viết từ tab Gemini Web." };
  }

  // 3. Open or reuse threads.com tab and ensure Threads driver is attached
  const openTh = await chrome.tabs.query({ url: ["*://*.threads.com/*", "*://*.threads.net/*"] });
  let thTabId = openTh.find(t => /^https:\/\/www\.threads\.(com|net)\/(\?.*)?$/i.test(t.url || ""))?.id;
  if (thTabId) {
    await chrome.tabs.update(thTabId, { active: true });
    await ensureTabDriversInjected(thTabId, ["drivers/common.js", "drivers/threads.js", "content.js"]);
  } else {
    const created = await chrome.tabs.create({ url: "https://www.threads.com/", active: true });
    thTabId = created.id;
    await waitForTabComplete(thTabId, 14000);
    await waitMs(2800);
    await ensureTabDriversInjected(thTabId, ["drivers/common.js", "drivers/threads.js", "content.js"]);
  }

  // 4. Inject text + multi-part chain + Topic Tag + Gemini images directly into Threads composer!
  const autoSubmit = Boolean(opts.auto_submit);
  const injectResult = await sendTabMessage(thTabId, {
    action: "INJECT_POST",
    payload: {
      caption: draft.caption,
      media_files: draft.media_files || [],
      platform_meta: {
        topic_tag: draft.topic_tag || "Skin Care Threads",
        thread_parts: draft.thread_parts || [],
        thread_part_media: draft.thread_part_media || [],
        auto_submit: autoSubmit,
      },
      auto_submit: autoSubmit,
      auth_token: cfg?.auth_token || "",
    },
  });

  // 5. Async lightweight JSON sync back to Xeon Server (0 heavy image upload round-trip!)
  const serverSync = await syncGeminiPostToServer(cfg, draft, injectResult, autoSubmit);

  return {
    ok: Boolean(injectResult?.success),
    submitted: Boolean(injectResult?.submitted),
    title: draft.title,
    topic_tag: draft.topic_tag,
    thread_parts_count: (draft.thread_parts || []).length,
    total_images: draft.total_images || 0,
    threads_tab_id: thTabId,
    notes: injectResult?.notes || [],
    server_sync: serverSync,
    ...(injectResult?.dom ? { dom: injectResult.dom } : {}),
  };
}

async function checkPendingAutoScan() {
  if (_autoScanBusy) return;
  _autoScanBusy = true;
  try {
    let cfg = await getCfg();
    if (!cfg) {
      cfg = {
        hub_url: "http://127.0.0.1:8896",
        auth_token: "",
        device_id: "dev_" + Math.random().toString(36).slice(2, 10) + "_" + Date.now().toString(36),
      };
      await chrome.storage.local.set({ ch_v2_config: cfg });
      await waitMs(800);
    }
    if (!cfg.chrome_profile_dir) {
      cfg = await resolveLocalChromeProfile(cfg);
    }
    if (!cfg?.chrome_profile_dir) return;

    const r = await fetch(
      `http://127.0.0.1:8897/_local/pending-scan?dir=${encodeURIComponent(cfg.chrome_profile_dir)}`,
      { cache: "no-store" }
    );
    if (!r.ok) return;
    const data = await r.json();
    if (!data?.pending || !data.job) return;

    // Auto-inherit auth_token & hub_url from the triggering profile so user never has to re-login!
    if (data.job.hub_url && !cfg.hub_url) cfg.hub_url = data.job.hub_url;
    if (data.job.auth_token && !cfg.auth_token) cfg.auth_token = data.job.auth_token;
    await chrome.storage.local.set({ ch_v2_config: cfg });

    await deepScanAllChannels(cfg, false);
  } catch (_) {
  } finally {
    _autoScanBusy = false;
  }
}

setInterval(() => {
  pollRemoteCommands();
  checkPendingAutoScan();
}, 3000);

function ensureAlarms() {
  chrome.alarms.create("ch_heartbeat", { periodInMinutes: 1 });
  chrome.alarms.create("ch_cmd_poll", { periodInMinutes: 0.5 });
  chrome.alarms.create("ch_threads_radar", { periodInMinutes: 2 });
  chrome.alarms.create("ch_auto_scrape", { periodInMinutes: 15 });
}

async function ingestHotThreads(cfg, items, channelHandle = "") {
  if (!Array.isArray(items) || !items.length || !cfg?.hub_url) {
    return { ok: false, skipped: true };
  }
  const base = cfg.hub_url.replace(/\/+$/, "");
  const body = {
    device_id: cfg.device_id || "",
    profile_id: cfg.bound_profile_id || "auto",
    channel_handle: channelHandle || items[0]?.account_name || "",
    auto_curate: true,
    items,
  };
  try {
    const r = await fetch(`${base}/api/threads/hot-feed/ingest`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(cfg.auth_token ? { "Authorization": `Bearer ${cfg.auth_token}` } : {}),
      },
      body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const data = await r.json().catch(() => ({}));
    return { ok: true, server_response: data };
  } catch (err) {
    // Queue in local_hub.db outbox if server offline or endpoint not deployed yet
    fetch("http://127.0.0.1:8897/_local/hub/enqueue", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        method: "POST",
        path: "/api/threads/hot-feed/ingest",
        payload: body,
        auth_token: cfg.auth_token || "",
        note: `hot_threads_${items.length}`,
      }),
    }).catch(() => {});
    return { ok: false, queued_offline: true, error: String(err) };
  }
}

async function runThreadsHotFeedRadar(cfg, opts = {}) {
  const keywords = Array.isArray(opts.keywords)
    ? opts.keywords.map(k => String(k || "").trim()).filter(Boolean)
    : (typeof opts.keyword === "string" && opts.keyword.trim() ? [opts.keyword.trim()] : []);
  const limit = Math.min(Math.max(Number(opts.limit) || 25, 1), 60);
  const scrollRounds = Math.min(Math.max(Number(opts.scroll_rounds ?? 2), 0), 5);
  const minLikes = Number(opts.min_likes) || 0;
  const minReplies = Number(opts.min_replies) || 0;

  const tempTabs = [];
  const merged = new Map();
  let channelHandle = "";

  const mergeBatch = (res) => {
    if (res?.account_name && !channelHandle) channelHandle = res.account_name;
    for (const item of (res?.items || [])) {
      const prev = merged.get(item.post_url);
      if (!prev || item.engagement_score > prev.engagement_score) {
        merged.set(item.post_url, item);
      }
    }
  };

  try {
    if (opts.url) {
      const tab = await chrome.tabs.create({ url: opts.url, active: false });
      tempTabs.push(tab.id);
      await waitForTabComplete(tab.id, 14000);
      await waitMs(2500);
      const res = await sendTabMessage(tab.id, {
        action: "SCRAPE_HOT_FEED",
        payload: { keywords, require_keyword: opts.require_keyword, min_likes: minLikes, min_replies: minReplies, limit, scroll_rounds: scrollRounds },
      }).catch(() => null);
      mergeBatch(res);
    } else if (keywords.length && opts.use_current_tab !== true) {
      for (const kw of keywords.slice(0, 4)) {
        const searchUrl = `https://www.threads.com/search?q=${encodeURIComponent(kw)}&serp_type=default`;
        const tab = await chrome.tabs.create({ url: searchUrl, active: false });
        tempTabs.push(tab.id);
        await waitForTabComplete(tab.id, 14000);
        await waitMs(2800);
        const res = await sendTabMessage(tab.id, {
          action: "SCRAPE_HOT_FEED",
          payload: { keywords: [kw], require_keyword: false, min_likes: minLikes, min_replies: minReplies, limit, scroll_rounds: scrollRounds },
        }).catch(() => null);
        if (res?.items) {
          for (const it of res.items) {
            if (!it.keyword_matched) it.keyword_matched = kw;
          }
        }
        mergeBatch(res);
      }
    } else {
      const openTh = await chrome.tabs.query({ url: ["*://*.threads.net/*", "*://*.threads.com/*"] });
      let targetId = openTh.find(t => /^https:\/\/www\.threads\.(com|net)\/(\?.*)?$/i.test(t.url || ""))?.id || openTh[0]?.id;
      if (!targetId) {
        const tab = await chrome.tabs.create({ url: "https://www.threads.com/", active: false });
        tempTabs.push(tab.id);
        targetId = tab.id;
        await waitForTabComplete(tab.id, 14000);
        await waitMs(2800);
      }
      const res = await sendTabMessage(targetId, {
        action: "SCRAPE_HOT_FEED",
        payload: { keywords, require_keyword: Boolean(opts.require_keyword), min_likes: minLikes, min_replies: minReplies, limit, scroll_rounds: scrollRounds },
      }).catch(() => null);
      mergeBatch(res);
    }
  } finally {
    for (const tid of tempTabs) {
      chrome.tabs.remove(tid).catch(() => {});
    }
  }

  const items = [...merged.values()]
    .sort((a, b) => b.engagement_score - a.engagement_score)
    .slice(0, limit);

  await chrome.storage.local.set({
    ch_v3_threads_hot_feed: {
      scraped_at: new Date().toISOString(),
      channel_handle: channelHandle,
      keywords,
      count: items.length,
      items,
    },
  });

  const ingest = items.length ? await ingestHotThreads(cfg, items, channelHandle) : { ok: true, skipped: true };
  return {
    ok: true,
    platform: "threads",
    channel_handle: channelHandle,
    keywords,
    count: items.length,
    items,
    ingest,
  };
}

async function passiveThreadsRadarSweep() {
  try {
    const cfg = await getCfg();
    if (!cfg || !cfg.auth_token || !cfg.hub_url) return;
    const thTabs = await chrome.tabs.query({ url: ["*://*.threads.net/*", "*://*.threads.com/*"] });
    if (!thTabs.length) return;

    // Build set of OUR OWN Threads @handles so we NEVER scrape strangers' post comments into our own Inbox!
    const ownHandles = new Set();
    const addHandle = h => {
      const clean = String(h || "").trim().replace(/^@/, "").split(/[/?#\s]/)[0].toLowerCase();
      if (clean && clean.length >= 2) ownHandles.add(clean);
    };
    if (cfg.accounts?.threads) addHandle(cfg.accounts.threads);
    if (Array.isArray(cfg.discovered_channels)) {
      for (const dc of cfg.discovered_channels) {
        if (dc?.platform === "threads") addHandle(dc.name || dc.url);
      }
    }

    const collected = [];
    const hotCollected = [];
    const defaultNicheKws = ["mụn", "chăm sóc da", "skincare", "peel", "phục hồi da", "thâm", "retinol", "kem chống nắng", "dưỡng ẩm", "b5"];
    const hotKeywords = (Array.isArray(cfg.hot_keywords) && cfg.hot_keywords.length) ? cfg.hot_keywords : defaultNicheKws;

    for (const tab of thTabs) {
      const notif = await sendTabMessage(tab.id, { action: "SCRAPE_NOTIFICATIONS" }).catch(() => null);
      if (notif?.account_name) addHandle(notif.account_name);
      if (Array.isArray(notif?.replies) && notif.replies.length && /\/activity/i.test(tab.url || "")) {
        collected.push(...notif.replies.map(r => ({ ...r, source: "activity_tab" })));
      }
      const postMatch = (tab.url || "").match(/\/@([a-zA-Z0-9._]+)\/post\//i);
      if (postMatch) {
        const postOwner = postMatch[1].toLowerCase();
        // ONLY scrape comments into "Comment bài mình" if the post belongs to OUR OWN Threads account!
        if (ownHandles.size > 0 && ownHandles.has(postOwner)) {
          const cmts = await sendTabMessage(tab.id, { action: "SCRAPE_COMMENTS", payload: { limit: 15 } }).catch(() => null);
          if (Array.isArray(cmts?.comments) && cmts.comments.length) {
            collected.push(...cmts.comments.map(c => ({ ...c, source: "passive_tab" })));
          }
        }
      } else if (/threads\.(com|net)\/($|\?|search)/i.test(tab.url || "")) {
        // Passively grab hot posts matching niche keywords from already-open For You or Search tabs
        const hot = await sendTabMessage(tab.id, {
          action: "SCRAPE_HOT_FEED",
          payload: { keywords: hotKeywords, require_keyword: true, min_likes: 3, min_replies: 1, limit: 12, scroll_rounds: 0 },
        }).catch(() => null);
        if (Array.isArray(hot?.items) && hot.items.length) {
          hotCollected.push(...hot.items.map(h => ({ ...h, source: "passive_for_you" })));
        }
      }
    }
    if (collected.length) {
      const base = cfg.hub_url.replace(/\/+$/, "");
      await fetch(`${base}/api/threads/comments/ingest`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Authorization": `Bearer ${cfg.auth_token}`,
        },
        body: JSON.stringify({
          device_id: cfg.device_id || "",
          profile_id: "auto",
          items: collected,
        }),
      }).catch(() => {});
    }
    if (hotCollected.length) {
      const dedup = new Map();
      for (const h of hotCollected) {
        if (!dedup.has(h.post_url)) dedup.set(h.post_url, h);
      }
      await ingestHotThreads(cfg, [...dedup.values()].slice(0, 15));
    }
  } catch (_) {}
}

let _sseStreamAbort = null;
let _sseStreamKey = "";
let _sseConnecting = false;

async function ensureRealtimeCommandStream() {
  if (_sseConnecting) return;
  try {
    const cfg = await getCfg();
    if (!cfg || !cfg.hub_url || !cfg.auth_token) {
      if (_sseStreamAbort) {
        try { _sseStreamAbort.abort(); } catch (_) {}
        _sseStreamAbort = null;
        _sseStreamKey = "";
      }
      return;
    }
    const base = cfg.hub_url.replace(/\/+$/, "");
    const wantKey = `${base}|${cfg.auth_token.slice(-10)}`;
    if (_sseStreamAbort && _sseStreamKey === wantKey) return;

    if (_sseStreamAbort) {
      try { _sseStreamAbort.abort(); } catch (_) {}
      _sseStreamAbort = null;
    }

    _sseConnecting = true;
    const ctrl = new AbortController();
    _sseStreamAbort = ctrl;
    _sseStreamKey = wantKey;

    const resp = await fetch(`${base}/api/events`, {
      method: "GET",
      headers: {
        "Accept": "text/event-stream",
        "Authorization": `Bearer ${cfg.auth_token}`,
      },
      cache: "no-store",
      signal: ctrl.signal,
    });
    _sseConnecting = false;

    if (!resp.ok || !resp.body) {
      _sseStreamAbort = null;
      _sseStreamKey = "";
      return;
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buf = "";

    (async () => {
      try {
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          const frames = buf.split("\n\n");
          buf = frames.pop() || "";
          for (const frame of frames) {
            if (frame.includes("event: ext_command_queued")) {
              // Instant <0.2s command pickup whenever Server/Gemini Web/Dashboard enqueues a command!
              pollRemoteCommands();
            }
            if (
              frame.includes("event: notification_created") ||
              frame.includes("event: posts_updated") ||
              frame.includes("event: hot_threads_updated") ||
              frame.includes("event: threads_comments_updated") ||
              frame.includes("event: fb_comments_updated")
            ) {
              chrome.runtime.sendMessage({ action: "CH_SERVER_LIVE_PING" }).catch(() => {});
            }
          }
        }
      } catch (_) {
      } finally {
        if (_sseStreamAbort === ctrl) {
          _sseStreamAbort = null;
          _sseStreamKey = "";
          // Auto-reconnect SSE after Xeon restart or network blip so commands stay <0.2s instant!
          setTimeout(() => ensureRealtimeCommandStream(), 5000);
        }
      }
    })();
  } catch (_) {
    _sseConnecting = false;
    _sseStreamAbort = null;
    _sseStreamKey = "";
  }
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.ch_v2_config) {
    ensureRealtimeCommandStream();
    pollRemoteCommands();
  }
});

ensureRealtimeCommandStream();

chrome.runtime.onInstalled.addListener(() => {
  ensureAlarms();
  ensureRealtimeCommandStream();
  scheduleSync(2000);
  pollRemoteCommands();
  setTimeout(checkPendingAutoScan, 1500);
});

chrome.runtime.onStartup.addListener(() => {
  ensureAlarms();
  ensureRealtimeCommandStream();
  scheduleSync(2000);
  pollRemoteCommands();
  setTimeout(checkPendingAutoScan, 1500);
});

chrome.alarms.onAlarm.addListener(async alarm => {
  ensureRealtimeCommandStream();
  if (alarm.name === "ch_heartbeat") {
    scanAllTabsAndSync("");
    pollRemoteCommands();
  }
  if (alarm.name === "ch_cmd_poll") {
    pollRemoteCommands();
  }
  if (alarm.name === "ch_threads_radar") {
    passiveThreadsRadarSweep();
  }
  if (alarm.name === "ch_auto_scrape") {
    const cfg = await getCfg();
    if (cfg && cfg.auto_scrape !== false) {
      // Lightweight scrape on open tabs only (default ON, never opens popup tabs automatically)
      scrapeNotificationsAndData(cfg, { open_background: false });
    }
  }
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.status === "complete" && tab?.url) {
    if (/facebook\.com|instagram\.com|threads\.(net|com)|tiktok\.com/i.test(tab.url)) {
      scheduleSync(1500);
      pollRemoteCommands();
    }
  }
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg?.action === "SYNC_ALL_TABS_NOW") {
    scanAllTabsAndSync(msg.lastAction || "").then(res => sendResponse(res));
    return true;
  }
  if (msg?.action === "DEEP_SCAN_CHANNELS") {
    getCfg()
      .then(cfg => deepScanAllChannels(cfg, msg.syncToProfile !== false))
      .then(res => sendResponse(res))
      .catch(err => sendResponse({ ok: false, error: err?.message || String(err) }));
    return true;
  }
  if (msg?.action === "SCRAPE_NOW") {
    getCfg()
      .then(cfg => scrapeNotificationsAndData(cfg, { open_background: msg.openBackground !== false }))
      .then(res => sendResponse(res))
      .catch(err => sendResponse({ ok: false, error: err?.message || String(err) }));
    return true;
  }
  if (msg?.action === "SCRAPE_HOT_FEED_NOW") {
    getCfg()
      .then(cfg => runThreadsHotFeedRadar(cfg || { hub_url: "http://127.0.0.1:8896" }, msg.payload || {}))
      .then(res => sendResponse(res))
      .catch(err => sendResponse({ ok: false, error: err?.message || String(err) }));
    return true;
  }
  if (msg?.action === "OPEN_GEMINI_FOR_THREADS") {
    getCfg()
      .then(cfg => openGeminiForThreadsChannel(cfg, msg.payload || {}))
      .then(res => sendResponse(res))
      .catch(err => sendResponse({ ok: false, error: err?.message || String(err) }));
    return true;
  }
  if (msg?.action === "OPEN_GEMINI_QUICKSTART") {
    getCfg()
      .then(cfg => openGeminiQuickStart(cfg, msg.payload || {}))
      .then(res => sendResponse(res))
      .catch(err => sendResponse({ ok: false, error: err?.message || String(err) }));
    return true;
  }
  if (msg?.action === "GET_GEMINI_GEM_URL") {
    chrome.storage.local.get("ch_gemini_gem_url").then(s => sendResponse({ ok: true, url: s.ch_gemini_gem_url || "" }));
    return true;
  }
  if (msg?.action === "SAVE_GEMINI_GEM_URL") {
    const cleanUrl = String(msg.url || "").trim();
    chrome.storage.local.set({ ch_gemini_gem_url: cleanUrl }).then(() => sendResponse({ ok: true, url: cleanUrl }));
    return true;
  }
  if (msg?.action === "GEMINI_TO_THREADS_NOW") {
    getCfg()
      .then(cfg => publishFromGeminiToThreads(cfg || { hub_url: "http://127.0.0.1:8896", auth_token: "" }, msg.payload || {}))
      .then(res => sendResponse(res))
      .catch(err => sendResponse({ ok: false, error: err?.message || String(err) }));
    return true;
  }
  if (msg?.action === "QUICK_INJECT_NEXT_POST") {
    (async () => {
      const cfg = (await getCfg()) || { hub_url: "http://127.0.0.1:8896", auth_token: "" };
      const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
      if (!tab) return { ok: false, error: "Chưa có tab đang mở." };
      const u = tab.url || "";
      let plat = "";
      if (u.includes("threads.com") || u.includes("threads.net")) plat = "threads";
      else if (u.includes("facebook.com")) plat = "fb";
      else if (u.includes("instagram.com")) plat = "ig";
      else if (u.includes("tiktok.com")) plat = "tiktok";
      if (!plat) return { ok: false, error: "Hãy mở tab Threads / FB / TikTok / IG trước khi bấm Đổ bài." };

      // Fetch posts from Server first, fallback to Local Shadow DB (:8897) when offline!
      const base = (cfg.hub_url || "http://127.0.0.1:8896").replace(/\/+$/, "");
      let posts = [];
      let profiles = [];
      try {
        const r = await fetch(`${base}/api/state`, {
          headers: cfg.auth_token ? { Authorization: `Bearer ${cfg.auth_token}` } : {},
          signal: AbortSignal.timeout ? AbortSignal.timeout(5000) : undefined,
        });
        if (r.ok) {
          const st = await r.json();
          posts = st.all_posts || [];
          profiles = st.profiles || [];
        }
      } catch (_) {}
      if (!posts.length) {
        try {
          const lr = await fetch("http://127.0.0.1:8897/_local/hub/state", { cache: "no-store" });
          if (lr.ok) {
            const lst = await lr.json();
            posts = lst.all_posts || lst.posts || [];
            profiles = lst.profiles || [];
          }
        } catch (_) {}
      }

      const candidates = posts.filter(p => (p.platform || "") === plat && (p.status === "approved" || p.status === "scheduled" || p.status === "draft"));
      candidates.sort((a, b) => {
        const prio = { approved: 0, scheduled: 1, draft: 2 };
        return (prio[a.status] ?? 9) - (prio[b.status] ?? 9);
      });
      const post = candidates[0];
      if (!post) return { ok: false, error: `Chưa có bài ${plat.toUpperCase()} chờ đăng trong Content Hub.` };

      const prof = profiles.find(pr => pr.id === post.profile_id);
      const ch = (prof?.channels || []).find(c => c.id === post.channel_id);
      const media_files = (post.media || []).map(m => {
        const rawUrl = m.url || (m.path ? `/api/image?path=${encodeURIComponent(m.path)}` : "");
        const remoteUrl = rawUrl ? (rawUrl.startsWith("http") ? rawUrl : (base + rawUrl)) : "";
        const localEagleUrl = m.eagle_id ? `http://127.0.0.1:8897/_local/eagle/file?id=${encodeURIComponent(m.eagle_id)}` : "";
        return {
          url: remoteUrl,
          local_eagle_url: localEagleUrl,
          eagle_id: m.eagle_id || "",
          type: m.type || "image",
          filename: m.filename || (m.type === "video" ? "video.mp4" : "media.jpg"),
        };
      });
      if (!media_files.length && (post.eagle_id || post.image_path)) {
        media_files.push({
          url: post.image_path ? `${base}/api/image?path=${encodeURIComponent(post.image_path)}` : "",
          local_eagle_url: post.eagle_id ? `http://127.0.0.1:8897/_local/eagle/file?id=${encodeURIComponent(post.eagle_id)}` : "",
          eagle_id: post.eagle_id || "",
          filename: "photo.jpg",
        });
      }

      const res = await sendTabMessage(tab.id, {
        action: "INJECT_POST",
        payload: {
          caption: post.caption || "",
          media_files,
          platform_meta: post.platform_meta || {},
          channel_name: ch?.name || "",
          auto_submit: false,
          auth_token: cfg.auth_token || "",
        },
      });
      return { ok: true, post_id: post.id, title: post.title || (post.caption || "").slice(0, 45), result: res };
    })()
      .then(res => sendResponse(res))
      .catch(err => sendResponse({ ok: false, error: err?.message || String(err) }));
    return true;
  }
  if (msg?.action === "QUICK_APPLY_DRAFTED_REPLY") {
    (async () => {
      const cfg = await getCfg();
      if (!cfg?.hub_url || !cfg?.auth_token) return { ok: false, error: "Cần đăng nhập Server để lấy Reply Gemini đã soạn." };
      const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
      if (!tab?.url || !/threads\.(com|net)\/@[^/]+\/post\//i.test(tab.url)) {
        return { ok: false, error: "Hãy mở 1 bài viết Threads cụ thể trước khi bấm Dán Reply." };
      }
      const cleanUrl = tab.url.split("?")[0].replace(/\/+$/, "");
      const base = cfg.hub_url.replace(/\/+$/, "");
      const r = await fetch(`${base}/api/threads/hot-feed?limit=100`, {
        headers: { Authorization: `Bearer ${cfg.auth_token}` },
      });
      if (!r.ok) return { ok: false, error: `Lỗi đọc Hot Feed (${r.status})` };
      const data = await r.json();
      const hit = (data.items || []).find(it => (it.post_url || "").split("?")[0].replace(/\/+$/, "") === cleanUrl && (it.drafted_reply || "").trim());
      if (!hit) return { ok: false, error: "Chưa thấy câu trả lời Gemini soạn sẵn cho bài Threads này." };

      const res = await sendTabMessage(tab.id, {
        action: "REPLY_COMMENT",
        payload: { reply_text: hit.drafted_reply, auto_submit: false },
      });
      return { ok: true, author: hit.author_handle, result: res };
    })()
      .then(res => sendResponse(res))
      .catch(err => sendResponse({ ok: false, error: err?.message || String(err) }));
    return true;
  }
  if (msg?.action === "SWITCH_CHANNEL") {
    switchOrOpenUrl(msg.url, msg.matchPrefix)
      .then(res => sendResponse({ ok: true, ...res }))
      .catch(err => sendResponse({ ok: false, error: err?.message || String(err) }));
    return true;
  }
  if (msg?.action === "GET_REMOTE_SELECTORS") {
    fetch("http://127.0.0.1:8897/_local/hub/selectors", { cache: "no-store" })
      .then(r => (r.ok ? r.json() : {}))
      .then(data => sendResponse(data))
      .catch(() => sendResponse({}));
    return true;
  }
  if (msg?.action === "BG_SLEEP") {
    const ms = Math.min(Math.max(Number(msg.ms) || 100, 10), 15000);
    setTimeout(() => sendResponse({ ok: true }), ms);
    return true;
  }
  if (msg?.action === "FETCH_MEDIA_BLOB") {
    (async () => {
      const mf = msg.mf || {};
      const authToken = msg.authToken || "";
      const timeoutMs = Math.min(Math.max(Number(msg.timeoutMs) || 45000, 10000), 90000);
      const fetchOpts = authToken ? { headers: { Authorization: `Bearer ${authToken}` } } : {};
      let resp = null;
      let lastErr = "";
      if (mf.local_eagle_url) {
        try {
          const locResp = await fetch(mf.local_eagle_url, {
            signal: AbortSignal.timeout ? AbortSignal.timeout(timeoutMs) : undefined,
          });
          if (locResp && locResp.ok) resp = locResp;
          else lastErr = `local_eagle HTTP ${locResp?.status}`;
        } catch (e) {
          lastErr = String(e?.message || e);
        }
      }
      if (!resp && mf.url) {
        try {
          const isGoogleMedia = /googleusercontent\.com|gemini\.google\.com|gstatic\.com/i.test(mf.url);
          const remResp = await fetch(mf.url, {
            ...(isGoogleMedia ? { credentials: "include" } : fetchOpts),
            signal: AbortSignal.timeout ? AbortSignal.timeout(timeoutMs) : undefined,
          });
          if (remResp && remResp.ok) resp = remResp;
          else lastErr = `remote HTTP ${remResp?.status}`;
        } catch (e) {
          lastErr = String(e?.message || e);
        }
      }
      if (!resp) {
        return { ok: false, error: lastErr || `Không tải được media (${mf.filename || mf.eagle_id || "file"})` };
      }
      const buf = await resp.arrayBuffer();
      const bytes = new Uint8Array(buf);
      if (bytes.length > 42 * 1024 * 1024) {
        const mb = (bytes.length / (1024 * 1024)).toFixed(1);
        return { ok: false, error: `Video ${mb}MB quá nặng để bơm qua Chrome Service Worker (khuyến nghị <35MB hoặc kéo trực tiếp file từ Finder vào ô đăng Threads).` };
      }
      let bin = "";
      const CHUNK = 0x8000;
      for (let i = 0; i < bytes.length; i += CHUNK) {
        bin += String.fromCharCode.apply(null, bytes.subarray(i, i + CHUNK));
      }
      const mime = resp.headers.get("content-type") || "";
      return { ok: true, base64: btoa(bin), mime, size: bytes.length };
    })()
      .then(res => sendResponse(res))
      .catch(err => sendResponse({ ok: false, error: err?.message || String(err) }));
    return true;
  }
  if (msg?.action === "REPORT_DOM_DRIFT") {
    getCfg().then(cfg => {
      fetch("http://127.0.0.1:8897/_local/hub/dom-drift", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          platform: msg.platform || "",
          action: msg.failedAction || "",
          missing_key: msg.missingKey || "",
          url: msg.url || "",
          snapshot: msg.snapshot || {},
          auth_token: cfg?.auth_token || "",
        }),
      }).catch(() => {});
    });
    sendResponse({ ok: true });
    return true;
  }
});
