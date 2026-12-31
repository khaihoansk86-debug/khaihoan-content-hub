// =========================================================================
// CATEGORY APPROVAL & READY QUEUE (PLATFORM -> PAGE -> CALENDAR + TABLE)
// =========================================================================

const CAT_PLAT_DEFS = [
  { id: '', label: 'Tất cả nền tảng', iconHtml: () => '<i data-lucide="layers" style="width:13px;height:13px;"></i>' },
  { id: 'fb', label: 'Facebook', iconHtml: () => (window.hubPlatSvg ? window.hubPlatSvg('fb', 12) : '') },
  { id: 'threads', label: 'Threads', iconHtml: () => (window.hubPlatSvg ? window.hubPlatSvg('threads', 12) : '') },
  { id: 'ig', label: 'Instagram', iconHtml: () => (window.hubPlatSvg ? window.hubPlatSvg('ig', 12) : '') },
  { id: 'tiktok', label: 'TikTok', iconHtml: () => (window.hubPlatSvg ? window.hubPlatSvg('tiktok', 12) : '') },
  { id: 'web', label: 'Website', iconHtml: () => (window.hubPlatSvg ? window.hubPlatSvg('web', 12) : '') },
];

const CAT_QUEUE_STATE = {
  mode: 'review', // 'review' | 'approved' | 'posted' | 'threads_replies'
  platform: '',
  profileId: '',
  channelId: '',
  pageSearch: '',
  postSearch: '',
  monthFilter: '__auto__',
  collapsedMonths: new Set(),
  selectedDate: '',
  onlyAnti: false,
  threadsReplyFilter: 'all', // 'all' | 'replied' | 'drip_queued' | 'batch_ready' | 'error'
  threadsChannelFilter: '',
  threadsFeedCache: null,
  showCalendar: true,
  calMode: 'week', // 'week' (Page x Day matrix) | 'month'
  weekOffset: 0,
  calYear: new Date().getFullYear(),
  calMonth: new Date().getMonth(), // 0-11
  selectedIds: new Set(),
};

function _catQueuePostsForMode(mode) {
  const all = STATE.all_posts || STATE.posts || [];
  if (mode === 'posted') {
    return all.filter(p => p.status === 'posted' || Boolean(p.auto_publish_error));
  }
  if (mode === 'approved') {
    return all.filter(p => p.status === 'approved' || p.status === 'filled');
  }
  return all.filter(p => p.status === mode);
}

window.catSelectMode = async newMode => {
  CAT_QUEUE_STATE.mode = newMode;
  CAT_QUEUE_STATE.selectedDate = '';
  CAT_QUEUE_STATE.selectedIds.clear();
  if (newMode === 'threads_replies') {
    CAT_QUEUE_STATE.platform = 'threads';
    await renderThreadsRepliesQueue();
    return;
  }
  renderCategoryQueueWorkspace(newMode, _catQueuePostsForMode(newMode));
};

let _CAT_SEARCH_TIMER = 0;

window.onCatPostSearchInput = val => {
  CAT_QUEUE_STATE.postSearch = String(val || '');
  clearTimeout(_CAT_SEARCH_TIMER);
  _CAT_SEARCH_TIMER = setTimeout(() => {
    renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
    const inp = $('catPostSearchInp');
    if (inp) {
      inp.focus();
      const len = inp.value.length;
      try { inp.setSelectionRange(len, len); } catch (_) {}
    }
  }, 110);
};

window.clearCatPostSearch = () => {
  CAT_QUEUE_STATE.postSearch = '';
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
  $('catPostSearchInp')?.focus();
};

window.setCatMonthFilter = ym => {
  CAT_QUEUE_STATE.monthFilter = ym || 'all';
  CAT_QUEUE_STATE.selectedDate = '';
  if (ym && ym !== 'all' && ym !== '__auto__') CAT_QUEUE_STATE.collapsedMonths.delete(ym);
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
};

window.toggleCatMonthGroupCollapse = ym => {
  if (CAT_QUEUE_STATE.collapsedMonths.has(ym)) CAT_QUEUE_STATE.collapsedMonths.delete(ym);
  else CAT_QUEUE_STATE.collapsedMonths.add(ym);
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
};

window.catClearSelectedDate = () => {
  CAT_QUEUE_STATE.selectedDate = '';
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
};

window.catToggleOnlyAnti = () => {
  CAT_QUEUE_STATE.onlyAnti = !CAT_QUEUE_STATE.onlyAnti;
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
};

window.catSetThreadsReplyFilter = (key, val) => {
  CAT_QUEUE_STATE[key] = val;
  renderThreadsRepliesQueue();
};

