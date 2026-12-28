// =================================================================
// OPERATION HUB (CONTENT <-> DEV / ADS / IT HANDOFF & PRODUCT PIPELINE)
// =================================================================
let OPS_SUBTAB = 'handoff'; // 'handoff' | 'ads_fb' | 'products' | 'shopee' | 'campaigns' | 'keyword_tool'
let OPS_CAMP_KIND = 'all'; // 'all' | 'seeding' | 'traffic_tiktok' | 'google_ads' | 'google_ads_report'
let OPS_CAMP_Q = '';
let KEYWORD_TOOL_URL = localStorage.getItem('kh_keyword_tool_url') || 'http://shopeepc:8080/';
let ADS_BOARD_CACHE = null;
let ADS_BOARD_EDIT_URL = false;
let ADS_FB_VIEW_MODE = 'board'; // Default to 'board' (31 live rows in 0ms); 'tool' opens proxy iframe on click
const DEFAULT_ADS_TOOL_URL = 'http://192.168.1.113:8000/';
let _OPS_CACHE_LOADED = false;
let _OPS_CACHE_TS = 0;
let _OPS_REQ_SEQ = 0;
let OPS_CAMP_PAGE_LIMIT = 80;

function getAdsToolBaseUrl() {
  if (ADS_BOARD_CACHE && ADS_BOARD_CACHE.tool_url) return ADS_BOARD_CACHE.tool_url;
  try {
    return (localStorage.getItem('kh_ads_tool_url') || DEFAULT_ADS_TOOL_URL).trim() || DEFAULT_ADS_TOOL_URL;
  } catch (_) {
    return DEFAULT_ADS_TOOL_URL;
  }
}

async function ensureAdsBoardLoaded() {
  if (ADS_BOARD_CACHE) return ADS_BOARD_CACHE;
  try {
    const res = await req('/api/operation/ads-board');
    ADS_BOARD_CACHE = res.board || { tool_url: DEFAULT_ADS_TOOL_URL, columns: [], rows: [] };
  } catch (_) {
    ADS_BOARD_CACHE = {
      tool_url: DEFAULT_ADS_TOOL_URL,
      columns: [
        { id: 'task', name: 'Nhiệm vụ / Bài FB', type: 'text' },
        { id: 'page', name: 'Page / Dự án', type: 'text' },
        { id: 'budget', name: 'Ngân sách / Ngày', type: 'text' },
        { id: 'status', name: 'Trạng thái', type: 'status' },
        { id: 'note', name: 'Ghi chú / Mục tiêu', type: 'text' },
      ],
      rows: [],
    };
  }
  return ADS_BOARD_CACHE;
}

async function saveAdsBoard(silent = true) {
  if (!ADS_BOARD_CACHE) return;
  try {
    await req('/api/operation/ads-board', {
      method: 'POST',
      body: JSON.stringify({ board: ADS_BOARD_CACHE }),
    });
    if ($('countOpsAdsFb')) $('countOpsAdsFb').textContent = String((ADS_BOARD_CACHE.rows || []).length);
    if (!silent) toast('✅ Đã lưu bảng Ads Facebook!');
  } catch (e) {
    toast(e.message, 'error');
  }
}

window.saveAdsToolBaseUrl = async val => {
  const clean = String(val || '').trim() || DEFAULT_ADS_TOOL_URL;
  await ensureAdsBoardLoaded();
  ADS_BOARD_CACHE.tool_url = clean;
  try { localStorage.setItem('kh_ads_tool_url', clean); } catch (_) {}
  ADS_BOARD_EDIT_URL = false;
  await saveAdsBoard(false);
  renderOperationHubView();
};

window.toggleAdsUrlEditor = () => {
  ADS_BOARD_EDIT_URL = !ADS_BOARD_EDIT_URL;
  renderOperationHubView();
};

window.copyAdsGeminiPrompt = (rowIdx = -1) => {
  const toolUrl = getAdsToolBaseUrl().replace(/\/+$/, '');
  const row = (rowIdx >= 0 && ADS_BOARD_CACHE && ADS_BOARD_CACHE.rows) ? ADS_BOARD_CACHE.rows[rowIdx] : null;
  const prompt = row
    ? `Kết nối vào Khai Hoan Ads Tool (${toolUrl}/mcp), đọc Playbook + Skill Meta Ads và triển khai nhiệm vụ: "${row.task || ''}" | Page: "${row.page || ''}" | Ngân sách: "${row.budget || ''}" | Ghi chú: "${row.note || ''}".`
    : `Kết nối vào Khai Hoan Ads Tool (${toolUrl}/mcp), đọc GET /api/ai/playbook + GET /api/meta/ads-skill-knowledge để làm việc và tối ưu Ads Facebook (khóa geo=0, T1+T2 Phan Thiết).`;
  navigator.clipboard?.writeText(prompt);
  toast('✨ Đã copy Prompt Gemini!');
};

window.adsBoardAddRow = async (fromPostId = '') => {
  await ensureAdsBoardLoaded();
  const row = { id: 'ar_' + Date.now(), task: '', page: '', budget: '', status: 'Chờ chạy', note: '' };
  if (fromPostId) {
    const p = (OPS_CACHE.pickable_posts || []).concat(STATE.all_posts || []).find(x => x.id === fromPostId);
    if (p) {
      const prof = (STATE.profiles || []).find(pr => pr.id === p.profile_id);
      row.task = `${p.ref_code ? p.ref_code + ' · ' : ''}${p.title || (p.caption || '').slice(0, 50)}`;
      row.page = prof ? prof.name : (p.profile_id || '');
      row.note = p.post_url || '';
    }
  }
  ADS_BOARD_CACHE.rows.push(row);
  await saveAdsBoard(true);
  renderOperationHubView();
};

window.adsBoardPickPost = async sel => {
  if (!sel || !sel.value) return;
  const pid = sel.value;
  sel.value = '';
  await adsBoardAddRow(pid);
};

window.adsBoardUpdateCell = async (rowIdx, colId, val) => {
  if (!ADS_BOARD_CACHE || !ADS_BOARD_CACHE.rows[rowIdx]) return;
  ADS_BOARD_CACHE.rows[rowIdx][colId] = val;
  await saveAdsBoard(true);
};

window.adsBoardDeleteRow = async rowIdx => {
  if (!ADS_BOARD_CACHE) return;
  ADS_BOARD_CACHE.rows.splice(rowIdx, 1);
  await saveAdsBoard(true);
  renderOperationHubView();
};

window.adsBoardAddColumn = async () => {
  const name = prompt('Tên cột mới (vd: Tệp target, Link camp, Kết quả):');
  if (!name || !name.trim()) return;
  await ensureAdsBoardLoaded();
  const cid = 'col_' + Date.now();
  ADS_BOARD_CACHE.columns.push({ id: cid, name: name.trim(), type: 'text' });
  await saveAdsBoard(true);
  renderOperationHubView();
};

window.adsBoardRenameCol = async (colIdx, newName) => {
  if (!ADS_BOARD_CACHE || !ADS_BOARD_CACHE.columns[colIdx]) return;
  const clean = String(newName || '').trim();
  if (!clean) return;
  ADS_BOARD_CACHE.columns[colIdx].name = clean;
  await saveAdsBoard(true);
};

window.adsBoardDeleteCol = async colIdx => {
  if (!ADS_BOARD_CACHE || colIdx <= 0) return;
  if (!confirm('Xóa cột này khỏi bảng?')) return;
  ADS_BOARD_CACHE.columns.splice(colIdx, 1);
  await saveAdsBoard(true);
  renderOperationHubView();
};
let OPS_CACHE = { handoff_posts: [], products: [], pickable_posts: [], stats: {}, web_derma_sync: {} };
let OPS_FILTERS = { type: '', status: '', channel: '', prodStatus: '', category: '', stockSocial: '', q: '' };
let OPS_PROD_PAGE_LIMIT = 80;

const OPS_TYPE_META = {
  ads: { label: '📣 Chạy Ads', cls: 'pillar-promo' },
  traffic: { label: '🚀 Bơm Traffic', cls: 'fb' },
  seeding: { label: '💬 Seeding BL', cls: 'pillar-lifestyle' },
  ads_seeding: { label: '🔥 Ads + Seeding', cls: 'pillar-trend' },
};

const OPS_STATUS_META = {
  pending: { label: 'Chờ nhận', cls: 'status-review' },
  running: { label: 'Đang chạy / bơm', cls: 'fb' },
  done: { label: 'Hoàn tất', cls: 'status-approved' },
};

const OPS_CHANNEL_META = {
  web_derma: { label: 'Web KhaiHoanDerma', cls: 'pillar-knowledge' },
  web_pharma: { label: 'Web KhaiHoanPharma', cls: 'fb' },
  shopee_chinh: { label: 'Shopee · dermaskin86', cls: 'pillar-promo' },
  shopee_backup: { label: 'Shopee · btderma.86', cls: 'pillar-trend' },
  shopee_daily: { label: 'Shopee · daily house', cls: 'pillar-lifestyle' },
};

const OPS_PROD_STATUS_META = {
  content_writing: { label: '✍️ Content đang viết', cls: 'status-draft' },
  waiting_it: { label: '📥 Chờ IT đăng', cls: 'status-review' },
  it_processing: { label: '⚙️ IT đang lên', cls: 'fb' },
  published: { label: '✅ Đã lên sàn', cls: 'status-approved' },
  issue: { label: '⚠️ Thiếu TT / Lỗi', cls: 'prio-high' },
};

window.switchOpsSubTab = sub => {
  OPS_SUBTAB = sub;
  renderOperationHubView(true);
};

window.invalidateOpsCache = () => {
  _OPS_CACHE_TS = 0;
};

