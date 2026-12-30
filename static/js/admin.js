// MODULE 3: FULL-PAGE ADMIN STAFF & TAB PERMISSIONS
    // =================================================================
    let ADMIN_USERS_CACHE = [];
    const TAB_META = {
      content: { label: 'Content Hub', cls: 'fb' },
      dev: { label: 'IT & Kỹ thuật', cls: 'pillar-knowledge' },
      operation: { label: 'Operation (Chung toàn đội)', cls: 'pillar-trend' },
      admin: { label: 'Nhân sự & Quản trị', cls: 'pillar-promo' },
      private_notes: { label: 'Sổ tay cá nhân', cls: 'pillar-lifestyle' },
    };

    function _renderAdminUsersRows(pMap) {
      return ADMIN_USERS_CACHE.map(u => {
        const tabsHtml = (u.allowed_tabs || []).map(t => `<span class="pill ${TAB_META[t]?.cls || ''}" style="font-size:10.5px;">${TAB_META[t]?.label || t}</span>`).join(' ');
        const shopsTxt = (u.allowed_profiles && u.allowed_profiles.length)
          ? (u.allowed_profiles.includes('*') ? 'Tất cả Dự án' : u.allowed_profiles.map(id => pMap[id] || id).join(', '))
          : (['admin', 'manager'].includes(u.role) ? 'Toàn quyền' : 'Chưa gán Dự án');
        const chCnt = (u.allowed_channels || []).length;
        return `
          <tr>
            <td>
              <strong>${esc(u.display_name)}</strong>
              <div style="font-size:11px;color:var(--text-dim);">@${esc(u.username)}${u.zalo_phone ? ` · ${esc(u.zalo_phone)}` : ''}</div>
            </td>
            <td><span class="role-badge role-${u.role}">${esc(u.role)}</span></td>
            <td><div style="display:flex;gap:4px;flex-wrap:wrap;">${tabsHtml || '<span style="color:var(--text-dim);">Không có</span>'}</div></td>
            <td style="font-size:12px;color:var(--text-muted);">${esc(shopsTxt)}${chCnt ? ` <span class="pill" style="font-size:10px;color:#93c5fd;">${chCnt} Page riêng</span>` : ''}</td>
            <td>${u.is_active ? '<span class="pill status-approved">Đang hoạt động</span>' : '<span class="pill prio-high">Đã khóa</span>'}</td>
            <td style="text-align:right;">
              <div style="display:inline-flex;gap:5px;">
                <button class="btn-notion" style="font-size:11px;padding:4px 8px;" onclick="openEditPermModal('${u.id}')"><i data-lucide="sliders-horizontal" style="width:12px;height:12px;"></i> Phân Page &amp; Quyền</button>
                <button class="btn-notion" style="font-size:11px;padding:4px 8px;color:#93c5fd;" onclick="issueUserMcpToken('${u.id}', '${esc(u.username)}')"><i data-lucide="key-round" style="width:12px;height:12px;"></i> Token MCP</button>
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
                    <label class="perm-chip" ${k === 'operation' ? 'title="Operation là nơi làm việc chung — luôn mở mặc định cho toàn bộ thành viên"' : ''}>
                      <input type="checkbox" class="adm-new-tab-cb" value="${k}" ${['content', 'operation', 'private_notes'].includes(k) ? 'checked' : ''} ${k === 'operation' ? 'disabled' : ''}>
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
      const defaults = (STATE.default_tabs || {})[role] || ['content', 'operation', 'private_notes'];
      document.querySelectorAll('.adm-new-tab-cb').forEach(cb => {
        cb.checked = cb.value === 'operation' || defaults.includes(cb.value);
      });
    };

    window.createStaffUserFull = async () => {
      const username = ($('admNewUsername').value || '').trim();
      const display_name = ($('admNewDisplay').value || '').trim();
      const password = $('admNewPass').value || '';
      const role = $('admNewRole').value;
      const allowed_tabs = Array.from(new Set(['operation', ...[...document.querySelectorAll('.adm-new-tab-cb:checked')].map(el => el.value)]));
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
        <label class="perm-chip" ${k === 'operation' ? 'title="Operation là nơi làm việc chung — luôn mở mặc định cho toàn bộ thành viên"' : ''}>
          <input type="checkbox" class="edit-perm-tab-cb" value="${k}" ${(k === 'operation' || (u.allowed_tabs || []).includes(k)) ? 'checked' : ''} ${k === 'operation' ? 'disabled' : ''}>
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

    function _buildAntiOnboardingMd(u, rawToken) {
      if (typeof window.buildAntiOnboardingMd === 'function') {
        return window.buildAntiOnboardingMd(u, rawToken);
      }
      const allShops = STATE.all_profiles_admin?.length ? STATE.all_profiles_admin : STATE.profiles;
      const pMap = Object.fromEntries(allShops.map(p => [p.id, p]));
      const allowedProfs = (u.allowed_profiles || []).includes('*')
        ? allShops
        : (u.allowed_profiles || []).map(pid => pMap[pid]).filter(Boolean);
      const allowedChSet = new Set(u.allowed_channels || []);
      const scopeLines = allowedProfs.length
        ? allowedProfs.map(p => {
            const chs = (p.channels || []).filter(c => c.active !== false && (!allowedChSet.size || allowedChSet.has('*') || allowedChSet.has(c.id)));
            const chNames = chs.map(c => `${c.platform.toUpperCase()}: ${c.name} (${c.id})`).join(', ');
            return `- **${p.name}** (\`${p.id}\`): ${chNames || 'Tất cả kênh trong dự án'}`;
          }).join('\n')
        : '- Theo quyền được phân trên tài khoản';

      const baseUrl = window.location.origin.includes('hub.khaihoanderma.com')
        ? 'https://hub.khaihoanderma.com'
        : 'https://hub.khaihoanderma.com';

      const mcpJson = JSON.stringify({
        mcpServers: {
          'content-hub': {
            serverUrl: `${baseUrl}/mcp`,
            headers: {
              Authorization: `Bearer ${rawToken}`,
            },
          },
        },
      }, null, 2);

      return `# Hướng Dẫn Anti Tự Kết Nối Content Hub (@${u.username})

> Đưa file này cho **Antigravity (Anti)** trên máy Mac hoặc Windows của bạn. Anti đọc xong tự cài cấu hình MCP, nạp toàn bộ tool và kiểm tra kết nối để làm việc ngay.

## 1. Thông tin tài khoản & Phạm vi làm việc
- **Nhân sự:** ${u.display_name} (\`@${u.username}\` · vai trò \`${u.role}\`)
- **MCP Endpoint (Public HTTPS):** \`${baseUrl}/mcp\`
- **MCP Endpoint (LAN nội bộ nhanh nhất nếu cùng mạng):** \`http://192.168.1.140:8896/mcp\`
- **Token cá nhân (chỉ thấy đúng Page được phân):** \`${rawToken}\`
- **Phạm vi Dự án & Page được phân quyền:**
${scopeLines}

---

## 2. Nhiệm vụ bắt buộc cho Anti (Làm tuần tự 4 bước, không bỏ bước)

### Bước 1 — Kiểm tra Server Xeon đang sống
Chạy kiểm tra \`${baseUrl}/health\` (phải trả HTTP 200 JSON \`{"service":"content-hub-server",...}\`). Nếu đang ở văn phòng và cần tốc độ cao có thể test thêm \`http://192.168.1.140:8896/health\`.

### Bước 2 — Gắn cấu hình MCP \`content-hub\` (không làm mất MCP sẵn có)
Đọc file cấu hình MCP toàn cục tại \`~/.gemini/config/mcp_config.json\` (và cập nhật thêm \`~/.gemini/antigravity/mcp_config.json\` nếu file đó tồn tại). Merge khối dưới đây vào mục \`mcpServers\` (giữ nguyên các MCP khác như \`gphotos-content-vision\`, \`codebase-memory-mcp\`...):

\`\`\`json
${mcpJson}
\`\`\`

### Bước 3 — Nạp & đọc hiểu toàn bộ nhóm Tool Content Hub
Sau khi reconnect/reload MCP, xác nhận đã thấy đầy đủ bộ tool Content Hub (54 tools). Các nhóm tool chính để vận hành hằng ngày:
1. **Đọc dự án, hàng đợi & skill chuẩn:**
   - \`hub_list_profiles\` — Xem Dự án & Page được phân quyền.
   - \`hub_get_fb_production_queue\` — Lấy danh sách Page thiếu bài, khung giờ, Hook gần nhất chống trùng & \`media_todo_for_anti\`.
   - \`hub_list_skills\` — Tải bộ Skill mới nhất (\`[CORE]\` + \`[DAILY_LEARNINGS]\`) của từng nền tảng.
   - \`hub_list_posts\` — Xem danh sách bài nháp / chờ duyệt / đã lên lịch.
2. **Sản xuất bài viết & Clone biến thể chống trùng lặp:**
   - \`hub_one_shot_fb_post\` — Đẩy bài Facebook hoàn chỉnh (Caption Hook \`<=125\` ký tự + \`first_comment\` chứa link + ảnh/video).
   - \`hub_clone_fb_post_variants\` — Nhân bản 1 bài gốc sang các Page khác kèm biến thể ảnh/video (Pillow crop lệch + micro-tone + 0 EXIF) và rải lịch lệch giờ.
   - \`hub_reschedule_posts\` — Dời ngày/giờ đăng 1 bài (theo mã \`#KH-xxx\`) hoặc tự động rải đều lịch cho cả lô bài quá hạn sang các khung giờ trống (\`only_overdue=true\`, \`time_slots=['11:30','19:30']\`).
   - \`hub_one_shot_threads_post\` & \`hub_list_hot_threads\` — Soạn/lướt Hot Threads.
3. **Upload ảnh thật & Phối hợp với Gemini Web / Hub:**
   - Ảnh/clip thật lấy từ kho Eagle trên máy qua \`gphotos-content-vision\`, upload lên Xeon bằng \`POST ${baseUrl}/api/media/upload\` (\`Authorization: Bearer ${rawToken}\`, field \`files\`) rồi gắn vào bài.
   - \`hub_call_anti\` / \`hub_handoff_work\` — Bàn giao trạng thái giữa Anti và Content.
   - \`hub_get_channel_metrics\` — Xem chỉ số Page & bài ăn đề xuất để tối ưu tuyến bài.

### Bước 4 — Test kết nối thực tế & Báo sẵn sàng
1. Gọi thử \`hub_list_profiles\` và \`hub_get_fb_production_queue\`.
2. Xác nhận chỉ trả về đúng các Page trong phạm vi của \`@${u.username}\`.
3. Trả lời ngắn gọn: **"Đã kết nối Content Hub xong cho @${u.username}, nạp đủ tool và sẵn sàng làm việc!"** rồi bắt đầu nhận lệnh làm bài ngay.
`;
    }

    window.downloadAntiGuideMd = (filename, content) => {
      const blob = new Blob([content], { type: 'text/markdown;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast(`📥 Đã tải file ${filename}!`);
    };

    window.issueUserMcpToken = async (uid, username) => {
      const u = ADMIN_USERS_CACHE.find(x => x.id === uid);
      if (!u) return;
      try {
        const res = await req('/api/tokens', {
          method: 'POST',
          body: JSON.stringify({
            name: `MCP @${username}`,
            scopes: ['content:read', 'content:write', 'ops:read', 'ops:write', 'shopee:read', 'shopee:write'],
            allowed_profiles: u.allowed_profiles || [],
            allowed_channels: u.allowed_channels || [],
            user_id: uid,
          }),
        });
        const rawToken = res.token || '';
        const mdText = _buildAntiOnboardingMd(u, rawToken);
        const fileName = `anti-connect-${username}.md`;
        window.__LAST_ANTI_MD = { fileName, mdText, rawToken };
        if (typeof openQuickModal === 'function') {
          openQuickModal(
            `🔑 Kit Kết Nối Anti cho @${esc(username)}`,
            `
              <div style="display:flex;flex-direction:column;gap:12px;">
                <div style="font-size:12.5px;color:#cbd5e1;line-height:1.6;">
                  Đã cấp <b>Token MCP cá nhân</b> gắn chặt quyền Page của <b>@${esc(username)}</b>. Gửi file <code>${esc(fileName)}</code> bên dưới cho máy khác, bạn nhân viên chỉ cần thả vào <b>Anti</b> là tự kết nối &amp; nạp hết tool để làm việc ngay.
                </div>
                <div style="display:flex;gap:8px;flex-wrap:wrap;">
                  <button type="button" class="btn-notion primary" onclick="downloadAntiGuideMd(window.__LAST_ANTI_MD.fileName, window.__LAST_ANTI_MD.mdText)">📥 Tải file ${esc(fileName)}</button>
                  <button type="button" class="btn-notion" onclick="navigator.clipboard.writeText(window.__LAST_ANTI_MD.mdText).then(()=>toast('📋 Đã copy toàn bộ nội dung .md!'))">📋 Copy nội dung .md</button>
                  <button type="button" class="btn-notion" onclick="navigator.clipboard.writeText(window.__LAST_ANTI_MD.rawToken).then(()=>toast('🔑 Đã copy riêng Token!'))">🔑 Copy riêng Token</button>
                </div>
                <textarea readonly style="width:100%;height:320px;background:#0b0e17;color:#e2e8f0;border:1px solid var(--border);border-radius:8px;padding:12px;font-family:ui-monospace,monospace;font-size:11.5px;line-height:1.55;">${esc(mdText)}</textarea>
              </div>
            `,
            [{ label: 'Đóng', onClick: () => closeQuickModal() }]
          );
        } else {
          window.downloadAntiGuideMd(fileName, mdText);
        }
        toast(`✅ Đã cấp Token MCP & file .md cho @${username}!`);
      } catch (e) { toast(e.message); }
    };

    window.closeEditPermModal = () => { $('editPermModalBackdrop').style.display = 'none'; };

    window.saveEditPermissions = async () => {
      const uid = $('editPermUserId').value;
      const role = $('editPermRole').value;
      const zalo_phone = ($('editPermZaloPhone')?.value || '').trim();
      const allowed_tabs = Array.from(new Set(['operation', ...[...document.querySelectorAll('.edit-perm-tab-cb:checked')].map(el => el.value)]));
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