async function renderThreadsRepliesQueue(forceReload = false) {
  const mount = $('dbViewMount');
  if (!mount) return;
  const profiles = STATE.profiles || [];
  const pMap = Object.fromEntries(profiles.map(p => [p.id, p]));
  if (!CAT_QUEUE_STATE.threadsFeedCache || forceReload) {
    mount.innerHTML = `<div class="home-panel" style="padding:20px;color:var(--text-dim);font-size:12.5px;">⏳ Đang tải lịch sử &amp; thông báo Threads Reply theo Dự án &amp; Page...</div>`;
    try {
      const r = await req('/api/threads/hot-feed?status=all&limit=150');
      CAT_QUEUE_STATE.threadsFeedCache = (r && r.items) ? r.items : [];
    } catch (e) {
      CAT_QUEUE_STATE.threadsFeedCache = [];
    }
  }
  const allItems = (CAT_QUEUE_STATE.threadsFeedCache || []).filter(it =>
    ['replied', 'drip_queued', 'batch_ready'].includes(it.status) || Boolean(it.reply_error)
  );
  const byProf = allItems.filter(it => !CAT_QUEUE_STATE.profileId || it.profile_id === CAT_QUEUE_STATE.profileId);
  const chHandles = [...new Set(byProf.map(it => it.assigned_handle || it.channel_handle).filter(Boolean))];
  const byCh = byProf.filter(it => !CAT_QUEUE_STATE.threadsChannelFilter || (it.assigned_handle || it.channel_handle) === CAT_QUEUE_STATE.threadsChannelFilter);
  const filtered = byCh.filter(it => {
    const f = CAT_QUEUE_STATE.threadsReplyFilter || 'all';
    if (f === 'error') return Boolean(it.reply_error);
    if (f === 'all') return true;
    return it.status === f;
  });

  const repliedCnt = byCh.filter(x => x.status === 'replied').length;
  const dripCnt = byCh.filter(x => x.status === 'drip_queued').length;
  const readyCnt = byCh.filter(x => x.status === 'batch_ready').length;
  const errCnt = byCh.filter(x => Boolean(x.reply_error)).length;

  const modeTabsHtml = _catRenderModeTabs('threads_replies');
  const rowsHtml = filtered.map(it => {
    const prof = pMap[it.profile_id] || { name: it.profile_id || 'Khải Hoàn' };
    const handle = it.assigned_handle || it.channel_handle || '@threads';
    const stBadge = it.status === 'replied'
      ? `<span class="pill" style="background:rgba(16,185,129,0.18);color:#6ee7b7;font-size:10.5px;">✓ Đã Reply</span>`
      : (it.status === 'drip_queued'
        ? `<span class="pill" style="background:rgba(59,130,246,0.18);color:#93c5fd;font-size:10.5px;">⏱ Hẹn rải ${esc((it.drip_scheduled_at || '').slice(11, 16))}</span>`
        : `<span class="pill" style="background:rgba(245,158,11,0.18);color:#fcd34d;font-size:10.5px;">📝 Chờ rải</span>`);
    return `
      <div style="padding:11px 14px;border:1px solid var(--border);border-radius:10px;background:rgba(255,255,255,0.02);display:flex;flex-direction:column;gap:6px;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            ${stBadge}
            <span class="pill threads" style="font-size:10.5px;">${esc(handle)}</span>
            <span style="font-size:11.5px;color:var(--text-dim);">${esc(prof.name)} · Gốc: <b>${esc(it.author_handle || '')}</b></span>
          </div>
          <div style="display:flex;align-items:center;gap:8px;font-size:11px;color:var(--text-dim);">
            <span>${esc(it.replied_at || it.drip_scheduled_at || it.scraped_at || '')}</span>
            ${it.post_url ? `<a href="${esc(it.post_url)}" target="_blank" class="btn-notion" style="padding:2px 8px;font-size:11px;text-decoration:none;">Mở Thread ↗</a>` : ''}
          </div>
        </div>
        <div style="font-size:12px;color:var(--text-muted);line-height:1.45;"><b>Thread gốc:</b> ${esc((it.content || '').slice(0, 190))}</div>
        ${it.drafted_reply ? `<div style="font-size:12px;color:var(--text);background:rgba(16,185,129,0.06);border-left:3px solid #10b981;padding:6px 10px;border-radius:4px;"><b>Reply:</b> ${esc(it.drafted_reply)}</div>` : ''}
        ${it.reply_error ? `<div style="font-size:11.5px;color:#f87171;">⚠️ Lỗi: ${esc(it.reply_error)}</div>` : ''}
      </div>
    `;
  }).join('') || `<div class="home-panel" style="padding:24px;text-align:center;color:var(--text-dim);font-size:12.5px;">Chưa có Thread nào đã/đang Reply trong bộ lọc này.</div>`;

  mount.innerHTML = `
    <div style="display:flex;flex-direction:column;gap:12px;">
      ${modeTabsHtml}
      <div class="home-panel" style="padding:12px 14px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <select class="notion-input" style="width:auto;padding:5px 9px;font-size:12px;" onchange="catSetThreadsReplyFilter('profileId', this.value)">
            <option value="">Tất cả Dự án (${profiles.length})</option>
            ${profiles.map(p => `<option value="${esc(p.id)}" ${CAT_QUEUE_STATE.profileId === p.id ? 'selected' : ''}>${esc(p.name)}</option>`).join('')}
          </select>
          <select class="notion-input" style="width:auto;padding:5px 9px;font-size:12px;" onchange="catSetThreadsReplyFilter('threadsChannelFilter', this.value)">
            <option value="">Tất cả Kênh Threads (${chHandles.length})</option>
            ${chHandles.map(h => `<option value="${esc(h)}" ${CAT_QUEUE_STATE.threadsChannelFilter === h ? 'selected' : ''}>${esc(h)}</option>`).join('')}
          </select>
          <button class="cat-plat-pill ${CAT_QUEUE_STATE.threadsReplyFilter === 'all' ? 'active' : ''}" onclick="catSetThreadsReplyFilter('threadsReplyFilter','all')">Tất cả <span class="cnt">${byCh.length}</span></button>
          <button class="cat-plat-pill ${CAT_QUEUE_STATE.threadsReplyFilter === 'replied' ? 'active' : ''}" onclick="catSetThreadsReplyFilter('threadsReplyFilter','replied')">✓ Đã Reply <span class="cnt">${repliedCnt}</span></button>
          <button class="cat-plat-pill ${CAT_QUEUE_STATE.threadsReplyFilter === 'drip_queued' ? 'active' : ''}" onclick="catSetThreadsReplyFilter('threadsReplyFilter','drip_queued')">⏱ Đang rải <span class="cnt">${dripCnt}</span></button>
          <button class="cat-plat-pill ${CAT_QUEUE_STATE.threadsReplyFilter === 'batch_ready' ? 'active' : ''}" onclick="catSetThreadsReplyFilter('threadsReplyFilter','batch_ready')">📝 Chờ rải <span class="cnt">${readyCnt}</span></button>
          ${errCnt ? `<button class="cat-plat-pill ${CAT_QUEUE_STATE.threadsReplyFilter === 'error' ? 'active' : ''}" onclick="catSetThreadsReplyFilter('threadsReplyFilter','error')">⚠️ Lỗi <span class="cnt">${errCnt}</span></button>` : ''}
        </div>
        <button class="btn-notion" style="font-size:12px;padding:5px 10px;" onclick="renderThreadsRepliesQueue(true)">🔄 Làm mới</button>
      </div>
      <div style="display:flex;flex-direction:column;gap:8px;">${rowsHtml}</div>
    </div>
  `;
}

