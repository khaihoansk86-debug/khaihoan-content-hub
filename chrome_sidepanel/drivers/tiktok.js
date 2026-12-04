// Content Hub v3 — TikTok & TikTok Studio Driver
(function () {
  const C = window.CHCommon;

  function detectAccountName(authState) {
    if (authState !== "ok") return "";
    // ONLY read the logged-in user's own profile link from the sidebar nav, NEVER from URL of watched videos
    const navProf = document.querySelector('a[data-e2e="nav-profile"]');
    const hm = (navProf?.getAttribute("href") || "").match(/^\/(@[a-zA-Z0-9._]+)/);
    if (hm) return hm[1];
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
    const body = (document.body?.innerText || "").replace(/\s+/g, " ");
    const followersM = body.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:Follower|Followers)/i);
    const likesM = body.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:Lượt thích|Likes)/i);
    const viewsM = body.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:Lượt xem|Views)/i);
    const acc = detectAccountName(authState);
    return {
      platform: "tiktok",
      auth_state: authState,
      account_name: acc,
      url: window.location.href,
      followers: followersM ? C.parseHumanCount(followersM[1]) : 0,
      views: viewsM ? C.parseHumanCount(viewsM[1]) : 0,
      likes: likesM ? C.parseHumanCount(likesM[1]) : 0,
      pages_count: acc ? 1 : 0,
    };
  }

  async function injectPost({ caption, media_files, auth_token }) {
    const mNotes = await C.injectMediaFiles(media_files, auth_token, 'input[type="file"]');
    const cNotes = await C.injectCaptionText(caption, [
      'div.public-DraftEditor-content[contenteditable="true"]',
      'div[role="textbox"][contenteditable="true"]',
      'div[contenteditable="true"]',
    ]);
    return { success: true, platform: "tiktok", notes: [...mNotes, ...cNotes] };
  }

  window.CHDrivers.tiktok = {
    composerUrl: "https://www.tiktok.com/tiktokstudio/upload",
    detectAccountName,
    scrapeNotifications,
    scrapeMetrics,
    injectPost,
  };
})();
