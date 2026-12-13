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
    if (host.includes("gemini.google.com")) return "gemini";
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
    const dur = Math.max(0, Number(ms) || 0);
    // Use Extension Service Worker timer in parallel so macOS/Chrome background-window occlusion NEVER clamps setTimeout to 60s!
    if (dur >= 100 && dur <= 12000 && typeof chrome !== "undefined" && chrome.runtime && chrome.runtime.sendMessage) {
      return new Promise(resolve => {
        let done = false;
        const finish = () => {
          if (done) return;
          done = true;
          clearTimeout(localTimer);
          resolve();
        };
        const localTimer = setTimeout(finish, dur);
        try {
          chrome.runtime.sendMessage({ action: "BG_SLEEP", ms: dur }, () => {
            void chrome.runtime.lastError;
            finish();
          });
        } catch (_) {}
      });
    }
    return new Promise(r => setTimeout(r, dur));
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

  async function fetchMediaViaBackground(mf, authToken) {
    const isVid = mf?.type === "video" || /\.(mp4|mov|webm|m4v)(\?|$)/i.test(String(mf?.filename || mf?.url || ""));
    const waitMsLimit = isVid ? 90000 : 28000;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(
        () => reject(new Error(`Quá thời gian tải ${isVid ? "video" : "ảnh"} qua Service Worker (${Math.round(waitMsLimit / 1000)}s)`)),
        waitMsLimit
      );
      try {
        chrome.runtime.sendMessage({ action: "FETCH_MEDIA_BLOB", mf, authToken, timeoutMs: waitMsLimit }, resp => {
          clearTimeout(timer);
          if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
          if (!resp || !resp.ok || !resp.base64) return reject(new Error(resp?.error || "Không tải được media"));
          const raw = atob(resp.base64);
          const arr = new Uint8Array(raw.length);
          for (let i = 0; i < raw.length; i++) arr[i] = raw.charCodeAt(i);
          resolve({ blob: new Blob([arr], { type: resp.mime || "" }), mime: resp.mime || "" });
        });
      } catch (e) {
        clearTimeout(timer);
        reject(e);
      }
    });
  }

  async function injectMediaFiles(filesToLoad, authToken, customSelector, opts = {}) {
    const notes = [];
    if (!Array.isArray(filesToLoad) || !filesToLoad.length) return notes;
    try {
      const dt = new DataTransfer();
      let loadedCount = 0;
      for (const mf of filesToLoad) {
        let blob = null;
        let mime = mf.mime || "";
        if (mf.base64) {
          const raw = atob(mf.base64);
          const arr = new Uint8Array(raw.length);
          for (let i = 0; i < raw.length; i++) arr[i] = raw.charCodeAt(i);
          blob = new Blob([arr], { type: mime || "image/png" });
        } else {
          // Fetch via Extension Service Worker (bypasses Chrome HTTPS->localhost Private Network Access blocks!)
          const fetched = await fetchMediaViaBackground(mf, authToken);
          blob = fetched.blob;
          mime = fetched.mime || mime;
        }
        const fname = mf.filename || (mf.type === "video" ? "video.mp4" : "media.jpg");
        const ext = (fname.split(".").pop() || "").toLowerCase();
        const fallbackMime = ext === "mp4" ? "video/mp4" : (ext === "mov" ? "video/quicktime" : (ext === "webm" ? "video/webm" : (ext === "png" ? "image/png" : "image/jpeg")));
        dt.items.add(new File([blob], fname, { type: mime || blob.type || fallbackMime }));
        loadedCount++;
      }
      const scope = opts.root || document;
      const selector = customSelector || 'input[type="file"]';
      let inputs = [...scope.querySelectorAll(selector)];
      if (!inputs.length && scope !== document) {
        inputs = [...document.querySelectorAll(selector)];
      }
      let fileInput = null;
      if (inputs.length) {
        const idx = typeof opts.inputIndex === "number" ? opts.inputIndex : 0;
        fileInput = idx < 0 ? inputs[inputs.length - 1] : (inputs[idx] || inputs[0]);
      }
      if (fileInput && loadedCount > 0) {
        fileInput.files = dt.files;
        fileInput.dispatchEvent(new Event("change", { bubbles: true }));
        fileInput.dispatchEvent(new Event("input", { bubbles: true }));
        notes.push(`✓ Đã nạp ${loadedCount} file media.`);
      } else {
        reportDomDrift(detectPlatform(), "inject_media", selector);
        notes.push("⚠ Chưa thấy ô tải file — đã gửi cảnh báo DOM_DRIFT về Server.");
      }
    } catch (e) {
      notes.push("⚠ Lỗi nạp media: " + e.message);
    }
    return notes;
  }

  async function waitForMediaReady(root = document, { hasVideo = false, postBtnTexts = ["post", "đăng"], timeoutMs } = {}) {
    const maxMs = Number(timeoutMs) || (hasVideo ? 45000 : 12000);
    const start = Date.now();
    const targets = postBtnTexts.map(t => String(t).toLowerCase().trim());
    await waitMs(hasVideo ? 1500 : 800);
    let checkedOnce = false;
    while (!checkedOnce || Date.now() - start < maxMs) {
      checkedOnce = true;
      const scope = (root && document.contains(root)) ? root : (document.querySelector('div[role="dialog"]') || document);
      const bigPreviewImg = [...scope.querySelectorAll("img")].some(img => {
        const r = img.getBoundingClientRect ? img.getBoundingClientRect() : { width: 0, height: 0 };
        const natOk = Boolean(img.complete && (img.naturalWidth >= 100 || img.naturalHeight >= 100) && !(img.alt || "").toLowerCase().includes("profile picture"));
        return (r.width >= 70 && r.height >= 70) || natOk;
      });
      const hasPreview = bigPreviewImg || Boolean(
        scope.querySelector('video, img[src^="blob:"], img[src^="data:"], div[aria-label="Attachment actions"], div[aria-label*="Remove" i], button[aria-label*="Remove" i], svg[aria-label*="Remove" i], div[aria-label*="Xóa" i]')
      );
      const hasProgress = Boolean(scope.querySelector('[role="progressbar"]'));
      const btns = [...scope.querySelectorAll('div[role="button"], button')];
      const postBtns = btns.filter(b => {
        const txt = (b.innerText || b.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim().toLowerCase();
        return targets.includes(txt);
      });
      const submitBtn = postBtns.length ? postBtns[postBtns.length - 1] : null;
      const submitEnabled = submitBtn
        ? (submitBtn.getAttribute("aria-disabled") !== "true" && !submitBtn.disabled)
        : true;
      if (hasPreview && !hasProgress && submitEnabled) {
        return { ready: true, elapsed_ms: Date.now() - start };
      }
      if (Date.now() - start >= maxMs) break;
      await waitMs(500);
    }
    return { ready: false, elapsed_ms: Date.now() - start, reason: hasVideo ? "video_upload_timeout" : "image_upload_timeout" };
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

  function cssEscapeVal(v) {
    return String(v || "").replace(/\\/g, "\\\\").replace(/"/g, '\\"');
  }

  function isVisibleEl(el) {
    if (!el || typeof el.getBoundingClientRect !== "function") return false;
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return false;
    const st = window.getComputedStyle ? window.getComputedStyle(el) : null;
    if (st && (st.display === "none" || st.visibility === "hidden" || parseFloat(st.opacity) === 0)) return false;
    return true;
  }

  function buildUniqueSelector(el) {
    if (!el || !el.tagName) return "";
    const tag = el.tagName.toLowerCase();
    const inDialog = Boolean(el.closest && el.closest('div[role="dialog"]'));
    const prefix = inDialog ? 'div[role="dialog"] ' : "";
    const testUnique = (sel) => {
      try {
        const list = document.querySelectorAll(sel);
        return list.length === 1 && list[0] === el;
      } catch (_) {
        return false;
      }
    };

    const tid = el.getAttribute("data-testid");
    if (tid) {
      const s = `${prefix}${tag}[data-testid="${cssEscapeVal(tid)}"]`;
      if (testUnique(s)) return s;
    }
    const id = el.id;
    if (id && /^[a-zA-Z][a-zA-Z0-9_-]{2,40}$/.test(id) && !/\d{4,}/.test(id)) {
      const s = `#${id}`;
      if (testUnique(s)) return s;
    }
    const aria = el.getAttribute("aria-label");
    if (aria && aria.length <= 60) {
      const s = `${prefix}${tag}[aria-label="${cssEscapeVal(aria)}"]`;
      if (testUnique(s)) return s;
    }
    const ph = el.getAttribute("placeholder") || el.getAttribute("aria-placeholder");
    if (ph && ph.length <= 60) {
      const attr = el.getAttribute("placeholder") ? "placeholder" : "aria-placeholder";
      const s = `${prefix}${tag}[${attr}="${cssEscapeVal(ph)}"]`;
      if (testUnique(s)) return s;
    }
    const role = el.getAttribute("role");
    if (role && el.getAttribute("contenteditable") === "true") {
      const s = `${prefix}${tag}[role="${cssEscapeVal(role)}"][contenteditable="true"]`;
      if (testUnique(s)) return s;
    }

    // Concise structural path (max 5 levels up, stopping at dialog or body)
    const parts = [];
    let cur = el;
    let depth = 0;
    while (cur && cur.tagName && cur !== document.body && depth < 5) {
      if (cur.getAttribute && cur.getAttribute("role") === "dialog") {
        parts.unshift('div[role="dialog"]');
        break;
      }
      const cTag = cur.tagName.toLowerCase();
      const cRole = cur.getAttribute ? cur.getAttribute("role") : "";
      let seg = cRole ? `${cTag}[role="${cssEscapeVal(cRole)}"]` : cTag;
      if (cur.parentElement) {
        const siblings = [...cur.parentElement.children].filter(ch => ch.tagName === cur.tagName);
        if (siblings.length > 1) {
          seg += `:nth-of-type(${siblings.indexOf(cur) + 1})`;
        }
      }
      parts.unshift(seg);
      const joined = parts.join(" > ");
      if (testUnique(joined)) return joined;
      cur = cur.parentElement;
      depth++;
    }
    const raw = parts.join(" > ");
    return (inDialog && !raw.startsWith('div[role="dialog"]')) ? `div[role="dialog"] ${raw}` : raw;
  }

  function clickElementRobust(el) {
    if (!el) return false;
    try {
      el.scrollIntoView({ behavior: "instant", block: "center" });
    } catch (_) {}
    try {
      el.focus();
    } catch (_) {}
    for (const ev of ["pointerdown", "mousedown", "mouseup", "click"]) {
      el.dispatchEvent(new MouseEvent(ev, { bubbles: true, cancelable: true, view: window }));
    }
    return true;
  }

  function querySelectorWithFallback(selectorOrList, root = document, { last = false } = {}) {
    const list = Array.isArray(selectorOrList) ? selectorOrList : (selectorOrList ? [selectorOrList] : []);
    for (const sel of list) {
      if (!sel || typeof sel !== "string") continue;
      try {
        const found = [...root.querySelectorAll(sel)].filter(
          el => isVisibleEl(el) && el.getAttribute("aria-disabled") !== "true" && !el.disabled
        );
        if (found.length) return last ? found[found.length - 1] : found[0];
      } catch (_) {}
    }
    return null;
  }

  function inspectDom(opts = {}) {
    const dialogOnly = Boolean(opts.dialog_only);
    const limit = Math.min(Math.max(Number(opts.limit) || 70, 5), 150);
    const filterText = String(opts.filter_text || "").trim().toLowerCase();
    const dialogs = [...document.querySelectorAll('div[role="dialog"]')].filter(isVisibleEl);
    let root = document;
    if (opts.scope_selector) {
      root = document.querySelector(opts.scope_selector) || document;
    } else if (dialogOnly && dialogs.length) {
      root = dialogs[dialogs.length - 1];
    }

    const q = 'button, div[role="button"], a[role="button"], span[role="button"], input:not([type="hidden"]), textarea, div[role="textbox"], [contenteditable="true"]';
    const rawEls = [...root.querySelectorAll(q)];
    const elements = [];
    for (const el of rawEls) {
      if (!isVisibleEl(el)) continue;
      const text = (el.innerText || "").replace(/\s+/g, " ").trim().slice(0, 80);
      const aria = (el.getAttribute("aria-label") || "").trim().slice(0, 80);
      const ph = (el.getAttribute("placeholder") || el.getAttribute("aria-placeholder") || "").trim().slice(0, 80);
      const tid = (el.getAttribute("data-testid") || "").trim();
      const role = (el.getAttribute("role") || "").trim();
      const tag = el.tagName.toLowerCase();
      const editable = el.getAttribute("contenteditable") === "true" || tag === "input" || tag === "textarea";
      if (!text && !aria && !ph && !tid && !editable) continue;

      if (filterText) {
        const hay = `${text} ${aria} ${ph} ${tid} ${role}`.toLowerCase();
        if (!hay.includes(filterText)) continue;
      }

      const r = el.getBoundingClientRect();
      elements.push({
        tag,
        role,
        text,
        aria_label: aria,
        placeholder: ph,
        data_testid: tid,
        editable,
        in_dialog: Boolean(el.closest('div[role="dialog"]')),
        disabled: Boolean(el.disabled || el.getAttribute("aria-disabled") === "true"),
        rect: { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) },
        selector: buildUniqueSelector(el),
      });
      if (elements.length >= limit) break;
    }

    return {
      ok: true,
      platform: detectPlatform(),
      auth_state: detectAuthState(),
      url: window.location.href,
      title: document.title,
      dialogs_count: dialogs.length,
      count: elements.length,
      elements,
    };
  }

  function captureDomSnapshot() {
    const hasDialog = Boolean(document.querySelector('div[role="dialog"]'));
    return inspectDom({ dialog_only: hasDialog, limit: 40 });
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
    isVisibleEl,
    buildUniqueSelector,
    clickElementRobust,
    querySelectorWithFallback,
    inspectDom,
    clickButtonByText,
    injectMediaFiles,
    waitForMediaReady,
    injectCaptionText,
    getSelectors,
    captureDomSnapshot,
    reportDomDrift,
  };
  window.CHDrivers = window.CHDrivers || {};
})();