async function renderOperationHubView(skipFetch = false) {
  const mount = $('dbViewMount');
  if (!mount) return;
  const mySeq = ++_OPS_REQ_SEQ;
  const cacheFresh = _OPS_CACHE_LOADED && (skipFetch || (Date.now() - _OPS_CACHE_TS < 45000));
  try {
    if (!cacheFresh) {
      if (!_OPS_CACHE_LOADED) {
        mount.innerHTML = `<div class="home-wrap"><div class="brand-voice-card" style="padding:26px;text-align:center;color:var(--text-muted);font-size:13px;">⏳ Đang tải dữ liệu Khu Vận Hành (Operation)...</div></div>`;
      }
      const freshData = await req('/api/operation/overview');
      if (mySeq !== _OPS_REQ_SEQ || CURRENT_PAGE !== 'operation') return;
      OPS_CACHE = freshData;
      _OPS_CACHE_LOADED = true;
      _OPS_CACHE_TS = Date.now();
    }
    const st = OPS_CACHE.stats || {};
    if (STATE) STATE.ops_stats = st;
    if (typeof syncOpsSidebarBadges === 'function') syncOpsSidebarBadges(st);

    const profiles = STATE.all_profiles_admin?.length ? STATE.all_profiles_admin : (STATE.profiles || []);
    const pMap = Object.fromEntries(profiles.map(p => [p.id, p]));

    if (OPS_SUBTAB === 'ads_fb') await ensureAdsBoardLoaded();
    if (mySeq !== _OPS_REQ_SEQ || CURRENT_PAGE !== 'operation') return;
    const adsBoardCount = (ADS_BOARD_CACHE && Array.isArray(ADS_BOARD_CACHE.rows)) ? ADS_BOARD_CACHE.rows.length : (st.ads_board_total || 0);
    if ($('countOpsAdsFb')) $('countOpsAdsFb').textContent = String(adsBoardCount);
    const bodyHtml = OPS_SUBTAB === 'handoff'
      ? buildOpsHandoffHtml(pMap)
      : (OPS_SUBTAB === 'ads_fb'
        ? buildOpsAdsFbHtml(pMap)
        : (OPS_SUBTAB === 'shopee'
          ? `<div id="shopeeHubHost"><div style="padding:20px;color:var(--text-dim);">⏳ Đang tải Shopee Hub...</div></div>`
          : (OPS_SUBTAB === 'campaigns'
            ? buildOpsCampaignsHtml()
            : (OPS_SUBTAB === 'keyword_tool' ? buildOpsKeywordToolHtml() : buildOpsProductsHtml()))));

    const isFullWidthTab = OPS_SUBTAB === 'keyword_tool'
      || (OPS_SUBTAB === 'ads_fb' && ADS_FB_VIEW_MODE === 'tool')
      || (OPS_SUBTAB === 'shopee' && typeof SHOPEE_TAB !== 'undefined' && SHOPEE_TAB === 'keyword_tool');
    const syncInfo = OPS_FILTERS.channel === 'web_pharma'
      ? (OPS_CACHE.web_pharma_sync || {})
      : (OPS_CACHE.web_derma_sync || {});
    const syncTimeTxt = syncInfo.synced_at ? ` · Đồng bộ Web lúc ${String(syncInfo.synced_at).replace('T', ' ').slice(0, 16)}` : '';
    const chProds = (OPS_CACHE.products || []).filter(pr => !OPS_FILTERS.channel || pr.channel === OPS_FILTERS.channel);
    const chInStock = chProds.filter(pr => pr.in_stock !== false).length;
    const chUnposted = chProds.filter(pr => pr.in_stock !== false && Number(pr.social_post_count || 0) === 0).length;
    const secMeta = {
      handoff: { icon: 'megaphone', title: `Bài chạy Ads & Seeding (${(OPS_CACHE.handoff_posts || []).length})`, sub: `${st.handoff_pending || 0} chờ nhận · ${st.handoff_running || 0} đang chạy` },
      products: {
        icon: 'globe',
        title: `${OPS_FILTERS.channel === 'web_derma' ? 'Kho Sản Phẩm Web KhaiHoanDerma' : (OPS_FILTERS.channel === 'web_pharma' ? 'Kho Sản Phẩm Web KhaiHoanPharma' : 'Tất cả Sản phẩm lên Web')} (${chProds.length})`,
        sub: `${chInStock} còn hàng trên Web · ${chUnposted} SP chưa lên bài Social${st.products_waiting_it ? ` · ${st.products_waiting_it} chờ IT đăng` : ''}${syncTimeTxt}`,
      },
    }[OPS_SUBTAB];
    mount.innerHTML = `
      <div class="home-wrap" style="${isFullWidthTab ? 'max-width:none;width:100%;padding:4px 6px;gap:8px;margin:0;' : ''}">
        ${secMeta ? `
          <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
            <div style="display:flex;align-items:center;gap:9px;">
              <i data-lucide="${secMeta.icon}" style="width:17px;height:17px;color:#60a5fa;"></i>
              <div>
                <div style="font-size:14.5px;font-weight:700;color:var(--text);">${secMeta.title}</div>
                <div style="font-size:11.5px;color:var(--text-dim);">${secMeta.sub}</div>
              </div>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              ${OPS_SUBTAB === 'products'
                ? `
                  ${OPS_FILTERS.channel !== 'web_pharma' ? `
                    <button id="btnSyncWebDermaNow" class="btn-notion" style="color:#6ee7b7;border-color:rgba(16,185,129,0.38);background:rgba(16,185,129,0.08);" onclick="syncWebCatalogNow('web_derma', this)">
                      <i data-lucide="refresh-cw"></i> Đồng bộ khaihoanderma.com
                    </button>
                  ` : ''}
                  ${OPS_FILTERS.channel !== 'web_derma' ? `
                    <button id="btnSyncWebPharmaNow" class="btn-notion" style="color:#93c5fd;border-color:rgba(59,130,246,0.38);background:rgba(59,130,246,0.08);" onclick="syncWebCatalogNow('web_pharma', this)">
                      <i data-lucide="refresh-cw"></i> Đồng bộ khaihoanpharma.com
                    </button>
                  ` : ''}
                  <button class="btn-notion primary" onclick="openOpsProductModal('')"><i data-lucide="plus"></i> Thêm SP Bàn Giao</button>
                `
                : `<button class="btn-notion primary" onclick="openPickContentForOpsModal()"><i data-lucide="link-2"></i> Kéo bài từ Content Hub</button>`
              }
            </div>
          </div>
        ` : ''}

        ${bodyHtml}
      </div>
    `;
    refreshIcons();
    if (OPS_SUBTAB === 'shopee' && typeof renderShopeeHubPanel === 'function') {
      renderShopeeHubPanel(false);
    }
  } catch (e) {
    mount.innerHTML = `<div style="padding:20px;color:#f87171;">Lỗi tải Operation Hub: ${esc(e.message)}</div>`;
  }
}

