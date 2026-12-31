// =================================================================
// SHOPEE HUB v2 (3-TIER: MASTER PRODUCT -> SHOP -> INSIGHT + DRIVE)
// + Returns Tracking + Inventory + Replacement Queue
// =================================================================
let SHOPEE_TAB = 'products'; // 'products' | 'insights' | 'returns' | 'inventory' | 'replacements'
let SHOPEE_CACHE = { stats: {}, master_products: [], returns: [], inventory: [], replacements: [], insights: [], shops: {} };
let SHOPEE_FILTERS = { q: '', profile: '', handle: '', color: '', shop: '', replaceOnly: '', postStatus: '', masterId: '' };
let _SHOPEE_CACHE_LOADED = false;
let _SHOPEE_CACHE_TS = 0;
let _SHOPEE_REQ_SEQ = 0;

const SHOPEE_SHOP_META = {
  dermaskin86: { label: 'dermaskin86 (Chính)', cls: 'pillar-promo' },
  'btderma.86': { label: 'btderma.86 (Backup)', cls: 'pillar-trend' },
  daily_house: { label: 'daily house', cls: 'pillar-lifestyle' },
  general: { label: 'Dùng chung', cls: 'pillar-knowledge' },
};

const SHOPEE_MAIN_SHOPS = ['dermaskin86', 'btderma.86', 'daily_house'];
const SHOPEE_HANDLE_OPTS = ['Chưa xử lý', 'Đang kiểm tra', 'Đã nhận lại hàng', 'Khiếu nại', 'Đã đóng'];
const SHOPEE_REP_STATUS_META = {
  queued: { label: 'Chờ bot chạy', cls: 'status-review' },
  running: { label: 'Bot đang chạy', cls: 'fb' },
  done: { label: 'Đã lên SP mới', cls: 'status-approved' },
  error: { label: 'Lỗi', cls: 'prio-high' },
};

window.switchShopeeTab = tab => {
  SHOPEE_TAB = tab || 'products';
  SHOPEE_FILTERS.q = '';
  renderShopeeHubPanel();
  if (typeof triggerAppleSpatialTransition === 'function') triggerAppleSpatialTransition();
};

function _syncShopeeSidebarState() {
  const st = SHOPEE_CACHE.stats || {};
  if ($('countSpProducts')) $('countSpProducts').textContent = st.master_products_total || 0;
  if ($('countSpInsights')) $('countSpInsights').textContent = st.insights_total || 0;
  if ($('countShopeeReturnsPending')) $('countShopeeReturnsPending').textContent = st.returns_pending || 0;
  if ($('countSpReturns')) $('countSpReturns').textContent = st.returns_pending || 0;
  if ($('countOpsShopeeBadge')) $('countOpsShopeeBadge').textContent = st.returns_pending || 0;
  if ($('countSpInventory')) $('countSpInventory').textContent = st.inventory_total || 0;
  if ($('countSpReplacements')) $('countSpReplacements').textContent = st.replacements_queued || 0;
  if ($('pillarCount_shopee')) $('pillarCount_shopee').textContent = (st.returns_pending || 0) > 0 ? `${st.returns_pending} hoàn` : (st.insights_total || 0);
  ['products', 'insights', 'returns', 'inventory', 'replacements', 'keyword_tool'].forEach(t => {
    const el = $(`spNav_${t}`);
    if (el) el.classList.toggle('active', SHOPEE_TAB === t && !SHOPEE_FILTERS.shop);
  });
  ['dermaskin86', 'btderma.86', 'daily_house'].forEach(sk => {
    const el = $(`spShopNav_${sk.replace('.', '_')}`);
    if (el) el.classList.toggle('active', SHOPEE_TAB === 'insights' && SHOPEE_FILTERS.shop === sk);
  });
}

async function renderShopeeWorkspaceView() {
  const mount = $('dbViewMount');
  if (!mount) return;
  mount.innerHTML = `<div class="home-wrap"><div id="shopeeHubHost"><div style="padding:20px;color:var(--text-dim);">Đang tải Shopee Hub...</div></div></div>`;
  await renderShopeeHubPanel();
}

function _fmtVnd(v) {
  const n = Number(v || 0);
  return n ? n.toLocaleString('vi-VN') + 'đ' : '—';
}

function _fmtIsoShort(s) {
  if (!s) return '—';
  return String(s).replace('T', ' ').slice(0, 16);
}

function _extractDriveFolderId(url) {
  if (!url) return '';
  const s = String(url).trim();
  let m = s.match(/\/folders\/([a-zA-Z0-9_-]{10,})/);
  if (m) return m[1];
  m = s.match(/[?&]id=([a-zA-Z0-9_-]{10,})/);
  return m ? m[1] : '';
}

window.openDrivePreviewModal = (url, title = 'Thư mục ảnh Google Drive') => {
  const fid = _extractDriveFolderId(url);
  const safeUrl = String(url || '').trim();
  const embedHtml = fid
    ? `<iframe src="https://drive.google.com/embeddedfolderview?id=${encodeURIComponent(fid)}#grid" style="width:100%;height:420px;border:1px solid var(--border);border-radius:8px;background:#0f1117;" loading="lazy"></iframe>`
    : `<div style="padding:20px;background:#14161f;border-radius:8px;color:var(--text-muted);font-size:12px;">Link này không phải thư mục Google Drive chuẩn (<code>/folders/ID</code>). Bấm nút bên dưới để mở trực tiếp.</div>`;
  openQuickModal(title, `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:11.5px;color:var(--text-muted);">
      <span>Nếu khung dưới không hiện ảnh (do thư mục đang để quyền riêng tư), bấm <strong>Mở trên Google Drive</strong> để xem trực tiếp.</span>
      <div style="display:flex;gap:6px;">
        <button class="btn-notion" style="padding:4px 9px;font-size:11px;" onclick="navigator.clipboard.writeText('${esc(safeUrl)}');toast('Đã copy Link Drive!');"><i data-lucide="copy" style="width:12px;height:12px;"></i> Copy Link</button>
        <a href="${esc(safeUrl)}" target="_blank" class="btn-notion primary" style="padding:4px 9px;font-size:11px;text-decoration:none;"><i data-lucide="folder-open" style="width:12px;height:12px;"></i> Mở trên Google Drive</a>
      </div>
    </div>
    ${embedHtml}
  `);
};

let _SHOPEE_INFLIGHT = null;

window.invalidateShopeeCache = () => {
  _SHOPEE_CACHE_TS = 0;
};

window.prefetchShopeeHub = () => {
  if (_SHOPEE_CACHE_LOADED && (Date.now() - _SHOPEE_CACHE_TS < 120000)) return _SHOPEE_INFLIGHT;
  if (_SHOPEE_INFLIGHT) return _SHOPEE_INFLIGHT;
  _SHOPEE_INFLIGHT = req('/api/shopee/overview').then(fresh => {
    SHOPEE_CACHE = fresh;
    _SHOPEE_CACHE_LOADED = true;
    _SHOPEE_CACHE_TS = Date.now();
    return fresh;
  }).catch(() => null).finally(() => {
    _SHOPEE_INFLIGHT = null;
  });
  return _SHOPEE_INFLIGHT;
};

