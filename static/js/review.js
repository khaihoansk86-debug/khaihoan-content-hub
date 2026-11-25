// =========================================================================
// CATEGORY APPROVAL & READY QUEUE (PLATFORM -> PAGE -> CALENDAR + TABLE)
// =========================================================================

const CAT_PLAT_DEFS = [
  { id: '', label: 'Tất cả nền tảng', icon: '🌐' },
  { id: 'fb', label: 'Facebook', icon: '📘' },
  { id: 'threads', label: 'Threads', icon: '🧵' },
  { id: 'ig', label: 'Instagram', icon: '📸' },
  { id: 'tiktok', label: 'TikTok', icon: '🎬' },
  { id: 'web', label: 'Website', icon: '🌍' },
];

const CAT_QUEUE_STATE = {
  mode: 'review', // 'review' | 'approved'
  platform: '',
  profileId: '',
  pageSearch: '',
  selectedDate: '',
  showCalendar: true,
  calYear: new Date().getFullYear(),
  calMonth: new Date().getMonth(), // 0-11
  selectedIds: new Set(),
};

function _catQueuePostsForMode(mode) {
  const all = STATE.all_posts || STATE.posts || [];
  return all.filter(p => p.status === mode);
}

window.catSelectPlatform = plat => {
  CAT_QUEUE_STATE.platform = plat;
  CAT_QUEUE_STATE.profileId = '';
  CAT_QUEUE_STATE.selectedDate = '';
  CAT_QUEUE_STATE.selectedIds.clear();
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
};

window.catSelectProfile = pid => {
  CAT_QUEUE_STATE.profileId = pid;
  CAT_QUEUE_STATE.selectedDate = '';
  CAT_QUEUE_STATE.selectedIds.clear();
  // Jump calendar to the month of the first post for this page if any
  const modePosts = _catQueuePostsForMode(CAT_QUEUE_STATE.mode);
  const filtered = modePosts.filter(p =>
    (!CAT_QUEUE_STATE.platform || p.platform === CAT_QUEUE_STATE.platform) &&
    (!pid || p.profile_id === pid)
  );
  const firstWithDate = filtered.find(p => p.scheduled_date && /^\d{4}-\d{2}-\d{2}$/.test(p.scheduled_date));
  if (firstWithDate) {
    const [y, m] = firstWithDate.scheduled_date.split('-').map(n => parseInt(n, 10));
    CAT_QUEUE_STATE.calYear = y;
    CAT_QUEUE_STATE.calMonth = m - 1;
  }
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, modePosts);
};

window.catToggleCalendar = () => {
  CAT_QUEUE_STATE.showCalendar = !CAT_QUEUE_STATE.showCalendar;
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
};

window.catShiftMonth = delta => {
  const d = new Date(CAT_QUEUE_STATE.calYear, CAT_QUEUE_STATE.calMonth + delta, 1);
  CAT_QUEUE_STATE.calYear = d.getFullYear();
  CAT_QUEUE_STATE.calMonth = d.getMonth();
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
};

window.catSelectDay = dateStr => {
  CAT_QUEUE_STATE.selectedDate = (CAT_QUEUE_STATE.selectedDate === dateStr) ? '' : dateStr;
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
};

window.catTogglePostCheck = (postId, checked) => {
  if (checked) CAT_QUEUE_STATE.selectedIds.add(postId);
  else CAT_QUEUE_STATE.selectedIds.delete(postId);
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
};

window.catToggleSelectAllVisible = (checked, visibleIds) => {
  visibleIds.forEach(id => {
    if (checked) CAT_QUEUE_STATE.selectedIds.add(id);
    else CAT_QUEUE_STATE.selectedIds.delete(id);
  });
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
};

window.catQuickStatus = async (postId, newStatus, ev) => {
  if (ev) ev.stopPropagation();
  try {
    await req(`/api/posts/${postId}`, { method: 'PATCH', body: JSON.stringify({ status: newStatus }) });
    CAT_QUEUE_STATE.selectedIds.delete(postId);
    toast(newStatus === 'approved' ? '✅ Đã phê duyệt bài!' : (newStatus === 'posted' ? '🎉 Đã đánh dấu đã đăng!' : '↩️ Đã chuyển về bản nháp'));
    await loadData();
  } catch (e) { toast(e.message); }
};

