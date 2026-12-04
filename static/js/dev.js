// =================================================================
// MODULE 2: DEV & IT HUB (GIT REPOS + LINKED PROJECTS + DEV SUB-PAGE)
// =================================================================
let DEV_MAIN_TAB = 'tasks'; // 'tasks' | 'repos'
let DEV_VIEW_MODE = 'kanban'; // 'kanban' | 'table'
let DEV_FILTER_MODULE = '';
let DEV_FILTER_TYPE = '';
let DEV_FILTER_REPO = '';
let DEV_REPO_FILTER_GROUP = '';
let DRAGGED_DEV_ID = null;

let DEV_GIT_CACHE = { connections: [], repos: [] };
let DEV_PEEK_CHECKLIST = [];

const DEV_STATUS_COLS = [
  { key: 'backlog', label: 'Backlog', icon: '📋' },
  { key: 'in_progress', label: 'Đang làm', icon: '🔨' },
  { key: 'testing', label: 'Testing / QA', icon: '🧪' },
  { key: 'done', label: 'Hoàn thành', icon: '✅' },
];
const DEV_TYPE_LABELS = { feature: 'Feature', bug: 'Bug', automation: 'Automation', infra: 'Infra' };

async function loadDevGitData() {
  try {
    DEV_GIT_CACHE = await req('/api/dev/git/connections');
  } catch (_) {}
}

