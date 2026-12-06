// Content Hub v3 — Instagram Web Driver (Independent Profile)
(function () {
  const C = window.CHCommon;

  function detectAccountName(authState) {
    if (authState !== "ok") return "";
    // ONLY read own profile if on own profile page (has "Edit profile" / "Chỉnh sửa trang cá nhân")
    const body = (document.body?.innerText || "").slice(0, 1200);
    if (/Edit profile|Chỉnh sửa trang cá nhân/i.test(body)) {
      const m = window.location.pathname.match(/^\/([a-zA-Z0-9._]+)\/?$/);
      if (m && !["explore", "reels", "direct", "accounts", "stories"].includes(m[1])) return "@" + m[1];
    }
    return "";
  }

  function scrapeNotifications() {
    const authState = C.detectAuthState();
    const titleCount = C.parseTitleBadgeCount();
    const dmBadge = document.querySelector('a[href*="/direct/"] span');
    const dmNum = Number((dmBadge?.innerText || "").replace(/\D/g, "")) || 0;
    return {
      platform: "ig",
      auth_state: authState,
      account_name: detectAccountName(authState),
      url: window.location.href,
      unread_notifications: titleCount,
      unread_messages: dmNum,
      items: [],
    };
  }

  function scrapeMetrics() {
    const authState = C.detectAuthState();
    const body = (document.body?.innerText || "").replace(/\s+/g, " ");
    const postsM = body.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:posts|bài viết)/i);
    const followersM = body.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:followers|người theo dõi)/i);
    const followingM = body.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:following|đang theo dõi)/i);
    const acc = detectAccountName(authState);
    return {
      platform: "ig",
      auth_state: authState,
      account_name: acc,
      url: window.location.href,
      posts: postsM ? C.parseHumanCount(postsM[1]) : 0,
      followers: followersM ? C.parseHumanCount(followersM[1]) : 0,
      following: followingM ? C.parseHumanCount(followingM[1]) : 0,
      views: 0,
      likes: 0,
      pages_count: acc ? 1 : 0,
    };
  }

  async function injectPost({ caption, media_files, auth_token }) {
    const notes = [];
    const sel = await C.getSelectors("ig");
    const boxSels = sel.textbox_selectors || [
      'div[aria-label*="Write a caption"]',
      'div[aria-label*="Viết chú thích"]',
      'div[role="textbox"][contenteditable="true"]',
      "textarea",
    ];
    if (!document.querySelector('input[type="file"]') && !document.querySelector('div[role="textbox"][contenteditable="true"]')) {
      const btn = C.clickButtonByText(sel.composer_open_texts || ["create", "tạo", "new post", "bài viết mới"]);
      if (btn) {
        notes.push("✓ Đã mở hộp thoại Tạo bài IG.");
        await C.waitMs(1000);
      }
    }
    const mNotes = await C.injectMediaFiles(media_files, auth_token, sel.file_input);
    const cNotes = await C.injectCaptionText(caption, boxSels);
    return { success: true, platform: "ig", notes: [...notes, ...mNotes, ...cNotes] };
  }

  window.CHDrivers.ig = {
    composerUrl: "https://www.instagram.com/",
    detectAccountName,
    scrapeNotifications,
    scrapeMetrics,
    injectPost,
  };
})();
