// Content Hub v2 — Content Script running inside Facebook, Instagram, Threads, and TikTok
console.log("[ContentHub v2] Ready on:", window.location.href);

function detectPlatform() {
  const host = window.location.hostname;
  if (host.includes("facebook.com")) return "fb";
  if (host.includes("instagram.com")) return "ig";
  if (host.includes("threads.net") || host.includes("threads.com")) return "threads";
  if (host.includes("tiktok.com")) return "tiktok";
  return "";
}

function detectAuthState() {
  const url = window.location.href.toLowerCase();
  const bodyText = (document.body?.innerText || "").slice(0, 1200).toLowerCase();
  if (url.includes("/checkpoint") || bodyText.includes("checkpoint") || bodyText.includes("confirm your identity")) {
    return "checkpoint";
  }
  if (
    url.includes("/login") ||
    url.includes("/accounts/login") ||
    (document.querySelector('input[type="password"]') && !document.querySelector('div[role="textbox"]'))
  ) {
    return "login_required";
  }
  return "ok";
}

function detectAccountName(plat) {
  const title = (document.title || "").trim();
  if (plat === "fb") {
    const clean = title.replace(/\(\d+\)\s*/, "").replace(/\s*\|\s*Facebook.*$/i, "").replace(/Meta Business Suite.*$/i, "").trim();
    if (clean && clean.toLowerCase() !== "facebook") return clean;
    const ariaProfile = document.querySelector('a[aria-label*="Trang cá nhân"], a[aria-label*="Profile"], [data-pagelet="ProfileTile"] span');
    return (ariaProfile?.textContent || "").trim();
  }
  if (plat === "ig") {
    const m = window.location.pathname.match(/^\/([a-zA-Z0-9._]+)\/?$/);
    if (m && !["explore", "reels", "direct", "accounts"].includes(m[1])) return "@" + m[1];
    return title.replace(/•\s*Instagram.*$/i, "").trim();
  }
  if (plat === "threads") {
    const m = window.location.pathname.match(/^\/(@[a-zA-Z0-9._]+)/);
    if (m) return m[1];
    return title.replace(/•\s*Threads.*$/i, "").trim();
  }
  if (plat === "tiktok") {
    const m = window.location.pathname.match(/^\/(@[a-zA-Z0-9._]+)/);
    if (m) return m[1];
    return title.replace(/\s*\|\s*TikTok.*$/i, "").trim();
  }
  return "";
}

function insertTextIntoElement(el, text) {
  if (!el) return false;
  el.focus();
  const ok = document.execCommand("insertText", false, text);
  if (!ok) {
    if (el.tagName === "TEXTAREA" || el.tagName === "INPUT") el.value = text;
    else el.textContent = text;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }
  return true;
}