async function renderDevHubView() {
  const mount = $('dbViewMount');
  await loadDevGitData();

  const allTasks = STATE.dev_tasks || [];
  const repos = DEV_GIT_CACHE.repos || [];
  const conns = DEV_GIT_CACHE.connections || [];
  const rMap = Object.fromEntries(repos.map(r => [r.id, r]));
  const uMap = Object.fromEntries((STATE.users || []).map(u => [u.id, u.display_name]));

  const topTabs = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:14px;">
      <div class="db-tabs-capsule" style="margin-top:0;">
        <div class="db-tab ${DEV_MAIN_TAB === 'tasks' ? 'active' : ''}" onclick="DEV_MAIN_TAB='tasks'; renderDevHubView();">
          <i data-lucide="kanban"></i> Công việc hằng ngày (${allTasks.length})
        </div>
        <div class="db-tab ${DEV_MAIN_TAB === 'repos' ? 'active' : ''}" onclick="DEV_MAIN_TAB='repos'; renderDevHubView();">
          <i data-lucide="git-branch"></i> Kho Git &amp; Dự Án (${repos.length})
        </div>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        ${DEV_MAIN_TAB === 'tasks'
          ? `<button class="btn-notion primary" onclick="openDevTaskSidePeek('')"><i data-lucide="plus"></i> Giao việc Dev mới</button>`
          : `
            <button class="btn-notion" onclick="openConnectGitModal()"><i data-lucide="link"></i> Nối nguồn GitHub</button>
            <button class="btn-notion primary" onclick="openDevRepoModal('')"><i data-lucide="plus"></i> Thêm Repo thủ công</button>
          `
        }
      </div>
    </div>
  `;

  if (DEV_MAIN_TAB === 'repos') {
    mount.innerHTML = topTabs + buildDevReposHtml(conns, repos, rMap, allTasks);
    refreshIcons();
    return;
  }

  // --- TASKS VIEW (KANBAN / TABLE) ---
  const tasks = allTasks.filter(t => {
    if (DEV_FILTER_MODULE && t.module !== DEV_FILTER_MODULE) return false;
    if (DEV_FILTER_TYPE && t.task_type !== DEV_FILTER_TYPE) return false;
    if (DEV_FILTER_REPO && t.repo_id !== DEV_FILTER_REPO) return false;
    return true;
  });

  const filterBar = `
    <div class="filter-bar" style="margin-bottom:14px;">
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
        <div class="db-tabs-capsule" style="margin-top:0;">
          <div class="db-tab ${DEV_VIEW_MODE === 'kanban' ? 'active' : ''}" onclick="DEV_VIEW_MODE='kanban'; renderDevHubView();">
            <i data-lucide="kanban"></i> Kanban
          </div>
          <div class="db-tab ${DEV_VIEW_MODE === 'table' ? 'active' : ''}" onclick="DEV_VIEW_MODE='table'; renderDevHubView();">
            <i data-lucide="table"></i> Bảng Notion
          </div>
        </div>
        <select class="filter-select" onchange="DEV_FILTER_REPO=this.value; renderDevHubView();">
          <option value="">🔀 Mọi Repo (${repos.length})</option>
          ${repos.map(r => `<option value="${esc(r.id)}" ${DEV_FILTER_REPO === r.id ? 'selected' : ''}>${esc(r.project_group)} / ${esc(r.name)}</option>`).join('')}
        </select>
        <select class="filter-select" onchange="DEV_FILTER_MODULE=this.value; renderDevHubView();">
          <option value="">📦 Mọi Module</option>
          ${['Content Hub', 'POS', 'Web', 'Shopee Tool', 'Automation', 'Khác'].map(m => `<option value="${m}" ${DEV_FILTER_MODULE === m ? 'selected' : ''}>${m}</option>`).join('')}
        </select>
        <select class="filter-select" onchange="DEV_FILTER_TYPE=this.value; renderDevHubView();">
          <option value="">🏷️ Mọi loại</option>
          ${Object.entries(DEV_TYPE_LABELS).map(([k, v]) => `<option value="${k}" ${DEV_FILTER_TYPE === k ? 'selected' : ''}>${v}</option>`).join('')}
        </select>
      </div>
      <span class="filter-count">${tasks.length} task</span>
    </div>
  `;

  let bodyHtml = '';
  if (DEV_VIEW_MODE === 'kanban') {
    const bySt = { backlog: [], in_progress: [], testing: [], done: [] };
    tasks.forEach(t => { (bySt[t.status] = bySt[t.status] || []).push(t); });
    bodyHtml = `
      <div class="kanban-board">
        ${DEV_STATUS_COLS.map(col => `
          <div class="kanban-col" style="flex:1;min-width:260px;">
            <div class="kanban-col-header">
              <span>${col.icon} ${col.label}</span>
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
                return `
                  <div class="kanban-card" draggable="true"
                       ondragstart="DRAGGED_DEV_ID='${t.id}'; event.dataTransfer.setData('text/plain', '${t.id}'); event.target.classList.add('dragging');"
                       ondragend="event.target.classList.remove('dragging');"
                       onclick="openDevTaskSidePeek('${t.id}')">
                    <div class="kanban-card-top">
                      <span class="pill prio-${t.priority}">${t.priority.toUpperCase()}</span>
                      <span class="pill" style="background:rgba(6,182,212,0.12);color:#22d3ee;border:1px solid rgba(6,182,212,0.25);">${esc(rp ? rp.name : t.module)}</span>
                    </div>
                    <div class="kanban-card-title">${esc(t.title)}</div>
                    ${t.branch_name ? `<div style="font-size:10.5px;font-family:ui-monospace,monospace;color:#93c5fd;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">⎇ ${esc(t.branch_name)}</div>` : ''}
                    <div class="kanban-card-meta">
                      <span>${DEV_TYPE_LABELS[t.task_type] || t.task_type} · ${esc(uMap[t.assignee_id] || 'Chưa giao')}</span>
                      <span>${cl.length ? `✓ ${clDone}/${cl.length} ` : ''}${esc(t.due_date || '')}</span>
                    </div>
                  </div>
                `;
              }).join('')}
            </div>
          </div>
        `).join('')}
      </div>
    `;
  } else {
    bodyHtml = `
      <div class="notion-table-wrap">
        <table class="notion-table">
          <thead>
            <tr>
              <th>Tên công việc</th>
              <th>Repo / Module</th>
              <th>Branch</th>
              <th>Loại &amp; Ưu tiên</th>
              <th>Tiến độ</th>
              <th>Phụ trách</th>
              <th>Deadline</th>
            </tr>
          </thead>
          <tbody>
            ${tasks.map(t => {
              const rp = rMap[t.repo_id];
              const cl = t.checklist || [];
              const clDone = cl.filter(x => x.done).length;
              return `
                <tr style="cursor:pointer;" onclick="openDevTaskSidePeek('${t.id}')">
                  <td>
                    <strong>${esc(t.title)}</strong>
                    ${cl.length ? `<span style="margin-left:6px;font-size:11px;color:#34d399;">✓ ${clDone}/${cl.length}</span>` : ''}
                  </td>
                  <td>
                    ${rp ? `<span class="pill" style="background:rgba(6,182,212,0.14);color:#22d3ee;font-size:11px;">🔀 ${esc(rp.name)}</span>` : `<span class="pill" style="background:rgba(255,255,255,0.06);color:var(--text-muted);">${esc(t.module)}</span>`}
                  </td>
                  <td style="font-family:ui-monospace,monospace;font-size:11.5px;color:#93c5fd;">${esc(t.branch_name || '—')}</td>
                  <td>
                    <span class="pill prio-${t.priority}" style="font-size:10px;">${t.priority}</span>
                    <span style="font-size:11.5px;color:var(--text-muted);margin-left:4px;">${DEV_TYPE_LABELS[t.task_type] || t.task_type}</span>
                  </td>
                  <td>${(DEV_STATUS_COLS.find(c => c.key === t.status) || {}).icon || ''} ${t.status}</td>
                  <td style="color:var(--text-muted);">${esc(uMap[t.assignee_id] || '—')}</td>
                  <td style="color:var(--text-muted);">${esc(t.due_date || '—')}</td>
                </tr>
              `;
            }).join('') || '<tr><td colspan="7" style="text-align:center;padding:32px;color:var(--text-muted);">Chưa có task kỹ thuật nào. Bấm "+ Giao việc Dev mới" để bắt đầu.</td></tr>'}
          </tbody>
        </table>
      </div>
    `;
  }

  mount.innerHTML = topTabs + filterBar + bodyHtml;
  refreshIcons();
}

// -----------------------------------------------------------------
// KHO GIT & DỰ ÁN LIÊN THÔNG
// -----------------------------------------------------------------
function buildDevReposHtml(conns, repos, rMap, allTasks) {
  const groups = Array.from(new Set(repos.map(r => r.project_group || 'Chung'))).sort();
  const filteredRepos = DEV_REPO_FILTER_GROUP ? repos.filter(r => (r.project_group || 'Chung') === DEV_REPO_FILTER_GROUP) : repos;

  const connsHtml = conns.length ? conns.map(c => `
    <div style="background:#171922;border:1px solid var(--border);border-radius:var(--radius-md);padding:9px 12px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
      <div style="display:flex;align-items:center;gap:8px;">
        <i data-lucide="github" style="width:16px;height:16px;color:#f4f4f6;"></i>
        <div>
          <strong style="font-size:12.5px;">${esc(c.label)}</strong>
          <span style="font-size:11px;color:var(--text-dim);margin-left:6px;">${esc(c.username_or_org || (c.has_token ? 'Token: ' + c.token_preview : ''))} · ${c.repo_count || 0} repo · Đồng bộ: ${c.last_synced_at ? esc(c.last_synced_at.replace('T', ' ').slice(0, 16)) : 'Chưa đồng bộ'}</span>
        </div>
      </div>
      <div style="display:flex;gap:6px;">
        <button class="btn-notion primary" style="padding:4px 9px;font-size:11.5px;" onclick="syncGitConnectionNow('${c.id}')">
          <i data-lucide="refresh-cw" style="width:12px;height:12px;"></i> Đồng bộ Repo
        </button>
        <button class="btn-notion danger" style="padding:4px 8px;font-size:11.5px;" onclick="deleteGitConn('${c.id}', '${esc(c.label)}')">✕</button>
      </div>
    </div>
  `).join('') : `
    <div style="background:#14161f;border:1px dashed var(--border-hover);border-radius:var(--radius-lg);padding:16px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
      <div style="font-size:12.5px;color:var(--text-muted);">
        Chưa nối tài khoản Git nào. Bấm <strong>"Nối nguồn GitHub"</strong> để tự động kéo toàn bộ Repo công ty/cá nhân về đây!
      </div>
      <button class="btn-notion primary" onclick="openConnectGitModal()"><i data-lucide="link"></i> Nối GitHub ngay</button>
    </div>
  `;

  const repoCardsHtml = filteredRepos.map(r => {
    const taskCount = allTasks.filter(t => t.repo_id === r.id && t.status !== 'done').length;
    const linkedBadges = (r.linked_repos || []).map(lid => {
      const lr = rMap[lid];
      return lr ? `<span class="pill" style="font-size:10px;padding:1px 6px;background:rgba(168,85,247,0.14);color:#d8b4fe;border:1px solid rgba(168,85,247,0.28);">🔗 ${esc(lr.name)}</span>` : '';
    }).join('');
    return `
      <div class="shop-card">
        <div class="shop-card-head">
          <div style="min-width:0;">
            <div style="font-size:10.5px;font-weight:700;color:#60a5fa;text-transform:uppercase;letter-spacing:0.04em;margin-bottom:2px;">${esc(r.project_group || 'Chung')}</div>
            <div class="shop-card-name" onclick="openDevRepoModal('${r.id}')">
              <i data-lucide="${r.is_private ? 'lock' : 'git-branch'}" style="width:15px;height:15px;color:${r.is_private ? '#fbbf24' : '#22d3ee'};"></i>
              <span style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(r.name)}</span>
            </div>
          </div>
          <span class="pill" style="font-size:10px;padding:2px 6px;background:rgba(255,255,255,0.06);color:var(--text-muted);">${esc(r.language || r.default_branch || 'git')}</span>
        </div>
        <div style="font-size:11.5px;color:var(--text-muted);line-height:1.45;min-height:18px;">${esc(r.description || 'Chưa có mô tả dự án.')}</div>
        <div class="shop-card-meta">
          <span>⎇ ${esc(r.default_branch || 'main')}</span>
          ${r.deploy_url ? `<span>· <a href="${esc(r.deploy_url)}" target="_blank" style="color:#34d399;text-decoration:none;">🌐 Deploy ↗</a></span>` : ''}
          ${r.pushed_at ? `<span>· Push: ${esc(r.pushed_at.slice(0, 10))}</span>` : ''}
        </div>
        ${linkedBadges ? `<div style="display:flex;gap:4px;flex-wrap:wrap;">${linkedBadges}</div>` : ''}
        <div class="shop-card-actions" style="flex-wrap:wrap;">
          <button class="btn-notion primary" style="flex:1;justify-content:center;padding:5px 8px;font-size:11px;" onclick="openDevTaskSidePeek('', '${r.id}')">
            <i data-lucide="plus"></i> Giao việc
          </button>
          <button class="btn-notion" style="padding:5px 8px;font-size:11px;" onclick="DEV_FILTER_REPO='${r.id}';DEV_MAIN_TAB='tasks';renderDevHubView();" title="Xem các task của repo này">
            📋 ${taskCount}
          </button>
          <button class="btn-notion" style="padding:5px 8px;font-size:11px;" onclick="copyGitCloneCmd('${esc(r.clone_url || r.html_url)}')" title="Copy lệnh git clone">
            <i data-lucide="copy"></i>
          </button>
          ${r.html_url ? `<button class="btn-notion" style="padding:5px 8px;font-size:11px;" onclick="window.open('${esc(r.html_url)}','_blank')" title="Mở GitHub"><i data-lucide="external-link"></i></button>` : ''}
          <button class="btn-notion" style="padding:5px 8px;font-size:11px;" onclick="openDevRepoModal('${r.id}')" title="Sửa Dự án & Liên thông Repo"><i data-lucide="settings-2"></i></button>
        </div>
      </div>
    `;
  }).join('') || '<div style="color:var(--text-muted);font-size:12.5px;padding:16px;">Chưa có Repo nào. Hãy bấm <strong>"Nối nguồn GitHub"</strong> hoặc <strong>"Thêm Repo thủ công"</strong>.</div>';

  return `
    <div style="display:flex;flex-direction:column;gap:16px;">
      <div class="home-panel" style="padding:14px 16px;">
        <div class="home-panel-head">
          <h3 class="home-panel-title"><i data-lucide="link-2"></i> Các Nguồn Git Đã Liên Thông (${conns.length})</h3>
        </div>
        <div style="display:flex;flex-direction:column;gap:8px;">${connsHtml}</div>
      </div>

      <div class="home-panel">
        <div class="home-panel-head" style="flex-wrap:wrap;">
          <h3 class="home-panel-title"><i data-lucide="folder-git-2"></i> Danh Sách Repo Theo Dự Án (${filteredRepos.length})</h3>
          <select class="filter-select" onchange="DEV_REPO_FILTER_GROUP=this.value;renderDevHubView();">
            <option value="">Mọi nhóm Dự án (${groups.length})</option>
            ${groups.map(g => `<option value="${esc(g)}" ${DEV_REPO_FILTER_GROUP === g ? 'selected' : ''}>${esc(g)}</option>`).join('')}
          </select>
        </div>
        <div class="shop-grid">${repoCardsHtml}</div>
      </div>
    </div>
  `;
}

// --- Git Connections & Repo Modals ---
window.openConnectGitModal = () => {
  openQuickModal('🔗 Nối Nguồn GitHub (Kéo Repo Tự Động)', `
    <div style="font-size:12px;color:var(--text-muted);">Hỗ trợ nối nhiều tài khoản/tổ chức GitHub cùng lúc. Có thể dán Personal Access Token (để kéo cả repo Private) hoặc chỉ nhập Username (cho repo Public).</div>
    <input id="qmGitLabel" class="brand-input" placeholder="Tên gợi nhớ (vd: GitHub Công ty, GitHub Cá nhân)">
    <input id="qmGitUser" class="brand-input" placeholder="GitHub Username / Org (tùy chọn nếu có Token)">
    <input id="qmGitToken" type="password" class="brand-input" placeholder="GitHub Token (ghp_... hoặc github_pat_...)">
    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:6px;">
      <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
      <button class="btn-notion primary" onclick="submitConnectGit()">🔗 Nối &amp; Đồng bộ ngay</button>
    </div>
  `);
};

window.submitConnectGit = async () => {
  const label = ($('qmGitLabel')?.value || '').trim();
  const username_or_org = ($('qmGitUser')?.value || '').trim();
  const token = ($('qmGitToken')?.value || '').trim();
  if (!username_or_org && !token) return toast('Cần nhập GitHub Token hoặc Username!');
  toast('🔄 Đang kết nối & kéo danh sách Repo từ GitHub...');
  try {
    const res = await req('/api/dev/git/connections', {
      method: 'POST',
      body: JSON.stringify({ label: label || username_or_org || 'GitHub', username_or_org, token, sync_now: true }),
    });
    closeQuickModal();
    if (res.sync?.error) toast('Đã lưu nguồn Git, nhưng đồng bộ lỗi: ' + res.sync.error);
    else toast(`✅ Đã đồng bộ thành công ${res.sync?.synced || 0} Repo từ GitHub!`);
    renderDevHubView();
  } catch (e) { toast(e.message); }
};

window.syncGitConnectionNow = async cid => {
  toast('🔄 Đang đồng bộ Repo từ GitHub...');
  try {
    const r = await req(`/api/dev/git/connections/${cid}/sync`, { method: 'POST' });
    toast(`✅ Đã đồng bộ ${r.synced} Repo!`);
    renderDevHubView();
  } catch (e) { toast('Lỗi đồng bộ: ' + e.message); }
};

window.deleteGitConn = async (cid, label) => {
  if (!confirm(`Gỡ kết nối nguồn Git "${label}"?`)) return;
  try {
    await req(`/api/dev/git/connections/${cid}`, { method: 'DELETE' });
    toast('Đã gỡ nguồn Git');
    renderDevHubView();
  } catch (e) { toast(e.message); }
};

window.copyGitCloneCmd = async url => {
  if (!url) return toast('Repo này chưa có link Git');
  try {
    await navigator.clipboard.writeText(`git clone ${url}`);
    toast(`📋 Đã copy: git clone ${url}`);
  } catch (e) { toast(e.message); }
};

window.openDevRepoModal = (repoId = '') => {
  const repos = DEV_GIT_CACHE.repos || [];
  const r = repoId ? repos.find(x => x.id === repoId) : null;
  const linked = new Set(r?.linked_repos || []);
  const otherRepos = repos.filter(x => x.id !== repoId);

  openQuickModal(r ? `⚙️ Cấu Hình & Liên Thông Repo: ${r.name}` : '📦 Thêm Git Repo Thủ Công', `
    <input id="qmRepoId" type="hidden" value="${esc(r?.id || '')}">
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <input id="qmRepoName" class="brand-input" placeholder="Tên Repo (vd: pos-backend)" value="${esc(r?.name || '')}">
      <input id="qmRepoGroup" class="brand-input" placeholder="Thuộc Dự án (vd: POS, Content Hub)" value="${esc(r?.project_group || 'Content Hub')}">
    </div>
    <input id="qmRepoHtml" class="brand-input" placeholder="Link GitHub/GitLab (https://github.com/...)" value="${esc(r?.html_url || '')}">
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
      <input id="qmRepoBranch" class="brand-input" placeholder="Branch chính (main)" value="${esc(r?.default_branch || 'main')}">
      <input id="qmRepoDeploy" class="brand-input" placeholder="URL Deploy / Port (vd: :8896)" value="${esc(r?.deploy_url || '')}">
    </div>
    <input id="qmRepoDesc" class="brand-input" placeholder="Mô tả ngắn vai trò repo này" value="${esc(r?.description || '')}">
    ${otherRepos.length ? `
      <div>
        <div style="font-size:11px;font-weight:600;color:var(--text-muted);margin-bottom:5px;">🔗 Liên thông với các Repo khác (chọn những repo kết nối API với repo này):</div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;max-height:110px;overflow-y:auto;">
          ${otherRepos.map(o => `
            <label class="perm-chip" style="font-size:11px;padding:3px 8px;">
              <input type="checkbox" class="qm-linked-repo-cb" value="${esc(o.id)}" ${linked.has(o.id) ? 'checked' : ''}>
              <span>${esc(o.name)}</span>
            </label>
          `).join('')}
        </div>
      </div>
    ` : ''}
    <textarea id="qmRepoArch" class="notion-textarea-canvas" style="min-height:85px;font-size:12px;" placeholder="Ghi chú kiến trúc, biến môi trường .env, cách chạy local cho Dev mới...">${esc(r?.architecture_doc || '')}</textarea>
    <div style="display:flex;justify-content:space-between;align-items:center;margin-top:6px;">
      ${r ? `<button class="btn-notion danger" onclick="deleteDevRepoItem('${r.id}', '${esc(r.name)}')">Xóa Repo</button>` : '<span></span>'}
      <div style="display:flex;gap:8px;">
        <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
        <button class="btn-notion primary" onclick="saveDevRepoModal()">💾 Lưu Repo</button>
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
    project_group: ($('qmRepoGroup')?.value || '').trim() || 'Chung',
    html_url: ($('qmRepoHtml')?.value || '').trim(),
    default_branch: ($('qmRepoBranch')?.value || '').trim() || 'main',
    deploy_url: ($('qmRepoDeploy')?.value || '').trim(),
    description: ($('qmRepoDesc')?.value || '').trim(),
    linked_repos,
    architecture_doc: $('qmRepoArch')?.value || '',
  };
  if (!body.name) return toast('Tên Repo không được để trống');
  try {
    await req(id ? `/api/dev/repos/${id}` : '/api/dev/repos', {
      method: id ? 'PATCH' : 'POST',
      body: JSON.stringify(body),
    });
    closeQuickModal();
    toast('✅ Đã lưu thông tin Repo & liên kết!');
    renderDevHubView();
  } catch (e) { toast(e.message); }
};

