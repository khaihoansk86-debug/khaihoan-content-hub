// =========================================================================
// NOTION-STYLE HIERARCHICAL KNOWLEDGE TREE + PLATFORM SKILLS + AUDIT HELPER
// =========================================================================

const STUDIO_PLATFORMS = [
  { id: 'fb', label: 'Facebook', short: 'FB', icon: '', maxChars: 2200, hookLimit: 125, maxTags: 5 },
  { id: 'threads', label: 'Threads', short: 'TH', icon: '', maxChars: 500, hookLimit: 90, maxTags: 1 },
  { id: 'ig', label: 'Instagram', short: 'IG', icon: '', maxChars: 2200, hookLimit: 125, maxTags: 15 },
  { id: 'tiktok', label: 'TikTok', short: 'TT', icon: '', maxChars: 1200, hookLimit: 100, maxTags: 5 },
];

const WB_FORBIDDEN_WORDS = ['trị dứt điểm', 'cam kết 100%', 'hết sạch hoàn toàn', 'khỏi vĩnh viễn', 'cấp tốc 1 đêm', 'bào mòn', 'lột tẩy'];

const KB_VIEW_STATE = {
  selectedCatId: '__all__', // '__all__' | '__platform__' | any category id
  selectedKbId: '',
  kbSearch: '',
  includeChildren: true,
  collapsedCatIds: new Set(),
};