function buildOpsAdsFbHtml() {
  const board = ADS_BOARD_CACHE || { tool_url: DEFAULT_ADS_TOOL_URL, columns: [], rows: [] };
  const toolUrl = getAdsToolBaseUrl();
  const cols = board.columns || [];
  const rows = board.rows || [];
  const cellStyle = 'width:100%;background:transparent;border:1px solid transparent;border-radius:4px;color:var(--text);font-size:12.5px;padding:6px 8px;outline:none;';

  const topBar = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:6px 12px;background:var(--bg-surface);border:1px solid var(--border);border-radius:9px;">
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
        <button type="button" class="btn-notion ${ADS_FB_VIEW_MODE === 'tool' ? 'primary' : ''}" style="font-size:11.5px;padding:4px 10px;" onclick="ADS_FB_VIEW_MODE='tool';renderOperationHubView();">🚀 Giao diện Tool Ads</button>
        <button type="button" class="btn-notion ${ADS_FB_VIEW_MODE === 'board' ? 'primary' : ''}" style="font-size:11.5px;padding:4px 10px;" onclick="ADS_FB_VIEW_MODE='board';renderOperationHubView();">📋 Bảng giao việc (${rows.length})</button>
        ${ADS_BOARD_EDIT_URL ? `
          <input id="adsToolUrlInput" style="background:#0d0f16;border:1px solid var(--border);border-radius:6px;color:var(--text);padding:4px 8px;font-size:12px;width:220px;" value="${esc(toolUrl)}">
          <button type="button" class="btn-notion primary" style="padding:4px 9px;font-size:11.5px;" onclick="saveAdsToolBaseUrl(document.getElementById('adsToolUrlInput').value)">Lưu</button>
          <button type="button" class="btn-notion" style="padding:4px 8px;font-size:11.5px;" onclick="toggleAdsUrlEditor()">Hủy</button>
        ` : `
          <span class="pill" style="font-size:10px;background:rgba(59,130,246,0.14);color:#93c5fd;border:1px solid rgba(59,130,246,0.3);">${esc(toolUrl)}</span>
          <button type="button" class="btn-notion" style="padding:3px 7px;font-size:11px;color:var(--text-dim);" onclick="toggleAdsUrlEditor()" title="Chỉnh IP/URL Tool Ads">✏️</button>
        `}
      </div>
      <div style="display:flex;align-items:center;gap:6px;">
        ${ADS_FB_VIEW_MODE === 'tool' ? `
          <button type="button" class="btn-notion" style="font-size:11.5px;padding:4px 10px;" onclick="const f=$('adsToolIframe');if(f)f.src='/ext-tool/ads/?_t='+Date.now()">🔄 Tải lại</button>
          <a href="${esc(toolUrl)}" target="_blank" rel="noopener" class="btn-notion primary" style="text-decoration:none;font-size:11.5px;padding:4px 11px;">🚀 Mở tab riêng ↗</a>
        ` : `
          <button type="button" class="btn-notion" style="padding:4px 10px;font-size:11.5px;" onclick="adsBoardAddColumn()">+ Thêm cột</button>
          <button type="button" class="btn-notion primary" style="padding:4px 11px;font-size:11.5px;" onclick="adsBoardAddRow()">+ Thêm hàng</button>
        `}
      </div>
    </div>
  `;

  if (ADS_FB_VIEW_MODE === 'tool') {
    return `
      <div style="display:flex;flex-direction:column;gap:8px;width:100%;">
        ${topBar}
        <iframe id="adsToolIframe" src="/ext-tool/ads/" style="width:100%;height:calc(100vh - 155px);min-height:680px;border:1px solid var(--border);border-radius:10px;background:#0f121c;"></iframe>
      </div>
    `;
  }

  return `
    <div style="display:flex;flex-direction:column;gap:10px;">
      ${topBar}
      <div class="notion-table-wrap" style="overflow-x:auto;">
        <table class="notion-table" style="border-collapse:collapse;">
          <thead>
            <tr>
              <th style="width:36px;text-align:center;color:var(--text-dim);">#</th>
              ${cols.map((col, ci) => `
                <th style="min-width:${col.id === 'status' ? '125px' : '180px'};padding:6px 8px;">
                  <div style="display:flex;align-items:center;gap:4px;">
                    <input value="${esc(col.name)}" style="background:transparent;border:none;color:var(--text-muted);font-size:11px;font-weight:700;text-transform:uppercase;width:100%;outline:none;" onchange="adsBoardRenameCol(${ci}, this.value)">
                    ${ci > 0 ? `<button type="button" onclick="adsBoardDeleteCol(${ci})" style="background:none;border:none;color:var(--text-dim);cursor:pointer;font-size:12px;padding:0 3px;" title="Xóa cột">×</button>` : ''}
                  </div>
                </th>
              `).join('')}
              <th style="width:36px;"></th>
            </tr>
          </thead>
          <tbody>
            ${rows.map((r, ri) => `
              <tr>
                <td style="text-align:center;color:var(--text-dim);font-size:11.5px;">${ri + 1}</td>
                ${cols.map(col => {
                  const val = r[col.id] || '';
                  if (col.type === 'status' || col.id === 'status') {
                    return `
                      <td style="padding:4px 6px;">
                        <select style="background:#14161f;border:1px solid var(--border);border-radius:6px;color:var(--text);font-size:12px;padding:5px 7px;width:100%;" onchange="adsBoardUpdateCell(${ri},'${esc(col.id)}',this.value)">
                          ${['Chờ chạy', 'Đang chạy', 'Tạm dừng', 'Xong'].map(st => `<option value="${st}" ${val === st ? 'selected' : ''}>${st}</option>`).join('')}
                        </select>
                      </td>
                    `;
                  }
                  return `
                    <td style="padding:2px 4px;">
                      <input value="${esc(val)}" placeholder="Nhập nội dung..." style="${cellStyle}" onfocus="this.style.background='#14161f';this.style.borderColor='var(--border)'" onblur="this.style.background='transparent';this.style.borderColor='transparent'" onchange="adsBoardUpdateCell(${ri},'${esc(col.id)}',this.value)">
                    </td>
                  `;
                }).join('')}
                <td style="text-align:center;padding:3px 4px;">
                  <button type="button" onclick="adsBoardDeleteRow(${ri})" style="background:none;border:none;color:var(--text-dim);cursor:pointer;font-size:12px;padding:2px 5px;" title="Xóa hàng">✕</button>
                </td>
              </tr>
            `).join('') || `
              <tr>
                <td colspan="${cols.length + 2}" style="text-align:center;padding:26px;color:var(--text-dim);font-size:12.5px;">
                  Bảng giao việc đang trống. Bấm <b>+ Thêm hàng</b> để bắt đầu giao việc.
                </td>
              </tr>
            `}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function buildOpsHandoffHtml(pMap) {
  let list = OPS_CACHE.handoff_posts || [];
  if (OPS_FILTERS.type) list = list.filter(p => p.ops_handoff === OPS_FILTERS.type);
  if (OPS_FILTERS.status) list = list.filter(p => (p.ops_status || 'pending') === OPS_FILTERS.status);

  return `
    <div class="filter-bar">
      <div style="font-size:12px;color:var(--text-muted);display:flex;align-items:center;gap:6px;">
        <i data-lucide="git-merge" style="width:14px;height:14px;color:#fbbf24;"></i>
        <span>Các bài viết đã được Content đẩy sang Vận hành (ánh xạ trực tiếp — không cần copy lại).</span>
      </div>
      <div class="filter-controls">
        <select class="filter-select" onchange="OPS_FILTERS.type=this.value;renderOperationHubView();">
          <option value="">Mọi loại bàn giao</option>
          <option value="ads" ${OPS_FILTERS.type === 'ads' ? 'selected' : ''}>📣 Chạy Ads</option>
          <option value="traffic" ${OPS_FILTERS.type === 'traffic' ? 'selected' : ''}>🚀 Bơm Traffic</option>
          <option value="seeding" ${OPS_FILTERS.type === 'seeding' ? 'selected' : ''}>💬 Seeding BL</option>
          <option value="ads_seeding" ${OPS_FILTERS.type === 'ads_seeding' ? 'selected' : ''}>🔥 Ads + Seeding</option>
        </select>
        <select class="filter-select" onchange="OPS_FILTERS.status=this.value;renderOperationHubView();">
          <option value="">Mọi trạng thái</option>
          <option value="pending" ${OPS_FILTERS.status === 'pending' ? 'selected' : ''}>⏳ Chờ nhận</option>
          <option value="running" ${OPS_FILTERS.status === 'running' ? 'selected' : ''}>⚡ Đang chạy</option>
          <option value="done" ${OPS_FILTERS.status === 'done' ? 'selected' : ''}>✅ Hoàn tất</option>
        </select>
      </div>
    </div>

    <div class="notion-table-wrap">
      <table class="notion-table">
        <thead>
          <tr>
            <th>Bài viết (Ánh xạ từ Content)</th>
            <th>Tiệm / Kênh</th>
            <th>Loại bàn giao</th>
            <th>Tiến độ Vận hành</th>
            <th>Kịch bản Seeding / Ghi chú Ads</th>
            <th style="text-align:right;">Lấy nhanh</th>
          </tr>
        </thead>
        <tbody>
          ${list.map(p => {
            const prof = pMap[p.profile_id] || { name: p.profile_id };
            const tMeta = OPS_TYPE_META[p.ops_handoff] || { label: p.ops_handoff, cls: '' };
            const curSt = p.ops_status || 'pending';
            const thumb = p.image_path
              ? `<img src="${resolveMediaUrl(p.image_path)}" class="table-thumb" alt="" onclick="event.stopPropagation();window.open('${resolveMediaUrl(p.image_path)}','_blank')">`
              : `<span style="font-size:16px;">📄</span>`;
            return `
              <tr>
                <td>
                  <div style="display:flex;align-items:center;gap:9px;">
                    ${thumb}
                    <div style="min-width:0;">
                      <div style="font-weight:600;color:var(--text);">${esc(p.title || 'Chưa có tiêu đề')}</div>
                      <div style="font-size:11px;color:var(--text-dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:290px;">${esc((p.caption || '').slice(0, 90))}</div>
                      ${p.post_url ? `<a href="${esc(p.post_url)}" target="_blank" style="font-size:10.5px;color:#60a5fa;text-decoration:none;">🔗 Mở link bài gốc ↗</a>` : ''}
                    </div>
                  </div>
                </td>
                <td>
                  <div style="font-size:12px;font-weight:500;">${esc(prof.name)}</div>
                  <span class="pill ${p.platform}" style="font-size:9.5px;padding:1px 5px;margin-top:3px;">${(p.platform || '').toUpperCase()}</span>
                </td>
                <td><span class="pill ${tMeta.cls}" style="font-size:11px;">${tMeta.label}</span></td>
                <td>
                  <select class="filter-select" style="padding:4px 8px;font-size:11.5px;" onchange="updateOpsPostStatus('${p.id}', this.value)">
                    <option value="pending" ${curSt === 'pending' ? 'selected' : ''}>⏳ Chờ nhận</option>
                    <option value="running" ${curSt === 'running' ? 'selected' : ''}>⚡ Đang chạy / bơm</option>
                    <option value="done" ${curSt === 'done' ? 'selected' : ''}>✅ Hoàn tất</option>
                  </select>
                </td>
                <td>
                  <div style="font-size:11.5px;color:var(--text-muted);max-width:220px;white-space:pre-wrap;cursor:pointer;" onclick="openOpsPostNotesModal('${p.id}')" title="Bấm để sửa ghi chú / kịch bản seeding">
                    ${esc(p.ops_notes || '') || '<span style="color:var(--text-dim);">+ Thêm kịch bản / ghi chú...</span>'}
                  </div>
                </td>
                <td style="text-align:right;">
                  <div style="display:inline-flex;gap:5px;">
                    <button class="btn-notion" style="padding:4px 8px;font-size:11px;" onclick="copyOpsPostCaption('${p.id}')" title="Copy nhanh Caption để chạy Ads">
                      <i data-lucide="copy" style="width:12px;height:12px;"></i> Copy
                    </button>
                    <button class="btn-notion" style="padding:4px 8px;font-size:11px;" onclick="openOpsPostNotesModal('${p.id}')" title="Cập nhật link bài & kịch bản Seeding">
                      <i data-lucide="edit-3" style="width:12px;height:12px;"></i>
                    </button>
                    <button class="btn-notion danger" style="padding:4px 7px;font-size:11px;" onclick="removeOpsHandoff('${p.id}')" title="Gỡ khỏi danh sách Vận hành">✕</button>
                  </div>
                </td>
              </tr>
            `;
          }).join('') || `<tr><td colspan="6" style="text-align:center;padding:34px;color:var(--text-muted);">Chưa có bài viết nào được đẩy sang Vận hành. Bấm <strong>"Kéo bài từ Content Hub"</strong> ở trên hoặc bật <strong>Bàn giao Vận hành</strong> ngay trong trang bài viết!</td></tr>`}
        </tbody>
      </table>
    </div>
  `;
}

let KEYWORD_TOOL_FULLSCREEN = false;
window.toggleKeywordToolFullscreen = () => {
  KEYWORD_TOOL_FULLSCREEN = !KEYWORD_TOOL_FULLSCREEN;
  const wrap = $('kwToolWrap');
  const btn = $('kwToolFsBtn');
  const frame = $('kwToolIframe');
  if (wrap) {
    wrap.style.position = KEYWORD_TOOL_FULLSCREEN ? 'fixed' : 'static';
    wrap.style.inset = KEYWORD_TOOL_FULLSCREEN ? '0' : 'auto';
    wrap.style.zIndex = KEYWORD_TOOL_FULLSCREEN ? '1300' : 'auto';
    wrap.style.background = KEYWORD_TOOL_FULLSCREEN ? '#0b0e17' : 'transparent';
    wrap.style.padding = KEYWORD_TOOL_FULLSCREEN ? '10px 14px' : '0';
  }
  if (frame) {
    frame.style.height = KEYWORD_TOOL_FULLSCREEN ? 'calc(100vh - 58px)' : 'calc(100vh - 165px)';
  }
  if (btn) btn.textContent = KEYWORD_TOOL_FULLSCREEN ? '◫ Thu gọn' : '⛶ Toàn màn hình';
};

function buildOpsKeywordToolHtml() {
  const lanUrl = (KEYWORD_TOOL_URL || 'http://shopeepc:8080/').trim();
  const embedSrc = '/ext-tool/keyword/';

  return `
    <div id="kwToolWrap" style="display:flex;flex-direction:column;gap:8px;width:100%;">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:6px 12px;background:var(--bg-surface);border:1px solid var(--border);border-radius:9px;">
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
          <strong style="font-size:13px;color:var(--text);">🔑 Tool Từ Khóa Shopee (Scraping Tool Keyword - Pro)</strong>
          <span class="pill" style="font-size:10px;background:rgba(16,185,129,0.16);color:#6ee7b7;border:1px solid rgba(16,185,129,0.35);">● Live từ shopeepc:8080</span>
        </div>
        <div style="display:flex;align-items:center;gap:6px;">
          <button id="kwToolFsBtn" type="button" class="btn-notion" style="font-size:11.5px;padding:4px 10px;" onclick="toggleKeywordToolFullscreen()">⛶ Toàn màn hình</button>
          <button type="button" class="btn-notion" style="font-size:11.5px;padding:4px 10px;" onclick="const f=$('kwToolIframe');if(f)f.src='/ext-tool/keyword/?_t='+Date.now()">🔄 Tải lại</button>
          <a href="${esc(lanUrl)}" target="_blank" rel="noopener" class="btn-notion primary" style="text-decoration:none;font-size:11.5px;padding:4px 11px;">
            🚀 Mở tab riêng ↗
          </a>
        </div>
      </div>

      <iframe id="kwToolIframe" src="${embedSrc}" style="width:100%;height:calc(100vh - 165px);min-height:680px;border:1px solid var(--border);border-radius:10px;background:#0f121c;"></iframe>
    </div>
  `;
}

window.saveKeywordToolUrl = () => {
  const val = ($('kwToolUrlInput')?.value || '').trim() || 'http://shopeepc:8080/';
  KEYWORD_TOOL_URL = val;
  try { localStorage.setItem('kh_keyword_tool_url', val); } catch (_) {}
  toast('✅ Đã lưu link Tool Từ Khóa!');
  renderOperationHubView();
};

function _filterOpsProductsList() {
  let list = OPS_CACHE.products || [];
  if (OPS_FILTERS.channel) list = list.filter(pr => pr.channel === OPS_FILTERS.channel);
  if (OPS_FILTERS.prodStatus) list = list.filter(pr => pr.status === OPS_FILTERS.prodStatus);
  if (OPS_FILTERS.category) {
    const cq = OPS_FILTERS.category.toLowerCase();
    list = list.filter(pr => String(pr.category || '').toLowerCase().includes(cq));
  }
  if (OPS_FILTERS.stockSocial === 'unposted_instock') {
    list = list.filter(pr => pr.in_stock !== false && Number(pr.social_post_count || 0) === 0);
  } else if (OPS_FILTERS.stockSocial === 'instock') {
    list = list.filter(pr => pr.in_stock !== false);
  } else if (OPS_FILTERS.stockSocial === 'outofstock') {
    list = list.filter(pr => pr.in_stock === false);
  } else if (OPS_FILTERS.stockSocial === 'posted') {
    list = list.filter(pr => Number(pr.social_post_count || 0) > 0);
  }
  const q = String(OPS_FILTERS.q || '').trim().toLowerCase();
  if (q) {
    list = list.filter(pr => (
      `${pr.name || ''} ${pr.category || ''} ${pr.sku_or_price || ''} ${pr.short_desc || ''} ${pr.insight_hook || ''} ${pr.content_body || ''}`
    ).toLowerCase().includes(q));
  }
  return list;
}

function _buildOpsProductsRowsHtml(list) {
  if (!list.length) {
    return `<tr><td colspan="6" style="text-align:center;padding:34px;color:var(--text-muted);">Không có sản phẩm khớp bộ lọc. Bấm <strong>"🔄 Đồng bộ khaihoanderma.com"</strong> ở góc trên để kéo toàn bộ kho sản phẩm Web Derma về!</td></tr>`;
  }
  const sliced = list.slice(0, OPS_PROD_PAGE_LIMIT);
  const rowsHtml = sliced.map(pr => {
    const ch = OPS_CHANNEL_META[pr.channel] || { label: pr.channel, cls: '' };
    const inStock = pr.in_stock !== false;
    const socialCnt = Number(pr.social_post_count || 0);
    const socialRefs = Array.isArray(pr.social_post_refs) ? pr.social_post_refs : [];
    const imgCnt = Number(pr.image_count || 0);
    const summaryTxt = String(pr.short_desc || pr.insight_hook || '').replace(/\s+/g, ' ').trim();
    const thumbHtml = pr.thumb_url
      ? `<img src="${esc(pr.thumb_url)}" alt="" loading="lazy" onclick="openOpsProductDetailModal('${esc(pr.id)}')" style="width:46px;height:46px;border-radius:8px;object-fit:cover;border:1px solid var(--border);background:#0c0f17;cursor:pointer;flex-shrink:0;">`
      : `<div onclick="openOpsProductDetailModal('${esc(pr.id)}')" style="width:46px;height:46px;border-radius:8px;border:1px solid var(--border);background:#121520;display:flex;align-items:center;justify-content:center;font-size:18px;cursor:pointer;flex-shrink:0;">💊</div>`;

    return `
      <tr>
        <td style="max-width:390px;">
          <div style="display:flex;align-items:flex-start;gap:10px;">
            ${thumbHtml}
            <div style="min-width:0;flex:1;">
              <div style="font-weight:600;color:var(--text);cursor:pointer;line-height:1.35;" onclick="openOpsProductDetailModal('${esc(pr.id)}')">${esc(pr.name)}</div>
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:4px;">
                ${pr.sku_or_price ? `<span style="font-size:11.5px;font-weight:700;color:#34d399;">${esc(pr.sku_or_price)}</span>` : ''}
                <span class="pill" style="font-size:10px;padding:1px 6px;background:${inStock ? 'rgba(16,185,129,0.14)' : 'rgba(239,68,68,0.16)'};color:${inStock ? '#6ee7b7' : '#fca5a5'};">${inStock ? '● Còn hàng' : '✕ Hết hàng'}</span>
                ${pr.category ? `<span class="pill" style="font-size:10px;padding:1px 6px;background:rgba(59,130,246,0.13);color:#93c5fd;">${esc(pr.category)}</span>` : ''}
              </div>
              ${summaryTxt ? `<div style="font-size:11.2px;color:var(--text-dim);margin-top:4px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;line-height:1.38;">${esc(summaryTxt)}</div>` : ''}
            </div>
          </div>
        </td>
        <td>
          <span class="pill ${ch.cls}" style="font-size:10.5px;">${ch.label}</span>
          ${pr.wc_id ? `<div style="font-size:10.5px;color:var(--text-dim);margin-top:4px;">WC #${pr.wc_id}</div>` : ''}
        </td>
        <td>
          ${pr.wc_id
            ? `<span class="pill status-approved" style="font-size:10.5px;">✅ Live trên Web</span>`
            : `<select class="filter-select" style="padding:4px 8px;font-size:11.5px;" onchange="quickUpdateOpsProductStatus('${esc(pr.id)}', this.value)">
                ${Object.entries(OPS_PROD_STATUS_META).map(([k, m]) => `<option value="${k}" ${pr.status === k ? 'selected' : ''}>${m.label}</option>`).join('')}
              </select>`}
        </td>
        <td style="font-size:11.5px;">
          <div style="display:flex;flex-direction:column;gap:4px;">
            ${pr.live_url ? `<a href="${esc(pr.live_url)}" target="_blank" rel="noopener" style="color:#34d399;text-decoration:none;font-weight:600;">🌐 Xem trên Web ↗</a>` : ''}
            ${imgCnt > 0
              ? `<span onclick="openOpsProductDetailModal('${esc(pr.id)}')" style="color:#93c5fd;cursor:pointer;">🖼️ ${imgCnt} ảnh gốc HD</span>`
              : (pr.media_link ? `<a href="${esc(pr.media_link)}" target="_blank" style="color:#93c5fd;text-decoration:none;">🖼️ Bộ ảnh / Drive ↗</a>` : '<span style="color:var(--text-dim);">Chưa có ảnh</span>')}
          </div>
        </td>
        <td>
          ${socialCnt > 0
            ? `<div style="display:flex;flex-direction:column;gap:2px;">
                <span class="pill status-approved" style="font-size:10.5px;">📱 Đã lên ${socialCnt} bài</span>
                <span style="font-size:10.5px;color:var(--text-dim);">${esc(socialRefs.slice(0, 3).join(', '))}${pr.last_social_date ? ` · ${esc(pr.last_social_date)}` : ''}</span>
               </div>`
            : `<span class="pill" style="font-size:10.5px;background:rgba(245,158,11,0.12);color:#fcd34d;">⏳ Chưa lên bài</span>`}
        </td>
        <td style="text-align:right;white-space:nowrap;">
          <div style="display:inline-flex;gap:5px;flex-wrap:wrap;justify-content:flex-end;">
            <button type="button" class="btn-notion primary" style="padding:4px 9px;font-size:11px;background:#2563eb;" onclick="openSpawnSocialFromProductModal('${esc(pr.id)}')" data-tip="Tạo bài Facebook / Threads từ sản phẩm này (tự kéo ảnh HD & gắn link First Comment)">
              ⚡ Lên bài Social
            </button>
            <button type="button" class="btn-notion" style="padding:4px 8px;font-size:11px;" onclick="openOpsProductDetailModal('${esc(pr.id)}')">
              Chi tiết
            </button>
            ${!pr.wc_id ? `<button type="button" class="btn-notion" style="padding:4px 8px;font-size:11px;" onclick="openOpsProductModal('${esc(pr.id)}')">Sửa</button>` : ''}
            ${!pr.wc_id ? `<button type="button" class="btn-notion danger" style="padding:4px 7px;font-size:11px;" onclick="deleteOpsProductItem('${esc(pr.id)}', '${esc(pr.name)}')">✕</button>` : ''}
          </div>
        </td>
      </tr>
    `;
  }).join('');

  const moreRow = list.length > OPS_PROD_PAGE_LIMIT ? `
    <tr>
      <td colspan="6" style="text-align:center;padding:12px;">
        <button type="button" class="btn-notion" onclick="OPS_PROD_PAGE_LIMIT+=100;refreshOpsProductsTableInPlace();">
          Xem thêm ${list.length - OPS_PROD_PAGE_LIMIT} sản phẩm còn lại ↓
        </button>
      </td>
    </tr>
  ` : '';
  return rowsHtml + moreRow;
}

window.refreshOpsProductsTableInPlace = () => {
  const filtered = _filterOpsProductsList();
  const tbody = $('opsProductsRowsMount');
  const badge = $('opsProductsResultBadge');
  if (tbody) tbody.innerHTML = _buildOpsProductsRowsHtml(filtered);
  if (badge) badge.textContent = `Hiển thị ${Math.min(filtered.length, OPS_PROD_PAGE_LIMIT)}/${filtered.length} SP`;
  refreshIcons();
};

function buildOpsProductsHtml() {
  const baseByChannel = (OPS_CACHE.products || []).filter(pr => !OPS_FILTERS.channel || pr.channel === OPS_FILTERS.channel);
  const catCounts = {};
  baseByChannel.forEach(pr => {
    String(pr.category || '').split(',').map(s => s.trim()).filter(Boolean).forEach(c => {
      catCounts[c] = (catCounts[c] || 0) + 1;
    });
  });
  const sortedCats = Object.entries(catCounts).sort((a, b) => b[1] - a[1]);
  const list = _filterOpsProductsList();

  return `
    <div class="filter-bar" style="flex-wrap:wrap;gap:8px;">
      <div style="display:flex;align-items:center;gap:8px;flex:1;min-width:240px;">
        <input id="opsProdSearchInput" class="filter-select" style="flex:1;min-width:220px;" placeholder="🔍 Tìm tên thuốc, hoạt chất (Tretinoin, BHA...), danh mục..." value="${esc(OPS_FILTERS.q || '')}" oninput="OPS_FILTERS.q=this.value;OPS_PROD_PAGE_LIMIT=80;refreshOpsProductsTableInPlace();">
        <span id="opsProductsResultBadge" style="font-size:11.5px;color:var(--text-dim);white-space:nowrap;">Hiển thị ${Math.min(list.length, OPS_PROD_PAGE_LIMIT)}/${list.length} SP</span>
      </div>
      <div class="filter-controls" style="display:flex;gap:6px;flex-wrap:wrap;">
        <select class="filter-select" onchange="OPS_FILTERS.category=this.value;OPS_PROD_PAGE_LIMIT=80;refreshOpsProductsTableInPlace();">
          <option value="">Tất cả danh mục (${sortedCats.length})</option>
          ${sortedCats.map(([cName, cnt]) => `<option value="${esc(cName)}" ${OPS_FILTERS.category === cName ? 'selected' : ''}>${esc(cName)} (${cnt})</option>`).join('')}
        </select>
        <select class="filter-select" onchange="OPS_FILTERS.stockSocial=this.value;OPS_PROD_PAGE_LIMIT=80;refreshOpsProductsTableInPlace();">
          <option value="" ${!OPS_FILTERS.stockSocial ? 'selected' : ''}>Tồn kho &amp; Độ phủ Social</option>
          <option value="unposted_instock" ${OPS_FILTERS.stockSocial === 'unposted_instock' ? 'selected' : ''}>🎯 Còn hàng &amp; Chưa lên bài</option>
          <option value="instock" ${OPS_FILTERS.stockSocial === 'instock' ? 'selected' : ''}>🟢 Đang còn hàng</option>
          <option value="outofstock" ${OPS_FILTERS.stockSocial === 'outofstock' ? 'selected' : ''}>🔴 Đang hết hàng</option>
          <option value="posted" ${OPS_FILTERS.stockSocial === 'posted' ? 'selected' : ''}>📱 Đã có bài Social</option>
        </select>
        <select class="filter-select" onchange="OPS_FILTERS.channel=this.value;OPS_PROD_PAGE_LIMIT=80;renderOperationHubView(true);">
          <option value="">Mọi kênh Web</option>
          ${Object.entries(OPS_CHANNEL_META).filter(([k]) => k.startsWith('web_')).map(([k, m]) => `<option value="${k}" ${OPS_FILTERS.channel === k ? 'selected' : ''}>${m.label}</option>`).join('')}
        </select>
      </div>
    </div>

    <div class="notion-table-wrap">
      <table class="notion-table">
        <thead>
          <tr>
            <th>Sản phẩm · Giá &amp; Tóm tắt</th>
            <th>Kênh</th>
            <th>Trạng thái Web</th>
            <th>Link Web &amp; Ảnh HD</th>
            <th>Độ phủ Social</th>
            <th style="text-align:right;">Thao tác</th>
          </tr>
        </thead>
        <tbody id="opsProductsRowsMount">
          ${_buildOpsProductsRowsHtml(list)}
        </tbody>
      </table>
    </div>
  `;
}

window.syncWebCatalogNow = async (channel = 'web_derma', btnEl = null) => {
  const isPharma = channel === 'web_pharma';
  const domain = isPharma ? 'khaihoanpharma.com' : 'khaihoanderma.com';
  const btn = btnEl || $(isPharma ? 'btnSyncWebPharmaNow' : 'btnSyncWebDermaNow');
  if (btn) {
    btn.disabled = true;
    btn.textContent = `⏳ Đang kéo dữ liệu ${domain}...`;
  }
  try {
    const res = await req('/api/operation/sync-web-derma', {
      method: 'POST',
      body: JSON.stringify({ base_url: `https://${domain}`, channel }),
    });
    toast(`✅ Đã đồng bộ ${res.total_products} sản phẩm từ ${domain} (${res.in_stock} còn hàng)!`);
    OPS_PROD_PAGE_LIMIT = 80;
    _OPS_CACHE_TS = 0;
    await renderOperationHubView(false);
  } catch (e) {
    toast(`❌ Lỗi đồng bộ ${domain}: ` + e.message);
    if (btn) {
      btn.disabled = false;
      btn.textContent = `🔄 Đồng bộ ${domain}`;
    }
  }
};
window.syncWebDermaCatalogNow = () => window.syncWebCatalogNow('web_derma');

