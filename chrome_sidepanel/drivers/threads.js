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

  function scrapeNotifications() {
    const authState = C.detectAuthState();
    const titleCount = C.parseTitleBadgeCount();
    const body = (document.body?.innerText || "").replace(/\s+/g, " ");
    const items = [];
    if (window.location.pathname.includes("/activity")) {
      const rows = [...document.querySelectorAll('div[role="button"], article, section div')];
      const seen = new Set();
      for (const el of rows) {
        const txt = (el.innerText || "").replace(/\s+/g, " ").trim();
        if (txt.length >= 15 && txt.length <= 200 && /(replied|liked|followed|mentioned|trả lời|thích|theo dõi)/i.test(txt)) {
          if (!seen.has(txt)) {
            seen.add(txt);
            items.push({ text: txt });
          }
          if (items.length >= 15) break;
        }
      }
    }
    return {
      platform: "threads",
      auth_state: authState,
      account_name: detectAccountName(authState),
      url: window.location.href,
      unread_notifications: titleCount,
      unread_messages: 0,
      items,
      preview: body.slice(0, 300),
    };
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
    scrapeMetrics,
    injectPost,
  };
})();