function _catRenderModeTabs(activeMode) {
  const all = STATE.all_posts || STATE.posts || [];
  const revCnt = all.filter(p => p.status === 'review').length;
  const appCnt = all.filter(p => p.status === 'approved' || p.status === 'filled').length;
  const postCnt = all.filter(p => p.status === 'posted' || Boolean(p.auto_publish_error)).length;
  return `
    <div class="cat-plat-bar">
      <span class="ov-strip-label">LUỒNG VIỆC</span>
      <button class="cat-plat-pill ${activeMode === 'review' ? 'active' : ''}" onclick="catSelectMode('review')"><i data-lucide="clock" style="width:13px;height:13px;"></i> Chờ duyệt <span class="cnt">${revCnt}</span></button>
      <button class="cat-plat-pill ${activeMode === 'approved' ? 'active' : ''}" onclick="catSelectMode('approved')"><i data-lucide="check-circle-2" style="width:13px;height:13px;"></i> Sẵn sàng đăng <span class="cnt">${appCnt}</span></button>
      <button class="cat-plat-pill ${activeMode === 'posted' ? 'active' : ''}" onclick="catSelectMode('posted')"><i data-lucide="send" style="width:13px;height:13px;"></i> Đã đăng &amp; Lỗi <span class="cnt">${postCnt}</span></button>
      <button class="cat-plat-pill ${activeMode === 'threads_replies' ? 'active' : ''}" onclick="catSelectMode('threads_replies')">${window.hubPlatSvg ? window.hubPlatSvg('threads', 12) : ''} Threads Đã Reply</button>
    </div>
  `;
}

window.catSelectPlatform = plat => {
  CAT_QUEUE_STATE.platform = plat;
  CAT_QUEUE_STATE.profileId = '';
  CAT_QUEUE_STATE.channelId = '';
  CAT_QUEUE_STATE.selectedDate = '';
  CAT_QUEUE_STATE.selectedIds.clear();
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
};

window.catSelectChannel = (cid, pid = '') => {
  CAT_QUEUE_STATE.channelId = cid;
  CAT_QUEUE_STATE.profileId = pid;
  CAT_QUEUE_STATE.selectedDate = '';
  CAT_QUEUE_STATE.selectedIds.clear();
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
};

window.catSelectProfile = pid => {
  CAT_QUEUE_STATE.profileId = pid;
  CAT_QUEUE_STATE.channelId = '';
  CAT_QUEUE_STATE.selectedDate = '';
  CAT_QUEUE_STATE.selectedIds.clear();
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
};

window.catSetCalMode = m => {
  CAT_QUEUE_STATE.calMode = m === 'month' ? 'month' : 'week';
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
};

window.catShiftWeek = delta => {
  CAT_QUEUE_STATE.weekOffset = delta === 0 ? 0 : (CAT_QUEUE_STATE.weekOffset || 0) + delta;
  renderCategoryQueueWorkspace(CAT_QUEUE_STATE.mode, _catQueuePostsForMode(CAT_QUEUE_STATE.mode));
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
  if (newStatus === 'approved' && typeof isPostScheduleOverdue === 'function') {
    const p = (STATE.all_posts || STATE.posts || []).find(x => x.id === postId);
    if (p && isPostScheduleOverdue(p) && typeof openQuickScheduleModal === 'function') {
      openQuickScheduleModal(postId, true, null);
      return;
    }
  }
  try {
    await req(`/api/posts/${postId}`, { method: 'PATCH', body: JSON.stringify({ status: newStatus }) });
    CAT_QUEUE_STATE.selectedIds.delete(postId);
    toast(newStatus === 'approved' ? '✅ Đã phê duyệt bài chờ đăng đúng lịch!' : (newStatus === 'posted' ? '🎉 Đã đánh dấu đã đăng!' : '↩️ Đã chuyển về bản nháp'));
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
    let updatedCnt = 0;
    let skippedOverdue = [];
    for (const id of ids) {
      if (newStatus === 'approved' && typeof isPostScheduleOverdue === 'function') {
        const p = (STATE.all_posts || STATE.posts || []).find(x => x.id === id);
        if (p && isPostScheduleOverdue(p)) {
          skippedOverdue.push(p.ref_code || id);
          continue;
        }
      }
      await req(`/api/posts/${id}`, { method: 'PATCH', body: JSON.stringify({ status: newStatus }) });
      updatedCnt++;
    }
    CAT_QUEUE_STATE.selectedIds.clear();
    if (skippedOverdue.length > 0) {
      toast(`✅ Đã duyệt ${updatedCnt} bài lịch mới · ⚠️ Giữ lại ${skippedOverdue.length} bài quá hạn lịch cũ (${skippedOverdue.slice(0, 4).join(', ')}) — bấm vào giờ để đổi ngày mới!`);
    } else {
      toast(newStatus === 'approved' ? `✅ Đã duyệt nhanh ${updatedCnt} bài!` : `🎉 Đã cập nhật ${updatedCnt} bài!`);
    }
    await loadData();
  } catch (e) { toast(e.message); }
};