window.catReturnForEdit = (postId, title, ev) => {
  if (ev) ev.stopPropagation();
  openQuickModal(
    `Trả bài về sửa: ${title || 'Chưa có tiêu đề'}`,
    `
      <div style="display:flex;flex-direction:column;gap:10px;">
        <div style="font-size:12px;color:var(--text-muted);">Nhập ghi chú góp ý để nhân viên Content chỉnh sửa lại (bài sẽ chuyển về trạng thái <b>Bản nháp</b>):</div>
        <textarea id="qmReturnNote" class="studio-textarea" style="min-height:90px;font-size:12.5px;" placeholder="VD: Rút gọn Hook 2 dòng đầu dưới 125 ký tự, bổ sung CTA đặt lịch..."></textarea>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
          <button class="btn-notion primary" onclick="catConfirmReturnForEdit('${postId}')">↩️ Gửi góp ý & Trả về sửa</button>
        </div>
      </div>
    `
  );
};

window.catConfirmReturnForEdit = async postId => {
  const note = ($('qmReturnNote')?.value || '').trim();
  try {
    if (note) {
      await req(`/api/posts/${postId}/comments`, { method: 'POST', body: JSON.stringify({ content: `[Yêu cầu sửa] ${note}` }) });
    }
    await req(`/api/posts/${postId}`, { method: 'PATCH', body: JSON.stringify({ status: 'draft' }) });
    CAT_QUEUE_STATE.selectedIds.delete(postId);
    closeQuickModal();
    toast('↩️ Đã trả bài về Bản nháp kèm ghi chú!');
    await loadData();
  } catch (e) { toast(e.message); }
};

window.catBulkUpdateStatus = async (ids, newStatus) => {
  if (!ids || !ids.length) return toast('Chưa chọn bài nào');
  try {
    for (const id of ids) {
      await req(`/api/posts/${id}`, { method: 'PATCH', body: JSON.stringify({ status: newStatus }) });
    }
    CAT_QUEUE_STATE.selectedIds.clear();
    toast(newStatus === 'approved' ? `✅ Đã duyệt nhanh ${ids.length} bài!` : `🎉 Đã cập nhật ${ids.length} bài!`);
    await loadData();
  } catch (e) { toast(e.message); }
};