window.deleteDevRepoItem = async (rid, name) => {
  if (!confirm(`Xóa Repo "${name}" khỏi danh sách?`)) return;
  try {
    await req(`/api/dev/repos/${rid}`, { method: 'DELETE' });
    closeQuickModal();
    toast('Đã xóa Repo');
    renderDevHubView();
  } catch (e) { toast(e.message); }
};

// -----------------------------------------------------------------
// DEV TASK SUB-PAGE (NOTION-STYLE SIDE PEEK CHO DEV)
// -----------------------------------------------------------------
window.onDevColDrop = async (e, newStatus) => {
  e.preventDefault();
  e.currentTarget.classList.remove('drag-over');
  const tid = e.dataTransfer.getData('text/plain') || DRAGGED_DEV_ID;
  if (!tid) return;
  try {
    await req(`/api/dev/tasks/${tid}`, { method: 'PATCH', body: JSON.stringify({ status: newStatus }) });
    toast(`Đã chuyển task sang ${newStatus}`);
    loadData();
  } catch (err) { toast(err.message); }
};

window.openDevTaskModal = (taskId = '') => openDevTaskSidePeek(taskId);

window.openDevTaskSidePeek = async (taskId = '', presetRepoId = '') => {
  if (!(DEV_GIT_CACHE.repos || []).length) await loadDevGitData();
  const repos = DEV_GIT_CACHE.repos || [];
  const existing = taskId ? (STATE.dev_tasks || []).find(t => t.id === taskId) : null;

  $('devPeekAssignee').innerHTML = '<option value="">-- Chưa giao --</option>' + (STATE.users || []).map(u => `<option value="${esc(u.id)}">${esc(u.display_name)} (${esc(u.role)})</option>`).join('');
  $('devPeekRepoId').innerHTML = '<option value="">— Không gắn Repo cụ thể —</option>' + repos.map(r => `<option value="${esc(r.id)}">${esc(r.project_group)} / ${esc(r.name)}</option>`).join('');

  $('devPeekId').value = existing ? existing.id : '';
  $('devPeekHeaderLabel').textContent = existing ? 'Trang Công Việc Dev' : 'Giao Việc Dev Mới';
  $('btnDeleteDevPeek').style.display = existing ? 'inline-flex' : 'none';
  $('devPeekTitle').value = existing?.title || '';
  $('devPeekRepoId').value = existing?.repo_id || presetRepoId || '';
  $('devPeekBranch').value = existing?.branch_name || '';
  $('devPeekGitLink').value = existing?.git_link || '';
  $('devPeekModule').value = existing?.module || 'Content Hub';
  $('devPeekType').value = existing?.task_type || 'feature';
  $('devPeekPriority').value = existing?.priority || 'medium';
  $('devPeekStatus').value = existing?.status || 'backlog';
  $('devPeekAssignee').value = existing?.assignee_id || CURRENT_USER?.id || '';
  $('devPeekDue').value = existing?.due_date || '';
  $('devPeekDesc').value = existing?.description || '';
  $('devPeekCommands').value = existing?.env_commands || '';
  $('devPeekTestNotes').value = existing?.test_notes || '';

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
  const rMap = Object.fromEntries(repos.map(x => [x.id, x]));
  const linked = (r.linked_repos || []).map(id => rMap[id]?.name).filter(Boolean);
  card.style.display = 'flex';
  card.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
      <div>
        <div style="font-size:13px;font-weight:700;color:#22d3ee;">🔀 ${esc(r.full_name || r.name)} <span style="font-size:11px;color:var(--text-dim);font-weight:500;">(⎇ ${esc(r.default_branch || 'main')})</span></div>
        ${linked.length ? `<div style="font-size:11px;color:#d8b4fe;margin-top:2px;">Liên thông: ${linked.map(esc).join(' · ')}</div>` : ''}
      </div>
      <div style="display:flex;gap:6px;">
        <button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;" onclick="copyGitCloneCmd('${esc(r.clone_url || r.html_url)}')">📋 Copy git clone</button>
        ${r.html_url ? `<button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;" onclick="window.open('${esc(r.html_url)}','_blank')">GitHub ↗</button>` : ''}
      </div>
    </div>
    ${r.architecture_doc ? `<div style="font-size:11.5px;color:var(--text-muted);background:#111319;padding:8px 10px;border-radius:var(--radius-sm);white-space:pre-wrap;">${esc(r.architecture_doc)}</div>` : ''}
  `;
};

function renderDevChecklist() {
  const box = $('devChecklistItems');
  const doneCount = DEV_PEEK_CHECKLIST.filter(c => c.done).length;
  $('devChecklistProgress').textContent = `${doneCount}/${DEV_PEEK_CHECKLIST.length} xong`;
  box.innerHTML = DEV_PEEK_CHECKLIST.map((item, idx) => `
    <div style="display:flex;align-items:center;gap:8px;background:#171922;border:1px solid var(--border-subtle);border-radius:var(--radius-sm);padding:6px 10px;">
      <input type="checkbox" ${item.done ? 'checked' : ''} onchange="DEV_PEEK_CHECKLIST[${idx}].done=this.checked;renderDevChecklist();" style="cursor:pointer;">
      <span style="flex:1;font-size:12.5px;${item.done ? 'text-decoration:line-through;color:var(--text-dim);' : 'color:var(--text);'}">${esc(item.text)}</span>
      <button type="button" class="btn-notion danger" style="padding:2px 6px;font-size:10.5px;" onclick="DEV_PEEK_CHECKLIST.splice(${idx},1);renderDevChecklist();">✕</button>
    </div>
  `).join('') || '<div style="font-size:11.5px;color:var(--text-dim);">Chưa có đầu việc con nào. Thêm checklist để Dev theo dõi tiến độ rõ ràng.</div>';
}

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
  try {
    await navigator.clipboard.writeText(`git checkout -b ${br}`);
    toast(`📋 Đã copy: git checkout -b ${br}`);
  } catch (e) { toast(e.message); }
};

window.copyDevEnvCommands = async () => {
  const cmd = ($('devPeekCommands')?.value || '').trim();
  if (!cmd) return toast('Chưa có lệnh nào để copy');
  try {
    await navigator.clipboard.writeText(cmd);
    toast('📋 Đã copy lệnh chạy / test!');
  } catch (e) { toast(e.message); }
};

window.copyDevAiPrompt = async () => {
  const rid = $('devPeekRepoId')?.value || '';
  const r = (DEV_GIT_CACHE.repos || []).find(x => x.id === rid);
  const clText = DEV_PEEK_CHECKLIST.map(c => `- [${c.done ? 'x' : ' '}] ${c.text}`).join('\n');
  const prompt = [
    `# TASK: ${$('devPeekTitle').value.trim() || '(Chưa đặt tên)'}`,
    r ? `- Repo: ${r.full_name || r.name} (${r.html_url || r.clone_url})` : `- Module: ${$('devPeekModule').value}`,
    $('devPeekBranch').value.trim() ? `- Branch: ${$('devPeekBranch').value.trim()}` : '',
    `- Loại: ${$('devPeekType').value} | Ưu tiên: ${$('devPeekPriority').value}`,
    '',
    '## Đặc tả kỹ thuật:',
    $('devPeekDesc').value.trim() || '(Chưa nhập)',
    clText ? `\n## Checklist nghiệm thu:\n${clText}` : '',
    $('devPeekCommands').value.trim() ? `\n## Lệnh chạy / test:\n\`\`\`\n${$('devPeekCommands').value.trim()}\n\`\`\`` : '',
  ].filter(Boolean).join('\n');
  try {
    await navigator.clipboard.writeText(prompt);
    toast('✨ Đã copy Prompt kỹ thuật chuẩn cho Antigravity / Cursor!');
  } catch (e) { toast(e.message); }
};