function _renderCatWeekMatrix(allModePosts, pageEntries) {
  const todayStr = getLocalDateStr();
  const base = new Date();
  const dow = (base.getDay() + 6) % 7; // Monday = 0
  const monday = new Date(base.getFullYear(), base.getMonth(), base.getDate() - dow + ((CAT_QUEUE_STATE.weekOffset || 0) * 7));
  const dayNames = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN'];
  const days = [];
  for (let i = 0; i < 7; i++) {
    const d = new Date(monday.getFullYear(), monday.getMonth(), monday.getDate() + i);
    const ds = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    days.push({ ds, label: `${dayNames[i]} ${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')}`, isToday: ds === todayStr });
  }

  // Use all posts across statuses (except trash) to show real daily coverage per Page!
  const allActive = (STATE.all_posts || STATE.posts || []).filter(p => !CAT_QUEUE_STATE.platform || p.platform === CAT_QUEUE_STATE.platform);
  const targetPages = CAT_QUEUE_STATE.channelId
    ? pageEntries.filter(e => e.cid === CAT_QUEUE_STATE.channelId)
    : pageEntries;

  const statusColor = st => {
    if (st === 'posted') return { bg: 'rgba(16,185,129,0.16)', fg: '#6ee7b7', bd: 'rgba(16,185,129,0.35)', icon: '🚀' };
    if (st === 'approved' || st === 'filled') return { bg: 'rgba(59,130,246,0.18)', fg: '#93c5fd', bd: 'rgba(59,130,246,0.38)', icon: '✅' };
    if (st === 'review') return { bg: 'rgba(245,158,11,0.18)', fg: '#fcd34d', bd: 'rgba(245,158,11,0.38)', icon: '⏳' };
    return { bg: 'rgba(148,163,184,0.12)', fg: '#cbd5e1', bd: 'rgba(148,163,184,0.25)', icon: '📝' };
  };

  const rowsHtml = targetPages.map(e => {
    const rowCells = days.map(d => {
      const cellPosts = allActive.filter(p =>
        (p.channel_id || p.profile_id) === e.cid && p.scheduled_date === d.ds
      ).sort((a, b) => (a.scheduled_time || '').localeCompare(b.scheduled_time || ''));
      const isSelDay = CAT_QUEUE_STATE.selectedDate === d.ds;
      const pills = cellPosts.map(p => {
        const sc = statusColor(p.status);
        return `
          <div onclick="event.stopPropagation();openSidePeek('${p.id}')" title="${esc((p.scheduled_time || '') + ' · ' + (p.title || ''))}"
               style="background:${sc.bg};color:${sc.fg};border:1px solid ${sc.bd};border-radius:5px;padding:2px 5px;font-size:10.5px;line-height:1.3;cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
            ${sc.icon} <b>${esc(p.scheduled_time || '09:00')}</b> ${esc((p.title || '').replace(/^\[[^\]]+\]\s*/, '').slice(0, 18) || p.ref_code || 'Bài')}
          </div>
        `;
      }).join('');
      return `
        <td onclick="catSelectDay('${d.ds}')" style="vertical-align:top;padding:6px;min-width:118px;max-width:150px;cursor:pointer;${d.isToday ? 'background:rgba(59,130,246,0.06);' : ''}${isSelDay ? 'outline:1px solid #3b82f6;' : ''}">
          ${pills ? `<div style="display:flex;flex-direction:column;gap:4px;">${pills}</div>` : `<div style="font-size:10.5px;color:var(--text-dim);opacity:0.45;text-align:center;padding:6px 0;">— Trống</div>`}
        </td>
      `;
    }).join('');
    return `
      <tr>
        <td style="padding:7px 10px;min-width:175px;max-width:210px;vertical-align:middle;cursor:pointer;" data-tip="${esc(e.name)}" onclick="catSelectChannel('${esc(e.cid)}', '${esc(e.pid)}')">
          <div style="font-size:12px;font-weight:700;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${e.platIcon} ${esc(e.name)}</div>
          <div style="font-size:10px;color:var(--text-dim);">${esc(e.profName)}</div>
        </td>
        ${rowCells}
      </tr>
    `;
  }).join('') || `<tr><td colspan="8" style="text-align:center;padding:16px;color:var(--text-dim);font-size:12px;">Chưa có Page nào trong bộ lọc hiện tại.</td></tr>`;

  return `
    <div class="home-panel" style="padding:12px;">
      <div class="home-panel-head" style="margin-bottom:8px;flex-wrap:wrap;gap:8px;">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <strong style="font-size:13px;">📅 Toàn cảnh Kế hoạch Theo Ngày (${days[0].label.slice(3)} – ${days[6].label.slice(3)})</strong>
          ${CAT_QUEUE_STATE.selectedDate ? `<button class="btn-notion" style="padding:2px 8px;font-size:11px;color:#93c5fd;" onclick="catSelectDay('')">Đang lọc: ${esc(CAT_QUEUE_STATE.selectedDate)} ✕</button>` : `<span style="font-size:11px;color:var(--text-dim);">Bấm vào ngày để lọc bảng · ⏳ Chờ duyệt · ✅ Đã duyệt · 🚀 Đã đăng</span>`}
        </div>
        <div style="display:flex;gap:5px;align-items:center;">
          <button class="btn-notion" style="padding:2px 8px;font-size:11px;" onclick="catShiftWeek(-1)">‹ Tuần trước</button>
          <button class="btn-notion" style="padding:2px 8px;font-size:11px;" onclick="catShiftWeek(0)">Tuần này</button>
          <button class="btn-notion" style="padding:2px 8px;font-size:11px;" onclick="catShiftWeek(1)">Tuần sau ›</button>
          <button class="btn-notion" style="padding:2px 8px;font-size:11px;" onclick="catSetCalMode('month')">📆 Lịch tháng</button>
        </div>
      </div>
      <div class="notion-table-wrap" style="overflow-x:auto;">
        <table class="notion-table ov-compact-table" style="width:100%;">
          <thead>
            <tr>
              <th>Page / Kênh</th>
              ${days.map(d => `<th onclick="catSelectDay('${d.ds}')" style="cursor:pointer;text-align:center;${d.isToday ? 'color:#60a5fa;' : ''}${CAT_QUEUE_STATE.selectedDate === d.ds ? 'background:rgba(59,130,246,0.14);' : ''}">${d.label}${d.isToday ? ' •' : ''}</th>`).join('')}
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
    </div>
  `;
}

