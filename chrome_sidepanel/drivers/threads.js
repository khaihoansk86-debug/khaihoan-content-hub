// Content Hub v3 — Threads Driver
(function () {
  const C = window.CHCommon;
  function qFallback(sels, root, opts) {
    return C.querySelectorWithFallback ? C.querySelectorWithFallback(sels, root, opts) : null;
  }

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
      const m = window.location.pathname.match(/^\/(@[a-zA-Z0-9._]+)(?:\/|$)/);
      if (m) return m[1];
    }
    return "";
  }

  function extractReplyItemsFromDom(ownAcc = "") {
    const replies = [];
    const seen = new Set();
    const ownClean = (ownAcc || "").toLowerCase().replace(/^@/, "");
    const blocks = [...document.querySelectorAll('div[data-pressable-container="true"], article')];
    for (const el of blocks) {
      const txt = (el.innerText || "").replace(/\s+/g, " ").trim();
      if (txt.length < 12 || txt.length > 320) continue;
      // Exclude "Suggested for you" Follow bio cards
      if (/\bFollow\b[\s\S]{0,160}\b[\d.,]+[KMBkmb]?\s*followers\b/i.test(txt)) continue;
      if (el.querySelector('div[role="button"]')?.innerText?.trim().toLowerCase() === "follow") continue;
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

  function scrapePostMetrics() {
    const authState = C.detectAuthState();
    const ownAcc = detectAccountName(authState);
    const blocks = [...document.querySelectorAll('div[data-pressable-container="true"], article')];
    const focal = blocks[0] || document.querySelector("main") || document.body;
    const fullText = ((document.querySelector("main") || document.body)?.innerText || "").replace(/\s+/g, " ");

    // Parse post Views ("1,240 views", "40.5K views", "328 lượt xem")
    let views = 0;
    const viewMatches = [
      ...fullText.matchAll(/\b([\d.,]+\s*[KMBkmb]?)\s*(?:views|view|lượt xem)\b/gi),
    ];
    for (const vm of viewMatches) {
      // Skip profile-level "recent views" banner if present
      const snippet = fullText.slice(Math.max(0, (vm.index || 0) - 8), (vm.index || 0) + (vm[0]?.length || 0) + 18).toLowerCase();
      if (snippet.includes("recent views")) continue;
      const val = C.parseHumanCount(vm[1]);
      if (val > views) views = val;
    }

    const likes = focal ? parseActionCount(focal, ["like", "thích"]) : 0;
    const repliesCount = focal ? parseActionCount(focal, ["reply", "trả lời", "comment", "bình luận"]) : 0;
    const reposts = focal ? parseActionCount(focal, ["repost", "đăng lại"]) : 0;
    const comments = extractReplyItemsFromDom(ownAcc).slice(0, 20);

    return {
      ok: true,
      platform: "threads",
      auth_state: authState,
      account_name: ownAcc,
      url: window.location.href,
      views,
      likes,
      replies: Math.max(repliesCount, comments.length),
      reposts,
      comments,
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

  function clickExactDialogButton(texts, root, remoteSelectors) {
    const scope = root || document.querySelector('div[role="dialog"]') || document;
    // 1. Try remote-calibrated selectors from Content Hub first
    if (remoteSelectors && C.querySelectorWithFallback) {
      const hit = C.querySelectorWithFallback(remoteSelectors, scope, { last: true });
      if (hit) {
        C.clickElementRobust(hit);
        return hit;
      }
    }
    // 2. Fallback: exact text match (normalize curly apostrophes like "Don’t save" -> "don't save")
    const normTxt = s => String(s || "").replace(/[\u2018\u2019\u2032]/g, "'").replace(/\s+/g, " ").trim().toLowerCase();
    const targets = texts.map(normTxt);
    const btns = [...scope.querySelectorAll('div[role="button"], button')];
    const matches = btns.filter(btn => {
      if (btn.getAttribute("aria-disabled") === "true" || btn.disabled) return false;
      if (C.isVisibleEl && !C.isVisibleEl(btn)) return false;
      const txt = normTxt(btn.innerText || btn.getAttribute("aria-label") || "");
      return targets.includes(txt);
    });
    const btn = matches.length ? matches[matches.length - 1] : null;
    if (btn) {
      C.clickElementRobust(btn);
      return btn;
    }
    return null;
  }

  async function replyComment({ match_text, reply_text, auto_submit = true }) {
    if (!reply_text) return { ok: false, error: "Thiếu reply_text" };
    const sel = await C.getSelectors("threads");
    let container = document;
    if (match_text) {
      const needle = String(match_text).toLowerCase().slice(0, 45);
      const blocks = [...document.querySelectorAll('div[data-pressable-container="true"], article')];
      const hit = blocks.find(b => (b.innerText || "").toLowerCase().includes(needle));
      if (hit) container = hit;
    }
    let replyBtn = qFallback(sel.reply_open_selectors, container)
      || container.querySelector('svg[aria-label*="Reply" i], svg[aria-label*="Trả lời" i]')?.closest('div[role="button"], button');
    if (replyBtn) {
      C.clickElementRobust(replyBtn);
    } else {
      C.clickButtonByText(sel.reply_open_texts || ["reply", "trả lời"], container);
    }
    await C.waitMs(950);
    const dialogRoot = document.querySelector('div[role="dialog"]') || document;
    const box = qFallback(sel.reply_textbox_selectors, dialogRoot)
      || dialogRoot.querySelector('div[role="textbox"][contenteditable="true"], div[contenteditable="true"]');
    if (!box) {
      if (C.reportDomDrift) C.reportDomDrift("threads", "reply_comment", "reply_textbox");
      return {
        ok: false,
        error: "Không tìm thấy ô trả lời trên Threads",
        dom: C.inspectDom ? C.inspectDom({ dialog_only: true, limit: 35 }) : null,
      };
    }
    box.focus();
    const ok = document.execCommand("insertText", false, reply_text);
    if (!ok) {
      box.textContent = reply_text;
      box.dispatchEvent(new Event("input", { bubbles: true }));
    }
    if (auto_submit) {
      await C.waitMs(550);
      // If Threads opened an inline reply bar instead of dialog, click "Expand composer" first
      if (!document.querySelector('div[role="dialog"]')) {
        const expandBtn = document.querySelector('div[aria-label="Expand composer"], div[aria-label*="Mở rộng" i]');
        if (expandBtn) {
          C.clickElementRobust(expandBtn);
          await C.waitMs(800);
        }
      }
      const postRoot = document.querySelector('div[role="dialog"]') || document;
      const posted = clickExactDialogButton(sel.reply_post_texts || ["post", "đăng"], postRoot, sel.reply_post_selectors || sel.dialog_post_selectors);
      if (!posted) {
        if (C.reportDomDrift) C.reportDomDrift("threads", "reply_comment", "post_submit_btn");
        return {
          ok: false,
          submitted: false,
          error: "Không tìm thấy nút Post/Đăng trong khung trả lời",
          reply_text,
          dom: C.inspectDom ? C.inspectDom({ dialog_only: true, limit: 35 }) : null,
        };
      }
      await C.waitMs(1800);
      const dialogStillOpen = Boolean(document.querySelector('div[role="dialog"] div[role="textbox"][contenteditable="true"]'));
      return {
        ok: !dialogStillOpen,
        submitted: !dialogStillOpen,
        clicked_post: true,
        dialog_still_open: dialogStillOpen,
        reply_text,
        ...(dialogStillOpen && C.inspectDom ? { dom: C.inspectDom({ dialog_only: true, limit: 35 }) } : {}),
      };
    }
    return { ok: true, submitted: false, reply_text };
  }

  function stripDiacritics(str) {
    return String(str || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/đ/g, "d")
      .replace(/Đ/g, "D")
      .toLowerCase();
  }

  function parseActionCount(container, labelPatterns) {
    // 1. Check buttons/links with aria-label directly containing count + label (e.g. "42 likes", "15 replies")
    const ariaEls = [...container.querySelectorAll('[aria-label]')];
    for (const el of ariaEls) {
      const lbl = (el.getAttribute("aria-label") || "").toLowerCase();
      if (!labelPatterns.some(p => lbl.includes(p))) continue;
      const mAria = lbl.match(/([\d.,]+\s*[kmb]?)\s*(?:likes?|replies|reply|comments?|reposts?|lượt thích|thích|trả lời|bình luận|đăng lại)/i)
        || lbl.match(/(?:like|thích|reply|trả lời|bình luận|repost|đăng lại)[^\d]{0,10}([\d.,]+\s*[kmb]?)/i);
      if (mAria && mAria[1]) {
        const v = C.parseHumanCount(mAria[1]);
        if (v > 0) return v;
      }
    }
    // 2. Check SVG icon -> parent interactive button + adjacent count span
    const svgs = [...container.querySelectorAll("svg[aria-label]")];
    for (const svg of svgs) {
      const lbl = (svg.getAttribute("aria-label") || "").toLowerCase();
      if (!labelPatterns.some(p => lbl.includes(p))) continue;
      const btn = svg.closest('div[role="button"], button, a');
      if (!btn) continue;
      const candidates = [
        btn.innerText || "",
        btn.nextElementSibling ? (btn.nextElementSibling.innerText || "") : "",
        (btn.parentElement && (btn.parentElement.innerText || "").length <= 18) ? btn.parentElement.innerText : "",
      ];
      for (const rawTxt of candidates) {
        const txt = rawTxt.replace(/\s+/g, " ").trim();
        const m = txt.match(/^([\d.,]+\s*[KMBkmb]?)$/) || txt.match(/([\d.,]+\s*[KMBkmb]?)/);
        if (m) {
          const v = C.parseHumanCount(m[1]);
          if (v > 0) return v;
        }
      }
    }
    return 0;
  }

  function extractHotPostsOnce(ownAcc, keywords, requireKeyword, minLikes, minReplies) {
    const ownClean = (ownAcc || "").toLowerCase().replace(/^@/, "");
    const kwList = (Array.isArray(keywords) ? keywords : [])
      .map(k => String(k || "").trim())
      .filter(Boolean);
    const kwNorm = kwList.map(k => {
      const norm = stripDiacritics(k);
      const tokens = norm.split(/\s+/).filter(t => t.length >= 2);
      return { raw: k, norm, tokens };
    });

    const postLinks = [...document.querySelectorAll('a[href*="/post/"]')];
    const results = [];
    const seen = new Set();

    for (const link of postLinks) {
      const rawHref = link.getAttribute("href") || "";
      const pm = rawHref.match(/\/(@[a-zA-Z0-9._]+)\/post\/([a-zA-Z0-9_-]+)/);
      if (!pm) continue;
      const author = pm[1];
      const postId = pm[2];
      const postUrl = `https://www.threads.com/${author}/post/${postId}`;
      if (seen.has(postUrl)) continue;
      if (ownClean && author.toLowerCase().replace(/^@/, "") === ownClean) continue;

      const card = link.closest('div[data-pressable-container="true"], article') || link.parentElement?.parentElement?.parentElement;
      if (!card) continue;

      // Extract clean body text from card
      const lines = (card.innerText || "")
        .split("\n")
        .map(s => s.trim())
        .filter(Boolean);
      const authorNoAt = author.replace(/^@/, "").toLowerCase();
      const filteredLines = lines.filter(ln => {
        const low = ln.toLowerCase();
        if (low === authorNoAt || low === author.toLowerCase()) return false;
        if (/^(follow|following|theo dõi|đang theo dõi|translate|translated|xem bản dịch|see translation|verified|đã xác minh)$/i.test(low)) return false;
        if (/^\d+\s*(?:s|m|h|d|w|giây|phút|giờ|ngày|tuần)$/i.test(low)) return false;
        if (/^[\d.,]+\s*[KMBkmb]?$/.test(low)) return false;
        return true;
      });
      const content = filteredLines.join(" ").replace(/\s+/g, " ").trim().slice(0, 600);
      if (content.length < 15) continue;

      const timeEl = card.querySelector("time");
      const timeLabel = (timeEl?.innerText || timeEl?.getAttribute("datetime") || "").trim();
      const ageMinutes = parseAgeMinutes(timeLabel);

      const likes = parseActionCount(card, ["like", "thích"]);
      const replies = parseActionCount(card, ["reply", "trả lời", "comment", "bình luận"]);
      const reposts = parseActionCount(card, ["repost", "đăng lại"]);

      if (minLikes > 0 && likes < minLikes && replies < minReplies) continue;
      if (minReplies > 0 && replies < minReplies && likes < minLikes) continue;

      let keywordMatched = "";
      if (kwNorm.length) {
        const contentNorm = stripDiacritics(content);
        const hit = kwNorm.find(k =>
          contentNorm.includes(k.norm) || (k.tokens.length > 1 && k.tokens.every(tok => contentNorm.includes(tok)))
        );
        if (hit) keywordMatched = hit.raw;
        else if (requireKeyword) continue;
      }

      seen.add(postUrl);
      const isQuestion = content.includes("?") || /(hỏi|tư vấn|review|nên dùng|có nên|không ạ|ko ạ|giúp|chỗ nào|rcm|recommend)/i.test(content);
      const isGolden = ageMinutes <= 180 && replies <= 40 && (Boolean(keywordMatched) || isQuestion);
      const freshnessBonus = ageMinutes <= 60 ? 120 : (ageMinutes <= 180 ? 70 : (ageMinutes <= 720 ? 25 : (ageMinutes > 1440 ? -50 : 0)));
      const score = replies * 3 + likes + reposts * 2 + (keywordMatched ? 50 : 0) + freshnessBonus + (isQuestion ? 40 : 0);
      results.push({
        platform: "threads",
        post_url: postUrl,
        author_handle: author,
        content,
        keyword_matched: keywordMatched,
        likes,
        replies,
        reposts,
        time_label: timeLabel,
        age_minutes: ageMinutes,
        is_golden: isGolden,
        is_question: isQuestion,
        engagement_score: score,
        account_name: ownAcc,
        scraped_from: window.location.href,
      });
    }
    return results;
  }

  async function scrapeHotFeed(opts = {}) {
    const authState = C.detectAuthState();
    const ownAcc = detectAccountName(authState);
    const keywords = Array.isArray(opts.keywords)
      ? opts.keywords
      : (typeof opts.keyword === "string" && opts.keyword.trim() ? [opts.keyword.trim()] : []);
    const requireKeyword = Boolean(opts.require_keyword);
    const minLikes = Number(opts.min_likes) || 0;
    const minReplies = Number(opts.min_replies) || 0;
    const limit = Math.min(Math.max(Number(opts.limit) || 25, 1), 60);
    const scrollRounds = Math.min(Math.max(Number(opts.scroll_rounds ?? 2), 0), 5);

    const merged = new Map();
    const collect = () => {
      const batch = extractHotPostsOnce(ownAcc, keywords, requireKeyword, minLikes, minReplies);
      for (const item of batch) {
        const prev = merged.get(item.post_url);
        if (!prev || item.engagement_score > prev.engagement_score) {
          merged.set(item.post_url, item);
        }
      }
    };

    collect();
    for (let i = 0; i < scrollRounds; i++) {
      window.scrollBy({ top: Math.round(window.innerHeight * 1.4), behavior: "instant" });
      await C.waitMs(1100);
      collect();
      if (merged.size >= limit * 2) break;
    }

    const items = [...merged.values()]
      .sort((a, b) => (Number(b.is_golden) - Number(a.is_golden)) || (b.engagement_score - a.engagement_score))
      .slice(0, limit);
    const goldenCount = items.filter(i => i.is_golden).length;

    return {
      ok: true,
      platform: "threads",
      auth_state: authState,
      account_name: ownAcc,
      url: window.location.href,
      count: items.length,
      golden_count: goldenCount,
      items,
    };
  }

  function parseAgeMinutes(timeLabel) {
    const s = String(timeLabel || "").trim().toLowerCase();
    if (!s) return 9999;
    const m = s.match(/^(\d+)\s*(s|m|h|d|w|giây|phút|giờ|ngày|tuần)\b/);
    if (m) {
      const n = parseInt(m[1], 10) || 0;
      const u = m[2];
      if (u === "s" || u === "giây") return 1;
      if (u === "m" || u === "phút") return n;
      if (u === "h" || u === "giờ") return n * 60;
      if (u === "d" || u === "ngày") return n * 1440;
      if (u === "w" || u === "tuần") return n * 10080;
    }
    const parsed = Date.parse(timeLabel);
    if (!Number.isNaN(parsed)) {
      return Math.max(1, Math.round((Date.now() - parsed) / 60000));
    }
    return 9999;
  }

  function splitThreadsText(text, maxLen = 480) {
    const raw = String(text || "").trim();
    if (!raw) return [];
    if (raw.length <= maxLen) return [raw];
    const chunks = [];
    let rest = raw;
    while (rest.length > maxLen) {
      let cut = rest.lastIndexOf("\n\n", maxLen);
      if (cut < Math.floor(maxLen * 0.45)) cut = rest.lastIndexOf("\n", maxLen);
      if (cut < Math.floor(maxLen * 0.45)) cut = rest.lastIndexOf(". ", maxLen);
      if (cut < Math.floor(maxLen * 0.45)) cut = rest.lastIndexOf(" ", maxLen);
      if (cut < 1) cut = maxLen;
      chunks.push(rest.slice(0, cut + (rest[cut] === "." ? 1 : 0)).trim());
      rest = rest.slice(cut + 1).trim();
    }
    if (rest) chunks.push(rest);
    return chunks.filter(Boolean);
  }

  function hasVideoMedia(files) {
    if (!Array.isArray(files)) return false;
    return files.some(f => {
      const t = String(f?.type || "").toLowerCase();
      const fn = String(f?.filename || f?.url || "").toLowerCase();
      return t.includes("video") || /\.(mp4|mov|webm|m4v)(\?|$)/.test(fn);
    });
  }

  function scrapeMetrics() {
    const authState = C.detectAuthState();
    const acc = detectAccountName(authState);
    const path = (window.location.pathname || "").replace(/\/+$/, "");
    // ONLY scrape follower/view numbers when standing on an actual /@handle profile page, NEVER from the Home Feed or Activity tab!
    const isProfilePage = /^\/@[A-Za-z0-9._]+$/i.test(path);
    if (!isProfilePage) {
      return {
        platform: "threads",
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
    const body = (document.body?.innerText || "").replace(/\s+/g, " ");
    const followersM = body.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:followers|người theo dõi)/i);
    const viewsM = body.match(/([\d.,]+\s*[KMBkmb]?)\s*(?:recent views|views|lượt xem)/i);
    return {
      platform: "threads",
      auth_state: authState,
      account_name: urlHandle || acc,
      url: window.location.href,
      followers: followersM ? C.parseHumanCount(followersM[1]) : 0,
      views: viewsM ? C.parseHumanCount(viewsM[1]) : 0,
      likes: 0,
      pages_count: 1,
    };
  }

  let _injectBusy = false;
  let _lastInjectSig = "";
  let _lastInjectAt = 0;

  function getComposerDialog() {
    const dialogs = [...document.querySelectorAll('div[role="dialog"]')];
    const withBox = dialogs.find(d => d.querySelector('div[role="textbox"][contenteditable="true"]'));
    return withBox || dialogs[0] || document;
  }

  async function resetOpenComposerDialog() {
    let didReset = false;
    // Step 0: If a "Save / Don't save / Cancel" discard confirmation modal is already open, dismiss it first!
    for (let pass = 0; pass < 2; pass++) {
      const topDlg = [...document.querySelectorAll('div[role="dialog"]')].pop();
      if (!topDlg) break;
      const discardHit = clickExactDialogButton(
        ["don't save", "discard", "bỏ", "xóa bản nháp", "không lưu", "discard thread"],
        topDlg
      );
      if (discardHit) {
        didReset = true;
        await C.waitMs(600);
        continue;
      }
      break;
    }
    const existing = document.querySelector('div[role="dialog"] div[role="textbox"][contenteditable="true"]');
    if (!existing) return didReset;
    const dlg = existing.closest('div[role="dialog"]') || document;
    const cancelBtn = clickExactDialogButton(["cancel", "hủy", "đóng", "close"], dlg);
    if (cancelBtn) {
      didReset = true;
      await C.waitMs(550);
      // Confirm "Don't save" / "Discard" / "Bỏ" if Threads asks to discard draft
      const confirmDlg = [...document.querySelectorAll('div[role="dialog"]')].pop() || document;
      clickExactDialogButton(
        ["don't save", "discard", "bỏ", "xóa bản nháp", "delete", "không lưu", "discard thread"],
        confirmDlg
      );
      await C.waitMs(650);
    }
    return didReset;
  }

  async function injectPost({ caption, media_files, auth_token, platform_meta, auto_submit = false }) {
    const sig = `${String(caption || "").trim().slice(0, 120)}|${(platform_meta?.thread_parts || []).length}|${(media_files || []).length}`;
    if (_injectBusy) {
      return { success: false, submitted: false, error: "Đang có 1 lệnh đăng bài Threads chạy song song — đã chặn để chống đăng trùng." };
    }
    if (auto_submit && sig === _lastInjectSig && (Date.now() - _lastInjectAt) < 20000) {
      return { success: false, submitted: false, error: "Bài giống hệt vừa được gửi cách đây dưới 20 giây — đã chặn để chống đăng đúp." };
    }
    _injectBusy = true;
    try {
    const notes = [];
    const sel = await C.getSelectors("threads");
    const boxSels = sel.textbox_selectors || [
      'div[role="dialog"] div[role="textbox"][contenteditable="true"]',
      'div[role="textbox"][contenteditable="true"]',
      'div[contenteditable="true"]',
    ];
    // Always close any leftover composer dialog so new text NEVER appends onto old draft!
    const clearedOld = await resetOpenComposerDialog();
    if (clearedOld) {
      notes.push("✓ Đã đóng khung soạn bài cũ để tránh dán chồng chữ.");
    }
    if (!document.querySelector('div[role="dialog"] div[role="textbox"][contenteditable="true"]')) {
      const openHit = qFallback(sel.composer_open_selectors, document);
      if (openHit) {
        C.clickElementRobust(openHit);
        notes.push("✓ Đã mở khung New Thread (remote selector).");
        await C.waitMs(950);
      } else {
        const btn = C.clickButtonByText(sel.composer_open_texts || ["what’s new?", "what's new?", "có gì mới?", "new thread", "post"]);
        if (btn) {
          notes.push("✓ Đã mở khung New Thread.");
          await C.waitMs(950);
        }
      }
    }

    // Enforce Threads 500-char limit safely: auto-split long caption or long thread_parts into <= 480-char parts
    const captionChunks = splitThreadsText(caption, 480);
    const firstCaption = captionChunks[0] || "";
    const overflowParts = captionChunks.slice(1).map(t => ({ text: t, media_files: [] }));

    const rawParts = Array.isArray(platform_meta?.thread_parts) ? platform_meta.thread_parts : [];
    const normalizedParts = [...overflowParts];
    const partMediaMap = Array.isArray(platform_meta?.thread_part_media) ? platform_meta.thread_part_media : [];
    rawParts.forEach((p, idx) => {
      const pText = typeof p === "object" && p !== null ? String(p.text || p.caption || "").trim() : String(p || "").trim();
      const pMedia = (typeof p === "object" && p !== null && Array.isArray(p.media_files))
        ? p.media_files
        : (Array.isArray(partMediaMap[idx]) ? partMediaMap[idx] : []);
      const subChunks = splitThreadsText(pText, 480);
      if (!subChunks.length && pMedia.length) {
        normalizedParts.push({ text: "", media_files: pMedia });
      } else {
        subChunks.forEach((chunk, ci) => {
          normalizedParts.push({ text: chunk, media_files: ci === 0 ? pMedia : [] });
        });
      }
    });
    if (captionChunks.length > 1 || normalizedParts.length > rawParts.length) {
      notes.push(`ℹ Tự tách nội dung >480 ký tự thành ${1 + normalizedParts.length} tầng chuẩn giới hạn Threads.`);
    }

    const dialogRoot0 = getComposerDialog();
    let totalMediaAttached = 0;
    let anyVideoAttached = false;

    if (Array.isArray(media_files) && media_files.length) {
      const mNotes = await C.injectMediaFiles(media_files, auth_token, sel.file_input, { root: dialogRoot0, inputIndex: 0 });
      notes.push(...mNotes);
      if (mNotes.some(n => n.startsWith("✓"))) {
        totalMediaAttached += media_files.length;
        if (hasVideoMedia(media_files)) anyVideoAttached = true;
      }
    }
    const cNotes = await C.injectCaptionText(firstCaption, boxSels);
    notes.push(...cNotes);

    // Optional Threads Official Topic Tag (no '#' prefix) — React controlled input + autocomplete confirmation!
    const topicTag = String(platform_meta?.topic_tag || "").trim().replace(/^#+/, "");
    if (topicTag) {
      const setReactTopicInput = async (inp) => {
        inp.focus();
        const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement?.prototype || {}, "value")?.set;
        if (nativeSetter && inp.tagName === "INPUT") {
          nativeSetter.call(inp, topicTag);
        } else {
          document.execCommand("selectAll", false, null);
          if (!document.execCommand("insertText", false, topicTag)) {
            inp.value = topicTag;
          }
        }
        inp.dispatchEvent(new Event("input", { bubbles: true }));
        inp.dispatchEvent(new Event("change", { bubbles: true }));
        await C.waitMs(550);
        // Click first autocomplete topic suggestion pill if Threads popped a listbox, otherwise confirm via Enter
        const opt = document.querySelector('div[role="listbox"] div[role="option"], div[role="listbox"] div[role="button"], ul[role="listbox"] li');
        if (opt && C.clickElementRobust) {
          C.clickElementRobust(opt);
          await C.waitMs(300);
        } else if (typeof KeyboardEvent !== "undefined") {
          inp.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true }));
          inp.dispatchEvent(new KeyboardEvent("keyup", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true }));
          await C.waitMs(250);
        }
      };

      let topicInp = dialogRoot0.querySelector('input[placeholder*="topic" i], input[placeholder*="chủ đề" i], input[aria-label*="topic" i], input[aria-label*="chủ đề" i]')
        || document.querySelector('input[placeholder*="topic" i], input[placeholder*="chủ đề" i], input[aria-label*="topic" i], input[aria-label*="chủ đề" i]');
      if (!topicInp) {
        const topicBtn = C.clickButtonByText(["add a topic", "thêm chủ đề", "topic"], dialogRoot0);
        if (topicBtn) {
          await C.waitMs(450);
          topicInp = dialogRoot0.querySelector('input[placeholder*="topic" i], input[placeholder*="chủ đề" i], input[type="text"], div[role="textbox"][aria-label*="topic" i]');
        }
      }
      if (topicInp) {
        await setReactTopicInput(topicInp);
        notes.push(`✓ Đã gắn & khóa Chủ đề Threads: ${topicTag}`);
      }
    }

    // Multi-part Thread Chain (Tầng 2, 3... with optional per-part image/clip!)
    for (let i = 0; i < normalizedParts.length; i++) {
      const { text: partText, media_files: partMedia } = normalizedParts[i];
      await C.waitMs(450);
      const dialogRoot = getComposerDialog();
      const addBtn = qFallback(sel.add_thread_selectors, dialogRoot)
        || C.clickButtonByText(sel.add_thread_texts || ["add to thread", "thêm vào chuỗi", "add another", "thêm thread"], dialogRoot);
      if (!addBtn) {
        notes.push(`⚠ Không thấy nút 'Thêm vào chuỗi' cho Tầng ${i + 2} — hãy dán tay từ Content Hub.`);
        break;
      }
      if (sel.add_thread_selectors && addBtn.click) C.clickElementRobust(addBtn);
      await C.waitMs(650);
      const allBoxes = [...dialogRoot.querySelectorAll('div[role="textbox"][contenteditable="true"], div[contenteditable="true"]')];
      const targetBox = allBoxes[allBoxes.length - 1];
      if (targetBox && partText) {
        targetBox.focus();
        const ok = document.execCommand("insertText", false, partText);
        if (!ok) {
          targetBox.textContent = partText;
          targetBox.dispatchEvent(new Event("input", { bubbles: true }));
        }
        notes.push(`✓ Đã nối Tầng ${i + 2} vào chuỗi Thread (${partText.length} kt).`);
      } else if (!targetBox) {
        notes.push(`⚠ Không tìm thấy ô nhập Tầng ${i + 2}.`);
      }
      if (Array.isArray(partMedia) && partMedia.length) {
        const pmNotes = await C.injectMediaFiles(partMedia, auth_token, sel.file_input, { root: dialogRoot, inputIndex: -1 });
        notes.push(...pmNotes.map(n => `[Tầng ${i + 2}] ${n}`));
        if (pmNotes.some(n => n.startsWith("✓"))) {
          totalMediaAttached += partMedia.length;
          if (hasVideoMedia(partMedia)) anyVideoAttached = true;
        }
      }
    }

    const expectedMediaCount = (Array.isArray(media_files) ? media_files.length : 0)
      + normalizedParts.reduce((acc, p) => acc + (Array.isArray(p.media_files) ? p.media_files.length : 0), 0);

    // Wait for image/video clip upload & Post button enabled BEFORE submitting!
    let mediaReadyOk = true;
    if (totalMediaAttached > 0 && C.waitForMediaReady) {
      const dialogRoot = getComposerDialog();
      const waitRes = await C.waitForMediaReady(dialogRoot, {
        hasVideo: anyVideoAttached,
        postBtnTexts: sel.dialog_post_texts || ["post", "đăng"],
      });
      const sec = (waitRes.elapsed_ms / 1000).toFixed(1);
      if (waitRes.ready) {
        notes.push(`✓ ${anyVideoAttached ? "Video clip" : "Ảnh"} đã tải lên xong (${sec}s), sẵn sàng đăng.`);
      } else {
        mediaReadyOk = false;
        notes.push(`⚠ Quá thời gian chờ upload ${anyVideoAttached ? "video" : "ảnh"} (${sec}s) — đã chặn tự bấm Post để tránh mất ảnh/clip.`);
      }
    }

    let submitted = false;
    let postedUrl = "";
    let driftDom = null;
    const ownAccBefore = detectAccountName("ok");
    const wantSubmit = Boolean(auto_submit || platform_meta?.auto_submit);
    if (wantSubmit && expectedMediaCount > 0 && (totalMediaAttached < expectedMediaCount || !mediaReadyOk)) {
      notes.push(`⚠ Chặn tự bấm Post: yêu cầu ${expectedMediaCount} file media nhưng chỉ nạp xong ${totalMediaAttached} file (mediaReady=${mediaReadyOk}).`);
    } else if (wantSubmit) {
      await C.waitMs(700);
      const dialogRoot = getComposerDialog();
      const postBtn = clickExactDialogButton(sel.dialog_post_texts || ["post", "đăng"], dialogRoot, sel.dialog_post_selectors);
      if (postBtn) {
        await C.waitMs(anyVideoAttached ? 2800 : 1800);
        const stillOpen = Boolean(document.querySelector('div[role="dialog"] div[role="textbox"][contenteditable="true"]'));
        submitted = !stillOpen;
        if (submitted) {
          _lastInjectSig = sig;
          _lastInjectAt = Date.now();
          // Capture "View / Xem" toast link or newest own post link so Hub gets real post_url!
          for (let attempt = 0; attempt < 4 && !postedUrl; attempt++) {
            const toastLink = document.querySelector('[role="alert"] a[href*="/post/"], [role="status"] a[href*="/post/"]');
            const ownClean = (ownAccBefore || "").replace(/^@/, "").toLowerCase();
            const candidateLinks = toastLink
              ? [toastLink]
              : [...document.querySelectorAll('a[href*="/post/"]')].filter(a => {
                  const h = (a.getAttribute("href") || "").toLowerCase();
                  return ownClean && h.includes(`/@${ownClean}/post/`);
                });
            if (candidateLinks.length) {
              const rawH = candidateLinks[0].getAttribute("href") || "";
              const mUrl = rawH.match(/\/(@[a-zA-Z0-9._]+)\/post\/([a-zA-Z0-9_-]+)/);
              if (mUrl) {
                postedUrl = `https://www.threads.com/${mUrl[1]}/post/${mUrl[2]}`;
                break;
              }
            }
            await C.waitMs(500);
          }
          notes.push(`✓ Đã bấm Post/Đăng và đóng khung thành công${postedUrl ? ` (${postedUrl})` : ""}.`);
        } else {
          notes.push("⚠ Đã bấm Post nhưng khung soạn bài vẫn còn mở — đính kèm DOM để hiệu chỉnh selector.");
          if (C.inspectDom) driftDom = C.inspectDom({ dialog_only: true, limit: 35 });
        }
      } else {
        if (C.reportDomDrift) C.reportDomDrift("threads", "inject_post", "dialog_post_btn");
        if (C.inspectDom) driftDom = C.inspectDom({ dialog_only: true, limit: 35 });
        notes.push("⚠ Không tìm thấy nút Post/Đăng trong khung soạn bài (đã chụp DOM thật gửi về Hub).");
      }
    }
    return {
      success: !(expectedMediaCount > 0 && totalMediaAttached < expectedMediaCount),
      platform: "threads",
      submitted,
      ...(postedUrl ? { post_url: postedUrl } : {}),
      media_count: totalMediaAttached,
      expected_media_count: expectedMediaCount,
      has_video: anyVideoAttached,
      parts_count: 1 + normalizedParts.length,
      notes,
      ...(driftDom ? { dom: driftDom } : {}),
    };
    } finally {
      _injectBusy = false;
    }
  }

  window.CHDrivers.threads = {
    composerUrl: "https://www.threads.com/",
    detectAccountName,
    scrapeNotifications,
    scrapeComments,
    scrapePostMetrics,
    scrapeHotFeed,
    replyComment,
    scrapeMetrics,
    injectPost,
  };
})();
