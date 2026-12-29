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

let DRAGGED_DEV_ID = null;

let DEV_GIT_CACHE = {
  projects: [],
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
  ['projects', 'databases', 'servers', 'connections', 'repos', 'tasks', 'updates'].forEach(k => {
    if (Array.isArray(data[k])) {
      DEV_GIT_CACHE[k] = data[k];
      STATE[`dev_${k}`] = data[k];
    }
  });
  if (data.summary) {
    DEV_GIT_CACHE.summary = data.summary;
    STATE.dev_summary = data.summary;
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

  return `
    <div class="it-toolbar">
      <div class="it-seg-group" style="flex-wrap:wrap;">
        <button type="button" class="it-seg-btn ${activeKey === 'it_home' ? 'active' : ''}" onclick="selectItNav('it_home')">
          <i data-lucide="layout-dashboard"></i>
          <span>Tổng quan Dự án &amp; Repo (${allRepos.length})</span>
        </button>
        <button type="button" class="it-seg-btn ${activeKey === 'infra' ? 'active' : ''}" onclick="selectItNav('infra', '')">
          <i data-lucide="database"></i>
          <span>Server &amp; Database (${allDbs.length})</span>
        </button>
        <button type="button" class="it-seg-btn ${activeKey === 'tasks' ? 'active' : ''}" onclick="selectItNav('tasks', DEV_FILTER_MODULE)">
          <i data-lucide="list-checks"></i>
          <span>Đầu việc IT (${openTasksCnt})</span>
        </button>
        <button type="button" class="it-seg-btn ${activeKey === 'updates' ? 'active' : ''}" onclick="selectItNav('updates', '')">
          <i data-lucide="rocket"></i>
          <span>Update &amp; Deploy (${activeUpdCnt}${needUpdReposCnt ? ` · ${needUpdReposCnt} mới` : ''})</span>
        </button>
        <button type="button" class="it-seg-btn ${activeKey === 'repos' ? 'active' : ''}" onclick="selectItNav('repos', '')">
          <i data-lucide="folder-git-2"></i>
          <span>Kho Git Đa Nguồn (${allRepos.length})</span>
        </button>
      </div>

      <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">
        <button type="button" class="btn-notion" onclick="probeInfraLiveNow()" title="Quét trực tiếp CPU/RAM/Disk, các cổng dịch vụ trên Xeon & toàn bộ Database">
          <i data-lucide="activity" style="color:#34d399;"></i> Quét Live Server &amp; DB
        </button>
        <button type="button" class="btn-notion" onclick="refreshAllReposGitNow()" title="Kéo mã Commit mới nhất từ các nguồn Git">
          <i data-lucide="git-commit"></i> Quét Commit Git
        </button>
        <button type="button" class="btn-notion" onclick="openDevDatabaseModal('')">
          <i data-lucide="database"></i> + Thêm DB
        </button>
        <button type="button" class="btn-notion" onclick="openDevRepoModal('')">
          <i data-lucide="folder-plus"></i> + Thêm Repo
        </button>
        <button type="button" class="btn-notion primary" onclick="openDevTaskSidePeek('', DEV_FILTER_REPO)">
          <i data-lucide="plus"></i> Giao việc IT
        </button>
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
// SHARED BLOCK C: BẢN ĐỒ TÓM TẮT TỪNG DỰ ÁN & TOÀN BỘ CÁC REPO ĐI KÈM
// -----------------------------------------------------------------
function _buildProjectsAndAccompanyingReposSectionHtml(projects, repos, databases, allTasks, rMap) {
  const q = DEV_OV_PROJECT_SEARCH.trim().toLowerCase();

  const filteredProjects = projects.filter(p => {
    const pRepos = repos.filter(r => (r.project_group || 'Chung') === p.project_group);
    if (!q) return true;
    const hayProj = `${p.project_group} ${p.display_title} ${p.summary} ${p.data_flow} ${p.primary_server}`.toLowerCase();
    if (hayProj.includes(q)) return true;
    return pRepos.some(r => `${r.ref_code || ''} ${r.name} ${r.full_name} ${r.account_label} ${r.description} ${r.server_path}`.toLowerCase().includes(q));
  });

  const blocksHtml = filteredProjects.map(p => {
    const pRepos = repos.filter(r => (r.project_group || 'Chung') === p.project_group);
    const pDbs = databases.filter(d => (d.project_group || 'Chung') === p.project_group);
    const pOpenTasks = allTasks.filter(t => t.status !== 'done' && (t.module === p.project_group || pRepos.some(r => r.id === t.repo_id)));
    const needUpdCnt = pRepos.filter(r => r.needs_update).length;

    const subReposHtml = pRepos.map(r => {
      const commitUrl = r.last_commit_sha ? _buildCommitUrl(r, r.last_commit_sha) : '';
      const rTasksCnt = allTasks.filter(t => t.status !== 'done' && (t.repo_id === r.id || (t.related_repos || []).includes(r.id))).length;
      return `
        <div class="it-subrepo-card" style="${r.needs_update ? 'border-color:rgba(245,158,11,0.4);' : ''}">
          <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:8px;">
            <div style="min-width:0;flex:1;">
              <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;margin-bottom:3px;">
                ${r.ref_code ? `<span class="it-ref-code repo" style="font-size:10px;padding:1px 5px;" onclick="copyRawText('${esc(r.ref_code)}','Đã copy #${esc(r.ref_code)}')">#${esc(r.ref_code)}</span>` : ''}
                <span class="pill" style="font-size:10px;padding:1px 6px;background:rgba(255,255,255,0.06);color:var(--text-muted);">
                  ${esc(r.provider || 'git')}${r.account_label ? ` / ${esc(r.account_label)}` : ''}
                </span>
                ${r.language ? `<span style="font-size:10.5px;color:var(--text-dim);">${esc(r.language)}</span>` : ''}
              </div>
              <div onclick="openDevRepoModal('${esc(r.id)}')" style="font-size:13.5px;font-weight:700;color:#f8fafc;cursor:pointer;display:flex;align-items:center;gap:6px;">
                <i data-lucide="${r.is_private ? 'lock' : 'git-branch'}" style="width:13px;height:13px;color:${r.is_private ? '#fbbf24' : '#38bdf8'};flex-shrink:0;"></i>
                <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(r.name)}</span>
              </div>
            </div>
            <div style="display:flex;flex-direction:column;align-items:flex-end;gap:3px;flex-shrink:0;">
              ${_renderHealthPill(r)}
              ${r.needs_update ? `<span class="it-update-alert-pill" style="font-size:10px;">Code mới</span>` : ''}
            </div>
          </div>

          <div style="font-size:11.8px;color:var(--text-muted);line-height:1.42;">${esc(r.description || 'Repository thuộc dự án ' + p.project_group)}</div>

          ${(r.deploy_target || r.server_path) ? `
            <div style="font-size:11px;color:var(--text-dim);background:rgba(255,255,255,0.025);padding:5px 8px;border-radius:5px;border:1px solid var(--border-subtle);display:flex;flex-direction:column;gap:2px;">
              ${r.deploy_target ? `<div>Chạy tại: <strong style="color:#a7f3d0;">${esc(r.deploy_target)}</strong></div>` : ''}
              ${r.server_path ? `<div style="font-family:ui-monospace,monospace;color:#bae6fd;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${esc(r.server_path)}">${esc(r.server_path)}</div>` : ''}
            </div>
          ` : ''}

          ${r.last_commit_sha ? `
            <div style="font-size:11px;color:var(--text-dim);display:flex;align-items:center;gap:6px;overflow:hidden;">
              ${commitUrl ? `<a href="${esc(commitUrl)}" target="_blank" class="it-sha-chip">${esc(r.last_commit_sha.slice(0, 7))}</a>` : `<span class="it-sha-chip">${esc(r.last_commit_sha.slice(0, 7))}</span>`}
              <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1;" title="${esc(r.last_commit_msg || '')}">${esc(r.last_commit_msg || 'Commit mới nhất')}</span>
            </div>
          ` : ''}

          <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;padding-top:5px;border-top:1px solid var(--border-subtle);margin-top:auto;">
            <button type="button" class="btn-notion primary" style="padding:3px 8px;font-size:11px;" onclick="openProjectUpdateSidePeek('', '${esc(r.id)}')">
              <i data-lucide="rocket" style="width:11px;height:11px;"></i> Update
            </button>
            <button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;" onclick="openDevTaskSidePeek('', '${esc(r.id)}')">
              + Việc${rTasksCnt ? ` (${rTasksCnt})` : ''}
            </button>
            ${(r.clone_url || r.html_url) ? `<button type="button" class="btn-notion" style="padding:3px 7px;font-size:11px;" onclick="copyGitCloneCmd('${esc(r.clone_url || r.html_url)}')" title="Copy lệnh git clone">Clone</button>` : ''}
            ${r.html_url ? `<a href="${esc(r.html_url)}" target="_blank" class="btn-notion" style="padding:3px 7px;font-size:11px;text-decoration:none;">Git ↗</a>` : ''}
            <button type="button" class="btn-notion" style="padding:3px 7px;font-size:11px;margin-left:auto;" onclick="openDevRepoModal('${esc(r.id)}')" title="Cấu hình chi tiết Repo">
              <i data-lucide="settings-2" style="width:11px;height:11px;"></i>
            </button>
          </div>
        </div>
      `;
    }).join('') || `
      <div style="padding:12px;font-size:12px;color:var(--text-dim);border:1px dashed var(--border);border-radius:var(--radius-md);">
        Chưa gắn Repo nào cho dự án này. Bấm <strong>"+ Thêm Repo"</strong> để gắn mã nguồn.
      </div>
    `;

    return `
      <div class="it-project-block">
        <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap;">
          <div style="min-width:0;flex:1;">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px;">
              <span class="pill" style="background:rgba(59,130,246,0.16);color:#93c5fd;border:1px solid rgba(96,165,250,0.35);font-weight:700;">${esc(p.project_group)}</span>
              ${p.primary_server ? `<span class="it-machine-badge ${_machineBadgeClass(p.primary_server)}"><i data-lucide="server" style="width:11px;height:11px;"></i> ${esc(p.primary_server)}</span>` : ''}
              <span class="pill" style="font-size:11px;background:rgba(255,255,255,0.05);color:var(--text-muted);">${pRepos.length} Repo đi kèm</span>
              ${pDbs.length ? `<span class="pill" style="font-size:11px;background:rgba(34,211,238,0.1);color:#67e8f9;">${pDbs.length} Database</span>` : ''}
              ${pOpenTasks.length ? `<span class="pill" style="font-size:11px;background:rgba(251,191,36,0.14);color:#fcd34d;">${pOpenTasks.length} việc đang mở</span>` : ''}
              ${needUpdCnt ? `<span class="it-update-alert-pill">${needUpdCnt} repo có code mới</span>` : ''}
            </div>
            <h4 style="margin:0;font-size:15.5px;font-weight:700;color:var(--text);">${esc(p.display_title || p.project_group)}</h4>
            <p style="margin:5px 0 0;font-size:12.5px;color:var(--text-muted);line-height:1.5;">${esc(p.summary || '')}</p>
          </div>

          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <button type="button" class="btn-notion" style="padding:4px 9px;font-size:11.5px;" onclick="openEditProjectSummaryModal('${esc(p.project_group)}')">
              <i data-lucide="edit-3" style="width:12px;height:12px;"></i> Sửa tóm tắt
            </button>
            <button type="button" class="btn-notion" style="padding:4px 9px;font-size:11.5px;" onclick="openDevRepoModal('', '${esc(p.project_group)}')">
              <i data-lucide="folder-plus" style="width:12px;height:12px;"></i> + Thêm Repo
            </button>
            <button type="button" class="btn-notion primary" style="padding:4px 9px;font-size:11.5px;" onclick="DEV_FILTER_MODULE='${esc(p.project_group)}';openDevTaskSidePeek('', '${esc(pRepos[0]?.id || '')}')">
              <i data-lucide="plus" style="width:12px;height:12px;"></i> Giao việc Dự án
            </button>
          </div>
        </div>

        ${(p.data_flow || pDbs.length) ? `
          <div class="it-project-flow">
            ${p.data_flow ? `<div><strong style="color:#93c5fd;">Luồng kết nối:</strong> ${esc(p.data_flow)}</div>` : ''}
            ${pDbs.length ? `
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <strong style="color:#6ee7b7;">Database của dự án:</strong>
                ${pDbs.map(d => `
                  <span onclick="openDevDatabaseModal('${esc(d.id)}')" style="cursor:pointer;display:inline-flex;align-items:center;gap:5px;padding:2px 8px;border-radius:5px;background:rgba(16,185,129,0.1);border:1px solid rgba(16,185,129,0.28);font-size:11px;color:#d1fae5;">
                    <strong>#${esc(d.ref_code)}</strong> ${esc(d.name)} <span style="color:#6ee7b7;">(${esc(d.machine_name)})</span>
                  </span>
                `).join('')}
              </div>
            ` : ''}
          </div>
        ` : ''}

        <div class="it-subrepo-grid">
          ${subReposHtml}
        </div>
      </div>
    `;
  }).join('');

  return `
    <div class="home-panel" style="padding:15px 16px;">
      <div class="home-panel-head" style="margin-bottom:12px;flex-wrap:wrap;gap:10px;">
        <div>
          <h3 class="home-panel-title" style="font-size:15px;">
            <i data-lucide="layers" style="width:16px;height:16px;color:#60a5fa;"></i>
            Tóm Tắt Toàn Bộ ${projects.length} Dự Án &amp; ${repos.length} Repo Đi Kèm Trong Hệ Sinh Thái
          </h3>
          <div style="font-size:12px;color:var(--text-dim);margin-top:2px;">
            Mỗi khối dự án tóm tắt rõ chức năng, luồng dữ liệu, Database đặt ở máy nào và liệt kê toàn bộ các Git Repo cấu thành dự án đó.
          </div>
        </div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <input class="brand-input" style="width:240px;padding:5px 10px;font-size:12px;" placeholder="Tìm dự án, tên repo, tài khoản Git..." value="${esc(DEV_OV_PROJECT_SEARCH)}" oninput="DEV_OV_PROJECT_SEARCH=this.value;renderDevOverviewDashboard(false);">
          <button type="button" class="btn-notion" style="padding:5px 9px;font-size:11.5px;" onclick="openBulkImportGitModal()">
            <i data-lucide="list-plus"></i> Nhập nhiều URL Git
          </button>
          <button type="button" class="btn-notion" style="padding:5px 9px;font-size:11.5px;" onclick="openConnectGitModal()">
            <i data-lucide="link"></i> Nối Tài khoản Git
          </button>
        </div>
      </div>

      <div class="it-project-list">
        ${blocksHtml}
      </div>
    </div>
  `;
}

// -----------------------------------------------------------------
// 0. IT COMMAND CENTER OVERVIEW (it_home — DEFAULT LANDING WHEN CLICKING "IT")
// -----------------------------------------------------------------
window.renderDevOverviewDashboard = async (fetchFresh = true) => {
  const mount = $('dbViewMount');
  if (!mount) return;

  // Render immediately from STATE if available, then refresh fresh overview if requested
  _hydrateCacheFromStateFallback();
  if (fetchFresh || !DEV_GIT_CACHE.repos.length || !DEV_GIT_CACHE.servers.length) {
    await loadDevGitData(true);
  }

  const allTasks = STATE.dev_tasks || DEV_GIT_CACHE.tasks || [];
  const openTasks = allTasks.filter(t => t.status !== 'done');
  const repos = DEV_GIT_CACHE.repos || [];
  const projects = DEV_GIT_CACHE.projects || [];
  const databases = DEV_GIT_CACHE.databases || [];
  const servers = DEV_GIT_CACHE.servers || [];
  const updates = DEV_GIT_CACHE.updates || [];
  const pendingUpdates = updates.filter(u => ['planned', 'deploying', 'verifying'].includes(u.status));
  const reposNeedingUpdate = repos.filter(r => r.needs_update);
  const onlineDbs = databases.filter(d => d.status === 'online');
  const rMap = Object.fromEntries(repos.map(r => [r.id, r]));
  const uMap = Object.fromEntries((STATE.users || []).map(u => [u.id, u.display_name]));

  const navHtml = _buildTopItNavigation('it_home', allTasks, updates, repos, databases);

  const kpiStrip = `
    <div class="home-kpi-grid">
      <div class="home-kpi-card clickable" onclick="selectItNav('repos', '')">
        <div class="kpi-top"><span>DỰ ÁN &amp; KHO GIT</span><i data-lucide="folder-git-2" style="color:#60a5fa;"></i></div>
        <div class="kpi-val" style="color:#60a5fa;">${projects.length} dự án · ${repos.length} repo</div>
        <div class="kpi-sub">Đã gom từ các tài khoản Git &amp; máy chủ</div>
      </div>
      <div class="home-kpi-card clickable" onclick="selectItNav('infra', '')">
        <div class="kpi-top"><span>DATABASE &amp; SERVER</span><i data-lucide="database" style="color:#34d399;"></i></div>
        <div class="kpi-val" style="color:#34d399;">${onlineDbs.length}/${databases.length} DB Online</div>
        <div class="kpi-sub">${servers.length} cụm máy chủ / trạm đang giám sát</div>
      </div>
      <div class="home-kpi-card clickable" onclick="selectItNav('tasks', '')">
        <div class="kpi-top"><span>ĐẦU VIỆC IT ĐANG MỞ</span><i data-lucide="list-checks" style="color:#22d3ee;"></i></div>
        <div class="kpi-val" style="color:#22d3ee;">${openTasks.length}</div>
        <div class="kpi-sub">Quy trình làm việc từng bước (#IT-xxx)</div>
      </div>
      <div class="home-kpi-card clickable" onclick="selectItNav('updates', '')">
        <div class="kpi-top"><span>UPDATE &amp; CODE MỚI</span><i data-lucide="rocket" style="color:#fcd34d;"></i></div>
        <div class="kpi-val" style="color:${(pendingUpdates.length + reposNeedingUpdate.length) ? '#fcd34d' : '#34d399'};">${pendingUpdates.length + reposNeedingUpdate.length}</div>
        <div class="kpi-sub">${pendingUpdates.length} đợt chờ deploy · ${reposNeedingUpdate.length} repo có commit mới</div>
      </div>
    </div>
  `;

  const activeWorkStrip = (openTasks.length || pendingUpdates.length) ? `
    <div class="home-panel" style="padding:14px 16px;">
      <div class="home-panel-head" style="margin-bottom:8px;">
        <h3 class="home-panel-title" style="font-size:14px;"><i data-lucide="terminal-square" style="width:15px;height:15px;color:#22d3ee;"></i> Đầu Việc IT &amp; Lệnh Update Đang Chờ Thực Thi</h3>
        <button type="button" class="btn-notion" style="padding:3px 9px;font-size:11px;" onclick="selectItNav('tasks', '')">Mở Runbook chi tiết ↗</button>
      </div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:8px;">
        ${openTasks.slice(0, 6).map(t => {
          const rp = rMap[t.repo_id];
          return `
            <div onclick="openDevTaskSidePeek('${esc(t.id)}')" style="padding:9px 12px;background:#0f121b;border:1px solid var(--border);border-radius:var(--radius-md);cursor:pointer;display:flex;align-items:center;justify-content:space-between;gap:8px;">
              <div style="min-width:0;flex:1;">
                <div style="display:flex;align-items:center;gap:6px;">
                  ${t.ref_code ? `<span class="it-ref-code">#${esc(t.ref_code)}</span>` : ''}
                  <strong style="font-size:12.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(t.title)}</strong>
                </div>
                <div style="font-size:11px;color:var(--text-dim);margin-top:3px;">${esc(rp ? rp.name : t.module)} · ${esc(uMap[t.assignee_id] || 'Chưa giao')}</div>
              </div>
              <span class="pill prio-${t.priority || 'medium'}" style="font-size:10px;">${esc(t.status)}</span>
            </div>
          `;
        }).join('')}
      </div>
    </div>
  ` : '';

  mount.innerHTML = `
    <div class="it-shell">
      ${navHtml}
      ${kpiStrip}
      ${_buildServersStatusSectionHtml(servers)}
      ${_buildDatabasesTopologySectionHtml(databases, rMap)}
      ${_buildProjectsAndAccompanyingReposSectionHtml(projects, repos, databases, allTasks, rMap)}
      ${activeWorkStrip}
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
// PROJECT SUMMARY & DATABASE MODALS
// -----------------------------------------------------------------
window.openEditProjectSummaryModal = projectGroup => {
  const p = (DEV_GIT_CACHE.projects || []).find(x => x.project_group === projectGroup) || { project_group: projectGroup };
  openQuickModal(`Tóm Tắt Kiến Trúc & Luồng Dữ Liệu Dự Án: ${projectGroup}`, `
    <input id="qmProjGroup" type="hidden" value="${esc(p.project_group)}">
    <div style="display:grid;grid-template-columns:1.4fr 1fr;gap:8px;">
      <input id="qmProjTitle" class="brand-input" placeholder="Tên đầy đủ của Dự án" value="${esc(p.display_title || p.project_group)}">
      <input id="qmProjServer" class="brand-input" placeholder="Máy chủ chạy chính (vd: Server Xeon 192.168.1.140)" value="${esc(p.primary_server || '')}">
    </div>
    <div>
      <div style="font-size:11px;font-weight:700;color:var(--text-muted);margin-bottom:4px;">TÓM TẮT CHỨC NĂNG &amp; VAI TRÒ DỰ ÁN:</div>
      <textarea id="qmProjSummary" class="notion-textarea-canvas" style="min-height:80px;font-size:12.5px;">${esc(p.summary || '')}</textarea>
    </div>
    <div>
      <div style="font-size:11px;font-weight:700;color:#93c5fd;margin-bottom:4px;">LUỒNG KẾT NỐI DỮ LIỆU / API GIỮA CÁC REPO &amp; SERVER:</div>
      <textarea id="qmProjFlow" class="notion-textarea-canvas" style="min-height:70px;font-size:12px;">${esc(p.data_flow || '')}</textarea>
    </div>
    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:6px;">
      <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
      <button class="btn-notion primary" onclick="saveProjectSummaryModal()">Lưu Tóm Tắt Dự Án</button>
    </div>
  `);
};

window.saveProjectSummaryModal = async () => {
  const body = {
    project_group: $('qmProjGroup')?.value || '',
    display_title: ($('qmProjTitle')?.value || '').trim(),
    primary_server: ($('qmProjServer')?.value || '').trim(),
    summary: ($('qmProjSummary')?.value || '').trim(),
    data_flow: ($('qmProjFlow')?.value || '').trim(),
  };
  try {
    await req('/api/dev/projects', { method: 'POST', body: JSON.stringify(body) });
    closeQuickModal();
    toast('Đã cập nhật Hồ sơ Dự án!');
    await refreshCurrentItSurface(true);
  } catch (e) {
    toast(e.message);
  }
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