function _renderCatMiniCalendar(posts) {
  const year = CAT_QUEUE_STATE.calYear;
  const month = CAT_QUEUE_STATE.calMonth;
  const todayStr = getLocalDateStr();
  const firstDay = new Date(year, month, 1);
  const startDow = (firstDay.getDay() + 6) % 7; // Monday = 0
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  const totalCells = Math.ceil((startDow + daysInMonth) / 7) * 7;
  const startDate = new Date(year, month, 1 - startDow);

  const byDate = {};
  posts.forEach(p => {
    if (!p.scheduled_date) return;
    if (!byDate[p.scheduled_date]) byDate[p.scheduled_date] = [];
    byDate[p.scheduled_date].push(p);
  });

  const heads = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN'].map(d => `<div class="cat-cal-head">${d}</div>`).join('');
  const cells = [];
  for (let i = 0; i < totalCells; i++) {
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

  // 2. Group by real Channel / Page (channel_id) within active Platform
  const chMetaMap = {};
  profiles.forEach(prof => {
    (prof.channels || []).forEach(ch => {
      if (ch.active === false) return;
      chMetaMap[ch.id] = {
        cid: ch.id,
        pid: prof.id,
        profName: prof.name,
        name: ch.name || prof.name,
        platform: ch.platform || 'fb',
        platIcon: window.hubPlatSvg ? window.hubPlatSvg(ch.platform || 'fb', 12) : '',
        chromeDir: prof.chrome_profile_dir || '',
      };
    });
  });

  const chCountMap = {};
  // Include all active channels matching platform filter even if 0 posts in this mode so planner sees empty Pages!
  Object.values(chMetaMap).forEach(meta => {
    if (!CAT_QUEUE_STATE.platform || meta.platform === CAT_QUEUE_STATE.platform) {
      chCountMap[meta.cid] = 0;
    }
  });
  platPosts.forEach(p => {
    const key = p.channel_id || p.profile_id;
    if (!chMetaMap[key]) {
      const prof = pMap[p.profile_id] || { id: p.profile_id, name: p.profile_id, chrome_profile_dir: '' };
      chMetaMap[key] = {
        cid: key,
        pid: prof.id,
        profName: prof.name,
        name: prof.name,
        platform: p.platform || 'fb',
        platIcon: window.hubPlatSvg ? window.hubPlatSvg(p.platform || 'fb', 12) : '',
        chromeDir: prof.chrome_profile_dir || '',
      };
    }
    chCountMap[key] = (chCountMap[key] || 0) + 1;
  });

  const normFn = window.hubNormSmartVn || (s => String(s || '').toLowerCase().trim());
  const q = normFn(CAT_QUEUE_STATE.pageSearch || '');
  const pageEntries = Object.entries(chCountMap)
    .map(([cid, count]) => ({ cid, count, ...chMetaMap[cid] }))
    .filter(e => !q || normFn(`${e.name} ${e.profName}`).includes(q))
    .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));

  if (CAT_QUEUE_STATE.channelId && !chCountMap.hasOwnProperty(CAT_QUEUE_STATE.channelId)) {
    CAT_QUEUE_STATE.channelId = '';
  }

  const activeEntry = CAT_QUEUE_STATE.channelId ? (chMetaMap[CAT_QUEUE_STATE.channelId] || null) : null;
  const activeProfile = activeEntry ? (pMap[activeEntry.pid] || { id: activeEntry.pid, name: activeEntry.profName }) : null;
  const pagePostsRaw = CAT_QUEUE_STATE.channelId
    ? platPosts.filter(p => (p.channel_id || p.profile_id) === CAT_QUEUE_STATE.channelId)
    : platPosts;
  const pagePosts = (isReview && CAT_QUEUE_STATE.onlyAnti)
    ? pagePostsRaw.filter(p => p.next_actor === 'anti')
    : pagePostsRaw;

  const rawPostSearch = (CAT_QUEUE_STATE.postSearch || '').trim();
  const postSearchTokens = normFn(rawPostSearch.replace(/^#/, '')).split(' ').filter(Boolean);
  const dateAndSearchPosts = pagePosts.filter(p => {
    if (CAT_QUEUE_STATE.selectedDate && p.scheduled_date !== CAT_QUEUE_STATE.selectedDate) return false;
    if (postSearchTokens.length) {
      const chMeta = chMetaMap[p.channel_id || p.profile_id] || null;
      const prof = pMap[p.profile_id] || null;
      if (typeof window.hubMatchPostSmartTokens === 'function') {
        if (!window.hubMatchPostSmartTokens(p, postSearchTokens, prof, chMeta ? chMeta.name : '')) return false;
      } else {
        const hay = normFn(`${p.ref_code || ''} ${p.title || ''} ${p.caption || ''} ${chMeta?.name || ''} ${prof?.name || ''} ${p.scheduled_date || ''}`);
        if (!postSearchTokens.every(tk => hay.includes(tk))) return false;
      }
    }
    return true;
  });

  const monthKeyFn = window.hubPostMonthKey || (p => (/^\d{4}-\d{2}/.test(String(p?.scheduled_date || '')) ? String(p.scheduled_date).slice(0, 7) : 'unscheduled'));
  const fmtMonthTitleFn = window.hubFmtMonthGroupTitle || (ym => (ym === 'unscheduled' ? 'Chưa đặt ngày đăng' : ym));
  const monthRes = (typeof window.hubResolveMonthFilter === 'function' && !CAT_QUEUE_STATE.selectedDate)
    ? window.hubResolveMonthFilter(dateAndSearchPosts, CAT_QUEUE_STATE.monthFilter, postSearchTokens.length > 0, 24)
    : {
        monthCountsMap: dateAndSearchPosts.reduce((acc, p) => { const k = monthKeyFn(p); acc[k] = (acc[k] || 0) + 1; return acc; }, {}),
        sortedMonthKeys: [],
        effMonthFilter: 'all',
        nowYm: new Date().toISOString().slice(0, 7),
        filteredByMonth: dateAndSearchPosts,
      };

  const sortDesc = mode === 'posted';
  const tablePosts = monthRes.filteredByMonth.slice().sort((a, b) => {
    const ka = `${a.scheduled_date || ''} ${a.scheduled_time || ''}`;
    const kb = `${b.scheduled_date || ''} ${b.scheduled_time || ''}`;
    return sortDesc ? kb.localeCompare(ka) : ka.localeCompare(kb);
  });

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
        ${pl.iconHtml ? pl.iconHtml() : ''}
        <span>${pl.label}</span>
        <span class="cnt">${cnt}</span>
      </button>
    `;
  }).join('');

  // Render Level 2: Real Page / Channel Category List
  const pageListHtml = pageEntries.length ? `
    <div class="cat-page-item ${!CAT_QUEUE_STATE.channelId ? 'active' : ''}" onclick="catSelectChannel('', '')">
      <span style="font-size:12.5px;font-weight:600;display:inline-flex;align-items:center;gap:6px;"><i data-lucide="layers" style="width:13.5px;height:13.5px;"></i> Tất cả Page (${pageEntries.length})</span>
      <span class="badge-cnt ${isReview ? '' : 'green'}">${platPosts.length}</span>
    </div>
    ${pageEntries.map(e => `
      <div class="cat-page-item ${CAT_QUEUE_STATE.channelId === e.cid ? 'active' : ''}" data-tip="${esc(e.name)}" onclick="catSelectChannel('${esc(e.cid)}', '${esc(e.pid)}')">
        <div style="min-width:0;flex:1;">
          <div style="font-size:12px;font-weight:600;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${e.platIcon} ${esc(e.name)}</div>
          <div style="font-size:10px;color:var(--text-dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(e.profName)}</div>
        </div>
        <span class="badge-cnt ${isReview ? '' : 'green'}" style="${e.count === 0 ? 'opacity:0.4;' : ''}">${e.count}</span>
      </div>
    `).join('')}
  ` : `<div style="font-size:12px;color:var(--text-dim);padding:12px 4px;text-align:center;">Không có Page nào ở nền tảng này.</div>`;

  // Render Level 3: Table rows grouped by Month with collapsible headers
  const renderOneCatRow = p => {
    const prof = pMap[p.profile_id] || { name: p.profile_id };
    const chMeta = chMetaMap[p.channel_id || p.profile_id] || null;
    const refTxt = typeof _formatPostRef === 'function' ? _formatPostRef(p, prof) : (p.ref_code || '');
    const checked = CAT_QUEUE_STATE.selectedIds.has(p.id);
    const snippet = (p.caption || '').replace(/\s+/g, ' ').slice(0, 96);
    const audit = typeof wbAuditPost === 'function' ? wbAuditPost(p) : null;
    const ownerTag = p.owner_agent === 'gpt' ? '💬 GPT' : (p.owner_agent === 'gemini' ? '✨ Gemini' : (p.owner_agent === 'anti' ? '🤖 Anti' : (p.owner_agent === 'mcp_agent' ? '🤖 Agent' : '👤')));
    return `
      <tr onclick="openSidePeek('${p.id}')" style="cursor:pointer;">
        <td onclick="event.stopPropagation()" style="width:34px;">
          <input type="checkbox" ${checked ? 'checked' : ''} onchange="catTogglePostCheck('${p.id}', this.checked)" style="accent-color:#3b82f6;cursor:pointer;">
        </td>
        <td>
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            ${refTxt ? `<span class="ref-code-pill" style="font-size:10.5px;padding:1px 6px;" onclick="copyRefCode('${esc(refTxt)}','${esc(refTxt)}',event)">${esc(refTxt)}</span>` : ''}
            <span style="font-weight:600;color:var(--text);font-size:12.5px;">${esc(p.title || 'Chưa có tiêu đề')}</span>
            <span style="font-size:10px;color:var(--text-dim);">${ownerTag}</span>
            ${audit ? `<span class="lint-pill ${audit.scoreCls}" style="padding:1px 6px;font-size:10px;">${audit.scoreLabel}</span>` : ''}
          </div>
          ${snippet ? `<div style="font-size:11px;color:var(--text-dim);margin-top:2px;max-width:420px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(snippet)}</div>` : ''}
        </td>
        <td>
          <span class="pill ${p.platform}" style="font-size:10px;padding:1px 6px;">${p.platform.toUpperCase()}</span>
          ${!CAT_QUEUE_STATE.channelId ? `<div style="font-size:10.5px;color:var(--text-dim);margin-top:2px;max-width:170px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${esc(chMeta ? chMeta.name : prof.name)}">${esc(chMeta ? chMeta.name : prof.name)}</div>` : ''}
        </td>
        <td onclick="event.stopPropagation()" style="font-size:12px;white-space:nowrap;">
          ${typeof renderInteractiveScheduleChipHtml === 'function'
            ? renderInteractiveScheduleChipHtml(p)
            : `<div style="font-weight:600;">${esc(p.scheduled_date || 'Chưa đặt ngày')}</div><div style="font-size:11px;color:var(--text-dim);">${esc(p.scheduled_time || '09:00')}</div>`}
        </td>
        <td onclick="event.stopPropagation()" style="text-align:right;white-space:nowrap;">
          ${isReview && canApprove ? `
            <button class="btn-notion primary" style="padding:3px 9px;font-size:11px;" onclick="catQuickStatus('${p.id}', 'approved', event)">✓ Duyệt</button>
            <button class="btn-notion" style="padding:3px 8px;font-size:11px;" onclick="catReturnForEdit('${p.id}', '${esc((p.title || '').replace(/'/g, ''))}', event)">↩️ Sửa</button>
          ` : ''}
          ${mode === 'approved' ? `
            <button class="btn-notion primary" style="padding:3px 9px;font-size:11px;" onclick="catQuickStatus('${p.id}', 'posted', event)">✓ Đã đăng</button>
          ` : ''}
          ${p.post_url ? `<a href="${esc(p.post_url)}" target="_blank" onclick="event.stopPropagation()" class="btn-notion" style="padding:3px 7px;font-size:11px;text-decoration:none;">Bài ↗</a>` : ''}
          <button class="btn-notion" style="padding:3px 7px;font-size:11px;color:#93c5fd;" onclick="openMobilePreviewModal('${p.id}', event)" data-tip="Giả lập hiển thị trên Điện thoại">📱 ĐT</button>
          <button class="btn-notion" style="padding:3px 7px;font-size:11px;" onclick="openSidePeek('${p.id}')">Xem</button>
        </td>
      </tr>
    `;
  };

  const catMonthGroups = [];
  const catGMap = {};
  tablePosts.forEach(p => {
    const mk = monthKeyFn(p);
    if (!catGMap[mk]) {
      catGMap[mk] = { key: mk, items: [] };
      catMonthGroups.push(catGMap[mk]);
    }
    catGMap[mk].items.push(p);
  });
  // Sort month groups so 'unscheduled' is first, then newest month descending
  catMonthGroups.sort((a, b) => {
    if (a.key === 'unscheduled') return -1;
    if (b.key === 'unscheduled') return 1;
    return b.key.localeCompare(a.key);
  });

  const tableRowsHtml = catMonthGroups.length ? catMonthGroups.map(grp => {
    const isCollapsed = CAT_QUEUE_STATE.collapsedMonths.has(grp.key);
    const totalInM = monthRes.monthCountsMap[grp.key] || grp.items.length;
    const hdrHtml = `
      <tr class="fb-month-group-row" onclick="toggleCatMonthGroupCollapse('${esc(grp.key)}')">
        <td colspan="5">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
            <div style="display:flex;align-items:center;gap:8px;">
              <i data-lucide="${isCollapsed ? 'chevron-right' : 'chevron-down'}" style="width:15px;height:15px;color:#60a5fa;"></i>
              <strong style="font-size:12.8px;color:#eef6ff;">${esc(fmtMonthTitleFn(grp.key))}</strong>
              <span class="pill" style="font-size:10.5px;padding:1px 8px;background:rgba(56,156,255,0.22);color:#dbeafe;font-weight:700;">${totalInM} bài</span>
              ${grp.key === monthRes.nowYm ? `<span class="pill" style="font-size:10px;padding:1px 7px;background:rgba(16,185,129,0.18);color:#6ee7b7;">Tháng hiện tại</span>` : ''}
            </div>
            <span style="font-size:11.5px;color:#60a5fa;font-variant-numeric:tabular-nums;">${isCollapsed ? 'Bấm để mở' : 'Thu gọn'}</span>
          </div>
        </td>
      </tr>
    `;
    return hdrHtml + (isCollapsed ? '' : grp.items.map(renderOneCatRow).join(''));
  }).join('') : `<tr><td colspan="5" style="text-align:center;color:var(--text-dim);padding:24px;">${postSearchTokens.length ? `Không tìm thấy bài nào khớp "<b>${esc(rawPostSearch)}</b>". <button type="button" class="btn-notion" style="margin-left:8px;padding:2px 8px;font-size:11px;" onclick="clearCatPostSearch()">Xóa tìm kiếm</button>` : 'Không có bài viết nào trong lựa chọn hiện tại.'}</td></tr>`;

  const visibleIdsJson = JSON.stringify(visibleIds).replace(/"/g, "'");
  const selectedIdsJson = JSON.stringify(selectedInVisible).replace(/"/g, "'");
  const pagePostIdsJson = JSON.stringify(pagePosts.map(p => p.id)).replace(/"/g, "'");

  mount.innerHTML = `
    <div style="display:flex;flex-direction:column;gap:12px;">
      ${_catRenderModeTabs(mode)}
      <!-- LEVEL 1: PLATFORM CATEGORIES -->
      <div class="cat-plat-bar">
        <span class="ov-strip-label">NỀN TẢNG</span>
        ${platBarHtml}
        ${isReview ? `<button class="cat-plat-pill ${CAT_QUEUE_STATE.onlyAnti ? 'active' : ''}" style="margin-left:auto;" onclick="catToggleOnlyAnti()"><i data-lucide="image" style="width:13px;height:13px;"></i> Chờ ảnh Anti <span class="cnt">${pagePostsRaw.filter(p => p.next_actor === 'anti').length}</span></button>` : ''}
      </div>

      <!-- LEVEL 2 (PAGES) + LEVEL 3 (CALENDAR + TABLE OF PAGE) -->
      <div class="cat-workspace-grid">
        <div class="cat-page-sidebar">
          <div style="font-size:11px;font-weight:700;color:var(--text-dim);text-transform:uppercase;letter-spacing:0.05em;">
            DANH MỤC PAGE (${pageEntries.length})
          </div>
          <input class="filter-select" style="width:100%;padding:5px 9px;font-size:12px;" placeholder="Tìm nhanh Page..." value="${esc(CAT_QUEUE_STATE.pageSearch)}" oninput="CAT_QUEUE_STATE.pageSearch=this.value;renderCategoryQueueWorkspace('${mode}', _catQueuePostsForMode('${mode}'))">
          <div class="cat-page-list">${pageListHtml}</div>
        </div>

        <div class="cat-main-col">
          <!-- PAGE ACTION HEADER -->
          <div class="home-panel" style="padding:11px 14px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
            <div>
              <div style="font-size:14px;font-weight:700;color:var(--text);display:flex;align-items:center;gap:8px;">
                <span>${activeEntry ? `${activeEntry.platIcon} ${esc(activeEntry.name)}` : '📚 Tất cả Page'}</span>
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

          <!-- BLOCK A: 7-DAY PAGE x DAY MATRIX OR MONTH CALENDAR -->
          ${CAT_QUEUE_STATE.showCalendar ? (CAT_QUEUE_STATE.calMode === 'month' ? `
            <div style="display:flex;justify-content:flex-end;margin-bottom:-4px;">
              <button class="btn-notion" style="padding:2px 8px;font-size:11px;" onclick="catSetCalMode('week')">📊 Quay về Ma trận 7 ngày (Page × Ngày)</button>
            </div>
            ${_renderCatMiniCalendar(pagePosts)}
          ` : _renderCatWeekMatrix(pagePosts, pageEntries)) : ''}

          <!-- BLOCK B: CONTENT TABLE OF SELECTED PAGE -->
          <div class="home-panel" style="padding:12px;">
            <div class="home-panel-head" style="margin-bottom:8px;flex-wrap:wrap;gap:8px;">
              <strong style="font-size:13px;">📋 Bảng Content ${activeEntry ? `— ${esc(activeEntry.name)}` : ''} (${tablePosts.length}/${pagePosts.length} bài)</strong>
              ${CAT_QUEUE_STATE.selectedDate ? `<button type="button" class="fb-filter-chip active" style="padding:3px 9px;font-size:11px;" onclick="catClearSelectedDate()">📅 Ngày ${esc(CAT_QUEUE_STATE.selectedDate)} ✕</button>` : ''}
            </div>
            <div class="fb-smart-subbar" style="margin-bottom:10px;padding-top:0;border-top:none;">
              <div class="fb-smart-search-box">
                <i data-lucide="search" style="width:14px;height:14px;color:#7dd3fc;flex-shrink:0;"></i>
                <input id="catPostSearchInp" class="fb-smart-search-inp" placeholder="Tìm nhanh bài theo mã #KH, tiêu đề, nội dung, tên Page, ngày (hỗ trợ gõ không dấu)..." value="${esc(CAT_QUEUE_STATE.postSearch || '')}" oninput="onCatPostSearchInput(this.value)">
                ${CAT_QUEUE_STATE.postSearch ? `<button type="button" onclick="clearCatPostSearch()" style="background:none;border:none;color:#94a3b8;cursor:pointer;padding:2px 4px;font-size:12px;" title="Xóa tìm kiếm">✕</button>` : ''}
              </div>
              ${!CAT_QUEUE_STATE.selectedDate ? `
                <div class="fb-month-rail">
                  <span style="font-size:11.5px;color:#8da0c2;font-weight:600;margin-right:2px;"><i data-lucide="calendar" style="width:12px;height:12px;vertical-align:-1px;"></i> Tháng:</span>
                  ${monthRes.sortedMonthKeys.map(mk => {
                    const isAct = monthRes.effMonthFilter === mk;
                    const lbl = mk === 'unscheduled' ? 'Chưa đặt lịch' : `Thg ${Number(mk.split('-')[1])}/${mk.split('-')[0]}`;
                    return `<button type="button" class="fb-filter-chip ${isAct ? 'active' : ''}" style="padding:4px 9px;font-size:11.5px;" onclick="setCatMonthFilter('${esc(mk)}')">${esc(lbl)} <span class="cnt">${monthRes.monthCountsMap[mk]}</span></button>`;
                  }).join('')}
                  <button type="button" class="fb-filter-chip ${monthRes.effMonthFilter === 'all' ? 'active' : ''}" style="padding:4px 9px;font-size:11.5px;" onclick="setCatMonthFilter('all')">Tất cả tháng <span class="cnt">${dateAndSearchPosts.length}</span></button>
                </div>
              ` : ''}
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
