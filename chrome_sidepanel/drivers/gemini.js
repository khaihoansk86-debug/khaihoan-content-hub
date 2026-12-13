// Content Hub v3.6 — Gemini Web Driver (Extract Threads Chain + Generated Images -> Instant Publish)
(function () {
  const C = window.CHCommon;

  function detectAccountName(authState) {
    if (authState !== "ok") return "";
    const btn = document.querySelector('a[aria-label*="@"], button[aria-label*="@"]');
    const m = (btn?.getAttribute("aria-label") || "").match(/([a-zA-Z0-9._+-]+@[a-zA-Z0-9.-]+)/);
    return m ? m[1] : "gemini_web";
  }

  function cleanNoiseLines(rawText) {
    let txt = String(rawText || "").replace(/\r\n/g, "\n").trim();
    // Cut off trailing Gemini suggestions / branding promo blocks
    const stopMarkers = [
      /\n\s*(?:Gợi ý đăng bài|Lưu ý đăng bài|Khung giờ gợi ý|Bạn có thể tạo bộ nhận diện thương hiệu|Bắt đầu một phong cách thương hiệu mới|Posting tips|Suggested posting time)\s*:?/i,
    ];
    for (const re of stopMarkers) {
      const idx = txt.search(re);
      if (idx > 60) {
        txt = txt.slice(0, idx).trim();
      }
    }
    const noiseLine = /^(?:Chỉnh sửa|Edit|Copy|Sao chép|Nghe|Listen|Share|Chia sẻ|Để sau|Bắt đầu|Show drafts|Hiển thị bản nháp|Gemini đã nói|Gemini said|Tải xuống|Download)$/i;
    return txt
      .split("\n")
      .map(l => l.trim())
      .filter(l => !noiseLine.test(l))
      .join("\n")
      .replace(/\n{3,}/g, "\n\n")
      .trim();
  }

  function parseThreadsDraftFromText(rawText) {
    const cleaned = cleanNoiseLines(rawText);
    if (!cleaned) {
      return { caption: "", thread_parts: [], topic_tag: "", title: "", raw_cleaned: "" };
    }

    // Extract optional explicit Topic Tag if Gemini wrote one
    let topicTag = "";
    const tagMatch = cleaned.match(/(?:Topic\s*Tag|Chủ\s*đề\s*Threads|Chủ\s*đề|Thẻ\s*chủ\s*đề)\s*[:：]\s*([^\n]{2,50})/i);
    if (tagMatch) {
      topicTag = tagMatch[1].replace(/[*#`"'[\]()]/g, "").trim();
    }

    // Split by Thread 1 / Tầng 1 / Post 1 / Bài 1 / Phần 1 markers
    const headerRe = /(?:^|\n)\s*(?:[*_#>\-•\d.]*\s*)(?:Thread|Tầng|Post|Bài|Phần|Slide)\s*(\d+)\s*(?:\([^)\n]{0,60}\))?\s*[:：\-–—]?\s*/gi;
    const matches = [...cleaned.matchAll(headerRe)];

    let parts = [];
    if (matches.length >= 1) {
      for (let i = 0; i < matches.length; i++) {
        const start = matches[i].index + matches[i][0].length;
        const end = i + 1 < matches.length ? matches[i + 1].index : cleaned.length;
        let body = cleaned.slice(start, end).trim();
        // Strip leading markdown bold/quotes or leftover "(Hook + Ảnh 1):"
        body = body
          .replace(/^(?:\*\*|__)+|(?:\*\*|__)+$/g, "")
          .replace(/^(?:Topic\s*Tag|Chủ\s*đề\s*Threads|Chủ\s*đề)\s*[:：][^\n]*\n?/gim, "")
          .replace(/\n{3,}/g, "\n\n")
          .trim();
        if (body.length >= 10) parts.push(body);
      }
    } else {
      // Fallback: strip introductory lead-in sentence ("Dưới đây là...") and use paragraphs
      let body = cleaned.replace(/^Dưới đây là[^\n]*[:：]\s*\n+/i, "").trim();
      body = body.replace(/^(?:Topic\s*Tag|Chủ\s*đề\s*Threads|Chủ\s*đề)\s*[:：][^\n]*\n?/gim, "").trim();
      if (body.length >= 10) {
        parts = body.split(/\n\s*---+\s*\n/).map(p => p.trim()).filter(p => p.length >= 10);
      }
    }

    // Deduplicate identical consecutive parts
    const deduped = [];
    for (const p of parts) {
      if (!deduped.length || deduped[deduped.length - 1].toLowerCase() !== p.toLowerCase()) {
        deduped.push(p);
      }
    }

    const caption = deduped[0] || "";
    const thread_parts = deduped.slice(1);

    // Sensible skincare default Topic Tag when content is clearly skincare/acne & no explicit tag
    if (!topicTag && /(skincare|bha|aha|retinol|niacinamide|b5|peel|mụn|dưỡng ẩm|chống nắng|dược sĩ|lỗ chân lông|phục hồi da)/i.test(cleaned)) {
      topicTag = "Skin Care Threads";
    }

    const title = caption.split("\n")[0].slice(0, 75) || "Bài Threads từ Gemini Web";
    return { caption, thread_parts, topic_tag: topicTag, title, raw_cleaned: cleaned };
  }

  function isGeneratedContentImage(img) {
    if (!img || !img.src) return false;
    const src = String(img.src || "");
    if (!src || src.startsWith("data:image/svg")) return false;
    // Skip Google profile avatars, favicons, tiny UI icons
    if (/googleusercontent\.com\/a\/|gstatic\.com\/images\/branding|favicon|avatar|emoji/i.test(src)) return false;
    const w = img.naturalWidth || img.getBoundingClientRect?.().width || 0;
    const h = img.naturalHeight || img.getBoundingClientRect?.().height || 0;
    if (w < 140 || h < 140) return false;
    return true;
  }

  async function imageElToMediaEntry(img, idx) {
    const src = img.currentSrc || img.src || "";
    const fallbackName = `gemini_img_${idx + 1}.png`;

    // 1. Try direct in-page fetch with Google session cookies
    try {
      const resp = await fetch(src, { credentials: "include" });
      if (resp.ok) {
        const blob = await resp.blob();
        if (blob && blob.size > 2000) {
          const mime = blob.type || "image/png";
          const ext = mime.includes("jpeg") || mime.includes("jpg") ? "jpg" : (mime.includes("webp") ? "webp" : "png");
          const buf = await blob.arrayBuffer();
          const bytes = new Uint8Array(buf);
          let bin = "";
          const CHUNK = 0x8000;
          for (let i = 0; i < bytes.length; i += CHUNK) {
            bin += String.fromCharCode.apply(null, bytes.subarray(i, i + CHUNK));
          }
          return {
            base64: btoa(bin),
            mime,
            type: "image",
            filename: `gemini_img_${idx + 1}.${ext}`,
            url: src,
            source: "gemini_dom_fetch",
          };
        }
      }
    } catch (_) {}

    // 2. Fallback: canvas draw (if image is same-origin or CORS-anonymous)
    try {
      const w = img.naturalWidth || img.width;
      const h = img.naturalHeight || img.height;
      if (w >= 140 && h >= 140) {
        const canvas = document.createElement("canvas");
        canvas.width = w;
        canvas.height = h;
        const ctx = canvas.getContext("2d");
        ctx.drawImage(img, 0, 0, w, h);
        const dataUrl = canvas.toDataURL("image/png");
        const b64 = dataUrl.split(",")[1];
        if (b64 && b64.length > 2000) {
          return {
            base64: b64,
            mime: "image/png",
            type: "image",
            filename: fallbackName,
            url: src,
            source: "gemini_canvas",
          };
        }
      }
    } catch (_) {}

    // 3. Final fallback: pass URL to Extension Service Worker (FETCH_MEDIA_BLOB has full host permissions & cookies!)
    return {
      url: src,
      type: "image",
      filename: fallbackName,
      source: "gemini_url_sw",
    };
  }

  function findModelTurnElements() {
    const selectors = [
      "model-response",
      "response-container",
      "message-content",
      '[data-message-author-role="model"]',
      ".model-response-text",
    ];
    for (const sel of selectors) {
      const list = [...document.querySelectorAll(sel)].filter(el => (el.innerText || "").trim().length >= 30);
      if (list.length) return list;
    }
    return [];
  }

  async function extractLatestDraft(opts = {}) {
    const turns = findModelTurnElements();
    let bestTurn = null;
    let bestParsed = null;

    // Walk backwards from latest model response to find the newest real post/thread draft
    for (let i = turns.length - 1; i >= 0; i--) {
      const el = turns[i];
      const text = el.innerText || "";
      // Skip short refusals if an earlier turn has the actual Thread draft
      const parsed = parseThreadsDraftFromText(text);
      const hasThreadHeaders = /(?:Thread|Tầng|Post|Bài)\s*1\b/i.test(text);
      if (parsed.caption && (hasThreadHeaders || parsed.thread_parts.length > 0)) {
        bestTurn = el;
        bestParsed = parsed;
        break;
      }
      if (!bestParsed && parsed.caption && parsed.caption.length >= 40 && !/không thể trực tiếp đăng|cannot directly post/i.test(text)) {
        bestTurn = el;
        bestParsed = parsed;
      }
    }

    // Ultimate fallback: parse whole visible chat body if custom tags changed
    if (!bestParsed) {
      const bodyText = document.body?.innerText || "";
      const parsed = parseThreadsDraftFromText(bodyText);
      if (parsed.caption) {
        bestTurn = document.querySelector("main") || document.body;
        bestParsed = parsed;
      }
    }

    if (!bestParsed || !bestParsed.caption) {
      return {
        ok: false,
        error: "Không tìm thấy nội dung bài viết trong tab Gemini Web đang mở.",
        url: window.location.href,
      };
    }

    // Collect generated images from the winning turn (or its closest turn wrapper)
    const imgScope = bestTurn?.closest?.("model-response, response-container, .conversation-container") || bestTurn || document.body;
    const rawImgs = [...imgScope.querySelectorAll("img")].filter(isGeneratedContentImage);
    const seenSrc = new Set();
    const uniqueImgs = [];
    for (const im of rawImgs) {
      const key = (im.currentSrc || im.src || "").split("?")[0];
      if (!key || seenSrc.has(key)) continue;
      seenSrc.add(key);
      uniqueImgs.push(im);
      if (uniqueImgs.length >= 10) break;
    }

    const media_files = [];
    for (let i = 0; i < uniqueImgs.length; i++) {
      const entry = await imageElToMediaEntry(uniqueImgs[i], i);
      if (entry) media_files.push(entry);
    }

    // Determine media placement: default "carousel" (all images on Thread 1), or "per_part" if requested
    const mediaMode = opts.media_mode === "per_part" ? "per_part" : "carousel";
    let firstMedia = media_files;
    let threadPartMedia = [];
    if (mediaMode === "per_part" && media_files.length > 1 && bestParsed.thread_parts.length > 0) {
      firstMedia = [media_files[0]];
      threadPartMedia = bestParsed.thread_parts.map((_, idx) =>
        media_files[idx + 1] ? [media_files[idx + 1]] : []
      );
    }

    return {
      ok: true,
      platform: "gemini",
      source_url: window.location.href,
      title: bestParsed.title,
      caption: bestParsed.caption,
      thread_parts: bestParsed.thread_parts,
      topic_tag: opts.topic_tag || bestParsed.topic_tag || "Skin Care Threads",
      media_mode: mediaMode,
      media_files: firstMedia,
      thread_part_media: threadPartMedia,
      total_images: media_files.length,
    };
  }

  async function fillPromptAndSend({ prompt, auto_submit = true } = {}) {
    const text = String(prompt || "").trim();
    if (!text) return { ok: false, error: "Thiếu nội dung prompt." };

    const boxSelectors = [
      'div[aria-label="Enter a prompt for Gemini"]',
      'div[aria-label*="Enter a prompt" i]',
      'div[aria-label*="câu lệnh" i]',
      'rich-textarea div[role="textbox"][contenteditable="true"]',
      'rich-textarea div[contenteditable="true"]',
      'div[role="textbox"][contenteditable="true"]',
    ];

    let box = null;
    const start = Date.now();
    while (Date.now() - start < 9000) {
      for (const sel of boxSelectors) {
        const el = document.querySelector(sel);
        if (el && (!C.isVisibleEl || C.isVisibleEl(el))) {
          box = el;
          break;
        }
      }
      if (box) break;
      await C.waitMs(300);
    }

    if (!box) {
      return { ok: false, error: "Không tìm thấy ô nhập prompt trên Gemini Web." };
    }

    box.focus();
    await C.waitMs(150);
    const inserted = document.execCommand("insertText", false, text);
    if (!inserted || !(box.innerText || "").trim()) {
      box.textContent = text;
      box.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: text }));
      box.dispatchEvent(new Event("change", { bubbles: true }));
    }

    let submitted = false;
    if (auto_submit) {
      const sendSelectors = [
        'button[aria-label="Send message"]',
        'button[aria-label*="Send" i]',
        'button[aria-label*="Gửi" i]',
        'button.send-button',
        'button[data-test-id="send-button"]',
      ];
      const waitStart = Date.now();
      let sendBtn = null;
      while (Date.now() - waitStart < 3500) {
        for (const sel of sendSelectors) {
          const b = document.querySelector(sel);
          if (b && !b.disabled && b.getAttribute("aria-disabled") !== "true" && (!C.isVisibleEl || C.isVisibleEl(b))) {
            sendBtn = b;
            break;
          }
        }
        if (sendBtn) break;
        await C.waitMs(200);
      }
      if (sendBtn) {
        if (C.clickElementRobust) C.clickElementRobust(sendBtn);
        else sendBtn.click();
        submitted = true;
      } else {
        // Fallback: dispatch Enter key on textbox
        box.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true }));
        submitted = true;
      }
    }

    return { ok: true, submitted, prompt_len: text.length, url: window.location.href };
  }

  window.CHDrivers.gemini = {
    detectAccountName,
    parseThreadsDraftFromText,
    extractLatestDraft,
    fillPromptAndSend,
  };
})();