window.openOpsProductDetailModal = async prodId => {
  try {
    const res = await req(`/api/operation/products/${encodeURIComponent(prodId)}`);
    const pr = res.product;
    if (!pr) return;
    const imgs = Array.isArray(pr.images) ? pr.images : [];
    const galleryHtml = imgs.length ? `
      <div style="display:flex;gap:8px;overflow-x:auto;padding-bottom:6px;">
        ${imgs.map((im, i) => `
          <img src="${esc(im.thumb || im.src)}" alt="" onclick="openMediaLightbox('${esc(im.src)}', '${esc(pr.name)} — Ảnh #${i + 1}')" style="width:94px;height:94px;border-radius:8px;object-fit:cover;border:1px solid var(--border);cursor:zoom-in;flex-shrink:0;">
        `).join('')}
      </div>
    ` : '';
    openQuickModal(`💊 Hồ Sơ Sản Phẩm Web Derma — ${pr.sku_or_price || ''}`, `
      <div style="display:flex;flex-direction:column;gap:10px;max-height:74vh;overflow-y:auto;">
        <div style="font-size:14px;font-weight:700;color:var(--text);line-height:1.35;">${esc(pr.name)}</div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
          ${pr.category ? `<span class="pill" style="font-size:10.5px;background:rgba(59,130,246,0.16);color:#93c5fd;">📂 ${esc(pr.category)}</span>` : ''}
          <span class="pill" style="font-size:10.5px;background:${pr.in_stock !== false ? 'rgba(16,185,129,0.15)' : 'rgba(239,68,68,0.16)'};color:${pr.in_stock !== false ? '#6ee7b7' : '#fca5a5'};">${pr.in_stock !== false ? '● Còn hàng trên Web' : '✕ Đang hết hàng'}</span>
          ${pr.live_url ? `<a href="${esc(pr.live_url)}" target="_blank" rel="noopener" style="font-size:11.5px;color:#34d399;text-decoration:none;font-weight:600;">🌐 Mở trang sản phẩm ↗</a>` : ''}
        </div>
        ${galleryHtml}
        <div style="background:#0d1018;border:1px solid var(--border);border-radius:8px;padding:10px 12px;font-size:12.2px;line-height:1.55;color:#e2e8f0;white-space:pre-wrap;max-height:310px;overflow-y:auto;">${esc(pr.content_body || pr.short_desc || '(Chưa có mô tả chi tiết)')}</div>
        <div style="display:flex;justify-content:space-between;gap:8px;padding-top:6px;border-top:1px solid var(--border);">
          <button type="button" class="btn-notion" onclick="copyAntiPromptForWebProduct('${esc(pr.id)}', '${esc(pr.name)}')">🤖 Copy lệnh giao Anti</button>
          <div style="display:flex;gap:6px;">
            <button type="button" class="btn-notion" onclick="closeQuickModal()">Đóng</button>
            <button type="button" class="btn-notion primary" onclick="closeQuickModal();openSpawnSocialFromProductModal('${esc(pr.id)}')">⚡ Tạo bài Social ngay</button>
          </div>
        </div>
      </div>
    `);
  } catch (e) { toast(e.message); }
};

