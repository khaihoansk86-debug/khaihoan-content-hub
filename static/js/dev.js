// =================================================================
// MODULE 2: IT & DEVOPS COMMAND CENTER v17.5
// - Project Executive Summaries + Accompanying Repos inline ("Tóm tắt các dự án & repo đi kèm")
// - Database Topology & Machine Observation ("Quan sát Database ở máy nào")
// - Live Server & Container Health Telemetry ("Tình trạng Server CPU/RAM/Disk/Ports")
// - Step-by-Step IT Task Runbook & Project Update Pipeline
// =================================================================

let DEV_MAIN_TAB = 'tasks'; // 'tasks' | 'updates' | 'repos' | 'infra'
let DEV_VIEW_MODE = 'runbook'; // 'runbook' | 'kanban' | 'table'
let DEV_FILTER_MODULE = '';
let DEV_FILTER_TYPE = '';
let DEV_FILTER_REPO = '';
let DEV_FILTER_ASSIGNEE = 'all';
let DEV_FILTER_SEARCH = '';
let DEV_SHOW_DONE_RUNBOOK = false;

let DEV_REPO_FILTER_GROUP = '';
let DEV_REPO_FILTER_ACCOUNT = '';
let DEV_REPO_FILTER_STATE = '';
let DEV_REPO_SEARCH = '';

let DEV_UPDATE_FILTER_STATUS = '';
let DEV_UPDATE_FILTER_GROUP = '';

let DEV_DB_FILTER_MACHINE = '';
let DEV_OV_PROJECT_SEARCH = '';

let IT_DEV_OWNER_FILTER = 'all'; // 'all' | 'mine' | 'open_comments' | 'unassigned' | '<owner_name>'
let IT_ROOT_FILTER = ''; // '' or root project id e.g. 'prj_ops_hub_root'
let IT_CATALOGUE_VIEW = 'cards'; // 'cards' | 'table'
let IT_COLLAPSED_ROOTS = new Set(['__init_collapse_all__']);
let IT_ACTIVE_PROJECT_ID = '';
let IT_CMT_DRAFT_KIND = 'task';
let IT_SHOW_DONE_COMMENTS = false;
let IT_TREE_CMT_TARGET = '';
let IT_TREE_CMT_KIND = 'task';

let DRAGGED_DEV_ID = null;

let DEV_GIT_CACHE = {
  projects: [],
  comments: [],
  dev_roster: [],
  databases: [],
  servers: [],
  connections: [],
  repos: [],
  tasks: [],
  updates: [],
  summary: {},
};

let DEV_PEEK_CHECKLIST = [];
let UPD_PEEK_STEPS = [];

const DEV_STATUS_COLS = [
  { key: 'backlog', label: 'Backlog (Chờ nhận)', short: 'Backlog', icon: 'inbox', color: '#94a3b8' },
  { key: 'in_progress', label: 'Đang thực hiện', short: 'Đang làm', icon: 'play-circle', color: '#38bdf8' },
  { key: 'testing', label: 'Testing / Nghiệm thu', short: 'Testing / QA', icon: 'flask-conical', color: '#fbbf24' },
  { key: 'done', label: 'Hoàn thành', short: 'Hoàn thành', icon: 'check-circle-2', color: '#34d399' },
];

const DEV_TYPE_LABELS = {
  feature: 'Feature',
  update: 'Update Dự án',
  bug: 'Bug',
  hotfix: 'Hotfix Khẩn',
  automation: 'Automation',
  infra: 'Infra / Server',
};

const UPD_STATUS_META = {
  planned: { label: 'Chờ Update', color: '#fcd34d', bg: 'rgba(245,158,11,0.14)', border: 'rgba(245,158,11,0.34)' },
  deploying: { label: 'Đang Deploy', color: '#38bdf8', bg: 'rgba(56,189,248,0.14)', border: 'rgba(56,189,248,0.34)' },
  verifying: { label: 'Đang Kiểm tra Live', color: '#60a5fa', bg: 'rgba(96,165,250,0.14)', border: 'rgba(96,165,250,0.34)' },
  deployed: { label: 'Đã lên Live', color: '#34d399', bg: 'rgba(16,185,129,0.14)', border: 'rgba(16,185,129,0.34)' },
  rolled_back: { label: 'Đã Rollback', color: '#f87171', bg: 'rgba(239,68,68,0.14)', border: 'rgba(239,68,68,0.34)' },
};

const UPD_TYPE_LABELS = {
  release: 'Release',
  hotfix: 'Hotfix',
  db_migration: 'DB Migration',
  config_env: 'Config / .env',
  sync_pull: 'Git Pull',
};

const ENV_LABELS = {
  xeon: 'Xeon Server (:8896)',
  production: 'Production Live',
  web_hosting: 'Web Hosting',
  extension: 'Chrome Extension NV',
  staging: 'Staging / Test',
  local: 'Máy trạm Local',
};

const CHECKLIST_PRESETS = {
  feature: [
    'Đọc đặc tả & kiểm tra nhánh code hiện tại (git status / git pull)',
    'Tạo nhánh làm việc & code logic Backend + Frontend',
    'Chạy test kiểm tra luồng chính & edge-case tại local',
    'Commit, push lên Git & tạo đợt Update hoặc bàn giao QA',
  ],
  bug: [
    'Tái hiện lỗi & khoanh vùng log / file gây lỗi',
    'Viết bản vá tối giản, không làm gãy luồng cũ',
    'Test xác nhận lỗi đã hết & không phát sinh lỗi phụ',
    'Push commit fix & ghi chú nguyên nhân vào Báo cáo bàn giao',
  ],
  update: [
    'Kiểm tra git status & backup cấu hình .env / database trên Server đích',
    'Kéo code mới nhất từ nhánh chính (git pull origin main)',
    'Chạy migration / cài đặt thư viện & restart dịch vụ / Docker container',
    'Ping Health URL & mở giao diện Live nghiệm thu thực tế',
  ],
};

// -----------------------------------------------------------------
// DATA LOADING & ZERO-DELAY HYDRATION FROM STATE
// -----------------------------------------------------------------
window.copyRawText = async (txt, msg = 'Đã copy vào bộ nhớ tạm!') => {
  const clean = String(txt || '').trim();
  if (!clean) return toast('Không có nội dung để copy');
  try {
    await navigator.clipboard.writeText(clean);
    toast(msg);
  } catch (e) {
    toast(e.message || 'Không thể copy');
  }
};

function _hydrateCacheFromStateFallback() {
  if (!DEV_GIT_CACHE.repos.length && Array.isArray(STATE.dev_repos) && STATE.dev_repos.length) {
    DEV_GIT_CACHE.repos = STATE.dev_repos;
  }
  if (!DEV_GIT_CACHE.projects.length && Array.isArray(STATE.dev_projects) && STATE.dev_projects.length) {
    DEV_GIT_CACHE.projects = STATE.dev_projects;
  }
  if (!DEV_GIT_CACHE.comments.length && Array.isArray(STATE.dev_comments) && STATE.dev_comments.length) {
    DEV_GIT_CACHE.comments = STATE.dev_comments;
  }
  if (!DEV_GIT_CACHE.dev_roster.length && Array.isArray(STATE.dev_roster) && STATE.dev_roster.length) {
    DEV_GIT_CACHE.dev_roster = STATE.dev_roster;
  }
  if (!DEV_GIT_CACHE.databases.length && Array.isArray(STATE.dev_databases) && STATE.dev_databases.length) {
    DEV_GIT_CACHE.databases = STATE.dev_databases;
  }
  if (!DEV_GIT_CACHE.servers.length && Array.isArray(STATE.dev_servers) && STATE.dev_servers.length) {
    DEV_GIT_CACHE.servers = STATE.dev_servers;
  }
  if (!DEV_GIT_CACHE.connections.length && Array.isArray(STATE.dev_connections) && STATE.dev_connections.length) {
    DEV_GIT_CACHE.connections = STATE.dev_connections;
  }
  if (!DEV_GIT_CACHE.updates.length && Array.isArray(STATE.dev_updates) && STATE.dev_updates.length) {
    DEV_GIT_CACHE.updates = STATE.dev_updates;
  }
  if (!DEV_GIT_CACHE.tasks.length && Array.isArray(STATE.dev_tasks) && STATE.dev_tasks.length) {
    DEV_GIT_CACHE.tasks = STATE.dev_tasks;
  }
}

function _syncDevCacheIntoGlobalState(data) {
  if (!data || typeof data !== 'object') return;
  ['projects', 'comments', 'dev_roster', 'databases', 'servers', 'connections', 'repos', 'tasks', 'updates'].forEach(k => {
    if (Array.isArray(data[k])) {
      DEV_GIT_CACHE[k] = data[k];
      if (k === 'dev_roster') STATE.dev_roster = data[k];
      else STATE[`dev_${k}`] = data[k];
    }
  });
  if (data.summary) {
    DEV_GIT_CACHE.summary = data.summary;
    STATE.dev_summary = data.summary;
  }
  if ($('countDevComments')) {
    const openCmts = (DEV_GIT_CACHE.comments || []).filter(c => c.status !== 'done').length;
    $('countDevComments').textContent = String(openCmts);
  }
  if (typeof renderSidebar === 'function') renderSidebar();
}

async function loadDevGitData(forceApi = false) {
  _hydrateCacheFromStateFallback();
  if (!forceApi && DEV_GIT_CACHE.repos.length && DEV_GIT_CACHE.databases.length && DEV_GIT_CACHE.servers.length) {
    return DEV_GIT_CACHE;
  }
  try {
    const ov = await req('/api/dev/overview');
    _syncDevCacheIntoGlobalState(ov);
  } catch (_) {
    _hydrateCacheFromStateFallback();
  }
  return DEV_GIT_CACHE;
}

async function refreshCurrentItSurface(forceApi = true) {
  await loadDevGitData(forceApi);
  if (CURRENT_PAGE === 'it_home') {
    await renderDevOverviewDashboard(false);
  } else if (CURRENT_PAGE === 'dev') {
    await renderDevHubView(false);
  }
  if (IT_ACTIVE_PROJECT_ID && $('devProjectPeekPanel')?.classList.contains('open')) {
    renderItProjectDrawerBody();
  }
}

window.probeInfraLiveNow = async () => {
  toast('Đang quét trực tiếp CPU/RAM/Disk, 14 cổng dịch vụ Server Xeon & toàn bộ Database...');
  try {
    const ov = await req('/api/dev/infra/probe', { method: 'POST', body: '{}' });
    _syncDevCacheIntoGlobalState(ov);
    const dbOn = (ov.databases || []).filter(d => d.status === 'online').length;
    toast(`Đã cập nhật Live: ${dbOn}/${(ov.databases || []).length} Database ONLINE · ${(ov.repos || []).length} Repo`);
    if (CURRENT_PAGE === 'it_home') await renderDevOverviewDashboard(false);
    else if (CURRENT_PAGE === 'dev') await renderDevHubView(false);
  } catch (e) {
    toast('Lỗi quét hạ tầng: ' + e.message);
  }
};

function _fmtShortDate(iso) {
  if (!iso) return '';
  const s = String(iso).replace('T', ' ');
  return s.length >= 16 ? s.slice(0, 16) : s.slice(0, 10);
}

function _renderStatusBadge(st, latencyMs = 0) {
  const s = String(st || 'unknown').toLowerCase();
  if (s === 'online') {
    return `<span class="it-health-pill online"><span class="it-health-dot"></span>ONLINE${latencyMs ? ` · ${latencyMs}ms` : ''}</span>`;
  }
  if (s === 'degraded') {
    return `<span class="it-health-pill degraded"><span class="it-health-dot"></span>CẢNH BÁO${latencyMs ? ` · ${latencyMs}ms` : ''}</span>`;
  }
  if (s === 'offline') {
    return `<span class="it-health-pill offline"><span class="it-health-dot"></span>OFFLINE</span>`;
  }
  if (s === 'standby') {
    return `<span class="it-health-pill unknown" style="color:#93c5fd;border-color:rgba(96,165,250,0.3);background:rgba(59,130,246,0.1);"><span class="it-health-dot"></span>LOCAL / STANDBY</span>`;
  }
  return `<span class="it-health-pill unknown"><span class="it-health-dot"></span>CHƯA QUÉT</span>`;
}

function _renderHealthPill(repo) {
  const st = (repo?.health_status || '').toLowerCase();
  if (st) return _renderStatusBadge(st, repo.health_latency_ms || 0);
  if (repo?.health_url || (repo?.deploy_url || '').startsWith('http')) {
    return `<span class="it-health-pill unknown"><span class="it-health-dot"></span>Chưa ping</span>`;
  }
  return '';
}

function _machineBadgeClass(machineName) {
  const m = String(machineName || '').toLowerCase();
  if (m.includes('xeon') || m.includes('192.168.1.140')) return 'xeon';
  if (m.includes('cloud') || m.includes('hosting')) return 'cloud';
  return 'dev';
}

function _buildCommitUrl(repo, sha) {
  const cleanSha = String(sha || '').trim();
  const base = String(repo?.html_url || '').trim().replace(/\/+$/, '');
  if (!cleanSha || !base.startsWith('http')) return '';
  if ((repo?.provider || '') === 'gitlab' || base.includes('gitlab')) {
    return `${base}/-/commit/${cleanSha}`;
  }
  return `${base}/commit/${cleanSha}`;
}

function _buildTopItNavigation(activeKey, allTasks, allUpdates, allRepos, allDbs) {
  const openTasksCnt = allTasks.filter(t => t.status !== 'done').length;
  const activeUpdCnt = allUpdates.filter(u => ['planned', 'deploying', 'verifying'].includes(u.status)).length;
  const needUpdReposCnt = allRepos.filter(r => r.needs_update).length;
  const onlineDbsCnt = allDbs.filter(d => d.status === 'online').length;

  let rightActionsHtml = '';
  if (activeKey === 'infra') {
    rightActionsHtml = `
      <button type="button" class="btn-notion" onclick="probeInfraLiveNow()">
        <i data-lucide="refresh-cw"></i> Làm mới Live
      </button>
      <button type="button" class="btn-notion primary" onclick="openDevDatabaseModal('')">
        <i data-lucide="plus"></i> Thêm Database
      </button>
    `;
  } else if (activeKey === 'repos') {
    rightActionsHtml = `
      <button type="button" class="btn-notion" onclick="refreshAllReposGitNow()">
        <i data-lucide="git-commit"></i> Quét Git
      </button>
      <button type="button" class="btn-notion primary" onclick="openDevRepoModal('')">
        <i data-lucide="folder-plus"></i> Thêm Repo
      </button>
    `;
  } else if (activeKey === 'updates') {
    rightActionsHtml = `
      <button type="button" class="btn-notion primary" onclick="openProjectUpdateSidePeek('')">
        <i data-lucide="rocket"></i> Tạo Đợt Update
      </button>
    `;
  } else if (activeKey === 'tasks') {
    rightActionsHtml = `
      <button type="button" class="btn-notion primary" onclick="openDevTaskSidePeek('')">
        <i data-lucide="plus"></i> Giao Task IT
      </button>
    `;
  }

  return `
    <div class="it-toolbar">
      <div style="display:flex;align-items:center;gap:9px;flex-wrap:wrap;">
        <button type="button" class="cmd-back-pill" onclick="filterItByRootProject('')">
          <i data-lucide="arrow-left" style="width:13px;height:13px;"></i>
          <span>Catalogue Dự án IT</span>
        </button>
        <span class="bar-v-sep"></span>
        <div class="it-seg-group" style="flex-wrap:wrap;">
          <button type="button" class="it-seg-btn ${activeKey === 'infra' ? 'active' : ''}" onclick="selectItNav('infra', '')">
            <i data-lucide="database"></i>
            <span>Server &amp; DB (${onlineDbsCnt}/${allDbs.length})</span>
          </button>
          <button type="button" class="it-seg-btn ${activeKey === 'repos' ? 'active' : ''}" onclick="selectItNav('repos', '')">
            <i data-lucide="folder-git-2"></i>
            <span>Kho Git (${allRepos.length})</span>
          </button>
          <button type="button" class="it-seg-btn ${activeKey === 'updates' ? 'active' : ''}" onclick="selectItNav('updates', '')">
            <i data-lucide="rocket"></i>
            <span>Lịch Update (${activeUpdCnt}${needUpdReposCnt ? ` · ${needUpdReposCnt} mới` : ''})</span>
          </button>
          <button type="button" class="it-seg-btn ${activeKey === 'tasks' ? 'active' : ''}" onclick="selectItNav('tasks', DEV_FILTER_MODULE)">
            <i data-lucide="list-checks"></i>
            <span>Runbook / Kanban (${openTasksCnt})</span>
          </button>
        </div>
      </div>

      <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">
        ${(typeof CURRENT_USER !== 'undefined' && CURRENT_USER?.role === 'admin') ? `
          <button type="button" class="btn-notion" style="border-color:rgba(56,189,248,0.45);background:rgba(14,165,233,0.1);color:#bae6fd;" onclick="selectWorkspaceView('rustdesk_hub')" title="Điều khiển từ xa MacBook, Mac Mini &amp; các máy trạm ngay trên trình duyệt Hub">
            <i data-lucide="cast" style="width:13px;height:13px;color:#38bdf8;"></i> Remote RustDesk
          </button>
        ` : ''}
        ${rightActionsHtml}
      </div>
    </div>
  `;
}

// -----------------------------------------------------------------
// SHARED BLOCK A: TÌNH TRẠNG SERVER & CÁC CỔNG DỊCH VỤ LIVE
// -----------------------------------------------------------------
function _buildServersStatusSectionHtml(servers) {
  if (!servers || !servers.length) return '';
  const xeon = servers.find(s => s.id === 'srv_xeon_main') || servers[0];
  const others = servers.filter(s => s.id !== xeon.id);
  const tel = xeon.telemetry || {};

  const meterColor = pct => (pct >= 88 ? '#f87171' : (pct >= 75 ? '#fbbf24' : '#10b981'));

  const xeonHtml = `
    <div class="it-server-card">
      <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:10px;flex-wrap:wrap;">
        <div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <i data-lucide="server" style="width:17px;height:17px;color:#34d399;"></i>
            <strong style="font-size:14.5px;color:var(--text);">${esc(xeon.name)}</strong>
            <code style="font-size:11.5px;color:#67e8f9;background:rgba(34,211,238,0.12);padding:2px 7px;border-radius:5px;">${esc(xeon.host_ip)}</code>
          </div>
          <div style="font-size:12px;color:var(--text-muted);margin-top:3px;line-height:1.45;">${esc(xeon.role_summary)}</div>
        </div>
        <div style="display:flex;align-items:center;gap:6px;">
          ${_renderStatusBadge(xeon.status)}
        </div>
      </div>

      <div class="it-meter-grid">
        <div class="it-meter-box">
          <div class="it-meter-label"><span>CPU (${tel.cpus || 20} CORES)</span><span>${tel.cpu_pct != null ? tel.cpu_pct + '%' : ''}</span></div>
          <div class="it-meter-val">${tel.load_1m != null ? `Load ${tel.load_1m}` : 'Ổn định'}</div>
          <div class="it-progress-track"><div class="it-progress-fill" style="width:${Math.min(100, tel.cpu_pct || 8)}%;background:${meterColor(tel.cpu_pct || 0)};"></div></div>
        </div>
        <div class="it-meter-box">
          <div class="it-meter-label"><span>RAM XEON</span><span>${tel.ram_pct != null ? tel.ram_pct + '%' : ''}</span></div>
          <div class="it-meter-val">${tel.ram_total_gb ? `${tel.ram_used_gb} / ${tel.ram_total_gb} GB` : '—'}</div>
          <div class="it-progress-track"><div class="it-progress-fill" style="width:${Math.min(100, tel.ram_pct || 0)}%;background:${meterColor(tel.ram_pct || 0)};"></div></div>
        </div>
        <div class="it-meter-box">
          <div class="it-meter-label"><span>Ổ CỨNG DATA</span><span>${tel.disk_pct != null ? tel.disk_pct + '%' : ''}</span></div>
          <div class="it-meter-val">${tel.disk_total_gb ? `${tel.disk_used_gb} / ${tel.disk_total_gb} GB` : '—'}</div>
          <div class="it-progress-track"><div class="it-progress-fill" style="width:${Math.min(100, tel.disk_pct || 0)}%;background:${meterColor(tel.disk_pct || 0)};"></div></div>
        </div>
        <div class="it-meter-box">
          <div class="it-meter-label"><span>UPTIME &amp; DỊCH VỤ</span><span>24/7</span></div>
          <div class="it-meter-val">${tel.uptime_days ? `${tel.uptime_days} ngày` : 'Online'} · ${tel.services_online || 0}/${tel.services_total || 0} cổng</div>
          <div class="it-progress-track"><div class="it-progress-fill" style="width:100%;background:#10b981;"></div></div>
        </div>
      </div>

      <div>
        <div style="font-size:11px;font-weight:700;color:var(--text-dim);margin-bottom:6px;text-transform:uppercase;letter-spacing:0.03em;">
          Trạng thái các Container &amp; Cổng Dịch vụ trên Xeon (${xeon.host_ip})
        </div>
        <div class="it-svc-pills">
          ${(xeon.services || []).map(sv => {
            const dotColor = sv.status === 'online' ? '#34d399' : (sv.status === 'offline' ? '#f87171' : '#fbbf24');
            const tag = sv.url ? 'a' : 'span';
            const hrefAttr = sv.url ? `href="${esc(sv.url)}" target="_blank"` : '';
            return `
              <${tag} ${hrefAttr} class="it-svc-pill ${sv.status === 'online' ? 'online' : (sv.status === 'offline' ? 'offline' : '')}">
                <span style="width:7px;height:7px;border-radius:50%;background:${dotColor};flex-shrink:0;"></span>
                <span>${esc(sv.name)}</span>
                <code style="font-size:10.5px;color:#93c5fd;">:${sv.port}</code>
                ${sv.latency_ms ? `<span style="font-size:10px;color:var(--text-dim);">${sv.latency_ms}ms</span>` : ''}
              </${tag}>
            `;
          }).join('')}
        </div>
      </div>

      ${xeon.notes ? `<div style="font-size:11px;color:var(--text-dim);font-family:ui-monospace,monospace;">${esc(xeon.notes)}</div>` : ''}
    </div>
  `;

  const othersHtml = `
    <div style="display:flex;flex-direction:column;gap:10px;">
      ${others.map(s => {
        const st = s.telemetry || {};
        return `
          <div class="it-server-card" style="padding:12px 14px;gap:8px;">
            <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:8px;">
              <div style="min-width:0;flex:1;">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <i data-lucide="${s.location_kind === 'cloud' ? 'cloud' : 'monitor'}" style="width:14px;height:14px;color:#60a5fa;"></i>
                  <strong style="font-size:13px;color:var(--text);">${esc(s.name)}</strong>
                  ${s.host_ip ? `<code style="font-size:10.5px;color:var(--text-muted);background:rgba(255,255,255,0.06);padding:1px 6px;border-radius:4px;">${esc(s.host_ip)}</code>` : ''}
                </div>
                <div style="font-size:11.5px;color:var(--text-muted);margin-top:3px;line-height:1.4;">${esc(s.role_summary)}</div>
              </div>
              ${_renderStatusBadge(s.status)}
            </div>
            ${(s.services && s.services.length) ? `
              <div class="it-svc-pills">
                ${s.services.map(sv => {
                  const dotColor = sv.status === 'online' ? '#34d399' : (sv.status === 'offline' ? '#f87171' : '#fbbf24');
                  return `
                    <a href="${esc(sv.url || '#')}" target="_blank" class="it-svc-pill ${sv.status === 'online' ? 'online' : ''}" style="padding:3px 8px;font-size:11px;">
                      <span style="width:6px;height:6px;border-radius:50%;background:${dotColor};"></span>
                      <span>${esc(sv.name)}</span>
                      ${sv.latency_ms ? `<span style="font-size:10px;color:var(--text-dim);">${sv.latency_ms}ms</span>` : ''}
                    </a>
                  `;
                }).join('')}
              </div>
            ` : ''}
            ${s.id === 'srv_media_fleet' ? `
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:11px;color:var(--text-dim);">
                <span>Chrome Profiles kết nối: <strong style="color:var(--text);">${st.chrome_profiles_online || 0}/${st.chrome_profiles_total || 0} Online</strong></span>
                <span>· MacInverter Eagle: <strong style="color:${st.eagle_agent_online ? '#34d399' : 'var(--text-muted)'};">${st.eagle_agent_online ? 'ONLINE' : 'Chờ kết nối'}</strong></span>
                <button type="button" class="btn-notion" style="padding:2px 7px;font-size:10.5px;margin-left:auto;" onclick="switchHubPillar('fleet')">Xem Đội máy ↗</button>
              </div>
            ` : (s.notes ? `<div style="font-size:11px;color:var(--text-dim);">${esc(s.notes)}</div>` : '')}
          </div>
        `;
      }).join('')}
    </div>
  `;

  return `
    <div class="home-panel" style="padding:15px 16px;">
      <div class="home-panel-head" style="margin-bottom:11px;flex-wrap:wrap;gap:8px;">
        <h3 class="home-panel-title" style="font-size:14.5px;">
          <i data-lucide="activity" style="width:16px;height:16px;color:#34d399;"></i>
          Tình Trạng Server, Máy Trạm &amp; Các Dịch Vụ Đang Chạy
        </h3>
        <div style="display:flex;align-items:center;gap:8px;">
          <span style="font-size:11px;color:var(--text-dim);">Quét lúc: ${esc(_fmtShortDate(xeon.checked_at))}</span>
          <button type="button" class="btn-notion" style="padding:4px 10px;font-size:11.5px;" onclick="probeInfraLiveNow()">
            <i data-lucide="refresh-cw" style="width:12px;height:12px;"></i> Làm mới Live
          </button>
        </div>
      </div>
      <div class="it-server-grid">
        ${xeonHtml}
        ${othersHtml}
      </div>
    </div>
  `;
}

