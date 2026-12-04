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
    const plat = detectPlatform();
    const maxChars = Math.min(Number(req.payload?.max_chars) || 3500, 8000);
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
    sendResponse({
      platform: plat,
      url: window.location.href,
      title: document.title,
      auth_state: detectAuthState(),
      account_name: detectAccountName(plat),
      text_preview: (document.body?.innerText || "").replace(/\s+/g, " ").trim().slice(0, maxChars),
      buttons: Array.from(new Set(buttons)),
      inputs,
    });
    return true;
  }

  if (req.action === "CLICK_OR_TYPE") {
    const { selector, button_text, text } = req.payload || {};
    let el = selector ? document.querySelector(selector) : null;
    if (!el && button_text) {
      const needle = button_text.toLowerCase().trim();
      const candidates = [...document.querySelectorAll('button, div[role="button"], a[role="button"], span[role="button"]')];
      el = candidates.find(c => {
        const t = (c.innerText || c.getAttribute("aria-label") || "").trim().toLowerCase();
        return t === needle || t.includes(needle);
      });
    }
    if (!el) {
      sendResponse({ ok: false, error: `Không tìm thấy phần tử (${selector || button_text || "trống"})` });
      return true;
    }
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    el.focus();
    el.click();
    if (typeof text === "string" && text.length > 0) {
      const ok = document.execCommand("insertText", false, text);
      if (!ok) {
        if (el.tagName === "TEXTAREA" || el.tagName === "INPUT") el.value = text;
        else el.textContent = text;
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new Event("change", { bubbles: true }));
      }
    }
    sendResponse({ ok: true, matched: (el.innerText || el.getAttribute("aria-label") || el.tagName).slice(0, 80) });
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
      box.focus();
      const ok = document.execCommand("insertText", false, caption);
      if (!ok) {
        if (box.tagName === "TEXTAREA" || box.tagName === "INPUT") box.value = caption;
        else box.textContent = caption;
        box.dispatchEvent(new Event("input", { bubbles: true }));
        box.dispatchEvent(new Event("change", { bubbles: true }));
      }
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
