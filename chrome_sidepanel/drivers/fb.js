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
    const seen = new Set();
    const skipUrls = [
      "/pages/", "/notifications", "/messages", "/ad_center", "/adsmanager",
      "/bookmarks", "/groups", "/events", "/marketplace", "/watch", "/gaming",
      "/settings", "/help", "/privacy", "/latest/"
    ];
    const anchors = [...document.querySelectorAll('a[href*="facebook.com/"], a[href^="/"]')];
    for (const a of anchors) {
      const rawHref = a.getAttribute("href") || "";
      const text = (a.innerText || a.getAttribute("aria-label") || "").replace(/\s+/g, " ").trim();
      if (!text || text.length < 3 || text.length > 100) continue;
      if (/^(xem tất cả|tạo bài viết|quảng cáo|tin nhắn|thông báo|meta business suite|hộp thư|thông tin chi tiết|khám phá|followed pages|trang của bạn|quảng bá|chuyển ngay|gửi tin nhắn|kích hoạt)/i.test(text)) {
        continue;
      }
      let url = rawHref.startsWith("http") ? rawHref : ("https://www.facebook.com" + rawHref);
      const assetMatch = url.match(/[?&](?:asset_id|id)=(\d{6,})/);
      const cleanUrl = url.split("?")[0].replace(/\/+$/, "");
      if (!cleanUrl.includes("facebook.com/")) continue;
      if (skipUrls.some(s => cleanUrl.toLowerCase().includes(s))) continue;
      const path = cleanUrl.replace(/^https?:\/\/[^/]+/, "");
      if (!path || path === "/" || path.split("/").filter(Boolean).length > 2) continue;

      // Capture notification/message counts shown near this page card if on /pages/?category=your_pages
      const cardText = (a.closest('[role="listitem"], div')?.innerText || "").replace(/\s+/g, " ");
      const notifM = cardText.match(/(\d+)\s*thông báo/i);
      const msgM = cardText.match(/(\d+)\s*tin nhắn/i);

      const key = text.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      pages.push({
        name: text,
        url: cleanUrl,
        asset_id: assetMatch ? assetMatch[1] : "",
        unread_notifications: notifM ? Number(notifM[1]) : 0,
        unread_messages: msgM ? Number(msgM[1]) : 0,
      });
      if (pages.length >= 30) break;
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
    return {
      platform: "fb",
      auth_state: authState,
      account_name: detectAccountName(authState),
      url: window.location.href,
      followers: followersM ? C.parseHumanCount(followersM[1]) : 0,
      views: viewsM ? C.parseHumanCount(viewsM[1]) : 0,
      likes: likesM ? C.parseHumanCount(likesM[1]) : 0,
      pages_count: pages.length,
      pages,
    };
  }

  async function injectPost({ caption, media_files, auth_token }) {
    const notes = [];
    // If on a Fanpage / Business Suite home and composer is not open, try clicking Create Post
    if (!document.querySelector('div[role="textbox"][contenteditable="true"]')) {
      const btn = C.clickButtonByText(["tạo bài viết", "create post", "bạn đang nghĩ gì"]);
      if (btn) {
        notes.push("✓ Đã mở khung Tạo bài viết.");
        await C.waitMs(1200);
      }
    }
    const mNotes = await C.injectMediaFiles(media_files, auth_token);
    const cNotes = await C.injectCaptionText(caption, [
      'div[role="dialog"] div[role="textbox"][contenteditable="true"]',
      'div[role="textbox"][contenteditable="true"]',
      'div[contenteditable="true"]',
    ]);
    return { success: true, platform: "fb", notes: [...notes, ...mNotes, ...cNotes] };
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

  async function schedulePost({ caption, media_files, auth_token, schedule_date, schedule_time }) {
    const res = await injectPost({ caption, media_files, auth_token });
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