// -----------------------------------------------------------------
// SHARED BLOCK B: QUAN SÁT DATABASE ĐANG NẰM Ở MÁY NÀO
// -----------------------------------------------------------------
function _buildDatabasesTopologySectionHtml(databases, rMap) {
  const machines = Array.from(new Set(databases.map(d => d.machine_name).filter(Boolean)));
  const filtered = DEV_DB_FILTER_MACHINE
    ? databases.filter(d => d.machine_name === DEV_DB_FILTER_MACHINE)
    : databases;

  return `
    <div class="home-panel" style="padding:15px 16px;">
      <div class="home-panel-head" style="margin-bottom:11px;flex-wrap:wrap;gap:8px;">
        <h3 class="home-panel-title" style="font-size:14.5px;">
          <i data-lucide="database" style="width:16px;height:16px;color:#38bdf8;"></i>
          Quan Sát Database Toàn Hệ Thống — Đặt Ở Máy Nào &amp; Tình Trạng (${filtered.length}/${databases.length})
        </h3>
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <button type="button" class="cat-staff-pill ${!DEV_DB_FILTER_MACHINE ? 'active' : ''}" style="padding:4px 10px;font-size:11.5px;" onclick="DEV_DB_FILTER_MACHINE='';refreshCurrentItSurface(false);">
            Tất cả máy (${databases.length})
          </button>
          ${machines.map(m => {
            const cnt = databases.filter(d => d.machine_name === m).length;
            return `<button type="button" class="cat-staff-pill ${DEV_DB_FILTER_MACHINE === m ? 'active' : ''}" style="padding:4px 10px;font-size:11.5px;" onclick="DEV_DB_FILTER_MACHINE='${esc(m)}';refreshCurrentItSurface(false);">${esc(m)} (${cnt})</button>`;
          }).join('')}
          <button type="button" class="btn-notion primary" style="padding:4px 10px;font-size:11.5px;" onclick="openDevDatabaseModal('')">
            <i data-lucide="plus"></i> Thêm Database
          </button>
        </div>
      </div>

      <div class="notion-table-wrap">
        <table class="notion-table">
          <thead>
            <tr>
              <th>Mã</th>
              <th>Tên Database &amp; Ghi chú</th>
              <th>Nằm ở Máy nào (Host / IP)</th>
              <th>Engine &amp; Cổng / Đường dẫn lưu trữ</th>
              <th>Dự án &amp; Repo sử dụng</th>
              <th>Trạng thái &amp; Dung lượng</th>
              <th>Thao tác</th>
            </tr>
          </thead>
          <tbody>
            ${filtered.map(db => {
              const mCls = _machineBadgeClass(db.machine_name);
              const linkedRepos = (db.linked_repos || []).map(rid => rMap[rid]).filter(Boolean);
              return `
                <tr>
                  <td><span class="it-ref-code" onclick="copyRawText('${esc(db.ref_code)}','Đã copy #${esc(db.ref_code)}')">#${esc(db.ref_code || 'DB')}</span></td>
                  <td style="max-width:290px;">
                    <div style="font-weight:700;color:var(--text);font-size:13px;">${esc(db.name)}</div>
                    ${db.notes ? `<div style="font-size:11px;color:var(--text-dim);margin-top:2px;line-height:1.4;">${esc(db.notes)}</div>` : ''}
                  </td>
                  <td>
                    <span class="it-machine-badge ${mCls}">
                      <i data-lucide="${mCls === 'cloud' ? 'cloud' : 'server'}" style="width:12px;height:12px;"></i>
                      ${esc(db.machine_name)}
                    </span>
                    ${db.host_ip ? `<div style="font-size:10.5px;font-family:ui-monospace,monospace;color:var(--text-dim);margin-top:3px;">Host: ${esc(db.host_ip)}${db.port ? `:${db.port}` : ''}</div>` : ''}
                  </td>
                  <td style="max-width:280px;">
                    <div style="font-weight:600;font-size:12px;color:#93c5fd;">${esc(db.engine)}</div>
                    <div style="font-size:11px;font-family:ui-monospace,monospace;color:var(--text-muted);margin-top:2px;word-break:break-all;">${esc(db.storage_path || '—')}</div>
                  </td>
                  <td>
                    <div style="font-size:11px;font-weight:700;color:#60a5fa;margin-bottom:3px;">${esc(db.project_group)}</div>
                    <div style="display:flex;gap:4px;flex-wrap:wrap;">
                      ${linkedRepos.map(r => `<span class="it-ref-code repo" style="font-size:10px;padding:1px 5px;" onclick="openDevRepoModal('${esc(r.id)}')" title="${esc(r.full_name || r.name)}">${esc(r.name)}</span>`).join('') || '<span style="font-size:11px;color:var(--text-dim);">—</span>'}
                    </div>
                  </td>
                  <td>
                    <div>${_renderStatusBadge(db.status, db.latency_ms)}</div>
                    ${(db.size_mb > 0 || db.tables_count > 0) ? `<div style="font-size:11px;color:var(--text-muted);margin-top:4px;">${db.size_mb ? `${db.size_mb} MB` : ''}${db.tables_count ? ` · ${db.tables_count} bảng` : ''}</div>` : ''}
                    ${db.backup_note ? `<div style="font-size:10.5px;color:#6ee7b7;margin-top:2px;">Backup: ${esc(db.backup_note)}</div>` : ''}
                  </td>
                  <td>
                    <div style="display:flex;gap:5px;flex-wrap:wrap;">
                      ${db.admin_url ? `<a href="${esc(db.admin_url)}" target="_blank" class="btn-notion" style="padding:4px 8px;font-size:11px;text-decoration:none;color:#6ee7b7;">Mở DB UI ↗</a>` : ''}
                      <button type="button" class="btn-notion" style="padding:4px 8px;font-size:11px;" onclick="openDevDatabaseModal('${esc(db.id)}')" title="Chỉnh sửa thông tin Database">
                        <i data-lucide="settings-2" style="width:12px;height:12px;"></i>
                      </button>
                    </div>
                  </td>
                </tr>
              `;
            }).join('')}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

// -----------------------------------------------------------------
// v19.0 MULTI-DEV HIERARCHICAL PROJECT & REPO TABLE + COMMENT DRAWER
// -----------------------------------------------------------------
const IT_CMT_KIND_META = {
  task: { label: 'Việc cần làm', color: '#7dd3fc', bg: 'rgba(56,189,248,0.13)', border: 'rgba(56,189,248,0.34)' },
  update: { label: 'Cần Update', color: '#fde68a', bg: 'rgba(245,158,11,0.15)', border: 'rgba(245,158,11,0.36)' },
  bug: { label: 'Sửa Bug', color: '#fca5a5', bg: 'rgba(239,68,68,0.15)', border: 'rgba(239,68,68,0.36)' },
  note: { label: 'Ghi chú KT', color: '#cbd5e1', bg: 'rgba(148,163,184,0.14)', border: 'rgba(148,163,184,0.3)' },
};

const IT_CMT_STATUS_META = {
  open: { label: 'Chờ làm', color: '#fcd34d', dot: '#f59e0b' },
  doing: { label: 'Đang xử lý', color: '#38bdf8', dot: '#0ea5e9' },
  done: { label: 'Đã xong', color: '#34d399', dot: '#10b981' },
};

function _getDevRosterList() {
  const roster = Array.isArray(DEV_GIT_CACHE.dev_roster) && DEV_GIT_CACHE.dev_roster.length
    ? [...DEV_GIT_CACHE.dev_roster]
    : [];
  const seen = new Set(roster.map(r => (r.name || '').toLowerCase()));
  if (!seen.has('it đạt')) {
    roster.push({ user_id: '', name: 'IT Đạt', role: 'dev' });
    seen.add('it đạt');
  }
  (DEV_GIT_CACHE.projects || []).forEach(p => {
    const nm = (p.owner_name || '').trim();
    if (nm && !seen.has(nm.toLowerCase())) {
      seen.add(nm.toLowerCase());
      roster.push({ user_id: p.owner_user_id || '', name: nm, role: 'dev' });
    }
  });
  return roster;
}

window.toggleItRootCollapse = rootId => {
  if (IT_COLLAPSED_ROOTS.has(rootId)) IT_COLLAPSED_ROOTS.delete(rootId);
  else IT_COLLAPSED_ROOTS.add(rootId);
  renderDevOverviewDashboard(false);
};

window.setItDevOwnerFilter = val => {
  IT_DEV_OWNER_FILTER = val || 'all';
  renderDevOverviewDashboard(false);
};

window.filterItByRootProject = rootId => {
  IT_ROOT_FILTER = rootId || '';
  IT_TREE_CMT_TARGET = rootId || '';
  if (CURRENT_PAGE !== 'it_home') {
    selectItNav('it_home');
  } else {
    renderDevOverviewDashboard(false);
  }
  if (typeof renderSidebar === 'function') renderSidebar();
};

window.setItCatalogueView = mode => {
  IT_CATALOGUE_VIEW = mode === 'table' ? 'table' : 'cards';
  renderDevOverviewDashboard(false);
};

window.quickAssignProjectOwner = async (projectId, selectEl) => {
  let chosen = selectEl.value;
  let ownerUid = '';
  if (chosen === '__custom__') {
    const customName = prompt('Nhập tên nhân sự IT phụ trách dự án này (vd: IT Đạt, IT Hùng):', 'IT Đạt');
    if (!customName || !customName.trim()) {
      renderDevOverviewDashboard(false);
      return;
    }
    chosen = customName.trim();
  } else if (chosen) {
    const found = _getDevRosterList().find(r => r.name === chosen);
    if (found?.user_id) ownerUid = found.user_id;
  }
  try {
    const saved = await req('/api/dev/projects/save', {
      method: 'POST',
      body: JSON.stringify({ id: projectId, owner_name: chosen, owner_user_id: ownerUid }),
    });
    toast(chosen ? `Đã giao [${saved.code}] cho ${chosen}` : `Đã bỏ phân công [${saved.code}]`);
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

window.copyAntiContextNow = async (projectIds, commentId = '', extraInstruction = '') => {
  try {
    const refs = Array.isArray(projectIds) ? projectIds : [projectIds];
    const res = await req('/api/dev/anti-context', {
      method: 'POST',
      body: JSON.stringify({
        projects: refs,
        comment_id: commentId || '',
        extra_instruction: extraInstruction || '',
        include_linked: true,
      }),
    });
    await copyRawText(
      res.anti_prompt,
      `Đã copy Context cho Anti (${(res.projects || []).length} dự án liên thông · ${(res.repos || []).length} repo · ${(res.databases || []).length} DB)!`
    );
  } catch (e) {
    toast('Lỗi tạo context Anti: ' + e.message);
  }
};

function _itIconForProject(p) {
  const key = `${p?.id || ''} ${p?.code || ''} ${p?.display_title || ''}`.toLowerCase();
  if (key.includes('ops_hub') || key.includes('prj-01')) return 'cpu';
  if (key.includes('pos') || key.includes('spa') || key.includes('prj-02')) return 'store';
  if (key.includes('web') || key.includes('derma') || key.includes('prj-03')) return 'globe';
  if (key.includes('video') || key.includes('capcut') || key.includes('ai_studio') || key.includes('prj-04')) return 'clapperboard';
  if (key.includes('infra') || key.includes('xeon') || key.includes('prj-05')) return 'server';
  return p?.parent_id ? 'puzzle' : 'layers';
}

function _shortItOwnerLabel(nm) {
  const s = String(nm || '').trim();
  if (!s) return '';
  const cut = s.replace(/\s*\([^)]*\)\s*$/, '').trim();
  return cut.length > 20 ? cut.slice(0, 19) + '…' : cut;
}

function _shortItServerLabel(srv) {
  const s = String(srv || '').trim();
  if (!s) return 'Chưa gán';
  const low = s.toLowerCase();
  const ports = s.match(/:\d{2,5}/g);
  if (low.includes('<->')) return 'Macbook ↔ Xeon';
  if (low.includes('xeon')) {
    return ports && ports.length ? `Xeon ${ports.slice(0, 2).join('/')}` : 'Server Xeon';
  }
  if (low.includes('cloud') || low.includes('hosting')) return 'Cloud Hosting';
  if (low.includes('shopeepc')) return 'shopeepc :8080';
  if (low.includes('192.168.1.58') || low.includes('trạm dev')) return 'Máy Dev .1.58';
  if (low.includes('mac mini') || low.includes('media')) return 'Mac Media :8898';
  if (low.includes('zalo')) return 'Zalo :3000';
  if (low.includes('quầy')) return 'Máy quầy POS';
  const noParen = s.replace(/\s*\([^)]*\)/g, '').trim();
  return noParen.length > 18 ? noParen.slice(0, 17) + '…' : noParen;
}

function _shortItModuleLabel(title) {
  const clean = String(title || '')
    .replace(/\s*\([^)]*\)\s*/g, ' ')
    .replace(/^Dự Án\s+/i, '')
    .replace(/\s+/g, ' ')
    .trim();
  return clean.length > 16 ? clean.slice(0, 15) + '…' : clean;
}

function _syncItHeaderForContext(activeRoot) {
  if (CURRENT_PAGE !== 'it_home') return;
  if (activeRoot) {
    if ($('breadcrumbCurrent')) $('breadcrumbCurrent').textContent = `#${activeRoot.code || 'PRJ'} · ${activeRoot.display_title}`;
    if ($('pageHeaderIcon')) $('pageHeaderIcon').innerHTML = `<i data-lucide="${_itIconForProject(activeRoot)}" style="color:#34d399;"></i>`;
    if ($('pageHeaderTitle')) $('pageHeaderTitle').textContent = activeRoot.display_title || 'Dự án IT';
    if ($('pageHeaderDesc')) $('pageHeaderDesc').textContent = activeRoot.summary || `Không gian kỹ thuật, Module con, Repo Git & Database của hệ thống #${activeRoot.code || 'PRJ'}.`;
  } else {
    if ($('breadcrumbCurrent')) $('breadcrumbCurrent').textContent = 'Catalogue Dự án IT';
    if ($('pageHeaderIcon')) $('pageHeaderIcon').innerHTML = '<i data-lucide="layout-grid" style="color:#34d399;"></i>';
    if ($('pageHeaderTitle')) $('pageHeaderTitle').textContent = 'Catalogue Dự Án IT';
    if ($('pageHeaderDesc')) $('pageHeaderDesc').textContent = 'Phân công nhân sự IT theo từng Hệ thống gốc · Bấm vào Dự án để mở Module con, Repo Git, Database và để lại Comment giao việc cho IT / Anti.';
  }
}

function _buildItOwnerSelectHtml(projectId, ownerVal, roster) {
  const opts = [
    `<option value="" ${!ownerVal ? 'selected' : ''}>Phân công...</option>`,
    ...roster.map(r => `<option value="${esc(r.name)}" ${ownerVal === r.name ? 'selected' : ''}>${esc(_shortItOwnerLabel(r.name))}</option>`),
    `<option value="__custom__">+ Nhập tên IT...</option>`,
  ].join('');
  return `
    <select class="it-card-owner-select ${ownerVal ? 'is-assigned' : ''}" title="${esc(ownerVal ? 'Đang phụ trách: ' + ownerVal : 'Chọn IT phụ trách')}" onchange="quickAssignProjectOwner('${esc(projectId)}', this)">
      ${opts}
    </select>
  `;
}

function _buildItPulseStripHtml(rootProjects, subProjects, comments, repos, databases, servers) {
  const openCmtsTotal = comments.filter(c => c.status !== 'done').length;
  const needUpdReposCnt = repos.filter(r => r.needs_update).length;
  const onlineDbs = databases.filter(d => d.status === 'online').length;
  const xeon = servers.find(s => s.id === 'srv_xeon_main') || servers[0];
  const tel = xeon?.telemetry || {};

  return `
    <div class="ov-strip">
      <div class="ov-strip-group">
        <span class="ov-strip-label">TIẾN ĐỘ HỆ THỐNG</span>
        <span class="ov-asset-pill"><i data-lucide="layers" style="width:13px;height:13px;color:#34d399;"></i> <b>${rootProjects.length}</b> Dự án gốc · <b>${subProjects.length}</b> Module con</span>
        <span class="ov-alert-pill ${openCmtsTotal ? 'warn' : 'ok'}" onclick="setItDevOwnerFilter(IT_DEV_OWNER_FILTER === 'open_comments' ? 'all' : 'open_comments')">
          <i data-lucide="message-square-text" style="width:13px;height:13px;"></i> Việc / Comment mở: <b>${openCmtsTotal}</b>
        </span>
        <span class="ov-alert-pill ${needUpdReposCnt ? 'warn' : 'ok'}" onclick="selectItNav('repos', '')" title="Bấm để mở Kho Git Đa Nguồn">
          <i data-lucide="folder-git-2" style="width:13px;height:13px;"></i> Kho Git: <b>${repos.length}</b>${needUpdReposCnt ? ` · <b>${needUpdReposCnt} mới</b>` : ''}
        </span>
        <span class="ov-alert-pill ${onlineDbs === databases.length ? 'ok' : 'warn'}" onclick="selectItNav('infra', '')" title="Bấm để xem chi tiết Database & Máy lưu trữ">
          <i data-lucide="database" style="width:13px;height:13px;"></i> Database: <b>${onlineDbs}/${databases.length} Online</b>
        </span>
        <span class="ov-alert-pill ok" onclick="selectItNav('infra', '')" title="Bấm để xem CPU/RAM/Disk & 11 cổng dịch vụ Server Xeon">
          <i data-lucide="server" style="width:13px;height:13px;"></i> Xeon: <b>${tel.services_online || 11}/${tel.services_total || 11} cổng Online</b>
        </span>
      </div>
    </div>
  `;
}

function _buildMultiDevFilterAndLiveBarHtml(rootProjects, allProjects, comments) {
  const roster = _getDevRosterList();
  const myName = (CURRENT_USER?.display_name || '').trim();
  const openCmtsTotal = comments.filter(c => c.status !== 'done').length;

  const countRootsForOwner = nm => {
    const low = nm.toLowerCase();
    const matchedRoots = rootProjects.filter(rt => {
      if ((rt.owner_name || '').toLowerCase() === low) return true;
      const kids = allProjects.filter(k => k.parent_id === rt.id);
      if (kids.some(k => (k.owner_name || '').toLowerCase() === low)) return true;
      const treeIds = new Set([rt.id, ...kids.map(k => k.id)]);
      return comments.some(c => c.status !== 'done' && treeIds.has(c.project_id) && (c.assignee_name || '').toLowerCase() === low);
    });
    return matchedRoots.length;
  };

  const unassignedRootsCnt = rootProjects.filter(rt => !rt.owner_name).length;

  return `
    <div class="cat-staff-bar">
      <div class="cat-staff-pills">
        <span style="font-size:10.5px;font-weight:700;color:var(--text-dim);text-transform:uppercase;letter-spacing:0.04em;margin-right:2px;">Phân công:</span>
        <button type="button" class="cat-staff-pill ${IT_DEV_OWNER_FILTER === 'all' ? 'active' : ''}" onclick="setItDevOwnerFilter('all')">
          Tất cả <b>(${rootProjects.length})</b>
        </button>

        ${(openCmtsTotal > 0 || IT_DEV_OWNER_FILTER === 'open_comments') ? `
          <button type="button" class="cat-staff-pill ${IT_DEV_OWNER_FILTER === 'open_comments' ? 'active' : ''}" onclick="setItDevOwnerFilter('open_comments')">
            <i data-lucide="message-square-warning" style="width:12px;height:12px;color:#fcd34d;"></i>
            Có việc <b>(${openCmtsTotal})</b>
          </button>
        ` : ''}

        ${myName && countRootsForOwner(myName) > 0 ? `
          <button type="button" class="cat-staff-pill ${IT_DEV_OWNER_FILTER === 'mine' ? 'active' : ''}" onclick="setItDevOwnerFilter('mine')">
            <i data-lucide="user-check" style="width:12px;height:12px;"></i>
            Của tôi <b>(${countRootsForOwner(myName)})</b>
          </button>
        ` : ''}

        ${roster.filter(r => r.name.toLowerCase() !== myName.toLowerCase()).map(r => {
          const cnt = countRootsForOwner(r.name);
          const isAct = IT_DEV_OWNER_FILTER.toLowerCase() === r.name.toLowerCase();
          return `
            <button type="button" class="cat-staff-pill ${isAct ? 'active' : ''}" title="${esc(r.name)}" onclick="setItDevOwnerFilter('${esc(r.name)}')">
              <i data-lucide="user" style="width:12px;height:12px;"></i>
              ${esc(_shortItOwnerLabel(r.name))} <b>(${cnt})</b>
            </button>
          `;
        }).join('')}

        <button type="button" class="cat-staff-pill ${IT_DEV_OWNER_FILTER === 'unassigned' ? 'active' : ''}" onclick="setItDevOwnerFilter('unassigned')">
          <i data-lucide="alert-circle" style="width:12px;height:12px;"></i>
          Chưa gán <b>(${unassignedRootsCnt})</b>
        </button>
      </div>

      <div class="cat-staff-actions">
        <div class="it-view-seg" title="Chuyển chế độ hiển thị Thẻ Dự án hoặc Bảng gọn">
          <button type="button" class="it-view-seg-btn ${IT_CATALOGUE_VIEW !== 'table' ? 'active' : ''}" onclick="setItCatalogueView('cards')">
            <i data-lucide="layout-grid" style="width:12px;height:12px;"></i> Thẻ
          </button>
          <button type="button" class="it-view-seg-btn ${IT_CATALOGUE_VIEW === 'table' ? 'active' : ''}" onclick="setItCatalogueView('table')">
            <i data-lucide="table-2" style="width:12px;height:12px;"></i> Bảng
          </button>
        </div>
        <input class="filter-select" style="width:146px;height:30px;padding:0 9px;font-size:12px;" placeholder="Tìm dự án, repo..." value="${esc(DEV_OV_PROJECT_SEARCH)}" oninput="DEV_OV_PROJECT_SEARCH=this.value;renderDevOverviewDashboard(false);">
        <button type="button" class="btn-notion" style="height:30px;padding:0 9px;font-size:11.8px;" onclick="openMultiProjectAntiModal()" title="Gom kiến trúc & server liên thông của nhiều dự án để Anti đọc code tổng thể">
          <i data-lucide="cpu" style="width:12.5px;height:12.5px;color:#7dd3fc;"></i> Đa dự án Anti
        </button>
        <button type="button" class="btn-notion primary" style="height:30px;padding:0 11px;font-size:11.8px;" onclick="openEditItProjectModal('')">
          <i data-lucide="plus" style="width:13px;height:13px;"></i> Tạo Dự án
        </button>
      </div>
    </div>
  `;
}

