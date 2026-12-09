// Content Hub v3 — Shared Driver Helpers (window.CHCommon)
(function () {
  const GENERIC_NAMES = new Set([
    "facebook", "instagram", "threads", "tiktok", "home", "trang chủ",
    "tiktok - make your day", "log in", "login", "đăng nhập", "meta business suite",
    "tiktok studio", "explore", "reels", "direct", "notifications", "thông báo"
  ]);

  function isGenericName(name) {
    const clean = String(name || "").replace(/^\(\d+\)\s*/, "").trim().toLowerCase();
    if (!clean || clean.length < 2) return true;
    if (GENERIC_NAMES.has(clean)) return true;
    if (/^tiktok\s*-\s*make your day/i.test(clean)) return true;
    if (/^(home|trang chủ)\b/i.test(clean)) return true;
    return false;
  }

  function detectPlatform(hostname) {
    const host = (hostname || window.location.hostname || "").toLowerCase();
    if (host.includes("facebook.com")) return "fb";
    if (host.includes("instagram.com")) return "ig";
    if (host.includes("threads.net") || host.includes("threads.com")) return "threads";
    if (host.includes("tiktok.com")) return "tiktok";
    return "";
  }

  function detectAuthState() {
    const url = window.location.href.toLowerCase();
    const bodyText = (document.body?.innerText || "").slice(0, 1400).toLowerCase();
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

  function parseTitleBadgeCount() {
    const m = (document.title || "").match(/^\((\d+)\)/);
    return m ? Number(m[1]) : 0;
  }

  function parseHumanCount(raw) {
    const s = String(raw || "").trim().toUpperCase().replace(/\s+/g, "");
    if (!s) return 0;
    let mult = 1;
    let core = s;
    if (core.endsWith("K")) {
      mult = 1000;
      core = core.slice(0, -1);
    } else if (core.endsWith("M") || core.endsWith("TR")) {
      mult = 1000000;
      core = core.replace(/(M|TR)$/i, "");
    } else if (core.endsWith("B")) {
      mult = 1000000000;
      core = core.slice(0, -1);
    }
    core = core.replace(/,(?=\d{3}\b)/g, "").replace(/\.(?=\d{3}\b)/g, "").replace(",", ".");
    const m = core.match(/\d+(?:\.\d+)?/);
    if (!m) return 0;
    return Math.max(0, Math.round(parseFloat(m[0]) * mult));
  }

  function waitMs(ms) {
    return new Promise(r => setTimeout(r, ms));
  }

  function clickButtonByText(needles, root = document) {
    const list = (Array.isArray(needles) ? needles : [needles]).map(s => s.toLowerCase().trim());
    const candidates = [...root.querySelectorAll('button, div[role="button"], a[role="button"], span[role="button"], a')];
    const getTxt = (c) => (c.innerText || c.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim().toLowerCase();
    // Pass 1: exact match first (prevents "Post" from matching "Ghost posts" or "Repost")
    for (const needle of list) {
      const el = candidates.find(c => getTxt(c) === needle);
      if (el) {
        el.scrollIntoView({ behavior: "smooth", block: "center" });
        el.focus();
        el.click();
        return el;
      }
    }
    // Pass 2: substring fallback
    for (const needle of list) {
      const el = candidates.find(c => getTxt(c).includes(needle));
      if (el) {
        el.scrollIntoView({ behavior: "smooth", block: "center" });
        el.focus();
        el.click();
        return el;
      }
    }
    return null;
  }

  async function injectMediaFiles(filesToLoad, authToken, customSelector) {
    const notes = [];
    if (!Array.isArray(filesToLoad) || !filesToLoad.length) return notes;
    try {
      const dt = new DataTransfer();
      let loadedCount = 0;
      const fetchOpts = authToken ? { headers: { Authorization: `Bearer ${authToken}` } } : {};
      for (const mf of filesToLoad) {
        let resp = null;
        // Local-first Eagle SSD load (zero LAN bandwidth for heavy MP4/MOV videos!)
        if (mf.local_eagle_url) {
          try {
            const locResp = await fetch(mf.local_eagle_url);
            if (locResp && locResp.ok) resp = locResp;
          } catch (_) {}
        }
        if (!resp) {
          if (!mf.url) throw new Error(`Không tìm thấy file Eagle cục bộ (${mf.filename || mf.eagle_id || "media"}) trên máy này`);
          resp = await fetch(mf.url, fetchOpts);
        }
        if (!resp.ok) throw new Error(`Không tải được media (${resp.status})`);
        const blob = await resp.blob();
        const fname = mf.filename || (mf.type === "video" ? "video.mp4" : "media.jpg");
        const ext = (fname.split(".").pop() || "").toLowerCase();
        const fallbackMime = ext === "mp4" ? "video/mp4" : (ext === "mov" ? "video/quicktime" : (ext === "webm" ? "video/webm" : "image/jpeg"));
        dt.items.add(new File([blob], fname, { type: blob.type || fallbackMime }));
        loadedCount++;
      }
      const fileInput = (customSelector && document.querySelector(customSelector))
        || document.querySelector('input[type="file"]');
      if (fileInput && loadedCount > 0) {
        fileInput.files = dt.files;
        fileInput.dispatchEvent(new Event("change", { bubbles: true }));
        fileInput.dispatchEvent(new Event("input", { bubbles: true }));
        notes.push(`✓ Đã nạp ${loadedCount} file media.`);
      } else {
        reportDomDrift(detectPlatform(), "inject_media", customSelector || 'input[type="file"]');
        notes.push("⚠ Chưa thấy ô tải file — đã gửi cảnh báo DOM_DRIFT về Server.");
      }
    } catch (e) {
      notes.push("⚠ Lỗi nạp media: " + e.message);
    }
    return notes;
  }

  async function injectCaptionText(caption, selectors) {
    const notes = [];
    if (!caption) return notes;
    await waitMs(400);
    const list = selectors || [
      'div[role="textbox"][contenteditable="true"]',
      'div[contenteditable="true"]',
      "textarea",
    ];
    let box = null;
    for (const sel of list) {
      box = document.querySelector(sel);
      if (box) break;
    }
    if (box) {
      box.focus();
      const ok = document.execCommand("insertText", false, caption);
      if (!ok) {
        if (box.tagName === "TEXTAREA" || box.tagName === "INPUT") box.value = caption;
        else box.textContent = caption;
        box.dispatchEvent(new Event("input", { bubbles: true }));
        box.dispatchEvent(new Event("change", { bubbles: true }));
      }
      notes.push("✓ Đã điền caption.");
    } else {
      reportDomDrift(detectPlatform(), "inject_caption", (list || []).join(" | ").slice(0, 120));
      try {
        await navigator.clipboard.writeText(caption);
        notes.push("⚠ Chưa thấy ô chữ (đã báo DOM_DRIFT về Server) → đã copy caption vào Clipboard.");
      } catch (_) {
        notes.push("⚠ Chưa tìm thấy ô nhập caption (đã báo DOM_DRIFT).");
      }
    }
    return notes;
  }

  let _cachedSelectors = null;
  let _selectorsFetchedAt = 0;

  async function getSelectors(plat) {
    const now = Date.now();
    if (!_cachedSelectors || now - _selectorsFetchedAt > 60000) {
      try {
        const res = await new Promise(resolve => {
          chrome.runtime.sendMessage({ action: "GET_REMOTE_SELECTORS" }, r => resolve(r || null));
        });
        if (res && typeof res === "object") {
          _cachedSelectors = res;
          _selectorsFetchedAt = now;
        }
      } catch (_) {}
    }
    return (_cachedSelectors && _cachedSelectors[plat]) || {};
  }

  function captureDomSnapshot() {
    const buttons = [...document.querySelectorAll('button, div[role="button"], a[role="button"]')]
      .map(el => (el.innerText || el.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim())
      .filter(t => t && t.length <= 60)
      .slice(0, 25);
    const inputs = [...document.querySelectorAll('input:not([type="hidden"]), textarea, div[role="textbox"][contenteditable="true"], div[contenteditable="true"]')]
      .map(el => ({
        tag: el.tagName.toLowerCase(),
        role: el.getAttribute("role") || "",
        aria: el.getAttribute("aria-label") || el.getAttribute("placeholder") || el.getAttribute("aria-placeholder") || "",
        cls: (el.className || "").toString().slice(0, 60),
      }))
      .slice(0, 15);
    return {
      title: document.title,
      url: window.location.href,
      buttons: Array.from(new Set(buttons)),
      inputs,
    };
  }

  function reportDomDrift(platform, action, missingKey) {
    try {
      chrome.runtime.sendMessage({
        action: "REPORT_DOM_DRIFT",
        platform: platform || detectPlatform(),
        failedAction: action,
        missingKey,
        url: window.location.href,
        snapshot: captureDomSnapshot(),
      });
    } catch (_) {}
  }

  window.CHCommon = {
    isGenericName,
    detectPlatform,
    detectAuthState,
    parseTitleBadgeCount,
    parseHumanCount,
    waitMs,
    clickButtonByText,
    injectMediaFiles,
    injectCaptionText,
    getSelectors,
    captureDomSnapshot,
    reportDomDrift,
  };
  window.CHDrivers = window.CHDrivers || {};
})();
