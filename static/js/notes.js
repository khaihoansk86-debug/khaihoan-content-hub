// MODULE 4: DUAL NOTES WORKSPACE (USER PRIVATE + SHOP PROFILE NOTES)
    // =================================================================
    let NOTES_CACHE = [];
    let ACTIVE_NOTE_ID = null;
    let NOTE_PEEK_OPEN = false;
    let NOTE_PEEK_FULLSCREEN = false;
    let NOTE_PEEK_WIDTH = Number(localStorage.getItem('kh_note_peek_w') || 780);
    let NOTES_CTX = { scope: 'personal', profileId: '' };
    let NOTE_VIEW_MODE = 'read'; // 'read' | 'edit'
    let NOTES_FILTER_Q = '';
    let NOTES_FILTER_CAT = '';
    const NOTE_CAT_LABELS = { note: 'Ghi chú', structure: 'Cấu trúc', checklist: 'Checklist', sop: 'Quy trình / SOP' };

    function _renderNoteMarkdown(rawText) {
      const lines = String(rawText || '').replace(/\r/g, '').split('\n');
      const inlineFmt = s => esc(s)
        .replace(/`([^`]+)`/g, '<code style="background:rgba(59,130,246,0.14);color:#93c5fd;padding:1px 6px;border-radius:5px;font-size:12px;">$1</code>')
        .replace(/\*\*([^*]+)\*\*/g, '<strong style="color:#f8fafc;font-weight:700;">$1</strong>')
        .replace(/\*([^*]+)\*/g, '<em style="color:#cbd5e1;">$1</em>');
      let html = '';
      let listStack = [];
      const closeLists = (toDepth = 0) => {
        while (listStack.length > toDepth) {
          html += `</${listStack.pop()}>`;
        }
      };
      for (const rawLine of lines) {
        const line = rawLine.trimEnd();
        const trimmed = line.trim();
        if (!trimmed) {
          closeLists(0);
          html += '<div style="height:8px;"></div>';
          continue;
        }
        if (/^---+$/.test(trimmed)) {
          closeLists(0);
          html += '<hr style="border:none;border-top:1px solid var(--border);margin:14px 0;">';
          continue;
        }
        const hMatch = trimmed.match(/^(#{1,3})\s+(.+)$/);
        if (hMatch) {
          closeLists(0);
          const lvl = hMatch[1].length;
          if (lvl === 1) {
            html += `<h2 style="font-size:18px;font-weight:800;color:#f8fafc;margin:14px 0 8px;padding-bottom:6px;border-bottom:1px solid var(--border);">${inlineFmt(hMatch[2])}</h2>`;
          } else if (lvl === 2) {
            html += `<h3 style="font-size:15px;font-weight:700;color:#93c5fd;margin:16px 0 6px;">${inlineFmt(hMatch[2])}</h3>`;
          } else {
            html += `<h4 style="font-size:13.5px;font-weight:700;color:#e2e8f0;margin:11px 0 4px;">${inlineFmt(hMatch[2])}</h4>`;
          }
          continue;
        }
        if (trimmed.startsWith('> ')) {
          closeLists(0);
          html += `<div style="background:rgba(10,132,255,0.08);border:1px solid rgba(10,132,255,0.22);padding:9px 12px;border-radius:8px;margin:8px 0;color:#dbeafe;font-size:13px;line-height:1.65;">${inlineFmt(trimmed.slice(2))}</div>`;
          continue;
        }
        const liMatch = line.match(/^(\s*)([-+*])\s+(.+)$/);
        if (liMatch) {
          const depth = liMatch[1].length >= 2 ? 2 : 1;
          while (listStack.length > depth) html += `</${listStack.pop()}>`;
          while (listStack.length < depth) {
            html += `<ul style="margin:4px 0;padding-left:${listStack.length === 0 ? 18 : 20}px;display:flex;flex-direction:column;gap:4px;">`;
            listStack.push('ul');
          }
          html += `<li style="color:#cbd5e1;font-size:13.2px;line-height:1.68;">${inlineFmt(liMatch[3])}</li>`;
          continue;
        }
        closeLists(0);
        html += `<p style="margin:4px 0;color:#cbd5e1;font-size:13.3px;line-height:1.7;">${inlineFmt(trimmed)}</p>`;
      }
      closeLists(0);
      return html || '<div style="color:var(--text-dim);font-size:13px;">Chưa có nội dung. Bấm <b>Sửa</b> để bắt đầu viết.</div>';
    }

    let _NOTES_REQ_SEQ = 0;
    const _NOTES_MEM_CACHE = {};

    function _getNotesMount() {
      if (NOTES_CTX.scope === 'ops_ads' && $('opsAdsNotesMount')) return $('opsAdsNotesMount');
      return $('dbViewMount');
    }

    function _syncOpsAdsNotesCount(list) {
      if (NOTES_CTX.scope !== 'ops_ads') return;
      const cnt = Array.isArray(list) ? list.length : 0;
      if (typeof OPS_CACHE === 'object' && OPS_CACHE) {
        OPS_CACHE.ads_notes = list;
        if (OPS_CACHE.stats) OPS_CACHE.stats.ads_board_total = cnt;
      }
      if ($('countOpsAdsFb')) $('countOpsAdsFb').textContent = String(cnt);
      if ($('opsAdsNotesCountChip')) $('opsAdsNotesCountChip').textContent = String(cnt);
    }

    function _isStillOnNotesTab(scope, profileId) {
      if (scope === 'personal') return CURRENT_PAGE === 'private_notes';
      if (scope === 'ops_ads') {
        return CURRENT_PAGE === 'operation'
          && typeof OPS_SUBTAB !== 'undefined' && OPS_SUBTAB === 'ads_fb'
          && (typeof ADS_FB_VIEW_MODE === 'undefined' || ADS_FB_VIEW_MODE === 'notes');
      }
      return SHOP_SUBTAB === 'shop_notes' && CURRENT_PAGE === (profileId || '');
    }

    window.setOpsAdsNotesFilter = (qVal = null, catVal = null) => {
      if (qVal !== null) NOTES_FILTER_Q = String(qVal || '');
      if (catVal !== null) NOTES_FILTER_CAT = String(catVal || '');
      const m = _getNotesMount();
      if (m) drawNotesSplitUI(m);
    };

    async function renderNotesWorkspace(scope, profileId, opts = {}) {
      if (NOTES_CTX.scope !== scope || NOTES_CTX.profileId !== (profileId || '')) {
        NOTES_FILTER_Q = '';
        NOTES_FILTER_CAT = '';
      }
      NOTES_CTX = { scope, profileId: profileId || '' };
      const mount = _getNotesMount();
      if (!mount) return;
      const cacheKey = `${scope}:${profileId || ''}`;
      const mySeq = ++_NOTES_REQ_SEQ;

      if (Array.isArray(opts.initialNotes) && !Array.isArray(_NOTES_MEM_CACHE[cacheKey])) {
        _NOTES_MEM_CACHE[cacheKey] = opts.initialNotes;
      }

      // Instant render from memory cache (0ms response, no laggy flash)
      if (Array.isArray(_NOTES_MEM_CACHE[cacheKey])) {
        NOTES_CACHE = _NOTES_MEM_CACHE[cacheKey];
        if (!NOTES_CACHE.some(n => n.id === ACTIVE_NOTE_ID)) {
          ACTIVE_NOTE_ID = null;
          NOTE_PEEK_OPEN = false;
        }
        _syncOpsAdsNotesCount(NOTES_CACHE);
        drawNotesSplitUI(mount);
      } else {
        mount.innerHTML = `<div style="padding:28px;text-align:center;color:var(--text-dim);font-size:13px;">Đang tải ghi chú...</div>`;
      }

      if (opts.skipNetwork && Array.isArray(_NOTES_MEM_CACHE[cacheKey])) return;

      try {
        const qs = scope === 'shop'
          ? `scope=shop&profile_id=${encodeURIComponent(profileId)}`
          : (scope === 'ops_ads' ? 'scope=ops_ads' : 'scope=personal');
        const res = await req('/api/notes?' + qs);
        // Guard against stale async response if user already switched tabs or triggered a newer load
        if (mySeq !== _NOTES_REQ_SEQ || !_isStillOnNotesTab(scope, profileId)) return;
        const freshNotes = res.notes || [];
        const prevSig = JSON.stringify(_NOTES_MEM_CACHE[cacheKey] || null);
        const nextSig = JSON.stringify(freshNotes);
        _NOTES_MEM_CACHE[cacheKey] = freshNotes;
        NOTES_CACHE = freshNotes;
        if (scope === 'personal' && $('countPersonalNotes')) $('countPersonalNotes').textContent = NOTES_CACHE.length;
        _syncOpsAdsNotesCount(NOTES_CACHE);
        if (!NOTES_CACHE.some(n => n.id === ACTIVE_NOTE_ID)) {
          ACTIVE_NOTE_ID = null;
          NOTE_PEEK_OPEN = false;
        }
        // Only redraw if data changed or forced (avoids resetting scroll/focus)
        const targetMount = _getNotesMount();
        if (targetMount && (opts.force || prevSig !== nextSig)) {
          drawNotesSplitUI(targetMount);
        }
      } catch (e) {
        if (mySeq !== _NOTES_REQ_SEQ || !_isStillOnNotesTab(scope, profileId)) return;
        const targetMount = _getNotesMount();
        if (targetMount && !Array.isArray(_NOTES_MEM_CACHE[cacheKey])) {
          targetMount.innerHTML = `<div style="padding:20px;color:#f87171;">${esc(e.message)}</div>`;
        }
      }
    }

    function _notePreviewSnippet(raw) {
      const clean = String(raw || '').replace(/[#>*`]/g, '').replace(/\s+/g, ' ').trim();
      return clean.length > 110 ? clean.slice(0, 110) + '...' : clean;
    }

    function drawNotesSplitUI(mount) {
      if (!mount) return;
      const active = NOTE_PEEK_OPEN ? (NOTES_CACHE.find(n => n.id === ACTIVE_NOTE_ID) || null) : null;
      const isOpsAds = NOTES_CTX.scope === 'ops_ads';
      const badgeLabel = NOTES_CTX.scope === 'personal'
        ? '<i data-lucide="lock" style="width:14px;height:14px;"></i> Riêng tư cá nhân'
        : (isOpsAds ? '<i data-lucide="file-text" style="width:14px;height:14px;"></i> Ghi chú Vận hành Ads' : '<i data-lucide="folder" style="width:14px;height:14px;"></i> Nội bộ Tiệm');
      const footerShareLabel = NOTES_CTX.scope === 'personal'
        ? 'Chỉ duy nhất tài khoản của bạn thấy nội dung này'
        : (isOpsAds ? 'Ghi chú chung khu Vận hành Ads (Anti & đội ngũ đều đọc/sửa được)' : 'Chia sẻ cho nhân sự được phân quyền Tiệm này');
      const qLow = (NOTES_FILTER_Q || '').trim().toLowerCase();
      const visibleNotes = NOTES_CACHE.filter(n => {
        if (NOTES_FILTER_CAT && n.category !== NOTES_FILTER_CAT) return false;
        if (qLow && !(`${n.title || ''} ${n.content || ''}`).toLowerCase().includes(qLow)) return false;
        return true;
      });

      mount.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:14px;">
          ${isOpsAds ? '' : `
            <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;background:var(--bg-surface);border:1px solid var(--border);border-radius:var(--radius-lg);padding:12px 16px;">
              <div style="display:flex;align-items:center;gap:10px;">
                <span style="font-size:13px;font-weight:700;color:var(--text);">${badgeLabel}</span>
                <span class="pill" style="font-size:11px;">${NOTES_CACHE.length} trang</span>
                <span style="font-size:11.5px;color:var(--text-dim);">Bấm vào từng dòng để mở Side Peek đọc &amp; chỉnh sửa</span>
              </div>
              <button class="btn-notion primary" onclick="createWorkspaceNote()">
                <i data-lucide="plus"></i> Tạo ghi chú / cấu trúc mới
              </button>
            </div>
          `}

          <div class="notion-table-wrap">
            <table class="notion-table">
              <thead>
                <tr>
                  <th>Trang ghi chú &amp; Tóm tắt</th>
                  <th style="width:155px;">Phân loại</th>
                  <th style="width:130px;">Cập nhật</th>
                  <th style="width:150px;text-align:right;">Thao tác</th>
                </tr>
              </thead>
              <tbody>
                ${visibleNotes.map(n => `
                  <tr style="cursor:pointer;" onclick="selectWorkspaceNote('${n.id}')">
                    <td>
                      <div style="display:flex;align-items:center;gap:7px;">
                        <i data-lucide="${n.is_pinned ? 'pin' : 'file-text'}" style="width:14px;height:14px;color:${n.is_pinned ? '#409cff' : 'var(--text-dim)'};"></i>
                        <strong style="font-size:13.5px;color:#f8fafc;">${esc(n.title)}</strong>
                      </div>
                      <div style="font-size:11.5px;color:var(--text-dim);margin-top:3px;padding-left:21px;">${esc(_notePreviewSnippet(n.content) || 'Chưa có nội dung — bấm để viết...')}</div>
                    </td>
                    <td><span class="pill" style="font-size:11px;">${NOTE_CAT_LABELS[n.category] || n.category}</span></td>
                    <td style="font-size:11.5px;color:var(--text-muted);">${esc((n.updated_at || '').slice(5, 16).replace('T', ' '))}</td>
                    <td style="text-align:right;" onclick="event.stopPropagation()">
                      <div style="display:inline-flex;gap:5px;">
                        <button type="button" class="btn-notion primary" style="font-size:11px;padding:4px 9px;" onclick="selectWorkspaceNote('${n.id}')"><i data-lucide="arrow-up-right" style="width:12px;height:12px;"></i> Mở</button>
                        <button type="button" class="btn-notion danger" style="font-size:11px;padding:4px 8px;" onclick="deleteNoteById('${n.id}')"><i data-lucide="trash-2" style="width:12px;height:12px;"></i></button>
                      </div>
                    </td>
                  </tr>
                `).join('') || `
                  <tr>
                    <td colspan="4" style="text-align:center;padding:42px 20px;color:var(--text-muted);">
                      ${NOTES_CACHE.length ? 'Không có ghi chú nào khớp bộ lọc.' : 'Chưa có ghi chú nào. Bấm <b>+ Tạo ghi chú mới</b> để bắt đầu.'}
                    </td>
                  </tr>
                `}
              </tbody>
            </table>
          </div>
        </div>

        ${active ? `
          <div id="noteSidePeekBackdrop" onclick="closeNoteSidePeek()" style="position:fixed;inset:0;background:rgba(2,6,23,0.62);backdrop-filter:blur(2px);z-index:1200;display:flex;justify-content:flex-end;">
            <aside id="noteSidePeekDrawer" onclick="event.stopPropagation()" style="position:relative;width:${NOTE_PEEK_FULLSCREEN ? '100vw' : `min(${Math.max(420, NOTE_PEEK_WIDTH)}px, 96vw)`};height:100vh;background:#0b0e17;border-left:${NOTE_PEEK_FULLSCREEN ? 'none' : '1px solid var(--border)'};box-shadow:-16px 0 48px rgba(0,0,0,0.65);display:flex;flex-direction:column;padding:${NOTE_PEEK_FULLSCREEN ? '22px max(24px, calc((100vw - 980px)/2))' : '20px 24px'};gap:14px;overflow:hidden;transition:width .12s ease;">
              ${!NOTE_PEEK_FULLSCREEN ? `
                <div id="notePeekResizeHandle" onmousedown="startNotePeekResize(event)" title="Kéo sang trái/phải để chỉnh độ rộng" style="position:absolute;left:0;top:0;bottom:0;width:8px;cursor:ew-resize;z-index:10;background:transparent;" onmouseover="this.style.background='rgba(59,130,246,0.35)'" onmouseout="this.style.background='transparent'"></div>
              ` : ''}
              <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;border-bottom:1px solid var(--border);padding-bottom:12px;flex-wrap:wrap;">
                <div style="display:flex;align-items:center;gap:8px;">
                  <div style="display:inline-flex;background:#1a1c22;border:1px solid var(--border);border-radius:7px;padding:2px;gap:2px;">
                    <button type="button" class="btn-notion ${NOTE_VIEW_MODE === 'read' ? 'primary' : ''}" style="font-size:11.5px;padding:4px 11px;" onclick="setNoteViewMode('read')"><i data-lucide="book-open" style="width:12.5px;height:12.5px;"></i> Đọc</button>
                    <button type="button" class="btn-notion ${NOTE_VIEW_MODE === 'edit' ? 'primary' : ''}" style="font-size:11.5px;padding:4px 11px;" onclick="setNoteViewMode('edit')"><i data-lucide="pen-line" style="width:12.5px;height:12.5px;"></i> Sửa</button>
                  </div>
                  <select id="noteCategorySelect" class="filter-select" onchange="saveActiveNoteNow()">
                    ${Object.entries(NOTE_CAT_LABELS).map(([k, v]) => `<option value="${k}" ${active.category === k ? 'selected' : ''}>${v}</option>`).join('')}
                  </select>
                </div>
                <div style="display:flex;align-items:center;gap:6px;">
                  <button type="button" class="btn-notion" onclick="toggleNotePeekFullscreen()" title="${NOTE_PEEK_FULLSCREEN ? 'Thu gọn về Side Peek' : 'Phóng to toàn màn hình'}"><i data-lucide="${NOTE_PEEK_FULLSCREEN ? 'minimize-2' : 'maximize-2'}" style="width:12.5px;height:12.5px;"></i> ${NOTE_PEEK_FULLSCREEN ? 'Side Peek' : 'Toàn màn hình'}</button>
                  <button type="button" class="btn-notion" onclick="togglePinActiveNote()"><i data-lucide="pin" style="width:12.5px;height:12.5px;"></i> ${active.is_pinned ? 'Bỏ ghim' : 'Ghim'}</button>
                  <button type="button" class="btn-notion danger" onclick="deleteActiveNote()"><i data-lucide="trash-2" style="width:13px;height:13px;"></i></button>
                  <button type="button" class="btn-notion" onclick="closeNoteSidePeek()"><i data-lucide="x" style="width:13px;height:13px;"></i> Đóng</button>
                </div>
              </div>

              <input id="noteTitleInput" class="doc-title-input" style="font-size:21px;font-weight:800;margin:0;width:100%;padding:4px 2px;" value="${esc(active.title)}" placeholder="Tiêu đề ghi chú / cấu trúc..." oninput="scheduleNoteAutoSave()">

              ${NOTE_VIEW_MODE === 'edit' ? `
                <textarea id="noteContentTextarea" class="notion-textarea-canvas" style="flex:1;min-height:0;line-height:1.7;" placeholder="Viết cấu trúc làm việc, dàn ý, checklist... (hỗ trợ Markdown: ## Tiêu đề, **in đậm**, - gạch đầu dòng)" oninput="scheduleNoteAutoSave()">${esc(active.content || '')}</textarea>
              ` : `
                <div id="noteReadCanvas" style="flex:1;min-height:0;overflow-y:auto;padding:16px 20px;background:#0f121c;border:1px solid var(--border-subtle);border-radius:10px;" ondblclick="setNoteViewMode('edit')" title="Nhấp đúp để chỉnh sửa">${_renderNoteMarkdown(active.content || '')}</div>
              `}

              <div style="display:flex;justify-content:space-between;align-items:center;font-size:11.5px;color:var(--text-dim);padding-top:4px;border-top:1px solid var(--border-subtle);">
                <span>${footerShareLabel}</span>
                <span id="noteSaveStatus" style="color:var(--tag-green);">● Đã lưu</span>
              </div>
            </aside>
          </div>
        ` : ''}
      `;
      refreshIcons();
    }

    window.setNoteViewMode = mode => {
      NOTE_VIEW_MODE = mode === 'edit' ? 'edit' : 'read';
      drawNotesSplitUI(_getNotesMount());
      if (NOTE_VIEW_MODE === 'edit') setTimeout(() => $('noteContentTextarea')?.focus(), 30);
    };

    window.closeNoteSidePeek = () => {
      NOTE_PEEK_OPEN = false;
      NOTE_PEEK_FULLSCREEN = false;
      drawNotesSplitUI(_getNotesMount());
    };

    window.toggleNotePeekFullscreen = () => {
      NOTE_PEEK_FULLSCREEN = !NOTE_PEEK_FULLSCREEN;
      drawNotesSplitUI(_getNotesMount());
    };

    window.startNotePeekResize = ev => {
      if (NOTE_PEEK_FULLSCREEN) return;
      ev.preventDefault();
      const drawer = $('noteSidePeekDrawer');
      if (!drawer) return;
      drawer.style.transition = 'none';
      const onMove = moveEv => {
        const nextW = Math.round(Math.max(420, Math.min(window.innerWidth * 0.96, window.innerWidth - moveEv.clientX)));
        NOTE_PEEK_WIDTH = nextW;
        drawer.style.width = `${nextW}px`;
      };
      const onUp = () => {
        document.removeEventListener('mousemove', onMove);
        document.removeEventListener('mouseup', onUp);
        drawer.style.transition = 'width .12s ease';
        try { localStorage.setItem('kh_note_peek_w', String(NOTE_PEEK_WIDTH)); } catch (_) {}
      };
      document.addEventListener('mousemove', onMove);
      document.addEventListener('mouseup', onUp);
    };

    window.selectWorkspaceNote = nid => {
      ACTIVE_NOTE_ID = nid;
      NOTE_PEEK_OPEN = true;
      const picked = NOTES_CACHE.find(n => n.id === nid);
      NOTE_VIEW_MODE = (picked && String(picked.content || '').trim()) ? 'read' : 'edit';
      drawNotesSplitUI(_getNotesMount());
    };

    window.createWorkspaceNote = async (scopeOverride = '') => {
      if (scopeOverride) {
        NOTES_CTX = { scope: scopeOverride, profileId: '' };
      }
      try {
        const created = await req('/api/notes', {
          method: 'POST',
          body: JSON.stringify({
            scope: NOTES_CTX.scope,
            profile_id: NOTES_CTX.profileId,
            title: NOTES_CTX.scope === 'ops_ads' ? 'Ghi chú Ads mới' : 'Trang ghi chú mới',
            category: NOTES_CTX.scope === 'ops_ads' ? 'note' : 'structure',
            content: '',
          }),
        });
        const cacheKey = `${NOTES_CTX.scope}:${NOTES_CTX.profileId || ''}`;
        _NOTES_MEM_CACHE[cacheKey] = [created, ...(Array.isArray(_NOTES_MEM_CACHE[cacheKey]) ? _NOTES_MEM_CACHE[cacheKey] : [])];
        NOTES_CACHE = _NOTES_MEM_CACHE[cacheKey];
        _syncOpsAdsNotesCount(NOTES_CACHE);
        ACTIVE_NOTE_ID = created.id;
        NOTE_PEEK_OPEN = true;
        NOTE_VIEW_MODE = 'edit';
        drawNotesSplitUI(_getNotesMount());
        setTimeout(() => $('noteTitleInput')?.select(), 40);
      } catch (e) { toast(e.message); }
    };

    let _noteSaveTimer = null;
    window.scheduleNoteAutoSave = () => {
      const st = $('noteSaveStatus');
      if (st) st.textContent = '● Đang lưu...';
      clearTimeout(_noteSaveTimer);
      _noteSaveTimer = setTimeout(saveActiveNoteNow, 600);
    };

    window.saveActiveNoteNow = async () => {
      if (!ACTIVE_NOTE_ID) return;
      const cur = NOTES_CACHE.find(n => n.id === ACTIVE_NOTE_ID);
      if (!cur) return;
      try {
        const updated = await req('/api/notes', {
          method: 'POST',
          body: JSON.stringify({
            id: ACTIVE_NOTE_ID,
            scope: NOTES_CTX.scope,
            profile_id: NOTES_CTX.profileId,
            title: $('noteTitleInput')?.value || cur.title || 'Ghi chú mới',
            category: $('noteCategorySelect')?.value || cur.category || 'note',
            content: $('noteContentTextarea') ? $('noteContentTextarea').value : (cur.content || ''),
            is_pinned: cur.is_pinned,
          }),
        });
        Object.assign(cur, updated);
        const cacheKey = `${NOTES_CTX.scope}:${NOTES_CTX.profileId || ''}`;
        _NOTES_MEM_CACHE[cacheKey] = NOTES_CACHE;
        _syncOpsAdsNotesCount(NOTES_CACHE);
        const st = $('noteSaveStatus');
        if (st) st.textContent = '● Đã tự động lưu';
      } catch (e) { toast(e.message); }
    };

    window.togglePinActiveNote = async () => {
      const cur = NOTES_CACHE.find(n => n.id === ACTIVE_NOTE_ID);
      if (!cur) return;
      cur.is_pinned = !cur.is_pinned;
      await saveActiveNoteNow();
      await renderNotesWorkspace(NOTES_CTX.scope, NOTES_CTX.profileId);
    };

    window.deleteNoteById = async nid => {
      if (!nid || !confirm('Xóa trang ghi chú này?')) return;
      try {
        await req(`/api/notes/${nid}`, { method: 'DELETE' });
        if (ACTIVE_NOTE_ID === nid) {
          ACTIVE_NOTE_ID = null;
          NOTE_PEEK_OPEN = false;
        }
        toast('Đã xóa ghi chú');
        await renderNotesWorkspace(NOTES_CTX.scope, NOTES_CTX.profileId);
      } catch (e) { toast(e.message); }
    };

    window.deleteActiveNote = () => deleteNoteById(ACTIVE_NOTE_ID);

loadData();
    setupSSE();