window.saveDevTaskSidePeek = async () => {
  const id = $('devPeekId').value;
  const payload = {
    id,
    title: $('devPeekTitle').value.trim() || 'Task kỹ thuật mới',
    repo_id: $('devPeekRepoId').value,
    branch_name: $('devPeekBranch').value.trim(),
    git_link: $('devPeekGitLink').value.trim(),
    module: $('devPeekModule').value,
    task_type: $('devPeekType').value,
    priority: $('devPeekPriority').value,
    status: $('devPeekStatus').value,
    assignee_id: $('devPeekAssignee').value,
    due_date: $('devPeekDue').value,
    description: $('devPeekDesc').value,
    env_commands: $('devPeekCommands').value,
    test_notes: $('devPeekTestNotes').value,
    checklist: DEV_PEEK_CHECKLIST,
  };
  try {
    await req('/api/dev/tasks', { method: 'POST', body: JSON.stringify(payload) });
    closeDevTaskSidePeek();
    toast('✅ Đã lưu Trang Công Việc Dev!');
    loadData();
  } catch (e) { toast(e.message); }
};

window.deleteCurrentDevTask = async () => {
  const id = $('devPeekId')?.value || $('devTaskId')?.value;
  if (!id || !confirm('Xóa task kỹ thuật này?')) return;
  try {
    await req(`/api/dev/tasks/${id}`, { method: 'DELETE' });
    closeDevTaskSidePeek();
    toast('Đã xóa task');
    loadData();
  } catch (e) { toast(e.message); }
};