window.copyAntiPromptForWebProduct = async (prodId, prodName) => {
  const cmd = `Đọc sản phẩm ${prodId} ("${prodName}") trong Operation -> Web KhaiHoanDerma bằng hub_get_web_product_detail và lên bài Facebook + Threads chuẩn E-E-A-T cho Page Dược mỹ phẩm - Khải Hoàn Derma (gắn ảnh HD sạch metadata và đặt link mua hàng dưới First Comment).`;
  try {
    await navigator.clipboard.writeText(cmd);
    toast('🤖 Đã copy lệnh — dán thẳng vào Anti hoặc ChatGPT là tự kéo dữ liệu & lên bài!');
  } catch (_) {}
};

window.openSpawnSocialFromProductModal = prodId => {
  const pr = (OPS_CACHE.products || []).find(x => x.id === prodId);
  if (!pr) return;
  const profiles = STATE.profiles || [];
  const khProf = profiles.find(p => p.id === 'khai_hoan') || profiles[0];
  if (!khProf) return toast('Chưa có dự án Content để nhận bài.');
  const chs = (khProf.channels || []).filter(c => c.active !== false && ['fb', 'threads'].includes(c.platform));
  const defaultDerma = chs.find(c => c.platform === 'fb' && String(c.name || '').toLowerCase().includes('derma')) || chs[0];
  const today = new Date().toISOString().slice(0, 10);

  openQuickModal('⚡ Lên Bài Social Từ Sản Phẩm Web Derma', `
    <div style="display:flex;flex-direction:column;gap:10px;">
      <div style="display:flex;gap:10px;align-items:center;padding:8px 10px;background:#131724;border:1px solid var(--border);border-radius:8px;">
        ${pr.thumb_url ? `<img src="${esc(pr.thumb_url)}" alt="" style="width:44px;height:44px;border-radius:7px;object-fit:cover;">` : ''}
        <div style="min-width:0;flex:1;">
          <div style="font-size:12.8px;font-weight:700;color:var(--text);">${esc(pr.name)}</div>
          <div style="font-size:11.5px;color:#34d399;">${esc(pr.sku_or_price || '')} · 🖼️ ${pr.image_count || 1} ảnh HD trên Web</div>
        </div>
      </div>
      <div>
        <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Đăng lên Fanpage / Kênh đích:</label>
        <select id="qmSpawnChannel" class="filter-select" style="width:100%;">
          ${chs.map(c => `<option value="${esc(c.platform)}::${esc(c.id)}" ${defaultDerma && c.id === defaultDerma.id ? 'selected' : ''}>[${c.platform.toUpperCase()}] ${esc(c.name)}</option>`).join('')}
        </select>
      </div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
        <div>
          <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Bố cục &amp; Số ảnh lấy từ Web:</label>
          <select id="qmSpawnPreset" class="filter-select" style="width:100%;">
            <option value="3::3B" selected>3 ảnh · Bố cục 3B (1 dọc + 2 vuông)</option>
            <option value="1::1V">1 ảnh chính · Bố cục 1V (4:5)</option>
            <option value="2::2A">2 ảnh · Bố cục 2A (2 cột)</option>
            <option value="4::4A">4 ảnh · Bố cục 4A (Lưới 2×2)</option>
          </select>
        </div>
        <div>
          <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Ngày dự kiến đăng:</label>
          <input id="qmSpawnDate" type="date" class="brand-input" style="width:100%;" value="${today}">
        </div>
      </div>
      <div style="font-size:11.2px;color:var(--text-dim);line-height:1.45;">
        Server Xeon sẽ tự tải ảnh HD từ <code>khaihoanderma.com</code>, chuyển sang JPEG sạch metadata và tự gắn link mua hàng xuống <b>First Comment</b> (hoặc Tầng 2 Threads), sau đó mở thẳng khung soạn kèm màn hình iPhone giả lập.
      </div>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px;">
        <button type="button" class="btn-notion" onclick="closeQuickModal()">Hủy</button>
        <button type="button" id="btnConfirmSpawnProd" class="btn-notion primary" onclick="confirmSpawnSocialFromProduct('${esc(pr.id)}', '${esc(khProf.id)}')">✨ Tạo bài &amp; Mở khung soạn</button>
      </div>
    </div>
  `);
};

