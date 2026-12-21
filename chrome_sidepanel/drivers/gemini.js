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
      '[data-message-author-role="model"]',
      '[data-message-author="model"]',
      '[data-testid*="model-response" i]',
      '[data-test-id*="model-response" i]',
      "response-container",
      "message-content",
      ".model-response-text",
    ];
    for (const sel of selectors) {
      const list = [...document.querySelectorAll(sel)].filter(el => {
        if (el.closest("nav, aside, [role='navigation']")) return false;
        return (el.innerText || "").trim().length >= 25;
      });
      if (list.length) return list;
    }

    // Structural fallback for Gemini React / Base-UI DOM:
    // Anchor on each model response's feedback button (thumb_up / Good response / Phản hồi hay)
    const allBtns = [...document.querySelectorAll("button")].filter(b => {
      if (b.closest("nav, aside, [role='navigation']")) return false;
      const aria = (b.getAttribute("aria-label") || "").toLowerCase();
      const txt = (b.innerText || b.textContent || "").trim().toLowerCase();
      return (
        aria.includes("good response") ||
        aria.includes("phản hồi hay") ||
        aria.includes("phản hồi tốt") ||
        aria.includes("thumbs up") ||
        txt === "thumb_up" ||
        txt.startsWith("thumb_up")
      );
    });

    if (allBtns.length) {
      const btnSet = new Set(allBtns);
      const turns = [];
      const seen = new Set();
      for (const btn of allBtns) {
        let cur = btn.parentElement;
        let best = null;
        while (cur && cur !== document.body && cur.tagName !== "MAIN") {
          // Stop if ancestor spans multiple model turns or includes the prompt input box
          let countInside = 0;
          for (const other of btnSet) {
            if (cur.contains(other)) countInside++;
          }
          if (countInside > 1) break;
          if (cur.querySelector('rich-textarea, [contenteditable="true"], textarea')) break;
          // Stop if ancestor contains a user-prompt copy/edit cluster AND significantly more text?
          // Keep the highest clean single-turn wrapper that contains actual response text
          const txtLen = (cur.innerText || "").trim().length;
          if (txtLen >= 25) best = cur;
          cur = cur.parentElement;
        }
        if (best && !seen.has(best)) {
          seen.add(best);
          turns.push(best);
        }
      }
      if (turns.length) return turns;
    }

    // Streaming / ultimate fallback: look for markdown/article blocks inside <main>
    const mainRoot = document.querySelector("main, [role='main']");
    if (mainRoot) {
      const mdBlocks = [...mainRoot.querySelectorAll("article, [class*='markdown' i], [class*='response' i]")]
        .filter(el => !el.closest("nav, aside, form") && !el.querySelector('rich-textarea, [contenteditable="true"]') && (el.innerText || "").trim().length >= 30);
      if (mdBlocks.length) {
        // Deduplicate nested elements: keep outermost unique blocks
        return mdBlocks.filter(el => !mdBlocks.some(other => other !== el && other.contains(el)));
      }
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

  function htmlTableToMarkdown(tableEl) {
    const rows = [...tableEl.querySelectorAll("tr")];
    if (!rows.length) return "";
    const matrix = rows.map(tr =>
      [...tr.querySelectorAll("th, td")].map(cell =>
        (cell.innerText || cell.textContent || "").replace(/\s+/g, " ").replace(/\|/g, "\\|").trim()
      )
    ).filter(r => r.some(Boolean));
    if (!matrix.length) return "";
    const colCount = Math.max(...matrix.map(r => r.length));
    const norm = matrix.map(r => {
      const copy = r.slice();
      while (copy.length < colCount) copy.push("");
      return copy;
    });
    const out = [
      "| " + norm[0].join(" | ") + " |",
      "| " + norm[0].map(() => "---").join(" | ") + " |",
      ...norm.slice(1).map(r => "| " + r.join(" | ") + " |"),
    ];
    return out.join("\n");
  }

  function extractCleanResponseText(turnEl) {
    if (!turnEl) return { text: "", tables: [] };
    // Prefer the markdown body container inside <model-response> so UI buttons/chrome are excluded
    const contentRoot =
      turnEl.querySelector(".markdown, .model-response-text, message-content .markdown, message-content") ||
      turnEl;
    const clone = contentRoot.cloneNode(true);
    // Strip Gemini UI chrome (tool chips, feedback buttons, copy buttons, thinking toggles, sr-only, image source captions)
    clone.querySelectorAll(
      "button, mat-icon, svg, script, style, figcaption, .response-footer, .feedback-buttons, .table-footer, .export-sheets-button, .cdk-visually-hidden, [aria-hidden='true']"
    ).forEach(n => n.remove());

    // Convert HTML <table> blocks in-place into clean Markdown pipe tables before reading text
    const tables = [];
    clone.querySelectorAll("table").forEach(tbl => {
      const md = htmlTableToMarkdown(tbl);
      if (md) {
        tables.push(md);
        const pre = document.createElement("pre");
        pre.textContent = "\n" + md + "\n";
        tbl.replaceWith(pre);
      }
    });

    // Preserve paragraph & list line breaks reliably (detached cloneNode has no layout so innerText collapses <p>/<li>)
    clone.querySelectorAll("br").forEach(br => br.replaceWith("\n"));
    clone.querySelectorAll("li").forEach(li => {
      li.prepend("• ");
      li.append("\n");
    });
    clone.querySelectorAll("p, h1, h2, h3, h4, h5, blockquote, pre").forEach(blk => {
      blk.append("\n\n");
    });

    const rawText = (clone.textContent || "")
      .replace(/\r/g, "")
      .replace(/[ \t]+\n/g, "\n")
      .replace(/\n{3,}/g, "\n\n")
      .trim();
    return { text: rawText, tables };
  }

  function isGeminiGenerating() {
    const stopSelectors = [
      'button[aria-label*="Stop" i]',
      'button[aria-label*="Dừng" i]',
      'button.stop-button',
      '[data-test-id="stop-button"]',
    ];
    for (const sel of stopSelectors) {
      const b = document.querySelector(sel);
      if (b && !b.disabled && (!C.isVisibleEl || C.isVisibleEl(b))) {
        return true;
      }
    }
    return false;
  }

  function readLatestResponse(opts = {}) {
    const maxChars = Math.min(Math.max(Number(opts.max_chars) || 120000, 1000), 250000);
    const allTurns = Boolean(opts.all_turns);
    const lastN = Math.min(Math.max(Number(opts.last_n) || 1, 1), 20);
    const turns = findModelTurnElements();
    const generating = isGeminiGenerating();

    if (!turns.length) {
      // Fallback: extract clean <main> text (minus composer & nav) so Anti is never blind even during streaming
      const mainEl = document.querySelector("main, [role='main']");
      if (mainEl) {
        const clone = mainEl.cloneNode(true);
        clone.querySelectorAll("nav, aside, form, rich-textarea, [contenteditable='true'], button, svg, mat-icon, script, style").forEach(n => n.remove());
        const mainText = (clone.innerText || clone.textContent || "").replace(/\r/g, "").replace(/\n{3,}/g, "\n\n").trim();
        if (mainText.length >= 30) {
          return {
            ok: true,
            platform: "gemini",
            fallback_mode: "main_container",
            url: window.location.href,
            title: document.title,
            total_turns: 1,
            returned_turns: 1,
            is_generating: generating,
            char_count: mainText.length,
            truncated: mainText.length > maxChars,
            text: mainText.slice(0, maxChars),
            tables_markdown: [],
          };
        }
      }
      return {
        ok: false,
        error: "Chưa tìm thấy phản hồi nào của Gemini trong tab này.",
        url: window.location.href,
        title: document.title,
        total_turns: 0,
        is_generating: generating,
      };
    }

    const selected = allTurns ? turns : turns.slice(-lastN);
    const blocks = [];
    const allTables = [];
    selected.forEach((el, idx) => {
      const parsed = extractCleanResponseText(el);
      if (parsed.text) {
        blocks.push(selected.length > 1 ? `=== TURN ${turns.length - selected.length + idx + 1} ===\n${parsed.text}` : parsed.text);
      }
      if (parsed.tables.length) allTables.push(...parsed.tables);
    });

    const fullText = blocks.join("\n\n").trim();
    const truncated = fullText.length > maxChars;
    return {
      ok: Boolean(fullText),
      platform: "gemini",
      url: window.location.href,
      title: document.title,
      total_turns: turns.length,
      returned_turns: selected.length,
      is_generating: generating,
      char_count: fullText.length,
      truncated,
      text: truncated ? fullText.slice(0, maxChars) : fullText,
      tables_markdown: allTables,
    };
  }

  async function fillPromptAndSend({ prompt, auto_submit = true } = {}) {
    const text = String(prompt || "").trim();
    if (!text) return { ok: false, error: "Thiếu nội dung prompt." };

    const boxSelectors = [
      'div[aria-label="Enter a prompt for Gemini"]',
      'div[aria-label*="Enter a prompt" i]',
      'div[aria-label*="Hỏi Gemini" i]',
      'div[aria-label*="câu lệnh" i]',
      'rich-textarea div[role="textbox"][contenteditable="true"]',
      'rich-textarea div[contenteditable="true"]',
      'div[role="textbox"][contenteditable="true"]',
    ];

    let box = null;
    const start = Date.now();
    while (Date.now() - start < 12000) {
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

    // Focus robustly inside rich-textarea before inserting multiline prompt
    box.scrollIntoView({ behavior: "instant", block: "center" });
    box.click();
    box.focus();
    await C.waitMs(200);

    // Clear any stale placeholder text & select contents
    try {
      const range = document.createRange();
      range.selectNodeContents(box);
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
    } catch (_) {}

    try {
      document.execCommand("insertText", false, text);
    } catch (_) {}

    await C.waitMs(150);
    let currentLen = (box.innerText || box.textContent || "").trim().length;
    if (currentLen < Math.min(text.length, 12)) {
      if (C.injectCaptionText) {
        await C.injectCaptionText(text, [boxSelectors[0], 'div[role="textbox"][contenteditable="true"]']);
      }
      await C.waitMs(120);
      currentLen = (box.innerText || box.textContent || "").trim().length;
    }
    if (currentLen < Math.min(text.length, 12)) {
      box.textContent = text;
      box.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText", data: text }));
      box.dispatchEvent(new Event("change", { bubbles: true }));
      currentLen = (box.innerText || box.textContent || "").trim().length;
    }

    const insertedLenBeforeSend = currentLen;
    await C.waitMs(300);
    let submitted = false;
    if (auto_submit) {
      const sendSelectors = [
        'button[aria-label="Send message"]',
        'button[aria-label="Gửi tin nhắn"]',
        'button[aria-label*="Send" i]',
        'button[aria-label*="Gửi" i]',
        'button.send-button',
        'button[data-test-id="send-button"]',
      ];
      const waitStart = Date.now();
      let sendBtn = null;
      while (Date.now() - waitStart < 4500) {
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
        box.focus();
        box.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true }));
        submitted = true;
      }
    }

    return {
      ok: true,
      submitted,
      prompt_len: text.length,
      inserted_len: insertedLenBeforeSend,
      url: window.location.href,
    };
  }

  window.CHDrivers.gemini = {
    detectAccountName,
    parseThreadsDraftFromText,
    extractLatestDraft,
    readLatestResponse,
    fillPromptAndSend,
  };
})();