window.wbAuditPost = function wbAuditPost(post) {
  const plat = post?.platform || 'fb';
  const meta = STUDIO_PLATFORMS.find(p => p.id === plat) || STUDIO_PLATFORMS[0];
  const skill = (STATE.skills || []).find(s => s.platform === plat);
  const rules = (skill && skill.rules) || {};
  const maxChars = rules.max_chars || meta.maxChars;
  const hookLimit = rules.hook_limit || meta.hookLimit;
  const maxTags = rules.max_hashtags ?? meta.maxTags;

  const text = (post?.caption || '').trim();
  const len = text.length;
  const firstLine = (text.split(/\n/)[0] || '').trim();
  const hookLen = firstLine.length;
  const tags = text.match(/#[\p{L}\p{N}_]+/gu) || [];
  const hasCta = /(\?|nhắn|inbox|ib\b|comment|bình luận|lưu bài|lưu lại|đặt lịch|follow|link|👉|👇|📩|💬)/i.test(text);
  const badWords = WB_FORBIDDEN_WORDS.filter(w => text.toLowerCase().includes(w));

  const checks = [];
  if (!text) {
    checks.push({ cls: 'warn', text: `Chưa có nội dung (${meta.label})` });
    return { scoreLabel: '⏳ Chưa viết', scoreCls: 'warn', checks, hookLimit, len };
  }

  let pass = 0;
  const total = 4;
  if (len <= maxChars) { pass++; checks.push({ cls: 'ok', text: `Độ dài ${len}/${maxChars} kt ✓` }); }
  else checks.push({ cls: 'err', text: `Vượt trần: ${len}/${maxChars} kt` });

  if (hookLen > 0 && hookLen <= hookLimit) { pass++; checks.push({ cls: 'ok', text: `Hook ${hookLen}/${hookLimit} kt ✓` }); }
  else checks.push({ cls: 'warn', text: `Hook ${hookLen}/${hookLimit} kt (cắt Xem thêm)` });

  if (tags.length <= maxTags) { pass++; checks.push({ cls: 'ok', text: `Hashtag ${tags.length}/${maxTags} ✓` }); }
  else checks.push({ cls: 'warn', text: `Dư hashtag ${tags.length}/${maxTags}` });

  if (hasCta) { pass++; checks.push({ cls: 'ok', text: 'Có CTA tương tác ✓' }); }
  else checks.push({ cls: 'warn', text: 'Thiếu CTA kết bài' });

  if (badWords.length > 0) {
    checks.push({ cls: 'err', text: `⚠️ Từ nhạy cảm E-E-A-T/Ads: ${badWords.join(', ')}` });
  } else {
    checks.push({ cls: 'ok', text: 'Sạch từ cấm E-E-A-T ✓' });
  }

  const scoreCls = badWords.length > 0 || len > maxChars ? 'err' : (pass === total ? 'ok' : 'warn');
  const scoreLabel = badWords.length > 0 ? '⚠️ Từ cấm E-E-A-T' : (pass === total ? `✓ Chuẩn ${pass}/${total}` : `${pass}/${total} đạt`);
  return { scoreLabel, scoreCls, checks, hookLimit, len };
};

window.openStudioForProfiles = (profileIds = []) => {
  if (profileIds && profileIds.length === 1 && typeof createNewPostForShop === 'function') {
    createNewPostForShop(profileIds[0]);
    return;
  }
  selectWorkspaceView('all');
  toast(`Có ${profileIds?.length || 0} Page đang thiếu bài hôm nay — hãy nhắn Anti hoặc GPT trong chat để tạo hàng loạt vào Kế hoạch!`);
};

function _kbGetCategories() {
  return STATE.knowledge_categories || [];
}

function _kbBuildDescendantSet(rootId, cats) {
  const byParent = {};
  cats.forEach(c => {
    const pid = c.parent_id || '';
    if (!byParent[pid]) byParent[pid] = [];
    byParent[pid].push(c.id);
  });
  const set = new Set([rootId]);
  const queue = [rootId];
  while (queue.length) {
    const cur = queue.shift();
    (byParent[cur] || []).forEach(ch => {
      if (!set.has(ch)) { set.add(ch); queue.push(ch); }
    });
  }
  return set;
}

function _kbGetBreadcrumbPath(catId, cats) {
  if (!catId || catId === '__all__') return [{ id: '__all__', name: 'Tất cả Tri Thức', icon: 'library' }];
  if (catId === '__platform__') return [{ id: '__platform__', name: 'Skill Nền Tảng (FB/TH/IG/TT)', icon: 'sparkles' }];
  const map = Object.fromEntries(cats.map(c => [c.id, c]));
  const chain = [];
  let cur = map[catId];
  let guard = 0;
  while (cur && guard++ < 15) {
    chain.unshift(cur);
    cur = cur.parent_id ? map[cur.parent_id] : null;
  }
  return chain;
}

function _kbCategoryOptionsHtml(cats, selectedId = '', excludeIds = new Set(), parentId = '', depth = 0) {
  const children = cats.filter(c => (c.parent_id || '') === parentId);
  let html = '';
  children.forEach(c => {
    if (excludeIds.has(c.id)) return;
    const prefix = depth > 0 ? `${'— '.repeat(depth)}` : '';
    html += `<option value="${esc(c.id)}" ${c.id === selectedId ? 'selected' : ''}>${prefix}${esc(c.name)}</option>`;
    html += _kbCategoryOptionsHtml(cats, selectedId, excludeIds, c.id, depth + 1);
  });
  return html;
}

window.kbSelectCategory = catId => {
  KB_VIEW_STATE.selectedCatId = catId;
  KB_VIEW_STATE.selectedKbId = '';
  if (typeof renderSidebar === 'function') renderSidebar();
  renderContentStudioView();
};

window.kbToggleCollapse = (catId, ev) => {
  if (ev) ev.stopPropagation();
  if (KB_VIEW_STATE.collapsedCatIds.has(catId)) KB_VIEW_STATE.collapsedCatIds.delete(catId);
  else KB_VIEW_STATE.collapsedCatIds.add(catId);
  renderContentStudioView();
};

window.wbSelectKbItem = kid => {
  KB_VIEW_STATE.selectedKbId = kid;
  renderContentStudioView();
};

window.kbOpenCategoryModal = (catId = '', presetParentId = '', ev = null) => {
  if (ev) ev.stopPropagation();
  const cats = _kbGetCategories();
  const existing = catId ? cats.find(c => c.id === catId) : null;
  const parentVal = existing ? (existing.parent_id || '') : (presetParentId === '__all__' || presetParentId === '__platform__' ? '' : presetParentId);
  const excludeSet = existing ? _kbBuildDescendantSet(existing.id, cats) : new Set();
  const canDelete = CURRENT_USER && ['admin', 'manager'].includes(CURRENT_USER.role);

  openQuickModal(
    existing ? `Sửa Category: ${existing.name}` : (parentVal ? 'Tạo Category Con (Sub-category)' : 'Tạo Category Gốc Mới'),
    `
      <div style="display:flex;flex-direction:column;gap:10px;">
        <div style="display:grid;grid-template-columns:80px 1fr;gap:8px;">
          <div>
            <label style="font-size:11px;color:var(--text-muted);display:block;margin-bottom:4px;">Icon</label>
            <input id="qmCatIcon" class="filter-select" style="width:100%;text-align:center;" value="${esc(existing?.icon || '📁')}">
          </div>
          <div>
            <label style="font-size:11px;color:var(--text-muted);display:block;margin-bottom:4px;">Tên Category</label>
            <input id="qmCatName" class="filter-select" style="width:100%;" value="${esc(existing?.name || '')}" placeholder="VD: Da liễu / Phác đồ mụn / Hook Reels...">
          </div>
        </div>
        <div>
          <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Nằm trong danh mục cha (có thể lồng nhiều cấp như Notion)</label>
          <select id="qmCatParent" class="filter-select" style="width:100%;">
            <option value="">-- Nhóm gốc (Cấp 1) --</option>
            ${_kbCategoryOptionsHtml(cats, parentVal, excludeSet)}
          </select>
        </div>
        <div>
          <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Mô tả ngắn</label>
          <input id="qmCatDesc" class="filter-select" style="width:100%;" value="${esc(existing?.description || '')}" placeholder="Khi nào Anti & GPT dùng kiến thức trong nhóm này?">
        </div>
        <div style="display:flex;justify-content:space-between;gap:8px;padding-top:8px;border-top:1px solid var(--border);">
          ${existing && canDelete ? `<button class="btn-notion danger" onclick="kbDeleteCategory('${esc(existing.id)}')">Xóa danh mục</button>` : '<span></span>'}
          <div style="display:flex;gap:8px;">
            <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
            <button class="btn-notion primary" onclick="kbSaveCategory('${esc(existing?.id || '')}')">Lưu Category</button>
          </div>
        </div>
      </div>
    `
  );
};

window.kbSaveCategory = async (catId = '') => {
  const payload = {
    id: catId,
    icon: ($('qmCatIcon').value || '📁').trim(),
    name: $('qmCatName').value.trim(),
    parent_id: $('qmCatParent').value,
    description: $('qmCatDesc').value.trim(),
  };
  if (!payload.name) return toast('Vui lòng nhập tên Category');
  try {
    const saved = await req('/api/knowledge/categories', { method: 'POST', body: JSON.stringify(payload) });
    KB_VIEW_STATE.selectedCatId = saved.id;
    closeQuickModal();
    await loadData();
    toast(`Đã lưu Category "${saved.name}"`);
  } catch (e) { toast(e.message); }
};

window.kbDeleteCategory = async catId => {
  if (!confirm('Xóa Category này? (Các mục con & tài liệu bên trong sẽ được giữ an toàn và chuyển lên cấp cha)')) return;
  try {
    const res = await req(`/api/knowledge/categories/${encodeURIComponent(catId)}`, { method: 'DELETE' });
    KB_VIEW_STATE.selectedCatId = res.moved_to || '__all__';
    KB_VIEW_STATE.selectedKbId = '';
    closeQuickModal();
    await loadData();
    toast('Đã xóa danh mục (tài liệu bên trong đã được chuyển an toàn)');
  } catch (e) { toast(e.message); }
};

window.wbOpenKnowledgeModal = (kbId = '') => {
  if (KB_VIEW_STATE.selectedCatId === '__platform__') return studioOpenSkillModal(kbId);
  const cats = _kbGetCategories();
  const existing = kbId ? (STATE.knowledge || []).find(k => k.id === kbId) : null;
  const fallbackCat = (KB_VIEW_STATE.selectedCatId && !['__all__', '__platform__'].includes(KB_VIEW_STATE.selectedCatId))
    ? KB_VIEW_STATE.selectedCatId
    : (cats[0]?.id || 'eeat');
  const catVal = existing ? existing.category : fallbackCat;

  openQuickModal(
    existing ? `Sửa Tri Thức: ${existing.title}` : 'Thêm Mục Tri Thức / Prompt / Skill',
    `
      <div style="display:flex;flex-direction:column;gap:10px;">
        <div>
          <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Category / Thư mục</label>
          <select id="qmKbCat" class="filter-select" style="width:100%;">
            ${_kbCategoryOptionsHtml(cats, catVal)}
          </select>
        </div>
        <div>
          <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Tiêu đề</label>
          <input id="qmKbTitle" class="filter-select" style="width:100%;" value="${esc(existing?.title || '')}" placeholder="VD: Chuẩn E-E-A-T dịch vụ trị mụn...">
        </div>
        <div>
          <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Tags tìm kiếm (cách bởi dấu phẩy)</label>
          <input id="qmKbTags" class="filter-select" style="width:100%;" value="${esc(existing?.tags || '')}" placeholder="eeat, skincare, ads">
        </div>
        <div>
          <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Nội dung chuẩn (Anti & GPT tự đọc qua MCP)</label>
          <textarea id="qmKbContent" class="studio-textarea" style="min-height:220px;font-size:12.5px;">${esc(existing?.content || '')}</textarea>
        </div>
        <div style="display:flex;justify-content:space-between;gap:8px;padding-top:8px;border-top:1px solid var(--border);">
          ${existing ? `<button class="btn-notion danger" onclick="wbDeleteKnowledge('${esc(existing.id)}')">Xóa mục này</button>` : '<span></span>'}
          <div style="display:flex;gap:8px;">
            <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
            <button class="btn-notion primary" onclick="wbSaveKnowledge('${esc(existing?.id || '')}')">Lưu vào Kho Chung</button>
          </div>
        </div>
      </div>
    `
  );
};

window.wbSaveKnowledge = async (kbId = '') => {
  const payload = {
    id: kbId,
    category: $('qmKbCat').value,
    title: $('qmKbTitle').value.trim(),
    tags: $('qmKbTags').value.trim(),
    content: $('qmKbContent').value,
  };
  if (!payload.title) return toast('Vui lòng nhập tiêu đề');
  try {
    const saved = await req('/api/knowledge', { method: 'POST', body: JSON.stringify(payload) });
    KB_VIEW_STATE.selectedCatId = saved.category;
    KB_VIEW_STATE.selectedKbId = saved.id;
    closeQuickModal();
    await loadData();
    toast(`Đã lưu "${saved.title}" vào Kho Tri Thức (Anti & GPT đọc được ngay!)`);
  } catch (e) { toast(e.message); }
};

window.wbDeleteKnowledge = async kbId => {
  if (!confirm('Xóa mục tri thức này?')) return;
  try {
    await req(`/api/knowledge/${encodeURIComponent(kbId)}`, { method: 'DELETE' });
    KB_VIEW_STATE.selectedKbId = '';
    closeQuickModal();
    await loadData();
    toast('Đã xóa khỏi Kho Tri Thức');
  } catch (e) { toast(e.message); }
};

window.studioOpenSkillModal = (skillId = '') => {
  const existing = skillId ? (STATE.skills || []).find(s => s.id === skillId) : null;
  const plat = existing ? existing.platform : 'fb';
  const rules = existing?.rules || {};
  openQuickModal(
    existing ? `Sửa Skill Nền Tảng: ${existing.name}` : 'Thêm Skill Nền Tảng Mới',
    `
      <div style="display:flex;flex-direction:column;gap:10px;">
        <div>
          <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Nền tảng</label>
          <select id="qmSkillPlat" class="filter-select" style="width:100%;">
            ${STUDIO_PLATFORMS.map(p => `<option value="${p.id}" ${p.id === plat ? 'selected' : ''}>${p.icon} ${p.label}</option>`).join('')}
          </select>
        </div>
        <div>
          <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Tên Skill</label>
          <input id="qmSkillName" class="filter-select" style="width:100%;" value="${esc(existing?.name || '')}">
        </div>
        <div>
          <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Mô tả</label>
          <input id="qmSkillDesc" class="filter-select" style="width:100%;" value="${esc(existing?.description || '')}">
        </div>
        <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;">
          <div>
            <label style="font-size:11px;color:var(--text-muted);">Max ký tự</label>
            <input id="qmSkillMaxChars" type="number" class="filter-select" style="width:100%;" value="${rules.max_chars || 2200}">
          </div>
          <div>
            <label style="font-size:11px;color:var(--text-muted);">Giới hạn Hook</label>
            <input id="qmSkillHook" type="number" class="filter-select" style="width:100%;" value="${rules.hook_limit || 125}">
          </div>
          <div>
            <label style="font-size:11px;color:var(--text-muted);">Max Hashtag</label>
            <input id="qmSkillTags" type="number" class="filter-select" style="width:100%;" value="${rules.max_hashtags ?? 5}">
          </div>
        </div>
        <div>
          <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Khung mẫu tham khảo (Template)</label>
          <textarea id="qmSkillTpl" class="studio-textarea" style="min-height:95px;font-size:12px;">${esc(existing?.template || '')}</textarea>
        </div>
        <div>
          <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Hướng dẫn AI Anti & GPT (MCP tự đọc)</label>
          <textarea id="qmSkillGuide" class="studio-textarea" style="min-height:70px;font-size:12px;">${esc(existing?.prompt_guide || '')}</textarea>
        </div>
        <div style="display:flex;justify-content:space-between;gap:8px;padding-top:8px;border-top:1px solid var(--border);">
          ${existing ? `<button class="btn-notion danger" onclick="studioDeleteSkill('${esc(existing.id)}')">Xóa Skill</button>` : '<span></span>'}
          <div style="display:flex;gap:8px;">
            <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
            <button class="btn-notion primary" onclick="studioSaveSkill('${esc(existing?.id || '')}')">Lưu Skill</button>
          </div>
        </div>
      </div>
    `
  );
};

window.studioSaveSkill = async (skillId = '') => {
  const payload = {
    id: skillId,
    platform: $('qmSkillPlat').value,
    name: $('qmSkillName').value.trim(),
    description: $('qmSkillDesc').value.trim(),
    template: $('qmSkillTpl').value,
    prompt_guide: $('qmSkillGuide').value.trim(),
    rules: {
      max_chars: parseInt($('qmSkillMaxChars').value, 10) || 2200,
      hook_limit: parseInt($('qmSkillHook').value, 10) || 125,
      max_hashtags: parseInt($('qmSkillTags').value, 10) || 5,
      require_cta: true,
    },
  };
  if (!payload.name) return toast('Vui lòng nhập tên Skill');
  try {
    const saved = await req('/api/skills', { method: 'POST', body: JSON.stringify(payload) });
    KB_VIEW_STATE.selectedCatId = '__platform__';
    KB_VIEW_STATE.selectedKbId = saved.id;
    closeQuickModal();
    await loadData();
    toast(`Đã lưu Skill "${saved.name}"`);
  } catch (e) { toast(e.message); }
};

window.studioDeleteSkill = async skillId => {
  if (!confirm('Xóa Skill này?')) return;
  try {
    await req(`/api/skills/${encodeURIComponent(skillId)}`, { method: 'DELETE' });
    KB_VIEW_STATE.selectedKbId = '';
    closeQuickModal();
    await loadData();
    toast('Đã xóa Skill');
  } catch (e) { toast(e.message); }
};

function _kbRenderTreeNodes(cats, knowledge, parentId = '', depth = 0) {
  const children = cats.filter(c => (c.parent_id || '') === parentId);
  if (!children.length) return '';
  let html = '';
  children.forEach(c => {
    const subCats = cats.filter(x => (x.parent_id || '') === c.id);
    const hasKids = subCats.length > 0;
    const collapsed = KB_VIEW_STATE.collapsedCatIds.has(c.id);
    const descSet = _kbBuildDescendantSet(c.id, cats);
    const cnt = knowledge.filter(k => descSet.has(k.category)).length;
    const active = KB_VIEW_STATE.selectedCatId === c.id;

    html += `
      <div class="kb-tree-row ${active ? 'active' : ''}" style="padding-left:${7 + depth * 15}px;" onclick="kbSelectCategory('${esc(c.id)}')">
        <span class="kb-tree-toggle" onclick="${hasKids ? `kbToggleCollapse('${esc(c.id)}', event)` : 'event.stopPropagation()'}">
          ${hasKids ? (collapsed ? '▸' : '▾') : '·'}
        </span>
        ${typeof window.hubKbIconHtml === 'function' ? window.hubKbIconHtml(c.icon, 14) : '<i data-lucide="folder" style="width:14px;height:14px;"></i>'}
        <span style="flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(c.name)}</span>
        <span class="kb-tree-actions">
          <button class="kb-mini-ico-btn" title="Thêm Category con vào trong '${esc(c.name)}'" onclick="kbOpenCategoryModal('', '${esc(c.id)}', event)">+</button>
          <button class="kb-mini-ico-btn" title="Sửa / Đổi cấp Category" onclick="kbOpenCategoryModal('${esc(c.id)}', '', event)">✎</button>
        </span>
        <span style="font-size:10.5px;color:var(--text-dim);flex-shrink:0;">${cnt}</span>
      </div>
    `;
    if (hasKids && !collapsed) {
      html += _kbRenderTreeNodes(cats, knowledge, c.id, depth + 1);
    }
  });
  return html;
}

function renderContentStudioView() {
  const mount = $('dbViewMount');
  const cats = _kbGetCategories();
  const catMap = Object.fromEntries(cats.map(c => [c.id, c]));
  const knowledge = STATE.knowledge || [];
  const skills = STATE.skills || [];
  const isPlat = KB_VIEW_STATE.selectedCatId === '__platform__';
  const isAll = KB_VIEW_STATE.selectedCatId === '__all__';

  if (!isAll && !isPlat && !catMap[KB_VIEW_STATE.selectedCatId]) {
    KB_VIEW_STATE.selectedCatId = '__all__';
  }

  const q = (KB_VIEW_STATE.kbSearch || '').toLowerCase();
  let items = [];
  if (isPlat) {
    items = skills.filter(s => !q || s.name.toLowerCase().includes(q) || (s.description || '').toLowerCase().includes(q) || s.platform.toLowerCase().includes(q));
  } else {
    let allowedCatIds = null;
    if (!isAll) {
      allowedCatIds = KB_VIEW_STATE.includeChildren
        ? _kbBuildDescendantSet(KB_VIEW_STATE.selectedCatId, cats)
        : new Set([KB_VIEW_STATE.selectedCatId]);
    }
    items = knowledge.filter(k => {
      if (allowedCatIds && !allowedCatIds.has(k.category)) return false;
      if (q && !`${k.title} ${k.tags || ''} ${k.content || ''}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }

  if (KB_VIEW_STATE.selectedKbId && !items.some(x => x.id === KB_VIEW_STATE.selectedKbId)) {
    KB_VIEW_STATE.selectedKbId = '';
  }
  if (!KB_VIEW_STATE.selectedKbId && items.length > 0) {
    KB_VIEW_STATE.selectedKbId = items[0].id;
  }
  const activeItem = items.find(x => x.id === KB_VIEW_STATE.selectedKbId) || null;
  const canManage = CURRENT_USER && ['admin', 'manager'].includes(CURRENT_USER.role);
  const trail = _kbGetBreadcrumbPath(KB_VIEW_STATE.selectedCatId, cats);
  const activeCatObj = (!isAll && !isPlat) ? catMap[KB_VIEW_STATE.selectedCatId] : null;

  const listHtml = items.length ? items.map(it => {
    const cObj = !isPlat ? catMap[it.category] : null;
    return `
      <div class="wb-result-card ${activeItem && activeItem.id === it.id ? 'active' : ''}" onclick="wbSelectKbItem('${esc(it.id)}')">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
          <span style="font-size:12.5px;font-weight:700;color:var(--text);">${esc(isPlat ? it.name : it.title)}</span>
          ${isPlat ? `<span class="pill ${it.platform}" style="font-size:9.5px;padding:1px 6px;">${it.platform.toUpperCase()}</span>` : ''}
        </div>
        <div style="font-size:11px;color:var(--text-dim);">
          ${isPlat
            ? esc(it.description || '')
            : `${cObj ? `${esc(cObj.name)} · ` : ''}${esc(it.tags || 'chung')}`}
        </div>
      </div>
    `;
  }).join('') : `<div style="padding:20px 8px;text-align:center;color:var(--text-dim);font-size:12px;">Thư mục này đang trống. Bấm "+ Thêm bài tri thức" hoặc nhờ Anti/GPT ghi vào qua MCP.</div>`;

  let detailHtml = `<div style="padding:36px 20px;text-align:center;color:var(--text-dim);font-size:12.5px;">Chọn một mục bên danh sách để đọc nội dung — hoặc tạo thêm Category con tùy ý ở cây thư mục bên trái.</div>`;
  if (activeItem) {
    if (isPlat) {
      const rules = activeItem.rules || {};
      detailHtml = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;border-bottom:1px solid var(--border);padding-bottom:10px;">
          <div>
            <span class="pill ${activeItem.platform}" style="font-size:10px;">${activeItem.platform.toUpperCase()}</span>
            <h3 style="margin:5px 0 2px 0;font-size:16px;">${esc(activeItem.name)}</h3>
            <div style="font-size:12px;color:var(--text-dim);">${esc(activeItem.description || '')}</div>
          </div>
          ${canManage ? `<button class="btn-notion" onclick="studioOpenSkillModal('${esc(activeItem.id)}')"><i data-lucide="pen-line" style="width:13px;height:13px;"></i> Sửa Skill</button>` : ''}
        </div>
        <div class="lint-grid">
          <span class="lint-pill ok">Max ký tự: ${rules.max_chars || 2200}</span>
          <span class="lint-pill ok">Hook đầu < ${rules.hook_limit || 125} kt</span>
          <span class="lint-pill ok">Max Hashtag: ${rules.max_hashtags ?? 5}</span>
        </div>
        <div>
          <div style="font-size:11px;font-weight:700;color:var(--text-dim);text-transform:uppercase;margin-bottom:5px;">Hướng dẫn AI Anti & GPT (MCP tự đọc)</div>
          <div class="kb-doc-pre">${esc(activeItem.prompt_guide || '(Trống)')}</div>
        </div>
        <div>
          <div style="font-size:11px;font-weight:700;color:var(--text-dim);text-transform:uppercase;margin-bottom:5px;">Khung cấu trúc tham khảo (giữ độ mở sáng tạo)</div>
          <div class="kb-doc-pre">${esc(activeItem.template || '(Trống)')}</div>
        </div>
      `;
    } else {
      const docTrail = _kbGetBreadcrumbPath(activeItem.category, cats);
      detailHtml = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;border-bottom:1px solid var(--border);padding-bottom:10px;">
          <div>
            <div style="font-size:11px;color:#a5b4fc;font-weight:700;">${docTrail.map(t => esc(t.name)).join(' › ')}</div>
            <h3 style="margin:4px 0 3px 0;font-size:16px;">${esc(activeItem.title)}</h3>
            <div style="font-size:11.5px;color:var(--text-dim);">Tags: ${esc(activeItem.tags || 'không')} · Sửa bởi: <b>${esc(activeItem.updated_by || 'human')}</b> · ${esc((activeItem.updated_at || '').slice(0, 16).replace('T', ' '))}</div>
          </div>
          <button class="btn-notion" onclick="wbOpenKnowledgeModal('${esc(activeItem.id)}')"><i data-lucide="pen-line" style="width:13px;height:13px;"></i> Sửa</button>
        </div>
        <div class="kb-doc-pre">${esc(activeItem.content || '')}</div>
      `;
    }
  }

  mount.innerHTML = `
    <!-- TOP BREADCRUMB + QUICK ACTIONS -->
    <div class="kb-breadcrumb-bar">
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:13px;">
        ${trail.map((t, idx) => `
          ${idx > 0 ? '<span style="color:var(--text-dim);">/</span>' : ''}
          <span style="cursor:pointer;display:inline-flex;align-items:center;gap:5px;font-weight:${idx === trail.length - 1 ? '700' : '500'};color:${idx === trail.length - 1 ? 'var(--text)' : 'var(--text-muted)'};" onclick="kbSelectCategory('${esc(t.id)}')">
            ${typeof window.hubKbIconHtml === 'function' ? window.hubKbIconHtml(t.icon, 13.5) : ''} ${esc(t.name)}
          </span>
        `).join('')}
        ${activeCatObj?.description ? `<span style="font-size:11.5px;color:var(--text-dim);margin-left:6px;">— ${esc(activeCatObj.description)}</span>` : ''}
      </div>
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
        ${!isPlat && !isAll ? `
          <label style="font-size:11.5px;color:var(--text-muted);display:inline-flex;align-items:center;gap:4px;cursor:pointer;">
            <input type="checkbox" ${KB_VIEW_STATE.includeChildren ? 'checked' : ''} onchange="KB_VIEW_STATE.includeChildren=this.checked;renderContentStudioView()" style="accent-color:#6366f1;">
            Hiện cả mục con
          </label>
          <button class="btn-notion" style="padding:4px 9px;font-size:11.5px;" onclick="kbOpenCategoryModal('', '${esc(KB_VIEW_STATE.selectedCatId)}')">+ Nhóm con ở đây</button>
        ` : ''}
        <button class="btn-notion primary" style="padding:5px 11px;font-size:11.5px;" onclick="wbOpenKnowledgeModal()">
          + Thêm ${isPlat ? 'Skill nền tảng' : 'bài tri thức'}
        </button>
      </div>
    </div>

    <!-- 3-PANE NOTION WORKSPACE: CATEGORY TREE | DOCS LIST | READER -->
    <div class="kb-shell">
      <div class="kb-tree-panel">
        <div style="display:flex;align-items:center;justify-content:space-between;padding:2px 4px 6px 4px;border-bottom:1px solid var(--border);margin-bottom:2px;">
          <span style="font-size:11px;font-weight:700;color:var(--text-dim);text-transform:uppercase;letter-spacing:0.05em;">DANH MỤC TRI THỨC</span>
          <button class="btn-notion" style="padding:2px 7px;font-size:11px;" onclick="kbOpenCategoryModal('', '')" title="Tạo Category gốc mới">+ Nhóm gốc</button>
        </div>

        <div class="kb-tree-row ${isAll ? 'active' : ''}" onclick="kbSelectCategory('__all__')">
          <span class="kb-tree-toggle">·</span>
          <i data-lucide="library" style="width:14px;height:14px;"></i>
          <span style="flex:1;">Tất cả Tri Thức</span>
          <span style="font-size:10.5px;color:var(--text-dim);">${knowledge.length}</span>
        </div>

        ${_kbRenderTreeNodes(cats, knowledge, '', 0)}

        <div style="border-top:1px solid var(--border);margin-top:6px;padding-top:6px;">
          <div style="font-size:10px;font-weight:700;color:var(--text-dim);padding:0 6px 4px 6px;text-transform:uppercase;">KỸ NĂNG ĐĂNG BÀI MẠNG XÃ HỘI</div>
          <div class="kb-tree-row ${isPlat ? 'active' : ''}" onclick="kbSelectCategory('__platform__')">
            <span class="kb-tree-toggle">·</span>
            <i data-lucide="sparkles" style="width:14px;height:14px;"></i>
            <span style="flex:1;">Skill Nền Tảng (FB/TH/IG/TT)</span>
            <span style="font-size:10.5px;color:var(--text-dim);">${skills.length}</span>
          </div>
        </div>
      </div>

      <div class="wb-feed-panel" style="max-height:700px;">
        <input class="filter-select" style="width:100%;padding:5px 9px;font-size:12px;" placeholder="Tìm tài liệu..." value="${esc(KB_VIEW_STATE.kbSearch)}" oninput="KB_VIEW_STATE.kbSearch=this.value;renderContentStudioView()">
        ${listHtml}
      </div>

      <div class="wb-inspector">${detailHtml}</div>
    </div>
  `;
  refreshIcons();
}