function _renderCatMiniCalendar(posts) {
  const year = CAT_QUEUE_STATE.calYear;
  const month = CAT_QUEUE_STATE.calMonth;
  const todayStr = getLocalDateStr();
  const firstDay = new Date(year, month, 1);
  const startDow = (firstDay.getDay() + 6) % 7; // Monday = 0
  const startDate = new Date(year, month, 1 - startDow);

  const byDate = {};
  posts.forEach(p => {
    if (!p.scheduled_date) return;
    if (!byDate[p.scheduled_date]) byDate[p.scheduled_date] = [];
    byDate[p.scheduled_date].push(p);
  });

  const heads = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN'].map(d => `<div class="cat-cal-head">${d}</div>`).join('');
  const cells = [];
  for (let i = 0; i < 35; i++) {
    const cur = new Date(startDate.getFullYear(), startDate.getMonth(), startDate.getDate() + i);
    const y = cur.getFullYear();
    const m = String(cur.getMonth() + 1).padStart(2, '0');
    const day = String(cur.getDate()).padStart(2, '0');
    const ds = `${y}-${m}-${day}`;
    const inMonth = cur.getMonth() === month;
    const dayPosts = byDate[ds] || [];
    const cls = [
      'cat-cal-cell',
      !inMonth ? 'other-month' : '',
      ds === todayStr ? 'is-today' : '',
      ds === CAT_QUEUE_STATE.selectedDate ? 'selected-day' : '',
    ].filter(Boolean).join(' ');

    const chips = dayPosts.slice(0, 3).map(p => `
      <div class="cat-cal-chip ${p.platform}" title="${esc((p.scheduled_time || '') + ' ' + (p.title || ''))}" onclick="event.stopPropagation();openSidePeek('${p.id}')">
        ${esc(p.scheduled_time || '')} ${esc(p.title || p.platform.toUpperCase())}
      </div>
    `).join('') + (dayPosts.length > 3 ? `<div style="font-size:9.5px;color:var(--text-dim);">+${dayPosts.length - 3} bài nữa</div>` : '');

    cells.push(`
      <div class="${cls}" onclick="catSelectDay('${ds}')">
        <div class="cat-cal-daynum">
          <span>${cur.getDate()}</span>
          ${dayPosts.length ? `<span style="font-size:9.5px;color:#93c5fd;">${dayPosts.length}</span>` : ''}
        </div>
        ${chips}
      </div>
    `);
  }

  return `
    <div class="home-panel" style="padding:12px;">
      <div class="home-panel-head" style="margin-bottom:8px;">
        <div style="display:flex;align-items:center;gap:8px;">
          <strong style="font-size:13px;">📅 Lịch tháng ${month + 1}/${year}</strong>
          ${CAT_QUEUE_STATE.selectedDate ? `<button class="btn-notion" style="padding:2px 8px;font-size:11px;color:#93c5fd;" onclick="catSelectDay('')">Đang lọc: ${esc(CAT_QUEUE_STATE.selectedDate)} ✕</button>` : `<span style="font-size:11px;color:var(--text-dim);">Bấm vào ngày để lọc bảng bên dưới</span>`}
        </div>
        <div style="display:flex;gap:5px;">
          <button class="btn-notion" style="padding:2px 8px;font-size:11px;" onclick="catShiftMonth(-1)">‹ Tháng trước</button>
          <button class="btn-notion" style="padding:2px 8px;font-size:11px;" onclick="catShiftMonth(1)">Tháng sau ›</button>
        </div>
      </div>
      <div class="cat-mini-cal">${heads}${cells.join('')}</div>
    </div>
  `;
}