window.confirmSpawnSocialFromProduct = async (prodId, profileId) => {
  const chRaw = $('qmSpawnChannel')?.value || 'fb::';
  const [platform, channel_id] = chRaw.split('::');
  const presetRaw = $('qmSpawnPreset')?.value || '3::3B';
  const [maxImgStr, layout_preset] = presetRaw.split('::');
  const scheduled_date = $('qmSpawnDate')?.value || '';
  const btn = $('btnConfirmSpawnProd');
  if (btn) {
    btn.disabled = true;
    btn.textContent = '⏳ Đang kéo ảnh HD & tạo bài...';
  }
  try {
    const res = await req(`/api/operation/products/${encodeURIComponent(prodId)}/spawn-social`, {
      method: 'POST',
      body: JSON.stringify({
        profile_id: profileId,
        platform,
        channel_id,
        max_images: Number(maxImgStr || 3),
        layout_preset,
        scheduled_date,
        status: 'draft',
      }),
    });
    closeQuickModal();
    toast(`✅ Đã tạo bài #${res.post?.ref_code || ''} kèm ${res.attached_images_count} ảnh HD sạch metadata!`);
    await loadData();
    if (res.post?.id && typeof openSidePeek === 'function') {
      openSidePeek(res.post.id);
    }
  } catch (e) {
    toast('❌ ' + e.message);
    if (btn) {
      btn.disabled = false;
      btn.textContent = '✨ Tạo bài & Mở khung soạn';
    }
  }
};

// --- Operation Actions ---
window.updateOpsPostStatus = async (postId, newStatus) => {
  try {
    await req(`/api/operation/posts/${postId}`, { method: 'PATCH', body: JSON.stringify({ ops_status: newStatus }) });
    toast('✅ Đã cập nhật tiến độ Vận hành!');
    _OPS_CACHE_TS = 0;
    renderOperationHubView();
  } catch (e) { toast(e.message); }
};

window.removeOpsHandoff = async postId => {
  if (!confirm('Gỡ bài viết này khỏi danh sách Vận hành? (Bài gốc bên Content Hub vẫn giữ nguyên)')) return;
  try {
    await req(`/api/operation/posts/${postId}`, { method: 'PATCH', body: JSON.stringify({ ops_handoff: '', ops_status: '' }) });
    toast('Đã gỡ khỏi Operation Hub');
    _OPS_CACHE_TS = 0;
    renderOperationHubView();
  } catch (e) { toast(e.message); }
};

window.copyOpsPostCaption = async postId => {
  const p = (OPS_CACHE.handoff_posts || []).find(x => x.id === postId);
  if (!p) return;
  const txt = `${p.title ? p.title + '\n\n' : ''}${p.caption || ''}${p.post_url ? '\n\nLink: ' + p.post_url : ''}`.trim();
  try {
    await navigator.clipboard.writeText(txt);
    toast('📋 Đã copy tiêu đề + caption bài viết!');
  } catch (e) { toast(e.message); }
};

window.openOpsPostNotesModal = postId => {
  const p = (OPS_CACHE.handoff_posts || []).find(x => x.id === postId);
  if (!p) return;
  openQuickModal('⚡ Kịch Bản Seeding & Ghi Chú Chạy Ads', `
    <div style="font-size:12.5px;font-weight:600;color:var(--text);">${esc(p.title || 'Bài viết')}</div>
    <div>
      <label style="font-size:11px;color:var(--text-dim);">Link bài đã đăng (FB / TikTok / IG)</label>
      <input id="qmOpsPostUrl" class="brand-input" style="width:100%;margin-top:4px;" value="${esc(p.post_url || '')}" placeholder="https://facebook.com/...">
    </div>
    <div>
      <label style="font-size:11px;color:var(--text-dim);">Kịch bản bình luận Seeding (MetaUltra) / Ngân sách / Lưu ý Ads</label>
      <textarea id="qmOpsNotes" class="notion-textarea-canvas" style="min-height:130px;margin-top:4px;" placeholder="[TK 1] Giá gói này bao nhiêu vậy shop?&#10;[TK 2] Da nhạy cảm dùng được không ạ?">${esc(p.ops_notes || '')}</textarea>
    </div>
    <div style="display:flex;justify-content:flex-end;gap:8px;">
      <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
      <button class="btn-notion primary" onclick="saveOpsPostNotes('${p.id}')">Lưu ghi chú</button>
    </div>
  `);
};

window.saveOpsPostNotes = async postId => {
  try {
    await req(`/api/operation/posts/${postId}`, {
      method: 'PATCH',
      body: JSON.stringify({
        post_url: ($('qmOpsPostUrl')?.value || '').trim(),
        ops_notes: $('qmOpsNotes')?.value || '',
      }),
    });
    closeQuickModal();
    toast('✅ Đã lưu kịch bản / ghi chú Vận hành!');
    _OPS_CACHE_TS = 0;
    renderOperationHubView();
  } catch (e) { toast(e.message); }
};

window.openPickContentForOpsModal = () => {
  const pickable = OPS_CACHE.pickable_posts || [];
  openQuickModal('🔗 Kéo Bài Từ Content Hub Sang Vận Hành', `
    <div style="font-size:12px;color:var(--text-muted);">Chọn bài đã duyệt / đã đăng từ Content Hub để ánh xạ sang cho Dev/Ads:</div>
    <select id="qmPickPostId" class="filter-select" style="width:100%;">
      ${pickable.map(p => `<option value="${p.id}">[${(p.platform || '').toUpperCase()}] ${esc(p.title || (p.caption || '').slice(0, 45) || p.id)}</option>`).join('') || '<option value="">Không có bài Approved/Posted nào chưa đẩy</option>'}
    </select>
    <select id="qmPickOpsType" class="filter-select" style="width:100%;">
      <option value="ads">📣 Đẩy chạy Ads</option>
      <option value="traffic">🚀 Giao việc bơm Traffic</option>
      <option value="seeding">💬 Giao việc Seeding bình luận</option>
      <option value="ads_seeding">🔥 Chạy Ads + Seeding</option>
    </select>
    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px;">
      <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
      <button class="btn-notion primary" onclick="confirmPickContentForOps()">Đẩy sang Vận hành</button>
    </div>
  `);
};

window.confirmPickContentForOps = async () => {
  const pid = $('qmPickPostId')?.value;
  if (!pid) return toast('Chưa có bài viết nào để chọn');
  const ops_handoff = $('qmPickOpsType')?.value || 'ads';
  try {
    await req(`/api/operation/posts/${pid}`, {
      method: 'PATCH',
      body: JSON.stringify({ ops_handoff, ops_status: 'pending' }),
    });
    closeQuickModal();
    toast('✅ Đã ánh xạ bài sang Khu Vận Hành!');
    _OPS_CACHE_TS = 0;
    renderOperationHubView();
  } catch (e) { toast(e.message); }
};

window.openOpsProductModal = prodId => {
  const pr = prodId ? (OPS_CACHE.products || []).find(x => x.id === prodId) : null;
  openQuickModal(pr ? '📦 Cập Nhật Sản Phẩm Bàn Giao' : '📦 Thêm Sản Phẩm Cần Lên Web / Shopee', `
    <input id="qmProdId" type="hidden" value="${esc(pr?.id || '')}">
    <input id="qmProdName" class="brand-input" placeholder="Tên sản phẩm (vd: Acnecrush NT Gel 20g)" value="${esc(pr?.name || '')}">
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <select id="qmProdChannel" class="filter-select" style="width:100%;">
        ${Object.entries(OPS_CHANNEL_META).map(([k, m]) => `<option value="${k}" ${(pr?.channel || 'web_derma') === k ? 'selected' : ''}>${m.label}</option>`).join('')}
      </select>
      <select id="qmProdStatus" class="filter-select" style="width:100%;">
        ${Object.entries(OPS_PROD_STATUS_META).map(([k, m]) => `<option value="${k}" ${(pr?.status || 'waiting_it') === k ? 'selected' : ''}>${m.label}</option>`).join('')}
      </select>
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <input id="qmProdSku" class="brand-input" placeholder="Giá / SKU (vd: 185.000đ)" value="${esc(pr?.sku_or_price || '')}">
      <input id="qmProdAssignee" class="brand-input" placeholder="Người nhận IT/Content" value="${esc(pr?.assignee || '')}">
    </div>
    <input id="qmProdHook" class="brand-input" placeholder="Hook / Insight / Từ khóa chính" value="${esc(pr?.insight_hook || '')}">
    <textarea id="qmProdBody" class="notion-textarea-canvas" style="min-height:110px;" placeholder="Nội dung mô tả sản phẩm chuẩn SEO / Shopee để IT copy dán lên sàn...">${esc(pr?.content_body || '')}</textarea>
    <input id="qmProdMedia" class="brand-input" placeholder="Link Drive bộ ảnh / thư mục Eagle" value="${esc(pr?.media_link || '')}">
    <input id="qmProdLive" class="brand-input" placeholder="Link sản phẩm sau khi IT đăng xong (https://...)" value="${esc(pr?.live_url || '')}">
    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px;">
      <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
      <button class="btn-notion primary" onclick="saveOpsProductModal()">💾 Lưu sản phẩm</button>
    </div>
  `);
};

