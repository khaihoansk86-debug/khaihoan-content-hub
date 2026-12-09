// Content Hub v3 — Threads Driver
(function () {
  const C = window.CHCommon;

  function detectAccountName(authState) {
    if (authState !== "ok") return "";
    // ONLY read the logged-in user's own Profile button in nav (never from /@other/post/...)
    const navLinks = [...document.querySelectorAll('nav a[href^="/@"], header a[href^="/@"], a[aria-label="Profile"][href^="/@"], a[aria-label="Trang cá nhân"][href^="/@"]')];
    for (const a of navLinks) {
      const hm = (a.getAttribute("href") || "").match(/^\/(@[a-zA-Z0-9._]+)\/?$/);
      if (hm) return hm[1];
    }
    // Fallback: only if currently on OWN profile page (has "Edit profile" / "Chỉnh sửa trang cá nhân" button)
    const body = (document.body?.innerText || "").slice(0, 1200);
    if (/Edit profile|Chỉnh sửa trang cá nhân/i.test(body)) {
      const m = window.location.pathname.match(/^\/(@[a-zA-Z0-9._]+)\/?$/);
      if (m) return m[1];
    }
    return "";
  }

  function extractReplyItemsFromDom(ownAcc = "") {
    const replies = [];
    const seen = new Set();
    const ownClean = (ownAcc || "").toLowerCase().replace(/^@/, "");
    const blocks = [...document.querySelectorAll('div[data-pressable-container="true"], article, div[role="button"], section div')];
    for (const el of blocks) {
      const txt = (el.innerText || "").replace(/\s+/g, " ").trim();
      if (txt.length < 12 || txt.length > 320) continue;
      const authorLink = el.querySelector('a[href^="/@"]');
      const hm = (authorLink?.getAttribute("href") || "").match(/^\/(@[a-zA-Z0-9._]+)/);
      const author = hm ? hm[1] : "";
      if (ownClean && author.toLowerCase().replace(/^@/, "") === ownClean && !window.location.pathname.includes("/activity")) {
        continue;
      }
      const postLink = el.querySelector('a[href*="/post/"]');
      const postHref = postLink ? (postLink.getAttribute("href") || "") : "";
      const threadUrl = postHref ? (postHref.startsWith("http") ? postHref : ("https://www.threads.com" + postHref)) : window.location.href;

      if (window.location.pathname.includes("/activity")) {
        if (!/(replied|mentioned|commented|trả lời|bình luận|nhắc đến)/i.test(txt)) continue;
        if (/\b(liked|followed|đã thích|theo dõi)\b/i.test(txt) && !/(replied|trả lời)/i.test(txt)) continue;
      } else if (!/\/@[^/]+\/post\//i.test(window.location.pathname)) {
        continue;
      }

      let cleanComment = txt;
      if (author && cleanComment.startsWith(author.replace(/^@/, ""))) {
        cleanComment = cleanComment.slice(author.replace(/^@/, "").length).trim();
      }
      cleanComment = cleanComment.replace(/^\d+\s*(?:m|h|d|w|giờ|phút|ngày|tuần)\b\s*/i, "").trim();
      if (cleanComment.length < 3) continue;
      const key = `${author}|${cleanComment.slice(0, 90)}`;
      if (seen.has(key)) continue;
      seen.add(key);
      replies.push({
        platform: "threads",
        author_handle: author || "@threads_user",
        comment_text: cleanComment.slice(0, 280),
        thread_url: threadUrl,
        account_name: ownAcc,
      });
      if (replies.length >= 18) break;
    }
    return replies;
  }

  function scrapeNotifications() {
    const authState = C.detectAuthState();
    const titleCount = C.parseTitleBadgeCount();
    const body = (document.body?.innerText || "").replace(/\s+/g, " ");
    const ownAcc = detectAccountName(authState);
    const replies = extractReplyItemsFromDom(ownAcc);
    return {
      platform: "threads",
      auth_state: authState,
      account_name: ownAcc,
      url: window.location.href,
      unread_notifications: Math.max(titleCount, replies.length),
      unread_messages: 0,
      items: replies.map(r => ({ text: `${r.author_handle}: ${r.comment_text}`, ...r })),
      replies,
      preview: body.slice(0, 300),
    };
  }

  function scrapeComments(limit = 20) {
    const authState = C.detectAuthState();
    const ownAcc = detectAccountName(authState);
    const replies = extractReplyItemsFromDom(ownAcc).slice(0, limit);
    return {
      platform: "threads",
      auth_state: authState,
      account_name: ownAcc,
      url: window.location.href,
      count: replies.length,
      comments: replies,
    };
  }

  async function replyComment({ match_text, reply_text, auto_submit = true }) {
    if (!reply_text) return { ok: false, error: "Thiếu reply_text" };
    let container = document;
    if (match_text) {
      const needle = String(match_text).toLowerCase().slice(0, 45);
      const blocks = [...document.querySelectorAll('div[data-pressable-container="true"], article')];
      const hit = blocks.find(b => (b.innerText || "").toLowerCase().includes(needle));
      if (hit) container = hit;
    }
    const replyBtn = container.querySelector('svg[aria-label*="Reply" i], svg[aria-label*="Trả lời" i]')?.closest('div[role="button"], button')
      || C.clickButtonByText(["reply", "trả lời"], container);
    if (replyBtn && replyBtn.click) replyBtn.click();
    await C.waitMs(900);
    const dialogRoot = document.querySelector('div[role="dialog"]') || document;
    const box = dialogRoot.querySelector('div[role="textbox"][contenteditable="true"], div[contenteditable="true"]');
    if (!box) return { ok: false, error: "Không tìm thấy ô trả lời trên Threads" };
    box.focus();
    const ok = document.execCommand("insertText", false, reply_text);
    if (!ok) {
      box.textContent = reply_text;
      box.dispatchEvent(new Event("input", { bubbles: true }));
    }
    if (auto_submit) {
      await C.waitMs(500);
      const posted = C.clickButtonByText(["post", "đăng"], dialogRoot);
      return { ok: true, submitted: !!posted, reply_text };
    }
    return { ok: true, submitted: false, reply_text };
  }

  function scrapeMetrics() {
    const authState = C.detectAuthState();
    const body = (document.body?.innerText || "").replace(/\s+/g, " ");
    const followersM = body.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:followers|người theo dõi)/i);
    const viewsM = body.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:recent views|views|lượt xem)/i);
    const acc = detectAccountName(authState);
    return {
      platform: "threads",
      auth_state: authState,
      account_name: acc,
      url: window.location.href,
      followers: followersM ? C.parseHumanCount(followersM[1]) : 0,
      views: viewsM ? C.parseHumanCount(viewsM[1]) : 0,
      likes: 0,
      pages_count: acc ? 1 : 0,
    };
  }

  async function injectPost({ caption, media_files, auth_token, platform_meta }) {
    const notes = [];
    const sel = await C.getSelectors("threads");
    const boxSels = sel.textbox_selectors || [
      'div[role="dialog"] div[role="textbox"][contenteditable="true"]',
      'div[role="textbox"][contenteditable="true"]',
      'div[contenteditable="true"]',
    ];
    if (!document.querySelector('div[role="textbox"][contenteditable="true"]')) {
      const btn = C.clickButtonByText(sel.composer_open_texts || ["what’s new?", "what's new?", "có gì mới?", "new thread", "post"]);
      if (btn) {
        notes.push("✓ Đã mở khung New Thread.");
        await C.waitMs(900);
      }
    }
    const mNotes = await C.injectMediaFiles(media_files, auth_token, sel.file_input);
    const cNotes = await C.injectCaptionText(caption, boxSels);
    notes.push(...mNotes, ...cNotes);

    // Optional Threads Official Topic Tag (no '#' prefix)
    const topicTag = String(platform_meta?.topic_tag || "").trim().replace(/^#+/, "");
    if (topicTag) {
      const topicInp = document.querySelector('input[placeholder*="topic" i], input[placeholder*="chủ đề" i], input[aria-label*="topic" i], input[aria-label*="chủ đề" i]');
      if (topicInp) {
        topicInp.focus();
        topicInp.value = topicTag;
        topicInp.dispatchEvent(new Event("input", { bubbles: true }));
        topicInp.dispatchEvent(new Event("change", { bubbles: true }));
        notes.push(`✓ Đã gắn Chủ đề Threads: ${topicTag}`);
      } else {
        const topicBtn = C.clickButtonByText(["add a topic", "thêm chủ đề", "topic"]);
        if (topicBtn) {
          await C.waitMs(450);
          const inp2 = document.querySelector('input[placeholder*="topic" i], input[placeholder*="chủ đề" i], div[role="dialog"] input[type="text"]');
          if (inp2) {
            inp2.focus();
            inp2.value = topicTag;
            inp2.dispatchEvent(new Event("input", { bubbles: true }));
            notes.push(`✓ Đã gắn Chủ đề Threads: ${topicTag}`);
          }
        }
      }
    }

    // Multi-part Thread Chain (Tầng 2, 3...)
    const parts = Array.isArray(platform_meta?.thread_parts)
      ? platform_meta.thread_parts.map(t => String(t || "").trim()).filter(Boolean)
      : [];
    for (let i = 0; i < parts.length; i++) {
      const partText = parts[i];
      await C.waitMs(450);
      const addBtn = C.clickButtonByText(sel.add_thread_texts || ["add to thread", "thêm vào chuỗi", "add another", "thêm thread"]);
      if (!addBtn) {
        notes.push(`⚠ Không thấy nút 'Thêm vào chuỗi' cho Tầng ${i + 2} — hãy dán tay từ Content Hub.`);
        break;
      }
      await C.waitMs(650);
      const dialogRoot = document.querySelector('div[role="dialog"]') || document;
      const allBoxes = [...dialogRoot.querySelectorAll('div[role="textbox"][contenteditable="true"], div[contenteditable="true"]')];
      const targetBox = allBoxes[allBoxes.length - 1];
      if (targetBox) {
        targetBox.focus();
        const ok = document.execCommand("insertText", false, partText);
        if (!ok) {
          targetBox.textContent = partText;
          targetBox.dispatchEvent(new Event("input", { bubbles: true }));
        }
        notes.push(`✓ Đã nối Tầng ${i + 2} vào chuỗi Thread (${partText.length} kt).`);
      } else {
        notes.push(`⚠ Không tìm thấy ô nhập Tầng ${i + 2}.`);
      }
    }
    return { success: true, platform: "threads", notes };
  }

  window.CHDrivers.threads = {
    composerUrl: "https://www.threads.com/",
    detectAccountName,
    scrapeNotifications,
    scrapeComments,
    replyComment,
    scrapeMetrics,
    injectPost,
  };
})();
