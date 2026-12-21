// MODULE 4: DUAL NOTES WORKSPACE (USER PRIVATE + SHOP PROFILE NOTES)
    // =================================================================
    let NOTES_CACHE = [];
    let ACTIVE_NOTE_ID = null;
    let NOTES_CTX = { scope: 'personal', profileId: '' };
    let NOTE_VIEW_MODE = 'read'; // 'read' | 'edit'
    const NOTE_CAT_LABELS = { note: '📝 Ghi chú', structure: '📐 Cấu trúc', checklist: '☑️ Checklist', sop: '📘 Quy trình / SOP' };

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
          html += `<div style="background:rgba(59,130,246,0.08);border-left:3px solid #3b82f6;padding:9px 12px;border-radius:0 8px 8px 0;margin:8px 0;color:#dbeafe;font-size:13px;line-height:1.65;">${inlineFmt(trimmed.slice(2))}</div>`;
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
      return html || '<div style="color:var(--text-dim);font-size:13px;">Chưa có nội dung. Bấm <b>✏️ Sửa</b> để bắt đầu viết.</div>';
    }

    async function renderNotesWorkspace(scope, profileId) {
      NOTES_CTX = { scope, profileId: profileId || '' };
      const mount = $('dbViewMount');
      try {
        const qs = scope === 'shop' ? `scope=shop&profile_id=${encodeURIComponent(profileId)}` : 'scope=personal';
        const res = await req('/api/notes?' + qs);
        NOTES_CACHE = res.notes || [];
        if (scope === 'personal') $('countPersonalNotes').textContent = NOTES_CACHE.length;
        if (!NOTES_CACHE.some(n => n.id === ACTIVE_NOTE_ID)) {
          ACTIVE_NOTE_ID = NOTES_CACHE[0]?.id || null;
        }
        drawNotesSplitUI(mount);
      } catch (e) {
        mount.innerHTML = `<div style="padding:20px;color:#f87171;">${esc(e.message)}</div>`;
      }
    }

    function drawNotesSplitUI(mount) {
      const active = NOTES_CACHE.find(n => n.id === ACTIVE_NOTE_ID) || null;
      const badgeLabel = NOTES_CTX.scope === 'personal' ? '🔒 Riêng tư cá nhân' : '📁 Nội bộ Tiệm';

      mount.innerHTML = `
        <div class="notes-split">
          <div class="notes-list-pane">
            <button class="btn-notion primary" style="justify-content:center;" onclick="createWorkspaceNote()">
              <i data-lucide="plus"></i> Tạo ghi chú / cấu trúc mới
            </button>
            <div style="font-size:11px;color:var(--text-dim);padding:4px 2px;">${badgeLabel} · ${NOTES_CACHE.length} trang</div>
            ${NOTES_CACHE.map(n => `
              <div class="note-list-item ${n.id === ACTIVE_NOTE_ID ? 'active' : ''}" onclick="selectWorkspaceNote('${n.id}')">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
                  <strong style="font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${n.is_pinned ? '📌 ' : ''}${esc(n.title)}</strong>
                </div>
                <div style="display:flex;justify-content:space-between;font-size:10.5px;color:var(--text-dim);">
                  <span>${NOTE_CAT_LABELS[n.category] || n.category}</span>
                  <span>${esc((n.updated_at || '').slice(5, 16).replace('T', ' '))}</span>
                </div>
              </div>
            `).join('') || '<div style="font-size:12px;color:var(--text-dim);padding:16px;text-align:center;">Chưa có trang nào. Bấm nút bên trên để tạo mới.</div>'}
          </div>

          <div class="notes-editor-pane">
            ${active ? `
              <div style="display:flex;align-items:center;gap:10px;justify-content:space-between;border-bottom:1px solid var(--border);padding-bottom:12px;">
                <input id="noteTitleInput" class="doc-title-input" style="font-size:20px;margin:0;" value="${esc(active.title)}" placeholder="Tiêu đề ghi chú / cấu trúc..." oninput="scheduleNoteAutoSave()">
                <div style="display:flex;gap:6px;flex-shrink:0;align-items:center;">
                  <div style="display:inline-flex;background:#0f121c;border:1px solid var(--border);border-radius:7px;padding:2px;">
                    <button type="button" class="btn-notion ${NOTE_VIEW_MODE === 'read' ? 'primary' : ''}" style="font-size:11px;padding:3px 9px;" onclick="setNoteViewMode('read')">📖 Đọc</button>
                    <button type="button" class="btn-notion ${NOTE_VIEW_MODE === 'edit' ? 'primary' : ''}" style="font-size:11px;padding:3px 9px;" onclick="setNoteViewMode('edit')">✏️ Sửa</button>
                  </div>
                  <select id="noteCategorySelect" class="filter-select" onchange="saveActiveNoteNow()">
                    ${Object.entries(NOTE_CAT_LABELS).map(([k, v]) => `<option value="${k}" ${active.category === k ? 'selected' : ''}>${v}</option>`).join('')}
                  </select>
                  <button class="btn-notion" onclick="togglePinActiveNote()" title="Ghim lên đầu">${active.is_pinned ? '📌 Bỏ ghim' : '📌 Ghim'}</button>
                  <button class="btn-notion danger" onclick="deleteActiveNote()"><i data-lucide="trash-2"></i></button>
                </div>
              </div>
              ${NOTE_VIEW_MODE === 'edit' ? `
                <textarea id="noteContentTextarea" class="notion-textarea-canvas" style="min-height:420px;flex:1;" placeholder="Viết cấu trúc làm việc, dàn ý, checklist, link tài liệu tại đây... (hỗ trợ Markdown: ## Tiêu đề, **in đậm**, - gạch đầu dòng)" oninput="scheduleNoteAutoSave()">${esc(active.content || '')}</textarea>
              ` : `
                <div id="noteReadCanvas" style="flex:1;min-height:420px;max-height:68vh;overflow-y:auto;padding:14px 18px;background:#0f121c;border:1px solid var(--border-subtle);border-radius:10px;" ondblclick="setNoteViewMode('edit')" title="Nhấp đúp để chỉnh sửa">${_renderNoteMarkdown(active.content || '')}</div>
              `}
              <div style="display:flex;justify-content:space-between;align-items:center;font-size:11.5px;color:var(--text-dim);">
                <span>${NOTES_CTX.scope === 'personal' ? '🔒 Chỉ duy nhất tài khoản của bạn thấy nội dung này' : '👥 Chia sẻ cho nhân sự được phân quyền Tiệm này'}</span>
                <span id="noteSaveStatus" style="color:var(--tag-green);">● Đã lưu</span>
              </div>
            ` : `
              <div style="flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;color:var(--text-muted);padding:60px 20px;">
                <i data-lucide="notebook-pen" style="width:36px;height:36px;color:var(--text-dim);"></i>
                <div>Chọn 1 trang bên trái hoặc tạo mới để bắt đầu ghi chú & xây cấu trúc làm việc.</div>
                <button class="btn-notion primary" onclick="createWorkspaceNote()"><i data-lucide="plus"></i> Tạo trang đầu tiên</button>
              </div>
            `}
          </div>
        </div>
      `;
      refreshIcons();
    }

    window.setNoteViewMode = mode => {
      NOTE_VIEW_MODE = mode === 'edit' ? 'edit' : 'read';
      drawNotesSplitUI($('dbViewMount'));
      if (NOTE_VIEW_MODE === 'edit') setTimeout(() => $('noteContentTextarea')?.focus(), 30);
    };

    window.selectWorkspaceNote = nid => {
      ACTIVE_NOTE_ID = nid;
      const picked = NOTES_CACHE.find(n => n.id === nid);
      NOTE_VIEW_MODE = (picked && String(picked.content || '').trim()) ? 'read' : 'edit';
      drawNotesSplitUI($('dbViewMount'));
    };

    window.createWorkspaceNote = async () => {
      try {
        const created = await req('/api/notes', {
          method: 'POST',
          body: JSON.stringify({
            scope: NOTES_CTX.scope,
            profile_id: NOTES_CTX.profileId,
            title: 'Trang ghi chú mới',
            category: 'structure',
            content: '',
          }),
        });
        ACTIVE_NOTE_ID = created.id;
        NOTE_VIEW_MODE = 'edit';
        await renderNotesWorkspace(NOTES_CTX.scope, NOTES_CTX.profileId);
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

    window.deleteActiveNote = async () => {
      if (!ACTIVE_NOTE_ID || !confirm('Xóa trang ghi chú này?')) return;
      try {
        await req(`/api/notes/${ACTIVE_NOTE_ID}`, { method: 'DELETE' });
        ACTIVE_NOTE_ID = null;
        toast('Đã xóa ghi chú');
        await renderNotesWorkspace(NOTES_CTX.scope, NOTES_CTX.profileId);
      } catch (e) { toast(e.message); }
    };

loadData();
    setupSSE();
