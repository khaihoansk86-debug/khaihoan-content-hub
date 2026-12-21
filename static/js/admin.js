// MODULE 3: FULL-PAGE ADMIN STAFF & TAB PERMISSIONS
    // =================================================================
    let ADMIN_USERS_CACHE = [];
    const TAB_META = {
      content: { label: '📝 Content Hub', cls: 'fb' },
      dev: { label: '🛠️ IT & Kỹ thuật', cls: 'pillar-knowledge' },
      operation: { label: '⚡ Phối hợp & Lên sàn', cls: 'pillar-trend' },
      admin: { label: '👥 Nhân sự & Quản trị', cls: 'pillar-promo' },
      private_notes: { label: '🔒 Sổ tay cá nhân', cls: 'pillar-lifestyle' },
    };

    function _renderAdminUsersRows(pMap) {
      return ADMIN_USERS_CACHE.map(u => {
        const tabsHtml = (u.allowed_tabs || []).map(t => `<span class="pill ${TAB_META[t]?.cls || ''}" style="font-size:10.5px;">${TAB_META[t]?.label || t}</span>`).join(' ');
        const shopsTxt = (u.allowed_profiles && u.allowed_profiles.length)
          ? (u.allowed_profiles.includes('*') ? '⭐ Tất cả Dự án' : u.allowed_profiles.map(id => pMap[id] || id).join(', '))
          : (['admin', 'manager'].includes(u.role) ? 'Toàn quyền' : '⚠️ Chưa gán Dự án');
        const chCnt = (u.allowed_channels || []).length;
        return `
          <tr>
            <td>
              <strong>${esc(u.display_name)}</strong>
              <div style="font-size:11px;color:var(--text-dim);">@${esc(u.username)}${u.zalo_phone ? ` · 📱 ${esc(u.zalo_phone)}` : ''}</div>
            </td>
            <td><span class="role-badge role-${u.role}">${esc(u.role)}</span></td>
            <td><div style="display:flex;gap:4px;flex-wrap:wrap;">${tabsHtml || '<span style="color:var(--text-dim);">Không có</span>'}</div></td>
            <td style="font-size:12px;color:var(--text-muted);">${esc(shopsTxt)}${chCnt ? ` <span class="pill" style="font-size:10px;color:#93c5fd;">${chCnt} Page riêng</span>` : ''}</td>
            <td>${u.is_active ? '<span class="pill status-approved">Đang hoạt động</span>' : '<span class="pill prio-high">Đã khóa</span>'}</td>
            <td style="text-align:right;">
              <div style="display:inline-flex;gap:5px;">
                <button class="btn-notion" style="font-size:11px;padding:4px 8px;" onclick="openEditPermModal('${u.id}')"><i data-lucide="sliders-horizontal" style="width:12px;height:12px;"></i> Phân Page &amp; Quyền</button>
                <button class="btn-notion" style="font-size:11px;padding:4px 8px;color:#93c5fd;" onclick="issueUserMcpToken('${u.id}', '${esc(u.username)}')">🔑 Token MCP</button>
                <button class="btn-notion" style="font-size:11px;padding:4px 8px;" onclick="resetStaffPassword('${u.id}', '${esc(u.username)}')">Đổi MK</button>
                <button class="btn-notion" style="font-size:11px;padding:4px 8px;" onclick="toggleStaffActive('${u.id}', ${u.is_active ? 'false' : 'true'})">${u.is_active ? 'Khóa' : 'Mở'}</button>
                <button class="btn-notion danger" style="font-size:11px;padding:4px 8px;" onclick="deleteStaffUser('${u.id}', '${esc(u.username)}')">Xóa</button>
              </div>
            </td>
          </tr>
        `;
      }).join('');
    }

    async function renderAdminUsersPage(forceFull = false) {
      const mount = $('dbViewMount');
      try {
        const res = await req('/api/users?_t=' + Date.now());
        ADMIN_USERS_CACHE = res.users || [];
        const allShops = STATE.all_profiles_admin?.length ? STATE.all_profiles_admin : STATE.profiles;
        const pMap = Object.fromEntries(allShops.map(p => [p.id, p.name]));

        // Keep form inputs intact during background SSE/polling refreshes
        const existingTbody = $('admUsersTbody');
        if (!forceFull && existingTbody && $('admNewUsername')) {
          existingTbody.innerHTML = _renderAdminUsersRows(pMap);
          refreshIcons();
          return;
        }

        mount.innerHTML = `
          <div style="display:flex;flex-direction:column;gap:18px;">
            <div style="background:var(--bg-surface);border:1px solid var(--border);border-radius:var(--radius-lg);padding:18px;display:flex;flex-direction:column;gap:12px;">
              <div style="font-size:14px;font-weight:700;display:flex;align-items:center;gap:8px;">
                <i data-lucide="user-plus" style="width:16px;height:16px;color:#60a5fa;"></i>
                Tạo Tài Khoản Nhân Viên & Phân Quyền Tab
              </div>
              <div style="display:grid;grid-template-columns:repeat(4, 1fr);gap:10px;">
                <input id="admNewUsername" class="brand-input" placeholder="Username (vd: tay, dat_dev)">
                <input id="admNewDisplay" class="brand-input" placeholder="Tên hiển thị (vd: Tây)">
                <input id="admNewPass" type="password" class="brand-input" placeholder="Mật khẩu (>= 4 ký tự)">
                <select id="admNewRole" class="filter-select" style="width:100%;" onchange="onAdmNewRoleChange(this.value)">
                  <option value="content">Content (Biên tập)</option>
                  <option value="editor">Editor (Quay & Dựng)</option>
                  <option value="dev">Dev (Kỹ thuật & IT)</option>
                  <option value="manager">Manager (Quản lý & Duyệt)</option>
                  <option value="ads">Ads (Quảng cáo)</option>
                  <option value="admin">Admin (Toàn quyền)</option>
                </select>
              </div>
              <div style="display:flex;flex-direction:column;gap:8px;">
                <div style="font-size:11.5px;font-weight:600;color:var(--text-muted);">1. Chọn các Tab nhân viên này được phép vào:</div>
                <div id="admNewTabsRow" style="display:flex;gap:8px;flex-wrap:wrap;">
                  ${Object.entries(TAB_META).map(([k, m]) => `
                    <label class="perm-chip">
                      <input type="checkbox" class="adm-new-tab-cb" value="${k}" ${['content', 'private_notes'].includes(k) ? 'checked' : ''}>
                      <span>${m.label}</span>
                    </label>
                  `).join('')}
                </div>
              </div>
              <div style="display:flex;flex-direction:column;gap:8px;">
                <div style="font-size:11.5px;font-weight:600;color:var(--text-muted);">2. Phạm vi Dự án &amp; Kênh/Fanpage được phép xem (chưa tick = chưa thấy dự án nào):</div>
                <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:flex-start;justify-content:space-between;">
                  <div style="display:flex;flex-direction:column;gap:6px;flex:1;min-width:260px;max-height:200px;overflow-y:auto;">
                    <label class="perm-chip" style="border-color:rgba(59,130,246,0.4);color:#93c5fd;">
                      <input type="checkbox" class="adm-new-shop-cb" value="*">
                      <span>⭐ Tất cả Dự án (*)</span>
                    </label>
                    ${allShops.map(p => {
                      const chs = (p.channels || []).filter(c => c.active !== false);
                      return `
                        <div style="background:#0f121c;border:1px solid var(--border-subtle);border-radius:7px;padding:6px 8px;display:flex;flex-direction:column;gap:5px;">
                          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
                            <label class="perm-chip" style="font-weight:600;">
                              <input type="checkbox" class="adm-new-shop-cb" data-shop-id="${esc(p.id)}" value="${esc(p.id)}">
                              <span>📁 ${esc(p.name)}</span>
                            </label>
                            ${chs.length >= 1 ? `
                              <div style="display:flex;gap:4px;">
                                <button type="button" class="btn-notion" style="font-size:10px;padding:2px 6px;" onclick="toggleAllShopChannels('${esc(p.id)}', true, 'adm-new')">Chọn hết Page</button>
                                <button type="button" class="btn-notion" style="font-size:10px;padding:2px 6px;" onclick="toggleAllShopChannels('${esc(p.id)}', false, 'adm-new')">Bỏ</button>
                              </div>
                            ` : ''}
                          </div>
                          ${chs.length >= 1 ? `
                            <div style="display:flex;gap:5px;flex-wrap:wrap;padding-left:14px;">
                              ${chs.map(c => `
                                <label class="perm-chip" style="font-size:10.5px;padding:2px 6px;">
                                  <input type="checkbox" class="adm-new-ch-cb" data-shop-id="${esc(p.id)}" value="${esc(c.id)}" onchange="syncShopFromChannel(this, 'adm-new')">
                                  <span>${c.platform === 'threads' ? '🧵' : (c.platform === 'tiktok' ? '🎬' : '📘')} ${esc(String(c.name || c.id).slice(0, 40))}</span>
                                </label>
                              `).join('')}
                            </div>
                          ` : ''}
                        </div>
                      `;
                    }).join('')}
                  </div>
                  <button class="btn-notion primary" onclick="createStaffUserFull()">
                    <i data-lucide="user-plus"></i> Tạo tài khoản
                  </button>
                </div>
              </div>
            </div>

            <div class="notion-table-wrap">
              <table class="notion-table">
                <thead>
                  <tr>
                    <th>Nhân viên</th>
                    <th>Vai trò</th>
                    <th>Các Tab được mở</th>
                    <th>Phạm vi Tiệm</th>
                    <th>Trạng thái</th>
                    <th style="text-align:right;">Quản trị</th>
                  </tr>
                </thead>
                <tbody id="admUsersTbody">
                  ${_renderAdminUsersRows(pMap)}
                </tbody>
              </table>
            </div>
          </div>
        `;
        refreshIcons();
      } catch (e) {
        mount.innerHTML = `<div style="padding:20px;color:#f87171;">${esc(e.message)}</div>`;
      }
    }

    window.onAdmNewRoleChange = role => {
      const defaults = (STATE.default_tabs || {})[role] || ['content', 'private_notes'];
      document.querySelectorAll('.adm-new-tab-cb').forEach(cb => {
        cb.checked = defaults.includes(cb.value);
      });
    };

    window.createStaffUserFull = async () => {
      const username = ($('admNewUsername').value || '').trim();
      const display_name = ($('admNewDisplay').value || '').trim();
      const password = $('admNewPass').value || '';
      const role = $('admNewRole').value;
      const allowed_tabs = [...document.querySelectorAll('.adm-new-tab-cb:checked')].map(el => el.value);
      const allowed_profiles = [...document.querySelectorAll('.adm-new-shop-cb:checked')].map(el => el.value);
      const allowed_channels = [...document.querySelectorAll('.adm-new-ch-cb:checked')].map(el => el.value);
      try {
        await req('/api/users', {
          method: 'POST',
          body: JSON.stringify({ username, display_name, password, role, allowed_tabs, allowed_profiles, allowed_channels }),
        });
        toast(`✅ Đã tạo nhân viên @${username}!`);
        await renderAdminUsersPage(true);
        loadData();
      } catch (e) { toast(e.message); }
    };

    window.openEditPermModal = uid => {
      const u = ADMIN_USERS_CACHE.find(x => x.id === uid);
      if (!u) return;
      const allShops = STATE.all_profiles_admin?.length ? STATE.all_profiles_admin : STATE.profiles;
      $('editPermUserId').value = u.id;
      $('editPermTitle').textContent = `Phân quyền cho ${u.display_name} (@${u.username})`;
      $('editPermRole').value = u.role;
      if ($('editPermZaloPhone')) $('editPermZaloPhone').value = u.zalo_phone || '';
      $('editPermTabsBox').innerHTML = Object.entries(TAB_META).map(([k, m]) => `
        <label class="perm-chip">
          <input type="checkbox" class="edit-perm-tab-cb" value="${k}" ${(u.allowed_tabs || []).includes(k) ? 'checked' : ''}>
          <span>${m.label}</span>
        </label>
      `).join('');
      $('editPermShopsBox').innerHTML = `
        <div style="display:flex;flex-direction:column;gap:7px;width:100%;max-height:250px;overflow-y:auto;">
          <label class="perm-chip" style="border-color:rgba(59,130,246,0.4);color:#93c5fd;">
            <input type="checkbox" class="edit-perm-shop-cb" value="*" ${(u.allowed_profiles || []).includes('*') ? 'checked' : ''}>
            <span>⭐ Tất cả Dự án (*)</span>
          </label>
          ${allShops.map(p => {
            const chs = (p.channels || []).filter(c => c.active !== false);
            return `
              <div style="background:#0f121c;border:1px solid var(--border-subtle);border-radius:7px;padding:7px 9px;display:flex;flex-direction:column;gap:5px;">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
                  <label class="perm-chip" style="font-weight:600;">
                    <input type="checkbox" class="edit-perm-shop-cb" data-shop-id="${esc(p.id)}" value="${esc(p.id)}" ${(u.allowed_profiles || []).includes(p.id) ? 'checked' : ''}>
                    <span>📁 ${esc(p.name)}</span>
                  </label>
                  ${chs.length >= 1 ? `
                    <div style="display:flex;gap:4px;">
                      <button type="button" class="btn-notion" style="font-size:10px;padding:2px 6px;" onclick="toggleAllShopChannels('${esc(p.id)}', true, 'edit-perm')">Chọn hết Page</button>
                      <button type="button" class="btn-notion" style="font-size:10px;padding:2px 6px;" onclick="toggleAllShopChannels('${esc(p.id)}', false, 'edit-perm')">Bỏ</button>
                    </div>
                  ` : ''}
                </div>
                ${chs.length >= 1 ? `
                  <div style="display:flex;gap:5px;flex-wrap:wrap;padding-left:14px;">
                    ${chs.map(c => `
                      <label class="perm-chip" style="font-size:10.5px;padding:2px 6px;">
                        <input type="checkbox" class="edit-perm-ch-cb" data-shop-id="${esc(p.id)}" value="${esc(c.id)}" ${(u.allowed_channels || []).includes(c.id) ? 'checked' : ''} onchange="syncShopFromChannel(this, 'edit-perm')">
                        <span>${c.platform === 'threads' ? '🧵' : (c.platform === 'tiktok' ? '🎬' : '📘')} ${esc(String(c.name || c.id).slice(0, 40))}</span>
                      </label>
                    `).join('')}
                  </div>
                ` : ''}
              </div>
            `;
          }).join('')}
        </div>
      `;
      $('editPermModalBackdrop').style.display = 'flex';
      refreshIcons();
    };

    window.syncShopFromChannel = (cb, prefix) => {
      if (!cb || !cb.checked) return;
      const pid = cb.getAttribute('data-shop-id');
      if (!pid) return;
      const shopCb = document.querySelector(`.${prefix}-shop-cb[data-shop-id="${CSS.escape(pid)}"]`);
      if (shopCb) shopCb.checked = true;
    };

    window.toggleAllShopChannels = (pid, checked, prefix) => {
      document.querySelectorAll(`.${prefix}-ch-cb[data-shop-id="${CSS.escape(pid)}"]`).forEach(cb => { cb.checked = checked; });
      if (checked) {
        const shopCb = document.querySelector(`.${prefix}-shop-cb[data-shop-id="${CSS.escape(pid)}"]`);
        if (shopCb) shopCb.checked = true;
      }
    };

    window.issueUserMcpToken = async (uid, username) => {
      const u = ADMIN_USERS_CACHE.find(x => x.id === uid);
      if (!u) return;
      try {
        const res = await req('/api/tokens', {
          method: 'POST',
          body: JSON.stringify({
            name: `MCP @${username}`,
            scopes: ['content:read', 'content:write'],
            allowed_profiles: u.allowed_profiles || [],
            allowed_channels: u.allowed_channels || [],
            user_id: uid,
          }),
        });
        if (navigator.clipboard && res.token) {
          await navigator.clipboard.writeText(res.token).catch(() => {});
        }
        window.prompt(`🔑 Token MCP cá nhân cho @${username} (chỉ thấy đúng Page được phân — copy lưu lại ngay):`, res.token || '');
        toast(`✅ Đã cấp Token MCP cá nhân cho @${username}!`);
      } catch (e) { toast(e.message); }
    };

    window.closeEditPermModal = () => { $('editPermModalBackdrop').style.display = 'none'; };

    window.saveEditPermissions = async () => {
      const uid = $('editPermUserId').value;
      const role = $('editPermRole').value;
      const zalo_phone = ($('editPermZaloPhone')?.value || '').trim();
      const allowed_tabs = [...document.querySelectorAll('.edit-perm-tab-cb:checked')].map(el => el.value);
      const allowed_profiles = [...document.querySelectorAll('.edit-perm-shop-cb:checked')].map(el => el.value);
      const allowed_channels = [...document.querySelectorAll('.edit-perm-ch-cb:checked')].map(el => el.value);
      try {
        await req(`/api/users/${uid}`, {
          method: 'PATCH',
          body: JSON.stringify({ role, zalo_phone, allowed_tabs, allowed_profiles, allowed_channels }),
        });
        closeEditPermModal();
        toast('✅ Đã cập nhật phân quyền Tab & Tiệm!');
        await renderAdminUsersPage(true);
        loadData();
      } catch (e) { toast(e.message); }
    };

    // =================================================================
