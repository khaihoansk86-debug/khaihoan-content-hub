// Content Hub v3 — TikTok & TikTok Studio Driver
(function () {
  const C = window.CHCommon;

  function detectAccountName(authState) {
    if (authState !== "ok") return "";
    // 1. Sidebar nav profile link (always points to logged-in user)
    const navProf = document.querySelector('a[data-e2e="nav-profile"]');
    const hm = (navProf?.getAttribute("href") || "").match(/^\/(@[a-zA-Z0-9._]+)/);
    if (hm) return hm[1];
    // 2. Fallback: nav anchor labeled "Hồ sơ" / "Profile"
    for (const a of document.querySelectorAll('a[href^="/@"]')) {
      const txt = (a.innerText || a.getAttribute("aria-label") || "").trim().toLowerCase();
      if (txt === "hồ sơ" || txt === "profile") {
        const m = (a.getAttribute("href") || "").match(/^\/(@[a-zA-Z0-9._]+)/);
        if (m) return m[1];
      }
    }
    // 3. Own profile page (has "Sửa hồ sơ" / "Edit profile")
    const body = (document.body?.innerText || "").slice(0, 1200);
    if (/Sửa hồ sơ|Edit profile/i.test(body)) {
      const m = window.location.pathname.match(/^\/(@[a-zA-Z0-9._]+)/);
      if (m) return m[1];
    }
    return "";
  }

  function scrapeNotifications() {
    const authState = C.detectAuthState();
    const titleCount = C.parseTitleBadgeCount();
    const body = (document.body?.innerText || "").replace(/\s+/g, " ");
    const msgM = body.match(/(\d+)\s*Tin nhắn/i) || body.match(/Messages\s*(\d+)/i);
    const actM = body.match(/(\d+)\s*Hoạt động/i) || body.match(/Activity\s*(\d+)/i);
    return {
      platform: "tiktok",
      auth_state: authState,
      account_name: detectAccountName(authState),
      url: window.location.href,
      unread_notifications: actM ? Number(actM[1]) : titleCount,
      unread_messages: msgM ? Number(msgM[1]) : 0,
      items: [],
    };
  }

  function scrapeMetrics() {
    const authState = C.detectAuthState();
    const acc = detectAccountName(authState);
    const path = (window.location.pathname || "").replace(/\/+$/, "");
    // ONLY scrape follower/like numbers when standing on an actual /@handle profile page, NEVER from TikTok FYP!
    const isProfilePage = /^\/@[A-Za-z0-9._]+$/i.test(path);
    if (!isProfilePage) {
      return {
        platform: "tiktok",
        auth_state: authState,
        account_name: acc,
        url: window.location.href,
        followers: 0,
        views: 0,
        likes: 0,
        pages_count: acc ? 1 : 0,
      };
    }
    const urlHandle = path.slice(1); // @handle
    const followersEl = document.querySelector('[data-e2e="followers-count"]');
    const likesEl = document.querySelector('[data-e2e="likes-count"]');
    const body = (document.body?.innerText || "").replace(/\s+/g, " ");
    const followersM = followersEl ? [null, followersEl.innerText] : body.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:Follower|Followers)/i);
    const likesM = likesEl ? [null, likesEl.innerText] : body.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:Lượt thích|Likes)/i);
    return {
      platform: "tiktok",
      auth_state: authState,
      account_name: urlHandle || acc,
      url: window.location.href,
      followers: followersM ? C.parseHumanCount(followersM[1]) : 0,
      views: 0,
      likes: likesM ? C.parseHumanCount(likesM[1]) : 0,
      pages_count: 1,
    };
  }

  async function injectPost({ caption, media_files, auth_token, schedule_date, schedule_time }) {
    const sel = await C.getSelectors("tiktok");
    const mNotes = await C.injectMediaFiles(media_files, auth_token, sel.file_input || 'input[type="file"]');
    const boxSels = sel.textbox_selectors || [
      'div.public-DraftEditor-content[contenteditable="true"]',
      'div[role="textbox"][contenteditable="true"]',
      'div[contenteditable="true"]',
    ];
    // Poll up to 6s after injecting .mp4 file so TikTok Studio finishes rendering the DraftJS caption editor
    if (Array.isArray(media_files) && media_files.length > 0) {
      for (let attempt = 0; attempt < 12; attempt++) {
        if (boxSels.some(s => document.querySelector(s))) break;
        await C.waitMs(500);
      }
    }
    const cNotes = await C.injectCaptionText(caption, boxSels);
    const extraNotes = [];
    if (schedule_date || schedule_time) {
      const schedBtn = C.clickButtonByText(["schedule", "lên lịch"]);
      if (schedBtn) extraNotes.push(`✓ Đã bật chế độ Lên lịch TikTok (${schedule_date || ""} ${schedule_time || ""}).`);
    }
    return { success: true, platform: "tiktok", notes: [...mNotes, ...cNotes, ...extraNotes] };
  }

  window.CHDrivers.tiktok = {
    composerUrl: "https://www.tiktok.com/tiktokstudio/upload",
    detectAccountName,
    scrapeNotifications,
    scrapeMetrics,
    injectPost,
  };
})();
