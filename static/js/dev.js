// MODULE 2: DEV & IT HUB (KANBAN DRAG-DROP + TABLE + MODAL)
    // =================================================================
    let DEV_VIEW_MODE = 'kanban'; // 'kanban' | 'table'
    let DEV_FILTER_MODULE = '';
    let DEV_FILTER_TYPE = '';
    let DRAGGED_DEV_ID = null;

    const DEV_STATUS_COLS = [
      { key: 'backlog', label: 'Backlog', icon: '📋' },
      { key: 'in_progress', label: 'Đang làm', icon: '🔨' },
      { key: 'testing', label: 'Testing / QA', icon: '🧪' },
      { key: 'done', label: 'Hoàn thành', icon: '✅' },
    ];
    const DEV_TYPE_LABELS = { feature: 'Feature', bug: 'Bug', automation: 'Automation', infra: 'Infra' };

    function renderDevHubView() {
      const mount = $('dbViewMount');
      const allTasks = STATE.dev_tasks || [];
      const uMap = Object.fromEntries((STATE.users || []).map(u => [u.id, u.display_name]));
      const tasks = allTasks.filter(t => {
        if (DEV_FILTER_MODULE && t.module !== DEV_FILTER_MODULE) return false;
        if (DEV_FILTER_TYPE && t.task_type !== DEV_FILTER_TYPE) return false;
        return true;
      });

      const toolbar = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:14px;">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <div class="db-tabs-capsule" style="margin-top:0;">
              <div class="db-tab ${DEV_VIEW_MODE === 'kanban' ? 'active' : ''}" onclick="DEV_VIEW_MODE='kanban'; renderDevHubView();">
                <i data-lucide="kanban"></i> Kanban
              </div>
              <div class="db-tab ${DEV_VIEW_MODE === 'table' ? 'active' : ''}" onclick="DEV_VIEW_MODE='table'; renderDevHubView();">
                <i data-lucide="table"></i> Bảng danh sách
              </div>
            </div>
            <select class="filter-select" onchange="DEV_FILTER_MODULE=this.value; renderDevHubView();">
              <option value="">📦 Mọi Module</option>
              ${['Content Hub', 'POS', 'Web', 'Shopee Tool', 'Automation', 'Khác'].map(m => `<option value="${m}" ${DEV_FILTER_MODULE === m ? 'selected' : ''}>${m}</option>`).join('')}
            </select>
            <select class="filter-select" onchange="DEV_FILTER_TYPE=this.value; renderDevHubView();">
              <option value="">🏷️ Mọi loại</option>
              ${Object.entries(DEV_TYPE_LABELS).map(([k, v]) => `<option value="${k}" ${DEV_FILTER_TYPE === k ? 'selected' : ''}>${v}</option>`).join('')}
            </select>
            <span class="filter-count">${tasks.length} task</span>
          </div>
          <button class="btn-notion primary" onclick="openDevTaskModal()">
            <i data-lucide="plus"></i> Tạo Task Dev
          </button>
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
                  ${(bySt[col.key] || []).map(t => `
                    <div class="kanban-card" draggable="true"
                         ondragstart="DRAGGED_DEV_ID='${t.id}'; event.dataTransfer.setData('text/plain', '${t.id}'); event.target.classList.add('dragging');"
                         ondragend="event.target.classList.remove('dragging');"
                         onclick="openDevTaskModal('${t.id}')">
                      <div class="kanban-card-top">
                        <span class="pill prio-${t.priority}">${t.priority.toUpperCase()}</span>
                        <span class="pill" style="background:rgba(6,182,212,0.12);color:#22d3ee;border:1px solid rgba(6,182,212,0.25);">${esc(t.module)}</span>
                      </div>
                      <div class="kanban-card-title">${esc(t.title)}</div>
                      <div class="kanban-card-meta">
                        <span>${DEV_TYPE_LABELS[t.task_type] || t.task_type} · ${esc(uMap[t.assignee_id] || 'Chưa giao')}</span>
                        <span>${esc(t.due_date || '')}</span>
                      </div>
                    </div>
                  `).join('')}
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
                  <th>Tên Task</th>
                  <th>Module</th>
                  <th>Loại</th>
                  <th>Ưu tiên</th>
                  <th>Trạng thái</th>
                  <th>Phụ trách</th>
                  <th>Deadline</th>
                </tr>
              </thead>
              <tbody>
                ${tasks.map(t => `
                  <tr style="cursor:pointer;" onclick="openDevTaskModal('${t.id}')">
                    <td><strong>${esc(t.title)}</strong></td>
                    <td><span class="pill" style="background:rgba(6,182,212,0.12);color:#22d3ee;">${esc(t.module)}</span></td>
                    <td>${DEV_TYPE_LABELS[t.task_type] || t.task_type}</td>
                    <td><span class="pill prio-${t.priority}">${t.priority}</span></td>
                    <td>${(DEV_STATUS_COLS.find(c => c.key === t.status) || {}).icon || ''} ${t.status}</td>
                    <td style="color:var(--text-muted);">${esc(uMap[t.assignee_id] || '—')}</td>
                    <td style="color:var(--text-muted);">${esc(t.due_date || '—')}</td>
                  </tr>
                `).join('') || '<tr><td colspan="7" style="text-align:center;padding:32px;color:var(--text-muted);">Chưa có task kỹ thuật nào. Bấm "+ Tạo Task Dev" để bắt đầu.</td></tr>'}
              </tbody>
            </table>
          </div>
        `;
      }

      mount.innerHTML = toolbar + bodyHtml;
      refreshIcons();
    }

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

    window.openDevTaskModal = (taskId = '') => {
      $('devTaskAssignee').innerHTML = '<option value="">-- Chưa giao --</option>' + (STATE.users || []).map(u => `<option value="${esc(u.id)}">${esc(u.display_name)} (${esc(u.role)})</option>`).join('');
      const existing = taskId ? (STATE.dev_tasks || []).find(t => t.id === taskId) : null;
      $('devTaskId').value = existing ? existing.id : '';
      $('devModalTitleLabel').textContent = existing ? 'Chi tiết Task Kỹ Thuật' : 'Tạo Task Dev / IT mới';
      $('btnDeleteDevTask').style.display = existing ? 'inline-flex' : 'none';
      $('devTaskTitle').value = existing?.title || '';
      $('devTaskModule').value = existing?.module || 'Content Hub';
      $('devTaskType').value = existing?.task_type || 'feature';
      $('devTaskPriority').value = existing?.priority || 'medium';
      $('devTaskStatus').value = existing?.status || 'backlog';
      $('devTaskAssignee').value = existing?.assignee_id || CURRENT_USER?.id || '';
      $('devTaskDue').value = existing?.due_date || '';
      $('devTaskGit').value = existing?.git_link || '';
      $('devTaskDesc').value = existing?.description || '';
      $('devTaskTestNotes').value = existing?.test_notes || '';
      $('devTaskModalBackdrop').style.display = 'flex';
      refreshIcons();
    };

    window.closeDevTaskModal = () => { $('devTaskModalBackdrop').style.display = 'none'; };

    window.saveDevTaskModal = async () => {
      const id = $('devTaskId').value;
      const payload = {
        id,
        title: $('devTaskTitle').value.trim() || 'Task kỹ thuật mới',
        module: $('devTaskModule').value,
        task_type: $('devTaskType').value,
        priority: $('devTaskPriority').value,
        status: $('devTaskStatus').value,
        assignee_id: $('devTaskAssignee').value,
        due_date: $('devTaskDue').value,
        git_link: $('devTaskGit').value.trim(),
        description: $('devTaskDesc').value,
        test_notes: $('devTaskTestNotes').value,
      };
      try {
        await req('/api/dev/tasks', { method: 'POST', body: JSON.stringify(payload) });
        closeDevTaskModal();
        toast('✅ Đã lưu Task Dev!');
        loadData();
      } catch (e) { toast(e.message); }
    };

    window.deleteCurrentDevTask = async () => {
      const id = $('devTaskId').value;
      if (!id || !confirm('Xóa task kỹ thuật này?')) return;
      try {
        await req(`/api/dev/tasks/${id}`, { method: 'DELETE' });
        closeDevTaskModal();
        toast('Đã xóa task');
        loadData();
      } catch (e) { toast(e.message); }
    };

    // =================================================================