async function renderShopeeHubPanel(forceNetwork = false) {
  const host = $('shopeeHubHost');
  if (!host) return;
  const mySeq = ++_SHOPEE_REQ_SEQ;
  const activeEl = document.activeElement;
  const wasFilterInput = activeEl && host.contains(activeEl) && activeEl.tagName === 'INPUT';
  const prevSelStart = wasFilterInput ? activeEl.selectionStart : null;

  try {
    const cacheFresh = _SHOPEE_CACHE_LOADED && _SHOPEE_CACHE_TS > 0 && !forceNetwork && (Date.now() - _SHOPEE_CACHE_TS < 180000);
    if (!cacheFresh) {
      const fresh = await (_SHOPEE_INFLIGHT || req('/api/shopee/overview'));
      if (!fresh || mySeq !== _SHOPEE_REQ_SEQ) return;
      SHOPEE_CACHE = fresh;
      _SHOPEE_CACHE_LOADED = true;
      _SHOPEE_CACHE_TS = Date.now();
    }
    const st = SHOPEE_CACHE.stats || {};
    _syncShopeeSidebarState();
    if (typeof applyOpsCanvasLayout === 'function') {
      applyOpsCanvasLayout(SHOPEE_TAB === 'keyword_tool');
    }

    let bodyHtml = '';
    if (SHOPEE_TAB === 'products') bodyHtml = buildShopeeMasterProductsHtml();
    else if (SHOPEE_TAB === 'insights') bodyHtml = buildShopeeInsightsHtml();
    else if (SHOPEE_TAB === 'returns') bodyHtml = buildShopeeReturnsHtml();
    else if (SHOPEE_TAB === 'inventory') bodyHtml = buildShopeeInventoryHtml();
    else if (SHOPEE_TAB === 'keyword_tool') bodyHtml = (typeof buildOpsKeywordToolHtml === 'function') ? buildOpsKeywordToolHtml() : '<div style="padding:18px;color:var(--text-dim);">Tool Từ khóa Shopee chưa sẵn sàng.</div>';
    else bodyHtml = buildShopeeReplacementsHtml();

    const addBtnHtml = SHOPEE_TAB === 'products'
      ? `<button class="btn-notion primary" onclick="openShopeeMasterModal('')"><i data-lucide="plus"></i> Thêm Sản Phẩm Gốc</button>`
      : (SHOPEE_TAB === 'insights'
        ? `<button class="btn-notion primary" onclick="openShopeeInsightModal('')"><i data-lucide="plus"></i> Thêm Insight / Bài Shopee</button>`
        : (SHOPEE_TAB === 'replacements'
          ? `<button class="btn-notion primary" onclick="openShopeeReplacementModal('')"><i data-lucide="plus"></i> Tạo Tác Vụ Thay Thế</button>`
          : (SHOPEE_TAB === 'returns'
            ? `<button class="btn-notion primary" onclick="openShopeeReturnManualModal()"><i data-lucide="plus"></i> Thêm Đơn Hoàn Huỷ</button>`
            : '')));

    const viewMeta = {
      products: { icon: 'package', title: `Sản phẩm gốc Shopee (${(SHOPEE_CACHE.master_products || []).length})`, sub: 'Quản lý 1 nguồn gốc → phân bổ sang 3 shop & thư mục Drive' },
      insights: { icon: 'sparkles', title: `Insight sản phẩm (${(SHOPEE_CACHE.insights || []).length})`, sub: `${st.insights_pending || 0} bài chưa đăng / sẵn sàng${SHOPEE_FILTERS.shop ? ' · Shop: ' + SHOPEE_FILTERS.shop : ''}` },
      returns: { icon: 'rotate-ccw', title: `Hoàn huỷ đơn Shopee (${(SHOPEE_CACHE.returns || []).length})`, sub: `${st.returns_pending || 0} chưa xử lý · ${st.returns_red_pending || 0} đơn cờ Đỏ` },
      inventory: { icon: 'boxes', title: `Kho sản phẩm Shopee (${(SHOPEE_CACHE.inventory || []).length})`, sub: `${st.inventory_needs_replace || 0} sản phẩm đánh dấu cần thay thế` },
      replacements: { icon: 'repeat', title: `Hàng đợi SP Thay thế (${(SHOPEE_CACHE.replacements || []).length})`, sub: `${st.replacements_queued || 0} tác vụ đang chờ / đang chạy qua bot` },
      keyword_tool: { icon: 'search-code', title: 'Từ khóa Shopee', sub: 'Nghiên cứu từ khóa, kho vàng & sản phẩm Thuốc Sỉ' },
    }[SHOPEE_TAB] || { icon: 'shopping-bag', title: 'Shopee Hub', sub: '' };

    host.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:12px;">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:9px;">
            <i data-lucide="${viewMeta.icon}" style="width:17px;height:17px;color:#fb923c;"></i>
            <div>
              <div style="font-size:14.5px;font-weight:700;color:var(--text);">${viewMeta.title}</div>
              <div style="font-size:11.5px;color:var(--text-dim);">${viewMeta.sub}</div>
            </div>
          </div>
          ${SHOPEE_TAB === 'keyword_tool' ? '' : `
            <div style="display:flex;gap:7px;flex-wrap:wrap;">
              <button class="btn-notion" onclick="openShopeeApiContractModal()" title="Lấy URL &amp; JSON mẫu để nối bot Shopee ngoài">
                <i data-lucide="plug"></i> API Nối Tool
              </button>
              <button class="btn-notion" onclick="openShopeeNotionImportModal()" title="Kéo dữ liệu lịch sử từ Notion gốc">
                <i data-lucide="download-cloud"></i> Kéo từ Notion
              </button>
              ${addBtnHtml}
            </div>
          `}
        </div>

        ${bodyHtml}
      </div>
    `;
    refreshIcons();
    if (wasFilterInput) {
      const nextInp = host.querySelector('.filter-bar input.filter-select');
      if (nextInp) {
        nextInp.focus();
        if (prevSelStart !== null) {
          try { nextInp.setSelectionRange(prevSelStart, prevSelStart); } catch (_) {}
        }
      }
    }
  } catch (e) {
    host.innerHTML = `<div style="padding:18px;color:#f87171;">Lỗi tải Shopee Hub: ${esc(e.message)}</div>`;
  }
}

// -----------------------------------------------------------------
// 0. MASTER PRODUCTS TAB (1 SẢN PHẨM GỐC -> PHÂN BỔ SHOP -> DRIVE)
// -----------------------------------------------------------------
function buildShopeeMasterProductsHtml() {
  let list = SHOPEE_CACHE.master_products || [];
  const q = (SHOPEE_FILTERS.q || '').trim().toLowerCase();
  if (SHOPEE_FILTERS.shop) list = list.filter(p => (p.target_shops || []).includes(SHOPEE_FILTERS.shop));
  if (q) list = list.filter(p => (`${p.name} ${p.sku} ${p.brand} ${p.keywords} ${p.variants_text}`).toLowerCase().includes(q));

  return `
    <div class="filter-bar">
      <input class="filter-select" style="min-width:230px;" placeholder="Tìm tên SP gốc, SKU, biến thể, từ khóa..." value="${esc(SHOPEE_FILTERS.q)}" oninput="SHOPEE_FILTERS.q=this.value;renderShopeeHubPanel();">
      <div class="filter-controls">
        <select class="filter-select" onchange="SHOPEE_FILTERS.shop=this.value;renderShopeeHubPanel();">
          <option value="">Mọi shop phân bổ</option>
          ${SHOPEE_MAIN_SHOPS.map(k => `<option value="${k}" ${SHOPEE_FILTERS.shop === k ? 'selected' : ''}>${SHOPEE_SHOP_META[k].label}</option>`).join('')}
        </select>
      </div>
    </div>

    <div class="notion-table-wrap">
      <table class="notion-table">
        <thead>
          <tr>
            <th>Sản phẩm gốc &amp; Biến thể</th>
            <th>Phân bổ Shop &amp; Số Insight</th>
            <th>Drive Folder Ảnh (Gốc / Theo Shop)</th>
            <th>Trạng thái</th>
            <th style="text-align:right;">Thao tác</th>
          </tr>
        </thead>
        <tbody>
          ${list.map(mp => {
            const shops = mp.target_shops || [];
            const cntMap = mp.insight_counts_by_shop || {};
            const shopPills = shops.length
              ? shops.map(sk => {
                  const sm = SHOPEE_SHOP_META[sk] || { label: sk, cls: '' };
                  const cnt = cntMap[sk] || 0;
                  return `<span class="pill ${sm.cls}" style="font-size:10px;cursor:pointer;" onclick="jumpToShopeeInsights('${esc(mp.id)}','${esc(sk)}')" title="Bấm xem Insight của SP này trên ${esc(sk)}">${esc(sk)} (${cnt})</span>`;
                }).join(' ')
              : '<span style="font-size:11px;color:var(--text-dim);">Chưa đổ shop</span>';
            const priceTxt = (mp.price_min || mp.price_max)
              ? (mp.price_min && mp.price_max && mp.price_min !== mp.price_max ? `${_fmtVnd(mp.price_min)} – ${_fmtVnd(mp.price_max)}` : _fmtVnd(mp.price_min || mp.price_max))
              : '';
            const shopFolderLinks = Object.entries(mp.shop_folders || {}).map(([sk, u]) =>
              `<div style="display:flex;align-items:center;gap:5px;margin-top:2px;">
                <span style="font-size:10px;color:var(--text-dim);">${esc(sk)}:</span>
                <button class="btn-notion" style="padding:1px 6px;font-size:10px;" onclick="openDrivePreviewModal('${esc(u)}','${esc(mp.name)} · ${esc(sk)}')"><i data-lucide="eye" style="width:11px;height:11px;"></i> Xem</button>
                <a href="${esc(u)}" target="_blank" style="font-size:10.5px;color:#93c5fd;text-decoration:none;">Drive ↗</a>
              </div>`
            ).join('');
            return `
              <tr>
                <td>
                  <div style="font-weight:600;color:var(--text);cursor:pointer;" onclick="openShopeeMasterModal('${esc(mp.id)}')">${esc(mp.name)}</div>
                  <div style="font-size:11px;color:#34d399;">${mp.sku ? `SKU: ${esc(mp.sku)} · ` : ''}${priceTxt}</div>
                  ${mp.variants_text ? `<div style="font-size:10.5px;color:var(--text-dim);max-width:280px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(mp.variants_text)}</div>` : ''}
                </td>
                <td>
                  <div style="display:flex;gap:4px;flex-wrap:wrap;">${shopPills}</div>
                </td>
                <td>
                  ${mp.drive_folder_url
                    ? `<div style="display:flex;align-items:center;gap:5px;">
                        <button class="btn-notion" style="padding:2px 7px;font-size:10.5px;" onclick="openDrivePreviewModal('${esc(mp.drive_folder_url)}','${esc(mp.name)} (Drive gốc)')"><i data-lucide="eye" style="width:11.5px;height:11.5px;"></i> Xem ảnh</button>
                        <a href="${esc(mp.drive_folder_url)}" target="_blank" style="font-size:11px;color:#93c5fd;text-decoration:none;">Drive gốc ↗</a>
                      </div>`
                    : '<span style="font-size:11px;color:var(--text-dim);">Chưa gắn Drive gốc</span>'}
                  ${shopFolderLinks}
                </td>
                <td><span class="pill ${mp.status === 'Đang bán' ? 'status-approved' : (mp.status === 'Cần sửa' ? 'prio-high' : 'status-draft')}" style="font-size:10.5px;">${esc(mp.status)}</span></td>
                <td style="text-align:right;">
                  <div style="display:inline-flex;gap:5px;">
                    <button class="btn-notion primary" style="padding:4px 8px;font-size:11px;" onclick="openDistributeMasterModal('${esc(mp.id)}')" title="Phân bổ sang Shop &amp; tự tạo khung Insight"><i data-lucide="share-2" style="width:12px;height:12px;"></i> Đổ Shop</button>
                    <button class="btn-notion" style="padding:4px 8px;font-size:11px;" onclick="openShopeeMasterModal('${esc(mp.id)}')">Sửa</button>
                    <button class="btn-notion danger" style="padding:4px 7px;font-size:11px;" onclick="deleteShopeeMasterItem('${esc(mp.id)}','${esc(mp.name)}')">✕</button>
                  </div>
                </td>
              </tr>
            `;
          }).join('') || `<tr><td colspan="5" style="text-align:center;padding:34px;color:var(--text-muted);">Chưa có Sản phẩm gốc nào. Bấm <strong>"+ Thêm Sản Phẩm Gốc"</strong> hoặc <strong>"Kéo từ Notion"</strong> để nhập danh mục sản phẩm rồi đổ sang 3 shop!</td></tr>`}
        </tbody>
      </table>
    </div>
  `;
}

window.jumpToShopeeInsights = (masterId, shopKey) => {
  SHOPEE_FILTERS.masterId = masterId || '';
  SHOPEE_FILTERS.shop = shopKey || '';
  SHOPEE_TAB = 'insights';
  renderShopeeHubPanel();
};

// -----------------------------------------------------------------
// 1. RETURNS TAB (HOÀN HUỶ SHOPEE)
// -----------------------------------------------------------------
function buildShopeeReturnsHtml() {
  let list = SHOPEE_CACHE.returns || [];
  const profiles = [...new Set(list.map(x => x.profile_name).filter(Boolean))];
  const q = (SHOPEE_FILTERS.q || '').trim().toLowerCase();
  if (SHOPEE_FILTERS.profile) list = list.filter(x => x.profile_name === SHOPEE_FILTERS.profile);
  if (SHOPEE_FILTERS.handle) list = list.filter(x => x.handle_status === SHOPEE_FILTERS.handle);
  if (SHOPEE_FILTERS.color) list = list.filter(x => (x.color_flag || '').toLowerCase() === SHOPEE_FILTERS.color.toLowerCase());
  if (q) list = list.filter(x => (`${x.order_sn} ${x.tracking_number} ${x.shopee_status} ${x.note} ${x.sheet_status}`).toLowerCase().includes(q));

  return `
    <div class="filter-bar">
      <input class="filter-select" style="min-width:220px;" placeholder="Tìm mã đơn, SPXVN, trạng thái..." value="${esc(SHOPEE_FILTERS.q)}" oninput="SHOPEE_FILTERS.q=this.value;renderShopeeHubPanel();">
      <div class="filter-controls">
        <select class="filter-select" onchange="SHOPEE_FILTERS.profile=this.value;renderShopeeHubPanel();">
          <option value="">Mọi Shop / Profile</option>
          ${profiles.map(p => `<option value="${esc(p)}" ${SHOPEE_FILTERS.profile === p ? 'selected' : ''}>${esc(p)}</option>`).join('')}
        </select>
        <select class="filter-select" onchange="SHOPEE_FILTERS.handle=this.value;renderShopeeHubPanel();">
          <option value="">Mọi trạng thái xử lý</option>
          ${SHOPEE_HANDLE_OPTS.map(h => `<option value="${esc(h)}" ${SHOPEE_FILTERS.handle === h ? 'selected' : ''}>${esc(h)}</option>`).join('')}
        </select>
        <select class="filter-select" onchange="SHOPEE_FILTERS.color=this.value;renderShopeeHubPanel();">
          <option value="">Mọi cờ màu</option>
          <option value="Đỏ" ${SHOPEE_FILTERS.color === 'Đỏ' ? 'selected' : ''}>Cờ Đỏ</option>
          <option value="Vàng" ${SHOPEE_FILTERS.color === 'Vàng' ? 'selected' : ''}>Cờ Vàng</option>
          <option value="Xanh" ${SHOPEE_FILTERS.color === 'Xanh' ? 'selected' : ''}>Cờ Xanh</option>
        </select>
      </div>
    </div>

    <div class="notion-table-wrap">
      <table class="notion-table">
        <thead>
          <tr>
            <th>Mã đơn &amp; Vận đơn</th>
            <th>Shop / Profile</th>
            <th>Trạng thái Shopee &amp; Vận chuyển</th>
            <th>Đối soát Sheet</th>
            <th>Xử lý đội ngũ</th>
            <th style="text-align:right;">Ghi chú</th>
          </tr>
        </thead>
        <tbody>
          ${list.map(r => {
            const cLow = (r.color_flag || '').toLowerCase();
            const badgeStyle = (cLow === 'đỏ' || cLow === 'red')
              ? 'background:rgba(239,68,68,0.18);color:#fca5a5;border:1px solid rgba(239,68,68,0.4);'
              : ((cLow === 'vàng' || cLow === 'yellow')
                ? 'background:rgba(251,191,36,0.18);color:#fde68a;border:1px solid rgba(251,191,36,0.4);'
                : 'background:rgba(52,211,153,0.14);color:#6ee7b7;border:1px solid rgba(52,211,153,0.3);');
            return `
              <tr>
                <td>
                  <div style="display:flex;align-items:center;gap:6px;">
                    <strong style="font-family:monospace;font-size:12.5px;color:var(--text);">${esc(r.order_sn)}</strong>
                    ${r.color_flag ? `<span style="font-size:10px;padding:1px 6px;border-radius:999px;font-weight:700;${badgeStyle}">${esc(r.color_flag)}</span>` : ''}
                  </div>
                  <div style="font-size:11px;color:#93c5fd;font-family:monospace;margin-top:2px;">${esc(r.tracking_number || 'Chưa có mã vận đơn')}</div>
                  <div style="font-size:10px;color:var(--text-dim);">Phát hiện: ${_fmtIsoShort(r.detected_at)}</div>
                </td>
                <td style="font-size:12px;font-weight:500;">${esc(r.profile_name || '—')}</td>
                <td>
                  <div style="font-size:12px;color:var(--text);">${esc(r.shopee_status || '—')}</div>
                  <div style="font-size:11px;color:var(--text-muted);margin-top:2px;">🚚 ${esc(r.delivery_status || '—')}</div>
                </td>
                <td>
                  <div style="font-size:11.5px;color:${r.sheet_status ? '#6ee7b7' : 'var(--text-dim)'};">${esc(r.sheet_status || 'Chưa có kết quả Sheet')}</div>
                  <div style="font-size:10px;color:var(--text-dim);">Check: ${_fmtIsoShort(r.sheet_checked_at)}</div>
                </td>
                <td>
                  <select class="filter-select" style="padding:4px 8px;font-size:11.5px;" onchange="quickUpdateShopeeReturn('${esc(r.order_sn)}', this.value)">
                    ${SHOPEE_HANDLE_OPTS.map(h => `<option value="${esc(h)}" ${r.handle_status === h ? 'selected' : ''}>${esc(h)}</option>`).join('')}
                  </select>
                </td>
                <td style="text-align:right;">
                  <div style="display:inline-flex;align-items:center;gap:5px;">
                    <button class="btn-notion" style="padding:4px 8px;font-size:11px;" onclick="openShopeeReturnNoteModal('${esc(r.order_sn)}')" title="${esc(r.note || 'Thêm ghi chú xử lý')}">
                      <i data-lucide="edit-3" style="width:12px;height:12px;"></i> ${r.note ? 'Xem GC' : 'Ghi chú'}
                    </button>
                    <button class="btn-notion danger" style="padding:4px 7px;font-size:11px;" onclick="deleteShopeeReturnItem('${esc(r.order_sn)}')">✕</button>
                  </div>
                </td>
              </tr>
            `;
          }).join('') || `<tr><td colspan="6" style="text-align:center;padding:34px;color:var(--text-muted);">Chưa có đơn hoàn huỷ nào. Bấm <strong>"Kéo từ Notion"</strong> hoặc bấm <strong>"API Nối Tool"</strong> để nối bot quét Shopee!</td></tr>`}
        </tbody>
      </table>
    </div>
  `;
}

// -----------------------------------------------------------------
// 2. INVENTORY TAB (KHO SẢN PHẨM SHOPEE)
// -----------------------------------------------------------------
function buildShopeeInventoryHtml() {
  let list = SHOPEE_CACHE.inventory || [];
  const shops = [...new Set(list.map(x => x.shop_name).filter(Boolean))];
  const q = (SHOPEE_FILTERS.q || '').trim().toLowerCase();
  if (SHOPEE_FILTERS.shop) list = list.filter(x => x.shop_name === SHOPEE_FILTERS.shop);
  if (SHOPEE_FILTERS.replaceOnly === 'yes') list = list.filter(x => !!(x.needs_replace || '').trim());
  if (q) list = list.filter(x => (`${x.product_name} ${x.item_id} ${x.model_id} ${x.variation}`).toLowerCase().includes(q));

  return `
    <div class="filter-bar">
      <input class="filter-select" style="min-width:220px;" placeholder="Tìm tên SP, Item ID, Model ID..." value="${esc(SHOPEE_FILTERS.q)}" oninput="SHOPEE_FILTERS.q=this.value;renderShopeeHubPanel();">
      <div class="filter-controls">
        <select class="filter-select" onchange="SHOPEE_FILTERS.shop=this.value;renderShopeeHubPanel();">
          <option value="">Mọi shop</option>
          ${shops.map(s => `<option value="${esc(s)}" ${SHOPEE_FILTERS.shop === s ? 'selected' : ''}>${esc(s)}</option>`).join('')}
        </select>
        <select class="filter-select" onchange="SHOPEE_FILTERS.replaceOnly=this.value;renderShopeeHubPanel();">
          <option value="">Tất cả sản phẩm</option>
          <option value="yes" ${SHOPEE_FILTERS.replaceOnly === 'yes' ? 'selected' : ''}>Chỉ SP cần thay thế</option>
        </select>
      </div>
    </div>

    <div class="notion-table-wrap">
      <table class="notion-table">
        <thead>
          <tr>
            <th>Sản phẩm &amp; ID Shopee</th>
            <th>Shop</th>
            <th>Giá bán</th>
            <th>Tồn kho</th>
            <th>Thay thế / Quét lúc</th>
            <th style="text-align:right;">Thao tác</th>
          </tr>
        </thead>
        <tbody>
          ${list.map(inv => `
            <tr>
              <td>
                <div style="font-weight:600;color:var(--text);">${esc(inv.product_name)}</div>
                <div style="font-size:11px;color:var(--text-dim);font-family:monospace;">Item: ${esc(inv.item_id || '—')} · Model: ${esc(inv.model_id || '—')}${inv.variation ? ' · ' + esc(inv.variation) : ''}</div>
              </td>
              <td><span class="pill fb" style="font-size:10.5px;">${esc(inv.shop_name || '—')}</span></td>
              <td style="font-size:12px;color:#34d399;font-weight:600;">${_fmtVnd(inv.price)}</td>
              <td style="font-size:12.5px;font-weight:700;color:${Number(inv.stock) <= 5 ? '#f87171' : 'var(--text)'};">${inv.stock}</td>
              <td>
                ${inv.needs_replace ? `<span class="pill prio-high" style="font-size:10px;">${esc(inv.needs_replace)}</span>` : '<span style="font-size:11px;color:var(--text-dim);">Ổn định</span>'}
                <div style="font-size:10px;color:var(--text-dim);margin-top:2px;">Quét: ${_fmtIsoShort(inv.scanned_at)}</div>
              </td>
              <td style="text-align:right;">
                <button class="btn-notion" style="padding:4px 8px;font-size:11px;" onclick="queueReplacementFromInventory('${esc(inv.id)}')" title="Đẩy sản phẩm này sang hàng đợi thay thế cho bot re-up">
                  <i data-lucide="repeat" style="width:12px;height:12px;"></i> Đẩy thay thế
                </button>
              </td>
            </tr>
          `).join('') || `<tr><td colspan="6" style="text-align:center;padding:34px;color:var(--text-muted);">Chưa có dữ liệu kho sản phẩm Shopee.</td></tr>`}
        </tbody>
      </table>
    </div>
  `;
}

// -----------------------------------------------------------------
// 3. REPLACEMENTS QUEUE TAB (HÀNG ĐỢI SP THAY THẾ)
// -----------------------------------------------------------------
function buildShopeeReplacementsHtml() {
  const list = SHOPEE_CACHE.replacements || [];
  return `
    <div class="notion-table-wrap">
      <table class="notion-table">
        <thead>
          <tr>
            <th>Mã tác vụ &amp; SP mới</th>
            <th>Shop &amp; ID gốc</th>
            <th>Giá / Thư mục ảnh</th>
            <th>Trạng thái Bot</th>
            <th style="text-align:right;">Thao tác</th>
          </tr>
        </thead>
        <tbody>
          ${list.map(rp => {
            const sm = SHOPEE_REP_STATUS_META[rp.status] || { label: rp.status, cls: '' };
            return `
              <tr>
                <td>
                  <div style="font-size:11px;font-family:monospace;color:#93c5fd;">${esc(rp.task_code || rp.id)}</div>
                  <div style="font-weight:600;color:var(--text);">${esc(rp.new_product_name)}</div>
                  ${rp.original_product ? `<div style="font-size:11px;color:var(--text-dim);">Gốc: ${esc(rp.original_product)}</div>` : ''}
                </td>
                <td>
                  <div style="font-size:12px;">${esc(rp.shop_name || '—')}</div>
                  <div style="font-size:10.5px;color:var(--text-dim);font-family:monospace;">${esc(rp.item_id || '')}${rp.model_id ? ' / ' + esc(rp.model_id) : ''}</div>
                </td>
                <td>
                  <div style="font-size:12px;color:#34d399;">${_fmtVnd(rp.price)}</div>
                  ${rp.image_folder_url
                    ? `<div style="display:flex;gap:5px;align-items:center;margin-top:2px;">
                        <button class="btn-notion" style="padding:1px 6px;font-size:10px;" onclick="openDrivePreviewModal('${esc(rp.image_folder_url)}','${esc(rp.new_product_name)}')">👁️ Xem</button>
                        <a href="${esc(rp.image_folder_url)}" target="_blank" style="font-size:11px;color:#93c5fd;text-decoration:none;">📂 Drive ↗</a>
                      </div>`
                    : '<span style="font-size:11px;color:var(--text-dim);">Chưa gắn ảnh</span>'}
                </td>
                <td>
                  <span class="pill ${sm.cls}" style="font-size:10.5px;">${sm.label}</span>
                  ${rp.result_url ? `<div><a href="${esc(rp.result_url)}" target="_blank" style="font-size:10.5px;color:#34d399;">🔗 Link mới ↗</a></div>` : ''}
                  ${rp.error ? `<div style="font-size:10.5px;color:#f87171;">${esc(rp.error)}</div>` : ''}
                </td>
                <td style="text-align:right;">
                  <div style="display:inline-flex;gap:5px;">
                    <button class="btn-notion" style="padding:4px 8px;font-size:11px;" onclick="openShopeeReplacementModal('${esc(rp.id)}')">Sửa</button>
                    <button class="btn-notion danger" style="padding:4px 7px;font-size:11px;" onclick="deleteShopeeReplacementItem('${esc(rp.id)}')">✕</button>
                  </div>
                </td>
              </tr>
            `;
          }).join('') || `<tr><td colspan="5" style="text-align:center;padding:34px;color:var(--text-muted);">Hàng đợi thay thế đang trống.</td></tr>`}
        </tbody>
      </table>
    </div>
  `;
}

// -----------------------------------------------------------------
// 4. INSIGHTS LIBRARY TAB (INSIGHT & ĐĂNG BÀI SHOPEE + DRIVE PREVIEW)
// -----------------------------------------------------------------
function buildShopeeInsightsHtml() {
  let list = SHOPEE_CACHE.insights || [];
  const masters = SHOPEE_CACHE.master_products || [];
  const q = (SHOPEE_FILTERS.q || '').trim().toLowerCase();
  if (SHOPEE_FILTERS.shop) list = list.filter(x => x.shop_key === SHOPEE_FILTERS.shop);
  if (SHOPEE_FILTERS.masterId) list = list.filter(x => x.master_product_id === SHOPEE_FILTERS.masterId);
  if (SHOPEE_FILTERS.postStatus) list = list.filter(x => x.status_post === SHOPEE_FILTERS.postStatus);
  if (q) list = list.filter(x => (`${x.post_title} ${x.product_name} ${x.master_product_name || ''} ${x.insight} ${x.hook} ${x.angle} ${x.keywords}`).toLowerCase().includes(q));

  return `
    <div class="filter-bar">
      <input class="filter-select" style="min-width:210px;" placeholder="Tìm bài, sản phẩm, insight, từ khóa..." value="${esc(SHOPEE_FILTERS.q)}" oninput="SHOPEE_FILTERS.q=this.value;renderShopeeHubPanel();">
      <div class="filter-controls">
        <select class="filter-select" onchange="SHOPEE_FILTERS.masterId=this.value;renderShopeeHubPanel();">
          <option value="">Mọi sản phẩm gốc</option>
          ${masters.map(m => `<option value="${esc(m.id)}" ${SHOPEE_FILTERS.masterId === m.id ? 'selected' : ''}>${esc(m.name)}</option>`).join('')}
        </select>
        <select class="filter-select" onchange="SHOPEE_FILTERS.shop=this.value;renderShopeeHubPanel();">
          <option value="">Mọi shop Shopee</option>
          ${Object.entries(SHOPEE_SHOP_META).map(([k, m]) => `<option value="${k}" ${SHOPEE_FILTERS.shop === k ? 'selected' : ''}>${m.label}</option>`).join('')}
        </select>
        <select class="filter-select" onchange="SHOPEE_FILTERS.postStatus=this.value;renderShopeeHubPanel();">
          <option value="">Mọi trạng thái đăng</option>
          <option value="Chưa đăng" ${SHOPEE_FILTERS.postStatus === 'Chưa đăng' ? 'selected' : ''}>Chưa đăng</option>
          <option value="Sẵn sàng" ${SHOPEE_FILTERS.postStatus === 'Sẵn sàng' ? 'selected' : ''}>Sẵn sàng</option>
          <option value="Đã đăng" ${SHOPEE_FILTERS.postStatus === 'Đã đăng' ? 'selected' : ''}>Đã đăng</option>
        </select>
      </div>
    </div>

    <div class="notion-table-wrap">
      <table class="notion-table">
        <thead>
          <tr>
            <th>Tên Post / Sản phẩm gốc</th>
            <th>Shop</th>
            <th>Insight / Hook &amp; Từ khóa</th>
            <th>Drive ảnh (Xem tại Hub &amp; Bot lấy)</th>
            <th>Trạng thái (Ảnh · Duyệt · Đăng)</th>
            <th style="text-align:right;">Thao tác</th>
          </tr>
        </thead>
        <tbody>
          ${list.map(ins => {
            const sm = SHOPEE_SHOP_META[ins.shop_key] || { label: ins.shop_key, cls: '' };
            const effDrive = ins.effective_drive_folder_url || ins.drive_folder_url || '';
            const srcTag = ins.drive_source === 'master' ? ' (SP gốc)' : (ins.drive_source === 'shop' ? ' (Shop)' : '');
            return `
              <tr>
                <td>
                  <div style="font-weight:600;color:var(--text);cursor:pointer;" onclick="openShopeeInsightModal('${esc(ins.id)}')">${esc(ins.post_title)}</div>
                  ${(ins.master_product_name || ins.product_name) ? `<div style="font-size:11px;color:#a78bfa;">📦 ${esc(ins.master_product_name || ins.product_name)}</div>` : ''}
                  ${ins.angle ? `<div style="font-size:10.5px;color:var(--text-dim);">Angle: ${esc(ins.angle)}</div>` : ''}
                </td>
                <td><span class="pill ${sm.cls}" style="font-size:10px;">${sm.label}</span></td>
                <td>
                  ${ins.hook ? `<div style="font-size:11.5px;color:#fde68a;max-width:250px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">🪝 ${esc(ins.hook)}</div>` : ''}
                  ${ins.insight ? `<div style="font-size:11px;color:var(--text-muted);max-width:250px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">💡 ${esc(ins.insight)}</div>` : ''}
                  ${ins.keywords ? `<div style="font-size:10.5px;color:var(--text-dim);">🔑 ${esc(ins.keywords)}</div>` : ''}
                </td>
                <td style="font-size:11px;">
                  <div style="display:flex;flex-direction:column;gap:4px;">
                    ${effDrive
                      ? `<div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;">
                          <button class="btn-notion" style="padding:2px 7px;font-size:10.5px;" onclick="openDrivePreviewModal('${esc(effDrive)}','${esc(ins.post_title)}')"><i data-lucide="eye" style="width:11.5px;height:11.5px;"></i> Xem ảnh</button>
                          <a href="${esc(effDrive)}" target="_blank" style="color:#93c5fd;text-decoration:none;">Drive${srcTag} ↗</a>
                        </div>`
                      : '<span style="color:var(--text-dim);">Chưa gắn Drive</span>'}
                    ${ins.product_url ? `<a href="${esc(ins.product_url)}" target="_blank" style="color:#34d399;text-decoration:none;">Link Shopee ↗</a>` : ''}
                  </div>
                </td>
                <td>
                  <div style="display:flex;gap:4px;flex-wrap:wrap;font-size:10.5px;">
                    <span class="pill" style="background:rgba(255,255,255,0.06);">🎨 ${esc(ins.status_img || 'Chưa tạo')}</span>
                    <span class="pill" style="background:rgba(255,255,255,0.06);">✓ ${esc(ins.status_approve || 'Nháp')}</span>
                    <span class="pill ${ins.status_post === 'Đã đăng' ? 'status-approved' : (ins.status_post === 'Sẵn sàng' ? 'status-review' : 'status-draft')}">${esc(ins.status_post || 'Chưa đăng')}</span>
                  </div>
                </td>
                <td style="text-align:right;">
                  <div style="display:inline-flex;gap:5px;">
                    <button class="btn-notion" style="padding:4px 8px;font-size:11px;" onclick="copyShopeeInsightText('${esc(ins.id)}')" title="Copy nhanh tiêu đề + nội dung + link Drive">
                      <i data-lucide="copy" style="width:12px;height:12px;"></i> Copy
                    </button>
                    <button class="btn-notion" style="padding:4px 8px;font-size:11px;" onclick="openShopeeInsightModal('${esc(ins.id)}')">Sửa</button>
                    <button class="btn-notion danger" style="padding:4px 7px;font-size:11px;" onclick="deleteShopeeInsightItem('${esc(ins.id)}')">✕</button>
                  </div>
                </td>
              </tr>
            `;
          }).join('') || `<tr><td colspan="6" style="text-align:center;padding:34px;color:var(--text-muted);">Chưa có Insight Shopee nào khớp bộ lọc.</td></tr>`}
        </tbody>
      </table>
    </div>
  `;
}

// -----------------------------------------------------------------
// MASTER PRODUCT MODALS & DISTRIBUTION
// -----------------------------------------------------------------
window.openShopeeMasterModal = mpId => {
  const mp = mpId ? (SHOPEE_CACHE.master_products || []).find(x => x.id === mpId) : null;
  const selShops = new Set(mp?.target_shops || ['dermaskin86']);
  const sf = mp?.shop_folders || {};
  openQuickModal(mp ? '📦 Cập Nhật Sản Phẩm Gốc' : '📦 Thêm Sản Phẩm Gốc (Master Product)', `
    <input id="qmMpId" type="hidden" value="${esc(mp?.id || '')}">
    <input id="qmMpName" class="brand-input" placeholder="Tên sản phẩm gốc (vd: Acnecrush NT Gel 20g)" value="${esc(mp?.name || '')}">
    <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;">
      <input id="qmMpSku" class="brand-input" placeholder="SKU / Mã SP" value="${esc(mp?.sku || '')}">
      <input id="qmMpCat" class="brand-input" placeholder="Nhóm (Dược mỹ phẩm...)" value="${esc(mp?.category || 'Dược mỹ phẩm')}">
      <input id="qmMpBrand" class="brand-input" placeholder="Thương hiệu" value="${esc(mp?.brand || '')}">
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <input id="qmMpPmin" type="number" class="brand-input" placeholder="Giá từ (VNĐ)" value="${esc(mp?.price_min || '')}">
      <input id="qmMpPmax" type="number" class="brand-input" placeholder="Giá đến (VNĐ)" value="${esc(mp?.price_max || '')}">
    </div>
    <textarea id="qmMpVars" class="notion-textarea-canvas" style="min-height:60px;" placeholder="Biến thể &amp; giá bán (mỗi dòng 1 biến thể)...">${esc(mp?.variants_text || '')}</textarea>
    <input id="qmMpKw" class="brand-input" placeholder="Từ khóa SEO chung (tretinoin, mụn ẩn, nám...)" value="${esc(mp?.keywords || '')}">
    <input id="qmMpDrive" class="brand-input" placeholder="📂 Link Google Drive Folder GỐC của sản phẩm" value="${esc(mp?.drive_folder_url || '')}">
    <div style="background:#14161f;border:1px solid var(--border);border-radius:8px;padding:9px;display:flex;flex-direction:column;gap:6px;">
      <div style="font-size:11.5px;font-weight:600;color:var(--text);">🏪 Phân bổ sang các Shop &amp; Drive riêng theo Shop (tùy chọn)</div>
      ${SHOPEE_MAIN_SHOPS.map(sk => `
        <div style="display:grid;grid-template-columns:155px 1fr;gap:8px;align-items:center;">
          <label style="font-size:12px;color:var(--text);"><input type="checkbox" id="qmMpShop_${sk.replace('.','_')}" ${selShops.has(sk) ? 'checked' : ''}> ${SHOPEE_SHOP_META[sk].label}</label>
          <input id="qmMpFolder_${sk.replace('.','_')}" class="brand-input" style="padding:4px 8px;font-size:11.5px;" placeholder="Link Drive riêng cho ${sk} (bỏ trống = dùng Drive gốc)" value="${esc(sf[sk] || '')}">
        </div>
      `).join('')}
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <select id="qmMpStatus" class="filter-select" style="width:100%;">
        ${['Đang bán', 'Mới', 'Cần sửa', 'Tạm ẩn'].map(s => `<option value="${s}" ${(mp?.status || 'Đang bán') === s ? 'selected' : ''}>${s}</option>`).join('')}
      </select>
      <input id="qmMpNotes" class="brand-input" placeholder="Ghi chú nội bộ" value="${esc(mp?.notes || '')}">
    </div>
    <div style="display:flex;justify-content:flex-end;gap:8px;">
      <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
      <button class="btn-notion primary" onclick="saveShopeeMasterModal()">💾 Lưu Sản Phẩm Gốc</button>
    </div>
  `);
};

window.saveShopeeMasterModal = async () => {
  const id = $('qmMpId')?.value || '';
  const target_shops = [];
  const shop_folders = {};
  SHOPEE_MAIN_SHOPS.forEach(sk => {
    const key = sk.replace('.', '_');
    if ($(`qmMpShop_${key}`)?.checked) target_shops.push(sk);
    const fu = ($(`qmMpFolder_${key}`)?.value || '').trim();
    if (fu) shop_folders[sk] = fu;
  });
  const body = {
    id,
    name: ($('qmMpName')?.value || '').trim(),
    sku: ($('qmMpSku')?.value || '').trim(),
    category: ($('qmMpCat')?.value || '').trim(),
    brand: ($('qmMpBrand')?.value || '').trim(),
    price_min: Number($('qmMpPmin')?.value || 0),
    price_max: Number($('qmMpPmax')?.value || 0),
    variants_text: $('qmMpVars')?.value || '',
    keywords: ($('qmMpKw')?.value || '').trim(),
    drive_folder_url: ($('qmMpDrive')?.value || '').trim(),
    target_shops,
    shop_folders,
    status: $('qmMpStatus')?.value || 'Đang bán',
    notes: ($('qmMpNotes')?.value || '').trim(),
  };
  if (!body.name) return toast('Nhập tên sản phẩm gốc!');
  try {
    await req(id ? `/api/shopee/master-products/${id}` : '/api/shopee/master-products', {
      method: id ? 'PATCH' : 'POST',
      body: JSON.stringify(body),
    });
    closeQuickModal();
    toast('✅ Đã lưu Sản phẩm gốc!');
    renderShopeeHubPanel(true);
  } catch (e) { toast(e.message); }
};

window.openDistributeMasterModal = mpId => {
  const mp = (SHOPEE_CACHE.master_products || []).find(x => x.id === mpId);
  if (!mp) return;
  const cur = new Set(mp.target_shops || []);
  openQuickModal(`🚀 Đổ Sản Phẩm Sang Shop · ${mp.name}`, `
    <div style="font-size:12px;color:var(--text-muted);">Chọn các shop cần phân bổ. Hệ thống sẽ gắn shop và tự tạo khung Insight khởi tạo (kế thừa từ khóa &amp; Link Drive) cho các shop chưa có bài:</div>
    <div style="display:flex;flex-direction:column;gap:8px;padding:6px 0;">
      ${SHOPEE_MAIN_SHOPS.map(sk => `
        <label style="font-size:12.5px;color:var(--text);"><input type="checkbox" id="qmDist_${sk.replace('.','_')}" ${cur.has(sk) ? 'checked' : ''}> ${SHOPEE_SHOP_META[sk].label}</label>
      `).join('')}
    </div>
    <label style="font-size:12px;color:#93c5fd;"><input type="checkbox" id="qmDistCreateIns" checked> Tự tạo 1 khung Insight nháp cho mỗi shop chưa có Insight</label>
    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:6px;">
      <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
      <button class="btn-notion primary" onclick="confirmDistributeMaster('${esc(mp.id)}')">🚀 Đổ sang Shop</button>
    </div>
  `);
};

window.confirmDistributeMaster = async mpId => {
  const shop_keys = SHOPEE_MAIN_SHOPS.filter(sk => $(`qmDist_${sk.replace('.','_')}`)?.checked);
  if (!shop_keys.length) return toast('Chọn ít nhất 1 shop!');
  try {
    const res = await req(`/api/shopee/master-products/${mpId}/distribute`, {
      method: 'POST',
      body: JSON.stringify({ shop_keys, create_starter_insights: !!$('qmDistCreateIns')?.checked }),
    });
    closeQuickModal();
    toast(`✅ Đã đổ sang ${shop_keys.length} shop (tạo mới ${res.created_count} khung Insight)!`);
    renderShopeeHubPanel(true);
  } catch (e) { toast(e.message); }
};

window.deleteShopeeMasterItem = async (mpId, name) => {
  if (!confirm(`Xóa Sản phẩm gốc "${name}"? (Các Insight đã viết vẫn được giữ lại)`)) return;
  try {
    await req(`/api/shopee/master-products/${mpId}`, { method: 'DELETE' });
    toast('Đã xóa Sản phẩm gốc');
    renderShopeeHubPanel(true);
  } catch (e) { toast(e.message); }
};

// -----------------------------------------------------------------
// RETURNS / REPLACEMENTS / INSIGHTS ACTIONS
// -----------------------------------------------------------------
window.quickUpdateShopeeReturn = async (orderSn, newStatus) => {
  try {
    await req(`/api/shopee/returns/${encodeURIComponent(orderSn)}`, { method: 'PATCH', body: JSON.stringify({ handle_status: newStatus }) });
    toast(`✅ Đã cập nhật đơn ${orderSn} -> ${newStatus}`);
    renderShopeeHubPanel(true);
  } catch (e) { toast(e.message); }
};

window.openShopeeReturnNoteModal = orderSn => {
  const r = (SHOPEE_CACHE.returns || []).find(x => x.order_sn === orderSn);
  if (!r) return;
  openQuickModal(`📦 Xử Lý Đơn Hoàn Huỷ · ${r.order_sn}`, `
    <div style="font-size:12px;color:var(--text-muted);">Mã vận đơn: <strong style="color:#93c5fd;">${esc(r.tracking_number || '—')}</strong> · Shop: <strong>${esc(r.profile_name || '—')}</strong></div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <select id="qmSpRetHandle" class="filter-select" style="width:100%;">
        ${SHOPEE_HANDLE_OPTS.map(h => `<option value="${esc(h)}" ${r.handle_status === h ? 'selected' : ''}>${esc(h)}</option>`).join('')}
      </select>
      <select id="qmSpRetColor" class="filter-select" style="width:100%;">
        <option value="" ${!r.color_flag ? 'selected' : ''}>Không gắn màu</option>
        <option value="Đỏ" ${r.color_flag === 'Đỏ' ? 'selected' : ''}>🔴 Đỏ (Cảnh báo)</option>
        <option value="Vàng" ${r.color_flag === 'Vàng' ? 'selected' : ''}>🟡 Vàng (Theo dõi)</option>
        <option value="Xanh" ${r.color_flag === 'Xanh' ? 'selected' : ''}>🟢 Xanh (Ổn)</option>
      </select>
    </div>
    <input id="qmSpRetSheet" class="brand-input" placeholder="Tình trạng đối soát Sheet" value="${esc(r.sheet_status || '')}">
    <textarea id="qmSpRetNote" class="notion-textarea-canvas" style="min-height:100px;" placeholder="Ghi chú kiểm kho, video khui hàng hoàn, mã khiếu nại...">${esc(r.note || '')}</textarea>
    <div style="display:flex;justify-content:flex-end;gap:8px;">
      <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
      <button class="btn-notion primary" onclick="saveShopeeReturnNote('${esc(r.order_sn)}')">💾 Lưu xử lý</button>
    </div>
  `);
};

window.saveShopeeReturnNote = async orderSn => {
  try {
    await req(`/api/shopee/returns/${encodeURIComponent(orderSn)}`, {
      method: 'PATCH',
      body: JSON.stringify({
        handle_status: $('qmSpRetHandle')?.value || 'Chưa xử lý',
        color_flag: $('qmSpRetColor')?.value || '',
        sheet_status: ($('qmSpRetSheet')?.value || '').trim(),
        note: $('qmSpRetNote')?.value || '',
      }),
    });
    closeQuickModal();
    toast('✅ Đã lưu thông tin xử lý đơn hoàn huỷ!');
    renderShopeeHubPanel(true);
  } catch (e) { toast(e.message); }
};

window.openShopeeReturnManualModal = () => {
  openQuickModal('📦 Thêm Đơn Hoàn Huỷ Thủ Công', `
    <input id="qmNewRetOrder" class="brand-input" placeholder="Mã đơn hàng (vd: 261208B1PP4R89)">
    <input id="qmNewRetTrack" class="brand-input" placeholder="Mã vận đơn (vd: SPXVN...)">
    <input id="qmNewRetProfile" class="brand-input" placeholder="Shop / Profile (vd: dermaskin86 - Shop chính)">
    <input id="qmNewRetStatus" class="brand-input" placeholder="Trạng thái Shopee (vd: Đã hoàn tiền cho Người mua)">
    <div style="display:flex;justify-content:flex-end;gap:8px;">
      <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
      <button class="btn-notion primary" onclick="saveShopeeReturnManual()">Lưu đơn</button>
    </div>
  `);
};

window.saveShopeeReturnManual = async () => {
  const order_sn = ($('qmNewRetOrder')?.value || '').trim();
  if (!order_sn) return toast('Nhập mã đơn hàng!');
  try {
    await req('/api/shopee/returns/bulk-upsert', {
      method: 'POST',
      body: JSON.stringify({
        source: 'manual',
        items: [{
          order_sn,
          tracking_number: ($('qmNewRetTrack')?.value || '').trim(),
          profile_name: ($('qmNewRetProfile')?.value || '').trim(),
          shopee_status: ($('qmNewRetStatus')?.value || '').trim(),
          color_flag: 'Đỏ',
          handle_status: 'Chưa xử lý',
        }],
      }),
    });
    closeQuickModal();
    toast('✅ Đã thêm đơn hoàn huỷ!');
    renderShopeeHubPanel(true);
  } catch (e) { toast(e.message); }
};

window.deleteShopeeReturnItem = async orderSn => {
  if (!confirm(`Xóa đơn hoàn huỷ ${orderSn}?`)) return;
  try {
    await req(`/api/shopee/returns/${encodeURIComponent(orderSn)}`, { method: 'DELETE' });
    toast('Đã xóa đơn');
    renderShopeeHubPanel(true);
  } catch (e) { toast(e.message); }
};

window.queueReplacementFromInventory = invId => {
  const inv = (SHOPEE_CACHE.inventory || []).find(x => x.id === invId);
  if (!inv) return;
  openShopeeReplacementModal('', inv);
};

window.openShopeeReplacementModal = (repId, prefInv = null) => {
  const rp = repId ? (SHOPEE_CACHE.replacements || []).find(x => x.id === repId) : null;
  openQuickModal(rp ? '🔁 Sửa Tác Vụ Thay Thế' : '🔁 Tạo Tác Vụ Sản Phẩm Thay Thế', `
    <input id="qmRepId" type="hidden" value="${esc(rp?.id || '')}">
    <input id="qmRepName" class="brand-input" placeholder="Tên sản phẩm mới sẽ đăng" value="${esc(rp?.new_product_name || prefInv?.product_name || '')}">
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <input id="qmRepShop" class="brand-input" placeholder="Tên shop (dermaskin86)" value="${esc(rp?.shop_name || prefInv?.shop_name || '')}">
      <input id="qmRepPrice" class="brand-input" type="number" placeholder="Giá bán" value="${esc(rp?.price || prefInv?.price || 0)}">
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <input id="qmRepItemId" class="brand-input" placeholder="ID sản phẩm gốc" value="${esc(rp?.item_id || prefInv?.item_id || '')}">
      <input id="qmRepModelId" class="brand-input" placeholder="Model ID" value="${esc(rp?.model_id || prefInv?.model_id || '')}">
    </div>
    <input id="qmRepOrig" class="brand-input" placeholder="Tên sản phẩm gốc" value="${esc(rp?.original_product || prefInv?.product_name || '')}">
    <input id="qmRepImg" class="brand-input" placeholder="Link thư mục ảnh Google Drive" value="${esc(rp?.image_folder_url || '')}">
    <select id="qmRepStatus" class="filter-select" style="width:100%;">
      ${Object.entries(SHOPEE_REP_STATUS_META).map(([k, m]) => `<option value="${k}" ${(rp?.status || 'queued') === k ? 'selected' : ''}>${m.label}</option>`).join('')}
    </select>
    <div style="display:flex;justify-content:flex-end;gap:8px;">
      <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
      <button class="btn-notion primary" onclick="saveShopeeReplacementModal()">💾 Lưu hàng đợi</button>
    </div>
  `);
};

window.saveShopeeReplacementModal = async () => {
  const id = $('qmRepId')?.value || '';
  const body = {
    id,
    new_product_name: ($('qmRepName')?.value || '').trim(),
    shop_name: ($('qmRepShop')?.value || '').trim(),
    price: Number($('qmRepPrice')?.value || 0),
    item_id: ($('qmRepItemId')?.value || '').trim(),
    model_id: ($('qmRepModelId')?.value || '').trim(),
    original_product: ($('qmRepOrig')?.value || '').trim(),
    image_folder_url: ($('qmRepImg')?.value || '').trim(),
    status: $('qmRepStatus')?.value || 'queued',
  };
  if (!body.new_product_name) return toast('Nhập tên sản phẩm thay thế!');
  try {
    await req(id ? `/api/shopee/replacements/${id}` : '/api/shopee/replacements', {
      method: id ? 'PATCH' : 'POST',
      body: JSON.stringify(body),
    });
    closeQuickModal();
    toast('✅ Đã đẩy vào hàng đợi Sản phẩm thay thế!');
    SHOPEE_TAB = 'replacements';
    renderShopeeHubPanel(true);
  } catch (e) { toast(e.message); }
};

window.deleteShopeeReplacementItem = async repId => {
  if (!confirm('Xóa tác vụ thay thế này?')) return;
  try {
    await req(`/api/shopee/replacements/${repId}`, { method: 'DELETE' });
    toast('Đã xóa tác vụ');
    renderShopeeHubPanel(true);
  } catch (e) { toast(e.message); }
};

window.openShopeeInsightModal = insId => {
  const ins = insId ? (SHOPEE_CACHE.insights || []).find(x => x.id === insId) : null;
  const masters = SHOPEE_CACHE.master_products || [];
  openQuickModal(ins ? '💡 Sửa Insight & Bài Shopee' : '💡 Thêm Insight & Bài Shopee Mới', `
    <input id="qmInsId" type="hidden" value="${esc(ins?.id || '')}">
    <input id="qmInsTitle" class="brand-input" placeholder="Tên post Shopee (tiêu đề SEO sản phẩm)" value="${esc(ins?.post_title || '')}">
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <select id="qmInsMaster" class="filter-select" style="width:100%;">
        <option value="">-- Liên kết Sản phẩm gốc (tùy chọn) --</option>
        ${masters.map(m => `<option value="${esc(m.id)}" ${(ins?.master_product_id || SHOPEE_FILTERS.masterId || '') === m.id ? 'selected' : ''}>📦 ${esc(m.name)}</option>`).join('')}
      </select>
      <select id="qmInsShop" class="filter-select" style="width:100%;">
        ${Object.entries(SHOPEE_SHOP_META).map(([k, m]) => `<option value="${k}" ${(ins?.shop_key || SHOPEE_FILTERS.shop || 'dermaskin86') === k ? 'selected' : ''}>${m.label}</option>`).join('')}
      </select>
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <input id="qmInsAngle" class="brand-input" placeholder="Angle tiếp cận" value="${esc(ins?.angle || '')}">
      <input id="qmInsKw" class="brand-input" placeholder="Từ khóa chính (bỏ trống = kế thừa SP gốc)" value="${esc(ins?.keywords || '')}">
    </div>
    <input id="qmInsHook" class="brand-input" placeholder="Hook mở bài / điểm đau khách hàng" value="${esc(ins?.hook || '')}">
    <textarea id="qmInsInsight" class="notion-textarea-canvas" style="min-height:60px;" placeholder="Insight khách hàng cốt lõi...">${esc(ins?.insight || '')}</textarea>
    <textarea id="qmInsBody" class="notion-textarea-canvas" style="min-height:110px;" placeholder="Nội dung mô tả đăng Shopee...">${esc(ins?.content_body || '')}</textarea>
    <textarea id="qmInsPrompt" class="notion-textarea-canvas" style="min-height:55px;" placeholder="Prompt tạo bộ ảnh Shopee (AI)...">${esc(ins?.prompt_img || '')}</textarea>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <input id="qmInsDrive" class="brand-input" placeholder="📂 Link Drive riêng của Insight (bỏ trống = kế thừa SP gốc)" value="${esc(ins?.drive_folder_url || '')}">
      <input id="qmInsUrl" class="brand-input" placeholder="Đường dẫn sản phẩm Shopee" value="${esc(ins?.product_url || '')}">
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;">
      <select id="qmInsStImg" class="filter-select" style="width:100%;">
        ${['Chưa tạo', 'Đang tạo', 'Đã xong'].map(s => `<option value="${s}" ${(ins?.status_img || 'Chưa tạo') === s ? 'selected' : ''}>Ảnh: ${s}</option>`).join('')}
      </select>
      <select id="qmInsStApp" class="filter-select" style="width:100%;">
        ${['Nháp', 'Chờ duyệt', 'Đã duyệt'].map(s => `<option value="${s}" ${(ins?.status_approve || 'Nháp') === s ? 'selected' : ''}>Duyệt: ${s}</option>`).join('')}
      </select>
      <select id="qmInsStPost" class="filter-select" style="width:100%;">
        ${['Chưa đăng', 'Sẵn sàng', 'Đã đăng'].map(s => `<option value="${s}" ${(ins?.status_post || 'Chưa đăng') === s ? 'selected' : ''}>Đăng: ${s}</option>`).join('')}
      </select>
    </div>
    <div style="display:flex;justify-content:flex-end;gap:8px;">
      <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
      <button class="btn-notion primary" onclick="saveShopeeInsightModal()">💾 Lưu Insight</button>
    </div>
  `);
};

window.saveShopeeInsightModal = async () => {
  const id = $('qmInsId')?.value || '';
  const body = {
    id,
    master_product_id: $('qmInsMaster')?.value || '',
    post_title: ($('qmInsTitle')?.value || '').trim(),
    shop_key: $('qmInsShop')?.value || 'dermaskin86',
    angle: ($('qmInsAngle')?.value || '').trim(),
    keywords: ($('qmInsKw')?.value || '').trim(),
    hook: ($('qmInsHook')?.value || '').trim(),
    insight: $('qmInsInsight')?.value || '',
    content_body: $('qmInsBody')?.value || '',
    prompt_img: $('qmInsPrompt')?.value || '',
    drive_folder_url: ($('qmInsDrive')?.value || '').trim(),
    product_url: ($('qmInsUrl')?.value || '').trim(),
    status_img: $('qmInsStImg')?.value || 'Chưa tạo',
    status_approve: $('qmInsStApp')?.value || 'Nháp',
    status_post: $('qmInsStPost')?.value || 'Chưa đăng',
  };
  if (!body.post_title) return toast('Nhập tên post Shopee!');
  try {
    await req(id ? `/api/shopee/insights/${id}` : '/api/shopee/insights', {
      method: id ? 'PATCH' : 'POST',
      body: JSON.stringify(body),
    });
    closeQuickModal();
    toast('✅ Đã lưu Insight Shopee!');
    renderShopeeHubPanel(true);
  } catch (e) { toast(e.message); }
};

window.copyShopeeInsightText = async insId => {
  const ins = (SHOPEE_CACHE.insights || []).find(x => x.id === insId);
  if (!ins) return;
  const drv = ins.effective_drive_folder_url || ins.drive_folder_url || '';
  const txt = `${ins.post_title}\n\n${ins.content_body || ins.insight || ''}${drv ? '\n\nDrive ảnh: ' + drv : ''}`.trim();
  try {
    await navigator.clipboard.writeText(txt);
    toast('📋 Đã copy bài đăng Shopee + Link Drive!');
  } catch (e) { toast(e.message); }
};

window.deleteShopeeInsightItem = async insId => {
  if (!confirm('Xóa Insight Shopee này?')) return;
  try {
    await req(`/api/shopee/insights/${insId}`, { method: 'DELETE' });
    toast('Đã xóa Insight');
    renderShopeeHubPanel(true);
  } catch (e) { toast(e.message); }
};

// -----------------------------------------------------------------
// API CONTRACT MODAL (CHO BOT SHOPEE NGOÀI) + NOTION IMPORT MODAL
// -----------------------------------------------------------------
window.openShopeeApiContractModal = () => {
  const origin = window.location.origin;
  const sampleCurl = `# 1. Bot Đăng Bài Shopee kéo gói bài + Link Drive đã phân tầng (Insight -> Shop -> SP gốc)
curl -H "X-API-Key: ch_pat_YOUR_TOKEN" \\
  "${origin}/api/shopee/listing-pack?shop_key=dermaskin86&status_post=S%E1%BA%B5n%20s%C3%A0ng"

# 2. Bot Hoàn Huỷ Shopee đẩy đơn (Idempotent theo order_sn, giữ nguyên xử lý nhân sự)
curl -X POST "${origin}/api/shopee/returns/bulk-upsert" \\
  -H "Content-Type: application/json" -H "X-API-Key: ch_pat_YOUR_TOKEN" \\
  -d '{"source":"bot","items":[{"order_sn":"261208B1PP4R89","tracking_number":"SPXVN06765375197C","profile_name":"dermaskin86 - Shop chính","shopee_status":"Đã hoàn tiền","sheet_status":"Chưa nhập kho","color_flag":"Đỏ"}]}'

# 3. Bot Quét Kho Shopee đẩy tồn kho
curl -X POST "${origin}/api/shopee/inventory/bulk-upsert" \\
  -H "Content-Type: application/json" -H "X-API-Key: ch_pat_YOUR_TOKEN" \\
  -d '{"items":[{"shop_name":"dermaskin86","item_id":"52870028948","model_id":"259374972685","product_name":"Premiscab Lotion","price":180000,"stock":100}]}'

# 4. Bot Thay Thế SP nhận việc tiếp theo & báo kết quả
curl -H "X-API-Key: ch_pat_YOUR_TOKEN" "${origin}/api/shopee/replacements/next?shop_name=dermaskin86"
curl -X POST -H "X-API-Key: ch_pat_YOUR_TOKEN" -H "Content-Type: application/json" \\
  -d '{"status":"done","result_url":"https://shopee.vn/..."}' \\
  "${origin}/api/shopee/replacements/{rep_id}/result"`;

  openQuickModal('🔌 API Nối Tool Shopee Bên Ngoài', `
    <div style="font-size:12px;color:var(--text-muted);">
      Tạo Access Token <code>ch_pat_...</code> trong <strong>Nhật ký &amp; MCP Server</strong>, sau đó truyền vào header <code>X-API-Key</code> của các bot Shopee ngoài:
    </div>
    <pre id="shopeeApiContractPre" style="background:#0d0f17;border:1px solid var(--border);border-radius:8px;padding:10px;font-size:11px;color:#cbd5e1;overflow:auto;max-height:310px;white-space:pre-wrap;">${esc(sampleCurl)}</pre>
    <div style="display:flex;justify-content:flex-end;gap:8px;">
      <button class="btn-notion" onclick="closeQuickModal()">Đóng</button>
      <button class="btn-notion primary" onclick="navigator.clipboard.writeText($('shopeeApiContractPre').textContent);toast('📋 Đã copy trọn bộ API cURL!');">📋 Copy cURL</button>
    </div>
  `);
};

window.openShopeeNotionImportModal = () => {
  openQuickModal('📥 Kéo Dữ Liệu Lịch Sử Từ Notion Gốc', `
    <div style="font-size:12px;color:var(--text-muted);">
      Dán <strong>Notion Integration Token</strong> (<code>ntn_...</code>) để kéo toàn bộ dữ liệu hiện có từ Notion gốc về Shopee Hub:
    </div>
    <input id="qmNotionTok" type="password" class="brand-input" placeholder="ntn_...">
    <div style="display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--text);">
      <label><input id="qmImpProd" type="checkbox" checked> Sản phẩm gốc</label>
      <label><input id="qmImpRet" type="checkbox" checked> Hoàn huỷ Shopee</label>
      <label><input id="qmImpInv" type="checkbox" checked> Kho SP Shopee</label>
      <label><input id="qmImpIns" type="checkbox" checked> Insight Library (3 shop)</label>
    </div>
    <div id="qmImpStatus" style="font-size:11.5px;color:#93c5fd;"></div>
    <div style="display:flex;justify-content:flex-end;gap:8px;">
      <button class="btn-notion" onclick="closeQuickModal()">Đóng</button>
      <button class="btn-notion primary" id="qmImpBtn" onclick="runShopeeNotionImport()">⚡ Bắt đầu kéo dữ liệu</button>
    </div>
  `);
};

window.runShopeeNotionImport = async () => {
  const token = ($('qmNotionTok')?.value || '').trim();
  const targets = [];
  if ($('qmImpProd')?.checked) targets.push('products');
  if ($('qmImpRet')?.checked) targets.push('returns');
  if ($('qmImpInv')?.checked) targets.push('inventory');
  if ($('qmImpIns')?.checked) targets.push('insights');
  if (!token) return toast('Vui lòng nhập Notion Token!');
  if (!targets.length) return toast('Chọn ít nhất 1 mục cần kéo!');
  if ($('qmImpBtn')) $('qmImpBtn').disabled = true;
  if ($('qmImpStatus')) $('qmImpStatus').textContent = '⏳ Đang gọi Notion API kéo dữ liệu...';
  try {
    const res = await req('/api/shopee/import-notion', {
      method: 'POST',
      body: JSON.stringify({ notion_token: token, targets }),
    });
    const msg = `✅ Xong! Kéo được ${res.products || 0} SP gốc · ${res.returns || 0} hoàn huỷ · ${res.inventory || 0} kho SP · ${res.insights || 0} Insight.`;
    toast(msg);
    if ($('qmImpStatus')) $('qmImpStatus').textContent = msg + (res.errors?.length ? ' (Lỗi: ' + res.errors.join('; ') + ')' : '');
    renderShopeeHubPanel(true);
  } catch (e) {
    if ($('qmImpStatus')) $('qmImpStatus').textContent = '❌ ' + e.message;
    toast(e.message);
  } finally {
    if ($('qmImpBtn')) $('qmImpBtn').disabled = false;
  }
};