window.saveOpsProductModal = async () => {
  const id = $('qmProdId')?.value || '';
  const body = {
    id,
    name: ($('qmProdName')?.value || '').trim(),
    channel: $('qmProdChannel')?.value || 'web_derma',
    status: $('qmProdStatus')?.value || 'waiting_it',
    sku_or_price: ($('qmProdSku')?.value || '').trim(),
    assignee: ($('qmProdAssignee')?.value || '').trim(),
    insight_hook: ($('qmProdHook')?.value || '').trim(),
    content_body: $('qmProdBody')?.value || '',
    media_link: ($('qmProdMedia')?.value || '').trim(),
    live_url: ($('qmProdLive')?.value || '').trim(),
  };
  if (!body.name) return toast('Vui lòng nhập tên sản phẩm');
  try {
    await req(id ? `/api/operation/products/${id}` : '/api/operation/products', {
      method: id ? 'PATCH' : 'POST',
      body: JSON.stringify(body),
    });
    closeQuickModal();
    toast('✅ Đã lưu bàn giao sản phẩm!');
    _OPS_CACHE_TS = 0;
    renderOperationHubView();
  } catch (e) { toast(e.message); }
};

window.quickUpdateOpsProductStatus = async (prodId, newStatus) => {
  const pr = (OPS_CACHE.products || []).find(x => x.id === prodId);
  if (!pr) return;
  try {
    await req(`/api/operation/products/${prodId}`, {
      method: 'PATCH',
      body: JSON.stringify({ ...pr, status: newStatus }),
    });
    toast('✅ Đã cập nhật trạng thái sản phẩm!');
    _OPS_CACHE_TS = 0;
    renderOperationHubView();
  } catch (e) { toast(e.message); }
};

window.copyOpsProductContent = async prodId => {
  const pr = (OPS_CACHE.products || []).find(x => x.id === prodId);
  if (!pr) return;
  const txt = `${pr.name}${pr.sku_or_price ? ' (' + pr.sku_or_price + ')' : ''}\n${pr.insight_hook ? 'Hook: ' + pr.insight_hook + '\n' : ''}\n${pr.content_body || ''}`.trim();
  try {
    await navigator.clipboard.writeText(txt);
    toast('📋 Đã copy trọn bộ nội dung sản phẩm!');
  } catch (e) { toast(e.message); }
};

window.deleteOpsProductItem = async (prodId, name) => {
  if (!confirm(`Xóa sản phẩm "${name}" khỏi danh sách bàn giao?`)) return;
  try {
    await req(`/api/operation/products/${prodId}`, { method: 'DELETE' });
    toast('Đã xóa sản phẩm');
    _OPS_CACHE_TS = 0;
    renderOperationHubView();
  } catch (e) { toast(e.message); }
};

// =================================================================
// TRAFFIC TIKTOK · SEEDING · GOOGLE ADS (MIGRATED FROM NOTION)
// =================================================================
const OPS_CAMP_KIND_META = {
  seeding: { label: '💬 Seeding BL', cls: 'pillar-lifestyle' },
  traffic_tiktok: { label: '🚀 Traffic TikTok', cls: 'tiktok' },
  tiktok_ops: { label: '🎬 Công việc TikTok', cls: 'tiktok' },
  google_ads: { label: '📣 Camp Google Ads', cls: 'pillar-promo' },
  google_ads_report: { label: '📊 Báo cáo Google Ads', cls: 'fb' },
  research: { label: '🔍 Chủ đề Research', cls: 'pillar-knowledge' },
};

function _buildOpsCampaignsRowsHtml(list) {
  const fmtVnd = v => Number(v || 0) ? Number(v).toLocaleString('vi-VN') + 'đ' : '—';
  if (!list.length) {
    return `<tr><td colspan="6" style="text-align:center;padding:30px;color:var(--text-muted);">Chưa có dữ liệu Traffic / Seeding / Google Ads nào khớp bộ lọc.</td></tr>`;
  }
  const sliced = list.slice(0, OPS_CAMP_PAGE_LIMIT);
  const rowsHtml = sliced.map(c => {
    const km = OPS_CAMP_KIND_META[c.kind] || { label: c.kind, cls: '' };
    let metricHtml = '—';
    if (c.kind === 'seeding') {
      metricHtml = `<span style="font-weight:600;color:#34d399;">${c.done_count || 0} / ${c.target_count || 0} cmt</span>`;
    } else if (c.kind === 'google_ads') {
      metricHtml = `<span style="color:#fbbf24;font-weight:600;">NS: ${fmtVnd(c.budget)}/ngày</span>`;
    } else if (c.kind === 'google_ads_report') {
      metricHtml = `<div style="font-size:11px;line-height:1.4;">NS: <b>${fmtVnd(c.budget)}</b> · Click: <b>${c.clicks || 0}</b> · Imp: <b>${c.impressions || 0}</b><br>Chi phí: <b style="color:#fca5a5;">${fmtVnd(c.cost)}</b> · Conv: <b style="color:#34d399;">${c.conversions || 0}</b></div>`;
    } else if (c.applied_date) {
      metricHtml = `<span style="font-size:11.5px;color:#93c5fd;">Áp dụng: ${esc(c.applied_date.slice(0, 10))}</span>`;
    }
    return `
      <tr>
        <td>
          <div style="font-weight:600;color:var(--text);cursor:pointer;" onclick="openOpsCampaignModal('${esc(c.id)}')">${esc(c.title)}</div>
          ${c.target_url ? `<a href="${esc(c.target_url)}" target="_blank" style="font-size:10.5px;color:#60a5fa;text-decoration:none;">🔗 Mở link đích ↗</a>` : ''}
        </td>
        <td>
          <span class="pill ${km.cls}" style="font-size:10px;">${km.label}</span>
          ${c.source_channel ? `<div style="font-size:11px;color:var(--text-dim);margin-top:3px;">${esc(c.source_channel)}</div>` : ''}
        </td>
        <td><span class="pill status-approved" style="font-size:10.5px;">${esc(c.status || '—')}</span></td>
        <td>${metricHtml}</td>
        <td>
          <div style="font-size:11px;color:var(--text-muted);max-width:260px;white-space:pre-wrap;max-height:56px;overflow:hidden;">${esc(c.keywords_or_script || c.notes || '—')}</div>
        </td>
        <td style="text-align:right;">
          <div style="display:inline-flex;gap:5px;">
            <button class="btn-notion" style="padding:4px 8px;font-size:11px;" onclick="openOpsCampaignModal('${esc(c.id)}')">Sửa</button>
            <button class="btn-notion danger" style="padding:4px 7px;font-size:11px;" onclick="deleteOpsCampaignItem('${esc(c.id)}')">✕</button>
          </div>
        </td>
      </tr>
    `;
  }).join('');
  const moreRow = list.length > OPS_CAMP_PAGE_LIMIT ? `
    <tr>
      <td colspan="6" style="text-align:center;padding:12px;">
        <button type="button" class="btn-notion" onclick="OPS_CAMP_PAGE_LIMIT+=100;refreshOpsCampaignsTableInPlace();">
          Xem thêm ${list.length - OPS_CAMP_PAGE_LIMIT} chiến dịch còn lại ↓
        </button>
      </td>
    </tr>
  ` : '';
  return rowsHtml + moreRow;
}

function _filterOpsCampaignsList() {
  let list = OPS_CACHE.campaigns || [];
  if (OPS_CAMP_KIND !== 'all') list = list.filter(x => x.kind === OPS_CAMP_KIND);
  const q = (OPS_CAMP_Q || '').trim().toLowerCase();
  if (q) list = list.filter(x => (`${x.title} ${x.source_channel} ${x.keywords_or_script} ${x.notes} ${x.status}`).toLowerCase().includes(q));
  return list;
}

window.refreshOpsCampaignsTableInPlace = () => {
  const list = _filterOpsCampaignsList();
  const tbody = $('opsCampaignsRowsMount');
  if (tbody) tbody.innerHTML = _buildOpsCampaignsRowsHtml(list);
};

