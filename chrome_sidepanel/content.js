// Content Hub v3 — Content Script Router (dispatches to window.CHDrivers[platform])
(function () {
  if (window.__CH_CONTENT_ROUTER_LOADED__) return;
  window.__CH_CONTENT_ROUTER_LOADED__ = true;
  const C = window.CHCommon;
  const D = window.CHDrivers || {};

  function getDriver(plat) {
    return D[plat] || null;
  }

  chrome.runtime.onMessage.addListener((req, sender, sendResponse) => {
    const plat = C.detectPlatform();
    const driver = getDriver(plat);
    const authState = C.detectAuthState();

    if (req.action === "PING") {
      sendResponse({
        platform: plat,
        url: window.location.href,
        title: document.title,
        auth_state: authState,
        account_name: driver ? driver.detectAccountName(authState) : "",
      });
      return true;
    }

    if (req.action === "EXTRACT_CHANNEL_INFO") {
      sendResponse({
        platform: plat,
        url: window.location.href,
        title: document.title,
        auth_state: authState,
        account_name: driver ? driver.detectAccountName(authState) : "",
        fb_pages: plat === "fb" && driver?.extractPages ? driver.extractPages() : [],
      });
      return true;
    }

    if (req.action === "SCRAPE_NOTIFICATIONS") {
      const res = driver?.scrapeNotifications
        ? driver.scrapeNotifications()
        : { platform: plat, auth_state: authState, url: window.location.href, unread_notifications: C.parseTitleBadgeCount(), unread_messages: 0, items: [] };
      sendResponse(res);
      return true;
    }

    if (req.action === "SCRAPE_METRICS") {
      const res = driver?.scrapeMetrics
        ? driver.scrapeMetrics()
        : { platform: plat, auth_state: authState, url: window.location.href };
      sendResponse(res);
      return true;
    }

    if (req.action === "SCRAPE_POST_METRICS") {
      const res = driver?.scrapePostMetrics
        ? driver.scrapePostMetrics()
        : { ok: false, platform: plat, auth_state: authState, url: window.location.href, views: 0, likes: 0, replies: 0, reposts: 0, comments: [] };
      sendResponse(res);
      return true;
    }

    if (req.action === "SCRAPE_COMMENTS") {
      const limit = Number(req.payload?.limit) || 25;
      if (driver?.scrapeComments) {
        sendResponse(driver.scrapeComments(limit));
      } else {
        const items = [...document.querySelectorAll('article, div[role="article"], li')]
          .map(el => (el.innerText || "").replace(/\s+/g, " ").trim())
          .filter(t => t.length >= 6 && t.length <= 360)
          .slice(0, limit)
          .map(text => ({ text }));
        sendResponse({ platform: plat, auth_state: authState, url: window.location.href, count: items.length, comments: items });
      }
      return true;
    }

    if (req.action === "SCRAPE_HOT_FEED") {
      const run = driver?.scrapeHotFeed
        ? driver.scrapeHotFeed(req.payload || {})
        : Promise.resolve({ ok: false, error: `Chưa hỗ trợ scrapeHotFeed trên nền tảng ${plat || "unknown"}`, items: [] });
      run.then(res => sendResponse(res)).catch(err => sendResponse({ ok: false, error: err.message, items: [] }));
      return true;
    }

    if (req.action === "REPLY_COMMENT") {
      const run = driver?.replyComment
        ? driver.replyComment(req.payload || {})
        : (async () => {
            const { reply_text, auto_submit } = req.payload || {};
            if (!reply_text) return { ok: false, error: "Thiếu reply_text" };
            C.clickButtonByText(["reply", "trả lời", "phản hồi", "comment", "bình luận"]);
            await C.waitMs(700);
            const notes = await C.injectCaptionText(reply_text);
            if (auto_submit) {
              await C.waitMs(350);
              C.clickButtonByText(["post", "đăng", "gửi", "send"]);
            }
            return { ok: true, submitted: !!auto_submit, notes };
          })();
      run.then(res => sendResponse(res)).catch(err => sendResponse({ ok: false, error: err.message }));
      return true;
    }

    if (req.action === "CHECK_SCHEDULED_POSTS") {
      const limit = Number(req.payload?.limit) || 20;
      const res = driver?.scrapeScheduledPosts
        ? driver.scrapeScheduledPosts(limit)
        : { platform: plat, auth_state: authState, url: window.location.href, text_preview: (document.body?.innerText || "").replace(/\s+/g, " ").trim().slice(0, 2500) };
      sendResponse(res);
      return true;
    }

    if (req.action === "SCHEDULE_POST") {
      const payload = req.payload || {};
      const run = driver?.schedulePost
        ? driver.schedulePost(payload)
        : (driver?.injectPost ? driver.injectPost(payload) : Promise.resolve({ success: false, error: "Chưa hỗ trợ schedule_post trên nền tảng này" }));
      run.then(res => sendResponse(res)).catch(err => sendResponse({ success: false, error: err.message }));
      return true;
    }

    if (req.action === "RUN_PLATFORM_SCRIPT") {
      (async () => {
        const payload = req.payload || {};
        const steps = Array.isArray(payload.steps) ? payload.steps : [];
        const notes = [];
        let stepsCompleted = 0;

        for (const step of steps) {
          if (!step || typeof step !== "object") continue;
          const stType = String(step.type || step.action || "").toLowerCase();
          if (stType === "wait") {
            await C.waitMs(Math.min(Math.max(Number(step.ms) || 500, 100), 10000));
            stepsCompleted++;
          } else if (stType === "click" || stType === "click_or_type") {
            const el = step.selector ? document.querySelector(step.selector) : C.clickButtonByText(step.button_text);
            if (!el) throw new Error(`Bước ${stepsCompleted + 1}: không tìm thấy ${step.selector || step.button_text}`);
            if (step.selector) {
              el.scrollIntoView({ behavior: "smooth", block: "center" });
              el.focus();
              el.click();
            }
            if (typeof step.text === "string" && step.text.length > 0) {
              await C.injectCaptionText(step.text, step.selector ? [step.selector] : undefined);
            }
            notes.push(`✓ ${stType}: ${step.button_text || step.selector}`);
            stepsCompleted++;
          } else if (stType === "inject_post") {
            const files = Array.isArray(step.media_files ?? payload.media_files) ? (step.media_files ?? payload.media_files) : [];
            const cap = step.caption ?? payload.caption ?? "";
            const r = driver?.injectPost
              ? await driver.injectPost({ caption: cap, media_files: files, auth_token: payload.auth_token, platform_meta: step.platform_meta || payload.platform_meta || {} })
              : { notes: [...(await C.injectMediaFiles(files, payload.auth_token)), ...(await C.injectCaptionText(cap))] };
            notes.push(...(r.notes || []));
            stepsCompleted++;
          }
        }

        if (!steps.length && (payload.caption || (Array.isArray(payload.media_files) && payload.media_files.length))) {
          const r = driver?.injectPost
            ? await driver.injectPost({ caption: payload.caption || "", media_files: payload.media_files || [], auth_token: payload.auth_token, platform_meta: payload.platform_meta || {} })
            : { notes: [...(await C.injectMediaFiles(payload.media_files || [], payload.auth_token)), ...(await C.injectCaptionText(payload.caption || ""))] };
          notes.push(...(r.notes || []));
          stepsCompleted++;
        }

        return {
          ok: true,
          platform: plat,
          url: window.location.href,
          auth_state: authState,
          account_name: driver ? driver.detectAccountName(authState) : "",
          steps_completed: stepsCompleted,
          notes,
        };
      })()
        .then(res => sendResponse(res))
        .catch(err => sendResponse({ ok: false, error: err.message }));
      return true;
    }

    if (req.action === "INJECT_POST") {
      const payload = req.payload || {};
      const files = Array.isArray(payload.media_files) && payload.media_files.length
        ? payload.media_files
        : (payload.image_url ? [{ url: payload.image_url, filename: payload.filename || "photo.jpg" }] : []);
      const run = driver?.injectPost
        ? driver.injectPost({
            caption: payload.caption || "",
            media_files: files,
            auth_token: payload.auth_token,
            platform_meta: payload.platform_meta || {},
            auto_submit: Boolean(payload.auto_submit),
            channel_name: payload.channel_name || "",
            schedule_date: payload.schedule_date || "",
            schedule_time: payload.schedule_time || "",
          })
        : (async () => {
            const mNotes = await C.injectMediaFiles(files, payload.auth_token);
            const cNotes = await C.injectCaptionText(payload.caption || "");
            return { success: true, platform: plat, notes: [...mNotes, ...cNotes] };
          })();
      run.then(res => sendResponse(res)).catch(err => sendResponse({ success: false, error: err.message }));
      return true;
    }

    if (req.action === "EXTRACT_GEMINI_DRAFT") {
      const run = driver?.extractLatestDraft
        ? driver.extractLatestDraft(req.payload || {})
        : Promise.resolve({ ok: false, error: `Tab hiện tại (${plat || "khác"}) không phải Gemini Web.` });
      run.then(res => sendResponse(res)).catch(err => sendResponse({ ok: false, error: err?.message || String(err) }));
      return true;
    }

    if (req.action === "GEMINI_FILL_PROMPT") {
      const run = driver?.fillPromptAndSend
        ? driver.fillPromptAndSend(req.payload || {})
        : Promise.resolve({ ok: false, error: `Tab hiện tại (${plat || "khác"}) không phải Gemini Web.` });
      run.then(res => sendResponse(res)).catch(err => sendResponse({ ok: false, error: err?.message || String(err) }));
      return true;
    }

    if (req.action === "READ_GEMINI_RESPONSE") {
      const res = driver?.readLatestResponse
        ? driver.readLatestResponse(req.payload || {})
        : { ok: false, error: `Tab hiện tại (${plat || "khác"}) không phải Gemini Web.` };
      sendResponse(res);
      return true;
    }

    if (req.action === "INSPECT_DOM") {
      const res = C.inspectDom
        ? C.inspectDom(req.payload || {})
        : { ok: false, error: "inspectDom chưa sẵn sàng" };
      sendResponse(res);
      return true;
    }

    if (req.action === "READ_PAGE") {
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
      const fullBodyText = (document.body?.innerText || "").replace(/\s+/g, " ").trim();
      const fromEnd = Boolean(req.payload?.from_end);
      sendResponse({
        platform: plat,
        url: window.location.href,
        title: document.title,
        auth_state: authState,
        account_name: driver ? driver.detectAccountName(authState) : "",
        total_chars: fullBodyText.length,
        text_preview: fromEnd ? fullBodyText.slice(-maxChars) : fullBodyText.slice(0, maxChars),
        buttons: Array.from(new Set(buttons)),
        inputs,
      });
      return true;
    }

    if (req.action === "CLICK_OR_TYPE") {
      const { selector, button_text, text } = req.payload || {};
      let el = selector ? document.querySelector(selector) : null;
      if (!el && button_text) {
        el = C.clickButtonByText(button_text);
        if (!el) {
          sendResponse({ ok: false, error: `Không tìm thấy phần tử (${button_text})` });
          return true;
        }
      } else if (el) {
        if (C.clickElementRobust) C.clickElementRobust(el);
        else {
          el.scrollIntoView({ behavior: "smooth", block: "center" });
          el.focus();
          el.click();
        }
      } else {
        sendResponse({ ok: false, error: `Không tìm thấy phần tử (${selector || "trống"})` });
        return true;
      }
      if (typeof text === "string" && text.length > 0) {
        try { el.focus(); } catch (_) {}
        const ok = document.execCommand("insertText", false, text);
        if (!ok || !(el.innerText || el.value || "").trim()) {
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
})();