function findClickableElement(selector, buttonText) {
  if (selector) {
    const bySel = document.querySelector(selector);
    if (bySel) return bySel;
  }
  if (!buttonText) return null;
  const candidatesList = Array.isArray(buttonText) ? buttonText : [buttonText];
  const els = [...document.querySelectorAll('button, div[role="button"], a[role="button"], span[role="button"], [role="menuitem"], a')];
  for (const rawNeedle of candidatesList) {
    const needle = String(rawNeedle || "").toLowerCase().trim();
    if (!needle) continue;
    const hit = els.find(c => {
      const t = (c.innerText || c.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim().toLowerCase();
      return t && (t === needle || t.includes(needle));
    });
    if (hit) return hit;
  }
  return null;
}

function parseHumanCount(raw) {
  const s = String(raw || "").trim().toUpperCase().replace(/\s+/g, "");
  if (!s) return 0;
  let mult = 1;
  let core = s;
  if (core.endsWith("K") || core.endsWith("N")) {
    mult = core.endsWith("K") ? 1000 : 1;
    if (core.endsWith("K")) core = core.slice(0, -1);
  } else if (core.endsWith("M") || core.endsWith("TR")) {
    mult = 1000000;
    core = core.replace(/(M|TR)$/i, "");
  } else if (core.endsWith("B")) {
    mult = 1000000000;
    core = core.slice(0, -1);
  }
  core = core.replace(/,(?=\d{3}\b)/g, "").replace(",", ".");
  const m = core.match(/\d+(?:\.\d+)?/);
  if (!m) return 0;
  return Math.max(0, Math.round(parseFloat(m[0]) * mult));
}

function buildPageSnapshot(maxChars = 3500) {
  const plat = detectPlatform();
  const capped = Math.min(Number(maxChars) || 3500, 8000);
  const buttons = [...document.querySelectorAll('button, div[role="button"], a[role="button"]')]
    .map(el => (el.innerText || el.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim())
    .filter(t => t && t.length <= 60)
    .slice(0, 35);
  const inputs = [...document.querySelectorAll('input:not([type="hidden"]), textarea, div[role="textbox"][contenteditable="true"]')]
    .map(el => ({
      tag: el.tagName.toLowerCase(),
      placeholder: el.getAttribute("placeholder") || el.getAttribute("aria-label") || el.getAttribute("aria-placeholder") || "",
    }))
    .slice(0, 15);
  return {
    platform: plat,
    url: window.location.href,
    title: document.title,
    auth_state: detectAuthState(),
    account_name: detectAccountName(plat),
    text_preview: (document.body?.innerText || "").replace(/\s+/g, " ").trim().slice(0, capped),
    buttons: Array.from(new Set(buttons)),
    inputs,
  };
}

function deepScanChannelsDOM() {
  const plat = detectPlatform();
  const accName = detectAccountName(plat);
  const authState = detectAuthState();
  const channels = [];
  const seen = new Set();

  const addChannel = (ch) => {
    const key = `${ch.platform}|${(ch.asset_id || "").toLowerCase()}|${(ch.name || "").toLowerCase()}`;
    if (!ch.name || seen.has(key)) return;
    seen.add(key);
    channels.push(ch);
  };

  if (accName) {
    const assetMatch = window.location.href.match(/[?&]asset_id=(\d+)/);
    addChannel({
      platform: plat,
      name: accName,
      asset_id: assetMatch ? assetMatch[1] : "",
      url: window.location.href,
      source: "active_tab",
    });
  }

  for (const a of document.querySelectorAll("a[href]")) {
    const href = a.href || "";
    const text = (a.innerText || a.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim();
    if (!text || text.length > 80) continue;
    if (plat === "fb") {
      const m = href.match(/[?&](?:asset_id|profile_id)=(\d+)/);
      if (m) {
        addChannel({ platform: "fb", name: text, asset_id: m[1], url: href, source: "dom_link" });
      }
    } else if (plat === "threads" || plat === "tiktok" || plat === "ig") {
      const m = href.match(/\/(@[a-zA-Z0-9._]+)/);
      if (m && m[1].length > 2) {
        addChannel({ platform: plat, name: m[1], asset_id: m[1], url: href, source: "dom_link" });
      }
    }
  }

  return {
    platform: plat,
    url: window.location.href,
    auth_state: authState,
    account_name: accName,
    channels,
  };
}

function scrapeNotificationsDOM() {
  const plat = detectPlatform();
  let unreadNotifs = 0;
  let unreadMsgs = 0;
  const items = [];
  const seenText = new Set();

  const badgeEls = [...document.querySelectorAll('[aria-label], [role="navigation"] a, [role="banner"] [role="button"]')];
  for (const el of badgeEls) {
    const label = (el.getAttribute("aria-label") || el.innerText || "").replace(/\s+/g, " ").trim();
    if (!label || label.length > 90) continue;
    const lower = label.toLowerCase();
    const numMatch = label.match(/\b(\d+)\b/);
    const num = numMatch ? parseInt(numMatch[1], 10) : 0;
    if (num > 0 && /(notification|thông báo|hoạt động|activity)/i.test(lower)) {
      unreadNotifs = Math.max(unreadNotifs, num);
    } else if (num > 0 && /(messenger|message|tin nhắn|inbox|hộp thư|direct|chat)/i.test(lower)) {
      unreadMsgs = Math.max(unreadMsgs, num);
    }
  }

  const titleBadge = (document.title || "").match(/^\((\d+)\)/);
  if (titleBadge && unreadNotifs === 0 && unreadMsgs === 0) {
    unreadNotifs = parseInt(titleBadge[1], 10) || 0;
  }

  const notifRows = [...document.querySelectorAll('[role="row"], [role="listitem"], [aria-label*="thông báo"], [aria-label*="notification"]')];
  for (const r of notifRows) {
    const txt = (r.innerText || "").replace(/\s+/g, " ").trim();
    if (txt && txt.length >= 12 && txt.length <= 220 && !seenText.has(txt)) {
      seenText.add(txt);
      items.push(txt);
      if (items.length >= 10) break;
    }
  }

  return {
    platform: plat,
    url: window.location.href,
    auth_state: detectAuthState(),
    account_name: detectAccountName(plat),
    unread_notifications: unreadNotifs,
    unread_messages: unreadMsgs,
    items,
  };
}

function scrapeChannelDataDOM() {
  const plat = detectPlatform();
  const bodyText = (document.body?.innerText || "").replace(/\s+/g, " ");
  const extractByPatterns = (patterns) => {
    for (const re of patterns) {
      const m = bodyText.match(re);
      if (m && m[1]) {
        const val = parseHumanCount(m[1]);
        if (val > 0) return val;
      }
    }
    return 0;
  };

  const followers = extractByPatterns([
    /([\d.,]+\s*[KMBkmb]?)\s*(?:followers|người theo dõi|theo dõi|fans)/i,
    /(?:followers|người theo dõi)\s*:?\s*([\d.,]+\s*[KMBkmb]?)/i,
  ]);
  const views = extractByPatterns([
    /([\d.,]+\s*[KMBkmb]?)\s*(?:views|lượt xem|reach|tiếp cận|impressions|lượt hiển thị)/i,
    /(?:views|lượt xem|reach|số người tiếp cận)\s*:?\s*([\d.,]+\s*[KMBkmb]?)/i,
  ]);
  const likes = extractByPatterns([
    /([\d.,]+\s*[KMBkmb]?)\s*(?:likes|lượt thích|thích)/i,
    /(?:likes|lượt thích)\s*:?\s*([\d.,]+\s*[KMBkmb]?)/i,
  ]);

  const scan = deepScanChannelsDOM();
  return {
    platform: plat,
    url: window.location.href,
    auth_state: scan.auth_state,
    account_name: scan.account_name,
    followers,
    views,
    likes,
    pages_count: scan.channels.length || (scan.account_name ? 1 : 0),
    pages: scan.channels,
  };
}

async function handleSwitchChannelDOM(payload = {}) {
  const plat = detectPlatform();
  const notes = [];
  let switched = false;

  if (payload.channel_name || payload.asset_id) {
    const target = payload.channel_name || payload.asset_id;
    const item = findClickableElement(payload.selector, [target]);
    if (item) {
      item.scrollIntoView({ behavior: "smooth", block: "center" });
      item.click();
      switched = true;
      notes.push(`✓ Đã chọn kênh '${target}'.`);
      await new Promise(r => setTimeout(r, 800));
    } else {
      notes.push(`⚠ Không thấy nút chuyển kênh '${target}' trên DOM hiện tại.`);
    }
  }

  let composerOpened = false;
  if (payload.composer) {
    const composerLabels = {
      fb: ["Tạo bài viết", "Bạn đang nghĩ gì", "Create post", "Write something", "Tạo"],
      threads: ["Bắt đầu thread", "New thread", "Có gì mới", "Tạo", "Post"],
      ig: ["Tạo", "Create", "New post", "Bài viết mới"],
      tiktok: ["Tải lên", "Upload", "Chọn tệp", "Select file"],
    };
    const btn = findClickableElement(payload.composer_selector, composerLabels[plat] || ["Tạo bài viết", "Create", "Tạo"]);
    if (btn) {
      btn.scrollIntoView({ behavior: "smooth", block: "center" });
      btn.click();
      composerOpened = true;
      notes.push("✓ Đã bấm mở khung soạn bài.");
      await new Promise(r => setTimeout(r, 700));
    } else {
      notes.push("⚠ Không tìm thấy nút mở khung soạn bài.");
    }
  }

  return {
    ok: true,
    platform: plat,
    url: window.location.href,
    account_name: detectAccountName(plat),
    switched,
    composer_opened: composerOpened,
    notes,
  };
}

async function handleRunPlatformScript(payload = {}) {
  const plat = detectPlatform();
  const notes = [];
  const steps = Array.isArray(payload.steps) ? payload.steps : [];
  let stepsCompleted = 0;

  if (payload.open_composer) {
    const sw = await handleSwitchChannelDOM({ composer: true, channel_name: payload.channel_name, asset_id: payload.asset_id });
    notes.push(...sw.notes);
  }

  for (const step of steps) {
    if (!step || typeof step !== "object") continue;
    const stType = String(step.type || step.action || "").toLowerCase();
    if (stType === "wait") {
      await new Promise(r => setTimeout(r, Math.min(Math.max(Number(step.ms) || 500, 100), 10000)));
      stepsCompleted++;
    } else if (stType === "open_composer" || stType === "switch_channel") {
      const sw = await handleSwitchChannelDOM({ ...step, composer: stType === "open_composer" || !!step.composer });
      notes.push(...sw.notes);
      stepsCompleted++;
    } else if (stType === "click" || stType === "click_or_type") {
      const el = findClickableElement(step.selector, step.button_text);
      if (!el) throw new Error(`Bước ${stepsCompleted + 1}: không tìm thấy ${step.selector || step.button_text}`);
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      el.click();
      if (typeof step.text === "string" && step.text.length > 0) insertTextIntoElement(el, step.text);
      notes.push(`✓ ${stType}: ${step.button_text || step.selector}`);
      stepsCompleted++;
    } else if (stType === "inject_post") {
      const inj = await handleInjectPost({
        caption: step.caption ?? payload.caption,
        media_files: step.media_files ?? payload.media_files,
        auth_token: payload.auth_token,
      });
      notes.push(...(inj.notes || []));
      stepsCompleted++;
    }
  }

  if (!steps.length && (payload.caption || (Array.isArray(payload.media_files) && payload.media_files.length))) {
    const inj = await handleInjectPost({
      caption: payload.caption || "",
      media_files: payload.media_files || [],
      auth_token: payload.auth_token,
    });
    notes.push(...(inj.notes || []));
    stepsCompleted++;
  }

  return {
    ok: true,
    platform: plat,
    url: window.location.href,
    auth_state: detectAuthState(),
    account_name: detectAccountName(plat),
    steps_completed: stepsCompleted,
    notes,
  };
}

chrome.runtime.onMessage.addListener((req, sender, sendResponse) => {
  if (req.action === "PING") {
    const plat = detectPlatform();
    sendResponse({
      platform: plat,
      url: window.location.href,
      title: document.title,
      auth_state: detectAuthState(),
      account_name: detectAccountName(plat),
    });
    return true;
  }

  if (req.action === "INJECT_POST") {
    handleInjectPost(req.payload)
      .then(res => sendResponse(res))
      .catch(err => sendResponse({ success: false, error: err.message }));
    return true;
  }

  if (req.action === "READ_PAGE") {
    sendResponse(buildPageSnapshot(req.payload?.max_chars));
    return true;
  }

  if (req.action === "CLICK_OR_TYPE") {
    const { selector, button_text, text } = req.payload || {};
    const el = findClickableElement(selector, button_text);
    if (!el) {
      sendResponse({ ok: false, error: `Không tìm thấy phần tử (${selector || button_text || "trống"})` });
      return true;
    }
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    el.focus();
    el.click();
    if (typeof text === "string" && text.length > 0) insertTextIntoElement(el, text);
    sendResponse({ ok: true, matched: (el.innerText || el.getAttribute("aria-label") || el.tagName).slice(0, 80) });
    return true;
  }

  if (req.action === "SWITCH_CHANNEL") {
    handleSwitchChannelDOM(req.payload)
      .then(res => sendResponse(res))
      .catch(err => sendResponse({ ok: false, error: err.message }));
    return true;
  }

  if (req.action === "DEEP_SCAN_CHANNELS") {
    sendResponse(deepScanChannelsDOM());
    return true;
  }

  if (req.action === "SCRAPE_NOTIFICATIONS") {
    sendResponse(scrapeNotificationsDOM());
    return true;
  }

  if (req.action === "SCRAPE_CHANNEL_DATA") {
    sendResponse(scrapeChannelDataDOM());
    return true;
  }

  if (req.action === "RUN_PLATFORM_SCRIPT") {
    handleRunPlatformScript(req.payload)
      .then(res => sendResponse(res))
      .catch(err => sendResponse({ ok: false, error: err.message }));
    return true;
  }
});

async function handleInjectPost({ caption, media_files, image_url, filename, auth_token }) {
  const plat = detectPlatform();
  const notes = [];

  // Normalize media list (supports multi-file Carousel / Video from Server OR single legacy image_url)
  const filesToLoad = Array.isArray(media_files) && media_files.length
    ? media_files
    : (image_url ? [{ url: image_url, filename: filename || "photo.jpg" }] : []);

  if (filesToLoad.length) {
    try {
      const dt = new DataTransfer();
      let loadedCount = 0;
      const fetchOpts = auth_token ? { headers: { Authorization: `Bearer ${auth_token}` } } : {};
      for (const mf of filesToLoad) {
        if (!mf.url) continue;
        const resp = await fetch(mf.url, fetchOpts);
        if (!resp.ok) throw new Error(`Không tải được media (${resp.status})`);
        const blob = await resp.blob();
        const fname = mf.filename || "media.jpg";
        dt.items.add(new File([blob], fname, { type: blob.type || "image/jpeg" }));
        loadedCount++;
      }

      const fileInput = document.querySelector('input[type="file"]');
      if (fileInput && loadedCount > 0) {
        fileInput.files = dt.files;
        fileInput.dispatchEvent(new Event("change", { bubbles: true }));
        fileInput.dispatchEvent(new Event("input", { bubbles: true }));
        notes.push(`✓ Đã nạp ${loadedCount} file media vào ô tải lên.`);
      } else if (!fileInput) {
        notes.push("⚠ Chưa thấy ô tải file trên trang. Hãy bấm mở form tạo bài trước.");
      }
    } catch (e) {
      notes.push("⚠ Lỗi nạp media: " + e.message);
    }
  }

  if (caption) {
    await new Promise(r => setTimeout(r, 500));
    const box = document.querySelector('div[role="textbox"][contenteditable="true"]')
      || document.querySelector('div[contenteditable="true"]')
      || document.querySelector("textarea");
    if (box) {
      insertTextIntoElement(box, caption);
      notes.push("✓ Đã điền caption vào ô soạn thảo.");
    } else {
      try {
        await navigator.clipboard.writeText(caption);
        notes.push("⚠ Chưa thấy ô nhập chữ → đã copy caption vào Clipboard (bấm Ctrl/Cmd+V).");
      } catch (_) {
        notes.push("⚠ Chưa tìm thấy ô nhập nội dung.");
      }
    }
  }

  return { success: true, platform: plat, notes };
}