function renderCategoryQueueWorkspace(mode, modePosts) {
  CAT_QUEUE_STATE.mode = mode;
  const mount = $('dbViewMount');
  const profiles = STATE.profiles || [];
  const pMap = Object.fromEntries(profiles.map(p => [p.id, p]));
  const canApprove = CURRENT_USER && ['admin', 'manager'].includes(CURRENT_USER.role);
  const isReview = mode === 'review';

  // 1. Platform Category Counts
  const platCounts = {};
  modePosts.forEach(p => { platCounts[p.platform] = (platCounts[p.platform] || 0) + 1; });

  // Filter posts by selected platform
  const platPosts = CAT_QUEUE_STATE.platform
    ? modePosts.filter(p => p.platform === CAT_QUEUE_STATE.platform)
    : modePosts;

  // 2. Group by Page (Profile) within active Platform
  const pageCountMap = {};
  platPosts.forEach(p => { pageCountMap[p.profile_id] = (pageCountMap[p.profile_id] || 0) + 1; });

  const q = (CAT_QUEUE_STATE.pageSearch || '').toLowerCase();
  const pageEntries = Object.entries(pageCountMap)
    .map(([pid, count]) => ({ pid, count, prof: pMap[pid] || { id: pid, name: pid, chrome_profile_dir: '', channels: [] } }))
    .filter(e => !q || e.prof.name.toLowerCase().includes(q) || e.pid.toLowerCase().includes(q))
    .sort((a, b) => b.count - a.count);

  // Auto-select first page if current selected page has 0 posts in this platform
  if (CAT_QUEUE_STATE.profileId && !pageCountMap[CAT_QUEUE_STATE.profileId]) {
    CAT_QUEUE_STATE.profileId = '';
  }
  if (!CAT_QUEUE_STATE.profileId && pageEntries.length > 0) {
    CAT_QUEUE_STATE.profileId = pageEntries[0].pid;
  }

  const activeProfile = CAT_QUEUE_STATE.profileId ? (pMap[CAT_QUEUE_STATE.profileId] || { id: CAT_QUEUE_STATE.profileId, name: CAT_QUEUE_STATE.profileId }) : null;
  const pagePosts = CAT_QUEUE_STATE.profileId
    ? platPosts.filter(p => p.profile_id === CAT_QUEUE_STATE.profileId)
    : platPosts;

  const tablePosts = (CAT_QUEUE_STATE.selectedDate
    ? pagePosts.filter(p => p.scheduled_date === CAT_QUEUE_STATE.selectedDate)
    : pagePosts
  ).slice().sort((a, b) => `${a.scheduled_date || ''} ${a.scheduled_time || ''}`.localeCompare(`${b.scheduled_date || ''} ${b.scheduled_time || ''}`));

  const visibleIds = tablePosts.map(p => p.id);
  const selectedInVisible = visibleIds.filter(id => CAT_QUEUE_STATE.selectedIds.has(id));
  const allVisibleChecked = visibleIds.length > 0 && selectedInVisible.length === visibleIds.length;

  // Render Level 1: Platform Category Bar
  const platBarHtml = CAT_PLAT_DEFS.map(pl => {
    const cnt = pl.id ? (platCounts[pl.id] || 0) : modePosts.length;
    if (pl.id && cnt === 0 && CAT_QUEUE_STATE.platform !== pl.id) {
      // Keep main platforms visible even at 0 (fb, threads, ig, tiktok)
      if (!['fb', 'threads', 'ig', 'tiktok'].includes(pl.id)) return '';
    }
    return `
      <button class="cat-plat-pill ${CAT_QUEUE_STATE.platform === pl.id ? 'active' : ''}" onclick="catSelectPlatform('${pl.id}')">
        <span>${pl.icon}</span>
        <span>${pl.label}</span>
        <span class="cnt">${cnt}</span>
      </button>
    `;
  }).join('');

  // Render Level 2: Page Category List
  const pageListHtml = pageEntries.length ? `
    <div class="cat-page-item ${!CAT_QUEUE_STATE.profileId ? 'active' : ''}" onclick="catSelectProfile('')">
      <span style="font-size:12.5px;font-weight:600;">📚 Tất cả Page (${pageEntries.length})</span>
      <span class="badge-cnt ${isReview ? '' : 'green'}">${platPosts.length}</span>
    </div>
    ${pageEntries.map(e => `
      <div class="cat-page-item ${CAT_QUEUE_STATE.profileId === e.pid ? 'active' : ''}" onclick="catSelectProfile('${esc(e.pid)}')">
        <div style="min-width:0;flex:1;">
          <div style="font-size:12.5px;font-weight:600;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(e.prof.name)}</div>
          <div style="font-size:10.5px;color:var(--text-dim);">${esc(e.prof.chrome_profile_dir || '')}</div>
        </div>
        <span class="badge-cnt ${isReview ? '' : 'green'}">${e.count}</span>
      </div>
    `).join('')}
  ` : `<div style="font-size:12px;color:var(--text-dim);padding:12px 4px;text-align:center;">Không có Page nào đang ${isReview ? 'chờ duyệt' : 'sẵn sàng'} ở nền tảng này.</div>`;

  // Render Level 3: Table rows
  const tableRowsHtml = tablePosts.map(p => {
    const prof = pMap[p.profile_id] || { name: p.profile_id };
    const checked = CAT_QUEUE_STATE.selectedIds.has(p.id);
    const snippet = (p.caption || '').replace(/\s+/g, ' ').slice(0, 90);
    const audit = typeof wbAuditPost === 'function' ? wbAuditPost(p) : null;
    const ownerTag = p.owner_agent === 'gpt' ? '💬 GPT' : (p.owner_agent === 'anti' ? '🤖 Anti' : (p.owner_agent === 'mcp_agent' ? '🤖 Agent' : '👤'));
    return `
      <tr onclick="openSidePeek('${p.id}')" style="cursor:pointer;">
        <td onclick="event.stopPropagation()" style="width:34px;">
          <input type="checkbox" ${checked ? 'checked' : ''} onchange="catTogglePostCheck('${p.id}', this.checked)" style="accent-color:#3b82f6;cursor:pointer;">
        </td>
        <td>
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <span style="font-weight:600;color:var(--text);font-size:12.5px;">${esc(p.title || 'Chưa có tiêu đề')}</span>
            <span style="font-size:10px;color:var(--text-dim);">${ownerTag}</span>
            ${audit ? `<span class="lint-pill ${audit.scoreCls}" style="padding:1px 6px;font-size:10px;">${audit.scoreLabel}</span>` : ''}
          </div>
          ${snippet ? `<div style="font-size:11px;color:var(--text-dim);margin-top:2px;max-width:380px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(snippet)}</div>` : ''}
        </td>
        <td>
          <span class="pill ${p.platform}" style="font-size:10px;padding:1px 6px;">${p.platform.toUpperCase()}</span>
          ${!CAT_QUEUE_STATE.profileId ? `<div style="font-size:10.5px;color:var(--text-dim);margin-top:2px;">${esc(prof.name)}</div>` : ''}
        </td>
        <td style="font-size:12px;white-space:nowrap;">
          <div style="font-weight:600;">${esc(p.scheduled_date || 'Chưa đặt ngày')}</div>
          <div style="font-size:11px;color:var(--text-dim);">${esc(p.scheduled_time || '09:00')}</div>
        </td>
        <td onclick="event.stopPropagation()" style="text-align:right;white-space:nowrap;">
          ${isReview && canApprove ? `
            <button class="btn-notion primary" style="padding:3px 9px;font-size:11px;" onclick="catQuickStatus('${p.id}', 'approved', event)">✓ Duyệt</button>
            <button class="btn-notion" style="padding:3px 8px;font-size:11px;" onclick="catReturnForEdit('${p.id}', '${esc((p.title || '').replace(/'/g, ''))}', event)">↩️ Sửa</button>
          ` : ''}
          ${!isReview ? `
            <button class="btn-notion primary" style="padding:3px 9px;font-size:11px;" onclick="catQuickStatus('${p.id}', 'posted', event)">✓ Đã đăng</button>
          ` : ''}
          <button class="btn-notion" style="padding:3px 7px;font-size:11px;" onclick="openSidePeek('${p.id}')">Xem</button>
        </td>
      </tr>
    `;
  }).join('') || `<tr><td colspan="5" style="text-align:center;color:var(--text-dim);padding:20px;">Không có bài viết nào trong lựa chọn hiện tại.</td></tr>`;

  const visibleIdsJson = JSON.stringify(visibleIds).replace(/"/g, "'");
  const selectedIdsJson = JSON.stringify(selectedInVisible).replace(/"/g, "'");
  const pagePostIdsJson = JSON.stringify(pagePosts.map(p => p.id)).replace(/"/g, "'");

  mount.innerHTML = `
    <div style="display:flex;flex-direction:column;gap:12px;">
      <!-- LEVEL 1: PLATFORM CATEGORIES -->
      <div class="cat-plat-bar">
        <span class="ov-strip-label">NỀN TẢNG</span>
        ${platBarHtml}
      </div>

      <!-- LEVEL 2 (PAGES) + LEVEL 3 (CALENDAR + TABLE OF PAGE) -->
      <div class="cat-workspace-grid">
        <div class="cat-page-sidebar">
          <div style="font-size:11px;font-weight:700;color:var(--text-dim);text-transform:uppercase;letter-spacing:0.05em;">
            DANH MỤC PAGE (${pageEntries.length})
          </div>
          <input class="filter-select" style="width:100%;padding:5px 9px;font-size:12px;" placeholder="🔍 Tìm nhanh Page..." value="${esc(CAT_QUEUE_STATE.pageSearch)}" oninput="CAT_QUEUE_STATE.pageSearch=this.value;renderCategoryQueueWorkspace('${mode}', _catQueuePostsForMode('${mode}'))">
          <div class="cat-page-list">${pageListHtml}</div>
        </div>

        <div class="cat-main-col">
          <!-- PAGE ACTION HEADER -->
          <div class="home-panel" style="padding:11px 14px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
            <div>
              <div style="font-size:14px;font-weight:700;color:var(--text);display:flex;align-items:center;gap:8px;">
                <span>${activeProfile ? `🏪 ${esc(activeProfile.name)}` : '📚 Tất cả Page'}</span>
                <span class="pill ${CAT_QUEUE_STATE.platform || 'status-review'}" style="font-size:10px;padding:2px 7px;">
                  ${CAT_QUEUE_STATE.platform ? CAT_QUEUE_STATE.platform.toUpperCase() : 'ĐA NỀN TẢNG'} · ${pagePosts.length} bài
                </span>
              </div>
              <div style="font-size:11.5px;color:var(--text-dim);margin-top:2px;">
                ${isReview ? 'Kiểm tra lịch phủ ngày bên trên và duyệt từng bài hoặc duyệt hàng loạt ở bảng bên dưới.' : 'Các bài đã duyệt sẵn sàng đăng theo từng Page.'}
              </div>
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
              <button class="btn-notion" style="padding:4px 9px;font-size:11.5px;" onclick="catToggleCalendar()">
                📅 ${CAT_QUEUE_STATE.showCalendar ? 'Thu gọn Lịch' : 'Hiện Lịch'}
              </button>
              ${isReview && canApprove && selectedInVisible.length > 0 ? `
                <button class="btn-notion primary" style="padding:4px 10px;font-size:11.5px;" onclick="catBulkUpdateStatus(${selectedIdsJson}, 'approved')">
                  ✓ Duyệt ${selectedInVisible.length} bài đã chọn
                </button>
              ` : ''}
              ${isReview && canApprove && pagePosts.length > 0 ? `
                <button class="btn-notion primary" style="padding:4px 10px;font-size:11.5px;background:#059669;border-color:#10b981;" onclick="catBulkUpdateStatus(${pagePostIdsJson}, 'approved')">
                  ✅ Duyệt hết ${activeProfile ? 'Page này' : 'nhóm này'} (${pagePosts.length})
                </button>
              ` : ''}
              ${!isReview && activeProfile?.chrome_profile_dir ? `
                <button class="btn-notion" style="padding:4px 10px;font-size:11.5px;" onclick="openChromeProf('${esc(activeProfile.chrome_profile_dir)}')">
                  🚀 Mở Chrome
                </button>
              ` : ''}
            </div>
          </div>

          <!-- BLOCK A: CALENDAR OF SELECTED PAGE -->
          ${CAT_QUEUE_STATE.showCalendar ? _renderCatMiniCalendar(pagePosts) : ''}

          <!-- BLOCK B: CONTENT TABLE OF SELECTED PAGE -->
          <div class="home-panel" style="padding:12px;">
            <div class="home-panel-head" style="margin-bottom:8px;">
              <strong style="font-size:13px;">📋 Bảng Content ${activeProfile ? `— ${esc(activeProfile.name)}` : ''} (${tablePosts.length} bài)</strong>
              ${CAT_QUEUE_STATE.selectedDate ? `<span style="font-size:11.5px;color:#93c5fd;">Đang xem ngày ${esc(CAT_QUEUE_STATE.selectedDate)}</span>` : ''}
            </div>
            <div class="notion-table-wrap">
              <table class="notion-table ov-compact-table">
                <thead>
                  <tr>
                    <th style="width:34px;">
                      <input type="checkbox" ${allVisibleChecked ? 'checked' : ''} onchange="catToggleSelectAllVisible(this.checked, ${visibleIdsJson})" style="accent-color:#3b82f6;cursor:pointer;">
                    </th>
                    <th>Nội dung bài viết</th>
                    <th>Nền tảng</th>
                    <th>Lịch hẹn</th>
                    <th style="text-align:right;">Thao tác</th>
                  </tr>
                </thead>
                <tbody>${tableRowsHtml}</tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;
  refreshIcons();
}