function _buildItCatalogueCardsGridHtml(rootProjects, allProjects, repos, databases, comments, rMap, dbMap, pMap) {
  const roster = _getDevRosterList();
  const q = DEV_OV_PROJECT_SEARCH.trim().toLowerCase();
  const myName = (CURRENT_USER?.display_name || '').trim().toLowerCase();

  const cmtsByProj = {};
  comments.forEach(c => {
    (cmtsByProj[c.project_id] = cmtsByProj[c.project_id] || []).push(c);
  });

  const visibleRoots = rootProjects.filter(rt => {
    const kids = allProjects.filter(k => k.parent_id === rt.id);
    const treeNodes = [rt, ...kids];
    const treeCmts = treeNodes.flatMap(n => cmtsByProj[n.id] || []);
    const openCmts = treeCmts.filter(c => c.status !== 'done');

    let ownerPass = true;
    if (IT_DEV_OWNER_FILTER === 'mine') {
      ownerPass = treeNodes.some(n => (n.owner_name || '').toLowerCase() === myName) || openCmts.some(c => (c.assignee_name || '').toLowerCase() === myName);
    } else if (IT_DEV_OWNER_FILTER === 'open_comments') {
      ownerPass = openCmts.length > 0;
    } else if (IT_DEV_OWNER_FILTER === 'unassigned') {
      ownerPass = !rt.owner_name;
    } else if (IT_DEV_OWNER_FILTER !== 'all') {
      const targetLow = IT_DEV_OWNER_FILTER.toLowerCase();
      ownerPass = treeNodes.some(n => (n.owner_name || '').toLowerCase() === targetLow) || openCmts.some(c => (c.assignee_name || '').toLowerCase() === targetLow);
    }
    if (!ownerPass) return false;

    if (!q) return true;
    const treeRepoIds = new Set(treeNodes.flatMap(n => n.repo_ids || []));
    const treeRepos = [...treeRepoIds].map(id => rMap[id]).filter(Boolean);
    const hay = [
      ...treeNodes.map(n => `${n.code} ${n.display_title} ${n.project_group} ${n.summary} ${n.primary_server} ${n.owner_name}`),
      ...treeRepos.map(r => `${r.ref_code || ''} ${r.name} ${r.account_label || ''} ${r.server_path || ''}`),
      ...treeCmts.map(c => `${c.ref_code || ''} ${c.content} ${c.assignee_name || ''}`),
    ].join(' ').toLowerCase();
    return hay.includes(q);
  });

  if (!visibleRoots.length) {
    return `
      <div style="padding:36px 20px;text-align:center;background:var(--bg-surface);border:1px dashed var(--border);border-radius:var(--radius-lg);color:var(--text-muted);">
        <div style="font-size:14px;font-weight:600;margin-bottom:6px;">Không có dự án IT nào khớp bộ lọc hiện tại</div>
        <div style="font-size:12px;color:var(--text-dim);margin-bottom:12px;">Đổi bộ lọc nhân sự phía trên hoặc tạo dự án mới.</div>
        <button type="button" class="btn-notion" onclick="IT_DEV_OWNER_FILTER='all';DEV_OV_PROJECT_SEARCH='';renderDevOverviewDashboard(false);">Xem tất cả dự án</button>
      </div>
    `;
  }

  const cardsHtml = visibleRoots.map(rt => {
    const kids = allProjects.filter(k => k.parent_id === rt.id);
    const treeNodes = [rt, ...kids];
    const treeRepoIds = [...new Set(treeNodes.flatMap(n => n.repo_ids || []))];
    const treeRepos = treeRepoIds.map(id => rMap[id]).filter(Boolean);
    const treeDbIds = [...new Set(treeNodes.flatMap(n => n.database_ids || []))];
    const treeDbs = treeDbIds.map(id => dbMap[id]).filter(Boolean);
    const onlineDbsCnt = treeDbs.filter(d => d.status === 'online').length;
    const treeOpenCmts = treeNodes.flatMap(n => (cmtsByProj[n.id] || []).filter(c => c.status !== 'done'));
    const treeNeedsUpd = treeRepos.filter(r => r.needs_update).length;

    const childOwners = [...new Set(kids.map(k => (k.owner_name || '').trim()).filter(nm => nm && nm !== (rt.owner_name || '').trim()))];
    const ownersHtml = rt.owner_name
      ? `<span class="owner-chip" title="${esc(rt.owner_name)}"><i data-lucide="user" style="width:11px;height:11px;"></i> ${esc(_shortItOwnerLabel(rt.owner_name))}</span>`
      : `<span class="owner-chip unassigned"><i data-lucide="alert-circle" style="width:11px;height:11px;"></i> Chưa gán IT</span>`;
    const subOwnersBadge = childOwners.length
      ? `<span class="owner-chip" style="background:rgba(16,185,129,0.13);border-color:rgba(16,185,129,0.3);color:#6ee7b7;" title="Nhánh con đã phân công: ${esc(childOwners.join(', '))}">+${childOwners.length} nhánh</span>`
      : '';

    const dbHealthHtml = treeDbs.length
      ? `<span style="font-size:11px;color:${onlineDbsCnt === treeDbs.length ? '#34d399' : '#fbbf24'};font-weight:600;white-space:nowrap;">● ${onlineDbsCnt}/${treeDbs.length} DB</span>`
      : `<span style="font-size:11px;color:#34d399;font-weight:600;white-space:nowrap;">● Online</span>`;

    let middleChipsHtml = '';
    if (kids.length > 0) {
      const shownKids = kids.slice(0, 4);
      middleChipsHtml = shownKids.map(k => `
        <span class="it-module-chip" title="[${esc(k.code)}] ${esc(k.display_title)}${k.primary_server ? '\nServer: ' + esc(k.primary_server) : ''}" onclick="event.stopPropagation();openItProjectDrawer('${esc(k.id)}')">
          <span class="mod-code">#${esc(k.code)}</span>
          <span class="mod-lbl">${esc(_shortItModuleLabel(k.display_title))}</span>
        </span>
      `).join('') + (kids.length > 4 ? `
        <span class="it-module-chip" title="Xem đầy đủ ${kids.length} module con" onclick="event.stopPropagation();filterItByRootProject('${esc(rt.id)}')">
          <span class="mod-code">+${kids.length - 4}</span>
          <span class="mod-lbl">module nữa</span>
        </span>
      ` : '');
    } else if (treeRepos.length > 0) {
      middleChipsHtml = treeRepos.slice(0, 4).map(r => `
        <span class="it-module-chip is-repo" title="Repo: ${esc(r.name)}${r.server_path ? '\nPath: ' + esc(r.server_path) : ''}" onclick="event.stopPropagation();openDevRepoModal('${esc(r.id)}')">
          <i data-lucide="${r.is_private ? 'lock' : 'git-branch'}" style="width:11px;height:11px;color:#6ee7b7;flex-shrink:0;"></i>
          <span class="mod-lbl">${esc(r.name)}</span>
          ${r.needs_update ? `<span style="width:6px;height:6px;border-radius:50%;background:#f59e0b;flex-shrink:0;" title="Có commit mới"></span>` : ''}
        </span>
      `).join('') + (treeRepos.length > 4 ? `<span class="it-module-chip is-repo" onclick="event.stopPropagation();filterItByRootProject('${esc(rt.id)}')"><span class="mod-code">+${treeRepos.length - 4} repo</span></span>` : '');
    } else {
      middleChipsHtml = `<span style="font-size:11.2px;color:var(--text-dim);">Chưa gắn Repo / Module con</span>`;
    }

    const linkedProjs = (rt.linked_project_ids || [])
      .filter(lid => lid !== rt.parent_id && !(rt.child_ids || []).includes(lid))
      .map(lid => pMap[lid])
      .filter(Boolean);

    const codeLabel = `#${rt.code || 'PRJ'}`;
    return `
      <div class="project-card">
        <div class="project-card-head">
          <div class="project-card-emblem it-emblem" onclick="filterItByRootProject('${esc(rt.id)}')" title="Mở ${esc(rt.display_title)}">
            <i data-lucide="${_itIconForProject(rt)}" style="width:16px;height:16px;"></i>
          </div>
          <div class="project-card-head-main">
            <div class="project-card-title" title="${esc(rt.display_title)}" onclick="filterItByRootProject('${esc(rt.id)}')">${esc(rt.display_title)}</div>
            <div class="project-card-meta">
              <span class="ref-code-pill" title="Bấm copy mã ${esc(codeLabel)}" onclick="copyRawText('${esc(codeLabel)}', 'Đã copy ${esc(codeLabel)}!')">${esc(codeLabel)}</span>
              <span class="project-meta-dot">·</span>
              <span class="project-meta-tag" title="${esc(rt.primary_server || '')}">${esc(_shortItServerLabel(rt.primary_server))}</span>
              <span class="project-meta-dot">·</span>
              ${dbHealthHtml}
            </div>
          </div>
          <button type="button" class="project-card-del-btn" title="Cấu hình dự án ${esc(rt.display_title)}" onclick="openEditItProjectModal('${esc(rt.id)}')">
            <i data-lucide="settings-2" style="width:13.5px;height:13.5px;"></i>
          </button>
        </div>

        <div class="project-owner-row">
          <div class="project-owner-chips">
            ${ownersHtml}
            ${subOwnersBadge}
          </div>
          ${_buildItOwnerSelectHtml(rt.id, rt.owner_name || '', roster)}
        </div>

        <div class="project-cov-block">
          <div class="project-cov-head">
            <span style="color:var(--text-muted);">${kids.length ? `Cấu trúc: <b style="color:var(--text);">${kids.length} module con</b>` : `Cấu trúc: <b style="color:var(--text);">Hệ thống độc lập</b>`}</span>
            <span style="color:var(--text-dim);"><b style="color:var(--text);">${treeRepos.length}</b> Repo · <b style="color:var(--text);">${treeDbs.length}</b> DB</span>
          </div>
          <div class="project-plat-pills" style="min-height:26px;">
            ${middleChipsHtml}
          </div>
        </div>

        <div class="project-stats-row">
          <div class="project-stats-badges">
            ${treeOpenCmts.length > 0 ? `<span class="ov-mini-badge warn" style="cursor:pointer;" onclick="filterItByRootProject('${esc(rt.id)}')">💬 ${treeOpenCmts.length} việc đang mở</span>` : ''}
            ${treeNeedsUpd > 0 ? `<span class="ov-mini-badge" style="background:rgba(56,189,248,0.14);color:#7dd3fc;">🚀 ${treeNeedsUpd} repo commit mới</span>` : ''}
            ${treeOpenCmts.length === 0 && treeNeedsUpd === 0 ? `<span class="ov-mini-badge ok">✓ Ổn định · 0 việc mở</span>` : ''}
          </div>
          <span class="project-vault-total">
            ${linkedProjs.length
              ? `<span style="cursor:pointer;color:#7dd3fc;" onclick="filterItByRootProject('${esc(linkedProjs[0].parent_id || linkedProjs[0].id)}')" title="Liên thông với ${esc(linkedProjs.map(x => x.display_title).join(', '))}">⇄ Liên thông #${esc(linkedProjs[0].code)}</span>`
              : `Tổng <b>${1 + kids.length}</b> phân hệ`}
          </span>
        </div>

        <div class="project-card-foot">
          <button type="button" class="btn-notion primary project-open-btn" style="white-space:nowrap;" onclick="filterItByRootProject('${esc(rt.id)}')">
            <i data-lucide="folder-open" style="width:13.5px;height:13.5px;"></i> Mở Dự án
          </button>
          <button type="button" class="btn-notion" style="height:34px;padding:0 9px;font-size:11.5px;flex-shrink:0;white-space:nowrap;" title="Để lại Comment giao việc cho dự án này" onclick="openItProjectDrawer('${esc(rt.id)}', true)">
            <i data-lucide="message-square-plus" style="width:12.5px;height:12.5px;"></i> Việc
          </button>
          <button type="button" class="it-anti-btn" style="height:34px;padding:0 9px;font-size:11.5px;flex-shrink:0;white-space:nowrap;" title="Copy trọn bộ Repo + Server + Database của dự án này cho Anti" onclick="copyAntiContextNow('${esc(rt.id)}')">
            <i data-lucide="cpu" style="width:12.5px;height:12.5px;"></i> Anti
          </button>
        </div>
      </div>
    `;
  }).join('');

  return `
    <div class="project-catalogue-grid ${visibleRoots.length === 1 ? 'is-single' : ''}">
      ${cardsHtml}
    </div>
  `;
}

window.submitInlineTreeProjectComment = async rootId => {
  const targetId = ($('itTreeCmtTarget')?.value || rootId || '').trim();
  const txt = ($('itTreeCmtInput')?.value || '').trim();
  if (!targetId || !txt) return toast('Vui lòng nhập nội dung đầu việc / comment!');
  const assignee_name = $('itTreeCmtAssignee')?.value || '';
  try {
    const created = await req(`/api/dev/projects/${targetId}/comments`, {
      method: 'POST',
      body: JSON.stringify({
        content: txt,
        kind: IT_TREE_CMT_KIND || 'task',
        assignee_name,
      }),
    });
    if ($('itTreeCmtInput')) $('itTreeCmtInput').value = '';
    toast(`Đã đăng #${created.ref_code}${created.assignee_name ? ' → ' + created.assignee_name : ''}!`);
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

function _buildItSingleProjectWorkspaceHtml(rootProj, allProjects, repos, databases, comments, rMap, dbMap, pMap) {
  const roster = _getDevRosterList();
  const kids = allProjects.filter(k => k.parent_id === rootProj.id);
  const treeNodes = [rootProj, ...kids];
  const treeIds = new Set(treeNodes.map(n => n.id));

  const rootRepos = (rootProj.repo_ids || []).map(id => rMap[id]).filter(Boolean);
  const treeRepoIds = [...new Set(treeNodes.flatMap(n => n.repo_ids || []))];
  const treeRepos = treeRepoIds.map(id => rMap[id]).filter(Boolean);

  const rootDbs = (rootProj.database_ids || []).map(id => dbMap[id]).filter(Boolean);
  const treeDbIds = [...new Set(treeNodes.flatMap(n => n.database_ids || []))];
  const treeDbs = treeDbIds.map(id => dbMap[id]).filter(Boolean);

  const treeComments = comments.filter(c => treeIds.has(c.project_id));
  const openTreeCmts = treeComments.filter(c => c.status !== 'done');
  const linkedProjs = (rootProj.linked_project_ids || [])
    .filter(lid => !treeIds.has(lid))
    .map(lid => pMap[lid])
    .filter(Boolean);

  const codeLabel = `#${rootProj.code || 'PRJ'}`;
  if (!IT_TREE_CMT_TARGET || !treeIds.has(IT_TREE_CMT_TARGET)) {
    IT_TREE_CMT_TARGET = rootProj.id;
  }

  // 1. Top Command Bar (exact mirror of Content Hub's .project-top-nav)
  const topNavHtml = `
    <div class="project-top-nav" style="margin-bottom:0;">
      <div class="cmd-bar-cluster">
        <button type="button" class="cmd-back-pill" onclick="filterItByRootProject('')">
          <i data-lucide="arrow-left" style="width:13px;height:13px;"></i>
          <span>Về Catalogue Dự án IT</span>
        </button>
        <span class="bar-v-sep"></span>
        <div class="cmd-meta-pod">
          <button type="button" class="cmd-code-chip" title="Bấm copy mã dự án" onclick="copyRawText('${esc(codeLabel)}', 'Đã copy ${esc(codeLabel)}!')">
            <span class="cmd-code-dot" style="background:#34d399;box-shadow:0 0 7px rgba(52,211,153,0.9);"></span>
            <span>Mã: <b>${esc(codeLabel)}</b></span>
            <i data-lucide="copy" style="width:10.5px;height:10.5px;opacity:0.75;"></i>
          </button>
          <span class="pod-dot-sep"></span>
          <span class="cmd-pod-label">Phụ trách</span>
          ${_buildItOwnerSelectHtml(rootProj.id, rootProj.owner_name || '', roster)}
          ${rootProj.primary_server ? `
            <span class="pod-dot-sep"></span>
            <span style="font-size:11.4px;color:#cbd5e1;display:inline-flex;align-items:center;gap:5px;padding:0 4px;white-space:nowrap;" title="${esc(rootProj.primary_server)}">
              <i data-lucide="server" style="width:12px;height:12px;color:#34d399;"></i>
              <span>${esc(_shortItServerLabel(rootProj.primary_server))}</span>
            </span>
          ` : ''}
        </div>
      </div>

      <div class="cmd-bar-cluster">
        <div class="cmd-action-pod">
          <button type="button" class="cmd-pod-btn emerald" onclick="copyAntiContextNow('${esc(rootProj.id)}')" title="Copy trọn bộ sơ đồ Server + Repo + Database + Comment của dự án này cho Anti">
            <i data-lucide="cpu" style="width:12.5px;height:12.5px;"></i>
            <span>Copy Context cho Anti</span>
          </button>
          <span class="pod-dot-sep"></span>
          <button type="button" class="cmd-pod-btn" onclick="openEditItProjectModal('', '${esc(rootProj.id)}')">
            <i data-lucide="plus" style="width:12.5px;height:12.5px;color:#7dd3fc;"></i>
            <span>Thêm Module con</span>
          </button>
          <span class="pod-dot-sep"></span>
          <button type="button" class="cmd-pod-btn" onclick="openEditItProjectModal('${esc(rootProj.id)}')">
            <i data-lucide="sliders-horizontal" style="width:12px;height:12px;"></i>
            <span>Cấu hình</span>
          </button>
        </div>
      </div>
    </div>
  `;

  // 2. Compact Root Architecture & Resource Strip
  const resourcesStripHtml = `
    <div class="ov-strip">
      <div class="ov-strip-group">
        <span class="ov-strip-label">TÀI NGUYÊN GỐC</span>
        ${rootRepos.map(r => `
          <span class="it-module-chip is-repo" onclick="openDevRepoModal('${esc(r.id)}')" title="Repo gốc: ${esc(r.name)}${r.server_path ? ' · ' + esc(r.server_path) : ''}">
            <i data-lucide="git-branch" style="width:11.5px;height:11.5px;color:#34d399;"></i>
            <span class="mod-lbl">${esc(r.name)}</span>
          </span>
        `).join('') || `<span style="font-size:11.5px;color:var(--text-dim);">Repo phân bổ theo từng module bên dưới</span>`}

        ${(rootDbs.length ? rootDbs : treeDbs.slice(0, 2)).map(d => {
          const dot = d.status === 'online' ? '#34d399' : '#f87171';
          return `
            <span class="it-module-chip" onclick="openDevDatabaseModal('${esc(d.id)}')" title="${esc(d.name)} · ${esc(d.machine_name)} (${esc(d.engine)})">
              <span style="width:6px;height:6px;border-radius:50%;background:${dot};flex-shrink:0;"></span>
              <span class="mod-code">#${esc(d.ref_code)}</span>
              <span class="mod-lbl">${esc(d.engine.split(' ')[0])}</span>
            </span>
          `;
        }).join('')}

        ${linkedProjs.map(lp => `
          <span class="it-module-chip" onclick="filterItByRootProject('${esc(lp.parent_id || lp.id)}')" title="Chuyển sang dự án liên thông: ${esc(lp.display_title)}">
            <span class="mod-code">⇄ #${esc(lp.code)}</span>
            <span class="mod-lbl">${esc(_shortItModuleLabel(lp.display_title))}</span>
          </span>
        `).join('')}
      </div>
      <button type="button" class="btn-notion" style="height:28px;padding:0 10px;font-size:11.5px;" onclick="openItProjectDrawer('${esc(rootProj.id)}', false)">
        <i data-lucide="network" style="width:12px;height:12px;color:#fcd34d;"></i> Hồ sơ kỹ thuật &amp; Sơ đồ cổng
      </button>
    </div>
  `;

  // 3. Sub-Modules Cards Grid (if root has sub-projects) OR Git Repo Cards Grid (if standalone root project)
  let bodyGridHtml = '';
  if (kids.length > 0) {
    const subCardsHtml = kids.map(cp => {
      const cpRepos = (cp.repo_ids || []).map(id => rMap[id]).filter(Boolean);
      const cpDbs = (cp.database_ids || []).map(id => dbMap[id]).filter(Boolean);
      const cpOpenCmts = comments.filter(c => c.project_id === cp.id && c.status !== 'done');
      const cpCode = `#${cp.code || 'SUB'}`;
      const ownerChip = cp.owner_name
        ? `<span class="owner-chip" title="${esc(cp.owner_name)}"><i data-lucide="user" style="width:11px;height:11px;"></i> ${esc(_shortItOwnerLabel(cp.owner_name))}</span>`
        : `<span class="owner-chip unassigned"><i data-lucide="alert-circle" style="width:11px;height:11px;"></i> Theo nhánh gốc</span>`;

      return `
        <div class="project-card">
          <div class="project-card-head">
            <div class="project-card-emblem it-sub-emblem" onclick="openItProjectDrawer('${esc(cp.id)}')">
              <i data-lucide="puzzle" style="width:15px;height:15px;"></i>
            </div>
            <div class="project-card-head-main">
              <div class="project-card-title" title="${esc(cp.display_title)}" onclick="openItProjectDrawer('${esc(cp.id)}')">${esc(cp.display_title)}</div>
              <div class="project-card-meta">
                <span class="ref-code-pill" onclick="copyRawText('${esc(cpCode)}', 'Đã copy ${esc(cpCode)}!')">${esc(cpCode)}</span>
                <span class="project-meta-dot">·</span>
                <span class="project-meta-tag" title="${esc(cp.primary_server || '')}">${esc(_shortItServerLabel(cp.primary_server))}</span>
              </div>
            </div>
            <button type="button" class="project-card-del-btn" title="Cấu hình module ${esc(cp.display_title)}" onclick="openEditItProjectModal('${esc(cp.id)}')">
              <i data-lucide="settings-2" style="width:13px;height:13px;"></i>
            </button>
          </div>

          <div class="project-owner-row">
            <div class="project-owner-chips">${ownerChip}</div>
            ${_buildItOwnerSelectHtml(cp.id, cp.owner_name || '', roster)}
          </div>

          <div class="project-cov-block">
            <div style="font-size:12px;color:var(--text-muted);line-height:1.45;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">
              ${esc(cp.summary || 'Module liên thông trực thuộc hệ thống.')}
            </div>
            <div class="project-plat-pills">
              ${cpRepos.map(r => `
                <span class="it-module-chip is-repo" onclick="openDevRepoModal('${esc(r.id)}')" title="Repo: ${esc(r.name)}${r.server_path ? ' · ' + esc(r.server_path) : ''}">
                  <i data-lucide="${r.is_private ? 'lock' : 'git-branch'}" style="width:11px;height:11px;color:#6ee7b7;flex-shrink:0;"></i>
                  <span class="mod-lbl">${esc(r.name)}</span>
                </span>
              `).join('') || `<span style="font-size:11px;color:var(--text-dim);">Chưa gắn Repo riêng</span>`}
              ${cpDbs.map(d => `
                <span class="it-module-chip" onclick="openDevDatabaseModal('${esc(d.id)}')" title="${esc(d.name)} · ${esc(d.engine)}">
                  <span style="width:6px;height:6px;border-radius:50%;background:${d.status === 'online' ? '#34d399' : '#f87171'};"></span>
                  <span class="mod-code">#${esc(d.ref_code)}</span>
                </span>
              `).join('')}
            </div>
          </div>

          <div class="project-stats-row">
            <div class="project-stats-badges">
              ${cpOpenCmts.length > 0
                ? `<span class="ov-mini-badge warn" style="cursor:pointer;" onclick="openItProjectDrawer('${esc(cp.id)}')">💬 ${cpOpenCmts.length} việc đang mở</span>`
                : `<span class="ov-mini-badge ok">✓ 0 việc tồn</span>`}
            </div>
            <span class="project-vault-total">${cpRepos.length} Repo · ${cpDbs.length} DB</span>
          </div>

          <div class="project-card-foot">
            <button type="button" class="btn-notion primary project-open-btn" onclick="openItProjectDrawer('${esc(cp.id)}', true)">
              <i data-lucide="message-square-plus" style="width:13.5px;height:13.5px;"></i> Chi tiết &amp; Giao việc
            </button>
            <button type="button" class="it-anti-btn" style="height:34px;padding:0 11px;font-size:11.8px;flex-shrink:0;" onclick="copyAntiContextNow('${esc(cp.id)}')" title="Copy riêng Context module này + dự án gốc cho Anti">
              <i data-lucide="cpu" style="width:13px;height:13px;"></i> Copy Anti
            </button>
          </div>
        </div>
      `;
    }).join('');

    bodyGridHtml = `
      <div style="display:flex;flex-direction:column;gap:10px;">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:0 2px;">
          <div style="font-size:13px;font-weight:700;color:#e2e8f0;display:flex;align-items:center;gap:7px;">
            <i data-lucide="Component" style="width:14px;height:14px;display:none;"></i>
            <span>Các Module &amp; Dự án con trực thuộc (${kids.length})</span>
          </div>
          <span style="font-size:11.5px;color:var(--text-dim);">Bấm vào từng Module để mở Side Peek xem đường dẫn Server, Commit &amp; Giao việc</span>
        </div>
        <div class="project-catalogue-grid ${kids.length === 1 ? 'is-single' : ''}">
          ${subCardsHtml}
        </div>
      </div>
    `;
  } else {
    // Standalone root project -> clean Git Repositories & Technical Spec cards
    const repoCardsHtml = treeRepos.map(r => `
      <div class="it-server-card" style="gap:9px;">
        <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:8px;">
          <div style="min-width:0;flex:1;">
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              <i data-lucide="${r.is_private ? 'lock' : 'folder-git-2'}" style="width:15px;height:15px;color:#34d399;"></i>
              <strong style="font-size:14px;color:#f8fafc;">${esc(r.name)}</strong>
              ${r.ref_code ? `<span class="it-code-badge">#${esc(r.ref_code)}</span>` : ''}
              ${r.needs_update ? `<span class="ov-mini-badge warn">Có commit mới</span>` : `<span class="ov-mini-badge ok">Đã đồng bộ</span>`}
            </div>
            <div style="font-size:11.5px;color:var(--text-dim);margin-top:3px;">
              Nguồn: <b>${esc(r.provider || 'github')}${r.account_label ? ' / ' + esc(r.account_label) : ''}</b>
              ${r.server_path ? ` · Path: <code style="color:#bae6fd;">${esc(r.server_path)}</code>` : ''}
            </div>
          </div>
          <button type="button" class="project-card-del-btn" onclick="openDevRepoModal('${esc(r.id)}')" title="Cấu hình Repo">
            <i data-lucide="settings-2" style="width:13px;height:13px;"></i>
          </button>
        </div>
        ${r.last_commit_sha ? `
          <div style="font-size:11.5px;color:var(--text-muted);background:var(--bg-recessed);padding:6px 10px;border-radius:7px;border:1px solid var(--border-subtle);">
            Commit: <code style="color:#93c5fd;">${esc(r.last_commit_sha.slice(0, 7))}</code> — ${esc(r.last_commit_msg || '')}
          </div>
        ` : ''}
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:auto;">
          ${(r.clone_url || r.html_url) ? `<button type="button" class="btn-notion" style="padding:4px 9px;font-size:11.2px;" onclick="copyGitCloneCmd('${esc(r.clone_url || r.html_url)}')">Copy clone</button>` : ''}
          ${r.server_path ? `<button type="button" class="btn-notion" style="padding:4px 9px;font-size:11.2px;" onclick="copyRawText(${JSON.stringify(r.server_path).replace(/"/g, '&quot;')}, 'Đã copy đường dẫn Server!')">Copy đường dẫn</button>` : ''}
          ${r.html_url ? `<a href="${esc(r.html_url)}" target="_blank" class="btn-notion" style="padding:4px 9px;font-size:11.2px;text-decoration:none;">Mở Git ↗</a>` : ''}
          <button type="button" class="btn-notion" style="padding:4px 9px;font-size:11.2px;margin-left:auto;" onclick="openProjectUpdateSidePeek('', '${esc(r.id)}')">Lên đợt Update</button>
        </div>
      </div>
    `).join('') || `
      <div style="grid-column:1/-1;padding:24px;text-align:center;border:1px dashed var(--border);border-radius:var(--radius-lg);color:var(--text-dim);font-size:12.5px;">
        Dự án này chưa gắn Git Repo nào. <button type="button" class="btn-notion" style="margin-left:8px;" onclick="openEditItProjectModal('${esc(rootProj.id)}')">+ Gắn Repo ngay</button>
      </div>
    `;

    bodyGridHtml = `
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:14px;">
        ${repoCardsHtml}
      </div>
    `;
  }

  // 4. Unified Work Comments & Quick Dispatch Panel for this Project Tree
  const targetOptsHtml = treeNodes.map(n => `
    <option value="${esc(n.id)}" ${IT_TREE_CMT_TARGET === n.id ? 'selected' : ''}>
      ${n.parent_id ? '↳ ' : ''}[#${esc(n.code)}] ${esc(n.display_title)}
    </option>
  `).join('');

  const assigneeOptsHtml = [
    `<option value="">Tự động theo IT phụ trách</option>`,
    ...roster.map(r => `<option value="${esc(r.name)}">Giao: ${esc(r.name)}</option>`),
  ].join('');

  const openListHtml = openTreeCmts.length
    ? openTreeCmts.map(c => {
        const targetNode = pMap[c.project_id] || rootProj;
        const kMeta = IT_CMT_KIND_META[c.kind] || IT_CMT_KIND_META.task;
        return `
          <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:12px;padding:10px 12px;border-radius:9px;background:var(--bg-recessed);border:1px solid var(--border);">
            <div style="min-width:0;flex:1;">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:4px;">
                <span class="it-code-badge">#${esc(c.ref_code || 'CMT')}</span>
                <span class="pill" style="font-size:10.5px;padding:1px 7px;background:rgba(59,130,246,0.14);color:#93c5fd;">#${esc(targetNode.code)}</span>
                <span class="pill" style="font-size:10.5px;padding:1px 7px;color:${kMeta.color};background:${kMeta.bg};border:1px solid ${kMeta.border};">${esc(kMeta.label)}</span>
                <span style="font-size:11.2px;color:var(--text-muted);"><b>${esc(c.author_name)}</b>${c.assignee_name ? ` → <b style="color:#6ee7b7;">${esc(c.assignee_name)}</b>` : ''}</span>
              </div>
              <div style="font-size:12.8px;color:#f8fafc;line-height:1.48;white-space:pre-wrap;">${esc(c.content)}</div>
            </div>
            <div style="display:flex;align-items:center;gap:6px;flex-shrink:0;">
              <button type="button" class="it-anti-btn" style="padding:4px 9px;font-size:11px;" onclick="copyAntiContextNow('${esc(targetNode.id)}', '${esc(c.id)}')">
                <i data-lucide="cpu" style="width:11px;height:11px;"></i> Giao Anti
              </button>
              <button type="button" class="btn-notion" style="padding:4px 9px;font-size:11px;color:#6ee7b7;" onclick="patchItProjectCommentStatus('${esc(c.id)}', 'done')">
                ✓ Đã xong
              </button>
              <button type="button" class="btn-notion" style="padding:4px 8px;font-size:11px;" onclick="openItProjectDrawer('${esc(targetNode.id)}', false)">Chi tiết</button>
            </div>
          </div>
        `;
      }).join('')
    : `<div style="padding:12px;border-radius:8px;background:var(--bg-recessed);border:1px dashed var(--border);text-align:center;font-size:12px;color:var(--text-dim);">Hiện không có đầu việc / comment nào đang chờ xử lý trong hệ thống <b>#${esc(rootProj.code)}</b>.</div>`;

  const commentsPanelHtml = `
    <div class="home-panel" style="padding:14px 16px;display:flex;flex-direction:column;gap:11px;">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
        <div style="font-size:13.5px;font-weight:700;color:#f8fafc;display:flex;align-items:center;gap:7px;">
          <i data-lucide="message-square-text" style="width:15px;height:15px;color:#38bdf8;"></i>
          <span>Giao Việc &amp; Comment Kỹ Thuật — Hệ thống #${esc(rootProj.code)} (${openTreeCmts.length} việc mở)</span>
        </div>
        <span style="font-size:11.2px;color:var(--text-dim);">Ghi yêu cầu sửa lỗi / nâng cấp để IT nhận việc hoặc đẩy 1 chạm sang Anti</span>
      </div>

      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
        <select id="itTreeCmtTarget" class="filter-select" style="height:32px;padding:0 10px;font-size:12px;max-width:290px;" onchange="IT_TREE_CMT_TARGET=this.value">
          ${targetOptsHtml}
        </select>
        <select id="itTreeCmtAssignee" class="filter-select" style="height:32px;padding:0 10px;font-size:12px;">
          ${assigneeOptsHtml}
        </select>
        <input id="itTreeCmtInput" class="brand-input" style="flex:1;min-width:240px;height:32px;padding:0 12px;font-size:12.5px;" placeholder="Nhập nhanh đầu việc, bug hoặc yêu cầu update (Enter để đăng)..." onkeydown="if(event.key==='Enter'){event.preventDefault();submitInlineTreeProjectComment('${esc(rootProj.id)}');}">
        <button type="button" class="btn-notion primary" style="height:32px;padding:0 13px;font-size:12px;" onclick="submitInlineTreeProjectComment('${esc(rootProj.id)}')">
          <i data-lucide="send" style="width:12px;height:12px;"></i> Giao việc
        </button>
      </div>

      <div style="display:flex;flex-direction:column;gap:8px;">
        ${openListHtml}
      </div>
    </div>
  `;

  return `
    ${topNavHtml}
    ${resourcesStripHtml}
    ${bodyGridHtml}
    ${commentsPanelHtml}
  `;
}

function _buildHierarchicalProjectTableHtml(projects, repos, databases, comments, rMap, dbMap, pMap) {
  const roster = _getDevRosterList();
  const q = DEV_OV_PROJECT_SEARCH.trim().toLowerCase();
  const myName = (CURRENT_USER?.display_name || '').trim().toLowerCase();

  const cmtsByProj = {};
  comments.forEach(c => {
    (cmtsByProj[c.project_id] = cmtsByProj[c.project_id] || []).push(c);
  });

  const matchesRow = p => {
    if (IT_ROOT_FILTER && p.id !== IT_ROOT_FILTER && p.parent_id !== IT_ROOT_FILTER) return false;
    const pCmts = cmtsByProj[p.id] || [];
    const openCmts = pCmts.filter(c => c.status !== 'done');
    const ownerLow = (p.owner_name || '').toLowerCase();

    let ownerPass = true;
    if (IT_DEV_OWNER_FILTER === 'mine') {
      ownerPass = (ownerLow && ownerLow === myName) || openCmts.some(c => (c.assignee_name || '').toLowerCase() === myName);
    } else if (IT_DEV_OWNER_FILTER === 'open_comments') {
      ownerPass = openCmts.length > 0;
    } else if (IT_DEV_OWNER_FILTER === 'unassigned') {
      ownerPass = !ownerLow;
    } else if (IT_DEV_OWNER_FILTER !== 'all') {
      const targetLow = IT_DEV_OWNER_FILTER.toLowerCase();
      ownerPass = ownerLow === targetLow || openCmts.some(c => (c.assignee_name || '').toLowerCase() === targetLow);
    }
    if (!ownerPass) return false;

    if (!q) return true;
    const pRepos = (p.repo_ids || []).map(id => rMap[id]).filter(Boolean);
    const hay = [
      p.code, p.display_title, p.project_group, p.summary, p.primary_server, p.owner_name, p.data_flow,
      ...pRepos.map(r => `${r.ref_code || ''} ${r.name} ${r.account_label} ${r.server_path}`),
      ...pCmts.map(c => `${c.ref_code || ''} ${c.content} ${c.assignee_name}`),
    ].join(' ').toLowerCase();
    return hay.includes(q);
  };

  // Preserve parent header row whenever any of its children match the filter/search
  const directMatchIds = new Set(projects.filter(matchesRow).map(p => p.id));
  const visibleRows = projects.filter(p => {
    if (!p.parent_id) {
      if (directMatchIds.has(p.id)) return true;
      return (p.child_ids || []).some(cid => directMatchIds.has(cid));
    }
    if (!q && IT_DEV_OWNER_FILTER === 'all' && IT_COLLAPSED_ROOTS.has(p.parent_id)) return false;
    return directMatchIds.has(p.id) || (!q && IT_DEV_OWNER_FILTER !== 'all' && IT_DEV_OWNER_FILTER !== 'open_comments' && IT_DEV_OWNER_FILTER !== 'unassigned' && directMatchIds.has(p.parent_id) && !p.owner_name);
  });

  const rowsHtml = visibleRows.map(p => {
    const isRoot = !p.parent_id;
    const isCollapsed = isRoot && IT_COLLAPSED_ROOTS.has(p.id);
    const pRepos = (p.repo_ids || []).map(id => rMap[id]).filter(Boolean);
    const pDbs = (p.database_ids || []).map(id => dbMap[id]).filter(Boolean);
    const pCmts = cmtsByProj[p.id] || [];
    const openCmts = pCmts.filter(c => c.status !== 'done');
    const latestOpen = openCmts[0] || null;
    const linkedProjs = (p.linked_project_ids || [])
      .filter(lid => lid !== p.parent_id && !(p.child_ids || []).includes(lid))
      .map(lid => pMap[lid])
      .filter(Boolean);

    const ownerVal = p.owner_name || '';
    const ownerOpts = [
      `<option value="" ${!ownerVal ? 'selected' : ''}>-- Chưa giao --</option>`,
      ...roster.map(r => `<option value="${esc(r.name)}" ${ownerVal === r.name ? 'selected' : ''}>${esc(r.name)}</option>`),
      `<option value="__custom__">+ Nhập tên IT khác...</option>`,
    ].join('');

    return `
      <tr class="it-proj-row ${isRoot ? 'is-root' : 'is-child'}">
        <td style="min-width:300px;max-width:390px;">
          <div style="display:flex;align-items:flex-start;gap:8px;${isRoot ? '' : 'padding-left:16px;'}">
            ${isRoot
              ? ((p.children_count > 0)
                ? `<button type="button" class="it-collapse-btn" onclick="toggleItRootCollapse('${esc(p.id)}')" title="${isCollapsed ? 'Mở rộng dự án con' : 'Thu gọn dự án con'}">
                    <i data-lucide="${isCollapsed ? 'chevron-right' : 'chevron-down'}" style="width:13px;height:13px;"></i>
                  </button>`
                : `<span style="width:20px;flex-shrink:0;"></span>`)
              : `<span class="it-tree-branch" title="Dự án con thuộc ${esc(pMap[p.parent_id]?.display_title || '')}">↳</span>`
            }
            <div style="min-width:0;flex:1;">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:3px;">
                <span class="it-code-badge ${isRoot ? 'is-root' : ''}" onclick="openItProjectDrawer('${esc(p.id)}')" style="cursor:pointer;">#${esc(p.code || 'PRJ')}</span>
                <span onclick="openItProjectDrawer('${esc(p.id)}')" style="font-size:${isRoot ? '13.8px' : '13px'};font-weight:${isRoot ? '700' : '600'};color:${isRoot ? '#f8fafc' : '#e2e8f0'};cursor:pointer;line-height:1.3;">
                  ${esc(p.display_title)}
                </span>
              </div>
              <div style="font-size:11.8px;color:var(--text-muted);line-height:1.42;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">
                ${esc(p.summary || '')}
              </div>
              <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;margin-top:5px;">
                ${isRoot && p.children_count ? `<span class="pill" style="font-size:10.5px;padding:1px 7px;background:rgba(59,130,246,0.12);color:#93c5fd;">${p.children_count} dự án con</span>` : ''}
                ${isRoot ? `<button type="button" class="btn-notion" style="padding:1px 7px;font-size:10.5px;color:var(--text-muted);" onclick="openEditItProjectModal('', '${esc(p.id)}')">+ Dự án con</button>` : ''}
                ${linkedProjs.slice(0, 3).map(lp => `
                  <span onclick="openItProjectDrawer('${esc(lp.id)}')" style="cursor:pointer;font-size:10.5px;padding:1px 6px;border-radius:4px;background:rgba(56,189,248,0.08);border:1px solid rgba(56,189,248,0.22);color:#7dd3fc;" title="Liên thông với ${esc(lp.display_title)}">
                    Liên thông #${esc(lp.code)}
                  </span>
                `).join('')}
              </div>
            </div>
          </div>
        </td>

        <td style="min-width:210px;max-width:270px;">
          <div class="it-repo-chip-list">
            ${pRepos.map(r => `
              <div class="it-repo-chip ${r.needs_update ? 'needs-upd' : ''}" onclick="openDevRepoModal('${esc(r.id)}')" title="${esc(r.account_label ? r.account_label + '/' + r.name : r.name)}${r.server_path ? ' · ' + r.server_path : ''}">
                <i data-lucide="${r.is_private ? 'lock' : 'git-branch'}" style="width:11.5px;height:11.5px;color:${r.is_private ? '#fbbf24' : '#38bdf8'};flex-shrink:0;"></i>
                <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(r.name)}</span>
                ${r.needs_update ? `<span style="width:6px;height:6px;border-radius:50%;background:#f59e0b;flex-shrink:0;" title="Có commit mới chờ deploy"></span>` : ''}
              </div>
            `).join('') || `<span style="font-size:11.5px;color:var(--text-dim);">${isRoot && p.children_count ? 'Gom theo các dự án con ↓' : 'Chưa gắn Repo'}</span>`}
            <button type="button" class="btn-notion" style="padding:2px 6px;font-size:10.5px;" onclick="openEditItProjectModal('${esc(p.id)}')" title="Gắn hoặc sửa danh sách Repo của dự án này">+</button>
          </div>
        </td>

        <td style="min-width:205px;max-width:255px;">
          ${p.primary_server ? `
            <div style="font-size:11.8px;font-weight:600;color:#e2e8f0;display:flex;align-items:center;gap:5px;margin-bottom:4px;">
              <i data-lucide="server" style="width:12px;height:12px;color:#34d399;flex-shrink:0;"></i>
              <span style="line-height:1.3;">${esc(p.primary_server)}</span>
            </div>
          ` : ''}
          <div style="display:flex;flex-wrap:wrap;gap:4px;">
            ${pDbs.map(d => {
              const dotCol = d.status === 'online' ? '#34d399' : (d.status === 'offline' ? '#f87171' : '#94a3b8');
              return `
                <span onclick="openDevDatabaseModal('${esc(d.id)}')" style="cursor:pointer;display:inline-flex;align-items:center;gap:4px;padding:2px 6px;border-radius:5px;background:#0e121b;border:1px solid var(--border);font-size:10.8px;color:#cbd5e1;" title="${esc(d.name)} · ${esc(d.machine_name)}">
                  <span style="width:6px;height:6px;border-radius:50%;background:${dotCol};flex-shrink:0;"></span>
                  <strong>#${esc(d.ref_code)}</strong>
                  <span style="max-width:120px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(d.engine.split(' ')[0])}</span>
                </span>
              `;
            }).join('') || `<span style="font-size:11px;color:var(--text-dim);">—</span>`}
          </div>
        </td>

        <td style="width:165px;">
          <select class="it-owner-select ${ownerVal ? 'is-assigned' : ''}" onchange="quickAssignProjectOwner('${esc(p.id)}', this)">
            ${ownerOpts}
          </select>
        </td>

        <td style="min-width:255px;max-width:320px;">
          <div style="display:flex;flex-direction:column;gap:6px;">
            ${latestOpen ? `
              <div onclick="openItProjectDrawer('${esc(p.id)}', false)" style="cursor:pointer;padding:6px 9px;border-radius:6px;background:rgba(245,158,11,0.09);border:1px solid rgba(245,158,11,0.3);font-size:11.5px;line-height:1.38;">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:2px;">
                  <strong style="color:#fde68a;">${openCmts.length} việc đang mở · #${esc(latestOpen.ref_code)}</strong>
                  <span style="font-size:10.5px;color:#7dd3fc;">${esc(IT_CMT_STATUS_META[latestOpen.status]?.label || latestOpen.status)}</span>
                </div>
                <div style="color:#f1f5f9;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">
                  ${esc(latestOpen.content)}
                </div>
              </div>
            ` : `
              <div style="font-size:11.5px;color:var(--text-dim);">
                ${pCmts.length ? `Đã xong ${pCmts.length} việc trước đó` : 'Chưa có comment việc mở'}
              </div>
            `}

            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              <button type="button" class="btn-notion ${openCmts.length ? 'primary' : ''}" style="padding:4px 9px;font-size:11.5px;" onclick="openItProjectDrawer('${esc(p.id)}', true)">
                <i data-lucide="message-square-plus" style="width:12px;height:12px;"></i>
                Comment việc${openCmts.length ? ` (${openCmts.length})` : ''}
              </button>
              <button type="button" class="it-anti-btn" onclick="copyAntiContextNow('${esc(p.id)}', '${esc(latestOpen?.id || '')}')" title="Copy trọn bộ Repo + Server liên thông + Database + Comment của dự án này để dán cho Anti xử lý ngay">
                <i data-lucide="copy" style="width:11.5px;height:11.5px;"></i> Copy cho Anti
              </button>
            </div>
          </div>
        </td>
      </tr>
    `;
  }).join('') || `
    <tr>
      <td colspan="5" style="text-align:center;padding:34px 16px;color:var(--text-muted);">
        Không có dự án nào khớp bộ lọc hiện tại.
        <button type="button" class="btn-notion" style="margin-left:8px;" onclick="IT_DEV_OWNER_FILTER='all';IT_ROOT_FILTER='';DEV_OV_PROJECT_SEARCH='';renderDevOverviewDashboard(false);">Xem tất cả dự án</button>
      </td>
    </tr>
  `;

  return `
    <div class="it-proj-table-wrap">
      <table class="it-proj-table">
        <thead>
          <tr>
            <th>Dự án gốc &amp; Dự án con liên thông</th>
            <th>Các Repo đi kèm</th>
            <th>Server chạy &amp; Database</th>
            <th>IT Phụ trách</th>
            <th>Comment giao việc &amp; Đẩy Anti</th>
          </tr>
        </thead>
        <tbody>
          ${rowsHtml}
        </tbody>
      </table>
    </div>
  `;
}

// -----------------------------------------------------------------
// 0. IT COMMAND CENTER OVERVIEW (it_home — DEFAULT CLEAN WORKSPACE)
// -----------------------------------------------------------------
window.renderDevOverviewDashboard = async (fetchFresh = true) => {
  const mount = $('dbViewMount');
  if (!mount) return;

  _hydrateCacheFromStateFallback();
  if (fetchFresh || !DEV_GIT_CACHE.projects.length || !DEV_GIT_CACHE.repos.length) {
    await loadDevGitData(true);
  }

  const repos = DEV_GIT_CACHE.repos || [];
  const projects = DEV_GIT_CACHE.projects || [];
  const comments = DEV_GIT_CACHE.comments || [];
  const databases = DEV_GIT_CACHE.databases || [];
  const servers = DEV_GIT_CACHE.servers || [];

  // Initialize collapsed roots once so Compact Table mode starts collapsed & tidy
  if (IT_COLLAPSED_ROOTS.has('__init_collapse_all__')) {
    IT_COLLAPSED_ROOTS.clear();
    projects.filter(p => !p.parent_id && p.children_count > 0).forEach(p => IT_COLLAPSED_ROOTS.add(p.id));
  }

  const rMap = Object.fromEntries(repos.map(r => [r.id, r]));
  const dbMap = Object.fromEntries(databases.map(d => [d.id, d]));
  const pMap = Object.fromEntries(projects.map(p => [p.id, p]));

  const rootProjects = projects.filter(p => !p.parent_id || !pMap[p.parent_id]);
  const subProjects = projects.filter(p => p.parent_id && pMap[p.parent_id]);

  // LEVEL 2: DRILLED INTO A SPECIFIC ROOT SYSTEM (IDENTICAL FLOW TO CONTENT PROJECT)
  const activeRoot = IT_ROOT_FILTER ? (pMap[IT_ROOT_FILTER] || projects.find(x => x.code === IT_ROOT_FILTER)) : null;
  if (activeRoot) {
    const resolvedRoot = activeRoot.parent_id && pMap[activeRoot.parent_id] ? pMap[activeRoot.parent_id] : activeRoot;
    _syncItHeaderForContext(resolvedRoot);
    mount.innerHTML = `
      <div class="it-shell">
        ${_buildItSingleProjectWorkspaceHtml(resolvedRoot, projects, repos, databases, comments, rMap, dbMap, pMap)}
      </div>
    `;
    refreshIcons();
    return;
  }

  // LEVEL 1: CATALOGUE DỰ ÁN IT (CLEAN CARDS BY DEFAULT, OPTIONAL COMPACT TABLE)
  _syncItHeaderForContext(null);
  const pulseHtml = _buildItPulseStripHtml(rootProjects, subProjects, comments, repos, databases, servers);
  const filterBarHtml = _buildMultiDevFilterAndLiveBarHtml(rootProjects, projects, comments);
  const mainBodyHtml = IT_CATALOGUE_VIEW === 'table'
    ? _buildHierarchicalProjectTableHtml(projects, repos, databases, comments, rMap, dbMap, pMap)
    : _buildItCatalogueCardsGridHtml(rootProjects, projects, repos, databases, comments, rMap, dbMap, pMap);

  mount.innerHTML = `
    <div class="it-shell">
      ${pulseHtml}
      ${filterBarHtml}
      ${mainBodyHtml}
    </div>
  `;
  refreshIcons();
};

// -----------------------------------------------------------------
// MAIN DEV & IT WORKSPACE ROUTER (tasks | updates | repos | infra)
// -----------------------------------------------------------------
async function renderDevHubView(fetchFresh = false) {
  const mount = $('dbViewMount');
  if (!mount) return;
  await loadDevGitData(fetchFresh);

  const allTasks = STATE.dev_tasks || DEV_GIT_CACHE.tasks || [];
  const repos = DEV_GIT_CACHE.repos || [];
  const conns = DEV_GIT_CACHE.connections || [];
  const updates = DEV_GIT_CACHE.updates || [];
  const databases = DEV_GIT_CACHE.databases || [];
  const servers = DEV_GIT_CACHE.servers || [];
  const rMap = Object.fromEntries(repos.map(r => [r.id, r]));
  const uMap = Object.fromEntries((STATE.users || []).map(u => [u.id, u.display_name]));

  const navHtml = _buildTopItNavigation(DEV_MAIN_TAB, allTasks, updates, repos, databases);

  if (DEV_MAIN_TAB === 'infra') {
    mount.innerHTML = `
      <div class="it-shell">
        ${navHtml}
        ${_buildServersStatusSectionHtml(servers)}
        ${_buildDatabasesTopologySectionHtml(databases, rMap)}
      </div>
    `;
    refreshIcons();
    return;
  }

  if (DEV_MAIN_TAB === 'repos') {
    mount.innerHTML = `<div class="it-shell">${navHtml}${buildDevReposHtml(conns, repos, rMap, allTasks, updates)}</div>`;
    refreshIcons();
    return;
  }

  if (DEV_MAIN_TAB === 'updates') {
    mount.innerHTML = `<div class="it-shell">${navHtml}${buildDevUpdatesHtml(updates, repos, rMap, uMap, allTasks)}</div>`;
    refreshIcons();
    return;
  }

  mount.innerHTML = `<div class="it-shell">${navHtml}${buildDevTasksHtml(allTasks, repos, rMap, uMap)}</div>`;
  refreshIcons();
}

// -----------------------------------------------------------------
// SLIDE-OVER PROJECT WORKSPACE & COMMENT DRAWER (#devProjectPeekPanel)
// -----------------------------------------------------------------
function _ensureItProjectDrawerDom() {
  if (!$('devProjectPeekBackdrop')) {
    const bd = document.createElement('div');
    bd.id = 'devProjectPeekBackdrop';
    bd.className = 'side-peek-backdrop';
    bd.style.display = 'none';
    bd.onclick = () => closeItProjectDrawer();
    document.body.appendChild(bd);
  }
  if (!$('devProjectPeekPanel')) {
    const aside = document.createElement('aside');
    aside.id = 'devProjectPeekPanel';
    aside.className = 'side-peek-panel';
    aside.style.width = '840px';
    aside.style.maxWidth = '96vw';
    document.body.appendChild(aside);
  }
}

window.openItProjectDrawer = async (projectId, focusComment = false) => {
  if (!(DEV_GIT_CACHE.projects || []).length) await loadDevGitData(true);
  const p = (DEV_GIT_CACHE.projects || []).find(x => x.id === projectId || x.code === projectId);
  if (!p) return toast('Không tìm thấy dự án này');

  IT_ACTIVE_PROJECT_ID = p.id;
  _ensureItProjectDrawerDom();
  renderItProjectDrawerBody();

  $('devProjectPeekBackdrop').style.display = 'block';
  $('devProjectPeekPanel').classList.add('open');
  if (focusComment) {
    setTimeout(() => $('itProjCmtInput')?.focus(), 80);
  }
};

window.closeItProjectDrawer = () => {
  IT_ACTIVE_PROJECT_ID = '';
  if ($('devProjectPeekPanel')) $('devProjectPeekPanel').classList.remove('open');
  if ($('devProjectPeekBackdrop')) $('devProjectPeekBackdrop').style.display = 'none';
};

window.renderItProjectDrawerBody = () => {
  const panel = $('devProjectPeekPanel');
  if (!panel || !IT_ACTIVE_PROJECT_ID) return;

  const projects = DEV_GIT_CACHE.projects || [];
  const repos = DEV_GIT_CACHE.repos || [];
  const databases = DEV_GIT_CACHE.databases || [];
  const comments = DEV_GIT_CACHE.comments || [];
  const pMap = Object.fromEntries(projects.map(x => [x.id, x]));
  const rMap = Object.fromEntries(repos.map(x => [x.id, x]));
  const dbMap = Object.fromEntries(databases.map(x => [x.id, x]));
  const roster = _getDevRosterList();

  const p = pMap[IT_ACTIVE_PROJECT_ID];
  if (!p) return;

  const parentProj = p.parent_id ? pMap[p.parent_id] : null;
  const childProjs = (p.child_ids || []).map(cid => pMap[cid]).filter(Boolean);
  const linkedProjs = (p.linked_project_ids || [])
    .filter(lid => lid !== p.parent_id && !(p.child_ids || []).includes(lid))
    .map(lid => pMap[lid])
    .filter(Boolean);

  // Include direct repos + (if Root project) child sub-project repos for complete visibility
  const directRepoIds = new Set(p.repo_ids || []);
  const allRelRepoIds = [...directRepoIds];
  childProjs.forEach(cp => (cp.repo_ids || []).forEach(rid => { if (!allRelRepoIds.includes(rid)) allRelRepoIds.push(rid); }));
  const pRepos = allRelRepoIds.map(rid => rMap[rid]).filter(Boolean);
  const pDbs = (p.database_ids || []).map(did => dbMap[did]).filter(Boolean);

  const pComments = comments.filter(c => c.project_id === p.id);
  const activeCmts = pComments.filter(c => c.status !== 'done');
  const doneCmts = pComments.filter(c => c.status === 'done');

  const ownerVal = p.owner_name || '';
  const ownerOpts = [
    `<option value="" ${!ownerVal ? 'selected' : ''}>-- Chưa giao IT --</option>`,
    ...roster.map(r => `<option value="${esc(r.name)}" ${ownerVal === r.name ? 'selected' : ''}>${esc(r.name)}</option>`),
    `<option value="__custom__">+ Nhập tên IT khác...</option>`,
  ].join('');

  const cmtAssigneeOpts = [
    `<option value="" ${!ownerVal ? 'selected' : ''}>Theo IT phụ trách (${esc(ownerVal || 'Chưa gán')})</option>`,
    ...roster.map(r => `<option value="${esc(r.name)}" ${ownerVal === r.name ? 'selected' : ''}>Giao: ${esc(r.name)}</option>`),
  ].join('');

  const renderCommentCard = c => {
    const kMeta = IT_CMT_KIND_META[c.kind] || IT_CMT_KIND_META.task;
    const rp = c.repo_id ? rMap[c.repo_id] : null;
    const stClass = c.status === 'doing' ? 'is-doing' : (c.status === 'done' ? 'is-done' : 'is-open');
    return `
      <div class="it-cmt-card ${stClass}">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <span class="it-code-badge">#${esc(c.ref_code || 'CMT')}</span>
            <span class="pill" style="font-size:10.5px;padding:1px 7px;color:${kMeta.color};background:${kMeta.bg};border:1px solid ${kMeta.border};font-weight:700;">${esc(kMeta.label)}</span>
            <span style="font-size:11.5px;color:var(--text-muted);">
              <strong>${esc(c.author_name)}</strong>
              ${c.assignee_name ? ` → <strong style="color:#6ee7b7;">${esc(c.assignee_name)}</strong>` : ''}
            </span>
            ${rp ? `<span class="pill" style="font-size:10.5px;background:rgba(255,255,255,0.06);color:#bae6fd;">Repo: ${esc(rp.name)}</span>` : ''}
            <span style="font-size:11px;color:var(--text-dim);">${esc(_fmtShortDate(c.created_at))}</span>
          </div>

          <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;">
            <div class="it-seg-group" style="padding:2px;">
              ${Object.entries(IT_CMT_STATUS_META).map(([stKey, sm]) => `
                <button type="button" class="it-seg-btn ${c.status === stKey ? 'active' : ''}" style="padding:2px 8px;font-size:11px;" onclick="patchItProjectCommentStatus('${esc(c.id)}', '${stKey}')">
                  ${esc(sm.label)}
                </button>
              `).join('')}
            </div>
            <button type="button" class="it-anti-btn" style="padding:3px 8px;font-size:11px;" onclick="copyAntiContextNow('${esc(p.id)}', '${esc(c.id)}')" title="Copy riêng yêu cầu này + toàn bộ Repo & Server liên thông cho Anti đọc code xử lý ngay">
              <i data-lucide="cpu" style="width:11px;height:11px;"></i> Giao Anti xử lý
            </button>
            <button type="button" class="btn-notion danger" style="padding:3px 6px;font-size:10.5px;" onclick="deleteItProjectCommentItem('${esc(c.id)}')" title="Xóa comment">✕</button>
          </div>
        </div>

        <div style="font-size:13px;color:#f8fafc;line-height:1.55;white-space:pre-wrap;">${esc(c.content)}</div>

        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding-top:4px;border-top:1px solid var(--border-subtle);">
          <input id="itCmtRes_${esc(c.id)}" class="brand-input" style="flex:1;min-width:200px;padding:4px 8px;font-size:11.5px;" placeholder="Ghi chú kết quả xử lý / nhánh đã deploy..." value="${esc(c.resolution_note || '')}">
          <input id="itCmtSha_${esc(c.id)}" class="brand-input" style="width:115px;padding:4px 8px;font-size:11.5px;font-family:ui-monospace,monospace;" placeholder="Commit SHA" value="${esc(c.commit_sha || '')}">
          <button type="button" class="btn-notion" style="padding:4px 9px;font-size:11px;" onclick="saveItProjectCommentResolution('${esc(c.id)}')">
            Lưu kết quả
          </button>
        </div>
      </div>
    `;
  };

  panel.innerHTML = `
    <div style="display:flex;flex-direction:column;height:100%;background:var(--bg-surface);">
      <!-- HEADER -->
      <div style="padding:14px 18px;border-bottom:1px solid var(--border);display:flex;flex-direction:column;gap:9px;background:#0d1018;">
        <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:10px;flex-wrap:wrap;">
          <div style="min-width:0;flex:1;">
            <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;margin-bottom:4px;">
              <span class="it-code-badge ${!p.parent_id ? 'is-root' : ''}">#${esc(p.code)}</span>
              ${parentProj ? `
                <span onclick="openItProjectDrawer('${esc(parentProj.id)}')" style="cursor:pointer;font-size:11.5px;color:#93c5fd;">
                  Thuộc: <strong>[${esc(parentProj.code)}] ${esc(parentProj.display_title)}</strong> ↗
                </span>
              ` : `<span style="font-size:11px;font-weight:700;color:#6ee7b7;text-transform:uppercase;">Dự án gốc</span>`}
            </div>
            <h3 style="margin:0;font-size:16.5px;font-weight:700;color:#f8fafc;line-height:1.3;">${esc(p.display_title)}</h3>
          </div>

          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <button type="button" class="it-anti-btn" onclick="copyAntiContextNow('${esc(p.id)}')" title="Copy trọn bộ sơ đồ Server liên thông + Repo + Database + các Comment mở cho Anti">
              <i data-lucide="cpu" style="width:13px;height:13px;"></i> Copy Context Cho Anti
            </button>
            <button type="button" class="btn-notion" style="padding:5px 9px;font-size:11.5px;" onclick="openEditItProjectModal('${esc(p.id)}')">
              <i data-lucide="settings-2" style="width:12px;height:12px;"></i> Cấu hình
            </button>
            <button type="button" class="btn-notion" style="padding:5px 9px;font-size:11.5px;" onclick="closeItProjectDrawer()">Đóng ✕</button>
          </div>
        </div>

        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;font-size:12px;">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span style="color:var(--text-dim);">IT phụ trách dự án:</span>
            <select class="it-owner-select ${ownerVal ? 'is-assigned' : ''}" onchange="quickAssignProjectOwner('${esc(p.id)}', this)">
              ${ownerOpts}
            </select>
            ${p.primary_server ? `<span class="it-machine-badge ${_machineBadgeClass(p.primary_server)}"><i data-lucide="server" style="width:11px;height:11px;"></i> ${esc(p.primary_server)}</span>` : ''}
          </div>
          <button type="button" class="btn-notion" style="padding:3px 9px;font-size:11px;" onclick="openMultiProjectAntiModal(['${esc(p.id)}'])">
            <i data-lucide="git-merge" style="width:11.5px;height:11.5px;"></i> Chọn phối hợp cùng Dự án khác...
          </button>
        </div>
      </div>

      <!-- SCROLLABLE BODY -->
      <div style="flex:1;overflow-y:auto;padding:16px 18px;display:flex;flex-direction:column;gap:18px;">

        <!-- SECTION 1: PROJECT WORK COMMENTS -->
        <section style="display:flex;flex-direction:column;gap:10px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <div style="font-size:13.5px;font-weight:700;color:#f8fafc;display:flex;align-items:center;gap:7px;">
              <i data-lucide="message-square-text" style="width:15px;height:15px;color:#38bdf8;"></i>
              Comment Giao Việc &amp; Yêu Cầu Update Dự Án (${activeCmts.length} đang mở)
            </div>
            <span style="font-size:11px;color:var(--text-dim);">Để lại comment tại đây là IT thấy ngay hoặc bấm đẩy cho Anti xử lý</span>
          </div>

          <div class="it-cmt-composer">
            <textarea id="itProjCmtInput" class="notion-textarea-canvas" style="min-height:74px;padding:10px 12px;font-size:13px;" placeholder="Ghi đầu việc cần làm, tính năng cần update hoặc lỗi cần sửa cho dự án này... (Nhấn Ctrl + Enter để gửi nhanh)" onkeydown="if((event.ctrlKey||event.metaKey)&&event.key==='Enter'){event.preventDefault();submitItProjectComment();}"></textarea>
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                ${Object.entries(IT_CMT_KIND_META).map(([k, km]) => `
                  <button type="button" class="cat-staff-pill ${IT_CMT_DRAFT_KIND === k ? 'active' : ''}" style="padding:3px 9px;font-size:11px;" onclick="IT_CMT_DRAFT_KIND='${k}';renderItProjectDrawerBody();setTimeout(()=>$('itProjCmtInput')?.focus(),20);">
                    ${esc(km.label)}
                  </button>
                `).join('')}
                <select id="itProjCmtAssignee" class="filter-select" style="padding:4px 8px;font-size:11.5px;">
                  ${cmtAssigneeOpts}
                </select>
                ${pRepos.length > 1 ? `
                  <select id="itProjCmtRepo" class="filter-select" style="padding:4px 8px;font-size:11.5px;">
                    <option value="">-- Mọi Repo trong dự án --</option>
                    ${pRepos.map(r => `<option value="${esc(r.id)}">${esc(r.name)}</option>`).join('')}
                  </select>
                ` : ''}
              </div>
              <button type="button" class="btn-notion primary" style="padding:6px 13px;font-size:12px;" onclick="submitItProjectComment()">
                <i data-lucide="send" style="width:12px;height:12px;"></i> Giao việc / Đăng Comment
              </button>
            </div>
          </div>

          <div style="display:flex;flex-direction:column;gap:8px;">
            ${activeCmts.length
              ? activeCmts.map(renderCommentCard).join('')
              : `<div style="padding:14px;border:1px dashed var(--border);border-radius:var(--radius-md);text-align:center;font-size:12px;color:var(--text-dim);">Dự án này hiện không có comment công việc nào đang chờ xử lý.</div>`
            }
            ${doneCmts.length ? `
              <div>
                <button type="button" class="btn-notion" style="font-size:11.5px;padding:3px 9px;" onclick="IT_SHOW_DONE_COMMENTS=!IT_SHOW_DONE_COMMENTS;renderItProjectDrawerBody();">
                  <i data-lucide="${IT_SHOW_DONE_COMMENTS ? 'chevron-down' : 'chevron-right'}" style="width:12px;height:12px;"></i>
                  Lịch sử việc đã hoàn thành (${doneCmts.length})
                </button>
                ${IT_SHOW_DONE_COMMENTS ? `<div style="display:flex;flex-direction:column;gap:8px;margin-top:8px;">${doneCmts.map(renderCommentCard).join('')}</div>` : ''}
              </div>
            ` : ''}
          </div>
        </section>

        <!-- SECTION 2: ACCOMPANYING GIT REPOS -->
        <section style="display:flex;flex-direction:column;gap:9px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <div style="font-size:13.5px;font-weight:700;color:#f8fafc;display:flex;align-items:center;gap:7px;">
              <i data-lucide="folder-git-2" style="width:15px;height:15px;color:#34d399;"></i>
              Các Git Repository Đi Kèm Dự Án (${pRepos.length})
            </div>
            <div style="display:flex;gap:6px;">
              <button type="button" class="btn-notion" style="padding:3px 9px;font-size:11px;" onclick="openEditItProjectModal('${esc(p.id)}')">Gắn Repo có sẵn</button>
              <button type="button" class="btn-notion" style="padding:3px 9px;font-size:11px;" onclick="openDevRepoModal('', '${esc(p.project_group)}')">+ Tạo Repo mới</button>
            </div>
          </div>

          <div style="display:flex;flex-direction:column;gap:8px;">
            ${pRepos.map(r => `
              <div style="background:#10141f;border:1px solid ${r.needs_update ? 'rgba(245,158,11,0.42)' : 'var(--border)'};border-radius:var(--radius-md);padding:10px 12px;display:flex;flex-direction:column;gap:6px;">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                    ${r.ref_code ? `<span class="it-ref-code repo" style="font-size:10.5px;">#${esc(r.ref_code)}</span>` : ''}
                    <strong style="font-size:13.5px;color:#f8fafc;">${esc(r.name)}</strong>
                    <span class="pill" style="font-size:10.5px;background:rgba(255,255,255,0.06);color:var(--text-muted);">${esc(r.provider || 'git')}${r.account_label ? ` / ${esc(r.account_label)}` : ''}</span>
                    ${!directRepoIds.has(r.id) ? `<span class="pill" style="font-size:10px;background:rgba(59,130,246,0.12);color:#93c5fd;">Repo dự án con</span>` : ''}
                    ${r.needs_update ? `<span class="it-update-alert-pill" style="font-size:10px;">Có commit mới</span>` : ''}
                  </div>
                  <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;">
                    ${(r.clone_url || r.html_url) ? `<button type="button" class="btn-notion" style="padding:3px 7px;font-size:11px;" onclick="copyGitCloneCmd('${esc(r.clone_url || r.html_url)}')">Copy clone</button>` : ''}
                    ${r.update_commands ? `<button type="button" class="btn-notion" style="padding:3px 7px;font-size:11px;color:#6ee7b7;" onclick="copyRawText(${JSON.stringify(r.update_commands).replace(/"/g, '&quot;')}, 'Đã copy lệnh Deploy/Update!')">Copy lệnh Update</button>` : ''}
                    <button type="button" class="btn-notion" style="padding:3px 7px;font-size:11px;" onclick="openProjectUpdateSidePeek('', '${esc(r.id)}')">Lên đợt Update</button>
                    ${r.html_url ? `<a href="${esc(r.html_url)}" target="_blank" class="btn-notion" style="padding:3px 7px;font-size:11px;text-decoration:none;">Git ↗</a>` : ''}
                    <button type="button" class="btn-notion" style="padding:3px 7px;font-size:11px;" onclick="openDevRepoModal('${esc(r.id)}')"><i data-lucide="settings-2" style="width:11px;height:11px;"></i></button>
                  </div>
                </div>
                ${r.server_path ? `
                  <div style="font-size:11.5px;font-family:ui-monospace,monospace;color:#bae6fd;display:flex;align-items:center;justify-content:space-between;gap:8px;background:#0b0e16;padding:4px 8px;border-radius:5px;">
                    <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(r.server_path)}</span>
                    <button type="button" class="btn-notion" style="padding:1px 6px;font-size:10px;flex-shrink:0;" onclick="copyRawText(${JSON.stringify(r.server_path).replace(/"/g, '&quot;')}, 'Đã copy đường dẫn!')">Copy path</button>
                  </div>
                ` : ''}
                ${r.last_commit_sha ? `
                  <div style="font-size:11px;color:var(--text-dim);">
                    Commit mới nhất: <code style="color:#93c5fd;">${esc(r.last_commit_sha.slice(0, 7))}</code> — ${esc(r.last_commit_msg || '')}
                  </div>
                ` : ''}
              </div>
            `).join('') || `<div style="font-size:12px;color:var(--text-dim);">Chưa gắn Repo nào cho dự án này.</div>`}
          </div>
        </section>

        <!-- SECTION 3: CROSS-SERVER ARCHITECTURE, LINKED PROJECTS & DATABASES -->
        <section style="display:flex;flex-direction:column;gap:9px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <div style="font-size:13.5px;font-weight:700;color:#f8fafc;display:flex;align-items:center;gap:7px;">
              <i data-lucide="network" style="width:15px;height:15px;color:#fcd34d;"></i>
              Bản Đồ Liên Thông Server, Port &amp; Database (Hồ sơ kỹ thuật cho Anti &amp; Dev)
            </div>
            <button type="button" class="btn-notion" style="padding:3px 9px;font-size:11px;" onclick="openEditItProjectModal('${esc(p.id)}')">Sửa sơ đồ liên thông</button>
          </div>

          ${p.summary ? `<div style="font-size:12.5px;color:var(--text-muted);line-height:1.5;">${esc(p.summary)}</div>` : ''}
          ${p.data_flow ? `
            <div style="padding:8px 11px;border-radius:var(--radius-md);background:#10141f;border:1px solid var(--border);font-size:12px;color:#bae6fd;">
              <strong>Luồng dữ liệu:</strong> ${esc(p.data_flow)}
            </div>
          ` : ''}
          ${p.connection_spec ? `<div class="it-conn-spec-box">${esc(p.connection_spec)}</div>` : ''}

          ${(childProjs.length || linkedProjs.length) ? `
            <div style="display:flex;flex-direction:column;gap:6px;">
              <div style="font-size:11px;font-weight:700;color:var(--text-dim);text-transform:uppercase;">Các Dự án con &amp; Dự án kết nối liên thông (Bấm để chuyển nhanh):</div>
              <div style="display:flex;flex-wrap:wrap;gap:6px;">
                ${childProjs.map(cp => `
                  <button type="button" class="btn-notion" style="padding:4px 9px;font-size:11.5px;border-color:rgba(96,165,250,0.35);color:#dbeafe;" onclick="openItProjectDrawer('${esc(cp.id)}')">
                    ↳ [${esc(cp.code)}] ${esc(cp.display_title)}
                  </button>
                `).join('')}
                ${linkedProjs.map(lp => `
                  <button type="button" class="btn-notion" style="padding:4px 9px;font-size:11.5px;border-color:rgba(56,189,248,0.3);color:#bae6fd;" onclick="openItProjectDrawer('${esc(lp.id)}')">
                    ⇄ [${esc(lp.code)}] ${esc(lp.display_title)}
                  </button>
                `).join('')}
              </div>
            </div>
          ` : ''}

          ${pDbs.length ? `
            <div style="display:flex;flex-direction:column;gap:6px;">
              <div style="font-size:11px;font-weight:700;color:var(--text-dim);text-transform:uppercase;">Database của dự án &amp; Máy lưu trữ:</div>
              <div style="display:flex;flex-wrap:wrap;gap:6px;">
                ${pDbs.map(d => `
                  <div onclick="openDevDatabaseModal('${esc(d.id)}')" style="cursor:pointer;padding:6px 10px;border-radius:6px;background:#10141f;border:1px solid var(--border);font-size:11.5px;display:flex;align-items:center;gap:7px;">
                    <span class="it-code-badge">#${esc(d.ref_code)}</span>
                    <div>
                      <div style="font-weight:700;color:#f8fafc;">${esc(d.name)}</div>
                      <div style="font-size:10.8px;color:var(--text-muted);">${esc(d.machine_name)} · ${esc(d.engine)}</div>
                    </div>
                    ${_renderStatusBadge(d.status, d.latency_ms)}
                  </div>
                `).join('')}
              </div>
            </div>
          ` : ''}
        </section>

      </div>
    </div>
  `;
  refreshIcons();
};

window.submitItProjectComment = async () => {
  if (!IT_ACTIVE_PROJECT_ID) return;
  const txt = ($('itProjCmtInput')?.value || '').trim();
  if (!txt) return toast('Vui lòng nhập nội dung comment công việc!');
  const assignee_name = $('itProjCmtAssignee')?.value || '';
  const repo_id = $('itProjCmtRepo')?.value || '';
  try {
    const created = await req(`/api/dev/projects/${IT_ACTIVE_PROJECT_ID}/comments`, {
      method: 'POST',
      body: JSON.stringify({
        content: txt,
        kind: IT_CMT_DRAFT_KIND,
        assignee_name,
        repo_id,
      }),
    });
    if ($('itProjCmtInput')) $('itProjCmtInput').value = '';
    toast(`Đã đăng #${created.ref_code}${created.assignee_name ? ' giao cho ' + created.assignee_name : ''}!`);
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

window.patchItProjectCommentStatus = async (cid, nextStatus) => {
  try {
    const res_note = $(`itCmtRes_${cid}`)?.value;
    const sha = $(`itCmtSha_${cid}`)?.value;
    const payload = { status: nextStatus };
    if (res_note !== undefined) payload.resolution_note = res_note.trim();
    if (sha !== undefined) payload.commit_sha = sha.trim();
    const upd = await req(`/api/dev/comments/${cid}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
    toast(`#${upd.ref_code} -> ${IT_CMT_STATUS_META[nextStatus]?.label || nextStatus}`);
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

window.saveItProjectCommentResolution = async cid => {
  try {
    const resolution_note = ($(`itCmtRes_${cid}`)?.value || '').trim();
    const commit_sha = ($(`itCmtSha_${cid}`)?.value || '').trim();
    await req(`/api/dev/comments/${cid}`, {
      method: 'PATCH',
      body: JSON.stringify({ resolution_note, commit_sha }),
    });
    toast('Đã lưu ghi chú xử lý & mã commit!');
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

window.deleteItProjectCommentItem = async cid => {
  if (!confirm('Xóa comment công việc này?')) return;
  try {
    await req(`/api/dev/comments/${cid}`, { method: 'DELETE' });
    toast('Đã xóa comment');
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

// -----------------------------------------------------------------
// CREATE / EDIT HIERARCHICAL PROJECT & MULTI-PROJECT ANTI MODAL
// -----------------------------------------------------------------
window.openEditItProjectModal = (projectId = '', presetParentId = '') => {
  const projects = DEV_GIT_CACHE.projects || [];
  const repos = DEV_GIT_CACHE.repos || [];
  const dbs = DEV_GIT_CACHE.databases || [];
  const roster = _getDevRosterList();

  const p = projectId
    ? projects.find(x => x.id === projectId || x.code === projectId || x.project_group === projectId)
    : null;
  const roots = projects.filter(x => !x.parent_id && x.id !== p?.id);
  const effParent = p ? (p.parent_id || '') : presetParentId;
  const selRepos = new Set(p?.repo_ids || []);
  const selDbs = new Set(p?.database_ids || []);
  const selLinked = new Set(p?.linked_project_ids || []);

  openQuickModal(p ? `Cấu Hình Dự Án & Liên Thông: [${p.code}] ${p.display_title}` : (presetParentId ? 'Thêm Dự Án Con Liên Thông' : 'Tạo Dự Án / Dự Án Con Mới'), `
    <input id="qmItProjId" type="hidden" value="${esc(p?.id || '')}">
    <div style="display:grid;grid-template-columns:110px 1.5fr 1fr;gap:8px;">
      <input id="qmItProjCode" class="brand-input" placeholder="Mã (PRJ-06)" value="${esc(p?.code || '')}">
      <input id="qmItProjTitle" class="brand-input" placeholder="Tên Dự án / Dự án con" value="${esc(p?.display_title || '')}">
      <input id="qmItProjOwner" class="brand-input" list="qmItRosterDatalist" placeholder="IT phụ trách (vd: IT Đạt)" value="${esc(p?.owner_name || '')}">
      <datalist id="qmItRosterDatalist">
        ${roster.map(r => `<option value="${esc(r.name)}"></option>`).join('')}
      </datalist>
    </div>

    <div style="display:grid;grid-template-columns:1fr 1fr 0.8fr;gap:8px;">
      <select id="qmItProjParent" class="filter-select">
        <option value="">— Là Dự án gốc (Root Project) —</option>
        ${roots.map(rt => `<option value="${esc(rt.id)}" ${effParent === rt.id ? 'selected' : ''}>↳ Dự án con của: [${esc(rt.code)}] ${esc(rt.display_title)}</option>`).join('')}
      </select>
      <input id="qmItProjServer" class="brand-input" placeholder="Server & Port chạy (vd: Xeon 192.168.1.140:8896)" value="${esc(p?.primary_server || '')}">
      <input id="qmItProjGroup" class="brand-input" placeholder="Nhóm (vd: Content Hub)" value="${esc(p?.project_group || '')}">
    </div>

    <textarea id="qmItProjSummary" class="notion-textarea-canvas" style="min-height:58px;font-size:12.5px;" placeholder="Tóm tắt ngắn gọn chức năng của dự án...">${esc(p?.summary || '')}</textarea>
    <input id="qmItProjFlow" class="brand-input" placeholder="Luồng dữ liệu (vd: Máy shopeepc :8080 <-> Hub Proxy /ext-tool/keyword/*)" value="${esc(p?.data_flow || '')}">

    <div>
      <div style="font-size:11px;font-weight:700;color:#7dd3fc;margin-bottom:4px;">THÔNG SỐ LIÊN THÔNG SERVER, THƯ MỤC &amp; LỆNH DEPLOY CHO ANTI ĐỌC CODE:</div>
      <textarea id="qmItProjConnSpec" class="notion-textarea-canvas" style="min-height:92px;font-family:ui-monospace,Consolas,monospace;font-size:11.8px;" placeholder="- Server chạy: ...\n- Thư mục trên Xeon / Máy Dev: ...\n- Cổng Reverse Proxy / API nối với dự án khác: ...">${esc(p?.connection_spec || '')}</textarea>
    </div>

    ${repos.length ? `
      <div>
        <div style="font-size:11px;font-weight:600;color:var(--text-muted);margin-bottom:4px;">Các Git Repo đi kèm dự án này:</div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;max-height:84px;overflow-y:auto;">
          ${repos.map(r => `
            <label class="perm-chip" style="font-size:11px;padding:2px 8px;">
              <input type="checkbox" class="qm-itproj-repo-cb" value="${esc(r.id)}" ${selRepos.has(r.id) ? 'checked' : ''}>
              <span>${esc(r.name)}</span>
            </label>
          `).join('')}
        </div>
      </div>
    ` : ''}

    <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;">
      <div>
        <div style="font-size:11px;font-weight:600;color:var(--text-muted);margin-bottom:4px;">Database sử dụng:</div>
        <div style="display:flex;gap:5px;flex-wrap:wrap;max-height:76px;overflow-y:auto;">
          ${dbs.map(d => `
            <label class="perm-chip" style="font-size:11px;padding:2px 7px;">
              <input type="checkbox" class="qm-itproj-db-cb" value="${esc(d.id)}" ${selDbs.has(d.id) ? 'checked' : ''}>
              <span>#${esc(d.ref_code)} ${esc(d.name)}</span>
            </label>
          `).join('')}
        </div>
      </div>
      <div>
        <div style="font-size:11px;font-weight:600;color:var(--text-muted);margin-bottom:4px;">Liên thông API/Server với Dự án khác:</div>
        <div style="display:flex;gap:5px;flex-wrap:wrap;max-height:76px;overflow-y:auto;">
          ${projects.filter(x => x.id !== p?.id).map(o => `
            <label class="perm-chip" style="font-size:11px;padding:2px 7px;">
              <input type="checkbox" class="qm-itproj-link-cb" value="${esc(o.id)}" ${selLinked.has(o.id) ? 'checked' : ''}>
              <span>[${esc(o.code)}] ${esc(o.display_title)}</span>
            </label>
          `).join('')}
        </div>
      </div>
    </div>

    <div style="display:flex;justify-content:space-between;align-items:center;margin-top:6px;">
      ${p ? `<button type="button" class="btn-notion danger" onclick="deleteItProjectItem('${esc(p.id)}', '${esc(p.display_title)}')">Xóa Dự án</button>` : '<span></span>'}
      <div style="display:flex;gap:8px;">
        <button type="button" class="btn-notion" onclick="closeQuickModal()">Hủy</button>
        <button type="button" class="btn-notion primary" onclick="saveEditItProjectModal()">Lưu Dự Án</button>
      </div>
    </div>
  `);
};

window.openEditProjectSummaryModal = projectGroup => openEditItProjectModal(projectGroup);

window.saveEditItProjectModal = async () => {
  const title = ($('qmItProjTitle')?.value || '').trim();
  if (!title) return toast('Tên Dự án không được để trống!');
  const ownerName = ($('qmItProjOwner')?.value || '').trim();
  const matchedRoster = _getDevRosterList().find(r => r.name.toLowerCase() === ownerName.toLowerCase());
  const body = {
    id: ($('qmItProjId')?.value || '').trim(),
    code: ($('qmItProjCode')?.value || '').trim(),
    display_title: title,
    owner_name: ownerName,
    owner_user_id: matchedRoster?.user_id || '',
    parent_id: ($('qmItProjParent')?.value || '').trim(),
    primary_server: ($('qmItProjServer')?.value || '').trim(),
    project_group: ($('qmItProjGroup')?.value || '').trim() || title,
    summary: ($('qmItProjSummary')?.value || '').trim(),
    data_flow: ($('qmItProjFlow')?.value || '').trim(),
    connection_spec: ($('qmItProjConnSpec')?.value || '').trim(),
    repo_ids: [...document.querySelectorAll('.qm-itproj-repo-cb:checked')].map(el => el.value),
    database_ids: [...document.querySelectorAll('.qm-itproj-db-cb:checked')].map(el => el.value),
    linked_project_ids: [...document.querySelectorAll('.qm-itproj-link-cb:checked')].map(el => el.value),
  };
  try {
    const saved = await req('/api/dev/projects/save', { method: 'POST', body: JSON.stringify(body) });
    closeQuickModal();
    toast(`Đã lưu dự án [${saved.code}] ${saved.display_title}!`);
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

window.deleteItProjectItem = async (pid, title) => {
  if (!confirm(`Xóa dự án "${title}"? (Các Repo trong kho Git vẫn được giữ nguyên)`)) return;
  try {
    await req(`/api/dev/projects/${pid}`, { method: 'DELETE' });
    closeQuickModal();
    if (IT_ACTIVE_PROJECT_ID === pid) closeItProjectDrawer();
    toast('Đã xóa dự án');
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

window.openMultiProjectAntiModal = (presetIds = []) => {
  const projects = DEV_GIT_CACHE.projects || [];
  const defaultSet = new Set(presetIds.length ? presetIds : ['prj_ops_hub_root', 'prj_sub_keyword_tool']);

  openQuickModal('Phối Hợp Liên Thông Đa Dự Án Cho Anti Đọc & Code Tổng Thể', `
    <div style="font-size:12.5px;color:var(--text-muted);line-height:1.45;">
      Tích chọn 2 hoặc nhiều dự án cần phối hợp (ví dụ: <strong>Khải Hoàn Ops Hub</strong> + <strong>Keyword Tool</strong> hoặc <strong>Ops Hub</strong> + <strong>Meta Ads</strong>). Hệ thống tự gom toàn bộ đường dẫn Repo, IP/Port Server chạy ở máy nào, cổng Reverse Proxy, Database và các Comment việc đang mở thành 1 bản chỉ dẫn chuẩn cho Anti.
    </div>
    <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:6px;max-height:210px;overflow-y:auto;padding:8px;background:#0d1018;border:1px solid var(--border);border-radius:var(--radius-md);">
      ${projects.map(p => `
        <label style="display:flex;align-items:center;gap:7px;padding:5px 8px;border-radius:6px;background:${p.parent_id ? 'transparent' : 'rgba(59,130,246,0.08)'};cursor:pointer;font-size:12px;">
          <input type="checkbox" class="qm-anti-proj-cb" value="${esc(p.id)}" ${defaultSet.has(p.id) ? 'checked' : ''} onchange="refreshMultiProjectAntiPreview()">
          <span>${p.parent_id ? '↳ ' : ''}<strong>[${esc(p.code)}]</strong> ${esc(p.display_title)}</span>
        </label>
      `).join('')}
    </div>
    <input id="qmAntiExtraNote" class="brand-input" placeholder="Yêu cầu phối hợp cụ thể cho Anti (tùy chọn, vd: Nối API Keyword Tool từ shopeepc:8080 sang bảng Shopee trên Hub...)" oninput="refreshMultiProjectAntiPreview()">
    <textarea id="qmAntiPreviewBox" class="notion-textarea-canvas" style="min-height:185px;font-family:ui-monospace,Consolas,monospace;font-size:11.5px;" readonly placeholder="Đang tổng hợp sơ đồ kiến trúc liên thông..."></textarea>
    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px;">
      <button type="button" class="btn-notion" onclick="closeQuickModal()">Đóng</button>
      <button type="button" class="btn-notion primary" onclick="copyMultiProjectAntiPrompt()">
        <i data-lucide="copy"></i> Copy Toàn Bộ Lệnh Cho Anti
      </button>
    </div>
  `);
  refreshIcons();
  refreshMultiProjectAntiPreview();
};

window.refreshMultiProjectAntiPreview = async () => {
  const ids = [...document.querySelectorAll('.qm-anti-proj-cb:checked')].map(el => el.value);
  const extra = ($('qmAntiExtraNote')?.value || '').trim();
  const box = $('qmAntiPreviewBox');
  if (!box) return;
  if (!ids.length) {
    box.value = 'Hãy tích chọn ít nhất 1 dự án ở trên.';
    return;
  }
  try {
    const res = await req('/api/dev/anti-context', {
      method: 'POST',
      body: JSON.stringify({ projects: ids, extra_instruction: extra, include_linked: true }),
    });
    if ($('qmAntiPreviewBox')) $('qmAntiPreviewBox').value = res.anti_prompt || '';
  } catch (e) {
    box.value = 'Lỗi: ' + e.message;
  }
};

window.copyMultiProjectAntiPrompt = async () => {
  const txt = ($('qmAntiPreviewBox')?.value || '').trim();
  await copyRawText(txt, 'Đã copy trọn bộ hồ sơ phối hợp Đa Dự Án cho Anti!');
  closeQuickModal();
};

window.openDevDatabaseModal = (dbId = '') => {
  const dbs = DEV_GIT_CACHE.databases || [];
  const repos = DEV_GIT_CACHE.repos || [];
  const d = dbId ? dbs.find(x => x.id === dbId) : null;
  const linked = new Set(d?.linked_repos || []);

  openQuickModal(d ? `Cấu Hình & Vị Trí Database: ${d.name} (#${d.ref_code || ''})` : 'Đăng Ký Database Mới Vào Bản Đồ Giám Sát', `
    <input id="qmDbId" type="hidden" value="${esc(d?.id || '')}">
    <div style="display:grid;grid-template-columns:1.3fr 1fr;gap:8px;">
      <input id="qmDbName" class="brand-input" placeholder="Tên Database (vd: Pharma POS Database)" value="${esc(d?.name || '')}">
      <input id="qmDbEngine" class="brand-input" placeholder="Engine (vd: Supabase PostgreSQL 17, SQLite WAL, MySQL)" value="${esc(d?.engine || 'PostgreSQL 17')}">
    </div>
    <div style="display:grid;grid-template-columns:1.2fr 0.9fr 0.6fr;gap:8px;">
      <input id="qmDbMachine" class="brand-input" placeholder="Đặt ở Máy nào (vd: Server Xeon (192.168.1.140))" value="${esc(d?.machine_name || 'Server Xeon (192.168.1.140)')}">
      <input id="qmDbHost" class="brand-input" placeholder="IP / Hostname (192.168.1.140)" value="${esc(d?.host_ip || '192.168.1.140')}">
      <input id="qmDbPort" type="number" class="brand-input" placeholder="Port (5432)" value="${d?.port || ''}">
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <input id="qmDbGroup" class="brand-input" placeholder="Thuộc Dự án (vd: POS & Cửa Hàng)" value="${esc(d?.project_group || 'POS & Cửa Hàng')}">
      <input id="qmDbAdminUrl" class="brand-input" placeholder="Link quản trị DB (vd: http://192.168.1.140:8080)" value="${esc(d?.admin_url || '')}">
    </div>
    <input id="qmDbPath" class="brand-input" style="font-family:ui-monospace,monospace;" placeholder="Đường dẫn file / Docker container (vd: Docker: spapos-db :5433 · Pooler :6544)" value="${esc(d?.storage_path || '')}">
    <div style="display:grid;grid-template-columns:150px 1fr;gap:8px;">
      <select id="qmDbProbeKind" class="filter-select">
        ${[
          ['tcp', 'Quét TCP Port'],
          ['http', 'Quét HTTP/HTTPS'],
          ['sqlite_local', 'SQLite Nội bộ Hub'],
          ['agent', 'Agent Heartbeat'],
          ['workstation', 'Máy trạm Local'],
        ].map(([k, lbl]) => `<option value="${k}" ${(d?.probe_kind || 'tcp') === k ? 'selected' : ''}>${lbl}</option>`).join('')}
      </select>
      <input id="qmDbProbeTarget" class="brand-input" placeholder="Đích kiểm tra Live (vd: 5432 hoặc 192.168.1.140:5433 hoặc https://...)" value="${esc(d?.probe_target || '')}">
    </div>
    ${repos.length ? `
      <div>
        <div style="font-size:11px;font-weight:600;color:var(--text-muted);margin-bottom:4px;">Các Repo đọc / ghi vào Database này:</div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;max-height:86px;overflow-y:auto;">
          ${repos.map(r => `
            <label class="perm-chip" style="font-size:11px;padding:2px 7px;">
              <input type="checkbox" class="qm-db-repo-cb" value="${esc(r.id)}" ${linked.has(r.id) ? 'checked' : ''}>
              <span>${esc(r.name)}</span>
            </label>
          `).join('')}
        </div>
      </div>
    ` : ''}
    <textarea id="qmDbNotes" class="notion-textarea-canvas" style="min-height:66px;font-size:12px;" placeholder="Mô tả bảng dữ liệu chính, cơ chế backup, lưu ý khi migration...">${esc(d?.notes || '')}</textarea>
    <div style="display:flex;justify-content:space-between;align-items:center;margin-top:6px;">
      ${d ? `<button class="btn-notion danger" onclick="deleteDevDatabaseItem('${esc(d.id)}', '${esc(d.name)}')">Xóa DB</button>` : '<span></span>'}
      <div style="display:flex;gap:8px;">
        <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
        <button class="btn-notion primary" onclick="saveDevDatabaseModal()">Lưu &amp; Kiểm Tra Kết Nối</button>
      </div>
    </div>
  `);
};

window.saveDevDatabaseModal = async () => {
  const id = $('qmDbId')?.value || '';
  const linked_repos = [...document.querySelectorAll('.qm-db-repo-cb:checked')].map(cb => cb.value);
  const body = {
    id,
    name: ($('qmDbName')?.value || '').trim(),
    engine: ($('qmDbEngine')?.value || '').trim(),
    machine_name: ($('qmDbMachine')?.value || '').trim(),
    host_ip: ($('qmDbHost')?.value || '').trim(),
    port: Number($('qmDbPort')?.value || 0),
    project_group: ($('qmDbGroup')?.value || '').trim() || 'Chung',
    admin_url: ($('qmDbAdminUrl')?.value || '').trim(),
    storage_path: ($('qmDbPath')?.value || '').trim(),
    probe_kind: $('qmDbProbeKind')?.value || 'tcp',
    probe_target: ($('qmDbProbeTarget')?.value || '').trim(),
    linked_repos,
    notes: ($('qmDbNotes')?.value || '').trim(),
  };
  if (!body.name) return toast('Tên Database không được để trống!');
  try {
    await req(id ? `/api/dev/databases/${id}` : '/api/dev/databases', {
      method: id ? 'PATCH' : 'POST',
      body: JSON.stringify(body),
    });
    closeQuickModal();
    toast('Đã lưu thông tin Database & cập nhật trạng thái kết nối!');
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

window.deleteDevDatabaseItem = async (dbId, name) => {
  if (!confirm(`Xóa Database "${name}" khỏi danh sách giám sát?`)) return;
  try {
    await req(`/api/dev/databases/${dbId}`, { method: 'DELETE' });
    closeQuickModal();
    toast('Đã xóa Database khỏi danh sách');
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

// -----------------------------------------------------------------
// TAB 1: ĐẦU VIỆC IT & QUY TRÌNH LÀM THEO TỪNG BƯỚC (RUNBOOK / KANBAN / TABLE)
// -----------------------------------------------------------------
function buildDevTasksHtml(allTasks, repos, rMap, uMap) {
  const myId = CURRENT_USER?.id || '';
  const q = DEV_FILTER_SEARCH.trim().toLowerCase();
  const projectGroups = Array.from(new Set([
    ...repos.map(r => r.project_group || 'Chung'),
    ...allTasks.map(t => t.module || 'Content Hub'),
  ])).sort((a, b) => a.localeCompare(b, 'vi'));

  const tasks = allTasks.filter(t => {
    if (DEV_FILTER_MODULE && t.module !== DEV_FILTER_MODULE) return false;
    if (DEV_FILTER_TYPE && t.task_type !== DEV_FILTER_TYPE) return false;
    if (DEV_FILTER_REPO && t.repo_id !== DEV_FILTER_REPO && !(t.related_repos || []).includes(DEV_FILTER_REPO)) return false;
    if (DEV_FILTER_ASSIGNEE === 'mine' && t.assignee_id !== myId) return false;
    if (DEV_FILTER_ASSIGNEE === 'unassigned' && t.assignee_id) return false;
    if (DEV_FILTER_ASSIGNEE === 'urgent' && !(t.priority === 'high' || ['bug', 'hotfix'].includes(t.task_type))) return false;
    if (DEV_FILTER_ASSIGNEE === 'update_only' && t.task_type !== 'update') return false;
    if (q) {
      const rp = rMap[t.repo_id];
      const hay = `${t.ref_code || ''} ${t.title || ''} ${t.module || ''} ${t.branch_name || ''} ${t.description || ''} ${rp?.name || ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const filterBar = `
    <div class="filter-bar" style="flex-direction:column;align-items:stretch;gap:10px;">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <button type="button" class="cat-staff-pill ${DEV_FILTER_ASSIGNEE === 'all' ? 'active' : ''}" onclick="DEV_FILTER_ASSIGNEE='all';renderDevHubView(false);">Tất cả (${allTasks.length})</button>
          <button type="button" class="cat-staff-pill ${DEV_FILTER_ASSIGNEE === 'mine' ? 'active' : ''}" onclick="DEV_FILTER_ASSIGNEE='mine';renderDevHubView(false);">Việc của tôi (${allTasks.filter(t => t.assignee_id === myId && t.status !== 'done').length})</button>
          <button type="button" class="cat-staff-pill ${DEV_FILTER_ASSIGNEE === 'urgent' ? 'active' : ''}" onclick="DEV_FILTER_ASSIGNEE='urgent';renderDevHubView(false);">Ưu tiên cao &amp; Bug (${allTasks.filter(t => t.status !== 'done' && (t.priority === 'high' || ['bug', 'hotfix'].includes(t.task_type))).length})</button>
          <button type="button" class="cat-staff-pill ${DEV_FILTER_ASSIGNEE === 'update_only' ? 'active' : ''}" onclick="DEV_FILTER_ASSIGNEE='update_only';renderDevHubView(false);">Việc Update (${allTasks.filter(t => t.task_type === 'update' && t.status !== 'done').length})</button>
          <button type="button" class="cat-staff-pill ${DEV_FILTER_ASSIGNEE === 'unassigned' ? 'active' : ''}" onclick="DEV_FILTER_ASSIGNEE='unassigned';renderDevHubView(false);">Chưa giao</button>
        </div>

        <div class="it-seg-group">
          <button type="button" class="it-seg-btn ${DEV_VIEW_MODE === 'runbook' ? 'active' : ''}" onclick="DEV_VIEW_MODE='runbook';renderDevHubView(false);">
            <i data-lucide="list-checks"></i><span>Runbook từng bước</span>
          </button>
          <button type="button" class="it-seg-btn ${DEV_VIEW_MODE === 'kanban' ? 'active' : ''}" onclick="DEV_VIEW_MODE='kanban';renderDevHubView(false);">
            <i data-lucide="kanban"></i><span>Kanban</span>
          </button>
          <button type="button" class="it-seg-btn ${DEV_VIEW_MODE === 'table' ? 'active' : ''}" onclick="DEV_VIEW_MODE='table';renderDevHubView(false);">
            <i data-lucide="table"></i><span>Bảng</span>
          </button>
        </div>
      </div>

      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
        <input class="brand-input" style="flex:1;min-width:210px;padding:6px 10px;font-size:12px;" placeholder="Tìm theo mã #IT-001, tên đầu việc, nhánh git, repo..." value="${esc(DEV_FILTER_SEARCH)}" oninput="DEV_FILTER_SEARCH=this.value;renderDevHubView(false);">
        <select class="filter-select" onchange="DEV_FILTER_MODULE=this.value;renderSidebar();renderDevHubView(false);">
          <option value="">Mọi Dự án / Phân hệ</option>
          ${projectGroups.map(m => `<option value="${esc(m)}" ${DEV_FILTER_MODULE === m ? 'selected' : ''}>${esc(m)}</option>`).join('')}
        </select>
        <select class="filter-select" onchange="DEV_FILTER_REPO=this.value;renderDevHubView(false);">
          <option value="">Mọi Repo (${repos.length})</option>
          ${repos.map(r => `<option value="${esc(r.id)}" ${DEV_FILTER_REPO === r.id ? 'selected' : ''}>${esc(r.project_group)} / ${esc(r.name)}</option>`).join('')}
        </select>
        <select class="filter-select" onchange="DEV_FILTER_TYPE=this.value;renderDevHubView(false);">
          <option value="">Mọi loại việc</option>
          ${Object.entries(DEV_TYPE_LABELS).map(([k, v]) => `<option value="${k}" ${DEV_FILTER_TYPE === k ? 'selected' : ''}>${esc(v)}</option>`).join('')}
        </select>
        ${(DEV_FILTER_MODULE || DEV_FILTER_REPO || DEV_FILTER_TYPE || DEV_FILTER_SEARCH || DEV_FILTER_ASSIGNEE !== 'all')
          ? `<button type="button" class="btn-notion" style="padding:5px 9px;font-size:11.5px;" onclick="DEV_FILTER_MODULE='';DEV_FILTER_REPO='';DEV_FILTER_TYPE='';DEV_FILTER_SEARCH='';DEV_FILTER_ASSIGNEE='all';renderSidebar();renderDevHubView(false);">Xóa lọc</button>`
          : ''
        }
      </div>
    </div>
  `;

  if (DEV_VIEW_MODE === 'runbook') return filterBar + _buildTasksRunbookView(tasks, rMap, uMap);
  if (DEV_VIEW_MODE === 'kanban') return filterBar + _buildTasksKanbanView(tasks, rMap, uMap);
  return filterBar + _buildTasksTableView(tasks, rMap, uMap);
}

function _renderSingleRunbookTaskCard(t, rMap, uMap) {
  const rp = rMap[t.repo_id];
  const relRepos = (t.related_repos || []).map(id => rMap[id]).filter(Boolean);
  const cl = Array.isArray(t.checklist) ? t.checklist : [];
  const clDone = cl.filter(x => x.done).length;
  const pct = cl.length ? Math.round((clDone / cl.length) * 100) : (t.status === 'done' ? 100 : 0);
  const stObj = DEV_STATUS_COLS.find(c => c.key === t.status) || DEV_STATUS_COLS[0];
  const cmdText = (t.env_commands || rp?.update_commands || '').trim();

  let nextActionBtn = '';
  if (t.status === 'backlog') {
    nextActionBtn = `<button type="button" class="btn-notion primary" style="padding:5px 10px;font-size:11.5px;" onclick="quickAdvanceDevTask('${esc(t.id)}', 'in_progress')"><i data-lucide="play"></i> Nhận &amp; Bắt đầu làm</button>`;
  } else if (t.status === 'in_progress') {
    nextActionBtn = `<button type="button" class="btn-notion primary" style="padding:5px 10px;font-size:11.5px;" onclick="quickAdvanceDevTask('${esc(t.id)}', 'testing')"><i data-lucide="flask-conical"></i> Chuyển sang QA / Test</button>`;
  } else if (t.status === 'testing') {
    nextActionBtn = `<button type="button" class="btn-notion primary" style="padding:5px 10px;font-size:11.5px;background:#059669;border-color:#10b981;" onclick="quickAdvanceDevTask('${esc(t.id)}', 'done')"><i data-lucide="check-circle-2"></i> Chốt Hoàn thành</button>`;
  }

  return `
    <div class="it-runbook-card ${t.status === 'in_progress' ? 'is-active' : ''}">
      <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap;">
        <div style="min-width:0;flex:1;">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:5px;">
            ${t.ref_code ? `<span class="it-ref-code" onclick="copyRawText('${esc(t.ref_code)}','Đã copy mã #${esc(t.ref_code)}')">#${esc(t.ref_code)}</span>` : ''}
            <span class="pill prio-${t.priority || 'medium'}">${esc((t.priority || 'medium').toUpperCase())}</span>
            <span class="pill" style="background:rgba(56,189,248,0.12);color:#7dd3fc;border:1px solid rgba(56,189,248,0.28);">${esc(DEV_TYPE_LABELS[t.task_type] || t.task_type)}</span>
            <span class="pill" style="background:rgba(255,255,255,0.06);color:var(--text-muted);">${esc(t.module || rp?.project_group || 'Content Hub')}</span>
            ${t.target_env ? `<span class="pill" style="background:rgba(16,185,129,0.1);color:#6ee7b7;border:1px solid rgba(16,185,129,0.25);">${esc(ENV_LABELS[t.target_env] || t.target_env)}</span>` : ''}
          </div>
          <div onclick="openDevTaskSidePeek('${esc(t.id)}')" style="font-size:15px;font-weight:700;color:var(--text);cursor:pointer;line-height:1.35;">
            ${esc(t.title)}
          </div>
        </div>

        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <span class="pill" style="color:${stObj.color};border:1px solid rgba(255,255,255,0.12);background:rgba(255,255,255,0.04);font-weight:700;">${esc(stObj.short)}</span>
          ${nextActionBtn}
          <button type="button" class="btn-notion" style="padding:5px 9px;font-size:11.5px;" onclick="openDevTaskSidePeek('${esc(t.id)}')">
            <i data-lucide="sliders-horizontal"></i> Chi tiết
          </button>
        </div>
      </div>

      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:8px 11px;background:#0f121b;border:1px solid var(--border-subtle);border-radius:var(--radius-md);font-size:11.5px;">
        <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
          ${rp ? `
            <span style="color:#67e8f9;font-weight:600;display:inline-flex;align-items:center;gap:5px;">
              <i data-lucide="folder-git-2" style="width:13px;height:13px;"></i>
              ${esc(rp.account_label ? `${rp.account_label}/${rp.name}` : rp.name)}
            </span>
            ${rp.server_path ? `<span style="color:var(--text-dim);font-family:ui-monospace,monospace;">${esc(rp.server_path)}</span>` : ''}
          ` : `<span style="color:var(--text-dim);">Chưa gắn Repo cụ thể</span>`}
          ${relRepos.map(rr => `<span class="pill" style="font-size:10.5px;background:rgba(96,165,250,0.1);color:#93c5fd;">+ ${esc(rr.name)}</span>`).join('')}
          ${t.branch_name ? `<code style="color:#93c5fd;background:rgba(59,130,246,0.12);padding:1px 6px;border-radius:4px;cursor:pointer;" onclick="copyRawText('git checkout -b ${esc(t.branch_name)}','Đã copy lệnh git checkout')">⎇ ${esc(t.branch_name)}</code>` : ''}
          <span style="color:var(--text-dim);">Phụ trách: <strong style="color:var(--text);">${esc(uMap[t.assignee_id] || 'Chưa giao')}</strong></span>
          ${t.due_date ? `<span style="color:${t.due_date < new Date().toISOString().slice(0, 10) && t.status !== 'done' ? '#f87171' : 'var(--text-dim)'};">Hạn: ${esc(t.due_date)}</span>` : ''}
        </div>
        <div style="display:flex;align-items:center;gap:6px;">
          ${rp && (rp.clone_url || rp.html_url) ? `<button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;" onclick="copyGitCloneCmd('${esc(rp.clone_url || rp.html_url)}')">Copy clone</button>` : ''}
          ${rp?.html_url ? `<button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;" onclick="window.open('${esc(rp.html_url)}','_blank')">Mở Git ↗</button>` : ''}
          ${t.git_link ? `<button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;color:#6ee7b7;" onclick="window.open('${esc(t.git_link)}','_blank')">PR/Commit ↗</button>` : ''}
          ${rp ? `<button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;color:#6ee7b7;" onclick="spawnUpdateFromTaskObj('${esc(t.id)}')" title="Đóng gói đầu việc này thành đợt Update lên Server"><i data-lucide="rocket" style="width:11px;height:11px;"></i> Đẩy Update</button>` : ''}
        </div>
      </div>

      ${t.description ? `<div style="font-size:12.5px;color:var(--text-muted);line-height:1.5;white-space:pre-line;">${esc(t.description.length > 340 ? t.description.slice(0, 340) + '…' : t.description)}</div>` : ''}

      ${cl.length ? `
        <div style="display:flex;flex-direction:column;gap:6px;">
          <div style="display:flex;align-items:center;justify-content:space-between;font-size:11.5px;">
            <span style="font-weight:700;color:var(--text-muted);">CÁC BƯỚC THỰC HIỆN (TÍCH TRỰC TIẾP KHI LÀM XONG)</span>
            <span style="font-weight:700;color:${clDone === cl.length ? '#34d399' : '#38bdf8'};">${clDone}/${cl.length} bước (${pct}%)</span>
          </div>
          <div class="it-progress-track"><div class="it-progress-fill" style="width:${pct}%;"></div></div>
          <div class="it-step-list">
            ${cl.map((step, idx) => `
              <label class="it-step-row ${step.done ? 'done' : ''}" onclick="event.preventDefault(); toggleTaskChecklistInline('${esc(t.id)}', ${idx})">
                <input type="checkbox" ${step.done ? 'checked' : ''} tabindex="-1">
                <span class="it-step-num">${idx + 1}.</span>
                <span class="it-step-txt">${esc(step.text)}</span>
              </label>
            `).join('')}
          </div>
        </div>
      ` : ''}

      ${cmdText ? `
        <div class="it-cmd-box">
          <i data-lucide="terminal" style="width:13px;height:13px;color:#38bdf8;flex-shrink:0;"></i>
          <code class="it-cmd-code" title="${esc(cmdText)}">${esc(cmdText.replace(/\r?\n/g, '  &&  '))}</code>
          <button type="button" class="btn-notion" style="padding:2px 8px;font-size:11px;flex-shrink:0;" onclick="copyRawText(${JSON.stringify(cmdText).replace(/"/g, '&quot;')}, 'Đã copy lệnh thực thi!')">
            <i data-lucide="copy" style="width:11px;height:11px;"></i> Copy lệnh
          </button>
        </div>
      ` : ''}

      ${t.result_summary ? `
        <div style="font-size:12px;color:#a7f3d0;background:rgba(16,185,129,0.08);border:1px solid rgba(16,185,129,0.25);padding:7px 10px;border-radius:var(--radius-md);">
          <strong>Kết quả bàn giao:</strong> ${esc(t.result_summary)}
        </div>
      ` : ''}
    </div>
  `;
}

function _buildTasksRunbookView(tasks, rMap, uMap) {
  const activeTasks = tasks.filter(t => t.status !== 'done');
  const doneTasks = tasks.filter(t => t.status === 'done');

  const activeHtml = activeTasks.length
    ? `<div class="it-runbook-list">${activeTasks.map(t => _renderSingleRunbookTaskCard(t, rMap, uMap)).join('')}</div>`
    : `
      <div style="background:#131622;border:1px dashed var(--border-hover);border-radius:var(--radius-lg);padding:28px 18px;text-align:center;">
        <div style="font-size:14px;font-weight:700;color:var(--text);margin-bottom:4px;">Không còn đầu việc IT nào đang chờ xử lý</div>
        <div style="font-size:12.5px;color:var(--text-muted);margin-bottom:12px;">Bấm tạo đầu việc mới kèm Repo và các bước thực hiện để team IT theo dõi làm theo chuẩn.</div>
        <button type="button" class="btn-notion primary" onclick="openDevTaskSidePeek('', DEV_FILTER_REPO)"><i data-lucide="plus"></i> Giao đầu việc IT mới</button>
      </div>
    `;

  const doneSection = doneTasks.length ? `
    <div style="margin-top:8px;">
      <button type="button" class="btn-notion" style="font-size:12px;" onclick="DEV_SHOW_DONE_RUNBOOK=!DEV_SHOW_DONE_RUNBOOK;renderDevHubView(false);">
        <i data-lucide="${DEV_SHOW_DONE_RUNBOOK ? 'chevron-down' : 'chevron-right'}"></i>
        Đã hoàn thành (${doneTasks.length})
      </button>
      ${DEV_SHOW_DONE_RUNBOOK ? `<div class="it-runbook-list" style="margin-top:10px;opacity:0.86;">${doneTasks.map(t => _renderSingleRunbookTaskCard(t, rMap, uMap)).join('')}</div>` : ''}
    </div>
  ` : '';

  return activeHtml + doneSection;
}

function _buildTasksKanbanView(tasks, rMap, uMap) {
  const bySt = { backlog: [], in_progress: [], testing: [], done: [] };
  tasks.forEach(t => { (bySt[t.status] = bySt[t.status] || []).push(t); });
  return `
    <div class="kanban-board">
      ${DEV_STATUS_COLS.map(col => `
        <div class="kanban-col" style="flex:1;min-width:265px;">
          <div class="kanban-col-header">
            <span style="display:inline-flex;align-items:center;gap:6px;"><i data-lucide="${col.icon}" style="width:14px;height:14px;color:${col.color};"></i> ${esc(col.short)}</span>
            <span class="kanban-col-count">${(bySt[col.key] || []).length}</span>
          </div>
          <div class="kanban-col-body"
               ondragover="event.preventDefault(); event.currentTarget.classList.add('drag-over');"
               ondragleave="event.currentTarget.classList.remove('drag-over');"
               ondrop="onDevColDrop(event, '${col.key}')">
            ${(bySt[col.key] || []).map(t => {
              const rp = rMap[t.repo_id];
              const cl = t.checklist || [];
              const clDone = cl.filter(x => x.done).length;
              const pct = cl.length ? Math.round((clDone / cl.length) * 100) : 0;
              return `
                <div class="kanban-card" draggable="true"
                     ondragstart="DRAGGED_DEV_ID='${t.id}'; event.dataTransfer.setData('text/plain', '${t.id}'); event.target.classList.add('dragging');"
                     ondragend="event.target.classList.remove('dragging');"
                     onclick="openDevTaskSidePeek('${t.id}')">
                  <div class="kanban-card-top">
                    <div style="display:flex;align-items:center;gap:5px;">
                      ${t.ref_code ? `<span class="it-ref-code" style="font-size:10px;padding:1px 5px;">#${esc(t.ref_code)}</span>` : ''}
                      <span class="pill prio-${t.priority}">${esc(t.priority.toUpperCase())}</span>
                    </div>
                    <span class="pill" style="background:rgba(34,211,238,0.12);color:#67e8f9;border:1px solid rgba(34,211,238,0.25);max-width:130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(rp ? rp.name : t.module)}</span>
                  </div>
                  <div class="kanban-card-title">${esc(t.title)}</div>
                  ${t.branch_name ? `<div style="font-size:10.5px;font-family:ui-monospace,monospace;color:#93c5fd;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">⎇ ${esc(t.branch_name)}</div>` : ''}
                  ${cl.length ? `<div class="it-progress-track"><div class="it-progress-fill" style="width:${pct}%;"></div></div>` : ''}
                  <div class="kanban-card-meta">
                    <span>${esc(DEV_TYPE_LABELS[t.task_type] || t.task_type)} · ${esc(uMap[t.assignee_id] || 'Chưa giao')}</span>
                    <span>${cl.length ? `${clDone}/${cl.length} bước ` : ''}${esc(t.due_date || '')}</span>
                  </div>
                </div>
              `;
            }).join('')}
          </div>
        </div>
      `).join('')}
    </div>
  `;
}

function _buildTasksTableView(tasks, rMap, uMap) {
  return `
    <div class="notion-table-wrap">
      <table class="notion-table">
        <thead>
          <tr>
            <th>Mã</th>
            <th>Đầu việc IT</th>
            <th>Repo / Dự án</th>
            <th>Môi trường &amp; Branch</th>
            <th>Loại &amp; Ưu tiên</th>
            <th>Bước hoàn thành</th>
            <th>Trạng thái</th>
            <th>Phụ trách</th>
          </tr>
        </thead>
        <tbody>
          ${tasks.map(t => {
            const rp = rMap[t.repo_id];
            const cl = t.checklist || [];
            const clDone = cl.filter(x => x.done).length;
            const stObj = DEV_STATUS_COLS.find(c => c.key === t.status) || DEV_STATUS_COLS[0];
            return `
              <tr style="cursor:pointer;" onclick="openDevTaskSidePeek('${t.id}')">
                <td>${t.ref_code ? `<span class="it-ref-code">#${esc(t.ref_code)}</span>` : '—'}</td>
                <td><strong>${esc(t.title)}</strong></td>
                <td>
                  ${rp
                    ? `<span class="pill" style="background:rgba(34,211,238,0.12);color:#67e8f9;font-size:11px;">${esc(rp.account_label ? `${rp.account_label}/${rp.name}` : rp.name)}</span>`
                    : `<span class="pill" style="background:rgba(255,255,255,0.06);color:var(--text-muted);">${esc(t.module)}</span>`
                  }
                </td>
                <td style="font-family:ui-monospace,monospace;font-size:11.5px;color:#93c5fd;">
                  ${t.target_env ? `<span style="color:#6ee7b7;">[${esc(t.target_env)}]</span> ` : ''}${esc(t.branch_name || '—')}
                </td>
                <td>
                  <span class="pill prio-${t.priority}" style="font-size:10px;">${esc(t.priority)}</span>
                  <span style="font-size:11.5px;color:var(--text-muted);margin-left:4px;">${esc(DEV_TYPE_LABELS[t.task_type] || t.task_type)}</span>
                </td>
                <td style="color:${cl.length && clDone === cl.length ? '#34d399' : 'var(--text-muted)'};font-weight:600;">
                  ${cl.length ? `${clDone}/${cl.length}` : '—'}
                </td>
                <td><span style="color:${stObj.color};font-weight:600;">${esc(stObj.short)}</span></td>
                <td style="color:var(--text-muted);">${esc(uMap[t.assignee_id] || '—')}</td>
              </tr>
            `;
          }).join('') || '<tr><td colspan="8" style="text-align:center;padding:32px;color:var(--text-muted);">Chưa có đầu việc IT nào khớp bộ lọc.</td></tr>'}
        </tbody>
      </table>
    </div>
  `;
}

window.toggleTaskChecklistInline = async (taskId, checkIdx) => {
  try {
    const updated = await req(`/api/dev/tasks/${taskId}`, {
      method: 'PATCH',
      body: JSON.stringify({ toggle_check_index: checkIdx }),
    });
    const idx = (STATE.dev_tasks || []).findIndex(x => x.id === updated.id);
    if (idx >= 0) STATE.dev_tasks[idx] = updated;
    DEV_GIT_CACHE.tasks = STATE.dev_tasks;
    renderDevHubView(false);
  } catch (e) {
    toast(e.message);
  }
};

window.quickAdvanceDevTask = async (taskId, nextStatus) => {
  try {
    const updated = await req(`/api/dev/tasks/${taskId}`, {
      method: 'PATCH',
      body: JSON.stringify({ status: nextStatus }),
    });
    const idx = (STATE.dev_tasks || []).findIndex(x => x.id === updated.id);
    if (idx >= 0) STATE.dev_tasks[idx] = updated;
    DEV_GIT_CACHE.tasks = STATE.dev_tasks;
    toast(`Đã chuyển #${updated.ref_code || ''} sang ${nextStatus}`);
    renderSidebar();
    renderDevHubView(false);
  } catch (e) {
    toast(e.message);
  }
};

// -----------------------------------------------------------------
// TAB 2: CÔNG VIỆC UPDATE & DEPLOY CHO CÁC DỰ ÁN (#UP-XXX)
// -----------------------------------------------------------------
function buildDevUpdatesHtml(updates, repos, rMap, uMap) {
  const reposNeedingUpdate = repos.filter(r => r.needs_update);
  const groups = Array.from(new Set([
    ...repos.map(r => r.project_group || 'Chung'),
    ...updates.map(u => u.project_group || 'Chung'),
  ])).sort((a, b) => a.localeCompare(b, 'vi'));

  const filteredUpdates = updates.filter(u => {
    if (DEV_UPDATE_FILTER_STATUS && u.status !== DEV_UPDATE_FILTER_STATUS) return false;
    if (DEV_UPDATE_FILTER_GROUP && (u.project_group || 'Chung') !== DEV_UPDATE_FILTER_GROUP) return false;
    return true;
  });

  const radarBanner = reposNeedingUpdate.length ? `
    <div style="background:#151824;border:1px solid rgba(245,158,11,0.38);border-radius:var(--radius-lg);padding:14px 16px;display:flex;flex-direction:column;gap:10px;">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
        <div style="display:flex;align-items:center;gap:8px;">
          <i data-lucide="git-commit" style="width:16px;height:16px;color:#fcd34d;"></i>
          <strong style="font-size:13px;color:#fef3c7;">Phát hiện ${reposNeedingUpdate.length} Repo có Commit mới trên Git chưa ghi nhận Update lên Server</strong>
        </div>
        <span style="font-size:11.5px;color:var(--text-dim);">Bấm "Lên lệnh Update" để sinh quy trình 4 bước &amp; lệnh chạy cho IT</span>
      </div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:8px;">
        ${reposNeedingUpdate.map(r => `
          <div style="background:#0f121b;border:1px solid var(--border);border-radius:var(--radius-md);padding:9px 11px;display:flex;align-items:center;justify-content:space-between;gap:10px;">
            <div style="min-width:0;flex:1;">
              <div style="font-size:12.5px;font-weight:700;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
                ${esc(r.project_group)} / ${esc(r.name)}
              </div>
              <div style="font-size:11px;color:var(--text-dim);margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
                <code style="color:#93c5fd;">${esc((r.last_commit_sha || '').slice(0, 7))}</code> ${esc(r.last_commit_msg || '')}
              </div>
            </div>
            <button type="button" class="btn-notion primary" style="padding:4px 9px;font-size:11px;flex-shrink:0;" onclick="openProjectUpdateSidePeek('', '${esc(r.id)}')">
              <i data-lucide="rocket"></i> Lên lệnh Update
            </button>
          </div>
        `).join('')}
      </div>
    </div>
  ` : '';

  const filterBar = `
    <div class="filter-bar">
      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
        <button type="button" class="cat-staff-pill ${!DEV_UPDATE_FILTER_STATUS ? 'active' : ''}" onclick="DEV_UPDATE_FILTER_STATUS='';renderDevHubView(false);">Tất cả (${updates.length})</button>
        ${Object.entries(UPD_STATUS_META).map(([stKey, meta]) => {
          const cnt = updates.filter(u => u.status === stKey).length;
          return `<button type="button" class="cat-staff-pill ${DEV_UPDATE_FILTER_STATUS === stKey ? 'active' : ''}" onclick="DEV_UPDATE_FILTER_STATUS='${stKey}';renderDevHubView(false);">${esc(meta.label)} (${cnt})</button>`;
        }).join('')}
      </div>
      <div style="display:flex;align-items:center;gap:8px;">
        <select class="filter-select" onchange="DEV_UPDATE_FILTER_GROUP=this.value;renderDevHubView(false);">
          <option value="">Mọi Dự án (${groups.length})</option>
          ${groups.map(g => `<option value="${esc(g)}" ${DEV_UPDATE_FILTER_GROUP === g ? 'selected' : ''}>${esc(g)}</option>`).join('')}
        </select>
        <button type="button" class="btn-notion primary" onclick="openProjectUpdateSidePeek('')">
          <i data-lucide="plus"></i> Tạo đợt Update mới
        </button>
      </div>
    </div>
  `;

  const cardsHtml = filteredUpdates.map(u => {
    const rp = rMap[u.repo_id];
    const stMeta = UPD_STATUS_META[u.status] || UPD_STATUS_META.planned;
    const steps = Array.isArray(u.steps) ? u.steps : [];
    const doneSteps = steps.filter(s => s.done).length;
    const pct = steps.length ? Math.round((doneSteps / steps.length) * 100) : (u.status === 'deployed' ? 100 : 0);
    const cmdText = (u.run_commands || rp?.update_commands || '').trim();
    const commitUrl = rp && u.commit_sha ? _buildCommitUrl(rp, u.commit_sha) : '';

    let actionBtns = '';
    if (u.status === 'planned') {
      actionBtns = `<button type="button" class="btn-notion primary" style="padding:5px 10px;font-size:11.5px;" onclick="quickPatchProjectUpdate('${esc(u.id)}', {status:'deploying'})"><i data-lucide="play"></i> Bắt đầu Update</button>`;
    } else if (u.status === 'deploying' || u.status === 'verifying') {
      actionBtns = `
        <button type="button" class="btn-notion primary" style="padding:5px 10px;font-size:11.5px;background:#059669;border-color:#10b981;" onclick="quickPatchProjectUpdate('${esc(u.id)}', {status:'deployed', ping_verify:true})">
          <i data-lucide="check-circle-2"></i> Ping Live &amp; Chốt Đã Deploy
        </button>
        <button type="button" class="btn-notion danger" style="padding:5px 9px;font-size:11.5px;" onclick="quickPatchProjectUpdate('${esc(u.id)}', {status:'rolled_back'})">Rollback</button>
      `;
    }

    return `
      <div class="it-runbook-card" style="border-color:${u.status === 'deploying' ? 'rgba(56,189,248,0.45)' : 'var(--border)'};">
        <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap;">
          <div style="min-width:0;flex:1;">
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:5px;">
              <span class="it-ref-code upd" onclick="copyRawText('${esc(u.ref_code)}','Đã copy #${esc(u.ref_code)}')">#${esc(u.ref_code || 'UP')}</span>
              <span class="pill" style="color:${stMeta.color};background:${stMeta.bg};border:1px solid ${stMeta.border};font-weight:700;">${esc(stMeta.label)}</span>
              ${u.version_tag ? `<span class="pill" style="background:rgba(56,189,248,0.14);color:#7dd3fc;border:1px solid rgba(56,189,248,0.3);font-weight:700;">${esc(u.version_tag)}</span>` : ''}
              <span class="pill" style="background:rgba(255,255,255,0.06);color:var(--text-muted);">${esc(UPD_TYPE_LABELS[u.update_type] || u.update_type)}</span>
              <span class="pill" style="background:rgba(16,185,129,0.1);color:#6ee7b7;">${esc(ENV_LABELS[u.environment] || u.environment)}</span>
              ${rp ? _renderHealthPill(rp) : ''}
            </div>
            <div onclick="openProjectUpdateSidePeek('${esc(u.id)}')" style="font-size:15px;font-weight:700;color:var(--text);cursor:pointer;">
              ${esc(u.title)}
            </div>
          </div>

          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            ${actionBtns}
            <button type="button" class="btn-notion" style="padding:5px 9px;font-size:11.5px;" onclick="openProjectUpdateSidePeek('${esc(u.id)}')">
              <i data-lucide="edit-3"></i> Chi tiết
            </button>
          </div>
        </div>

        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:7px 11px;background:#0f121b;border:1px solid var(--border-subtle);border-radius:var(--radius-md);font-size:11.5px;color:var(--text-dim);">
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
            <span style="color:#93c5fd;font-weight:600;">${esc(rp ? `${rp.project_group} / ${rp.name}` : u.project_group)}</span>
            <span>⎇ ${esc(u.branch_name || 'main')}</span>
            ${u.commit_sha ? (commitUrl ? `<a class="it-sha-chip" href="${esc(commitUrl)}" target="_blank">${esc(u.commit_sha.slice(0, 7))} ↗</a>` : `<span class="it-sha-chip">${esc(u.commit_sha.slice(0, 7))}</span>`) : ''}
            ${rp?.server_path ? `<span style="font-family:ui-monospace,monospace;">${esc(rp.server_path)}</span>` : ''}
            <span>Phụ trách: <strong style="color:var(--text-muted);">${esc(u.deployed_by || uMap[u.assignee_id] || 'IT')}</strong></span>
            ${u.deployed_at ? `<span style="color:#34d399;">Đã Live: ${esc(_fmtShortDate(u.deployed_at))}</span>` : `<span>Cập nhật: ${esc(_fmtShortDate(u.updated_at))}</span>`}
          </div>
          ${u.verify_url ? `<a href="${esc(u.verify_url)}" target="_blank" style="color:#34d399;text-decoration:none;font-weight:600;">Mở URL Kiểm tra ↗</a>` : ''}
        </div>

        ${u.changelog ? `<div style="font-size:12.5px;color:var(--text-muted);line-height:1.5;white-space:pre-line;background:#10131d;padding:9px 12px;border-radius:var(--radius-md);border:1px solid var(--border-subtle);">${esc(u.changelog)}</div>` : ''}

        ${cmdText ? `
          <div class="it-cmd-box">
            <i data-lucide="terminal" style="width:13px;height:13px;color:#34d399;flex-shrink:0;"></i>
            <code class="it-cmd-code" title="${esc(cmdText)}">${esc(cmdText.replace(/\r?\n/g, '  &&  '))}</code>
            <button type="button" class="btn-notion" style="padding:2px 8px;font-size:11px;flex-shrink:0;" onclick="copyRawText(${JSON.stringify(cmdText).replace(/"/g, '&quot;')}, 'Đã copy lệnh Update Server!')">
              <i data-lucide="copy" style="width:11px;height:11px;"></i> Copy lệnh Update
            </button>
          </div>
        ` : ''}

        ${steps.length && u.status !== 'deployed' ? `
          <div style="display:flex;flex-direction:column;gap:5px;">
            <div style="display:flex;align-items:center;justify-content:space-between;font-size:11px;color:var(--text-dim);">
              <span>TIẾN ĐỘ CÁC BƯỚC DEPLOY</span>
              <strong style="color:#34d399;">${doneSteps}/${steps.length} (${pct}%)</strong>
            </div>
            <div class="it-progress-track"><div class="it-progress-fill" style="width:${pct}%;"></div></div>
            <div class="it-step-list">
              ${steps.map((s, idx) => `
                <label class="it-step-row ${s.done ? 'done' : ''}" onclick="event.preventDefault(); toggleUpdateStepInline('${esc(u.id)}', ${idx})">
                  <input type="checkbox" ${s.done ? 'checked' : ''} tabindex="-1">
                  <span class="it-step-num">${idx + 1}.</span>
                  <span class="it-step-txt">${esc(s.text)}</span>
                </label>
              `).join('')}
            </div>
          </div>
        ` : ''}
      </div>
    `;
  }).join('') || `
    <div style="background:#131622;border:1px dashed var(--border-hover);border-radius:var(--radius-lg);padding:28px 18px;text-align:center;">
      <div style="font-size:14px;font-weight:700;color:var(--text);margin-bottom:4px;">Chưa có đợt Update Dự án nào trong danh sách này</div>
      <div style="font-size:12.5px;color:var(--text-muted);margin-bottom:12px;">Mỗi lần nâng cấp POS, Web, Content Hub hay Extension, tạo đợt Update để IT chạy đúng lệnh chuẩn và lưu lại lịch sử phiên bản.</div>
      <button type="button" class="btn-notion primary" onclick="openProjectUpdateSidePeek('')"><i data-lucide="rocket"></i> Tạo đợt Update đầu tiên</button>
    </div>
  `;

  return `${radarBanner}${filterBar}<div class="it-runbook-list">${cardsHtml}</div>`;
}

window.toggleUpdateStepInline = async (updId, stepIdx) => {
  try {
    await req(`/api/dev/updates/${updId}`, {
      method: 'PATCH',
      body: JSON.stringify({ toggle_step_index: stepIdx }),
    });
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

window.quickPatchProjectUpdate = async (updId, patchBody) => {
  try {
    const res = await req(`/api/dev/updates/${updId}`, {
      method: 'PATCH',
      body: JSON.stringify(patchBody),
    });
    toast(patchBody.status === 'deployed' ? `Đã chốt Live #${res.ref_code || ''} & cập nhật mã Commit lên Repo!` : `Đã cập nhật trạng thái #${res.ref_code || ''}`);
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

// -----------------------------------------------------------------
// TAB 3: KHO GIT ĐA NGUỒN & LIÊN THÔNG DỰ ÁN (#RP-XX)
// -----------------------------------------------------------------
function buildDevReposHtml(conns, repos, rMap, allTasks, allUpdates) {
  const groups = Array.from(new Set(repos.map(r => r.project_group || 'Chung'))).sort((a, b) => a.localeCompare(b, 'vi'));
  const accounts = Array.from(new Set(repos.map(r => r.account_label || r.provider || 'local').filter(Boolean))).sort();
  const q = DEV_REPO_SEARCH.trim().toLowerCase();

  const filteredRepos = repos.filter(r => {
    if (DEV_REPO_FILTER_GROUP && (r.project_group || 'Chung') !== DEV_REPO_FILTER_GROUP) return false;
    if (DEV_REPO_FILTER_ACCOUNT && (r.account_label || r.provider || 'local') !== DEV_REPO_FILTER_ACCOUNT) return false;
    if (DEV_REPO_FILTER_STATE === 'needs_update' && !r.needs_update) return false;
    if (DEV_REPO_FILTER_STATE === 'online' && r.health_status !== 'online') return false;
    if (DEV_REPO_FILTER_STATE === 'offline' && r.health_status !== 'offline') return false;
    if (q) {
      const hay = `${r.ref_code || ''} ${r.name || ''} ${r.full_name || ''} ${r.project_group || ''} ${r.account_label || ''} ${r.description || ''} ${r.server_path || ''} ${r.deploy_target || ''} ${r.last_commit_msg || ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const connsHtml = conns.length ? `
    <div class="it-conn-strip">
      ${conns.map(c => `
        <div class="it-conn-card">
          <div style="min-width:0;flex:1;">
            <div style="display:flex;align-items:center;gap:6px;">
              <i data-lucide="git-branch" style="width:14px;height:14px;color:#60a5fa;flex-shrink:0;"></i>
              <strong style="font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(c.label)}</strong>
              <span class="pill" style="font-size:9.5px;padding:1px 5px;text-transform:uppercase;">${esc(c.provider || 'github')}</span>
            </div>
            <div style="font-size:11px;color:var(--text-dim);margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
              ${esc(c.username_or_org || c.base_url || 'Token trực tiếp')} · <strong>${c.repo_count || 0}</strong> repos ${c.has_token ? '· Có Token' : '· Public'} ${c.last_synced_at ? `· ${_fmtShortDate(c.last_synced_at)}` : ''}
            </div>
          </div>
          <div style="display:flex;gap:5px;flex-shrink:0;">
            <button type="button" class="btn-notion" style="padding:4px 8px;font-size:11px;" onclick="syncGitConnectionNow('${esc(c.id)}')" title="Đồng bộ lại danh sách Repo từ nguồn này">
              <i data-lucide="refresh-cw" style="width:12px;height:12px;"></i>
            </button>
            <button type="button" class="btn-notion danger" style="padding:4px 7px;font-size:11px;" onclick="deleteGitConn('${esc(c.id)}', '${esc(c.label)}')" title="Gỡ kết nối">✕</button>
          </div>
        </div>
      `).join('')}
    </div>
  ` : '';

  const repoCardsHtml = filteredRepos.map(r => {
    const openTaskCnt = allTasks.filter(t => (t.repo_id === r.id || (t.related_repos || []).includes(r.id)) && t.status !== 'done').length;
    const updCnt = (allUpdates || []).filter(u => u.repo_id === r.id).length;
    const linkedBadges = (r.linked_repos || []).map(lid => {
      const lr = rMap[lid];
      return lr ? `<span class="pill" style="font-size:10px;padding:1px 6px;background:rgba(56,189,248,0.1);color:#bae6fd;border:1px solid rgba(56,189,248,0.24);">Liên thông: ${esc(lr.name)}</span>` : '';
    }).join('');
    const commitUrl = r.last_commit_sha ? _buildCommitUrl(r, r.last_commit_sha) : '';

    return `
      <div class="it-repo-card ${r.needs_update ? 'needs-update' : ''}">
        <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:8px;">
          <div style="min-width:0;flex:1;">
            <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;margin-bottom:4px;">
              ${r.ref_code ? `<span class="it-ref-code repo" onclick="copyRawText('${esc(r.ref_code)}','Đã copy #${esc(r.ref_code)}')">#${esc(r.ref_code)}</span>` : ''}
              <span style="font-size:10.5px;font-weight:700;color:#60a5fa;text-transform:uppercase;letter-spacing:0.03em;">${esc(r.project_group || 'Chung')}</span>
              <span class="pill" style="font-size:10px;padding:1px 6px;background:rgba(255,255,255,0.06);color:var(--text-muted);">
                ${esc((r.provider || 'git'))}${r.account_label ? ` / ${esc(r.account_label)}` : ''}
              </span>
              ${r.current_version ? `<span class="pill" style="font-size:10px;padding:1px 6px;background:rgba(16,185,129,0.12);color:#6ee7b7;">${esc(r.current_version)}</span>` : ''}
            </div>
            <div class="shop-card-name" onclick="openDevRepoModal('${esc(r.id)}')">
              <i data-lucide="${r.is_private ? 'lock' : 'folder-git-2'}" style="width:15px;height:15px;color:${r.is_private ? '#fbbf24' : '#38bdf8'};flex-shrink:0;"></i>
              <span style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(r.name)}</span>
            </div>
          </div>
          <div style="display:flex;flex-direction:column;align-items:flex-end;gap:4px;flex-shrink:0;">
            ${_renderHealthPill(r)}
            ${r.needs_update
              ? `<span class="it-update-alert-pill">Chờ Update</span>`
              : (r.deployed_commit_sha ? `<span class="it-synced-pill">Đã đồng bộ Live</span>` : '')
            }
          </div>
        </div>

        <div style="font-size:12px;color:var(--text-muted);line-height:1.45;">${esc(r.description || 'Chưa có mô tả vai trò Repo.')}</div>

        <div class="it-commit-box">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
            <span style="color:var(--text-dim);display:inline-flex;align-items:center;gap:5px;">
              <i data-lucide="git-branch" style="width:12px;height:12px;"></i> ${esc(r.default_branch || 'main')}
              ${r.language ? `· ${esc(r.language)}` : ''}
            </span>
            ${r.last_commit_sha
              ? (commitUrl
                ? `<a href="${esc(commitUrl)}" target="_blank" class="it-sha-chip">${esc(r.last_commit_sha.slice(0, 7))} ↗</a>`
                : `<span class="it-sha-chip">${esc(r.last_commit_sha.slice(0, 7))}</span>`)
              : `<span style="color:var(--text-dim);font-size:10.5px;">Private / Local</span>`
            }
          </div>
          ${r.last_commit_msg ? `<div style="color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${esc(r.last_commit_msg)}">${esc(r.last_commit_msg)}</div>` : ''}
          <div style="display:flex;align-items:center;justify-content:space-between;color:var(--text-dim);font-size:10.5px;">
            <span>${r.last_commit_author ? `Bởi ${esc(r.last_commit_author)}` : ''}${r.last_commit_at || r.pushed_at ? ` · ${esc(_fmtShortDate(r.last_commit_at || r.pushed_at))}` : ''}</span>
            ${r.last_deployed_at ? `<span style="color:#6ee7b7;">Deploy: ${esc(_fmtShortDate(r.last_deployed_at))}</span>` : ''}
          </div>
        </div>

        ${(r.deploy_target || r.server_path || r.deploy_url) ? `
          <div style="font-size:11.5px;color:var(--text-dim);display:flex;flex-direction:column;gap:3px;padding:6px 9px;background:rgba(255,255,255,0.02);border:1px solid var(--border-subtle);border-radius:var(--radius-sm);">
            ${r.deploy_target ? `<div style="display:flex;align-items:center;gap:6px;"><i data-lucide="server" style="width:12px;height:12px;color:#34d399;flex-shrink:0;"></i> <span style="color:var(--text-muted);">${esc(r.deploy_target)}</span></div>` : ''}
            ${r.server_path ? `<div style="display:flex;align-items:center;justify-content:space-between;gap:6px;"><code style="color:#bae6fd;font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(r.server_path)}</code><button type="button" class="btn-notion" style="padding:1px 6px;font-size:10px;" onclick="copyRawText(${JSON.stringify(r.server_path).replace(/"/g, '&quot;')}, 'Đã copy đường dẫn Server!')">Copy path</button></div>` : ''}
            ${r.deploy_url ? `<div><a href="${esc(r.deploy_url)}" target="_blank" style="color:#38bdf8;text-decoration:none;font-weight:600;">${esc(r.deploy_url)} ↗</a></div>` : ''}
          </div>
        ` : ''}

        ${r.update_commands ? `
          <div class="it-cmd-box" style="padding:5px 9px;">
            <code class="it-cmd-code" title="${esc(r.update_commands)}">${esc(r.update_commands.replace(/\r?\n/g, ' && '))}</code>
            <button type="button" class="btn-notion" style="padding:2px 7px;font-size:10.5px;flex-shrink:0;" onclick="copyRawText(${JSON.stringify(r.update_commands).replace(/"/g, '&quot;')}, 'Đã copy lệnh Update chuẩn!')">Copy Update</button>
          </div>
        ` : ''}

        ${linkedBadges ? `<div style="display:flex;gap:4px;flex-wrap:wrap;">${linkedBadges}</div>` : ''}

        <div class="shop-card-actions" style="flex-wrap:wrap;margin-top:auto;">
          <button type="button" class="btn-notion primary" style="padding:5px 9px;font-size:11px;" onclick="openProjectUpdateSidePeek('', '${esc(r.id)}')">
            <i data-lucide="rocket"></i> Update${updCnt ? ` (${updCnt})` : ''}
          </button>
          <button type="button" class="btn-notion" style="padding:5px 9px;font-size:11px;" onclick="openDevTaskSidePeek('', '${esc(r.id)}')">
            <i data-lucide="plus"></i> Giao việc
          </button>
          <button type="button" class="btn-notion" style="padding:5px 8px;font-size:11px;" onclick="DEV_FILTER_REPO='${esc(r.id)}';selectItNav('tasks', '');">
            Việc (${openTaskCnt})
          </button>
          <button type="button" class="btn-notion" style="padding:5px 7px;font-size:11px;" onclick="copyGitCloneCmd('${esc(r.clone_url || r.html_url)}')" title="Copy lệnh git clone">
            <i data-lucide="copy"></i>
          </button>
          ${r.html_url ? `<button type="button" class="btn-notion" style="padding:5px 7px;font-size:11px;" onclick="window.open('${esc(r.html_url)}','_blank')" title="Mở trang Git gốc"><i data-lucide="external-link"></i></button>` : ''}
          <button type="button" class="btn-notion" style="padding:5px 7px;font-size:11px;margin-left:auto;" onclick="openDevRepoModal('${esc(r.id)}')" title="Cấu hình Repo">
            <i data-lucide="settings-2"></i>
          </button>
        </div>
      </div>
    `;
  }).join('') || `
    <div style="grid-column:1/-1;padding:26px;text-align:center;color:var(--text-muted);background:#10131d;border:1px dashed var(--border);border-radius:var(--radius-lg);">
      Chưa có Repo nào khớp bộ lọc.
    </div>
  `;

  return `
    <div class="home-panel" style="padding:14px 16px;">
      <div class="home-panel-head" style="flex-wrap:wrap;gap:8px;">
        <h3 class="home-panel-title"><i data-lucide="link-2"></i> Các Tài Khoản &amp; Máy Chủ Git Đã Kết Nối (${conns.length})</h3>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <button type="button" class="btn-notion" style="padding:4px 9px;font-size:11.5px;" onclick="seedKhaiHoanEcosystemNow()">
            <i data-lucide="zap"></i> Làm mới Hệ sinh thái Khải Hoàn
          </button>
          <button type="button" class="btn-notion" style="padding:4px 9px;font-size:11.5px;" onclick="openBulkImportGitModal()">
            <i data-lucide="list-plus"></i> Dán nhiều URL Git rải rác
          </button>
          <button type="button" class="btn-notion primary" style="padding:4px 9px;font-size:11.5px;" onclick="openConnectGitModal()">
            <i data-lucide="link"></i> + Nối Tài khoản Git
          </button>
        </div>
      </div>
      ${connsHtml}
    </div>

    <div class="home-panel" style="padding:14px 16px;">
      <div class="home-panel-head" style="flex-wrap:wrap;gap:8px;margin-bottom:12px;">
        <h3 class="home-panel-title"><i data-lucide="folder-git-2"></i> Danh Mục Toàn Bộ Repo (${filteredRepos.length}/${repos.length})</h3>
        <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">
          <input class="brand-input" style="width:210px;padding:5px 9px;font-size:12px;" placeholder="Tìm repo, tài khoản, đường dẫn..." value="${esc(DEV_REPO_SEARCH)}" oninput="DEV_REPO_SEARCH=this.value;renderDevHubView(false);">
          <select class="filter-select" onchange="DEV_REPO_FILTER_GROUP=this.value;renderSidebar();renderDevHubView(false);">
            <option value="">Mọi Dự án (${groups.length})</option>
            ${groups.map(g => `<option value="${esc(g)}" ${DEV_REPO_FILTER_GROUP === g ? 'selected' : ''}>${esc(g)}</option>`).join('')}
          </select>
          <select class="filter-select" onchange="DEV_REPO_FILTER_ACCOUNT=this.value;renderDevHubView(false);">
            <option value="">Mọi Nguồn Git (${accounts.length})</option>
            ${accounts.map(a => `<option value="${esc(a)}" ${DEV_REPO_FILTER_ACCOUNT === a ? 'selected' : ''}>${esc(a)}</option>`).join('')}
          </select>
          <select class="filter-select" onchange="DEV_REPO_FILTER_STATE=this.value;renderDevHubView(false);">
            <option value="">Mọi Trạng thái</option>
            <option value="needs_update" ${DEV_REPO_FILTER_STATE === 'needs_update' ? 'selected' : ''}>Có Commit mới chờ Update</option>
            <option value="online" ${DEV_REPO_FILTER_STATE === 'online' ? 'selected' : ''}>Live Health: ONLINE</option>
            <option value="offline" ${DEV_REPO_FILTER_STATE === 'offline' ? 'selected' : ''}>Live Health: OFFLINE</option>
          </select>
        </div>
      </div>
      <div class="it-repo-grid">${repoCardsHtml}</div>
    </div>
  `;
}

// -----------------------------------------------------------------
// GIT CONNECTIONS, BULK IMPORT, SEED & LIVE REFRESH ACTIONS
// -----------------------------------------------------------------
window.openConnectGitModal = () => {
  openQuickModal('Nối Tài Khoản / Máy Chủ Git Đa Nguồn', `
    <div style="font-size:12px;color:var(--text-muted);line-height:1.45;">
      Nối không giới hạn các tài khoản <strong>GitHub</strong> (công ty, cá nhân, team), <strong>GitLab</strong> hoặc <strong>Gitea</strong> nội bộ để kéo toàn bộ Repo rải rác về chung 1 bảng điều khiển.
    </div>
    <div style="display:grid;grid-template-columns:140px 1fr;gap:8px;">
      <select id="qmGitProvider" class="filter-select" onchange="document.getElementById('qmGitBaseUrlWrap').style.display=(this.value==='gitlab'||this.value==='gitea')?'block':'none';">
        <option value="github">GitHub</option>
        <option value="gitlab">GitLab</option>
        <option value="gitea">Gitea / Self-host</option>
      </select>
      <input id="qmGitLabel" class="brand-input" placeholder="Tên gợi nhớ (vd: GitHub Công ty, GitHub Khánh, GitLab Nội bộ)">
    </div>
    <div id="qmGitBaseUrlWrap" style="display:none;">
      <input id="qmGitBaseUrl" class="brand-input" placeholder="Base URL nếu tự host (vd: https://gitlab.congty.vn — để trống nếu dùng gitlab.com)">
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <input id="qmGitUser" class="brand-input" placeholder="Username hoặc Organization (vd: khaihoansk86-debug)">
      <input id="qmGitDefaultGroup" class="brand-input" placeholder="Nhóm dự án mặc định (để trống = tự nhận diện)">
    </div>
    <input id="qmGitToken" type="password" class="brand-input" placeholder="Access Token (ghp_... / github_pat_... / glpat-...) — Bắt buộc nếu kéo Repo Private">
    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:6px;">
      <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
      <button class="btn-notion primary" onclick="submitConnectGit()">Nối &amp; Kéo Danh Sách Repo</button>
    </div>
  `);
};

window.submitConnectGit = async () => {
  const provider = ($('qmGitProvider')?.value || 'github').trim();
  const label = ($('qmGitLabel')?.value || '').trim();
  const username_or_org = ($('qmGitUser')?.value || '').trim();
  const base_url = ($('qmGitBaseUrl')?.value || '').trim();
  const default_group = ($('qmGitDefaultGroup')?.value || '').trim();
  const token = ($('qmGitToken')?.value || '').trim();
  if (!username_or_org && !token) return toast('Cần nhập Username/Org hoặc Access Token!');
  toast('Đang kết nối nguồn Git & đồng bộ Repo...');
  try {
    const res = await req('/api/dev/git/connections', {
      method: 'POST',
      body: JSON.stringify({
        provider,
        label: label || username_or_org || provider.toUpperCase(),
        username_or_org,
        base_url,
        default_group,
        token,
        sync_now: true,
      }),
    });
    closeQuickModal();
    if (res.sync?.error) toast('Đã lưu nguồn Git, nhưng đồng bộ báo lỗi: ' + res.sync.error);
    else toast(`Đã kéo thành công ${res.sync?.synced || 0} Repo!`);
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

window.openBulkImportGitModal = () => {
  openQuickModal('Nhập Nhanh Hàng Loạt URL Git Rải Rác', `
    <div style="font-size:12px;color:var(--text-muted);line-height:1.45;">
      Dán danh sách link Git từ bất kỳ đâu (mỗi dòng 1 link HTTPS hoặc SSH <code>git@...</code> của GitHub, GitLab, Gitea, Bitbucket). Hệ thống tự bóc tài khoản, phân nhóm dự án và quét commit mới nhất.
    </div>
    <textarea id="qmBulkGitUrls" class="notion-textarea-canvas" style="min-height:150px;font-family:ui-monospace,monospace;font-size:12px;" placeholder="https://github.com/khaihoansk86-debug/khaihoan-content-hub&#10;https://github.com/khanhle0294/insight-shopee&#10;git@gitlab.com:team/internal-service.git"></textarea>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <input id="qmBulkGitGroup" class="brand-input" placeholder="Gán chung Dự án (để trống = tự động phân nhóm)">
      <input id="qmBulkGitTarget" class="brand-input" placeholder="Môi trường chạy (tùy chọn, vd: Xeon Docker)">
    </div>
    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:6px;">
      <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
      <button class="btn-notion primary" onclick="submitBulkImportGit()">Nhập &amp; Quét Commit Ngay</button>
    </div>
  `);
};

window.submitBulkImportGit = async () => {
  const urls = ($('qmBulkGitUrls')?.value || '').trim();
  const project_group = ($('qmBulkGitGroup')?.value || '').trim();
  const deploy_target = ($('qmBulkGitTarget')?.value || '').trim();
  if (!urls) return toast('Vui lòng dán ít nhất 1 đường dẫn Git!');
  toast('Đang nhập danh sách Repo & quét commit...');
  try {
    const res = await req('/api/dev/repos/bulk-import', {
      method: 'POST',
      body: JSON.stringify({ urls, project_group, deploy_target, sync_commits: true }),
    });
    closeQuickModal();
    toast(`Đã nhập ${res.imported_count} Repo vào Kho Git!`);
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

window.seedKhaiHoanEcosystemNow = async () => {
  toast('Đang đồng bộ toàn bộ tài khoản Git, Repo hệ sinh thái Khải Hoàn & kiểm tra Live Health...');
  try {
    const res = await req('/api/dev/repos/seed-khaihoan', { method: 'POST', body: '{}' });
    toast(`Đã đồng bộ ${res.total_repos} Repo hệ sinh thái Khải Hoàn!`);
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast('Lỗi đồng bộ: ' + e.message);
  }
};

window.refreshAllReposGitNow = async (repoId = '') => {
  toast('Đang quét mã Commit mới nhất trên các nguồn Git...');
  try {
    const res = await req('/api/dev/repos/refresh-git', {
      method: 'POST',
      body: JSON.stringify({ repo_id: repoId || '' }),
    });
    toast(`Đã kiểm tra ${res.checked} Repo · Cập nhật commit cho ${res.updated} Repo!`);
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

window.probeAllReposHealthNow = async (repoId = '') => {
  toast('Đang ping kiểm tra phản hồi Live của các dự án...');
  try {
    const res = await req('/api/dev/repos/check-health', {
      method: 'POST',
      body: JSON.stringify({ repo_id: repoId || '' }),
    });
    toast(`Health Check: ${res.online} ONLINE · ${res.offline} OFFLINE (trên ${res.probed} dịch vụ có URL)`);
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

window.syncGitConnectionNow = async cid => {
  toast('Đang đồng bộ danh sách Repo từ nguồn Git...');
  try {
    const r = await req(`/api/dev/git/connections/${cid}/sync`, { method: 'POST' });
    toast(`Đã đồng bộ ${r.synced} Repo!`);
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast('Lỗi đồng bộ: ' + e.message);
  }
};

window.deleteGitConn = async (cid, label) => {
  if (!confirm(`Gỡ kết nối nguồn Git "${label}"? (Các Repo đã kéo vẫn được giữ lại)`)) return;
  try {
    await req(`/api/dev/git/connections/${cid}`, { method: 'DELETE' });
    toast('Đã gỡ nguồn kết nối Git');
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

window.copyGitCloneCmd = async url => {
  if (!url) return toast('Repo này chưa có URL Git');
  await copyRawText(`git clone ${url}`, `Đã copy: git clone ${url}`);
};

// -----------------------------------------------------------------
// REPO CONFIGURATION & ARCHITECTURE MODAL
// -----------------------------------------------------------------
window.openDevRepoModal = (repoId = '', presetGroup = '') => {
  const repos = DEV_GIT_CACHE.repos || [];
  const r = repoId ? repos.find(x => x.id === repoId) : null;
  const linked = new Set(r?.linked_repos || []);
  const otherRepos = repos.filter(x => x.id !== repoId);

  openQuickModal(r ? `Cấu Hình Dự Án & Runbook Repo: ${r.name} (${r.ref_code ? '#' + r.ref_code : ''})` : 'Đăng Ký Git Repo Mới Vào Tab IT', `
    <input id="qmRepoId" type="hidden" value="${esc(r?.id || '')}">
    <div style="display:grid;grid-template-columns:1.2fr 1fr 0.8fr;gap:8px;">
      <input id="qmRepoName" class="brand-input" placeholder="Tên Repo (vd: khaihoan-content-hub)" value="${esc(r?.name || '')}">
      <input id="qmRepoGroup" class="brand-input" placeholder="Nhóm Dự án (vd: POS & Cửa Hàng)" value="${esc(r?.project_group || presetGroup || '')}">
      <input id="qmRepoVersion" class="brand-input" placeholder="Version (vd: v17.5)" value="${esc(r?.current_version || '')}">
    </div>
    <div style="display:grid;grid-template-columns:120px 1fr 110px;gap:8px;">
      <select id="qmRepoProvider" class="filter-select">
        ${['github', 'gitlab', 'gitea', 'custom'].map(p => `<option value="${p}" ${(r?.provider || 'github') === p ? 'selected' : ''}>${p.toUpperCase()}</option>`).join('')}
      </select>
      <input id="qmRepoHtml" class="brand-input" placeholder="URL Git (https://github.com/tai-khoan/ten-repo)" value="${esc(r?.html_url || '')}">
      <input id="qmRepoBranch" class="brand-input" placeholder="Branch (main)" value="${esc(r?.default_branch || 'main')}">
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <input id="qmRepoTarget" class="brand-input" placeholder="Máy chủ / Nơi chạy (vd: Xeon Docker :8896)" value="${esc(r?.deploy_target || '')}">
      <input id="qmRepoServerPath" class="brand-input" style="font-family:ui-monospace,monospace;" placeholder="Đường dẫn thư mục trên Server (vd: Xeon: C:\\khaihoan-content-hub)" value="${esc(r?.server_path || '')}">
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <input id="qmRepoDeploy" class="brand-input" placeholder="URL Truy cập Web/App (https://...)" value="${esc(r?.deploy_url || '')}">
      <input id="qmRepoHealthUrl" class="brand-input" placeholder="URL Ping Health Check (https://.../health)" value="${esc(r?.health_url || '')}">
    </div>
    <input id="qmRepoDesc" class="brand-input" placeholder="Mô tả ngắn vai trò của Repo này trong hệ thống" value="${esc(r?.description || '')}">

    <div>
      <div style="font-size:11px;font-weight:700;color:#6ee7b7;margin-bottom:4px;">LỆNH UPDATE / DEPLOY CHUẨN (Tự động điền sẵn mỗi khi tạo đợt Update cho Repo này):</div>
      <textarea id="qmRepoUpdateCmds" class="notion-textarea-canvas" style="min-height:62px;font-family:ui-monospace,Consolas,monospace;font-size:11.5px;color:#bae6fd;" placeholder="ssh xeon &quot;Set-Location 'C:\\...'; git pull origin main; docker compose restart&quot;">${esc(r?.update_commands || '')}</textarea>
    </div>

    ${otherRepos.length ? `
      <div>
        <div style="font-size:11px;font-weight:600;color:var(--text-muted);margin-bottom:5px;">Liên thông API / Database với các Repo khác:</div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;max-height:92px;overflow-y:auto;">
          ${otherRepos.map(o => `
            <label class="perm-chip" style="font-size:11px;padding:3px 8px;">
              <input type="checkbox" class="qm-linked-repo-cb" value="${esc(o.id)}" ${linked.has(o.id) ? 'checked' : ''}>
              <span>${esc(o.name)}</span>
            </label>
          `).join('')}
        </div>
      </div>
    ` : ''}

    <textarea id="qmRepoArch" class="notion-textarea-canvas" style="min-height:76px;font-size:12px;" placeholder="Ghi chú kiến trúc, port, container Docker, biến .env quan trọng để IT nắm ngay...">${esc(r?.architecture_doc || '')}</textarea>

    <div style="display:flex;justify-content:space-between;align-items:center;margin-top:6px;">
      ${r ? `<button class="btn-notion danger" onclick="deleteDevRepoItem('${esc(r.id)}', '${esc(r.name)}')">Xóa Repo</button>` : '<span></span>'}
      <div style="display:flex;gap:8px;">
        <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
        <button class="btn-notion primary" onclick="saveDevRepoModal()">Lưu Cấu Hình Repo</button>
      </div>
    </div>
  `);
};

window.saveDevRepoModal = async () => {
  const id = $('qmRepoId')?.value || '';
  const linked_repos = [...document.querySelectorAll('.qm-linked-repo-cb:checked')].map(cb => cb.value);
  const body = {
    id,
    name: ($('qmRepoName')?.value || '').trim(),
    project_group: ($('qmRepoGroup')?.value || '').trim(),
    current_version: ($('qmRepoVersion')?.value || '').trim(),
    provider: ($('qmRepoProvider')?.value || 'github').trim(),
    html_url: ($('qmRepoHtml')?.value || '').trim(),
    default_branch: ($('qmRepoBranch')?.value || '').trim() || 'main',
    deploy_target: ($('qmRepoTarget')?.value || '').trim(),
    server_path: ($('qmRepoServerPath')?.value || '').trim(),
    deploy_url: ($('qmRepoDeploy')?.value || '').trim(),
    health_url: ($('qmRepoHealthUrl')?.value || '').trim(),
    description: ($('qmRepoDesc')?.value || '').trim(),
    update_commands: ($('qmRepoUpdateCmds')?.value || '').trim(),
    linked_repos,
    architecture_doc: $('qmRepoArch')?.value || '',
  };
  if (!body.name && !body.html_url) return toast('Cần nhập Tên Repo hoặc URL Git!');
  try {
    await req(id ? `/api/dev/repos/${id}` : '/api/dev/repos', {
      method: id ? 'PATCH' : 'POST',
      body: JSON.stringify(body),
    });
    closeQuickModal();
    toast('Đã lưu thông tin Repo & Runbook!');
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

window.deleteDevRepoItem = async (rid, name) => {
  if (!confirm(`Xóa Repo "${name}" khỏi danh sách Tab IT?`)) return;
  try {
    await req(`/api/dev/repos/${rid}`, { method: 'DELETE' });
    closeQuickModal();
    toast('Đã xóa Repo');
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

// -----------------------------------------------------------------
// DEV TASK SIDE PEEK (#IT-XXX RUNBOOK SHEET)
// -----------------------------------------------------------------
window.onDevColDrop = async (e, newStatus) => {
  e.preventDefault();
  e.currentTarget.classList.remove('drag-over');
  const tid = e.dataTransfer.getData('text/plain') || DRAGGED_DEV_ID;
  if (!tid) return;
  await quickAdvanceDevTask(tid, newStatus);
};

window.openDevTaskModal = (taskId = '') => openDevTaskSidePeek(taskId);

window.openDevTaskSidePeek = async (taskId = '', presetRepoId = '') => {
  if (!(DEV_GIT_CACHE.repos || []).length) await loadDevGitData(false);
  const repos = DEV_GIT_CACHE.repos || [];
  const allTasks = STATE.dev_tasks || DEV_GIT_CACHE.tasks || [];
  const existing = taskId ? allTasks.find(t => t.id === taskId) : null;

  $('devPeekAssignee').innerHTML = '<option value="">-- Chưa giao --</option>' + (STATE.users || []).map(u => `<option value="${esc(u.id)}">${esc(u.display_name)} (${esc(u.role)})</option>`).join('');
  $('devPeekRepoId').innerHTML = '<option value="">— Không gắn Repo cụ thể —</option>' + repos.map(r => `<option value="${esc(r.id)}">[${esc(r.project_group)}] ${esc(r.account_label ? `${r.account_label}/` : '')}${esc(r.name)}</option>`).join('');

  $('devPeekId').value = existing ? existing.id : '';
  $('devPeekHeaderLabel').textContent = existing ? 'Đầu Việc Kỹ Thuật IT' : 'Giao Đầu Việc IT Mới';
  if ($('devPeekRefBadge')) {
    $('devPeekRefBadge').style.display = existing?.ref_code ? 'inline-flex' : 'none';
    $('devPeekRefBadge').textContent = existing?.ref_code ? `#${existing.ref_code}` : '';
  }
  $('btnDeleteDevPeek').style.display = existing ? 'inline-flex' : 'none';
  if ($('btnSpawnUpdateFromTask')) $('btnSpawnUpdateFromTask').style.display = existing ? 'inline-flex' : 'none';

  const chosenRepoId = existing?.repo_id || presetRepoId || '';
  const chosenRepo = repos.find(r => r.id === chosenRepoId);

  $('devPeekTitle').value = existing?.title || '';
  $('devPeekRepoId').value = chosenRepoId;
  $('devPeekBranch').value = existing?.branch_name || '';
  if ($('devPeekTargetEnv')) $('devPeekTargetEnv').value = existing?.target_env || (chosenRepo?.deploy_target?.toLowerCase().includes('xeon') ? 'xeon' : '');
  $('devPeekGitLink').value = existing?.git_link || '';
  $('devPeekModule').value = existing?.module || chosenRepo?.project_group || DEV_FILTER_MODULE || 'Content Hub';
  $('devPeekType').value = existing?.task_type || 'feature';
  $('devPeekPriority').value = existing?.priority || 'medium';
  $('devPeekStatus').value = existing?.status || 'backlog';
  $('devPeekAssignee').value = existing ? (existing.assignee_id || '') : (CURRENT_USER?.id || '');
  $('devPeekDue').value = existing?.due_date || '';
  $('devPeekDesc').value = existing?.description || '';
  $('devPeekCommands').value = existing?.env_commands || (!existing && chosenRepo?.update_commands ? chosenRepo.update_commands : '');
  $('devPeekTestNotes').value = existing?.test_notes || '';
  if ($('devPeekResultSummary')) $('devPeekResultSummary').value = existing?.result_summary || '';

  const relSet = new Set(existing?.related_repos || []);
  if ($('devPeekRelatedRow') && $('devPeekRelatedReposBox')) {
    $('devPeekRelatedRow').style.display = repos.length > 1 ? 'grid' : 'none';
    $('devPeekRelatedReposBox').innerHTML = repos.map(r => `
      <label class="perm-chip" style="font-size:11px;padding:2px 7px;">
        <input type="checkbox" class="dev-peek-rel-cb" value="${esc(r.id)}" ${relSet.has(r.id) ? 'checked' : ''}>
        <span>${esc(r.name)}</span>
      </label>
    `).join('');
  }

  DEV_PEEK_CHECKLIST = Array.isArray(existing?.checklist) ? existing.checklist.map(c => ({ ...c })) : [];
  renderDevChecklist();
  onDevPeekRepoChange();

  $('devPeekPanel').classList.add('open');
  $('devPeekBackdrop').style.display = 'block';
  refreshIcons();
};

window.closeDevTaskSidePeek = () => {
  $('devPeekPanel').classList.remove('open');
  $('devPeekBackdrop').style.display = 'none';
};

window.onDevPeekRepoChange = () => {
  const rid = $('devPeekRepoId')?.value || '';
  const card = $('devPeekRepoCard');
  const repos = DEV_GIT_CACHE.repos || [];
  const r = repos.find(x => x.id === rid);
  if (!r) {
    card.style.display = 'none';
    return;
  }
  if (!$('devPeekId').value) {
    if (r.project_group) $('devPeekModule').value = r.project_group;
    if (!$('devPeekCommands').value.trim() && r.update_commands) $('devPeekCommands').value = r.update_commands;
  }
  const rMap = Object.fromEntries(repos.map(x => [x.id, x]));
  const linked = (r.linked_repos || []).map(id => rMap[id]?.name).filter(Boolean);
  card.style.display = 'flex';
  card.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
      <div>
        <div style="font-size:13px;font-weight:700;color:#67e8f9;display:flex;align-items:center;gap:6px;">
          ${r.ref_code ? `<span class="it-ref-code repo">#${esc(r.ref_code)}</span>` : ''}
          <span>${esc(r.full_name || r.name)}</span>
          <span style="font-size:11px;color:var(--text-dim);font-weight:500;">(⎇ ${esc(r.default_branch || 'main')})</span>
        </div>
        <div style="font-size:11px;color:var(--text-muted);margin-top:3px;">
          ${r.deploy_target ? `Đích: <strong>${esc(r.deploy_target)}</strong>` : ''}
          ${r.server_path ? ` · Path: <code>${esc(r.server_path)}</code>` : ''}
        </div>
        ${linked.length ? `<div style="font-size:11px;color:#93c5fd;margin-top:2px;">Liên thông: ${linked.map(esc).join(' · ')}</div>` : ''}
      </div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;">
        ${r.server_path ? `<button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;" onclick="copyRawText(${JSON.stringify(r.server_path).replace(/"/g, '&quot;')}, 'Đã copy đường dẫn Server')">Copy Path</button>` : ''}
        <button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;" onclick="copyGitCloneCmd('${esc(r.clone_url || r.html_url)}')">Copy git clone</button>
        ${r.html_url ? `<button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;" onclick="window.open('${esc(r.html_url)}','_blank')">Mở Git ↗</button>` : ''}
      </div>
    </div>
    ${r.architecture_doc ? `<div style="font-size:11.5px;color:var(--text-muted);background:#0d1018;padding:8px 10px;border-radius:var(--radius-sm);white-space:pre-wrap;border:1px solid var(--border-subtle);">${esc(r.architecture_doc)}</div>` : ''}
  `;
};

function renderDevChecklist() {
  const box = $('devChecklistItems');
  const doneCount = DEV_PEEK_CHECKLIST.filter(c => c.done).length;
  $('devChecklistProgress').textContent = `${doneCount}/${DEV_PEEK_CHECKLIST.length} xong`;
  box.innerHTML = DEV_PEEK_CHECKLIST.map((item, idx) => `
    <div style="display:flex;align-items:center;gap:8px;background:#0f121b;border:1px solid var(--border-subtle);border-radius:var(--radius-sm);padding:6px 10px;">
      <input type="checkbox" ${item.done ? 'checked' : ''} onchange="DEV_PEEK_CHECKLIST[${idx}].done=this.checked;renderDevChecklist();" style="cursor:pointer;accent-color:#10b981;">
      <span style="font-family:ui-monospace,monospace;font-size:11px;color:var(--text-dim);">${idx + 1}.</span>
      <input class="brand-input" style="flex:1;padding:2px 6px;font-size:12.5px;background:transparent;border-color:transparent;${item.done ? 'text-decoration:line-through;color:var(--text-dim);' : 'color:var(--text);'}" value="${esc(item.text)}" onchange="DEV_PEEK_CHECKLIST[${idx}].text=this.value;">
      <button type="button" class="btn-notion danger" style="padding:2px 6px;font-size:10.5px;" onclick="DEV_PEEK_CHECKLIST.splice(${idx},1);renderDevChecklist();">✕</button>
    </div>
  `).join('') || '<div style="font-size:11.5px;color:var(--text-dim);">Chưa có bước nào. Bấm "+ Mẫu Feature / Sửa Bug / Update Server" ở trên hoặc gõ thêm bước để IT cứ thế nhìn làm theo.</div>';
}

window.applyDevChecklistPreset = presetKey => {
  const lines = CHECKLIST_PRESETS[presetKey] || [];
  if (!lines.length) return;
  const existingTexts = new Set(DEV_PEEK_CHECKLIST.map(x => x.text));
  lines.forEach(txt => {
    if (!existingTexts.has(txt)) DEV_PEEK_CHECKLIST.push({ text: txt, done: false });
  });
  if (presetKey === 'update' && $('devPeekType')) $('devPeekType').value = 'update';
  if (presetKey === 'bug' && $('devPeekType')) $('devPeekType').value = 'bug';
  renderDevChecklist();
};

window.addDevCheckItem = () => {
  const inp = $('devNewCheckItem');
  const txt = (inp?.value || '').trim();
  if (!txt) return;
  DEV_PEEK_CHECKLIST.push({ text: txt, done: false });
  inp.value = '';
  renderDevChecklist();
};

window.copyDevCheckoutCmd = async () => {
  const br = ($('devPeekBranch')?.value || '').trim() || 'feat/new-task';
  await copyRawText(`git checkout -b ${br}`, `Đã copy: git checkout -b ${br}`);
};

window.copyDevEnvCommands = async () => {
  const cmd = ($('devPeekCommands')?.value || '').trim();
  if (!cmd) return toast('Chưa có lệnh nào để copy');
  await copyRawText(cmd, 'Đã copy lệnh chạy / deploy!');
};

window.copyDevAiPrompt = async () => {
  const rid = $('devPeekRepoId')?.value || '';
  const r = (DEV_GIT_CACHE.repos || []).find(x => x.id === rid);
  const refBadge = ($('devPeekRefBadge')?.textContent || '').trim();
  const clText = DEV_PEEK_CHECKLIST.map((c, i) => `${i + 1}. [${c.done ? 'x' : ' '}] ${c.text}`).join('\n');
  const prompt = [
    `# TASK ${refBadge}: ${$('devPeekTitle').value.trim() || '(Chưa đặt tên)'}`.trim(),
    r ? `- Repo chính: ${r.full_name || r.name} (${r.html_url || r.clone_url})` : `- Dự án: ${$('devPeekModule').value}`,
    r?.server_path ? `- Đường dẫn Server/Local: ${r.server_path}` : '',
    r?.deploy_target ? `- Môi trường chạy: ${r.deploy_target}` : '',
    $('devPeekBranch').value.trim() ? `- Branch: ${$('devPeekBranch').value.trim()}` : '',
    `- Phân loại: ${$('devPeekType').value} | Ưu tiên: ${$('devPeekPriority').value}`,
    '',
    '## Đặc tả kỹ thuật:',
    $('devPeekDesc').value.trim() || '(Thực hiện theo tiêu đề & checklist)',
    clText ? `\n## Các bước thực hiện & nghiệm thu:\n${clText}` : '',
    $('devPeekCommands').value.trim() ? `\n## Lệnh chạy / test / deploy:\n\`\`\`bash\n${$('devPeekCommands').value.trim()}\n\`\`\`` : '',
    refBadge ? `\nSau khi hoàn thành, cập nhật task ${refBadge} trên Content Hub MCP (hub_upsert_dev_task / hub_upsert_project_update).` : '',
  ].filter(Boolean).join('\n');
  await copyRawText(prompt, 'Đã copy Prompt kỹ thuật đầy đủ cho Anti / Cursor!');
};

window.saveDevTaskSidePeek = async () => {
  const id = $('devPeekId').value;
  const related_repos = [...document.querySelectorAll('.dev-peek-rel-cb:checked')].map(cb => cb.value);
  const payload = {
    id,
    title: $('devPeekTitle').value.trim() || 'Đầu việc kỹ thuật mới',
    repo_id: $('devPeekRepoId').value,
    related_repos,
    branch_name: $('devPeekBranch').value.trim(),
    target_env: $('devPeekTargetEnv')?.value || '',
    git_link: $('devPeekGitLink').value.trim(),
    module: $('devPeekModule').value.trim() || 'Content Hub',
    task_type: $('devPeekType').value,
    priority: $('devPeekPriority').value,
    status: $('devPeekStatus').value,
    assignee_id: $('devPeekAssignee').value,
    due_date: $('devPeekDue').value,
    description: $('devPeekDesc').value,
    env_commands: $('devPeekCommands').value,
    test_notes: $('devPeekTestNotes').value,
    result_summary: $('devPeekResultSummary')?.value || '',
    checklist: DEV_PEEK_CHECKLIST,
  };
  try {
    const saved = await req('/api/dev/tasks', { method: 'POST', body: JSON.stringify(payload) });
    closeDevTaskSidePeek();
    toast(`Đã lưu đầu việc #${saved.ref_code || ''}!`);
    await loadData();
    if (CURRENT_PAGE === 'dev' || CURRENT_PAGE === 'it_home') await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

window.deleteCurrentDevTask = async () => {
  const id = $('devPeekId')?.value;
  if (!id || !confirm('Xóa đầu việc kỹ thuật này?')) return;
  try {
    await req(`/api/dev/tasks/${id}`, { method: 'DELETE' });
    closeDevTaskSidePeek();
    toast('Đã xóa đầu việc');
    await loadData();
    if (CURRENT_PAGE === 'dev' || CURRENT_PAGE === 'it_home') await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

// -----------------------------------------------------------------
// PROJECT UPDATE & DEPLOY RUNBOOK SIDE PEEK (#UP-XXX)
// -----------------------------------------------------------------
window.spawnUpdateFromCurrentTask = () => {
  const tid = $('devPeekId')?.value || '';
  closeDevTaskSidePeek();
  if (tid) spawnUpdateFromTaskObj(tid);
};

window.spawnUpdateFromTaskObj = async taskId => {
  if (!(DEV_GIT_CACHE.repos || []).length) await loadDevGitData(false);
  const t = (STATE.dev_tasks || DEV_GIT_CACHE.tasks || []).find(x => x.id === taskId);
  if (!t) return;
  await openProjectUpdateSidePeek('', t.repo_id || '', t);
};

window.openProjectUpdateSidePeek = async (updateId = '', presetRepoId = '', fromTask = null) => {
  if (!(DEV_GIT_CACHE.repos || []).length) await loadDevGitData(false);
  const repos = DEV_GIT_CACHE.repos || [];
  const updates = DEV_GIT_CACHE.updates || [];
  const existing = updateId ? updates.find(u => u.id === updateId) : null;

  $('updPeekAssignee').innerHTML = '<option value="">-- Người phụ trách --</option>' + (STATE.users || []).map(u => `<option value="${esc(u.id)}">${esc(u.display_name)} (${esc(u.role)})</option>`).join('');
  $('updPeekRepoId').innerHTML = '<option value="">— Chọn Repo cần Update —</option>' + repos.map(r => `<option value="${esc(r.id)}">[${esc(r.project_group)}] ${esc(r.name)}</option>`).join('');

  const effRepoId = existing?.repo_id || presetRepoId || fromTask?.repo_id || '';
  const rp = repos.find(x => x.id === effRepoId);

  $('updPeekId').value = existing ? existing.id : '';
  $('updPeekId').dataset.linkedTaskId = fromTask?.id || '';
  $('updPeekHeaderLabel').textContent = existing ? 'Đợt Update & Deploy Dự Án' : 'Lên Lệnh Update Dự Án Mới';
  if ($('updPeekRefBadge')) {
    $('updPeekRefBadge').style.display = existing?.ref_code ? 'inline-flex' : 'none';
    $('updPeekRefBadge').textContent = existing?.ref_code ? `#${existing.ref_code}` : '';
  }
  $('btnDeleteUpdPeek').style.display = existing ? 'inline-flex' : 'none';

  $('updPeekRepoId').value = effRepoId;
  $('updPeekBranch').value = existing?.branch_name || fromTask?.branch_name || rp?.default_branch || 'main';
  $('updPeekCommit').value = existing?.commit_sha || (rp?.last_commit_sha ? rp.last_commit_sha.slice(0, 12) : '');
  $('updPeekVersion').value = existing?.version_tag || rp?.current_version || '';
  $('updPeekEnv').value = existing?.environment || fromTask?.target_env || (rp?.deploy_target?.toLowerCase().includes('xeon') ? 'xeon' : 'production');
  $('updPeekType').value = existing?.update_type || (fromTask?.task_type === 'hotfix' ? 'hotfix' : 'release');
  $('updPeekStatus').value = existing?.status || 'planned';
  $('updPeekAssignee').value = existing?.assignee_id || fromTask?.assignee_id || CURRENT_USER?.id || '';
  $('updPeekVerifyUrl').value = existing?.verify_url || rp?.health_url || rp?.deploy_url || '';

  const defaultTitle = fromTask
    ? `Deploy #${fromTask.ref_code || ''}: ${fromTask.title}`
    : (rp ? `Update ${rp.name}${rp.last_commit_sha ? ' (' + rp.last_commit_sha.slice(0, 7) + ')' : ''}` : '');
  $('updPeekTitle').value = existing?.title || defaultTitle;

  const defaultChangelog = fromTask
    ? `- Triển khai từ đầu việc #${fromTask.ref_code || ''}: ${fromTask.title}\n${fromTask.result_summary ? '- ' + fromTask.result_summary : ''}`.trim()
    : (rp?.last_commit_msg ? `- Commit mới nhất (${(rp.last_commit_sha || '').slice(0, 7)}): ${rp.last_commit_msg}` : '');
  $('updPeekChangelog').value = existing?.changelog || defaultChangelog;
  $('updPeekCommands').value = existing?.run_commands || fromTask?.env_commands || rp?.update_commands || '';
  $('updPeekRollback').value = existing?.rollback_plan || '';

  UPD_PEEK_STEPS = Array.isArray(existing?.steps) && existing.steps.length
    ? existing.steps.map(s => ({ ...s }))
    : CHECKLIST_PRESETS.update.map(txt => ({ text: txt, done: false }));
  renderUpdStepsList();

  $('devUpdatePeekPanel').classList.add('open');
  $('devUpdatePeekBackdrop').style.display = 'block';
  refreshIcons();
};

window.closeProjectUpdateSidePeek = () => {
  $('devUpdatePeekPanel').classList.remove('open');
  $('devUpdatePeekBackdrop').style.display = 'none';
};

window.onUpdPeekRepoChange = () => {
  const rid = $('updPeekRepoId')?.value || '';
  const rp = (DEV_GIT_CACHE.repos || []).find(x => x.id === rid);
  if (!rp || $('updPeekId').value) return;
  $('updPeekBranch').value = rp.default_branch || 'main';
  if (rp.last_commit_sha) $('updPeekCommit').value = rp.last_commit_sha.slice(0, 12);
  if (rp.current_version && !$('updPeekVersion').value) $('updPeekVersion').value = rp.current_version;
  if (rp.update_commands) $('updPeekCommands').value = rp.update_commands;
  if (rp.health_url || rp.deploy_url) $('updPeekVerifyUrl').value = rp.health_url || rp.deploy_url;
  if (!$('updPeekTitle').value.trim()) {
    $('updPeekTitle').value = `Update ${rp.name}${rp.last_commit_sha ? ' (' + rp.last_commit_sha.slice(0, 7) + ')' : ''}`;
  }
  if (!$('updPeekChangelog').value.trim() && rp.last_commit_msg) {
    $('updPeekChangelog').value = `- Commit ${(rp.last_commit_sha || '').slice(0, 7)}: ${rp.last_commit_msg}`;
  }
};

function renderUpdStepsList() {
  const box = $('updStepsList');
  const doneCnt = UPD_PEEK_STEPS.filter(s => s.done).length;
  $('updStepsProgress').textContent = `${doneCnt}/${UPD_PEEK_STEPS.length} xong`;
  box.innerHTML = UPD_PEEK_STEPS.map((s, idx) => `
    <div style="display:flex;align-items:center;gap:8px;background:#0f121b;border:1px solid var(--border-subtle);border-radius:var(--radius-sm);padding:6px 10px;">
      <input type="checkbox" ${s.done ? 'checked' : ''} onchange="UPD_PEEK_STEPS[${idx}].done=this.checked;renderUpdStepsList();" style="cursor:pointer;accent-color:#10b981;">
      <span style="font-family:ui-monospace,monospace;font-size:11px;color:var(--text-dim);">${idx + 1}.</span>
      <input class="brand-input" style="flex:1;padding:2px 6px;font-size:12.5px;background:transparent;border-color:transparent;${s.done ? 'text-decoration:line-through;color:var(--text-dim);' : 'color:var(--text);'}" value="${esc(s.text)}" onchange="UPD_PEEK_STEPS[${idx}].text=this.value;">
      <button type="button" class="btn-notion danger" style="padding:2px 6px;font-size:10.5px;" onclick="UPD_PEEK_STEPS.splice(${idx},1);renderUpdStepsList();">✕</button>
    </div>
  `).join('');
}

window.addUpdStepItem = () => {
  const inp = $('updNewStepInput');
  const txt = (inp?.value || '').trim();
  if (!txt) return;
  UPD_PEEK_STEPS.push({ text: txt, done: false });
  inp.value = '';
  renderUpdStepsList();
};

window.saveProjectUpdateSidePeek = async (forceStatus = '') => {
  const id = $('updPeekId').value;
  const linkedTid = $('updPeekId').dataset.linkedTaskId || '';
  const rid = $('updPeekRepoId').value;
  const rp = (DEV_GIT_CACHE.repos || []).find(x => x.id === rid);
  const status = forceStatus || $('updPeekStatus').value;
  const stepsToSave = status === 'deployed'
    ? UPD_PEEK_STEPS.map(s => ({ ...s, done: true }))
    : UPD_PEEK_STEPS;

  const payload = {
    id,
    title: $('updPeekTitle').value.trim() || 'Đợt cập nhật dự án',
    repo_id: rid,
    project_group: rp?.project_group || 'Chung',
    branch_name: $('updPeekBranch').value.trim() || 'main',
    commit_sha: $('updPeekCommit').value.trim(),
    version_tag: $('updPeekVersion').value.trim(),
    environment: $('updPeekEnv').value,
    update_type: $('updPeekType').value,
    status,
    assignee_id: $('updPeekAssignee').value,
    verify_url: $('updPeekVerifyUrl').value.trim(),
    changelog: $('updPeekChangelog').value,
    run_commands: $('updPeekCommands').value,
    rollback_plan: $('updPeekRollback').value,
    steps: stepsToSave,
    linked_task_ids: linkedTid ? [linkedTid] : undefined,
  };
  try {
    const saved = await req('/api/dev/updates', { method: 'POST', body: JSON.stringify(payload) });
    closeProjectUpdateSidePeek();
    toast(status === 'deployed' ? `Đã chốt Live #${saved.ref_code || ''} & đồng bộ Commit lên Repo!` : `Đã lưu đợt Update #${saved.ref_code || ''}!`);
    await loadData();
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};

window.deleteCurrentProjectUpdate = async () => {
  const id = $('updPeekId')?.value;
  if (!id || !confirm('Xóa đợt Update dự án này?')) return;
  try {
    await req(`/api/dev/updates/${id}`, { method: 'DELETE' });
    closeProjectUpdateSidePeek();
    toast('Đã xóa đợt Update');
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
};
