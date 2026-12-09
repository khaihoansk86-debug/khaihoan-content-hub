// Content Hub v3 — Facebook & Meta Business Suite Driver
(function () {
  const C = window.CHCommon;

  function detectAccountName(authState) {
    if (authState !== "ok") return "";
    // Never read document.title from browsed pages/reels/composers — prevents polluting Server channels
    return "";
  }

  function extractPages() {
    const pages = [];
    const seenUrls = new Set();
    const seenNames = new Set();
    const root = document.querySelector('[role="main"]') || document.body;
    const blockedSegs = new Set([
      "pages", "reel", "reels", "notifications", "messages", "inbox",
      "ad_center", "adsmanager", "ads", "bookmarks", "groups", "events",
      "marketplace", "watch", "gaming", "settings", "help", "privacy",
      "latest", "professional_dashboard", "stories", "content", "friends",
      "saved", "memories", "feeds", "photo", "video", "videos", "post", "posts",
      "profile.php", "business", "meta", "login", "checkpoint", "recover"
    ]);

    const anchors = [...root.querySelectorAll('a[href*="facebook.com/"], a[href^="/"]')];
    for (const a of anchors) {
      // ONLY use visible innerText (never aria-label like "Ảnh đại diện của ...")
      const text = (a.innerText || "").replace(/\s+/g, " ").trim();
      if (!text || text.length < 2 || text.length > 95) continue;
      if (/^(ảnh đại diện|profile picture|chưa đọc|unread|xem tất cả|tạo bài viết|quảng cáo|tin nhắn|thông báo|meta business suite|hộp thư|thông tin chi tiết|khám phá|followed pages|trang của bạn|quảng bá|chuyển ngay|gửi tin nhắn|kích hoạt|xem thêm|chỉnh sửa|quản lý|tìm hiểu thêm)/i.test(text)) {
        continue;
      }
      if (/\d+\s*(giờ|phút|ngày|tuần|tháng|thông báo|tin nhắn|lượt xem)/i.test(text)) continue;

      const rawHref = a.getAttribute("href") || "";
      let url = rawHref.startsWith("http") ? rawHref : ("https://www.facebook.com" + rawHref);
      const assetMatch = url.match(/[?&](?:asset_id|id)=(\d{6,})/);
      const cleanUrl = url.split("?")[0].replace(/\/+$/, "");
      if (!/^https?:\/\/(www\.|m\.)?facebook\.com\//i.test(cleanUrl)) continue;

      const segs = cleanUrl.replace(/^https?:\/\/[^/]+/, "").split("/").filter(Boolean);
      // Managed Facebook Page links are strictly 1 top-level segment: /<slug> or /<numeric_id>
      if (segs.length !== 1) continue;
      const seg = segs[0].toLowerCase();
      if (blockedSegs.has(seg)) continue;

      // Skip deactivated/deleted pages section
      const blockText = (a.closest('[role="listitem"], div')?.innerText || "");
      if (/vô hiệu hóa|liên hệ với quản trị viên/i.test(blockText)) continue;

      const urlKey = cleanUrl.toLowerCase();
      const nameKey = text.toLowerCase();
      if (seenUrls.has(urlKey) || seenNames.has(nameKey)) continue;
      seenUrls.add(urlKey);
      seenNames.add(nameKey);

      const numericId = /^\d{8,}$/.test(segs[0]) ? segs[0] : (assetMatch ? assetMatch[1] : "");
      const notifM = blockText.match(/(\d+)\s*thông báo/i);
      const msgM = blockText.match(/(\d+)\s*tin nhắn/i);
      const folM = blockText.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:người theo dõi|followers)/i);
      const likM = blockText.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:lượt thích|likes)/i);

      pages.push({
        name: text,
        url: cleanUrl,
        asset_id: numericId,
        followers: folM ? C.parseHumanCount(folM[1]) : 0,
        likes: likM ? C.parseHumanCount(likM[1]) : 0,
        unread_notifications: notifM ? Number(notifM[1]) : 0,
        unread_messages: msgM ? Number(msgM[1]) : 0,
      });
      if (pages.length >= 25) break;
    }
    return pages;
  }

  function scrapeNotifications() {
    const authState = C.detectAuthState();
    const titleCount = C.parseTitleBadgeCount();
    const items = [];
    const pages = extractPages();
    let totalNotif = titleCount;
    let totalMsg = 0;

    for (const p of pages) {
      if (p.unread_notifications > 0 || p.unread_messages > 0) {
        totalNotif += p.unread_notifications;
        totalMsg += p.unread_messages;
        items.push({
          page: p.name,
          url: p.url,
          notifications: p.unread_notifications,
          messages: p.unread_messages,
        });
      }
    }

    // Also inspect notification list items if on /notifications or Business Suite
    const notifEls = [...document.querySelectorAll('[role="article"], [aria-label*="Thông báo"] a, [aria-label*="Notifications"] a')];
    for (const el of notifEls.slice(0, 12)) {
      const txt = (el.innerText || "").replace(/\s+/g, " ").trim();
      if (txt && txt.length >= 12 && txt.length <= 220) {
        items.push({ text: txt });
      }
    }

    return {
      platform: "fb",
      auth_state: authState,
      url: window.location.href,
      unread_notifications: totalNotif,
      unread_messages: totalMsg,
      items: items.slice(0, 20),
    };
  }

  function scrapeMetrics() {
    const authState = C.detectAuthState();
    const pages = extractPages();
    const body = (document.body?.innerText || "").replace(/\s+/g, " ");
    const followersM = body.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:người theo dõi|followers)/i);
    const likesM = body.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:lượt thích|likes)/i);
    const viewsM = body.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:lượt xem|views|reach|tiếp cận)/i);
    let pageHeading = "";
    const pathSegs = window.location.pathname.split("/").filter(Boolean);
    if (pathSegs.length === 1 && !["pages", "latest", "notifications", "messages", "bookmarks"].includes(pathSegs[0].toLowerCase())) {
      const h1 = document.querySelector("h1");
      const hText = (h1?.innerText || "").replace(/\s+/g, " ").trim();
      if (hText && hText.length >= 2 && hText.length <= 95 && !C.isGenericName(hText)) {
        pageHeading = hText;
      }
    }
    return {
      platform: "fb",
      auth_state: authState,
      account_name: pageHeading || detectAccountName(authState),
      url: window.location.href,
      followers: followersM ? C.parseHumanCount(followersM[1]) : 0,
      views: viewsM ? C.parseHumanCount(viewsM[1]) : 0,
      likes: likesM ? C.parseHumanCount(likesM[1]) : 0,
      pages_count: pages.length,
      pages,
    };
  }

  function showFirstCommentFloatingHelper(firstCommentText) {
    try {
      const old = document.getElementById("ch-first-comment-helper");
      if (old) old.remove();
      const bar = document.createElement("div");
      bar.id = "ch-first-comment-helper";
      bar.style.cssText = "position:fixed;bottom:20px;right:20px;z-index:2147483647;background:#141824;color:#f1f5f9;border:1px solid #6366f1;border-radius:12px;padding:12px 14px;max-width:340px;box-shadow:0 12px 32px rgba(0,0,0,.45);font-family:system-ui,-apple-system,sans-serif;font-size:12.5px;line-height:1.45;";
      const title = document.createElement("div");
      title.style.cssText = "font-weight:700;color:#a5b4fc;margin-bottom:6px;display:flex;justify-content:space-between;align-items:center;gap:8px;";
      title.innerHTML = '<span>💬 First Comment chứa Link (Chống bóp reach)</span>';
      const closeBtn = document.createElement("button");
      closeBtn.textContent = "✕";
      closeBtn.style.cssText = "background:none;border:none;color:#94a3b8;cursor:pointer;font-size:13px;padding:0 4px;";
      closeBtn.onclick = () => bar.remove();
      title.appendChild(closeBtn);
      const preview = document.createElement("div");
      preview.style.cssText = "background:#0b0e17;border:1px solid rgba(255,255,255,.08);border-radius:8px;padding:7px 9px;margin-bottom:8px;max-height:76px;overflow:auto;white-space:pre-wrap;color:#cbd5e1;font-size:11.5px;";
      preview.textContent = firstCommentText;
      const copyBtn = document.createElement("button");
      copyBtn.textContent = "📋 Copy lại First Comment để dán sau khi Đăng";
      copyBtn.style.cssText = "width:100%;background:#4f46e5;color:#fff;border:none;border-radius:8px;padding:7px 10px;font-weight:600;font-size:12px;cursor:pointer;";
      copyBtn.onclick = async () => {
        try {
          await navigator.clipboard.writeText(firstCommentText);
          copyBtn.textContent = "✓ Đã Copy! Bấm Đăng bài xong nhấn Ctrl+V vào bình luận";
          copyBtn.style.background = "#059669";
        } catch (_) {}
      };
      bar.appendChild(title);
      bar.appendChild(preview);
      bar.appendChild(copyBtn);
      document.body.appendChild(bar);
    } catch (_) {}
  }

  async function injectPost({ caption, media_files, auth_token, platform_meta, channel_name }) {
    const notes = [];
    const sel = await C.getSelectors("fb");
    if (channel_name && !/business\.facebook\.com/i.test(window.location.href)) {
      const switchBtn = C.clickButtonByText(["chuyển ngay", "switch now", "switch profile"]);
      if (switchBtn) {
        notes.push(`✓ Đã chuyển sang tư cách Fanpage (${channel_name}).`);
        await C.waitMs(1400);
      }
    }
    const boxSels = sel.textbox_selectors || [
      'div[role="dialog"] div[role="textbox"][contenteditable="true"]',
      'div[role="textbox"][contenteditable="true"]',
      'div[contenteditable="true"]',
    ];
    if (!document.querySelector(boxSels[0]) && !document.querySelector('div[role="textbox"][contenteditable="true"]')) {
      const btn = C.clickButtonByText(sel.composer_open_texts || ["tạo bài viết", "create post", "bạn đang nghĩ gì"]);
      if (btn) {
        notes.push("✓ Đã mở khung Tạo bài viết.");
        await C.waitMs(1200);
      }
    }
    const mNotes = await C.injectMediaFiles(media_files, auth_token, sel.file_input);
    const cNotes = await C.injectCaptionText(caption, boxSels);
    notes.push(...mNotes, ...cNotes);

    const firstComment = String(platform_meta?.first_comment || "").trim();
    if (firstComment) {
      try {
        await navigator.clipboard.writeText(firstComment);
        notes.push("💬 Đã copy sẵn First Comment chứa Link vào Clipboard.");
      } catch (_) {
        notes.push("💬 Bài có First Comment chứa Link (xem hộp nổi góc phải màn hình).");
      }
      showFirstCommentFloatingHelper(firstComment);
    }
    return { success: true, platform: "fb", notes };
  }

  function scrapeComments(limit = 25) {
    const authState = C.detectAuthState();
    const comments = [];
    const seen = new Set();
    const nodes = [...document.querySelectorAll('div[role="article"], div[aria-label*="Bình luận"], div[aria-label*="Comment"]')];
    for (const el of nodes) {
      const text = (el.innerText || "").replace(/\s+/g, " ").trim();
      if (text.length < 4 || text.length > 500) continue;
      if (seen.has(text)) continue;
      seen.add(text);
      const authorEl = el.querySelector('a[role="link"] span, strong, h3');
      comments.push({
        author: (authorEl?.innerText || "").trim().slice(0, 60),
        text: text.slice(0, 360),
      });
      if (comments.length >= limit) break;
    }
    return { platform: "fb", auth_state: authState, url: window.location.href, count: comments.length, comments };
  }

  async function replyComment({ match_text, reply_text, auto_submit = false }) {
    if (!reply_text) return { ok: false, error: "Thiếu reply_text" };
    let container = document;
    if (match_text) {
      const needle = match_text.toLowerCase();
      const articles = [...document.querySelectorAll('div[role="article"]')];
      container = articles.find(a => (a.innerText || "").toLowerCase().includes(needle)) || document;
    }
    C.clickButtonByText(["phản hồi", "trả lời", "reply"], container);
    await C.waitMs(800);
    const box = (container.querySelector && container.querySelector('div[role="textbox"][contenteditable="true"]'))
      || document.querySelector('div[role="textbox"][contenteditable="true"]');
    if (!box) return { ok: false, error: "Không tìm thấy ô trả lời bình luận" };
    box.focus();
    document.execCommand("insertText", false, reply_text);
    box.dispatchEvent(new Event("input", { bubbles: true }));
    if (auto_submit) {
      await C.waitMs(350);
      box.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, bubbles: true }));
    }
    return { ok: true, submitted: !!auto_submit, reply_text };
  }

  function scrapeScheduledPosts(limit = 20) {
    const authState = C.detectAuthState();
    const rows = [];
    const seen = new Set();
    const candidates = [...document.querySelectorAll('tr, div[role="row"], div[role="article"]')];
    for (const el of candidates) {
      const txt = (el.innerText || "").replace(/\s+/g, " ").trim();
      if (txt.length < 15 || txt.length > 400) continue;
      if (seen.has(txt)) continue;
      seen.add(txt);
      rows.push({ text: txt });
      if (rows.length >= limit) break;
    }
    return { platform: "fb", auth_state: authState, url: window.location.href, count: rows.length, posts: rows };
  }

  async function schedulePost({ caption, media_files, auth_token, platform_meta, channel_name, schedule_date, schedule_time }) {
    const res = await injectPost({ caption, media_files, auth_token, platform_meta, channel_name });
    const notes = [...(res.notes || [])];
    if (schedule_date || schedule_time) {
      const sw = C.clickButtonByText(["đặt ngày và giờ", "set date and time", "lên lịch", "schedule"]);
      if (sw) {
        notes.push(`✓ Đã bật mục Lên lịch (${schedule_date || ""} ${schedule_time || ""}).`);
        await C.waitMs(700);
      } else {
        notes.push("⚠ Chưa thấy công tắc Lên lịch trên trang hiện tại (mở Business Suite Composer).");
      }
    }
    return { success: true, platform: "fb", notes };
  }

  window.CHDrivers.fb = {
    composerUrl: "https://business.facebook.com/latest/composer",
    detectAccountName,
    extractPages,
    scrapeNotifications,
    scrapeMetrics,
    scrapeComments,
    replyComment,
    scrapeScheduledPosts,
    schedulePost,
    injectPost,
  };
})();