function buildOpsCampaignsHtml() {
  const allList = OPS_CACHE.campaigns || [];
  const cntSeeding = allList.filter(x => x.kind === 'seeding').length;
  const cntTraffic = allList.filter(x => x.kind === 'traffic_tiktok').length;
  const cntGads = allList.filter(x => x.kind === 'google_ads').length;
  const cntGrep = allList.filter(x => x.kind === 'google_ads_report').length;
  const list = _filterOpsCampaignsList();

  return `
    <div style="display:flex;flex-direction:column;gap:12px;">
      <div class="home-kpi-grid">
        <div class="home-kpi-card clickable" onclick="OPS_CAMP_KIND='seeding';OPS_CAMP_PAGE_LIMIT=80;renderOperationHubView(true);">
          <div class="kpi-top"><span>SEEDING BÌNH LUẬN</span><i data-lucide="message-square" style="color:#34d399;"></i></div>
          <div class="kpi-val" style="color:#34d399;">${cntSeeding}</div>
          <div class="kpi-sub">Quản lý Seeding TikTok / FB</div>
        </div>
        <div class="home-kpi-card clickable" onclick="OPS_CAMP_KIND='traffic_tiktok';OPS_CAMP_PAGE_LIMIT=80;renderOperationHubView(true);">
          <div class="kpi-top"><span>BƠM TRAFFIC TIKTOK</span><i data-lucide="trending-up" style="color:#f472b6;"></i></div>
          <div class="kpi-val" style="color:#f472b6;">${cntTraffic}</div>
          <div class="kpi-sub">Lịch từ khóa &amp; kênh mục tiêu</div>
        </div>
        <div class="home-kpi-card clickable" onclick="OPS_CAMP_KIND='google_ads';OPS_CAMP_PAGE_LIMIT=80;renderOperationHubView(true);">
          <div class="kpi-top"><span>CAMP GOOGLE ADS</span><i data-lucide="megaphone" style="color:#fbbf24;"></i></div>
          <div class="kpi-val" style="color:#fbbf24;">${cntGads}</div>
          <div class="kpi-sub">Danh sách SP đang chạy Google Ads</div>
        </div>
        <div class="home-kpi-card clickable" onclick="OPS_CAMP_KIND='google_ads_report';OPS_CAMP_PAGE_LIMIT=80;renderOperationHubView(true);">
          <div class="kpi-top"><span>BÁO CÁO GOOGLE ADS</span><i data-lucide="bar-chart-3" style="color:#60a5fa;"></i></div>
          <div class="kpi-val" style="color:#60a5fa;">${cntGrep}</div>
          <div class="kpi-sub">Click · Hiển thị · CPC · Chuyển đổi</div>
        </div>
      </div>

      <div class="filter-bar">
        <input class="filter-select" style="min-width:230px;" placeholder="🔍 Tìm chiến dịch, từ khóa, bài seeding..." value="${esc(OPS_CAMP_Q)}" oninput="OPS_CAMP_Q=this.value;OPS_CAMP_PAGE_LIMIT=80;refreshOpsCampaignsTableInPlace();">
        <div class="filter-controls" style="display:flex;gap:6px;flex-wrap:wrap;">
          <select class="filter-select" onchange="OPS_CAMP_KIND=this.value;OPS_CAMP_PAGE_LIMIT=80;renderOperationHubView(true);">
            <option value="all" ${OPS_CAMP_KIND === 'all' ? 'selected' : ''}>Tất cả (${allList.length})</option>
            <option value="seeding" ${OPS_CAMP_KIND === 'seeding' ? 'selected' : ''}>💬 Seeding BL (${cntSeeding})</option>
            <option value="traffic_tiktok" ${OPS_CAMP_KIND === 'traffic_tiktok' ? 'selected' : ''}>🚀 Traffic TikTok (${cntTraffic})</option>
            <option value="tiktok_ops" ${OPS_CAMP_KIND === 'tiktok_ops' ? 'selected' : ''}>🎬 Công việc TikTok (${allList.filter(x => x.kind === 'tiktok_ops').length})</option>
            <option value="google_ads" ${OPS_CAMP_KIND === 'google_ads' ? 'selected' : ''}>📣 Camp Google Ads (${cntGads})</option>
            <option value="google_ads_report" ${OPS_CAMP_KIND === 'google_ads_report' ? 'selected' : ''}>📊 Báo cáo Google Ads (${cntGrep})</option>
            <option value="research" ${OPS_CAMP_KIND === 'research' ? 'selected' : ''}>🔍 Chủ đề Research (${allList.filter(x => x.kind === 'research').length})</option>
          </select>
          <button class="btn-notion" onclick="openFullOpsNotionImportModal()" title="Đồng bộ lại toàn bộ dữ liệu Operation từ Notion gốc"><i data-lucide="download-cloud"></i> Đồng bộ Notion</button>
          <button class="btn-notion primary" onclick="openOpsCampaignModal('')"><i data-lucide="plus"></i> Thêm mục mới</button>
        </div>
      </div>

      <div class="notion-table-wrap">
        <table class="notion-table">
          <thead>
            <tr>
              <th>Tên chiến dịch / Bài viết</th>
              <th>Phân loại &amp; Kênh</th>
              <th>Trạng thái</th>
              <th>Chỉ số / Ngân sách / Tiến độ</th>
              <th>Từ khóa / Ghi chú</th>
              <th style="text-align:right;">Thao tác</th>
            </tr>
          </thead>
          <tbody id="opsCampaignsRowsMount">
            ${_buildOpsCampaignsRowsHtml(list)}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

window.openOpsCampaignModal = cid => {
  const c = cid ? (OPS_CACHE.campaigns || []).find(x => x.id === cid) : null;
  openQuickModal(c ? '✏️ Cập Nhật Chiến Dịch / Seeding' : '➕ Thêm Mục Traffic · Seeding · Google Ads', `
    <input id="qmCampId" type="hidden" value="${esc(c?.id || '')}">
    <input id="qmCampTitle" class="brand-input" placeholder="Tên chiến dịch / lịch / bài seeding" value="${esc(c?.title || '')}">
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <select id="qmCampKind" class="filter-select" style="width:100%;">
        ${Object.entries(OPS_CAMP_KIND_META).map(([k, m]) => `<option value="${k}" ${(c?.kind || (OPS_CAMP_KIND !== 'all' ? OPS_CAMP_KIND : 'seeding')) === k ? 'selected' : ''}>${m.label}</option>`).join('')}
      </select>
      <input id="qmCampSrc" class="brand-input" placeholder="Nguồn / Kênh (TikTok, Khải Hoàn Pharma...)" value="${esc(c?.source_channel || '')}">
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <input id="qmCampStatus" class="brand-input" placeholder="Trạng thái (Đang chạy, Hoàn thành...)" value="${esc(c?.status || 'Đang chạy')}">
      <input id="qmCampBudget" type="number" class="brand-input" placeholder="Ngân sách ngày (VNĐ)" value="${esc(c?.budget || 0)}">
    </div>
    <input id="qmCampUrl" class="brand-input" placeholder="Link bài đăng / URL sản phẩm" value="${esc(c?.target_url || '')}">
    <textarea id="qmCampKw" class="notion-textarea-canvas" style="min-height:80px;" placeholder="Từ khóa mục tiêu / Kịch bản Seeding...">${esc(c?.keywords_or_script || '')}</textarea>
    <input id="qmCampNotes" class="brand-input" placeholder="Ghi chú thêm" value="${esc(c?.notes || '')}">
    <div style="display:flex;justify-content:flex-end;gap:8px;">
      <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
      <button class="btn-notion primary" onclick="saveOpsCampaignModal()">💾 Lưu</button>
    </div>
  `);
};

window.saveOpsCampaignModal = async () => {
  const id = $('qmCampId')?.value || '';
  const body = {
    id,
    title: ($('qmCampTitle')?.value || '').trim(),
    kind: $('qmCampKind')?.value || 'seeding',
    source_channel: ($('qmCampSrc')?.value || '').trim(),
    status: ($('qmCampStatus')?.value || '').trim(),
    budget: Number($('qmCampBudget')?.value || 0),
    target_url: ($('qmCampUrl')?.value || '').trim(),
    keywords_or_script: $('qmCampKw')?.value || '',
    notes: ($('qmCampNotes')?.value || '').trim(),
  };
  if (!body.title) return toast('Nhập tiêu đề!');
  try {
    await req(id ? `/api/operation/campaigns/${id}` : '/api/operation/campaigns', {
      method: id ? 'PATCH' : 'POST',
      body: JSON.stringify(body),
    });
    closeQuickModal();
    toast('✅ Đã lưu!');
    _OPS_CACHE_TS = 0;
    renderOperationHubView();
  } catch (e) { toast(e.message); }
};

window.deleteOpsCampaignItem = async cid => {
  if (!confirm('Xóa mục này khỏi Operation Hub?')) return;
  try {
    await req(`/api/operation/campaigns/${cid}`, { method: 'DELETE' });
    toast('Đã xóa');
    _OPS_CACHE_TS = 0;
    renderOperationHubView();
  } catch (e) { toast(e.message); }
};

window.openFullOpsNotionImportModal = () => {
  openQuickModal('📥 Đồng Bộ Toàn Bộ Operation Từ Notion Gốc', `
    <div style="font-size:12px;color:var(--text-muted);">
      Dán <strong>Notion Integration Token</strong> (<code>ntn_...</code>) để kéo &amp; cập nhật toàn bộ 17 bảng Operation (Shopee Hub, Web Derma/Pharma, Meta Ads, Google Ads, Traffic TikTok, Seeding, Research) về Content Hub:
    </div>
    <input id="qmFullOpsTok" type="password" class="brand-input" placeholder="ntn_...">
    <div id="qmFullOpsMsg" style="font-size:11.5px;color:#93c5fd;"></div>
    <div style="display:flex;justify-content:flex-end;gap:8px;">
      <button class="btn-notion" onclick="closeQuickModal()">Đóng</button>
      <button class="btn-notion primary" id="qmFullOpsBtn" onclick="runFullOpsNotionImport()">⚡ Đồng bộ ngay</button>
    </div>
  `);
};

window.runFullOpsNotionImport = async () => {
  const token = ($('qmFullOpsTok')?.value || '').trim();
  if (!token) return toast('Nhập Notion Token!');
  if ($('qmFullOpsBtn')) $('qmFullOpsBtn').disabled = true;
  if ($('qmFullOpsMsg')) $('qmFullOpsMsg').textContent = '⏳ Đang đồng bộ 17 database Operation từ Notion...';
  try {
    const res = await req('/api/operation/import-notion', {
      method: 'POST',
      body: JSON.stringify({ notion_token: token }),
    });
    const sp = res.shopee || {};
    const msg = `✅ Xong! Shopee (${sp.products||0} SP gốc, ${sp.insights||0} Insight, ${sp.returns||0} Hoàn, ${sp.inventory||0} Kho) · Web (${(res.web_derma||0)+(res.web_pharma||0)}) · Meta Ads (${res.meta_ads_board||0}) · GAds (${(res.google_ads||0)+(res.google_ads_report||0)}) · TikTok (${(res.traffic_tiktok||0)+(res.tiktok_ops||0)}) · Seeding (${res.seeding||0})`;
    toast('✅ Đã đồng bộ xong toàn bộ Operation!');
    if ($('qmFullOpsMsg')) $('qmFullOpsMsg').textContent = msg;
    ADS_BOARD_CACHE = null;
    _OPS_CACHE_TS = 0;
    renderOperationHubView();
  } catch (e) {
    if ($('qmFullOpsMsg')) $('qmFullOpsMsg').textContent = '❌ ' + e.message;
    toast(e.message);
  } finally {
    if ($('qmFullOpsBtn')) $('qmFullOpsBtn').disabled = false;
  }
};
