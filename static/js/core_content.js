const $ = id => document.getElementById(id);
    const HUB_CLIENT_UI_BUILD = '20.5';
    let _PENDING_STAGGER_UNTIL = performance.now() + 3500;
    let _STAGGER_RAF = 0;

    function _applyWorkspaceStagger() {
      const m = $('dbViewMount');
      if (!m || !m.children.length) return;
      if (m.firstElementChild && m.firstElementChild.classList.contains('apple-boot-skeleton')) return;
      const selector = [
        '.ov-strip', '.cat-staff-bar', '.project-card', '.home-panel', '.home-kpi-card',
        '.fb-mod-head', '.fb-page-engine-card', '.fb-filter-bar', '.p1b-ops-strip', '.p1b-zone-card',
        '.p2-acc-rail', '.mp-shell', '.fbi-shell', '.filter-bar', '.notion-table-wrap',
        '.it-server-card', '.it-project-block', '.it-dev-filter-bar', '.it-proj-table-wrap', '.it-toolbar', '.studio-panel', '.kb-tree-panel',
      ].join(',');
      const targets = [];
      const found = m.querySelectorAll(selector);
      for (let i = 0; i < found.length && targets.length < 10; i++) {
        const el = found[i];
        // Skip nested items inside an already-animated parent card/panel
        if (el.parentElement && el.parentElement.closest('.project-card, .home-panel, .it-server-card, .it-project-block, .p1b-zone-card, .mp-shell, .fbi-shell, .notion-table-wrap')) continue;
        targets.push(el);
      }
      const list = targets.length ? targets : Array.from(m.children).slice(0, 8);
      list.forEach((el, idx) => {
        el.classList.remove('hub-stagger-item');
        el.style.setProperty('--stg-idx', String(idx));
        el.classList.add('hub-stagger-item');
        el.addEventListener('animationend', () => {
          el.classList.remove('hub-stagger-item');
        }, { once: true });
      });
    }

    window.triggerAppleSpatialTransition = () => {
      _PENDING_STAGGER_UNTIL = performance.now() + 1800;
      const ico = $('pageHeaderIcon');
      const ttl = $('pageHeaderTitle');
      if (ico) {
        ico.classList.remove('hub-hdr-pop');
        requestAnimationFrame(() => ico.classList.add('hub-hdr-pop'));
      }
      if (ttl) {
        ttl.classList.remove('hub-hdr-slide');
        requestAnimationFrame(() => ttl.classList.add('hub-hdr-slide'));
      }
      cancelAnimationFrame(_STAGGER_RAF);
      _STAGGER_RAF = requestAnimationFrame(() => {
        _applyWorkspaceStagger();
      });
    };

    document.addEventListener('visibilitychange', () => {
      if (document.body) document.body.classList.toggle('tab-hidden', document.hidden);
    });
    function _checkServerUiBuildHotReload(serverBuild) {
      const sb = String(serverBuild || '').trim();
      if (!sb || sb === HUB_CLIENT_UI_BUILD) return false;
      try {
        if (sessionStorage.getItem('ch_reloaded_ui_build') === sb) return false;
        sessionStorage.setItem('ch_reloaded_ui_build', sb);
      } catch (_) {}
      window.location.reload();
      return true;
    }
    let STATE = { profiles: [], posts: [], all_posts: [], messages: [], brief: {} };
    let CURRENT_PAGE = 'home'; // 'home' | 'all' | 'review' | 'approved' | profile_id
    let DB_VIEW = 'table'; // 'table' | 'kanban' | 'calendar'
    let SHOP_SUBTAB = 'plan'; // 'plan' | 'brand_voice'
    let ACTIVE_DOC_ID = null;
    let PREVIEW_MODE = false;
    let CAL_YEAR = new Date().getFullYear();
    let CAL_MONTH = new Date().getMonth();
    let DRAGGED_POST_ID = null;
    let DUPLICATE_TARGET_ID = null;
    let ACTIVE_CHANNEL_ID = '';
    let FLEET_SELECTED_MACHINE = '';
    let FLEET_SELECTED_DEVICE_ID = '';
    let FLEET_SEARCH = '';
    let BRAND_CHANNEL_SEARCH = '';
    let LAST_CONTENT_PAGE = 'home';

    const PILLAR_LABELS = {
      content: 'Content Hub',
      it: 'IT & Kỹ thuật',
      shopee: 'Shopee Hub',
      operation: 'Operation Hub',
      fleet: 'Đội máy & Chrome',
      private_notes: 'Sổ tay cá nhân',
      admin: 'Nhân sự & Quản trị',
    };

    function getActivePillar(page = CURRENT_PAGE) {
      if (page === 'it_home' || page === 'dev') return 'it';
      if (page === 'shopee') return 'shopee';
      if (page === 'operation') return 'operation';
      if (page === 'fleet' || page === 'routing_hub' || page === 'rustdesk_hub') return 'fleet';
      if (page === 'private_notes') return 'private_notes';
      if (page === 'admin_users') return 'admin';
      return 'content';
    }

    let FILTERS = {
      search: '',
      platform: '',
      pillar: '',
      status: '',
      groupBy: '',
      month: '__auto__'
    };
    let TABLE_SORT = { key: 'scheduled_date', dir: 'desc' };
    const TABLE_COLLAPSED_MONTHS = new Set();

    const PILLAR_MAP = {
      knowledge: 'Chuyên môn',
      before_after: 'Before & After',
      trend: 'Bắt trend',
      promo: 'Ưu đãi',
      lifestyle: 'Đời thường'
    };

    const STATUS_MAP = {
      idea: { label: 'Ý tưởng', icon: '💡', color: '#facc15' },
      draft: { label: 'Bản nháp', icon: '📝', color: '#a1a1aa' },
      review: { label: 'Chờ duyệt', icon: '⏳', color: '#fbbf24' },
      approved: { label: 'Đã duyệt', icon: '✅', color: '#34d399' },
      filled: { label: 'Sẵn sàng', icon: '⚡', color: '#60a5fa' },
      posted: { label: 'Đã đăng', icon: '🎉', color: '#c084fc' }
    };

    function getLocalDateStr(d = new Date()) {
      const y = d.getFullYear();
      const m = String(d.getMonth() + 1).padStart(2, '0');
      const day = String(d.getDate()).padStart(2, '0');
      return `${y}-${m}-${day}`;
    }

    // O(1) Pre-Compiled Lucide SVG Template Cache (<0.3ms hydration vs ~25ms full-DOM createIcons)
    const _LUCIDE_SVG_CACHE = new Map();
    const _SVG_NS = 'http://www.w3.org/2000/svg';
    function _kebabToPascal(name) {
      return String(name || '')
        .trim()
        .split(/[-_\s]+/)
        .filter(Boolean)
        .map(s => s.charAt(0).toUpperCase() + s.slice(1))
        .join('');
    }
    function _buildLucideTemplate(iconName) {
      let cached = _LUCIDE_SVG_CACHE.get(iconName);
      if (cached) return cached;
      const luc = window.lucide;
      const iconsBag = luc && (luc.icons || luc);
      const def = iconsBag && iconsBag[_kebabToPascal(iconName)];
      if (!Array.isArray(def) || def[0] !== 'svg') return null;
      const svg = document.createElementNS(_SVG_NS, 'svg');
      const baseAttrs = def[1] || {};
      for (const k in baseAttrs) {
        if (k !== 'stroke-width') svg.setAttribute(k, String(baseAttrs[k]));
      }
      svg.setAttribute('stroke-width', '1.75');
      svg.setAttribute('class', `lucide lucide-${iconName}`);
      const children = Array.isArray(def[2]) ? def[2] : [];
      for (let i = 0; i < children.length; i++) {
        const ch = children[i];
        if (!Array.isArray(ch)) continue;
        const node = document.createElementNS(_SVG_NS, ch[0]);
        const attrs = ch[1] || {};
        for (const ak in attrs) node.setAttribute(ak, String(attrs[ak]));
        svg.appendChild(node);
      }
      _LUCIDE_SVG_CACHE.set(iconName, svg);
      return svg;
    }

    let _ICON_RAF = 0;
    function _hydratePendingIconsNow(root = document) {
      const pending = root.querySelectorAll ? root.querySelectorAll('i[data-lucide]') : [];
      if (!pending.length) return;
      const fallbackNodes = [];
      for (let i = 0; i < pending.length; i++) {
        const el = pending[i];
        const rawName = (el.getAttribute('data-lucide') || '').trim().toLowerCase();
        const tmpl = rawName ? _buildLucideTemplate(rawName) : null;
        if (!tmpl) {
          fallbackNodes.push(el);
          continue;
        }
        const clone = tmpl.cloneNode(true);
        const extraCls = el.getAttribute('class');
        if (extraCls) clone.setAttribute('class', `lucide lucide-${rawName} ${extraCls}`);
        const st = el.getAttribute('style');
        if (st) clone.setAttribute('style', st);
        const tip = el.getAttribute('data-tip') || el.getAttribute('title');
        if (tip) clone.setAttribute('data-tip', tip);
        el.replaceWith(clone);
      }
      if (fallbackNodes.length && window.lucide && typeof lucide.createIcons === 'function') {
        lucide.createIcons({ attrs: { 'stroke-width': 1.75 } });
      }
    }

    function refreshIcons() {
      if (_ICON_RAF) return;
      _ICON_RAF = requestAnimationFrame(() => {
        _ICON_RAF = 0;
        _hydratePendingIconsNow(document);
      });
    }

    // Scoped MutationObserver: zero full-body querySelector spam + catches async #dbViewMount renders for stagger animation
    (function _initAutoLucideObserver() {
      const attach = () => {
        if (!document.body || window.__HUB_LUCIDE_OBS) return;
        window.__HUB_LUCIDE_OBS = true;
        refreshIcons();
        const obs = new MutationObserver(mutations => {
          let hasNewIcons = false;
          let dbMountUpdated = false;
          const dbMount = $('dbViewMount');
          for (let i = 0; i < mutations.length; i++) {
            const mu = mutations[i];
            if (dbMount && mu.target === dbMount && mu.addedNodes.length > 0) {
              dbMountUpdated = true;
            }
            if (!hasNewIcons && mu.addedNodes.length > 0) {
              for (let j = 0; j < mu.addedNodes.length; j++) {
                const n = mu.addedNodes[j];
                if (n.nodeType === 1) {
                  if (n.hasAttribute('data-lucide') || (n.querySelector && n.querySelector('i[data-lucide]'))) {
                    hasNewIcons = true;
                    break;
                  }
                }
              }
            }
          }
          if (hasNewIcons && !_ICON_RAF) refreshIcons();
          if (dbMountUpdated && performance.now() < _PENDING_STAGGER_UNTIL) {
            _PENDING_STAGGER_UNTIL = 0;
            requestAnimationFrame(_applyWorkspaceStagger);
          }
        });
        obs.observe(document.body, { childList: true, subtree: true });
      };
      if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', attach);
      else attach();
    })();

    // Clean SF-grade vector brand marks & legacy-emoji-to-Lucide normalizer
    window.hubPlatSvg = (plat, size = 12) => {
      const p = String(plat || 'fb').toLowerCase();
      const s = Number(size) || 12;
      if (p === 'fb') {
        return `<svg class="hub-brand-ico" viewBox="0 0 24 24" width="${s}" height="${s}" fill="currentColor" style="width:${s}px;height:${s}px;"><path d="M13.5 21v-7.5h2.5l.4-3h-2.9V8.6c0-.9.3-1.5 1.5-1.5H16.6V4.4c-.3 0-1.3-.1-2.4-.1-2.4 0-4 1.4-4 4.1v2.1H7.7v3h2.5V21h3.3z"/></svg>`;
      }
      if (p === 'threads') {
        return `<svg class="hub-brand-ico" viewBox="0 0 24 24" width="${s}" height="${s}" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" style="width:${s}px;height:${s}px;"><circle cx="12" cy="12" r="4"/><path d="M16 8v5a3 3 0 0 0 6 0v-1a10 10 0 1 0-4 8"/></svg>`;
      }
      if (p === 'tiktok') {
        return `<svg class="hub-brand-ico" viewBox="0 0 24 24" width="${s}" height="${s}" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" style="width:${s}px;height:${s}px;"><path d="M9 12a4 4 0 1 0 4 4V4a5 5 0 0 0 5 5"/></svg>`;
      }
      if (p === 'ig') {
        return `<svg class="hub-brand-ico" viewBox="0 0 24 24" width="${s}" height="${s}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width:${s}px;height:${s}px;"><rect width="18" height="18" x="3" y="3" rx="5"/><circle cx="12" cy="12" r="4"/><circle cx="17.5" cy="6.5" r="1"/></svg>`;
      }
      return `<svg class="hub-brand-ico" viewBox="0 0 24 24" width="${s}" height="${s}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width:${s}px;height:${s}px;"><circle cx="12" cy="12" r="9"/><path d="M3.6 9h16.8M3.6 15h16.8M12 3a14.5 14.5 0 0 0 0 18M12 3a14.5 14.5 0 0 1 0 18"/></svg>`;
    };

    window.hubKbIconHtml = (rawIcon, size = 14) => {
      const v = String(rawIcon || '').trim();
      const map = {
        '': 'folder', '📁': 'folder', '📂': 'folder-open', '🗂️': 'library', '🗂': 'library',
        '📱': 'sparkles', '📚': 'book-open', '📘': 'book-open', '📝': 'file-text',
        '🧠': 'cpu', '⚡': 'zap', '🎯': 'target', '🔬': 'microscope', '💊': 'pill',
      };
      const lucideName = map[v] || (/^[a-z0-9-]+$/.test(v) ? v : 'folder');
      return `<i data-lucide="${lucideName}" style="width:${size}px;height:${size}px;"></i>`;
    };

    function toast(msg) {
      const el = $('toast');
      el.textContent = msg;
      el.style.display = 'block';
      clearTimeout(el._t);
      el._t = setTimeout(() => el.style.display = 'none', 3000);
    }

    let CURRENT_USER = null;
    let CURRENT_DOC_MEDIA = [];

    async function req(url, opts = {}) {
      const headers = opts.body instanceof FormData ? {} : { 'Content-Type': 'application/json' };
      const r = await fetch(url, { credentials: 'same-origin', headers: { ...headers, ...(opts.headers || {}) }, ...opts });
      let data = {};
      try { data = await r.json(); } catch (_) {}
      if (r.status === 401 && !url.includes('/api/auth/login')) {
        showLoginOverlay();
        throw new Error(data.error || 'Vui lòng đăng nhập');
      }
      if (!r.ok) throw new Error(data.error || r.statusText);
      return data;
    }

    function showLoginOverlay() {
      $('loginOverlay').style.display = 'flex';
      refreshIcons();
      setTimeout(() => $('loginUsername')?.focus(), 50);
    }

    function hideLoginOverlay() {
      $('loginOverlay').style.display = 'none';
      $('loginError').style.display = 'none';
    }

    window.doLogin = async () => {
      const username = ($('loginUsername').value || '').trim();
      const password = $('loginPassword').value || '';
      $('loginError').style.display = 'none';
      try {
        const res = await req('/api/auth/login', {
          method: 'POST',
          body: JSON.stringify({ username, password }),
        });
        if (_checkServerUiBuildHotReload(res.ui_build)) return;
        CURRENT_USER = res.user;
        hideLoginOverlay();
        toast(`Xin chào ${res.user.display_name}!`);
        await loadData();
      } catch (e) {
        $('loginError').textContent = e.message;
        $('loginError').style.display = 'block';
      }
    };

    window.doLogout = async () => {
      try { await req('/api/auth/logout', { method: 'POST' }); } catch (_) {}
      CURRENT_USER = null;
      showLoginOverlay();
    };

    window.openQuickModal = (title, bodyHtml) => {
      $('quickModalTitle').textContent = title;
      $('quickModalBody').innerHTML = bodyHtml;
      $('quickModalBackdrop').style.display = 'flex';
      refreshIcons();
    };
    window.closeQuickModal = () => { $('quickModalBackdrop').style.display = 'none'; };

    window.promptChangePassword = () => {
      openQuickModal('🔑 Đổi Mật Khẩu Cá Nhân', `
        <input id="qmOldPw" type="password" class="brand-input" placeholder="Mật khẩu hiện tại">
        <input id="qmNewPw" type="password" class="brand-input" placeholder="Mật khẩu mới (>= 4 ký tự)">
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:6px;">
          <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
          <button class="btn-notion primary" onclick="submitQuickChangePw()">Lưu mật khẩu</button>
        </div>
      `);
    };

    window.submitQuickChangePw = async () => {
      const old_password = $('qmOldPw')?.value || '';
      const new_password = $('qmNewPw')?.value || '';
      try {
        await req('/api/auth/change-password', { method: 'POST', body: JSON.stringify({ old_password, new_password }) });
        closeQuickModal();
        toast('✅ Đã đổi mật khẩu thành công!');
      } catch (e) { toast(e.message); }
    };

    function esc(s) {
      return String(s || '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    }

    let _LOAD_DATA_INFLIGHT = false;
    let _LOAD_DATA_PENDING_SSE = false;
    let _SSE_RELOAD_TIMER = null;
    let _DEFERRED_TYPING_RENDER_TIMER = null;
    let _LAST_USER_TYPING_TS = 0;

    // Track real active typing so idle focused inputs or background tabs NEVER block realtime SSE updates
    (function _bindTypingActivityTracker() {
      const markTyping = ev => {
        const t = ev && ev.target;
        if (!t || !t.tagName) return;
        const tag = t.tagName;
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || t.isContentEditable) {
          _LAST_USER_TYPING_TS = Date.now();
        }
      };
      document.addEventListener('keydown', markTyping, { capture: true, passive: true });
      document.addEventListener('input', markTyping, { capture: true, passive: true });
      document.addEventListener('change', markTyping, { capture: true, passive: true });
    })();

    function _isActivelyTypingRightNow() {
      if (typeof document.hasFocus === 'function' && !document.hasFocus()) return false;
      const el = document.activeElement;
      if (!el || !el.tagName) return false;
      const tag = el.tagName;
      if (tag !== 'INPUT' && tag !== 'TEXTAREA' && tag !== 'SELECT' && !el.isContentEditable) return false;
      return (Date.now() - _LAST_USER_TYPING_TS) < 3500;
    }

    function _refreshSecondaryActiveViewFromSse() {
      if (!CURRENT_USER) return;
      if (CURRENT_PAGE === 'admin_users' && typeof renderAdminUsersPage === 'function') {
        renderAdminUsersPage(false);
        return;
      }
      if (CURRENT_PAGE === 'routing_hub' && typeof renderRoutingHubView === 'function') {
        renderRoutingHubView();
        return;
      }
      if (CURRENT_PAGE === 'rustdesk_hub') {
        // Keep embedded live RustDesk remote desktop iframe uninterrupted during background SSE updates
        return;
      }
      if (CURRENT_PAGE === 'operation' && typeof renderOperationHubView === 'function') {
        renderOperationHubView(true);
        return;
      }
      if (CURRENT_PAGE === 'shopee' && typeof renderShopeeHubPanel === 'function') {
        renderShopeeHubPanel(false);
        return;
      }
      renderCurrentPage();
      const isShop = (STATE.profiles || []).some(x => x.id === CURRENT_PAGE);
      if (isShop && SHOP_SUBTAB === 'mod_threads' && typeof loadPhase1BThreadsData === 'function') {
        loadPhase1BThreadsData(CURRENT_PAGE);
      } else if (isShop && SHOP_SUBTAB === 'mod_fb' && typeof FB_MOD_VIEW !== 'undefined' && FB_MOD_VIEW === 'inbox') {
        if (typeof FB_INBOX_STATE !== 'undefined' && FB_INBOX_STATE.subMode === 'messenger' && typeof loadFbMessengerList === 'function') {
          loadFbMessengerList(CURRENT_PAGE, false);
        } else if (typeof loadFbCommentsForShop === 'function') {
          loadFbCommentsForShop(CURRENT_PAGE, true);
        }
      }
    }

    window.scheduleSseReload = function(delayMs = 380) {
      if (!CURRENT_USER) return;
      clearTimeout(_SSE_RELOAD_TIMER);
      _SSE_RELOAD_TIMER = setTimeout(() => {
        if (CURRENT_USER) loadData({ fromSse: true });
      }, Math.max(80, delayMs));
    };

    async function loadData(opts = {}) {
      if (opts.fromSse && _LOAD_DATA_INFLIGHT) {
        _LOAD_DATA_PENDING_SSE = true;
        return;
      }
      _LOAD_DATA_INFLIGHT = true;
      try {
        STATE = await req('/api/state?_t=' + Date.now());
      } catch (_) {
        _LOAD_DATA_INFLIGHT = false;
        if (_LOAD_DATA_PENDING_SSE) {
          _LOAD_DATA_PENDING_SSE = false;
          scheduleSseReload(350);
        }
        return;
      }
      _LOAD_DATA_INFLIGHT = false;
      if (_checkServerUiBuildHotReload(STATE.ui_build)) return;
      if (STATE && (!Array.isArray(STATE.posts) || !STATE.posts.length) && Array.isArray(STATE.all_posts)) {
        STATE.posts = STATE.all_posts;
      }
      CURRENT_USER = STATE.user || CURRENT_USER;
      hideLoginOverlay();
      applyRoleVisibility();
      renderSidebar();
      const activeEl = document.activeElement;
      const isActivelyTyping = Boolean(opts.fromSse && _isActivelyTypingRightNow());
      const isEditingOpenNoteDrawer = Boolean(
        opts.fromSse &&
        typeof NOTE_PEEK_OPEN !== 'undefined' &&
        NOTE_PEEK_OPEN &&
        isActivelyTyping
      );
      const hasOpenModal = Boolean(
        opts.fromSse &&
        Array.from(document.querySelectorAll('.eagle-modal-backdrop')).some(
          el => el.classList.contains('open') || el.style.display === 'flex' || el.style.display === 'block'
        )
      );

      if (!isActivelyTyping && !isEditingOpenNoteDrawer && !hasOpenModal) {
        // Preserve unfocused search input value if present
        const prevFocusId = activeEl && activeEl.id ? activeEl.id : '';
        const prevSel = (activeEl && typeof activeEl.selectionStart === 'number') ? [activeEl.selectionStart, activeEl.selectionEnd] : null;
        if (opts.fromSse) {
          _refreshSecondaryActiveViewFromSse();
        } else {
          renderCurrentPage();
        }
        if (prevFocusId && $(prevFocusId) && document.hasFocus && document.hasFocus()) {
          const restored = $(prevFocusId);
          try {
            restored.focus({ preventScroll: true });
            if (prevSel && typeof restored.setSelectionRange === 'function') restored.setSelectionRange(prevSel[0], prevSel[1]);
          } catch (_) {}
        }
      } else if (opts.fromSse && isActivelyTyping) {
        // User is mid-keystroke: schedule non-disruptive catch-up render 2s after typing pauses
        clearTimeout(_DEFERRED_TYPING_RENDER_TIMER);
        _DEFERRED_TYPING_RENDER_TIMER = setTimeout(() => {
          if (!_isActivelyTypingRightNow()) _refreshSecondaryActiveViewFromSse();
        }, 2100);
      }

      renderProfilesDrawer();
      renderAiChatFeed();
      if (ACTIVE_DOC_ID) {
        const isEditingDoc = activeEl && ['docCaption', 'docTitle', 'docNotes', 'docPostUrl', 'docCommentInput', 'docAngleNote', 'docEagleLinkInput'].includes(activeEl.id) && _isActivelyTypingRightNow();
        if (!isEditingDoc) {
          const p = (STATE.all_posts || STATE.posts).find(x => x.id === ACTIVE_DOC_ID);
          if (p) populateSidePeek(p);
        }
      }
      refreshIcons();
      if (_LOAD_DATA_PENDING_SSE) {
        _LOAD_DATA_PENDING_SSE = false;
        scheduleSseReload(220);
      }
      if (!opts.fromSse && hasTab('operation') && typeof prefetchOperationHub === 'function') {
        setTimeout(() => {
          prefetchOperationHub();
          if (typeof prefetchShopeeHub === 'function') prefetchShopeeHub();
        }, 250);
      }
    }

    function hasTab(tab) {
      if (!CURRENT_USER) return false;
      if (CURRENT_USER.role === 'admin' || tab === 'operation') return true;
      return (CURRENT_USER.allowed_tabs || []).includes(tab);
    }

    function applyRoleVisibility() {
      const role = CURRENT_USER?.role || 'content';
      const isMgr = role === 'admin' || role === 'manager';
      const canContent = hasTab('content');
      const canOperation = hasTab('operation');
      const canDev = hasTab('dev');
      const canAdmin = hasTab('admin');
      const canPrivate = hasTab('private_notes');
      const canFleet = isMgr || canDev;

      if (CURRENT_USER) {
        $('sidebarUserCard').style.display = 'flex';
        $('userAvatarInitial').textContent = (CURRENT_USER.display_name || 'U')[0].toUpperCase();
        $('userDisplayName').textContent = CURRENT_USER.display_name || CURRENT_USER.username;
        $('userRoleBadge').textContent = role;
        $('userRoleBadge').className = `role-badge role-${role}`;
        if ($('sidebarGlobalSearchLabel')) {
          $('sidebarGlobalSearchLabel').textContent = canDev
            ? 'Tìm bài, dự án, Git, IT...'
            : (canContent ? 'Tìm bài, Page, tin nhắn...' : 'Tìm sản phẩm, sổ tay...');
        }
      }

      if ($('pillarBtn_content')) $('pillarBtn_content').style.display = canContent ? 'inline-flex' : 'none';
      if ($('pillarBtn_it')) $('pillarBtn_it').style.display = canDev ? 'inline-flex' : 'none';
      if ($('pillarBtn_shopee')) $('pillarBtn_shopee').style.display = canOperation ? 'inline-flex' : 'none';
      if ($('pillarBtn_operation')) $('pillarBtn_operation').style.display = canOperation ? 'inline-flex' : 'none';
      if ($('pillarBtn_fleet')) $('pillarBtn_fleet').style.display = canFleet ? 'inline-flex' : 'none';
      if ($('pillarBtn_private_notes')) $('pillarBtn_private_notes').style.display = canPrivate ? 'inline-flex' : 'none';
      if ($('pillarBtn_admin')) $('pillarBtn_admin').style.display = canAdmin ? 'inline-flex' : 'none';
      if ($('pillarSupportSep')) {
        const hasAnyPrimary = canContent || canDev;
        const hasAnySupport = canOperation || canFleet || canPrivate || canAdmin;
        $('pillarSupportSep').style.display = (hasAnyPrimary && hasAnySupport) ? 'inline-block' : 'none';
      }

      if ($('navAdminLogs')) $('navAdminLogs').style.display = 'none';
      if ($('navMcpInbox')) $('navMcpInbox').style.display = 'none';
      $('btnAddShopSidebar').style.display = (isMgr && canContent) ? 'flex' : 'none';
      if ($('btnQueueMcpAgent')) $('btnQueueMcpAgent').style.display = 'none';
      if ($('btnFillDocChrome')) $('btnFillDocChrome').style.display = (role === 'admin') ? 'inline-flex' : 'none';

      // Auto-redirect to first permitted pillar if current page is disallowed
      const curPillar = getActivePillar(CURRENT_PAGE);
      const firstPermittedPage = () => {
        if (canContent) return 'home';
        if (canDev) return 'it_home';
        if (canOperation) return 'operation';
        if (canPrivate) return 'private_notes';
        if (canAdmin) return 'admin_users';
        return 'home';
      };
      if (curPillar === 'content' && !canContent) CURRENT_PAGE = firstPermittedPage();
      else if (curPillar === 'it' && !canDev) CURRENT_PAGE = firstPermittedPage();
      else if (curPillar === 'operation' && !canOperation) CURRENT_PAGE = firstPermittedPage();
      else if (curPillar === 'fleet' && !canFleet) CURRENT_PAGE = firstPermittedPage();
      else if (curPillar === 'private_notes' && !canPrivate) CURRENT_PAGE = firstPermittedPage();
      else if (curPillar === 'admin' && !canAdmin) CURRENT_PAGE = firstPermittedPage();
    }

    // Self-Healing SSE + /api/live-rev Delta Reconciler (Zero-F5 Guarantee across Cloudflare, restarts & background tabs)
    let _LAST_SSE_PACKET_TS = 0;
    let _SSE_RECONNECT_TIMER = 0;
    let _SSE_BACKOFF_MS = 1200;
    let _CLIENT_LIVE_DOMAINS = null;
    let _LIVE_REV_CHECKING = false;

    function _applyDomainInvalidations(changedDomains) {
      if (!Array.isArray(changedDomains) || !changedDomains.length) return;
      if (changedDomains.includes('operation')) {
        if (typeof invalidateOpsCache === 'function') invalidateOpsCache();
        if (typeof invalidateShopeeCache === 'function') invalidateShopeeCache();
      }
      if (changedDomains.includes('notes') && CURRENT_USER && !(typeof NOTE_PEEK_OPEN !== 'undefined' && NOTE_PEEK_OPEN && _isActivelyTypingRightNow())) {
        if (SHOP_SUBTAB === 'shop_notes' && typeof renderNotesWorkspace === 'function') {
          renderNotesWorkspace('shop', CURRENT_PAGE);
        } else if (CURRENT_PAGE === 'private_notes' && typeof renderNotesWorkspace === 'function') {
          renderNotesWorkspace('personal', '');
        } else if (CURRENT_PAGE === 'operation' && typeof OPS_SUBTAB !== 'undefined' && OPS_SUBTAB === 'ads_fb' && typeof renderNotesWorkspace === 'function') {
          renderNotesWorkspace('ops_ads', '');
        }
      }
    }

    function _reconcileLiveRevPayload(payload) {
      if (!payload || typeof payload !== 'object') return;
      if (payload.ui_build && _checkServerUiBuildHotReload(payload.ui_build)) return;
      const incoming = payload.domains;
      if (!incoming || typeof incoming !== 'object') return;
      if (!_CLIENT_LIVE_DOMAINS) {
        _CLIENT_LIVE_DOMAINS = { ...incoming };
        return;
      }
      const changed = Object.keys(incoming).filter(k => _CLIENT_LIVE_DOMAINS[k] !== incoming[k]);
      if (!changed.length) return;
      _CLIENT_LIVE_DOMAINS = { ...incoming };
      _applyDomainInvalidations(changed);
      scheduleSseReload(140);
    }

    async function checkServerLiveRevNow() {
      if (_LIVE_REV_CHECKING || !CURRENT_USER) return;
      _LIVE_REV_CHECKING = true;
      try {
        const res = await req('/api/live-rev?_t=' + Date.now());
        _reconcileLiveRevPayload(res);
      } catch (_) {
      } finally {
        _LIVE_REV_CHECKING = false;
      }
    }

    function _scheduleSseReconnect() {
      clearTimeout(_SSE_RECONNECT_TIMER);
      const wait = Math.min(8000, _SSE_BACKOFF_MS);
      _SSE_BACKOFF_MS = Math.min(8000, Math.round(_SSE_BACKOFF_MS * 1.6));
      _SSE_RECONNECT_TIMER = setTimeout(() => {
        setupSSE(true);
      }, wait);
    }

    function setupSSE(forceRecreate = false) {
      if (!forceRecreate && window._HUB_SSE && window._HUB_SSE.readyState !== 2) {
        if (window._HUB_SSE._coreBound) return;
      }
      if (window._HUB_SSE) {
        try { window._HUB_SSE.close(); } catch (_) {}
        window._HUB_SSE = null;
      }
      const es = new EventSource('/api/events?_t=' + Date.now());
      es._coreBound = true;
      window._HUB_SSE = es;

      const touch = () => {
        _LAST_SSE_PACKET_TS = Date.now();
        _SSE_BACKOFF_MS = 1200;
      };

      es.addEventListener('ready', ev => {
        touch();
        try {
          const d = JSON.parse(ev.data || '{}');
          if (_CLIENT_LIVE_DOMAINS) {
            // Reconnected after server restart or network drop -> reconcile any missed changes immediately!
            _reconcileLiveRevPayload(d);
          } else if (d.domains) {
            _CLIENT_LIVE_DOMAINS = { ...d.domains };
          }
        } catch (_) {}
      });

      es.addEventListener('ping', ev => {
        touch();
        try {
          _reconcileLiveRevPayload(JSON.parse(ev.data || '{}'));
        } catch (_) {}
      });

      es.addEventListener('live_rev', ev => {
        touch();
        try {
          const wrapper = JSON.parse(ev.data || '{}');
          _reconcileLiveRevPayload(wrapper.data || wrapper);
        } catch (_) {}
      });

      es.onerror = () => {
        if (es.readyState === 2) {
          // EventSource permanently CLOSED (e.g. container restart / Cloudflare 502) -> auto-recreate!
          _scheduleSseReconnect();
        }
      };

      es.addEventListener('posts_updated', () => { touch(); scheduleSseReload(280); });
      es.addEventListener('profiles_updated', () => { touch(); scheduleSseReload(320); });
      es.addEventListener('users_updated', () => { touch(); scheduleSseReload(320); });
      es.addEventListener('message_created', () => { touch(); scheduleSseReload(400); });
      es.addEventListener('dev_updated', () => {
        touch();
        const peekOpen = ($('devPeekPanel') && $('devPeekPanel').classList.contains('open'))
          || ($('devUpdatePeekPanel') && $('devUpdatePeekPanel').classList.contains('open'))
          || ($('devProjectPeekPanel') && $('devProjectPeekPanel').classList.contains('open'));
        if (peekOpen && _isActivelyTypingRightNow()) return;
        scheduleSseReload(300);
      });
      es.addEventListener('operation_updated', () => {
        touch();
        if (typeof invalidateOpsCache === 'function') invalidateOpsCache();
        if (typeof invalidateShopeeCache === 'function') invalidateShopeeCache();
        if (typeof NOTE_PEEK_OPEN !== 'undefined' && NOTE_PEEK_OPEN && _isActivelyTypingRightNow()) return;
        if (CURRENT_USER && CURRENT_PAGE === 'operation') renderOperationHubView(false);
        else if (CURRENT_USER && CURRENT_PAGE === 'shopee' && typeof renderShopeeHubPanel === 'function') renderShopeeHubPanel(true);
        else scheduleSseReload(450);
      });
      es.addEventListener('devices_updated', () => {
        touch();
        if (!CURRENT_USER) return;
        if (CURRENT_PAGE === 'fleet' || CURRENT_PAGE === 'home') {
          scheduleSseReload(1200);
        }
      });
      es.addEventListener('skills_updated', () => { touch(); scheduleSseReload(450); });
      es.addEventListener('notes_updated', () => {
        touch();
        if (!CURRENT_USER) return;
        if (typeof NOTE_PEEK_OPEN !== 'undefined' && NOTE_PEEK_OPEN && _isActivelyTypingRightNow()) return;
        if (SHOP_SUBTAB === 'shop_notes' && typeof renderNotesWorkspace === 'function') {
          renderNotesWorkspace('shop', CURRENT_PAGE);
        } else if (CURRENT_PAGE === 'private_notes' && typeof renderNotesWorkspace === 'function') {
          renderNotesWorkspace('personal', '');
        } else if (CURRENT_PAGE === 'operation' && typeof OPS_SUBTAB !== 'undefined' && OPS_SUBTAB === 'ads_fb' && typeof renderNotesWorkspace === 'function') {
          renderNotesWorkspace('ops_ads', '');
        }
      });
      es.addEventListener('comment_created', ev => {
        touch();
        if (!ACTIVE_DOC_ID) return;
        try {
          const payload = JSON.parse(ev.data);
          if (payload?.data?.post_id === ACTIVE_DOC_ID) loadPostComments(ACTIVE_DOC_ID);
        } catch (_) {}
      });
      es.addEventListener('threads_comment_alert', ev => {
        touch();
        if (!CURRENT_USER) return;
        try {
          const payload = JSON.parse(ev.data || '{}');
          const d = payload.data || payload;
          toast(`🔔 Threads có ${d.new_count || 1} comment mới${d.preview ? ': "' + d.preview + '"' : ''}!`);
        } catch (_) {
          toast('🔔 Có comment Threads mới vừa đổ về Radar!');
        }
        scheduleSseReload(350);
        if (SHOP_SUBTAB === 'mod_threads') loadThreadsCommentsForShop(CURRENT_PAGE);
      });
      es.addEventListener('threads_comments_updated', () => {
        touch();
        if (!CURRENT_USER) return;
        scheduleSseReload(400);
        if (SHOP_SUBTAB === 'mod_threads') loadThreadsCommentsForShop(CURRENT_PAGE);
      });
      es.addEventListener('fb_comments_updated', () => {
        touch();
        if (!CURRENT_USER) return;
        scheduleSseReload(400);
        if (SHOP_SUBTAB === 'mod_fb') loadFbCommentsForShop(CURRENT_PAGE, true);
      });
      es.addEventListener('fb_inbox_sla_updated', ev => {
        touch();
        if (!CURRENT_USER) return;
        try {
          const d = JSON.parse(ev.data || '{}');
          const snap = d.data || d;
          if (snap && typeof snap.breached_count === 'number') {
            STATE.fb_inbox_sla = snap;
          }
        } catch (_) {}
        scheduleSseReload(350);
      });
      es.addEventListener('fb_messenger_updated', () => {
        touch();
        if (!CURRENT_USER) return;
        if (SHOP_SUBTAB === 'mod_fb' && FB_MOD_VIEW === 'inbox' && FB_INBOX_STATE.subMode === 'messenger') {
          loadFbMessengerList(CURRENT_PAGE, false);
        }
      });

      if (typeof window.bindPhase1BSSE === 'function') {
        window.bindPhase1BSSE(es);
      }
    }

    // Watchdog & Instant Tab-Focus Sync: guarantees zero-F5 updates even across sleep, container restarts, or proxy drops
    if (!window.__HUB_REALTIME_WATCHDOG) {
      window.__HUB_REALTIME_WATCHDOG = true;
      window.addEventListener('focus', () => {
        if (!window._HUB_SSE || window._HUB_SSE.readyState === 2) setupSSE(true);
        checkServerLiveRevNow();
      });
      document.addEventListener('visibilitychange', () => {
        if (!document.hidden) {
          if (!window._HUB_SSE || window._HUB_SSE.readyState === 2) setupSSE(true);
          checkServerLiveRevNow();
        }
      });
      setInterval(() => {
        if (document.hidden) return;
        const staleMs = Date.now() - (_LAST_SSE_PACKET_TS || 0);
        if (!window._HUB_SSE || window._HUB_SSE.readyState === 2 || staleMs > 26000) {
          setupSSE(true);
        }
        if (staleMs > 5500) {
          checkServerLiveRevNow();
        }
      }, 5000);
    }

    // -----------------------------------------------------------------
    // 1. SIDEBAR & NOTION-STYLE TREE HIERARCHY
    // -----------------------------------------------------------------
    const SB_COLLAPSED_SECTIONS = new Set();
    const SB_EXPANDED_SHOPS = new Set();
    const SB_EXPANDED_KB_CATS = new Set();

    function getDeviceMachineName(d) {
      return (d?.machine_name || (d?.machine_label || '').split('·')[0] || 'Máy chưa đặt tên').trim();
    }

    function getDeviceProfileTitle(d) {
      return d?.chrome_profile_name
        ? `${d.chrome_profile_name}${d.chrome_profile_dir ? ` (${d.chrome_profile_dir})` : ''}`
        : (d?.machine_label || d?.device_id || 'Chrome Profile');
    }

    function getDeviceChannels(d) {
      if (Array.isArray(d?.channels) && d.channels.length) return d.channels;
      return Object.entries(d?.accounts || {})
        .filter(([, v]) => v)
        .map(([k, v]) => ({ platform: k, name: v, url: '' }));
    }

    function formatMachineHwText(list) {
      const mInfo = (list.find(x => x.machine_info && Object.keys(x.machine_info).length) || {}).machine_info || {};
      const parts = [];
      if (mInfo.chip) parts.push(mInfo.chip);
      if (mInfo.ram_gb) parts.push(`${mInfo.ram_gb}GB RAM`);
      if (mInfo.os_version) parts.push(mInfo.os_version);
      if (mInfo.lan_ip) parts.push(`IP ${mInfo.lan_ip}`);
      if (mInfo.os_user) parts.push(`@${mInfo.os_user}`);
      return parts.join(' · ');
    }

    window.selectFleetDeviceFromSidebar = (machineName = '', deviceId = '') => {
      FLEET_SELECTED_MACHINE = machineName || '';
      FLEET_SELECTED_DEVICE_ID = deviceId || '';
      selectWorkspaceView('fleet');
    };

    window.switchHubPillar = pillar => {
      if (pillar === 'content') {
        selectWorkspaceView(LAST_CONTENT_PAGE || 'home');
      } else if (pillar === 'it') {
        selectWorkspaceView('it_home');
      } else if (pillar === 'shopee') {
        selectWorkspaceView('shopee');
      } else if (pillar === 'operation') {
        selectWorkspaceView('operation');
      } else if (pillar === 'fleet') {
        selectFleetDeviceFromSidebar('', '');
      } else if (pillar === 'private_notes') {
        selectWorkspaceView('private_notes');
      } else if (pillar === 'admin') {
        selectWorkspaceView('admin_users');
      }
    };

    window.selectItNav = (mode, modFilter = '') => {
      if (mode === 'it_home') {
        selectWorkspaceView('it_home');
        return;
      }
      if (typeof DEV_MAIN_TAB !== 'undefined') {
        DEV_MAIN_TAB = (mode === 'repos' || mode === 'updates' || mode === 'infra') ? mode : 'tasks';
      }
      if (typeof DEV_FILTER_MODULE !== 'undefined') DEV_FILTER_MODULE = modFilter || '';
      if (typeof DEV_REPO_FILTER_GROUP !== 'undefined' && mode === 'repos') DEV_REPO_FILTER_GROUP = modFilter || '';
      if (typeof DEV_UPDATE_FILTER_GROUP !== 'undefined' && mode === 'updates') DEV_UPDATE_FILTER_GROUP = modFilter || '';
      selectWorkspaceView('dev', true);
    };

    window.selectOpsNav = (subtab, statusFilter = '', channelFilter = '') => {
      if (typeof OPS_SUBTAB !== 'undefined') OPS_SUBTAB = subtab || 'handoff';
      if (typeof OPS_FILTERS !== 'undefined') {
        OPS_FILTERS.status = statusFilter || '';
        OPS_FILTERS.channel = channelFilter || '';
      }
      triggerAppleSpatialTransition();
      selectWorkspaceView('operation', true);
    };

    window.selectShopeeNav = (subtab = 'products', shopFilter = '') => {
      if (typeof OPS_SUBTAB !== 'undefined') OPS_SUBTAB = 'shopee';
      if (typeof SHOPEE_TAB !== 'undefined') SHOPEE_TAB = subtab || 'products';
      if (typeof SHOPEE_FILTERS !== 'undefined') {
        SHOPEE_FILTERS.shop = shopFilter || '';
        if (!shopFilter) SHOPEE_FILTERS.masterId = '';
      }
      triggerAppleSpatialTransition();
      selectWorkspaceView('operation', true);
    };

    window.toggleOpsTree = (key, ev) => {
      if (ev) ev.stopPropagation();
      const br = $(`opsTreeBranch_${key}`);
      if (!br) return;
      const isHidden = br.style.display === 'none';
      br.style.display = isHidden ? '' : 'none';
      const caret = $(`opsTreeCaret_${key}`);
      if (caret) caret.textContent = isHidden ? '▾' : '▸';
    };

    window.toggleSidebarSection = secKey => {
      if (SB_COLLAPSED_SECTIONS.has(secKey)) SB_COLLAPSED_SECTIONS.delete(secKey);
      else SB_COLLAPSED_SECTIONS.add(secKey);
      const body = $(`sbSecBody_${secKey}`);
      const caret = $(`sbSecCaret_${secKey}`);
      const isClosed = SB_COLLAPSED_SECTIONS.has(secKey);
      if (body) body.style.display = isClosed ? 'none' : (secKey === 'content' || secKey === 'ops' ? 'flex' : 'block');
      if (caret) caret.textContent = isClosed ? '▸' : '▾';
    };

    window.toggleSidebarShopTree = (pid, ev) => {
      if (ev) ev.stopPropagation();
      if (SB_EXPANDED_SHOPS.has(pid)) SB_EXPANDED_SHOPS.delete(pid);
      else SB_EXPANDED_SHOPS.add(pid);
      renderSidebar();
    };

    window.toggleSidebarKbNode = (catId, ev) => {
      if (ev) ev.stopPropagation();
      if (SB_EXPANDED_KB_CATS.has(catId)) SB_EXPANDED_KB_CATS.delete(catId);
      else SB_EXPANDED_KB_CATS.add(catId);
      renderSidebar();
    };

    window.selectKnowledgeFromSidebar = catId => {
      if (typeof KB_VIEW_STATE !== 'undefined') {
        KB_VIEW_STATE.selectedCatId = catId;
        KB_VIEW_STATE.selectedKbId = '';
      }
      selectWorkspaceView('studio');
      renderSidebar();
    };

    // -----------------------------------------------------------------
    // CHANNEL GROUPING, LOGICAL ORDERING & SMART WORD-BOUNDARY TRUNCATION
    // -----------------------------------------------------------------
    const _PLAT_ORDER = ['fb', 'ig', 'threads', 'tiktok', 'web'];
    const _PLAT_META = {
      fb: { label: 'Facebook', short: 'FB', ico: window.hubPlatSvg('fb', 12) },
      ig: { label: 'Instagram', short: 'IG', ico: window.hubPlatSvg('ig', 12) },
      threads: { label: 'Threads', short: 'TH', ico: window.hubPlatSvg('threads', 12) },
      tiktok: { label: 'TikTok', short: 'TT', ico: window.hubPlatSvg('tiktok', 12) },
      web: { label: 'Website', short: 'WEB', ico: window.hubPlatSvg('web', 12) },
    };
    let ACTIVE_PLATFORM_GROUP = '';
    let CHANNEL_BAR_SEARCH = '';
    let CHANNEL_BAR_COLLAPSED = false;
    const EXPANDED_PLAT_ROWS = new Set();

    function _compactChannelName(rawName, maxLen = 32) {
      const s = String(rawName || '').trim().replace(/\s+/g, ' ');
      if (s.length <= maxLen) return s;
      // Give ~34% to brand prefix and ~66% to distinguishing suffix so shared prefixes never hide the specific Page
      const words = s.split(' ');
      if (words.length <= 2) {
        const headLen = Math.max(5, Math.floor((maxLen - 1) * 0.36));
        const tailLen = Math.max(6, maxLen - 1 - headLen);
        return `${s.slice(0, headLen)}…${s.slice(-tailLen)}`;
      }
      const headBudget = Math.max(7, Math.floor((maxLen - 1) * 0.34));
      const tailBudget = Math.max(10, maxLen - 1 - headBudget);
      let head = words[0];
      for (let i = 1; i < words.length - 1; i++) {
        if ((head + ' ' + words[i]).length <= headBudget) head += ' ' + words[i];
        else break;
      }
      let tail = words[words.length - 1];
      for (let j = words.length - 2; j > 0; j--) {
        if ((words[j] + ' ' + tail).length <= tailBudget) tail = words[j] + ' ' + tail;
        else break;
      }
      head = head.replace(/[-–—·,:]+$/, '').trim();
      tail = tail.replace(/^[-–—·,:]+/, '').trim();
      return `${head}…${tail}`;
    }

    // Global 0ms Instant Tooltip for full Page names, chart elements & CSS-ellipsized labels
    (function _initHubInstantTooltip() {
      if (window.__HUB_TIP_READY) return;
      window.__HUB_TIP_READY = true;
      let tipEl = null;
      let activeEl = null;
      let trackMouse = false;

      const ensureTip = () => {
        if (tipEl && tipEl.isConnected) return tipEl;
        tipEl = document.getElementById('hubHoverTip');
        if (!tipEl && document.body) {
          tipEl = document.createElement('div');
          tipEl.id = 'hubHoverTip';
          document.body.appendChild(tipEl);
        }
        return tipEl;
      };

      const hideTip = () => {
        activeEl = null;
        trackMouse = false;
        if (tipEl) tipEl.style.display = 'none';
      };

      const placeTip = (clientX, clientY, anchorEl) => {
        const el = ensureTip();
        if (!el || el.style.display === 'none') return;
        const tw = el.offsetWidth || 220;
        const th = el.offsetHeight || 34;
        const vw = window.innerWidth || 1280;
        const vh = window.innerHeight || 800;
        let left = clientX - tw / 2;
        let top = clientY - th - 12;

        if (!trackMouse && anchorEl && typeof anchorEl.getBoundingClientRect === 'function') {
          const r = anchorEl.getBoundingClientRect();
          left = r.left + Math.min(r.width, 260) / 2 - tw / 2;
          top = r.top - th - 8;
          if (top < 8) top = r.bottom + 8;
        } else if (top < 8) {
          top = clientY + 16;
        }

        left = Math.max(8, Math.min(vw - tw - 8, left));
        top = Math.max(8, Math.min(vh - th - 8, top));
        el.style.left = `${Math.round(left)}px`;
        el.style.top = `${Math.round(top)}px`;
      };

      const resolveTipTarget = rawTarget => {
        const start = rawTarget && rawTarget.nodeType === 1 ? rawTarget : (rawTarget && rawTarget.parentElement);
        if (!start || typeof start.closest !== 'function') return null;

        // 1. Explicit [data-tip] or [title] (auto-promoted to data-tip so slow OS native tooltip won't lag/overlap)
        const hit = start.closest('[data-tip], [title]');
        if (hit && hit.tagName !== 'IFRAME') {
          if (!hit.hasAttribute('data-tip')) {
            const rawTitle = (hit.getAttribute('title') || '').trim();
            if (rawTitle) {
              hit.setAttribute('data-tip', rawTitle);
              hit.removeAttribute('title');
            }
          }
          const txt = (hit.getAttribute('data-tip') || '').trim();
          if (txt) return { el: hit, text: txt, isSvg: hit instanceof SVGElement };
        }

        // 2. SVG shape with child <title>
        if (start instanceof SVGElement) {
          const svgNode = start.closest('circle, rect, path, g') || start;
          const tChild = svgNode.querySelector && svgNode.querySelector(':scope > title');
          if (tChild && (tChild.textContent || '').trim()) {
            const txt = tChild.textContent.trim();
            svgNode.setAttribute('data-tip', txt);
            tChild.remove();
            return { el: svgNode, text: txt, isSvg: true };
          }
        }
        return null;
      };

      let _settleTipTimer = 0;
      const showResolvedTip = (found, cx, cy) => {
        const box = ensureTip();
        if (!box) return;
        activeEl = found.el;
        trackMouse = Boolean(found.isSvg);
        box.textContent = found.text;
        box.style.display = 'block';
        placeTip(cx, cy, found.el);
      };

      // Zero-reflow pointer hover: instant for [data-tip]/[title]; 240ms settle timer for overflow-ellipsis checks
      document.addEventListener('mouseover', e => {
        clearTimeout(_settleTipTimer);
        const found = resolveTipTarget(e.target);
        if (found) {
          showResolvedTip(found, e.clientX, e.clientY);
          return;
        }
        if (activeEl) hideTip();
        const cand = e.target;
        if (cand && cand.nodeType === 1 && !(cand instanceof SVGElement) && cand.children.length <= 1) {
          const cx = e.clientX, cy = e.clientY;
          _settleTipTimer = setTimeout(() => {
            const txt = (cand.textContent || '').trim();
            if (txt.length > 8 && txt.length <= 220 && cand.scrollWidth > cand.clientWidth + 1) {
              const cs = window.getComputedStyle(cand);
              if (cs.textOverflow === 'ellipsis' || cs.overflow === 'hidden') {
                showResolvedTip({ el: cand, text: txt, isSvg: false }, cx, cy);
              }
            }
          }, 240);
        }
      }, { passive: true });

      document.addEventListener('mousemove', e => {
        if (activeEl && trackMouse) placeTip(e.clientX, e.clientY, activeEl);
      }, { passive: true });

      document.addEventListener('mouseout', e => {
        clearTimeout(_settleTipTimer);
        if (!activeEl) return;
        const rel = e.relatedTarget;
        if (rel && activeEl.contains && activeEl.contains(rel)) return;
        hideTip();
      }, { passive: true });

      document.addEventListener('mousedown', () => { clearTimeout(_settleTipTimer); hideTip(); }, true);
      document.addEventListener('scroll', () => { clearTimeout(_settleTipTimer); hideTip(); }, { capture: true, passive: true });
    })();

    function _countPostsForChannel(ch, shopPosts, allChannels) {
      const samePlatCnt = (allChannels || []).filter(c => c.platform === ch.platform && c.active !== false).length;
      if (samePlatCnt <= 1) {
        return shopPosts.filter(p => p.channel_id === ch.id || (!p.channel_id && p.platform === ch.platform)).length;
      }
      return shopPosts.filter(p => p.channel_id === ch.id).length;
    }

    function _sortChannelsLogical(channels, shopPosts) {
      const rank = pl => {
        const idx = _PLAT_ORDER.indexOf(pl);
        return idx === -1 ? 99 : idx;
      };
      return [...(channels || [])].sort((a, b) => {
        const rp = rank(a.platform) - rank(b.platform);
        if (rp !== 0) return rp;
        const ca = _countPostsForChannel(a, shopPosts, channels);
        const cb = _countPostsForChannel(b, shopPosts, channels);
        if (cb !== ca) return cb - ca;
        return String(a.name || '').localeCompare(String(b.name || ''), 'vi');
      });
    }

    window.selectShopChannelFromSidebar = (pid, chId) => {
      CURRENT_PAGE = pid;
      SHOP_SUBTAB = 'plan';
      ACTIVE_CHANNEL_ID = chId || '';
      ACTIVE_PLATFORM_GROUP = '';
      renderSidebar();
      renderCurrentPage();
    };

    window.selectShopPlatformFromCard = (pid, plat, ev) => {
      if (ev) ev.stopPropagation();
      CURRENT_PAGE = pid;
      ACTIVE_CHANNEL_ID = '';
      if (['fb', 'threads', 'tiktok'].includes(plat)) {
        SHOP_SUBTAB = `mod_${plat}`;
        ACTIVE_PLATFORM_GROUP = '';
      } else {
        SHOP_SUBTAB = 'plan';
        ACTIVE_PLATFORM_GROUP = plat || '';
      }
      renderSidebar();
      renderCurrentPage();
    };

    window.selectShopSubtabFromSidebar = (pid, subtab) => {
      CURRENT_PAGE = pid;
      SHOP_SUBTAB = subtab;
      ACTIVE_CHANNEL_ID = '';
      ACTIVE_PLATFORM_GROUP = '';
      renderSidebar();
      renderCurrentPage();
    };

    function _renderSidebarKnowledgeBranch(cats, knowledge, parentId = '') {
      const children = cats.filter(c => (c.parent_id || '') === parentId);
      if (!children.length) return '';
      return children.map(c => {
        const subCats = cats.filter(x => (x.parent_id || '') === c.id);
        const hasKids = subCats.length > 0;
        const isOpen = SB_EXPANDED_KB_CATS.has(c.id);
        const isSel = CURRENT_PAGE === 'studio' && typeof KB_VIEW_STATE !== 'undefined' && KB_VIEW_STATE.selectedCatId === c.id;
        const cnt = knowledge.filter(k => k.category === c.id).length;
        return `
          <div>
            <div class="sb-tree-item ${isSel ? 'active' : ''}" onclick="selectKnowledgeFromSidebar('${esc(c.id)}')">
              <span class="sb-tree-caret" onclick="${hasKids ? `toggleSidebarKbNode('${esc(c.id)}', event)` : 'event.stopPropagation()'}">
                ${hasKids ? (isOpen ? '▾' : '▸') : '·'}
              </span>
              ${window.hubKbIconHtml(c.icon, 14)}
              <span style="flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(c.name)}</span>
              <span class="sb-tree-hover-act">
                <button class="kb-mini-ico-btn" title="Thêm nhánh con" onclick="if(typeof kbOpenCategoryModal==='function') kbOpenCategoryModal('', '${esc(c.id)}', event)">+</button>
              </span>
              ${cnt ? `<span class="sb-cnt-badge">${cnt}</span>` : ''}
            </div>
            ${hasKids && isOpen ? `<div class="sb-tree-branch">${_renderSidebarKnowledgeBranch(cats, knowledge, c.id)}</div>` : ''}
          </div>
        `;
      }).join('');
    }

    function renderSidebar() {
      const all = STATE.all_posts || STATE.posts || [];
      const devTasks = STATE.dev_tasks || [];
      const openDevCnt = devTasks.filter(t => t.status !== 'done').length;
      const devs = STATE.devices || [];
      const onlineDevsCnt = devs.filter(d => d.is_online).length;
      const opsPending = STATE.ops_stats
        ? (STATE.ops_stats.handoff_pending || 0) + (STATE.ops_stats.products_waiting_it || 0)
        : 0;

      $('countAllPosts').textContent = all.length;
      const reviewCount = all.filter(p => p.status === 'review').length;
      $('countReviewPosts').textContent = reviewCount;
      $('countApprovedPosts').textContent = all.filter(p => p.status === 'approved' || p.status === 'filled').length;
      $('countTrashPosts').textContent = STATE.trash_count || 0;
      const devReposList = STATE.dev_repos || (typeof DEV_GIT_CACHE !== 'undefined' ? DEV_GIT_CACHE.repos : []) || [];
      const devDbsList = STATE.dev_databases || (typeof DEV_GIT_CACHE !== 'undefined' ? DEV_GIT_CACHE.databases : []) || [];
      const devUpdatesList = STATE.dev_updates || (typeof DEV_GIT_CACHE !== 'undefined' ? DEV_GIT_CACHE.updates : []) || [];
      const devCommentsList = STATE.dev_comments || (typeof DEV_GIT_CACHE !== 'undefined' ? DEV_GIT_CACHE.comments : []) || [];
      const openProjCmtsCnt = devCommentsList.filter(c => c.status !== 'done').length;
      const pendingUpdCnt = devUpdatesList.filter(u => ['planned', 'deploying', 'verifying'].includes(u.status)).length
        + devReposList.filter(r => r.needs_update).length;

      $('countDevTasks').textContent = openDevCnt;
      if ($('countDevComments')) $('countDevComments').textContent = openProjCmtsCnt;
      if ($('countDevDbs')) $('countDevDbs').textContent = devDbsList.length;
      if ($('countDevUpdates')) $('countDevUpdates').textContent = pendingUpdCnt;
      if ($('countDevRepos')) $('countDevRepos').textContent = devReposList.length;
      if ($('countOpsPending')) $('countOpsPending').textContent = opsPending;
      if ($('countPersonalNotes')) $('countPersonalNotes').textContent = STATE.personal_notes_count || 0;
      if ($('countPersonalNotesSb')) $('countPersonalNotesSb').textContent = STATE.personal_notes_count || 0;

      // Update Top Pillar Switcher Badges & Active State
      const pillar = getActivePillar(CURRENT_PAGE);
      if (pillar === 'content') LAST_CONTENT_PAGE = CURRENT_PAGE;

      if ($('pillarCount_content')) $('pillarCount_content').textContent = reviewCount > 0 ? `${reviewCount} duyệt` : all.length;
      if ($('pillarCount_it')) {
        const activeUpdOnly = (STATE.dev_updates || []).filter(u => ['planned', 'deploying', 'verifying'].includes(u.status)).length;
        $('pillarCount_it').textContent = openProjCmtsCnt + openDevCnt + activeUpdOnly;
      }
      if ($('pillarCount_shopee') && STATE.ops_stats) {
        const spRet = STATE.ops_stats.shopee_returns_pending || 0;
        const spIns = STATE.ops_stats.shopee_insights_total || 0;
        $('pillarCount_shopee').textContent = spRet > 0 ? `${spRet} hoàn` : spIns;
      }
      if ($('pillarCount_ops')) $('pillarCount_ops').textContent = opsPending;
      if ($('pillarCount_fleet')) $('pillarCount_fleet').textContent = `${onlineDevsCnt}/${devs.length}`;

      ['content', 'it', 'shopee', 'operation', 'fleet', 'private_notes', 'admin'].forEach(pKey => {
        const btn = $(`pillarBtn_${pKey}`);
        if (btn) btn.classList.toggle('active', pKey === pillar);
      });
      if (document.body) document.body.setAttribute('data-pillar', pillar || 'content');
      if ($('sidebarPillarSub')) $('sidebarPillarSub').textContent = PILLAR_LABELS[pillar] || 'Trung tâm vận hành';
      if ($('breadcrumbPillarLabel')) $('breadcrumbPillarLabel').textContent = PILLAR_LABELS[pillar] || 'Ops Hub';

      // Contextual Sidebar Visibility: Content + Metrics Overview + Personal + Bottom Knowledge stay cleanly together
      const isMgr = CURRENT_USER && ['admin', 'manager'].includes(CURRENT_USER.role);
      const canContent = hasTab('content');
      const canDev = hasTab('dev');
      const showMainContentSidebar = (pillar === 'content' || pillar === 'private_notes') && canContent;
      if ($('sidebarContentSection')) $('sidebarContentSection').style.display = showMainContentSidebar ? 'block' : 'none';
      if ($('sidebarShopsSection')) $('sidebarShopsSection').style.display = showMainContentSidebar ? 'block' : 'none';
      if ($('sidebarMetricsOverviewSection')) $('sidebarMetricsOverviewSection').style.display = showMainContentSidebar ? 'block' : 'none';
      if ($('sidebarPersonalTabSection')) $('sidebarPersonalTabSection').style.display = (pillar === 'content' || pillar === 'private_notes') ? 'block' : 'none';
      if ($('sidebarKnowledgeSection')) $('sidebarKnowledgeSection').style.display = showMainContentSidebar ? 'block' : 'none';
      if ($('sidebarItSection')) $('sidebarItSection').style.display = (pillar === 'it' && canDev) ? 'flex' : 'none';
      if ($('sidebarShopeeSection')) $('sidebarShopeeSection').style.display = pillar === 'shopee' ? 'flex' : 'none';
      if ($('sidebarOpsSection')) $('sidebarOpsSection').style.display = pillar === 'operation' ? 'flex' : 'none';
      if ($('sidebarFleetSection')) $('sidebarFleetSection').style.display = pillar === 'fleet' ? 'block' : 'none';
      if ($('sidebarSupportSection')) $('sidebarSupportSection').style.display = (pillar === 'admin' || (!canContent && pillar === 'private_notes')) ? 'block' : 'none';

      // Contextual Topbar Right Action Buttons
      const nonShopPagesForBtn = ['home', 'analytics_overview', 'it_home', 'fleet', 'routing_hub', 'rustdesk_hub', 'studio', 'all', 'review', 'approved', 'trash', 'operation', 'dev', 'private_notes', 'admin_users', 'shopee'];
      if ($('itNavRustDesk')) {
        $('itNavRustDesk').style.display = (CURRENT_USER && CURRENT_USER.role === 'admin') ? 'flex' : 'none';
        $('itNavRustDesk').classList.toggle('active', CURRENT_PAGE === 'rustdesk_hub');
      }
      const isInActiveProject = Boolean(CURRENT_PAGE && !nonShopPagesForBtn.includes(CURRENT_PAGE) && (STATE.profiles || []).some(p => p.id === CURRENT_PAGE));
      const canApprove = CURRENT_USER && ['admin', 'manager', 'content'].includes(CURRENT_USER.role) && canContent;
      if ($('btnBatchApproveTop')) $('btnBatchApproveTop').style.display = (pillar === 'content' && canApprove && reviewCount > 0) ? 'inline-flex' : 'none';
      if ($('btnNewDocTop')) $('btnNewDocTop').style.display = (pillar === 'content' && canContent && isInActiveProject) ? 'inline-flex' : 'none';
      if ($('btnNewItTaskTop')) $('btnNewItTaskTop').style.display = (pillar === 'it' && canDev && CURRENT_PAGE !== 'it_home') ? 'inline-flex' : 'none';
      if ($('btnNewItUpdateTop')) $('btnNewItUpdateTop').style.display = (pillar === 'it' && canDev && CURRENT_PAGE !== 'it_home') ? 'inline-flex' : 'none';
      if ($('btnConnectGitTop')) $('btnConnectGitTop').style.display = (pillar === 'it' && canDev) ? 'inline-flex' : 'none';
      if ($('btnNewOpsProdTop')) $('btnNewOpsProdTop').style.display = 'none';
      if ($('btnNewShopTop')) $('btnNewShopTop').style.display = (pillar === 'fleet' && isMgr) ? 'inline-flex' : 'none';

      document.querySelectorAll('.nav-item[data-nav]').forEach(el => {
        el.classList.toggle('active', el.dataset.nav === CURRENT_PAGE);
      });

      // Render IT Sidebar Dynamic Root Projects Tree (only when IT pillar is visible)
      if (pillar === 'it' && canDev && $('sidebarItModulesList')) {
        const curMod = typeof DEV_FILTER_MODULE !== 'undefined' ? DEV_FILTER_MODULE : '';
        const curRepoGrp = typeof DEV_REPO_FILTER_GROUP !== 'undefined' ? DEV_REPO_FILTER_GROUP : '';
        const curTab = typeof DEV_MAIN_TAB !== 'undefined' ? DEV_MAIN_TAB : 'tasks';
        const curRootFilter = typeof IT_ROOT_FILTER !== 'undefined' ? IT_ROOT_FILTER : '';
        if ($('itNavOverview')) $('itNavOverview').classList.toggle('active', CURRENT_PAGE === 'it_home' && !curRootFilter);
        if ($('itNavInfra')) $('itNavInfra').classList.toggle('active', CURRENT_PAGE === 'dev' && curTab === 'infra');
        if ($('itNavTasks')) $('itNavTasks').classList.toggle('active', CURRENT_PAGE === 'dev' && curTab === 'tasks' && !curMod);
        if ($('itNavUpdates')) $('itNavUpdates').classList.toggle('active', CURRENT_PAGE === 'dev' && curTab === 'updates');
        if ($('itNavRepos')) $('itNavRepos').classList.toggle('active', CURRENT_PAGE === 'dev' && curTab === 'repos' && !curRepoGrp);

        const devProjs = STATE.dev_projects || (typeof DEV_GIT_CACHE !== 'undefined' ? DEV_GIT_CACHE.projects : []) || [];
        const rootProjs = devProjs.filter(p => !p.parent_id);
        if (rootProjs.length) {
          $('sidebarItModulesList').innerHTML = rootProjs.map(rt => {
            const act = CURRENT_PAGE === 'it_home' && curRootFilter === rt.id;
            const cmtCnt = rt.tree_open_comments_count || rt.open_comments_count || 0;
            const kidCnt = rt.children_count || 0;
            return `
              <div class="sb-tree-item ${act ? 'active' : ''}" onclick="filterItByRootProject('${esc(rt.id)}')" title="${esc(rt.display_title)} (${kidCnt} dự án con)">
                <span style="font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:10px;font-weight:700;color:#7dd3fc;background:rgba(56,189,248,0.12);border:1px solid rgba(56,189,248,0.24);border-radius:4px;padding:1px 5px;line-height:1.3;white-space:nowrap;flex-shrink:0;">${esc(rt.code)}</span>
                <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(rt.display_title)}</span>
                ${cmtCnt ? `<span class="sb-cnt-badge">${cmtCnt}</span>` : (kidCnt ? `<span style="font-size:10px;color:var(--text-dim);flex-shrink:0;">+${kidCnt}</span>` : '')}
              </div>
            `;
          }).join('');
        } else {
          $('sidebarItModulesList').innerHTML = '';
        }
      }

      // Render Operation Sidebar Channels & Live Badges (Web + Ads + Campaigns + Shopee)
      window.syncOpsSidebarBadges = (stObj) => {
        const st = stObj || (STATE && STATE.ops_stats) || {};
        const setTxt = (id, val) => { const el = $(id); if (el && val != null) el.textContent = String(val); };
        setTxt('countOpsPending', st.handoff_total != null ? st.handoff_total : ((st.handoff_pending || 0) + (st.products_waiting_it || 0)));
        setTxt('countOpsAdsFb', st.ads_board_total != null ? st.ads_board_total : 0);
        setTxt('countOpsCampaigns', st.campaigns_total != null ? st.campaigns_total : 0);
        setTxt('countOpsWebAll', st.web_total != null ? st.web_total : 0);
        setTxt('countOpsWebDermaSide', st.web_derma_total != null ? st.web_derma_total : 0);
        setTxt('countOpsWebPharmaSide', st.web_pharma_total != null ? st.web_pharma_total : 0);
        setTxt('countShopeeReturnsPending', st.shopee_returns_pending != null ? st.shopee_returns_pending : 0);
        setTxt('countSpReturns', st.shopee_returns_pending != null ? st.shopee_returns_pending : 0);
        setTxt('countSpProducts', st.shopee_products_total != null ? st.shopee_products_total : 0);
        setTxt('countSpInsights', st.shopee_insights_total != null ? st.shopee_insights_total : 0);
        setTxt('countSpInventory', st.shopee_inventory_total != null ? st.shopee_inventory_total : 0);
        setTxt('countSpReplacements', st.shopee_replacements_queued != null ? st.shopee_replacements_queued : 0);
      };

      if ((pillar === 'operation' || pillar === 'shopee') && $('sidebarOpsChannelsList') && typeof OPS_CHANNEL_META !== 'undefined') {
        const curSub = typeof OPS_SUBTAB !== 'undefined' ? OPS_SUBTAB : 'handoff';
        const curCh = typeof OPS_FILTERS !== 'undefined' ? OPS_FILTERS.channel : '';
        const st = (STATE && STATE.ops_stats) || {};
        if ($('opsNavHandoffAll')) $('opsNavHandoffAll').classList.toggle('active', CURRENT_PAGE === 'operation' && curSub === 'handoff');
        if ($('opsNavAdsFb')) $('opsNavAdsFb').classList.toggle('active', CURRENT_PAGE === 'operation' && curSub === 'ads_fb');
        if ($('opsNavCampaigns')) $('opsNavCampaigns').classList.toggle('active', CURRENT_PAGE === 'operation' && curSub === 'campaigns');
        if ($('opsNavKeywordTool')) $('opsNavKeywordTool').classList.toggle('active', CURRENT_PAGE === 'operation' && curSub === 'keyword_tool');
        if ($('opsNavWebAllLeaf')) $('opsNavWebAllLeaf').classList.toggle('active', CURRENT_PAGE === 'operation' && curSub === 'products' && !curCh);
        const webChannels = Object.entries(OPS_CHANNEL_META).filter(([k]) => k.startsWith('web_'));
        $('sidebarOpsChannelsList').innerHTML = webChannels.map(([chKey, meta]) => {
          const act = CURRENT_PAGE === 'operation' && curSub === 'products' && curCh === chKey;
          const cntVal = chKey === 'web_derma' ? st.web_derma_total : (chKey === 'web_pharma' ? st.web_pharma_total : null);
          const cntId = chKey === 'web_derma' ? 'countOpsWebDermaSide' : (chKey === 'web_pharma' ? 'countOpsWebPharmaSide' : '');
          const cntColor = chKey === 'web_derma' ? '#6ee7b7' : '#93c5fd';
          const cntBadge = cntId ? `<span class="count" id="${cntId}" style="color:${cntColor};">${cntVal != null ? cntVal : ''}</span>` : '';
          return `
            <div class="nav-item ${act ? 'active' : ''}" style="padding:5px 8px;font-size:12px;" onclick="selectOpsNav('products', '', '${esc(chKey)}')">
              <i data-lucide="globe" style="width:13px;height:13px;"></i>
              <span style="flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(meta.label)}</span>
              ${cntBadge}
            </div>
          `;
        }).join('');
        window.syncOpsSidebarBadges(st);
      }

      // Render Support Sidebar (Notes / Admin)
      if ($('sidebarSupportList')) {
        if (pillar === 'private_notes') {
          if ($('sidebarSupportLabel')) $('sidebarSupportLabel').textContent = 'SỔ TAY RIÊNG TƯ';
          $('sidebarSupportList').innerHTML = `
            <div class="nav-item active" onclick="selectWorkspaceView('private_notes')">
              <i data-lucide="lock"></i>
              <span>Ghi chú cá nhân của tôi</span>
            </div>
          `;
        } else if (pillar === 'admin') {
          if ($('sidebarSupportLabel')) $('sidebarSupportLabel').textContent = 'QUẢN TRỊ HỆ THỐNG';
          $('sidebarSupportList').innerHTML = `
            <div class="nav-item ${CURRENT_PAGE === 'admin_users' ? 'active' : ''}" onclick="selectWorkspaceView('admin_users')">
              <i data-lucide="users"></i>
              <span>Nhân sự &amp; Phân quyền</span>
            </div>
            <div class="nav-item ${CURRENT_PAGE === 'routing_hub' ? 'active' : ''}" onclick="selectWorkspaceView('routing_hub')">
              <i data-lucide="git-fork"></i>
              <span>Định tuyến AI &amp; Kho BM</span>
            </div>
            ${CURRENT_USER?.role === 'admin' ? `
            <div class="nav-item ${CURRENT_PAGE === 'rustdesk_hub' ? 'active' : ''}" onclick="selectWorkspaceView('rustdesk_hub')">
              <i data-lucide="cast"></i>
              <span>Điều khiển Máy trạm (RustDesk)</span>
            </div>` : ''}
            <div class="nav-item" onclick="openAdminLogsDrawer()">
              <i data-lucide="shield-check"></i>
              <span>Nhật ký, Token &amp; Zalo</span>
            </div>
            <div class="nav-item" onclick="openInstallKitModal()">
              <i data-lucide="download-cloud"></i>
              <span>Bộ cài Extension &amp; MCP</span>
            </div>
          `;
        }
      }

      // Render Notion Knowledge Tree in Sidebar (only when Content sidebar is visible)
      const kbMount = $('sidebarKnowledgeTree');
      if (showMainContentSidebar && kbMount) {
        const cats = STATE.knowledge_categories || [];
        const kbItems = STATE.knowledge || [];
        const skillsCnt = (STATE.skills || []).length;
        const isAllKb = CURRENT_PAGE === 'studio' && (typeof KB_VIEW_STATE === 'undefined' || KB_VIEW_STATE.selectedCatId === '__all__');
        const isPlatKb = CURRENT_PAGE === 'studio' && typeof KB_VIEW_STATE !== 'undefined' && KB_VIEW_STATE.selectedCatId === '__platform__';
        kbMount.innerHTML = `
          <div class="sb-tree-item ${isAllKb ? 'active' : ''}" onclick="selectKnowledgeFromSidebar('__all__')">
            <span class="sb-tree-caret">·</span>
            <i data-lucide="library"></i>
            <span style="flex:1;">Tất cả Tri Thức</span>
            <span class="sb-cnt-badge">${kbItems.length}</span>
          </div>
          ${_renderSidebarKnowledgeBranch(cats, kbItems, '')}
          <div class="sb-tree-item ${isPlatKb ? 'active' : ''}" onclick="selectKnowledgeFromSidebar('__platform__')">
            <span class="sb-tree-caret">·</span>
            <i data-lucide="sparkles"></i>
            <span style="flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">Skill Nền Tảng (MXH)</span>
            <span class="sb-cnt-badge">${skillsCnt}</span>
          </div>
        `;
      }

      // Render Compact Machine List in Sidebar (only when Fleet pillar is visible)
      const fleetMount = $('sidebarFleetTree');
      if (pillar === 'fleet' && fleetMount) {
        const byMachine = new Map();
        for (const d of devs) {
          const mName = getDeviceMachineName(d);
          if (!byMachine.has(mName)) byMachine.set(mName, []);
          byMachine.get(mName).push(d);
        }
        const isAllFleet = CURRENT_PAGE === 'fleet' && !FLEET_SELECTED_MACHINE;
        const unassignedAssetsCnt = Number((STATE.asset_pool_summary || {}).unassigned || 0);
        fleetMount.innerHTML = `
          ${CURRENT_USER?.role === 'admin' ? `
            <div class="sb-tree-item ${CURRENT_PAGE === 'rustdesk_hub' ? 'active' : ''}" onclick="selectWorkspaceView('rustdesk_hub')" style="margin-bottom:4px;border:1px solid rgba(56,189,248,0.38);background:rgba(14,165,233,0.08);">
              <span class="sb-tree-caret">·</span>
              <i data-lucide="cast" style="color:#38bdf8;"></i>
              <span style="flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:700;color:#bae6fd;">Điều khiển Từ xa RustDesk</span>
              <span class="sb-cnt-badge" style="color:#7dd3fc;">${(typeof RUSTDESK_HUB_CACHE !== 'undefined' && RUSTDESK_HUB_CACHE.devices?.length) ? RUSTDESK_HUB_CACHE.devices.length : 'Live'}</span>
            </div>
          ` : ''}
          ${isMgr ? `
            <div class="sb-tree-item ${CURRENT_PAGE === 'routing_hub' ? 'active' : ''}" onclick="selectWorkspaceView('routing_hub')" style="margin-bottom:4px;border:1px solid var(--border);">
              <span class="sb-tree-caret">·</span>
              <i data-lucide="git-fork"></i>
              <span style="flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:600;">Định tuyến AI &amp; Kho BM</span>
              ${unassignedAssetsCnt > 0 ? `<span class="mod-live-badge" title="${unassignedAssetsCnt} kênh chờ phân dự án">${unassignedAssetsCnt}</span>` : `<span class="sb-cnt-badge">${Number((STATE.asset_pool_summary || {}).total || 0)}</span>`}
            </div>
          ` : ''}
          <div class="sb-tree-item ${isAllFleet ? 'active' : ''}" onclick="selectFleetDeviceFromSidebar('', '')">
            <span class="sb-tree-caret">·</span>
            <i data-lucide="monitor"></i>
            <span style="flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">Tất cả Máy (${byMachine.size})</span>
            <span class="sb-cnt-badge">${devs.filter(d => d.is_online).length}/${devs.length}</span>
          </div>
          ${Array.from(byMachine.entries()).map(([mName, list]) => {
            const isMacAct = CURRENT_PAGE === 'fleet' && FLEET_SELECTED_MACHINE === mName;
            const onlineCnt = list.filter(x => x.is_online).length;
            const hasWarn = list.some(x => x.auth_state === 'login_required' || x.auth_state === 'checkpoint');
            const dotCls = hasWarn ? 'warn' : (onlineCnt > 0 ? 'online' : 'offline');
            return `
              <div class="sb-tree-item ${isMacAct ? 'active' : ''}" onclick="selectFleetDeviceFromSidebar('${esc(mName)}', '')">
                <span class="sb-tree-caret">·</span>
                <i data-lucide="laptop"></i>
                <span style="flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(mName)}</span>
                <span class="dev-dot ${dotCls}" style="flex-shrink:0;"></span>
                <span class="sb-cnt-badge">${onlineCnt}/${list.length}</span>
              </div>
            `;
          }).join('')}
        `;
      }

      // Render Clean Project List in Sidebar (only when Content sidebar is visible)
      if (showMainContentSidebar && $('sidebarShopsList')) {
        $('sidebarShopsList').innerHTML = (STATE.profiles || []).map(p => {
          const shopPosts = all.filter(x => x.profile_id === p.id);
          const isShopActive = CURRENT_PAGE === p.id;
          const pDevs = devs.filter(d => d.profile_id === p.id);
          const hasWarn = pDevs.some(d => d.auth_state === 'login_required' || d.auth_state === 'checkpoint');
          const hasOnline = pDevs.some(d => d.is_online);
          const dotHtml = hasWarn
            ? '<span class="dev-dot warn" title="Cảnh báo: Thiết bị bị out nick / checkpoint"></span>'
            : (hasOnline ? '<span class="dev-dot online" title="Đang có máy Content online"></span>' : '');
          const delBtnHtml = (isMgr && canContent)
            ? `<button type="button" class="sb-tree-del-btn" title="Bỏ dự án này" onclick="deleteShopProfile('${esc(p.id)}', event)"><i data-lucide="trash-2" style="width:12px;height:12px;"></i></button>`
            : '';

          return `
            <div class="sb-tree-item ${isShopActive ? 'active' : ''}" data-tip="${esc(p.name)}" onclick="selectShopPage('${esc(p.id)}')">
              <i data-lucide="folder"></i>
              <span style="flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(p.name)}</span>
              ${dotHtml}
              ${delBtnHtml}
              <span class="sb-cnt-badge">${shopPosts.length}</span>
            </div>
          `;
        }).join('');
      }
      refreshIcons();
    }

    window.selectWorkspaceView = (key, preserveFilters = false) => {
      CURRENT_PAGE = key;
      SHOP_SUBTAB = 'plan';
      if (!preserveFilters) {
        FILTERS = { search: '', platform: '', pillar: '', status: '' };
        if ($('filterSearchInput')) $('filterSearchInput').value = '';
        if ($('filterPlatform')) $('filterPlatform').value = '';
        if ($('filterPillar')) $('filterPillar').value = '';
        if ($('filterStatus')) $('filterStatus').value = '';
      }
      renderSidebar();
      renderCurrentPage();
      triggerAppleSpatialTransition();
    };

    window.selectShopPage = pid => {
      CURRENT_PAGE = pid;
      const shop = (STATE.profiles || []).find(x => x.id === pid);
      const actChs = (shop?.channels || []).filter(c => c.active !== false);
      if (actChs.some(c => c.platform === 'fb')) SHOP_SUBTAB = 'mod_fb';
      else if (actChs.some(c => c.platform === 'threads')) SHOP_SUBTAB = 'mod_threads';
      else if (actChs.some(c => c.platform === 'tiktok')) SHOP_SUBTAB = 'mod_tiktok';
      else SHOP_SUBTAB = 'plan';
      ACTIVE_CHANNEL_ID = '';
      ACTIVE_PLATFORM_GROUP = '';
      CHANNEL_BAR_SEARCH = '';
      renderSidebar();
      renderCurrentPage();
      triggerAppleSpatialTransition();
    };

    window.selectProfileChannel = chId => {
      if (!chId) {
        ACTIVE_CHANNEL_ID = '';
        ACTIVE_PLATFORM_GROUP = '';
      } else {
        ACTIVE_CHANNEL_ID = ACTIVE_CHANNEL_ID === chId ? '' : chId;
      }
      renderSidebar();
      renderCurrentPage();
    };

    window.selectProfilePlatformGroup = plat => {
      ACTIVE_CHANNEL_ID = '';
      ACTIVE_PLATFORM_GROUP = (ACTIVE_PLATFORM_GROUP === plat) ? '' : (plat || '');
      renderSidebar();
      renderCurrentPage();
    };

    window.toggleExpandPlatChannels = plat => {
      const key = `${CURRENT_PAGE}:${plat}`;
      if (EXPANDED_PLAT_ROWS.has(key)) EXPANDED_PLAT_ROWS.delete(key);
      else EXPANDED_PLAT_ROWS.add(key);
      renderCurrentPage();
    };

    window.toggleCollapseChannelBar = () => {
      CHANNEL_BAR_COLLAPSED = !CHANNEL_BAR_COLLAPSED;
      renderCurrentPage();
    };

    window.onChannelBarSearch = val => {
      CHANNEL_BAR_SEARCH = val || '';
      const shop = (STATE.profiles || []).find(x => x.id === CURRENT_PAGE);
      const all = STATE.all_posts || STATE.posts || [];
      if (shop) {
        renderProfileChannelBar(shop, all.filter(p => p.profile_id === CURRENT_PAGE));
        const inp = $('chBarSearchInput');
        if (inp && typeof inp.focus === 'function') {
          inp.focus();
          if (typeof inp.setSelectionRange === 'function') inp.setSelectionRange(inp.value.length, inp.value.length);
        }
      }
    };

    window.switchShopSubTab = subtab => {
      const prevSub = SHOP_SUBTAB;
      SHOP_SUBTAB = subtab;
      if (subtab === 'plan') {
        const subPlatMap = { mod_fb: 'fb', mod_threads: 'threads', mod_tiktok: 'tiktok' };
        const inferredPlat = subPlatMap[prevSub];
        if (inferredPlat) {
          ACTIVE_PLATFORM_GROUP = inferredPlat;
          FILTERS.platform = inferredPlat;
          ACTIVE_CHANNEL_ID = (inferredPlat === 'fb' && typeof FB_MOD_CHANNEL_FILTER === 'string' && FB_MOD_CHANNEL_FILTER) ? FB_MOD_CHANNEL_FILTER : '';
          if (typeof DB_VIEW !== 'undefined') DB_VIEW = 'calendar';
        }
      }
      document.querySelectorAll('.shop-nav-tab').forEach(t => t.classList.remove('active'));
      const activeTab = document.querySelector(`.shop-nav-tab[data-subtab="${subtab}"]`);
      if (activeTab) activeTab.classList.add('active');
      renderSidebar();
      renderCurrentPage();
      triggerAppleSpatialTransition();
    };

    function renderCurrentPage() {
      if (typeof applyOpsCanvasLayout === 'function') {
        const useWideLayout = ['operation', 'shopee', 'it_home', 'dev', 'rustdesk_hub'].includes(CURRENT_PAGE);
        applyOpsCanvasLayout(useWideLayout);
      }
      const all = STATE.all_posts || STATE.posts || [];
      let posts = all;
      const isShop = !['home', 'analytics_overview', 'it_home', 'fleet', 'routing_hub', 'rustdesk_hub', 'studio', 'all', 'review', 'approved', 'trash', 'operation', 'dev', 'private_notes', 'admin_users', 'shopee'].includes(CURRENT_PAGE)
        && (STATE.profiles || []).some(x => x.id === CURRENT_PAGE);
      if ($('btnNewDocTop')) {
        $('btnNewDocTop').style.display = (hasTab('content') && isShop) ? 'inline-flex' : 'none';
      }

      $('shopSubTabsWrap').style.display = isShop ? 'flex' : 'none';
      if (isShop) {
        const curShop = (STATE.profiles || []).find(x => x.id === CURRENT_PAGE);
        const shopChs = (curShop?.channels || []).filter(c => c.active !== false);
        const fbCnt = shopChs.filter(c => c.platform === 'fb').length;
        const thCnt = shopChs.filter(c => c.platform === 'threads').length;
        const tkCnt = shopChs.filter(c => c.platform === 'tiktok').length;
        const isMgrOrAdmin = ['admin', 'manager'].includes(CURRENT_USER?.role);
        const fbTabBtn = document.querySelector('.shop-nav-tab[data-subtab="mod_fb"]');
        const thTabBtn = document.querySelector('.shop-nav-tab[data-subtab="mod_threads"]');
        const tkTabBtn = document.querySelector('.shop-nav-tab[data-subtab="mod_tiktok"]');
        if (fbTabBtn) fbTabBtn.style.display = (isMgrOrAdmin || fbCnt > 0) ? 'inline-flex' : 'none';
        if (thTabBtn) thTabBtn.style.display = (isMgrOrAdmin || thCnt > 0) ? 'inline-flex' : 'none';
        if (tkTabBtn) tkTabBtn.style.display = (isMgrOrAdmin || tkCnt > 0) ? 'inline-flex' : 'none';
        const bvTabBtn = document.querySelector('.shop-nav-tab[data-subtab="brand_voice"]');
        if (bvTabBtn) bvTabBtn.style.display = isMgrOrAdmin ? 'inline-flex' : 'none';
        if ($('shopTabCnt_fb')) {
          $('shopTabCnt_fb').textContent = `${fbCnt} Page`;
          $('shopTabCnt_fb').style.display = fbCnt > 0 ? 'inline-flex' : 'none';
        }
        if ($('shopTabCnt_tiktok')) {
          $('shopTabCnt_tiktok').textContent = `${tkCnt} Kênh`;
          $('shopTabCnt_tiktok').style.display = tkCnt > 0 ? 'inline-flex' : 'none';
        }
        document.querySelectorAll('.shop-nav-tab').forEach(t => t.classList.toggle('active', t.dataset.subtab === SHOP_SUBTAB));
        const thBadge = $('threadsLiveTabBadge');
        if (thBadge) {
          const pendCnt = (isMgrOrAdmin || thCnt > 0) ? Number(((STATE.threads_inbox || {}).by_profile || {})[CURRENT_PAGE]?.pending || 0) : 0;
          thBadge.style.display = pendCnt > 0 ? 'inline-flex' : 'none';
          thBadge.textContent = String(pendCnt);
        }
      }
      if ($('profileChannelBar')) $('profileChannelBar').style.display = 'none';
      if ($('projectTopNavBar')) $('projectTopNavBar').style.display = 'none';
      if ($('antiPlanCommandBar')) $('antiPlanCommandBar').style.display = 'none';

      if (CURRENT_PAGE === 'analytics_overview') {
        $('breadcrumbCurrent').textContent = 'Chỉ số Tổng quan';
        $('pageHeaderIcon').innerHTML = '<i data-lucide="bar-chart-2" style="color:#409cff;"></i>';
        $('pageHeaderTitle').textContent = 'Chỉ Số Tổng Quan & Hiệu Suất Kênh';
        $('pageHeaderDesc').textContent = 'Theo dõi tổng Followers, tăng trưởng 7 ngày, độ phủ bài viết theo từng Dự án & Nền tảng.';
        $('planControlsMount').style.display = 'none';
        renderShopMetricsView();
        return;
      } else if (CURRENT_PAGE === 'it_home') {
        $('breadcrumbCurrent').textContent = 'Catalogue Dự án IT';
        $('pageHeaderIcon').innerHTML = '<i data-lucide="layout-grid" style="color:#34d399;"></i>';
        $('pageHeaderTitle').textContent = 'Catalogue Dự Án IT';
        $('pageHeaderDesc').textContent = 'Phân công nhân sự IT theo từng Hệ thống gốc · Bấm vào Dự án để mở Module con, Repo Git, Database và để lại Comment giao việc cho IT / Anti.';
        $('planControlsMount').style.display = 'none';
        if (typeof renderDevOverviewDashboard === 'function') renderDevOverviewDashboard();
        else renderItOverviewView();
        return;
      } else if (CURRENT_PAGE === 'fleet') {
        $('breadcrumbCurrent').textContent = 'Máy & Chrome Profiles';
        $('pageHeaderIcon').innerHTML = '<i data-lucide="monitor" style="color:#409cff;"></i>';
        $('pageHeaderTitle').textContent = 'Quản Lý Máy, Chrome Profile & Các Page Trong Profile';
        $('pageHeaderDesc').textContent = 'Theo dõi từng máy nhân viên → từng Chrome Profile đang mở → các Page Facebook/Threads/TikTok/IG bên trong và gắn vào Tiệm/Content.';
        $('planControlsMount').style.display = 'none';
        renderFleetWorkspaceView();
        return;
      } else if (CURRENT_PAGE === 'routing_hub') {
        $('breadcrumbCurrent').textContent = 'Định tuyến AI & Kho Token BM';
        $('pageHeaderIcon').innerHTML = '<i data-lucide="git-fork" style="color:#bf5af2;"></i>';
        $('pageHeaderTitle').textContent = 'Định Tuyến AI Đa Dự Án & Kho Token Tổng Meta BM';
        $('pageHeaderDesc').textContent = '1 System User Token BM tự tách Fanpage về nhiều Dự án · Extension quét 1 loạt Chrome Profile (Threads/TikTok/FB) rồi Server dùng AI tự chia dự án (hỗ trợ khóa tay cho trường hợp đặc biệt).';
        $('planControlsMount').style.display = 'none';
        renderRoutingHubView();
        return;
      } else if (CURRENT_PAGE === 'rustdesk_hub') {
        $('breadcrumbCurrent').textContent = 'Điều khiển Từ xa RustDesk';
        $('pageHeaderIcon').innerHTML = '<i data-lucide="cast" style="color:#38bdf8;"></i>';
        $('pageHeaderTitle').textContent = 'Điều Khiển Từ Xa Máy Trạm — RustDesk Hub';
        $('pageHeaderDesc').textContent = 'Sổ địa chỉ đồng bộ trực tiếp với Server Xeon · Điều khiển ngay trong trình duyệt qua HTTPS/WSS (không cần cài App) hoặc bật App RustDesk 60fps 1-click.';
        $('planControlsMount').style.display = 'none';
        renderRustDeskHubView();
        return;
      } else if (CURRENT_PAGE === 'studio') {
        $('breadcrumbCurrent').textContent = 'Kho Tri Thức & Skill';
        $('pageHeaderIcon').innerHTML = '<i data-lucide="book-open" style="color:#64d2ff;"></i>';
        $('pageHeaderTitle').textContent = 'Kho Tri Thức, Prompt & Skill Chung';
        $('pageHeaderDesc').textContent = 'Bộ não dùng chung cho Người, Anti & GPT: chuẩn E-E-A-T, Prompt kế hoạch, Giọng văn và Skill từng nền tảng. Agent tự đọc từ đây khi viết hoặc sửa bài trong Kế hoạch.';
        $('planControlsMount').style.display = 'none';
        if (typeof renderContentStudioView === 'function') renderContentStudioView();
        return;
      } else if (CURRENT_PAGE === 'shopee') {
        $('breadcrumbCurrent').textContent = 'Shopee Hub';
        $('pageHeaderIcon').innerHTML = '<i data-lucide="shopping-bag" style="color:#ff9f0a;"></i>';
        $('pageHeaderTitle').textContent = 'Shopee Hub — Sản Phẩm · Insight · Hoàn Huỷ · Kho · Từ Khóa';
        $('pageHeaderDesc').textContent = 'Toàn bộ nghiệp vụ Shopee tập trung 1 nơi: Sản phẩm gốc đổ sang 3 shop, Insight & bài đăng kèm lưới ảnh Drive, theo dõi Hoàn huỷ, Kho SP, Hàng đợi Thay thế & Tool Từ khóa.';
        $('planControlsMount').style.display = 'none';
        if (typeof renderShopeeWorkspaceView === 'function') renderShopeeWorkspaceView();
        return;
      } else if (CURRENT_PAGE === 'operation') {
        $('breadcrumbCurrent').textContent = 'Vận hành (Operation)';
        $('pageHeaderIcon').innerHTML = '<i data-lucide="workflow" style="color:#ff9f0a;"></i>';
        $('pageHeaderTitle').textContent = 'Khu Vận Hành & Bàn Giao (Operation Hub)';
        $('pageHeaderDesc').textContent = 'Cầu nối chung giữa Content ↔ Dev / Ads / IT: Ánh xạ bài chạy Ads, bơm Traffic, Seeding và bàn giao lên Sản phẩm Web/Shopee.';
        $('planControlsMount').style.display = 'none';
        renderOperationHubView(true);
        return;
      } else if (CURRENT_PAGE === 'dev') {
        const curItTab = typeof DEV_MAIN_TAB !== 'undefined' ? DEV_MAIN_TAB : 'tasks';
        const tabMeta = {
          tasks: {
            bc: 'Đầu việc IT hằng ngày',
            ico: '<i data-lucide="list-checks" style="color:#22d3ee;"></i>',
            h1: 'Đầu Việc IT & Quy Trình Thực Thi (Runbook)',
            desc: 'IT nhìn rõ từng đầu việc (#IT-xxx), repo liên quan, bước thực hiện từng bước, lệnh chạy/test và báo cáo bàn giao.',
          },
          updates: {
            bc: 'Update & Deploy Dự án',
            ico: '<i data-lucide="rocket" style="color:#30d158;"></i>',
            h1: 'Quản Lý Update, Deploy & Phiên Bản Dự Án',
            desc: 'Phát hiện Repo vừa có code mới trên Git, chạy lệnh Update chuẩn từng bước và đối soát trạng thái Live Health.',
          },
          repos: {
            bc: 'Kho Git Đa Nguồn',
            ico: '<i data-lucide="folder-git-2" style="color:#409cff;"></i>',
            h1: 'Kho Git Đa Nguồn & Bản Đồ Liên Thông Dự Án',
            desc: 'Gom toàn bộ Repo nằm rải rác trên nhiều tài khoản GitHub / GitLab / Gitea kèm đường dẫn Server, lệnh Update và Live Health.',
          },
          infra: {
            bc: 'Server & Database',
            ico: '<i data-lucide="database" style="color:#30d158;"></i>',
            h1: 'Giám Sát Tình Trạng Server & Bản Đồ Database Toàn Hệ Thống',
            desc: 'Theo dõi CPU/RAM/Disk, 14 cổng dịch vụ trên Xeon/Cloud và xác định chính xác từng Database nằm ở máy nào, cổng nào, phục vụ dự án nào.',
          },
        }[curItTab] || {
          bc: 'Dev & IT Hub',
          ico: '<i data-lucide="cpu" style="color:#30d158;"></i>',
          h1: 'Dev & IT Hub',
          desc: 'Quản lý phần mềm nội bộ, Kho Git đa nguồn và Update dự án.',
        };
        $('breadcrumbCurrent').textContent = tabMeta.bc;
        $('pageHeaderIcon').innerHTML = tabMeta.ico;
        $('pageHeaderTitle').textContent = tabMeta.h1;
        $('pageHeaderDesc').textContent = tabMeta.desc;
        $('planControlsMount').style.display = 'none';
        renderDevHubView();
        return;
      } else if (CURRENT_PAGE === 'private_notes') {
        $('breadcrumbCurrent').textContent = 'Góc riêng của tôi';
        $('pageHeaderIcon').innerHTML = '<i data-lucide="lock" style="color:#9da3b2;"></i>';
        $('pageHeaderTitle').textContent = `Góc Riêng Tư — ${CURRENT_USER?.display_name || ''}`;
        $('pageHeaderDesc').textContent = 'Không gian ghi chú & cấu trúc làm việc hoàn toàn riêng tư (chỉ duy nhất tài khoản của bạn xem và sửa được).';
        $('planControlsMount').style.display = 'none';
        renderNotesWorkspace('personal', '');
        return;
      } else if (CURRENT_PAGE === 'admin_users') {
        $('breadcrumbCurrent').textContent = 'Quản trị nhân sự';
        $('pageHeaderIcon').innerHTML = '<i data-lucide="users" style="color:#409cff;"></i>';
        $('pageHeaderTitle').textContent = 'Quản Trị Nhân Sự & Phân Quyền Theo Tab';
        $('pageHeaderDesc').textContent = 'Bật/tắt quyền truy cập từng Tab (Content, Dev & IT, Quản trị, Góc riêng tư) và phân công phạm vi Tiệm cho từng nhân viên.';
        $('planControlsMount').style.display = 'none';
        renderAdminUsersPage();
        return;
      } else if (CURRENT_PAGE === 'home') {
        $('breadcrumbCurrent').textContent = 'Catalogue Dự án';
        $('pageHeaderIcon').innerHTML = '<i data-lucide="layout-grid" style="color:#409cff;"></i>';
        $('pageHeaderTitle').textContent = 'Catalogue Dự Án Content';
        $('pageHeaderDesc').textContent = 'Phân công dự án theo tài khoản nhân sự Content, mở Kế hoạch từng dự án và dùng Số hiệu (#KH-001) để trao đổi nhanh với Anti.';
        $('planControlsMount').style.display = 'none';
        renderHomeOverview(all);
        return;
      } else if (CURRENT_PAGE === 'trash') {
        $('breadcrumbCurrent').textContent = 'Thùng rác';
        $('pageHeaderIcon').innerHTML = '<i data-lucide="trash-2" style="color:#ff6961;"></i>';
        $('pageHeaderTitle').textContent = 'Thùng Rác (Bài Đã Xóa Mềm)';
        $('pageHeaderDesc').textContent = 'Các bài viết bị xóa được giữ an toàn tại đây. Quản lý có thể khôi phục bất kỳ lúc nào.';
        $('planControlsMount').style.display = 'none';
        renderTrashView();
        return;
      } else if (CURRENT_PAGE === 'all') {
        $('breadcrumbCurrent').textContent = 'Tất cả bài viết';
        $('pageHeaderIcon').innerHTML = '<i data-lucide="layers" style="color:#409cff;"></i>';
        $('pageHeaderTitle').textContent = 'Kế Hoạch Content Toàn Workspace';
        $('pageHeaderDesc').textContent = 'Quản lý toàn bộ bài viết từ tất cả các tiệm. Xem dạng Bảng, Tiến độ Kanban hoặc Lịch tháng.';
      } else if (CURRENT_PAGE === 'review') {
        posts = all.filter(p => p.status === 'review');
        $('breadcrumbCurrent').textContent = 'Hàng đợi chờ duyệt';
        $('pageHeaderIcon').innerHTML = '<i data-lucide="clock" style="color:#ffd60a;"></i>';
        $('pageHeaderTitle').textContent = 'Phê Duyệt Content Theo Nền Tảng & Page';
        $('pageHeaderDesc').textContent = 'Chọn Nền tảng → chọn Page ở danh mục bên trái để xem Lịch đăng bài và Bảng content chờ duyệt của riêng Page đó.';
        $('planControlsMount').style.display = 'none';
        if (typeof renderCategoryQueueWorkspace === 'function') renderCategoryQueueWorkspace('review', posts);
        return;
      } else if (CURRENT_PAGE === 'approved') {
        posts = all.filter(p => p.status === 'approved' || p.status === 'filled');
        $('breadcrumbCurrent').textContent = 'Sẵn sàng đăng';
        $('pageHeaderIcon').innerHTML = '<i data-lucide="check-circle-2" style="color:#30d158;"></i>';
        $('pageHeaderTitle').textContent = 'Bài Sẵn Sàng Đăng Theo Nền Tảng & Page';
        $('pageHeaderDesc').textContent = 'Bài đã duyệt xong, phân loại theo Nền tảng & từng Page kèm Lịch đăng bài để đổ vào Chrome.';
        $('planControlsMount').style.display = 'none';
        if (typeof renderCategoryQueueWorkspace === 'function') renderCategoryQueueWorkspace('approved', posts);
        return;
      } else {
        const shop = STATE.profiles.find(x => x.id === CURRENT_PAGE);
        posts = all.filter(p => p.profile_id === CURRENT_PAGE);
        $('breadcrumbCurrent').textContent = shop ? shop.name : CURRENT_PAGE;
        $('pageHeaderIcon').innerHTML = '<i data-lucide="folder" style="color:#409cff;"></i>';
        $('pageHeaderTitle').textContent = shop ? shop.name : 'Dự án Content';
        $('pageHeaderDesc').textContent = `Không gian kế hoạch & biên tập của dự án ${shop ? shop.name : ''}. Tag Eagle: #${shop ? shop.eagle_tag : ''} · Chrome: ${shop ? shop.chrome_profile_dir : ''}`;
        if (shop) renderProjectTopNavBar(shop, posts);
      }

      if (isShop && SHOP_SUBTAB === 'mod_fb') {
        $('planControlsMount').style.display = 'none';
        renderFacebookModuleView();
      } else if (isShop && SHOP_SUBTAB === 'mod_threads') {
        $('planControlsMount').style.display = 'none';
        renderThreadsModuleView();
      } else if (isShop && SHOP_SUBTAB === 'mod_tiktok') {
        $('planControlsMount').style.display = 'none';
        renderTiktokModuleView();
      } else if (isShop && SHOP_SUBTAB === 'channel_metrics') {
        $('planControlsMount').style.display = 'none';
        renderShopMetricsView();
      } else if (isShop && SHOP_SUBTAB === 'brand_voice') {
        $('planControlsMount').style.display = 'none';
        renderShopBrandVoiceView();
      } else if (isShop && SHOP_SUBTAB === 'shop_notes') {
        $('planControlsMount').style.display = 'none';
        renderNotesWorkspace('shop', CURRENT_PAGE);
      } else if (isShop && SHOP_SUBTAB === 'plan') {
        $('planControlsMount').style.display = 'none';
        const shop = STATE.profiles.find(x => x.id === CURRENT_PAGE);
        renderShopPlanMatrixView(shop, posts);
      } else {
        $('planControlsMount').style.display = 'block';
        if (isShop || CURRENT_PAGE === 'all') {
          renderAntiPlanCommandBar(posts);
        }
        applyFiltersAndRender(posts);
      }
    }

    let SHOP_PLAN_VIEW = 'month'; // 'month' | 'week' | 'matrix'
    let SHOP_PLAN_WEEK_OFFSET = 0;
    let SHOP_PLAN_SELECTED_DATE = '';
    let SHOP_PLAN_PICKER_OPEN = false;
    let SHOP_PLAN_PICKER_Q = '';

    window.setShopPlanView = v => {
      SHOP_PLAN_VIEW = v || 'month';
      SHOP_PLAN_PICKER_OPEN = false;
      renderCurrentPage();
    };
    window.shiftShopPlanWeek = delta => {
      SHOP_PLAN_WEEK_OFFSET = delta === 0 ? 0 : SHOP_PLAN_WEEK_OFFSET + delta;
      renderCurrentPage();
    };
    window.setShopPlanPlat = plat => {
      ACTIVE_PLATFORM_GROUP = plat || '';
      ACTIVE_CHANNEL_ID = '';
      SHOP_PLAN_SELECTED_DATE = '';
      SHOP_PLAN_PICKER_OPEN = false;
      renderCurrentPage();
    };
    window.setShopPlanChannel = cid => {
      ACTIVE_CHANNEL_ID = cid || '';
      SHOP_PLAN_PICKER_OPEN = false;
      SHOP_PLAN_PICKER_Q = '';
      renderCurrentPage();
    };
    window.toggleShopPlanPicker = ev => {
      if (ev) ev.stopPropagation();
      SHOP_PLAN_PICKER_OPEN = !SHOP_PLAN_PICKER_OPEN;
      SHOP_PLAN_PICKER_Q = '';
      renderCurrentPage();
      if (SHOP_PLAN_PICKER_OPEN) {
        setTimeout(() => { const inp = $('mpPickerSearchInp'); if (inp) inp.focus(); }, 20);
      }
    };
    window.filterShopPlanPicker = val => {
      SHOP_PLAN_PICKER_Q = String(val || '').trim().toLowerCase();
      document.querySelectorAll('#mpPickerList .mp-picker-opt').forEach(el => {
        const hay = (el.dataset.search || '').toLowerCase();
        el.style.display = (!SHOP_PLAN_PICKER_Q || hay.includes(SHOP_PLAN_PICKER_Q)) ? 'flex' : 'none';
      });
    };
    window.selectShopPlanDay = ds => {
      SHOP_PLAN_SELECTED_DATE = (SHOP_PLAN_SELECTED_DATE === ds) ? '' : ds;
      renderCurrentPage();
    };
    document.addEventListener('click', ev => {
      if (SHOP_PLAN_PICKER_OPEN && !ev.target.closest('.mp-picker-wrap')) {
        SHOP_PLAN_PICKER_OPEN = false;
        const menu = $('mpPickerMenu');
        if (menu) menu.style.display = 'none';
      }
    });

    window.resolveMediaUrl = window.resolveMediaUrl || function(rawPath) {
      const s = String(rawPath || '').trim();
      if (!s) return '';
      if (s.startsWith('/') || s.startsWith('http://') || s.startsWith('https://') || s.startsWith('data:')) return s;
      return `/api/image?path=${encodeURIComponent(s)}`;
    };

    function _mpPostThumbUrl(p) {
      if (!p) return '';
      try {
        const firstM = Array.isArray(p.media) && p.media.length ? p.media[0] : null;
        if (firstM && typeof _resolveMediaThumbSrc === 'function') {
          const u = _resolveMediaThumbSrc(firstM);
          if (u) return u;
        }
      } catch (_) {}
      return p.image_path ? window.resolveMediaUrl(p.image_path) : '';
    }

    function _mpPlatBadgeHtml(plat) {
      const p = String(plat || 'fb').toLowerCase();
      return `<span class="mp-plat-badge ${esc(p)}">${window.hubPlatSvg(p, 10)}</span>`;
    }

    function _mpStatusColor(st) {
      if (st === 'posted') return '#10b981';
      if (st === 'approved' || st === 'filled') return '#3b82f6';
      if (st === 'review') return '#f59e0b';
      return '#64748b';
    }

    function _renderMetaMonthGridHtml(posts, chNameMap, pMap) {
      const firstDay = new Date(CAL_YEAR, CAL_MONTH, 1).getDay();
      const daysInMonth = new Date(CAL_YEAR, CAL_MONTH + 1, 0).getDate();
      const startOffset = (firstDay + 6) % 7;
      const byDate = {};
      posts.forEach(p => {
        if (!p.scheduled_date) return;
        (byDate[p.scheduled_date] = byDate[p.scheduled_date] || []).push(p);
      });
      CAL_LAST_BY_DATE = byDate;

      const todayStr = getLocalDateStr();
      let cells = '';
      for (let i = 0; i < startOffset; i++) cells += `<div class="mp-day-cell other"></div>`;
      for (let d = 1; d <= daysInMonth; d++) {
        const dStr = `${CAL_YEAR}-${String(CAL_MONTH + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
        const dayPosts = (byDate[dStr] || []).slice().sort((a, b) => (a.scheduled_time || '09:00').localeCompare(b.scheduled_time || '09:00'));
        const isToday = dStr === todayStr;

        const cardsHtml = dayPosts.slice(0, 4).map(p => {
          const platStr = String(p.platform || 'fb');
          const chName = chNameMap[p.channel_id] || (pMap[p.profile_id] || {}).name || platStr.toUpperCase();
          const stLbl = (STATUS_MAP[p.status] || {}).label || p.status;
          const cleanTitle = (p.title || p.caption || chName || 'Bài viết').replace(/^\[[^\]]+\]\s*/, '');
          const bd = _mpStatusColor(p.status);
          const thumb = _mpPostThumbUrl(p);
          const tip = `${p.scheduled_time || '09:00'} · ${stLbl}\nKênh: ${chName}\n${cleanTitle}\n(Kéo thả sang ô ngày khác để đổi lịch)`;
          return `
            <div class="mp-card" draggable="true"
                 ondragstart="DRAGGED_POST_ID='${esc(p.id)}'; event.dataTransfer.setData('text/plain', '${esc(p.id)}');"
                 onclick="openSidePeek('${esc(p.id)}')"
                 data-tip="${esc(tip)}">
              <div style="flex:1;min-width:0;display:flex;flex-direction:column;gap:2px;">
                <div style="display:flex;align-items:center;gap:5px;">
                  <span style="width:6px;height:6px;border-radius:50%;background:${bd};flex-shrink:0;"></span>
                  ${_mpPlatBadgeHtml(platStr)}
                  <span style="font-size:10.5px;font-weight:700;color:#e2e8f0;">${esc((p.scheduled_time || '09:00').slice(0, 5))}</span>
                  <span style="font-size:10px;color:#93c5fd;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(chName)}</span>
                </div>
                <div style="font-size:11px;color:#cbd5e1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(cleanTitle)}</div>
              </div>
              ${thumb ? `<img src="${esc(thumb)}" class="mp-card-thumb" alt="">` : ''}
            </div>
          `;
        }).join('') + (dayPosts.length > 4
          ? `<div class="cal-more" style="margin-top:2px;font-size:11px;font-weight:600;color:#60a5fa;padding:2px 6px;border-radius:6px;background:rgba(59,130,246,0.1);text-align:center;" onclick="openDayPostsModal('${dStr}')">+${dayPosts.length - 4} bài nữa</div>`
          : '');

        cells += `
          <div class="mp-day-cell ${isToday ? 'today' : ''}"
               ondragover="event.preventDefault(); event.currentTarget.classList.add('drag-over');"
               ondragleave="event.currentTarget.classList.remove('drag-over');"
               ondrop="onCalCellDrop(event, '${dStr}')">
            <div class="mp-day-top">
              <span class="mp-day-num">${d}</span>
              <div style="display:flex;align-items:center;gap:4px;">
                ${dayPosts.length ? `<span style="font-size:10px;color:#64748b;font-weight:600;">${dayPosts.length}</span>` : ''}
                <button type="button" class="mp-day-add" data-tip="Lên lịch bài mới ngày ${dStr}" onclick="createNewPostForDate('${dStr}')">
                  <i data-lucide="plus" style="width:12px;height:12px;"></i>
                </button>
              </div>
            </div>
            ${cardsHtml}
          </div>
        `;
      }
      const totalCells = startOffset + daysInMonth;
      const tailPad = (7 - (totalCells % 7)) % 7;
      for (let i = 0; i < tailPad; i++) cells += `<div class="mp-day-cell other"></div>`;

      return `
        <div class="mp-month-head">
          <div>Thứ 2</div><div>Thứ 3</div><div>Thứ 4</div><div>Thứ 5</div><div>Thứ 6</div><div>Thứ 7</div><div>Chủ Nhật</div>
        </div>
        <div class="mp-month-grid">${cells}</div>
      `;
    }

    function _renderMetaWeekCalendarHtml(posts, chNameMap, pMap, weekOffset) {
      const todayStr = getLocalDateStr();
      const base = new Date();
      const dow = (base.getDay() + 6) % 7;
      const monday = new Date(base.getFullYear(), base.getMonth(), base.getDate() - dow + (weekOffset * 7));
      const dayNames = ['Thứ 2', 'Thứ 3', 'Thứ 4', 'Thứ 5', 'Thứ 6', 'Thứ 7', 'Chủ Nhật'];
      const days = [];
      for (let i = 0; i < 7; i++) {
        const d = new Date(monday.getFullYear(), monday.getMonth(), monday.getDate() + i);
        const ds = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
        days.push({ ds, dayName: dayNames[i], dayNum: d.getDate(), monthNum: d.getMonth() + 1, isToday: ds === todayStr });
      }
      const statusLabel = st => (STATUS_MAP[st] || {}).label || st;

      const colsHtml = days.map(d => {
        const dayPosts = posts.filter(p => p.scheduled_date === d.ds)
          .sort((a, b) => (a.scheduled_time || '09:00').localeCompare(b.scheduled_time || '09:00'));
        const cardsHtml = dayPosts.map(p => {
          const platStr = String(p.platform || 'fb');
          const chName = chNameMap[p.channel_id] || (pMap[p.profile_id] || {}).name || platStr.toUpperCase();
          const thumb = _mpPostThumbUrl(p);
          const bd = _mpStatusColor(p.status);
          const cleanTitle = (p.title || p.caption || 'Chưa có tiêu đề').replace(/^\[[^\]]+\]\s*/, '');
          const tip = `${p.scheduled_time || '09:00'} · ${statusLabel(p.status)}\nKênh: ${chName}\n${cleanTitle}`;
          return `
            <div class="mp-week-card" draggable="true"
                 ondragstart="DRAGGED_POST_ID='${esc(p.id)}'; event.dataTransfer.setData('text/plain', '${esc(p.id)}');"
                 onclick="openSidePeek('${esc(p.id)}')"
                 data-tip="${esc(tip)}">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:5px;">
                <div style="display:flex;align-items:center;gap:5px;">
                  ${_mpPlatBadgeHtml(platStr)}
                  <span style="font-size:11.5px;font-weight:700;color:#f8fafc;">${esc((p.scheduled_time || '09:00').slice(0, 5))}</span>
                </div>
                <span style="font-size:10px;color:${bd};font-weight:600;">● ${esc(statusLabel(p.status))}</span>
              </div>
              <div style="font-size:11px;color:#93c5fd;font-weight:600;line-height:1.3;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">${esc(chName)}</div>
              ${thumb ? `<img src="${esc(thumb)}" alt="" style="width:100%;height:78px;object-fit:cover;border-radius:6px;border:1px solid rgba(255,255,255,0.06);">` : ''}
              <div style="font-size:11.5px;color:#e2e8f0;line-height:1.38;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">${esc(cleanTitle)}</div>
            </div>
          `;
        }).join('');

        return `
          <div class="mp-week-col ${d.isToday ? 'today' : ''}"
               ondragover="event.preventDefault(); event.currentTarget.classList.add('drag-over');"
               ondragleave="event.currentTarget.classList.remove('drag-over');"
               ondrop="onCalCellDrop(event, '${d.ds}')">
            <div class="mp-week-head">
              <div>
                <div style="font-size:10.5px;font-weight:700;color:${d.isToday ? '#93c5fd' : '#64748b'};text-transform:uppercase;">${d.dayName}</div>
                <div style="display:flex;align-items:baseline;gap:3px;margin-top:2px;">
                  <span style="font-size:16px;font-weight:800;color:${d.isToday ? '#60a5fa' : '#f8fafc'};">${d.dayNum}</span>
                  <span style="font-size:11px;color:#64748b;">Thg ${d.monthNum}</span>
                </div>
              </div>
              <div style="display:flex;align-items:center;gap:4px;">
                ${dayPosts.length ? `<span style="font-size:10.5px;padding:1px 7px;border-radius:999px;background:rgba(255,255,255,0.08);color:#cbd5e1;font-weight:600;">${dayPosts.length}</span>` : ''}
                <button type="button" class="mp-day-add" style="opacity:1;" data-tip="Lên lịch bài mới ngày ${d.ds}" onclick="createNewPostForDate('${d.ds}')">
                  <i data-lucide="plus" style="width:12px;height:12px;"></i>
                </button>
              </div>
            </div>
            <div style="padding:8px 7px;display:flex;flex-direction:column;gap:8px;flex:1;">
              ${cardsHtml || `<div style="margin:auto;font-size:11px;color:#475569;text-align:center;padding:24px 6px;">Trống lịch</div>`}
            </div>
          </div>
        `;
      }).join('');

      return `<div class="mp-week-grid">${colsHtml}</div>`;
    }

    function renderShopPlanMatrixView(shop, shopPosts) {
      const mount = $('dbViewMount');
      if (!mount || !shop) return;
      const activeChs = (shop.channels || []).filter(c => c.active !== false);
      const plat = ACTIVE_PLATFORM_GROUP || '';
      const chs = activeChs.filter(c => !plat || c.platform === plat);
      let platPosts = shopPosts.filter(p => !plat || p.platform === plat);
      const selChObj = ACTIVE_CHANNEL_ID ? activeChs.find(c => c.id === ACTIVE_CHANNEL_ID) : null;
      if (selChObj) {
        const samePlatCnt = activeChs.filter(c => c.platform === selChObj.platform).length;
        platPosts = platPosts.filter(p => samePlatCnt <= 1
          ? (p.channel_id === selChObj.id || (!p.channel_id && p.platform === selChObj.platform))
          : (p.channel_id === selChObj.id));
      }
      const chNameMap = Object.fromEntries(activeChs.map(c => [c.id, c.name]));

      // Date header label depending on Month vs Week/Matrix
      const monthNames = ['Tháng 1','Tháng 2','Tháng 3','Tháng 4','Tháng 5','Tháng 6','Tháng 7','Tháng 8','Tháng 9','Tháng 10','Tháng 11','Tháng 12'];
      let dateNavHtml = '';
      if (SHOP_PLAN_VIEW === 'month') {
        const planMonthCounts = {};
        platPosts.forEach(p => {
          const ym = (p.scheduled_date || '').slice(0, 7);
          if (ym && ym.length === 7) planMonthCounts[ym] = (planMonthCounts[ym] || 0) + 1;
        });
        const planMonthPills = Object.keys(planMonthCounts).sort().map(ym => {
          const [yy, mm] = ym.split('-').map(Number);
          const isAct = yy === CAL_YEAR && (mm - 1) === CAL_MONTH;
          return `<button type="button" class="fb-filter-chip ${isAct ? 'active' : ''}" style="padding:3px 9px;font-size:11.2px;" onclick="calJumpToMonth(${yy}, ${mm - 1})">Thg ${mm}/${yy} <span class="cnt">${planMonthCounts[ym]}</span></button>`;
        }).join('');
        dateNavHtml = `
          <div class="mp-nav-group">
            <button type="button" class="mp-nav-btn" onclick="calPrev()" data-tip="Tháng trước"><i data-lucide="chevron-left" style="width:15px;height:15px;"></i></button>
            <button type="button" class="mp-nav-btn" onclick="calToday()">Hôm nay</button>
            <button type="button" class="mp-nav-btn" onclick="calNext()" data-tip="Tháng sau"><i data-lucide="chevron-right" style="width:15px;height:15px;"></i></button>
          </div>
          <span class="mp-title-date">${monthNames[CAL_MONTH]}, ${CAL_YEAR}</span>
          ${planMonthPills ? `<div style="display:flex;align-items:center;gap:4px;flex-wrap:wrap;">${planMonthPills}</div>` : ''}
        `;
      } else {
        const base = new Date();
        const dow = (base.getDay() + 6) % 7;
        const mon = new Date(base.getFullYear(), base.getMonth(), base.getDate() - dow + (SHOP_PLAN_WEEK_OFFSET * 7));
        const sun = new Date(mon.getFullYear(), mon.getMonth(), mon.getDate() + 6);
        const wLbl = `${String(mon.getDate()).padStart(2,'0')}/${String(mon.getMonth()+1).padStart(2,'0')} – ${String(sun.getDate()).padStart(2,'0')}/${String(sun.getMonth()+1).padStart(2,'0')}/${sun.getFullYear()}`;
        dateNavHtml = `
          <div class="mp-nav-group">
            <button type="button" class="mp-nav-btn" onclick="shiftShopPlanWeek(-1)" data-tip="Tuần trước"><i data-lucide="chevron-left" style="width:15px;height:15px;"></i></button>
            <button type="button" class="mp-nav-btn" onclick="shiftShopPlanWeek(0)">Tuần này</button>
            <button type="button" class="mp-nav-btn" onclick="shiftShopPlanWeek(1)" data-tip="Tuần sau"><i data-lucide="chevron-right" style="width:15px;height:15px;"></i></button>
          </div>
          <span class="mp-title-date">${wLbl}</span>
        `;
      }

      const platPills = [
        { id: '', label: 'Tất cả', badge: '' },
        { id: 'fb', label: 'Facebook', badge: _mpPlatBadgeHtml('fb') },
        { id: 'threads', label: 'Threads', badge: _mpPlatBadgeHtml('threads') },
        { id: 'tiktok', label: 'TikTok', badge: _mpPlatBadgeHtml('tiktok') },
      ].filter(x => !x.id || activeChs.some(c => c.platform === x.id)).map(x => `
        <button type="button" class="mp-plat-chip ${plat === x.id ? 'active' : ''}" onclick="setShopPlanPlat('${x.id}')">${x.badge}<span>${x.label}</span></button>
      `).join('');

      // Custom Meta Business Suite full-name Page Picker (NO truncated ugly native <select>)
      const pickerLabel = selChObj ? selChObj.name : `Tất cả kênh (${chs.length})`;
      const chPostCounts = {};
      shopPosts.forEach(p => { if (p.channel_id) chPostCounts[p.channel_id] = (chPostCounts[p.channel_id] || 0) + 1; });
      const pickerHtml = chs.length > 0 ? `
        <div class="mp-picker-wrap">
          <button type="button" class="mp-picker-btn" onclick="toggleShopPlanPicker(event)" data-tip="${esc(pickerLabel)}">
            ${selChObj ? _mpPlatBadgeHtml(selChObj.platform) : '<i data-lucide="layers" style="width:14px;height:14px;color:#94a3b8;flex-shrink:0;"></i>'}
            <span class="mp-picker-btn-text">${esc(pickerLabel)}</span>
            <i data-lucide="chevron-down" style="width:14px;height:14px;color:#94a3b8;flex-shrink:0;"></i>
          </button>
          ${SHOP_PLAN_PICKER_OPEN ? `
            <div id="mpPickerMenu" class="mp-picker-menu" onclick="event.stopPropagation()">
              <input id="mpPickerSearchInp" class="mp-picker-search" placeholder="Tìm tên đầy đủ Page / Kênh..." value="${esc(SHOP_PLAN_PICKER_Q)}" oninput="filterShopPlanPicker(this.value)">
              <div id="mpPickerList" class="mp-picker-list">
                <div class="mp-picker-opt ${!ACTIVE_CHANNEL_ID ? 'active' : ''}" data-search="tat ca kenh all" onclick="setShopPlanChannel('')">
                  <i data-lucide="layers" style="width:15px;height:15px;margin-top:2px;color:#60a5fa;flex-shrink:0;"></i>
                  <div style="flex:1;">Tất cả kênh (${chs.length})</div>
                </div>
                ${chs.map(c => `
                  <div class="mp-picker-opt ${ACTIVE_CHANNEL_ID === c.id ? 'active' : ''}" data-search="${esc(c.name + ' ' + c.platform)}" onclick="setShopPlanChannel('${esc(c.id)}')">
                    <div style="margin-top:2px;">${_mpPlatBadgeHtml(c.platform)}</div>
                    <div style="flex:1;word-break:break-word;">${esc(c.name)}</div>
                    <span style="font-size:10.5px;color:#64748b;flex-shrink:0;margin-top:2px;">${chPostCounts[c.id] || 0}</span>
                  </div>
                `).join('')}
              </div>
            </div>
          ` : ''}
        </div>
      ` : '';

      const shellHeaderHtml = `
        <div class="mp-toolbar">
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
            <div class="mp-seg">
              <button type="button" class="mp-seg-btn ${SHOP_PLAN_VIEW === 'week' ? 'active' : ''}" onclick="setShopPlanView('week')"><i data-lucide="columns-3" style="width:13px;height:13px;"></i> Tuần</button>
              <button type="button" class="mp-seg-btn ${SHOP_PLAN_VIEW === 'month' ? 'active' : ''}" onclick="setShopPlanView('month')"><i data-lucide="calendar-days" style="width:13px;height:13px;"></i> Tháng</button>
              <button type="button" class="mp-seg-btn ${SHOP_PLAN_VIEW === 'matrix' ? 'active' : ''}" onclick="setShopPlanView('matrix')"><i data-lucide="table-2" style="width:13px;height:13px;"></i> Ma trận</button>
            </div>
            ${dateNavHtml}
          </div>
          <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">
            ${platPills}
            ${pickerHtml}
            <button type="button" class="mp-cta-btn" onclick="createNewPostForDate(getLocalDateStr())">
              <i data-lucide="plus" style="width:14px;height:14px;"></i> Tạo bài viết
            </button>
          </div>
        </div>
        <div class="mp-subbar">
          <div class="mp-legend">
            <span><span class="mp-dot" style="background:#10b981;"></span>Đã đăng</span>
            <span><span class="mp-dot" style="background:#3b82f6;"></span>Đã duyệt</span>
            <span><span class="mp-dot" style="background:#f59e0b;"></span>Chờ duyệt</span>
            <span><span class="mp-dot" style="background:#64748b;"></span>Nháp</span>
          </div>
          <span style="display:inline-flex;align-items:center;gap:5px;">
            <i data-lucide="move" style="width:12px;height:12px;"></i> Kéo thả thẻ bài sang ngày khác để đổi lịch · Rê chuột xem đủ tên Page
          </span>
        </div>
      `;

      // MODE 1: META MONTH CALENDAR
      if (SHOP_PLAN_VIEW === 'month') {
        mount.innerHTML = `<div class="mp-shell">${shellHeaderHtml}${_renderMetaMonthGridHtml(platPosts, chNameMap, { [shop.id]: shop })}</div>`;
        refreshIcons();
        return;
      }

      // MODE 2: META WEEK PLANNER
      if (SHOP_PLAN_VIEW === 'week') {
        mount.innerHTML = `<div class="mp-shell">${shellHeaderHtml}${_renderMetaWeekCalendarHtml(platPosts, chNameMap, { [shop.id]: shop }, SHOP_PLAN_WEEK_OFFSET)}</div>`;
        refreshIcons();
        return;
      }

      // MODE 3: PAGE x 7-DAY MATRIX VIEW
      const todayStr = getLocalDateStr();
      const base = new Date();
      const dow = (base.getDay() + 6) % 7;
      const monday = new Date(base.getFullYear(), base.getMonth(), base.getDate() - dow + (SHOP_PLAN_WEEK_OFFSET * 7));
      const dayNames = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN'];
      const days = [];
      for (let i = 0; i < 7; i++) {
        const d = new Date(monday.getFullYear(), monday.getMonth(), monday.getDate() + i);
        const ds = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
        days.push({ ds, label: `${dayNames[i]} ${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')}`, isToday: ds === todayStr });
      }

      const statusBadge = st => {
        if (st === 'posted') return { bg: 'rgba(16,185,129,0.16)', fg: '#6ee7b7', bd: 'rgba(16,185,129,0.35)', icon: '🚀' };
        if (st === 'approved' || st === 'filled') return { bg: 'rgba(59,130,246,0.18)', fg: '#93c5fd', bd: 'rgba(59,130,246,0.38)', icon: '✅' };
        if (st === 'review') return { bg: 'rgba(245,158,11,0.18)', fg: '#fcd34d', bd: 'rgba(245,158,11,0.38)', icon: '⏳' };
        return { bg: 'rgba(148,163,184,0.12)', fg: '#cbd5e1', bd: 'rgba(148,163,184,0.25)', icon: '📝' };
      };

      const rowsHtml = chs.map(c => {
        const cells = days.map(d => {
          const dayPosts = platPosts.filter(p => (p.channel_id === c.id || (!p.channel_id && p.platform === c.platform && chs.length === 1)) && p.scheduled_date === d.ds)
            .sort((a, b) => (a.scheduled_time || '').localeCompare(b.scheduled_time || ''));
          const pills = dayPosts.map(p => {
            const sc = statusBadge(p.status);
            return `<div onclick="event.stopPropagation();openSidePeek('${esc(p.id)}')" data-tip="${esc((p.scheduled_time || '09:00') + ' · ' + c.name + '\n' + (p.title || ''))}" style="background:${sc.bg};color:${sc.fg};border:1px solid ${sc.bd};border-radius:6px;padding:3px 6px;font-size:10.5px;cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;"><b>${esc(p.scheduled_time || '09:00')}</b> ${esc((p.title || '').replace(/^\[[^\]]+\]\s*/, '').slice(0, 18) || p.ref_code || 'Bài')}</div>`;
          }).join('');
          const isSel = SHOP_PLAN_SELECTED_DATE === d.ds;
          return `<td onclick="selectShopPlanDay('${d.ds}')" style="vertical-align:top;padding:6px;min-width:118px;max-width:155px;cursor:pointer;${d.isToday ? 'background:rgba(59,130,246,0.06);' : ''}${isSel ? 'outline:1px solid #3b82f6;' : ''}">${pills ? `<div style="display:flex;flex-direction:column;gap:4px;">${pills}</div>` : `<div style="font-size:10.5px;color:var(--text-dim);opacity:0.4;text-align:center;padding:5px 0;">—</div>`}</td>`;
        }).join('');
        return `<tr><td style="padding:8px 10px;min-width:200px;max-width:260px;" data-tip="${esc(c.name)}"><div style="display:flex;align-items:center;gap:6px;font-size:12px;font-weight:600;color:var(--text);">${_mpPlatBadgeHtml(c.platform)}<span style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(c.name)}</span></div></td>${cells}</tr>`;
      }).join('') || `<tr><td colspan="8" style="text-align:center;padding:20px;color:var(--text-dim);">Chưa có kênh nào.</td></tr>`;

      const unassignedWeekPosts = !ACTIVE_CHANNEL_ID
        ? platPosts.filter(p => !p.channel_id && (chs.filter(x => x.platform === p.platform).length > 1 || !chs.some(x => x.platform === p.platform)))
        : [];
      const unassignedRowHtml = unassignedWeekPosts.some(p => days.some(d => p.scheduled_date === d.ds)) ? (() => {
        const uCells = days.map(d => {
          const dayPosts = unassignedWeekPosts.filter(p => p.scheduled_date === d.ds)
            .sort((a, b) => (a.scheduled_time || '').localeCompare(b.scheduled_time || ''));
          const pills = dayPosts.map(p => {
            const sc = statusBadge(p.status);
            return `<div onclick="event.stopPropagation();openSidePeek('${esc(p.id)}')" data-tip="${esc((p.scheduled_time || '09:00') + ' · Chưa gán Page\n' + (p.title || ''))}" style="background:${sc.bg};color:${sc.fg};border:1px solid ${sc.bd};border-radius:6px;padding:3px 6px;font-size:10.5px;cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;"><b>${esc(p.scheduled_time || '09:00')}</b> ${esc((p.title || '').replace(/^\[[^\]]+\]\s*/, '').slice(0, 18) || p.ref_code || 'Bài nháp')}</div>`;
          }).join('');
          return `<td onclick="selectShopPlanDay('${d.ds}')" style="vertical-align:top;padding:6px;min-width:118px;max-width:155px;cursor:pointer;">${pills ? `<div style="display:flex;flex-direction:column;gap:4px;">${pills}</div>` : `<div style="font-size:10.5px;color:var(--text-dim);opacity:0.4;text-align:center;padding:5px 0;">—</div>`}</td>`;
        }).join('');
        return `<tr><td style="padding:8px 10px;min-width:200px;max-width:260px;"><div style="display:flex;align-items:center;gap:6px;font-size:12px;font-weight:600;color:#fcd34d;"><i data-lucide="help-circle" style="width:14px;height:14px;"></i><span>Chưa gán Page cụ thể</span></div></td>${uCells}</tr>`;
      })() : '';

      mount.innerHTML = `
        <div class="mp-shell">
          ${shellHeaderHtml}
          <div style="overflow-x:auto;">
            <table class="notion-table ov-compact-table" style="width:100%;border:none;border-radius:0;">
              <thead>
                <tr>
                  <th>Page / Kênh</th>
                  ${days.map(d => `<th onclick="selectShopPlanDay('${d.ds}')" style="cursor:pointer;text-align:center;${d.isToday ? 'color:#60a5fa;' : ''}${SHOP_PLAN_SELECTED_DATE === d.ds ? 'background:rgba(59,130,246,0.14);' : ''}">${d.label}${d.isToday ? ' •' : ''}</th>`).join('')}
                </tr>
              </thead>
              <tbody>${rowsHtml}${unassignedRowHtml}</tbody>
            </table>
          </div>
        </div>
      `;
      refreshIcons();
    }

    function renderProfileChannelBar(shop, shopPosts) {
      const bar = $('profileChannelBar');
      if (!bar || !shop) return;
      const activeChannels = _sortChannelsLogical((shop.channels || []).filter(c => c.active !== false), shopPosts);
      bar.className = 'channel-filter-bar grouped';
      bar.style.display = 'flex';

      // Group channels strictly by logical platform order
      const platGroups = [];
      for (const pl of _PLAT_ORDER) {
        const list = activeChannels.filter(c => c.platform === pl);
        const platPostCnt = shopPosts.filter(p => p.platform === pl).length;
        if (list.length > 0 || platPostCnt > 0) {
          platGroups.push({ plat: pl, meta: _PLAT_META[pl] || { label: pl.toUpperCase(), short: pl.toUpperCase(), ico: '📱' }, channels: list, postCnt: platPostCnt });
        }
      }

      const q = (CHANNEL_BAR_SEARCH || '').trim().toLowerCase();
      const visibleGroups = platGroups
        .filter(g => !ACTIVE_PLATFORM_GROUP || g.plat === ACTIVE_PLATFORM_GROUP)
        .map(g => ({
          ...g,
          filteredChannels: q ? g.channels.filter(c => String(c.name || '').toLowerCase().includes(q) || String(c.url || '').toLowerCase().includes(q)) : g.channels,
        }))
        .filter(g => g.filteredChannels.length > 0);

      const maxPerRow = 6;
      const rowsHtml = (!CHANNEL_BAR_COLLAPSED && activeChannels.length > 0) ? `
        <div class="ch-matrix-rows">
          ${visibleGroups.map(g => {
            const expKey = `${shop.id}:${g.plat}`;
            const isExpanded = EXPANDED_PLAT_ROWS.has(expKey) || !!q || ACTIVE_PLATFORM_GROUP === g.plat;
            const shownList = isExpanded ? g.filteredChannels : g.filteredChannels.slice(0, maxPerRow);
            const hiddenCnt = Math.max(0, g.filteredChannels.length - shownList.length);
            return `
              <div class="ch-plat-group-row">
                <span class="ch-plat-row-label pill ${g.plat}" title="Bấm để lọc toàn bộ bài ${esc(g.meta.label)} (${g.postCnt} bài)" onclick="selectProfilePlatformGroup('${esc(g.plat)}')">
                  <span>${g.meta.ico} ${g.meta.short}</span>
                  <span style="opacity:.8;">${g.channels.length}</span>
                </span>
                <div class="ch-plat-items">
                  ${shownList.map(ch => {
                    const cnt = _countPostsForChannel(ch, shopPosts, activeChannels);
                    const isAct = ACTIVE_CHANNEL_ID === ch.id;
                    const compactName = _compactChannelName(ch.name, 32);
                    const fullTip = `[${g.meta.label}] ${ch.name} — ${cnt} bài${ch.url ? '\n' + ch.url : ''}`;
                    return `
                      <span class="ch-page-chip ${isAct ? 'active' : ''}" title="${esc(fullTip)}" onclick="selectProfileChannel('${esc(ch.id)}')">
                        <span class="ch-page-name">${esc(compactName)}</span>
                        <span class="ch-page-cnt">${cnt}</span>
                      </span>
                    `;
                  }).join('')}
                  ${hiddenCnt > 0 ? `
                    <button type="button" class="ch-more-chip" onclick="toggleExpandPlatChannels('${esc(g.plat)}')">
                      +${hiddenCnt} kênh khác ▾
                    </button>
                  ` : (g.filteredChannels.length > maxPerRow && !q && ACTIVE_PLATFORM_GROUP !== g.plat ? `
                    <button type="button" class="ch-more-chip" onclick="toggleExpandPlatChannels('${esc(g.plat)}')">
                      Thu gọn ▴
                    </button>
                  ` : '')}
                </div>
              </div>
            `;
          }).join('') || '<div style="font-size:12px;color:var(--text-dim);padding:2px 0;">Không có Page nào khớp từ khóa lọc.</div>'}
        </div>
      ` : '';

      bar.innerHTML = `
        <div class="ch-matrix-head">
          <div class="ch-plat-tabs">
            <span style="font-size:11px;font-weight:700;color:var(--text-dim);text-transform:uppercase;margin-right:2px;">Nền tảng:</span>
            <button type="button" class="ch-plat-tab ${(!ACTIVE_CHANNEL_ID && !ACTIVE_PLATFORM_GROUP) ? 'active' : ''}" onclick="selectProfileChannel('')">
              Tất cả <span style="opacity:.75;">(${activeChannels.length} kênh · ${shopPosts.length} bài)</span>
            </button>
            ${platGroups.map(g => {
              const isPlatAct = ACTIVE_PLATFORM_GROUP === g.plat && !ACTIVE_CHANNEL_ID;
              return `
                <button type="button" class="ch-plat-tab ${isPlatAct ? 'active' : ''}" title="${g.channels.length} kênh ${esc(g.meta.label)} · ${g.postCnt} bài viết" onclick="selectProfilePlatformGroup('${esc(g.plat)}')">
                  <span>${g.meta.ico} ${esc(g.meta.label)}</span>
                  <span style="opacity:.75;">(${g.channels.length}${g.postCnt ? ` · ${g.postCnt} bài` : ''})</span>
                </button>
              `;
            }).join('')}
          </div>
          <div style="display:flex;align-items:center;gap:6px;margin-left:auto;">
            ${activeChannels.length >= 6 && !CHANNEL_BAR_COLLAPSED ? `
              <input id="chBarSearchInput" class="filter-select" style="width:155px;padding:3px 9px;font-size:11.5px;" placeholder="🔍 Tìm tên Page..." value="${esc(CHANNEL_BAR_SEARCH)}" oninput="onChannelBarSearch(this.value)">
            ` : ''}
            ${activeChannels.length > 0 ? `
              <button type="button" class="btn-notion" style="padding:3px 9px;font-size:11.5px;" onclick="toggleCollapseChannelBar()">
                ${CHANNEL_BAR_COLLAPSED ? `Hiện từng Page (${activeChannels.length}) ▾` : 'Ẩn danh sách Page ▴'}
              </button>
            ` : ''}
            <button type="button" class="btn-notion" style="padding:3px 9px;font-size:11.5px;" onclick="switchShopSubTab('brand_voice')">
              <i data-lucide="settings-2" style="width:12px;height:12px;"></i> Quản lý kênh
            </button>
          </div>
        </div>
        ${rowsHtml}
      `;
      refreshIcons();
    }

    // -----------------------------------------------------------------
    // TIER 1: PROJECT CATALOGUE + STAFF OWNERSHIP + ANTI QUICK CONTROL
    // -----------------------------------------------------------------
    let HOME_PAGE_SEARCH = '';
    let CATALOGUE_STAFF_FILTER = '';
    const SELECTED_POST_IDS = new Set();

    function _resolveProfileOwners(pr) {
      const users = STATE.users || [];
      const uMap = Object.fromEntries(users.map(u => [u.id, u]));
      const explicitIds = Array.isArray(pr.owner_user_ids) ? pr.owner_user_ids : [];
      return explicitIds.map(uid => uMap[uid]).filter(Boolean);
    }

    function _formatPostRef(p, prof) {
      if (p && p.ref_code) return `#${p.ref_code}`;
      const pfx = (prof && prof.code_prefix) ? prof.code_prefix : 'POST';
      return `#${pfx}`;
    }

    function _formatProjRef(prof) {
      const pfx = (prof && prof.code_prefix) ? prof.code_prefix : String(prof?.id || 'PRJ').slice(0, 3).toUpperCase();
      return `#${pfx}`;
    }

    window.copyRefCode = async (textToCopy, toastLabel = '', ev = null) => {
      if (ev) ev.stopPropagation();
      if (!textToCopy) return;
      try {
        await navigator.clipboard.writeText(textToCopy);
        toast(`📋 Đã copy số hiệu: ${toastLabel || textToCopy}`);
      } catch (_) {
        toast(`Số hiệu: ${textToCopy}`);
      }
    };

    function renderProjectTopNavBar(shop, shopPosts) {
      const bar = $('projectTopNavBar');
      if (!bar || !shop) return;
      const isMgr = CURRENT_USER && ['admin', 'manager'].includes(CURRENT_USER.role);
      const owners = _resolveProfileOwners(shop);
      const projRef = _formatProjRef(shop);
      const ownerChipsHtml = owners.length
        ? owners.map(u => {
            const initChr = String(u.display_name || u.username || 'U').trim().charAt(0).toUpperCase();
            return `<span class="cmd-owner-pill" title="@${esc(u.username || u.id)}"><span class="cmd-owner-ava">${esc(initChr)}</span><span>${esc(u.display_name)}</span>${u.username ? `<span class="cmd-owner-handle">@${esc(u.username)}</span>` : ''}</span>`;
          }).join('')
        : `<span class="cmd-owner-pill unassigned"><i data-lucide="alert-circle" style="width:11.5px;height:11.5px;"></i><span>Chưa gán phụ trách</span></span>`;

      bar.style.display = 'flex';
      bar.innerHTML = `
        <div class="cmd-bar-cluster">
          <button type="button" class="cmd-back-pill" onclick="selectWorkspaceView('home')">
            <i data-lucide="arrow-left" style="width:13px;height:13px;"></i>
            <span>Về Catalogue Dự án</span>
          </button>
          <span class="bar-v-sep"></span>
          <div class="cmd-meta-pod">
            <button type="button" class="cmd-code-chip" title="Bấm để copy Mã dự án dùng gọi với Anti" onclick="copyRefCode('${esc(projRef)}', '${esc(projRef)}', event)">
              <span class="cmd-code-dot"></span>
              <span>Mã: <b>${esc(projRef)}</b></span>
              <i data-lucide="copy" style="width:10.5px;height:10.5px;opacity:0.75;"></i>
            </button>
            <span class="pod-dot-sep"></span>
            <span class="cmd-pod-label">Đảm nhiệm</span>
            ${ownerChipsHtml}
            ${isMgr ? `<button type="button" class="cmd-pod-action" onclick="openAssignOwnersModal('${esc(shop.id)}', event)"><i data-lucide="pen-line" style="width:11.5px;height:11.5px;"></i><span>Phân công</span></button>` : ''}
          </div>
        </div>
        <div class="cmd-bar-cluster">
          ${isMgr ? `<div class="cmd-action-pod">
            <button type="button" class="cmd-pod-btn" onclick="switchShopSubTab('brand_voice')" title="Cấu hình kênh &amp; giọng văn (Brand Voice)">
              <i data-lucide="sliders-horizontal" style="width:12.5px;height:12.5px;color:#7cc4ff;"></i>
              <span>Cài đặt Kênh &amp; Voice</span>
            </button>
            <span class="pod-dot-sep"></span>
            <button type="button" class="cmd-pod-btn danger" onclick="deleteShopProfile('${esc(shop.id)}', event)">
              <i data-lucide="trash-2" style="width:12px;height:12px;"></i>
              <span>Bỏ dự án</span>
            </button>
          </div>` : ''}
        </div>
      `;
      refreshIcons();
    }

    const OV_FILTER = { profileId: '', platform: '', channelId: '', days: 14 };

    window.setOvFilter = (key, val) => {
      OV_FILTER[key] = key === 'days' ? Number(val || 14) : String(val || '');
      if (key === 'profileId') OV_FILTER.channelId = '';
      if (key === 'platform') OV_FILTER.channelId = '';
      renderWorkspaceAnalyticsOverview();
    };

    window.syncAllFbInsightsFromOverview = async () => {
      try {
        toast('🔄 Đang kéo Followers & Reach mới nhất từ Meta Graph API...');
        const pid = OV_FILTER.profileId || ((STATE.profiles || [])[0] || {}).id || '';
        if (pid) await req(`/api/fb/insights/sync/${encodeURIComponent(pid)}`, { method: 'POST', body: '{}' });
        await loadData();
        renderWorkspaceAnalyticsOverview();
        toast('✅ Đã cập nhật chỉ số Facebook!');
      } catch (e) { toast(e.message, 'error'); }
    };

    function _buildMetaAreaChartSvg(series, seriesDefs, chartId) {
      const W = 560, H = 190, PAD_L = 44, PAD_R = 14, PAD_T = 16, PAD_B = 28;
      const plotW = W - PAD_L - PAD_R;
      const plotH = H - PAD_T - PAD_B;
      if (!series.length) {
        return `<div style="height:190px;display:flex;align-items:center;justify-content:center;color:var(--text-dim);font-size:12px;">Chưa đủ dữ liệu theo ngày để vẽ biểu đồ.</div>`;
      }
      const allVals = [];
      series.forEach(pt => seriesDefs.forEach(sd => allVals.push(Number(pt[sd.key] || 0))));
      const rawMax = Math.max(1, ...allVals);
      const maxVal = Math.ceil(rawMax * 1.15);
      const xOf = idx => PAD_L + (series.length === 1 ? plotW / 2 : (idx / (series.length - 1)) * plotW);
      const yOf = val => PAD_T + plotH - (Math.max(0, Number(val || 0)) / maxVal) * plotH;

      const gridLines = [0, 0.25, 0.5, 0.75, 1].map(t => {
        const y = (PAD_T + plotH * (1 - t)).toFixed(1);
        const lbl = _fmtMetricNum(Math.round(maxVal * t));
        return `<line x1="${PAD_L}" y1="${y}" x2="${W - PAD_R}" y2="${y}" stroke="rgba(255,255,255,0.06)" stroke-dasharray="3 3"/><text x="${PAD_L - 6}" y="${Number(y) + 3}" fill="#64748b" font-size="9.5" text-anchor="end">${lbl}</text>`;
      }).join('');

      const xLabels = series.map((pt, i) => {
        const step = Math.max(1, Math.ceil(series.length / 6));
        if (i % step !== 0 && i !== series.length - 1) return '';
        return `<text x="${xOf(i).toFixed(1)}" y="${H - 7}" fill="#64748b" font-size="9.5" text-anchor="middle">${esc((pt.date || '').slice(5))}</text>`;
      }).join('');

      const pathsHtml = seriesDefs.map((sd, si) => {
        const pts = series.map((pt, i) => ({ x: xOf(i), y: yOf(pt[sd.key]), v: Number(pt[sd.key] || 0), d: pt.date }));
        let dLine = '';
        pts.forEach((p, i) => {
          if (i === 0) dLine = `M${p.x.toFixed(1)},${p.y.toFixed(1)}`;
          else {
            const prev = pts[i - 1];
            const cx = ((prev.x + p.x) / 2).toFixed(1);
            dLine += ` C${cx},${prev.y.toFixed(1)} ${cx},${p.y.toFixed(1)} ${p.x.toFixed(1)},${p.y.toFixed(1)}`;
          }
        });
        const dArea = `${dLine} L${pts[pts.length - 1].x.toFixed(1)},${(PAD_T + plotH).toFixed(1)} L${pts[0].x.toFixed(1)},${(PAD_T + plotH).toFixed(1)} Z`;
        const gradId = `${chartId}_g_${si}`;
        const dots = pts.map(p => `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="3" fill="${sd.color}" stroke="#0d0f16" stroke-width="1.5"><title>${esc(p.d)} · ${esc(sd.label)}: ${_fmtMetricNum(p.v)}</title></circle>`).join('');
        return `
          <defs>
            <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="${sd.color}" stop-opacity="0.32"/>
              <stop offset="100%" stop-color="${sd.color}" stop-opacity="0.01"/>
            </linearGradient>
          </defs>
          <path d="${dArea}" fill="url(#${gradId})"/>
          <path d="${dLine}" fill="none" stroke="${sd.color}" stroke-width="2.2" stroke-linecap="round"/>
          ${dots}
        `;
      }).join('');

      return `
        <svg viewBox="0 0 ${W} ${H}" style="width:100%;height:190px;display:block;overflow:visible;">
          ${gridLines}
          ${xLabels}
          ${pathsHtml}
        </svg>
      `;
    }

    function renderWorkspaceAnalyticsOverview() {
      const mount = $('dbViewMount');
      if (!mount) return;
      const profiles = STATE.profiles || [];
      const allPosts = STATE.all_posts || STATE.posts || [];
      const allMetrics = (STATE.channel_metrics && Array.isArray(STATE.channel_metrics.channels))
        ? STATE.channel_metrics.channels : [];
      const pMap = Object.fromEntries(profiles.map(p => [p.id, p]));
      const todayStr = getLocalDateStr();

      // 1. 3-Tier Filter: Project -> Platform -> Page
      const profMetrics = OV_FILTER.profileId
        ? allMetrics.filter(m => m.profile_id === OV_FILTER.profileId)
        : allMetrics;
      const platMetrics = OV_FILTER.platform
        ? profMetrics.filter(m => m.platform === OV_FILTER.platform)
        : profMetrics;
      const scopedMetrics = OV_FILTER.channelId
        ? platMetrics.filter(m => m.channel_id === OV_FILTER.channelId)
        : platMetrics;

      const scopedPosts = allPosts.filter(p => {
        if (OV_FILTER.profileId && p.profile_id !== OV_FILTER.profileId) return false;
        if (OV_FILTER.platform && p.platform !== OV_FILTER.platform) return false;
        if (OV_FILTER.channelId && p.channel_id !== OV_FILTER.channelId) return false;
        return true;
      });

      const totalFollowers = scopedMetrics.reduce((s, c) => s + Number(c.followers || 0), 0);
      const folDelta7d = scopedMetrics.reduce((s, c) => s + Number((c.delta_7d || {}).followers || 0), 0);
      const totalViews = scopedMetrics.reduce((s, c) => s + Number(c.views || 0), 0);
      const totalLikes = scopedMetrics.reduce((s, c) => s + Number(c.likes || 0), 0);
      const postedScoped = scopedPosts.filter(p => p.status === 'posted');

      // 2. Build Daily Time-Series (N days)
      const nDays = OV_FILTER.days || 14;
      const dateList = [];
      for (let i = nDays - 1; i >= 0; i--) {
        const d = new Date();
        d.setDate(d.getDate() - i);
        dateList.push(d.toISOString().slice(0, 10));
      }
      const dailyMap = Object.fromEntries(dateList.map(d => [d, { date: d, followers: 0, views: 0, likes: 0, posts: 0, engagement: 0 }]));
      scopedMetrics.forEach(ch => {
        const histMap = Object.fromEntries((ch.history || []).map(h => [h.date, h]));
        let lastF = 0, lastV = 0, lastL = 0;
        dateList.forEach(d => {
          if (histMap[d]) {
            lastF = Number(histMap[d].followers || 0);
            lastV = Number(histMap[d].views || 0);
            lastL = Number(histMap[d].likes || 0);
          }
          dailyMap[d].followers += lastF;
          dailyMap[d].views += lastV;
          dailyMap[d].likes += lastL;
        });
      });
      postedScoped.forEach(p => {
        const d = p.scheduled_date || (p.updated_at || '').slice(0, 10);
        if (dailyMap[d]) {
          dailyMap[d].posts += 1;
          dailyMap[d].engagement += Number(p.metrics_likes || 0) + Number(p.metrics_replies || 0) + Number(p.metrics_reposts || 0);
          if (Number(p.metrics_views || 0) > 0 && dailyMap[d].views === 0) {
            dailyMap[d].views += Number(p.metrics_views || 0);
          }
        }
      });
      const chartSeries = dateList.map(d => dailyMap[d]);

      // 3. Per-Page Winning / Recommended Posts ("Bài tốt ăn đề xuất")
      const pageAvgMap = {};
      const chNameMap = {};
      allMetrics.forEach(c => { chNameMap[c.channel_id] = c.channel_name || c.name || c.channel_id; });
      profiles.forEach(pr => (pr.channels || []).forEach(c => { if (!chNameMap[c.id]) chNameMap[c.id] = c.name; }));

      const scoredPosts = postedScoped.map(p => {
        const views = Number(p.metrics_views || 0);
        const likes = Number(p.metrics_likes || 0);
        const replies = Number(p.metrics_replies || 0);
        const reposts = Number(p.metrics_reposts || 0);
        const score = views + likes * 3 + replies * 12 + reposts * 10;
        const key = p.channel_id || `${p.profile_id}_${p.platform}`;
        if (!pageAvgMap[key]) pageAvgMap[key] = { sumScore: 0, cnt: 0 };
        pageAvgMap[key].sumScore += score;
        pageAvgMap[key].cnt += 1;
        return { ...p, _score: score, _views: views, _likes: likes, _replies: replies, _reposts: reposts, _chKey: key };
      });

      const winners = scoredPosts
        .map(p => {
          const avgObj = pageAvgMap[p._chKey] || { sumScore: 0, cnt: 1 };
          const avg = avgObj.cnt > 0 ? (avgObj.sumScore / avgObj.cnt) : 0;
          const mult = avg > 0 ? (p._score / avg) : (p._score > 0 ? 1.5 : 0);
          return { ...p, _mult: mult, _avg: avg };
        })
        .sort((a, b) => b._score - a._score)
        .slice(0, 8);

      // Pillar takeaway per current scope
      const pillarStats = {};
      scoredPosts.forEach(p => {
        const pl = p.pillar || 'knowledge';
        if (!pillarStats[pl]) pillarStats[pl] = { cnt: 0, score: 0 };
        pillarStats[pl].cnt += 1;
        pillarStats[pl].score += p._score;
      });
      const bestPillar = Object.entries(pillarStats).sort((a, b) => (b[1].score / b[1].cnt) - (a[1].score / a[1].cnt))[0];
      const PILLAR_VI = { knowledge: 'Kiến thức / Chuyên môn', before_after: 'Case Study / Kết quả', promo: 'Ưu đãi / Chốt đơn', lifestyle: 'Đời thường / Góc nhìn' };

      const HEALTH_BADGE = {
        growing: `<span class="pill" style="background:rgba(16,185,129,0.16);color:#6ee7b7;font-size:10.5px;">🟢 Đang tăng</span>`,
        steady: `<span class="pill" style="background:rgba(59,130,246,0.16);color:#93c5fd;font-size:10.5px;">🔵 Ổn định</span>`,
        under_posting: `<span class="pill" style="background:rgba(245,158,11,0.16);color:#fcd34d;font-size:10.5px;">🟠 Chậm đăng</span>`,
        no_data: `<span class="pill" style="font-size:10.5px;color:var(--text-dim);">⚪ Chưa có số</span>`,
      };

      mount.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:14px;">
          <!-- 3-TIER FILTER BAR -->
          <div class="home-panel" style="padding:10px 14px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
            <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
              <select class="filter-select" style="padding:5px 9px;font-size:12px;" onchange="setOvFilter('profileId', this.value)">
                <option value="">Tất cả Dự án (${profiles.length})</option>
                ${profiles.map(pr => `<option value="${esc(pr.id)}" ${OV_FILTER.profileId === pr.id ? 'selected' : ''}>📁 ${esc(pr.name)}</option>`).join('')}
              </select>
              <select class="filter-select" style="padding:5px 9px;font-size:12px;" onchange="setOvFilter('platform', this.value)">
                <option value="">Mọi Nền tảng</option>
                <option value="fb" ${OV_FILTER.platform === 'fb' ? 'selected' : ''}>📘 Facebook</option>
                <option value="threads" ${OV_FILTER.platform === 'threads' ? 'selected' : ''}>🧵 Threads</option>
                <option value="tiktok" ${OV_FILTER.platform === 'tiktok' ? 'selected' : ''}>🎬 TikTok</option>
              </select>
              <select class="filter-select" style="padding:5px 9px;font-size:12px;max-width:260px;" onchange="setOvFilter('channelId', this.value)">
                <option value="">Tất cả Page / Kênh (${platMetrics.length})</option>
                ${platMetrics.map(c => `<option value="${esc(c.channel_id)}" ${OV_FILTER.channelId === c.channel_id ? 'selected' : ''}>${esc(c.channel_name || c.name)}</option>`).join('')}
              </select>
              <select class="filter-select" style="padding:5px 9px;font-size:12px;" onchange="setOvFilter('days', this.value)">
                <option value="7" ${nDays === 7 ? 'selected' : ''}>7 ngày</option>
                <option value="14" ${nDays === 14 ? 'selected' : ''}>14 ngày</option>
                <option value="30" ${nDays === 30 ? 'selected' : ''}>30 ngày</option>
              </select>
            </div>
            <button type="button" class="btn-notion primary" style="padding:5px 11px;font-size:12px;" onclick="syncAllFbInsightsFromOverview()">🔄 Đồng bộ số liệu FB</button>
          </div>

          <!-- KPI CARDS -->
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:10px;">
            <div class="home-kpi-card">
              <div class="home-kpi-label">👥 Tổng Followers</div>
              <div class="home-kpi-value" style="color:#60a5fa;">${_fmtMetricNum(totalFollowers)}</div>
              <div style="font-size:11px;color:${folDelta7d >= 0 ? '#6ee7b7' : '#fca5a5'};">${folDelta7d >= 0 ? '+' : ''}${_fmtMetricNum(folDelta7d)} (7 ngày)</div>
            </div>
            <div class="home-kpi-card">
              <div class="home-kpi-label">👀 Lượt Tiếp Cận / Views</div>
              <div class="home-kpi-value" style="color:#c4b5fd;">${_fmtMetricNum(totalViews)}</div>
              <div style="font-size:11px;color:var(--text-dim);">${scopedMetrics.length} kênh đang theo dõi</div>
            </div>
            <div class="home-kpi-card">
              <div class="home-kpi-label">❤️ Tổng Tương Tác</div>
              <div class="home-kpi-value" style="color:#f472b6;">${_fmtMetricNum(totalLikes)}</div>
              <div style="font-size:11px;color:var(--text-dim);">Likes / Reactions tích lũy</div>
            </div>
            <div class="home-kpi-card">
              <div class="home-kpi-label">🚀 Đã Lên Sóng</div>
              <div class="home-kpi-value" style="color:#6ee7b7;">${postedScoped.length} bài</div>
              <div style="font-size:11px;color:var(--text-dim);">Tổng ${scopedPosts.length} bài trong bộ lọc</div>
            </div>
          </div>

          <!-- META-STYLE SMOOTH AREA CHARTS -->
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:12px;">
            <div class="brand-voice-card" style="padding:14px 16px;gap:8px;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <strong style="font-size:13.5px;color:var(--text);">📈 Tăng Trưởng Followers (${nDays} ngày)</strong>
                <span style="font-size:11px;color:#60a5fa;">● Followers</span>
              </div>
              ${_buildMetaAreaChartSvg(chartSeries, [{ key: 'followers', label: 'Followers', color: '#3b82f6' }], 'flw')}
            </div>
            <div class="brand-voice-card" style="padding:14px 16px;gap:8px;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <strong style="font-size:13.5px;color:var(--text);">🔥 Tiếp Cận (Views) &amp; Tương Tác Bài (${nDays} ngày)</strong>
                <div style="display:flex;gap:10px;font-size:11px;">
                  <span style="color:#a855f7;">● Views</span>
                  <span style="color:#10b981;">● Tương tác</span>
                </div>
              </div>
              ${_buildMetaAreaChartSvg(chartSeries, [
                { key: 'views', label: 'Views/Reach', color: '#a855f7' },
                { key: 'engagement', label: 'Tương tác', color: '#10b981' },
              ], 'eng')}
            </div>
          </div>

          <!-- WINNING / RECOMMENDED POSTS PER PAGE -->
          <div class="brand-voice-card" style="padding:14px 16px;gap:10px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <div>
                <strong style="font-size:14px;color:var(--text);">🏆 Đúc Kết Bài Tốt &amp; Ăn Đề Xuất Theo Từng Page</strong>
                <div style="font-size:11.5px;color:var(--text-muted);margin-top:2px;">
                  ${bestPillar ? `Tuyến bài thắng nhất hiện tại: <b style="color:#6ee7b7;">${esc(PILLAR_VI[bestPillar[0]] || bestPillar[0])}</b> (${bestPillar[1].cnt} bài)` : 'Chưa đủ dữ liệu tương tác bài viết — bấm Đồng bộ hoặc chờ Auto-Patrol đo.'}
                </div>
              </div>
            </div>
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(310px,1fr));gap:10px;">
              ${winners.map((p, idx) => {
                const isViral = p._mult >= 1.3 && p._score > 0;
                const chTitle = chNameMap[p.channel_id] || (pMap[p.profile_id] || {}).name || p.platform.toUpperCase();
                return `
                  <div onclick="openSidePeek('${esc(p.id)}')" style="padding:11px 13px;border:1px solid ${isViral ? 'rgba(16,185,129,0.4)' : 'var(--border)'};border-radius:10px;background:${isViral ? 'rgba(16,185,129,0.05)' : 'rgba(255,255,255,0.02)'};cursor:pointer;display:flex;flex-direction:column;gap:6px;">
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
                      <div style="display:flex;align-items:center;gap:6px;min-width:0;">
                        <span class="pill ${esc(p.platform)}" style="font-size:10px;">${esc(p.platform.toUpperCase())}</span>
                        <span style="font-size:11.5px;color:var(--text-dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" data-tip="${esc(chTitle)}">${esc(_compactChannelName(chTitle, 30))}</span>
                      </div>
                      ${isViral
                        ? `<span class="pill" style="background:rgba(16,185,129,0.2);color:#6ee7b7;font-size:10.5px;">🔥 Ăn đề xuất (${p._mult.toFixed(1)}x TB)</span>`
                        : `<span class="pill" style="font-size:10.5px;">#${idx + 1} · Điểm ${p._score}</span>`}
                    </div>
                    <strong style="font-size:12.8px;color:var(--text);">${esc(p.ref_code || '')} ${esc(p.title || (p.caption || '').slice(0, 65))}</strong>
                    <div style="display:flex;justify-content:space-between;align-items:center;font-size:11.5px;color:var(--text-muted);">
                      <span>👀 ${p._views} views · ❤️ ${p._likes} · 💬 ${p._replies} rep</span>
                      <span>${esc(p.scheduled_date || '')}</span>
                    </div>
                  </div>
                `;
              }).join('') || `<div style="font-size:12px;color:var(--text-dim);padding:10px;">Chưa có bài đã đăng nào trong bộ lọc hiện tại.</div>`}
            </div>
          </div>

          <!-- PER-PAGE BREAKDOWN TABLE -->
          <div class="brand-voice-card" style="padding:14px 16px;gap:10px;">
            <strong style="font-size:14px;color:var(--text);">📋 Chi Tiết Từng Page / Kênh (${scopedMetrics.length})</strong>
            <div class="notion-table-wrap" style="overflow-x:auto;">
              <table class="notion-table">
                <thead>
                  <tr>
                    <th>Page / Kênh</th>
                    <th>Nền tảng</th>
                    <th style="text-align:right;">Followers</th>
                    <th style="text-align:right;">Tăng 7d</th>
                    <th style="text-align:right;">Views</th>
                    <th style="text-align:center;">Bài 7d</th>
                    <th>Tình trạng</th>
                  </tr>
                </thead>
                <tbody>
                  ${scopedMetrics.map(c => {
                    const d7 = Number((c.delta_7d || {}).followers || 0);
                    return `
                      <tr onclick="setOvFilter('channelId','${esc(c.channel_id)}')" style="cursor:pointer;">
                        <td>
                          <strong style="font-size:12.5px;color:var(--text);" data-tip="${esc(c.channel_name || c.name)}">${esc(c.channel_name || c.name)}</strong>
                          <div style="font-size:11px;color:var(--text-dim);">${esc(c.profile_name || '')}</div>
                        </td>
                        <td><span class="pill ${esc(c.platform)}" style="font-size:10px;">${esc((c.platform || '').toUpperCase())}</span></td>
                        <td style="text-align:right;font-weight:700;color:#60a5fa;">${_fmtMetricNum(c.followers || 0)}</td>
                        <td style="text-align:right;color:${d7 >= 0 ? '#6ee7b7' : '#fca5a5'};">${d7 >= 0 ? '+' : ''}${_fmtMetricNum(d7)}</td>
                        <td style="text-align:right;">${_fmtMetricNum(c.views || 0)}</td>
                        <td style="text-align:center;">${Number(c.posts_7d || 0)}</td>
                        <td>${HEALTH_BADGE[c.health] || HEALTH_BADGE.no_data}</td>
                      </tr>
                    `;
                  }).join('') || `<tr><td colspan="7" style="text-align:center;padding:20px;color:var(--text-dim);">Không có Page nào trong bộ lọc này.</td></tr>`}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      `;
      refreshIcons();
    }

    function renderAntiPlanCommandBar() {
      const bar = $('antiPlanCommandBar');
      if (bar) bar.style.display = 'none';
    }

    window.setCatalogueStaffFilter = uid => {
      CATALOGUE_STAFF_FILTER = uid || '';
      renderHomeOverview(STATE.all_posts || STATE.posts || []);
    };

    window.openAssignOwnersModal = (pid, ev) => {
      if (ev) ev.stopPropagation();
      const prof = (STATE.profiles || []).find(p => p.id === pid);
      if (!prof) return;
      const curSet = new Set(prof.owner_user_ids || []);
      const staffCandidates = (STATE.users || []).filter(u => ['content', 'editor', 'manager', 'admin'].includes(u.role));
      openQuickModal(`👤 Phân Công Nhân Sự Đảm Nhiệm — ${prof.name}`, `
        <div style="font-size:12px;color:var(--text-muted);line-height:1.5;">
          Tick tài khoản Content phụ trách dự án này. Khi nhân sự đăng nhập vào đúng tài khoản của mình, hệ thống tự động lọc đúng dự án và bài viết được giao.
        </div>
        <div style="display:flex;flex-direction:column;gap:7px;max-height:260px;overflow-y:auto;padding:4px 0;">
          ${staffCandidates.map(u => `
            <label style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:8px 10px;background:#151823;border:1px solid var(--border);border-radius:var(--radius-md);cursor:pointer;">
              <span style="display:flex;align-items:center;gap:8px;">
                <input type="checkbox" class="qm-owner-cb" value="${esc(u.id)}" ${curSet.has(u.id) ? 'checked' : ''}>
                <strong style="font-size:12.5px;color:var(--text);">${esc(u.display_name)}</strong>
                ${u.username ? `<span style="font-size:11.5px;color:var(--text-dim);">@${esc(u.username)}</span>` : ''}
              </span>
              <span class="role-badge role-${esc(u.role)}">${esc(u.role)}</span>
            </label>
          `).join('') || '<div style="font-size:12px;color:var(--text-dim);">Chưa có tài khoản nhân sự nào. Vào tab Quản trị để tạo thêm tài khoản Content.</div>'}
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:6px;">
          <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
          <button class="btn-notion primary" onclick="submitAssignOwnersModal('${esc(prof.id)}')">Lưu phân công</button>
        </div>
      `);
    };

    window.submitAssignOwnersModal = async pid => {
      const owner_user_ids = [...document.querySelectorAll('.qm-owner-cb:checked')].map(el => el.value);
      try {
        await req(`/api/profiles/${pid}/owners`, {
          method: 'PATCH',
          body: JSON.stringify({ owner_user_ids }),
        });
        closeQuickModal();
        toast('✅ Đã cập nhật nhân sự phụ trách & đồng bộ quyền truy cập tài khoản!');
        await loadData();
      } catch (e) { toast(e.message); }
    };

    window.jumpToFilteredAll = (plat = '', st = '') => {
      FILTERS = { search: '', platform: plat, pillar: '', status: st };
      if ($('filterSearchInput')) $('filterSearchInput').value = '';
      if ($('filterPlatform')) $('filterPlatform').value = plat;
      if ($('filterPillar')) $('filterPillar').value = '';
      if ($('filterStatus')) $('filterStatus').value = st;
      selectWorkspaceView('all', true);
    };

    // =========================================================================
    // INLINE SCHEDULE EDITING, OVERDUE SAFETY GATE & ANTI RESCHEDULE (v18.3)
    // =========================================================================
    window.getNowLocalSlotStr = () => {
      const now = new Date();
      const yyyy = now.getFullYear();
      const mm = String(now.getMonth() + 1).padStart(2, '0');
      const dd = String(now.getDate()).padStart(2, '0');
      const hh = String(now.getHours()).padStart(2, '0');
      const mi = String(now.getMinutes()).padStart(2, '0');
      return `${yyyy}-${mm}-${dd} ${hh}:${mi}`;
    };

    window.isPostScheduleOverdue = p => {
      if (!p || p.status === 'posted') return false;
      const sd = String(p.scheduled_date || '').trim();
      if (!sd) return true;
      const st = String(p.scheduled_time || '09:00').trim().slice(0, 5) || '09:00';
      return `${sd} ${st}` <= getNowLocalSlotStr();
    };

    window.suggestNextSmartScheduleSlot = (p = null) => {
      const now = new Date();
      const fmtDate = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
      const todayStr = fmtDate(now);
      const tmr = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
      const tmrStr = fmtDate(tmr);
      const curMinutes = now.getHours() * 60 + now.getMinutes();
      if (curMinutes < 11 * 60 + 10) return { date: todayStr, time: '11:30' };
      if (curMinutes < 19 * 60 + 10) return { date: todayStr, time: '19:30' };
      const origT = String(p?.scheduled_time || '').trim().slice(0, 5);
      return { date: tmrStr, time: (origT && origT.length === 5) ? origT : '11:30' };
    };

    window.renderInteractiveScheduleChipHtml = p => {
      if (!p) return '';
      const sd = String(p.scheduled_date || '').trim();
      const st = String(p.scheduled_time || '09:00').trim().slice(0, 5) || '09:00';
      if (p.status === 'posted') {
        return `<span style="display:inline-flex;align-items:center;gap:4px;font-size:11.2px;color:var(--text-muted);font-variant-numeric:tabular-nums;"><i data-lucide="clock" style="width:11.5px;height:11.5px;"></i>${esc(sd || 'Đã đăng')} ${esc(sd ? st : '')}</span>`;
      }
      const isOv = isPostScheduleOverdue(p);
      const leadIco = (!sd || isOv)
        ? `<i data-lucide="alert-triangle" style="width:11.5px;height:11.5px;"></i>`
        : `<i data-lucide="clock" style="width:11.5px;height:11.5px;"></i>`;
      const editIco = `<i data-lucide="pen-line" style="width:10.5px;height:10.5px;opacity:0.75;"></i>`;
      const textHtml = !sd
        ? 'Chưa đặt lịch · Chọn giờ'
        : (isOv ? `Lịch cũ: ${esc(sd)} · ${esc(st)}` : `${esc(sd)} · ${esc(st)}`);
      const tip = isOv
        ? 'Lịch hẹn này đã qua — bấm để đổi ngày giờ đăng mới (hoặc nhờ Anti xếp lịch)'
        : 'Bấm để chỉnh nhanh Ngày & Giờ đăng (hoặc nhờ Anti dời lịch)';
      return `<button type="button" class="sched-inline-chip ${isOv ? 'overdue' : ''}" onclick="openQuickScheduleModal('${esc(p.id)}', false, event)" data-tip="${esc(tip)}">${leadIco}<span>${textHtml}</span>${editIco}</button>`;
    };

    window.applyQuickSchedulePreset = mode => {
      const now = new Date();
      const fmtDate = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
      const dInp = $('qmSchedDate');
      const tInp = $('qmSchedTime');
      if (!dInp || !tInp) return;
      if (mode === 'plus2h') {
        const d2 = new Date(now.getTime() + 2 * 3600 * 1000);
        dInp.value = fmtDate(d2);
        tInp.value = `${String(d2.getHours()).padStart(2, '0')}:${String(Math.floor(d2.getMinutes() / 15) * 15).padStart(2, '0')}`;
      } else if (mode === 'today_1930') {
        dInp.value = fmtDate(now);
        tInp.value = '19:30';
      } else {
        const tmr = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
        dInp.value = fmtDate(tmr);
        tInp.value = mode === 'tmr_0900' ? '09:00' : (mode === 'tmr_1930' ? '19:30' : '11:30');
      }
    };

    window.copyAntiReschedulePrompt = async (postId, ev = null) => {
      if (ev) ev.stopPropagation();
      const p = (STATE.all_posts || STATE.posts || []).find(x => x.id === postId);
      if (!p) return;
      const prof = (STATE.profiles || []).find(x => x.id === p.profile_id);
      const ch = (prof?.channels || []).find(c => c.id === p.channel_id);
      const refTxt = _formatPostRef(p, prof);
      const dVal = $('qmSchedDate')?.value || p.scheduled_date || '';
      const tVal = ($('qmSchedTime')?.value || p.scheduled_time || '11:30').slice(0, 5);
      const cmd = `Dùng tool hub_reschedule_posts dời lịch đăng bài ${refTxt} (${ch ? ch.name : p.platform.toUpperCase()} — "${p.title || 'Bài viết'}") sang ngày ${dVal || 'mai'} lúc ${tVal}`;
      try {
        await navigator.clipboard.writeText(cmd);
        toast(`🤖 Đã copy lệnh dời lịch ${refTxt} — dán vào Anti / GPT là cập nhật ngay!`);
      } catch (_) {
        toast(`Mã bài: ${refTxt}`);
      }
    };

    window.openQuickScheduleModal = (postId, approveIntent = false, ev = null) => {
      if (ev) ev.stopPropagation();
      const p = (STATE.all_posts || STATE.posts || []).find(x => x.id === postId);
      if (!p) return;
      const prof = (STATE.profiles || []).find(x => x.id === p.profile_id);
      const ch = (prof?.channels || []).find(c => c.id === p.channel_id);
      const refTxt = _formatPostRef(p, prof);
      const isOv = isPostScheduleOverdue(p);
      const smart = suggestNextSmartScheduleSlot(p);
      const initDate = (isOv ? smart.date : p.scheduled_date) || smart.date;
      const initTime = (isOv ? smart.time : (p.scheduled_time || '11:30').slice(0, 5)) || '11:30';
      const oldSlotTxt = p.scheduled_date ? `${p.scheduled_date} ${(p.scheduled_time || '09:00').slice(0, 5)}` : 'Chưa đặt ngày';
      const canApp = !CURRENT_USER || ['admin', 'manager', 'content'].includes(CURRENT_USER.role);

      openQuickModal(
        approveIntent ? `⏰ Chọn lịch hẹn mới trước khi Duyệt (${refTxt})` : `📅 Chỉnh lịch đăng bài ${refTxt}`,
        `
          <div style="display:flex;flex-direction:column;gap:12px;">
            <div style="font-size:12.5px;color:#cbd5e1;line-height:1.45;">
              <strong style="color:#f8fafc;">${esc(p.title || (p.caption || '').slice(0, 70) || 'Bài viết')}</strong>
              <div style="font-size:11.5px;color:#94a3b8;margin-top:2px;">Kênh: <strong style="color:#93c5fd;">${esc(ch ? ch.name : p.platform.toUpperCase())}</strong> · Lịch hiện tại: <span style="color:${isOv ? '#fcd34d' : '#cbd5e1'};font-weight:600;">${esc(oldSlotTxt)}</span></div>
            </div>

            ${approveIntent && isOv ? `
              <div style="padding:9px 11px;border-radius:9px;border:1px solid rgba(245,158,11,0.45);background:rgba(245,158,11,0.11);color:#fde68a;font-size:12px;line-height:1.48;">
                ⚠️ <b>Chốt an toàn chống đăng dồn:</b> Lịch hẹn cũ (<b>${esc(oldSlotTxt)}</b>) đã qua. Hãy chọn ngày giờ mới bên dưới để bài nằm chờ đúng lịch (hoặc bấm <i>Đăng bù ngay</i> nếu muốn lên bài lập tức).
              </div>
            ` : ''}

            <div style="display:grid;grid-template-columns:1.2fr 1fr;gap:10px;">
              <div>
                <label style="display:block;font-size:11.2px;font-weight:600;color:#94a3b8;margin-bottom:4px;">📅 NGÀY ĐĂNG</label>
                <input id="qmSchedDate" type="date" class="brand-input" style="width:100%;font-size:13px;font-weight:600;color-scheme:dark;" value="${esc(initDate)}">
              </div>
              <div>
                <label style="display:block;font-size:11.2px;font-weight:600;color:#94a3b8;margin-bottom:4px;">⏰ GIỜ ĐĂNG (VN)</label>
                <input id="qmSchedTime" type="time" class="brand-input" style="width:100%;font-size:13px;font-weight:600;color-scheme:dark;" value="${esc(initTime)}">
              </div>
            </div>

            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              <span style="font-size:11px;color:#64748b;">Chọn nhanh:</span>
              <button type="button" class="fbi-quick-chip" onclick="applyQuickSchedulePreset('plus2h')">Hôm nay +2h</button>
              <button type="button" class="fbi-quick-chip" onclick="applyQuickSchedulePreset('today_1930')">Tối nay 19:30</button>
              <button type="button" class="fbi-quick-chip" onclick="applyQuickSchedulePreset('tmr_0900')">Mai 09:00</button>
              <button type="button" class="fbi-quick-chip" onclick="applyQuickSchedulePreset('tmr_1130')">Mai 11:30</button>
              <button type="button" class="fbi-quick-chip" onclick="applyQuickSchedulePreset('tmr_1930')">Mai 19:30</button>
            </div>

            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding-top:8px;border-top:1px solid rgba(255,255,255,0.07);flex-wrap:wrap;">
              <button type="button" class="btn-notion" style="font-size:11.5px;color:#e9d5ff;border-color:rgba(192,132,252,0.35);" onclick="copyAntiReschedulePrompt('${esc(p.id)}', event)">
                🤖 Copy lệnh nhờ Anti chỉnh
              </button>
              <div style="display:flex;gap:7px;flex-wrap:wrap;">
                ${approveIntent ? `
                  <button type="button" class="btn-notion" style="font-size:11.5px;color:#fcd34d;border-color:rgba(245,158,11,0.4);" onclick="saveQuickScheduleModal('${esc(p.id)}', 'force_overdue_approve')">🚀 Vẫn đăng bù ngay</button>
                  <button type="button" class="btn-notion primary" style="font-size:12px;background:#2563eb;" onclick="saveQuickScheduleModal('${esc(p.id)}', 'save_and_approve')">✅ Đổi lịch mới &amp; Duyệt chờ đăng</button>
                ` : `
                  <button type="button" class="btn-notion" style="font-size:11.8px;" onclick="saveQuickScheduleModal('${esc(p.id)}', 'save_only')">💾 Lưu lịch hẹn</button>
                  ${canApp && p.status !== 'approved' ? `<button type="button" class="btn-notion primary" style="font-size:11.8px;background:#2563eb;" onclick="saveQuickScheduleModal('${esc(p.id)}', 'save_and_approve')">✅ Lưu &amp; Duyệt luôn</button>` : ''}
                `}
              </div>
            </div>
          </div>
        `
      );
    };

    window.saveQuickScheduleModal = async (postId, actionMode = 'save_only') => {
      const p = (STATE.all_posts || STATE.posts || []).find(x => x.id === postId);
      if (!p) return;
      try {
        if (actionMode === 'force_overdue_approve') {
          closeQuickModal();
          if (p.platform === 'fb') {
            await publishFacebookPostSmart(postId, false, null);
          } else {
            await req(`/api/posts/${postId}`, { method: 'PATCH', body: JSON.stringify({ status: 'approved' }) });
            toast('🚀 Đã duyệt cho phép đăng bù ngay!');
            await loadData();
          }
          return;
        }
        const sDate = ($('qmSchedDate')?.value || '').trim();
        const sTime = ($('qmSchedTime')?.value || '11:30').trim().slice(0, 5) || '11:30';
        if (!sDate) return toast('Vui lòng chọn Ngày đăng!');
        if (actionMode === 'save_and_approve' && `${sDate} ${sTime}` <= getNowLocalSlotStr()) {
          return toast('⚠️ Giờ bạn chọn vẫn đang nhỏ hơn giờ hiện tại — hãy chọn giờ lớn hơn hiện tại hoặc bấm "Vẫn đăng bù ngay"!');
        }
        const payload = { scheduled_date: sDate, scheduled_time: sTime };
        if (actionMode === 'save_and_approve') payload.status = 'approved';
        await req(`/api/posts/${postId}`, { method: 'PATCH', body: JSON.stringify(payload) });
        closeQuickModal();
        if (ACTIVE_DOC_ID === postId) {
          if ($('docDate')) $('docDate').value = sDate;
          if ($('docTime')) $('docTime').value = sTime;
          if (actionMode === 'save_and_approve' && $('docStatus')) $('docStatus').value = 'approved';
          renderDocReadonlyInfoBar();
        }
        toast(actionMode === 'save_and_approve'
          ? `✅ Đã hẹn lịch ${sDate} ${sTime} & Duyệt chờ Xeon tự đăng đúng giờ!`
          : `⏰ Đã lưu lịch đăng mới: ${sDate} lúc ${sTime}!`);
        await loadData();
      } catch (e) {
        toast(`❌ ${e.message}`);
      }
    };

    window.openAutoSpreadOverdueModal = (profileId, channelId = '', platform = 'fb', ev = null) => {
      if (ev) ev.stopPropagation();
      const prof = (STATE.profiles || []).find(x => x.id === profileId);
      const ch = (prof?.channels || []).find(c => c.id === channelId);
      const overdueList = (STATE.all_posts || STATE.posts || []).filter(p =>
        p.profile_id === profileId &&
        (!channelId || p.channel_id === channelId) &&
        (!platform || p.platform === platform) &&
        p.status !== 'posted' &&
        isPostScheduleOverdue(p)
      );
      const now = new Date();
      const tmr = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
      const tmrStr = `${tmr.getFullYear()}-${String(tmr.getMonth() + 1).padStart(2, '0')}-${String(tmr.getDate()).padStart(2, '0')}`;
      const refsPreview = overdueList.slice(0, 8).map(p => _formatPostRef(p, prof)).join(', ');

      openQuickModal(
        `📅 Tự rải đều lịch ${overdueList.length} bài quá hạn`,
        `
          <div style="display:flex;flex-direction:column;gap:12px;">
            <div style="font-size:12.5px;color:#cbd5e1;line-height:1.5;">
              Đang có <strong style="color:#fde68a;">${overdueList.length} bài chưa đăng</strong> mang lịch cũ đã qua${ch ? ` trên <b>${esc(ch.name)}</b>` : ''}${refsPreview ? ` (${esc(refsPreview)}${overdueList.length > 8 ? '…' : ''})` : ''}.
              Hệ thống sẽ tự chia đều vào các khung giờ trống mỗi ngày (không đè lên bài đã có lịch).
            </div>
            <div style="display:grid;grid-template-columns:1fr 1.2fr;gap:10px;">
              <div>
                <label style="display:block;font-size:11.2px;font-weight:600;color:#94a3b8;margin-bottom:4px;">📅 BẮT ĐẦU RẢI TỪ NGÀY</label>
                <input id="qmSpreadStartDate" type="date" class="brand-input" style="width:100%;color-scheme:dark;" value="${esc(tmrStr)}">
              </div>
              <div>
                <label style="display:block;font-size:11.2px;font-weight:600;color:#94a3b8;margin-bottom:4px;">⏰ KHUNG GIỜ MỖI NGÀY (CÁCH BỞI DẤU PHẨY)</label>
                <input id="qmSpreadSlots" class="brand-input" style="width:100%;" value="11:30, 19:30" placeholder="09:00, 11:30, 19:30">
              </div>
            </div>
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding-top:8px;border-top:1px solid rgba(255,255,255,0.07);flex-wrap:wrap;">
              <button type="button" class="btn-notion" style="font-size:11.5px;color:#e9d5ff;border-color:rgba(192,132,252,0.35);" onclick="navigator.clipboard.writeText('Dùng hub_reschedule_posts(profile_id=\\'${esc(profileId)}\\', channel_id=\\'${esc(channelId)}\\', platform=\\'${esc(platform)}\\', only_overdue=True, start_date=\\'' + (document.getElementById('qmSpreadStartDate')?.value || '${esc(tmrStr)}') + '\\') để rải đều lịch các bài quá hạn giúp tôi'); toast('🤖 Đã copy lệnh nhờ Anti rải lịch cả lô!')">🤖 Copy lệnh cho Anti làm</button>
              <div style="display:flex;gap:7px;">
                <button type="button" class="btn-notion" onclick="closeQuickModal()">Đóng</button>
                <button type="button" class="btn-notion primary" style="background:#2563eb;" onclick="confirmAutoSpreadOverdue('${esc(profileId)}', '${esc(channelId)}', '${esc(platform)}')">📅 Tự rải lịch ngay</button>
              </div>
            </div>
          </div>
        `
      );
    };

    window.confirmAutoSpreadOverdue = async (profileId, channelId = '', platform = 'fb') => {
      const startDate = ($('qmSpreadStartDate')?.value || '').trim();
      const rawSlots = ($('qmSpreadSlots')?.value || '11:30, 19:30').split(',').map(s => s.trim()).filter(Boolean);
      try {
        const res = await req('/api/posts/reschedule', {
          method: 'POST',
          body: JSON.stringify({
            profile_id: profileId,
            channel_id: channelId,
            platform,
            only_overdue: true,
            start_date: startDate,
            time_slots: rawSlots,
            also_approve: false,
          }),
        });
        closeQuickModal();
        toast(`📅 Đã tự rải lịch sạch đẹp cho ${res.updated_count || 0} bài sang các khung giờ mới!`);
        await loadData();
      } catch (e) {
        toast(`❌ ${e.message}`);
      }
    };

    window.quickApproveFromHome = async (postId, ev) => {
      if (ev) ev.stopPropagation();
      const p = (STATE.all_posts || STATE.posts || []).find(x => x.id === postId);
      if (p && isPostScheduleOverdue(p)) {
        openQuickScheduleModal(postId, true, null);
        return;
      }
      try {
        await req(`/api/posts/${postId}`, { method: 'PATCH', body: JSON.stringify({ status: 'approved' }) });
        toast(`✅ Đã duyệt — Xeon sẽ tự đăng đúng lịch ${p?.scheduled_date || ''} ${(p?.scheduled_time || '09:00').slice(0, 5)}!`);
        await loadData();
      } catch (e) { toast(e.message); }
    };

    window.createNewPostForShop = (pid, plat = 'fb', channelId = '') => {
      openMetaComposerModal(pid, plat, channelId, 'post');
    };

    window.createMissingChannelDrafts = async () => {
      const todayStr = getLocalDateStr();
      const all = STATE.all_posts || STATE.posts || [];
      const todayPosts = all.filter(p => p.scheduled_date === todayStr);
      const items = [];
      let slotIdx = 0;
      (STATE.profiles || []).forEach(pr => {
        const chs = (pr.channels || []).filter(c => c.active !== false);
        const pToday = todayPosts.filter(p => p.profile_id === pr.id);
        chs.forEach(ch => {
          const covered = pToday.some(p => p.channel_id === ch.id || (!p.channel_id && p.platform === ch.platform));
          if (!covered) {
            const mins = 9 * 60 + (slotIdx * 15) % (12 * 60);
            const hh = String(Math.floor(mins / 60)).padStart(2, '0');
            const mm = String(mins % 60).padStart(2, '0');
            items.push({
              profile_id: pr.id,
              platform: ch.platform,
              channel_id: ch.id,
              title: `[Cần viết hôm nay] ${pr.name} · ${ch.name}`,
              caption: '',
              pillar: 'knowledge',
              scheduled_date: todayStr,
              scheduled_time: `${hh}:${mm}`,
              status: 'draft',
              owner_agent: 'human',
              next_actor: 'gpt',
              handoff_note: 'Tạo khung trống từ Trang Chủ để Agent viết bù cho kênh thiếu hôm nay',
            });
            slotIdx++;
          }
        });
      });
      if (!items.length) return toast('✅ Toàn bộ các kênh đã có lịch hôm nay!');
      try {
        const res = await req('/api/posts/batch', { method: 'POST', body: JSON.stringify({ items }) });
        toast(`⚡ Đã tạo sẵn ${res.created_count || items.length} khung bài cho các kênh thiếu (để Anti/GPT viết thẳng vào Kế hoạch)!`);
        await loadData();
      } catch (e) { toast(e.message); }
    };

    function _getNext7DaysEnd(todayStr) {
      const d = new Date(todayStr + 'T00:00:00');
      d.setDate(d.getDate() + 7);
      const y = d.getFullYear();
      const m = String(d.getMonth() + 1).padStart(2, '0');
      const day = String(d.getDate()).padStart(2, '0');
      return `${y}-${m}-${day}`;
    }

    function renderHomeOverview(all) {
      const mount = $('dbViewMount');
      const profiles = STATE.profiles || [];
      const devices = STATE.devices || [];
      const users = STATE.users || [];
      const todayStr = getLocalDateStr();
      const next7Str = _getNext7DaysEnd(todayStr);
      const isMgr = CURRENT_USER && ['admin', 'manager'].includes(CURRENT_USER.role);
      const PLAT_SHORT = { fb: 'FB', ig: 'IG', threads: 'TH', tiktok: 'TT', web: 'WEB' };

      const warnDevices = devices.filter(d => d.auth_state === 'login_required' || d.auth_state === 'checkpoint');
      const warnBannerHtml = warnDevices.length ? `
        <div class="ov-crit-banner">
          <div>
            <b>🚨 Cảnh báo Nick Chrome:</b> Có <b>${warnDevices.length}</b> Chrome Profile báo <b>out nick / checkpoint</b> (${warnDevices.map(d => `${esc(d.machine_label || d.device_id)}: ${esc(d.auth_state)}`).join(', ')}).
          </div>
          <button class="btn-notion" style="padding:4px 10px;font-size:11.5px;border-color:rgba(248,113,113,0.5);" onclick="switchHubPillar('fleet')">Kiểm tra Đội máy ↗</button>
        </div>
      ` : '';

      // Compute per-project metrics
      let totalMissingToday = 0;
      let totalActiveChAll = 0;
      const projectCardsData = profiles.map(pr => {
        const owners = _resolveProfileOwners(pr);
        const ownerIds = owners.map(u => u.id);
        const pPosts = all.filter(p => p.profile_id === pr.id);
        const pToday = pPosts.filter(p => p.scheduled_date === todayStr);
        const pNext7 = pPosts.filter(p => p.scheduled_date && p.scheduled_date >= todayStr && p.scheduled_date <= next7Str);
        const pOverdue = pPosts.filter(p => p.scheduled_date && p.scheduled_date < todayStr && p.status !== 'posted');
        const pReview = pPosts.filter(p => p.status === 'review');
        const pAnti = pPosts.filter(p => p.next_actor === 'anti');
        const chs = (pr.channels || []).filter(c => c.active !== false);
        totalActiveChAll += chs.length;

        let coveredCnt = 0;
        const chCov = chs.map(ch => {
          const cnt = _countPostsForChannel(ch, pToday, chs);
          if (cnt > 0) coveredCnt++;
          else totalMissingToday++;
          return { ch, cnt };
        });

        const pDevs = devices.filter(d => d.profile_id === pr.id);
        const hasWarn = pDevs.some(d => d.auth_state === 'login_required' || d.auth_state === 'checkpoint');
        const onlineDevs = pDevs.filter(d => d.is_online);
        const pUnread = pDevs.reduce((s, d) => s + Number((d.telemetry_summary || {}).total_unread || 0), 0);
        return {
          pr, owners, ownerIds, pPosts, pToday, pNext7, pOverdue, pReview, pAnti,
          chs, chCov, coveredCnt, missingCnt: Math.max(0, chs.length - coveredCnt),
          hasWarn, onlineDevs, pUnread,
        };
      });

      const antiTotal = all.filter(p => p.next_actor === 'anti').length;
      const reviewTotal = all.filter(p => p.status === 'review').length;
      const readyTotal = all.filter(p => p.status === 'approved' || p.status === 'filled').length;
      const overdueTotal = all.filter(p => p.scheduled_date && p.scheduled_date < todayStr && p.status !== 'posted').length;

      // Admin/Manager Staff Filter Pills vs Content Staff Personal Focus Bar
      const contentStaffList = users.filter(u =>
        ['content', 'editor'].includes(u.role) ||
        projectCardsData.some(m => m.ownerIds.includes(u.id)) ||
        CATALOGUE_STAFF_FILTER === u.id
      );
      const unassignedCnt = projectCardsData.filter(m => m.ownerIds.length === 0).length;

      const staffBarHtml = isMgr ? `
        <div class="cat-staff-bar">
          <div class="cat-staff-pills">
            <span style="font-size:10.5px;font-weight:700;color:var(--text-dim);text-transform:uppercase;letter-spacing:0.04em;margin-right:2px;">Phân công:</span>
            <button type="button" class="cat-staff-pill ${!CATALOGUE_STAFF_FILTER ? 'active' : ''}" onclick="setCatalogueStaffFilter('')">
              Tất cả <b>(${profiles.length})</b>
            </button>
            ${contentStaffList.map(u => {
              const uProjCnt = projectCardsData.filter(m => m.ownerIds.includes(u.id)).length;
              return `
                <button type="button" class="cat-staff-pill ${CATALOGUE_STAFF_FILTER === u.id ? 'active' : ''}" onclick="setCatalogueStaffFilter('${esc(u.id)}')">
                  <i data-lucide="user" style="width:12px;height:12px;"></i> ${esc(u.display_name)}${u.username ? ` <span style="opacity:.65;">@${esc(u.username)}</span>` : ''} <b>(${uProjCnt})</b>
                </button>
              `;
            }).join('')}
            <button type="button" class="cat-staff-pill ${CATALOGUE_STAFF_FILTER === '__unassigned__' ? 'active' : ''}" onclick="setCatalogueStaffFilter('__unassigned__')">
              <i data-lucide="alert-circle" style="width:12px;height:12px;"></i> Chưa gán <b>(${unassignedCnt})</b>
            </button>
          </div>
          <div class="cat-staff-actions">
            <input class="filter-select" style="width:168px;height:30px;padding:0 10px;font-size:12px;" placeholder="Tìm dự án..." value="${esc(HOME_PAGE_SEARCH)}" oninput="HOME_PAGE_SEARCH=this.value;renderHomeOverview(STATE.all_posts||STATE.posts||[])">
            <button type="button" class="btn-notion" style="height:30px;padding:0 10px;font-size:12px;" onclick="selectWorkspaceView('routing_hub')" title="Quản lý 1 Token tổng Meta BM cho nhiều dự án &amp; Quét loạt Chrome Profile để AI tự định tuyến kênh">
              <i data-lucide="git-fork" style="width:13px;height:13px;"></i> Định tuyến AI &amp; Kho BM${Number((STATE.asset_pool_summary || {}).unassigned || 0) > 0 ? ` <span class="mod-live-badge" style="margin-left:3px;">${STATE.asset_pool_summary.unassigned}</span>` : ''}
            </button>
            <button type="button" class="btn-notion primary" style="height:30px;padding:0 12px;font-size:12px;" onclick="promptAddShop()">
              <i data-lucide="plus" style="width:13.5px;height:13.5px;"></i> Tạo Dự án mới
            </button>
          </div>
        </div>
      ` : `
        <div class="cat-staff-bar">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:12.5px;">
            <i data-lucide="user-check" style="width:14px;height:14px;color:#0a84ff;"></i>
            <span>Không gian làm việc của <b>${esc(CURRENT_USER?.display_name || '')}</b> (${profiles.length} dự án đảm nhiệm)</span>
          </div>
          <div class="cat-staff-actions">
            <input class="filter-select" style="width:185px;height:30px;padding:0 10px;font-size:12px;" placeholder="Tìm dự án của tôi..." value="${esc(HOME_PAGE_SEARCH)}" oninput="HOME_PAGE_SEARCH=this.value;renderHomeOverview(STATE.all_posts||STATE.posts||[])">
          </div>
        </div>
      `;

      // Apply staff & search filter
      const q = (HOME_PAGE_SEARCH || '').trim().toLowerCase();
      const visibleProjects = projectCardsData.filter(m => {
        if (CATALOGUE_STAFF_FILTER === '__unassigned__' && m.ownerIds.length > 0) return false;
        if (CATALOGUE_STAFF_FILTER && CATALOGUE_STAFF_FILTER !== '__unassigned__' && !m.ownerIds.includes(CATALOGUE_STAFF_FILTER)) return false;
        if (q && !m.pr.name.toLowerCase().includes(q) && !m.pr.id.toLowerCase().includes(q)) return false;
        return true;
      });

      const cardsHtml = visibleProjects.map(m => {
        const pct = m.chs.length > 0 ? Math.round((m.coveredCnt / m.chs.length) * 100) : 0;
        const ownersHtml = m.owners.length
          ? m.owners.map(u => `<span class="owner-chip"><i data-lucide="user" style="width:11px;height:11px;"></i> ${esc(u.display_name)}${u.username ? ` · @${esc(u.username)}` : ''}</span>`).join(' ')
          : `<span class="owner-chip unassigned"><i data-lucide="alert-circle" style="width:11px;height:11px;"></i> Chưa gán tài khoản Content</span>`;

        const bridgeBadge = m.hasWarn
          ? `<span class="ov-mini-badge err">Out nick</span>`
          : (m.onlineDevs.length
              ? `<span style="font-size:11px;color:#34d399;font-weight:600;white-space:nowrap;">● Chrome Online</span>`
              : `<span style="font-size:11px;color:var(--text-dim);white-space:nowrap;">○ Chrome Offline</span>`);

        const chPillsHtml = m.chCov.length
          ? _PLAT_ORDER.map(pl => {
              const plItems = m.chCov.filter(x => x.ch.platform === pl);
              if (!plItems.length) return '';
              const meta = _PLAT_META[pl] || { short: pl.toUpperCase(), ico: '', label: pl };
              const cov = plItems.filter(x => x.cnt > 0).length;
              const tot = plItems.length;
              const cls = cov === tot ? 'ok' : 'miss';
              const tipLines = plItems.map(x => `${x.cnt > 0 ? '✓' : '✕'} ${x.ch.name} (${x.cnt} bài hôm nay)`).join('\n');
              return `<span class="ov-ch-cov ${cls}" title="${esc(`[${meta.label} · ${cov}/${tot} kênh đã có bài hôm nay]\n` + tipLines)}" onclick="selectShopPlatformFromCard('${esc(m.pr.id)}', '${esc(pl)}', event)">${meta.ico} ${meta.short} ${cov}/${tot}</span>`;
            }).filter(Boolean).join('')
          : `<span style="font-size:11.5px;color:#fbbf24;">Chưa gắn kênh social</span>`;

        const projRef = _formatProjRef(m.pr);
        return `
          <div class="project-card">
            <div class="project-card-head">
              <div class="project-card-emblem" onclick="selectShopPage('${esc(m.pr.id)}')" title="Mở ${esc(m.pr.name)}">
                <i data-lucide="folder" style="width:16px;height:16px;"></i>
              </div>
              <div class="project-card-head-main">
                <div class="project-card-title" title="${esc(m.pr.name)}" onclick="selectShopPage('${esc(m.pr.id)}')">${esc(m.pr.name)}</div>
                <div class="project-card-meta">
                  <span class="ref-code-pill" title="Bấm để copy mã dự án ${esc(projRef)}" onclick="copyRefCode('${esc(projRef)}', '${esc(projRef)}', event)">${esc(projRef)}</span>
                  <span class="project-meta-dot">·</span>
                  <span class="project-meta-tag">Eagle: #${esc(m.pr.eagle_tag || m.pr.id)}</span>
                  <span class="project-meta-dot">·</span>
                  ${bridgeBadge}
                  ${m.pUnread > 0 ? `<span class="project-unread-pill"><i data-lucide="bell" style="width:11px;height:11px;"></i> ${m.pUnread}</span>` : ''}
                </div>
              </div>
              ${isMgr ? `
                <button type="button" class="project-card-del-btn" title="Bỏ dự án này" aria-label="Bỏ dự án ${esc(m.pr.name)}" onclick="deleteShopProfile('${esc(m.pr.id)}', event)">
                  <i data-lucide="trash-2" style="width:13.5px;height:13.5px;"></i>
                </button>
              ` : ''}
            </div>

            <div class="project-owner-row">
              <div class="project-owner-chips">
                ${ownersHtml}
              </div>
              ${isMgr ? `<button type="button" class="btn-notion project-assign-btn" onclick="openAssignOwnersModal('${esc(m.pr.id)}', event)"><i data-lucide="pen-line" style="width:11.5px;height:11.5px;"></i> Phân công</button>` : ''}
            </div>

            <div class="project-cov-block">
              <div class="project-cov-head">
                <span style="color:var(--text-muted);">Độ phủ hôm nay (${todayStr.slice(5)}): <b style="color:var(--text);">${m.coveredCnt}/${m.chs.length} kênh</b></span>
                <span style="color:var(--text-dim);">7 ngày tới: <b style="color:var(--text);">${m.pNext7.length} bài</b></span>
              </div>
              <div class="project-progress-track">
                <div class="project-progress-fill" style="width:${pct}%;"></div>
              </div>
              <div class="project-plat-pills">
                ${chPillsHtml}
              </div>
            </div>

            <div class="project-stats-row">
              <div class="project-stats-badges">
                ${m.pReview.length > 0 ? `<span class="ov-mini-badge warn" style="cursor:pointer;" onclick="selectWorkspaceView('review')">${m.pReview.length} chờ duyệt</span>` : ''}
                ${m.pOverdue.length > 0 ? `<span class="ov-mini-badge err">${m.pOverdue.length} trễ hạn</span>` : ''}
                ${m.pReview.length === 0 && m.pOverdue.length === 0 ? `<span class="ov-mini-badge ok">✓ Đúng tiến độ</span>` : ''}
              </div>
              <span class="project-vault-total">Tổng <b>${m.pPosts.length}</b> bài trong kho</span>
            </div>

            <div class="project-card-foot">
              <button type="button" class="btn-notion primary project-open-btn" onclick="selectShopPage('${esc(m.pr.id)}')">
                <i data-lucide="folder-open" style="width:14px;height:14px;"></i> Mở Kế hoạch Dự án
              </button>
            </div>
          </div>
        `;
      }).join('') || `
        <div style="grid-column:1/-1;padding:36px 20px;text-align:center;background:var(--bg-surface);border:1px dashed var(--border);border-radius:var(--radius-lg);color:var(--text-muted);">
          <div style="font-size:14px;font-weight:600;margin-bottom:6px;">Chưa có dự án nào khớp bộ lọc hiện tại</div>
          <div style="font-size:12px;color:var(--text-dim);margin-bottom:12px;">Tạo dự án mới hoặc đổi bộ lọc nhân sự phía trên.</div>
          ${isMgr ? `<button class="btn-notion primary" onclick="promptAddShop()"><i data-lucide="plus"></i> Tạo Dự án Content đầu tiên</button>` : ''}
        </div>
      `;

      mount.innerHTML = `
        <div class="home-wrap" style="gap:14px;">
          ${warnBannerHtml}

          <!-- QUICK WORKSPACE PULSE STRIP -->
          <div class="ov-strip">
            <div class="ov-strip-group">
              <span class="ov-strip-label">TIẾN ĐỘ CONTENT</span>
              <span class="ov-asset-pill"><i data-lucide="folder" style="width:13px;height:13px;"></i> <b>${profiles.length}</b> Dự án</span>
              <span class="ov-alert-pill ${antiTotal ? 'ok' : ''}" onclick="selectWorkspaceView('all')"><i data-lucide="bot" style="width:13px;height:13px;"></i> Đang giao Anti: <b>${antiTotal}</b></span>
              <span class="ov-alert-pill ${totalMissingToday ? 'warn' : 'ok'}"><i data-lucide="alert-circle" style="width:13px;height:13px;"></i> Thiếu kênh hôm nay: <b>${totalMissingToday}/${totalActiveChAll}</b></span>
              <span class="ov-alert-pill ${reviewTotal ? 'warn' : 'ok'}" onclick="selectWorkspaceView('review')"><i data-lucide="clock" style="width:13px;height:13px;"></i> Chờ duyệt: <b>${reviewTotal}</b></span>
              <span class="ov-alert-pill ${overdueTotal ? 'err' : 'ok'}" onclick="selectWorkspaceView('all')"><i data-lucide="alert-triangle" style="width:13px;height:13px;"></i> Trễ hạn: <b>${overdueTotal}</b></span>
              <span class="ov-alert-pill ok" onclick="selectWorkspaceView('approved')"><i data-lucide="check-circle-2" style="width:13px;height:13px;"></i> Sẵn sàng đăng: <b>${readyTotal}</b></span>
            </div>
          </div>

          <!-- STAFF OWNERSHIP FILTER BAR (ADMIN VIEW vs STAFF PERSONAL VIEW) -->
          ${staffBarHtml}

          <!-- TIER 1: PROJECT CATALOGUE CARDS GRID -->
          <div class="project-catalogue-grid ${visibleProjects.length === 1 ? 'is-single' : ''}">
            ${cardsHtml}
          </div>

          <!-- 7-DAY CROSS-PROJECT SCHEDULE MATRIX -->
          ${buildWeeklyCoverageMatrixHtml(profiles, all)}
        </div>
      `;
      refreshIcons();
    }

    function buildWeeklyCoverageMatrixHtml(profiles, all) {
      if (!profiles.length) return '';
      const dayNames = ['CN', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7'];
      const days = [];
      for (let i = 0; i < 7; i++) {
        const d = new Date();
        d.setDate(d.getDate() + i);
        const iso = getLocalDateStr(d);
        days.push({
          iso,
          label: i === 0 ? 'Hôm nay' : `${dayNames[d.getDay()]} ${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')}`,
          isToday: i === 0,
        });
      }

      let coveredCells = 0;
      const totalCells = profiles.length * 7;

      const rowsHtml = profiles.map(pr => {
        const cellsHtml = days.map(day => {
          const dayPosts = all.filter(p => p.profile_id === pr.id && p.scheduled_date === day.iso);
          if (dayPosts.length > 0) {
            coveredCells++;
            const first = dayPosts[0];
            return `
              <td style="text-align:center;padding:6px;">
                <span class="pill status-approved" style="cursor:pointer;font-size:10.5px;padding:2px 8px;" onclick="openSidePeek('${first.id}')" title="${esc(dayPosts.map(x => '[' + x.platform.toUpperCase() + '] ' + (x.title || 'Bài')).join(' · '))}">
                  ✓ ${dayPosts.length} bài
                </span>
              </td>
            `;
          }
          return `
            <td style="text-align:center;padding:6px;">
              <button type="button" class="btn-notion" style="padding:2px 9px;font-size:11px;opacity:0.55;" onmouseover="this.style.opacity='1'" onmouseout="this.style.opacity='0.55'" onclick="createNewPostForShopDate('${esc(pr.id)}', '${day.iso}')" title="Tạo bài cho ${esc(pr.name)} ngày ${day.iso}">+</button>
            </td>
          `;
        }).join('');
        return `
          <tr>
            <td style="font-weight:600;white-space:nowrap;cursor:pointer;" onclick="selectShopPage('${esc(pr.id)}')">${esc(pr.name)}</td>
            ${cellsHtml}
          </tr>
        `;
      }).join('');

      const pct = totalCells ? Math.round((coveredCells / totalCells) * 100) : 0;
      return `
        <div class="home-panel" style="padding:14px;">
          <div class="home-panel-head" style="margin-bottom:10px;">
            <h3 class="home-panel-title" style="font-size:13.5px;"><i data-lucide="calendar-days" style="width:15px;height:15px;"></i> Ma Trận Phủ Sóng 7 Ngày Tới (${coveredCells}/${totalCells} ô · ${pct}%)</h3>
            <span style="font-size:11.5px;color:var(--text-dim);">Bấm <strong>+</strong> ở ô trống để điền bài nhanh cho đúng Tiệm &amp; Ngày</span>
          </div>
          <div class="notion-table-wrap" style="overflow-x:auto;">
            <table class="notion-table ov-compact-table">
              <thead>
                <tr>
                  <th style="min-width:160px;">Tiệm / Page</th>
                  ${days.map(d => `<th style="text-align:center;${d.isToday ? 'color:#60a5fa;' : ''}">${d.label}</th>`).join('')}
                </tr>
              </thead>
              <tbody>${rowsHtml}</tbody>
            </table>
          </div>
        </div>
      `;
    }

    window.createNewPostForShopDate = (pid, dateStr) => {
      if (pid && CURRENT_PAGE !== pid) selectShopPage(pid);
      openMetaComposerModal(pid, '', '', 'post', dateStr);
    };

    // -----------------------------------------------------------------
    // IT & INFRASTRUCTURE COMMAND CENTER OVERVIEW
    // -----------------------------------------------------------------
    async function renderItOverviewView() {
      const mount = $('dbViewMount');
      if (typeof loadDevGitData === 'function') await loadDevGitData();

      const allTasks = STATE.dev_tasks || [];
      const openTasks = allTasks.filter(t => t.status !== 'done');
      const highOrBugs = openTasks.filter(t => t.priority === 'high' || t.task_type === 'bug');
      const inTesting = allTasks.filter(t => t.status === 'testing');
      const repos = (typeof DEV_GIT_CACHE !== 'undefined' && DEV_GIT_CACHE.repos) ? DEV_GIT_CACHE.repos : [];
      const devs = STATE.devices || [];
      const onlineDevs = devs.filter(d => d.is_online);
      const uMap = Object.fromEntries((STATE.users || []).map(u => [u.id, u.display_name]));

      if ($('countDevRepos')) $('countDevRepos').textContent = repos.length;

      const byMachine = new Map();
      for (const d of devs) {
        const mName = getDeviceMachineName(d);
        if (!byMachine.has(mName)) byMachine.set(mName, []);
        byMachine.get(mName).push(d);
      }

      const taskRowsHtml = openTasks.slice(0, 10).map(t => {
        const prioColor = t.priority === 'high' ? '#f87171' : (t.priority === 'medium' ? '#fbbf24' : 'var(--text-dim)');
        return `
          <div onclick="if(typeof openDevTaskSidePeek==='function') openDevTaskSidePeek('${esc(t.id)}')" style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:9px 11px;background:#13151e;border:1px solid var(--border-subtle);border-radius:var(--radius-sm);cursor:pointer;" onmouseover="this.style.borderColor='var(--border-hover)'" onmouseout="this.style.borderColor='var(--border-subtle)'">
            <div style="min-width:0;flex:1;">
              <div style="display:flex;align-items:center;gap:7px;">
                <span style="width:7px;height:7px;border-radius:50%;background:${prioColor};flex-shrink:0;"></span>
                <strong style="font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(t.title)}</strong>
              </div>
              <div style="font-size:11px;color:var(--text-dim);margin-top:2px;">
                ${esc(t.module || 'Content Hub')} · ${esc(t.task_type || 'feature')} · Phụ trách: ${esc(uMap[t.assignee_id] || 'Chưa gán')}
              </div>
            </div>
            <span class="pill" style="font-size:10.5px;flex-shrink:0;">${esc(t.status)}</span>
          </div>
        `;
      }).join('') || '<div style="font-size:12.5px;color:var(--text-dim);padding:16px;text-align:center;">Hiện không có task IT nào tồn đọng. Bấm "+ Giao việc IT" ở góc trên để tạo việc mới.</div>';

      const machineRowsHtml = Array.from(byMachine.entries()).map(([mName, list]) => {
        const onCnt = list.filter(x => x.is_online).length;
        const hwTxt = formatMachineHwText(list);
        return `
          <div onclick="selectFleetDeviceFromSidebar('${esc(mName)}', '')" style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:9px 11px;background:#13151e;border:1px solid var(--border-subtle);border-radius:var(--radius-sm);cursor:pointer;">
            <div style="min-width:0;flex:1;">
              <div style="font-weight:600;font-size:12.5px;">💻 ${esc(mName)}</div>
              <div style="font-size:11px;color:var(--text-dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(hwTxt || 'Máy trạm nhân viên')}</div>
            </div>
            <span class="pill ${onCnt ? 'status-approved' : ''}" style="font-size:10.5px;flex-shrink:0;">${onCnt}/${list.length} Online</span>
          </div>
        `;
      }).join('') || '<div style="font-size:12px;color:var(--text-dim);padding:10px;">Chưa có máy trạm nào kết nối Extension.</div>';

      const repoRowsHtml = repos.slice(0, 6).map(r => `
        <div onclick="selectItNav('repos')" style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 11px;background:#13151e;border:1px solid var(--border-subtle);border-radius:var(--radius-sm);cursor:pointer;">
          <div style="min-width:0;flex:1;">
            <div style="font-weight:600;font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">🔀 ${esc(r.project_group || 'Chung')} / ${esc(r.name)}</div>
            <div style="font-size:11px;color:var(--text-dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(r.description || r.html_url || r.default_branch || 'main')}</div>
          </div>
          ${r.language ? `<span class="pill" style="font-size:10px;">${esc(r.language)}</span>` : ''}
        </div>
      `).join('') || '<div style="font-size:12px;color:var(--text-dim);padding:10px;">Chưa đồng bộ Kho Git nào. Bấm "Nối GitHub" góc phải trên để kéo danh sách Repo về.</div>';

      mount.innerHTML = `
        <div class="home-wrap" style="gap:14px;">
          <div class="home-kpi-grid">
            <div class="home-kpi-card clickable" onclick="selectItNav('tasks', '')">
              <div class="kpi-top"><span>VIỆC IT ĐANG MỞ</span><i data-lucide="kanban" style="color:#34d399;"></i></div>
              <div class="kpi-val" style="color:#34d399;">${openTasks.length}</div>
              <div class="kpi-sub">Trên tổng ${allTasks.length} công việc kỹ thuật</div>
            </div>
            <div class="home-kpi-card clickable" onclick="selectItNav('tasks', '')">
              <div class="kpi-top"><span>ƯU TIÊN CAO &amp; BUG</span><i data-lucide="bug" style="color:#f87171;"></i></div>
              <div class="kpi-val" style="color:${highOrBugs.length ? '#f87171' : 'var(--text)'};">${highOrBugs.length}</div>
              <div class="kpi-sub">${inTesting.length} việc đang chờ Testing / QA</div>
            </div>
            <div class="home-kpi-card clickable" onclick="selectItNav('repos')">
              <div class="kpi-top"><span>KHO GIT &amp; DỰ ÁN</span><i data-lucide="git-branch" style="color:#60a5fa;"></i></div>
              <div class="kpi-val" style="color:#60a5fa;">${repos.length}</div>
              <div class="kpi-sub">Quản lý mã nguồn &amp; kiến trúc hệ thống</div>
            </div>
            <div class="home-kpi-card clickable" onclick="switchHubPillar('fleet')">
              <div class="kpi-top"><span>ĐỘI MÁY &amp; CHROME</span><i data-lucide="monitor" style="color:#c084fc;"></i></div>
              <div class="kpi-val" style="color:#c084fc;">${onlineDevs.length}/${devs.length}</div>
              <div class="kpi-sub">${byMachine.size} máy vật lý đã ghi nhận</div>
            </div>
          </div>

          <div class="ov-action-grid">
            <div class="home-panel" style="padding:16px;">
              <div class="home-panel-head" style="margin-bottom:10px;">
                <h3 class="home-panel-title" style="font-size:14px;">🛠️ Hàng Đợi Công Việc IT Cần Xử Lý</h3>
                <button class="btn-notion" style="padding:3px 9px;font-size:11px;" onclick="selectItNav('tasks', '')">Mở Kanban ↗</button>
              </div>
              <div style="display:flex;flex-direction:column;gap:7px;">
                ${taskRowsHtml}
              </div>
            </div>

            <div style="display:flex;flex-direction:column;gap:14px;">
              <div class="home-panel" style="padding:16px;">
                <div class="home-panel-head" style="margin-bottom:10px;">
                  <h3 class="home-panel-title" style="font-size:14px;">💻 Sức Khỏe Đội Máy Trạm (${byMachine.size} máy)</h3>
                  <button class="btn-notion" style="padding:3px 9px;font-size:11px;" onclick="switchHubPillar('fleet')">Chi tiết ↗</button>
                </div>
                <div style="display:flex;flex-direction:column;gap:6px;">
                  ${machineRowsHtml}
                </div>
              </div>

              <div class="home-panel" style="padding:16px;">
                <div class="home-panel-head" style="margin-bottom:10px;">
                  <h3 class="home-panel-title" style="font-size:14px;">🔀 Dự Án &amp; Kho Git Gần Đây</h3>
                  <button class="btn-notion" style="padding:3px 9px;font-size:11px;" onclick="selectItNav('repos')">Kho Git ↗</button>
                </div>
                <div style="display:flex;flex-direction:column;gap:6px;">
                  ${repoRowsHtml}
                </div>
              </div>
            </div>
          </div>
        </div>
      `;
      refreshIcons();
    }

    // -----------------------------------------------------------------
    // MACHINE -> CHROME PROFILE -> CHANNELS FLEET WORKSPACE VIEW
    // -----------------------------------------------------------------
    function renderFleetWorkspaceView() {
      const mount = $('dbViewMount');
      const devs = STATE.devices || [];
      const profiles = STATE.profiles || [];
      const pMap = Object.fromEntries(profiles.map(p => [p.id, p]));
      const allPosts = STATE.all_posts || STATE.posts || [];
      const isMgr = CURRENT_USER && ['admin', 'manager'].includes(CURRENT_USER.role);

      const byMachineAll = new Map();
      for (const d of devs) {
        const mName = getDeviceMachineName(d);
        if (!byMachineAll.has(mName)) byMachineAll.set(mName, []);
        byMachineAll.get(mName).push(d);
      }

      const q = (FLEET_SEARCH || '').trim().toLowerCase();
      const filteredMachines = Array.from(byMachineAll.entries())
        .filter(([mName]) => !FLEET_SELECTED_MACHINE || mName === FLEET_SELECTED_MACHINE)
        .map(([mName, list]) => {
          const matched = list.filter(d => {
            if (!q) return true;
            const chTxt = getDeviceChannels(d).map(c => `${c.platform} ${c.name}`).join(' ');
            const hay = `${mName} ${getDeviceProfileTitle(d)} ${d.device_id} ${d.staff_name || ''} ${pMap[d.profile_id]?.name || ''} ${chTxt}`.toLowerCase();
            return hay.includes(q);
          });
          return [mName, matched];
        })
        .filter(([, list]) => list.length > 0);

      const fmtNum = n => {
        const v = Number(n || 0);
        if (v >= 1000000) return (v / 1000000).toFixed(1).replace(/\.0$/, '') + 'M';
        if (v >= 1000) return (v / 1000).toFixed(1).replace(/\.0$/, '') + 'K';
        return String(v);
      };

      const machineTabsHtml = `
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
          <button class="btn-notion ${!FLEET_SELECTED_MACHINE ? 'primary' : ''}" onclick="selectFleetDeviceFromSidebar('', '')">
            <i data-lucide="monitor" style="width:13.5px;height:13.5px;"></i> Tất cả máy (${devs.length})
          </button>
          ${Array.from(byMachineAll.entries()).map(([mName, list]) => `
            <button class="btn-notion ${FLEET_SELECTED_MACHINE === mName ? 'primary' : ''}" onclick="selectFleetDeviceFromSidebar('${esc(mName)}', '')">
              <i data-lucide="laptop" style="width:13.5px;height:13.5px;"></i> ${esc(mName)} (${list.filter(x => x.is_online).length}/${list.length})
            </button>
          `).join('')}
        </div>
      `;

      const machinesHtml = filteredMachines.length
        ? filteredMachines.map(([mName, list]) => {
          const hwTxt = formatMachineHwText(list);
          return `
          <div class="brand-voice-card" style="gap:12px;">
            <div style="display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid var(--border);padding-bottom:10px;gap:10px;flex-wrap:wrap;">
              <div style="display:flex;align-items:center;gap:8px;">
                <span class="page-icon-badge" style="width:32px;height:32px;"><i data-lucide="laptop" style="width:16px;height:16px;color:#409cff;"></i></span>
                <div>
                  <strong style="font-size:15px;">${esc(mName)}</strong>
                  <div style="font-size:11.5px;color:var(--text-muted);">${list.filter(x => x.is_online).length}/${list.length} Chrome Profile đang Online${hwTxt ? ` · <span style="color:var(--text-dim);">${esc(hwTxt)}</span>` : ''}</div>
                </div>
              </div>
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                ${CURRENT_USER?.role === 'admin' ? (() => {
                  const rdMatch = typeof findRustDeskPeerForFleetMachine === 'function' ? findRustDeskPeerForFleetMachine(mName) : null;
                  if (rdMatch) {
                    return `
                      <button type="button" class="btn-notion" style="padding:4px 9px;font-size:11px;border-color:rgba(56,189,248,0.45);color:#7dd3fc;" onclick="openRustDeskFromAnywhere('${esc(rdMatch.id)}', 'web')" title="Điều khiển ${esc(rdMatch.display_name)} (${esc(rdMatch.formatted_id)}) ngay trong trình duyệt Hub">
                        <i data-lucide="cast" style="width:12px;height:12px;"></i> Remote Web (${esc(rdMatch.formatted_id)})
                      </button>
                      <a href="${esc(rdMatch.app_url)}" class="btn-notion" style="padding:4px 8px;font-size:11px;text-decoration:none;color:#6ee7b7;" title="Bật App RustDesk nối vào ${esc(rdMatch.formatted_id)}">
                        ⚡ App
                      </a>
                    `;
                  }
                  return `
                    <button type="button" class="btn-notion" style="padding:4px 8px;font-size:11px;color:#93c5fd;" onclick="selectWorkspaceView('rustdesk_hub')" title="Mở bảng Điều khiển Từ xa RustDesk">
                      <i data-lucide="cast" style="width:12px;height:12px;"></i> RustDesk
                    </button>
                  `;
                })() : ''}
                <span class="pill" style="background:rgba(10,132,255,0.14);color:#93c5fd;">${list.reduce((s, d) => s + getDeviceChannels(d).length, 0)} Page / Kênh đã quét</span>
              </div>
            </div>

            <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(420px,1fr));gap:12px;">
              ${list.map(d => {
                const isSel = FLEET_SELECTED_DEVICE_ID === d.device_id;
                const isWarn = d.auth_state === 'login_required' || d.auth_state === 'checkpoint';
                const dotCls = isWarn ? 'warn' : (d.is_online ? 'online' : 'offline');
                const stateTxt = isWarn ? 'Out nick / Checkpoint' : (d.is_online ? 'Online' : 'Offline');
                const chList = getDeviceChannels(d);
                const boundShop = pMap[d.profile_id] || null;
                const shopPostsCount = boundShop ? allPosts.filter(x => x.profile_id === boundShop.id).length : 0;
                const ts = d.telemetry_summary || {};

                return `
                  <div id="fleetCard_${esc(d.device_id)}" style="background:#13151e;border:1.5px solid ${isSel ? '#3b82f6' : (isWarn ? 'rgba(239,68,68,0.45)' : 'var(--border)')};border-radius:var(--radius-md);padding:12px 14px;display:flex;flex-direction:column;gap:10px;">
                    <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                      <div style="min-width:0;flex:1;">
                        <div style="display:flex;align-items:center;gap:7px;font-weight:700;font-size:13.5px;">
                          <span class="dev-dot ${dotCls}"></span>
                          <span style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(getDeviceProfileTitle(d))}</span>
                        </div>
                        <div style="font-size:11px;color:var(--text-muted);margin-top:3px;">
                          Phụ trách: <strong style="color:var(--text);">${esc(d.staff_name || '—')}</strong> · ID: <code>${esc(d.device_id)}</code>
                        </div>
                      </div>
                      <span style="font-size:11px;white-space:nowrap;color:${isWarn ? '#f87171' : (d.is_online ? '#34d399' : 'var(--text-dim)')};font-weight:600;">${stateTxt}</span>
                    </div>

                    <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;background:#171a24;padding:8px 10px;border-radius:var(--radius-sm);border:1px solid var(--border-subtle);">
                      <span style="font-size:11px;color:var(--text-dim);white-space:nowrap;">Gắn Tiệm Content:</span>
                      <select class="filter-select" style="flex:1;min-width:150px;padding:4px 8px;font-size:11.5px;" ${isMgr ? '' : 'disabled'} onchange="bindDeviceToShop('${esc(d.device_id)}', this.value)">
                        <option value="">-- Chưa gắn Tiệm --</option>
                        ${profiles.map(pr => `<option value="${esc(pr.id)}" ${d.profile_id === pr.id ? 'selected' : ''}>${esc(pr.name)}</option>`).join('')}
                      </select>
                      ${boundShop ? `
                        <button class="btn-notion primary" style="padding:4px 9px;font-size:11px;" onclick="selectShopPage('${esc(boundShop.id)}')"><i data-lucide="calendar-days" style="width:12px;height:12px;"></i> Content (${shopPostsCount})</button>
                        <button class="btn-notion" style="padding:4px 8px;font-size:11px;" onclick="selectShopSubtabFromSidebar('${esc(boundShop.id)}', 'brand_voice')"><i data-lucide="sliders-horizontal" style="width:12px;height:12px;"></i> Kênh Tiệm</button>
                      ` : ''}
                    </div>

                    <div>
                      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
                        <span style="font-size:11px;font-weight:700;color:var(--text-dim);text-transform:uppercase;">Các Page / Kênh trong Chrome Profile (${chList.length})</span>
                      </div>
                      <div style="display:flex;flex-direction:column;gap:5px;max-height:210px;overflow-y:auto;">
                        ${chList.length ? chList.map((ch, idx) => `
                          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:5px 8px;background:#171922;border:1px solid var(--border-subtle);border-radius:var(--radius-xs);">
                            <div style="display:flex;align-items:center;gap:7px;min-width:0;flex:1;">
                              <span class="pill ${esc(ch.platform || '')}" style="font-size:10px;padding:1px 6px;flex-shrink:0;">${esc((ch.platform || '').toUpperCase())}</span>
                              <span style="font-size:12px;font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${esc(ch.name)}">${esc(ch.name)}</span>
                            </div>
                            <div style="display:flex;gap:4px;flex-shrink:0;">
                              ${ch.url ? `<a class="btn-notion" style="padding:2px 6px;font-size:10.5px;text-decoration:none;" href="${esc(ch.url)}" target="_blank">Mở ↗</a>` : ''}
                              ${(isMgr && Array.isArray(d.channels) && d.channels.length) ? `<button class="btn-notion danger" style="padding:2px 6px;font-size:10px;" title="Xóa kênh này khỏi Chrome Profile" onclick="removeDeviceChannel('${esc(d.device_id)}', ${idx})">✕</button>` : ''}
                            </div>
                          </div>
                        `).join('') : '<div style="font-size:11.5px;color:var(--text-dim);padding:6px;">Chưa có danh sách Page — bấm 🔍 Quét kênh trên Extension SidePanel trong Chrome Profile này để đồng bộ lên đây.</div>'}
                      </div>
                    </div>

                    ${(ts.total_unread > 0 || ts.total_followers > 0 || ts.total_views > 0) ? `
                      <div style="display:flex;gap:6px;flex-wrap:wrap;">
                        ${ts.total_unread > 0 ? `<span style="font-size:10.5px;padding:2px 7px;border-radius:4px;background:rgba(239,68,68,0.16);color:#fca5a5;">🔔 ${ts.total_unread} chưa đọc</span>` : ''}
                        ${ts.total_followers > 0 ? `<span style="font-size:10.5px;padding:2px 7px;border-radius:4px;background:rgba(59,130,246,0.14);color:#93c5fd;">👥 ${fmtNum(ts.total_followers)} followers</span>` : ''}
                        ${ts.total_views > 0 ? `<span style="font-size:10.5px;padding:2px 7px;border-radius:4px;background:rgba(16,185,129,0.14);color:#6ee7b7;">👁️ ${fmtNum(ts.total_views)} views</span>` : ''}
                      </div>
                    ` : ''}

                    <div style="display:flex;justify-content:space-between;align-items:center;border-top:1px solid var(--border-subtle);padding-top:8px;gap:6px;flex-wrap:wrap;">
                      <span style="font-size:10.5px;color:var(--text-dim);">${d.last_action ? esc(d.last_action) : 'Đang đồng bộ'} ${d.last_seen_at ? `(${esc(d.last_seen_at.slice(11, 16))})` : ''}</span>
                      <div style="display:flex;gap:6px;">
                        ${isMgr ? `<button class="btn-notion" style="padding:3px 7px;font-size:10.5px;" onclick="renameDeviceMachine('${esc(d.device_id)}', '${esc(mName)}')">Đổi tên máy</button>` : ''}
                        ${d.chrome_profile_dir ? `<button class="btn-notion" style="padding:3px 7px;font-size:10.5px;" onclick="openChromeProf('${esc(d.chrome_profile_dir)}')"><i data-lucide="chrome" style="width:12px;height:12px;"></i> Mở Chrome</button>` : ''}
                        ${isMgr ? `<button class="btn-notion danger" style="padding:3px 7px;font-size:10.5px;" onclick="removeDeviceBinding('${esc(d.device_id)}')">Gỡ</button>` : ''}
                      </div>
                    </div>
                  </div>
                `;
              }).join('')}
            </div>
          </div>
        `;
        }).join('')
        : '<div class="brand-voice-card" style="text-align:center;color:var(--text-dim);padding:32px;">Chưa có Máy / Chrome Profile nào khớp bộ lọc. Hãy mở Chrome Extension SidePanel trên máy nhân viên và đăng nhập để tự đồng bộ về đây.</div>';

      const poolSum = STATE.asset_pool_summary || {};
      const fleetTopTabsHtml = isMgr ? `
        <div class="fleet-subview-bar">
          <button type="button" class="btn-notion primary" onclick="selectFleetDeviceFromSidebar('', '')">
            <i data-lucide="monitor" style="width:13.5px;height:13.5px;"></i> Máy Trạm &amp; Chrome Profiles (${devs.length})
          </button>
          <button type="button" class="btn-notion" onclick="selectWorkspaceView('routing_hub')">
            <i data-lucide="git-fork" style="width:13.5px;height:13.5px;"></i> Định Tuyến AI Đa Dự Án &amp; Kho Token Tổng BM (${Number(poolSum.total || 0)} kênh${Number(poolSum.unassigned || 0) > 0 ? ` · ${poolSum.unassigned} chờ gán` : ''})
          </button>
          ${CURRENT_USER?.role === 'admin' ? `
            <button type="button" class="btn-notion" style="border-color:rgba(56,189,248,0.45);background:rgba(14,165,233,0.1);color:#bae6fd;" onclick="selectWorkspaceView('rustdesk_hub')">
              <i data-lucide="cast" style="width:13.5px;height:13.5px;color:#38bdf8;"></i> Điều Khiển Từ Xa RustDesk${(typeof RUSTDESK_HUB_CACHE !== 'undefined' && RUSTDESK_HUB_CACHE.devices?.length) ? ` (${RUSTDESK_HUB_CACHE.devices.length} máy)` : ''}
            </button>
          ` : ''}
          <div style="margin-left:auto;display:flex;gap:6px;flex-wrap:wrap;">
            <button type="button" class="btn-notion" style="padding:5px 10px;font-size:11.5px;color:#93c5fd;" onclick="triggerBatchFleetSweepAll()">
              <i data-lucide="radar" style="width:13px;height:13px;"></i> Quét 1 Loạt Mọi Chrome Profile
            </button>
          </div>
        </div>
      ` : '';

      mount.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:14px;">
          ${fleetTopTabsHtml}
          <div class="brand-voice-card" style="padding:12px 14px;gap:10px;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
              ${machineTabsHtml}
              <div style="display:flex;gap:8px;align-items:center;margin-left:auto;">
                <input class="filter-select" style="width:220px;padding:5px 9px;font-size:12px;" placeholder="Tìm Profile, Page, nhân viên..." value="${esc(FLEET_SEARCH)}" oninput="FLEET_SEARCH=this.value;renderFleetWorkspaceView()">
                ${isMgr ? `<button class="btn-notion primary" style="padding:5px 10px;font-size:12px;" onclick="promptAddShop()"><i data-lucide="plus"></i> Thêm Tiệm Brand</button>` : ''}
              </div>
            </div>
          </div>
          ${machinesHtml}
        </div>
      `;
      if (CURRENT_USER?.role === 'admin' && !RUSTDESK_HUB_CACHE.loaded && !RUSTDESK_HUB_CACHE.loading) {
        loadRustDeskHubData(false).then(() => {
          if (CURRENT_PAGE === 'fleet') renderFleetWorkspaceView();
        });
      }
      refreshIcons();
      if (FLEET_SELECTED_DEVICE_ID) {
        $(`fleetCard_${FLEET_SELECTED_DEVICE_ID}`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }
    }

    // -----------------------------------------------------------------
    // RUSTDESK REMOTE CONTROL & ADDRESS BOOK HUB (ADMIN-ONLY, HTTPS/WSS)
    // -----------------------------------------------------------------
    let RUSTDESK_HUB_CACHE = {
      loaded: false,
      loading: false,
      error: '',
      server: {},
      summary: { total: 0, in_ab: 0, online: 0 },
      fleet_machine_names: [],
      devices: [],
    };
    let RUSTDESK_UI_STATE = {
      filter: 'all', // 'all' | 'ab' | 'online'
      search: '',
      activePeerId: '', // non-empty when embedded WebClient stage is open ('__blank__' for ad-hoc session)
      editingPeer: null,
      theaterMode: false,
      viewStyle: 'adaptive', // 'adaptive' | 'stretch' | 'original'
      codecPref: 'vp8', // 'vp8' (fastest WASM) | 'vp9' | 'h264' | 'h265' | 'auto'
      qualityPref: 'balanced', // 'low' | 'balanced' | 'best'
    };

    function findRustDeskPeerForFleetMachine(machineName) {
      const target = String(machineName || '').trim().toLowerCase();
      if (!target || !Array.isArray(RUSTDESK_HUB_CACHE.devices)) return null;
      return RUSTDESK_HUB_CACHE.devices.find(d => {
        const bm = String(d.bound_machine_name || d.matched_fleet_machine || '').trim().toLowerCase();
        if (bm && bm === target) return true;
        const al = String(d.alias || '').trim().toLowerCase();
        const hn = String(d.hostname || '').trim().toLowerCase();
        return (al && (al === target || al.includes(target) || target.includes(al)))
          || (hn && (hn === target || hn.split('.')[0] === target));
      }) || null;
    }

    window.loadRustDeskHubData = async (renderAfter = true) => {
      if (CURRENT_USER?.role !== 'admin') return;
      try {
        RUSTDESK_HUB_CACHE.loading = true;
        RUSTDESK_HUB_CACHE.error = '';
        const res = await req('/api/rustdesk/overview');
        RUSTDESK_HUB_CACHE = {
          loaded: true,
          loading: false,
          error: '',
          server: res.server || {},
          summary: res.summary || { total: 0, in_ab: 0, online: 0 },
          fleet_machine_names: res.fleet_machine_names || [],
          devices: res.devices || [],
        };
      } catch (e) {
        RUSTDESK_HUB_CACHE.loading = false;
        RUSTDESK_HUB_CACHE.error = e.message || 'Không kết nối được RustDesk API trên Xeon';
      }
      if (renderAfter && CURRENT_PAGE === 'rustdesk_hub') {
        _updateRustDeskPanelsWithoutTouchingIframe();
      }
      renderSidebar();
    };

    window.openRustDeskFromAnywhere = (peerId, mode = 'web') => {
      const cleanId = String(peerId || '').replace(/\s+/g, '');
      if (mode === 'app' && cleanId) {
        window.location.href = `rustdesk://connection/new/${encodeURIComponent(cleanId)}`;
        return;
      }
      RUSTDESK_UI_STATE.activePeerId = cleanId || '__blank__';
      selectWorkspaceView('rustdesk_hub');
    };

    function _rustdeskPlatformMeta(plat) {
      const p = String(plat || '').toLowerCase();
      if (p.includes('mac')) return { label: 'Mac OS', icon: '🍎', bg: 'rgba(244,63,94,0.14)', color: '#fda4af', border: 'rgba(244,63,94,0.32)' };
      if (p.includes('win')) return { label: 'Windows', icon: '🪟', bg: 'rgba(56,189,248,0.14)', color: '#7dd3fc', border: 'rgba(56,189,248,0.32)' };
      if (p.includes('linux')) return { label: 'Linux', icon: '🐧', bg: 'rgba(245,158,11,0.14)', color: '#fcd34d', border: 'rgba(245,158,11,0.32)' };
      if (p.includes('ios')) return { label: 'iOS', icon: '📱', bg: 'rgba(168,85,247,0.14)', color: '#d8b4fe', border: 'rgba(168,85,247,0.32)' };
      return { label: plat || 'Desktop', icon: '🖥️', bg: 'rgba(148,163,184,0.14)', color: '#cbd5e1', border: 'rgba(148,163,184,0.3)' };
    }

    function renderRustDeskHubView() {
      const mount = $('dbViewMount');
      if (!mount) return;
      if (CURRENT_USER?.role !== 'admin') {
        mount.innerHTML = '<div class="brand-voice-card" style="padding:32px;text-align:center;color:var(--text-muted);">🔒 Chỉ tài khoản <strong>Admin</strong> mới có quyền truy cập và điều khiển máy trạm qua RustDesk.</div>';
        return;
      }

      mount.innerHTML = `
        <div id="rustdeskHubRoot" style="display:flex;flex-direction:column;gap:14px;">
          <div id="rustdeskTopBarMount"></div>
          <div id="rustdeskEditFormMount"></div>
          <div id="rustdeskLiveStageMount"></div>
          <div id="rustdeskCardsMount"></div>
        </div>
      `;

      _updateRustDeskPanelsWithoutTouchingIframe();
      if (RUSTDESK_UI_STATE.activePeerId) {
        _mountOrSwitchRustDeskIframe(RUSTDESK_UI_STATE.activePeerId, false);
      }
      loadRustDeskHubData(true);
    }

    function _buildRustDeskTopBarHtml() {
      const srv = RUSTDESK_HUB_CACHE.server || {};
      const h = srv.health || {};
      const sum = RUSTDESK_HUB_CACHE.summary || {};
      const allOk = Boolean(h.all_ready);
      const idOk = Boolean(h.hbbs_21116?.ok);
      const wsOk = Boolean(h.ws_id_21128?.ok && h.ws_relay_21119?.ok);
      const apiOk = Boolean(h.api_21114?.ok);

      return `
        <div class="fleet-subview-bar" style="flex-wrap:wrap;gap:8px;">
          <button type="button" class="btn-notion" onclick="selectFleetDeviceFromSidebar('', '')">
            <i data-lucide="monitor" style="width:13.5px;height:13.5px;"></i> Máy Trạm &amp; Chrome Profiles (${(STATE.devices || []).length})
          </button>
          <button type="button" class="btn-notion" onclick="selectWorkspaceView('routing_hub')">
            <i data-lucide="git-fork" style="width:13.5px;height:13.5px;"></i> Định Tuyến AI &amp; Kho BM
          </button>
          <button type="button" class="btn-notion primary" onclick="selectWorkspaceView('rustdesk_hub')">
            <i data-lucide="cast" style="width:13.5px;height:13.5px;"></i> Điều Khiển Từ Xa RustDesk (${sum.total || 0} máy)
          </button>

          <div style="margin-left:auto;display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
            ${srv.import_config_string ? `
              <button type="button" class="btn-notion" style="padding:5px 10px;font-size:11.5px;color:#fcd34d;border-color:rgba(245,158,11,0.35);" onclick="copyRustDeskImportConfig()" title="Copy chuỗi Import Server Config (khaihoanrd.duckdns.org) để dán 1-click vào máy Mac/Windows/iPhone mới">
                <i data-lucide="key-round" style="width:13px;height:13px;"></i> Copy Chuỗi Config Máy Mới
              </button>
            ` : ''}
            <button type="button" class="btn-notion" style="padding:5px 10px;font-size:11.5px;color:#7dd3fc;" onclick="openRustDeskLiveSession('__blank__')" title="Mở khung RustDesk WebClient để nhập tay bất kỳ ID 9 số nào">
              <i data-lucide="tv" style="width:13px;height:13px;"></i> Mở WebClient Nhập ID Bất Kỳ
            </button>
            <button type="button" class="btn-notion primary" style="padding:5px 11px;font-size:11.5px;" onclick="openRustDeskPeerEditor('')">
              <i data-lucide="plus" style="width:13px;height:13px;"></i> Thêm Máy Vào Sổ Địa Chỉ
            </button>
            <button type="button" class="btn-notion" style="padding:5px 9px;font-size:11.5px;" onclick="loadRustDeskHubData(true)" title="Làm mới danh sách & kiểm tra cổng Xeon">
              <i data-lucide="refresh-cw" style="width:13px;height:13px;"></i>
            </button>
          </div>
        </div>

        <div class="brand-voice-card" style="padding:11px 14px;display:flex;flex-direction:row;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:11.5px;">
            <span style="display:inline-flex;align-items:center;gap:6px;padding:3px 9px;border-radius:999px;font-weight:600;background:${allOk ? 'rgba(16,185,129,0.14)' : 'rgba(245,158,11,0.14)'};color:${allOk ? '#6ee7b7' : '#fcd34d'};border:1px solid ${allOk ? 'rgba(16,185,129,0.34)' : 'rgba(245,158,11,0.34)'};">
              <span style="width:7px;height:7px;border-radius:50%;background:${allOk ? '#10b981' : '#f59e0b'};"></span>
              Server Xeon: ${esc(srv.id_server || 'khaihoanrd.duckdns.org:21116')}
            </span>
            <span style="color:var(--text-muted);">ID/Relay: <strong style="color:${idOk ? '#34d399' : '#f87171'};">${idOk ? `OK (${h.hbbs_21116?.latency_ms || 0}ms)` : 'Kiểm tra'}</strong></span>
            <span>·</span>
            <span style="color:var(--text-muted);">Cầu HTTPS/WSS Web: <strong style="color:${wsOk ? '#34d399' : '#f87171'};">${wsOk ? 'Sẵn sàng (:21128/:21119)' : 'Offline'}</strong></span>
            <span>·</span>
            <span style="color:var(--text-muted);">Sổ địa chỉ API: <strong style="color:${apiOk ? '#34d399' : '#f87171'};">${apiOk ? `${sum.in_ab || 0} máy đã lưu` : 'Offline'}</strong></span>
          </div>

          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <div style="display:flex;gap:4px;">
              <button type="button" class="btn-notion ${RUSTDESK_UI_STATE.filter === 'all' ? 'primary' : ''}" style="padding:4px 9px;font-size:11px;" onclick="RUSTDESK_UI_STATE.filter='all';_updateRustDeskPanelsWithoutTouchingIframe();">Tất cả (${sum.total || 0})</button>
              <button type="button" class="btn-notion ${RUSTDESK_UI_STATE.filter === 'ab' ? 'primary' : ''}" style="padding:4px 9px;font-size:11px;" onclick="RUSTDESK_UI_STATE.filter='ab';_updateRustDeskPanelsWithoutTouchingIframe();">Sổ địa chỉ (${sum.in_ab || 0})</button>
              <button type="button" class="btn-notion ${RUSTDESK_UI_STATE.filter === 'online' ? 'primary' : ''}" style="padding:4px 9px;font-size:11px;" onclick="RUSTDESK_UI_STATE.filter='online';_updateRustDeskPanelsWithoutTouchingIframe();">Online (${sum.online || 0})</button>
            </div>
            <input class="filter-select" style="width:215px;padding:5px 9px;font-size:12px;" placeholder="Tìm tên máy, ID 9 số, nhân sự..." value="${esc(RUSTDESK_UI_STATE.search)}" oninput="RUSTDESK_UI_STATE.search=this.value;_renderRustDeskCardsOnly();">
          </div>
        </div>
      `;
    }

    function _buildRustDeskEditFormHtml() {
      const ed = RUSTDESK_UI_STATE.editingPeer;
      if (!ed) return '';
      const fleetNames = RUSTDESK_HUB_CACHE.fleet_machine_names || [];
      return `
        <div class="brand-voice-card" style="padding:14px 16px;border:1.5px solid rgba(56,189,248,0.45);background:#121723;gap:12px;">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <strong style="font-size:13.5px;color:#bae6fd;">${ed.isNew ? '➕ Thêm Máy Mới Vào Sổ Địa Chỉ RustDesk' : `✏️ Chỉnh Sửa Máy · ${esc(ed.id)}`}</strong>
            <button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;" onclick="RUSTDESK_UI_STATE.editingPeer=null;_updateRustDeskPanelsWithoutTouchingIframe();">Đóng ✕</button>
          </div>
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;">
            <div>
              <label style="font-size:11px;color:var(--text-muted);display:block;margin-bottom:4px;">RustDesk ID (9 số) *</label>
              <input id="rdForm_id" class="filter-select" style="width:100%;padding:6px 9px;font-family:ui-monospace,monospace;" placeholder="VD: 137 836 601" value="${esc(ed.id || '')}" ${ed.isNew ? '' : 'readonly'}>
            </div>
            <div>
              <label style="font-size:11px;color:var(--text-muted);display:block;margin-bottom:4px;">Tên gợi nhớ (Alias hiển thị)</label>
              <input id="rdForm_alias" class="filter-select" style="width:100%;padding:6px 9px;" placeholder="VD: MacBook Lễ Tân / Mac Mini Render" value="${esc(ed.alias || '')}">
            </div>
            <div>
              <label style="font-size:11px;color:var(--text-muted);display:block;margin-bottom:4px;">Hệ điều hành</label>
              <select id="rdForm_platform" class="filter-select" style="width:100%;padding:6px 9px;">
                ${['Mac OS', 'Windows', 'Linux', 'iOS', 'Android'].map(pl => `<option value="${pl}" ${ed.platform === pl ? 'selected' : ''}>${pl}</option>`).join('')}
              </select>
            </div>
            <div>
              <label style="font-size:11px;color:var(--text-muted);display:block;margin-bottom:4px;">Nhân sự / Vị trí máy</label>
              <input id="rdForm_staff" class="filter-select" style="width:100%;padding:6px 9px;" placeholder="VD: Quầy Thu Ngân / Content / Máy Danny" value="${esc(ed.staff_label || '')}">
            </div>
            <div>
              <label style="font-size:11px;color:var(--text-muted);display:block;margin-bottom:4px;">Liên kết với Máy trong Đội máy Hub</label>
              <select id="rdForm_bound" class="filter-select" style="width:100%;padding:6px 9px;">
                <option value="">-- Tự động nhận diện --</option>
                ${fleetNames.map(fn => `<option value="${esc(fn)}" ${ed.bound_machine_name === fn ? 'selected' : ''}>${esc(fn)}</option>`).join('')}
              </select>
            </div>
            <div>
              <label style="font-size:11px;color:var(--text-muted);display:block;margin-bottom:4px;">Thẻ phân nhóm (cách nhau dấu phẩy)</label>
              <input id="rdForm_tags" class="filter-select" style="width:100%;padding:6px 9px;" placeholder="VD: Tiệm, Mac, Nhân viên" value="${esc((ed.tags || []).join(', '))}">
            </div>
          </div>
          <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
            <input id="rdForm_note" class="filter-select" style="flex:1;min-width:220px;padding:6px 9px;" placeholder="Ghi chú thêm (cấu hình máy, ca trực, lưu ý...)" value="${esc(ed.note || '')}">
            <button type="button" class="btn-notion primary" style="padding:6px 14px;" onclick="submitRustDeskPeerForm()">
              <i data-lucide="save" style="width:13.5px;height:13.5px;"></i> Lưu &amp; Đồng Bộ Lên Sổ Địa Chỉ Xeon
            </button>
          </div>
        </div>
      `;
    }

    function _buildRustDeskCardsHtml() {
      if (RUSTDESK_HUB_CACHE.loading && !RUSTDESK_HUB_CACHE.loaded) {
        return '<div class="brand-voice-card" style="padding:32px;text-align:center;color:var(--text-muted);">Đang đồng bộ Sổ địa chỉ &amp; danh sách máy từ Server Xeon...</div>';
      }
      if (RUSTDESK_HUB_CACHE.error && !RUSTDESK_HUB_CACHE.devices.length) {
        return `<div class="brand-voice-card" style="padding:24px;color:#fca5a5;border-color:rgba(239,68,68,0.4);">⚠️ ${esc(RUSTDESK_HUB_CACHE.error)}</div>`;
      }

      const q = (RUSTDESK_UI_STATE.search || '').trim().toLowerCase();
      const qDigits = q.replace(/\s+/g, '');
      const list = (RUSTDESK_HUB_CACHE.devices || []).filter(d => {
        if (RUSTDESK_UI_STATE.filter === 'ab' && !d.in_ab) return false;
        if (RUSTDESK_UI_STATE.filter === 'online' && !d.online) return false;
        if (!q) return true;
        const hay = `${d.display_name} ${d.id} ${d.formatted_id} ${d.hostname} ${d.username} ${d.platform} ${d.staff_label || ''} ${d.note || ''} ${(d.tags || []).join(' ')} ${d.matched_fleet_machine || ''}`.toLowerCase();
        return hay.includes(q) || (qDigits && d.id.includes(qDigits));
      });

      if (!list.length) {
        return `
          <div class="brand-voice-card" style="padding:32px;text-align:center;color:var(--text-dim);">
            Chưa có máy nào khớp bộ lọc hiện tại. Bấm <strong>+ Thêm Máy Vào Sổ Địa Chỉ</strong> ở góc trên để lưu ID 9 số của máy trạm.
          </div>
        `;
      }

      return `
        <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(345px,1fr));gap:12px;">
          ${list.map(d => {
            const pm = _rustdeskPlatformMeta(d.platform);
            const isAct = RUSTDESK_UI_STATE.activePeerId === d.id;
            const hostSub = [d.username, d.hostname].filter(Boolean).join('@');
            return `
              <div class="brand-voice-card" style="padding:13px 15px;gap:10px;background:#131620;border:1.5px solid ${isAct ? '#38bdf8' : 'var(--border)'};box-shadow:${isAct ? '0 0 0 1px rgba(56,189,248,0.28)' : 'none'};">
                <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                  <div style="min-width:0;flex:1;">
                    <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">
                      <span style="font-size:10.5px;padding:2px 7px;border-radius:999px;font-weight:700;background:${pm.bg};color:${pm.color};border:1px solid ${pm.border};">
                        ${pm.icon} ${esc(pm.label)}
                      </span>
                      ${d.in_ab
                        ? '<span style="font-size:10px;padding:1.5px 6px;border-radius:4px;background:rgba(16,185,129,0.12);color:#6ee7b7;border:1px solid rgba(16,185,129,0.28);">📒 Đã lưu Sổ</span>'
                        : `<button type="button" class="btn-notion" style="padding:1.5px 6px;font-size:10px;color:#fcd34d;border-color:rgba(245,158,11,0.35);" onclick="quickAddDiscoveredPeerToAb('${esc(d.id)}')">+ Lưu vào Sổ</button>`
                      }
                      ${d.staff_label ? `<span style="font-size:10.5px;padding:1.5px 7px;border-radius:4px;background:rgba(59,130,246,0.14);color:#93c5fd;">👤 ${esc(d.staff_label)}</span>` : ''}
                    </div>
                    <div style="font-weight:700;font-size:15px;color:var(--text);margin-top:7px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${esc(d.display_name)}">
                      ${esc(d.display_name)}
                    </div>
                    <div style="display:flex;align-items:center;gap:8px;margin-top:3px;font-size:11.5px;color:var(--text-muted);">
                      <code onclick="navigator.clipboard?.writeText('${esc(d.id)}');toast('📋 Đã copy ID ${esc(d.formatted_id)}');" style="cursor:pointer;font-size:12.5px;font-weight:700;color:#7dd3fc;background:rgba(56,189,248,0.1);padding:1px 7px;border-radius:5px;" title="Bấm để copy ID">${esc(d.formatted_id)}</code>
                      ${hostSub ? `<span style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${esc(hostSub)}">${esc(hostSub)}</span>` : ''}
                    </div>
                  </div>

                  <div style="display:flex;flex-direction:column;align-items:flex-end;gap:5px;flex-shrink:0;">
                    <span style="display:inline-flex;align-items:center;gap:5px;font-size:11px;font-weight:600;color:${d.online ? '#34d399' : 'var(--text-muted)'};">
                      <span class="dev-dot ${d.online ? 'online' : 'offline'}"></span>
                      ${d.online ? 'Online' : 'Sẵn sàng ID'}
                    </span>
                    <div style="display:flex;gap:4px;">
                      <button type="button" class="btn-notion" style="padding:3px 6px;font-size:10.5px;" title="Đặt tên / Gắn nhân sự / Ghi chú" onclick="openRustDeskPeerEditor('${esc(d.id)}')">
                        <i data-lucide="pencil" style="width:11.5px;height:11.5px;"></i>
                      </button>
                      ${d.in_ab ? `
                        <button type="button" class="btn-notion danger" style="padding:3px 6px;font-size:10.5px;" title="Xóa khỏi Sổ địa chỉ" onclick="deleteRustDeskPeer('${esc(d.id)}')">
                          <i data-lucide="trash-2" style="width:11.5px;height:11.5px;"></i>
                        </button>
                      ` : ''}
                    </div>
                  </div>
                </div>

                ${(d.matched_fleet_machine || d.note || (d.tags && d.tags.length)) ? `
                  <div style="display:flex;flex-direction:column;gap:4px;background:#171b27;padding:7px 9px;border-radius:6px;border:1px solid var(--border-subtle);font-size:11px;">
                    ${d.matched_fleet_machine ? `
                      <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
                        <span style="color:#93c5fd;">🔗 Máy Đội hình: <strong>${esc(d.matched_fleet_machine)}</strong> (${d.fleet_profiles_online || 0}/${d.fleet_profiles_total || 0} Chrome Online)</span>
                        <button type="button" class="btn-notion" style="padding:1px 6px;font-size:10px;" onclick="selectFleetDeviceFromSidebar('${esc(d.matched_fleet_machine)}', '')">Xem Chrome ↗</button>
                      </div>
                    ` : ''}
                    ${d.note ? `<div style="color:var(--text-muted);">📝 ${esc(d.note)}</div>` : ''}
                    ${(d.tags && d.tags.length) ? `<div style="display:flex;gap:4px;flex-wrap:wrap;">${d.tags.map(t => `<span style="font-size:10px;padding:1px 6px;border-radius:4px;background:rgba(255,255,255,0.06);color:var(--text-muted);">#${esc(t)}</span>`).join('')}</div>` : ''}
                  </div>
                ` : ''}

                <div style="display:flex;gap:7px;margin-top:auto;padding-top:4px;">
                  <button type="button" class="btn-notion primary" style="flex:1;justify-content:center;padding:7px 10px;font-size:12px;font-weight:600;" onclick="openRustDeskLiveSession('${esc(d.id)}')">
                    <i data-lucide="tv" style="width:13.5px;height:13.5px;"></i>
                    ${isAct ? 'Đang mở bên trên' : 'Điều khiển trên Hub'}
                  </button>
                  <a href="${esc(d.app_url)}" class="btn-notion" style="padding:7px 11px;font-size:12px;text-decoration:none;color:#6ee7b7;border-color:rgba(16,185,129,0.34);white-space:nowrap;" title="Mở bằng phần mềm RustDesk cài trên máy (60fps mượt nhất)">
                    <i data-lucide="zap" style="width:13px;height:13px;"></i> Mở App
                  </a>
                </div>
              </div>
            `;
          }).join('')}
        </div>
      `;
    }

    function _renderRustDeskCardsOnly() {
      const cm = $('rustdeskCardsMount');
      if (cm) {
        cm.innerHTML = _buildRustDeskCardsHtml();
        refreshIcons();
      }
    }

    function _updateRustDeskPanelsWithoutTouchingIframe() {
      const tm = $('rustdeskTopBarMount');
      const em = $('rustdeskEditFormMount');
      const cm = $('rustdeskCardsMount');
      if (tm) tm.innerHTML = _buildRustDeskTopBarHtml();
      if (em) em.innerHTML = _buildRustDeskEditFormHtml();
      if (cm) cm.innerHTML = _buildRustDeskCardsHtml();
      if (RUSTDESK_UI_STATE.activePeerId) {
        _syncRustDeskStageHeader();
      }
      refreshIcons();
    }

    function _syncRustDeskStageHeader() {
      const sel = $('rustdeskStagePeerSelect');
      if (!sel) return;
      const pid = RUSTDESK_UI_STATE.activePeerId;
      const devs = RUSTDESK_HUB_CACHE.devices || [];
      sel.innerHTML = `
        <option value="__blank__" ${pid === '__blank__' ? 'selected' : ''}>-- Nhập ID bất kỳ trên WebClient --</option>
        ${devs.map(d => `<option value="${esc(d.id)}" ${pid === d.id ? 'selected' : ''}>${esc(d.display_name)} (${esc(d.formatted_id)})</option>`).join('')}
      `;
    }

    function _mountOrSwitchRustDeskIframe(peerId, scrollIntoView = true) {
      const stageMount = $('rustdeskLiveStageMount');
      if (!stageMount) return;
      if (!peerId) {
        stageMount.innerHTML = '';
        return;
      }
      const cleanId = peerId === '__blank__' ? '' : String(peerId).replace(/\s+/g, '');
      const dev = (RUSTDESK_HUB_CACHE.devices || []).find(x => x.id === cleanId);
      const iframeUrl = cleanId
        ? `/ext-tool/rustdesk/webclient2/?peer_id=${encodeURIComponent(cleanId)}&_t=${Date.now()}#/${encodeURIComponent(cleanId)}`
        : `/ext-tool/rustdesk/webclient2/?_t=${Date.now()}`;
      const titleTxt = dev
        ? `${dev.display_name} · ${dev.formatted_id}`
        : (cleanId ? `Máy ${cleanId}` : 'RustDesk WebClient Trực Tuyến');

      const isTheater = Boolean(RUSTDESK_UI_STATE.theaterMode);
      const cardStyle = isTheater
        ? 'position:fixed;inset:0;z-index:9990;margin:0;border-radius:0;padding:8px 12px;gap:6px;background:#07090e;border:none;display:flex;flex-direction:column;'
        : 'padding:10px 12px;gap:8px;background:#0d1018;border:1.5px solid rgba(56,189,248,0.5);';
      const frameHeight = isTheater ? 'calc(100vh - 54px)' : 'calc(100vh - 185px)';

      stageMount.innerHTML = `
        <div id="rustdeskStageCard" class="brand-voice-card" style="${cardStyle}">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">
              <span style="display:inline-flex;align-items:center;gap:6px;font-weight:700;font-size:13px;color:#bae6fd;">
                <span style="width:8px;height:8px;border-radius:50%;background:#38bdf8;box-shadow:0 0 8px #38bdf8;"></span>
                🖥️ ${esc(titleTxt)}
              </span>
              <select id="rustdeskStagePeerSelect" class="filter-select" style="padding:3px 8px;font-size:11.5px;min-width:205px;" onchange="openRustDeskLiveSession(this.value)"></select>
            </div>

            <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;">
              <select class="filter-select" style="padding:3px 7px;font-size:11px;color:#bae6fd;border-color:rgba(56,189,248,0.35);" onchange="sendRustDeskStageCmd('set_view_style', this.value)" title="Tỷ lệ khung hình hiển thị">
                <option value="adaptive" ${RUSTDESK_UI_STATE.viewStyle === 'adaptive' ? 'selected' : ''}>📐 Vừa khung (Adaptive)</option>
                <option value="stretch" ${RUSTDESK_UI_STATE.viewStyle === 'stretch' ? 'selected' : ''}>↔️ Kéo tràn chữ nhật (16:9)</option>
                <option value="original" ${RUSTDESK_UI_STATE.viewStyle === 'original' ? 'selected' : ''}>🔍 Gốc 1:1 (Có thanh cuộn)</option>
              </select>

              <select class="filter-select" style="padding:3px 7px;font-size:11px;color:#6ee7b7;border-color:rgba(16,185,129,0.35);" onchange="sendRustDeskStageCmd('set_codec', this.value)" title="Bộ giải mã hình ảnh trên Web (VP8 nhẹ và mượt nhất trên trình duyệt)">
                <option value="vp8" ${RUSTDESK_UI_STATE.codecPref === 'vp8' ? 'selected' : ''}>🚀 Mượt Web (VP8 nhanh)</option>
                <option value="h264" ${RUSTDESK_UI_STATE.codecPref === 'h264' ? 'selected' : ''}>⚡ H.264</option>
                <option value="vp9" ${RUSTDESK_UI_STATE.codecPref === 'vp9' ? 'selected' : ''}>🎯 Nét (VP9)</option>
                <option value="auto" ${RUSTDESK_UI_STATE.codecPref === 'auto' ? 'selected' : ''}>Tự động (Auto)</option>
              </select>

              <select class="filter-select" style="padding:3px 7px;font-size:11px;" onchange="sendRustDeskStageCmd('set_resolution', this.value)" title="Đổi nhanh độ phân giải màn hình máy Mac/Win từ xa để khớp màn chữ nhật & tăng gấp đôi độ mượt">
                <option value="">🖥️ Đổi cỡ màn từ xa...</option>
                <option value="1600x900">1600×900 (16:9 Chữ nhật · Siêu mượt)</option>
                <option value="1920x1080">1920×1080 (Full HD 16:9 Chữ nhật)</option>
                <option value="1440x900">1440×900 (Chuẩn MacBook 16:10 · Mượt)</option>
                <option value="1280x800">1280×800 (Nhẹ nhất khi mạng yếu)</option>
              </select>

              <select class="filter-select" style="padding:3px 7px;font-size:11px;" onchange="sendRustDeskStageCmd('set_quality', this.value)" title="Chất lượng truyền hình ảnh">
                <option value="low" ${RUSTDESK_UI_STATE.qualityPref === 'low' ? 'selected' : ''}>Tốc độ cao (Nhẹ)</option>
                <option value="balanced" ${RUSTDESK_UI_STATE.qualityPref === 'balanced' ? 'selected' : ''}>Cân bằng</option>
                <option value="best" ${RUSTDESK_UI_STATE.qualityPref === 'best' ? 'selected' : ''}>Rõ nét nhất</option>
              </select>

              <button type="button" class="btn-notion ${isTheater ? 'primary' : ''}" style="padding:4px 9px;font-size:11px;" onclick="toggleRustDeskTheaterMode()" title="Mở rộng kịch khung toàn cửa sổ Hub (ẩn menu trái & thanh trên để màn Mac rộng tối đa)">
                <i data-lucide="${isTheater ? 'minimize-2' : 'expand'}" style="width:12px;height:12px;"></i> ${isTheater ? 'Thu gọn' : 'Rộng kịch khung'}
              </button>
              <button type="button" class="btn-notion" style="padding:4px 8px;font-size:11px;" onclick="fullscreenRustDeskStage()" title="Phóng toàn màn hình (F11)">
                <i data-lucide="maximize-2" style="width:12px;height:12px;"></i> Full
              </button>
              ${cleanId ? `
                <a href="rustdesk://connection/new/${encodeURIComponent(cleanId)}" class="btn-notion" style="padding:4px 9px;font-size:11px;text-decoration:none;color:#6ee7b7;border-color:rgba(16,185,129,0.4);" title="Mở bằng App RustDesk cài trên máy để giải mã bằng Card đồ họa GPU 60fps + tự khớp tỷ lệ">
                  ⚡ App 60fps
                </a>
              ` : ''}
              <button type="button" class="btn-notion" style="padding:4px 7px;font-size:11px;" onclick="reloadRustDeskIframe()" title="Tải lại khung WebClient">
                <i data-lucide="rotate-cw" style="width:12px;height:12px;"></i>
              </button>
              <button type="button" class="btn-notion danger" style="padding:4px 8px;font-size:11px;" onclick="closeRustDeskLiveSession()">
                ✕
              </button>
            </div>
          </div>

          <iframe
            id="rustdeskWebClientFrame"
            src="${esc(iframeUrl)}"
            allow="clipboard-read; clipboard-write; fullscreen; autoplay"
            style="width:100%;height:${frameHeight};min-height:${isTheater ? '300px' : '640px'};flex:1;border:1px solid var(--border);border-radius:${isTheater ? '6px' : '8px'};background:#090b10;"
          ></iframe>
        </div>
      `;
      _syncRustDeskStageHeader();
      const mountedFrame = $('rustdeskWebClientFrame');
      if (mountedFrame) {
        mountedFrame.addEventListener('load', () => {
          try {
            const cw = mountedFrame.contentWindow;
            if (!cw) return;
            cw.postMessage({ src: 'kh_rustdesk_hub', cmd: 'set_view_style', value: RUSTDESK_UI_STATE.viewStyle || 'adaptive' }, '*');
            cw.postMessage({ src: 'kh_rustdesk_hub', cmd: 'set_codec', value: RUSTDESK_UI_STATE.codecPref || 'vp8' }, '*');
            cw.postMessage({ src: 'kh_rustdesk_hub', cmd: 'set_quality', value: RUSTDESK_UI_STATE.qualityPref || 'balanced' }, '*');
          } catch (_) {}
        });
      }
      refreshIcons();
      if (scrollIntoView) {
        $('rustdeskStageCard')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    }

    window.openRustDeskLiveSession = peerId => {
      if (!peerId) return closeRustDeskLiveSession();
      RUSTDESK_UI_STATE.activePeerId = peerId;
      _mountOrSwitchRustDeskIframe(peerId, true);
      _renderRustDeskCardsOnly();
    };

    window.closeRustDeskLiveSession = () => {
      RUSTDESK_UI_STATE.activePeerId = '';
      RUSTDESK_UI_STATE.theaterMode = false;
      const stageMount = $('rustdeskLiveStageMount');
      if (stageMount) stageMount.innerHTML = '';
      _renderRustDeskCardsOnly();
    };

    window.toggleRustDeskTheaterMode = () => {
      RUSTDESK_UI_STATE.theaterMode = !RUSTDESK_UI_STATE.theaterMode;
      const card = $('rustdeskStageCard');
      const frame = $('rustdeskWebClientFrame');
      if (!card || !frame) return;
      if (RUSTDESK_UI_STATE.theaterMode) {
        card.style.cssText = 'position:fixed;inset:0;z-index:9990;margin:0;border-radius:0;padding:8px 12px;gap:6px;background:#07090e;border:none;display:flex;flex-direction:column;';
        frame.style.height = 'calc(100vh - 54px)';
        frame.style.minHeight = '300px';
      } else {
        card.style.cssText = 'padding:10px 12px;gap:8px;background:#0d1018;border:1.5px solid rgba(56,189,248,0.5);';
        frame.style.height = 'calc(100vh - 185px)';
        frame.style.minHeight = '640px';
      }
      // Update button text without reloading the live iframe!
      const btn = card.querySelector('button[onclick="toggleRustDeskTheaterMode()"]');
      if (btn) {
        btn.classList.toggle('primary', RUSTDESK_UI_STATE.theaterMode);
        btn.innerHTML = `<i data-lucide="${RUSTDESK_UI_STATE.theaterMode ? 'minimize-2' : 'expand'}" style="width:12px;height:12px;"></i> ${RUSTDESK_UI_STATE.theaterMode ? 'Thu gọn' : 'Rộng kịch khung'}`;
        refreshIcons();
      }
    };

    window.sendRustDeskStageCmd = (cmd, val) => {
      const frame = $('rustdeskWebClientFrame');
      if (!frame || !frame.contentWindow) return;
      if (cmd === 'set_view_style') {
        RUSTDESK_UI_STATE.viewStyle = val;
        frame.contentWindow.postMessage({ src: 'kh_rustdesk_hub', cmd: 'set_view_style', value: val }, '*');
        toast(`📐 Đã chuyển chế độ khung hình: ${val} (nếu đang mở phiên, có thể chỉnh thêm ở biểu tượng Màn hình trên thanh công cụ trong khung)`);
      } else if (cmd === 'set_codec') {
        RUSTDESK_UI_STATE.codecPref = val;
        frame.contentWindow.postMessage({ src: 'kh_rustdesk_hub', cmd: 'set_codec', value: val }, '*');
        toast(`🚀 Đã đổi bộ giải mã Web sang ${val.toUpperCase()}!`);
      } else if (cmd === 'set_quality') {
        RUSTDESK_UI_STATE.qualityPref = val;
        frame.contentWindow.postMessage({ src: 'kh_rustdesk_hub', cmd: 'set_quality', value: val }, '*');
        toast(`✨ Đã chỉnh chất lượng truyền hình ảnh: ${val}`);
      } else if (cmd === 'set_resolution' && val) {
        const [w, h] = String(val).split('x').map(Number);
        if (w && h) {
          frame.contentWindow.postMessage({ src: 'kh_rustdesk_hub', cmd: 'set_resolution', width: w, height: h }, '*');
          toast(`🖥️ Đã gửi lệnh đổi độ phân giải máy từ xa sang ${w}×${h}!`);
        }
      }
    };

    window.reloadRustDeskIframe = () => {
      if (RUSTDESK_UI_STATE.activePeerId) {
        _mountOrSwitchRustDeskIframe(RUSTDESK_UI_STATE.activePeerId, false);
      }
    };

    window.fullscreenRustDeskStage = () => {
      const el = $('rustdeskWebClientFrame') || $('rustdeskStageCard');
      if (el && el.requestFullscreen) el.requestFullscreen();
    };

    window.copyRustDeskImportConfig = () => {
      const str = RUSTDESK_HUB_CACHE.server?.import_config_string || '';
      if (!str) return toast('Chưa tải được chuỗi cấu hình từ Server Xeon');
      navigator.clipboard?.writeText(str);
      toast('✅ Đã copy chuỗi Import Server Config (khaihoanrd.duckdns.org)!');
    };

    window.openRustDeskPeerEditor = peerId => {
      const cleanId = String(peerId || '').replace(/\s+/g, '');
      const existing = cleanId ? (RUSTDESK_HUB_CACHE.devices || []).find(x => x.id === cleanId) : null;
      RUSTDESK_UI_STATE.editingPeer = existing
        ? { ...existing, isNew: false }
        : { isNew: true, id: '', alias: '', platform: 'Mac OS', staff_label: '', bound_machine_name: '', tags: [], note: '' };
      _updateRustDeskPanelsWithoutTouchingIframe();
      setTimeout(() => $(cleanId ? 'rdForm_alias' : 'rdForm_id')?.focus(), 40);
    };

    window.quickAddDiscoveredPeerToAb = async peerId => {
      const dev = (RUSTDESK_HUB_CACHE.devices || []).find(x => x.id === peerId);
      if (!dev) return;
      try {
        const res = await req('/api/rustdesk/peers/save', {
          method: 'POST',
          body: JSON.stringify({
            id: dev.id,
            alias: dev.alias || dev.hostname || `Máy ${dev.formatted_id}`,
            hostname: dev.hostname || '',
            username: dev.username || '',
            platform: dev.platform || 'Windows',
            tags: dev.tags || [],
            staff_label: dev.staff_label || '',
            note: dev.note || '',
            bound_machine_name: dev.bound_machine_name || dev.matched_fleet_machine || '',
          }),
        });
        RUSTDESK_HUB_CACHE.devices = res.devices || [];
        RUSTDESK_HUB_CACHE.summary = res.summary || RUSTDESK_HUB_CACHE.summary;
        toast(`✅ Đã lưu ${dev.formatted_id} vào Sổ địa chỉ (tự đồng bộ sang App & iPhone)!`);
        _updateRustDeskPanelsWithoutTouchingIframe();
      } catch (e) {
        toast(e.message, 'error');
      }
    };

    window.submitRustDeskPeerForm = async () => {
      const idVal = ($('rdForm_id')?.value || '').replace(/\s+/g, '').trim();
      if (!idVal) return toast('Vui lòng nhập RustDesk ID (9 chữ số)!');
      const payload = {
        id: idVal,
        alias: ($('rdForm_alias')?.value || '').trim(),
        platform: $('rdForm_platform')?.value || 'Mac OS',
        staff_label: ($('rdForm_staff')?.value || '').trim(),
        bound_machine_name: $('rdForm_bound')?.value || '',
        tags: ($('rdForm_tags')?.value || '').split(',').map(s => s.trim()).filter(Boolean),
        note: ($('rdForm_note')?.value || '').trim(),
      };
      const prev = (RUSTDESK_HUB_CACHE.devices || []).find(x => x.id === idVal);
      if (prev) {
        payload.hostname = prev.hostname || '';
        payload.username = prev.username || '';
      }
      try {
        const res = await req('/api/rustdesk/peers/save', {
          method: 'POST',
          body: JSON.stringify(payload),
        });
        RUSTDESK_UI_STATE.editingPeer = null;
        RUSTDESK_HUB_CACHE.devices = res.devices || [];
        RUSTDESK_HUB_CACHE.summary = res.summary || RUSTDESK_HUB_CACHE.summary;
        toast('✅ Đã lưu máy vào Sổ địa chỉ Xeon (đồng bộ sang cả App & iPhone)!');
        _updateRustDeskPanelsWithoutTouchingIframe();
      } catch (e) {
        toast(e.message, 'error');
      }
    };

    window.deleteRustDeskPeer = async peerId => {
      const dev = (RUSTDESK_HUB_CACHE.devices || []).find(x => x.id === peerId);
      if (!confirm(`Xóa máy "${dev?.display_name || peerId}" khỏi Sổ địa chỉ RustDesk?`)) return;
      try {
        const res = await req('/api/rustdesk/peers/delete', {
          method: 'POST',
          body: JSON.stringify({ id: peerId }),
        });
        RUSTDESK_HUB_CACHE.devices = res.devices || [];
        RUSTDESK_HUB_CACHE.summary = res.summary || RUSTDESK_HUB_CACHE.summary;
        toast('🗑️ Đã xóa khỏi Sổ địa chỉ RustDesk');
        _updateRustDeskPanelsWithoutTouchingIframe();
      } catch (e) {
        toast(e.message, 'error');
      }
    };

    window.bindDeviceToShop = async (deviceId, profileId) => {
      try {
        await req(`/api/devices/${encodeURIComponent(deviceId)}`, {
          method: 'PATCH',
          body: JSON.stringify({ profile_id: profileId }),
        });
        toast('✅ Đã gắn Chrome Profile vào Tiệm!');
        await loadData();
      } catch (e) { toast(e.message); }
    };

    window.renameDeviceMachine = async (deviceId, currentName) => {
      const nextName = prompt('Đặt tên Máy chứa Chrome Profile này (vd: MacBook Marketing, PC Quầy 1):', currentName || '');
      if (nextName === null || !nextName.trim()) return;
      try {
        await req(`/api/devices/${encodeURIComponent(deviceId)}`, {
          method: 'PATCH',
          body: JSON.stringify({ machine_name: nextName.trim() }),
        });
        toast('✅ Đã cập nhật tên Máy!');
        await loadData();
      } catch (e) { toast(e.message); }
    };

    window.removeDeviceChannel = async (deviceId, idx) => {
      const dev = (STATE.devices || []).find(d => d.device_id === deviceId);
      if (!dev) return;
      const next = (dev.channels || []).filter((_, i) => i !== idx);
      try {
        await req(`/api/devices/${encodeURIComponent(deviceId)}`, {
          method: 'PATCH',
          body: JSON.stringify({ channels: next }),
        });
        toast('Đã xóa kênh khỏi Profile Chrome');
        await loadData();
      } catch (e) { toast(e.message); }
    };

    // -----------------------------------------------------------------
    // v8.0 MULTI-PROJECT AI-FIRST + MANUAL-OVERRIDE ROUTING HUB & BM MASTER TOKEN VAULT
    // -----------------------------------------------------------------
    let ROUTING_HUB_CACHE = { summary: {}, assets: [], meta_bms: [], loading: false };
    let ROUTING_FILTER_MODE = 'all'; // 'all' | 'unassigned' | 'ai' | 'manual' | 'fb' | 'threads' | 'tiktok'
    let ROUTING_SEARCH = '';

    window.loadRoutingHubData = async (renderAfter = true) => {
      try {
        ROUTING_HUB_CACHE.loading = true;
        const res = await req('/api/routing/assets');
        ROUTING_HUB_CACHE = {
          summary: res.summary || {},
          assets: res.assets || [],
          meta_bms: res.meta_bms || [],
          loading: false,
        };
        STATE.asset_pool_summary = ROUTING_HUB_CACHE.summary;
        STATE.meta_bms = ROUTING_HUB_CACHE.meta_bms;
        if (renderAfter && CURRENT_PAGE === 'routing_hub') {
          _drawRoutingHubDom();
        }
      } catch (e) {
        ROUTING_HUB_CACHE.loading = false;
        toast(e.message);
      }
    };

    function renderRoutingHubView() {
      const mount = $('dbViewMount');
      const isMgr = CURRENT_USER && ['admin', 'manager'].includes(CURRENT_USER.role);
      if (!isMgr) {
        mount.innerHTML = '<div class="brand-voice-card" style="padding:28px;text-align:center;color:var(--text-muted);">Chỉ Admin hoặc Manager mới có quyền quản lý Kho Token Tổng BM &amp; Định Tuyến Đa Dự Án.</div>';
        return;
      }
      _drawRoutingHubDom();
      loadRoutingHubData(true);
    }

    function _drawRoutingHubDom() {
      const mount = $('dbViewMount');
      if (!mount || CURRENT_PAGE !== 'routing_hub') return;
      const sum = ROUTING_HUB_CACHE.summary || STATE.asset_pool_summary || {};
      const assets = ROUTING_HUB_CACHE.assets || [];
      const bms = ROUTING_HUB_CACHE.meta_bms?.length ? ROUTING_HUB_CACHE.meta_bms : (STATE.meta_bms || []);
      const profiles = STATE.profiles || [];
      const devs = STATE.devices || [];

      const q = (ROUTING_SEARCH || '').trim().toLowerCase();
      const filteredAssets = assets.filter(a => {
        if (ROUTING_FILTER_MODE === 'unassigned' && a.assigned_profile_id) return false;
        if (ROUTING_FILTER_MODE === 'ai' && !(a.routing_mode === 'ai' && a.assigned_profile_id)) return false;
        if (ROUTING_FILTER_MODE === 'manual' && a.routing_mode !== 'manual') return false;
        if (['fb', 'threads', 'tiktok', 'ig'].includes(ROUTING_FILTER_MODE) && a.platform !== ROUTING_FILTER_MODE) return false;
        if (q) {
          const hay = `${a.platform} ${a.name} ${a.external_id || ''} ${a.url || ''} ${a.machine_name || ''} ${a.chrome_profile_name || ''} ${a.assigned_profile_name || ''} ${a.routing_reason || ''}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });

      const fbCnt = assets.filter(a => a.platform === 'fb').length;
      const thCnt = assets.filter(a => a.platform === 'threads').length;
      const ttCnt = assets.filter(a => a.platform === 'tiktok').length;

      const bmListHtml = bms.length ? bms.map(b => `
        <div class="routing-bm-row">
          <div style="min-width:0;flex:1;">
            <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">
              <strong style="font-size:13px;color:var(--text);">🔑 ${esc(b.label)}</strong>
              ${b.owner_name ? `<span class="pill" style="font-size:10.5px;color:#cbd5e1;">👤 ${esc(b.owner_name)}</span>` : ''}
              <code style="font-size:11px;color:#6ee7b7;background:rgba(16,185,129,0.12);padding:1px 6px;border-radius:4px;">${esc(b.token_preview || '***')}</code>
              <span class="pill fb" style="font-size:10.5px;">${Number(b.pages_count || 0)} Fanpage</span>
              ${b.token_kind === 'user_long_lived' || b.token_expires_at === 'never_page_tokens'
                ? `<span class="pill" style="font-size:10px;background:rgba(16,185,129,0.18);color:#6ee7b7;border:1px solid rgba(16,185,129,0.35);">♾️ Page Token Vĩnh Viễn</span>`
                : ''}
            </div>
            <div style="font-size:11px;color:var(--text-dim);margin-top:3px;">
              Đồng bộ cuối: ${b.last_synced_at ? esc(b.last_synced_at.replace('T', ' ').slice(0, 16)) : 'Chưa đồng bộ'}${b.app_id ? ` · App ID: <code>${esc(b.app_id)}</code>` : ''}
            </div>
          </div>
          <div style="display:flex;gap:6px;">
            <button type="button" class="btn-notion" style="padding:4px 9px;font-size:11.5px;color:#93c5fd;" onclick="syncExistingMetaBm('${esc(b.id)}')">🔄 Quét &amp; Chia lại</button>
            <button type="button" class="btn-notion danger" style="padding:4px 8px;font-size:11px;" onclick="deleteExistingMetaBm('${esc(b.id)}', '${esc(b.label)}')">Gỡ</button>
          </div>
        </div>
      `).join('') : '<div style="font-size:11.5px;color:var(--text-dim);padding:8px 10px;background:#12141e;border:1px dashed var(--border);border-radius:var(--radius-md);">Chưa gắn Facebook User Access Token nào. Dán 1 User Access Token ở trên để Server Xeon tự tách Page Token từng Fanpage &amp; đăng ngầm 24/7.</div>';

      const rowsHtml = filteredAssets.length ? filteredAssets.map(a => {
        const isManual = a.routing_mode === 'manual';
        const isAssigned = !!a.assigned_profile_id;
        const badgeCls = isManual ? 'manual' : (isAssigned ? 'ai' : 'unassigned');
        const badgeTxt = isManual
          ? '✋ Định tuyến tay (Khóa)'
          : (isAssigned ? `🤖 AI định tuyến (${Number(a.routing_confidence || 90)}%)` : '🟡 Chờ phân dự án');

        let sourceHtml = '';
        if (a.source === 'meta_bm_token') {
          sourceHtml = `<span style="color:#93c5fd;font-weight:600;">🔑 Meta BM Tổng</span>${a.category ? `<div style="font-size:10.5px;color:var(--text-dim);">${esc(a.category)}</div>` : ''}`;
        } else if (a.source === 'chrome_fleet_scan' || a.chrome_profile_dir || a.machine_name) {
          sourceHtml = `<span style="color:#c4b5fd;font-weight:600;">💻 ${esc(a.machine_name || 'Máy trạm')}</span><div style="font-size:10.5px;color:var(--text-dim);">Chrome: ${esc(a.chrome_profile_name || a.chrome_profile_dir || 'Default')}</div>`;
        } else {
          sourceHtml = `<span style="color:var(--text-muted);">📁 Kênh trong Dự án</span>`;
        }

        return `
          <tr>
            <td>
              <div style="display:flex;align-items:center;gap:8px;">
                <span class="pill ${esc(a.platform)}" style="flex-shrink:0;">${esc((a.platform || '').toUpperCase())}</span>
                <div style="min-width:0;">
                  <div style="font-weight:600;font-size:13px;color:var(--text);display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                    <span>${esc(a.name)}</span>
                    ${a.has_token ? `<span style="font-size:10px;padding:1px 6px;border-radius:999px;background:rgba(16,185,129,0.16);color:#6ee7b7;border:1px solid rgba(16,185,129,0.35);" title="Đã tự động tách Page Access Token con — đăng ngầm Graph API + First Comment không cần mở Chrome">🔑 Token con</span>` : ''}
                  </div>
                  <div style="font-size:11px;color:var(--text-dim);display:flex;gap:6px;align-items:center;">
                    ${a.external_id ? `<code>${esc(a.external_id)}</code>` : ''}
                    ${a.url ? `<a href="${esc(a.url)}" target="_blank" style="color:#60a5fa;text-decoration:none;">Mở kênh ↗</a>` : ''}
                  </div>
                </div>
              </div>
            </td>
            <td style="font-size:12px;">${sourceHtml}</td>
            <td>
              <div style="display:flex;flex-direction:column;gap:4px;align-items:flex-start;">
                <span class="routing-mode-badge ${badgeCls}">${badgeTxt}</span>
                <span style="font-size:11px;color:var(--text-muted);line-height:1.35;">${esc(a.routing_reason || '')}</span>
              </div>
            </td>
            <td style="min-width:230px;">
              <div style="display:flex;align-items:center;gap:6px;">
                <select class="filter-select" style="flex:1;font-size:12px;padding:5px 8px;border-color:${isManual ? 'rgba(168,85,247,0.55)' : (isAssigned ? 'rgba(16,185,129,0.35)' : 'rgba(245,158,11,0.5)')};" onchange="setManualAssetRoute('${esc(a.asset_key)}', this.value)" title="Đổi Dự án tại đây sẽ kích hoạt Khóa Tay (✋) để AI không bao giờ tự ghi đè trường hợp đặc biệt này">
                  <option value="" ${!a.assigned_profile_id ? 'selected' : ''}>-- Chưa gán Dự án --</option>
                  ${profiles.map(p => `<option value="${esc(p.id)}" ${a.assigned_profile_id === p.id ? 'selected' : ''}>📁 ${esc(p.name)}</option>`).join('')}
                </select>
                ${isManual ? `
                  <button type="button" class="btn-notion" style="padding:4px 7px;font-size:11px;color:#6ee7b7;white-space:nowrap;" title="Mở khóa tay và trả kênh này về cho AI tự định tuyến" onclick="unlockAssetBackToAi('${esc(a.asset_key)}')">
                    🤖 Trả AI
                  </button>
                ` : ''}
              </div>
            </td>
          </tr>
        `;
      }).join('') : `
        <tr>
          <td colspan="4" style="text-align:center;padding:30px;color:var(--text-dim);">
            Chưa có tài sản kênh nào khớp bộ lọc. Hãy dán <b>Token tổng Meta BM</b> hoặc bấm <b>📡 Quét 1 Loạt Mọi Chrome Profile</b> ở trên.
          </td>
        </tr>
      `;

      mount.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:14px;">
          <div class="fleet-subview-bar">
            <button type="button" class="btn-notion" onclick="selectFleetDeviceFromSidebar('', '')">
              🖥️ Máy Trạm &amp; Chrome Profiles (${devs.length})
            </button>
            <button type="button" class="btn-notion primary" style="background:rgba(168,85,247,0.28);border-color:rgba(168,85,247,0.6);color:#f3e8ff;" onclick="selectWorkspaceView('routing_hub')">
              🧠 Định Tuyến AI Đa Dự Án &amp; Kho Token Tổng BM (${Number(sum.total || 0)})
            </button>
            <button type="button" class="btn-notion" style="margin-left:auto;padding:5px 10px;font-size:11.5px;" onclick="selectWorkspaceView('home')">
              ← Về Catalogue Dự án
            </button>
          </div>

          <div class="home-kpi-grid" style="grid-template-columns:repeat(auto-fit,minmax(185px,1fr));">
            <div class="home-kpi-card clickable" onclick="ROUTING_FILTER_MODE='all';_drawRoutingHubDom()">
              <div class="kpi-top"><span>TỔNG TÀI SẢN KÊNH</span><i data-lucide="layers" style="color:#60a5fa;"></i></div>
              <div class="kpi-val" style="color:#60a5fa;">${Number(sum.total || 0)}</div>
              <div class="kpi-sub">${fbCnt} FB · ${thCnt} Threads · ${ttCnt} TikTok</div>
            </div>
            <div class="home-kpi-card clickable" onclick="ROUTING_FILTER_MODE='ai';_drawRoutingHubDom()">
              <div class="kpi-top"><span>🤖 AI TỰ ĐỊNH TUYẾN</span><i data-lucide="cpu" style="color:#34d399;"></i></div>
              <div class="kpi-val" style="color:#34d399;">${Number(sum.ai_routed || 0)}</div>
              <div class="kpi-sub">Tự khớp tên Brand &amp; từ khóa dự án</div>
            </div>
            <div class="home-kpi-card clickable" onclick="ROUTING_FILTER_MODE='manual';_drawRoutingHubDom()">
              <div class="kpi-top"><span>✋ ĐỊNH TUYẾN TAY (KHÓA)</span><i data-lucide="lock" style="color:#c084fc;"></i></div>
              <div class="kpi-val" style="color:#c084fc;">${Number(sum.manual_locked || 0)}</div>
              <div class="kpi-sub">Case đặc biệt — AI không bao giờ đè</div>
            </div>
            <div class="home-kpi-card clickable" onclick="ROUTING_FILTER_MODE='unassigned';_drawRoutingHubDom()">
              <div class="kpi-top"><span>🟡 CHỜ PHÂN LOẠI</span><i data-lucide="help-circle" style="color:#fbbf24;"></i></div>
              <div class="kpi-val" style="color:${Number(sum.unassigned || 0) > 0 ? '#fbbf24' : 'var(--text)'};">${Number(sum.unassigned || 0)}</div>
              <div class="kpi-sub">Kênh tên lạ chờ Anti hoặc Admin chốt</div>
            </div>
            <div class="home-kpi-card clickable" onclick="ROUTING_FILTER_MODE='fb';_drawRoutingHubDom()">
              <div class="kpi-top"><span>🔑 FANPAGE CÓ TOKEN CON</span><i data-lucide="key-round" style="color:#6ee7b7;"></i></div>
              <div class="kpi-val" style="color:#6ee7b7;">${Number(sum.tokenized_fb || 0)}</div>
              <div class="kpi-sub">Tách từ ${bms.length} System User Token BM</div>
            </div>
          </div>

          <div class="routing-deck-grid">
            <!-- CARD 1: CENTRAL META USER / BM MASTER TOKEN SPLITTER -->
            <div class="brand-voice-card" style="gap:10px;">
              <div>
                <h3 style="margin:0 0 4px 0;font-size:15px;font-weight:700;">🔑 1. Kho Facebook User Access Token (1 Token → Server Xeon Tự Tách &amp; Đăng 24/7)</h3>
                <div style="font-size:12px;color:var(--text-muted);line-height:1.45;">
                  Dán <b>1 User Access Token</b> (hoặc System User Token). Server Xeon tự gọi Graph API tách <b>Page Access Token con riêng từng Fanpage</b> và chia về từng Dự án. Nếu là Token ngắn hạn 1–2h, điền thêm <b>App ID + App Secret</b> bên dưới để Server tự đổi sang <b>Page Token Vĩnh Viễn ♾️</b>.
                </div>
              </div>
              <div style="display:grid;grid-template-columns:1fr 1.3fr auto;gap:8px;align-items:center;">
                <input id="bmInputLabel" class="brand-input" style="font-size:12px;" placeholder="Tên gợi nhớ (vd: FB Danny Tổng)">
                <input id="bmInputToken" type="password" class="brand-input" style="font-size:12px;" placeholder="Dán User Access Token (EAA...)">
                <button type="button" class="btn-notion primary" style="white-space:nowrap;font-size:12px;" onclick="connectAndSyncMetaBm()">
                  ⚡ Quét &amp; Chia Dự Án
                </button>
              </div>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;align-items:center;">
                <input id="bmInputAppId" class="brand-input" style="font-size:11.5px;" placeholder="Tùy chọn: Meta App ID (đổi sang Page Token Vĩnh Viễn)">
                <input id="bmInputAppSecret" type="password" class="brand-input" style="font-size:11.5px;" placeholder="Tùy chọn: Meta App Secret">
              </div>
              <div style="display:flex;flex-direction:column;gap:7px;">
                ${bmListHtml}
              </div>
            </div>

            <!-- CARD 2: BATCH MULTI-PROFILE CHROME SWEEP (THREADS / TIKTOK / FB) -->
            <div class="brand-voice-card" style="gap:10px;justify-content:space-between;">
              <div>
                <h3 style="margin:0 0 4px 0;font-size:15px;font-weight:700;">📡 2. Quét 1 Loạt Chrome Profile (Threads / TikTok) → Phân Trên Server</h3>
                <div style="font-size:12px;color:var(--text-muted);line-height:1.45;">
                  Extension + Local Bridge tự động quét <b>1 loạt tất cả Chrome Profile</b> (<code>Default</code>, <code>Profile 1..N</code>) trên máy trạm để gom toàn bộ <code>@threads</code>, <code>@tiktok</code>, Fanpage đẩy về Server. Server tự phân vào từng Dự án và <b>tự tách riêng luồng Comment Radar Threads &amp; Chỉ số Page</b> không bao giờ lẫn giữa Dự án 1 &amp; Dự án 2!
                </div>
              </div>
              <div style="display:flex;gap:8px;flex-wrap:wrap;">
                <button type="button" class="btn-notion primary" style="font-size:12px;padding:7px 12px;" onclick="triggerBatchFleetSweepAll()">
                  📡 Quét 1 Loạt Mọi Chrome Profile Ngay
                </button>
                <button type="button" class="btn-notion" style="font-size:12px;padding:7px 12px;color:#6ee7b7;border-color:rgba(16,185,129,0.4);" onclick="rerunServerAiRouting()">
                  🤖 Chạy Lại Định Tuyến AI
                </button>
              </div>
              <div style="font-size:11.5px;color:var(--text-dim);background:#12141e;border:1px solid var(--border-subtle);border-radius:var(--radius-md);padding:9px 11px;line-height:1.5;">
                💡 <b>Mẹo cho kênh tên đặc biệt:</b> Vào từng Dự án → <b>Kênh, Token &amp; Voice</b> điền <i>Từ khóa nhận diện AI</i>, hoặc nhắn Anti <code>"phân loại các kênh chưa rõ dự án"</code> (Anti dùng <code>hub_auto_route_assets</code>), hoặc chọn tay ở cột phải bên dưới để khóa cứng <b>✋</b>.
              </div>
            </div>
          </div>

          <!-- CARD 3: AI-FIRST + MANUAL OVERRIDE ROUTING MATRIX -->
          <div class="brand-voice-card" style="gap:12px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
              <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
                <button type="button" class="ch-plat-tab ${ROUTING_FILTER_MODE === 'all' ? 'active' : ''}" onclick="ROUTING_FILTER_MODE='all';_drawRoutingHubDom()">Tất cả (${assets.length})</button>
                <button type="button" class="ch-plat-tab ${ROUTING_FILTER_MODE === 'unassigned' ? 'active' : ''}" onclick="ROUTING_FILTER_MODE='unassigned';_drawRoutingHubDom()">🟡 Chưa rõ dự án (${Number(sum.unassigned || 0)})</button>
                <button type="button" class="ch-plat-tab ${ROUTING_FILTER_MODE === 'ai' ? 'active' : ''}" onclick="ROUTING_FILTER_MODE='ai';_drawRoutingHubDom()">🤖 AI định tuyến (${Number(sum.ai_routed || 0)})</button>
                <button type="button" class="ch-plat-tab ${ROUTING_FILTER_MODE === 'manual' ? 'active' : ''}" onclick="ROUTING_FILTER_MODE='manual';_drawRoutingHubDom()">✋ Định tuyến tay (${Number(sum.manual_locked || 0)})</button>
                <button type="button" class="ch-plat-tab ${ROUTING_FILTER_MODE === 'fb' ? 'active' : ''}" onclick="ROUTING_FILTER_MODE='fb';_drawRoutingHubDom()">📘 FB (${fbCnt})</button>
                <button type="button" class="ch-plat-tab ${ROUTING_FILTER_MODE === 'threads' ? 'active' : ''}" onclick="ROUTING_FILTER_MODE='threads';_drawRoutingHubDom()">🧵 Threads (${thCnt})</button>
                <button type="button" class="ch-plat-tab ${ROUTING_FILTER_MODE === 'tiktok' ? 'active' : ''}" onclick="ROUTING_FILTER_MODE='tiktok';_drawRoutingHubDom()">🎬 TikTok (${ttCnt})</button>
              </div>
              <input id="routingSearchInput" class="filter-select" style="width:230px;padding:5px 10px;font-size:12px;" placeholder="🔍 Tìm tên Page, @threads, máy..." value="${esc(ROUTING_SEARCH)}" oninput="ROUTING_SEARCH=this.value;_drawRoutingHubDom();const el=$('routingSearchInput');if(el){el.focus();el.setSelectionRange(el.value.length,el.value.length);}">
            </div>

            <div class="notion-table-wrap">
              <table class="notion-table">
                <thead>
                  <tr>
                    <th>Tài sản Kênh (Fanpage / @threads / @tiktok)</th>
                    <th>Nguồn quét</th>
                    <th>Trạng thái &amp; Lý do Định tuyến</th>
                    <th>Dự án đảm nhiệm (Chọn tay = Khóa ✋)</th>
                  </tr>
                </thead>
                <tbody>${rowsHtml}</tbody>
              </table>
            </div>
          </div>
        </div>
      `;
      refreshIcons();
    }

    window.connectAndSyncMetaBm = async () => {
      const label = ($('bmInputLabel')?.value || '').trim() || 'Facebook User Access Token';
      const access_token = ($('bmInputToken')?.value || '').trim();
      const app_id = ($('bmInputAppId')?.value || '').trim();
      const app_secret = ($('bmInputAppSecret')?.value || '').trim();
      if (!access_token) return toast('Hãy dán Facebook User Access Token (EAA...)!');
      try {
        toast('⏳ Server Xeon đang kết nối Meta Graph API & tách Page Token cho từng Fanpage...');
        const res = await req('/api/routing/bm', {
          method: 'POST',
          body: JSON.stringify({ label, access_token, app_id, app_secret, sync_now: true }),
        });
        if ($('bmInputToken')) $('bmInputToken').value = '';
        if ($('bmInputAppSecret')) $('bmInputAppSecret').value = '';
        const pagesCnt = res.sync?.pages_discovered || 0;
        const routedCnt = res.sync?.routing?.routed_count || 0;
        const ownerTxt = res.sync?.owner_name ? ` (TK: ${res.sync.owner_name})` : '';
        toast(`✅ Đã tách ${pagesCnt} Fanpage${ownerTxt} & chia ${routedCnt} kênh về các Dự án trên Server Xeon!`);
        await loadData();
        await loadRoutingHubData(true);
      } catch (e) { toast(e.message); }
    };

    window.syncExistingMetaBm = async bmId => {
      try {
        toast('🔄 Đang quét lại danh sách Fanpage từ Meta BM...');
        const res = await req(`/api/routing/bm/${encodeURIComponent(bmId)}/sync`, { method: 'POST', body: '{}' });
        toast(`✅ Đã đồng bộ ${res.pages_discovered || 0} Fanpage (AI chia ${res.routing?.routed_count || 0} kênh, giữ nguyên ${res.routing?.manual_locked_count || 0} khóa tay)!`);
        await loadData();
        await loadRoutingHubData(true);
      } catch (e) { toast(e.message); }
    };

    window.deleteExistingMetaBm = async (bmId, label) => {
      if (!confirm(`Gỡ kết nối BM "${label}" khỏi kho Token tổng? (Các kênh đã gắn trong Dự án vẫn được giữ nguyên)`)) return;
      try {
        await req(`/api/routing/bm/${encodeURIComponent(bmId)}`, { method: 'DELETE' });
        toast(`🗑️ Đã gỡ kết nối BM "${label}"`);
        await loadData();
        await loadRoutingHubData(true);
      } catch (e) { toast(e.message); }
    };

    window.triggerBatchFleetSweepAll = async () => {
      let localSwept = 0;
      toast('📡 Đang quét hàng loạt toàn bộ Chrome Profile & đẩy lên Server để AI phân dự án...');
      // 1. Direct local workstation sweep via Local Bridge (:8897 or :8896) if running on this machine
      for (const base of ['http://127.0.0.1:8897', 'http://127.0.0.1:8896']) {
        try {
          const r = await _fetchWithTimeout(`${base}/_local/batch-scan-all`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }, 3500);
          if (r && r.ok) {
            const d = await r.json();
            if (d && d.ok && Array.isArray(d.profiles) && d.profiles.length) {
              const ing = await req('/api/routing/ingest-fleet-scan', {
                method: 'POST',
                body: JSON.stringify({ profiles: d.profiles }),
              });
              localSwept = Number(ing.profiles_swept || d.profiles.length);
              break;
            }
          }
        } catch (_) {}
      }
      // 2. Also broadcast sweep_all_machine_profiles to all remote online Chrome Extension machines
      try {
        const remoteRes = await req('/api/routing/trigger-fleet-sweep', { method: 'POST', body: '{}' });
        const remCnt = Number(remoteRes.queued_machines || 0);
        if (localSwept > 0 || remCnt > 0) {
          toast(`✅ Đã quét ${localSwept ? `${localSwept} Chrome Profile máy này` : ''}${localSwept && remCnt ? ' + ' : ''}${remCnt ? `phát lệnh tới ${remCnt} máy trạm online` : ''} -> AI tự chia dự án!`);
        } else {
          toast(remoteRes.note || 'Chưa phát hiện máy trạm mở Local Bridge (:8897) hoặc Chrome Extension online.');
        }
        await loadData();
        if (CURRENT_PAGE === 'routing_hub') await loadRoutingHubData(true);
        if (remCnt > 0) {
          setTimeout(async () => {
            await loadData();
            if (CURRENT_PAGE === 'routing_hub') await loadRoutingHubData(true);
          }, 4500);
        }
      } catch (e) { toast(e.message); }
    };

    window.rerunServerAiRouting = async () => {
      try {
        const res = await req('/api/routing/assets/route', {
          method: 'POST',
          body: JSON.stringify({ rerun_ai: true }),
        });
        toast(`🤖 AI đã định tuyến tự động ${res.summary?.ai_routed || 0} kênh (tôn trọng ${res.summary?.manual_locked || 0} kênh khóa tay, còn ${res.summary?.unassigned || 0} kênh chờ gán)!`);
        await loadData();
        await loadRoutingHubData(true);
      } catch (e) { toast(e.message); }
    };

    window.setManualAssetRoute = async (assetKey, assignedProfileId) => {
      try {
        await req('/api/routing/assets/route', {
          method: 'POST',
          body: JSON.stringify({
            asset_key: assetKey,
            assigned_profile_id: assignedProfileId,
            routing_mode: 'manual',
          }),
        });
        toast(assignedProfileId ? '✋ Đã gán & khóa tay kênh vào Dự án (AI sẽ không tự ghi đè)!' : '✋ Đã gỡ kênh khỏi Dự án & khóa tay!');
        await loadData();
        await loadRoutingHubData(true);
      } catch (e) { toast(e.message); }
    };

    window.unlockAssetBackToAi = async assetKey => {
      try {
        await req('/api/routing/assets/route', {
          method: 'POST',
          body: JSON.stringify({
            asset_key: assetKey,
            assigned_profile_id: '',
            routing_mode: 'ai',
          }),
        });
        toast('🤖 Đã mở khóa tay & trả kênh về cho AI tự định tuyến!');
        await loadData();
        await loadRoutingHubData(true);
      } catch (e) { toast(e.message); }
    };

    // -----------------------------------------------------------------
    // 3 SPECIALIZED PLATFORM MODULES:
    //   1) MODULE FACEBOOK (Multi-Fanpage + Meta System User Token / Auto First Comment)
    //   2) MODULE THREADS LIVE (Chain Composer + Realtime Comment Radar + Auto-Pilot/Co-Pilot)
    //   3) MODULE TIKTOK & SHORT VIDEO (Eagle Local Video + Script/Caption + 1-Click FB Reels)
    // -----------------------------------------------------------------
    let FB_MOD_CHANNEL_FILTER = '';
    let FB_MOD_STATUS_FILTER = '';
    let FB_MOD_SEARCH = '';
    let FB_MOD_MONTH_FILTER = '__auto__'; // '__auto__' | 'all' | 'YYYY-MM' | 'unscheduled'
    let FB_MOD_SLOT_DATE = '';
    let FB_MOD_VIEW = 'table'; // 'table' | 'calendar' | 'inbox'
    let FB_MOD_SORT_COL = 'scheduled_date'; // 'ref_code' | 'channel' | 'scheduled_date' | 'status'
    let FB_MOD_SORT_DIR = 'desc'; // 'desc' | 'asc'
    let FB_MOD_PAGE_LIMIT = 45;
    const FB_EXPANDED_CAPTIONS = new Set();
    const FB_COLLAPSED_MONTHS = new Set();
    let _FB_SEARCH_TIMER = 0;

    function _normSmartVn(str) {
      return String(str || '')
        .toLowerCase()
        .normalize('NFD')
        .replace(/[\u0300-\u036f]/g, '')
        .replace(/đ/g, 'd')
        .replace(/\s+/g, ' ')
        .trim();
    }

    function _fbPostMonthKey(p) {
      const d = String(p?.scheduled_date || '').trim();
      if (/^\d{4}-\d{2}/.test(d)) return d.slice(0, 7);
      const u = String(p?.updated_at || '').trim();
      if (p?.status === 'posted' && /^\d{4}-\d{2}/.test(u)) return u.slice(0, 7);
      return 'unscheduled';
    }

    function _fmtMonthGroupTitle(ym) {
      if (ym === 'unscheduled') return 'Chưa đặt ngày đăng';
      const [yy, mm] = String(ym).split('-').map(Number);
      if (!yy || !mm) return ym;
      return `Tháng ${mm}/${yy}`;
    }

    function _matchPostSmartTokens(p, searchTokens, shop = null, chName = '') {
      if (!searchTokens || !searchTokens.length) return true;
      const pm = p?.platform_meta || {};
      const prof = shop || (STATE.profiles || []).find(x => x.id === p?.profile_id) || null;
      const resolvedCh = chName || ((prof?.channels || []).find(c => c.id === p?.channel_id) || {}).name || '';
      const refTxt = typeof _formatPostRef === 'function' ? _formatPostRef(p, prof) : (p?.ref_code || '');
      const thParts = Array.isArray(pm.thread_parts) ? pm.thread_parts.join(' ') : '';
      const hay = _normSmartVn([
        refTxt, p?.ref_code, p?.title, p?.caption, resolvedCh, prof?.name, p?.scheduled_date,
        pm.first_comment, pm.photo_brief, pm.video_script, pm.topic_tag, thParts,
        p?.cluster_id, p?.cluster_topic, p?.angle_note, p?.handoff_note, p?.owner_agent, p?.platform,
      ].filter(Boolean).join(' '));
      return searchTokens.every(tk => hay.includes(tk));
    }

    function _resolveSmartMonthFilter(posts, curFilter, hasActiveSearch, autoThreshold = 24) {
      const monthCountsMap = {};
      (posts || []).forEach(p => {
        const mk = _fbPostMonthKey(p);
        monthCountsMap[mk] = (monthCountsMap[mk] || 0) + 1;
      });
      const sortedMonthKeys = Object.keys(monthCountsMap).sort((a, b) => {
        if (a === 'unscheduled') return -1;
        if (b === 'unscheduled') return 1;
        return b.localeCompare(a);
      });
      const nowYm = new Date().toISOString().slice(0, 7);
      let effMonthFilter = curFilter || '__auto__';
      if (hasActiveSearch && effMonthFilter === '__auto__') {
        effMonthFilter = 'all';
      } else if (effMonthFilter === '__auto__') {
        if ((posts || []).length <= autoThreshold) {
          effMonthFilter = 'all';
        } else if (monthCountsMap[nowYm]) {
          effMonthFilter = nowYm;
        } else {
          const firstDated = sortedMonthKeys.find(k => k !== 'unscheduled');
          effMonthFilter = firstDated || 'all';
        }
      } else if (effMonthFilter !== 'all' && !monthCountsMap[effMonthFilter] && (posts || []).length > 0) {
        effMonthFilter = hasActiveSearch ? 'all' : (monthCountsMap[nowYm] ? nowYm : (sortedMonthKeys[0] || 'all'));
      }
      const filteredByMonth = effMonthFilter === 'all'
        ? (posts || [])
        : (posts || []).filter(p => _fbPostMonthKey(p) === effMonthFilter);
      return { monthCountsMap, sortedMonthKeys, effMonthFilter, nowYm, filteredByMonth };
    }

    window.hubNormSmartVn = _normSmartVn;
    window.hubPostMonthKey = _fbPostMonthKey;
    window.hubFmtMonthGroupTitle = _fmtMonthGroupTitle;
    window.hubMatchPostSmartTokens = _matchPostSmartTokens;
    window.hubResolveMonthFilter = _resolveSmartMonthFilter;

    window.onFbSmartSearchInput = val => {
      FB_MOD_SEARCH = String(val || '');
      FB_MOD_PAGE_LIMIT = 45;
      clearTimeout(_FB_SEARCH_TIMER);
      _FB_SEARCH_TIMER = setTimeout(() => {
        renderFacebookModuleView();
        const inp = $('fbSmartSearchInp');
        if (inp) {
          inp.focus();
          const len = inp.value.length;
          try { inp.setSelectionRange(len, len); } catch (_) {}
        }
      }, 110);
    };

    window.clearFbSmartSearch = () => {
      FB_MOD_SEARCH = '';
      FB_MOD_PAGE_LIMIT = 45;
      renderFacebookModuleView();
      $('fbSmartSearchInp')?.focus();
    };

    window.setFbMonthFilter = ym => {
      FB_MOD_MONTH_FILTER = ym || 'all';
      FB_MOD_PAGE_LIMIT = 45;
      if (ym && ym !== 'all' && ym !== '__auto__') FB_COLLAPSED_MONTHS.delete(ym);
      renderFacebookModuleView();
    };

    window.toggleFbMonthGroupCollapse = ym => {
      if (FB_COLLAPSED_MONTHS.has(ym)) FB_COLLAPSED_MONTHS.delete(ym);
      else FB_COLLAPSED_MONTHS.add(ym);
      renderFacebookModuleView();
    };

    window.toggleFbSortCol = col => {
      if (FB_MOD_SORT_COL === col) FB_MOD_SORT_DIR = FB_MOD_SORT_DIR === 'desc' ? 'asc' : 'desc';
      else {
        FB_MOD_SORT_COL = col;
        FB_MOD_SORT_DIR = 'desc';
      }
      renderFacebookModuleView();
    };

    window.toggleFbCaptionExpand = (postId, ev) => {
      if (ev) ev.stopPropagation();
      if (FB_EXPANDED_CAPTIONS.has(postId)) FB_EXPANDED_CAPTIONS.delete(postId);
      else FB_EXPANDED_CAPTIONS.add(postId);
      renderFacebookModuleView();
    };
    let TK_MOD_CHANNEL_FILTER = '';
    let TK_MOD_STATUS_FILTER = '';
    let TK_MOD_SEARCH = '';
    let TK_MOD_MONTH_FILTER = '__auto__';
    let TK_MOD_VIEW = 'list'; // 'list' | 'calendar'
    const TK_COLLAPSED_MONTHS = new Set();
    let _TK_SEARCH_TIMER = 0;

    let TH_MOD_CHANNEL_FILTER = '';
    let TH_MOD_STATUS_FILTER = '';
    let TH_MOD_SEARCH = '';
    let TH_MOD_MONTH_FILTER = '__auto__';
    const TH_COLLAPSED_MONTHS = new Set();
    let _TH_SEARCH_TIMER = 0;

    window.onTkSmartSearchInput = val => {
      TK_MOD_SEARCH = String(val || '');
      clearTimeout(_TK_SEARCH_TIMER);
      _TK_SEARCH_TIMER = setTimeout(() => {
        renderTiktokModuleView();
        const inp = $('tkSmartSearchInp');
        if (inp) {
          inp.focus();
          const len = inp.value.length;
          try { inp.setSelectionRange(len, len); } catch (_) {}
        }
      }, 110);
    };
    window.clearTkSmartSearch = () => {
      TK_MOD_SEARCH = '';
      renderTiktokModuleView();
      $('tkSmartSearchInp')?.focus();
    };
    window.setTkMonthFilter = ym => {
      TK_MOD_MONTH_FILTER = ym || 'all';
      if (ym && ym !== 'all' && ym !== '__auto__') TK_COLLAPSED_MONTHS.delete(ym);
      renderTiktokModuleView();
    };
    window.toggleTkMonthGroupCollapse = ym => {
      if (TK_COLLAPSED_MONTHS.has(ym)) TK_COLLAPSED_MONTHS.delete(ym);
      else TK_COLLAPSED_MONTHS.add(ym);
      renderTiktokModuleView();
    };

    window.onThSmartSearchInput = val => {
      TH_MOD_SEARCH = String(val || '');
      clearTimeout(_TH_SEARCH_TIMER);
      _TH_SEARCH_TIMER = setTimeout(() => {
        renderThreadsModuleView();
        const inp = $('thSmartSearchInp');
        if (inp) {
          inp.focus();
          const len = inp.value.length;
          try { inp.setSelectionRange(len, len); } catch (_) {}
        }
      }, 110);
    };
    window.clearThSmartSearch = () => {
      TH_MOD_SEARCH = '';
      renderThreadsModuleView();
      $('thSmartSearchInp')?.focus();
    };
    window.setThMonthFilter = ym => {
      TH_MOD_MONTH_FILTER = ym || 'all';
      if (ym && ym !== 'all' && ym !== '__auto__') TH_COLLAPSED_MONTHS.delete(ym);
      renderThreadsModuleView();
    };
    window.toggleThMonthGroupCollapse = ym => {
      if (TH_COLLAPSED_MONTHS.has(ym)) TH_COLLAPSED_MONTHS.delete(ym);
      else TH_COLLAPSED_MONTHS.add(ym);
      renderThreadsModuleView();
    };

    let THREADS_COMMENTS_CACHE = [];
    let THREADS_COMMENT_FILTER = 'pending'; // 'pending' | 'replied' | 'all'
    let THREADS_LOADING_PID = '';

    let FB_COMMENTS_CACHE = [];
    let FB_COMMENTS_PID = '';

    // =========================================================================
    // UNIFIED MULTI-PAGE FACEBOOK MESSENGER & COMMENT INBOX STATE (v17.1)
    // =========================================================================
    const FB_INBOX_STATE = {
      subMode: 'messenger', // 'messenger' | 'comments'
      filter: 'unanswered', // 'unanswered' | 'sla' | 'phone' | 'all'
      filterAutoInitializedPid: '',
      search: '',
      profileId: '',
      conversations: [],
      summary: { total: 0, unanswered: 0, sla_breached: 0, phone_leads: 0, by_channel: {} },
      selectedConvId: '',
      activeConvDetail: null,
      loadingList: false,
      loadingDetail: false,
      syncing: false,
      draftingAi: false,
      sending: false,
      draftsByConv: {},
      pendingImageByConv: {},
      aiHintByConv: {},
    };

    const _FBI_PAGE_PALETTE = ['#60a5fa', '#34d399', '#c084fc', '#fbbf24', '#f472b6', '#38bdf8', '#fb923c'];

    function _fbiPageColor(fbChannels, channelId) {
      const idx = Math.max(0, (fbChannels || []).findIndex(c => c.id === channelId));
      return _FBI_PAGE_PALETTE[idx % _FBI_PAGE_PALETTE.length];
    }

    function _fbiShortPageName(rawName) {
      const s = String(rawName || '').trim();
      if (!s) return 'Fanpage';
      let clean = s
        .replace(/^Nhà\s*thuốc\s*Khải\s*Hoàn\s*Skincare\s*[-–—]\s*Chăm\s*sóc\s*da\s*chuẩn\s*y\s*khoa\s*/i, '')
        .replace(/^Dược\s*mỹ\s*phẩm\s*[-–—]\s*/i, '')
        .replace(/^Nhà\s*Thuốc\s*Khải\s*Hoàn\s*[-–—]\s*/i, '')
        .replace(/^Nhà\s*thuốc\s*Khải\s*Hoàn\s+(?=Phan\s*Thiết)/i, 'Nhà thuốc ')
        .trim();
      if (!clean || clean.length < 3) clean = s;
      if (/^Phan\s*Thiết$/i.test(clean) && /Skincare/i.test(s)) return 'Skincare Phan Thiết';
      return clean.length > 26 ? clean.slice(0, 25) + '…' : clean;
    }

    function _fbiFormatWaitOrTime(conv) {
      if (conv.needs_reply) {
        const w = Number(conv.wait_minutes || 0);
        if (w < 1) return 'Vừa nhắn';
        if (w < 60) return `Chờ ${w}p`;
        const h = Math.floor(w / 60);
        if (h < 24) return `Chờ ${h}h${w % 60 ? `${w % 60}p` : ''}`;
        return `Chờ ${Math.floor(h / 24)} ngày`;
      }
      const raw = String(conv.updated_time || '');
      if (!raw) return '';
      try {
        const d = new Date(raw);
        if (Number.isNaN(d.getTime())) return raw.slice(5, 16);
        const now = new Date();
        const sameDay = d.toDateString() === now.toDateString();
        const hh = String(d.getHours()).padStart(2, '0');
        const mm = String(d.getMinutes()).padStart(2, '0');
        if (sameDay) return `${hh}:${mm}`;
        return `${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')} ${hh}:${mm}`;
      } catch (_) {
        return raw.slice(5, 16);
      }
    }

    function _fbiFormatBubbleTime(isoStr) {
      if (!isoStr) return '';
      try {
        const d = new Date(isoStr);
        if (Number.isNaN(d.getTime())) return '';
        const hh = String(d.getHours()).padStart(2, '0');
        const mm = String(d.getMinutes()).padStart(2, '0');
        const dd = String(d.getDate()).padStart(2, '0');
        const mo = String(d.getMonth() + 1).padStart(2, '0');
        return `${hh}:${mm} · ${dd}/${mo}`;
      } catch (_) {
        return '';
      }
    }

    function _updateFbInboxTabBadgeDom(pid) {
      const cntEl = $('fbInboxTabBadge');
      if (!cntEl) return;
      const msgPend = FB_INBOX_STATE.profileId === pid
        ? Number(FB_INBOX_STATE.summary?.unanswered || 0)
        : ((STATE.fb_inbox_sla?.waiting_threads || []).filter(t => !t.profile_id || t.profile_id === pid).length);
      const cmtPend = (FB_COMMENTS_PID === pid ? (FB_COMMENTS_CACHE || []) : [])
        .filter(c => c.status !== 'replied' && c.status !== 'ignored').length;
      const slaCnt = (STATE.fb_inbox_sla?.waiting_threads || []).filter(t => !t.profile_id || t.profile_id === pid).length;
      const tot = msgPend + cmtPend;
      cntEl.textContent = String(tot);
      cntEl.style.display = tot > 0 ? 'inline-flex' : 'none';
      cntEl.style.background = slaCnt > 0 ? 'rgba(239,68,68,0.28)' : 'rgba(59,130,246,0.22)';
      cntEl.style.color = slaCnt > 0 ? '#fca5a5' : '#93c5fd';
    }

    async function loadFbMessengerList(pid, showSpinner = true) {
      if (!pid) return;
      if (showSpinner) {
        FB_INBOX_STATE.loadingList = true;
        _paintFbUnifiedInboxWorkspace();
      }
      try {
        const qs = new URLSearchParams({
          profile_id: pid,
          channel_id: FB_MOD_CHANNEL_FILTER || '',
          filter: FB_INBOX_STATE.filter || 'all',
          q: FB_INBOX_STATE.search || '',
          limit: '100',
        });
        const res = await req(`/api/fb/inbox/conversations?${qs.toString()}`);
        FB_INBOX_STATE.profileId = pid;
        FB_INBOX_STATE.summary = res.summary || { total: 0, unanswered: 0, sla_breached: 0, phone_leads: 0, by_channel: {} };
        FB_INBOX_STATE.conversations = res.conversations || [];

        // Smart first-open default: if 'unanswered' has 0 items on first visit, automatically switch to 'all' so inbox never looks empty!
        if (FB_INBOX_STATE.filterAutoInitializedPid !== pid) {
          FB_INBOX_STATE.filterAutoInitializedPid = pid;
          if (FB_INBOX_STATE.filter === 'unanswered' && FB_INBOX_STATE.conversations.length === 0 && Number(FB_INBOX_STATE.summary.total || 0) > 0) {
            FB_INBOX_STATE.filter = 'all';
            FB_INBOX_STATE.loadingList = false;
            return loadFbMessengerList(pid, false);
          }
        }

        _updateFbInboxTabBadgeDom(pid);

        const list = FB_INBOX_STATE.conversations;
        const stillExists = list.some(c => c.conversation_id === FB_INBOX_STATE.selectedConvId);
        if (!stillExists) {
          FB_INBOX_STATE.selectedConvId = list[0]?.conversation_id || '';
          FB_INBOX_STATE.activeConvDetail = null;
        }
        FB_INBOX_STATE.loadingList = false;
        _paintFbUnifiedInboxWorkspace();

        if (FB_INBOX_STATE.selectedConvId && (!FB_INBOX_STATE.activeConvDetail || FB_INBOX_STATE.activeConvDetail.conversation_id !== FB_INBOX_STATE.selectedConvId)) {
          await selectFbMessengerConversation(FB_INBOX_STATE.selectedConvId, true);
        } else if (FB_INBOX_STATE.selectedConvId) {
          // Refresh open conversation quietly
          selectFbMessengerConversation(FB_INBOX_STATE.selectedConvId, false);
        }
      } catch (e) {
        FB_INBOX_STATE.loadingList = false;
        _paintFbUnifiedInboxWorkspace();
      }
    }

    window.selectFbMessengerConversation = async (convId, showLoading = true) => {
      if (!convId) return;
      // Preserve current textarea draft before switching
      const curTa = $('fbiReplyInput');
      if (curTa && FB_INBOX_STATE.selectedConvId) {
        FB_INBOX_STATE.draftsByConv[FB_INBOX_STATE.selectedConvId] = curTa.value;
      }
      FB_INBOX_STATE.selectedConvId = convId;
      if (showLoading) {
        FB_INBOX_STATE.loadingDetail = true;
        _paintFbUnifiedInboxWorkspace();
      }
      try {
        // First fast paint from cached SQLite messages (refresh=0), then background refresh=1 if needed
        const fast = await req(`/api/fb/inbox/conversations/${encodeURIComponent(convId)}?refresh=0`);
        if (fast.conversation && FB_INBOX_STATE.selectedConvId === convId) {
          FB_INBOX_STATE.activeConvDetail = fast.conversation;
          if (FB_INBOX_STATE.draftsByConv[convId] === undefined && fast.conversation.ai_draft_reply) {
            FB_INBOX_STATE.draftsByConv[convId] = fast.conversation.ai_draft_reply;
          }
          FB_INBOX_STATE.loadingDetail = false;
          _paintFbUnifiedInboxWorkspace(true);
        }
        const live = await req(`/api/fb/inbox/conversations/${encodeURIComponent(convId)}?refresh=1`);
        if (live.conversation && FB_INBOX_STATE.selectedConvId === convId) {
          const curTyping = $('fbiReplyInput')?.value;
          if (curTyping !== undefined) FB_INBOX_STATE.draftsByConv[convId] = curTyping;
          const prevCount = (FB_INBOX_STATE.activeConvDetail?.messages || []).length;
          const newCount = (live.conversation.messages || []).length;
          const prevUpd = FB_INBOX_STATE.activeConvDetail?.updated_time;
          FB_INBOX_STATE.activeConvDetail = live.conversation;
          // Update list item preview in-place
          const idx = FB_INBOX_STATE.conversations.findIndex(x => x.conversation_id === convId);
          if (idx >= 0) FB_INBOX_STATE.conversations[idx] = { ...FB_INBOX_STATE.conversations[idx], ...live.conversation };
          if (newCount !== prevCount || live.conversation.updated_time !== prevUpd) {
            _paintFbUnifiedInboxWorkspace(true);
          }
        }
      } catch (e) {
        FB_INBOX_STATE.loadingDetail = false;
        _paintFbUnifiedInboxWorkspace();
      }
    };

    window.syncFbUnifiedInboxNow = async (pid) => {
      const targetPid = pid || CURRENT_PAGE;
      if (!targetPid || FB_INBOX_STATE.syncing) return;
      FB_INBOX_STATE.syncing = true;
      _paintFbUnifiedInboxWorkspace();
      try {
        if (FB_INBOX_STATE.subMode === 'comments') {
          await syncFbGraphCommentsNow(targetPid);
        } else {
          const res = await req('/api/fb/inbox/sync', {
            method: 'POST',
            body: JSON.stringify({ profile_id: targetPid, channel_id: FB_MOD_CHANNEL_FILTER || '' }),
          });
          if (res.sla_snapshot) STATE.fb_inbox_sla = res.sla_snapshot;
          toast(`✅ Đã đồng bộ ${res.conversations_synced || 0} hội thoại Messenger từ ${res.pages_synced || 0} Fanpage!`);
          await loadFbMessengerList(targetPid, false);
        }
      } catch (e) {
        toast(`❌ ${e.message}`);
      } finally {
        FB_INBOX_STATE.syncing = false;
        if (SHOP_SUBTAB === 'mod_fb') renderFacebookModuleView();
      }
    };

    window.setFbInboxSubMode = (mode) => {
      FB_INBOX_STATE.subMode = mode === 'comments' ? 'comments' : 'messenger';
      _paintFbUnifiedInboxWorkspace();
      if (FB_INBOX_STATE.subMode === 'comments') {
        loadFbCommentsForShop(CURRENT_PAGE, true);
      } else {
        loadFbMessengerList(CURRENT_PAGE, FB_INBOX_STATE.conversations.length === 0);
      }
    };

    window.setFbInboxPageScope = (chId) => {
      FB_MOD_CHANNEL_FILTER = (FB_MOD_CHANNEL_FILTER === chId) ? '' : (chId || '');
      loadFbMessengerList(CURRENT_PAGE, true);
    };

    window.setFbInboxFilter = (f) => {
      FB_INBOX_STATE.filter = f || 'all';
      loadFbMessengerList(CURRENT_PAGE, true);
    };

    let _fbiSearchTimer = null;
    window.onFbInboxSearchInput = (val) => {
      FB_INBOX_STATE.search = val || '';
      clearTimeout(_fbiSearchTimer);
      _fbiSearchTimer = setTimeout(() => loadFbMessengerList(CURRENT_PAGE, false), 220);
    };

    window.onFbiReplyTextInput = (val) => {
      if (FB_INBOX_STATE.selectedConvId) {
        FB_INBOX_STATE.draftsByConv[FB_INBOX_STATE.selectedConvId] = val;
      }
    };

    window.onFbiReplyKeydown = (ev) => {
      if ((ev.ctrlKey || ev.metaKey) && ev.key === 'Enter') {
        ev.preventDefault();
        sendFbMessengerReplyNow();
      }
    };

    window.draftAiFbMessengerReply = async (presetHint = '') => {
      const cid = FB_INBOX_STATE.selectedConvId;
      if (!cid || FB_INBOX_STATE.draftingAi) return;
      const customHintInp = $('fbiAiHintInput');
      const effHint = (presetHint || (customHintInp ? customHintInp.value : '') || '').trim();
      FB_INBOX_STATE.draftingAi = true;
      const btn = $('btnFbiAiDraft');
      if (btn) { btn.disabled = true; btn.textContent = '⏳ AI Dược sĩ đang đọc hội thoại...'; }
      try {
        const res = await req(`/api/fb/inbox/conversations/${encodeURIComponent(cid)}/ai-draft`, {
          method: 'POST',
          body: JSON.stringify({ hint: effHint }),
        });
        if (res.reply_text) {
          FB_INBOX_STATE.draftsByConv[cid] = res.reply_text;
          const ta = $('fbiReplyInput');
          if (ta) {
            ta.value = res.reply_text;
            ta.focus();
          }
          toast(`✨ AI Dược sĩ (${res.model_used || 'LLM'}) đã soạn câu trả lời khớp ngữ cảnh & vai diễn Page!`);
        }
      } catch (e) {
        toast(`❌ ${e.message}`);
      } finally {
        FB_INBOX_STATE.draftingAi = false;
        if (btn) { btn.disabled = false; btn.textContent = '✨ AI Dược sĩ gợi ý'; }
      }
    };

    window.attachFbiReplyImage = async (fileList) => {
      const cid = FB_INBOX_STATE.selectedConvId;
      if (!cid || !fileList || !fileList.length) return;
      toast('⏳ Đang tải ảnh đính kèm...');
      try {
        const items = await _uploadMediaFilesSmart([fileList[0]]);
        if (items[0] && items[0].url) {
          FB_INBOX_STATE.pendingImageByConv[cid] = items[0];
          const curTa = $('fbiReplyInput');
          if (curTa) FB_INBOX_STATE.draftsByConv[cid] = curTa.value;
          _paintFbUnifiedInboxWorkspace(false);
          toast('📎 Đã đính kèm ảnh sẵn sàng gửi cho khách!');
        }
      } catch (e) { toast(`❌ Lỗi tải ảnh: ${e.message}`); }
    };

    window.clearFbiReplyImage = () => {
      const cid = FB_INBOX_STATE.selectedConvId;
      if (!cid) return;
      const curTa = $('fbiReplyInput');
      if (curTa) FB_INBOX_STATE.draftsByConv[cid] = curTa.value;
      delete FB_INBOX_STATE.pendingImageByConv[cid];
      _paintFbUnifiedInboxWorkspace(false);
    };

    window.sendFbMessengerReplyNow = async () => {
      const cid = FB_INBOX_STATE.selectedConvId;
      if (!cid || FB_INBOX_STATE.sending) return;
      const ta = $('fbiReplyInput');
      const txt = (ta ? ta.value : (FB_INBOX_STATE.draftsByConv[cid] || '')).trim();
      const imgItem = FB_INBOX_STATE.pendingImageByConv[cid] || null;
      if (!txt && !imgItem) {
        return toast('Nhập nội dung trả lời hoặc đính kèm ảnh trước khi gửi!');
      }
      FB_INBOX_STATE.sending = true;
      const sendBtn = $('btnFbiSendNow');
      if (sendBtn) { sendBtn.disabled = true; sendBtn.textContent = '⏳ Đang gửi...'; }
      try {
        const res = await req(`/api/fb/inbox/conversations/${encodeURIComponent(cid)}/send`, {
          method: 'POST',
          body: JSON.stringify({ message_text: txt, image_media: imgItem }),
        });
        delete FB_INBOX_STATE.draftsByConv[cid];
        delete FB_INBOX_STATE.pendingImageByConv[cid];
        if (res.sla_snapshot) STATE.fb_inbox_sla = res.sla_snapshot;
        if (res.conversation) {
          FB_INBOX_STATE.activeConvDetail = res.conversation;
        }
        toast('🚀 Đã gửi tin nhắn trực tiếp cho khách qua Messenger API!');
        await loadFbMessengerList(CURRENT_PAGE, false);
        // Re-render header SLA corner pill cleanly if SLA count changed
        renderFacebookModuleView();
      } catch (e) {
        toast(`❌ ${e.message}`);
        if (sendBtn) { sendBtn.disabled = false; sendBtn.textContent = 'Gửi tin nhắn ↵'; }
      } finally {
        FB_INBOX_STATE.sending = false;
      }
    };

    window.markFbConversationResolved = async (convId, resolvedFlag = true) => {
      const cid = convId || FB_INBOX_STATE.selectedConvId;
      if (!cid) return;
      try {
        const res = await req(`/api/fb/inbox/conversations/${encodeURIComponent(cid)}/resolve`, {
          method: 'POST',
          body: JSON.stringify({ resolved: Boolean(resolvedFlag) }),
        });
        if (res.sla_snapshot) STATE.fb_inbox_sla = res.sla_snapshot;
        if (res.conversation && FB_INBOX_STATE.selectedConvId === cid) {
          FB_INBOX_STATE.activeConvDetail = res.conversation;
        }
        toast(resolvedFlag ? '✓ Đã đánh dấu hoàn tất hội thoại (gỡ khỏi hàng chờ & cảnh báo SLA)!' : '↩ Đã đưa hội thoại trở lại danh sách Cần trả lời.');
        await loadFbMessengerList(CURRENT_PAGE, false);
        renderFacebookModuleView();
      } catch (e) {
        toast(`❌ ${e.message}`);
      }
    };

    window.copyFbiCustomerPhone = async (phoneStr, ev = null) => {
      if (ev) ev.stopPropagation();
      if (!phoneStr) return;
      try {
        await navigator.clipboard.writeText(phoneStr);
        toast(`📞 Đã copy SĐT khách: ${phoneStr}`);
      } catch (_) {
        toast(`SĐT khách: ${phoneStr}`);
      }
    };

    function _paintFbUnifiedInboxWorkspace(scrollChatToBottom = false) {
      const mount = $('fbUnifiedInboxMount');
      if (!mount) return;
      const shop = (STATE.profiles || []).find(x => x.id === CURRENT_PAGE);
      if (!shop) return;
      const fbChannels = _sortChannelsLogical((shop.channels || []).filter(c => c.platform === 'fb' && c.active !== false), STATE.all_posts || []);
      const tokenizedCnt = fbChannels.filter(c => c.has_token && c.page_id).length;
      const sum = FB_INBOX_STATE.summary || { total: 0, unanswered: 0, sla_breached: 0, phone_leads: 0, by_channel: {} };
      const byCh = sum.by_channel || {};
      const cmtPendCnt = (FB_COMMENTS_PID === shop.id ? (FB_COMMENTS_CACHE || []) : [])
        .filter(c => c.status !== 'replied' && c.status !== 'ignored').length;

      // Preserve active search input focus if user is typing
      const activeElId = document.activeElement?.id || '';
      const selStart = document.activeElement?.selectionStart ?? null;

      // 1. Top Control Bar: Sub-mode Switcher + Color-coded Multi-Page Pills + Live Sync
      const pagePillsHtml = fbChannels.filter(c => c.has_token && c.page_id).map(ch => {
        const col = _fbiPageColor(fbChannels, ch.id);
        const chStat = byCh[ch.id] || { total: 0, unanswered: 0, sla: 0 };
        const isAct = FB_MOD_CHANNEL_FILTER === ch.id;
        return `
          <button type="button" class="fbi-page-pill ${isAct ? 'active' : ''}" onclick="setFbInboxPageScope('${esc(ch.id)}')" data-tip="${esc(ch.name)}${ch.persona ? ' · ' + esc(ch.persona) : ''}">
            <span style="width:7px;height:7px;border-radius:50%;background:${col};flex-shrink:0;"></span>
            <span>${esc(_fbiShortPageName(ch.name))}</span>
            ${chStat.unanswered > 0
              ? `<span style="padding:0 6px;border-radius:99px;font-size:10.5px;font-weight:700;background:${chStat.sla > 0 ? 'rgba(239,68,68,0.26)' : 'rgba(59,130,246,0.24)'};color:${chStat.sla > 0 ? '#fca5a5' : '#bfdbfe'};">${chStat.unanswered}</span>`
              : `<span style="font-size:10.5px;color:#64748b;">${chStat.total}</span>`}
          </button>
        `;
      }).join('');

      const topBarHtml = `
        <div class="fbi-topbar" style="flex-wrap:nowrap;align-items:flex-start;">
          <div style="flex:1;min-width:0;display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <div class="mp-seg" style="flex-shrink:0;">
              <button type="button" class="mp-seg-btn ${FB_INBOX_STATE.subMode === 'messenger' ? 'active' : ''}" onclick="setFbInboxSubMode('messenger')" style="display:inline-flex;align-items:center;gap:6px;">
                <span>💬 Hộp thư Messenger</span>
                ${sum.unanswered > 0 ? `<span style="padding:0 6px;border-radius:99px;font-size:10.5px;font-weight:700;background:${sum.sla_breached > 0 ? 'rgba(239,68,68,0.3)' : 'rgba(255,255,255,0.16)'};color:${sum.sla_breached > 0 ? '#fecaca' : '#fff'};">${sum.unanswered}</span>` : ''}
              </button>
              <button type="button" class="mp-seg-btn ${FB_INBOX_STATE.subMode === 'comments' ? 'active' : ''}" onclick="setFbInboxSubMode('comments')" style="display:inline-flex;align-items:center;gap:6px;">
                <span>💭 Bình luận Bài &amp; Reels</span>
                ${cmtPendCnt > 0 ? `<span style="padding:0 6px;border-radius:99px;font-size:10.5px;font-weight:700;background:rgba(59,130,246,0.28);color:#bfdbfe;">${cmtPendCnt}</span>` : ''}
              </button>
            </div>

            ${FB_INBOX_STATE.subMode === 'messenger' && tokenizedCnt > 0 ? `
              <div class="fbi-page-pills">
                <button type="button" class="fbi-page-pill ${!FB_MOD_CHANNEL_FILTER ? 'active' : ''}" onclick="setFbInboxPageScope('')">
                  <span>Tất cả ${tokenizedCnt} Page</span>
                  <span style="font-size:10.5px;color:${sum.unanswered > 0 ? '#93c5fd' : '#64748b'};">${sum.unanswered > 0 ? `${sum.unanswered} chờ` : sum.total}</span>
                </button>
                ${pagePillsHtml}
              </div>
            ` : ''}
          </div>

          <div style="display:flex;align-items:center;gap:7px;flex-shrink:0;">
            <button type="button" class="fb-card-btn" style="padding:5px 11px;font-size:11.8px;color:#93c5fd;border-color:rgba(59,130,246,0.35);white-space:nowrap;" onclick="syncFbUnifiedInboxNow('${esc(shop.id)}')" ${FB_INBOX_STATE.syncing ? 'disabled' : ''}>
              ${FB_INBOX_STATE.syncing ? '⏳ Đang kéo tin mới...' : '🔄 Đồng bộ tin mới'}
            </button>
          </div>
        </div>
      `;

      if (tokenizedCnt === 0) {
        mount.innerHTML = `
          <div class="fbi-shell">
            ${topBarHtml}
            <div style="padding:42px 20px;text-align:center;color:#94a3b8;font-size:13px;">
              Dự án chưa có Fanpage nào gắn Access Token. Bấm <b>🔑 Nạp Token</b> ở thanh trên để quản lý &amp; trả lời tập trung tin nhắn của toàn bộ Fanpage.
            </div>
          </div>
        `;
        return;
      }

      // MODE B: COMMENTS VIEW
      if (FB_INBOX_STATE.subMode === 'comments') {
        mount.innerHTML = `
          <div class="fbi-shell">
            ${topBarHtml}
            <div style="padding:14px 16px;display:flex;flex-direction:column;gap:10px;">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
                <div style="font-size:12.5px;color:#94a3b8;">Server Xeon tự quét bình luận trên Bài viết &amp; Reels từ ${tokenizedCnt} Fanpage, tự ẩn bình luận chứa SĐT khách và hỗ trợ AI Dược sĩ trả lời qua Graph API.</div>
              </div>
              <div id="fbInboxListMount" style="display:flex;flex-direction:column;gap:8px;"></div>
            </div>
          </div>
        `;
        _paintFbCommentsSection(shop.id);
        return;
      }

      // MODE A: 2-PANE UNIFIED MULTI-PAGE MESSENGER WORKSPACE
      const list = FB_INBOX_STATE.conversations || [];
      const activeConv = (FB_INBOX_STATE.activeConvDetail && FB_INBOX_STATE.activeConvDetail.conversation_id === FB_INBOX_STATE.selectedConvId)
        ? FB_INBOX_STATE.activeConvDetail
        : (list.find(c => c.conversation_id === FB_INBOX_STATE.selectedConvId) || null);

      const rowsHtml = FB_INBOX_STATE.loadingList
        ? `<div style="padding:32px 14px;text-align:center;color:#94a3b8;font-size:12.5px;">⏳ Đang tải hộp thư đa Page...</div>`
        : (list.length ? list.map(c => {
            const isSel = c.conversation_id === FB_INBOX_STATE.selectedConvId;
            const pCol = _fbiPageColor(fbChannels, c.channel_id);
            const shortPg = _fbiShortPageName(c.channel_name);
            const timeBadge = _fbiFormatWaitOrTime(c);
            const timeColor = c.is_sla_breached ? '#fca5a5' : (c.needs_reply ? '#fcd34d' : '#64748b');
            const initials = _avatarInitials(c.customer_name);
            return `
              <div class="fbi-thread-row ${isSel ? 'active' : ''}" onclick="selectFbMessengerConversation('${esc(c.conversation_id)}', false)">
                <div style="position:relative;width:38px;height:38px;border-radius:50%;background:#1e2638;border:1px solid rgba(255,255,255,0.1);color:#e2e8f0;font-size:12.5px;font-weight:700;display:flex;align-items:center;justify-content:center;flex-shrink:0;margin-top:1px;">
                  ${esc(initials)}
                  ${c.needs_reply ? `<span style="position:absolute;right:-1px;bottom:-1px;width:10px;height:10px;border-radius:50%;background:${c.is_sla_breached ? '#ef4444' : '#3b82f6'};border:2px solid #0c0f17;"></span>` : ''}
                </div>
                <div style="min-width:0;flex:1;display:flex;flex-direction:column;gap:3px;">
                  <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
                    <strong style="font-size:13.3px;color:${c.needs_reply ? '#ffffff' : '#cbd5e1'};font-weight:${c.needs_reply ? '700' : '600'};white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(c.customer_name)}</strong>
                    <span style="font-size:11px;font-weight:600;color:${timeColor};flex-shrink:0;">${esc(timeBadge)}</span>
                  </div>
                  <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;">
                    <span style="display:inline-flex;align-items:center;gap:4px;font-size:10.8px;font-weight:600;color:#cbd5e1;padding:1px 7px;border-radius:99px;background:rgba(255,255,255,0.05);" title="${esc(c.channel_name)}">
                      <span style="width:6px;height:6px;border-radius:50%;background:${pCol};"></span>
                      ${esc(shortPg)}
                    </span>
                    ${c.detected_phone ? `<span onclick="copyFbiCustomerPhone('${esc(c.detected_phone)}', event)" style="font-size:10.5px;font-weight:700;padding:1px 6px;border-radius:99px;background:rgba(16,185,129,0.18);color:#6ee7b7;" title="Bấm để copy SĐT">📞 ${esc(c.detected_phone)}</span>` : ''}
                    ${!c.within_24h && c.needs_reply ? `<span style="font-size:10px;color:#94a3b8;" title="Tin cuối cách đây >24h">&gt;24h</span>` : ''}
                  </div>
                  <div style="font-size:12.2px;color:${c.needs_reply ? '#cbd5e1' : '#64748b'};white-space:nowrap;overflow:hidden;text-overflow:ellipsis;line-height:1.38;">
                    ${!c.last_sender_is_customer ? '<span style="color:#60a5fa;">Page: </span>' : ''}${esc(c.last_message || '(Hội thoại)')}
                  </div>
                </div>
              </div>
            `;
          }).join('') : `
            <div style="padding:36px 16px;text-align:center;color:#94a3b8;font-size:12.5px;line-height:1.55;">
              ${FB_INBOX_STATE.filter === 'unanswered'
                ? '🎉 Tuyệt vời! Không còn khách nào đang chờ trả lời trong bộ lọc này.<br><button type="button" class="btn-notion" style="margin-top:10px;font-size:11.5px;" onclick="setFbInboxFilter(\'all\')">Xem tất cả hội thoại gần đây</button>'
                : 'Chưa có hội thoại nào khớp bộ lọc. Bấm <b>🔄 Đồng bộ tin mới</b> để kéo từ Meta API.'}
            </div>
          `);

      let rightChatHtml = '';
      if (!activeConv) {
        rightChatHtml = `
          <div style="flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:32px;text-align:center;color:#64748b;gap:8px;">
            <div style="font-size:28px;opacity:0.7;">💬</div>
            <div style="font-size:14px;font-weight:600;color:#cbd5e1;">Chọn một hội thoại bên trái để xem lịch sử &amp; trả lời nhanh</div>
            <div style="font-size:12.5px;max-width:390px;line-height:1.5;">Quản lý tập trung toàn bộ Fanpage trong dự án · AI Dược sĩ tự đọc 12 tin nhắn gần nhất để soạn gợi ý đúng vai diễn từng Page.</div>
          </div>
        `;
      } else {
        const chObj = fbChannels.find(c => c.id === activeConv.channel_id) || null;
        const pCol = _fbiPageColor(fbChannels, activeConv.channel_id);
        const msgs = Array.isArray(activeConv.messages) ? activeConv.messages : [];
        const curDraft = FB_INBOX_STATE.draftsByConv[activeConv.conversation_id] ?? activeConv.ai_draft_reply ?? '';
        const pendingImg = FB_INBOX_STATE.pendingImageByConv[activeConv.conversation_id] || null;

        const transcriptHtml = FB_INBOX_STATE.loadingDetail && !msgs.length
          ? `<div style="margin:auto;color:#94a3b8;font-size:13px;">⏳ Đang tải nội dung cuộc trò chuyện...</div>`
          : (msgs.length ? msgs.map(m => {
              const isPage = Boolean(m.is_page);
              const atts = Array.isArray(m.attachments) ? m.attachments : [];
              const attsHtml = atts.map(a => {
                if (a.type === 'sticker') {
                  return `<img src="${esc(a.url)}" alt="Sticker" style="width:68px;height:68px;object-fit:contain;margin-top:3px;">`;
                }
                if (a.type === 'image') {
                  const fullU = a.url || a.preview_url || '';
                  const prevU = a.preview_url || fullU;
                  return `<img src="${esc(prevU)}" alt="${esc(a.name || 'Ảnh')}" loading="lazy" onload="const sc=document.getElementById('fbiTranscriptScroll');if(sc&&sc.dataset.pinBottom==='1')sc.scrollTop=sc.scrollHeight;" onclick="openMediaLightbox('${esc(fullU)}','${esc(activeConv.customer_name)}')" style="max-width:230px;max-height:230px;border-radius:11px;cursor:zoom-in;border:1px solid rgba(255,255,255,0.12);display:block;margin-top:3px;">`;
                }
                if (a.type === 'video' && a.url) {
                  return `<video src="${esc(a.url)}" controls playsinline preload="metadata" style="max-width:250px;max-height:240px;border-radius:11px;background:#000;display:block;margin-top:3px;"></video>`;
                }
                if (a.url) {
                  return `<a href="${esc(a.url)}" target="_blank" style="font-size:12px;color:#93c5fd;text-decoration:underline;">📎 ${esc(a.name || 'Tệp đính kèm')}</a>`;
                }
                return '';
              }).join('');

              return `
                <div class="fbi-msg-row ${isPage ? 'page' : 'customer'}">
                  ${m.text ? `<div class="fbi-bubble">${_formatSocialRichHtml(m.text, isPage ? '#bfdbfe' : '#60a5fa')}</div>` : ''}
                  ${attsHtml}
                  <span style="font-size:10.5px;color:#64748b;padding:0 4px;">${isPage ? 'Page' : esc(activeConv.customer_name)} · ${esc(_fbiFormatBubbleTime(m.created_time))}</span>
                </div>
              `;
            }).join('') : `<div style="margin:auto;color:#64748b;font-size:12.5px;">Chưa có tin nhắn văn bản hiển thị trong hội thoại này.</div>`);

        rightChatHtml = `
          <div class="fbi-chat-head" style="flex-wrap:nowrap;">
            <div style="flex:1;min-width:0;display:flex;align-items:center;gap:10px;">
              <div style="width:38px;height:38px;border-radius:50%;background:linear-gradient(135deg,#1e3a8a,#2563eb);color:#fff;font-size:13px;font-weight:800;display:flex;align-items:center;justify-content:center;flex-shrink:0;">
                ${esc(_avatarInitials(activeConv.customer_name))}
              </div>
              <div style="flex:1;min-width:0;">
                <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                  <strong style="font-size:14.5px;color:#f8fafc;">${esc(activeConv.customer_name)}</strong>
                  ${activeConv.detected_phone ? `<button type="button" class="fb-card-btn" style="padding:2px 8px;font-size:11px;color:#6ee7b7;border-color:rgba(16,185,129,0.4);background:rgba(16,185,129,0.12);" onclick="copyFbiCustomerPhone('${esc(activeConv.detected_phone)}', event)">📞 Copy ${esc(activeConv.detected_phone)}</button>` : ''}
                </div>
                <div style="display:flex;align-items:center;gap:6px;font-size:11.8px;color:#94a3b8;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
                  <span style="display:inline-flex;align-items:center;gap:5px;color:#cbd5e1;font-weight:600;min-width:0;overflow:hidden;text-overflow:ellipsis;" data-tip="${esc(activeConv.channel_name)}${chObj?.persona ? ' · ' + esc(chObj.persona) : ''}">
                    <span style="width:7px;height:7px;border-radius:50%;background:${pCol};flex-shrink:0;"></span>
                    <span style="overflow:hidden;text-overflow:ellipsis;">${esc(_fbiShortPageName(activeConv.channel_name))}</span>
                  </span>
                  <span style="flex-shrink:0;">·</span>
                  ${activeConv.within_24h
                    ? `<span style="color:#6ee7b7;flex-shrink:0;">● Cửa sổ 24h mở (Gửi thẳng qua API)</span>`
                    : `<span style="color:#fcd34d;flex-shrink:0;" data-tip="Tin nhắn cuối đã quá 24h — nếu Meta chặn gửi API, bấm Mở Meta Suite bên phải">● Quá 24h</span>`}
                </div>
              </div>
            </div>

            <div style="display:flex;align-items:center;gap:6px;flex-shrink:0;">
              ${activeConv.needs_reply
                ? `<button type="button" class="fb-card-btn" style="padding:5px 10px;font-size:11.5px;color:#6ee7b7;border-color:rgba(16,185,129,0.35);background:rgba(16,185,129,0.08);" onclick="markFbConversationResolved('${esc(activeConv.conversation_id)}', true)" data-tip="Khách nhắn 'cảm ơn/ok' hoặc đã gọi Zalo xong — bấm để gỡ khỏi danh sách Cần trả lời &amp; cảnh báo SLA">✓ Đã xong</button>`
                : (activeConv.is_resolved
                    ? `<button type="button" class="fb-card-btn" style="padding:5px 10px;font-size:11.5px;" onclick="markFbConversationResolved('${esc(activeConv.conversation_id)}', false)">↩ Đánh dấu cần rep</button>`
                    : '')}
              <button type="button" class="fb-card-btn" style="padding:5px 9px;font-size:11.5px;" onclick="selectFbMessengerConversation('${esc(activeConv.conversation_id)}', true)" data-tip="Làm mới 30 tin nhắn gần nhất">🔄</button>
              ${activeConv.inbox_url ? `<a href="${esc(activeConv.inbox_url)}" target="_blank" class="fb-card-btn" style="padding:5px 10px;font-size:11.5px;text-decoration:none;color:#93c5fd;">Meta Suite ↗</a>` : ''}
            </div>
          </div>

          <div id="fbiTranscriptScroll" class="fbi-transcript" data-pin-bottom="1">
            ${transcriptHtml}
          </div>

          <div class="fbi-composer">
            <!-- ROW 1: AI PHARMACIST CO-PILOT & 1-TAP INTENT CHIPS -->
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              <button type="button" id="btnFbiAiDraft" class="fb-card-btn" style="padding:4px 11px;font-size:11.8px;font-weight:600;color:#e9d5ff;border-color:rgba(192,132,252,0.45);background:rgba(147,51,234,0.18);" onclick="draftAiFbMessengerReply('')">
                ✨ AI Dược sĩ gợi ý
              </button>
              <button type="button" class="fbi-quick-chip" onclick="draftAiFbMessengerReply('Trả lời khách ấm áp và mời khách gửi ảnh vùng da cam thường để Dược sĩ xem kỹ 1:1')">Xin ảnh da mộc</button>
              <button type="button" class="fbi-quick-chip" onclick="draftAiFbMessengerReply('Tư vấn đúng trọng tâm câu hỏi của khách, báo khoảng giá minh bạch nhẹ nhàng và hỏi nhu cầu')">Tư vấn &amp; báo giá</button>
              <button type="button" class="fbi-quick-chip" onclick="draftAiFbMessengerReply('Hỏi khách hiện ở nhà đang bôi kem/sữa rửa mặt gì để Dược sĩ tránh kê trùng hoạt chất')">Hỏi đồ đang bôi</button>
              <button type="button" class="fbi-quick-chip" onclick="draftAiFbMessengerReply('Mời khách đặt khung giờ ghé trực tiếp Nhà thuốc & Spa Khải Hoàn 01 Vạn Thuỷ Tú, Phan Thiết để Dược sĩ soi da')">Chốt lịch ghé tiệm</button>
              <input id="fbiAiHintInput" class="brand-input" style="flex:1;min-width:170px;padding:4px 9px;font-size:11.8px;background:#0a0d14;" placeholder="Hoặc gõ ý ngắn cho AI (vd: báo còn hàng 385k, hỏi sáng hay chiều ghé) rồi Enter..." onkeydown="if(event.key==='Enter'){event.preventDefault();draftAiFbMessengerReply(this.value);}">
            </div>

            ${pendingImg ? `
              <div style="display:inline-flex;align-items:center;gap:8px;padding:5px 10px;border-radius:8px;background:#0b0e16;border:1px solid rgba(96,165,250,0.35);align-self:flex-start;">
                <img src="${esc(pendingImg.url)}" alt="" style="width:38px;height:38px;border-radius:5px;object-fit:cover;">
                <span style="font-size:11.8px;color:#cbd5e1;">📎 ${esc(pendingImg.filename || 'Ảnh gửi kèm')}</span>
                <button type="button" class="btn-notion danger" style="padding:1px 6px;font-size:10.5px;" onclick="clearFbiReplyImage()">✕</button>
              </div>
            ` : ''}

            <!-- ROW 2: MANUAL / EDITABLE REPLY INPUT + SEND -->
            <textarea id="fbiReplyInput" class="native-block-textarea" rows="3" style="font-size:13.8px;line-height:1.5;background:#0a0d14;min-height:74px;resize:vertical;" placeholder="Gõ trả lời trực tiếp hoặc bấm ✨ AI Dược sĩ gợi ý rồi chỉnh lại... (Ctrl + Enter để gửi ngay)" oninput="onFbiReplyTextInput(this.value)" onkeydown="onFbiReplyKeydown(event)">${esc(curDraft)}</textarea>

            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
              <div style="display:flex;align-items:center;gap:8px;">
                <label class="fb-card-btn" style="padding:5px 10px;font-size:11.5px;cursor:pointer;margin:0;">
                  📎 Đính ảnh
                  <input type="file" accept="image/*" style="display:none;" onchange="attachFbiReplyImage(this.files)">
                </label>
                <span style="font-size:11.2px;color:#64748b;">Nhấn <kbd style="padding:1px 5px;border-radius:4px;background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.1);font-size:10.5px;">Ctrl + Enter</kbd> để gửi nhanh</span>
              </div>
              <button type="button" id="btnFbiSendNow" class="mp-cta-btn" style="padding:7px 18px;font-size:12.8px;font-weight:600;" onclick="sendFbMessengerReplyNow()" ${FB_INBOX_STATE.sending ? 'disabled' : ''}>
                ${FB_INBOX_STATE.sending ? '⏳ Đang gửi...' : 'Gửi tin nhắn ↵'}
              </button>
            </div>
          </div>
        `;
      }

      mount.innerHTML = `
        <div class="fbi-shell">
          ${topBarHtml}
          <div class="fbi-split">
            <!-- LEFT PANE: FILTERABLE MULTI-PAGE CONVERSATION LIST -->
            <div class="fbi-list-pane">
              <div class="fbi-list-controls">
                <div style="display:flex;gap:4px;flex-wrap:wrap;">
                  <button type="button" class="fb-filter-chip ${FB_INBOX_STATE.filter === 'unanswered' ? 'active' : ''}" style="padding:3px 8px;font-size:11.2px;" onclick="setFbInboxFilter('unanswered')">
                    Cần trả lời <span class="cnt">${sum.unanswered}</span>
                  </button>
                  <button type="button" class="fb-filter-chip ${FB_INBOX_STATE.filter === 'sla' ? 'active' : ''}" style="padding:3px 8px;font-size:11.2px;${sum.sla_breached > 0 ? 'color:#fca5a5;' : ''}" onclick="setFbInboxFilter('sla')">
                    Trễ &gt;10p <span class="cnt">${sum.sla_breached}</span>
                  </button>
                  ${sum.phone_leads > 0 ? `
                    <button type="button" class="fb-filter-chip ${FB_INBOX_STATE.filter === 'phone' ? 'active' : ''}" style="padding:3px 8px;font-size:11.2px;color:#6ee7b7;" onclick="setFbInboxFilter('phone')">
                      📞 Có SĐT <span class="cnt">${sum.phone_leads}</span>
                    </button>
                  ` : ''}
                  <button type="button" class="fb-filter-chip ${FB_INBOX_STATE.filter === 'all' ? 'active' : ''}" style="padding:3px 8px;font-size:11.2px;" onclick="setFbInboxFilter('all')">
                    Tất cả <span class="cnt">${sum.total}</span>
                  </button>
                </div>
                <input id="fbiSearchInput" class="brand-input" style="padding:6px 10px;font-size:12px;background:#080a10;" value="${esc(FB_INBOX_STATE.search)}" placeholder="🔍 Tìm tên khách, SĐT, nội dung..." oninput="onFbInboxSearchInput(this.value)">
              </div>
              <div class="fbi-list-scroll">
                ${rowsHtml}
              </div>
            </div>

            <!-- RIGHT PANE: FULL TRANSCRIPT + AI/MANUAL REPLY COMPOSER -->
            <div class="fbi-chat-pane">
              ${rightChatHtml}
            </div>
          </div>
        </div>
      `;

      if (activeElId === 'fbiSearchInput' && $('fbiSearchInput')) {
        const inp = $('fbiSearchInput');
        inp.focus();
        if (selStart !== null) { try { inp.setSelectionRange(selStart, selStart); } catch (_) {} }
      }
      const sc = $('fbiTranscriptScroll');
      if (sc) {
        sc.scrollTop = sc.scrollHeight;
        requestAnimationFrame(() => {
          sc.scrollTop = sc.scrollHeight;
          setTimeout(() => { if (sc.dataset.pinBottom === '1') sc.scrollTop = sc.scrollHeight; }, 120);
          setTimeout(() => { sc.dataset.pinBottom = '0'; }, 1800);
        });
      }
      refreshIcons();
    }

    async function loadFbCommentsForShop(pid, forcePaint = false) {
      if (!pid) return;
      try {
        const res = await req(`/api/fb/comments?profile_id=${encodeURIComponent(pid)}&limit=40`);
        FB_COMMENTS_CACHE = res.comments || [];
        FB_COMMENTS_PID = pid;
        if (SHOP_SUBTAB === 'mod_fb' && CURRENT_PAGE === pid) {
          if (forcePaint || $('fbInboxListMount')) _paintFbCommentsSection(pid);
          _updateFbInboxTabBadgeDom(pid);
        }
      } catch (_) {}
    }

    function _paintFbCommentsSection(pid) {
      const box = $('fbInboxListMount');
      if (!box || CURRENT_PAGE !== pid) return;
      const list = FB_COMMENTS_CACHE || [];
      if (!list.length) {
        box.innerHTML = `<div style="font-size:12px;color:var(--text-dim);padding:14px;text-align:center;">Chưa ghi nhận comment khách mới trên 4 Fanpage đã gắn Token. Bấm <b>📡 Quét Comment FB ngay</b> để Server Xeon kéo từ Graph API.</div>`;
        return;
      }
      box.innerHTML = list.slice(0, 20).map(c => {
        const isRep = c.status === 'replied';
        const hasPhone = Boolean(c.has_phone);
        const isHidden = Boolean(c.is_hidden_on_fb);
        const isPrio = Boolean(c.is_priority) || c.risk_level === 'medical_sales' || hasPhone;
        const draft = (isRep ? (c.final_reply || c.ai_draft_reply) : c.ai_draft_reply) || '';
        const kindBadge = c.post_kind === 'reel'
          ? `<span class="pill" style="font-size:10px;background:rgba(168,85,247,0.18);color:#e9d5ff;">🎬 Reels</span>`
          : `<span class="pill" style="font-size:10px;background:rgba(59,130,246,0.14);color:#93c5fd;">📘 Bài viết</span>`;
        const phoneShieldBadge = hasPhone
          ? (isHidden
              ? `<span class="pill" style="font-size:10px;background:rgba(16,185,129,0.22);color:#6ee7b7;border:1px solid rgba(16,185,129,0.4);" data-tip="Đã tự ẩn bình luận trên Facebook để đối thủ không thấy SĐT khách">🛡️ Đã ẩn bảo vệ SĐT: ${esc(c.detected_phone || '')}</span>`
              : `<span class="pill" style="font-size:10px;background:rgba(245,158,11,0.22);color:#fcd34d;">📞 SĐT: ${esc(c.detected_phone || '')}</span>`)
          : (isHidden ? `<span class="pill" style="font-size:10px;background:rgba(148,163,184,0.18);color:#cbd5e1;">🙈 Đang ẩn trên FB</span>` : '');
        return `
          <div style="display:grid;grid-template-columns:1fr 1.15fr;gap:10px;padding:10px 12px;border-radius:8px;border:1px solid ${hasPhone ? 'rgba(16,185,129,0.45)' : (isPrio ? 'rgba(239,68,68,0.45)' : 'var(--border)')};background:${hasPhone ? 'rgba(16,185,129,0.05)' : (isPrio ? 'rgba(239,68,68,0.06)' : '#10131e')};">
            <div style="display:flex;flex-direction:column;gap:5px;">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <strong style="font-size:12px;color:var(--text);">${esc(c.author_handle || 'Khách Fanpage')}</strong>
                ${kindBadge}
                <span class="pill" style="font-size:10.5px;color:#cbd5e1;background:rgba(255,255,255,0.06);" data-tip="${esc(c.channel_name || '')}">${esc(_fbiShortPageName(c.channel_name || ''))}</span>
                ${phoneShieldBadge}
                ${isPrio && !hasPhone ? `<span class="pill" style="font-size:10px;background:rgba(239,68,68,0.2);color:#fca5a5;">🔥 ${esc((c.priority_keywords || 'TƯ VẤN').toUpperCase())}</span>` : ''}
                ${isRep ? `<span class="pill" style="font-size:10px;background:rgba(16,185,129,0.18);color:#6ee7b7;">✓ Đã trả lời</span>` : ''}
              </div>
              <div style="font-size:12.5px;color:#e2e8f0;line-height:1.45;">${esc(c.comment_text || '')}</div>
              ${c.thread_url ? `<a href="${esc(c.thread_url)}" target="_blank" style="font-size:11px;color:#60a5fa;text-decoration:none;width:fit-content;">Mở bài/Reels gốc trên FB ↗</a>` : ''}
            </div>
            <div style="display:flex;flex-direction:column;gap:6px;">
              <textarea id="fbCmtReply_${esc(c.id)}" class="brand-input" placeholder="Bấm 🤖 AI Soạn để Dược sĩ AI viết câu trả lời đúng vai diễn Fanpage..." style="min-height:58px;font-size:12px;resize:vertical;">${esc(draft)}</textarea>
              <div style="display:flex;justify-content:space-between;gap:6px;flex-wrap:wrap;">
                <div style="display:flex;gap:5px;flex-wrap:wrap;">
                  <button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;color:#c084fc;border-color:rgba(192,132,252,0.35);" onclick="aiDraftFbCommentReply('${esc(c.id)}', this)">🤖 AI Soạn</button>
                  ${c.external_comment_id ? `<button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;color:${isHidden ? '#6ee7b7' : '#fcd34d'};" onclick="toggleHideFbCommentOnMeta('${esc(c.id)}', ${isHidden ? 'false' : 'true'})">${isHidden ? '👁 Hiện lại trên FB' : '🛡️ Ẩn trên FB'}</button>` : ''}
                </div>
                <div style="display:flex;gap:5px;">
                  <button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;color:var(--text-dim);" onclick="ignoreFbComment('${esc(c.id)}')">Bỏ qua</button>
                  <button type="button" class="btn-notion primary" style="padding:4px 11px;font-size:11.5px;background:#2563eb;" onclick="sendFbTokenCommentReply('${esc(c.id)}')">${isRep ? '↻ Trả lời thêm' : '⚡ Gửi trả lời API'}</button>
                </div>
              </div>
            </div>
          </div>
        `;
      }).join('');
    }

    window.syncFbGraphCommentsNow = async pid => {
      toast('📡 Server Xeon đang quét comment cả Reels + Bài viết & tự ẩn SĐT khách...');
      try {
        const res = await req('/api/fb/comments/sync', { method: 'POST', body: JSON.stringify({ profile_id: pid || CURRENT_PAGE }) });
        const shieldTxt = res.auto_hidden_phones > 0 ? ` · 🛡️ Tự ẩn ${res.auto_hidden_phones} SĐT khách` : '';
        const aiTxt = res.ai_drafted > 0 ? ` · 🤖 AI nháp sẵn ${res.ai_drafted} câu` : '';
        toast(`✅ Quét ${res.pages_synced} Fanpage (${res.comments_fetched} cmt, ${res.new_comments} mới${shieldTxt}${aiTxt})!`);
        await loadFbCommentsForShop(pid || CURRENT_PAGE, true);
      } catch (e) { toast(`❌ ${e.message}`); }
    };

    window.aiDraftFbCommentReply = async (cid, btnEl) => {
      if (btnEl) { btnEl.disabled = true; btnEl.textContent = '⏳ AI...'; }
      try {
        const res = await req(`/api/fb/comments/${encodeURIComponent(cid)}/reply`, {
          method: 'POST',
          body: JSON.stringify({ action: 'ai_draft' }),
        });
        const box = $(`fbCmtReply_${cid}`);
        if (box && res.comment?.ai_draft_reply) box.value = res.comment.ai_draft_reply;
        toast(`🤖 AI (${res.model_used || 'deepseek'}) đã soạn câu trả lời đúng vai diễn Fanpage!`);
      } catch (e) {
        toast(`❌ ${e.message}`, 'error');
      } finally {
        if (btnEl) { btnEl.disabled = false; btnEl.textContent = '🤖 AI Soạn'; }
      }
    };

    window.toggleHideFbCommentOnMeta = async (cid, hideFlag) => {
      try {
        await req(`/api/fb/comments/${encodeURIComponent(cid)}/reply`, {
          method: 'POST',
          body: JSON.stringify({ action: hideFlag ? 'hide' : 'unhide' }),
        });
        toast(hideFlag ? '🛡️ Đã ẩn bình luận trên Facebook (chỉ Admin Page thấy)!' : '👁 Đã hiện lại bình luận trên Facebook!');
        await loadFbCommentsForShop(CURRENT_PAGE, true);
      } catch (e) { toast(`❌ ${e.message}`, 'error'); }
    };

    window.reconcileFbPublishedPostsNow = async pid => {
      toast('🔄 Đang kéo toàn bộ bài & Reels từ Meta về Lịch Hub + chấm điểm bài thắng...');
      try {
        const res = await req('/api/fb/reconcile-posts', {
          method: 'POST',
          body: JSON.stringify({ profile_id: pid || CURRENT_PAGE, import_external: true, refresh_insights: false }),
        });
        await loadData();
        toast(`✅ Đã kéo ${res.imported || 0} bài/Reels mới từ Meta, cập nhật view ${res.updated || 0} bài (${res.ads_winners || 0} bài 🔥 Đề xuất Vít Ads)!`);
      } catch (e) { toast(`❌ ${e.message}`, 'error'); }
    };

    window.promoteFbPostToAdsNow = async (postId, ev) => {
      if (ev) ev.stopPropagation();
      if (!postId) return;
      try {
        const res = await req(`/api/fb/posts/${encodeURIComponent(postId)}/promote-ads`, {
          method: 'POST',
          body: JSON.stringify({ budget: '200.000đ/ngày' }),
        });
        if (typeof ADS_BOARD_CACHE !== 'undefined') ADS_BOARD_CACHE = null;
        await loadData();
        toast('🚀 Đã đẩy bài thẳng sang Operation → Bài chạy Ads & Bảng giao việc Ads Facebook!');
      } catch (e) { toast(`❌ ${e.message}`, 'error'); }
    };

    window.checkFbInboxSlaNow = async pid => {
      toast('🔍 Đang kiểm tra hội thoại Messenger khách chờ quá 10 phút...');
      try {
        const res = await req('/api/fb/inbox-sla/check', {
          method: 'POST',
          body: JSON.stringify({ profile_id: pid || CURRENT_PAGE, sla_minutes: 10 }),
        });
        STATE.fb_inbox_sla = res;
        if (SHOP_SUBTAB === 'mod_fb') renderFacebookModuleView();
        toast(res.breached_count > 0 ? `🚨 Phát hiện ${res.breached_count} khách nhắn tin chờ quá 10 phút chưa trả lời!` : '✅ Toàn bộ hộp thư Inbox Fanpage đều đạt chuẩn SLA (<10 phút)!');
      } catch (e) { toast(`❌ ${e.message}`, 'error'); }
    };

    window.inspectFbTokensHealthNow = async pid => {
      toast('🛡️ Đang kiểm tra hạn sử dụng & quyền tất cả Page Token với Meta...');
      try {
        const res = await req('/api/fb/tokens/inspect', {
          method: 'POST',
          body: JSON.stringify({ profile_id: pid || CURRENT_PAGE }),
        });
        await loadData();
        toast(`🛡️ Token Fanpage: ${res.valid || 0} tốt · ${res.expiring_soon || 0} sắp hết hạn · ${res.expired || 0} hết hạn · ${res.missing || 0} chưa gắn!`);
      } catch (e) { toast(`❌ ${e.message}`, 'error'); }
    };

    window.stageEagleMediaToXeonNow = async (postId, ev) => {
      if (ev) ev.stopPropagation();
      toast('☁️ Đang đồng bộ file Media gốc từ Eagle máy trạm lên kho Server Xeon...');
      try {
        const res = await req(`/api/posts/${encodeURIComponent(postId)}/stage-media`, { method: 'POST' });
        await loadData();
        if (res.staged_local > 0) toast(`✅ Đã lưu ${res.staged_local} file vào ổ cứng Server Xeon (sẵn sàng đăng ngầm 24/7)!`);
        else if (res.queued_command_id) toast('☁️ Đã gửi lệnh kéo file xuống Chrome máy trạm Eagle — sẽ tự tải lên Xeon trong vài giây!');
        else toast('ℹ️ File đã có sẵn trên Xeon hoặc hãy bật Chrome máy có Eagle để kéo file lên.');
      } catch (e) { toast(`❌ ${e.message}`, 'error'); }
    };

    window.sendFbTokenCommentReply = async cid => {
      const box = $(`fbCmtReply_${cid}`);
      const txt = (box ? box.value : '').trim();
      if (!txt) return toast('Nhập nội dung trả lời khách trước!');
      try {
        const res = await req(`/api/fb/comments/${encodeURIComponent(cid)}/reply`, {
          method: 'POST',
          body: JSON.stringify({ action: 'send', reply_text: txt }),
        });
        toast(res.delivery === 'fb_graph_api' ? '🚀 Đã trả lời khách trực tiếp qua Facebook Graph API (0 cần Chrome)!' : '✅ Đã lưu phản hồi!');
        await loadFbCommentsForShop(CURRENT_PAGE, true);
      } catch (e) { toast(`❌ ${e.message}`); }
    };

    window.ignoreFbComment = async cid => {
      try {
        await req(`/api/fb/comments/${encodeURIComponent(cid)}/reply`, {
          method: 'POST',
          body: JSON.stringify({ action: 'ignore' }),
        });
        await loadFbCommentsForShop(CURRENT_PAGE, true);
      } catch (e) { toast(e.message); }
    };

    function renderFacebookModuleView() {
      const shop = (STATE.profiles || []).find(x => x.id === CURRENT_PAGE);
      if (!shop) return;
      const mount = $('dbViewMount');
      const isMgr = CURRENT_USER && ['admin', 'manager'].includes(CURRENT_USER.role);
      const fbChannels = _sortChannelsLogical((shop.channels || []).filter(c => c.platform === 'fb' && c.active !== false), STATE.all_posts || []);
      if (FB_MOD_CHANNEL_FILTER && !fbChannels.some(c => c.id === FB_MOD_CHANNEL_FILTER)) {
        FB_MOD_CHANNEL_FILTER = '';
      }
      if (!FB_MOD_SLOT_DATE) {
        FB_MOD_SLOT_DATE = new Date().toISOString().slice(0, 10);
      }
      const tokenizedCnt = fbChannels.filter(c => c.has_token && c.page_id).length;
      const chMap = Object.fromEntries(fbChannels.map(c => [c.id, c]));
      const chFilteredPosts = (STATE.all_posts || STATE.posts || [])
        .filter(p => p.profile_id === shop.id && p.platform === 'fb')
        .filter(p => !FB_MOD_CHANNEL_FILTER || p.channel_id === FB_MOD_CHANNEL_FILTER || (fbChannels.length <= 1 && !p.channel_id));

      const rawSearch = FB_MOD_SEARCH.trim();
      const searchTokens = _normSmartVn(rawSearch.replace(/^#/, '')).split(' ').filter(Boolean);
      const statusAndSearchPosts = chFilteredPosts.filter(p => {
        if (FB_MOD_STATUS_FILTER) {
          if (FB_MOD_STATUS_FILTER === 'ads_winners' && !Boolean((p.platform_meta || {}).ads_recommended || Number((p.platform_meta || {}).perf_mult || 0) >= 2.2)) return false;
          else if (FB_MOD_STATUS_FILTER === 'link_warn' && !/https?:\/\/\S+/i.test(p.caption || '')) return false;
          else if (FB_MOD_STATUS_FILTER === 'need_media_anti') {
            const hasM = Array.isArray(p.media) && p.media.length > 0;
            if (!(!hasM && p.post_format !== 'text_only' && p.status !== 'posted' && (p.next_actor === 'anti' || p.status === 'draft'))) return false;
          } else if (FB_MOD_STATUS_FILTER === 'approved' && !(p.status === 'approved' || p.status === 'filled')) return false;
          else if (FB_MOD_STATUS_FILTER === 'draft' && !(p.status === 'draft' || p.status === 'idea')) return false;
          else if (!['ads_winners', 'link_warn', 'need_media_anti', 'approved', 'draft'].includes(FB_MOD_STATUS_FILTER) && p.status !== FB_MOD_STATUS_FILTER) return false;
        }
        if (searchTokens.length) {
          const chName = (chMap[p.channel_id] || {}).name || '';
          const pm = p.platform_meta || {};
          const refTxt = _formatPostRef(p, shop);
          const hay = _normSmartVn([
            refTxt, p.ref_code, p.title, p.caption, chName, p.scheduled_date,
            pm.first_comment, pm.photo_brief, p.angle_note, p.handoff_note, p.owner_agent,
          ].filter(Boolean).join(' '));
          if (!searchTokens.every(tk => hay.includes(tk))) return false;
        }
        return true;
      });

      // Build Month Counts from status+search matched posts
      const monthCountsMap = {};
      statusAndSearchPosts.forEach(p => {
        const mk = _fbPostMonthKey(p);
        monthCountsMap[mk] = (monthCountsMap[mk] || 0) + 1;
      });
      const sortedMonthKeys = Object.keys(monthCountsMap).sort((a, b) => {
        if (a === 'unscheduled') return -1;
        if (b === 'unscheduled') return 1;
        return b.localeCompare(a);
      });
      const nowYm = new Date().toISOString().slice(0, 7);
      let effMonthFilter = FB_MOD_MONTH_FILTER;
      if (searchTokens.length && effMonthFilter === '__auto__') {
        // When user actively types a search query, search across ALL months automatically!
        effMonthFilter = 'all';
      } else if (effMonthFilter === '__auto__') {
        if (statusAndSearchPosts.length <= 24) {
          effMonthFilter = 'all';
        } else if (monthCountsMap[nowYm]) {
          effMonthFilter = nowYm;
        } else {
          const firstDated = sortedMonthKeys.find(k => k !== 'unscheduled');
          effMonthFilter = firstDated || 'all';
        }
      } else if (effMonthFilter !== 'all' && !monthCountsMap[effMonthFilter] && statusAndSearchPosts.length > 0) {
        effMonthFilter = searchTokens.length ? 'all' : (monthCountsMap[nowYm] ? nowYm : (sortedMonthKeys[0] || 'all'));
      }

      const allFbPosts = (effMonthFilter === 'all'
        ? statusAndSearchPosts
        : statusAndSearchPosts.filter(p => _fbPostMonthKey(p) === effMonthFilter)
      ).slice().sort((a, b) => {
        const keyOf = p => {
          if (FB_MOD_SORT_COL === 'ref_code') return String(_formatPostRef(p, shop) || p.id || '');
          if (FB_MOD_SORT_COL === 'channel') return String((chMap[p.channel_id] || {}).name || '');
          if (FB_MOD_SORT_COL === 'status') return String(p.status || '');
          return `${p.scheduled_date || ''} ${p.scheduled_time || ''} ${_formatPostRef(p, shop)}`;
        };
        const ka = keyOf(a);
        const kb = keyOf(b);
        return FB_MOD_SORT_DIR === 'asc' ? ka.localeCompare(kb) : kb.localeCompare(ka);
      });
      const stCounts = {
        all: chFilteredPosts.length,
        draft: chFilteredPosts.filter(p => p.status === 'draft' || p.status === 'review').length,
        approved: chFilteredPosts.filter(p => p.status === 'approved' || p.status === 'filled').length,
        posted: chFilteredPosts.filter(p => p.status === 'posted').length,
        overdue_sched: chFilteredPosts.filter(p => p.status !== 'posted' && isPostScheduleOverdue(p)).length,
        ads_winners: chFilteredPosts.filter(p => Boolean((p.platform_meta || {}).ads_recommended || Number((p.platform_meta || {}).perf_mult || 0) >= 2.2)).length,
        link_warn: chFilteredPosts.filter(p => /https?:\/\/\S+/i.test(p.caption || '')).length,
        need_media_anti: chFilteredPosts.filter(p => !(Array.isArray(p.media) && p.media.length > 0) && p.post_format !== 'text_only' && p.status !== 'posted' && (p.next_actor === 'anti' || p.status === 'draft')).length,
      };

      const pageCardsHtml = fbChannels.map(ch => {
        const isAct = FB_MOD_CHANNEL_FILTER === ch.id;
        const pCnt = _countPostsForChannel(ch, (STATE.all_posts || []).filter(x => x.profile_id === shop.id), fbChannels);
        const hasApi = Boolean(ch.has_token && ch.page_id);
        const tokExpired = ch.token_health === 'expired';
        const tokExpiring = ch.token_health === 'expiring_soon';
        const daysLeft = typeof ch.token_days_left === 'number' ? ch.token_days_left : null;
        const isNeverExp = ch.token_kind === 'page_never_expire' || (daysLeft !== null && daysLeft >= 9000);
        const stCls = tokExpired ? 'expired' : (tokExpiring ? 'chrome' : (hasApi ? 'api' : 'chrome'));
        const stTxt = tokExpired
          ? 'Token hết hạn'
          : (hasApi
              ? `Server API${isNeverExp ? ' · Vĩnh viễn' : (daysLeft !== null ? ` · Còn ${daysLeft}d` : '')}`
              : 'Chrome Fallback');
        const stTip = tokExpired
          ? `Token lỗi: ${ch.token_error || 'Hết hạn / mất quyền'}`
          : (hasApi ? `Page ID: ${ch.page_id} — Server Xeon tự đăng Native Reels + Ảnh + First Comment 24/7` : 'Chưa gắn Token — bấm Token để Server Xeon tự đăng');
        const subMeta = ch.persona
          ? `<div style="font-size:11px;color:#c4b5fd;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" data-tip="Vai diễn: ${esc(ch.persona)}"><i data-lucide="sparkles" style="width:11px;height:11px;vertical-align:-1px;margin-right:4px;"></i>${esc(ch.persona)}</div>`
          : (ch.page_id ? `<div style="font-size:11px;color:#64748b;font-family:monospace;">ID: ${esc(ch.page_id)}</div>` : '');
        return `
          <div class="fb-page-engine-card ${isAct ? 'active-filter' : ''}" onclick="toggleFbModulePageFilter('${esc(ch.id)}')">
            <div style="display:flex;align-items:flex-start;gap:10px;">
              <span class="fb-page-avatar">${window.hubPlatSvg('fb', 15)}</span>
              <div style="flex:1;min-width:0;display:flex;flex-direction:column;gap:3px;">
                <div class="fb-page-title" data-tip="${esc(ch.name)}">${esc(ch.name)}</div>
                ${subMeta}
              </div>
              <span class="fb-page-count">${pCnt} bài</span>
            </div>
            <div class="fb-page-footer">
              <span class="fb-status-pill ${stCls}" data-tip="${esc(stTip)}">
                <span style="width:6px;height:6px;border-radius:50%;background:currentColor;"></span>
                ${esc(stTxt)}
              </span>
              <div style="display:flex;gap:5px;" onclick="event.stopPropagation()">
                ${isMgr ? `<button type="button" class="fb-card-btn" onclick="openChannelTokenModal('${esc(shop.id)}', '${esc(ch.id)}')" data-tip="Cấu hình User/Page Access Token cho Fanpage này"><i data-lucide="key-round" style="width:12px;height:12px;"></i> Token</button>` : ''}
                <button type="button" class="fb-card-btn primary" onclick="createNewPostForShop('${esc(shop.id)}', 'fb', '${esc(ch.id)}')"><i data-lucide="plus" style="width:12px;height:12px;"></i> Bài</button>
              </div>
            </div>
          </div>
        `;
      }).join('');

      const visibleFbPosts = allFbPosts.slice(0, FB_MOD_PAGE_LIMIT);
      const fbMoreRowHtml = allFbPosts.length > FB_MOD_PAGE_LIMIT ? `
        <tr>
          <td colspan="4" style="text-align:center;padding:12px;">
            <button type="button" class="btn-notion" onclick="FB_MOD_PAGE_LIMIT+=50;renderFacebookModuleView();">
              <i data-lucide="chevrons-down" style="width:13px;height:13px;"></i>
              Hiển thị ${visibleFbPosts.length}/${allFbPosts.length} bài trong mục này · Xem thêm ${Math.min(50, allFbPosts.length - FB_MOD_PAGE_LIMIT)} bài
            </button>
          </td>
        </tr>
      ` : '';

      const renderOneFbRow = p => {
        const ch = chMap[p.channel_id] || fbChannels[0] || null;
        const hasApi = Boolean(ch && ch.has_token && ch.page_id);
        const refTxt = _formatPostRef(p, shop);
        const fc = String((p.platform_meta || {}).first_comment || '').trim();
        const rawCap = String(p.caption || '');
        const hasLinkInBody = /https?:\/\/\S+/i.test(rawCap);
        const firstLine = (rawCap.trim().split(/\r?\n/)[0] || '').trim();
        const hookOver = firstLine.length > 125;
        const stMeta = STATUS_MAP[p.status] || { label: p.status };
        const mediaArr = Array.isArray(p.media) ? p.media : [];
        const hasEagleOnly = mediaArr.some(m => (m.eagle_id || String(m.url || '').startsWith('eagle://')) && !String(m.url || '').includes('/api/media/'));
        const fbMediaGalleryHtml = _renderInlineMediaGalleryHtml(p, { size: 108, maxHeight: 136 });
        const photoBrief = String((p.platform_meta || {}).photo_brief || p.handoff_note || '').trim();
        const waitAntiImg = mediaArr.length === 0 && p.post_format !== 'text_only' && p.status !== 'posted' && p.next_actor === 'anti';
        const pmObj = p.platform_meta || {};
        const pViews = Math.max(Number(p.metrics_views || 0), Number(pmObj.metrics_views || 0));
        const pLikes = Math.max(Number(p.metrics_likes || 0), Number(pmObj.metrics_likes || 0));
        const pCmts = Math.max(Number(p.metrics_replies || 0), Number(pmObj.metrics_replies || 0));
        const pClicks = Number(pmObj.metrics_clicks || 0);
        const pReplays = Number(pmObj.metrics_replays || 0);
        const pMult = Number(pmObj.perf_mult || 0);
        const isAdsWinner = Boolean(pmObj.ads_recommended || (pMult >= 2.2 && pViews >= 250));
        const inAdsQueue = p.ops_handoff === 'ads';
        return `
          <tr>
            <td style="white-space:nowrap;vertical-align:top;"><span class="ref-code-pill" onclick="copyRefCode('${esc(refTxt)}','${esc(refTxt)}',event)">${esc(refTxt)}</span></td>
            <td style="vertical-align:top;">
              <div style="cursor:pointer;display:flex;flex-direction:column;gap:7px;" onclick="openSidePeek('${esc(p.id)}')">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:11px;color:var(--text-muted);">
                  <span style="display:inline-flex;align-items:center;gap:5px;color:#93c5fd;font-weight:600;" data-tip="${esc(ch ? ch.name : '')}">${_mpPlatBadgeHtml('fb')}<span>${esc(ch ? ch.name : 'Fanpage')}</span></span>
                  <span>·</span>
                  ${renderInteractiveScheduleChipHtml(p)}
                  ${pmObj.imported_from_meta ? `<span class="pill" style="font-size:10px;background:rgba(59,130,246,0.15);color:#93c5fd;"><i data-lucide="refresh-cw" style="width:10.5px;height:10.5px;"></i> Meta Sync</span>` : ''}
                  ${fc ? `<span class="pill" style="font-size:10px;background:rgba(99,102,241,0.16);color:#c7d2fe;" title="${esc(fc)}"><i data-lucide="message-circle" style="width:10.5px;height:10.5px;"></i> First Comment${pmObj.first_comment_posted ? ' ✓' : (pmObj.pending_first_comment ? ' · Chờ' : '')}</span>` : ''}
                  ${(p.post_format === 'video_reels' || pmObj.fb_published_kind === 'reel') ? `<span class="pill" style="font-size:10px;background:rgba(168,85,247,0.18);color:#e9d5ff;"><i data-lucide="clapperboard" style="width:10.5px;height:10.5px;"></i> Native Reels</span>` : ''}
                  ${mediaArr.length > 1 ? `<span class="pill" style="font-size:10px;color:#93c5fd;"><i data-lucide="images" style="width:10.5px;height:10.5px;"></i> ${mediaArr.length} ảnh</span>` : ''}
                  ${hasEagleOnly && p.status !== 'posted' ? `<button type="button" class="fb-card-btn" style="padding:1px 7px;font-size:10px;color:#fcd34d;border-color:rgba(245,158,11,0.4);" onclick="stageEagleMediaToXeonNow('${esc(p.id)}', event)" data-tip="File gốc đang ở Eagle máy trạm — bấm để kéo lên ổ cứng Xeon đăng ngầm 24/7"><i data-lucide="cloud-upload" style="width:10.5px;height:10.5px;"></i> Kéo clip Eagle lên Xeon</button>` : ''}
                  ${waitAntiImg ? `<span class="pill" style="font-size:10px;background:rgba(168,85,247,0.18);color:#e9d5ff;"><i data-lucide="bot" style="width:10.5px;height:10.5px;"></i> Chờ ảnh Anti</span>` : ''}
                  ${hookOver ? `<span class="pill" style="font-size:10px;background:rgba(245,158,11,0.16);color:#fcd34d;"><i data-lucide="scissors" style="width:10.5px;height:10.5px;"></i> Hook ${firstLine.length}/125kt</span>` : ''}
                  ${isAdsWinner ? `<span class="fb-status-pill api" style="font-size:10px;padding:1px 7px;"><i data-lucide="flame" style="width:10.5px;height:10.5px;"></i> Ăn đề xuất (${pMult.toFixed(1)}x TB)</span>` : ''}
                  ${inAdsQueue ? `<span class="pill" style="font-size:10px;background:rgba(245,158,11,0.2);color:#fde68a;"><i data-lucide="megaphone" style="width:10.5px;height:10.5px;"></i> Đã đẩy sang Ads</span>` : ''}
                </div>
                ${pViews > 0 ? `
                  <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:11.2px;color:#cbd5e1;font-variant-numeric:tabular-nums;">
                    <span style="display:inline-flex;align-items:center;gap:3.5px;"><i data-lucide="eye" style="width:11.5px;height:11.5px;color:#34d399;"></i> <strong style="color:#34d399;">${_fmtMetricNum(pViews)}</strong> xem</span>
                    ${pReplays > 0 ? `<span style="display:inline-flex;align-items:center;gap:3.5px;"><i data-lucide="rotate-cw" style="width:11px;height:11px;color:#94a3b8;"></i> <strong>${_fmtMetricNum(pReplays)}</strong> replay</span>` : ''}
                    ${pClicks > 0 ? `<span style="display:inline-flex;align-items:center;gap:3.5px;"><i data-lucide="mouse-pointer-click" style="width:11.5px;height:11.5px;color:#fbbf24;"></i> <strong style="color:#fbbf24;">${_fmtMetricNum(pClicks)}</strong> click</span>` : ''}
                    <span style="display:inline-flex;align-items:center;gap:4px;"><i data-lucide="heart" style="width:11px;height:11px;color:#f87171;"></i> ${pLikes} · <i data-lucide="message-circle" style="width:11px;height:11px;color:#93c5fd;"></i> ${pCmts}</span>
                  </div>
                ` : ''}
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <strong style="font-size:13.5px;color:var(--text);">${esc(p.title || 'Chưa có tiêu đề')}</strong>
                </div>
                ${photoBrief && mediaArr.length === 0 ? `<div style="font-size:11px;color:#ddd6fe;display:flex;align-items:center;gap:4px;"><i data-lucide="camera" style="width:11.5px;height:11.5px;flex-shrink:0;"></i><span>${esc(photoBrief.replace(/^📸\s*Đề xuất ảnh\/clip:\s*/i, ''))}</span></div>` : ''}
                ${hasLinkInBody ? `<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <span style="font-size:11px;color:#fca5a5;display:inline-flex;align-items:center;gap:3.5px;"><i data-lucide="alert-triangle" style="width:11.5px;height:11.5px;"></i> Có Link trong bài chính</span>
                  <button type="button" class="btn-notion" style="padding:1px 7px;font-size:10.5px;color:#93c5fd;border-color:rgba(59,130,246,0.4);" onclick="stripFbPostLinksToFirstComment('${esc(p.id)}', event)"><i data-lucide="scissors" style="width:10.5px;height:10.5px;"></i> Dời xuống First Comment</button>
                </div>` : ''}
                ${fbMediaGalleryHtml}
                ${(() => {
                  const capTrim = rawCap.trim() || '(Chưa có nội dung)';
                  const isExp = FB_EXPANDED_CAPTIONS.has(p.id);
                  const isLong = capTrim.length > 140 || capTrim.includes('\n');
                  const clampCss = isExp ? '' : 'display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;';
                  return `
                    <div class="ws-full-body" style="color:#e2e8f0;font-size:12.5px;line-height:1.45;${clampCss}">${esc(capTrim)}</div>
                    ${isLong ? `<button type="button" onclick="toggleFbCaptionExpand('${esc(p.id)}', event)" style="align-self:flex-start;background:none;border:none;color:#60a5fa;font-size:11px;padding:0;cursor:pointer;">${isExp ? '▲ Thu gọn' : '▼ Xem thêm'}</button>` : ''}
                    ${isExp && fc ? `<div class="ws-tier-block" style="border-left-color:#38bdf8;background:rgba(56,189,248,0.08);color:#bae6fd;"><strong>💬 First Comment:</strong>\n${esc(fc)}</div>` : ''}
                  `;
                })()}
              </div>
            </td>
            <td><span class="pill status-${esc(p.status)}"><span class="status-dot"></span> ${esc(stMeta.label)}</span></td>
            <td style="text-align:right;white-space:nowrap;">
              <div style="display:inline-flex;gap:4px;flex-wrap:wrap;justify-content:flex-end;">
                <button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;color:#93c5fd;" onclick="openMobilePreviewModal('${esc(p.id)}', event)" data-tip="Giả lập hiển thị trên Điện thoại &amp; Máy tính"><i data-lucide="smartphone" style="width:12px;height:12px;"></i> ĐT/PC</button>
                ${!['approved', 'filled', 'posted'].includes(p.status) ? `<button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;color:#6ee7b7;" onclick="quickApproveFromHome('${esc(p.id)}', event)"><i data-lucide="check" style="width:12px;height:12px;"></i> Duyệt</button>` : ''}
                ${p.status !== 'posted' ? `
                  <button type="button" class="btn-notion primary" style="padding:3px 9px;font-size:11px;" onclick="publishFacebookPostSmart('${esc(p.id)}', false, event)" title="${hasApi ? 'Đăng lên Facebook qua Graph API (Native Reels / Ảnh + First Comment)' : 'Đăng lên Facebook qua Chrome Profile'}">
                    <i data-lucide="send" style="width:12px;height:12px;"></i> Đăng
                  </button>
                ` : `
                  ${!inAdsQueue ? `<button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;color:${isAdsWinner ? '#fde68a' : '#cbd5e1'};border-color:${isAdsWinner ? 'rgba(245,158,11,0.4)' : 'var(--border)'};background:${isAdsWinner ? 'rgba(245,158,11,0.12)' : 'transparent'};" onclick="promoteFbPostToAdsNow('${esc(p.id)}', event)" data-tip="Đẩy thẳng bài này sang tab Operation → Bài chạy Ads & Ghi chú Ads"><i data-lucide="megaphone" style="width:12px;height:12px;"></i> ${isAdsWinner ? 'Vít Ads' : 'Đẩy Ads'}</button>` : ''}
                  ${p.post_url ? `<a href="${esc(p.post_url)}" target="_blank" class="btn-notion" style="padding:3px 8px;font-size:11px;text-decoration:none;color:#93c5fd;">Xem ↗</a>` : ''}
                `}
              </div>
            </td>
          </tr>
        `;
      };

      // Group visible rows cleanly by Month with collapsible headers so the table is never an endless wall
      const groupedByMonth = [];
      const gMap = {};
      visibleFbPosts.forEach(p => {
        const mk = _fbPostMonthKey(p);
        if (!gMap[mk]) {
          gMap[mk] = { key: mk, items: [] };
          groupedByMonth.push(gMap[mk]);
        }
        gMap[mk].items.push(p);
      });

      const groupedRowsHtml = groupedByMonth.map(grp => {
        const isCollapsed = FB_COLLAPSED_MONTHS.has(grp.key);
        const totalInMonth = monthCountsMap[grp.key] || grp.items.length;
        const postedInMonth = grp.items.filter(x => x.status === 'posted').length;
        const pendingInMonth = grp.items.length - postedInMonth;
        const hdrHtml = `
          <tr class="fb-month-group-row" onclick="toggleFbMonthGroupCollapse('${esc(grp.key)}')">
            <td colspan="4">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
                <div style="display:flex;align-items:center;gap:8px;">
                  <i data-lucide="${isCollapsed ? 'chevron-right' : 'chevron-down'}" style="width:15px;height:15px;color:#60a5fa;"></i>
                  <strong style="font-size:13px;color:#eef6ff;">${esc(_fmtMonthGroupTitle(grp.key))}</strong>
                  <span class="pill" style="font-size:11px;padding:1px 8px;background:rgba(56,156,255,0.22);color:#dbeafe;font-weight:700;">${totalInMonth} bài</span>
                  ${grp.key === nowYm ? `<span class="pill" style="font-size:10.5px;padding:1px 7px;background:rgba(16,185,129,0.18);color:#6ee7b7;">Tháng hiện tại</span>` : ''}
                </div>
                <div style="font-size:11.5px;color:#94a3b8;font-variant-numeric:tabular-nums;">
                  ${pendingInMonth > 0 ? `<span style="color:#fde68a;">${pendingInMonth} chờ/lên lịch</span> · ` : ''}<span>${postedInMonth} đã đăng</span>
                  <span style="margin-left:8px;color:#60a5fa;">${isCollapsed ? 'Bấm để mở' : 'Thu gọn'}</span>
                </div>
              </div>
            </td>
          </tr>
        `;
        return hdrHtml + (isCollapsed ? '' : grp.items.map(renderOneFbRow).join(''));
      }).join('');

      const emptyMsg = searchTokens.length
        ? `Không tìm thấy bài nào khớp từ khóa "<b>${esc(rawSearch)}</b>". <button type="button" class="btn-notion" style="margin-left:8px;padding:3px 9px;font-size:11.5px;" onclick="clearFbSmartSearch()">Xóa tìm kiếm</button>`
        : `Chưa có bài viết Facebook nào trong mục này. Giao lệnh cho <b>Anti / Gemini</b> hoặc bấm <b>Kéo bài &amp; Reels Meta</b>.`;
      const rowsHtml = (groupedRowsHtml + fbMoreRowHtml) || `<tr><td colspan="4" style="text-align:center;padding:30px;color:var(--text-muted);">${emptyMsg}</td></tr>`;

      const slaRaw = STATE.fb_inbox_sla || {};
      const slaThreadsAll = (slaRaw.waiting_threads || []).filter(t => !t.profile_id || t.profile_id === shop.id);
      const pendingCmtCnt = (FB_COMMENTS_PID === shop.id ? (FB_COMMENTS_CACHE || []) : [])
        .filter(c => c.status !== 'replied' && c.status !== 'ignored')
        .length;
      const msgPendCnt = FB_INBOX_STATE.profileId === shop.id
        ? Number(FB_INBOX_STATE.summary?.unanswered || 0)
        : slaThreadsAll.length;
      const totalInboxAlertCnt = msgPendCnt + pendingCmtCnt;

      // Compact 1-pill corner badge in header (replaces giant red SLA banner on main canvas)
      const slaCornerPillHtml = tokenizedCnt > 0 ? (
        slaThreadsAll.length > 0
          ? `<button type="button" onclick="FB_MOD_VIEW='inbox';FB_INBOX_STATE.subMode='messenger';FB_INBOX_STATE.filter='sla';renderFacebookModuleView()" style="display:inline-flex;align-items:center;gap:6px;padding:3px 10px;border-radius:999px;border:1px solid rgba(239,68,68,0.45);background:rgba(239,68,68,0.14);color:#fca5a5;font-size:11.2px;font-weight:600;cursor:pointer;" data-tip="Bấm để mở Hộp thư Messenger trả lời ngay">
               <span style="width:6px;height:6px;border-radius:50%;background:#ef4444;box-shadow:0 0 6px #ef4444;"></span>
               <span>💬 ${slaThreadsAll.length} tin chờ &gt;${slaRaw.sla_minutes || 10}p</span>
             </button>`
          : `<button type="button" onclick="FB_MOD_VIEW='inbox';FB_INBOX_STATE.subMode='messenger';renderFacebookModuleView()" style="display:inline-flex;align-items:center;gap:5px;padding:2px 9px;border-radius:999px;border:1px solid rgba(16,185,129,0.28);background:rgba(16,185,129,0.1);color:#6ee7b7;font-size:10.8px;font-weight:600;cursor:pointer;" data-tip="Server Xeon tự canh SLA Inbox mỗi 5 phút — bấm để mở Hộp thư đa Page">
               <span>✓ Inbox &lt;10p</span>
             </button>`
      ) : '';

      const inboxTabViewHtml = `<div id="fbUnifiedInboxMount"></div>`;

      mount.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:12px;">
          <div class="fb-mod-head">
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
              <span class="mod-hero-emblem fb">${window.hubPlatSvg('fb', 15)}</span>
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                <strong style="font-size:14.2px;color:#f8fafc;letter-spacing:-0.015em;">Fanpage Facebook</strong>
                <span class="bar-v-sep"></span>
                <div class="cmd-telemetry-pod">
                  <span class="fb-status-pill api" style="font-size:11px;padding:2.5px 9px;">
                    <span class="live-led-dot"></span>
                    <span>${tokenizedCnt}/${fbChannels.length} kết nối API</span>
                  </span>
                  ${slaCornerPillHtml}
                </div>
                ${FB_MOD_CHANNEL_FILTER ? `<button type="button" class="fb-card-btn" onclick="toggleFbModulePageFilter('')"><i data-lucide="x" style="width:12px;height:12px;"></i> Hiện tất cả ${fbChannels.length} Page</button>` : ''}
              </div>
            </div>
            <div style="display:flex;gap:7px;flex-wrap:wrap;align-items:center;">
              <div class="cmd-action-pod">
                ${tokenizedCnt > 0 ? `<button type="button" class="cmd-pod-btn" style="color:#a8d4ff;" onclick="reconcileFbPublishedPostsNow('${esc(shop.id)}')" data-tip="Đồng bộ ngược bài & Reels đã đăng trên Meta về Lịch Hub + chấm điểm bài thắng để Vít Ads"><i data-lucide="rotate-cw" style="width:12.5px;height:12.5px;"></i><span>Kéo bài &amp; Reels Meta</span></button>` : ''}
                ${isMgr && tokenizedCnt > 0 ? `<span class="pod-dot-sep"></span><button type="button" class="cmd-pod-btn" onclick="inspectFbTokensHealthNow('${esc(shop.id)}')" data-tip="Kiểm tra hạn Token của toàn bộ Fanpage"><i data-lucide="shield-check" style="width:12.5px;height:12.5px;"></i><span>Hạn Token</span></button>` : ''}
                ${isMgr ? `<span class="pod-dot-sep"></span><button type="button" class="cmd-pod-btn emerald" onclick="openFbUserTokenConnectModal('${esc(shop.id)}')"><i data-lucide="key-round" style="width:12.5px;height:12.5px;"></i><span>Nạp Token</span></button>` : ''}
              </div>
              <button type="button" class="mp-cta-btn" onclick="openMetaComposerModal('${esc(shop.id)}', 'fb', '${esc(FB_MOD_CHANNEL_FILTER)}', 'post')"><i data-lucide="plus" style="width:14px;height:14px;"></i> Bài mới</button>
            </div>
          </div>

          ${FB_MOD_VIEW !== 'inbox' && fbChannels.length ? `<div class="fb-page-engine-grid">${pageCardsHtml}</div>` : ''}

          <div class="fb-filter-bar">
            <div style="display:flex;gap:7px;flex-wrap:wrap;align-items:center;">
              ${FB_MOD_VIEW !== 'inbox' ? `
                <div class="fb-status-seg">
                  <button type="button" class="fb-filter-chip ${!FB_MOD_STATUS_FILTER ? 'active' : ''}" onclick="setFbStatusFilter('')">Tất cả <span class="cnt">${stCounts.all}</span></button>
                  <button type="button" class="fb-filter-chip ${FB_MOD_STATUS_FILTER === 'draft' ? 'active' : ''}" onclick="setFbStatusFilter('draft')">Nháp <span class="cnt">${chFilteredPosts.filter(p => p.status === 'draft' || p.status === 'idea').length}</span></button>
                  <button type="button" class="fb-filter-chip ${FB_MOD_STATUS_FILTER === 'review' ? 'active' : ''}" onclick="setFbStatusFilter('review')">Chờ duyệt <span class="cnt">${chFilteredPosts.filter(p => p.status === 'review').length}</span></button>
                  <button type="button" class="fb-filter-chip ${FB_MOD_STATUS_FILTER === 'approved' ? 'active' : ''}" onclick="setFbStatusFilter('approved')">Đã duyệt <span class="cnt">${stCounts.approved}</span></button>
                  <button type="button" class="fb-filter-chip ${FB_MOD_STATUS_FILTER === 'posted' ? 'active' : ''}" onclick="setFbStatusFilter('posted')">Đã đăng <span class="cnt">${stCounts.posted}</span></button>
                </div>
                ${(stCounts.overdue_sched > 0 || stCounts.ads_winners > 0 || stCounts.need_media_anti > 0 || stCounts.link_warn > 0) ? `<span class="bar-v-sep"></span>` : ''}
                ${stCounts.overdue_sched > 0 ? `<button type="button" class="fb-filter-chip warn" style="color:#fde68a;border-color:rgba(245,158,11,0.45);background:rgba(245,158,11,0.12);" onclick="openAutoSpreadOverdueModal('${esc(shop.id)}', '${esc(FB_MOD_CHANNEL_FILTER)}', 'fb', event)" data-tip="Tự động rải đều các bài chưa đăng bị quá hạn lịch cũ sang ngày mới (hoặc copy lệnh cho Anti rải)"><i data-lucide="calendar-clock" style="width:13px;height:13px;"></i> Rải lịch cũ <span class="cnt">${stCounts.overdue_sched}</span></button>` : ''}
                ${stCounts.ads_winners > 0 ? `<button type="button" class="fb-filter-chip ${FB_MOD_STATUS_FILTER === 'ads_winners' ? 'active' : ''}" style="color:#fde68a;border-color:rgba(245,158,11,0.35);background:rgba(245,158,11,0.1);" onclick="setFbStatusFilter('ads_winners')"><i data-lucide="trending-up" style="width:13px;height:13px;"></i> Đề xuất Vít Ads <span class="cnt">${stCounts.ads_winners}</span></button>` : ''}
                ${stCounts.need_media_anti > 0 ? `<button type="button" class="fb-filter-chip warn ${FB_MOD_STATUS_FILTER === 'need_media_anti' ? 'active' : ''}" onclick="setFbStatusFilter('need_media_anti')"><i data-lucide="image-plus" style="width:13px;height:13px;"></i> Chờ Anti chọn ảnh <span class="cnt">${stCounts.need_media_anti}</span></button>` : ''}
                ${stCounts.link_warn > 0 ? `<button type="button" class="fb-filter-chip danger ${FB_MOD_STATUS_FILTER === 'link_warn' ? 'active' : ''}" onclick="setFbStatusFilter('link_warn')"><i data-lucide="alert-triangle" style="width:13px;height:13px;"></i> Bị kẹt Link <span class="cnt">${stCounts.link_warn}</span></button>` : ''}
              ` : `<span style="font-size:12.5px;color:#cbd5e1;font-weight:600;display:inline-flex;align-items:center;gap:6px;"><i data-lucide="message-circle" style="width:14px;height:14px;color:#409cff;"></i> Trực Hộp thư Messenger &amp; Bình luận Tập trung (${FB_MOD_CHANNEL_FILTER ? esc(_fbiShortPageName((fbChannels.find(c => c.id === FB_MOD_CHANNEL_FILTER) || {}).name)) : `${tokenizedCnt} Fanpage kết nối API`})</span>`}
            </div>
            <div class="mp-seg">
              <button type="button" class="mp-seg-btn ${FB_MOD_VIEW === 'table' ? 'active' : ''}" onclick="FB_MOD_VIEW='table';renderFacebookModuleView()"><i data-lucide="list" style="width:13px;height:13px;"></i> Danh sách</button>
              <button type="button" class="mp-seg-btn ${FB_MOD_VIEW === 'calendar' ? 'active' : ''}" onclick="FB_MOD_VIEW='calendar';renderFacebookModuleView()"><i data-lucide="calendar-days" style="width:13px;height:13px;"></i> Lịch đăng</button>
              <button type="button" class="mp-seg-btn ${FB_MOD_VIEW === 'inbox' ? 'active' : ''}" onclick="FB_MOD_VIEW='inbox';renderFacebookModuleView()" style="display:inline-flex;align-items:center;gap:5px;">
                <i data-lucide="message-circle" style="width:13px;height:13px;"></i>
                <span>Tin nhắn</span>
                <span id="fbInboxTabBadge" style="display:${totalInboxAlertCnt > 0 ? 'inline-flex' : 'none'};align-items:center;justify-content:center;min-width:17px;height:17px;padding:0 5px;border-radius:99px;font-size:10.5px;font-weight:700;background:${slaThreadsAll.length > 0 ? 'rgba(239,68,68,0.28)' : 'rgba(59,130,246,0.22)'};color:${slaThreadsAll.length > 0 ? '#fca5a5' : '#93c5fd'};">${totalInboxAlertCnt}</span>
              </button>
            </div>
            ${FB_MOD_VIEW === 'table' ? `
              <div class="fb-smart-subbar">
                <div class="fb-smart-search-box">
                  <i data-lucide="search" style="width:14px;height:14px;color:#7dd3fc;flex-shrink:0;"></i>
                  <input id="fbSmartSearchInp" class="fb-smart-search-inp" placeholder="Tìm nhanh bài theo mã #KH, tiêu đề, nội dung, tên Page, ngày (hỗ trợ gõ không dấu)..." value="${esc(FB_MOD_SEARCH)}" oninput="onFbSmartSearchInput(this.value)">
                  ${FB_MOD_SEARCH ? `<button type="button" onclick="clearFbSmartSearch()" style="background:none;border:none;color:#94a3b8;cursor:pointer;padding:2px 4px;font-size:12px;" title="Xóa tìm kiếm">✕</button>` : ''}
                </div>
                <div class="fb-month-rail">
                  <span style="font-size:11.5px;color:#8da0c2;font-weight:600;margin-right:2px;"><i data-lucide="calendar" style="width:12px;height:12px;vertical-align:-1px;"></i> Tháng:</span>
                  ${sortedMonthKeys.map(mk => {
                    const isAct = effMonthFilter === mk;
                    const lbl = mk === 'unscheduled' ? 'Chưa đặt lịch' : `Thg ${Number(mk.split('-')[1])}/${mk.split('-')[0]}`;
                    return `<button type="button" class="fb-filter-chip ${isAct ? 'active' : ''}" style="padding:4px 9px;font-size:11.5px;" onclick="setFbMonthFilter('${esc(mk)}')">${esc(lbl)} <span class="cnt">${monthCountsMap[mk]}</span></button>`;
                  }).join('')}
                  <button type="button" class="fb-filter-chip ${effMonthFilter === 'all' ? 'active' : ''}" style="padding:4px 9px;font-size:11.5px;" onclick="setFbMonthFilter('all')">Tất cả tháng <span class="cnt">${statusAndSearchPosts.length}</span></button>
                </div>
              </div>
            ` : ''}
          </div>

          <div id="fbPostsViewBody">
            ${FB_MOD_VIEW === 'inbox'
              ? inboxTabViewHtml
              : (FB_MOD_VIEW === 'table' ? (() => {
                  const sortMark = col => FB_MOD_SORT_COL === col
                    ? `<span style="color:#60a5fa;margin-left:3px;">${FB_MOD_SORT_DIR === 'asc' ? '↑' : '↓'}</span>`
                    : `<span style="color:var(--text-dim);opacity:0.45;margin-left:3px;">↕</span>`;
                  return `
                  <div class="notion-table-wrap" style="overflow-x:auto;">
                    <table class="notion-table">
                      <thead>
                        <tr>
                          <th style="width:94px;cursor:pointer;user-select:none;" onclick="toggleFbSortCol('ref_code')">Số hiệu${sortMark('ref_code')}</th>
                          <th>Bài viết, Fanpage &amp; Lịch đăng</th>
                          <th style="width:120px;cursor:pointer;user-select:none;" onclick="toggleFbSortCol('status')">Trạng thái${sortMark('status')}</th>
                          <th style="width:155px;text-align:right;">Duyệt &amp; Đăng</th>
                        </tr>
                      </thead>
                      <tbody>${rowsHtml}</tbody>
                    </table>
                  </div>
                  `;
                })() : `<div id="fbCalendarMount"></div>`)}
          </div>
        </div>
      `;
      if (FB_MOD_VIEW === 'calendar' && $('fbCalendarMount')) {
        const calPosts = FB_MOD_CHANNEL_FILTER ? allFbPosts.filter(p => p.channel_id === FB_MOD_CHANNEL_FILTER) : allFbPosts;
        const chNameMap = Object.fromEntries(fbChannels.map(c => [c.id, c.name]));
        const mNames = ['Tháng 1','Tháng 2','Tháng 3','Tháng 4','Tháng 5','Tháng 6','Tháng 7','Tháng 8','Tháng 9','Tháng 10','Tháng 11','Tháng 12'];
        const curYm = `${CAL_YEAR}-${String(CAL_MONTH + 1).padStart(2, '0')}`;
        const curMonthCnt = calPosts.filter(p => (p.scheduled_date || '').slice(0, 7) === curYm).length;
        const monthCounts = {};
        calPosts.forEach(p => {
          const ym = (p.scheduled_date || '').slice(0, 7);
          if (ym && ym.length === 7) monthCounts[ym] = (monthCounts[ym] || 0) + 1;
        });
        const sortedYms = Object.keys(monthCounts).sort();
        const monthPillsHtml = sortedYms.map(ym => {
          const [yy, mm] = ym.split('-').map(Number);
          const isAct = yy === CAL_YEAR && (mm - 1) === CAL_MONTH;
          return `<button type="button" class="fb-filter-chip ${isAct ? 'active' : ''}" style="padding:3px 9px;font-size:11.2px;" onclick="calJumpToMonth(${yy}, ${mm - 1})">Thg ${mm}/${yy} <span class="cnt">${monthCounts[ym]}</span></button>`;
        }).join('');
        const activeFilterWarnHtml = (FB_MOD_STATUS_FILTER || FB_MOD_CHANNEL_FILTER) ? `
          <button type="button" class="fb-filter-chip warn" style="padding:3px 9px;font-size:11.2px;" onclick="FB_MOD_STATUS_FILTER='';FB_MOD_CHANNEL_FILTER='';renderFacebookModuleView()">
            Đang lọc (${calPosts.length}/${(STATE.all_posts || []).filter(p => p.profile_id === shop.id && p.platform === 'fb').length} bài) · Bấm hiện tất cả ✕
          </button>
        ` : '';
        $('fbCalendarMount').innerHTML = `
          <div class="mp-shell">
            <div class="mp-toolbar" style="flex-wrap:wrap;gap:10px;">
              <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
                <div class="mp-nav-group">
                  <button type="button" class="mp-nav-btn" onclick="calPrev()"><i data-lucide="chevron-left" style="width:15px;height:15px;"></i></button>
                  <button type="button" class="mp-nav-btn" onclick="calToday()">Hôm nay</button>
                  <button type="button" class="mp-nav-btn" onclick="calNext()"><i data-lucide="chevron-right" style="width:15px;height:15px;"></i></button>
                </div>
                <span class="mp-title-date">${mNames[CAL_MONTH]}, ${CAL_YEAR} <span style="font-size:12px;font-weight:600;color:#93c5fd;">(${curMonthCnt} bài)</span></span>
                ${monthPillsHtml ? `<div style="display:flex;align-items:center;gap:4px;flex-wrap:wrap;">${monthPillsHtml}</div>` : ''}
              </div>
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                ${activeFilterWarnHtml}
                <span style="font-size:11.5px;color:#94a3b8;">Kéo thả thẻ bài để dời ngày đăng</span>
              </div>
            </div>
            ${_renderMetaMonthGridHtml(calPosts, chNameMap, { [shop.id]: shop })}
          </div>
        `;
      }
      if (tokenizedCnt > 0) {
        if (FB_MOD_VIEW === 'inbox') {
          _paintFbUnifiedInboxWorkspace(false);
          if (FB_INBOX_STATE.subMode === 'comments') {
            loadFbCommentsForShop(shop.id, true);
          } else {
            loadFbMessengerList(shop.id, FB_INBOX_STATE.profileId !== shop.id || FB_INBOX_STATE.conversations.length === 0);
            loadFbCommentsForShop(shop.id, false);
          }
        } else {
          loadFbCommentsForShop(shop.id, false);
        }
      }
      refreshIcons();
    }

    window.setFbStatusFilter = st => {
      FB_MOD_STATUS_FILTER = (FB_MOD_STATUS_FILTER === st) ? '' : (st || '');
      FB_MOD_PAGE_LIMIT = 35;
      renderFacebookModuleView();
    };

    window.createFbDailySlots = async (pid, chId = '') => {
      const dateStr = ($('fbSlotDateInput')?.value || FB_MOD_SLOT_DATE || new Date().toISOString().slice(0, 10)).trim();
      FB_MOD_SLOT_DATE = dateStr;
      try {
        const res = await req('/api/fb/wall-slots', {
          method: 'POST',
          body: JSON.stringify({ profile_id: pid, channel_id: chId || 'all', date: dateStr }),
        });
        toast(`⚡ Đã tạo ${res.created_count} khung bài Facebook ngày ${res.date} (${res.target_pages} Fanpage)!`);
        await loadData();
      } catch (e) { toast(`❌ ${e.message}`); }
    };

    window.stripFbPostLinksToFirstComment = async (postId, ev = null) => {
      if (ev) ev.stopPropagation();
      const p = (STATE.all_posts || STATE.posts || []).find(x => x.id === postId);
      if (!p) return;
      const cap = String(p.caption || '');
      const urls = cap.match(/https?:\/\/\S+/ig) || [];
      if (!urls.length) return toast('Bài này không chứa link trong phần thân.');
      let cleanCap = cap;
      urls.forEach(u => { cleanCap = cleanCap.replace(u, ''); });
      cleanCap = cleanCap.replace(/\n{3,}/g, '\n\n').trim();
      const oldFc = String((p.platform_meta || {}).first_comment || '').trim();
      const newFc = oldFc
        ? (oldFc.includes(urls[0]) ? oldFc : `${oldFc}\n${urls[0]}`)
        : `👉 Xem chi tiết / Đặt lịch tại đây: ${urls[0]}`;
      try {
        await req(`/api/posts/${encodeURIComponent(p.id)}`, {
          method: 'PATCH',
          body: JSON.stringify({
            caption: cleanCap,
            platform_meta: { ...(p.platform_meta || {}), first_comment: newFc },
          }),
        });
        toast('✂️ Đã rút Link khỏi thân bài & dời xuống First Comment chống bóp Reach!');
        await loadData();
        if (ACTIVE_DOC_ID === p.id) {
          const updated = (STATE.all_posts || STATE.posts || []).find(x => x.id === p.id);
          if (updated) populateSidePeek(updated);
        }
      } catch (e) { toast(`❌ ${e.message}`); }
    };

    window.openFbCloneModal = (postId, ev = null) => {
      if (ev) ev.stopPropagation();
      const p = (STATE.all_posts || STATE.posts || []).find(x => x.id === postId);
      if (!p) return;
      const prof = (STATE.profiles || []).find(x => x.id === p.profile_id);
      const fbChs = (prof?.channels || []).filter(c => c.platform === 'fb' && c.active !== false && c.id !== p.channel_id);
      if (!fbChs.length) return toast('Dự án chỉ có 1 Fanpage — chưa có Fanpage phụ để nhân bản.');
      const listHtml = fbChs.map(c => `
        <label style="display:flex;align-items:center;gap:8px;padding:7px 9px;background:#111420;border:1px solid var(--border-subtle);border-radius:7px;cursor:pointer;">
          <input type="checkbox" class="qm-fb-clone-chk" value="${esc(c.id)}" checked>
          <div style="flex:1;min-width:0;">
            <div style="font-size:12.5px;color:var(--text);font-weight:600;">📘 ${esc(c.name)}</div>
            <div style="font-size:11px;color:var(--text-dim);">🎭 ${esc(c.persona || 'Mặc định')} · ${c.has_token ? '⚡ Graph API 24/7' : '💻 Chrome Extension'}</div>
          </div>
        </label>
      `).join('');
      openQuickModal('📋 Nhân bản bài sang các Fanpage khác', `
        <div style="display:flex;flex-direction:column;gap:10px;">
          <div style="font-size:12px;color:var(--text-muted);line-height:1.45;">
            Giữ nguyên Ảnh/Video đã upload &amp; First Comment, tự gắn <b>Vai diễn (Persona)</b> của từng Fanpage để Content tinh chỉnh lại hook trước khi đăng:
          </div>
          <div style="display:flex;flex-direction:column;gap:6px;max-height:240px;overflow-y:auto;">${listHtml}</div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <div>
              <label style="font-size:11px;color:var(--text-muted);display:block;margin-bottom:3px;">Ngày đăng dự kiến:</label>
              <input id="qmFbCloneDate" type="date" class="brand-input" style="width:100%;" value="${esc(p.scheduled_date || new Date().toISOString().slice(0, 10))}">
            </div>
            <div>
              <label style="font-size:11px;color:var(--text-muted);display:block;margin-bottom:3px;">Giờ đăng:</label>
              <input id="qmFbCloneTime" type="time" class="brand-input" style="width:100%;" value="${esc((p.scheduled_time || '09:00').slice(0, 5))}">
            </div>
          </div>
          <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px;">
            <button type="button" class="btn-notion" onclick="closeQuickModal()">Hủy</button>
            <button type="button" class="btn-notion primary" onclick="executeFbClonePages('${esc(p.id)}')">✨ Nhân bản ngay</button>
          </div>
        </div>
      `);
    };

    window.executeFbClonePages = async postId => {
      const checked = Array.from(document.querySelectorAll('.qm-fb-clone-chk:checked')).map(el => el.value);
      if (!checked.length) return toast('Chọn ít nhất 1 Fanpage đích để nhân bản.');
      const sdate = $('qmFbCloneDate')?.value || '';
      const stime = $('qmFbCloneTime')?.value || '';
      try {
        const res = await req('/api/fb/clone-pages', {
          method: 'POST',
          body: JSON.stringify({ post_id: postId, target_channel_ids: checked, scheduled_date: sdate, scheduled_time: stime }),
        });
        closeQuickModal();
        toast(`📋 Đã nhân bản thành công ${res.created_count} bài sang các Fanpage đã chọn!`);
        await loadData();
      } catch (e) { toast(`❌ ${e.message}`); }
    };

    window.openFbFeedPreviewModal = (postId, ev = null) => window.openMobilePreviewModal(postId, ev);

    window.toggleFbModulePageFilter = chId => {
      FB_MOD_CHANNEL_FILTER = (FB_MOD_CHANNEL_FILTER === chId) ? '' : (chId || '');
      FB_MOD_PAGE_LIMIT = 35;
      renderFacebookModuleView();
    };

    window.publishFacebookPostSmart = async (postId, scheduleOnMeta = false, ev = null) => {
      if (ev) ev.stopPropagation();
      try {
        const res = await req('/api/fb/publish', {
          method: 'POST',
          body: JSON.stringify({ post_id: postId, schedule_on_meta: Boolean(scheduleOnMeta) }),
        });
        if (res.engine === 'graph_api') {
          toast(res.scheduled_on_meta
            ? '📅 Đã hẹn giờ cứng bài viết lên Meta Graph API!'
            : `🚀 Đã đăng ngầm lên Fanpage qua Graph API${res.first_comment_posted ? ' + Tự bắn First Comment thành công!' : '!'}`);
        } else {
          toast(res.note || '💻 Đã đẩy bài sang Chrome Profile!');
        }
        await loadData();
        if (ACTIVE_DOC_ID === postId && res.post) populateSidePeek(res.post);
      } catch (e) { toast(e.message); }
    };

    window.publishCurrentDocFbApi = async () => {
      if (!ACTIVE_DOC_ID) return;
      await autoSaveDoc();
      await publishFacebookPostSmart(ACTIVE_DOC_ID, false);
    };

    window.syncFbGraphInsights = async pid => {
      try {
        const res = await req('/api/fb/sync-insights', { method: 'POST', body: JSON.stringify({ profile_id: pid }) });
        toast(`📊 Đã kéo chỉ số thật từ Meta Graph API cho ${res.synced_count} Fanpage!`);
        await loadData();
      } catch (e) { toast(e.message); }
    };

    window.openFbUserTokenConnectModal = pid => {
      const shop = (STATE.profiles || []).find(x => x.id === pid);
      const shopName = shop ? shop.name : 'Dự án hiện tại';
      openQuickModal(`🔑 Nạp Facebook User Access Token — Server Xeon Tự Đăng 24/7`, `
        <div style="display:flex;flex-direction:column;gap:11px;">
          <div style="font-size:12px;color:var(--text-muted);line-height:1.5;background:#111420;border:1px solid var(--border-subtle);border-radius:8px;padding:9px 11px;">
            Dán <b>1 User Access Token</b> của bạn vào ô dưới. Server Xeon sẽ tự gọi <code>/v21.0/me/accounts</code> quét toàn bộ Fanpage bạn làm Admin, <b>tự tách Page Access Token con + Page ID</b> cho từng Fanpage và giữ kín trên Server (nhân sự Content trên Mac chỉ tải bài/ảnh lên, không bao giờ thấy Token).
          </div>
          <div>
            <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Tên gợi nhớ nguồn Token:</label>
            <input id="qmFbUserLabel" class="brand-input" style="width:100%;" value="FB User Token — ${esc(shopName)}" placeholder="VD: FB Cá nhân Danny">
          </div>
          <div>
            <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Facebook User Access Token (hoặc Page Token):</label>
            <input id="qmFbUserToken" type="password" class="brand-input" style="width:100%;" placeholder="Dán mã EAA... vào đây">
          </div>
          <div style="background:rgba(16,185,129,0.06);border:1px dashed rgba(16,185,129,0.35);border-radius:8px;padding:9px 11px;display:flex;flex-direction:column;gap:7px;">
            <div style="font-size:11.5px;color:#6ee7b7;font-weight:600;">♾️ Tùy chọn đổi sang Page Token Vĩnh Viễn (nếu bạn đang dán User Token ngắn hạn 1–2 giờ):</div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
              <input id="qmFbAppId" class="brand-input" style="width:100%;font-size:12px;" placeholder="Meta App ID (bỏ trống nếu đã Long-Lived)">
              <input id="qmFbAppSecret" type="password" class="brand-input" style="width:100%;font-size:12px;" placeholder="Meta App Secret">
            </div>
          </div>
          <label style="display:flex;align-items:center;gap:8px;font-size:12px;color:var(--text);cursor:pointer;">
            <input id="qmFbAssignUnmatched" type="checkbox" checked>
            <span>Gắn luôn các Fanpage mới quét được (chưa phân dự án khác) vào <b>${esc(shopName)}</b></span>
          </label>
          <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px;">
            <button type="button" class="btn-notion" onclick="closeQuickModal()">Hủy</button>
            <button type="button" class="btn-notion primary" onclick="submitFbUserTokenConnectModal('${esc(pid || '')}')">⚡ Quét Fanpage &amp; Lưu Lên Server Xeon</button>
          </div>
        </div>
      `);
    };

    window.submitFbUserTokenConnectModal = async pid => {
      const label = ($('qmFbUserLabel')?.value || '').trim() || 'Facebook User Access Token';
      const access_token = ($('qmFbUserToken')?.value || '').trim();
      const app_id = ($('qmFbAppId')?.value || '').trim();
      const app_secret = ($('qmFbAppSecret')?.value || '').trim();
      const assign_unmatched_to_target = Boolean($('qmFbAssignUnmatched')?.checked);
      if (!access_token) return toast('Hãy dán Facebook User Access Token (EAA...) vào ô!');
      try {
        toast('⏳ Server Xeon đang trao đổi Token & quét danh sách Fanpage từ Meta Graph API...');
        const res = await req('/api/routing/bm', {
          method: 'POST',
          body: JSON.stringify({
            label,
            access_token,
            app_id,
            app_secret,
            target_profile_id: pid || '',
            assign_unmatched_to_target,
            sync_now: true,
          }),
        });
        closeQuickModal();
        const pagesCnt = res.sync?.pages_discovered || 0;
        const ownerTxt = res.sync?.owner_name ? ` (TK: ${res.sync.owner_name})` : '';
        toast(`✅ Đã nạp thành công ${pagesCnt} Fanpage${ownerTxt} lên Server Xeon — sẵn sàng tự đăng 24/7!`);
        await loadData();
        if (SHOP_SUBTAB === 'mod_fb') renderFacebookModuleView();
      } catch (e) { toast(e.message); }
    };

    window.openChannelTokenModal = (pid, chId) => {
      const shop = (STATE.profiles || []).find(x => x.id === pid);
      const ch = (shop?.channels || []).find(c => c.id === chId);
      if (!shop || !ch) return;
      const isFb = ch.platform === 'fb';
      openQuickModal(`🔑 Cấu Hình Token API — ${ch.name}`, `
        <div style="display:flex;flex-direction:column;gap:10px;">
          <div style="font-size:12px;color:var(--text-muted);line-height:1.5;">
            ${isFb
              ? 'Dán <b>User Access Token</b> (Server tự dò đúng Fanpage này để rút <b>Page Access Token con + Page ID</b>) hoặc dán trực tiếp Page Token. Để trống Page ID Server cũng tự điền!'
              : 'Dán <b>Threads User ID</b> (hoặc để <code>me</code>) và <b>Threads Access Token</b> (tùy chọn — nếu để trống hệ thống vẫn tự trả lời qua Chrome Extension).'}
          </div>
          <div>
            <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">${isFb ? 'Facebook Page ID (để trống = tự dò theo tên Fanpage):' : 'Threads User ID:'}</label>
            <input id="qmChPageId" class="brand-input" style="width:100%;" value="${esc(ch.page_id || ch.asset_id || '')}" placeholder="${isFb ? 'Tự động điền hoặc nhập số ID Page...' : 'me'}">
          </div>
          <div>
            <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">
              ${isFb ? 'User Access Token / Page Token' : 'Access Token'} ${ch.has_token ? `<span style="color:#6ee7b7;">(Đang lưu: ${esc(ch.token_preview)})</span>` : '(Chưa gắn)'}:
            </label>
            <input id="qmChAccessToken" type="password" class="brand-input" style="width:100%;" placeholder="${ch.has_token ? 'Để trống nếu giữ nguyên Token cũ, hoặc dán Token mới...' : 'EAABsbCS1iHgBO...'}">
          </div>
          ${isFb ? `
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
              <input id="qmChAppId" class="brand-input" style="width:100%;font-size:11.5px;" placeholder="Tùy chọn: App ID (đổi Token vĩnh viễn)">
              <input id="qmChAppSecret" type="password" class="brand-input" style="width:100%;font-size:11.5px;" placeholder="Tùy chọn: App Secret">
            </div>
          ` : ''}
          <div style="display:flex;justify-content:space-between;gap:8px;margin-top:6px;">
            ${ch.has_token ? `<button type="button" class="btn-notion danger" onclick="submitChannelTokenModal('${esc(pid)}', '${esc(chId)}', true)">Gỡ Token</button>` : '<span></span>'}
            <div style="display:flex;gap:8px;">
              <button type="button" class="btn-notion" onclick="closeQuickModal()">Hủy</button>
              <button type="button" class="btn-notion primary" onclick="submitChannelTokenModal('${esc(pid)}', '${esc(chId)}', false)">Lưu cấu hình API</button>
            </div>
          </div>
        </div>
      `);
    };

    window.submitChannelTokenModal = async (pid, chId, clearToken = false) => {
      const page_id = ($('qmChPageId')?.value || '').trim();
      const access_token = ($('qmChAccessToken')?.value || '').trim();
      const app_id = ($('qmChAppId')?.value || '').trim();
      const app_secret = ($('qmChAppSecret')?.value || '').trim();
      try {
        await req('/api/channels/credentials', {
          method: 'POST',
          body: JSON.stringify({
            profile_id: pid,
            channel_id: chId,
            page_id,
            app_id,
            app_secret,
            resolve_user_token: Boolean(access_token),
            ...(clearToken ? { clear_token: true } : (access_token ? { access_token } : {})),
          }),
        });
        closeQuickModal();
        toast(clearToken ? '🗑️ Đã gỡ Token khỏi kênh (chuyển về chế độ Chrome Extension).' : '✅ Đã lưu Page Token API lên Server Xeon cho Fanpage!');
        await loadData();
      } catch (e) { toast(e.message); }
    };

    // --- MODULE 2: THREADS LIVE CONVERSATION & AUTO-REPLY RADAR ---
    async function loadThreadsCommentsForShop(pid) {
      if (!pid) return;
      try {
        const res = await req(`/api/threads/comments?profile_id=${encodeURIComponent(pid)}&limit=80`);
        THREADS_COMMENTS_CACHE = res.comments || [];
        THREADS_LOADING_PID = pid;
        if (SHOP_SUBTAB === 'mod_threads' && CURRENT_PAGE === pid) {
          _paintThreadsCommentsPane(pid);
        }
      } catch (_) {}
    }

    function renderThreadsModuleView() {
      const shop = (STATE.profiles || []).find(x => x.id === CURRENT_PAGE);
      if (!shop) return;
      const mount = $('dbViewMount');
      const thChannels = (shop.channels || []).filter(c => c.platform === 'threads' && c.active !== false);
      if (TH_MOD_CHANNEL_FILTER && !thChannels.some(c => c.id === TH_MOD_CHANNEL_FILTER)) {
        TH_MOD_CHANNEL_FILTER = '';
      }
      const primaryTh = thChannels.find(c => c.id === TH_MOD_CHANNEL_FILTER) || thChannels[0] || null;
      const allThPosts = (STATE.all_posts || STATE.posts || [])
        .filter(p => p.profile_id === shop.id && p.platform === 'threads')
        .filter(p => !TH_MOD_CHANNEL_FILTER || p.channel_id === TH_MOD_CHANNEL_FILTER || (thChannels.length <= 1 && !p.channel_id));

      const thStCounts = {
        all: allThPosts.length,
        draft: allThPosts.filter(p => p.status === 'draft' || p.status === 'idea').length,
        review: allThPosts.filter(p => p.status === 'review').length,
        approved: allThPosts.filter(p => p.status === 'approved' || p.status === 'filled').length,
        posted: allThPosts.filter(p => p.status === 'posted').length,
      };

      const thRawSearch = TH_MOD_SEARCH.trim();
      const thSearchTokens = _normSmartVn(thRawSearch.replace(/^#/, '')).split(' ').filter(Boolean);
      const thStatusAndSearch = allThPosts.filter(p => {
        if (TH_MOD_STATUS_FILTER) {
          if (TH_MOD_STATUS_FILTER === 'draft' && !(p.status === 'draft' || p.status === 'idea')) return false;
          else if (TH_MOD_STATUS_FILTER === 'approved' && !(p.status === 'approved' || p.status === 'filled')) return false;
          else if (!['draft', 'approved'].includes(TH_MOD_STATUS_FILTER) && p.status !== TH_MOD_STATUS_FILTER) return false;
        }
        if (thSearchTokens.length) {
          const ch = thChannels.find(c => c.id === p.channel_id) || primaryTh;
          if (!_matchPostSmartTokens(p, thSearchTokens, shop, ch ? ch.name : '')) return false;
        }
        return true;
      });

      const thMonthRes = _resolveSmartMonthFilter(thStatusAndSearch, TH_MOD_MONTH_FILTER, thSearchTokens.length > 0, 18);
      const thPosts = thMonthRes.filteredByMonth.slice().sort((a, b) =>
        `${b.scheduled_date || ''} ${b.scheduled_time || ''}`.localeCompare(`${a.scheduled_date || ''} ${a.scheduled_time || ''}`)
      );

      const renderOneThreadCard = p => {
        const refTxt = _formatPostRef(p, shop);
        const pm = p.platform_meta || {};
        const parts = Array.isArray(pm.thread_parts) ? pm.thread_parts.filter(Boolean) : [];
        const topicTag = pm.topic_tag || '';
        const stMeta = STATUS_MAP[p.status] || { label: p.status };
        const ch = thChannels.find(c => c.id === p.channel_id) || primaryTh;
        return `
          <div class="radar-comment-card" style="cursor:pointer;" onclick="openSidePeek('${esc(p.id)}')">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <span class="ref-code-pill" onclick="copyRefCode('${esc(refTxt)}','${esc(refTxt)}',event)">${esc(refTxt)}</span>
                <strong style="font-size:12.5px;color:var(--text);">${esc(ch ? ch.name : '@threads')}</strong>
                ${topicTag ? `<span class="pill" style="font-size:10.5px;background:rgba(59,130,246,0.16);color:#93c5fd;">🏷️ ${esc(topicTag)}</span>` : ''}
                ${parts.length ? `<span class="pill" style="font-size:10.5px;background:rgba(139,92,246,0.18);color:#ddd6fe;">🧵 Chuỗi ${parts.length + 1} tầng</span>` : `<span class="pill" style="font-size:10px;">1 tầng</span>`}
              </div>
              <span class="pill status-${esc(p.status)}"><span class="status-dot"></span> ${esc(stMeta.label)}</span>
            </div>
            <div style="font-size:13px;color:var(--text);line-height:1.5;white-space:pre-wrap;">${esc((p.caption || p.title || '(Chưa viết Tầng 1)').slice(0, 220))}</div>
            ${parts.length ? `<div style="font-size:11.5px;color:#a5b4fc;border-left:2px solid rgba(99,102,241,0.45);padding-left:9px;">↳ Tầng 2: ${esc(parts[0].slice(0, 110))}${parts[0].length > 110 ? '…' : ''}</div>` : ''}
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:2px;" onclick="event.stopPropagation()">
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                ${renderInteractiveScheduleChipHtml(p)}
                <span style="font-size:11px;color:var(--text-dim);">${(p.caption || '').length}/500 kt</span>
              </div>
              <div style="display:flex;gap:5px;">
                ${!['approved', 'filled', 'posted'].includes(p.status) ? `<button type="button" class="btn-notion" style="padding:2px 8px;font-size:11px;color:#6ee7b7;" onclick="quickApproveFromHome('${esc(p.id)}', event)">✓ Duyệt</button>` : ''}
                <button type="button" class="btn-notion primary" style="padding:2px 9px;font-size:11px;" onclick="pushSinglePostToChromeQuick('${esc(p.id)}', event)">⚡ Đổ chuỗi sang Chrome</button>
              </div>
            </div>
          </div>
        `;
      };

      const thMonthGroups = [];
      const thGMap = {};
      thPosts.forEach(p => {
        const mk = _fbPostMonthKey(p);
        if (!thGMap[mk]) {
          thGMap[mk] = { key: mk, items: [] };
          thMonthGroups.push(thGMap[mk]);
        }
        thGMap[mk].items.push(p);
      });

      const postsListHtml = thMonthGroups.length ? thMonthGroups.map(grp => {
        const isCol = TH_COLLAPSED_MONTHS.has(grp.key);
        const totalInM = thMonthRes.monthCountsMap[grp.key] || grp.items.length;
        const postedInM = grp.items.filter(x => x.status === 'posted').length;
        return `
          <div onclick="toggleThMonthGroupCollapse('${esc(grp.key)}')" style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:7px 11px;border-radius:9px;background:rgba(16,26,52,0.9);border:1px solid rgba(148,192,255,0.2);cursor:pointer;user-select:none;">
            <div style="display:flex;align-items:center;gap:7px;">
              <i data-lucide="${isCol ? 'chevron-right' : 'chevron-down'}" style="width:14px;height:14px;color:#60a5fa;"></i>
              <strong style="font-size:12.5px;color:#eef6ff;">${esc(_fmtMonthGroupTitle(grp.key))}</strong>
              <span class="pill" style="font-size:10.5px;padding:1px 7px;background:rgba(56,156,255,0.22);color:#dbeafe;font-weight:700;">${totalInM} chuỗi</span>
              ${grp.key === thMonthRes.nowYm ? `<span class="pill" style="font-size:10px;padding:1px 6px;background:rgba(16,185,129,0.18);color:#6ee7b7;">Tháng này</span>` : ''}
            </div>
            <span style="font-size:11px;color:#94a3b8;font-variant-numeric:tabular-nums;">${postedInM} đã đăng · <span style="color:#60a5fa;">${isCol ? 'Mở' : 'Thu gọn'}</span></span>
          </div>
          ${isCol ? '' : grp.items.map(renderOneThreadCard).join('')}
        `;
      }).join('') : `<div style="padding:28px 16px;text-align:center;color:var(--text-dim);font-size:12.5px;border:1px dashed var(--border);border-radius:var(--radius-md);">${thSearchTokens.length ? `Không tìm thấy chuỗi Thread khớp "<b>${esc(thRawSearch)}</b>". <button type="button" class="btn-notion" style="margin-left:6px;padding:2px 8px;font-size:11px;" onclick="clearThSmartSearch()">Xóa tìm kiếm</button>` : 'Chưa có bài Threads nào. Bấm <b>+ Tạo chuỗi Thread</b> để bắt đầu kéo reach tự nhiên!'}</div>`;

      const thFilterBarHtml = `
        <div class="fb-filter-bar" style="padding:9px 11px;gap:8px;">
          <div style="display:flex;gap:5px;flex-wrap:wrap;align-items:center;">
            ${thChannels.length > 1 ? `
              <button type="button" class="fb-filter-chip ${!TH_MOD_CHANNEL_FILTER ? 'active' : ''}" style="padding:3px 8px;font-size:11px;" onclick="TH_MOD_CHANNEL_FILTER='';renderThreadsModuleView()">Mọi kênh <span class="cnt">${thChannels.length}</span></button>
              ${thChannels.map(ch => `<button type="button" class="fb-filter-chip ${TH_MOD_CHANNEL_FILTER === ch.id ? 'active' : ''}" style="padding:3px 8px;font-size:11px;" onclick="TH_MOD_CHANNEL_FILTER=(TH_MOD_CHANNEL_FILTER==='${esc(ch.id)}'?'':'${esc(ch.id)}');renderThreadsModuleView()">${esc(ch.name)}</button>`).join('')}
              <span class="bar-v-sep"></span>
            ` : ''}
            <button type="button" class="fb-filter-chip ${!TH_MOD_STATUS_FILTER ? 'active' : ''}" style="padding:3px 8px;font-size:11px;" onclick="TH_MOD_STATUS_FILTER='';renderThreadsModuleView()">Tất cả <span class="cnt">${thStCounts.all}</span></button>
            <button type="button" class="fb-filter-chip ${TH_MOD_STATUS_FILTER === 'draft' ? 'active' : ''}" style="padding:3px 8px;font-size:11px;" onclick="TH_MOD_STATUS_FILTER='draft';renderThreadsModuleView()">Nháp <span class="cnt">${thStCounts.draft}</span></button>
            <button type="button" class="fb-filter-chip ${TH_MOD_STATUS_FILTER === 'review' ? 'active' : ''}" style="padding:3px 8px;font-size:11px;" onclick="TH_MOD_STATUS_FILTER='review';renderThreadsModuleView()">Chờ duyệt <span class="cnt">${thStCounts.review}</span></button>
            <button type="button" class="fb-filter-chip ${TH_MOD_STATUS_FILTER === 'approved' ? 'active' : ''}" style="padding:3px 8px;font-size:11px;" onclick="TH_MOD_STATUS_FILTER='approved';renderThreadsModuleView()">Đã duyệt <span class="cnt">${thStCounts.approved}</span></button>
            <button type="button" class="fb-filter-chip ${TH_MOD_STATUS_FILTER === 'posted' ? 'active' : ''}" style="padding:3px 8px;font-size:11px;" onclick="TH_MOD_STATUS_FILTER='posted';renderThreadsModuleView()">Đã đăng <span class="cnt">${thStCounts.posted}</span></button>
          </div>
          <div class="fb-smart-subbar" style="padding-top:7px;">
            <div class="fb-smart-search-box" style="max-width:100%;">
              <i data-lucide="search" style="width:13.5px;height:13.5px;color:#7dd3fc;flex-shrink:0;"></i>
              <input id="thSmartSearchInp" class="fb-smart-search-inp" placeholder="Tìm nhanh chuỗi Thread, tầng 2-4, chủ đề, #KH (không dấu)..." value="${esc(TH_MOD_SEARCH)}" oninput="onThSmartSearchInput(this.value)">
              ${TH_MOD_SEARCH ? `<button type="button" onclick="clearThSmartSearch()" style="background:none;border:none;color:#94a3b8;cursor:pointer;padding:2px 4px;font-size:12px;">✕</button>` : ''}
            </div>
            <div class="fb-month-rail">
              <span style="font-size:11px;color:#8da0c2;font-weight:600;">Tháng:</span>
              ${thMonthRes.sortedMonthKeys.map(mk => {
                const isAct = thMonthRes.effMonthFilter === mk;
                const lbl = mk === 'unscheduled' ? 'Chưa lịch' : `Thg ${Number(mk.split('-')[1])}/${mk.split('-')[0]}`;
                return `<button type="button" class="fb-filter-chip ${isAct ? 'active' : ''}" style="padding:3px 8px;font-size:11px;" onclick="setThMonthFilter('${esc(mk)}')">${esc(lbl)} <span class="cnt">${thMonthRes.monthCountsMap[mk]}</span></button>`;
              }).join('')}
              <button type="button" class="fb-filter-chip ${thMonthRes.effMonthFilter === 'all' ? 'active' : ''}" style="padding:3px 8px;font-size:11px;" onclick="setThMonthFilter('all')">Tất cả <span class="cnt">${thStatusAndSearch.length}</span></button>
            </div>
          </div>
        </div>
      `;

      const modeControlsHtml = thChannels.map(ch => {
        const isAuto = ch.reply_mode === 'autopilot';
        return `
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:7px 10px;background:#0e111a;border:1px solid var(--border-subtle);border-radius:var(--radius-md);flex-wrap:wrap;">
            <span style="font-size:12px;font-weight:600;color:var(--text);">🧵 ${esc(ch.name)}</span>
            <div style="display:inline-flex;gap:5px;">
              <button type="button" class="btn-notion ${isAuto ? 'primary' : ''}" style="padding:2px 8px;font-size:11px;${isAuto ? 'background:rgba(16,185,129,0.22);border-color:rgba(16,185,129,0.5);color:#6ee7b7;' : ''}" onclick="setThreadsChannelReplyMode('${esc(shop.id)}', '${esc(ch.id)}', 'autopilot')" title="Câu tương tác nhẹ AI tự trả lời ngay; câu hỏi bệnh lý/giá vẫn tự chặn lại chờ Content duyệt">
                🟢 Auto-Pilot (Tự đối đáp)
              </button>
              <button type="button" class="btn-notion ${!isAuto ? 'primary' : ''}" style="padding:2px 8px;font-size:11px;${!isAuto ? 'background:rgba(245,158,11,0.2);border-color:rgba(245,158,11,0.48);color:#fcd34d;' : ''}" onclick="setThreadsChannelReplyMode('${esc(shop.id)}', '${esc(ch.id)}', 'copilot')" title="Mọi comment AI đều soạn sẵn câu trả lời nằm chờ Content bấm Gửi 1 chạm">
                🟡 Co-Pilot (Duyệt 1 chạm)
              </button>
            </div>
          </div>
        `;
      }).join('');

      mount.innerHTML = `
        <div class="threads-workstation-grid">
          <!-- LEFT: THREADS CHAIN COMPOSER & POST QUEUE -->
          <div class="brand-voice-card" style="gap:11px;padding:14px 16px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;border-bottom:1px solid var(--border);padding-bottom:10px;">
              <div>
                <strong style="font-size:14.5px;color:var(--text);">🧵 Chuỗi Bài Threads &amp; Chủ Đề (${allThPosts.length} bài)</strong>
                <div style="font-size:11.5px;color:var(--text-muted);margin-top:2px;">Tối ưu chuỗi 2–4 tầng (≤ 500 kt/tầng) + gắn 1 Chủ đề (Topic Tag) để ăn đề xuất người lạ.</div>
              </div>
              <button type="button" class="btn-notion primary" onclick="createNewPostForShop('${esc(shop.id)}', 'threads', '${esc(primaryTh ? primaryTh.id : '')}')">
                + Tạo chuỗi Thread
              </button>
            </div>
            ${thFilterBarHtml}
            <div style="display:flex;flex-direction:column;gap:9px;">
              ${postsListHtml}
            </div>
          </div>

          <!-- RIGHT: REALTIME COMMENT RADAR (AI REPLY & CONTENT OBSERVATION) -->
          <div class="brand-voice-card" style="gap:11px;padding:14px 16px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;border-bottom:1px solid var(--border);padding-bottom:10px;">
              <div>
                <strong style="font-size:14.5px;color:var(--text);">📡 Radar Comment Liên Tục (AI Trả Lời &amp; Quan Sát)</strong>
                <div style="font-size:11.5px;color:var(--text-muted);margin-top:2px;">Extension tự quét mỗi 2 phút. Câu hỏi bệnh lý/giá luôn tự khóa lại để Content kiểm duyệt.</div>
              </div>
              <div style="display:flex;gap:6px;">
                <button type="button" class="btn-notion" style="padding:4px 9px;font-size:11px;" onclick="openSimulateThreadsCommentModal('${esc(shop.id)}')" title="Nhập hoặc giả lập comment khách để test luồng AI trả lời">+ Nhập Cmt</button>
                <button type="button" class="btn-notion primary" style="padding:4px 9px;font-size:11px;" onclick="triggerThreadsRadarScan('${esc(shop.id)}')">📡 Quét ngay</button>
              </div>
            </div>
            ${modeControlsHtml}
            <div id="threadsCommentsStreamMount" style="display:flex;flex-direction:column;gap:9px;">
              <div style="padding:20px;text-align:center;color:var(--text-dim);font-size:12px;">Đang tải luồng hội thoại Threads...</div>
            </div>
          </div>
        </div>
      `;
      refreshIcons();
      if (THREADS_LOADING_PID === shop.id && THREADS_COMMENTS_CACHE.length) {
        _paintThreadsCommentsPane(shop.id);
      }
      loadThreadsCommentsForShop(shop.id);
    }

    function _paintThreadsCommentsPane(pid) {
      const box = $('threadsCommentsStreamMount');
      if (!box) return;
      const allCmts = THREADS_COMMENTS_CACHE.filter(c => c.profile_id === pid);
      const pendingCnt = allCmts.filter(c => ['new', 'ai_drafted'].includes(c.status)).length;
      const repliedCnt = allCmts.filter(c => c.status === 'replied').length;

      const filtered = allCmts.filter(c => {
        if (THREADS_COMMENT_FILTER === 'pending') return ['new', 'ai_drafted'].includes(c.status);
        if (THREADS_COMMENT_FILTER === 'replied') return c.status === 'replied';
        return c.status !== 'ignored';
      });

      const tabsHtml = `
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <button type="button" class="btn-notion ${THREADS_COMMENT_FILTER === 'pending' ? 'primary' : ''}" style="padding:3px 9px;font-size:11.5px;" onclick="THREADS_COMMENT_FILTER='pending';_paintThreadsCommentsPane('${esc(pid)}')">
            🟡 Chờ duyệt / Mới (${pendingCnt})
          </button>
          <button type="button" class="btn-notion ${THREADS_COMMENT_FILTER === 'replied' ? 'primary' : ''}" style="padding:3px 9px;font-size:11.5px;" onclick="THREADS_COMMENT_FILTER='replied';_paintThreadsCommentsPane('${esc(pid)}')">
            🤖 Đã trả lời — Quan sát (${repliedCnt})
          </button>
          <button type="button" class="btn-notion ${THREADS_COMMENT_FILTER === 'all' ? 'primary' : ''}" style="padding:3px 9px;font-size:11.5px;" onclick="THREADS_COMMENT_FILTER='all';_paintThreadsCommentsPane('${esc(pid)}')">
            Tất cả (${allCmts.length})
          </button>
        </div>
      `;

      const cardsHtml = filtered.map(c => {
        const isMed = c.risk_level === 'medical_sales';
        const isDone = c.status === 'replied';
        return `
          <div class="radar-comment-card ${isMed && !isDone ? 'medical' : ''} ${isDone ? 'replied' : ''}">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <strong style="font-size:12.5px;color:#93c5fd;">${esc(c.author_handle || '@khach')}</strong>
                <span style="font-size:11px;color:var(--text-dim);">→ ${esc(c.channel_name || 'Threads')}</span>
                ${isMed
                  ? `<span class="pill" style="font-size:10px;background:rgba(245,158,11,0.18);color:#fcd34d;">🩺 Hỏi Bệnh lý / Giá — Cần duyệt</span>`
                  : `<span class="pill" style="font-size:10px;background:rgba(16,185,129,0.14);color:#6ee7b7;">💬 Tương tác</span>`}
              </div>
              <span style="font-size:10.5px;color:var(--text-dim);">${esc((c.created_at || '').slice(5, 16).replace('T', ' '))}</span>
            </div>
            <div style="font-size:13px;color:var(--text);background:#0c0e15;border:1px solid var(--border-subtle);border-radius:6px;padding:8px 10px;line-height:1.45;">
              "${esc(c.comment_text)}"
              ${c.thread_url ? ` <a href="${esc(c.thread_url)}" target="_blank" style="color:#93c5fd;font-size:11px;text-decoration:none;">Mở bài ↗</a>` : ''}
            </div>
            ${isDone ? `
              <div style="font-size:12px;color:#a7f3d0;background:rgba(16,185,129,0.09);border:1px solid rgba(16,185,129,0.28);border-radius:6px;padding:7px 10px;">
                <div style="font-size:10.5px;font-weight:700;color:#6ee7b7;margin-bottom:2px;">
                  ${c.replied_by === 'anti_auto' ? '🤖 AI Auto-Pilot đã tự động trả lời:' : '✅ Đã duyệt & gửi trả lời:'}
                </div>
                ${esc(c.final_reply || c.ai_draft_reply)}
              </div>
            ` : `
              <div style="display:flex;flex-direction:column;gap:6px;">
                <textarea id="thReplyDraft_${esc(c.id)}" class="native-block-textarea" rows="2" style="font-size:12.5px;padding:7px 9px;" placeholder="Câu trả lời của AI (có thể sửa trực tiếp)...">${esc(c.ai_draft_reply || '')}</textarea>
                <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
                  <button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;color:var(--text-dim);" onclick="submitThreadsCommentAction('${esc(c.id)}', 'ignore')">Bỏ qua</button>
                  <div style="display:flex;gap:6px;">
                    <button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;" onclick="submitThreadsCommentAction('${esc(c.id)}', 'draft')">Lưu nháp</button>
                    <button type="button" class="btn-notion primary" style="padding:3px 10px;font-size:11.5px;background:rgba(16,185,129,0.24);border-color:rgba(16,185,129,0.55);color:#6ee7b7;" onclick="submitThreadsCommentAction('${esc(c.id)}', 'send')">✓ Duyệt &amp; Bắn trả lời</button>
                  </div>
                </div>
              </div>
            `}
          </div>
        `;
      }).join('') || `
        <div style="padding:26px 14px;text-align:center;color:var(--text-dim);font-size:12px;border:1px dashed var(--border);border-radius:var(--radius-md);">
          ${THREADS_COMMENT_FILTER === 'pending'
            ? '🎉 Không còn comment Threads nào tồn đọng! Khi khách bình luận mới, chuông đỏ sẽ nhảy tức thì tại đây.'
            : 'Chưa có lịch sử comment trong mục này.'}
        </div>
      `;

      box.innerHTML = `${tabsHtml}<div style="display:flex;flex-direction:column;gap:8px;max-height:580px;overflow-y:auto;padding-right:2px;">${cardsHtml}</div>`;
    }

    window.setThreadsChannelReplyMode = async (pid, chId, mode) => {
      try {
        await req('/api/channels/credentials', {
          method: 'POST',
          body: JSON.stringify({ profile_id: pid, channel_id: chId, reply_mode: mode }),
        });
        toast(mode === 'autopilot'
          ? '🟢 Đã bật Auto-Pilot: AI tự trả lời ngay tương tác nhẹ, câu bệnh lý/giá vẫn chặn lại chờ duyệt!'
          : '🟡 Đã bật Co-Pilot: AI soạn sẵn câu trả lời nằm chờ Content bấm Gửi 1 chạm!');
        await loadData();
      } catch (e) { toast(e.message); }
    };

    window.submitThreadsCommentAction = async (cid, action) => {
      const reply_text = ($(`thReplyDraft_${cid}`)?.value || '').trim();
      try {
        const res = await req(`/api/threads/comments/${encodeURIComponent(cid)}/reply`, {
          method: 'POST',
          body: JSON.stringify({ action, reply_text }),
        });
        if (action === 'send') {
          toast(res.delivery === 'chrome_extension' ? '⚡ Đã bắn câu trả lời xuống Chrome Threads!' : '✅ Đã gửi câu trả lời Threads!');
        } else if (action === 'ignore') {
          toast('Đã ẩn comment khỏi hàng chờ.');
        } else {
          toast('💾 Đã lưu bản nháp trả lời.');
        }
        await loadData();
        await loadThreadsCommentsForShop(CURRENT_PAGE);
      } catch (e) { toast(e.message); }
    };

    window.triggerThreadsRadarScan = async pid => {
      try {
        const res = await req('/api/threads/radar-scan', { method: 'POST', body: JSON.stringify({ profile_id: pid, open_background: true }) });
        toast(res.note || '📡 Đang quét comment mới từ Chrome Threads...');
        setTimeout(() => loadThreadsCommentsForShop(pid), 4000);
      } catch (e) { toast(e.message); }
    };

    window.openSimulateThreadsCommentModal = pid => {
      const shop = (STATE.profiles || []).find(x => x.id === pid);
      if (!shop) return;
      openQuickModal(`💬 Nhập / Giả Lập Comment Threads — ${shop.name}`, `
        <div style="display:flex;flex-direction:column;gap:9px;">
          <div style="font-size:12px;color:var(--text-muted);">Dùng để dán nhanh comment khách cần AI soạn câu trả lời hoặc test chế độ Auto-Pilot / Co-Pilot chắn rủi ro y khoa.</div>
          <input id="qmSimThAuthor" class="brand-input" value="@khach_skincare" placeholder="@handle người bình luận">
          <textarea id="qmSimThText" class="native-block-textarea" rows="3" placeholder="VD: Da mới peel xong bị đỏ rát dùng B5 được không shop? Giá bao nhiêu ạ?"></textarea>
          <input id="qmSimThUrl" class="brand-input" placeholder="Link bài Threads (tùy chọn)">
          <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px;">
            <button type="button" class="btn-notion" onclick="closeQuickModal()">Hủy</button>
            <button type="button" class="btn-notion primary" onclick="submitSimulateThreadsComment('${esc(pid)}')">Đẩy vào Radar</button>
          </div>
        </div>
      `);
    };

    window.submitSimulateThreadsComment = async pid => {
      const author_handle = ($('qmSimThAuthor')?.value || '@khach_threads').trim();
      const comment_text = ($('qmSimThText')?.value || '').trim();
      const thread_url = ($('qmSimThUrl')?.value || '').trim();
      if (!comment_text) return toast('Nhập nội dung comment!');
      try {
        await req('/api/threads/comments/ingest', {
          method: 'POST',
          body: JSON.stringify({ profile_id: pid, items: [{ author_handle, comment_text, thread_url }] }),
        });
        closeQuickModal();
        await loadData();
        await loadThreadsCommentsForShop(pid);
      } catch (e) { toast(e.message); }
    };

    window.pushSinglePostToChromeQuick = async (postId, ev = null) => {
      if (ev) ev.stopPropagation();
      try {
        const res = await req('/api/anti/dispatch', {
          method: 'POST',
          body: JSON.stringify({ mode: 'push_chrome', post_id: postId }),
        });
        toast(`⚡ Đã đổ bài sang Chrome Profile (${res.device_id})!`);
        await loadData();
      } catch (e) { toast(e.message); }
    };

    // --- MODULE 3: TIKTOK & SHORT VIDEO (EAGLE LOCAL-FIRST -> FB REELS CROSSPOST) ---
    function renderTiktokModuleView() {
      const shop = (STATE.profiles || []).find(x => x.id === CURRENT_PAGE);
      if (!shop) return;
      const mount = $('dbViewMount');
      const tkChannels = (shop.channels || []).filter(c => c.platform === 'tiktok' && c.active !== false);
      if (TK_MOD_CHANNEL_FILTER && !tkChannels.some(c => c.id === TK_MOD_CHANNEL_FILTER)) {
        TK_MOD_CHANNEL_FILTER = '';
      }
      const primaryTk = tkChannels.find(c => c.id === TK_MOD_CHANNEL_FILTER) || tkChannels[0] || null;
      const chFilteredTkPosts = (STATE.all_posts || STATE.posts || [])
        .filter(p => p.profile_id === shop.id && p.platform === 'tiktok')
        .filter(p => !TK_MOD_CHANNEL_FILTER || p.channel_id === TK_MOD_CHANNEL_FILTER || (tkChannels.length <= 1 && !p.channel_id));

      const tkStCounts = {
        all: chFilteredTkPosts.length,
        draft: chFilteredTkPosts.filter(p => p.status === 'draft' || p.status === 'idea').length,
        review: chFilteredTkPosts.filter(p => p.status === 'review').length,
        approved: chFilteredTkPosts.filter(p => p.status === 'approved' || p.status === 'filled').length,
        posted: chFilteredTkPosts.filter(p => p.status === 'posted').length,
      };

      const tkRawSearch = TK_MOD_SEARCH.trim();
      const tkSearchTokens = _normSmartVn(tkRawSearch.replace(/^#/, '')).split(' ').filter(Boolean);
      const tkStatusAndSearch = chFilteredTkPosts.filter(p => {
        if (TK_MOD_STATUS_FILTER) {
          if (TK_MOD_STATUS_FILTER === 'draft' && !(p.status === 'draft' || p.status === 'idea')) return false;
          else if (TK_MOD_STATUS_FILTER === 'approved' && !(p.status === 'approved' || p.status === 'filled')) return false;
          else if (!['draft', 'approved'].includes(TK_MOD_STATUS_FILTER) && p.status !== TK_MOD_STATUS_FILTER) return false;
        }
        if (tkSearchTokens.length) {
          const ch = tkChannels.find(c => c.id === p.channel_id) || primaryTk;
          if (!_matchPostSmartTokens(p, tkSearchTokens, shop, ch ? ch.name : '')) return false;
        }
        return true;
      });

      const tkMonthRes = _resolveSmartMonthFilter(tkStatusAndSearch, TK_MOD_MONTH_FILTER, tkSearchTokens.length > 0, 20);
      const tkPosts = tkMonthRes.filteredByMonth.slice().sort((a, b) =>
        `${b.scheduled_date || ''} ${b.scheduled_time || ''}`.localeCompare(`${a.scheduled_date || ''} ${a.scheduled_time || ''}`)
      );

      const chBarHtml = `
        <div class="fb-filter-bar">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            ${tkChannels.length ? `
              <button type="button" class="fb-filter-chip ${!TK_MOD_CHANNEL_FILTER ? 'active' : ''}" onclick="TK_MOD_CHANNEL_FILTER='';renderTiktokModuleView()">Tất cả kênh <span class="cnt">${tkChannels.length}</span></button>
              ${tkChannels.map(ch => `
                <button type="button" class="fb-filter-chip ${TK_MOD_CHANNEL_FILTER === ch.id ? 'active' : ''}" data-tip="${esc(ch.name)}" onclick="TK_MOD_CHANNEL_FILTER=(TK_MOD_CHANNEL_FILTER==='${esc(ch.id)}'?'':'${esc(ch.id)}');renderTiktokModuleView()">
                  ${_mpPlatBadgeHtml('tiktok')} <span>${esc(ch.name)}</span>
                </button>
              `).join('')}
              <span class="bar-v-sep"></span>
            ` : ''}
            <div class="fb-status-seg">
              <button type="button" class="fb-filter-chip ${!TK_MOD_STATUS_FILTER ? 'active' : ''}" onclick="TK_MOD_STATUS_FILTER='';renderTiktokModuleView()">Tất cả <span class="cnt">${tkStCounts.all}</span></button>
              <button type="button" class="fb-filter-chip ${TK_MOD_STATUS_FILTER === 'draft' ? 'active' : ''}" onclick="TK_MOD_STATUS_FILTER='draft';renderTiktokModuleView()">Nháp <span class="cnt">${tkStCounts.draft}</span></button>
              <button type="button" class="fb-filter-chip ${TK_MOD_STATUS_FILTER === 'review' ? 'active' : ''}" onclick="TK_MOD_STATUS_FILTER='review';renderTiktokModuleView()">Chờ duyệt <span class="cnt">${tkStCounts.review}</span></button>
              <button type="button" class="fb-filter-chip ${TK_MOD_STATUS_FILTER === 'approved' ? 'active' : ''}" onclick="TK_MOD_STATUS_FILTER='approved';renderTiktokModuleView()">Đã duyệt <span class="cnt">${tkStCounts.approved}</span></button>
              <button type="button" class="fb-filter-chip ${TK_MOD_STATUS_FILTER === 'posted' ? 'active' : ''}" onclick="TK_MOD_STATUS_FILTER='posted';renderTiktokModuleView()">Đã đăng <span class="cnt">${tkStCounts.posted}</span></button>
            </div>
          </div>
          <div class="mp-seg">
            <button type="button" class="mp-seg-btn ${TK_MOD_VIEW === 'list' ? 'active' : ''}" onclick="TK_MOD_VIEW='list';renderTiktokModuleView()"><i data-lucide="film" style="width:13px;height:13px;"></i> Danh sách clip</button>
            <button type="button" class="mp-seg-btn ${TK_MOD_VIEW === 'calendar' ? 'active' : ''}" onclick="TK_MOD_VIEW='calendar';renderTiktokModuleView()"><i data-lucide="calendar-days" style="width:13px;height:13px;"></i> Lịch đăng</button>
          </div>
          ${TK_MOD_VIEW === 'list' ? `
            <div class="fb-smart-subbar">
              <div class="fb-smart-search-box">
                <i data-lucide="search" style="width:14px;height:14px;color:#7dd3fc;flex-shrink:0;"></i>
                <input id="tkSmartSearchInp" class="fb-smart-search-inp" placeholder="Tìm nhanh clip theo #KH, tiêu đề, kịch bản 0-3s, caption SEO, kênh (không dấu)..." value="${esc(TK_MOD_SEARCH)}" oninput="onTkSmartSearchInput(this.value)">
                ${TK_MOD_SEARCH ? `<button type="button" onclick="clearTkSmartSearch()" style="background:none;border:none;color:#94a3b8;cursor:pointer;padding:2px 4px;font-size:12px;">✕</button>` : ''}
              </div>
              <div class="fb-month-rail">
                <span style="font-size:11.5px;color:#8da0c2;font-weight:600;margin-right:2px;"><i data-lucide="calendar" style="width:12px;height:12px;vertical-align:-1px;"></i> Tháng:</span>
                ${tkMonthRes.sortedMonthKeys.map(mk => {
                  const isAct = tkMonthRes.effMonthFilter === mk;
                  const lbl = mk === 'unscheduled' ? 'Chưa đặt lịch' : `Thg ${Number(mk.split('-')[1])}/${mk.split('-')[0]}`;
                  return `<button type="button" class="fb-filter-chip ${isAct ? 'active' : ''}" style="padding:4px 9px;font-size:11.5px;" onclick="setTkMonthFilter('${esc(mk)}')">${esc(lbl)} <span class="cnt">${tkMonthRes.monthCountsMap[mk]}</span></button>`;
                }).join('')}
                <button type="button" class="fb-filter-chip ${tkMonthRes.effMonthFilter === 'all' ? 'active' : ''}" style="padding:4px 9px;font-size:11.5px;" onclick="setTkMonthFilter('all')">Tất cả tháng <span class="cnt">${tkStatusAndSearch.length}</span></button>
              </div>
            </div>
          ` : ''}
        </div>
      `;

      const renderOneTkCard = p => {
        const refTxt = _formatPostRef(p, shop);
        const firstM = (p.media && p.media[0]) || null;
        const thumbSrc = _resolveMediaThumbSrc(firstM) || (p.image_path ? `/api/image?path=${encodeURIComponent(p.image_path)}` : '');
        const durTxt = firstM ? _fmtDuration(firstM.duration) : '';
        const scriptTxt = String((p.platform_meta || {}).video_script || '').trim();
        const stMeta = STATUS_MAP[p.status] || { label: p.status };
        const ch = tkChannels.find(c => c.id === p.channel_id) || primaryTk;
        return `
          <div class="tiktok-video-card">
            <div onclick="openSidePeek('${esc(p.id)}')" style="cursor:pointer;position:relative;width:120px;height:165px;border-radius:10px;background:#0b0d14;border:1px solid var(--border);overflow:hidden;display:flex;align-items:center;justify-content:center;">
              ${thumbSrc
                ? `<img src="${esc(thumbSrc)}" alt="" style="width:100%;height:100%;object-fit:cover;" onerror="this.style.display='none'">`
                : `<div style="text-align:center;color:var(--text-dim);font-size:11px;padding:8px;">🎬<br>Chưa gắn<br>Video Eagle</div>`}
              ${firstM ? `<span class="eagle-vid-badge">🦅 ${durTxt || 'VIDEO'}</span>` : ''}
            </div>

            <div style="display:flex;flex-direction:column;gap:7px;min-width:0;">
              <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">
                <span class="ref-code-pill" onclick="copyRefCode('${esc(refTxt)}','${esc(refTxt)}',event)">${esc(refTxt)}</span>
                <strong style="font-size:14px;color:var(--text);cursor:pointer;" onclick="openSidePeek('${esc(p.id)}')">${esc(p.title || 'Chưa có tiêu đề Video')}</strong>
                <span class="pill tiktok">${esc(ch ? ch.name : 'TIKTOK')}</span>
                <span class="pill status-${esc(p.status)}"><span class="status-dot"></span> ${esc(stMeta.label)}</span>
                ${renderInteractiveScheduleChipHtml(p)}
              </div>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
                <div style="background:#0c0e15;border:1px solid var(--border-subtle);border-radius:8px;padding:8px 10px;">
                  <div style="font-size:10.5px;font-weight:700;color:#fcd34d;margin-bottom:3px;">🎬 KỊCH BẢN QUAY / CHỮ 0-3S TRÊN CLIP</div>
                  <div style="font-size:12px;color:var(--text-muted);white-space:pre-wrap;max-height:78px;overflow:hidden;">${esc(scriptTxt || '(Chưa nhập kịch bản quay — bấm vào bài để xem/nhập)')}</div>
                </div>
                <div style="background:#0c0e15;border:1px solid var(--border-subtle);border-radius:8px;padding:8px 10px;">
                  <div style="font-size:10.5px;font-weight:700;color:#93c5fd;margin-bottom:3px;">📝 CAPTION SEO ĐỔ VÀO TIKTOK STUDIO</div>
                  <div style="font-size:12px;color:var(--text);white-space:pre-wrap;max-height:78px;overflow:hidden;">${esc(p.caption || '(Chưa có caption SEO)')}</div>
                </div>
              </div>
            </div>

            <div style="display:flex;flex-direction:column;gap:6px;min-width:154px;">
              <button type="button" class="btn-notion" style="justify-content:center;color:#93c5fd;" onclick="openMobilePreviewModal('${esc(p.id)}', event)"><i data-lucide="smartphone" style="width:13px;height:13px;"></i> Xem ĐT 9:16</button>
              ${!['approved', 'filled', 'posted'].includes(p.status) ? `<button type="button" class="btn-notion" style="justify-content:center;color:#6ee7b7;" onclick="quickApproveFromHome('${esc(p.id)}', event)"><i data-lucide="check" style="width:13px;height:13px;"></i> Duyệt</button>` : ''}
              ${p.status !== 'posted' ? `<button type="button" class="btn-notion primary" style="justify-content:center;" onclick="pushSinglePostToChromeQuick('${esc(p.id)}', event)"><i data-lucide="send" style="width:13px;height:13px;"></i> Đăng TikTok</button>` : ''}
              <button type="button" class="btn-notion" style="justify-content:center;" onclick="openCrosspostReelsModal('${esc(p.id)}')" title="Tận dụng đúng Video Eagle này bắn chéo sang các Fanpage Facebook thành Reels"><i data-lucide="repeat" style="width:13px;height:13px;"></i> FB Reels</button>
            </div>
          </div>
        `;
      };

      const tkMonthGroups = [];
      const tkGMap = {};
      tkPosts.forEach(p => {
        const mk = _fbPostMonthKey(p);
        if (!tkGMap[mk]) {
          tkGMap[mk] = { key: mk, items: [] };
          tkMonthGroups.push(tkGMap[mk]);
        }
        tkGMap[mk].items.push(p);
      });

      const cardsHtml = tkMonthGroups.length ? tkMonthGroups.map(grp => {
        const isCol = TK_COLLAPSED_MONTHS.has(grp.key);
        const totalInM = tkMonthRes.monthCountsMap[grp.key] || grp.items.length;
        const postedInM = grp.items.filter(x => x.status === 'posted').length;
        const pendingInM = grp.items.length - postedInM;
        return `
          <div onclick="toggleTkMonthGroupCollapse('${esc(grp.key)}')" style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:9px 14px;border-radius:11px;background:rgba(16,26,52,0.9);border:1px solid rgba(148,192,255,0.2);cursor:pointer;user-select:none;">
            <div style="display:flex;align-items:center;gap:8px;">
              <i data-lucide="${isCol ? 'chevron-right' : 'chevron-down'}" style="width:15px;height:15px;color:#60a5fa;"></i>
              <strong style="font-size:13px;color:#eef6ff;">${esc(_fmtMonthGroupTitle(grp.key))}</strong>
              <span class="pill" style="font-size:11px;padding:1px 8px;background:rgba(56,156,255,0.22);color:#dbeafe;font-weight:700;">${totalInM} clip</span>
              ${grp.key === tkMonthRes.nowYm ? `<span class="pill" style="font-size:10.5px;padding:1px 7px;background:rgba(16,185,129,0.18);color:#6ee7b7;">Tháng hiện tại</span>` : ''}
            </div>
            <div style="font-size:11.5px;color:#94a3b8;font-variant-numeric:tabular-nums;">
              ${pendingInM > 0 ? `<span style="color:#fde68a;">${pendingInM} chờ/lên lịch</span> · ` : ''}<span>${postedInM} đã đăng</span>
              <span style="margin-left:8px;color:#60a5fa;">${isCol ? 'Bấm để mở' : 'Thu gọn'}</span>
            </div>
          </div>
          ${isCol ? '' : grp.items.map(renderOneTkCard).join('')}
        `;
      }).join('') : `
        <div class="brand-voice-card" style="padding:36px;text-align:center;color:var(--text-muted);">
          ${tkSearchTokens.length
            ? `Không tìm thấy clip TikTok nào khớp "<b>${esc(tkRawSearch)}</b>". <button type="button" class="btn-notion" style="margin-left:8px;padding:3px 9px;font-size:11.5px;" onclick="clearTkSmartSearch()">Xóa tìm kiếm</button>`
            : 'Chưa có bài TikTok / Short Video nào cho kênh này. Bấm <b>+ Bài mới</b> rồi gắn file từ <b>Kho Eagle</b>!'}
        </div>
      `;

      mount.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:14px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;background:var(--bg-surface);border:1px solid var(--border);border-radius:var(--radius-lg);padding:12px 16px;">
            <div>
              <strong style="font-size:14.5px;color:var(--text);display:inline-flex;align-items:center;gap:8px;">${_mpPlatBadgeHtml('tiktok')} Module TikTok &amp; Short Video (${chFilteredTkPosts.length} clip · Eagle Local-First)</strong>
              <div style="font-size:12px;color:var(--text-muted);margin-top:2px;">
                File <code>.mp4</code> nặng giữ nguyên tại ổ cứng Eagle máy Content (<code>127.0.0.1:8897</code>). Duyệt kịch bản xong 1 chạm đổ lên TikTok Studio.
              </div>
            </div>
            <button type="button" class="btn-notion primary" onclick="openMetaComposerModal('${esc(shop.id)}', 'tiktok', '${esc(primaryTk ? primaryTk.id : '')}', 'video')">
              <i data-lucide="plus" style="width:14px;height:14px;"></i> Bài mới
            </button>
          </div>
          ${chBarHtml}
          ${TK_MOD_VIEW === 'calendar' ? `<div id="tkCalendarMount"></div>` : cardsHtml}
        </div>
      `;
      if (TK_MOD_VIEW === 'calendar' && $('tkCalendarMount')) {
        renderCalendarView($('tkCalendarMount'), tkStatusAndSearch, { [shop.id]: shop });
      }
      refreshIcons();
    }

    window.openCrosspostReelsModal = postId => {
      const p = (STATE.all_posts || STATE.posts || []).find(x => x.id === postId);
      const shop = (STATE.profiles || []).find(x => x.id === p?.profile_id);
      if (!p || !shop) return;
      const fbChs = (shop.channels || []).filter(c => c.platform === 'fb' && c.active !== false);
      openQuickModal(`♻️ Bắn Chéo Video Sang Facebook Reels — #${p.ref_code || p.id}`, `
        <div style="display:flex;flex-direction:column;gap:10px;">
          <div style="font-size:12px;color:var(--text-muted);line-height:1.5;">
            Giữ nguyên Video Eagle (không tốn dung lượng Server), tự lọc bỏ hashtag <code>#tiktok/#fyp</code> và gắn sẵn First Comment chứa Link cho các Fanpage được chọn:
          </div>
          <div style="display:flex;flex-direction:column;gap:6px;max-height:190px;overflow-y:auto;">
            ${fbChs.map((c, i) => `
              <label style="display:flex;align-items:center;gap:8px;padding:7px 10px;background:#141722;border:1px solid var(--border);border-radius:6px;cursor:pointer;">
                <input type="checkbox" class="qm-reel-fb-ch" value="${esc(c.id)}" ${i === 0 ? 'checked' : ''}>
                <span style="font-size:12.5px;color:var(--text);">📘 ${esc(c.name)}</span>
              </label>
            `).join('') || '<div style="font-size:12px;color:var(--text-dim);">Dự án chưa có Fanpage cụ thể — sẽ tạo 1 bài FB Reels mặc định.</div>'}
          </div>
          <div>
            <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">First Comment gắn Link cho bài Reels (tùy chọn):</label>
            <input id="qmReelFirstComment" class="brand-input" style="width:100%;" placeholder="VD: Đặt lịch soi da / Tư vấn 1:1 tại đây ạ: https://zalo.me/...">
          </div>
          <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:6px;">
            <button type="button" class="btn-notion" onclick="closeQuickModal()">Hủy</button>
            <button type="button" class="btn-notion primary" onclick="submitCrosspostReelsModal('${esc(p.id)}')">♻️ Tạo bài FB Reels</button>
          </div>
        </div>
      `);
    };

    window.submitCrosspostReelsModal = async postId => {
      const target_channel_ids = [...document.querySelectorAll('.qm-reel-fb-ch:checked')].map(el => el.value);
      const first_comment = ($('qmReelFirstComment')?.value || '').trim();
      try {
        const res = await req('/api/tiktok/crosspost-reels', {
          method: 'POST',
          body: JSON.stringify({ post_id: postId, target_channel_ids, first_comment }),
        });
        closeQuickModal();
        toast(`♻️ Đã tạo ${res.created_count} bài Facebook Reels từ Video TikTok (chung chùm #${res.cluster_id})!`);
        await loadData();
      } catch (e) { toast(e.message); }
    };

    // -----------------------------------------------------------------
    // DAILY PAGE METRICS & GROWTH DASHBOARD (SUB-TAB: channel_metrics)
    // -----------------------------------------------------------------
    function _fmtMetricNum(n) {
      const v = Number(n || 0);
      if (v >= 1000000) return (v / 1000000).toFixed(1).replace(/\.0$/, '') + 'M';
      if (v >= 10000) return (v / 1000).toFixed(1).replace(/\.0$/, '') + 'K';
      return v.toLocaleString('vi-VN');
    }

    function _renderDeltaBadge(val, suffix = '') {
      const n = Number(val || 0);
      if (n > 0) return `<span class="delta-badge up">▲ +${_fmtMetricNum(n)}${suffix}</span>`;
      if (n < 0) return `<span class="delta-badge down">▼ -${_fmtMetricNum(Math.abs(n))}${suffix}</span>`;
      return `<span class="delta-badge flat">— 0${suffix}</span>`;
    }

    function _renderSparklineSvg(history, field = 'followers') {
      const pts = Array.isArray(history) ? history.map(h => Number(h[field] || 0)) : [];
      if (pts.length < 2) {
        if (pts.length === 1 && pts[0] > 0) {
          return `<span style="font-size:11px;color:#93c5fd;">1 mốc (${_fmtMetricNum(pts[0])})</span>`;
        }
        return `<span style="font-size:11px;color:var(--text-dim);">Chưa đủ mốc ngày</span>`;
      }
      const w = 96;
      const h = 26;
      const minV = Math.min(...pts);
      const maxV = Math.max(...pts);
      const span = Math.max(maxV - minV, 1);
      const coords = pts.map((v, i) => {
        const x = (i / (pts.length - 1)) * (w - 6) + 3;
        const y = h - 4 - ((v - minV) / span) * (h - 8);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      }).join(' ');
      const trendUp = pts[pts.length - 1] >= pts[0];
      const stroke = trendUp ? '#34d399' : '#f87171';
      return `
        <svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" style="overflow:visible;vertical-align:middle;">
          <polyline fill="none" stroke="${stroke}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" points="${coords}" />
        </svg>
      `;
    }

    // -----------------------------------------------------------------
    // ANALYTICS & CONTENT INTELLIGENCE WORKSPACE (MULTI-CHART + TREE DRILL-DOWN)
    // -----------------------------------------------------------------
    const PERF_DIGEST_FILTER = {
      project_scope: '', // '' = CURRENT_PAGE project | 'all' = Toàn hệ thống (mọi Dự án) | '<profile_id>'
      platform: '',
      channel_id: '',
      ai_plat: 'fb', // Active platform tab inside AI Strategy Block ('fb' | 'threads' | 'tiktok')
      days: 14,
      traffic_mode: 'all', // 'all' | 'organic' | 'paid'
      post_filter: 'all', // 'all' | 'winners' | 'flops' | 'video' | 'photo'
      donut_mode: 'page', // 'page' | 'source' | 'format' | 'pillar'
      kpi_expand: '', // '' | 'views' | 'video' | 'engagement' | 'traffic' | 'inbox' | 'followers'
    };
    let _ANALYTICS_LAST_CTX = '';
    const _AI_STRATEGY_MEM = {};
    let _AI_STRATEGY_BUSY = false;
    const ANALYTICS_TREE_OPEN_PLATS = new Set(['fb']);
    const ANALYTICS_TREE_OPEN_PAGES = new Set();
    const ANALYTICS_ACCORDION_OPEN = new Set();

    function _fmtDurationMs(ms) {
      const totalSec = Math.max(0, Math.round(Number(ms || 0) / 1000));
      if (totalSec < 60) return `${totalSec}s`;
      const totalMin = Math.floor(totalSec / 60);
      if (totalMin < 60) return `${totalMin} phút`;
      const totalHr = Math.floor(totalMin / 60);
      const remMin = totalMin % 60;
      if (totalHr < 24) return `${totalHr} giờ ${remMin ? remMin + 'p' : ''}`.trim();
      const days = Math.floor(totalHr / 24);
      const remHr = totalHr % 24;
      return `${days} ngày ${remHr} giờ`;
    }

    function _calcPctChange(curr, prev) {
      const c = Number(curr || 0);
      const p = Number(prev || 0);
      if (p <= 0) return c > 0 ? 100 : 0;
      return ((c - p) / p) * 100;
    }

    function _renderPctBadge(curr, prev) {
      const c = Number(curr || 0);
      const p = Number(prev || 0);
      if (c === 0 && p === 0) {
        return `<span style="font-size:11px;color:#94a3b8;font-variant-numeric:tabular-nums;">0%</span>`;
      }
      const pct = _calcPctChange(c, p);
      const absStr = Math.abs(pct) >= 100 ? Math.round(Math.abs(pct)).toLocaleString('vi-VN') : Math.abs(pct).toFixed(1).replace('.', ',');
      if (pct > 0.2) {
        return `<span style="display:inline-flex;align-items:center;gap:2px;font-size:11.5px;font-weight:600;color:#34d399;font-variant-numeric:tabular-nums;">↑ ${absStr}%</span>`;
      }
      if (pct < -0.2) {
        return `<span style="display:inline-flex;align-items:center;gap:2px;font-size:11.5px;font-weight:600;color:#f87171;font-variant-numeric:tabular-nums;">↓ ${absStr}%</span>`;
      }
      return `<span style="font-size:11px;color:#94a3b8;font-variant-numeric:tabular-nums;">0%</span>`;
    }

    function _renderMiniAreaSparkSvg(vals, color = '#38bdf8', uid = 'spk') {
      const pts = Array.isArray(vals) && vals.length ? vals.map(v => Math.max(0, Number(v || 0))) : [0, 0];
      const list = pts.length === 1 ? [0, pts[0]] : pts;
      const w = 104, h = 34;
      const maxV = Math.max(1, ...list);
      const minV = Math.min(...list);
      const span = Math.max(1, maxV - minV);
      const coords = list.map((v, i) => {
        const x = (i / (list.length - 1)) * (w - 4) + 2;
        const y = maxV === 0 ? (h - 4) : (h - 4 - ((v - minV) / span) * (h - 10));
        return { x, y };
      });
      const linePts = coords.map(p => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
      const areaPts = `M${coords[0].x.toFixed(1)},${(h - 2)} L` + coords.map(p => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' L') + ` L${coords[coords.length - 1].x.toFixed(1)},${(h - 2)} Z`;
      return `
        <svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" style="display:block;flex-shrink:0;overflow:visible;">
          <defs>
            <linearGradient id="mg_${uid}" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="${color}" stop-opacity="0.28"/>
              <stop offset="100%" stop-color="${color}" stop-opacity="0.0"/>
            </linearGradient>
          </defs>
          <path d="${areaPts}" fill="url(#mg_${uid})"/>
          <polyline fill="none" stroke="${color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" points="${linePts}"/>
        </svg>
      `;
    }

    function _buildMetaBarChartSvg(series, key, color, label) {
      const W = 560, H = 185, PAD_L = 40, PAD_R = 14, PAD_T = 16, PAD_B = 26;
      const plotW = W - PAD_L - PAD_R;
      const plotH = H - PAD_T - PAD_B;
      if (!series.length) return `<div style="height:185px;display:flex;align-items:center;justify-content:center;color:var(--text-dim);font-size:12px;">Chưa có dữ liệu.</div>`;
      const maxVal = Math.max(1, ...series.map(pt => Number(pt[key] || 0)));
      const slotW = plotW / series.length;
      const barW = Math.max(4, Math.min(22, slotW * 0.62));
      const gridLines = [0, 0.5, 1].map(t => {
        const y = (PAD_T + plotH * (1 - t)).toFixed(1);
        return `<line x1="${PAD_L}" y1="${y}" x2="${W - PAD_R}" y2="${y}" stroke="rgba(255,255,255,0.06)" stroke-dasharray="3 3"/><text x="${PAD_L - 6}" y="${Number(y) + 3}" fill="#94a3b8" font-size="9.5" text-anchor="end">${_fmtMetricNum(Math.round(maxVal * t))}</text>`;
      }).join('');
      const bars = series.map((pt, i) => {
        const v = Number(pt[key] || 0);
        const h = (v / maxVal) * plotH;
        const x = (PAD_L + i * slotW + (slotW - barW) / 2).toFixed(1);
        const y = (PAD_T + plotH - h).toFixed(1);
        const step = Math.max(1, Math.ceil(series.length / 6));
        const lbl = (i % step === 0 || i === series.length - 1)
          ? `<text x="${(Number(x) + barW / 2).toFixed(1)}" y="${H - 7}" fill="#94a3b8" font-size="9.5" text-anchor="middle">${esc((pt.date || '').slice(5))}</text>` : '';
        return `<rect x="${x}" y="${y}" width="${barW.toFixed(1)}" height="${Math.max(2, h).toFixed(1)}" rx="3" fill="${v > 0 ? color : 'rgba(255,255,255,0.05)'}"><title>${esc(pt.date)} · ${esc(label)}: ${_fmtMetricNum(v)}</title></rect>${lbl}`;
      }).join('');
      return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:185px;display:block;">${gridLines}${bars}</svg>`;
    }

    function _buildStackedBarChartSvg(series, stackDefs) {
      const W = 560, H = 190, PAD_L = 42, PAD_R = 14, PAD_T = 16, PAD_B = 28;
      const plotW = W - PAD_L - PAD_R;
      const plotH = H - PAD_T - PAD_B;
      if (!series.length) return `<div style="height:190px;display:flex;align-items:center;justify-content:center;color:var(--text-dim);font-size:12px;">Chưa có dữ liệu theo ngày.</div>`;
      const totals = series.map(pt => stackDefs.reduce((s, d) => s + Math.max(0, Number(pt[d.key] || 0)), 0));
      const maxVal = Math.ceil(Math.max(1, ...totals) * 1.12);
      const slotW = plotW / series.length;
      const barW = Math.max(5, Math.min(24, slotW * 0.64));
      const gridLines = [0, 0.25, 0.5, 0.75, 1].map(t => {
        const y = (PAD_T + plotH * (1 - t)).toFixed(1);
        return `<line x1="${PAD_L}" y1="${y}" x2="${W - PAD_R}" y2="${y}" stroke="rgba(255,255,255,0.06)" stroke-dasharray="3 3"/><text x="${PAD_L - 6}" y="${Number(y) + 3}" fill="#94a3b8" font-size="9.5" text-anchor="end">${_fmtMetricNum(Math.round(maxVal * t))}</text>`;
      }).join('');
      const step = Math.max(1, Math.ceil(series.length / 6));
      const cols = series.map((pt, i) => {
        const x = PAD_L + i * slotW + (slotW - barW) / 2;
        let curBottom = PAD_T + plotH;
        const tipParts = [pt.date];
        const rects = stackDefs.map(sd => {
          const v = Math.max(0, Number(pt[sd.key] || 0));
          tipParts.push(`${sd.label}: ${_fmtMetricNum(v)}`);
          if (v <= 0) return '';
          const h = Math.max(1.5, (v / maxVal) * plotH);
          curBottom -= h;
          return `<rect x="${x.toFixed(1)}" y="${curBottom.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="2" fill="${sd.color}"/>`;
        }).join('');
        const emptyBar = totals[i] === 0
          ? `<rect x="${x.toFixed(1)}" y="${(PAD_T + plotH - 2).toFixed(1)}" width="${barW.toFixed(1)}" height="2" rx="1" fill="rgba(255,255,255,0.06)"/>`
          : '';
        const postDot = Number(pt.posts || 0) > 0
          ? `<circle cx="${(x + barW / 2).toFixed(1)}" cy="${Math.max(PAD_T + 4, curBottom - 5).toFixed(1)}" r="2.6" fill="#facc15"/>`
          : '';
        const xLbl = (i % step === 0 || i === series.length - 1)
          ? `<text x="${(x + barW / 2).toFixed(1)}" y="${H - 7}" fill="#94a3b8" font-size="9.5" text-anchor="middle">${esc((pt.date || '').slice(5))}</text>`
          : '';
        return `<g><title>${esc(tipParts.join(' · '))}${pt.posts ? ` · Đăng ${pt.posts} bài` : ''}</title>${emptyBar}${rects}${postDot}</g>${xLbl}`;
      }).join('');
      return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:190px;display:block;">${gridLines}${cols}</svg>`;
    }

    function _buildDivergingFollowChartSvg(series) {
      const W = 560, H = 190, PAD_L = 42, PAD_R = 14, PAD_T = 16, PAD_B = 28;
      const plotW = W - PAD_L - PAD_R;
      const plotH = H - PAD_T - PAD_B;
      const midY = PAD_T + plotH / 2;
      if (!series.length) return `<div style="height:190px;display:flex;align-items:center;justify-content:center;color:var(--text-dim);font-size:12px;">Chưa có dữ liệu theo ngày.</div>`;
      const maxAmp = Math.ceil(Math.max(2, ...series.map(pt => Math.max(Number(pt.follows || 0), Number(pt.unfollows || 0)))) * 1.15);
      const halfH = plotH / 2;
      const slotW = plotW / series.length;
      const barW = Math.max(5, Math.min(22, slotW * 0.58));
      const grid = [1, 0.5, 0, -0.5, -1].map(t => {
        const y = (midY - t * halfH).toFixed(1);
        const val = Math.round(t * maxAmp);
        const lbl = val > 0 ? `+${val}` : String(val);
        return `<line x1="${PAD_L}" y1="${y}" x2="${W - PAD_R}" y2="${y}" stroke="${t === 0 ? 'rgba(255,255,255,0.2)' : 'rgba(255,255,255,0.06)'}" ${t === 0 ? '' : 'stroke-dasharray="3 3"'}/>` +
               `<text x="${PAD_L - 6}" y="${Number(y) + 3}" fill="#94a3b8" font-size="9.5" text-anchor="end">${lbl}</text>`;
      }).join('');
      const step = Math.max(1, Math.ceil(series.length / 6));
      const netPts = [];
      const bars = series.map((pt, i) => {
        const f = Math.max(0, Number(pt.follows || 0));
        const u = Math.max(0, Number(pt.unfollows || 0));
        const net = f - u;
        const x = PAD_L + i * slotW + (slotW - barW) / 2;
        const cx = x + barW / 2;
        const fH = (f / maxAmp) * halfH;
        const uH = (u / maxAmp) * halfH;
        const netY = midY - (net / maxAmp) * halfH;
        netPts.push(`${cx.toFixed(1)},${netY.toFixed(1)}`);
        const xLbl = (i % step === 0 || i === series.length - 1)
          ? `<text x="${cx.toFixed(1)}" y="${H - 7}" fill="#94a3b8" font-size="9.5" text-anchor="middle">${esc((pt.date || '').slice(5))}</text>`
          : '';
        return `
          <g>
            <title>${esc(pt.date)} · Mới: +${f} · Bỏ: -${u} · Thực: ${net >= 0 ? '+' + net : net}</title>
            ${f > 0 ? `<rect x="${x.toFixed(1)}" y="${(midY - fH).toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(1.5, fH).toFixed(1)}" rx="2" fill="#10b981"/>` : ''}
            ${u > 0 ? `<rect x="${x.toFixed(1)}" y="${midY.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(1.5, uH).toFixed(1)}" rx="2" fill="#f43f5e" opacity="0.88"/>` : ''}
            ${f === 0 && u === 0 ? `<rect x="${x.toFixed(1)}" y="${(midY - 0.8).toFixed(1)}" width="${barW.toFixed(1)}" height="1.6" fill="rgba(255,255,255,0.08)"/>` : ''}
          </g>
          ${xLbl}
        `;
      }).join('');
      const netLine = netPts.length > 1
        ? `<polyline fill="none" stroke="#e2e8f0" stroke-width="1.5" stroke-dasharray="3 2" points="${netPts.join(' ')}"/>`
        : '';
      return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:190px;display:block;">${grid}${bars}${netLine}</svg>`;
    }

    function _buildDonutChartHtml(slices, centerTop, centerSub, onClickAttrFn = null) {
      const palette = ['#3b82f6', '#8b5cf6', '#10b981', '#f59e0b', '#06b6d4', '#ec4899', '#64748b'];
      const clean = (slices || []).filter(s => Number(s.value || 0) > 0).sort((a, b) => b.value - a.value);
      const total = clean.reduce((s, x) => s + Number(x.value || 0), 0);
      if (total <= 0) {
        return `<div style="height:190px;display:flex;align-items:center;justify-content:center;color:var(--text-dim);font-size:12px;">Chưa có số liệu tỷ trọng trong giai đoạn này.</div>`;
      }
      const R = 54;
      const C = 2 * Math.PI * R;
      let acc = 0;
      const arcs = clean.map((s, idx) => {
        const col = s.color || palette[idx % palette.length];
        const frac = s.value / total;
        const pctStr = (frac * 100).toFixed(1).replace('.', ',');
        const fullLbl = s.fullLabel || s.label || '';
        const tipTxt = `${fullLbl}\n${_fmtMetricNum(s.value)} lượt xem (${pctStr}%)`;
        const len = Math.max(0, frac * C - (clean.length > 1 ? 2.0 : 0));
        const offset = -acc * C;
        acc += frac;
        return `<circle cx="72" cy="72" r="${R}" fill="none" stroke="${col}" stroke-width="17" stroke-dasharray="${len.toFixed(2)} ${(C - len).toFixed(2)}" stroke-dashoffset="${offset.toFixed(2)}" transform="rotate(-90 72 72)" data-tip="${esc(tipTxt)}" style="cursor:pointer;"/>`;
      }).join('');

      const legend = clean.slice(0, 6).map((s, idx) => {
        const col = s.color || palette[idx % palette.length];
        const pct = ((s.value / total) * 100).toFixed(1).replace('.', ',');
        const fullLbl = s.fullLabel || s.label || '';
        const clickAttr = onClickAttrFn ? onClickAttrFn(s) : '';
        const tipTxt = `${fullLbl}\nSố liệu: ${_fmtMetricNum(s.value)} (${pct}%)${clickAttr ? ' · Bấm để lọc riêng Page này' : ''}`;
        return `
          <div ${clickAttr} data-tip="${esc(tipTxt)}" style="display:flex;align-items:flex-start;justify-content:space-between;gap:8px;padding:4px 6px;border-radius:6px;${clickAttr ? 'cursor:pointer;' : ''}font-size:11.8px;transition:background .12s;" onmouseover="this.style.background='rgba(255,255,255,0.04)'" onmouseout="this.style.background='transparent'">
            <div style="display:flex;align-items:flex-start;gap:7px;min-width:0;flex:1;">
              <span style="width:9px;height:9px;border-radius:2px;background:${col};flex-shrink:0;margin-top:3px;"></span>
              <span style="color:var(--text);line-height:1.32;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">${esc(fullLbl)}</span>
            </div>
            <div style="display:flex;align-items:center;gap:8px;flex-shrink:0;font-variant-numeric:tabular-nums;">
              <strong style="color:var(--text);">${_fmtMetricNum(s.value)}</strong>
              <span style="color:#94a3b8;min-width:40px;text-align:right;">${pct}%</span>
            </div>
          </div>
        `;
      }).join('');

      return `
        <div style="display:flex;align-items:center;gap:14px;min-height:190px;flex-wrap:wrap;">
          <svg width="144" height="144" viewBox="0 0 144 144" style="flex-shrink:0;margin:0 auto;">
            <circle cx="72" cy="72" r="${R}" fill="none" stroke="rgba(255,255,255,0.06)" stroke-width="17"/>
            ${arcs}
            <text x="72" y="69" text-anchor="middle" fill="#f8fafc" font-size="15.5" font-weight="700" style="font-variant-numeric:tabular-nums;">${esc(centerTop)}</text>
            <text x="72" y="86" text-anchor="middle" fill="#94a3b8" font-size="10">${esc(centerSub)}</text>
          </svg>
          <div style="flex:1;min-width:215px;display:flex;flex-direction:column;gap:2px;">
            ${legend}
          </div>
        </div>
      `;
    }

    function _collectScopedUnifiedPosts(shopId, scopedMetrics, allPosts, nDays) {
      const cutoffDate = new Date();
      cutoffDate.setDate(cutoffDate.getDate() - Math.max(120, nDays * 3));
      const cutoffStr = `${cutoffDate.getFullYear()}-${String(cutoffDate.getMonth() + 1).padStart(2, '0')}-${String(cutoffDate.getDate()).padStart(2, '0')}`;
      const byKey = new Map();
      const profNameMap = Object.fromEntries((STATE.profiles || []).map(pr => [pr.id, pr.name]));

      scopedMetrics.forEach(ch => {
        (ch.live_posts || []).forEach(lp => {
          const d = lp.created_date || '';
          if (d && d < cutoffStr) return;
          const k = lp.hub_post_id || lp.permalink_url || lp.fb_post_id;
          if (!k) return;
          const fmt = lp.format || 'post';
          const isVid = Boolean(lp.is_video || fmt === 'video_reels' || fmt === 'video' || Number(lp.video_3s || 0) > 0);
          byKey.set(k, {
            id: lp.hub_post_id || '',
            fb_post_id: lp.fb_post_id || '',
            ref_code: lp.ref_code || '',
            profile_id: ch.profile_id || '',
            profile_name: ch.profile_name || profNameMap[ch.profile_id] || '',
            channel_id: ch.channel_id,
            channel_name: ch.channel_name || ch.name || ch.channel_id,
            platform: ch.platform || 'fb',
            format: fmt,
            is_video: isVid,
            pillar: 'knowledge',
            date: d,
            title: lp.title || 'Bài đăng Fanpage',
            permalink_url: lp.permalink_url || '',
            views: Number(lp.views || 0),
            video_3s: Number(lp.video_3s || 0),
            avg_watch_ms: Number(lp.avg_watch_ms || 0),
            replays: Number(lp.replays || 0),
            length_sec: Number(lp.length_sec || 0),
            clicks: Number(lp.clicks || 0),
            link_clicks: Number(lp.link_clicks || 0),
            other_clicks: Number(lp.other_clicks || 0),
            likes: Number(lp.likes || 0),
            comments: Number(lp.comments || 0),
            shares: Number(lp.shares || 0),
          });
        });
      });

      const scopedCidSet = new Set(scopedMetrics.map(c => c.channel_id));
      const chNameMap = Object.fromEntries(scopedMetrics.map(c => [c.channel_id, c.channel_name || c.name || c.channel_id]));
      (allPosts || []).forEach(p => {
        if (shopId && shopId !== 'all' && p.profile_id !== shopId) return;
        if (p.status !== 'posted') return;
        if (scopedCidSet.size && p.channel_id && !scopedCidSet.has(p.channel_id)) return;
        if (PERF_DIGEST_FILTER.platform && p.platform !== PERF_DIGEST_FILTER.platform) return;
        const k = p.id;
        const pm = p.platform_meta || {};
        const existing = byKey.get(k) || (p.post_url ? byKey.get(p.post_url) : null);
        const v = Math.max(Number(p.metrics_views || pm.metrics_views || 0), existing ? existing.views : 0);
        const v3s = Math.max(Number(pm.metrics_video_3s || 0), existing ? existing.video_3s : 0);
        const avgMs = Math.max(Number(pm.metrics_avg_watch_ms || 0), existing ? existing.avg_watch_ms : 0);
        const rep = Math.max(Number(pm.metrics_replays || 0), existing ? existing.replays : 0);
        const cl = Math.max(Number(pm.metrics_clicks || 0), existing ? existing.clicks : 0);
        const lk = Math.max(Number(p.metrics_likes || pm.metrics_likes || 0), existing ? existing.likes : 0);
        const cm = Math.max(Number(p.metrics_replies || pm.metrics_replies || 0), existing ? existing.comments : 0);
        const sh = Math.max(Number(p.metrics_reposts || pm.metrics_reposts || 0), existing ? existing.shares : 0);
        const fmt = p.post_format || (existing ? existing.format : 'single_image');
        const isVid = Boolean((existing && existing.is_video) || fmt === 'video_reels' || fmt === 'video' || v3s > 0);
        const merged = {
          id: p.id,
          fb_post_id: existing ? existing.fb_post_id : '',
          ref_code: p.ref_code || (existing ? existing.ref_code : ''),
          profile_id: p.profile_id || (existing ? existing.profile_id : ''),
          profile_name: profNameMap[p.profile_id] || (existing ? existing.profile_name : ''),
          channel_id: p.channel_id || (existing ? existing.channel_id : ''),
          channel_name: chNameMap[p.channel_id] || (existing ? existing.channel_name : p.platform.toUpperCase()),
          platform: p.platform || 'fb',
          format: fmt,
          is_video: isVid,
          pillar: p.pillar || 'knowledge',
          date: p.scheduled_date || (existing ? existing.date : '') || (p.updated_at || '').slice(0, 10),
          title: p.title || (existing ? existing.title : '') || (p.caption || '').slice(0, 110) || 'Bài đã đăng',
          permalink_url: p.post_url || (existing ? existing.permalink_url : ''),
          views: v,
          video_3s: v3s,
          avg_watch_ms: avgMs,
          replays: rep,
          length_sec: existing ? existing.length_sec : 0,
          clicks: cl,
          link_clicks: existing ? existing.link_clicks : 0,
          other_clicks: existing ? existing.other_clicks : 0,
          likes: lk,
          comments: cm,
          shares: sh,
        };
        if (existing && p.post_url && byKey.has(p.post_url) && k !== p.post_url) byKey.delete(p.post_url);
        byKey.set(k, merged);
      });

      const list = Array.from(byKey.values());
      const pageAvg = {};
      list.forEach(item => {
        item.hook_rate_pct = (item.is_video && item.views > 0 && item.video_3s > 0)
          ? Math.min(100, (item.video_3s / item.views) * 100)
          : null;
        item.score = item.views + item.likes * 4 + item.comments * 12 + item.clicks * 5 + item.shares * 10 + item.replays * 3;
        const ck = item.channel_id || item.platform;
        if (!pageAvg[ck]) pageAvg[ck] = { sum: 0, cnt: 0, vSum: 0 };
        pageAvg[ck].sum += item.score;
        pageAvg[ck].vSum += item.views;
        pageAvg[ck].cnt += 1;
      });
      list.forEach(item => {
        const st = pageAvg[item.channel_id || item.platform] || { sum: 0, cnt: 1, vSum: 0 };
        const avg = st.cnt ? st.sum / st.cnt : 0;
        item.mult = avg > 0 ? item.score / avg : 0;
        item.page_avg_views = st.cnt ? Math.round(st.vSum / st.cnt) : 0;
      });
      return list.sort((a, b) => b.score - a.score || (b.date || '').localeCompare(a.date || ''));
    }

    window.setAnalyticsProjectScope = rawProj => {
      PERF_DIGEST_FILTER.project_scope = String(rawProj || '');
      PERF_DIGEST_FILTER.channel_id = '';
      renderShopMetricsView();
    };

    window.setAnalyticsScopeDropdown = (shopId, rawVal) => {
      const v = String(rawVal || '');
      if (!v) {
        PERF_DIGEST_FILTER.platform = '';
        PERF_DIGEST_FILTER.channel_id = '';
      } else if (v === 'all_projects') {
        PERF_DIGEST_FILTER.project_scope = 'all';
        PERF_DIGEST_FILTER.platform = '';
        PERF_DIGEST_FILTER.channel_id = '';
      } else if (v.startsWith('proj:')) {
        PERF_DIGEST_FILTER.project_scope = v.slice(5);
        PERF_DIGEST_FILTER.platform = '';
        PERF_DIGEST_FILTER.channel_id = '';
      } else if (v.startsWith('plat:')) {
        PERF_DIGEST_FILTER.platform = v.slice(5);
        PERF_DIGEST_FILTER.channel_id = '';
        ANALYTICS_TREE_OPEN_PLATS.add(PERF_DIGEST_FILTER.platform);
      } else if (v.startsWith('ch:')) {
        const cid = v.slice(3);
        const allM = (STATE.channel_metrics && Array.isArray(STATE.channel_metrics.channels)) ? STATE.channel_metrics.channels : [];
        const mObj = allM.find(x => x.channel_id === cid);
        if (mObj && mObj.profile_id && PERF_DIGEST_FILTER.project_scope !== 'all') {
          PERF_DIGEST_FILTER.project_scope = mObj.profile_id;
        }
        PERF_DIGEST_FILTER.platform = mObj ? mObj.platform : PERF_DIGEST_FILTER.platform;
        PERF_DIGEST_FILTER.channel_id = cid;
        if (PERF_DIGEST_FILTER.platform) ANALYTICS_TREE_OPEN_PLATS.add(PERF_DIGEST_FILTER.platform);
        ANALYTICS_TREE_OPEN_PAGES.add(cid);
      }
      renderShopMetricsView();
    };

    window.toggleAnalyticsKpiBreakdown = key => {
      PERF_DIGEST_FILTER.kpi_expand = (PERF_DIGEST_FILTER.kpi_expand === key) ? '' : String(key || '');
      renderShopMetricsView();
    };

    window.toggleAllAnalyticsTree = expand => {
      const allM = (STATE.channel_metrics && Array.isArray(STATE.channel_metrics.channels)) ? STATE.channel_metrics.channels : [];
      const effProj = _getEffectiveAnalyticsProjectScope();
      const allShopMetrics = effProj === 'all' ? allM : allM.filter(c => c.profile_id === effProj);
      if (expand) {
        allShopMetrics.forEach(c => {
          if (c.platform) ANALYTICS_TREE_OPEN_PLATS.add(c.platform);
          if (c.channel_id) ANALYTICS_TREE_OPEN_PAGES.add(c.channel_id);
        });
      } else {
        ANALYTICS_TREE_OPEN_PLATS.clear();
        ANALYTICS_TREE_OPEN_PAGES.clear();
      }
      renderShopMetricsView();
    };

    function _getEffectiveAnalyticsProjectScope() {
      const profiles = STATE.profiles || [];
      if (CURRENT_PAGE === 'analytics_overview') {
        if (!PERF_DIGEST_FILTER.project_scope) return 'all';
        if (PERF_DIGEST_FILTER.project_scope === 'all') return 'all';
        return profiles.some(p => p.id === PERF_DIGEST_FILTER.project_scope) ? PERF_DIGEST_FILTER.project_scope : 'all';
      }
      if (PERF_DIGEST_FILTER.project_scope === 'all') return 'all';
      if (PERF_DIGEST_FILTER.project_scope && profiles.some(p => p.id === PERF_DIGEST_FILTER.project_scope)) {
        return PERF_DIGEST_FILTER.project_scope;
      }
      return profiles.some(p => p.id === CURRENT_PAGE) ? CURRENT_PAGE : ((profiles[0] || {}).id || 'all');
    }

    window.onAnalyticsAccordionToggle = (key, el) => {
      if (el && el.open) ANALYTICS_ACCORDION_OPEN.add(key);
      else ANALYTICS_ACCORDION_OPEN.delete(key);
    };

    window.toggleAnalyticsTreePlat = pl => {
      if (ANALYTICS_TREE_OPEN_PLATS.has(pl)) ANALYTICS_TREE_OPEN_PLATS.delete(pl);
      else ANALYTICS_TREE_OPEN_PLATS.add(pl);
      renderShopMetricsView();
    };

    window.toggleAnalyticsTreePage = (cid, ev) => {
      if (ev) ev.stopPropagation();
      if (ANALYTICS_TREE_OPEN_PAGES.has(cid)) ANALYTICS_TREE_OPEN_PAGES.delete(cid);
      else ANALYTICS_TREE_OPEN_PAGES.add(cid);
      renderShopMetricsView();
    };

    function _buildShopMetaInsightsBlock(shopId) {
      return '';
    }

    window.syncShopFbInsights = async shopId => {
      try {
        const effProj = _getEffectiveAnalyticsProjectScope();
        const profiles = STATE.profiles || [];
        const targetPids = (shopId && shopId !== 'all')
          ? [shopId]
          : (effProj === 'all' ? profiles.map(p => p.id) : [effProj]);
        toast('Đang đồng bộ chỉ số 56 ngày & bài/Reels mới nhất từ Meta Graph API...');
        for (const pid of targetPids) {
          if (pid) await req(`/api/fb/insights/sync/${encodeURIComponent(pid)}`, { method: 'POST', body: '{}' });
        }
        await loadData();
        renderShopMetricsView();
        toast('Đã đồng bộ đầy đủ số liệu Meta Graph API!');
      } catch (e) { toast(e.message, 'error'); }
    };

    window.jumpToEditBrandVoice = pid => {
      const targetPid = pid || ((STATE.profiles || [])[0] || {}).id || '';
      if (!targetPid) return;
      CURRENT_PAGE = targetPid;
      SHOP_SUBTAB = 'brand_voice';
      renderSidebar();
      renderCurrentPage();
    };

    window.setAiStrategyPlatformTab = pl => {
      PERF_DIGEST_FILTER.ai_plat = String(pl || 'fb');
      _paintAiStrategyBlock();
    };

    window.runLiveAiPlatformStrategy = async (allPlats = false) => {
      if (_AI_STRATEGY_BUSY) return;
      _AI_STRATEGY_BUSY = true;
      const effProj = _getEffectiveAnalyticsProjectScope();
      const targetPlat = PERF_DIGEST_FILTER.platform || PERF_DIGEST_FILTER.ai_plat || 'fb';
      const targetCh = PERF_DIGEST_FILTER.channel_id || '';
      const nDays = Number(PERF_DIGEST_FILTER.days || 14);
      const btn = $('btnRunLiveAiStrategy');
      if (btn) {
        btn.disabled = true;
        btn.innerHTML = '⏳ AI đang đọc số liệu & đúc kết...';
      }
      try {
        const res = await req('/api/analytics/ai-strategy/generate', {
          method: 'POST',
          body: JSON.stringify({
            profile_id: effProj || 'all',
            platform: targetPlat,
            channel_id: allPlats ? '' : targetCh,
            days: nDays,
            all_platforms: Boolean(allPlats),
            append_to_skill: true,
          }),
        });
        const effCid = allPlats ? '' : targetCh;
        const cachePrefix = `${effProj || 'all'}|${effCid}|${nDays}`;
        _AI_STRATEGY_MEM[cachePrefix] = {
          ...(res || {}),
          digests: { ...((_AI_STRATEGY_MEM[cachePrefix] || {}).digests || {}), ...((res && res.digests) || {}) },
        };
        toast(allPlats ? '🤖 AI đã đúc kết riêng cả 3 nền tảng (Facebook · Threads · TikTok)!' : `🤖 AI đã đúc kết chiến lược ${targetPlat.toUpperCase()} từ dữ liệu thật!`);
      } catch (e) {
        toast('Lỗi gọi AI đúc kết: ' + e.message, 'error');
      } finally {
        _AI_STRATEGY_BUSY = false;
        _paintAiStrategyBlock();
      }
    };

    window.createPostFromAiHook = (pid, plat, cid, hookText, fmtHint) => {
      const targetPid = (pid && pid !== 'all') ? pid : (((STATE.profiles || [])[0] || {}).id || '');
      if (!targetPid) return;
      const postFmt = /reel|tiktok|clip|video/i.test(fmtHint || '') ? 'video_reels' : (/thread|chuỗi/i.test(fmtHint || '') ? 'text_only' : 'single_image');
      req('/api/posts', {
        method: 'POST',
        body: JSON.stringify({
          profile_id: targetPid,
          platform: plat || 'fb',
          channel_id: cid || '',
          title: String(hookText || '').slice(0, 120),
          caption: `${hookText || ''}\n\n[Định dạng AI gợi ý: ${fmtHint || ''}]`,
          pillar: 'knowledge',
          post_format: postFmt,
          scheduled_date: getLocalDateStr(),
          scheduled_time: '09:00',
          status: 'draft',
          owner_agent: 'human',
        }),
      }).then(async newDoc => {
        await loadData();
        openSidePeek(newDoc.id);
        toast('✨ Đã tạo nháp bài mới kèm Hook của AI!');
      }).catch(err => toast(err.message, 'error'));
    };

    async function _loadAndPaintAiStrategyBlock() {
      const effProj = _getEffectiveAnalyticsProjectScope() || 'all';
      const effCid = PERF_DIGEST_FILTER.channel_id || '';
      const nDays = Number(PERF_DIGEST_FILTER.days || 14);
      const cacheKey = `${effProj}|${effCid}|${nDays}`;
      _paintAiStrategyBlock();
      try {
        const qs = new URLSearchParams({
          profile_id: effProj,
          days: String(nDays),
          ...(effCid ? { channel_id: effCid } : {}),
        });
        const res = await req(`/api/analytics/ai-strategy?${qs.toString()}`);
        _AI_STRATEGY_MEM[cacheKey] = res;
        _paintAiStrategyBlock();
      } catch (_) {}
    }

    function _paintAiStrategyBlock() {
      const mount = $('aiPlatformStrategyMount');
      if (!mount) return;
      const profiles = STATE.profiles || [];
      const effProj = _getEffectiveAnalyticsProjectScope() || 'all';
      const isAllProjects = (effProj === 'all');
      const shop = isAllProjects ? null : (profiles.find(x => x.id === effProj) || profiles[0]);
      const nDays = Number(PERF_DIGEST_FILTER.days || 14);
      const rawAllMetrics = (STATE.channel_metrics && Array.isArray(STATE.channel_metrics.channels)) ? STATE.channel_metrics.channels : [];
      const allShopMetrics = isAllProjects ? rawAllMetrics : rawAllMetrics.filter(c => c.profile_id === (shop ? shop.id : effProj));
      const availPlats = _PLAT_ORDER.filter(pl => allShopMetrics.some(c => c.platform === pl));
      if (!availPlats.length) availPlats.push('fb', 'threads', 'tiktok');

      // Sync active AI platform tab strictly to top filter if user filtered 1 platform, otherwise allow independent FB | Threads | TikTok tab switching
      let curPlat = PERF_DIGEST_FILTER.platform || PERF_DIGEST_FILTER.ai_plat || availPlats[0] || 'fb';
      if (!availPlats.includes(curPlat)) curPlat = availPlats[0] || 'fb';
      PERF_DIGEST_FILTER.ai_plat = curPlat;

      const platChs = allShopMetrics.filter(c => c.platform === curPlat && (!PERF_DIGEST_FILTER.channel_id || c.channel_id === PERF_DIGEST_FILTER.channel_id));
      const allPosts = STATE.all_posts || STATE.posts || [];
      const platPosts = _collectScopedUnifiedPosts(isAllProjects ? 'all' : (shop ? shop.id : 'all'), platChs, allPosts, nDays)
        .filter(p => p.platform === curPlat);
      const winners = platPosts.filter(p => p.mult >= 1.25 && p.views >= 20);
      const top3 = (winners.length ? winners : platPosts).slice(0, 3);

      const cacheKey = `${effProj}|${PERF_DIGEST_FILTER.channel_id || ''}|${nDays}`;
      const aiBundle = _AI_STRATEGY_MEM[cacheKey] || {};
      const platDigestRec = ((aiBundle.digests || {})[curPlat]) || null;
      const dg = platDigestRec ? (platDigestRec.digest || {}) : null;

      const PLAT_DNA = {
        fb: { short: 'Facebook', name: 'Facebook Fanpage & Reels', badge: _mpPlatBadgeHtml('fb'), color: '#3b82f6', rule: 'Ưu tiên Reels Hook 3s + Đa ảnh Mobile · Không chèn link trong thân bài (đặt link ở First Comment).' },
        threads: { short: 'Threads', name: 'Threads Thảo luận', badge: _mpPlatBadgeHtml('threads'), color: '#e2e8f0', rule: 'Chuỗi đối đáp 2–4 tầng (<500 ký tự), giọng người thật chia sẻ góc nhìn + tương tác Hot Threads cùng ngách.' },
        tiktok: { short: 'TikTok', name: 'TikTok Short Video', badge: _mpPlatBadgeHtml('tiktok'), color: '#f43f5e', rule: 'Chữ Hook 0–3s rõ trên màn hình dọc, nhịp dựng nhanh 20–35s, từ khóa SEO trong phụ đề & caption.' },
        ig: { short: 'Instagram', name: 'Instagram', badge: _mpPlatBadgeHtml('ig'), color: '#ec4899', rule: 'Carousel kiến thức sạch đẹp tối ưu lượt Lưu & Reels thẩm mỹ tối ưu lượt Chia sẻ.' },
      };
      const dna = PLAT_DNA[curPlat] || PLAT_DNA.fb;

      const platTabsHtml = availPlats.map(pl => {
        const meta = PLAT_DNA[pl] || { short: pl.toUpperCase(), name: pl.toUpperCase(), badge: _mpPlatBadgeHtml(pl) };
        const hasSavedAi = Boolean(((aiBundle.digests || {})[pl] || {}).digest);
        const isAct = curPlat === pl;
        const lockedByTop = Boolean(PERF_DIGEST_FILTER.platform && PERF_DIGEST_FILTER.platform !== pl);
        if (lockedByTop) return '';
        return `
          <button type="button" class="mp-seg-btn ${isAct ? 'active' : ''}" onclick="setAiStrategyPlatformTab('${esc(pl)}')" style="display:inline-flex;align-items:center;gap:6px;padding:6px 13px;font-size:12.5px;">
            ${meta.badge}
            <span>${esc(meta.short)}</span>
            ${hasSavedAi ? `<span style="width:6px;height:6px;border-radius:50%;background:#34d399;" data-tip="Đã có bản phân tích AI"></span>` : ''}
          </button>
        `;
      }).join('');

      const selChObj = PERF_DIGEST_FILTER.channel_id
        ? (shop ? (shop.channels || []).find(c => c.id === PERF_DIGEST_FILTER.channel_id) : null)
        : null;

      // Collapsible Brand Voice & Channel Personas drawer (clean wrapping, never overflows grid)
      let voiceDrawerHtml = '';
      if (isAllProjects && profiles.length > 1) {
        voiceDrawerHtml = `
          <details style="border-top:1px solid rgba(255,255,255,0.07);padding-top:12px;">
            <summary style="cursor:pointer;font-size:13px;font-weight:600;color:#94a3b8;list-style:none;display:flex;align-items:center;justify-content:space-between;">
              <span>🎙️ Giọng văn &amp; Quy tắc kênh (${profiles.length} dự án) ▾</span>
            </summary>
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:10px;margin-top:10px;">
              ${profiles.map(pr => {
                const pPlatChs = (pr.channels || []).filter(c => c.active !== false && c.platform === curPlat);
                return `
                  <div onclick="setAnalyticsProjectScope('${esc(pr.id)}')" style="min-width:0;padding:11px 13px;border-radius:10px;border:1px solid rgba(255,255,255,0.08);background:#121622;cursor:pointer;">
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:13px;">
                      <strong style="color:#f8fafc;">${esc(pr.name)}</strong>
                      <span style="color:#93c5fd;font-size:12px;flex-shrink:0;">${pPlatChs.length} kênh ▸</span>
                    </div>
                    <div style="font-size:12.8px;color:#cbd5e1;margin-top:5px;line-height:1.5;">${esc(pr.brand_voice || 'Chưa đặt giọng văn chung')}</div>
                  </div>
                `;
              }).join('')}
            </div>
          </details>
        `;
      } else if (shop) {
        const platPersonas = (shop.channels || []).filter(c => c.active !== false && c.platform === curPlat && c.persona);
        const scopedPersonas = selChObj ? (selChObj.persona ? [selChObj] : []) : platPersonas;
        const ruleText = (dg && dg.voice_and_format_rule) ? dg.voice_and_format_rule : dna.rule;
        voiceDrawerHtml = `
          <details style="border-top:1px solid rgba(255,255,255,0.07);padding-top:12px;">
            <summary style="cursor:pointer;font-size:13px;font-weight:600;color:#94a3b8;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
              <span>🎙️ Xem Giọng văn gốc &amp; Vai diễn từng kênh ${esc(dna.short)} (${scopedPersonas.length || 1} kênh)</span>
              <button type="button" class="fb-card-btn" style="padding:4px 10px;font-size:12px;" onclick="event.stopPropagation();jumpToEditBrandVoice('${esc(shop.id)}')">✏️ Chỉnh giọng văn</button>
            </summary>
            <div style="margin-top:12px;display:flex;flex-direction:column;gap:10px;">
              <div style="padding:12px 14px;border-radius:10px;background:#121622;border:1px solid rgba(255,255,255,0.07);font-size:13.3px;line-height:1.58;color:#e2e8f0;">
                <div><strong style="color:#f8fafc;">Tôn giọng chung (${esc(shop.name)}):</strong> ${esc(shop.brand_voice || 'Chưa đặt Brand Voice chung.')}</div>
                <div style="margin-top:6px;color:#94a3b8;"><strong style="color:#cbd5e1;">Quy tắc chuẩn ${esc(dna.short)}:</strong> ${esc(ruleText)}</div>
              </div>
              ${scopedPersonas.length ? `
                <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:10px;">
                  ${scopedPersonas.map(cp => `
                    <div style="min-width:0;padding:11px 13px;border-radius:10px;background:#121622;border:1px solid rgba(255,255,255,0.07);">
                      <div style="font-size:13px;font-weight:700;color:#93c5fd;line-height:1.35;word-break:break-word;">${esc(cp.name)}</div>
                      <div style="font-size:12.8px;color:#cbd5e1;margin-top:4px;line-height:1.52;word-break:break-word;">${esc(cp.persona)}</div>
                    </div>
                  `).join('')}
                </div>
              ` : ''}
            </div>
          </details>
        `;
      }

      const topPostsHtml = top3.map((p, i) => {
        const clickAct = p.id ? `openSidePeek('${esc(p.id)}')` : (p.permalink_url ? `window.open('${esc(p.permalink_url)}','_blank')` : '');
        const metricTxt = p.views > 0
          ? `${_fmtMetricNum(p.views)} lượt xem${p.mult >= 1.2 ? ` · ${p.mult.toFixed(1)}x` : ''}`
          : (p.likes || p.comments ? `${p.likes} thích · ${p.comments} bình luận` : esc(p.date || 'Đã đăng'));
        return `
          <div onclick="${clickAct}" style="min-width:0;padding:10px 12px;border-radius:9px;border:1px solid rgba(255,255,255,0.07);background:rgba(255,255,255,0.025);cursor:${clickAct ? 'pointer' : 'default'};display:flex;align-items:flex-start;justify-content:space-between;gap:12px;">
            <div style="min-width:0;flex:1;">
              <div style="font-size:13.3px;font-weight:600;color:#f8fafc;line-height:1.42;display:-webkit-box;-webkit-line-clamp:1;-webkit-box-orient:vertical;overflow:hidden;" data-tip="${esc(p.title)}">${i + 1}. ${esc(p.title)}</div>
              <div style="font-size:12px;color:#94a3b8;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(p.channel_name)}</div>
            </div>
            <span style="font-size:12.5px;color:#34d399;font-weight:700;flex-shrink:0;white-space:nowrap;padding-top:1px;">${metricTxt}</span>
          </div>
        `;
      }).join('') || `<div style="padding:12px;border-radius:9px;border:1px dashed rgba(255,255,255,0.1);font-size:13px;color:#94a3b8;">Chưa có bài ${esc(dna.short)} nào có số liệu trong khung ngày này.</div>`;

      const createPid = shop ? shop.id : ((profiles[0] || {}).id || '');
      const createCid = PERF_DIGEST_FILTER.channel_id || (platChs.length === 1 ? platChs[0].channel_id : '');
      const timeBadge = platDigestRec ? esc((platDigestRec.updated_at || '').slice(5, 16).replace('T', ' ')) : '';

      let mainStrategyBodyHtml = '';
      if (dg && dg.executive_verdict) {
        const actions = Array.isArray(dg.action_plan) ? dg.action_plan : [];
        const ideas = Array.isArray(dg.next_post_ideas) ? dg.next_post_ideas : [];

        mainStrategyBodyHtml = `
          <!-- PHẦN 1: CHẨN ĐOÁN THỰC TẾ vs CÔNG THỨC THẮNG (2 CỘT CÂN ĐỐI, CHỮ 14PX RÕ NÉT) -->
          <div class="ai-strat-top-grid">
            <div style="min-width:0;padding:16px 18px;border-radius:12px;background:#121622;border:1px solid rgba(255,255,255,0.08);display:flex;flex-direction:column;gap:14px;">
              <div>
                <div style="display:flex;align-items:center;gap:7px;font-size:12.5px;font-weight:700;color:#93c5fd;text-transform:uppercase;letter-spacing:0.03em;margin-bottom:7px;">
                  <span style="width:8px;height:8px;border-radius:50%;background:#38bdf8;"></span>
                  <span>Hiện trạng từ số liệu thật</span>
                </div>
                <div style="font-size:14px;color:#f1f5f9;line-height:1.62;word-break:break-word;">${esc(dg.executive_verdict)}</div>
              </div>

              ${dg.weakness_to_fix ? `
                <div style="padding-top:13px;border-top:1px solid rgba(255,255,255,0.07);">
                  <div style="display:flex;align-items:center;gap:7px;font-size:12.5px;font-weight:700;color:#fda4af;text-transform:uppercase;letter-spacing:0.03em;margin-bottom:6px;">
                    <span style="width:8px;height:8px;border-radius:50%;background:#f43f5e;"></span>
                    <span>Điểm nghẽn cần sửa ngay</span>
                  </div>
                  <div style="font-size:13.8px;color:#e2e8f0;line-height:1.6;word-break:break-word;">${esc(dg.weakness_to_fix)}</div>
                </div>
              ` : ''}
            </div>

            <div style="min-width:0;padding:16px 18px;border-radius:12px;background:#121622;border:1px solid rgba(255,255,255,0.08);display:flex;flex-direction:column;gap:14px;">
              ${dg.winning_formula ? `
                <div>
                  <div style="display:flex;align-items:center;gap:7px;font-size:12.5px;font-weight:700;color:#6ee7b7;text-transform:uppercase;letter-spacing:0.03em;margin-bottom:7px;">
                    <span style="width:8px;height:8px;border-radius:50%;background:#10b981;"></span>
                    <span>Công thức đang ăn đề xuất</span>
                  </div>
                  <div style="font-size:14px;color:#f1f5f9;line-height:1.62;word-break:break-word;">${esc(dg.winning_formula)}</div>
                </div>
              ` : ''}

              <div style="${dg.winning_formula ? 'padding-top:13px;border-top:1px solid rgba(255,255,255,0.07);' : ''}display:flex;flex-direction:column;gap:8px;">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
                  <span style="font-size:12.5px;font-weight:700;color:#94a3b8;text-transform:uppercase;letter-spacing:0.03em;">Bài hiệu quả cao nhất (${platPosts.length} bài)</span>
                </div>
                <div style="display:flex;flex-direction:column;gap:7px;">
                  ${topPostsHtml}
                </div>
              </div>
            </div>
          </div>

          <!-- PHẦN 2: KẾ HOẠCH HÀNH ĐỘNG TUẦN NÀY (DANH SÁCH 1-2-3 THEO HÀNG DỌC RÕ RÀNG, KHÔNG BỊ RỚT LẺ 2+1) -->
          ${actions.length ? `
            <div style="padding:15px 18px;border-radius:12px;background:#121622;border:1px solid rgba(255,255,255,0.08);display:flex;flex-direction:column;gap:10px;">
              <div style="font-size:12.5px;font-weight:700;color:#93c5fd;text-transform:uppercase;letter-spacing:0.03em;">Kế hoạch hành động tuần này</div>
              <div style="display:flex;flex-direction:column;">
                ${actions.slice(0, 3).map((act, idx) => `
                  <div style="min-width:0;display:flex;align-items:flex-start;gap:12px;padding:${idx === 0 ? '2px 0 11px' : (idx === Math.min(actions.length, 3) - 1 ? '11px 0 2px' : '11px 0')};${idx > 0 ? 'border-top:1px solid rgba(255,255,255,0.06);' : ''}">
                    <span style="width:24px;height:24px;border-radius:7px;background:rgba(59,130,246,0.18);color:#93c5fd;font-size:12.5px;font-weight:800;display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;margin-top:1px;">${idx + 1}</span>
                    <div style="min-width:0;font-size:14px;color:#f1f5f9;line-height:1.58;word-break:break-word;">${esc(act)}</div>
                  </div>
                `).join('')}
              </div>
            </div>
          ` : ''}

          <!-- PHẦN 3: 3 ĐỀ BÀI & CÂU MỞ ĐẦU GỢI Ý (LUÔN CÂN 3 CỘT ĐỀU TRÊN DESKTOP) -->
          ${ideas.length ? `
            <div style="display:flex;flex-direction:column;gap:10px;">
              <div style="font-size:12.5px;font-weight:700;color:#94a3b8;text-transform:uppercase;letter-spacing:0.03em;">3 Đề bài &amp; Câu mở đầu gợi ý (Bấm để mở nháp soạn ngay)</div>
              <div class="ai-strat-hooks-grid">
                ${ideas.slice(0, 3).map(idObj => {
                  const hk = String(idObj.hook || '').trim();
                  const fm = String(idObj.format || '').trim();
                  const rt = String(idObj.rationale || '').trim();
                  return `
                    <div style="min-width:0;padding:14px 16px;border-radius:11px;background:#121622;border:1px solid rgba(255,255,255,0.08);display:flex;flex-direction:column;justify-content:space-between;gap:10px;">
                      <div style="display:flex;flex-direction:column;gap:9px;">
                        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                          <span style="font-size:11.5px;font-weight:600;padding:3px 8px;border-radius:6px;background:rgba(255,255,255,0.06);color:#cbd5e1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(fm || dna.short)}</span>
                          <button type="button" class="fb-card-btn primary" style="padding:4px 10px;font-size:12px;flex-shrink:0;" data-hook="${esc(hk)}" data-fmt="${esc(fm)}" onclick="createPostFromAiHook('${esc(createPid)}','${esc(curPlat)}','${esc(createCid)}',this.dataset.hook,this.dataset.fmt)">+ Soạn bài</button>
                        </div>
                        <div style="font-size:14px;font-weight:600;color:#ffffff;line-height:1.52;word-break:break-word;">“${esc(hk)}”</div>
                      </div>
                      ${rt ? `<div style="font-size:12.5px;color:#94a3b8;line-height:1.5;padding-top:8px;border-top:1px solid rgba(255,255,255,0.06);word-break:break-word;">${esc(rt)}</div>` : ''}
                    </div>
                  `;
                }).join('')}
              </div>
            </div>
          ` : ''}
        `;
      } else {
        mainStrategyBodyHtml = `
          <div class="ai-strat-top-grid">
            <div style="min-width:0;padding:24px 22px;border-radius:12px;border:1px dashed rgba(148,163,184,0.28);background:#121622;display:flex;flex-direction:column;align-items:flex-start;justify-content:center;gap:10px;">
              <div style="font-size:15px;font-weight:700;color:#f8fafc;">Chưa có bản đúc kết chiến lược cho ${esc(dna.short)}</div>
              <div style="font-size:13.6px;color:#94a3b8;line-height:1.58;">
                Bấm <b>"Phân tích ${esc(dna.short)}"</b> để AI đọc toàn bộ số liệu lượt xem, bài hiệu quả, bài kém tương tác và câu hỏi khách hàng thật của riêng kênh này rồi xuất kế hoạch hành động.
              </div>
              <button type="button" class="mp-cta-btn" style="margin-top:4px;" onclick="runLiveAiPlatformStrategy(false)" ${_AI_STRATEGY_BUSY ? 'disabled' : ''}>
                ${_AI_STRATEGY_BUSY ? '⏳ Đang phân tích số liệu...' : `Phân tích ${esc(dna.short)} ngay`}
              </button>
            </div>
            <div style="min-width:0;padding:16px 18px;border-radius:12px;background:#121622;border:1px solid rgba(255,255,255,0.08);display:flex;flex-direction:column;gap:10px;">
              <span style="font-size:12.5px;font-weight:700;color:#94a3b8;text-transform:uppercase;letter-spacing:0.03em;">Bài hiệu quả cao nhất (${platPosts.length} bài)</span>
              <div style="display:flex;flex-direction:column;gap:7px;">${topPostsHtml}</div>
            </div>
          </div>
        `;
      }

      mount.innerHTML = `
        <div class="brand-voice-card" style="padding:18px 20px;gap:15px;border-color:rgba(148,163,184,0.16);background:#0e111a;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding-bottom:13px;border-bottom:1px solid rgba(255,255,255,0.07);">
            <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;">
              <strong style="font-size:15.5px;color:#f8fafc;letter-spacing:-0.01em;">Đúc kết Chiến lược &amp; Đề bài AI</strong>
              <div class="mp-seg">${platTabsHtml}</div>
            </div>
            <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">
              ${timeBadge ? `<span style="font-size:11.8px;color:#64748b;margin-right:3px;">${timeBadge}</span>` : ''}
              <button type="button" id="btnRunLiveAiStrategy" class="mp-cta-btn" onclick="runLiveAiPlatformStrategy(false)" ${_AI_STRATEGY_BUSY ? 'disabled' : ''}>
                ${_AI_STRATEGY_BUSY ? '⏳ Đang phân tích...' : `↻ Phân tích ${esc(dna.short)}`}
              </button>
              ${!PERF_DIGEST_FILTER.platform ? `<button type="button" class="fb-card-btn" style="padding:6px 10px;font-size:12px;" onclick="runLiveAiPlatformStrategy(true)" ${_AI_STRATEGY_BUSY ? 'disabled' : ''}>Cả 3 kênh</button>` : ''}
              <button type="button" class="fb-card-btn" style="padding:6px 10px;font-size:12px;" onclick="copyGeminiDigestPrompt('${esc(isAllProjects ? '' : (shop ? shop.id : ''))}','${esc(curPlat)}','${esc(selChObj ? selChObj.name : '')}')">Copy lệnh Anti</button>
            </div>
          </div>

          ${mainStrategyBodyHtml}
          ${voiceDrawerHtml}
        </div>
      `;
      refreshIcons();
    }

    function renderShopMetricsView() {
      const profiles = STATE.profiles || [];
      if (!profiles.length) return;
      if (_ANALYTICS_LAST_CTX !== CURRENT_PAGE) {
        _ANALYTICS_LAST_CTX = CURRENT_PAGE;
        PERF_DIGEST_FILTER.project_scope = (CURRENT_PAGE === 'analytics_overview') ? 'all' : CURRENT_PAGE;
        PERF_DIGEST_FILTER.channel_id = '';
      }
      const effProj = _getEffectiveAnalyticsProjectScope();
      const isAllProjects = (effProj === 'all');
      const shop = isAllProjects ? null : (profiles.find(x => x.id === effProj) || profiles[0]);
      const mount = $('dbViewMount');
      if (!mount) return;
      const allPosts = STATE.all_posts || STATE.posts || [];
      const rawAllMetrics = (STATE.channel_metrics && Array.isArray(STATE.channel_metrics.channels))
        ? STATE.channel_metrics.channels
        : [];
      const allShopMetrics = isAllProjects
        ? rawAllMetrics
        : rawAllMetrics.filter(c => c.profile_id === (shop ? shop.id : effProj));
      const availPlats = _PLAT_ORDER.filter(pl => allShopMetrics.some(c => c.platform === pl));
      if (PERF_DIGEST_FILTER.platform && availPlats.length && !availPlats.includes(PERF_DIGEST_FILTER.platform)) {
        PERF_DIGEST_FILTER.platform = '';
        PERF_DIGEST_FILTER.channel_id = '';
      }
      if (PERF_DIGEST_FILTER.channel_id && !allShopMetrics.some(c => c.channel_id === PERF_DIGEST_FILTER.channel_id)) {
        PERF_DIGEST_FILTER.channel_id = '';
      }

      const activePlat = PERF_DIGEST_FILTER.platform || '';
      const chId = PERF_DIGEST_FILTER.channel_id || '';
      const nDays = Number(PERF_DIGEST_FILTER.days || 14);
      const trafficMode = PERF_DIGEST_FILTER.traffic_mode || 'all'; // 'all' | 'organic' | 'paid'
      const postFilter = PERF_DIGEST_FILTER.post_filter || 'all';

      const platMetrics = activePlat ? allShopMetrics.filter(c => c.platform === activePlat) : allShopMetrics;
      const scopedMetrics = chId ? platMetrics.filter(c => c.channel_id === chId) : platMetrics;

      const fmtLocalDay = dtObj => `${dtObj.getFullYear()}-${String(dtObj.getMonth() + 1).padStart(2, '0')}-${String(dtObj.getDate()).padStart(2, '0')}`;

      // Build current N-day window & previous N-day window in local timezone (no UTC midnight drift)
      const curDates = [];
      const prevDates = [];
      for (let i = nDays - 1; i >= 0; i--) {
        const d1 = new Date(); d1.setDate(d1.getDate() - i);
        curDates.push(fmtLocalDay(d1));
        const d0 = new Date(); d0.setDate(d0.getDate() - i - nDays);
        prevDates.push(fmtLocalDay(d0));
      }
      const makeZeroDay = d => ({
        date: d, followers: 0, views: 0, organic_views: 0, paid_views: 0,
        non_follower_views: 0, follower_views: 0,
        video_views: 0, video_views_organic: 0, video_views_paid: 0, video_complete_30s: 0, video_time_ms: 0,
        page_visits: 0, engagement: 0, post_clicks: 0, link_clicks: 0, other_clicks: 0,
        inbox_threads: 0, new_conversations: 0,
        follows: 0, unfollows: 0, posts: 0,
      });
      const curMap = Object.fromEntries(curDates.map(d => [d, makeZeroDay(d)]));
      const prevMap = Object.fromEntries(prevDates.map(d => [d, makeZeroDay(d)]));

      const pickViewsByMode = h => {
        if (!h) return 0;
        const tot = Number(h.views || 0);
        const org = Number(h.organic_views !== undefined ? h.organic_views : tot);
        const paid = Number(h.paid_views || 0);
        if (trafficMode === 'organic') return org;
        if (trafficMode === 'paid') return paid;
        return tot;
      };
      const pickVid3sByMode = h => {
        if (!h) return 0;
        const tot = Number(h.video_views || 0);
        const hasSplit = (Number(h.video_views_organic || 0) + Number(h.video_views_paid || 0)) > 0;
        const org = hasSplit ? Number(h.video_views_organic || 0) : tot;
        const paid = Number(h.video_views_paid || 0);
        if (trafficMode === 'organic') return org;
        if (trafficMode === 'paid') return paid;
        return tot;
      };

      const perChannelWindow = {};
      allShopMetrics.forEach(ch => {
        const histMap = Object.fromEntries((ch.history || []).map(h => [h.date, h]));
        let cViews = 0, cOrgV = 0, cPaidV = 0, cNonFolV = 0;
        let cVv = 0, cVvOrg = 0, cVvPaid = 0, cV30s = 0, cVtime = 0;
        let cEng = 0, cVis = 0, cClk = 0, cLnkClk = 0, cOthClk = 0;
        let cInb = 0, cNewConv = 0, cFol = 0, cUnf = 0;
        curDates.forEach(d => {
          const h = histMap[d];
          if (!h) return;
          cViews += pickViewsByMode(h);
          cOrgV += Number(h.organic_views !== undefined ? h.organic_views : (h.views || 0));
          cPaidV += Number(h.paid_views || 0);
          cNonFolV += Number(h.non_follower_views || 0);
          cVv += pickVid3sByMode(h);
          cVvOrg += Number(h.video_views_organic || 0);
          cVvPaid += Number(h.video_views_paid || 0);
          cV30s += Number(h.video_complete_30s || 0);
          cVtime += Number(h.video_time_ms || 0);
          cEng += Number(h.engagements || 0);
          cVis += Number(h.page_visits || 0);
          cClk += Number(h.post_clicks || 0);
          cLnkClk += Number(h.link_clicks || 0);
          cOthClk += Number(h.other_clicks || 0);
          cInb += Number(h.inbox_threads || 0);
          cNewConv += Number(h.new_conversations || 0);
          cFol += Number(h.follows || 0);
          cUnf += Number(h.unfollows || 0);
        });
        perChannelWindow[ch.channel_id] = {
          views: cViews,
          organic_views: cOrgV,
          paid_views: cPaidV,
          non_follower_views: cNonFolV,
          video_views: cVv,
          video_views_organic: cVvOrg,
          video_views_paid: cVvPaid,
          video_complete_30s: cV30s,
          video_time_ms: cVtime,
          engagements: cEng,
          page_visits: cVis,
          post_clicks: cClk,
          link_clicks: cLnkClk,
          other_clicks: cOthClk,
          visits_clicks: cVis + cClk,
          inbox: cInb,
          new_conversations: cNewConv,
          follows: cFol,
          unfollows: cUnf,
          net_follows: cFol - cUnf,
        };
      });

      scopedMetrics.forEach(ch => {
        const histMap = Object.fromEntries((ch.history || []).map(h => [h.date, h]));
        let lastF = Number(ch.followers || 0);
        const firstF = (ch.history || []).find(h => Number(h.followers || 0) > 0);
        if (firstF) lastF = Number(firstF.followers);

        [...prevDates, ...curDates].forEach(d => {
          const bucket = curMap[d] || prevMap[d];
          const h = histMap[d];
          if (h) {
            if (Number(h.followers || 0) > 0) lastF = Number(h.followers);
            bucket.views += pickViewsByMode(h);
            bucket.organic_views += Number(h.organic_views !== undefined ? h.organic_views : (h.views || 0));
            bucket.paid_views += Number(h.paid_views || 0);
            bucket.non_follower_views += Number(h.non_follower_views || 0);
            bucket.follower_views += Number(h.follower_views || 0);
            bucket.video_views += pickVid3sByMode(h);
            bucket.video_views_organic += Number(h.video_views_organic || 0);
            bucket.video_views_paid += Number(h.video_views_paid || 0);
            bucket.video_complete_30s += Number(h.video_complete_30s || 0);
            bucket.video_time_ms += Number(h.video_time_ms || 0);
            bucket.page_visits += Number(h.page_visits || 0);
            bucket.engagement += Number(h.engagements || 0);
            bucket.post_clicks += Number(h.post_clicks || 0);
            bucket.link_clicks += Number(h.link_clicks || 0);
            bucket.other_clicks += Number(h.other_clicks || 0);
            bucket.inbox_threads += Number(h.inbox_threads || 0);
            bucket.new_conversations += Number(h.new_conversations || 0);
            bucket.follows += Number(h.follows || 0);
            bucket.unfollows += Number(h.unfollows || 0);
          }
          bucket.followers += lastF;
        });
      });

      const scopedCidSet = new Set(scopedMetrics.map(c => c.channel_id));
      const activeScopeId = isAllProjects ? 'all' : (shop ? shop.id : effProj);
      allPosts.forEach(p => {
        if (!isAllProjects && shop && p.profile_id !== shop.id) return;
        if (p.status !== 'posted') return;
        if (activePlat && p.platform !== activePlat) return;
        if (chId && p.channel_id !== chId) return;
        if (!chId && scopedCidSet.size && p.channel_id && !scopedCidSet.has(p.channel_id)) return;
        const d = p.scheduled_date || (p.updated_at || '').slice(0, 10);
        const b = curMap[d] || prevMap[d];
        if (b) {
          b.posts += 1;
          if (b.engagement === 0) b.engagement += Number(p.metrics_likes || 0) + Number(p.metrics_replies || 0) + Number(p.metrics_reposts || 0);
          if (b.views === 0 && trafficMode !== 'paid' && Number(p.metrics_views || 0) > 0) b.views += Number(p.metrics_views || 0);
        }
      });

      const curSeries = curDates.map(d => curMap[d]);
      const prevSeries = prevDates.map(d => prevMap[d]);
      const sumKey = (arr, k) => arr.reduce((s, x) => s + Number(x[k] || 0), 0);

      const curViews = sumKey(curSeries, 'views');
      const prevViews = sumKey(prevSeries, 'views');
      const curAllViews = sumKey(curSeries, 'organic_views') + sumKey(curSeries, 'paid_views');
      const curOrgViews = sumKey(curSeries, 'organic_views');
      const curPaidViews = sumKey(curSeries, 'paid_views');
      const curNonFolViews = sumKey(curSeries, 'non_follower_views');
      const curFolViews = sumKey(curSeries, 'follower_views');

      const curVideo3s = sumKey(curSeries, 'video_views');
      const prevVideo3s = sumKey(prevSeries, 'video_views');
      const curVideo30s = sumKey(curSeries, 'video_complete_30s');
      const curVideoMs = sumKey(curSeries, 'video_time_ms');
      const totalVideo3sAll = sumKey(curSeries, 'video_views_organic') + sumKey(curSeries, 'video_views_paid') || curVideo3s;

      const curEng = sumKey(curSeries, 'engagement');
      const prevEng = sumKey(prevSeries, 'engagement');
      const curVisits = sumKey(curSeries, 'page_visits');
      const prevVisits = sumKey(prevSeries, 'page_visits');
      const curClicks = sumKey(curSeries, 'post_clicks');
      const prevClicks = sumKey(prevSeries, 'post_clicks');
      const curLinkClicks = sumKey(curSeries, 'link_clicks');
      const curOtherClicks = sumKey(curSeries, 'other_clicks');
      const curTraffic = curVisits + curClicks;
      const prevTraffic = prevVisits + prevClicks;
      const curInbox = sumKey(curSeries, 'inbox_threads');
      const prevInbox = sumKey(prevSeries, 'inbox_threads');
      const curNewConv = sumKey(curSeries, 'new_conversations');
      const prevNewConv = sumKey(prevSeries, 'new_conversations');
      const curFolNew = sumKey(curSeries, 'follows');
      const curFolUn = sumKey(curSeries, 'unfollows');
      const curFolNet = curFolNew - curFolUn;
      const totalFollowers = scopedMetrics.reduce((s, c) => s + Number(c.followers || 0), 0);

      const unifiedPosts = _collectScopedUnifiedPosts(activeScopeId, scopedMetrics, allPosts, nDays);
      const windowStartDate = curDates[0] || '';
      const postsInWindow = unifiedPosts.filter(p => !p.date || p.date >= windowStartDate);
      const curPostsCnt = Math.max(sumKey(curSeries, 'posts'), postsInWindow.length);

      // TRUE Video Hook Rate 3s (computed ONLY on actual Video/Reels posts so photo posts never dilute the denominator!)
      const videoPostsWithViews = unifiedPosts.filter(p => p.is_video && p.views > 0 && p.video_3s > 0);
      const vidInitialPlaysSum = videoPostsWithViews.reduce((s, p) => s + p.views, 0);
      const vid3sHoldsSum = videoPostsWithViews.reduce((s, p) => s + Math.min(p.views, p.video_3s), 0);
      const trueVideoHookPct = vidInitialPlaysSum > 0
        ? ((vid3sHoldsSum / vidInitialPlaysSum) * 100).toFixed(1).replace('.', ',') + '%'
        : '—';
      const avgWatchSec = totalVideo3sAll > 0
        ? ((curVideoMs / 1000) / totalVideo3sAll).toFixed(1).replace('.', ',') + 's'
        : '0s';
      const hold30sPct = totalVideo3sAll > 0
        ? Math.min(100, (curVideo30s / totalVideo3sAll) * 100).toFixed(1).replace('.', ',') + '%'
        : '0%';

      const orgSharePct = curAllViews > 0 ? Math.round((curOrgViews / curAllViews) * 100) : 100;
      const discoveryBase = curNonFolViews + curFolViews;
      const discoveryPct = discoveryBase > 0 ? Math.round((curNonFolViews / discoveryBase) * 100) : 0;
      const engPer1k = curViews > 0 ? ((curEng / curViews) * 1000).toFixed(1).replace('.', ',') : '0,0';
      const avgViewsDay = Math.round(curViews / Math.max(1, nDays));
      const thPending = isAllProjects
        ? Object.values((STATE.threads_inbox || {}).by_profile || {}).reduce((s, x) => s + Number((x && x.pending) || 0), 0)
        : Number(((STATE.threads_inbox || {}).by_profile || {})[shop ? shop.id : '']?.pending || 0);
      const totalPostComments = postsInWindow.reduce((s, p) => s + Number(p.comments || 0), 0);

      // Donut breakdown data (Page share | Organic vs Paid | Format share | Pillar share)
      const donutMode = PERF_DIGEST_FILTER.donut_mode || 'page';
      let donutSlices = [];
      let donutCenterTop = _fmtMetricNum(curViews);
      let donutCenterSub = trafficMode === 'organic' ? 'View Tự nhiên' : (trafficMode === 'paid' ? 'View Quảng cáo' : 'Tổng lượt xem');
      let donutClickFn = null;

      if (donutMode === 'page') {
        if (isAllProjects && profiles.length > 1 && !activePlat) {
          donutSlices = profiles.map(pr => ({
            id: `proj:${pr.id}`,
            label: pr.name,
            fullLabel: `Dự án: ${pr.name}`,
            value: allShopMetrics.filter(c => c.profile_id === pr.id).reduce((s, c) => s + Number((perChannelWindow[c.channel_id] || {}).views || 0), 0),
          }));
          donutClickFn = s => `onclick="setAnalyticsScopeDropdown('all','${esc(s.id)}')"`;
        } else {
          donutSlices = platMetrics.map(c => {
            const fullName = c.channel_name || c.name || c.channel_id;
            return {
              id: c.channel_id,
              label: fullName,
              fullLabel: fullName,
              value: Number((perChannelWindow[c.channel_id] || {}).views || 0),
            };
          });
          donutClickFn = s => `onclick="setAnalyticsScopeDropdown('${esc(activeScopeId)}','ch:${esc(s.id)}')"`;
        }
      } else if (donutMode === 'source') {
        donutSlices = [
          { label: 'Tự nhiên (Organic Content)', fullLabel: 'Tự nhiên (Organic Content)', value: curOrgViews, color: '#10b981' },
          { label: 'Quảng cáo (Paid Ads)', fullLabel: 'Quảng cáo (Paid Ads)', value: curPaidViews, color: '#a855f7' },
        ];
        donutCenterTop = `${orgSharePct}%`;
        donutCenterSub = 'Tỷ lệ Organic';
      } else if (donutMode === 'format') {
        const fmtMap = { video: { label: 'Reels & Video', v: 0, color: '#8b5cf6' }, post: { label: 'Bài Ảnh & Bài Viết', v: 0, color: '#3b82f6' } };
        unifiedPosts.forEach(p => {
          const bk = p.is_video ? fmtMap.video : fmtMap.post;
          bk.v += Math.max(1, p.views || 1);
        });
        donutSlices = Object.values(fmtMap).map(x => ({ label: x.label, fullLabel: x.label, value: x.v, color: x.color }));
        donutCenterTop = String(unifiedPosts.length);
        donutCenterSub = 'Bài đã đo lường';
      } else {
        const pNames = { knowledge: 'Kiến thức / Chuyên môn', before_after: 'Case thực tế / Kết quả', promo: 'Ưu đãi / Dịch vụ', lifestyle: 'Đời thường tại tiệm' };
        const pMapAgg = {};
        unifiedPosts.forEach(p => {
          const k = p.pillar || 'knowledge';
          pMapAgg[k] = (pMapAgg[k] || 0) + Math.max(1, p.views || 1);
        });
        donutSlices = Object.entries(pMapAgg).map(([k, v]) => ({ label: pNames[k] || k, fullLabel: pNames[k] || k, value: v }));
        donutCenterTop = String(unifiedPosts.length);
        donutCenterSub = 'Tuyến nội dung';
      }

      const topPageInfo = (() => {
        if (!platMetrics.length || curViews <= 0) return { short: 'Chưa có dữ liệu', full: 'Chưa có dữ liệu lượt xem trong giai đoạn này' };
        const sorted = platMetrics.slice().sort((a, b) => ((perChannelWindow[b.channel_id]?.views || 0) - (perChannelWindow[a.channel_id]?.views || 0)));
        const lead = sorted[0];
        const fullName = lead.channel_name || lead.name || lead.channel_id;
        const lv = perChannelWindow[lead.channel_id]?.views || 0;
        const pct = Math.min(100, Math.round((lv / Math.max(1, platMetrics.reduce((s, c) => s + (perChannelWindow[c.channel_id]?.views || 0), 0))) * 100));
        return {
          short: `${_compactChannelName(fullName, 22)} (${pct}%)`,
          full: `Kênh dẫn đầu: ${fullName}\nLượt xem: ${_fmtMetricNum(lv)} (${pct}% tổng phạm vi)`,
        };
      })();

      // Dropdown current value
      const curDropdownVal = chId ? `ch:${chId}` : (activePlat ? `plat:${activePlat}` : '');
      const selectedMetricCh = chId ? allShopMetrics.find(c => c.channel_id === chId) : null;
      const selectedChFullName = selectedMetricCh ? (selectedMetricCh.channel_name || chId) : '';
      const selChannelObj = (shop && chId)
        ? (((shop.channels || []).find(c => c.id === chId)) || (selectedMetricCh ? { id: chId, name: selectedChFullName, platform: selectedMetricCh.platform } : null))
        : (selectedMetricCh ? { id: chId, name: selectedChFullName, platform: selectedMetricCh.platform } : null);
      const baseScopeTitle = isAllProjects ? `Toàn bộ Hệ thống (${profiles.length} dự án · ${allShopMetrics.length} kênh)` : `Dự án ${shop ? shop.name : ''} (${allShopMetrics.length} kênh)`;
      const scopeLabel = chId
        ? selectedChFullName
        : (activePlat ? `Toàn bộ ${(_PLAT_META[activePlat] || { label: activePlat.toUpperCase() }).label} (${platMetrics.length} kênh)` : baseScopeTitle);

      // Build Hierarchical Tree: Platform -> Page -> Expandable Top Live Posts of that Page
      // Keep sibling Pages visible even when filtering charts to 1 Page so user can compare Pages side-by-side and collapse freely
      const totalProjViews = Math.max(1, allShopMetrics.reduce((s, c) => s + (perChannelWindow[c.channel_id]?.views || 0), 0));
      const treePlats = activePlat ? [activePlat] : availPlats;
      const anyTreeOpen = treePlats.some(pl => ANALYTICS_TREE_OPEN_PLATS.has(pl)) || ANALYTICS_TREE_OPEN_PAGES.size > 0;

      const treeHtml = treePlats.map(pl => {
        const pm = _PLAT_META[pl] || { label: pl.toUpperCase() };
        const pChs = allShopMetrics.filter(c => c.platform === pl)
          .sort((a, b) => (perChannelWindow[b.channel_id]?.views || 0) - (perChannelWindow[a.channel_id]?.views || 0));
        if (!pChs.length) return '';
        const plViews = pChs.reduce((s, c) => s + (perChannelWindow[c.channel_id]?.views || 0), 0);
        const plVv = pChs.reduce((s, c) => s + (perChannelWindow[c.channel_id]?.video_views || 0), 0);
        const plEng = pChs.reduce((s, c) => s + (perChannelWindow[c.channel_id]?.engagements || 0), 0);
        const plTrf = pChs.reduce((s, c) => s + (perChannelWindow[c.channel_id]?.visits_clicks || 0), 0);
        const plInb = pChs.reduce((s, c) => s + (perChannelWindow[c.channel_id]?.inbox || 0), 0);
        const plFlw = pChs.reduce((s, c) => s + Number(c.followers || 0), 0);
        const isPlatOpen = ANALYTICS_TREE_OPEN_PLATS.has(pl);

        const pageBranches = pChs.map(c => {
          const cw = perChannelWindow[c.channel_id] || {};
          const v = cw.views || 0;
          const vv = cw.video_views || 0;
          const avgSecCh = vv > 0 ? ((Number(cw.video_time_ms || 0) / 1000) / vv).toFixed(1).replace('.', ',') + 's' : '—';
          const sharePct = Math.round((v / totalProjViews) * 100);
          const isPageOpen = ANALYTICS_TREE_OPEN_PAGES.has(c.channel_id);
          const isPageFiltered = chId === c.channel_id;
          const pagePosts = _collectScopedUnifiedPosts(c.profile_id || activeScopeId, [c], allPosts, nDays).slice(0, 8);
          const netF = cw.net_follows || 0;
          const rowPid = c.profile_id || (shop ? shop.id : ((profiles[0] || {}).id || ''));
          const srcBadge = c.platform === 'fb'
            ? (c.has_api_token
                ? `<span class="fb-status-pill api" style="font-size:10px;padding:1px 7px;" data-tip="Đồng bộ chuẩn từ Meta Graph API v25.0">Meta API</span>`
                : `<span class="fb-status-pill chrome" style="font-size:10px;padding:1px 7px;" onclick="event.stopPropagation();openChannelTokenModal('${esc(rowPid)}','${esc(c.channel_id)}')" data-tip="Chưa nạp Token API — bấm để gắn Token lấy số chuẩn Meta">Thiếu Token +</span>`)
            : (c.has_metrics
                ? `<span class="pill" style="font-size:10px;background:rgba(148,163,184,0.12);color:#94a3b8;" data-tip="Cập nhật gần nhất: ${esc(c.latest_date || '')}">Profile (${esc((c.latest_date || '').slice(5))})</span>`
                : `<span class="pill" style="font-size:10px;color:#64748b;">Chưa cào</span>`);
          const projBadge = (isAllProjects && profiles.length > 1 && c.profile_name)
            ? `<span class="pill" style="font-size:10px;background:rgba(192,132,252,0.14);color:#e9d5ff;">📁 ${esc(c.profile_name)}</span>`
            : '';

          const leafHtml = isPageOpen ? `
            <tr style="background:rgba(15,23,42,0.55);">
              <td colspan="8" style="padding:10px 16px 14px 34px;border-bottom:1px solid var(--border);">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;flex-wrap:wrap;">
                  <span style="font-size:12px;font-weight:600;color:#cbd5e1;">Bài đăng &amp; Reels nổi bật của ${esc(c.channel_name)} (${pagePosts.length} bài có số liệu)</span>
                  <div style="display:flex;gap:6px;">
                    ${!isPageFiltered ? `<button type="button" class="btn-notion" style="padding:3px 9px;font-size:11px;color:#93c5fd;" onclick="setAnalyticsScopeDropdown('${esc(activeScopeId)}','ch:${esc(c.channel_id)}')">Lọc biểu đồ riêng Page này</button>` : `<button type="button" class="btn-notion" style="padding:3px 9px;font-size:11px;color:#fca5a5;" onclick="setAnalyticsScopeDropdown('${esc(activeScopeId)}','')">✕ Bỏ lọc Page</button>`}
                    <button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;" onclick="openManualMetricsModal('${esc(rowPid)}', '${esc(c.channel_id)}')">Nhập số tay</button>
                    <button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;" onclick="toggleAnalyticsTreePage('${esc(c.channel_id)}', event)">Thu gọn ▴</button>
                  </div>
                </div>
                ${pagePosts.length ? `
                  <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:8px;">
                    ${pagePosts.map(p => {
                      const isWinner = p.mult >= 1.3 && p.score >= 20;
                      const clickAction = p.id ? `openSidePeek('${esc(p.id)}')` : (p.permalink_url ? `window.open('${esc(p.permalink_url)}','_blank')` : '');
                      return `
                        <div onclick="${clickAction}" style="padding:9px 11px;border:1px solid ${isWinner ? 'rgba(16,185,129,0.4)' : 'var(--border)'};border-radius:8px;background:${isWinner ? 'rgba(16,185,129,0.06)' : 'rgba(255,255,255,0.02)'};cursor:${clickAction ? 'pointer' : 'default'};display:flex;flex-direction:column;gap:5px;">
                          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;font-size:11px;">
                            <span style="color:#94a3b8;font-variant-numeric:tabular-nums;">${esc(p.date || '')} · ${p.format === 'video_reels' ? 'Reels' : 'Bài đăng'}</span>
                            ${isWinner ? `<span style="color:#34d399;font-weight:600;">Ăn đề xuất (${p.mult.toFixed(1)}x TB)</span>` : ''}
                          </div>
                          <div style="font-size:12.5px;font-weight:600;color:#f1f5f9;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;line-height:1.4;">
                            ${p.ref_code ? `<span style="color:#93c5fd;">#${esc(p.ref_code)}</span> ` : ''}${esc(p.title)}
                          </div>
                          <div style="display:flex;align-items:center;justify-content:space-between;font-size:11.5px;color:#94a3b8;font-variant-numeric:tabular-nums;padding-top:2px;">
                            <span><strong style="color:#e2e8f0;">${_fmtMetricNum(p.views)}</strong> lượt xem · ${p.likes} thích · ${p.comments} cmt${p.clicks ? ` · ${p.clicks} click` : ''}</span>
                            ${p.permalink_url ? `<a href="${esc(p.permalink_url)}" target="_blank" onclick="event.stopPropagation()" style="color:#60a5fa;text-decoration:none;">FB ↗</a>` : ''}
                          </div>
                        </div>
                      `;
                    }).join('')}
                  </div>
                ` : `<div style="font-size:12px;color:var(--text-dim);padding:6px 0;">Chưa có bài đăng nào được ghi nhận chỉ số trên Page này.</div>`}
              </td>
            </tr>
          ` : '';

          return `
            <tr onclick="toggleAnalyticsTreePage('${esc(c.channel_id)}', event)" style="cursor:pointer;${isPageFiltered ? 'background:rgba(59,130,246,0.12);outline:1px solid rgba(59,130,246,0.35);' : (isPageOpen ? 'background:rgba(59,130,246,0.06);' : '')}">
              <td style="padding:9px 12px;">
                <div style="display:flex;align-items:center;gap:8px;">
                  <span style="display:inline-block;width:14px;color:#94a3b8;font-size:11px;transition:transform .15s;transform:rotate(${isPageOpen ? '90deg' : '0deg'});">▸</span>
                  <div style="min-width:0;flex:1;">
                    <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                      <div style="font-size:13px;font-weight:600;color:var(--text);" data-tip="${esc(c.channel_name)}">${esc(c.channel_name)}</div>
                      ${projBadge}
                      ${srcBadge}
                      ${isPageFiltered ? `<span class="pill" style="font-size:10px;background:rgba(59,130,246,0.22);color:#93c5fd;flex-shrink:0;">Đang lọc</span>` : ''}
                    </div>
                    <div style="display:flex;align-items:center;gap:8px;margin-top:3px;flex-wrap:wrap;">
                      <div style="width:68px;height:4px;background:rgba(255,255,255,0.07);border-radius:99px;overflow:hidden;">
                        <div style="width:${Math.max(2, sharePct)}%;height:100%;background:#3b82f6;"></div>
                      </div>
                      <span style="font-size:10.5px;color:#94a3b8;font-variant-numeric:tabular-nums;">${sharePct}% view · Organic: ${_fmtMetricNum(cw.organic_views || 0)} · Ads: ${_fmtMetricNum(cw.paid_views || 0)}</span>
                    </div>
                  </div>
                </div>
              </td>
              <td style="text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;">
                <strong style="font-size:13px;color:#f8fafc;">${_fmtMetricNum(v)}</strong>
                ${(cw.non_follower_views || 0) > 0 ? `<div style="font-size:10.5px;color:#34d399;">${_fmtMetricNum(cw.non_follower_views)} đề xuất</div>` : ''}
              </td>
              <td style="text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;">
                <span style="font-size:12.5px;color:#cbd5e1;">${_fmtMetricNum(vv)}</span>
                <span style="font-size:11px;color:#38bdf8;margin-left:3px;">(TB ${avgSecCh})</span>
                ${(cw.video_complete_30s || 0) > 0 ? `<div style="font-size:10.5px;color:#93c5fd;">${_fmtMetricNum(cw.video_complete_30s)} giữ ≥30s</div>` : ''}
              </td>
              <td style="text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;font-size:12.5px;color:#cbd5e1;">
                ${_fmtMetricNum(cw.engagements || 0)}
              </td>
              <td style="text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;font-size:12px;color:#cbd5e1;" data-tip="Ghé Trang: ${_fmtMetricNum(cw.page_visits || 0)} · Click Link: ${_fmtMetricNum(cw.link_clicks || 0)} · Click đọc thêm/ảnh: ${_fmtMetricNum(cw.other_clicks || 0)}">
                ${_fmtMetricNum(cw.visits_clicks || 0)}
                ${(cw.post_clicks || 0) > 0 ? `<div style="font-size:10.5px;color:#fbbf24;">${_fmtMetricNum(cw.post_clicks)} click${cw.link_clicks ? ` (${cw.link_clicks} link)` : ''}</div>` : ''}
              </td>
              <td style="text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;font-size:12px;color:#cbd5e1;" data-tip="Khách nhắn mới (Meta Insights): ${cw.new_conversations || 0} · Tổng luồng hộp thư hoạt động: ${cw.inbox || 0}">
                <strong>${_fmtMetricNum(cw.inbox || 0)}</strong>
                ${(cw.new_conversations || 0) > 0 ? `<div style="font-size:10.5px;color:#22d3ee;">+${cw.new_conversations} khách mới</div>` : ''}
              </td>
              <td style="text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;" data-tip="Theo dõi mới: +${_fmtMetricNum(cw.follows || 0)} · Bỏ theo dõi: -${_fmtMetricNum(cw.unfollows || 0)}">
                <span style="font-weight:600;font-size:12.5px;">${c.has_metrics ? _fmtMetricNum(c.followers) : '—'}</span>
                <span style="margin-left:4px;">${netF !== 0 ? _renderDeltaBadge(netF) : ''}</span>
              </td>
              <td style="text-align:center;font-variant-numeric:tabular-nums;white-space:nowrap;">
                <span class="pill" style="font-size:11px;">${c.posts_7d || 0} bài/7d</span>
              </td>
            </tr>
            ${leafHtml}
          `;
        }).join('');

        return `
          <div style="border:1px solid var(--border);border-radius:10px;overflow:hidden;background:var(--bg-surface);">
            <div onclick="toggleAnalyticsTreePlat('${esc(pl)}')" style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:10px 14px;background:rgba(255,255,255,0.02);cursor:pointer;border-bottom:${isPlatOpen ? '1px solid var(--border)' : 'none'};">
              <div style="display:flex;align-items:center;gap:8px;">
                <span style="display:inline-block;width:14px;color:#93c5fd;font-size:12px;transition:transform .15s;transform:rotate(${isPlatOpen ? '90deg' : '0deg'});">▸</span>
                <strong style="font-size:13.5px;color:var(--text);">${esc(pm.label)}</strong>
                <span class="pill" style="font-size:11px;">${pChs.length} kênh</span>
                <span style="font-size:11px;color:#64748b;">${isPlatOpen ? 'Thu gọn ▴' : 'Mở nhánh ▾'}</span>
              </div>
              <div style="display:flex;align-items:center;gap:14px;font-size:12px;color:#94a3b8;font-variant-numeric:tabular-nums;flex-wrap:wrap;">
                <span>Lượt xem: <strong style="color:#f8fafc;">${_fmtMetricNum(plViews)}</strong></span>
                ${plVv > 0 ? `<span>Video 3s: <strong style="color:#38bdf8;">${_fmtMetricNum(plVv)}</strong></span>` : ''}
                ${plEng > 0 ? `<span>Tương tác: <strong style="color:#34d399;">${_fmtMetricNum(plEng)}</strong></span>` : ''}
                ${plTrf > 0 ? `<span>Truy cập/Click: <strong style="color:#fbbf24;">${_fmtMetricNum(plTrf)}</strong></span>` : ''}
                ${plInb > 0 ? `<span>Inbox: <strong style="color:#22d3ee;">${_fmtMetricNum(plInb)}</strong></span>` : ''}
                <span>Followers: <strong style="color:#f8fafc;">${_fmtMetricNum(plFlw)}</strong></span>
              </div>
            </div>
            ${isPlatOpen ? `
              <div class="notion-table-wrap" style="border:none;border-radius:0;overflow-x:auto;">
                <table class="notion-table" style="margin:0;">
                  <thead>
                    <tr>
                      <th>Nhánh Page / Kênh (Bấm để xổ / thu gọn bài)</th>
                      <th style="text-align:right;">Lượt xem (${nDays}d)</th>
                      <th style="text-align:right;">Video 3s &amp; TG</th>
                      <th style="text-align:right;">Tương tác</th>
                      <th style="text-align:right;">Truy cập &amp; Click</th>
                      <th style="text-align:right;">Hội thoại</th>
                      <th style="text-align:right;">Followers</th>
                      <th style="text-align:center;">Nhịp đăng</th>
                    </tr>
                  </thead>
                  <tbody>${pageBranches}</tbody>
                </table>
              </div>
            ` : ''}
          </div>
        `;
      }).join('');

      // Collapsible Per-Page Metric Breakdown Panel when clicking any of the 6 KPI cards
      const expKey = PERF_DIGEST_FILTER.kpi_expand || '';
      const kpiBreakdownHtml = (() => {
        if (!expKey) return '';
        const defs = {
          views: { title: `Phân theo từng Page — Lượt xem (${nDays} ngày)`, color: '#10b981', valOf: c => (perChannelWindow[c.channel_id]?.views || 0), subOf: c => { const cw = perChannelWindow[c.channel_id] || {}; return `🌱 Organic: ${_fmtMetricNum(cw.organic_views || 0)} · 📢 Ads: ${_fmtMetricNum(cw.paid_views || 0)}`; } },
          video: { title: `Phân theo từng Page — Video & Reels ≥3 giây (${nDays} ngày)`, color: '#38bdf8', valOf: c => (perChannelWindow[c.channel_id]?.video_views || 0), subOf: c => { const cw = perChannelWindow[c.channel_id] || {}; const avgS = (cw.video_views || 0) > 0 ? ((Number(cw.video_time_ms || 0) / 1000) / cw.video_views).toFixed(1).replace('.', ',') + 's' : '0s'; return `Xem TB: ${avgS} · Giữ ≥30s: ${_fmtMetricNum(cw.video_complete_30s || 0)}`; } },
          engagement: { title: `Phân theo từng Page — Lượt tương tác & Đọc tiếp (${nDays} ngày)`, color: '#10b981', valOf: c => (perChannelWindow[c.channel_id]?.engagements || 0), subOf: c => { const cw = perChannelWindow[c.channel_id] || {}; return `Đọc tiếp/ảnh: ${_fmtMetricNum(cw.other_clicks || 0)} · ${c.posts_7d || 0} bài/7d`; } },
          traffic: { title: `Phân theo từng Page — Ghé Trang & Click liên kết (${nDays} ngày)`, color: '#f59e0b', valOf: c => (perChannelWindow[c.channel_id]?.visits_clicks || 0), subOf: c => { const cw = perChannelWindow[c.channel_id] || {}; return `Ghé Trang: ${_fmtMetricNum(cw.page_visits || 0)} · Click bài: ${_fmtMetricNum(cw.post_clicks || 0)} (${cw.link_clicks || 0} link)`; } },
          inbox: { title: `Phân theo từng Page — Chuyển đổi Tin nhắn & Hỏi đáp (${nDays} ngày)`, color: '#06b6d4', valOf: c => (perChannelWindow[c.channel_id]?.inbox || 0), subOf: c => { const cw = perChannelWindow[c.channel_id] || {}; return c.platform === 'threads' ? `Threads chờ rep: ${thPending}` : `Khách nhắn mới: ${_fmtMetricNum(cw.new_conversations || 0)} · Tổng luồng: ${_fmtMetricNum(cw.inbox || 0)}`; } },
          followers: { title: `Phân theo từng Page — Quy mô Người theo dõi & Biến động (${nDays} ngày)`, color: '#3b82f6', valOf: c => Number(c.followers || 0), subOf: c => { const cw = perChannelWindow[c.channel_id] || {}; return `+${_fmtMetricNum(cw.follows || 0)} mới / -${_fmtMetricNum(cw.unfollows || 0)} bỏ`; } },
        };
        const cfg = defs[expKey];
        if (!cfg) return '';
        const pool = activePlat ? allShopMetrics.filter(c => c.platform === activePlat) : allShopMetrics;
        const rows = pool.map(c => ({ c, val: Number(cfg.valOf(c) || 0), sub: cfg.subOf(c) })).sort((a, b) => b.val - a.val);
        const sumAll = Math.max(1, rows.reduce((s, r) => s + r.val, 0));
        return `
          <div class="brand-voice-card" style="padding:12px 16px;gap:10px;border-color:${cfg.color};background:rgba(15,23,42,0.75);">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
              <strong style="font-size:13px;color:#f8fafc;">${esc(cfg.title)}</strong>
              <button type="button" class="btn-notion" style="padding:3px 10px;font-size:11.5px;" onclick="toggleAnalyticsKpiBreakdown('')">Thu gọn bảng Page ▴</button>
            </div>
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:8px;">
              ${rows.map(r => {
                const pct = rows.reduce((s, x) => s + x.val, 0) > 0 ? ((r.val / sumAll) * 100).toFixed(1).replace('.', ',') : '0,0';
                const isSel = chId === r.c.channel_id;
                return `
                  <div onclick="setAnalyticsScopeDropdown('${esc(activeScopeId)}','${isSel ? '' : 'ch:' + esc(r.c.channel_id)}')" data-tip="${esc(r.c.channel_name + '\n' + (isSel ? 'Bấm để bỏ lọc Page này' : 'Bấm để lọc toàn bộ biểu đồ theo Page này'))}" style="padding:8px 11px;border:1px solid ${isSel ? cfg.color : 'var(--border)'};border-radius:8px;background:${isSel ? 'rgba(59,130,246,0.1)' : 'rgba(255,255,255,0.02)'};cursor:pointer;display:flex;flex-direction:column;gap:5px;">
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                      <div style="display:flex;align-items:center;gap:6px;min-width:0;flex:1;">
                        <span class="pill ${esc(r.c.platform)}" style="font-size:9.5px;flex-shrink:0;">${esc((_PLAT_META[r.c.platform]?.short || r.c.platform).toUpperCase())}</span>
                        <span style="font-size:12.2px;font-weight:600;color:#f1f5f9;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(r.c.channel_name)}</span>
                      </div>
                      <strong style="font-size:13px;color:#f8fafc;flex-shrink:0;">${_fmtMetricNum(r.val)} <span style="font-size:11px;font-weight:500;color:#94a3b8;">(${pct}%)</span></strong>
                    </div>
                    <div style="height:4px;background:rgba(255,255,255,0.06);border-radius:99px;overflow:hidden;">
                      <div style="width:${Math.min(100, Math.max(r.val > 0 ? 2 : 0, (r.val / sumAll) * 100)).toFixed(1)}%;height:100%;background:${cfg.color};"></div>
                    </div>
                    <div style="display:flex;justify-content:space-between;font-size:11px;color:#94a3b8;">
                      <span>${esc(r.sub)}</span>
                      <span style="color:#93c5fd;">${isSel ? 'Đang lọc ✕' : 'Lọc Page ▸'}</span>
                    </div>
                  </div>
                `;
              }).join('')}
            </div>
          </div>
        `;
      })();

      const fbChsAll = allShopMetrics.filter(c => c.platform === 'fb');
      const fbApiOkCnt = fbChsAll.filter(c => c.has_api_token).length;
      const fbMissingTok = fbChsAll.filter(c => !c.has_api_token);

      const filteredScorecardPosts = unifiedPosts.filter(p => {
        if (postFilter === 'winners') return p.mult >= 1.25 && p.views >= 20;
        if (postFilter === 'flops') return p.mult < 0.55 || p.views < 35;
        if (postFilter === 'video') return p.is_video;
        if (postFilter === 'photo') return !p.is_video;
        return true;
      });
      const winnersCnt = unifiedPosts.filter(p => p.mult >= 1.25 && p.views >= 20).length;
      const flopsCnt = unifiedPosts.filter(p => p.mult < 0.55 || p.views < 35).length;
      const videoCnt = unifiedPosts.filter(p => p.is_video).length;
      const photoCnt = unifiedPosts.length - videoCnt;

      const scorecardRowsHtml = filteredScorecardPosts.slice(0, 25).map((p, idx) => {
        const isWin = p.mult >= 1.25 && p.views >= 20;
        const isFlop = !isWin && (p.mult < 0.55 || p.views < 35);
        const clickAct = p.id ? `openSidePeek('${esc(p.id)}')` : (p.permalink_url ? `window.open('${esc(p.permalink_url)}','_blank')` : '');
        const fmtBadge = p.format === 'video_reels'
          ? `<span class="pill" style="font-size:10.5px;background:rgba(168,85,247,0.18);color:#e9d5ff;">🎬 Reels</span>`
          : (p.is_video
              ? `<span class="pill" style="font-size:10.5px;background:rgba(56,189,248,0.16);color:#bae6fd;">📹 Video</span>`
              : `<span class="pill" style="font-size:10.5px;background:rgba(59,130,246,0.14);color:#93c5fd;">🖼 Ảnh/Chữ</span>`);
        const avgWatchPost = p.avg_watch_ms > 0 ? (p.avg_watch_ms / 1000).toFixed(1).replace('.', ',') + 's' : '';
        const retentionCell = p.is_video
          ? `<div style="display:flex;flex-direction:column;align-items:flex-end;gap:2px;">
               <span style="font-weight:700;color:${(p.hook_rate_pct || 0) >= 35 ? '#34d399' : '#e2e8f0'};">${p.hook_rate_pct !== null ? `Hook 3s: ${p.hook_rate_pct.toFixed(1).replace('.', ',')}%` : `${_fmtMetricNum(p.video_3s || p.views)} lượt phát`}</span>
               <span style="font-size:10.5px;color:#94a3b8;">${avgWatchPost ? `Xem TB ${avgWatchPost}${p.length_sec ? ` / ${Math.round(p.length_sec)}s` : ''}` : ''}${p.replays > 0 ? `${avgWatchPost ? ' · ' : ''}🔄 ${p.replays} xem lại` : ''}</span>
             </div>`
          : `<span style="font-size:11px;color:#64748b;">Bài ảnh / chữ</span>`;
        const clickDetail = p.clicks > 0
          ? `<div style="display:flex;flex-direction:column;align-items:flex-end;gap:2px;">
               <strong style="color:#fbbf24;">${_fmtMetricNum(p.clicks)} click</strong>
               <span style="font-size:10.5px;color:#94a3b8;">${p.other_clicks ? `${p.other_clicks} đọc tiếp` : ''}${p.link_clicks ? `${p.other_clicks ? ' · ' : ''}${p.link_clicks} link` : ''}</span>
             </div>`
          : `<span style="color:#64748b;">0</span>`;
        const verdictBadge = isWin
          ? `<div style="display:inline-flex;align-items:center;gap:5px;flex-wrap:wrap;justify-content:flex-end;">
               <span class="fb-status-pill api" style="font-size:10.5px;padding:2px 8px;">🔥 Ăn đề xuất (${p.mult.toFixed(1)}x TB)</span>
               ${p.id && p.platform === 'fb' ? `<button type="button" class="fb-card-btn" style="padding:2px 7px;font-size:10px;color:#fde68a;border-color:rgba(245,158,11,0.45);background:rgba(245,158,11,0.12);" onclick="promoteFbPostToAdsNow('${esc(p.id)}', event)">🚀 Vít Ads</button>` : ''}
             </div>`
          : (isFlop
              ? `<span class="fb-status-pill expired" style="font-size:10.5px;padding:2px 8px;">⚠️ Flop (${p.mult.toFixed(1)}x TB)</span>`
              : `<span class="pill" style="font-size:10.5px;color:#cbd5e1;">Đạt chuẩn (${p.mult.toFixed(1)}x)</span>`);
        return `
          <tr onclick="${clickAct}" style="cursor:${clickAct ? 'pointer' : 'default'};">
            <td style="max-width:390px;">
              <div style="display:flex;flex-direction:column;gap:3px;">
                <div style="font-size:12.5px;font-weight:600;color:#f8fafc;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;line-height:1.38;">
                  <span style="color:#64748b;font-weight:700;margin-right:4px;">#${idx + 1}</span>
                  ${p.ref_code ? `<span style="color:#93c5fd;">#${esc(p.ref_code)}</span> ` : ''}${esc(p.title)}
                </div>
                <div style="display:flex;align-items:center;gap:6px;font-size:11px;color:#94a3b8;flex-wrap:wrap;">
                  ${(isAllProjects && profiles.length > 1 && p.profile_name) ? `<span class="pill" style="font-size:10px;background:rgba(192,132,252,0.14);color:#e9d5ff;">📁 ${esc(p.profile_name)}</span>` : ''}
                  <span style="color:#93c5fd;font-weight:600;">${esc(p.channel_name)}</span>
                  <span>·</span>
                  <span>${esc(p.date || '')}</span>
                  ${p.permalink_url ? `<a href="${esc(p.permalink_url)}" target="_blank" onclick="event.stopPropagation()" style="color:#60a5fa;text-decoration:none;font-weight:600;">Mở bài ↗</a>` : ''}
                </div>
              </div>
            </td>
            <td style="white-space:nowrap;">${fmtBadge}</td>
            <td style="text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;">
              <strong style="font-size:13px;color:#f8fafc;">${_fmtMetricNum(p.views)}</strong>
              ${p.page_avg_views > 0 ? `<div style="font-size:10px;color:#64748b;">TB Page: ${_fmtMetricNum(p.page_avg_views)}</div>` : ''}
            </td>
            <td style="text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;">${retentionCell}</td>
            <td style="text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;">${clickDetail}</td>
            <td style="text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;font-size:12px;color:#cbd5e1;">
              ❤️ ${p.likes} · 💬 ${p.comments}${p.shares ? ` · ↗ ${p.shares}` : ''}
            </td>
            <td style="text-align:right;white-space:nowrap;">${verdictBadge}</td>
          </tr>
        `;
      }).join('') || `<tr><td colspan="7" style="text-align:center;padding:24px;color:var(--text-dim);">Chưa có bài viết nào khớp bộ lọc này.</td></tr>`;

      const modeBadgeLbl = trafficMode === 'organic' ? '🌱 Chỉ Organic' : (trafficMode === 'paid' ? '📢 Chỉ Paid Ads' : 'Tổng Organic + Ads');
      const manualTargetPid = shop ? shop.id : ((profiles[0] || {}).id || '');

      mount.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:13px;font-variant-numeric:tabular-nums;">
          <!-- TOP 2-STAGE HIERARCHY: PROJECT (ALL OR SPECIFIC) -> PLATFORM / PAGE + ORGANIC/PAID -->
          <div class="fb-mod-head" style="gap:10px;">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <label for="anProjectSelect" style="font-size:12px;font-weight:700;color:#94a3b8;">Dự án:</label>
              <select id="anProjectSelect" class="filter-select" style="padding:6px 10px;font-size:12.5px;min-width:205px;max-width:300px;font-weight:700;border-color:rgba(192,132,252,0.38);" onchange="setAnalyticsProjectScope(this.value)">
                <option value="all" ${isAllProjects ? 'selected' : ''}>🌐 Tất cả Dự án (${profiles.length} dự án)</option>
                ${profiles.map(pr => `<option value="${esc(pr.id)}" ${(!isAllProjects && shop && shop.id === pr.id) ? 'selected' : ''}>📁 ${esc(pr.name)}</option>`).join('')}
              </select>

              <label for="anScopeSelect" style="font-size:12px;font-weight:700;color:#94a3b8;">Kênh:</label>
              <select id="anScopeSelect" class="filter-select" style="padding:6px 10px;font-size:12.5px;min-width:230px;max-width:420px;font-weight:600;" data-tip="${esc(scopeLabel)}" onchange="setAnalyticsScopeDropdown('${esc(activeScopeId)}', this.value)">
                <option value="" ${curDropdownVal === '' ? 'selected' : ''}>${isAllProjects ? `Tất cả Kênh hệ thống (${allShopMetrics.length} kênh)` : `Toàn bộ kênh Dự án (${allShopMetrics.length} kênh)`}</option>
                <optgroup label="Phân luồng theo Nền tảng">
                  ${availPlats.map(pl => {
                    const pm = _PLAT_META[pl] || { label: pl.toUpperCase() };
                    const cnt = allShopMetrics.filter(c => c.platform === pl).length;
                    return `<option value="plat:${esc(pl)}" ${curDropdownVal === `plat:${pl}` ? 'selected' : ''}>Toàn bộ ${esc(pm.label)} (${cnt} kênh)</option>`;
                  }).join('')}
                </optgroup>
                <optgroup label="Đi sâu từng Page / Kênh">
                  ${allShopMetrics.map(c => `<option value="ch:${esc(c.channel_id)}" ${curDropdownVal === `ch:${c.channel_id}` ? 'selected' : ''}>${isAllProjects && profiles.length > 1 ? `[${esc(c.profile_name || c.profile_id)}] ` : ''}${esc((_PLAT_META[c.platform]?.short || c.platform).toUpperCase())} · ${esc(c.channel_name || c.name)}</option>`).join('')}
                </optgroup>
              </select>
              ${curDropdownVal ? `<button type="button" class="fb-card-btn" onclick="setAnalyticsScopeDropdown('${esc(activeScopeId)}','')">✕ Bỏ lọc kênh</button>` : ''}

              <div class="mp-seg">
                ${[7, 14, 28].map(d => `<button type="button" class="mp-seg-btn ${nDays === d ? 'active' : ''}" onclick="PERF_DIGEST_FILTER.days=${d};renderShopMetricsView()">${d} ngày</button>`).join('')}
              </div>

              <div class="mp-seg" data-tip="Tách riêng Lượt xem Tự nhiên (đo thực lực Content) khỏi Lượt xem chạy Quảng cáo (Paid Ads)">
                <button type="button" class="mp-seg-btn ${trafficMode === 'all' ? 'active' : ''}" onclick="PERF_DIGEST_FILTER.traffic_mode='all';renderShopMetricsView()">Tất cả</button>
                <button type="button" class="mp-seg-btn ${trafficMode === 'organic' ? 'active' : ''}" onclick="PERF_DIGEST_FILTER.traffic_mode='organic';renderShopMetricsView()" style="${trafficMode === 'organic' ? 'background:#059669;' : ''}">🌱 Tự nhiên (Organic)</button>
                <button type="button" class="mp-seg-btn ${trafficMode === 'paid' ? 'active' : ''}" onclick="PERF_DIGEST_FILTER.traffic_mode='paid';renderShopMetricsView()" style="${trafficMode === 'paid' ? 'background:#7c3aed;' : ''}">📢 Quảng cáo (Ads)</button>
              </div>
            </div>

            <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">
              <button type="button" class="mp-cta-btn" onclick="syncShopFbInsights('${esc(isAllProjects ? 'all' : (shop ? shop.id : ''))}')"><i data-lucide="refresh-cw" style="width:13px;height:13px;"></i> Đồng bộ Meta API</button>
              ${manualTargetPid ? `<button type="button" class="fb-card-btn" style="padding:6px 10px;font-size:12px;" onclick="openManualMetricsModal('${esc(manualTargetPid)}', '${esc(chId)}')">Nhập số tay</button>` : ''}
            </div>
          </div>

          <!-- DATA SOURCE AUDIT STRIP -->
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:7px 13px;border-radius:10px;background:rgba(15,23,42,0.7);border:1px solid rgba(255,255,255,0.06);font-size:11.5px;color:#94a3b8;">
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
              <span class="fb-status-pill api" style="font-size:11px;padding:2px 9px;">● Meta Graph API v25.0: ${fbApiOkCnt}/${fbChsAll.length} Fanpage</span>
              <span>Phạm vi đang xem: <strong style="color:#f8fafc;">${esc(scopeLabel)}</strong> · Bóc tách <b>Organic Content</b> vs <b>Paid Ads</b></span>
            </div>
            ${fbMissingTok.length ? `
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <span style="color:#fcd34d;">⚠️ Chưa gắn Token API (${fbMissingTok.length} Page chưa cộng số):</span>
                ${fbMissingTok.map(mc => `<button type="button" class="fb-card-btn" style="padding:2px 8px;font-size:11px;color:#fcd34d;border-color:rgba(245,158,11,0.35);" onclick="openChannelTokenModal('${esc(mc.profile_id || manualTargetPid)}','${esc(mc.channel_id)}')">🔑 Gắn Token: ${esc(mc.channel_name)}</button>`).join('')}
              </div>
            ` : ''}
          </div>

          <!-- TIER 1: 6 CONTENT & CONVERSION KPI CARDS -->
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(275px,1fr));gap:10px;">
            <div class="brand-voice-card" onclick="toggleAnalyticsKpiBreakdown('views')" style="padding:13px 15px;gap:8px;cursor:pointer;${expKey === 'views' ? 'border-color:#10b981;background:rgba(16,185,129,0.07);' : ''}">
              <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                <div>
                  <div style="font-size:12px;color:#94a3b8;font-weight:600;">Lượt xem (${modeBadgeLbl}) <span style="color:#34d399;font-size:11px;">${expKey === 'views' ? '▴' : '▾'}</span></div>
                  <div style="display:flex;align-items:baseline;gap:8px;margin-top:3px;">
                    <span style="font-size:24px;font-weight:700;color:#f8fafc;">${_fmtMetricNum(curViews)}</span>
                    ${_renderPctBadge(curViews, prevViews)}
                  </div>
                </div>
                ${_renderMiniAreaSparkSvg(curSeries.map(x => x.views), '#10b981', 'vws')}
              </div>
              <div style="display:flex;justify-content:space-between;font-size:11.2px;color:#94a3b8;padding-top:6px;border-top:1px solid rgba(255,255,255,0.06);gap:6px;flex-wrap:wrap;">
                <span>🌱 Tự nhiên: <strong style="color:#34d399;">${_fmtMetricNum(curOrgViews)} (${orgSharePct}%)</strong> · 📢 Ads: <strong style="color:#c084fc;">${_fmtMetricNum(curPaidViews)}</strong></span>
                <span data-tip="Tỷ lệ tiếp cận người lạ chưa từng follow Page (ăn đề xuất)">🎯 Người lạ: <strong style="color:#e2e8f0;">${discoveryPct}%</strong></span>
              </div>
            </div>

            <div class="brand-voice-card" onclick="toggleAnalyticsKpiBreakdown('video')" style="padding:13px 15px;gap:8px;cursor:pointer;${expKey === 'video' ? 'border-color:#38bdf8;background:rgba(56,189,248,0.07);' : ''}">
              <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                <div>
                  <div style="font-size:12px;color:#94a3b8;font-weight:600;">Chất lượng Video &amp; Reels (≥3 giây) <span style="color:#38bdf8;font-size:11px;">${expKey === 'video' ? '▴' : '▾'}</span></div>
                  <div style="display:flex;align-items:baseline;gap:8px;margin-top:3px;">
                    <span style="font-size:24px;font-weight:700;color:#f8fafc;">${_fmtMetricNum(curVideo3s)}</span>
                    ${_renderPctBadge(curVideo3s, prevVideo3s)}
                  </div>
                </div>
                ${_renderMiniAreaSparkSvg(curSeries.map(x => x.video_views), '#38bdf8', 'vv3')}
              </div>
              <div style="display:flex;justify-content:space-between;font-size:11.2px;color:#94a3b8;padding-top:6px;border-top:1px solid rgba(255,255,255,0.06);gap:6px;flex-wrap:wrap;">
                <span data-tip="Hook 3s tính chuẩn riêng trên các bài Video/Reels (không bị loãng bởi bài ảnh)">🎣 Hook 3s: <strong style="color:#38bdf8;">${trueVideoHookPct}</strong> · ⏱ TB: <strong style="color:#e2e8f0;">${avgWatchSec}</strong></span>
                <span data-tip="Số lượt người xem giữ chân sâu trên 30 giây (hoặc hết clip)">🔥 ≥30s: <strong style="color:#93c5fd;">${_fmtMetricNum(curVideo30s)} (${hold30sPct})</strong></span>
              </div>
            </div>

            <div class="brand-voice-card" onclick="toggleAnalyticsKpiBreakdown('engagement')" style="padding:13px 15px;gap:8px;cursor:pointer;${expKey === 'engagement' ? 'border-color:#10b981;background:rgba(16,185,129,0.07);' : ''}">
              <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                <div>
                  <div style="font-size:12px;color:#94a3b8;font-weight:600;">Tương tác &amp; Sức hút Copywriting <span style="color:#34d399;font-size:11px;">${expKey === 'engagement' ? '▴' : '▾'}</span></div>
                  <div style="display:flex;align-items:baseline;gap:8px;margin-top:3px;">
                    <span style="font-size:24px;font-weight:700;color:#f8fafc;">${_fmtMetricNum(curEng)}</span>
                    ${_renderPctBadge(curEng, prevEng)}
                  </div>
                </div>
                ${_renderMiniAreaSparkSvg(curSeries.map(x => x.engagement), '#10b981', 'eng')}
              </div>
              <div style="display:flex;justify-content:space-between;font-size:11.2px;color:#94a3b8;padding-top:6px;border-top:1px solid rgba(255,255,255,0.06);gap:6px;flex-wrap:wrap;">
                <span>Tỷ lệ: <strong style="color:#34d399;">${engPer1k}</strong> / 1K xem</span>
                <span data-tip="Số lượt khách bấm 'Xem thêm' để đọc hết caption hoặc bấm phóng to ảnh">📖 Đọc tiếp/ảnh: <strong style="color:#e2e8f0;">${_fmtMetricNum(curOtherClicks)}</strong> · <strong style="color:#cbd5e1;">${curPostsCnt} bài</strong></span>
              </div>
            </div>

            <div class="brand-voice-card" onclick="toggleAnalyticsKpiBreakdown('traffic')" style="padding:13px 15px;gap:8px;cursor:pointer;${expKey === 'traffic' ? 'border-color:#f59e0b;background:rgba(245,158,11,0.07);' : ''}">
              <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                <div>
                  <div style="font-size:12px;color:#94a3b8;font-weight:600;">Kéo Traffic: Ghé Trang &amp; Click <span style="color:#fbbf24;font-size:11px;">${expKey === 'traffic' ? '▴' : '▾'}</span></div>
                  <div style="display:flex;align-items:baseline;gap:8px;margin-top:3px;">
                    <span style="font-size:24px;font-weight:700;color:#f8fafc;">${_fmtMetricNum(curTraffic)}</span>
                    ${_renderPctBadge(curTraffic, prevTraffic)}
                  </div>
                </div>
                ${_renderMiniAreaSparkSvg(curSeries.map(x => x.page_visits + x.post_clicks), '#f59e0b', 'trf')}
              </div>
              <div style="display:flex;justify-content:space-between;font-size:11.2px;color:#94a3b8;padding-top:6px;border-top:1px solid rgba(255,255,255,0.06);gap:6px;flex-wrap:wrap;">
                <span>🏠 Ghé Page: <strong style="color:#cbd5e1;">${_fmtMetricNum(curVisits)}</strong></span>
                <span>👆 Click bài: <strong style="color:#fbbf24;">${_fmtMetricNum(curClicks)}</strong>${curLinkClicks > 0 ? ` (<strong style="color:#fde68a;">${curLinkClicks} link</strong>)` : ''}</span>
              </div>
            </div>

            <div class="brand-voice-card" onclick="toggleAnalyticsKpiBreakdown('inbox')" style="padding:13px 15px;gap:8px;cursor:pointer;${expKey === 'inbox' ? 'border-color:#06b6d4;background:rgba(6,182,212,0.07);' : ''}">
              <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                <div>
                  <div style="font-size:12px;color:#94a3b8;font-weight:600;">Chuyển đổi Tin nhắn &amp; Bình luận <span style="color:#22d3ee;font-size:11px;">${expKey === 'inbox' ? '▴' : '▾'}</span></div>
                  <div style="display:flex;align-items:baseline;gap:8px;margin-top:3px;">
                    <span style="font-size:24px;font-weight:700;color:#f8fafc;">${_fmtMetricNum(curInbox)}</span>
                    ${_renderPctBadge(curInbox, prevInbox)}
                  </div>
                </div>
                ${_renderMiniAreaSparkSvg(curSeries.map(x => x.inbox_threads), '#06b6d4', 'inb')}
              </div>
              <div style="display:flex;justify-content:space-between;font-size:11.2px;color:#94a3b8;padding-top:6px;border-top:1px solid rgba(255,255,255,0.06);gap:6px;flex-wrap:wrap;">
                <span data-tip="Số khách hàng bắt đầu cuộc trò chuyện mới lần đầu theo Meta Insights">💬 Khách nhắn mới: <strong style="color:#22d3ee;">${_fmtMetricNum(curNewConv)}</strong></span>
                <span>💭 Cmt bài: <strong style="color:#e2e8f0;">${_fmtMetricNum(totalPostComments)}</strong>${thPending ? ` · Threads chờ: <strong style="color:#fbbf24;">${thPending}</strong>` : ''}</span>
              </div>
            </div>

            <div class="brand-voice-card" onclick="toggleAnalyticsKpiBreakdown('followers')" style="padding:13px 15px;gap:8px;cursor:pointer;${expKey === 'followers' ? 'border-color:#3b82f6;background:rgba(59,130,246,0.07);' : ''}">
              <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                <div>
                  <div style="font-size:12px;color:#94a3b8;font-weight:600;">Tăng trưởng Người theo dõi thực <span style="color:#60a5fa;font-size:11px;">${expKey === 'followers' ? '▴' : '▾'}</span></div>
                  <div style="display:flex;align-items:baseline;gap:8px;margin-top:3px;">
                    <span style="font-size:24px;font-weight:700;color:#f8fafc;">${_fmtMetricNum(totalFollowers)}</span>
                    ${_renderDeltaBadge(curFolNet)}
                  </div>
                </div>
                ${_renderMiniAreaSparkSvg(curSeries.map(x => x.followers), '#3b82f6', 'flw')}
              </div>
              <div style="display:flex;justify-content:space-between;font-size:11.2px;color:#94a3b8;padding-top:6px;border-top:1px solid rgba(255,255,255,0.06);">
                <span>Theo dõi mới: <strong style="color:#34d399;">+${_fmtMetricNum(curFolNew)}</strong></span>
                <span>Bỏ theo dõi: <strong style="color:#f87171;">-${_fmtMetricNum(curFolUn)}</strong></span>
              </div>
            </div>
          </div>

          ${kpiBreakdownHtml}

          <!-- TIER 2A: TOP PRIMARY CHARTS (ORGANIC VS PAID AREA + DONUT SHARE) -->
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:12px;">
            <div class="brand-voice-card" style="padding:14px 16px;gap:8px;">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                <strong style="font-size:13.5px;color:var(--text);">Tách Lượt xem Tự nhiên (Organic) vs Quảng cáo (Ads)</strong>
                <div style="display:flex;gap:10px;font-size:11.5px;flex-wrap:wrap;">
                  <span style="color:#10b981;">● Tự nhiên (Organic)</span>
                  <span style="color:#a855f7;">● Quảng cáo (Ads)</span>
                  <span style="color:#38bdf8;">● Video ≥3s</span>
                </div>
              </div>
              ${_buildMetaAreaChartSvg(curSeries, [
                { key: 'organic_views', label: 'Organic', color: '#10b981' },
                { key: 'paid_views', label: 'Paid Ads', color: '#a855f7' },
                { key: 'video_views', label: 'Video 3s', color: '#38bdf8' },
              ], 'an_area_views')}
            </div>

            <div class="brand-voice-card" style="padding:14px 16px;gap:8px;">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                <strong style="font-size:13.5px;color:var(--text);">Cơ cấu Tỷ trọng đóng góp</strong>
                <div class="mp-seg">
                  <button type="button" class="mp-seg-btn ${donutMode === 'page' ? 'active' : ''}" onclick="PERF_DIGEST_FILTER.donut_mode='page';renderShopMetricsView()">Theo Page</button>
                  <button type="button" class="mp-seg-btn ${donutMode === 'source' ? 'active' : ''}" onclick="PERF_DIGEST_FILTER.donut_mode='source';renderShopMetricsView()">Organic/Ads</button>
                  <button type="button" class="mp-seg-btn ${donutMode === 'format' ? 'active' : ''}" onclick="PERF_DIGEST_FILTER.donut_mode='format';renderShopMetricsView()">Định dạng</button>
                  <button type="button" class="mp-seg-btn ${donutMode === 'pillar' ? 'active' : ''}" onclick="PERF_DIGEST_FILTER.donut_mode='pillar';renderShopMetricsView()">Tuyến bài</button>
                </div>
              </div>
              ${_buildDonutChartHtml(donutSlices, donutCenterTop, donutCenterSub, donutClickFn)}
            </div>
          </div>

          <!-- TIER 2.5 (RIGHT BELOW FIRST CHART ROW): REAL AI PLATFORM-SEPARATED STRATEGY & VOICE SYNTHESIS -->
          <div id="aiPlatformStrategyMount"></div>

          <!-- TIER 2B: CONVERSION & FOLLOWER DELTA CHARTS -->
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:12px;">
            <div class="brand-voice-card" style="padding:14px 16px;gap:8px;">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                <strong style="font-size:13.5px;color:var(--text);">Chuyển đổi Khách hàng theo ngày</strong>
                <div style="display:flex;gap:10px;font-size:11.5px;flex-wrap:wrap;">
                  <span style="color:#10b981;">■ Tương tác</span>
                  <span style="color:#f59e0b;">■ Click bài</span>
                  <span style="color:#3b82f6;">■ Ghé Trang</span>
                  <span style="color:#22d3ee;">■ Khách nhắn mới</span>
                </div>
              </div>
              ${_buildStackedBarChartSvg(curSeries, [
                { key: 'engagement', label: 'Tương tác', color: '#10b981' },
                { key: 'post_clicks', label: 'Click bài', color: '#f59e0b' },
                { key: 'page_visits', label: 'Ghé Trang', color: '#3b82f6' },
                { key: 'new_conversations', label: 'Khách nhắn mới', color: '#22d3ee' },
              ])}
            </div>

            <div class="brand-voice-card" style="padding:14px 16px;gap:8px;">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                <strong style="font-size:13.5px;color:var(--text);">Biến động Theo dõi thực (+Mới / -Bỏ)</strong>
                <div style="display:flex;gap:10px;font-size:11.5px;">
                  <span style="color:#10b981;">■ Theo dõi mới</span>
                  <span style="color:#f43f5e;">■ Bỏ theo dõi</span>
                  <span style="color:#e2e8f0;">┄ Thực tăng</span>
                </div>
              </div>
              ${_buildDivergingFollowChartSvg(curSeries)}
            </div>
          </div>

          <!-- TIER 3: CONTENT SCORECARD TABLE (ALWAYS VISIBLE — HOOK 3S, AVG WATCH TIME, REPLAYS, READ-MORE CLICKS, WINNERS VS FLOPS) -->
          <div class="brand-voice-card" style="padding:14px 16px;gap:10px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
              <div>
                <strong style="font-size:14px;color:#f8fafc;">Bảng Điểm Hiệu Suất Bài Viết &amp; Reels (${filteredScorecardPosts.length} bài)</strong>
                <div style="font-size:11.5px;color:#94a3b8;margin-top:2px;">Đo trực tiếp chất lượng Hook 3 giây đầu, thời lượng giữ chân TB, lượt xem lại (Replay), click đọc tiếp caption và chấm điểm so với mặt bằng riêng của từng Fanpage.</div>
              </div>
              <div style="display:flex;gap:5px;flex-wrap:wrap;">
                <button type="button" class="fb-filter-chip ${postFilter === 'all' ? 'active' : ''}" onclick="PERF_DIGEST_FILTER.post_filter='all';renderShopMetricsView()">Tất cả <span class="cnt">${unifiedPosts.length}</span></button>
                <button type="button" class="fb-filter-chip ${postFilter === 'winners' ? 'active' : ''}" onclick="PERF_DIGEST_FILTER.post_filter='winners';renderShopMetricsView()">🔥 Ăn đề xuất <span class="cnt">${winnersCnt}</span></button>
                <button type="button" class="fb-filter-chip danger ${postFilter === 'flops' ? 'active' : ''}" onclick="PERF_DIGEST_FILTER.post_filter='flops';renderShopMetricsView()">⚠️ Bài Flop <span class="cnt">${flopsCnt}</span></button>
                <button type="button" class="fb-filter-chip ${postFilter === 'video' ? 'active' : ''}" onclick="PERF_DIGEST_FILTER.post_filter='video';renderShopMetricsView()">🎬 Video/Reels <span class="cnt">${videoCnt}</span></button>
                <button type="button" class="fb-filter-chip ${postFilter === 'photo' ? 'active' : ''}" onclick="PERF_DIGEST_FILTER.post_filter='photo';renderShopMetricsView()">🖼 Bài Ảnh <span class="cnt">${photoCnt}</span></button>
              </div>
            </div>
            <div class="notion-table-wrap" style="overflow-x:auto;">
              <table class="notion-table" style="margin:0;">
                <thead>
                  <tr>
                    <th>Bài viết / Hook mở đầu &amp; Fanpage</th>
                    <th>Định dạng</th>
                    <th style="text-align:right;">Lượt xem</th>
                    <th style="text-align:right;">Giữ chân Video (Hook 3s · Xem TB · Replay)</th>
                    <th style="text-align:right;">Đọc tiếp &amp; Click</th>
                    <th style="text-align:right;">Tương tác</th>
                    <th style="text-align:right;">Đánh giá so TB Page</th>
                  </tr>
                </thead>
                <tbody>${scorecardRowsHtml}</tbody>
              </table>
            </div>
          </div>

          <!-- TIER 4: HIERARCHICAL TREE DRILL-DOWN (PLATFORM -> PAGE -> LIVE POSTS) -->
          <div style="display:flex;flex-direction:column;gap:8px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:2px 2px;flex-wrap:wrap;">
              <div>
                <strong style="font-size:14px;color:var(--text);">Sơ đồ cây Chỉ số từng Nền tảng &amp; Page (${esc(scopeLabel)})</strong>
                <span style="font-size:11.5px;color:#94a3b8;margin-left:8px;">Bấm vào nhánh Nền tảng hoặc từng dòng Page để mở / thu gọn</span>
              </div>
              <div style="display:flex;gap:6px;">
                <button type="button" class="btn-notion" style="padding:3px 9px;font-size:11.5px;" onclick="toggleAllAnalyticsTree(${anyTreeOpen ? 'false' : 'true'})">${anyTreeOpen ? 'Thu gọn hết cây ▴' : 'Mở hết cây ▾'}</button>
              </div>
            </div>
            ${treeHtml || `<div class="brand-voice-card" style="padding:24px;text-align:center;color:var(--text-muted);">Chưa có kênh nào trong phạm vi này.</div>`}
          </div>

          <div id="perfDigestMount"></div>
        </div>
      `;
      refreshIcons();
      _loadAndPaintAiStrategyBlock();
      loadPerfDigestPanel(isAllProjects ? 'all' : (shop ? shop.id : 'all'));
    }

    window.setPerfDigestFilter = (profileId, key, val) => {
      PERF_DIGEST_FILTER[key] = key === 'days' ? Number(val || 14) : String(val || '');
      if (key === 'platform') PERF_DIGEST_FILTER.channel_id = '';
      renderShopMetricsView();
    };

    window.copyGeminiDigestPrompt = (profileId, platform, channelName) => {
      const pidArg = (profileId && profileId !== 'all') ? `"${profileId}"` : '"all"';
      const pl = platform || PERF_DIGEST_FILTER.ai_plat || 'fb';
      const scope = channelName ? `kênh ${channelName} (${pl.toUpperCase()})` : `nền tảng ${pl.toUpperCase()} (${profileId && profileId !== 'all' ? 'dự án ' + profileId : 'toàn hệ thống'})`;
      const txt = `Đọc hub_daily_performance_summary(profile_id=${pidArg === '"all"' ? '""' : pidArg}, days=${PERF_DIGEST_FILTER.days}) cho riêng ${scope}. Phân tích đúng đặc thù thuật toán của ${pl.toUpperCase()} (không trộn lẫn Facebook với Threads/TikTok, không đoán mò số liệu), rồi ghi bản đúc kết chiến lược + 3 câu Hook mới lên Hub bằng hub_submit_ai_platform_strategy(profile_id=${pidArg}, platform="${pl}", days=${PERF_DIGEST_FILTER.days}, append_to_skill=True, ...).`;
      navigator.clipboard?.writeText(txt);
      showToast(`Đã copy lệnh cho Anti đúc kết riêng nền tảng ${pl.toUpperCase()}!`, 'success');
    };

    window.viewSkillVersionsModal = async (skillId, skillName) => {
      try {
        const res = await req(`/api/skills/${encodeURIComponent(skillId)}/versions`);
        const vers = res.versions || [];
        if (!vers.length) return showToast(`Skill "${skillName}" chưa có lịch sử chỉnh sửa nào.`, 'info');
        const rowsHtml = vers.slice(0, 8).map(v => `
          <div style="padding:8px 10px;border:1px solid var(--border);border-radius:8px;margin-bottom:8px;display:flex;justify-content:space-between;align-items:center;gap:10px;">
            <div style="min-width:0;">
              <div style="font-size:12px;font-weight:600;">${esc(v.change_note || 'Cập nhật Skill')} · <span style="color:var(--text-dim);">${esc(v.updated_by || 'ai')}</span></div>
              <div style="font-size:11px;color:var(--text-dim);">${esc(v.created_at || '')}</div>
            </div>
            <button type="button" class="btn-notion" style="padding:4px 10px;font-size:11.5px;flex-shrink:0;" onclick="rollbackSkillVer('${esc(skillId)}','${esc(v.id)}')">↩ Khôi phục</button>
          </div>
        `).join('');
        const box = document.createElement('div');
        box.id = 'skillVerOverlay';
        box.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,0.65);z-index:9999;display:flex;align-items:center;justify-content:center;padding:16px;';
        box.innerHTML = `<div style="background:var(--bg-card,#18191e);border:1px solid var(--border);border-radius:12px;max-width:560px;width:100%;max-height:80vh;overflow:auto;padding:18px;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
            <strong style="font-size:14px;">📜 Lịch sử Skill: ${esc(skillName)}</strong>
            <button type="button" class="btn-notion" onclick="document.getElementById('skillVerOverlay')?.remove()">Đóng</button>
          </div>
          ${rowsHtml}
        </div>`;
        document.body.appendChild(box);
      } catch (e) { showToast(e.message, 'error'); }
    };

    window.rollbackSkillVer = async (skillId, versionId) => {
      if (!confirm('Khôi phục Skill về phiên bản này?')) return;
      try {
        await req(`/api/skills/${encodeURIComponent(skillId)}/rollback`, {
          method: 'POST',
          body: JSON.stringify({ version_id: versionId }),
        });
        document.getElementById('skillVerOverlay')?.remove();
        showToast('Đã khôi phục Skill về phiên bản cũ!', 'success');
        loadPerfDigestPanel(CURRENT_PAGE);
      } catch (e) { showToast(e.message, 'error'); }
    };

    async function loadPerfDigestPanel(profileId) {
      const mount = $('perfDigestMount');
      if (!mount) return;
      const isAll = (!profileId || profileId === 'all');
      const shop = isAll ? null : (STATE.profiles || []).find(x => x.id === profileId);
      const allChs = isAll
        ? (STATE.profiles || []).flatMap(pr => (pr.channels || []).filter(c => c.active !== false))
        : ((shop && shop.channels) || []).filter(c => c.active !== false);
      const qs = new URLSearchParams({
        ...(isAll ? {} : { profile_id: profileId }),
        days: String(PERF_DIGEST_FILTER.days || 14),
        ...(PERF_DIGEST_FILTER.platform ? { platform: PERF_DIGEST_FILTER.platform } : {}),
        ...(PERF_DIGEST_FILTER.channel_id ? { channel_id: PERF_DIGEST_FILTER.channel_id } : {}),
      });
      try {
        const data = await req(`/api/performance-summary?${qs.toString()}`);
        const flopPosts = (data.flop_posts || []).slice(0, 6);
        const questions = (data.top_customer_questions || (data.customer_comments_summary || {}).sample_questions || []).slice(0, 10);
        const topics = (data.top_question_topics || (data.customer_comments_summary || {}).top_question_topics || []).slice(0, 5);
        const skills = (data.skills_detail || data.active_skills || []).slice(0, 6);
        const selCh = allChs.find(c => c.id === PERF_DIGEST_FILTER.channel_id);
        const scopeTxt = selCh ? selCh.name : (PERF_DIGEST_FILTER.platform ? PERF_DIGEST_FILTER.platform.toUpperCase() : (isAll ? 'Toàn Hệ thống' : (shop ? shop.name : 'Toàn Dự án')));
        const totalItems = questions.length + flopPosts.length;

        const renderFlopRow = p => {
          const warns = (p.audit_warnings || []).map(w => `<div style="font-size:11px;color:#fbbf24;margin-top:2px;">⚠ ${esc(w)}</div>`).join('');
          return `
            <div onclick="openSidePeek('${esc(p.id)}')" style="padding:9px 11px;border:1px solid rgba(248,113,113,0.28);border-radius:8px;cursor:pointer;background:rgba(248,113,113,0.04);display:flex;justify-content:space-between;align-items:flex-start;gap:10px;">
              <div style="min-width:0;flex:1;">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <span class="pill ${esc(p.platform || '')}" style="font-size:10px;">${esc((p.platform || '').toUpperCase())}</span>
                  <strong style="font-size:12.5px;">${esc(p.ref_code || '')} ${esc(p.title || p.hook_first_line || '')}</strong>
                </div>
                <div style="font-size:11.5px;color:var(--text-dim);margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(p.hook_first_line || '')}</div>
                ${warns}
              </div>
              <div style="text-align:right;flex-shrink:0;font-size:11.5px;font-variant-numeric:tabular-nums;">
                <div style="font-weight:700;color:#f87171;">Điểm: ${Number(p.performance_score || 0)}</div>
                <div style="color:var(--text-dim);">${_fmtMetricNum(Number(p.views || 0))} xem · ${Number(p.replies || p.comments_count || 0)} cmt</div>
              </div>
            </div>
          `;
        };

        const createPidForQ = shop ? shop.id : (((STATE.profiles || [])[0] || {}).id || '');
        const topicsHtml = topics.length
          ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
               ${topics.map(t => `<span class="pill" style="font-size:11px;background:rgba(56,189,248,0.14);color:#bae6fd;border:1px solid rgba(56,189,248,0.28);">🔥 ${esc(t.topic)}: <b>${t.count}</b> lượt hỏi</span>`).join('')}
             </div>`
          : '';

        const questionsHtml = questions.length
          ? `<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(295px,1fr));gap:8px;">
               ${questions.map(q => {
                 const qTxt = q.text || q.comment_text || '';
                 const qAuth = q.author || q.author_handle || 'Khách hàng';
                 const qPid = q.profile_id || createPidForQ;
                 return `
                   <div style="padding:9px 11px;border-radius:8px;border:1px solid rgba(96,165,250,0.22);background:rgba(30,41,59,0.45);display:flex;flex-direction:column;gap:5px;">
                     <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;font-size:11px;">
                       <span style="color:#93c5fd;font-weight:700;">${esc(qAuth)} · <span style="color:#94a3b8;font-weight:500;">${esc(q.channel_name || (q.platform || '').toUpperCase())}</span></span>
                       ${qPid ? `<button type="button" class="fb-card-btn" style="padding:1px 7px;font-size:10px;color:#34d399;border-color:rgba(16,185,129,0.35);" onclick="createNewPostForShop('${esc(qPid)}','${esc(q.platform || 'fb')}','${esc(q.channel_id || '')}')">+ Lên bài giải đáp</button>` : ''}
                     </div>
                     <div style="font-size:12px;color:#e2e8f0;line-height:1.42;">“${esc(qTxt.slice(0, 145))}${qTxt.length > 145 ? '…' : ''}”</div>
                   </div>
                 `;
               }).join('')}
             </div>`
          : `<div style="font-size:12px;color:var(--text-dim);">Chưa ghi nhận câu hỏi khách hàng mới trong ${PERF_DIGEST_FILTER.days || 14} ngày qua.</div>`;

        const skillsHtml = skills.length
          ? `<div style="display:flex;gap:6px;flex-wrap:wrap;">
               ${skills.map(s => {
                 const sid = s.id || s.skill_id || '';
                 return `<span class="pill" style="font-size:11px;cursor:pointer;background:rgba(168,85,247,0.12);color:#e9d5ff;border:1px solid rgba(168,85,247,0.28);" onclick="viewSkillVersionsModal('${esc(sid)}','${esc(s.name || sid)}')" data-tip="Bấm xem lịch sử bài học AI của Skill này">🧠 ${esc(s.name || sid)}${s.has_daily_learnings ? ' · Đã nạp bài học ✓' : ''}</span>`;
               }).join('')}
             </div>`
          : '';

        mount.innerHTML = `
          <div class="brand-voice-card" style="padding:14px 16px;gap:12px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
              <div>
                <strong style="font-size:13.8px;color:#f8fafc;">💬 Insight Nỗi Đau Khách Hàng Thật &amp; Kho Skill Giọng Văn (${esc(scopeTxt)})</strong>
                <div style="font-size:11.5px;color:#94a3b8;margin-top:2px;">Đã tự lọc bỏ comment của chính tiệm — dùng trực tiếp câu hỏi thật của khách để chuyển thành ý tưởng bài viết mới (${totalItems} mục).</div>
              </div>
            </div>
            <div>
              <div style="font-size:12px;font-weight:700;color:#60a5fa;margin-bottom:6px;">Chủ đề &amp; Câu hỏi khách hàng hỏi nhiều nhất (${questions.length} câu hỏi mẫu)</div>
              ${topicsHtml}
              ${questionsHtml}
            </div>
            ${flopPosts.length ? `
              <div>
                <div style="font-size:12px;font-weight:700;color:#f87171;margin-bottom:6px;">Bài nội bộ trên Hub cần sửa Hook / Cảnh báo vi phạm (${flopPosts.length})</div>
                <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:8px;">${flopPosts.map(renderFlopRow).join('')}</div>
              </div>
            ` : ''}
            ${skillsHtml ? `
              <div style="padding-top:8px;border-top:1px solid rgba(255,255,255,0.06);display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                <span style="font-size:11.5px;font-weight:600;color:#c084fc;">Công thức &amp; Skill giọng văn đang áp dụng cho phạm vi này:</span>
                ${skillsHtml}
              </div>
            ` : ''}
          </div>
        `;
      } catch (e) {
        mount.innerHTML = `<div class="brand-voice-card" style="padding:12px 14px;color:#f87171;font-size:12px;">Không tải được dữ liệu Insight &amp; Câu hỏi khách hàng: ${esc(e.message)}</div>`;
      }
    }

    window.triggerChromeMetricsScrape = async pid => {
      try {
        const res = await req('/api/metrics/trigger-scrape', {
          method: 'POST',
          body: JSON.stringify({ profile_id: pid, open_background: true }),
        });
        toast(res.note || '🔄 Đã gửi lệnh quét chỉ số xuống Chrome!');
        if (res.queued_count > 0) {
          setTimeout(() => loadData(), 4500);
        }
      } catch (e) { toast(e.message); }
    };

    window.openManualMetricsModal = (pid, preselectChannelId = '') => {
      const shop = (STATE.profiles || []).find(x => x.id === pid);
      if (!shop) return;
      const channels = (shop.channels || []).filter(c => c.active !== false);
      if (!channels.length) return toast('Dự án chưa có kênh nào để nhập chỉ số.');
      const curMetrics = (STATE.channel_metrics && Array.isArray(STATE.channel_metrics.channels))
        ? STATE.channel_metrics.channels.filter(c => c.profile_id === pid)
        : [];
      const targetCh = channels.find(c => c.id === preselectChannelId) || channels[0];
      const existingM = curMetrics.find(m => m.channel_id === targetCh.id) || {};
      const today = getLocalDateStr();

      openQuickModal(`📈 Cập Nhật Chỉ Số Page — ${shop.name}`, `
        <div style="display:flex;flex-direction:column;gap:10px;">
          <div>
            <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Chọn Page / Kênh:</label>
            <select id="qmMetricChannelId" class="filter-select" style="width:100%;" onchange="onManualMetricChannelChange('${esc(pid)}', this.value)">
              ${channels.map(c => `<option value="${esc(c.id)}" ${c.id === targetCh.id ? 'selected' : ''}>[${c.platform.toUpperCase()}] ${esc(c.name)}</option>`).join('')}
            </select>
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <div>
              <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Ngày chốt số:</label>
              <input id="qmMetricDate" type="date" class="brand-input" style="width:100%;" value="${today}">
            </div>
            <div>
              <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Followers hiện tại:</label>
              <input id="qmMetricFollowers" type="number" min="0" class="brand-input" style="width:100%;" value="${Number(existingM.followers || 0)}">
            </div>
            <div>
              <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Views / Tiếp cận:</label>
              <input id="qmMetricViews" type="number" min="0" class="brand-input" style="width:100%;" value="${Number(existingM.views || 0)}">
            </div>
            <div>
              <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Lượt thích (Likes):</label>
              <input id="qmMetricLikes" type="number" min="0" class="brand-input" style="width:100%;" value="${Number(existingM.likes || 0)}">
            </div>
          </div>
          <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:6px;">
            <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
            <button class="btn-notion primary" onclick="submitManualMetricsModal('${esc(pid)}')">Lưu chỉ số ngày</button>
          </div>
        </div>
      `);
    };

    window.onManualMetricChannelChange = (pid, chId) => {
      const curMetrics = (STATE.channel_metrics && Array.isArray(STATE.channel_metrics.channels))
        ? STATE.channel_metrics.channels.filter(c => c.profile_id === pid)
        : [];
      const m = curMetrics.find(x => x.channel_id === chId) || {};
      if ($('qmMetricFollowers')) $('qmMetricFollowers').value = Number(m.followers || 0);
      if ($('qmMetricViews')) $('qmMetricViews').value = Number(m.views || 0);
      if ($('qmMetricLikes')) $('qmMetricLikes').value = Number(m.likes || 0);
    };

    window.submitManualMetricsModal = async pid => {
      const chId = $('qmMetricChannelId')?.value || '';
      const snapDate = $('qmMetricDate')?.value || getLocalDateStr();
      const followers = Number($('qmMetricFollowers')?.value || 0);
      const views = Number($('qmMetricViews')?.value || 0);
      const likes = Number($('qmMetricLikes')?.value || 0);
      try {
        await req('/api/metrics/record', {
          method: 'POST',
          body: JSON.stringify({
            profile_id: pid,
            snapshot_date: snapDate,
            items: [{ channel_id: chId, followers, views, likes }],
          }),
        });
        closeQuickModal();
        toast('✅ Đã ghi nhận chỉ số Page!');
        await loadData();
      } catch (e) { toast(e.message); }
    };

    window.openSpawnClusterModal = pid => {
      const shop = (STATE.profiles || []).find(x => x.id === pid);
      if (!shop) return;
      const activeChs = (shop.channels || []).filter(c => c.active !== false);
      const today = getLocalDateStr();
      openQuickModal(`🧬 Sinh Chùm Chủ Đề Đa Kênh — ${shop.name}`, `
        <div style="display:flex;flex-direction:column;gap:10px;">
          <div style="font-size:12px;color:var(--text-muted);line-height:1.5;">
            Nhập <b>1 chủ đề hạt giống</b>. Hệ thống sẽ tạo sẵn khung bài cho <b>${activeChs.length || 1} Page/Kênh</b> của dự án chung 1 mã chùm (vd: <code>#${esc(shop.code_prefix || 'KH')}-C01</code>), gắn đúng vai diễn từng Page và cấu trúc native (Threads nhiều tầng, FB First Comment, TikTok tách kịch bản) để Anti viết đồng loạt không trùng văn!
          </div>
          <div>
            <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Chủ đề hạt giống (Topic Seed):</label>
            <input id="qmClusterTopic" class="brand-input" style="width:100%;" placeholder="VD: 3 sai lầm phục hồi da sau peel khiến da kích ứng đỏ rát...">
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <div>
              <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Ngày lên lịch:</label>
              <input id="qmClusterDate" type="date" class="brand-input" style="width:100%;" value="${today}">
            </div>
            <div>
              <label style="font-size:11.5px;color:var(--text-muted);display:block;margin-bottom:4px;">Tuyến bài (Pillar):</label>
              <select id="qmClusterPillar" class="filter-select" style="width:100%;">
                <option value="knowledge">Chuyên môn &amp; Kiến thức</option>
                <option value="before_after">Before &amp; After / Case thật</option>
                <option value="trend">Bắt trend / Thảo luận</option>
                <option value="promo">Ưu đãi / Chuyển đổi</option>
                <option value="lifestyle">Đời thường / Hậu trường</option>
              </select>
            </div>
          </div>
          <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:6px;">
            <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
            <button class="btn-notion primary" onclick="submitSpawnClusterModal('${esc(pid)}')">🧬 Tạo chùm &amp; Giao Anti viết</button>
          </div>
        </div>
      `);
    };

    window.submitSpawnClusterModal = async pid => {
      const topic = ($('qmClusterTopic')?.value || '').trim();
      if (!topic) return toast('Hãy nhập chủ đề hạt giống cho chùm bài!');
      const scheduled_date = $('qmClusterDate')?.value || getLocalDateStr();
      const pillar = $('qmClusterPillar')?.value || 'knowledge';
      try {
        const res = await req('/api/clusters/spawn', {
          method: 'POST',
          body: JSON.stringify({ profile_id: pid, topic, scheduled_date, pillar }),
        });
        closeQuickModal();
        if ($('filterGroupBy')) {
          $('filterGroupBy').value = 'cluster_id';
          FILTERS.groupBy = 'cluster_id';
        }
        toast(`🧬 Đã sinh chùm #${res.cluster_id} (${res.created_count} bài đa kênh)! Báo mã #${res.cluster_id} cho Anti để viết ngay.`);
        await loadData();
      } catch (e) { toast(e.message); }
    };

    window.approveTopicCluster = async (clusterId, profileId = '', ev = null) => {
      if (ev) ev.stopPropagation();
      if (!clusterId || clusterId === 'other') return;
      try {
        const res = await req('/api/posts/batch-approve', {
          method: 'POST',
          body: JSON.stringify({ cluster_id: clusterId, profile_id: profileId, only_review: false }),
        });
        toast(`✅ Đã duyệt đồng loạt ${res.approved_count} bài thuộc chùm #${clusterId}!`);
        await loadData();
      } catch (e) { toast(e.message); }
    };

    window.batchPushApprovedToChrome = async (pid, postIds = null, ev = null) => {
      if (ev) ev.stopPropagation();
      try {
        const res = await req('/api/anti/dispatch', {
          method: 'POST',
          body: JSON.stringify({
            mode: 'batch_push_chrome',
            profile_id: pid,
            post_ids: Array.isArray(postIds) && postIds.length ? postIds : undefined,
          }),
        });
        toast(res.note || `⚡ Đã đổ ${res.queued_count || 0} bài sang các Chrome Profile tương ứng!`);
        await loadData();
      } catch (e) { toast(e.message); }
    };

    // -----------------------------------------------------------------
    // MULTI-CHANNEL MANAGER & BRAND VOICE SUB-PAGE
    // -----------------------------------------------------------------
    function renderShopBrandVoiceView() {
      const shop = STATE.profiles.find(x => x.id === CURRENT_PAGE);
      if (!shop) return;
      const mount = $('dbViewMount');
      const channels = shop.channels || [];
      const bq = (BRAND_CHANNEL_SEARCH || '').trim().toLowerCase();
      const indexedChannels = channels
        .map((ch, idx) => ({ ch, idx }))
        .filter(({ ch }) => !bq || `${ch.platform} ${ch.name} ${ch.url || ''}`.toLowerCase().includes(bq));

      mount.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:18px;">
          <!-- 1. QUẢN LÝ CÁC KÊNH LOG CHUNG TRÊN PROFILE NÀY -->
          <div class="brand-voice-card">
            <div style="display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid var(--border);padding-bottom:12px;gap:10px;flex-wrap:wrap;">
              <div>
                <h2 style="font-size:17px;font-weight:700;margin:0 0 4px 0;">📺 Các Kênh Social Gắn Với Tiệm / Brand Này</h2>
                <span style="font-size:12.5px;color:var(--text-muted);">Lọc nhanh và xóa bớt các Page/nick không thuộc Tiệm này nếu trước đây bị quét nhầm.</span>
              </div>
              <div style="display:flex;align-items:center;gap:8px;">
                <input class="filter-select" style="width:180px;padding:4px 8px;font-size:11.5px;" placeholder="🔍 Lọc tên kênh..." value="${esc(BRAND_CHANNEL_SEARCH)}" oninput="BRAND_CHANNEL_SEARCH=this.value;renderShopBrandVoiceView()">
                ${bq && indexedChannels.length ? `<button class="btn-notion danger" style="padding:4px 9px;font-size:11px;" onclick="removeFilteredProfileChannels()">🧹 Xóa ${indexedChannels.length} kênh đang lọc</button>` : ''}
                <span class="pill" style="background:rgba(59,130,246,0.14);color:#93c5fd;">${indexedChannels.length}/${channels.length} kênh</span>
              </div>
            </div>

            <div style="display:flex;flex-direction:column;gap:8px;max-height:520px;overflow-y:auto;">
              ${indexedChannels.map(({ ch, idx }) => {
                const devs = STATE.devices || [];
                return `
                <div class="channel-mgr-row" style="flex-direction:column;align-items:stretch;gap:8px;padding:10px 12px;">
                  <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
                    <div style="display:flex;align-items:center;gap:10px;min-width:0;flex:1;">
                      <span class="pill ${ch.platform}">${ch.platform.toUpperCase()}</span>
                      <div style="min-width:0;flex:1;">
                        <div style="font-weight:600;font-size:13px;">${esc(ch.name)}</div>
                        <div style="font-size:11px;color:var(--text-dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(ch.url || '')}</div>
                      </div>
                    </div>
                    <div style="display:flex;gap:6px;flex-wrap:wrap;">
                      ${['fb', 'threads'].includes(ch.platform) ? `
                        <button class="btn-notion" style="padding:4px 8px;font-size:11px;color:${ch.has_token ? '#6ee7b7' : '#93c5fd'};border-color:${ch.has_token ? 'rgba(16,185,129,0.4)' : 'var(--border)'};" onclick="openChannelTokenModal('${esc(shop.id)}', '${esc(ch.id)}')">
                          🔑 ${ch.has_token ? 'Đã gắn Token API' : 'Gắn Token API'}
                        </button>
                      ` : ''}
                      ${ch.url ? `<a class="btn-notion" style="text-decoration:none;padding:4px 8px;font-size:11px;" href="${esc(ch.url)}" target="_blank">Mở link ↗</a>` : ''}
                      <button class="btn-notion danger" style="padding:4px 8px;font-size:11px;" onclick="removeProfileChannel(${idx})">Xóa</button>
                    </div>
                  </div>
                  <div style="display:grid;grid-template-columns:1.35fr 1fr;gap:8px;">
                    <input class="brand-input" style="font-size:12px;padding:5px 9px;" value="${esc(ch.persona || '')}" placeholder="🎭 Vai diễn / Giọng riêng Page này (vd: Dược sĩ phân tích chuyên sâu, Review khách thật...)" onchange="updateChannelRoutingField(${idx}, 'persona', this.value)">
                    <select class="filter-select" style="width:100%;font-size:12px;padding:5px 8px;" onchange="updateChannelRoutingField(${idx}, 'device_id', this.value)" title="Định tuyến Chrome Profile tự động khi bấm Đổ bài sang Chrome">
                      <option value="">💻 Chrome Profile: Tự động dò theo @handle / Page</option>
                      ${devs.map(d => `<option value="${esc(d.device_id)}" ${d.device_id === ch.device_id ? 'selected' : ''}>${d.is_online ? '🟢' : '⚪'} ${esc(getDeviceMachineName(d))} — ${esc(getDeviceProfileTitle(d))}</option>`).join('')}
                    </select>
                  </div>
                </div>
              `;}).join('') || '<div style="font-size:12px;color:var(--text-dim);padding:12px;text-align:center;">Không có kênh nào khớp.</div>'}
            </div>

            <div style="border-top:1px solid var(--border-subtle);padding-top:12px;display:grid;grid-template-columns:140px 1fr 1fr auto;gap:8px;align-items:center;">
              <select id="newChPlatform" class="filter-select" style="width:100%;">
                <option value="fb">Facebook</option>
                <option value="threads">Threads</option>
                <option value="tiktok">TikTok</option>
                <option value="ig">Instagram</option>
                <option value="web">Website</option>
              </select>
              <input id="newChName" class="brand-input" placeholder="Tên Page / @handle (vd: TikTok Mụn)">
              <input id="newChUrl" class="brand-input" placeholder="Link kênh (tùy chọn)">
              <button class="btn-notion primary" onclick="addProfileChannel()">
                <i data-lucide="plus"></i> Thêm kênh
              </button>
            </div>
          </div>

          <!-- 2. BRAND VOICE & CẤU HÌNH PROFILE -->
          <div class="brand-voice-card">
            <div style="display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid var(--border);padding-bottom:12px;">
              <div>
                <h2 style="font-size:17px;font-weight:700;margin:0 0 4px 0;">🎙️ Brand Voice & Cấu Hình Profile</h2>
                <span style="font-size:12.5px;color:var(--text-muted);">Quy tắc viết, tôn giọng và thông tin đồng bộ Eagle / Chrome.</span>
              </div>
              <button class="btn-notion primary" onclick="saveCurrentShopSettings()">
                <i data-lucide="save"></i> Lưu Cấu Hình
              </button>
            </div>

            <div class="brand-field-group">
              <label><i data-lucide="sparkles" style="color:#c084fc;"></i> Tôn giọng & Tính cách thương hiệu (Brand Persona):</label>
              <textarea id="editBrandVoice" class="notion-textarea-canvas" style="min-height:140px;" placeholder="Ví dụ: Giọng văn dịu dàng, chuyên gia da liễu...">${esc(shop.brand_voice || '')}</textarea>
            </div>

            <div class="brand-field-group">
              <label><i data-lucide="cpu" style="color:#34d399;"></i> Từ khóa để AI tự nhận diện kênh thuộc Dự án này (cách nhau dấu phẩy):</label>
              <input id="editRoutingKeywords" class="brand-input" value="${esc(shop.routing_keywords || '')}" placeholder="VD: khai hoan, derma, phan thiet — giúp AI tự chia Fanpage từ BM Tổng &amp; @threads quét loạt về đúng Dự án này">
            </div>

            <div style="display:grid;grid-template-columns:1fr 1fr;gap:14px;">
              <div class="brand-field-group">
                <label><i data-lucide="tag"></i> Thẻ Tag kho ảnh Eagle:</label>
                <input id="editEagleTag" class="brand-input" value="${esc(shop.eagle_tag || '')}" placeholder="khai_hoan">
              </div>
              <div class="brand-field-group">
                <label><i data-lucide="chrome"></i> Nhãn Chrome Profile gợi ý:</label>
                <input id="editChromeDir" class="brand-input" value="${esc(shop.chrome_profile_dir || '')}" placeholder="Default hoặc Profile 1">
              </div>
            </div>
          </div>
        </div>
      `;
      refreshIcons();
    }

    async function saveShopChannelsList(shop, updatedChannels, successMsg) {
      try {
        await req('/api/profiles', {
          method: 'POST',
          body: JSON.stringify({
            id: shop.id,
            name: shop.name,
            brand_voice: shop.brand_voice,
            eagle_tag: shop.eagle_tag,
            chrome_profile_dir: shop.chrome_profile_dir,
            routing_keywords: shop.routing_keywords || '',
            channels: updatedChannels,
          }),
        });
        toast(successMsg);
        await loadData();
      } catch (e) { toast(e.message); }
    }

    window.addProfileChannel = async () => {
      const shop = STATE.profiles.find(x => x.id === CURRENT_PAGE);
      if (!shop) return;
      const platform = $('newChPlatform').value;
      const name = ($('newChName').value || '').trim();
      const url = ($('newChUrl').value || '').trim();
      if (!name) return toast('Nhập tên Page hoặc @handle của kênh!');
      const updatedChannels = [...(shop.channels || []), { platform, name, url, active: true }];
      await saveShopChannelsList(shop, updatedChannels, `✅ Đã thêm kênh ${platform.toUpperCase()}: ${name}`);
    };

    window.removeProfileChannel = async idx => {
      const shop = STATE.profiles.find(x => x.id === CURRENT_PAGE);
      if (!shop || !confirm('Xóa kênh này khỏi Profile?')) return;
      const updatedChannels = (shop.channels || []).filter((_, i) => i !== idx);
      await saveShopChannelsList(shop, updatedChannels, 'Đã xóa kênh');
    };

    window.updateChannelRoutingField = async (idx, field, val) => {
      const shop = STATE.profiles.find(x => x.id === CURRENT_PAGE);
      if (!shop || !Array.isArray(shop.channels) || !shop.channels[idx]) return;
      const updatedChannels = shop.channels.map((c, i) => {
        if (i !== idx) return c;
        const next = { ...c, [field]: val };
        if (field === 'device_id') {
          const matchedDev = (STATE.devices || []).find(d => d.device_id === val);
          next.chrome_profile_dir = matchedDev ? (matchedDev.chrome_profile_dir || '') : '';
        }
        return next;
      });
      await saveShopChannelsList(shop, updatedChannels, field === 'persona' ? '🎭 Đã lưu Vai diễn riêng cho kênh!' : '💻 Đã gán Chrome Profile đích cho kênh!');
    };

    window.removeFilteredProfileChannels = async () => {
      const shop = STATE.profiles.find(x => x.id === CURRENT_PAGE);
      const bq = (BRAND_CHANNEL_SEARCH || '').trim().toLowerCase();
      if (!shop || !bq) return;
      const remaining = (shop.channels || []).filter(ch => !`${ch.platform} ${ch.name} ${ch.url || ''}`.toLowerCase().includes(bq));
      const removedCount = (shop.channels || []).length - remaining.length;
      if (!removedCount || !confirm(`Xóa sạch ${removedCount} kênh khớp "${BRAND_CHANNEL_SEARCH}"?`)) return;
      BRAND_CHANNEL_SEARCH = '';
      await saveShopChannelsList(shop, remaining, `🧹 Đã xóa ${removedCount} kênh khỏi ${shop.name}`);
    };

    window.saveCurrentShopSettings = async () => {
      const shop = STATE.profiles.find(x => x.id === CURRENT_PAGE);
      if (!shop) return;
      try {
        await req('/api/profiles', {
          method: 'POST',
          body: JSON.stringify({
            id: shop.id,
            name: shop.name,
            brand_voice: $('editBrandVoice').value,
            eagle_tag: $('editEagleTag').value,
            chrome_profile_dir: $('editChromeDir').value,
            routing_keywords: $('editRoutingKeywords') ? $('editRoutingKeywords').value : (shop.routing_keywords || ''),
            channels: shop.channels || [],
          })
        });
        toast('✅ Đã lưu cấu hình, Từ khóa Định tuyến AI và Brand Voice thành công!');
        loadData();
      } catch (e) { toast('Lỗi lưu: ' + e.message); }
    };

    // -----------------------------------------------------------------
    // 2. DATABASE VIEWS & FILTERS
    // -----------------------------------------------------------------
    let _FILTER_DEBOUNCE_T = 0;
    window.onFilterChanged = () => {
      clearTimeout(_FILTER_DEBOUNCE_T);
      const applyNow = () => {
        FILTERS.search = ($('filterSearchInput').value || '').trim();
        FILTERS.platform = $('filterPlatform').value;
        FILTERS.pillar = $('filterPillar').value;
        FILTERS.status = $('filterStatus').value;
        FILTERS.groupBy = $('filterGroupBy')?.value || '';
        renderCurrentPage();
      };
      if (document.activeElement === $('filterSearchInput')) {
        _FILTER_DEBOUNCE_T = setTimeout(applyNow, 110);
      } else {
        applyNow();
      }
    };

    window.clearFilters = () => {
      $('filterSearchInput').value = '';
      $('filterPlatform').value = '';
      $('filterPillar').value = '';
      $('filterStatus').value = '';
      if ($('filterGroupBy')) $('filterGroupBy').value = '';
      FILTERS = { search: '', platform: '', pillar: '', status: '', groupBy: '', month: '__auto__' };
      renderCurrentPage();
    };

    window.setTableMonthFilter = ym => {
      FILTERS.month = ym || 'all';
      if (ym && ym !== 'all' && ym !== '__auto__') TABLE_COLLAPSED_MONTHS.delete(ym);
      renderCurrentPage();
    };

    window.toggleTableMonthGroupCollapse = ym => {
      if (TABLE_COLLAPSED_MONTHS.has(ym)) TABLE_COLLAPSED_MONTHS.delete(ym);
      else TABLE_COLLAPSED_MONTHS.add(ym);
      renderCurrentPage();
    };

    function applyFiltersAndRender(posts) {
      const hasFilter = Boolean(FILTERS.search || FILTERS.platform || FILTERS.pillar || FILTERS.status || (FILTERS.month && FILTERS.month !== '__auto__' && FILTERS.month !== 'all'));
      $('btnClearFilters').style.display = hasFilter ? 'inline-flex' : 'none';

      const searchTokens = _normSmartVn((FILTERS.search || '').replace(/^#/, '')).split(' ').filter(Boolean);
      const pMap = Object.fromEntries((STATE.profiles || []).map(p => [p.id, p]));
      let filtered = posts.filter(p => {
        if (FILTERS.platform && p.platform !== FILTERS.platform) return false;
        if (FILTERS.pillar && p.pillar !== FILTERS.pillar) return false;
        if (FILTERS.status && p.status !== FILTERS.status) return false;
        if (searchTokens.length) {
          const prof = pMap[p.profile_id] || null;
          if (!_matchPostSmartTokens(p, searchTokens, prof, '')) return false;
        }
        return true;
      });

      $('filterCountBadge').textContent = (FILTERS.search || FILTERS.platform || FILTERS.pillar || FILTERS.status)
        ? `Hiển thị ${filtered.length}/${posts.length} bài`
        : `${posts.length} bài`;

      renderDbView(filtered);
    }

    window.switchDbTab = tab => {
      DB_VIEW = tab;
      document.querySelectorAll('.db-tab').forEach(t => t.classList.remove('active'));
      const target = document.querySelector(`.db-tab[data-view="${tab}"]`);
      if (target) target.classList.add('active');
      triggerAppleSpatialTransition();
      renderCurrentPage();
    };

    function renderDbView(posts) {
      const pMap = Object.fromEntries(STATE.profiles.map(p => [p.id, p]));
      const mount = $('dbViewMount');

      if (DB_VIEW === 'table') {
        renderTableView(mount, posts, pMap);
      } else if (DB_VIEW === 'kanban') {
        renderKanbanView(mount, posts, pMap);
      } else if (DB_VIEW === 'calendar') {
        renderCalendarView(mount, posts, pMap);
      }
    }

    // -----------------------------------------------------------------
    // TABLE VIEW (WITH SORT & GROUP BY)
    // -----------------------------------------------------------------
    window.toggleTableSort = key => {
      if (TABLE_SORT.key === key) {
        TABLE_SORT.dir = TABLE_SORT.dir === 'asc' ? 'desc' : 'asc';
      } else {
        TABLE_SORT = { key, dir: 'asc' };
      }
      renderCurrentPage();
    };

    window.toggleSelectPostRow = (postId, checked, ev) => {
      if (ev) ev.stopPropagation();
      if (checked) SELECTED_POST_IDS.add(postId);
      else SELECTED_POST_IDS.delete(postId);
      if ($('btnAntiWriteSelected')) {
        $('btnAntiWriteSelected').innerHTML = `<i data-lucide="pen-tool" style="width:13px;height:13px;"></i> Giao Anti viết bài đã chọn (${SELECTED_POST_IDS.size})`;
        refreshIcons();
      }
    };

    window.toggleSelectAllPosts = (checked, visibleIdsCsv) => {
      const ids = (visibleIdsCsv || '').split(',').filter(Boolean);
      ids.forEach(id => {
        if (checked) SELECTED_POST_IDS.add(id);
        else SELECTED_POST_IDS.delete(id);
      });
      renderCurrentPage();
    };

    function _renderTableRow(p, pMap, uMap) {
      const prof = pMap[p.profile_id] || { name: p.profile_id };
      const refText = _formatPostRef(p, prof);
      const pillarName = PILLAR_MAP[p.pillar] || 'Chuyên môn';
      const pillarClass = `pillar-${p.pillar || 'knowledge'}`;
      const allMedia = _resolvePostAllMediaItems(p);
      const mediaHtml = _renderInlineMediaGalleryHtml(p, { size: 84, maxHeight: 108 });
      const pm = p.platform_meta || {};
      const thParts = (p.platform === 'threads' && Array.isArray(pm.thread_parts)) ? pm.thread_parts.filter(Boolean) : [];
      const topicTag = String(pm.topic_tag || '').trim();
      const capFull = String(p.caption || '').trim();
      const assigneeName = uMap[p.assignee_id] || p.owner_agent || '—';
      return `
        <tr data-id="${p.id}">
          <td style="white-space:nowrap;vertical-align:top;">
            <span class="ref-code-pill" title="Bấm để copy số hiệu ${esc(refText)}" onclick="copyRefCode('${esc(refText)}', '${esc(refText)}', event)">${esc(refText)}</span>
          </td>
          <td style="vertical-align:top;max-width:410px;min-width:260px;">
            <div style="display:flex;flex-direction:column;gap:6px;cursor:pointer;" onclick="openSidePeek('${p.id}')">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <strong style="font-size:13.5px;color:var(--text);">${esc(p.title || 'Chưa có tiêu đề')}</strong>
                ${p.cluster_id ? `<span class="cluster-pill" title="${esc(p.cluster_topic || p.cluster_id)}">🧬 ${esc(p.cluster_id)}</span>` : ''}
                ${topicTag ? `<span class="pill" style="font-size:10px;padding:1px 6px;background:rgba(59,130,246,0.16);color:#93c5fd;">🏷️ ${esc(topicTag)}</span>` : ''}
                ${thParts.length ? `<span class="pill" style="font-size:10px;padding:1px 6px;">🧵 ${thParts.length + 1} tầng</span>` : ''}
                ${allMedia.length ? `<span class="pill" style="font-size:10px;padding:1px 6px;color:#93c5fd;">🖼️ ${allMedia.length} media</span>` : ''}
                <span class="open-row-btn" onclick="event.stopPropagation(); openMobilePreviewModal('${p.id}', event)" data-tip="Giả lập hiển thị trên Điện thoại"><i data-lucide="smartphone" style="width:11px;height:11px;"></i></span>
                <span class="open-row-btn" onclick="event.stopPropagation(); openDuplicateModal('${p.id}')" title="Nhân bản bài này"><i data-lucide="copy" style="width:11px;height:11px;"></i></span>
              </div>
              ${mediaHtml}
              ${capFull ? `<div class="ws-full-body" style="color:#e2e8f0;font-size:12.5px;">${esc(capFull)}</div>` : ''}
              ${thParts.map((pt, idx) => `<div class="ws-tier-block" style="font-size:12px;"><strong>↳ Tầng ${idx + 2}:</strong> ${esc(String(pt || '').trim())}</div>`).join('')}
            </div>
          </td>
          <td><span style="font-size:12.5px;color:var(--text-muted);font-weight:500;">${esc(prof.name)}</span></td>
          <td>
            ${(() => {
              const matchedCh = (prof.channels || []).find(c => c.id === p.channel_id);
              const chShort = matchedCh ? _compactChannelName(matchedCh.name, 20) : '';
              return `
                <div style="display:flex;align-items:center;gap:5px;max-width:210px;" title="${esc(matchedCh ? `[${p.platform.toUpperCase()}] ${matchedCh.name}` : p.platform.toUpperCase())}">
                  <span class="pill ${p.platform}" style="flex-shrink:0;">${p.platform.toUpperCase()}</span>
                  ${chShort ? `<span style="font-size:11.5px;color:var(--text-muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(chShort)}</span>` : ''}
                </div>
              `;
            })()}
          </td>
          <td><span class="pill ${pillarClass}">${pillarName}</span></td>
          <td onclick="event.stopPropagation()">${renderInteractiveScheduleChipHtml(p)}</td>
          <td>
            <span class="pill status-${p.status}" onclick="quickCycleStatus('${p.id}', '${p.status}')" style="cursor:pointer;" title="Bấm để đổi nhanh trạng thái">
              <span class="status-dot"></span>
              ${(STATUS_MAP[p.status]||{}).label || p.status}
            </span>
          </td>
          <td><span style="font-size:12px;color:var(--text-dim);">${esc(assigneeName)}</span></td>
        </tr>
      `;
    }

    function renderTableView(mount, posts, pMap) {
      const uMap = Object.fromEntries((STATE.users || []).map(u => [u.id, u.display_name]));
      const hasSearch = Boolean((FILTERS.search || '').trim());
      const monthRes = _resolveSmartMonthFilter(posts, FILTERS.month, hasSearch, 28);
      const monthScopedPosts = monthRes.filteredByMonth;

      const sorted = [...monthScopedPosts].sort((a, b) => {
        const k = TABLE_SORT.key;
        const va = String(k === 'scheduled_date' ? `${a.scheduled_date || ''} ${a.scheduled_time || ''}` : (a[k] || '')).toLowerCase();
        const vb = String(k === 'scheduled_date' ? `${b.scheduled_date || ''} ${b.scheduled_time || ''}` : (b[k] || '')).toLowerCase();
        return TABLE_SORT.dir === 'asc' ? va.localeCompare(vb) : vb.localeCompare(va);
      });

      const arrow = k => TABLE_SORT.key === k ? (TABLE_SORT.dir === 'asc' ? ' ↑' : ' ↓') : '';
      let bodyRowsHtml = '';

      if (!sorted.length) {
        bodyRowsHtml = '<tr><td colspan="8" style="text-align:center;padding:32px;color:var(--text-muted);">Không tìm thấy bài viết phù hợp bộ lọc.</td></tr>';
      } else if (FILTERS.groupBy && FILTERS.groupBy !== 'month') {
        const groups = {};
        sorted.forEach(p => {
          const gKey = p[FILTERS.groupBy] || 'other';
          (groups[gKey] = groups[gKey] || []).push(p);
        });
        bodyRowsHtml = Object.entries(groups).map(([gKey, items]) => {
          let label = gKey;
          let extraBtnsHtml = '';
          if (FILTERS.groupBy === 'status') label = `${(STATUS_MAP[gKey]||{}).icon || ''} ${(STATUS_MAP[gKey]||{}).label || gKey}`;
          else if (FILTERS.groupBy === 'profile_id') label = `📁 ${(pMap[gKey]||{}).name || gKey}`;
          else if (FILTERS.groupBy === 'pillar') label = `🏛️ ${PILLAR_MAP[gKey] || gKey}`;
          else if (FILTERS.groupBy === 'cluster_id') {
            if (gKey === 'other') {
              label = '📄 Bài lẻ (Chưa thuộc Chùm chủ đề)';
            } else {
              const topicTxt = (items.find(x => x.cluster_topic) || {}).cluster_topic || '';
              label = `🧬 Chùm #${gKey}${topicTxt ? ` — ${topicTxt}` : ''}`;
              const unapprovedCnt = items.filter(x => !['approved', 'filled', 'posted'].includes(x.status)).length;
              const approvedIds = items.filter(x => x.status === 'approved').map(x => x.id);
              const profScope = items[0]?.profile_id || '';
              extraBtnsHtml = `
                <span style="margin-left:auto;display:inline-flex;gap:6px;">
                  ${unapprovedCnt > 0 ? `<button type="button" class="btn-notion primary" style="padding:2px 9px;font-size:11px;background:rgba(16,185,129,0.22);border-color:rgba(16,185,129,0.5);color:#6ee7b7;" onclick="approveTopicCluster('${esc(gKey)}', '${esc(profScope)}', event)">✓ Duyệt cả chùm (${unapprovedCnt})</button>` : ''}
                  ${approvedIds.length > 0 ? `<button type="button" class="btn-notion primary" style="padding:2px 9px;font-size:11px;" onclick="batchPushApprovedToChrome('${esc(profScope)}', ${esc(JSON.stringify(approvedIds))}, event)">⚡ Đổ chùm sang Chrome (${approvedIds.length})</button>` : ''}
                </span>
              `;
            }
          }
          return `
            <tr class="table-group-row"><td colspan="8"><div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;"><span>${esc(label)} <span style="color:var(--text-dim);font-weight:500;">(${items.length} bài)</span></span>${extraBtnsHtml}</div></td></tr>
            ${items.map(p => _renderTableRow(p, pMap, uMap)).join('')}
          `;
        }).join('');
      } else {
        const groupedByMonth = [];
        const gMap = {};
        sorted.forEach(p => {
          const mk = _fbPostMonthKey(p);
          if (!gMap[mk]) {
            gMap[mk] = { key: mk, items: [] };
            groupedByMonth.push(gMap[mk]);
          }
          gMap[mk].items.push(p);
        });
        bodyRowsHtml = groupedByMonth.map(grp => {
          const isCollapsed = TABLE_COLLAPSED_MONTHS.has(grp.key);
          const totalInMonth = monthRes.monthCountsMap[grp.key] || grp.items.length;
          const postedInMonth = grp.items.filter(x => x.status === 'posted').length;
          const pendingInMonth = grp.items.length - postedInMonth;
          const hdrHtml = `
            <tr class="fb-month-group-row" onclick="toggleTableMonthGroupCollapse('${esc(grp.key)}')">
              <td colspan="8">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
                  <div style="display:flex;align-items:center;gap:8px;">
                    <i data-lucide="${isCollapsed ? 'chevron-right' : 'chevron-down'}" style="width:15px;height:15px;color:#60a5fa;"></i>
                    <strong style="font-size:13px;color:#eef6ff;">${esc(_fmtMonthGroupTitle(grp.key))}</strong>
                    <span class="pill" style="font-size:11px;padding:1px 8px;background:rgba(56,156,255,0.22);color:#dbeafe;font-weight:700;">${totalInMonth} bài</span>
                    ${grp.key === monthRes.nowYm ? `<span class="pill" style="font-size:10.5px;padding:1px 7px;background:rgba(16,185,129,0.18);color:#6ee7b7;">Tháng hiện tại</span>` : ''}
                  </div>
                  <div style="font-size:11.5px;color:#94a3b8;font-variant-numeric:tabular-nums;">
                    ${pendingInMonth > 0 ? `<span style="color:#fde68a;">${pendingInMonth} chờ/lên lịch</span> · ` : ''}<span>${postedInMonth} đã đăng</span>
                    <span style="margin-left:8px;color:#60a5fa;">${isCollapsed ? 'Bấm để mở' : 'Thu gọn'}</span>
                  </div>
                </div>
              </td>
            </tr>
          `;
          return hdrHtml + (isCollapsed ? '' : grp.items.map(p => _renderTableRow(p, pMap, uMap)).join(''));
        }).join('');
      }

      const monthRailBarHtml = posts.length > 0 ? `
        <div class="fb-filter-bar" style="margin-bottom:10px;padding:8px 12px;">
          <div class="fb-month-rail">
            <span style="font-size:11.5px;color:#8da0c2;font-weight:600;margin-right:2px;"><i data-lucide="calendar" style="width:12px;height:12px;vertical-align:-1px;"></i> Lọc theo tháng:</span>
            ${monthRes.sortedMonthKeys.map(mk => {
              const isAct = monthRes.effMonthFilter === mk;
              const lbl = mk === 'unscheduled' ? 'Chưa đặt lịch' : `Thg ${Number(mk.split('-')[1])}/${mk.split('-')[0]}`;
              return `<button type="button" class="fb-filter-chip ${isAct ? 'active' : ''}" style="padding:4px 9px;font-size:11.5px;" onclick="setTableMonthFilter('${esc(mk)}')">${esc(lbl)} <span class="cnt">${monthRes.monthCountsMap[mk]}</span></button>`;
            }).join('')}
            <button type="button" class="fb-filter-chip ${monthRes.effMonthFilter === 'all' ? 'active' : ''}" style="padding:4px 9px;font-size:11.5px;" onclick="setTableMonthFilter('all')">Tất cả tháng <span class="cnt">${posts.length}</span></button>
          </div>
          <span style="font-size:11.5px;color:var(--text-dim);font-variant-numeric:tabular-nums;">Đang hiện ${sorted.length}/${posts.length} bài</span>
        </div>
      ` : '';

      mount.innerHTML = `
        ${monthRailBarHtml}
        <div class="notion-table-wrap">
          <table class="notion-table">
            <thead>
              <tr>
                <th class="sort-th" style="width:94px;" onclick="toggleTableSort('ref_code')">Số hiệu${arrow('ref_code')}</th>
                <th class="sort-th" onclick="toggleTableSort('title')">Tên bài viết${arrow('title')}</th>
                <th class="sort-th" onclick="toggleTableSort('profile_id')">Dự án${arrow('profile_id')}</th>
                <th class="sort-th" onclick="toggleTableSort('platform')">Nền tảng${arrow('platform')}</th>
                <th class="sort-th" onclick="toggleTableSort('pillar')">Tuyến bài${arrow('pillar')}</th>
                <th class="sort-th" onclick="toggleTableSort('scheduled_date')">Lịch hẹn${arrow('scheduled_date')}</th>
                <th class="sort-th" onclick="toggleTableSort('status')">Trạng thái${arrow('status')}</th>
                <th>Phụ trách</th>
              </tr>
            </thead>
            <tbody>${bodyRowsHtml}</tbody>
          </table>
        </div>
      `;
      refreshIcons();
    }

    // -----------------------------------------------------------------
    // KANBAN BOARD VIEW (DRAG & DROP)
    // -----------------------------------------------------------------
    function renderKanbanView(mount, posts, pMap) {
      const columns = [
        { key: 'idea', label: 'Ý tưởng', icon: '💡' },
        { key: 'draft', label: 'Bản nháp', icon: '📝' },
        { key: 'review', label: 'Chờ duyệt', icon: '⏳' },
        { key: 'approved', label: 'Đã duyệt', icon: '✅' },
        { key: 'filled', label: 'Sẵn sàng đăng', icon: '⚡' },
        { key: 'posted', label: 'Đã lên sóng', icon: '🎉' }
      ];

      const byStatus = {};
      columns.forEach(c => byStatus[c.key] = []);
      posts.forEach(p => {
        if (!byStatus[p.status]) byStatus[p.status] = [];
        byStatus[p.status].push(p);
      });

      mount.innerHTML = `
        <div class="kanban-board">
          ${columns.map(col => {
            const colPosts = byStatus[col.key] || [];
            return `
              <div class="kanban-col">
                <div class="kanban-col-header">
                  <span>${col.icon} ${col.label}</span>
                  <span class="kanban-col-count">${colPosts.length}</span>
                </div>
                <div class="kanban-col-body" 
                     data-col="${col.key}"
                     ondragover="onColDragOver(event)" 
                     ondragleave="onColDragLeave(event)" 
                     ondrop="onColDrop(event, '${col.key}')">
                  ${colPosts.map(p => {
                    const prof = pMap[p.profile_id] || { name: p.profile_id };
                    const kbMediaHtml = _renderInlineMediaGalleryHtml(p, { size: 112, maxHeight: 165, fullWidthSingle: true });
                    const kbCap = String(p.caption || '').trim();
                    const kbParts = (p.platform === 'threads' && Array.isArray((p.platform_meta || {}).thread_parts))
                      ? p.platform_meta.thread_parts.filter(Boolean) : [];
                    return `
                      <div class="kanban-card" 
                           draggable="true" 
                           ondragstart="onCardDragStart(event, '${p.id}')"
                           ondragend="onCardDragEnd(event)">
                        <div class="kanban-card-top">
                          <span style="display:inline-flex;align-items:center;gap:5px;">
                            <span class="ref-code-pill" style="font-size:10px;padding:1px 5px;" onclick="copyRefCode('${esc(_formatPostRef(p, prof))}', '${esc(_formatPostRef(p, prof))}', event)">${esc(_formatPostRef(p, prof))}</span>
                            <span class="pill ${p.platform}">${p.platform.toUpperCase()}</span>
                          </span>
                          <span style="font-size:11px;color:var(--text-dim);">${esc(p.scheduled_date.slice(5))} ${esc(p.scheduled_time || '')}</span>
                        </div>
                        ${kbMediaHtml}
                        <div class="kanban-card-title" onclick="openSidePeek('${p.id}')">
                          ${esc(p.title || 'Chưa có tiêu đề')}
                        </div>
                        ${kbCap ? `<div class="ws-full-body" style="font-size:12px;color:#cbd5e1;cursor:pointer;" onclick="openSidePeek('${p.id}')">${esc(kbCap)}</div>` : ''}
                        ${kbParts.map((pt, idx) => `<div class="ws-tier-block" style="font-size:11.5px;padding:5px 8px;cursor:pointer;" onclick="openSidePeek('${p.id}')"><strong>↳ Tầng ${idx + 2}:</strong> ${esc(String(pt || '').trim())}</div>`).join('')}
                        <div class="kanban-card-meta">
                          <span>${esc(prof.name)}</span>
                          <div class="kanban-card-actions">
                            <button class="btn-notion" style="padding:2px 6px;font-size:10px;" onclick="openDuplicateModal('${p.id}')" title="Nhân bản">
                              <i data-lucide="copy" style="width:11px;height:11px;"></i>
                            </button>
                            <button class="btn-notion" style="padding:2px 6px;font-size:10px;" onclick="openSidePeek('${p.id}')" title="Mở sửa">
                              <i data-lucide="edit-3" style="width:11px;height:11px;"></i>
                            </button>
                          </div>
                        </div>
                      </div>
                    `;
                  }).join('')}
                </div>
              </div>
            `;
          }).join('')}
        </div>
      `;
      refreshIcons();
    }

    window.onCardDragStart = (e, postId) => {
      DRAGGED_POST_ID = postId;
      e.target.classList.add('dragging');
      e.dataTransfer.setData('text/plain', postId);
      e.dataTransfer.effectAllowed = 'move';
    };

    window.onCardDragEnd = e => {
      e.target.classList.remove('dragging');
      document.querySelectorAll('.kanban-col-body').forEach(el => el.classList.remove('drag-over'));
      DRAGGED_POST_ID = null;
    };

    window.onColDragOver = e => {
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      e.currentTarget.classList.add('drag-over');
    };

    window.onColDragLeave = e => {
      e.currentTarget.classList.remove('drag-over');
    };

    window.onColDrop = async (e, newStatus) => {
      e.preventDefault();
      e.currentTarget.classList.remove('drag-over');
      const postId = e.dataTransfer.getData('text/plain') || DRAGGED_POST_ID;
      if (!postId) return;

      try {
        await req(`/api/posts/${postId}`, {
          method: 'PATCH',
          body: JSON.stringify({ status: newStatus })
        });
        toast(`Đã chuyển sang "${STATUS_MAP[newStatus]?.label || newStatus}"`);
        loadData();
      } catch (err) {
        toast('Lỗi cập nhật: ' + err.message);
      }
    };

    window.quickCycleStatus = async (postId, currentStatus) => {
      const order = ['idea', 'draft', 'review', 'approved', 'filled', 'posted'];
      const nextIdx = (order.indexOf(currentStatus) + 1) % order.length;
      const nextStatus = order[nextIdx];
      if (nextStatus === 'approved') {
        const p = (STATE.all_posts || STATE.posts || []).find(x => x.id === postId);
        if (p && isPostScheduleOverdue(p)) {
          openQuickScheduleModal(postId, true, null);
          return;
        }
      }
      try {
        await req(`/api/posts/${postId}`, {
          method: 'PATCH',
          body: JSON.stringify({ status: nextStatus })
        });
        toast(`Chuyển sang: ${STATUS_MAP[nextStatus]?.label || nextStatus}`);
        loadData();
      } catch (err) { toast('Lỗi: ' + err.message); }
    };

    // -----------------------------------------------------------------
    // CALENDAR VIEW (DRAG-DROP RESCHEDULE + DAY POSTS MODAL)
    // -----------------------------------------------------------------
    let CAL_LAST_BY_DATE = {};

    function renderCalendarView(mount, posts, pMap) {
      const monthNames = ['Tháng 1','Tháng 2','Tháng 3','Tháng 4','Tháng 5','Tháng 6','Tháng 7','Tháng 8','Tháng 9','Tháng 10','Tháng 11','Tháng 12'];
      const firstDay = new Date(CAL_YEAR, CAL_MONTH, 1).getDay();
      const daysInMonth = new Date(CAL_YEAR, CAL_MONTH + 1, 0).getDate();
      const startOffset = (firstDay + 6) % 7;

      const byDate = {};
      posts.forEach(p => {
        byDate[p.scheduled_date] = byDate[p.scheduled_date] || [];
        byDate[p.scheduled_date].push(p);
      });
      CAL_LAST_BY_DATE = byDate;

      const statusBarColor = st => st === 'posted' ? '#10b981' : ((st === 'approved' || st === 'filled') ? '#3b82f6' : (st === 'review' ? '#f59e0b' : '#64748b'));
      const chMap = {};
      Object.values(pMap || {}).forEach(pr => {
        (pr.channels || []).forEach(c => { chMap[c.id] = c.name; });
      });

      const todayStr = getLocalDateStr();
      let cells = '';
      for (let i = 0; i < startOffset; i++) cells += `<div class="cal-cell other-month"></div>`;
      for (let d = 1; d <= daysInMonth; d++) {
        const dStr = `${CAL_YEAR}-${String(CAL_MONTH + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
        const dayPosts = (byDate[dStr] || []).slice().sort((a, b) => (a.scheduled_time || '09:00').localeCompare(b.scheduled_time || '09:00'));
        const isToday = dStr === todayStr;

        const itemsHtml = dayPosts.slice(0, 4).map(p => {
          const chLbl = chMap[p.channel_id] || (pMap[p.profile_id] || {}).name || '';
          const cleanTitle = (p.title || p.caption || chLbl || 'Bài viết').replace(/^\[[^\]]+\]\s*/, '');
          const bd = statusBarColor(p.status);
          return `
          <div class="cal-item" draggable="true"
               style="border-left:3px solid ${bd};padding-left:6px;"
               ondragstart="DRAGGED_POST_ID='${p.id}'; event.dataTransfer.setData('text/plain', '${p.id}');"
               onclick="openSidePeek('${p.id}')"
               title="${esc((p.scheduled_time || '09:00') + ' · ' + chLbl + ' · ' + cleanTitle)} (Kéo thả sang ngày khác để đổi lịch)">
            <span style="font-size:10px;font-weight:700;color:#93c5fd;flex-shrink:0;">${esc((p.scheduled_time || '09:00').slice(0, 5))}</span>
            <span class="pill ${p.platform}" style="padding:1px 4px;font-size:8.5px;flex-shrink:0;">${p.platform.toUpperCase()}</span>
            <span class="cal-item-text">${esc(cleanTitle)}</span>
          </div>
        `;
        }).join('') + (dayPosts.length > 4 ? `<div class="cal-more" title="Xem toàn bộ bài viết ngày ${dStr}" onclick="openDayPostsModal('${dStr}')">+${dayPosts.length - 4} bài nữa</div>` : '');

        cells += `
          <div class="cal-cell ${isToday ? 'today' : ''}"
               ondragover="event.preventDefault(); event.currentTarget.classList.add('drag-over');"
               ondragleave="event.currentTarget.classList.remove('drag-over');"
               ondrop="onCalCellDrop(event, '${dStr}')">
            <div class="cal-num">
              <span style="${isToday ? 'display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border-radius:999px;background:#3b82f6;color:#fff;font-weight:700;' : ''}">${d}</span>
              <button class="cal-add-btn" title="Tạo bài viết mới cho ngày này" onclick="createNewPostForDate('${dStr}')">
                <i data-lucide="plus" style="width:12px;height:12px;"></i>
              </button>
            </div>
            ${itemsHtml}
          </div>
        `;
      }

      mount.innerHTML = `
        <div class="notion-cal-wrap">
          <div class="cal-top">
            <div style="display:flex;align-items:center;gap:8px;">
              <button class="btn-notion" onclick="calPrev()"><i data-lucide="chevron-left"></i></button>
              <strong style="font-size:14px;letter-spacing:-0.01em;">${monthNames[CAL_MONTH]} ${CAL_YEAR}</strong>
              <button class="btn-notion" onclick="calNext()"><i data-lucide="chevron-right"></i></button>
              <button class="btn-notion" onclick="calToday()" style="margin-left:4px;">Hôm nay</button>
            </div>
            <span style="font-size:12px;color:var(--text-muted);display:flex;align-items:center;gap:6px;">
              <i data-lucide="move" style="width:14px;height:14px;"></i> Kéo thả bài giữa các ô để đổi ngày đăng
            </span>
          </div>
          <div class="cal-grid">
            <div class="cal-day-label">Thứ 2</div><div class="cal-day-label">Thứ 3</div><div class="cal-day-label">Thứ 4</div>
            <div class="cal-day-label">Thứ 5</div><div class="cal-day-label">Thứ 6</div><div class="cal-day-label">Thứ 7</div>
            <div class="cal-day-label">Chủ Nhật</div>
            ${cells}
          </div>
        </div>
      `;
      refreshIcons();
    }

    window.onCalCellDrop = async (e, targetDate) => {
      e.preventDefault();
      e.currentTarget.classList.remove('drag-over');
      const postId = e.dataTransfer.getData('text/plain') || DRAGGED_POST_ID;
      if (!postId) return;
      try {
        await req(`/api/posts/${postId}`, {
          method: 'PATCH',
          body: JSON.stringify({ scheduled_date: targetDate }),
        });
        toast(`📅 Đã dời lịch sang ${targetDate}`);
        loadData();
      } catch (err) { toast(err.message); }
    };

    window.openDayPostsModal = dStr => {
      const pMap = Object.fromEntries(STATE.profiles.map(p => [p.id, p]));
      const items = CAL_LAST_BY_DATE[dStr] || [];
      $('dayPostsModalTitle').textContent = `Lịch đăng ngày ${dStr} (${items.length} bài)`;
      $('dayPostsModalAddBtn').onclick = () => { closeDayPostsModal(); createNewPostForDate(dStr); };
      $('dayPostsModalBody').innerHTML = items.map(p => `
        <div class="today-queue-item" onclick="closeDayPostsModal(); openSidePeek('${p.id}')">
          <span class="pill ${p.platform}">${p.platform.toUpperCase()}</span>
          <div style="flex:1;min-width:0;">
            <div style="font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(p.title || 'Chưa có tiêu đề')}</div>
            <div style="font-size:11px;color:var(--text-dim);">${esc((pMap[p.profile_id]||{}).name || p.profile_id)} · ${esc(p.scheduled_time || '09:00')}</div>
          </div>
          <span class="pill status-${p.status}">${(STATUS_MAP[p.status]||{}).label || p.status}</span>
        </div>
      `).join('');
      $('dayPostsModalBackdrop').style.display = 'flex';
      refreshIcons();
    };

    window.closeDayPostsModal = () => { $('dayPostsModalBackdrop').style.display = 'none'; };

    window.calPrev = () => { if (--CAL_MONTH < 0) { CAL_MONTH = 11; CAL_YEAR--; } renderCurrentPage(); };
    window.calNext = () => { if (++CAL_MONTH > 11) { CAL_MONTH = 0; CAL_YEAR++; } renderCurrentPage(); };
    window.calToday = () => { CAL_YEAR = new Date().getFullYear(); CAL_MONTH = new Date().getMonth(); renderCurrentPage(); };
    window.calJumpToMonth = (yr, mo) => { CAL_YEAR = Number(yr); CAL_MONTH = Number(mo); renderCurrentPage(); };

    // -----------------------------------------------------------------
    // 3. NOTION SIDE PEEK CANVAS (SOẠN THẢO CONTENT CHUYÊN SÂU)
    // -----------------------------------------------------------------
    async function openSidePeek(postId) {
      ACTIVE_DOC_ID = postId;
      let p = (STATE.all_posts || STATE.posts || []).find(x => x.id === postId);
      if (!p) {
        try {
          const res = await req(`/api/posts/${encodeURIComponent(postId)}`);
          if (res && res.post) {
            p = res.post;
            if (Array.isArray(STATE.all_posts) && !STATE.all_posts.some(x => x.id === p.id)) {
              STATE.all_posts.unshift(p);
            }
          }
        } catch (e) {
          toast(`❌ ${e.message}`);
          return;
        }
      }
      if (!p) return;
      populateSidePeek(p);
      $('sidePeekDoc').classList.add('open');
      $('sidePeekBackdrop').style.display = 'block';
      refreshIcons();
    }

    function closeSidePeek() {
      $('sidePeekDoc').classList.remove('open');
      $('sidePeekBackdrop').style.display = 'none';
      ACTIVE_DOC_ID = null;
    }

    function populateChannelSelect(profileId, selectedChannelId = '', currentPlat = 'fb') {
      const sel = $('docChannel');
      if (!sel) return '';
      const prof = STATE.profiles.find(x => x.id === profileId);
      const channels = _sortChannelsLogical((prof?.channels || []).filter(c => c.active !== false), []);

      // Auto-lock to the single channel of currentPlat if post didn't have valid channel_id yet
      let targetVal = selectedChannelId || '';
      if (targetVal && !targetVal.startsWith('__plat__:') && !channels.some(c => c.id === targetVal)) {
        // Stale or unknown channel_id: never fall back to empty/FB; keep post's real platform!
        targetVal = '';
      }
      if (!targetVal && channels.length) {
        const samePlat = channels.filter(c => c.platform === currentPlat);
        if (samePlat.length === 1) targetVal = samePlat[0].id;
      }
      if (!targetVal) {
        targetVal = `__plat__:${currentPlat || 'fb'}`;
      }

      const chOpts = channels.map(c => {
        const meta = _PLAT_META[c.platform] || { ico: '📱', short: c.platform.toUpperCase() };
        return `<option value="${esc(c.id)}" data-plat="${esc(c.platform)}" ${c.id === targetVal ? 'selected' : ''}>${meta.ico} ${meta.short}: ${esc(c.name)}</option>`;
      }).join('');

      const platFallbackOpts = _PLAT_ORDER.map(pl => {
        const meta = _PLAT_META[pl];
        const val = `__plat__:${pl}`;
        return `<option value="${val}" data-plat="${pl}" ${val === targetVal ? 'selected' : ''}>${meta.ico} ${meta.label} (Chung)</option>`;
      }).join('');

      sel.innerHTML = (chOpts ? `<optgroup label="Page / Kênh của dự án">${chOpts}</optgroup>` : '') +
        `<optgroup label="Theo nền tảng chung">${platFallbackOpts}</optgroup>`;
      sel.value = targetVal;
      return targetVal;
    }

    function _extractChannelAndPlatformFromSelect() {
      const raw = $('docChannel')?.value || '';
      if (raw.startsWith('__plat__:')) {
        return { channel_id: '', platform: raw.split(':')[1] || 'fb' };
      }
      const pid = $('docProfile')?.value || '';
      const prof = (STATE.profiles || []).find(x => x.id === pid);
      const matched = (prof?.channels || []).find(c => c.id === raw);
      const optPlat = $('docChannel')?.selectedOptions?.[0]?.dataset?.plat;
      return {
        channel_id: raw,
        platform: matched?.platform || optPlat || $('docPlatform')?.value || 'fb',
      };
    }

    function _syncAutoDocFormat() {
      const plat = $('docPlatform')?.value || 'fb';
      const hasVid = CURRENT_DOC_MEDIA.some(m => m.type === 'video');
      const cnt = CURRENT_DOC_MEDIA.length;
      let fmt = 'text_only';
      let label = '📝 Chỉ chữ';
      if (hasVid) {
        fmt = 'video_reels';
        label = cnt > 1 ? `🎬 Video (${cnt})` : '🎬 Video / Reels';
      } else if (plat === 'web' && cnt <= 1) {
        fmt = 'seo_article';
        label = '🌐 Bài Web';
      } else if (cnt > 1) {
        fmt = 'carousel';
        label = `🗂️ ${cnt} ảnh`;
      } else if (cnt === 1) {
        fmt = 'single_image';
        label = '🖼️ 1 ảnh';
      }
      if ($('docFormat')) $('docFormat').value = fmt;
      if ($('docAutoFormatTag')) $('docAutoFormatTag').textContent = label;
      if (($('docPlatform')?.value || '') === 'fb' && typeof _updateFbSidePeekPreview === 'function') {
        _updateFbSidePeekPreview();
      }

      const srcTag = $('docAutoSourceTag');
      const owner = $('docOwnerAgent')?.value || 'human';
      if (srcTag) {
        if (owner === 'anti') {
          srcTag.style.display = 'inline-flex';
          srcTag.textContent = '🤖 Anti';
        } else if (owner === 'gpt') {
          srcTag.style.display = 'inline-flex';
          srcTag.textContent = '💬 GPT';
        } else if (owner === 'gemini') {
          srcTag.style.display = 'inline-flex';
          srcTag.textContent = '✨ Gemini';
        } else {
          srcTag.style.display = 'none';
        }
      }
    }

    window.copyCurrentDocRefCode = (withTitle = false) => {
      if (!ACTIVE_DOC_ID) return;
      const p = (STATE.all_posts || STATE.posts || []).find(x => x.id === ACTIVE_DOC_ID);
      const prof = (STATE.profiles || []).find(x => x.id === (p?.profile_id || $('docProfile')?.value));
      const ref = _formatPostRef(p || {}, prof);
      const title = ($('docTitle')?.value || p?.title || '').trim();
      const text = (withTitle && title) ? `${ref} — ${title}` : ref;
      copyRefCode(text, ref);
    };

    window.copyCurrentProjectRefCode = () => {
      const pid = $('docProfile')?.value || '';
      const prof = (STATE.profiles || []).find(x => x.id === pid);
      const projRef = _formatProjRef(prof);
      copyRefCode(projRef, projRef);
    };

    window.syncInlinePeekSchedule = async () => {
      if (!ACTIVE_DOC_ID) return;
      const dEl = $('peekInlineDateInp');
      const tEl = $('peekInlineTimeInp');
      const dVal = (dEl ? dEl.value : ($('docDate')?.value || '')).trim();
      const tVal = (tEl ? tEl.value : ($('docTime')?.value || '11:30')).trim().slice(0, 5) || '11:30';
      if ($('docDate')) $('docDate').value = dVal;
      if ($('docTime')) $('docTime').value = tVal;
      try {
        await autoSaveDoc();
        toast(`⏰ Đã cập nhật lịch đăng: ${dVal || 'Chưa đặt'} ${tVal}`);
        await loadData();
        renderDocReadonlyInfoBar();
      } catch (e) {
        toast(`❌ ${e.message}`);
      }
    };

    window.quickSetCurrentDocStatus = async newStatus => {
      if (!ACTIVE_DOC_ID) return;
      if (newStatus === 'approved') {
        const curDate = ($('docDate')?.value || '').trim();
        const curTime = ($('docTime')?.value || '09:00').trim().slice(0, 5) || '09:00';
        if (!curDate || `${curDate} ${curTime}` <= getNowLocalSlotStr()) {
          openQuickScheduleModal(ACTIVE_DOC_ID, true, null);
          return;
        }
      }
      try {
        $('docStatus').value = newStatus;
        await autoSaveDoc();
        toast(newStatus === 'approved' ? `✅ Đã duyệt — Xeon sẽ tự đăng đúng lịch ${$('docDate')?.value || ''} ${($('docTime')?.value || '09:00').slice(0, 5)}!` : '↩️ Đã chuyển bài về trạng thái Cần sửa (Bản nháp)');
        await loadData();
        const refreshed = (STATE.all_posts || STATE.posts || []).find(x => x.id === ACTIVE_DOC_ID);
        if (refreshed) populateSidePeek(refreshed);
      } catch (e) { toast(e.message); }
    };

    function renderDocReadonlyInfoBar() {
      const bar = $('docReadonlyInfoBar');
      const extraBox = $('docReadonlyExtraNotes');
      const pid = $('docProfile')?.value || '';
      const prof = (STATE.profiles || []).find(x => x.id === pid);
      const { channel_id: chId, platform: platCode } = _extractChannelAndPlatformFromSelect();
      const ch = (prof?.channels || []).find(c => c.id === chId);
      const plat = platCode || 'fb';
      const st = $('docStatus')?.value || 'draft';
      const stMeta = STATUS_MAP[st] || { label: st };
      const pillar = $('docPillar')?.value || 'knowledge';
      const pillarLabel = PILLAR_MAP[pillar] || 'Chuyên môn';
      const dStr = $('docDate')?.value || '';
      const tStr = $('docTime')?.value || '';
      const fmtLabel = $('docAutoFormatTag')?.textContent || '📝 Chỉ chữ';
      const assigneeId = $('docAssignee')?.value || '';
      const assigneeUser = (STATE.users || []).find(u => u.id === assigneeId);
      const owner = $('docOwnerAgent')?.value || 'human';
      const sourceLabel = assigneeUser
        ? `👤 ${assigneeUser.display_name}`
        : (owner === 'anti' ? '🤖 Anti' : (owner === 'gpt' ? '💬 GPT' : (owner === 'gemini' ? '✨ Gemini' : '👤 Nhân sự')));

      if ($('btnApproveDocTop')) {
        $('btnApproveDocTop').style.display = ['approved', 'filled', 'posted'].includes(st) ? 'none' : 'inline-flex';
      }
      if ($('btnNeedFixDocTop')) {
        $('btnNeedFixDocTop').style.display = ['review', 'approved', 'posted'].includes(st) ? 'block' : 'none';
      }
      if ($('btnMarkDocPosted')) {
        $('btnMarkDocPosted').style.display = st === 'posted' ? 'none' : 'block';
      }
      const pubTopBtn = $('btnPlatformPublishTop');
      if (pubTopBtn) {
        if (st === 'posted') {
          pubTopBtn.style.display = 'none';
          pubTopBtn.disabled = false;
        } else if (PUBLISHING_POST_ID && PUBLISHING_POST_ID === ACTIVE_DOC_ID) {
          pubTopBtn.style.display = 'inline-flex';
          pubTopBtn.disabled = true;
          pubTopBtn.textContent = '⏳ Đang đăng...';
        } else {
          pubTopBtn.style.display = 'inline-flex';
          pubTopBtn.disabled = false;
          if (plat === 'threads') {
            pubTopBtn.textContent = 'Đăng Threads';
            pubTopBtn.title = 'Đăng bài chuỗi lên Threads ngay qua Chrome Online';
          } else if (plat === 'fb') {
            pubTopBtn.textContent = 'Đăng Facebook';
            pubTopBtn.title = 'Đăng bài lên Fanpage Facebook';
          } else if (plat === 'tiktok') {
            pubTopBtn.textContent = 'Đăng TikTok';
            pubTopBtn.title = 'Đổ kịch bản & Video sang TikTok Studio';
          } else if (plat === 'ig') {
            pubTopBtn.textContent = 'Đăng Instagram';
            pubTopBtn.title = 'Đổ bài sang Instagram';
          } else {
            pubTopBtn.textContent = 'Đăng bài';
          }
        }
      }

      if (bar) {
        const curPostObj = (STATE.all_posts || STATE.posts || []).find(x => x.id === ACTIVE_DOC_ID) || {};
        const chFull = ch ? ch.name : ((_PLAT_META[plat] || {}).label || plat.toUpperCase());
        const chText = ch ? _compactChannelName(ch.name, 38) : chFull;
        const platLabel = (_PLAT_META[plat] || {}).label || plat.toUpperCase();
        const isDocOv = st !== 'posted' && (!dStr || `${dStr} ${(tStr || '09:00').slice(0, 5)}` <= getNowLocalSlotStr());
        const schedControlHtml = st !== 'posted'
          ? `<span class="peek-inline-dt-wrap ${isDocOv ? 'overdue' : ''}" data-tip="${isDocOv ? 'Lịch hẹn đã qua — chỉnh trực tiếp ngày & giờ đăng tại đây' : 'Chỉnh trực tiếp Ngày & Giờ đăng tự động'}">
               <span style="font-size:11px;">${isDocOv ? '⚠️' : '⏰'}</span>
               <input id="peekInlineDateInp" type="date" class="peek-inline-dt-inp" value="${esc(dStr)}" onchange="syncInlinePeekSchedule()">
               <span style="color:#64748b;">·</span>
               <input id="peekInlineTimeInp" type="time" class="peek-inline-dt-inp" value="${esc((tStr || '09:00').slice(0, 5))}" onchange="syncInlinePeekSchedule()">
             </span>`
          : (dStr ? `<span>⏰ ${esc(dStr)}${tStr ? ` · ${esc(tStr.slice(0, 5))}` : ''}</span>` : '');
        const metaParts = [
          `<strong style="color:var(--text);font-weight:600;" data-tip="${esc(chFull)}">${esc(chText)}</strong>`,
          `<span>${esc(platLabel)}</span>`,
          schedControlHtml,
          `<span>${esc(pillarLabel)}</span>`,
          curPostObj.cluster_id ? `<span>Chùm #${esc(curPostObj.cluster_id)}</span>` : '',
        ].filter(Boolean);
        bar.innerHTML = `
          <span class="pill status-${esc(st)}" style="font-size:11px;padding:2px 8px;"><span class="status-dot"></span> ${esc(stMeta.label)}</span>
          ${metaParts.join('<span class="meta-sep">·</span>')}
        `;
      }

      if (extraBox) {
        const curPostObj = (STATE.all_posts || STATE.posts || []).find(x => x.id === ACTIVE_DOC_ID) || {};
        const angle = ($('docAngleNote')?.value || '').trim();
        const notes = ($('docNotes')?.value || '').trim();
        const handoff = String(($('docHandoffNote')?.value || curPostObj.handoff_note || '')).trim();
        const purl = ($('docPostUrl')?.value || '').trim();
        const refTxt = _formatPostRef(curPostObj, prof);
        const lines = [];
        if (handoff) lines.push(`<div><strong style="color:#e9d5ff;">🤖 Bàn giao / Đề xuất ảnh Anti:</strong> ${esc(handoff)}</div>`);
        if (angle) lines.push(`<div><strong style="color:#c4b5fd;">🎯 Định hướng:</strong> ${esc(angle)}</div>`);
        if (notes) lines.push(`<div><strong style="color:#fcd34d;">📌 Ghi chú duyệt:</strong> ${esc(notes)}</div>`);
        if (purl) lines.push(`<div><strong style="color:#6ee7b7;">🔗 Đã đăng tại:</strong> <a href="${esc(purl)}" target="_blank" style="color:#93c5fd;">${esc(purl)}</a></div>`);
        if (ACTIVE_DOC_ID && curPostObj.status !== 'posted') {
          lines.push(`<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:2px;flex-wrap:wrap;"><span style="font-size:11px;color:var(--text-dim);">Cần đổi ảnh Eagle, chỉnh chữ hoặc nhờ Anti xếp lại lịch:</span><div style="display:flex;gap:6px;flex-wrap:wrap;"><button type="button" class="btn-notion" style="padding:2px 8px;font-size:11px;color:#93c5fd;" onclick="copyAntiReschedulePrompt('${esc(ACTIVE_DOC_ID)}', event)">📅 Copy lệnh Anti đổi lịch</button><button type="button" class="btn-notion" style="padding:2px 8px;font-size:11px;color:#e9d5ff;" onclick="copyFixCommandForAnti('${esc(ACTIVE_DOC_ID)}', event)">🤖 Copy lệnh sửa ${esc(refTxt)}</button></div></div>`);
        }
        extraBox.style.display = lines.length ? 'flex' : 'none';
        extraBox.innerHTML = lines.join('');
      }
    }

    window.copyFixCommandForAnti = async (postId, ev = null) => {
      if (ev) ev.stopPropagation();
      const p = (STATE.all_posts || STATE.posts || []).find(x => x.id === postId);
      if (!p) return;
      const prof = (STATE.profiles || []).find(x => x.id === p.profile_id);
      const refTxt = _formatPostRef(p, prof);
      const msg = `Sửa / chọn lại ảnh từ Eagle cho bài ${refTxt} (${p.title || 'Facebook'}): `;
      try {
        await navigator.clipboard.writeText(msg);
        toast(`🤖 Đã copy lệnh kèm mã ${refTxt} — dán sang Anti trên máy Mac để xử lý ảnh/nội dung!`);
      } catch (_) {
        toast(`Mã gửi Anti: ${refTxt}`);
      }
    };

    function updateDocStudioBadges() {
      const pid = $('docProfile')?.value || '';
      const prof = (STATE.profiles || []).find(x => x.id === pid);
      const { channel_id: chId, platform: platCode } = _extractChannelAndPlatformFromSelect();
      const ch = (prof?.channels || []).find(c => c.id === chId);
      const plat = (platCode || 'fb').toUpperCase();
      const onlineDev = (STATE.devices || []).find(d => d.profile_id === pid && d.is_online);
      const curPost = (STATE.all_posts || STATE.posts || []).find(x => x.id === ACTIVE_DOC_ID);
      const postRef = _formatPostRef(curPost || {}, prof);

      if ($('docHeaderRefPill')) $('docHeaderRefPill').textContent = postRef;

      if ($('docStudioTargetBadge')) {
        const chName = ch ? _compactChannelName(ch.name, 28) : plat;
        const targetLabel = `${prof ? prof.name : pid} → ${chName}${onlineDev ? ` · 🟢 ${getDeviceMachineName(onlineDev)}` : ''}`;
        const targetFull = `${prof ? prof.name : pid} → ${ch ? ch.name : plat}${onlineDev ? ` · 🟢 ${getDeviceMachineName(onlineDev)}` : ''}`;
        $('docStudioTargetBadge').textContent = targetLabel;
        $('docStudioTargetBadge').setAttribute('data-tip', targetFull);
      }
      _syncAutoDocFormat();
      renderDocReadonlyInfoBar();
    }

    function populateSidePeek(p) {
      $('docProfile').innerHTML = STATE.profiles.map(pr => `<option value="${esc(pr.id)}" ${pr.id === p.profile_id ? 'selected' : ''}>${esc(pr.name)}</option>`).join('');
      $('docProfile').value = p.profile_id || '';
      populateChannelSelect(p.profile_id, p.channel_id || '', p.platform || 'fb');
      const synced = _extractChannelAndPlatformFromSelect();
      $('docPlatform').value = synced.platform || p.platform || 'fb';
      $('docAssignee').innerHTML = '<option value="">-- Chưa phân công --</option>' + (STATE.users || []).map(u => `<option value="${esc(u.id)}" ${u.id === p.assignee_id ? 'selected' : ''}>${esc(u.display_name)} (${esc(u.role)})</option>`).join('');
      $('docAssignee').value = p.assignee_id || '';
      $('docTitle').value = p.title || '';
      $('docPillar').value = p.pillar || 'knowledge';
      $('docFormat').value = p.post_format || 'single_image';
      $('docDate').value = p.scheduled_date || '';
      $('docTime').value = p.scheduled_time || '09:00';
      $('docStatus').value = p.status || 'draft';
      $('docOwnerAgent').value = p.owner_agent || 'human';
      if ($('docAngleNote')) $('docAngleNote').value = p.angle_note || '';
      if ($('docNextActor')) $('docNextActor').value = p.next_actor || (p.status === 'posted' ? 'done' : 'human');
      if ($('docHandoffNote')) $('docHandoffNote').value = p.handoff_note || '';
      if ($('docOpsHandoff')) $('docOpsHandoff').value = p.ops_handoff || '';
      $('docCaption').value = p.caption || '';
      $('docImagePath').value = p.image_path || '';
      $('docEagleId').value = p.eagle_id || '';
      $('docNotes').value = p.notes || '';
      $('docPostUrl').value = p.post_url || '';

      // Keep extra drawer closed by default unless there is an active review note to read
      DOC_PROPS_COLLAPSED = !(p.notes && String(p.notes).trim());
      if ($('docPropsGridWrap')) $('docPropsGridWrap').style.display = DOC_PROPS_COLLAPSED ? 'none' : 'grid';
      if ($('btnToggleDocProps')) $('btnToggleDocProps').textContent = DOC_PROPS_COLLAPSED ? '⋯ Ghi chú / Mở rộng' : 'Ẩn mở rộng ▴';

      CURRENT_DOC_MEDIA = Array.isArray(p.media) ? [...p.media] : [];
      const rawPm = (p.platform_meta && typeof p.platform_meta === 'object') ? p.platform_meta : {};
      CURRENT_DOC_PLATFORM_META = {
        ...rawPm,
        thread_parts: Array.isArray(rawPm.thread_parts) ? [...rawPm.thread_parts] : [],
        thread_part_media: Array.isArray(rawPm.thread_part_media) ? rawPm.thread_part_media.map(slot => Array.isArray(slot) ? [...slot] : []) : [],
        topic_tag: String(rawPm.topic_tag || ''),
        first_comment: String(rawPm.first_comment || ''),
        video_script: String(rawPm.video_script || ''),
        slide_notes: Array.isArray(rawPm.slide_notes) ? [...rawPm.slide_notes] : [],
        photo_brief: String(rawPm.photo_brief || ''),
        layout_preset: String(rawPm.layout_preset || ''),
        format_style: String(rawPm.format_style || ''),
      };
      ACTIVE_MEDIA_IDX = 0;
      MOB_SIM_STATE.expanded.studio = false;
      MOB_SIM_STATE.slideIdx.studio = 0;
      delete MOB_SIM_STATE.presetOverride.studio;
      if ($('docEagleLinkInput')) $('docEagleLinkInput').value = '';
      setStudioRightMode(MOB_SIM_STATE.studioRightMode || 'phone', false);
      renderDocMediaGallery();
      renderDocPlatformNativeBlocks();
      populateDocSkillDropdown($('docPlatform').value || 'fb');
      renderDocRevisions(p);
      updateCharCounter();
      updateDocStudioBadges();
      updateStudioMobileSimulator();
      loadPostComments(p.id);
      requestAnimationFrame(() => autoSizeDocTextareas());
    }

    let CURRENT_DOC_PLATFORM_META = { thread_parts: [], first_comment: '', video_script: '', slide_notes: [] };
    let _nativeMetaSaveTimer = null;

    function _scheduleNativeMetaSave() {
      clearTimeout(_nativeMetaSaveTimer);
      _nativeMetaSaveTimer = setTimeout(autoSaveDoc, 600);
    }

    function renderDocPlatformNativeBlocks() {
      const pre = $('docPlatformPreMount');
      const post = $('docPlatformPostMount');
      const lbl = $('docMainContentLabel');
      const ta = $('docCaption');
      const plat = $('docPlatform')?.value || 'fb';
      if (!pre || !post) return;

      pre.style.display = 'none';
      pre.innerHTML = '';
      post.style.display = 'none';
      post.innerHTML = '';

      if (plat === 'threads') {
        if (lbl) lbl.textContent = 'Tầng 1';
        if (ta) {
          ta.style.minHeight = '105px';
          ta.placeholder = 'Nội dung mở đầu Tầng 1 (tối đa 500 ký tự)...';
        }
        const parts = Array.isArray(CURRENT_DOC_PLATFORM_META.thread_parts) ? CURRENT_DOC_PLATFORM_META.thread_parts : [];
        const partMediaArr = Array.isArray(CURRENT_DOC_PLATFORM_META.thread_part_media) ? CURRENT_DOC_PLATFORM_META.thread_part_media : [];
        post.style.display = 'flex';
        post.innerHTML = `
          <div style="display:flex;align-items:center;gap:10px;padding:8px 12px;background:rgba(255,255,255,0.025);border:1px solid var(--border-subtle);border-radius:8px;">
            <span style="font-size:12px;font-weight:600;color:var(--text-muted);white-space:nowrap;">Chủ đề</span>
            <input class="brand-input" style="flex:1;font-size:13px;padding:5px 8px;background:transparent;border:none;" value="${esc(CURRENT_DOC_PLATFORM_META.topic_tag || '')}" placeholder="VD: Skincare, Phục hồi da, Dược mỹ phẩm (không dấu #)..." oninput="onNativeMetaFieldInput('topic_tag', this.value)">
          </div>
          <div style="display:flex;flex-direction:column;gap:10px;">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
              <span style="font-size:12.5px;font-weight:600;color:var(--text-muted);">Chuỗi nối tiếp (${parts.length} tầng)</span>
              <button type="button" class="btn-notion" style="padding:3px 9px;font-size:11.5px;color:#93c5fd;" onclick="addThreadChainPart()">+ Thêm tầng</button>
            </div>
            ${parts.length ? parts.map((txt, idx) => {
              const len = String(txt || '').length;
              const over = len > 500;
              const pMedias = Array.isArray(partMediaArr[idx]) ? partMediaArr[idx] : [];
              const thumbsHtml = pMedias.map((m, mIdx) => {
                const u = m.thumb_url || m.url || '';
                const playU = m.url || u;
                const isV = m.type === 'video' || /\.(mp4|mov|webm|m4v)(\?|$)/i.test(playU);
                return `
                  <div style="position:relative;width:104px;height:104px;border-radius:7px;overflow:hidden;border:1px solid var(--border);background:#090b10;display:flex;align-items:center;justify-content:center;">
                    ${isV ? `<video src="${esc(playU)}" muted preload="metadata" style="max-width:100%;max-height:100%;object-fit:contain;"></video>` : `<img src="${esc(u)}" alt="" style="max-width:100%;max-height:100%;object-fit:contain;cursor:zoom-in;" onclick="openMediaLightbox('${esc(playU)}', '${esc(m.filename || '')}')">`}
                    <button type="button" onclick="removeThreadPartMedia(${idx}, ${mIdx})" style="position:absolute;top:2px;right:2px;background:rgba(0,0,0,0.75);color:#fca5a5;border:none;border-radius:4px;font-size:10px;padding:0 4px;cursor:pointer;">✕</button>
                  </div>
                `;
              }).join('');
              return `
                <div class="thread-chain-item" style="background:rgba(255,255,255,0.02);border:1px solid var(--border-subtle);border-radius:9px;padding:10px 12px;gap:7px;">
                  <div style="display:flex;align-items:center;justify-content:space-between;font-size:12px;gap:6px;">
                    <span style="font-weight:600;color:var(--text-muted);">Tầng ${idx + 2}</span>
                    <span style="display:inline-flex;align-items:center;gap:8px;">
                      <label class="btn-notion" style="padding:2px 7px;font-size:11px;color:var(--text-muted);cursor:pointer;margin:0;border-color:transparent;background:transparent;">
                        + Ảnh
                        <input type="file" accept="image/*,video/*" multiple style="display:none;" onchange="uploadThreadPartMediaFiles(${idx}, this.files)">
                      </label>
                      <span id="threadPartCount_${idx}" style="font-size:11px;font-family:ui-monospace,monospace;color:${over ? '#f87171' : 'var(--text-dim)'};">${len}/500</span>
                      <button type="button" class="btn-notion" style="padding:1px 6px;font-size:11px;color:var(--text-dim);border-color:transparent;background:transparent;" onclick="removeThreadChainPart(${idx})" title="Xóa tầng này">✕</button>
                    </span>
                  </div>
                  <textarea class="native-block-textarea" rows="3" placeholder="Nội dung Tầng ${idx + 2} (≤ 500 ký tự)..." oninput="onThreadPartInput(${idx}, this.value); autoSizeTextarea(this)">${esc(txt || '')}</textarea>
                  ${pMedias.length ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:4px;">${thumbsHtml}</div>` : ''}
                </div>
              `;
            }).join('') : `<div style="font-size:12px;color:var(--text-dim);">Bài Threads đơn 1 tầng. Bấm <b>+ Thêm tầng nối tiếp</b> nếu muốn tách chuỗi kiến thức 2-4 tầng.</div>`}
          </div>
        `;
      } else if (plat === 'tiktok') {
        pre.style.display = 'flex';
        pre.innerHTML = `
          <div class="native-block-card">
            <div class="native-block-head">
              <span>🎬 KỊCH BẢN QUAY / LỜI THOẠI &amp; CHỮ TRÊN VIDEO (DÀNH CHO DUYỆT CLIP)</span>
              <span style="font-size:10.5px;color:var(--text-dim);">Không đổ vào ô Caption TikTok</span>
            </div>
            <textarea class="native-block-textarea" rows="6" placeholder="0-3s Hook trên màn hình / Lời thoại cảnh 1, cảnh 2, CTA cuối video..." oninput="onNativeMetaFieldInput('video_script', this.value)">${esc(CURRENT_DOC_PLATFORM_META.video_script || '')}</textarea>
          </div>
        `;
        if (lbl) lbl.textContent = '📝 CAPTION ĐĂNG TIKTOK & HASHTAG SEO (CHỈ PHẦN NÀY ĐỔ VÀO TIKTOK STUDIO)';
        if (ta) {
          ta.style.minHeight = '160px';
          ta.placeholder = 'Mô tả ngắn 2-3 dòng + bộ Hashtag SEO chuẩn ngành...';
        }
      } else if (plat === 'fb') {
        if (lbl) lbl.textContent = '📘 NỘI DUNG BÀI ĐĂNG FACEBOOK PAGE';
        if (ta) {
          ta.style.minHeight = '260px';
          ta.placeholder = 'Nội dung bài viết Facebook (2 dòng đầu dưới 125 ký tự để giữ người đọc trước nút Xem thêm; không gắn link trực tiếp)...';
        }
        const synced = _extractChannelAndPlatformFromSelect();
        const prof = (STATE.profiles || []).find(x => x.id === ($('docProfile')?.value || ''));
        const fbChs = (prof?.channels || []).filter(c => c.platform === 'fb' && c.active !== false);
        const ch = fbChs.find(c => c.id === synced.channel_id) || fbChs[0] || null;
        const hasApi = Boolean(ch && ch.has_token && ch.page_id);
        const hasVid = CURRENT_DOC_MEDIA.some(m => m && (m.type === 'video' || /\.(mp4|mov|webm|m4v)(\?|$)/i.test(m.url || m.filename || '')));
        const asFeedVid = Boolean(CURRENT_DOC_PLATFORM_META.as_feed_video);
        const customThumb = String(CURRENT_DOC_PLATFORM_META.thumb_url || '').trim();

        if (hasVid) {
          pre.style.display = 'flex';
          pre.innerHTML = `
            <div class="native-block-card" style="border-color:rgba(96,165,250,0.3);background:rgba(30,41,59,0.36);gap:9px;">
              <div class="native-block-head">
                <span>🎬 CẤU HÌNH ĐĂNG VIDEO / REELS (CHUẨN META BUSINESS)</span>
                <span style="font-size:10.5px;color:#93c5fd;">Graph API v25.0</span>
              </div>
              <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
                <div class="mp-seg">
                  <button type="button" class="mp-seg-btn ${!asFeedVid ? 'active' : ''}" onclick="setStudioFbVideoPublishMode(false)">🎬 Facebook Reels (9:16 · Ăn đề xuất)</button>
                  <button type="button" class="mp-seg-btn ${asFeedVid ? 'active' : ''}" onclick="setStudioFbVideoPublishMode(true)">📺 Video Bài viết thường (/videos)</button>
                </div>
                <div style="display:flex;align-items:center;gap:6px;">
                  <label class="btn-notion" style="padding:4px 9px;font-size:11.2px;cursor:pointer;margin:0;">
                    🖼️ ${customThumb ? 'Đổi ảnh bìa' : 'Tải ảnh bìa (Thumbnail)'}
                    <input type="file" accept="image/*" style="display:none;" onchange="uploadStudioCustomVideoThumb(this.files)">
                  </label>
                  ${customThumb ? `<button type="button" class="btn-notion danger" style="padding:3px 7px;font-size:11px;" onclick="clearStudioCustomVideoThumb()" title="Gỡ ảnh bìa">✕</button>` : ''}
                </div>
              </div>
              ${asFeedVid ? `
                <input class="brand-input" style="font-size:12.5px;padding:6px 10px;" value="${esc(CURRENT_DOC_PLATFORM_META.video_title || '')}" placeholder="Tiêu đề Video hiển thị trên Facebook Watch / Desktop (tùy chọn)..." oninput="onNativeMetaFieldInput('video_title', this.value)">
              ` : ''}
            </div>
          `;
        }

        post.style.display = 'flex';
        post.innerHTML = `
          <div class="native-block-card">
            <div class="native-block-head">
              <span>💬 BÌNH LUẬN ĐẦU TIÊN (FIRST COMMENT CHỨA LINK — CHỐNG BÓP REACH)</span>
              <span style="font-size:10.5px;color:${hasApi ? '#6ee7b7' : '#93c5fd'};">${hasApi ? '⚡ Server Xeon tự bắn cùng Graph API' : 'Tự copy sẵn khi đổ Chrome'}</span>
            </div>
            <textarea id="fbFirstCommentTa" class="native-block-textarea" rows="2" placeholder="VD: Đặt lịch soi da chuẩn y khoa tại đây nha chị: https://zalo.me/..." oninput="onNativeMetaFieldInput('first_comment', this.value)">${esc(CURRENT_DOC_PLATFORM_META.first_comment || '')}</textarea>
            <div id="fbReachGuardStrip" style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-top:4px;"></div>
          </div>
        `;
        _updateFbSidePeekPreview();
      } else if (plat === 'ig') {
        if (lbl) lbl.textContent = '📸 CAPTION ĐĂNG INSTAGRAM & HASHTAG';
        if (ta) {
          ta.style.minHeight = '260px';
          ta.placeholder = 'Caption Instagram súc tích + Hashtag...';
        }
        const slideCnt = Math.max(CURRENT_DOC_MEDIA.length, (CURRENT_DOC_PLATFORM_META.slide_notes || []).length, 1);
        const curIdx = Math.min(ACTIVE_MEDIA_IDX, slideCnt - 1);
        const curSlideNote = (CURRENT_DOC_PLATFORM_META.slide_notes || [])[curIdx] || '';
        post.style.display = 'flex';
        post.innerHTML = `
          <div class="native-block-card">
            <div class="native-block-head">
              <span>🗂️ CHỮ TRÊN ẢNH SLIDE #${curIdx + 1}/${slideCnt} (ĐỒNG BỘ THEO SLIDE ĐANG CHỌN BÊN PHẢI)</span>
              <span style="font-size:10.5px;color:var(--text-dim);">Bấm ảnh nhỏ bên phải để chuyển Slide</span>
            </div>
            <textarea class="native-block-textarea" rows="2" placeholder="Nội dung chữ thiết kế trên Slide #${curIdx + 1}..." oninput="onIgSlideNoteInput(${curIdx}, this.value)">${esc(curSlideNote)}</textarea>
          </div>
        `;
      } else {
        if (lbl) lbl.textContent = 'NỘI DUNG BÀI VIẾT CHI TIẾT';
        if (ta) {
          ta.style.minHeight = '420px';
          ta.placeholder = 'Nội dung bài viết...';
        }
      }
    }

    window.addThreadChainPart = () => {
      if (!Array.isArray(CURRENT_DOC_PLATFORM_META.thread_parts)) CURRENT_DOC_PLATFORM_META.thread_parts = [];
      if (!Array.isArray(CURRENT_DOC_PLATFORM_META.thread_part_media)) CURRENT_DOC_PLATFORM_META.thread_part_media = [];
      CURRENT_DOC_PLATFORM_META.thread_parts.push('');
      CURRENT_DOC_PLATFORM_META.thread_part_media.push([]);
      renderDocPlatformNativeBlocks();
      updateStudioMobileSimulator();
      _scheduleNativeMetaSave();
    };

    window.removeThreadChainPart = idx => {
      if (!Array.isArray(CURRENT_DOC_PLATFORM_META.thread_parts)) return;
      CURRENT_DOC_PLATFORM_META.thread_parts.splice(idx, 1);
      if (Array.isArray(CURRENT_DOC_PLATFORM_META.thread_part_media)) {
        CURRENT_DOC_PLATFORM_META.thread_part_media.splice(idx, 1);
      }
      renderDocPlatformNativeBlocks();
      updateStudioMobileSimulator();
      _scheduleNativeMetaSave();
    };

    async function _normalizeMacUploadFileForServer(file) {
      // Automatically convert iPhone/Mac .HEIC/.HEIF images to high-quality .JPG (92%) in the Mac browser
      // before uploading to Xeon so Meta Facebook Graph API `/photos` always accepts them 100%!
      try {
        if (!file || !file.name) return file;
        const lower = file.name.toLowerCase();
        const isHeic = lower.endsWith('.heic') || lower.endsWith('.heif') || file.type === 'image/heic' || file.type === 'image/heif';
        if (!isHeic || typeof document === 'undefined') return file;
        let bmp = null;
        if (typeof createImageBitmap === 'function') {
          try { bmp = await createImageBitmap(file); } catch (_) { bmp = null; }
        }
        let width = bmp ? bmp.width : 0;
        let height = bmp ? bmp.height : 0;
        let drawSource = bmp;
        let objUrl = '';
        if (!drawSource && typeof Image !== 'undefined' && typeof URL !== 'undefined') {
          objUrl = URL.createObjectURL(file);
          const img = await new Promise((resolve, reject) => {
            const el = new Image();
            el.onload = () => resolve(el);
            el.onerror = reject;
            el.src = objUrl;
          });
          drawSource = img;
          width = img.naturalWidth || img.width;
          height = img.naturalHeight || img.height;
        }
        if (!drawSource || !width || !height) {
          if (objUrl) URL.revokeObjectURL(objUrl);
          return file;
        }
        const canvas = document.createElement('canvas');
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext('2d');
        ctx.fillStyle = '#ffffff';
        ctx.fillRect(0, 0, width, height);
        ctx.drawImage(drawSource, 0, 0, width, height);
        if (bmp && typeof bmp.close === 'function') bmp.close();
        if (objUrl) URL.revokeObjectURL(objUrl);
        const jpgBlob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.92));
        if (!jpgBlob || !jpgBlob.size) return file;
        const newName = file.name.replace(/\.(heic|heif)$/i, '') + '.jpg';
        return new File([jpgBlob], newName, { type: 'image/jpeg' });
      } catch (_) {
        return file;
      }
    }

    window.uploadThreadPartMediaFiles = async (partIdx, fileList) => {
      if (!fileList || !fileList.length) return;
      const fd = new FormData();
      for (const f of fileList) {
        const normFile = await _normalizeMacUploadFileForServer(f);
        fd.append('files', normFile);
      }
      toast(`⏳ Đang tải media lên Server Xeon (Tầng ${partIdx + 2})...`);
      try {
        const res = await req('/api/media/upload', { method: 'POST', body: fd });
        if (!Array.isArray(CURRENT_DOC_PLATFORM_META.thread_part_media)) CURRENT_DOC_PLATFORM_META.thread_part_media = [];
        while (CURRENT_DOC_PLATFORM_META.thread_part_media.length <= partIdx) CURRENT_DOC_PLATFORM_META.thread_part_media.push([]);
        CURRENT_DOC_PLATFORM_META.thread_part_media[partIdx].push(...(res.items || []));
        renderDocPlatformNativeBlocks();
        updateStudioMobileSimulator();
        _scheduleNativeMetaSave();
        toast(`✅ Đã gắn ${(res.items || []).length} media vào Tầng ${partIdx + 2}!`);
      } catch (e) { toast(e.message); }
    };

    window.removeThreadPartMedia = (partIdx, mediaIdx) => {
      if (!Array.isArray(CURRENT_DOC_PLATFORM_META.thread_part_media)) return;
      const slot = CURRENT_DOC_PLATFORM_META.thread_part_media[partIdx];
      if (!Array.isArray(slot)) return;
      slot.splice(mediaIdx, 1);
      renderDocPlatformNativeBlocks();
      updateStudioMobileSimulator();
      _scheduleNativeMetaSave();
    };

    window.onThreadPartInput = (idx, val) => {
      if (!Array.isArray(CURRENT_DOC_PLATFORM_META.thread_parts)) CURRENT_DOC_PLATFORM_META.thread_parts = [];
      CURRENT_DOC_PLATFORM_META.thread_parts[idx] = val;
      const cntEl = $(`threadPartCount_${idx}`);
      if (cntEl) {
        const len = String(val || '').length;
        cntEl.textContent = `${len}/500 kt`;
        cntEl.style.color = len > 500 ? '#f87171' : 'var(--text-dim)';
      }
      updateStudioMobileSimulator();
      _scheduleNativeMetaSave();
    };

    window.onNativeMetaFieldInput = (field, val) => {
      CURRENT_DOC_PLATFORM_META[field] = val;
      if (field === 'first_comment' && typeof _updateFbSidePeekPreview === 'function') {
        _updateFbSidePeekPreview();
      }
      updateStudioMobileSimulator();
      _scheduleNativeMetaSave();
    };

    // =========================================================================
    // AUTHENTIC MULTI-PLATFORM SMARTPHONE SIMULATOR ENGINE
    // (Facebook Feed Grids 1V/1S/2A/2H/3B/3T/4A/4C + First Comment, Reels/TikTok 9:16,
    //  Threads Multi-Tier Connected Timeline, Instagram Swipeable Carousel)
    // =========================================================================
    const MOB_SIM_STATE = {
      theme: 'light',
      studioRightMode: 'phone', // 'phone' | 'desktop' | 'files'
      modalDevice: 'mobile', // 'mobile' | 'desktop'
      composerDevice: 'mobile', // 'mobile' | 'desktop'
      showSafeScript: true,
      expanded: {},
      slideIdx: {},
      presetOverride: {},
      mediaRatios: {},
      modalPostId: '',
      modalListIds: [],
    };

    const _FB_MOBILE_PRESETS = {
      '1V': { label: '1V · Dọc 4:5', cells: 1 },
      '1S': { label: '1S · Vuông 1:1', cells: 1 },
      '1L': { label: '1L · Ngang', cells: 1 },
      '2A': { label: '2A · 2 Cột dọc', cells: 2 },
      '2H': { label: '2H · 2 Tầng ngang', cells: 2 },
      '3B': { label: '3B · 1 Dọc + 2 Vuông', cells: 3 },
      '3T': { label: '3T · 1 Ngang + 2 Dưới', cells: 3 },
      '4A': { label: '4A · Lưới 2×2', cells: 4 },
      '4C': { label: '4C · 1 Dọc + 3 Phải', cells: 4 },
      'REELS': { label: '🎬 Reels 9:16', cells: 1 },
    };

    function _fbPresetFromCountAndRatio(cnt, ratio) {
      if (cnt <= 0) return 'NONE';
      const r = Number(ratio || 0);
      if (cnt === 1) {
        if (r >= 1.2) return '1L';
        if (r >= 0.92) return '1S';
        return '1V';
      }
      if (cnt === 2) return (r >= 1.12) ? '2H' : '2A';
      if (cnt === 3) return (r >= 1.12) ? '3T' : '3B';
      return (r > 0 && r < 0.86) ? '4C' : '4A';
    }

    window.onSimFbImgLoaded = (imgEl, totalMediaCount) => {
      if (!imgEl || !imgEl.naturalWidth || !imgEl.naturalHeight) return;
      const r = imgEl.naturalWidth / imgEl.naturalHeight;
      const srcKey = imgEl.getAttribute('src') || '';
      if (srcKey) MOB_SIM_STATE.mediaRatios[srcKey] = r;
      const gridEl = imgEl.closest('.msim-fb-grid');
      if (!gridEl) return;
      const ideal = _fbPresetFromCountAndRatio(Number(totalMediaCount || 1), r);
      if (ideal && ideal !== 'NONE') {
        gridEl.className = `msim-fb-grid preset-${ideal}`;
      }
    };

    function _resolveSimMediaItems(mediaArr, fallbackImagePath = '') {
      const out = [];
      const seen = new Set();
      (Array.isArray(mediaArr) ? mediaArr : []).forEach(m => {
        if (!m) return;
        const thumb = _resolveMediaThumbSrc(m);
        const play = _resolveMediaPlayableSrc(m);
        const src = play || thumb;
        if (!src || seen.has(src)) return;
        seen.add(src);
        const isVid = m.type === 'video' || /\.(mp4|mov|webm|m4v)(\?|$)/i.test(play || m.filename || '');
        const w = Number(m.width || 0);
        const h = Number(m.height || 0);
        if (w > 0 && h > 0) {
          MOB_SIM_STATE.mediaRatios[thumb || play] = w / h;
          MOB_SIM_STATE.mediaRatios[play || thumb] = w / h;
        }
        out.push({
          thumb: thumb || play,
          play: play || thumb,
          isVid,
          ratio: (w > 0 && h > 0) ? (w / h) : (MOB_SIM_STATE.mediaRatios[thumb || play] || MOB_SIM_STATE.mediaRatios[play || thumb] || 0),
          filename: String(m.filename || m.name || m.eagle_id || 'Media'),
          duration: _fmtDuration(m.duration),
          eagleLink: m.eagle_link || (m.eagle_id ? `eagle://item/${m.eagle_id}` : ''),
        });
      });
      if (!out.length && fallbackImagePath) {
        const u = _safeRawMediaUrl(fallbackImagePath);
        if (u) {
          out.push({
            thumb: u,
            play: u,
            isVid: /\.(mp4|mov|webm|m4v)(\?|$)/i.test(u),
            filename: 'Media',
            duration: '',
            eagleLink: '',
          });
        }
      }
      return out;
    }

    function _inferMobileLayoutPreset(plat, postFormat, pm, mediaItems) {
      if (plat === 'tiktok') return 'REELS';
      if (!mediaItems.length) {
        return postFormat === 'video_reels' && plat === 'fb' && !(pm && pm.as_feed_video) ? 'REELS' : 'NONE';
      }
      if (postFormat === 'video_reels' || (mediaItems.length === 1 && mediaItems[0].isVid)) {
        if (plat === 'fb') return (pm && pm.as_feed_video) ? '1V' : 'REELS';
      }
      const firstM = mediaItems[0] || {};
      const firstFn = String(firstM.filename || '');
      const fnMatch = firstFn.match(/(?:^|[_\-\s])(1V|1S|1L|2A|2H|3B|3T|4A|4C)(?:[_\-\s.]|$)/i);
      if (fnMatch) {
        const matched = fnMatch[1].toUpperCase();
        if ((_FB_MOBILE_PRESETS[matched]?.cells || 1) === Math.min(mediaItems.length, 4)) return matched;
      }
      const knownRatio = firstM.ratio || MOB_SIM_STATE.mediaRatios[firstM.thumb] || MOB_SIM_STATE.mediaRatios[firstM.play] || 0;
      if (knownRatio > 0) {
        return _fbPresetFromCountAndRatio(mediaItems.length, knownRatio);
      }
      if (mediaItems.length === 1 && /1080x1080|1x1|square/i.test(firstFn)) return '1S';
      return _fbPresetFromCountAndRatio(mediaItems.length, 0);
    }

    function _computeMobileFold(rawText, maxChars = 125, maxLines = 3) {
      const full = String(rawText || '').replace(/\r\n/g, '\n');
      const trimmed = full.trimEnd();
      if (!trimmed) return { folded: false, head: '', full: '' };
      let cut = trimmed;
      let folded = false;
      const lines = trimmed.split('\n');
      if (lines.length > maxLines) {
        cut = lines.slice(0, maxLines).join('\n');
        folded = true;
      }
      if (cut.length > maxChars) {
        let slice = cut.slice(0, maxChars);
        const lastSpace = Math.max(slice.lastIndexOf(' '), slice.lastIndexOf('\n'));
        if (lastSpace > Math.floor(maxChars * 0.62)) slice = slice.slice(0, lastSpace);
        cut = slice;
        folded = true;
      }
      cut = cut.trimEnd();
      return { folded: folded && cut.length < trimmed.length, head: cut, full: trimmed };
    }

    function _formatSocialRichHtml(rawText, accentColor = '#2563eb') {
      const safe = esc(String(rawText || ''));
      return safe
        .replace(/(https?:\/\/[^\s<]+)/g, `<span style="color:${accentColor};text-decoration:none;">$1</span>`)
        .replace(/(^|[\s\n])(#[^\s#.,!?;:()[\]{}"'&<>]+)/g, `$1<span style="color:${accentColor};font-weight:500;">$2</span>`)
        .replace(/(^|[\s\n])(@[a-zA-Z0-9._]+)/g, `$1<span style="color:${accentColor};font-weight:600;">$2</span>`);
    }

    function _avatarInitials(nameStr) {
      const clean = String(nameStr || 'KH').replace(/^@/, '').trim();
      const parts = clean.split(/[\s._-]+/).filter(Boolean);
      if (parts.length >= 2) return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
      return clean.slice(0, 2).toUpperCase() || 'KH';
    }

    function _simStatusBarHtml() {
      return `
        <div class="msim-statusbar">
          <span style="min-width:44px;">9:41</span>
          <div class="msim-island"></div>
          <span style="min-width:44px;display:inline-flex;align-items:center;justify-content:flex-end;gap:4px;">
            <svg width="13" height="10" viewBox="0 0 16 12" fill="currentColor"><rect x="1" y="8" width="2.4" height="4" rx="0.7"/><rect x="4.8" y="5.6" width="2.4" height="6.4" rx="0.7"/><rect x="8.6" y="3" width="2.4" height="9" rx="0.7"/><rect x="12.4" y="0.5" width="2.4" height="11.5" rx="0.7"/></svg>
            <svg width="18" height="10" viewBox="0 0 22 11" fill="none"><rect x="0.7" y="1" width="18" height="9" rx="2.4" stroke="currentColor" stroke-width="1.2" opacity="0.7"/><rect x="2.2" y="2.5" width="14" height="6" rx="1.2" fill="currentColor"/><path d="M20 3.8v3.4a1.5 1.5 0 0 0 0-3.4Z" fill="currentColor" opacity="0.6"/></svg>
          </span>
        </div>
      `;
    }

    function _renderSimMediaCellHtml(item, extraCount = 0, slotIdx = 0, isDark = false, totalMediaCount = 1) {
      if (!item) return '';
      if (item.isVid) {
        return `
          <div class="msim-fb-cell" onclick="event.stopPropagation()">
            <video src="${esc(item.play)}" ${item.thumb && item.thumb !== item.play ? `poster="${esc(item.thumb)}"` : ''} controls playsinline muted preload="metadata"></video>
            ${extraCount > 0 ? `<div class="msim-more-overlay">+${extraCount}</div>` : ''}
          </div>
        `;
      }
      const onLoadAttr = slotIdx === 0 ? `onload="onSimFbImgLoaded(this, ${Number(totalMediaCount || 1)})"` : '';
      return `
        <div class="msim-fb-cell" onclick="event.stopPropagation(); openMediaLightbox('${esc(item.play)}', '${esc(item.filename)}')" title="Bấm để phóng to ảnh gốc">
          <img src="${esc(item.thumb || item.play)}" alt="${esc(item.filename)}" loading="lazy" ${onLoadAttr}
            onerror="this.style.display='none'; if(this.nextElementSibling) this.nextElementSibling.style.display='flex';">
          <div style="display:none;width:100%;height:100%;align-items:center;justify-content:center;flex-direction:column;padding:10px;text-align:center;font-size:10.5px;color:#94a3b8;background:#141824;">
            <span>🦅 ${esc(_compactChannelName(item.filename, 22))}</span>
          </div>
          ${extraCount > 0 ? `<div class="msim-more-overlay">+${extraCount}</div>` : ''}
        </div>
      `;
    }

    function _buildMobilePhoneSimulatorHtml(spec) {
      const ctxKey = String(spec.ctxKey || 'studio');
      const plat = String(spec.platform || 'fb').toLowerCase();
      const postFormat = String(spec.postFormat || 'single_image');
      const pm = (spec.platformMeta && typeof spec.platformMeta === 'object') ? spec.platformMeta : {};
      const channelName = String(spec.channelName || spec.profileName || 'Nhà Thuốc Khải Hoàn').trim();
      const handleRaw = String(spec.handle || channelName).trim();
      const cleanHandle = handleRaw.startsWith('@')
        ? handleRaw.slice(1)
        : handleRaw.toLowerCase().replace(/[^a-z0-9._]/g, '').slice(0, 26) || 'khaihoan.skincare';
      const title = String(spec.title || '').trim();
      const caption = String(spec.caption || '');
      const firstComment = String(pm.first_comment || '').trim();
      const videoScript = String(pm.video_script || '').trim();
      const topicTag = String(pm.topic_tag || '').trim().replace(/^#/, '');
      const mediaItems = _resolveSimMediaItems(spec.media || [], spec.imagePath || '');
      const preset = _inferMobileLayoutPreset(plat, postFormat, pm, mediaItems);
      const isImmersive = plat === 'tiktok' || (plat === 'fb' && preset === 'REELS');
      const isDark = false;
      const isExpanded = Boolean(MOB_SIM_STATE.expanded[ctxKey]);
      const initials = _avatarInitials(channelName);
      const toolbarHtml = '';

      // -----------------------------------------------------------------------
      // MODE 1: TIKTOK & FACEBOOK REELS (IMMERSIVE 9:16 VERTICAL)
      // -----------------------------------------------------------------------
      if (isImmersive) {
        const firstM = mediaItems[0] || null;
        const fold = _computeMobileFold(caption, 88, 2);
        const shownCap = (!fold.folded || isExpanded) ? fold.full : fold.head;
        const hookOverlayText = (videoScript || '').trim().split('\n').slice(0, 3).join('\n').slice(0, 140);
        let stageMediaHtml = '';
        if (firstM && firstM.isVid) {
          stageMediaHtml = `<video src="${esc(firstM.play)}" ${firstM.thumb && firstM.thumb !== firstM.play ? `poster="${esc(firstM.thumb)}"` : ''} controls playsinline loop muted preload="metadata" style="width:100%;height:100%;object-fit:cover;display:block;"></video>`;
        } else if (firstM) {
          stageMediaHtml = `<img src="${esc(firstM.thumb || firstM.play)}" alt="" style="width:100%;height:100%;object-fit:cover;display:block;" onclick="openMediaLightbox('${esc(firstM.play)}','${esc(firstM.filename)}')">`;
        } else {
          stageMediaHtml = `
            <div style="width:100%;height:100%;background:radial-gradient(circle at 50% 35%, #1e293b 0%, #090b10 75%);display:flex;flex-direction:column;align-items:center;justify-content:center;padding:24px;text-align:center;color:#94a3b8;gap:8px;">
              <div style="width:52px;height:52px;border-radius:16px;background:rgba(255,255,255,0.07);display:flex;align-items:center;justify-content:center;font-size:24px;">🎬</div>
              <div style="font-size:13px;font-weight:700;color:#e2e8f0;">Khung Video Dọc 9:16</div>
              <div style="font-size:11.2px;color:#94a3b8;line-height:1.45;">Bấm <b>Tải ảnh</b> hoặc <b>Kho Eagle</b> để gắn clip <code>.mp4</code> / ảnh bìa kiểm tra vùng an toàn (Safe Zone).</div>
            </div>
          `;
        }

        return `
          ${toolbarHtml}
          <div class="msim-chassis">
            <div class="msim-screen theme-immersive" style="aspect-ratio:9/16;max-height:605px;">
              ${_simStatusBarHtml()}
              <div style="position:absolute;top:36px;left:0;right:0;z-index:3;display:flex;align-items:center;justify-content:center;gap:14px;font-size:12.5px;font-weight:700;text-shadow:0 1px 4px rgba(0,0,0,0.75);pointer-events:none;">
                ${plat === 'tiktok'
                  ? `<span style="opacity:0.65;">Đang Follow</span><span style="border-bottom:2px solid #fff;padding-bottom:2px;">Dành cho bạn</span>`
                  : `<span style="font-size:14px;">Reels</span>`}
              </div>

              <div style="position:relative;width:100%;height:100%;overflow:hidden;background:#000;">
                ${stageMediaHtml}

                ${MOB_SIM_STATE.showSafeScript && hookOverlayText ? `
                  <div style="position:absolute;top:86px;left:18px;right:64px;z-index:3;pointer-events:none;display:flex;flex-direction:column;gap:4px;">
                    <span style="align-self:flex-start;font-size:9.5px;font-weight:700;letter-spacing:0.04em;text-transform:uppercase;background:rgba(245,158,11,0.92);color:#111827;padding:2px 6px;border-radius:4px;">Kịch bản / Chữ 0-3s</span>
                    <div style="background:rgba(0,0,0,0.58);backdrop-filter:blur(4px);border:1px solid rgba(255,255,255,0.18);border-radius:10px;padding:8px 10px;font-size:12.2px;font-weight:700;line-height:1.38;color:#ffffff;white-space:pre-wrap;text-shadow:0 1px 2px rgba(0,0,0,0.8);">${esc(hookOverlayText)}</div>
                  </div>
                ` : ''}

                <!-- Right Floating Action Rail -->
                <div style="position:absolute;right:10px;bottom:76px;z-index:3;display:flex;flex-direction:column;align-items:center;gap:14px;color:#fff;text-shadow:0 1px 3px rgba(0,0,0,0.7);pointer-events:none;">
                  <div style="position:relative;width:38px;height:38px;border-radius:50%;background:linear-gradient(135deg,#2563eb,#7c3aed);border:1.5px solid #fff;display:flex;align-items:center;justify-content:center;font-size:12px;font-weight:800;">
                    ${esc(initials)}
                    <span style="position:absolute;bottom:-6px;width:16px;height:16px;border-radius:50%;background:#fe2c55;color:#fff;font-size:11px;display:flex;align-items:center;justify-content:center;font-weight:800;">+</span>
                  </div>
                  <div style="display:flex;flex-direction:column;align-items:center;gap:2px;font-size:10.5px;font-weight:600;">
                    <svg width="24" height="24" viewBox="0 0 24 24" fill="rgba(255,255,255,0.95)"><path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z"/></svg>
                    <span>1,4K</span>
                  </div>
                  <div style="display:flex;flex-direction:column;align-items:center;gap:2px;font-size:10.5px;font-weight:600;">
                    <svg width="23" height="23" viewBox="0 0 24 24" fill="rgba(255,255,255,0.95)"><path d="M20 2H4c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h14l4 4V4c0-1.1-.9-2-2-2z"/></svg>
                    <span>68</span>
                  </div>
                  <div style="display:flex;flex-direction:column;align-items:center;gap:2px;font-size:10.5px;font-weight:600;">
                    <svg width="23" height="23" viewBox="0 0 24 24" fill="rgba(255,255,255,0.95)"><path d="M18 16.08c-.76 0-1.44.3-1.96.77L8.91 12.7c.05-.23.09-.46.09-.7s-.04-.47-.09-.7l7.05-4.11c.54.5 1.25.81 2.04.81 1.66 0 3-1.34 3-3s-1.34-3-3-3-3 1.34-3 3c0 .24.04.47.09.7L8.04 9.81C7.5 9.31 6.79 9 6 9c-1.66 0-3 1.34-3 3s1.34 3 3 3c.79 0 1.5-.31 2.04-.81l7.12 4.16c-.05.21-.08.43-.08.65 0 1.61 1.31 2.92 2.92 2.92s2.92-1.31 2.92-2.92-1.31-2.92-2.92-2.92z"/></svg>
                    <span>Chia sẻ</span>
                  </div>
                </div>

                <!-- Bottom Safe-Zone Caption & Audio -->
                <div style="position:absolute;left:0;right:0;bottom:0;z-index:2;padding:38px 56px 20px 13px;background:linear-gradient(180deg,transparent 0%,rgba(0,0,0,0.68) 45%,rgba(0,0,0,0.9) 100%);display:flex;flex-direction:column;gap:5px;">
                  <div style="display:flex;align-items:center;gap:6px;">
                    <strong style="font-size:13.2px;color:#fff;">${plat === 'tiktok' ? `@${esc(cleanHandle)}` : esc(channelName)}</strong>
                    ${plat === 'fb' ? `<span style="font-size:10.5px;border:1px solid rgba(255,255,255,0.55);border-radius:5px;padding:1px 6px;font-weight:600;">Theo dõi</span>` : ''}
                  </div>
                  <div style="font-size:12.3px;line-height:1.38;color:rgba(255,255,255,0.93);white-space:pre-wrap;word-break:break-word;max-height:${isExpanded ? '180px' : 'none'};overflow-y:${isExpanded ? 'auto' : 'visible'};">${shownCap ? _formatSocialRichHtml(shownCap, '#93c5fd') : '<span style="opacity:0.6;">(Chưa nhập caption...)</span>'}${fold.folded ? ` <button type="button" onclick="toggleMobileSimExpand('${esc(ctxKey)}')" style="background:none;border:none;color:#ffffff;font-weight:700;font-size:12px;cursor:pointer;padding:0;">${isExpanded ? 'Ẩn bớt' : '… xem thêm'}</button>` : ''}</div>
                  <div style="font-size:11px;color:rgba(255,255,255,0.8);display:flex;align-items:center;gap:5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
                    <span>♫</span>
                    <span>Âm thanh gốc — ${esc(channelName)}</span>
                  </div>
                </div>
              </div>
              <div class="msim-homebar-wrap"><div class="msim-homebar"></div></div>
            </div>
          </div>
        `;
      }

      // -----------------------------------------------------------------------
      // MODE 2: THREADS MOBILE (CONNECTED MULTI-TIER TIMELINE)
      // -----------------------------------------------------------------------
      if (plat === 'threads') {
        const bgApp = isDark ? '#101010' : '#ffffff';
        const fgMain = isDark ? '#f3f5f7' : '#000000';
        const fgSub = isDark ? '#777777' : '#999999';
        const lineCol = isDark ? '#2c2c2e' : '#e5e5ea';
        const accent = isDark ? '#60a5fa' : '#0095f6';
        const extraParts = Array.isArray(pm.thread_parts) ? pm.thread_parts : [];
        const partMedias = Array.isArray(pm.thread_part_media) ? pm.thread_part_media : [];
        const tiers = [
          { text: caption, media: mediaItems },
          ...extraParts.map((txt, idx) => ({
            text: String(txt || ''),
            media: _resolveSimMediaItems(Array.isArray(partMedias[idx]) ? partMedias[idx] : []),
          })),
        ];

        const tiersHtml = tiers.map((tier, idx) => {
          const isLast = idx === tiers.length - 1;
          const charLen = tier.text.length;
          const isOver = charLen > 500;
          let tierMediaHtml = '';
          if (tier.media.length === 1) {
            const m = tier.media[0];
            tierMediaHtml = m.isVid
              ? `<div style="margin-top:8px;border-radius:12px;overflow:hidden;border:1px solid ${lineCol};background:#000;"><video src="${esc(m.play)}" ${m.thumb ? `poster="${esc(m.thumb)}"` : ''} controls playsinline muted preload="metadata" style="width:100%;max-height:280px;object-fit:cover;display:block;"></video></div>`
              : `<div style="margin-top:8px;border-radius:12px;overflow:hidden;border:1px solid ${lineCol};cursor:zoom-in;" onclick="openMediaLightbox('${esc(m.play)}','${esc(m.filename)}')"><img src="${esc(m.thumb || m.play)}" alt="" style="width:100%;max-height:290px;object-fit:cover;display:block;"></div>`;
          } else if (tier.media.length > 1) {
            tierMediaHtml = `
              <div style="margin-top:8px;display:flex;gap:6px;overflow-x:auto;padding-bottom:3px;">
                ${tier.media.map(m => m.isVid
                  ? `<div style="flex:0 0 185px;height:220px;border-radius:11px;overflow:hidden;border:1px solid ${lineCol};background:#000;"><video src="${esc(m.play)}" controls playsinline muted preload="metadata" style="width:100%;height:100%;object-fit:cover;"></video></div>`
                  : `<div style="flex:0 0 185px;height:220px;border-radius:11px;overflow:hidden;border:1px solid ${lineCol};cursor:zoom-in;" onclick="openMediaLightbox('${esc(m.play)}','${esc(m.filename)}')"><img src="${esc(m.thumb || m.play)}" alt="" style="width:100%;height:100%;object-fit:cover;display:block;"></div>`
                ).join('')}
              </div>
            `;
          }

          return `
            <div style="display:flex;gap:10px;padding:${idx === 0 ? '12px' : '4px'} 14px ${isLast ? '14px' : '8px'};">
              <div style="display:flex;flex-direction:column;align-items:center;width:34px;flex-shrink:0;">
                <div style="width:32px;height:32px;border-radius:50%;background:linear-gradient(135deg,#111827,#374151);color:#fff;font-size:11.5px;font-weight:700;display:flex;align-items:center;justify-content:center;border:1px solid ${lineCol};">${esc(initials)}</div>
                ${!isLast ? `<div style="width:2px;flex:1;min-height:22px;background:${lineCol};margin-top:6px;border-radius:2px;"></div>` : ''}
              </div>
              <div style="flex:1;min-width:0;padding-bottom:${isLast ? '0' : '6px'};">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
                  <div style="display:flex;align-items:center;gap:4px;min-width:0;flex-wrap:wrap;">
                    <strong style="font-size:13.2px;color:${fgMain};letter-spacing:-0.01em;">${esc(cleanHandle)}</strong>
                    ${idx === 0 && topicTag ? `<span style="font-size:12.2px;color:${accent};font-weight:600;">› ${esc(topicTag)}</span>` : ''}
                  </div>
                  <div style="display:inline-flex;align-items:center;gap:6px;flex-shrink:0;">
                    <span style="font-size:10px;font-family:ui-monospace,monospace;padding:1px 5px;border-radius:4px;background:${isOver ? 'rgba(239,68,68,0.16)' : (isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.05)')};color:${isOver ? '#ef4444' : fgSub};">${charLen}/500</span>
                    <span style="font-size:11.5px;color:${fgSub};">1m</span>
                  </div>
                </div>
                <div style="margin-top:4px;font-size:13.5px;line-height:1.45;color:${fgMain};white-space:pre-wrap;word-break:break-word;">${tier.text ? _formatSocialRichHtml(tier.text, accent) : `<span style="color:${fgSub};">(Chưa nhập nội dung Tầng ${idx + 1}...)</span>`}</div>
                ${tierMediaHtml}
                <div style="display:flex;align-items:center;gap:16px;margin-top:10px;color:${fgMain};opacity:0.82;">
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M12 20.5s-7.5-4.6-9.3-9C1.4 8.3 3.4 4.5 7 4.5c2.1 0 3.7 1.1 5 2.8 1.3-1.7 2.9-2.8 5-2.8 3.6 0 5.6 3.8 4.3 7-1.8 4.4-9.3 9-9.3 9z"/></svg>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M17 1l4 4-4 4"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/><path d="M7 23l-4-4 4-4"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/></svg>
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>
                </div>
              </div>
            </div>
          `;
        }).join('');

        return `
          ${toolbarHtml}
          <div class="msim-chassis">
            <div class="msim-screen ${isDark ? 'theme-dark' : 'theme-light'}" style="background:${bgApp};color:${fgMain};">
              <div style="background:${bgApp};color:${fgMain};">${_simStatusBarHtml().replace('class="msim-statusbar"', `class="msim-statusbar" style="background:${bgApp};color:${fgMain};"`)}</div>
              <div style="display:flex;align-items:center;justify-content:space-between;padding:6px 14px 9px;border-bottom:1px solid ${lineCol};background:${bgApp};">
                <span style="font-size:13px;color:${fgSub};">‹ Quay lại</span>
                <strong style="font-size:16px;font-weight:800;letter-spacing:-0.03em;">@</strong>
                <span style="font-size:14px;color:${fgMain};">•••</span>
              </div>
              <div class="msim-viewport" style="background:${bgApp};">
                ${tiersHtml}
              </div>
              <div class="msim-homebar-wrap" style="background:${bgApp};"><div class="msim-homebar"></div></div>
            </div>
          </div>
        `;
      }

      // -----------------------------------------------------------------------
      // MODE 3: INSTAGRAM MOBILE (INTERACTIVE 1/N CAROUSEL + SLIDE NOTES)
      // -----------------------------------------------------------------------
      if (plat === 'ig') {
        const bgCard = isDark ? '#000000' : '#ffffff';
        const fgMain = isDark ? '#f5f5f5' : '#111827';
        const fgSub = isDark ? '#a8a8a8' : '#737373';
        const borderCol = isDark ? '#262626' : '#efefef';
        const accent = isDark ? '#60a5fa' : '#00376b';
        const slideNotes = Array.isArray(pm.slide_notes) ? pm.slide_notes : [];
        const totalSlides = Math.max(mediaItems.length, slideNotes.filter(Boolean).length, 1);
        const curIdx = Math.max(0, Math.min(Number(MOB_SIM_STATE.slideIdx[ctxKey] || 0), totalSlides - 1));
        const curM = mediaItems[curIdx] || null;
        const curNote = String(slideNotes[curIdx] || '').trim();
        const fold = _computeMobileFold(caption, 95, 2);
        const shownCap = (!fold.folded || isExpanded) ? fold.full : fold.head;

        let slideVisualHtml = '';
        if (curM && curM.isVid) {
          slideVisualHtml = `<video src="${esc(curM.play)}" ${curM.thumb ? `poster="${esc(curM.thumb)}"` : ''} controls playsinline muted preload="metadata" style="width:100%;height:100%;object-fit:cover;display:block;"></video>`;
        } else if (curM) {
          slideVisualHtml = `<img src="${esc(curM.thumb || curM.play)}" alt="" style="width:100%;height:100%;object-fit:cover;display:block;cursor:zoom-in;" onclick="openMediaLightbox('${esc(curM.play)}','${esc(curM.filename)}')">`;
        } else {
          slideVisualHtml = `
            <div style="width:100%;height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:22px;text-align:center;background:${isDark ? '#121212' : '#fafafa'};color:${fgSub};gap:6px;">
              <span style="font-size:24px;">📸</span>
              <strong style="font-size:12.5px;color:${fgMain};">Slide #${curIdx + 1}/${totalSlides}</strong>
              <span style="font-size:11px;">${curNote ? esc(curNote) : 'Chưa gắn ảnh cho Slide này'}</span>
            </div>
          `;
        }

        return `
          ${toolbarHtml}
          <div class="msim-chassis">
            <div class="msim-screen ${isDark ? 'theme-dark' : 'theme-light'}" style="background:${bgCard};color:${fgMain};">
              ${_simStatusBarHtml()}
              <div style="display:flex;align-items:center;justify-content:space-between;padding:7px 14px;border-bottom:1px solid ${borderCol};background:${bgCard};">
                <strong style="font-size:15px;font-weight:800;letter-spacing:-0.02em;">Instagram</strong>
                <span style="font-size:11.5px;color:${fgSub};">Bài viết</span>
              </div>
              <div class="msim-viewport" style="background:${bgCard};">
                <div style="display:flex;align-items:center;justify-content:space-between;padding:9px 12px;">
                  <div style="display:flex;align-items:center;gap:9px;">
                    <div style="padding:2px;border-radius:50%;background:linear-gradient(45deg,#f09433,#e6683c,#dc2743,#cc2366,#bc1888);">
                      <div style="width:30px;height:30px;border-radius:50%;background:#18181b;color:#fff;font-size:11px;font-weight:700;display:flex;align-items:center;justify-content:center;border:2px solid ${bgCard};">${esc(initials)}</div>
                    </div>
                    <div>
                      <div style="font-size:12.8px;font-weight:700;color:${fgMain};line-height:1.2;">${esc(cleanHandle)}</div>
                      <div style="font-size:10.8px;color:${fgSub};">${esc(channelName)}</div>
                    </div>
                  </div>
                  <span style="font-size:14px;color:${fgMain};">•••</span>
                </div>

                <div style="position:relative;width:100%;aspect-ratio:4/5;background:#111;overflow:hidden;">
                  ${slideVisualHtml}
                  ${totalSlides > 1 ? `
                    <span style="position:absolute;top:10px;right:10px;background:rgba(0,0,0,0.7);color:#fff;font-size:11px;font-weight:600;padding:3px 8px;border-radius:999px;">${curIdx + 1}/${totalSlides}</span>
                    ${curIdx > 0 ? `<button type="button" onclick="stepMobileSimSlide('${esc(ctxKey)}', -1, ${totalSlides})" style="position:absolute;left:8px;top:50%;transform:translateY(-50%);width:26px;height:26px;border-radius:50%;border:none;background:rgba(255,255,255,0.85);color:#111;font-weight:800;cursor:pointer;">‹</button>` : ''}
                    ${curIdx < totalSlides - 1 ? `<button type="button" onclick="stepMobileSimSlide('${esc(ctxKey)}', 1, ${totalSlides})" style="position:absolute;right:8px;top:50%;transform:translateY(-50%);width:26px;height:26px;border-radius:50%;border:none;background:rgba(255,255,255,0.85);color:#111;font-weight:800;cursor:pointer;">›</button>` : ''}
                  ` : ''}
                  ${curNote && curM ? `<div style="position:absolute;left:10px;right:10px;bottom:10px;background:rgba(0,0,0,0.68);color:#fff;font-size:11px;padding:6px 9px;border-radius:8px;line-height:1.35;">🗂️ Chữ trên ảnh: ${esc(curNote)}</div>` : ''}
                </div>

                <div style="display:flex;align-items:center;justify-content:space-between;padding:10px 12px 6px;">
                  <div style="display:flex;align-items:center;gap:14px;">
                    <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M12 20.5s-7.5-4.6-9.3-9C1.4 8.3 3.4 4.5 7 4.5c2.1 0 3.7 1.1 5 2.8 1.3-1.7 2.9-2.8 5-2.8 3.6 0 5.6 3.8 4.3 7-1.8 4.4-9.3 9-9.3 9z"/></svg>
                    <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg>
                    <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>
                  </div>
                  ${totalSlides > 1 ? `<div style="display:flex;gap:4px;">${Array.from({ length: Math.min(totalSlides, 8) }, (_, i) => `<span style="width:6px;height:6px;border-radius:50%;background:${i === curIdx ? '#0095f6' : (isDark ? '#444' : '#d4d4d4')};"></span>`).join('')}</div>` : '<span></span>'}
                  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>
                </div>

                <div style="padding:2px 12px 14px;font-size:12.8px;line-height:1.44;color:${fgMain};white-space:pre-wrap;word-break:break-word;">
                  <strong style="margin-right:5px;">${esc(cleanHandle)}</strong>${shownCap ? _formatSocialRichHtml(shownCap, accent) : `<span style="color:${fgSub};">(Chưa nhập caption...)</span>`}${fold.folded ? ` <button type="button" onclick="toggleMobileSimExpand('${esc(ctxKey)}')" style="background:none;border:none;color:${fgSub};font-size:12.2px;cursor:pointer;padding:0;">${isExpanded ? 'thu gọn' : '… xem thêm'}</button>` : ''}
                </div>
              </div>
              <div class="msim-homebar-wrap" style="background:${bgCard};"><div class="msim-homebar"></div></div>
            </div>
          </div>
        `;
      }

      // -----------------------------------------------------------------------
      // MODE 4: FACEBOOK MOBILE FEED (TRUE PHOTO GRIDS + 125-CHAR FOLD + FIRST COMMENT)
      // -----------------------------------------------------------------------
      const bgFeed = isDark ? '#18191a' : '#f0f2f5';
      const bgCard = isDark ? '#242526' : '#ffffff';
      const fgMain = isDark ? '#e4e6eb' : '#050505';
      const fgSub = isDark ? '#b0b3b8' : '#65676b';
      const divider = isDark ? '#393a3b' : '#ced0d4';
      const commentBg = isDark ? '#3a3b3c' : '#f0f2f5';
      const linkCol = isDark ? '#58a6ff' : '#1877f2';

      const fold = _computeMobileFold(caption, 125, 3);
      const shownCap = (!fold.folded || isExpanded) ? fold.full : fold.head;

      let fbMediaHtml = '';
      if (preset !== 'NONE' && mediaItems.length > 0) {
        const targetCells = Math.min(mediaItems.length, (_FB_MOBILE_PRESETS[preset] || { cells: 1 }).cells);
        const cells = [];
        for (let i = 0; i < targetCells; i += 1) {
          const item = mediaItems[i] || null;
          const extra = (i === targetCells - 1 && mediaItems.length > targetCells) ? (mediaItems.length - targetCells) : 0;
          cells.push(_renderSimMediaCellHtml(item, extra, i, isDark, mediaItems.length));
        }
        fbMediaHtml = `<div class="msim-fb-grid preset-${esc(preset)}">${cells.join('')}</div>`;
      } else if (!caption.trim()) {
        fbMediaHtml = `
          <div style="margin:0 12px 10px;padding:18px 12px;border:1px dashed ${divider};border-radius:10px;text-align:center;font-size:11.5px;color:${fgSub};">
            Chưa có nội dung hoặc ảnh. Gõ chữ bên trái hoặc tải ảnh để xem bài hiển thị trực tiếp trên màn hình điện thoại.
          </div>
        `;
      }

      const firstCommentHtml = firstComment ? `
        <div style="padding:8px 12px 12px;border-top:1px solid ${isDark ? 'rgba(255,255,255,0.08)' : '#ebedf0'};display:flex;gap:8px;align-items:flex-start;">
          <div style="width:28px;height:28px;border-radius:50%;background:linear-gradient(135deg,#1877f2,#2563eb);color:#fff;font-size:10.5px;font-weight:800;display:flex;align-items:center;justify-content:center;flex-shrink:0;margin-top:2px;">${esc(initials)}</div>
          <div style="flex:1;min-width:0;">
            <div style="background:${commentBg};border-radius:14px;padding:7px 11px;display:inline-block;max-width:100%;">
              <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;margin-bottom:2px;">
                <strong style="font-size:12px;color:${fgMain};line-height:1.25;">${esc(channelName)}</strong>
                <span style="font-size:9.8px;font-weight:700;padding:1px 5px;border-radius:4px;background:${isDark ? 'rgba(88,166,255,0.18)' : '#e7f3ff'};color:${linkCol};">Tác giả</span>
              </div>
              <div style="font-size:12.4px;line-height:1.4;color:${fgMain};white-space:pre-wrap;word-break:break-word;">${_formatSocialRichHtml(firstComment, linkCol)}</div>
            </div>
            <div style="display:flex;gap:12px;padding:3px 6px 0;font-size:10.8px;font-weight:600;color:${fgSub};">
              <span>Vừa xong</span>
              <span>Thích</span>
              <span>Phản hồi</span>
            </div>
          </div>
        </div>
      ` : '';

      return `
        ${toolbarHtml}
        <div class="msim-chassis">
          <div class="msim-screen ${isDark ? 'theme-dark' : 'theme-light'}">
            ${_simStatusBarHtml()}
            <!-- Facebook iOS App Bar -->
            <div style="display:flex;align-items:center;justify-content:space-between;padding:5px 14px 8px;background:${bgCard};border-bottom:1px solid ${isDark ? '#303031' : '#e4e6eb'};">
              <span style="font-size:19px;font-weight:800;letter-spacing:-0.03em;color:${isDark ? '#ffffff' : '#1877f2'};">facebook</span>
              <div style="display:flex;gap:7px;">
                <span style="width:27px;height:27px;border-radius:50%;background:${commentBg};display:inline-flex;align-items:center;justify-content:center;color:${fgMain};">
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><circle cx="11" cy="11" r="7"/><line x1="20" y1="20" x2="16.2" y2="16.2"/></svg>
                </span>
                <span style="width:27px;height:27px;border-radius:50%;background:${commentBg};display:inline-flex;align-items:center;justify-content:center;color:${fgMain};">
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2C6.48 2 2 6.15 2 11.26c0 2.91 1.45 5.51 3.72 7.21V22l3.4-1.87c.91.25 1.88.39 2.88.39 5.52 0 10-4.15 10-9.26S17.52 2 12 2zm1.06 12.47l-2.55-2.72-4.97 2.72 5.47-5.8 2.61 2.72 4.91-2.72-5.47 5.8z"/></svg>
                </span>
              </div>
            </div>

            <div class="msim-viewport" style="background:${bgFeed};padding:6px 0;">
              <div style="background:${bgCard};box-shadow:0 1px 2px rgba(0,0,0,0.08);">
                <!-- Post Author Header -->
                <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:8px;padding:10px 12px 8px;">
                  <div style="display:flex;align-items:center;gap:9px;min-width:0;flex:1;">
                    <div style="width:38px;height:38px;border-radius:50%;background:linear-gradient(135deg,#1877f2,#2563eb);color:#ffffff;font-weight:800;font-size:13.5px;display:flex;align-items:center;justify-content:center;flex-shrink:0;box-shadow:inset 0 0 0 1px rgba(0,0,0,0.08);">${esc(initials)}</div>
                    <div style="min-width:0;flex:1;">
                      <div style="font-size:13.6px;font-weight:700;color:${fgMain};line-height:1.26;word-break:break-word;">${esc(channelName)}</div>
                      <div style="font-size:11.2px;color:${fgSub};display:flex;align-items:center;gap:4px;margin-top:1px;">
                        <span>Vừa xong</span>
                        <span>·</span>
                        <svg width="11" height="11" viewBox="0 0 16 16" fill="currentColor" style="opacity:0.85;"><path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm4.8 6h-2.1a11.3 11.3 0 0 0-.8-3.5A5.5 5.5 0 0 1 12.8 7zM8 2.5c.7.9 1.3 2.6 1.5 4.5h-3C6.7 5.1 7.3 3.4 8 2.5zM3.2 7a5.5 5.5 0 0 1 2.9-3.5A11.3 11.3 0 0 0 5.3 7H3.2zm0 2h2.1c.1 1.3.4 2.5.8 3.5A5.5 5.5 0 0 1 3.2 9zm4.8 4.5c-.7-.9-1.3-2.6-1.5-4.5h3c-.2 1.9-.8 3.6-1.5 4.5zm1.9-1a11.3 11.3 0 0 0 .8-3.5h2.1a5.5 5.5 0 0 1-2.9 3.5z"/></svg>
                      </div>
                    </div>
                  </div>
                  <div style="display:flex;align-items:center;gap:10px;color:${fgSub};font-size:14px;padding-top:2px;flex-shrink:0;">
                    <span>•••</span>
                    <span>✕</span>
                  </div>
                </div>

                <!-- Post Caption with Authentic 125-char / 3-line Fold -->
                ${caption.trim() ? `
                  <div style="padding:0 12px 10px;font-size:13.8px;line-height:1.44;color:${fgMain};white-space:pre-wrap;word-break:break-word;">${_formatSocialRichHtml(shownCap, linkCol)}${fold.folded ? `${!isExpanded ? '… ' : '\n'}<button type="button" onclick="toggleMobileSimExpand('${esc(ctxKey)}')" style="background:none;border:none;color:${fgSub};font-weight:600;font-size:13.5px;cursor:pointer;padding:0;">${isExpanded ? 'Thu gọn' : 'Xem thêm'}</button>` : ''}</div>
                ` : ''}

                <!-- True Multi-Photo Grid -->
                ${fbMediaHtml}

                <!-- Reactions Summary & Native Action Bar -->
                <div style="padding:8px 12px 6px;display:flex;align-items:center;justify-content:space-between;font-size:11.8px;color:${fgSub};">
                  <div style="display:inline-flex;align-items:center;gap:4px;">
                    <span style="display:inline-flex;align-items:center;">
                      <span style="width:16px;height:16px;border-radius:50%;background:#1877f2;color:#fff;font-size:9px;display:inline-flex;align-items:center;justify-content:center;">👍</span>
                      <span style="width:16px;height:16px;border-radius:50%;background:#f02849;color:#fff;font-size:9px;display:inline-flex;align-items:center;justify-content:center;margin-left:-3px;">❤️</span>
                    </span>
                    <span>28</span>
                  </div>
                  <span>${firstComment ? '1 bình luận · ' : ''}2 lượt chia sẻ</span>
                </div>

                <div style="margin:0 12px;border-top:1px solid ${isDark ? 'rgba(255,255,255,0.09)' : '#ced0d4'};display:grid;grid-template-columns:1fr 1fr 1fr;padding:4px 0;">
                  <div style="display:flex;align-items:center;justify-content:center;gap:6px;padding:6px 4px;font-size:12.4px;font-weight:600;color:${fgSub};">
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 9V5a3 3 0 0 0-3-3l-4 9v11h11.28a2 2 0 0 0 2-1.7l1.38-9a2 2 0 0 0-2-2.3zM7 22H4a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2h3"/></svg>
                    <span>Thích</span>
                  </div>
                  <div style="display:flex;align-items:center;justify-content:center;gap:6px;padding:6px 4px;font-size:12.4px;font-weight:600;color:${fgSub};">
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
                    <span>Bình luận</span>
                  </div>
                  <div style="display:flex;align-items:center;justify-content:center;gap:6px;padding:6px 4px;font-size:12.4px;font-weight:600;color:${fgSub};">
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8"/><polyline points="16 6 12 2 8 6"/><line x1="12" y1="2" x2="12" y2="15"/></svg>
                    <span>Chia sẻ</span>
                  </div>
                </div>

                ${firstCommentHtml}
              </div>
            </div>
            <div class="msim-homebar-wrap"><div class="msim-homebar"></div></div>
          </div>
        </div>
      `;
    }

    function _buildDesktopSimulatorHtml(spec) {
      const ctxKey = String(spec.ctxKey || 'studio');
      const plat = String(spec.platform || 'fb').toLowerCase();
      const postFormat = String(spec.postFormat || 'single_image');
      const pm = (spec.platformMeta && typeof spec.platformMeta === 'object') ? spec.platformMeta : {};
      const channelName = String(spec.channelName || spec.profileName || 'Nhà Thuốc Khải Hoàn').trim();
      const handleRaw = String(spec.handle || channelName).trim();
      const cleanHandle = handleRaw.startsWith('@')
        ? handleRaw.slice(1)
        : handleRaw.toLowerCase().replace(/[^a-z0-9._]/g, '').slice(0, 26) || 'khaihoan.skincare';
      const title = String(pm.video_title || spec.title || '').trim();
      const caption = String(spec.caption || '');
      const firstComment = String(pm.first_comment || '').trim();
      const videoScript = String(pm.video_script || '').trim();
      const topicTag = String(pm.topic_tag || '').trim().replace(/^#/, '');
      const customThumb = _safeRawMediaUrl(pm.thumb_url || '');
      const mediaItems = _resolveSimMediaItems(spec.media || [], spec.imagePath || '').map((it, idx) => (
        idx === 0 && it.isVid && customThumb ? { ...it, thumb: customThumb } : it
      ));
      const preset = _inferMobileLayoutPreset(plat, postFormat, pm, mediaItems);
      const isImmersive = plat === 'tiktok' || (plat === 'fb' && preset === 'REELS' && !pm.as_feed_video);
      const isDark = false;
      const isExpanded = Boolean(MOB_SIM_STATE.expanded[ctxKey]);
      const initials = _avatarInitials(channelName);
      const toolbarHtml = '';

      const browserUrl = plat === 'tiktok'
        ? `tiktok.com/@${cleanHandle}/video`
        : (plat === 'threads'
            ? `threads.net/@${cleanHandle}`
            : (plat === 'ig'
                ? `instagram.com/${cleanHandle}`
                : (isImmersive ? 'facebook.com/reel/' : 'facebook.com/')));

      const browserHeadHtml = `
        <div class="dsim-browser-bar">
          <div class="dsim-traffic">
            <span class="dsim-dot" style="background:#ef4444;"></span>
            <span class="dsim-dot" style="background:#f59e0b;"></span>
            <span class="dsim-dot" style="background:#10b981;"></span>
          </div>
          <div class="dsim-urlbar">
            <span style="color:#34d399;">🔒</span>
            <span>https://www.${esc(browserUrl)}</span>
          </div>
        </div>
      `;

      // 1) DESKTOP REELS & TIKTOK WEB SPLIT STAGE (Left 9:16 Theater + Right Info/Comments Sidebar)
      if (isImmersive) {
        const bgRight = isDark ? '#242526' : '#ffffff';
        const fgMain = isDark ? '#e4e6eb' : '#050505';
        const fgSub = isDark ? '#b0b3b8' : '#65676b';
        const bdr = isDark ? '#3a3b3c' : '#e4e6eb';
        const cmtBg = isDark ? '#3a3b3c' : '#f0f2f5';
        const accent = isDark ? '#58a6ff' : '#1877f2';
        const firstM = mediaItems[0] || null;
        const hookOverlayText = (videoScript || '').trim().split('\n').slice(0, 3).join('\n').slice(0, 140);
        let stageHtml = '';
        if (firstM && firstM.isVid) {
          stageHtml = `<video src="${esc(firstM.play)}" ${firstM.thumb && firstM.thumb !== firstM.play ? `poster="${esc(firstM.thumb)}"` : ''} controls playsinline loop muted preload="metadata" style="width:100%;height:100%;object-fit:contain;background:#000;display:block;"></video>`;
        } else if (firstM) {
          stageHtml = `<img src="${esc(firstM.thumb || firstM.play)}" alt="" style="width:100%;height:100%;object-fit:contain;display:block;cursor:zoom-in;" onclick="openMediaLightbox('${esc(firstM.play)}','${esc(firstM.filename)}')">`;
        } else {
          stageHtml = `
            <div style="padding:22px;text-align:center;color:#94a3b8;font-size:11.5px;display:flex;flex-direction:column;align-items:center;gap:6px;">
              <span style="font-size:26px;">🎬</span>
              <strong style="color:#e2e8f0;">Khung Video Web 9:16</strong>
              <span>Tải clip .MP4/.MOV để xem bố cục máy tính</span>
            </div>
          `;
        }
        return `
          ${toolbarHtml}
          <div class="dsim-window" style="background:${bgRight};color:${fgMain};">
            ${browserHeadHtml}
            <div style="display:grid;grid-template-columns:minmax(205px,1fr) minmax(225px,1.08fr);min-height:420px;max-height:560px;">
              <div style="position:relative;background:#050508;display:flex;align-items:center;justify-content:center;overflow:hidden;">
                ${stageHtml}
                ${MOB_SIM_STATE.showSafeScript && hookOverlayText ? `
                  <div style="position:absolute;top:16px;left:12px;right:12px;pointer-events:none;">
                    <div style="background:rgba(0,0,0,0.62);border:1px solid rgba(255,255,255,0.2);border-radius:8px;padding:6px 9px;font-size:11.2px;font-weight:700;color:#fff;line-height:1.36;white-space:pre-wrap;">${esc(hookOverlayText)}</div>
                  </div>
                ` : ''}
              </div>
              <div style="display:flex;flex-direction:column;background:${bgRight};border-left:1px solid ${bdr};overflow-y:auto;">
                <div style="padding:12px 14px;border-bottom:1px solid ${bdr};display:flex;align-items:center;gap:9px;">
                  <div style="width:36px;height:36px;border-radius:50%;background:linear-gradient(135deg,#1877f2,#7c3aed);color:#fff;font-size:12px;font-weight:800;display:flex;align-items:center;justify-content:center;flex-shrink:0;">${esc(initials)}</div>
                  <div style="min-width:0;flex:1;">
                    <div style="font-size:13px;font-weight:700;color:${fgMain};line-height:1.25;">${plat === 'tiktok' ? `@${esc(cleanHandle)}` : esc(channelName)}</div>
                    <div style="font-size:11px;color:${fgSub};">Vừa xong · Công khai</div>
                  </div>
                </div>
                <div style="padding:12px 14px;font-size:13px;line-height:1.5;color:${fgMain};white-space:pre-wrap;word-break:break-word;border-bottom:1px solid ${bdr};">${caption.trim() ? _formatSocialRichHtml(caption, accent) : `<span style="color:${fgSub};">(Chưa nhập mô tả clip...)</span>`}</div>
                <div style="padding:8px 14px;display:flex;justify-content:space-around;font-size:11.8px;font-weight:600;color:${fgSub};border-bottom:1px solid ${bdr};">
                  <span>👍 Thích</span><span>💬 Bình luận</span><span>↗ Chia sẻ</span>
                </div>
                ${firstComment ? `
                  <div style="padding:11px 14px;display:flex;gap:8px;align-items:flex-start;">
                    <div style="width:26px;height:26px;border-radius:50%;background:#1877f2;color:#fff;font-size:10px;font-weight:800;display:flex;align-items:center;justify-content:center;flex-shrink:0;">${esc(initials)}</div>
                    <div style="background:${cmtBg};border-radius:12px;padding:7px 10px;font-size:12px;line-height:1.42;color:${fgMain};word-break:break-word;flex:1;min-width:0;">
                      <div style="font-weight:700;margin-bottom:2px;">${esc(channelName)} <span style="font-size:9.5px;color:${accent};font-weight:700;">· Tác giả</span></div>
                      <div>${_formatSocialRichHtml(firstComment, accent)}</div>
                    </div>
                  </div>
                ` : `<div style="padding:16px 14px;font-size:11.5px;color:${fgSub};">Chưa có bình luận đầu tiên (First Comment).</div>`}
              </div>
            </div>
          </div>
        `;
      }

      // 2) THREADS DESKTOP WEB (threads.net 620px clean column)
      if (plat === 'threads') {
        const bgApp = isDark ? '#101010' : '#fafafa';
        const bgCard = isDark ? '#181818' : '#ffffff';
        const fgMain = isDark ? '#f3f5f7' : '#000000';
        const fgSub = isDark ? '#777777' : '#8e8e93';
        const lineCol = isDark ? '#2c2c2e' : '#e5e5ea';
        const accent = isDark ? '#60a5fa' : '#0095f6';
        const extraParts = Array.isArray(pm.thread_parts) ? pm.thread_parts : [];
        const partMedias = Array.isArray(pm.thread_part_media) ? pm.thread_part_media : [];
        const tiers = [
          { text: caption, media: mediaItems },
          ...extraParts.map((txt, idx) => ({
            text: String(txt || ''),
            media: _resolveSimMediaItems(Array.isArray(partMedias[idx]) ? partMedias[idx] : []),
          })),
        ];
        return `
          ${toolbarHtml}
          <div class="dsim-window" style="background:${bgApp};color:${fgMain};">
            ${browserHeadHtml}
            <div class="dsim-viewport" style="padding:14px 18px;background:${bgApp};">
              <div style="background:${bgCard};border:1px solid ${lineCol};border-radius:14px;padding:12px 16px;">
                ${tiers.map((tier, idx) => {
                  const isLast = idx === tiers.length - 1;
                  return `
                    <div style="display:flex;gap:11px;padding:${idx === 0 ? '4px' : '8px'} 0;">
                      <div style="display:flex;flex-direction:column;align-items:center;width:36px;flex-shrink:0;">
                        <div style="width:34px;height:34px;border-radius:50%;background:#1f2937;color:#fff;font-size:11.5px;font-weight:700;display:flex;align-items:center;justify-content:center;">${esc(initials)}</div>
                        ${!isLast ? `<div style="width:2px;flex:1;min-height:18px;background:${lineCol};margin-top:6px;"></div>` : ''}
                      </div>
                      <div style="flex:1;min-width:0;">
                        <div style="display:flex;justify-content:space-between;font-size:13px;">
                          <div><strong style="color:${fgMain};">${esc(cleanHandle)}</strong>${idx === 0 && topicTag ? ` <span style="color:${accent};font-weight:600;">› ${esc(topicTag)}</span>` : ''}</div>
                          <span style="font-size:11px;color:${fgSub};">${tier.text.length}/500</span>
                        </div>
                        <div style="margin-top:4px;font-size:13.8px;line-height:1.5;color:${fgMain};white-space:pre-wrap;word-break:break-word;">${tier.text ? _formatSocialRichHtml(tier.text, accent) : `<span style="color:${fgSub};">(Chưa nhập Tầng ${idx + 1}...)</span>`}</div>
                        ${tier.media.length ? `<div style="margin-top:8px;display:grid;grid-template-columns:repeat(${Math.min(tier.media.length, 2)},1fr);gap:8px;">${tier.media.map(m => m.isVid ? `<video src="${esc(m.play)}" controls playsinline muted preload="metadata" style="width:100%;max-height:240px;border-radius:10px;background:#000;"></video>` : `<img src="${esc(m.thumb || m.play)}" alt="" style="width:100%;max-height:240px;object-fit:cover;border-radius:10px;cursor:zoom-in;" onclick="openMediaLightbox('${esc(m.play)}','${esc(m.filename)}')">`).join('')}</div>` : ''}
                      </div>
                    </div>
                  `;
                }).join('')}
              </div>
            </div>
          </div>
        `;
      }

      // 3) INSTAGRAM WEB DESKTOP (2-column split card)
      if (plat === 'ig') {
        const bgCard = isDark ? '#000000' : '#ffffff';
        const bgOuter = isDark ? '#121212' : '#fafafa';
        const fgMain = isDark ? '#f5f5f5' : '#111827';
        const fgSub = isDark ? '#a8a8a8' : '#737373';
        const bdr = isDark ? '#262626' : '#dbdbdb';
        const accent = isDark ? '#60a5fa' : '#00376b';
        const totalSlides = Math.max(mediaItems.length, 1);
        const curIdx = Math.max(0, Math.min(Number(MOB_SIM_STATE.slideIdx[ctxKey] || 0), totalSlides - 1));
        const curM = mediaItems[curIdx] || null;
        return `
          ${toolbarHtml}
          <div class="dsim-window" style="background:${bgOuter};color:${fgMain};">
            ${browserHeadHtml}
            <div style="padding:14px;background:${bgOuter};">
              <div style="display:grid;grid-template-columns:1.1fr 1fr;border:1px solid ${bdr};border-radius:8px;overflow:hidden;background:${bgCard};min-height:340px;">
                <div style="position:relative;background:#09090b;display:flex;align-items:center;justify-content:center;">
                  ${curM ? (curM.isVid ? `<video src="${esc(curM.play)}" controls playsinline muted style="width:100%;height:100%;max-height:420px;object-fit:contain;"></video>` : `<img src="${esc(curM.thumb || curM.play)}" alt="" style="width:100%;height:100%;max-height:420px;object-fit:cover;">`) : `<span style="color:${fgSub};font-size:12px;">Chưa gắn ảnh/clip</span>`}
                  ${totalSlides > 1 ? `
                    <span style="position:absolute;top:10px;right:10px;background:rgba(0,0,0,0.7);color:#fff;font-size:11px;padding:2px 8px;border-radius:99px;">${curIdx + 1}/${totalSlides}</span>
                    ${curIdx > 0 ? `<button type="button" onclick="stepMobileSimSlide('${esc(ctxKey)}', -1, ${totalSlides})" style="position:absolute;left:8px;top:50%;transform:translateY(-50%);width:26px;height:26px;border-radius:50%;border:none;background:rgba(255,255,255,0.85);cursor:pointer;">‹</button>` : ''}
                    ${curIdx < totalSlides - 1 ? `<button type="button" onclick="stepMobileSimSlide('${esc(ctxKey)}', 1, ${totalSlides})" style="position:absolute;right:8px;top:50%;transform:translateY(-50%);width:26px;height:26px;border-radius:50%;border:none;background:rgba(255,255,255,0.85);cursor:pointer;">›</button>` : ''}
                  ` : ''}
                </div>
                <div style="display:flex;flex-direction:column;border-left:1px solid ${bdr};">
                  <div style="padding:11px 13px;border-bottom:1px solid ${bdr};font-size:12.8px;font-weight:700;">${esc(cleanHandle)}</div>
                  <div style="padding:12px 13px;font-size:12.8px;line-height:1.48;white-space:pre-wrap;word-break:break-word;flex:1;overflow-y:auto;">${caption ? _formatSocialRichHtml(caption, accent) : `<span style="color:${fgSub};">(Chưa nhập caption...)</span>`}</div>
                </div>
              </div>
            </div>
          </div>
        `;
      }

      // 4) FACEBOOK WEB DESKTOP NEWS FEED CARD (500px-640px wide, ~260-char / 5-line fold, 16:9/grid video & photo support)
      const bgFeed = isDark ? '#18191a' : '#f0f2f5';
      const bgCard = isDark ? '#242526' : '#ffffff';
      const fgMain = isDark ? '#e4e6eb' : '#050505';
      const fgSub = isDark ? '#b0b3b8' : '#65676b';
      const divider = isDark ? '#3e4042' : '#ced0d4';
      const commentBg = isDark ? '#3a3b3c' : '#f0f2f5';
      const linkCol = isDark ? '#58a6ff' : '#1877f2';

      const fold = _computeMobileFold(caption, 260, 5);
      const shownCap = (!fold.folded || isExpanded) ? fold.full : fold.head;

      let deskMediaHtml = '';
      if (mediaItems.length === 1 && mediaItems[0].isVid) {
        const v = mediaItems[0];
        deskMediaHtml = `
          <div style="background:#000;width:100%;max-height:380px;display:flex;align-items:center;justify-content:center;overflow:hidden;">
            <video src="${esc(v.play)}" ${v.thumb && v.thumb !== v.play ? `poster="${esc(v.thumb)}"` : ''} controls playsinline muted preload="metadata" style="width:100%;max-height:380px;object-fit:contain;display:block;"></video>
          </div>
          ${title ? `<div style="padding:9px 16px;background:${isDark ? '#2d2f31' : '#f7f8fa'};border-bottom:1px solid ${isDark ? '#3a3b3c' : '#e4e6eb'};font-size:13.5px;font-weight:700;color:${fgMain};">${esc(title)}</div>` : ''}
        `;
      } else if (preset !== 'NONE' && mediaItems.length > 0) {
        const targetCells = Math.min(mediaItems.length, (_FB_MOBILE_PRESETS[preset] || { cells: 1 }).cells);
        const cells = [];
        for (let i = 0; i < targetCells; i += 1) {
          const item = mediaItems[i] || null;
          const extra = (i === targetCells - 1 && mediaItems.length > targetCells) ? (mediaItems.length - targetCells) : 0;
          cells.push(_renderSimMediaCellHtml(item, extra, i, isDark, mediaItems.length));
        }
        deskMediaHtml = `<div class="msim-fb-grid preset-${esc(preset)}">${cells.join('')}</div>`;
      } else if (!caption.trim()) {
        deskMediaHtml = `
          <div style="margin:0 16px 14px;padding:20px;border:1px dashed ${divider};border-radius:10px;text-align:center;font-size:12px;color:${fgSub};">
            Chưa có nội dung hoặc ảnh/clip. Soạn bài hoặc tải file lên để xem giao diện Facebook Web trên máy tính.
          </div>
        `;
      }

      return `
        ${toolbarHtml}
        <div class="dsim-window" style="background:${bgFeed};color:${fgMain};">
          ${browserHeadHtml}
          <!-- Facebook Web Top Bar -->
          <div style="display:flex;align-items:center;justify-content:space-between;padding:7px 16px;background:${bgCard};border-bottom:1px solid ${isDark ? '#393a3b' : '#dddfe2'};">
            <div style="display:flex;align-items:center;gap:8px;">
              <span style="width:28px;height:28px;border-radius:50%;background:#1877f2;color:#fff;font-weight:900;font-size:18px;display:inline-flex;align-items:center;justify-content:center;">f</span>
              <span style="padding:5px 12px;border-radius:99px;background:${commentBg};color:${fgSub};font-size:11.5px;">Tìm kiếm trên Facebook</span>
            </div>
            <div style="display:flex;gap:18px;color:${fgSub};font-size:12px;font-weight:600;">
              <span style="color:#1877f2;border-bottom:2px solid #1877f2;padding-bottom:4px;">Trang chủ</span>
              <span>Video</span>
              <span>Nhóm</span>
            </div>
          </div>

          <div class="dsim-viewport" style="background:${bgFeed};padding:14px 18px;">
            <div style="background:${bgCard};border-radius:10px;box-shadow:0 1px 3px rgba(0,0,0,0.14);border:1px solid ${isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)'};overflow:hidden;">
              <div style="display:flex;align-items:center;justify-content:space-between;padding:12px 16px 8px;">
                <div style="display:flex;align-items:center;gap:10px;min-width:0;">
                  <div style="width:40px;height:40px;border-radius:50%;background:linear-gradient(135deg,#1877f2,#2563eb);color:#fff;font-weight:800;font-size:14px;display:flex;align-items:center;justify-content:center;flex-shrink:0;">${esc(initials)}</div>
                  <div style="min-width:0;">
                    <div style="font-size:14.2px;font-weight:700;color:${fgMain};line-height:1.25;">${esc(channelName)}</div>
                    <div style="font-size:11.8px;color:${fgSub};margin-top:2px;">Vừa xong · 🌐 Công khai</div>
                  </div>
                </div>
                <span style="color:${fgSub};font-size:15px;">•••</span>
              </div>

              ${caption.trim() ? `
                <div style="padding:2px 16px 12px;font-size:14.5px;line-height:1.48;color:${fgMain};white-space:pre-wrap;word-break:break-word;">${_formatSocialRichHtml(shownCap, linkCol)}${fold.folded ? `${!isExpanded ? '… ' : '\n'}<button type="button" onclick="toggleMobileSimExpand('${esc(ctxKey)}')" style="background:none;border:none;color:${fgMain};font-weight:600;font-size:14px;cursor:pointer;padding:0;">${isExpanded ? 'Ẩn bớt' : 'Xem thêm'}</button>` : ''}</div>
              ` : ''}

              ${deskMediaHtml}

              <div style="padding:9px 16px;display:flex;justify-content:space-between;font-size:12.5px;color:${fgSub};">
                <span>👍❤️ 28</span>
                <span>${firstComment ? '1 bình luận · ' : ''}2 lượt chia sẻ</span>
              </div>

              <div style="margin:0 16px;border-top:1px solid ${divider};display:grid;grid-template-columns:1fr 1fr 1fr;padding:4px 0;font-size:13px;font-weight:600;color:${fgSub};text-align:center;">
                <div style="padding:6px;">👍 Thích</div>
                <div style="padding:6px;">💬 Bình luận</div>
                <div style="padding:6px;">↗ Chia sẻ</div>
              </div>

              ${firstComment ? `
                <div style="padding:10px 16px 14px;border-top:1px solid ${isDark ? 'rgba(255,255,255,0.08)' : '#ebedf0'};display:flex;gap:9px;align-items:flex-start;">
                  <div style="width:32px;height:32px;border-radius:50%;background:#1877f2;color:#fff;font-size:11px;font-weight:800;display:flex;align-items:center;justify-content:center;flex-shrink:0;">${esc(initials)}</div>
                  <div style="background:${commentBg};border-radius:16px;padding:8px 12px;max-width:100%;">
                    <div style="font-size:12.5px;font-weight:700;color:${fgMain};margin-bottom:2px;">${esc(channelName)} <span style="font-size:10px;color:${linkCol};">· Tác giả</span></div>
                    <div style="font-size:13px;line-height:1.42;color:${fgMain};white-space:pre-wrap;word-break:break-word;">${_formatSocialRichHtml(firstComment, linkCol)}</div>
                  </div>
                </div>
              ` : ''}
            </div>
          </div>
        </div>
      `;
    }

    function _buildSimulatorByDeviceHtml(spec, deviceMode = 'mobile') {
      const customThumb = _safeRawMediaUrl((spec?.platformMeta || {}).thumb_url || '');
      const enrichedSpec = customThumb
        ? {
            ...spec,
            media: (Array.isArray(spec.media) ? spec.media : []).map((m, i) => (
              i === 0 && (m?.type === 'video' || /\.(mp4|mov|webm|m4v)(\?|$)/i.test(m?.url || m?.filename || ''))
                ? { ...m, thumb_url: customThumb }
                : m
            )),
          }
        : spec;
      return deviceMode === 'desktop'
        ? _buildDesktopSimulatorHtml(enrichedSpec)
        : _buildMobilePhoneSimulatorHtml(enrichedSpec);
    }

    function _collectCurrentStudioSimSpec(ctxKey = 'studio') {
      const synced = _extractChannelAndPlatformFromSelect();
      const pid = $('docProfile')?.value || '';
      const prof = (STATE.profiles || []).find(x => x.id === pid);
      const plat = synced.platform || $('docPlatform')?.value || 'fb';
      const ch = (prof?.channels || []).find(c => c.id === synced.channel_id)
        || (prof?.channels || []).find(c => c.platform === plat && c.active !== false)
        || null;
      return {
        ctxKey,
        platform: plat,
        postFormat: $('docFormat')?.value || 'single_image',
        channelName: ch?.name || prof?.name || 'Nhà Thuốc Khải Hoàn',
        handle: ch?.handle || ch?.page_url || ch?.name || prof?.name || '',
        profileName: prof?.name || '',
        title: $('docTitle')?.value || '',
        caption: $('docCaption')?.value || '',
        imagePath: $('docImagePath')?.value || '',
        media: CURRENT_DOC_MEDIA || [],
        platformMeta: CURRENT_DOC_PLATFORM_META || {},
      };
    }

    function _collectPostSimSpec(p, ctxKey) {
      if (ACTIVE_DOC_ID && p && p.id === ACTIVE_DOC_ID && $('sidePeekDoc')?.classList.contains('open')) {
        return _collectCurrentStudioSimSpec(ctxKey);
      }
      const prof = (STATE.profiles || []).find(x => x.id === p.profile_id);
      const plat = String(p.platform || 'fb').toLowerCase();
      const ch = (prof?.channels || []).find(c => c.id === p.channel_id)
        || (prof?.channels || []).find(c => c.platform === plat && c.active !== false)
        || null;
      return {
        ctxKey,
        platform: plat,
        postFormat: p.post_format || 'single_image',
        channelName: ch?.name || prof?.name || 'Nhà Thuốc Khải Hoàn',
        handle: ch?.handle || ch?.page_url || ch?.name || prof?.name || '',
        profileName: prof?.name || '',
        title: p.title || '',
        caption: p.caption || '',
        imagePath: p.image_path || '',
        media: Array.isArray(p.media) ? p.media : [],
        platformMeta: (p.platform_meta && typeof p.platform_meta === 'object') ? p.platform_meta : {},
      };
    }

    window.updateStudioMobileSimulator = () => {
      const mount = $('docMobileSimMount');
      if (!mount) return;
      const devMode = MOB_SIM_STATE.studioRightMode === 'desktop' ? 'desktop' : 'mobile';
      mount.innerHTML = _buildSimulatorByDeviceHtml(_collectCurrentStudioSimSpec('studio'), devMode);
    };

    window.setStudioRightMode = (mode, rerender = true) => {
      const m = (mode === 'files' || mode === 'desktop') ? mode : 'phone';
      MOB_SIM_STATE.studioRightMode = m;
      const simEl = $('docMobileSimMount');
      const filesEl = $('docActiveMediaStage');
      const btnPhone = $('btnStudioTabPhone');
      const btnDesktop = $('btnStudioTabDesktop');
      const btnFiles = $('btnStudioTabFiles');
      const isSim = (m === 'phone' || m === 'desktop');
      if (simEl) simEl.style.display = isSim ? 'flex' : 'none';
      if (filesEl) filesEl.style.display = m === 'files' ? 'block' : 'none';
      if (btnPhone) btnPhone.classList.toggle('active', m === 'phone');
      if (btnDesktop) btnDesktop.classList.toggle('active', m === 'desktop');
      if (btnFiles) btnFiles.classList.toggle('active', m === 'files');
      if (rerender && isSim) updateStudioMobileSimulator();
    };

    window.setModalSimDevice = (dev) => {
      MOB_SIM_STATE.modalDevice = dev === 'desktop' ? 'desktop' : 'mobile';
      if ($('btnModalDeviceMobile')) $('btnModalDeviceMobile').classList.toggle('active', MOB_SIM_STATE.modalDevice === 'mobile');
      if ($('btnModalDeviceDesktop')) $('btnModalDeviceDesktop').classList.toggle('active', MOB_SIM_STATE.modalDevice === 'desktop');
      const card = $('mobileSimModalCard');
      if (card) card.style.width = MOB_SIM_STATE.modalDevice === 'desktop' ? '730px' : '520px';
      if (MOB_SIM_STATE.modalPostId && _isMobilePreviewModalOpen()) {
        _renderMobileModalContent(MOB_SIM_STATE.modalPostId);
      }
    };

    window.setStudioFbVideoPublishMode = (asFeedVideo) => {
      CURRENT_DOC_PLATFORM_META.as_feed_video = Boolean(asFeedVideo);
      CURRENT_DOC_PLATFORM_META.layout_preset = asFeedVideo ? '1V' : 'REELS';
      delete MOB_SIM_STATE.presetOverride.studio;
      renderDocPlatformNativeBlocks();
      updateStudioMobileSimulator();
      _scheduleNativeMetaSave();
    };

    window.uploadStudioCustomVideoThumb = async (files) => {
      if (!files || !files.length) return;
      try {
        const up = await _uploadMediaFilesSmart([files[0]]);
        if (up[0] && up[0].url) {
          CURRENT_DOC_PLATFORM_META.thumb_url = up[0].url;
          if (CURRENT_DOC_MEDIA[0] && CURRENT_DOC_MEDIA[0].type === 'video') {
            CURRENT_DOC_MEDIA[0].thumb_url = up[0].url;
          }
          renderDocPlatformNativeBlocks();
          renderDocMediaGallery();
          await autoSaveDoc();
          toast('🖼️ Đã gắn ảnh bìa (Thumbnail) cho Video!');
        }
      } catch (e) { toast('Lỗi tải ảnh bìa: ' + e.message); }
    };

    window.clearStudioCustomVideoThumb = () => {
      delete CURRENT_DOC_PLATFORM_META.thumb_url;
      if (CURRENT_DOC_MEDIA[0] && CURRENT_DOC_MEDIA[0].type === 'video') {
        delete CURRENT_DOC_MEDIA[0].thumb_url;
      }
      renderDocPlatformNativeBlocks();
      renderDocMediaGallery();
      autoSaveDoc();
    };

    function _isMobilePreviewModalOpen() {
      const bd = $('mobileSimModalBackdrop');
      return Boolean(bd && (bd.classList.contains('open') || bd.style.display === 'flex'));
    }

    window.setMobileSimTheme = (theme) => {
      MOB_SIM_STATE.theme = theme === 'dark' ? 'dark' : 'light';
      try { localStorage.setItem('ch_msim_theme', MOB_SIM_STATE.theme); } catch (_) {}
      updateStudioMobileSimulator();
      if (MOB_SIM_STATE.modalPostId && _isMobilePreviewModalOpen()) {
        _renderMobileModalContent(MOB_SIM_STATE.modalPostId);
      }
      if (typeof _refreshMetaComposerPreview === 'function' && _isMetaComposerOpen()) {
        _refreshMetaComposerPreview();
      }
    };

    window.toggleMobileSimSafeScript = () => {
      MOB_SIM_STATE.showSafeScript = !MOB_SIM_STATE.showSafeScript;
      updateStudioMobileSimulator();
      if (MOB_SIM_STATE.modalPostId && _isMobilePreviewModalOpen()) {
        _renderMobileModalContent(MOB_SIM_STATE.modalPostId);
      }
      if (typeof _refreshMetaComposerPreview === 'function' && _isMetaComposerOpen()) {
        _refreshMetaComposerPreview();
      }
    };

    window.toggleMobileSimExpand = (ctxKey) => {
      MOB_SIM_STATE.expanded[ctxKey] = !MOB_SIM_STATE.expanded[ctxKey];
      if (ctxKey === 'studio') updateStudioMobileSimulator();
      else if (ctxKey === 'mbs_composer' && typeof _refreshMetaComposerPreview === 'function') _refreshMetaComposerPreview();
      else if (MOB_SIM_STATE.modalPostId) _renderMobileModalContent(MOB_SIM_STATE.modalPostId);
    };

    window.stepMobileSimSlide = (ctxKey, delta, total) => {
      const cur = Number(MOB_SIM_STATE.slideIdx[ctxKey] || 0);
      const next = Math.max(0, Math.min(cur + delta, Math.max(0, total - 1)));
      MOB_SIM_STATE.slideIdx[ctxKey] = next;
      if (ctxKey === 'studio') {
        ACTIVE_MEDIA_IDX = next;
        if (($('docPlatform')?.value || '') === 'ig') renderDocPlatformNativeBlocks();
        updateStudioMobileSimulator();
      } else if (ctxKey === 'mbs_composer' && typeof _refreshMetaComposerPreview === 'function') {
        _refreshMetaComposerPreview();
      } else if (MOB_SIM_STATE.modalPostId) {
        _renderMobileModalContent(MOB_SIM_STATE.modalPostId);
      }
    };

    window.setMobileSimPreset = async (ctxKey, presetCode) => {
      const code = String(presetCode || '').trim().toUpperCase();
      if (!_FB_MOBILE_PRESETS[code]) return;
      MOB_SIM_STATE.presetOverride[ctxKey] = code;
      if (ctxKey === 'mbs_composer') {
        MBS_COMPOSER_STATE.layoutPreset = code;
        if (code === 'REELS') MBS_COMPOSER_STATE.asFeedVideo = false;
        if (typeof _refreshMetaComposerPreview === 'function') _refreshMetaComposerPreview();
        return;
      }
      if (ctxKey === 'studio') {
        CURRENT_DOC_PLATFORM_META.layout_preset = code;
        if (code === 'REELS' && $('docFormat')) {
          $('docFormat').value = 'video_reels';
        } else if ($('docFormat') && $('docFormat').value === 'video_reels' && !CURRENT_DOC_MEDIA.some(m => m.type === 'video')) {
          $('docFormat').value = CURRENT_DOC_MEDIA.length > 1 ? 'carousel' : 'single_image';
        }
        updateStudioMobileSimulator();
        _scheduleNativeMetaSave();
        return;
      }
      const postId = MOB_SIM_STATE.modalPostId;
      const p = (STATE.all_posts || STATE.posts || []).find(x => x.id === postId);
      if (p) {
        p.platform_meta = { ...(p.platform_meta || {}), layout_preset: code };
        if (ACTIVE_DOC_ID === p.id) CURRENT_DOC_PLATFORM_META.layout_preset = code;
        _renderMobileModalContent(p.id);
        req(`/api/posts/${encodeURIComponent(p.id)}`, {
          method: 'PATCH',
          body: JSON.stringify({ platform_meta: p.platform_meta }),
        }).catch(() => {});
      }
    };

    window.focusOrOpenCurrentDocMobileSim = () => {
      const curDev = MOB_SIM_STATE.studioRightMode === 'desktop' ? 'desktop' : 'mobile';
      if (MOB_SIM_STATE.studioRightMode === 'files') setStudioRightMode('phone', true);
      if (ACTIVE_DOC_ID) {
        MOB_SIM_STATE.modalDevice = curDev;
        openMobilePreviewModal(ACTIVE_DOC_ID);
      }
    };

    function _renderMobileModalContent(postId) {
      const body = $('mobileSimModalBody');
      const titleEl = $('mobileSimModalTitle');
      if (!body) return;
      const allPosts = STATE.all_posts || STATE.posts || [];
      const p = allPosts.find(x => x.id === postId);
      if (!p) return;
      const prof = (STATE.profiles || []).find(x => x.id === p.profile_id);
      const refTxt = _formatPostRef(p, prof);
      const stMeta = STATUS_MAP[p.status] || { label: p.status };
      const ctxKey = `modal_${p.id}`;
      const spec = _collectPostSimSpec(p, ctxKey);
      const devMode = MOB_SIM_STATE.modalDevice === 'desktop' ? 'desktop' : 'mobile';

      if ($('btnModalDeviceMobile')) $('btnModalDeviceMobile').classList.toggle('active', devMode === 'mobile');
      if ($('btnModalDeviceDesktop')) $('btnModalDeviceDesktop').classList.toggle('active', devMode === 'desktop');
      if ($('mobileSimModalCard')) $('mobileSimModalCard').style.width = devMode === 'desktop' ? '730px' : '520px';

      if (titleEl) {
        titleEl.textContent = `${devMode === 'desktop' ? '💻' : '📱'} ${refTxt} · ${spec.channelName}`;
      }
      const idx = MOB_SIM_STATE.modalListIds.indexOf(p.id);
      if ($('btnMobSimPrev')) $('btnMobSimPrev').disabled = idx <= 0;
      if ($('btnMobSimNext')) $('btnMobSimNext').disabled = idx < 0 || idx >= MOB_SIM_STATE.modalListIds.length - 1;

      const canApprove = !['approved', 'filled', 'posted'].includes(p.status);
      const studioOpenSame = ACTIVE_DOC_ID === p.id && $('sidePeekDoc')?.classList.contains('open');

      body.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:6px 10px;background:#151926;border:1px solid var(--border-subtle);border-radius:9px;">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <span class="ref-code-pill">${esc(refTxt)}</span>
            <span class="pill status-${esc(p.status)}" style="font-size:10.5px;"><span class="status-dot"></span> ${esc(stMeta.label)}</span>
            ${p.scheduled_date ? `<span style="font-size:11.2px;color:var(--text-muted);">📅 ${esc(p.scheduled_date)} ${esc((p.scheduled_time || '').slice(0, 5))}</span>` : ''}
          </div>
          <div style="display:flex;align-items:center;gap:6px;">
            ${canApprove ? `<button type="button" class="btn-notion" style="padding:4px 10px;font-size:11.5px;color:#6ee7b7;border-color:rgba(16,185,129,0.4);" onclick="approveFromMobileModal('${esc(p.id)}')">✓ Duyệt bài</button>` : ''}
            ${!studioOpenSame ? `<button type="button" class="btn-notion primary" style="padding:4px 10px;font-size:11.5px;" onclick="closeMobilePreviewModal(); openSidePeek('${esc(p.id)}')">✏️ Mở sửa bài</button>` : `<button type="button" class="btn-notion" style="padding:4px 10px;font-size:11.5px;" onclick="closeMobilePreviewModal()">Quay lại khung soạn</button>`}
          </div>
        </div>
        <div class="msim-studio-mount">
          ${_buildSimulatorByDeviceHtml(spec, devMode)}
        </div>
      `;
      refreshIcons();
    }

    window.openMobilePreviewModal = (postId, ev = null) => {
      if (ev) ev.stopPropagation();
      const allPosts = STATE.all_posts || STATE.posts || [];
      const p = allPosts.find(x => x.id === postId);
      if (!p) return toast('Không tìm thấy bài viết để giả lập.');
      MOB_SIM_STATE.modalPostId = p.id;
      const sameScope = allPosts.filter(x => x.profile_id === p.profile_id && x.platform === p.platform);
      MOB_SIM_STATE.modalListIds = (sameScope.length ? sameScope : allPosts).map(x => x.id);
      const bd = $('mobileSimModalBackdrop');
      if (!bd) return;
      _renderMobileModalContent(p.id);
      bd.style.display = 'flex';
      bd.classList.add('open');
    };

    window.closeMobilePreviewModal = () => {
      const bd = $('mobileSimModalBackdrop');
      if (bd) {
        bd.classList.remove('open');
        bd.style.display = 'none';
      }
      MOB_SIM_STATE.modalPostId = '';
    };

    window.stepMobilePreviewPost = (delta) => {
      const list = MOB_SIM_STATE.modalListIds || [];
      const idx = list.indexOf(MOB_SIM_STATE.modalPostId);
      if (idx < 0) return;
      const nextId = list[idx + delta];
      if (!nextId) return;
      MOB_SIM_STATE.modalPostId = nextId;
      _renderMobileModalContent(nextId);
    };

    window.approveFromMobileModal = async (postId) => {
      const p = (STATE.all_posts || STATE.posts || []).find(x => x.id === postId);
      if (p && typeof isPostScheduleOverdue === 'function' && isPostScheduleOverdue(p)) {
        closeMobilePreviewModal();
        openQuickScheduleModal(postId, true, null);
        return;
      }
      try {
        await req(`/api/posts/${encodeURIComponent(postId)}`, {
          method: 'PATCH',
          body: JSON.stringify({ status: 'approved' }),
        });
        toast('✅ Đã duyệt bài chờ đăng đúng lịch!');
        await loadData();
        if (ACTIVE_DOC_ID === postId && $('docStatus')) {
          $('docStatus').value = 'approved';
          updateDocStudioBadges();
        }
        if (MOB_SIM_STATE.modalPostId === postId) _renderMobileModalContent(postId);
      } catch (e) { toast(e.message); }
    };

    function _updateFbSidePeekPreview() {
      const guard = $('fbReachGuardStrip');
      const cap = $('docCaption')?.value || '';
      const fc = (CURRENT_DOC_PLATFORM_META.first_comment || '').trim();
      const firstLine = (cap.trim().split(/\r?\n/)[0] || '').trim();
      const bodyLinks = cap.match(/https?:\/\/\S+/ig) || [];
      if (guard) {
        const hookCls = firstLine.length > 125 ? 'warn' : 'ok';
        const linkBtn = bodyLinks.length && ACTIVE_DOC_ID
          ? `<button type="button" class="btn-notion" style="padding:2px 8px;font-size:10.5px;color:#93c5fd;border-color:rgba(59,130,246,0.45);" onclick="stripFbPostLinksToFirstComment('${esc(ACTIVE_DOC_ID)}', event)">✂️ Tự dời ${bodyLinks.length} Link xuống First Comment</button>`
          : '';
        guard.innerHTML = `
          <span class="lint-pill ${hookCls}">Hook dòng 1: ${firstLine.length}/125kt</span>
          <span class="lint-pill ${bodyLinks.length ? 'err' : 'ok'}">${bodyLinks.length ? `⚠️ ${bodyLinks.length} Link trong thân bài` : '✓ Thân bài sạch Link'}</span>
          <span class="lint-pill ${fc ? 'ok' : 'warn'}">${fc ? '✓ Có First Comment' : 'Chưa có First Comment'}</span>
          ${linkBtn}
          <button type="button" class="btn-notion" style="padding:2px 9px;font-size:10.5px;color:#93c5fd;border-color:rgba(59,130,246,0.45);background:rgba(59,130,246,0.1);" onclick="focusOrOpenCurrentDocMobileSim()">📱💻 Phóng to Giả lập ĐT / PC</button>
        `;
      }
      updateStudioMobileSimulator();
    }

    window.onIgSlideNoteInput = (idx, val) => {
      if (!Array.isArray(CURRENT_DOC_PLATFORM_META.slide_notes)) CURRENT_DOC_PLATFORM_META.slide_notes = [];
      while (CURRENT_DOC_PLATFORM_META.slide_notes.length <= idx) CURRENT_DOC_PLATFORM_META.slide_notes.push('');
      CURRENT_DOC_PLATFORM_META.slide_notes[idx] = val;
      MOB_SIM_STATE.slideIdx.studio = idx;
      updateStudioMobileSimulator();
      _scheduleNativeMetaSave();
    };

    function populateDocSkillDropdown(plat) {
      const sel = $('docSkillQuickSelect');
      if (!sel) return;
      const skills = (STATE.skills || []).filter(s => s.platform === plat);
      sel.innerHTML = '<option value="">⚡ Nạp Skill mẫu...</option>' +
        skills.map(s => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join('');
    }

    window.applyDocSkillTemplate = skillId => {
      const sel = $('docSkillQuickSelect');
      if (!skillId) return;
      const sk = (STATE.skills || []).find(s => s.id === skillId);
      if (sk && sk.template) {
        const cur = ($('docCaption').value || '').trim();
        if (cur && !confirm(`Thay nội dung hiện tại bằng khung mẫu "${sk.name}"? (Bản cũ vẫn được giữ trong Lịch sử phiên bản)`)) {
          if (sel) sel.value = '';
          return;
        }
        $('docCaption').value = sk.template;
        updateCharCounter();
        autoSaveDoc();
        toast(`⚡ Đã nạp mẫu "${sk.name}"`);
      }
      if (sel) sel.value = '';
    };

    function renderDocRevisions(p) {
      const wrap = $('docRevisionsWrap');
      const list = $('docRevisionsList');
      const cnt = $('docRevisionsCount');
      if (!wrap || !list) return;
      const revs = Array.isArray(p.revisions) ? p.revisions : [];
      if (!revs.length) {
        wrap.style.display = 'none';
        return;
      }
      wrap.style.display = 'flex';
      if (cnt) cnt.textContent = `🕒 Lịch sử phiên bản trước (${revs.length})`;
      list.innerHTML = revs.map((r, idx) => {
        const snip = (r.caption || '').replace(/\s+/g, ' ').slice(0, 85);
        return `
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 8px;background:#161924;border:1px solid var(--border);border-radius:6px;">
            <div style="min-width:0;flex:1;">
              <div style="font-size:11px;color:var(--text-muted);">
                <b>Bản #${revs.length - idx}</b> · ${esc(r.owner_agent || 'human')} · ${esc((r.saved_at || '').slice(0, 16).replace('T', ' '))}
                ${r.angle_note ? ` · <span style="color:#c4b5fd;">${esc(r.angle_note)}</span>` : ''}
              </div>
              <div style="font-size:11px;color:var(--text-dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(snip)}</div>
            </div>
            <button type="button" class="btn-notion" style="padding:2px 8px;font-size:10.5px;flex-shrink:0;" onclick="restoreDocRevision(${idx})">↩️ Khôi phục</button>
          </div>
        `;
      }).join('');
    }

    window.restoreDocRevision = async idx => {
      if (!ACTIVE_DOC_ID) return;
      try {
        const updated = await req(`/api/posts/${ACTIVE_DOC_ID}/restore-revision`, {
          method: 'POST',
          body: JSON.stringify({ index: idx }),
        });
        toast('↩️ Đã khôi phục phiên bản bản nháp!');
        await loadData();
        populateSidePeek(updated);
      } catch (e) { toast(e.message); }
    };

    let ACTIVE_MEDIA_IDX = 0;
    let DOC_PROPS_COLLAPSED = true;

    window.toggleDocPropsCompact = () => {
      DOC_PROPS_COLLAPSED = !DOC_PROPS_COLLAPSED;
      const grid = $('docPropsGridWrap');
      const btn = $('btnToggleDocProps');
      if (grid) grid.style.display = DOC_PROPS_COLLAPSED ? 'none' : 'grid';
      if (btn) btn.textContent = DOC_PROPS_COLLAPSED ? '⋯ Ghi chú / Mở rộng' : 'Ẩn mở rộng ▴';
    };

    window.selectActiveMediaSlide = idx => {
      ACTIVE_MEDIA_IDX = idx;
      renderDocMediaGallery();
      if (($('docPlatform')?.value || '') === 'ig') {
        renderDocPlatformNativeBlocks();
      }
    };

    function _fmtDuration(sec) {
      const s = Math.round(Number(sec || 0));
      if (!s || s <= 0) return '';
      const m = Math.floor(s / 60);
      const r = String(s % 60).padStart(2, '0');
      return `${m}:${r}`;
    }

    window.toggleDocMoreMenu = (ev) => {
      if (ev) ev.stopPropagation();
      const menu = $('docMoreMenu');
      if (menu) menu.classList.toggle('open');
    };
    window.closeDocMoreMenu = () => {
      const menu = $('docMoreMenu');
      if (menu) menu.classList.remove('open');
    };
    window.toggleDocLinkAttach = () => {
      const wrap = $('docLinkAttachWrap');
      if (!wrap) return;
      const open = wrap.style.display === 'flex';
      wrap.style.display = open ? 'none' : 'flex';
      if (!open && $('docEagleLinkInput')) $('docEagleLinkInput').focus();
    };
    document.addEventListener('click', () => closeDocMoreMenu());

    window.openMediaLightbox = (url, caption = '') => {
      if (!url) return;
      const bd = $('wsLightboxBackdrop');
      const img = $('wsLightboxImg');
      const cap = $('wsLightboxCaption');
      const openNew = $('wsLightboxOpenNew');
      if (!bd || !img) {
        window.open(url, '_blank');
        return;
      }
      img.src = url;
      if (cap) cap.textContent = caption || 'Xem ảnh gốc 100%';
      if (openNew) openNew.href = url;
      bd.classList.add('open');
    };

    window.closeMediaLightbox = () => {
      const bd = $('wsLightboxBackdrop');
      if (bd) bd.classList.remove('open');
    };

    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') {
        closeMediaLightbox();
        if ($('mobileSimModalBackdrop')?.classList.contains('open')) closeMobilePreviewModal();
        if ($('metaComposerBackdrop')?.classList.contains('open')) closeMetaComposerModal();
      }
    });

    window.autoSizeTextarea = (el) => {
      if (!el || el.tagName !== 'TEXTAREA') return;
      const isThreadsCap = el.id === 'docCaption' && ($('docPlatform')?.value === 'threads');
      const minH = el.id === 'docCaption' ? (isThreadsCap ? 105 : 150) : 72;
      el.style.minHeight = minH + 'px';
      el.style.height = 'auto';
      el.style.height = Math.max(minH, el.scrollHeight + 8) + 'px';
    };

    window.autoSizeDocTextareas = () => {
      const cap = $('docCaption');
      if (cap) autoSizeTextarea(cap);
      document.querySelectorAll('#docPlatformPostMount textarea, #docPlatformPreMount textarea').forEach(ta => autoSizeTextarea(ta));
    };

    function _safeRawMediaUrl(raw) {
      const s = String(raw || '').trim();
      if (!s) return '';
      if (/^[A-Za-z]:\\/.test(s) || /\/api\/image\?path=[A-Za-z](?:%3A|:)/i.test(s)) return '';
      if (s.startsWith('/') || s.startsWith('http://') || s.startsWith('https://') || s.startsWith('data:') || s.startsWith('blob:')) return s;
      return '/api/image?path=' + encodeURIComponent(s);
    }

    function _resolvePostAllMediaItems(p) {
      const out = [];
      const seen = new Set();
      const pushOne = (m) => {
        if (!m) return;
        let thumb = m.thumb_url ? _safeRawMediaUrl(m.thumb_url) : '';
        let play = m.url ? _safeRawMediaUrl(m.url) : '';
        if (!play && m.path) play = _safeRawMediaUrl(m.path);
        if (!thumb && m.type !== 'video') thumb = play;
        if (!thumb && m.eagle_id) thumb = `http://127.0.0.1:8897/_local/eagle/thumb?id=${encodeURIComponent(m.eagle_id)}`;
        if (!play && m.eagle_id) play = `http://127.0.0.1:8897/_local/eagle/file?id=${encodeURIComponent(m.eagle_id)}`;
        const key = play || thumb;
        if (!key || seen.has(key)) return;
        seen.add(key);
        const isVid = m.type === 'video' || /\.(mp4|mov|webm|m4v)(\?|$)/i.test(play);
        out.push({ thumb: thumb || play, play: play || thumb, isVid, filename: m.filename || m.eagle_id || 'Media' });
      };
      (Array.isArray(p?.media) ? p.media : []).forEach(pushOne);
      const pm = (p?.platform_meta && Array.isArray(p.platform_meta.thread_part_media)) ? p.platform_meta.thread_part_media : [];
      pm.forEach(slot => (Array.isArray(slot) ? slot : []).forEach(pushOne));
      if (!out.length && p?.image_path) {
        const u = _safeRawMediaUrl(p.image_path);
        if (u) out.push({ thumb: u, play: u, isVid: /\.(mp4|mov|webm|m4v)(\?|$)/i.test(u), filename: p.title || 'Media' });
      }
      return out;
    }

    function _renderInlineMediaGalleryHtml(p, opts = {}) {
      const items = _resolvePostAllMediaItems(p);
      if (!items.length) return '';
      const size = opts.size || 96;
      const maxH = opts.maxHeight || 132;
      const hasStaticThumb = it => Boolean(it.thumb && !/\.(mp4|mov|webm|m4v)(\?|$)/i.test(it.thumb));
      if (opts.fullWidthSingle && items.length === 1) {
        const it = items[0];
        if (it.isVid) {
          return hasStaticThumb(it)
            ? `<div class="ws-inline-media-tile" style="width:100%;max-height:${maxH}px;" onclick="event.stopPropagation(); window.open('${esc(it.play)}','_blank')"><img src="${esc(it.thumb)}" alt="" loading="lazy" decoding="async" style="max-height:${maxH}px;" onerror="this.parentElement.style.display='none'"><span class="p1b-media-badge">▶ CLIP</span></div>`
            : `<div class="ws-inline-media-tile" style="width:100%;max-height:${maxH}px;" onclick="event.stopPropagation(); window.open('${esc(it.play)}','_blank')"><video src="${esc(it.play)}" muted preload="none" style="max-height:${maxH}px;"></video><span class="p1b-media-badge">▶ CLIP</span></div>`;
        }
        return `<div class="ws-inline-media-tile" style="width:100%;max-height:${maxH}px;" onclick="event.stopPropagation(); openMediaLightbox('${esc(it.play)}','${esc(it.filename)}')"><img src="${esc(it.thumb)}" alt="" loading="lazy" decoding="async" style="max-height:${maxH}px;" onerror="this.parentElement.style.display='none'"></div>`;
      }
      return `<div class="ws-inline-media-grid">
        ${items.map((it, idx) => {
          if (it.isVid) {
            return `<div class="ws-inline-media-tile" style="width:${size}px;height:${size}px;" onclick="event.stopPropagation(); window.open('${esc(it.play)}','_blank')" title="${esc(it.filename)}">
                 ${hasStaticThumb(it)
                   ? `<img src="${esc(it.thumb)}" alt="" loading="lazy" decoding="async" style="width:100%;height:100%;object-fit:cover;" onerror="this.parentElement.style.display='none'">`
                   : `<video src="${esc(it.play)}" muted preload="none"></video>`}
                 <span class="p1b-media-badge">▶ #${idx + 1}</span>
               </div>`;
          }
          return `<div class="ws-inline-media-tile" style="width:${size}px;max-height:${maxH}px;min-height:${Math.min(size, 76)}px;" onclick="event.stopPropagation(); openMediaLightbox('${esc(it.play)}','${esc(it.filename)}')" title="Bấm phóng to: ${esc(it.filename)}">
               <img src="${esc(it.thumb)}" alt="" loading="lazy" decoding="async" style="max-height:${maxH}px;" onerror="this.parentElement.style.display='none'">
               ${items.length > 1 ? `<span class="p1b-media-badge">${idx + 1}/${items.length}</span>` : ''}
             </div>`;
        }).join('')}
      </div>`;
    }

    function _resolveMediaThumbSrc(m) {
      if (!m) return '';
      if (m.thumb_url) return _safeRawMediaUrl(m.thumb_url);
      if (m.eagle_id && m.source === 'eagle_local') {
        return `http://127.0.0.1:8897/_local/eagle/thumb?id=${encodeURIComponent(m.eagle_id)}`;
      }
      if (m.type !== 'video' && m.url) return _safeRawMediaUrl(m.url);
      if (m.type !== 'video' && m.path) return _safeRawMediaUrl(m.path);
      return '';
    }

    function _resolveMediaPlayableSrc(m) {
      if (!m) return '';
      if (m.eagle_id && m.source === 'eagle_local') {
        return `http://127.0.0.1:8897/_local/eagle/file?id=${encodeURIComponent(m.eagle_id)}`;
      }
      if (m.url) return _safeRawMediaUrl(m.url);
      if (m.path) return _safeRawMediaUrl(m.path);
      if (m.external_url) return m.external_url;
      return '';
    }

    function renderDocMediaSuggestions() {
      const box = $('docMediaSuggestionsWrap');
      if (!box) return;
      const p = ACTIVE_DOC_ID ? (STATE.all_posts || STATE.posts || []).find(x => x.id === ACTIVE_DOC_ID) : null;
      const pm = (p && p.platform_meta) || {};
      const sugs = Array.isArray(pm.media_suggestions) ? pm.media_suggestions : [];
      const hasPrev = (Array.isArray(pm.previous_media) && pm.previous_media.length > 0) || Boolean(pm.last_committed_job_id);
      if (!sugs.length && !hasPrev) {
        box.style.display = 'none';
        box.innerHTML = '';
        return;
      }
      const jobId = String(pm.media_job_id || '');
      box.style.display = 'flex';
      box.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
          <span style="font-size:11.5px;font-weight:700;color:#c084fc;">✨ Gợi ý từ Mac Inverter (${sugs.length})</span>
          ${hasPrev ? `<button type="button" class="btn-notion" style="padding:3px 8px;font-size:11px;" onclick="revertPostMediaQuick('${esc(p.id)}')">↩ Hoàn tác ảnh cũ</button>` : ''}
        </div>
        ${sugs.length ? `
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(88px,1fr));gap:6px;">
            ${sugs.map((c, idx) => `
              <div style="border:1px solid var(--border);border-radius:8px;overflow:hidden;background:#0d0f16;display:flex;flex-direction:column;">
                <div style="height:74px;background:#090b10;display:flex;align-items:center;justify-content:center;overflow:hidden;">
                  ${c.thumb_url ? `<img src="${esc(c.thumb_url)}" alt="" style="width:100%;height:100%;object-fit:cover;">` : `<span style="font-size:11px;color:var(--text-dim);">${esc(c.media_type || 'media')}</span>`}
                </div>
                <button type="button" class="btn-notion primary" style="border-radius:0;padding:4px 6px;font-size:10.5px;justify-content:center;" onclick="commitSuggestedMedia('${esc(p.id)}','${esc(jobId)}','${esc(c.candidate_id || '')}','${esc(c.eagle_id || '')}')">
                  Chọn #${idx + 1}
                </button>
              </div>
            `).join('')}
          </div>
        ` : ''}
      `;
    }

    window.commitSuggestedMedia = async (postId, jobId, candidateId, eagleId) => {
      try {
        const res = await req(`/api/posts/${encodeURIComponent(postId)}/media-commit`, {
          method: 'POST',
          body: JSON.stringify({ job_id: jobId, candidate_id: candidateId, eagle_id: eagleId }),
        });
        showToast(res.mac_online ? 'Đã gửi lệnh lấy bản gốc từ Mac Inverter!' : 'Mac đang offline — đã xếp vào hàng đợi lấy bản gốc.', 'success');
      } catch (e) { showToast(e.message, 'error'); }
    };

    window.revertPostMediaQuick = async (postId) => {
      try {
        const res = await req(`/api/posts/${encodeURIComponent(postId)}/media-revert`, { method: 'POST', body: '{}' });
        if (res.post && Array.isArray(res.post.media)) {
          CURRENT_DOC_MEDIA = res.post.media;
          renderDocMediaGallery();
        }
        showToast('Đã khôi phục media trước đó!', 'success');
      } catch (e) { showToast(e.message, 'error'); }
    };

    function renderDocMediaGallery() {
      const wrap = $('docMediaGalleryWrap');
      const grid = $('docMediaGallery');
      const stage = $('docActiveMediaStage');
      const clearBtn = $('btnClearAllMedia');

      if ($('docMediaCountLabel')) {
        $('docMediaCountLabel').textContent = `Tệp gốc (${CURRENT_DOC_MEDIA.length})`;
      }
      if (clearBtn) clearBtn.style.display = CURRENT_DOC_MEDIA.length ? 'inline-flex' : 'none';
      if (typeof renderDocMediaSuggestions === 'function') renderDocMediaSuggestions();

      if (!CURRENT_DOC_MEDIA.length) {
        if (wrap) wrap.style.display = 'none';
        _syncAutoDocFormat();
        renderDocReadonlyInfoBar();
        if (stage) {
          stage.innerHTML = `
            <div style="padding:24px 16px;text-align:center;color:var(--text-dim);font-size:12px;line-height:1.55;">
              Chưa gắn Ảnh / Video cho bài này.<br>
              <span style="font-size:11px;">Với Video Reels/TikTok dung lượng lớn, bấm <b>🦅 Kho Eagle</b> hoặc dán link <code>eagle://item/...</code> bên dưới để giữ file tại máy Content (Server không bị nặng).</span>
            </div>
          `;
        }
        updateStudioMobileSimulator();
        return;
      }

      if (ACTIVE_MEDIA_IDX >= CURRENT_DOC_MEDIA.length) ACTIVE_MEDIA_IDX = 0;

      // 1. Render ALL attached images/videos cleanly in full uncropped view (1-col large for 1 item, 2-col full grid for 2+ items)
      if (stage) {
        const singleColCls = CURRENT_DOC_MEDIA.length === 1 ? 'single-col' : '';
        stage.innerHTML = `
          <div class="media-stage-grid ${singleColCls}">
            ${CURRENT_DOC_MEDIA.map((cur, idx) => {
              const isVid = cur.type === 'video';
              const playSrc = _resolveMediaPlayableSrc(cur);
              const thumbSrc = _resolveMediaThumbSrc(cur);
              const durTxt = _fmtDuration(cur.duration);
              const eagleDeepLink = cur.eagle_link || (cur.eagle_id ? `eagle://item/${cur.eagle_id}` : '');
              const imgUrl = playSrc || thumbSrc;
              let visualHtml = '';
              if (cur.source === 'external_link' && cur.external_url && !/\.(mp4|mov|webm|m4v)(\?|$)/i.test(cur.external_url)) {
                visualHtml = `
                  <div style="padding:20px 12px;text-align:center;display:flex;flex-direction:column;align-items:center;gap:7px;">
                    <span style="font-size:24px;">🎬</span>
                    <div style="font-size:12px;font-weight:600;color:var(--text);word-break:break-all;">${esc(cur.filename || cur.external_url)}</div>
                    <a href="${esc(cur.external_url)}" target="_blank" class="btn-notion primary" style="text-decoration:none;padding:4px 10px;font-size:11px;">Mở xem Video ngoài ↗</a>
                  </div>
                `;
              } else if (isVid) {
                visualHtml = `
                  <video src="${esc(playSrc)}" ${thumbSrc ? `poster="${esc(thumbSrc)}"` : ''} controls playsinline preload="metadata"
                    onerror="this.style.display='none'; if(this.nextElementSibling) this.nextElementSibling.style.display='flex';"></video>
                  <div style="display:none;flex-direction:column;align-items:center;justify-content:center;gap:6px;padding:14px;text-align:center;width:100%;">
                    ${thumbSrc ? `<img src="${esc(thumbSrc)}" alt="" style="max-height:200px;border-radius:6px;" onerror="this.style.display='none'">` : '<span style="font-size:24px;">🎬</span>'}
                    <div style="font-size:11px;color:#fcd34d;font-weight:600;">🦅 Video gốc trong Eagle${durTxt ? ` (${durTxt})` : ''}</div>
                    ${eagleDeepLink ? `<a href="${esc(eagleDeepLink)}" class="btn-notion" style="text-decoration:none;padding:3px 9px;font-size:11px;">🦅 Mở Eagle</a>` : ''}
                  </div>
                `;
              } else {
                visualHtml = `
                  <img src="${esc(imgUrl)}" alt="" onclick="openMediaLightbox('${esc(imgUrl)}', '${esc(cur.filename || cur.eagle_id || 'Ảnh bài viết')}')"
                    onerror="this.style.display='none'; if(this.nextElementSibling) this.nextElementSibling.style.display='flex';">
                  <div style="display:none;flex-direction:column;align-items:center;justify-content:center;gap:6px;padding:18px 12px;text-align:center;">
                    <span style="font-size:22px;">🖼️</span>
                    <div style="font-size:11.5px;color:var(--text-muted);font-weight:600;">${esc(_compactChannelName(cur.filename || 'File nằm trên máy Content', 30))}</div>
                    ${eagleDeepLink ? `<a href="${esc(eagleDeepLink)}" class="btn-notion" style="text-decoration:none;padding:3px 9px;font-size:11px;">🦅 Mở Eagle</a>` : ''}
                  </div>
                `;
              }
              return `
                <div class="media-stage-item">
                  <div class="media-stage-item-visual">${visualHtml}</div>
                  <div class="media-stage-item-footer">
                    <span style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="${esc(cur.filename || cur.eagle_id || '')}">
                      ${isVid ? '🎬' : `#${idx + 1}`} ${esc(_compactChannelName(cur.filename || cur.eagle_id || 'Media', 26))}${durTxt ? ` · ${durTxt}` : ''}
                    </span>
                    <span style="display:inline-flex;gap:6px;align-items:center;flex-shrink:0;">
                      ${!isVid && imgUrl ? `<button type="button" class="btn-notion" style="padding:1px 6px;font-size:10.5px;" onclick="openMediaLightbox('${esc(imgUrl)}', '${esc(cur.filename || '')}')">🔍 Phóng to</button>` : ''}
                      ${eagleDeepLink ? `<a href="${esc(eagleDeepLink)}" style="color:#93c5fd;text-decoration:none;font-weight:600;" title="Mở file gốc trong Eagle">🦅</a>` : ''}
                      <button type="button" class="btn-notion danger" style="padding:1px 6px;font-size:10.5px;" onclick="removeMediaAt(${idx})" title="Gỡ file này">✕</button>
                    </span>
                  </div>
                </div>
              `;
            }).join('')}
          </div>
        `;
      }
      _syncAutoDocFormat();
      renderDocReadonlyInfoBar();
      updateStudioMobileSimulator();

      // Hide redundant bottom strip since every image is now displayed cleanly in full above
      if (wrap) wrap.style.display = 'none';
      if (grid) grid.innerHTML = '';
    }

    const _CHUNK_UPLOAD_SIZE = 12 * 1024 * 1024; // 12MB chunks — safely below Cloudflare 100MB single-request limit

    async function _extractClientVideoFirstFrameJpeg(videoFile) {
      return new Promise(resolve => {
        if (typeof document === 'undefined' || typeof URL === 'undefined') return resolve(null);
        let objUrl = '';
        let settled = false;
        const finish = val => {
          if (settled) return;
          settled = true;
          if (objUrl) { try { URL.revokeObjectURL(objUrl); } catch (_) {} }
          resolve(val);
        };
        const timer = setTimeout(() => finish(null), 5000);
        try {
          objUrl = URL.createObjectURL(videoFile);
          const vid = document.createElement('video');
          vid.preload = 'metadata';
          vid.muted = true;
          vid.playsInline = true;
          vid.onloadedmetadata = () => {
            const dur = Number.isFinite(vid.duration) ? vid.duration : 0;
            vid.currentTime = dur > 1.2 ? 0.5 : 0.05;
          };
          vid.onseeked = () => {
            try {
              const vw = vid.videoWidth || 720;
              const vh = vid.videoHeight || 1280;
              const scale = Math.min(1, 1080 / Math.max(vw, vh));
              const canvas = document.createElement('canvas');
              canvas.width = Math.max(2, Math.round(vw * scale));
              canvas.height = Math.max(2, Math.round(vh * scale));
              const ctx = canvas.getContext('2d');
              ctx.drawImage(vid, 0, 0, canvas.width, canvas.height);
              canvas.toBlob(blob => {
                clearTimeout(timer);
                if (!blob || !blob.size) return finish(null);
                const stem = (videoFile.name || 'video').replace(/\.[^.]+$/, '');
                finish({
                  file: new File([blob], `${stem}_cover.jpg`, { type: 'image/jpeg' }),
                  duration: Math.round(vid.duration || 0),
                  width: vw,
                  height: vh,
                });
              }, 'image/jpeg', 0.88);
            } catch (_) {
              clearTimeout(timer);
              finish(null);
            }
          };
          vid.onerror = () => { clearTimeout(timer); finish(null); };
          vid.src = objUrl;
        } catch (_) {
          clearTimeout(timer);
          finish(null);
        }
      });
    }

    async function _uploadSingleFileChunkedOrDirect(rawFile, onProgress = null) {
      const file = await _normalizeMacUploadFileForServer(rawFile);
      const isVid = (file.type || '').startsWith('video/') || /\.(mp4|mov|webm|m4v)$/i.test(file.name || '');

      let autoCover = null;
      if (isVid) {
        autoCover = await _extractClientVideoFirstFrameJpeg(file);
      }

      let savedItem = null;
      if (file.size > _CHUNK_UPLOAD_SIZE) {
        const totalChunks = Math.ceil(file.size / _CHUNK_UPLOAD_SIZE);
        const uploadId = `up_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
        for (let idx = 0; idx < totalChunks; idx += 1) {
          const start = idx * _CHUNK_UPLOAD_SIZE;
          const end = Math.min(file.size, start + _CHUNK_UPLOAD_SIZE);
          const slice = file.slice(start, end);
          const fd = new FormData();
          fd.append('upload_id', uploadId);
          fd.append('filename', file.name || 'video.mp4');
          fd.append('chunk_index', String(idx));
          fd.append('total_chunks', String(totalChunks));
          fd.append('chunk', slice, file.name || 'video.mp4');
          if (onProgress) onProgress(Math.round(((idx + 0.3) / totalChunks) * 100), file.name, idx + 1, totalChunks);
          const out = await req('/api/media/upload-chunk', { method: 'POST', body: fd });
          if (onProgress) onProgress(Math.round(((idx + 1) / totalChunks) * 100), file.name, idx + 1, totalChunks);
          if (out && out.done && out.item) savedItem = out.item;
        }
      } else {
        if (onProgress) onProgress(25, file.name, 1, 1);
        const fd = new FormData();
        fd.append('files', file);
        const res = await req('/api/media/upload', { method: 'POST', body: fd });
        if (onProgress) onProgress(100, file.name, 1, 1);
        savedItem = (res.items || [])[0] || null;
      }

      if (savedItem && isVid && autoCover && autoCover.file) {
        savedItem.duration = autoCover.duration || savedItem.duration || 0;
        savedItem.width = autoCover.width || 0;
        savedItem.height = autoCover.height || 0;
        try {
          const tfd = new FormData();
          tfd.append('files', autoCover.file);
          const tres = await req('/api/media/upload', { method: 'POST', body: tfd });
          const tItem = (tres.items || [])[0];
          if (tItem && tItem.url) savedItem.thumb_url = tItem.url;
        } catch (_) {}
      }
      return savedItem;
    }

    async function _uploadMediaFilesSmart(fileList, onProgress = null) {
      const arr = Array.from(fileList || []);
      const uploaded = [];
      for (let i = 0; i < arr.length; i += 1) {
        const f = arr[i];
        const it = await _uploadSingleFileChunkedOrDirect(f, (pct, fname, cIdx, cTot) => {
          const overall = Math.round(((i + pct / 100) / arr.length) * 100);
          if (onProgress) onProgress(overall, fname, i + 1, arr.length, cIdx, cTot);
        });
        if (it) uploaded.push(it);
      }
      return uploaded;
    }

    window.uploadPostMedia = async files => {
      if (!files || !files.length) return;
      const progWrap = $('docMediaUploadProgressWrap');
      const progBar = $('docMediaUploadProgressBar');
      const progLbl = $('docMediaUploadProgressLabel');
      const progPct = $('docMediaUploadProgressPct');
      if (progWrap) progWrap.style.display = 'flex';
      try {
        const items = await _uploadMediaFilesSmart(files, (pct, fname, fIdx, fTot, cIdx, cTot) => {
          if (progBar) progBar.style.width = `${pct}%`;
          if (progPct) progPct.textContent = `${pct}%`;
          if (progLbl) {
            progLbl.textContent = cTot > 1
              ? `Đang tải clip ${fname} (phần ${cIdx}/${cTot})...`
              : `Đang tải ${fIdx}/${fTot}: ${fname}...`;
          }
        });
        CURRENT_DOC_MEDIA = [...CURRENT_DOC_MEDIA, ...items];
        if (CURRENT_DOC_MEDIA.length > 1 && $('docFormat').value === 'single_image') {
          $('docFormat').value = 'carousel';
        }
        if (items.some(x => x.type === 'video')) {
          $('docFormat').value = 'video_reels';
        }
        $('docImagePath').value = CURRENT_DOC_MEDIA[0]?.thumb_url || CURRENT_DOC_MEDIA[0]?.path || CURRENT_DOC_MEDIA[0]?.url || '';
        renderDocPlatformNativeBlocks();
        renderDocMediaGallery();
        if ($('docMediaFileInput')) $('docMediaFileInput').value = '';
        await autoSaveDoc();
        toast(`✅ Đã tải lên ${items.length} file media/clip!`);
      } catch (e) {
        toast('Lỗi upload: ' + e.message);
      } finally {
        if (progWrap) setTimeout(() => { progWrap.style.display = 'none'; }, 600);
      }
    };

    window.removeMediaAt = idx => {
      CURRENT_DOC_MEDIA.splice(idx, 1);
      $('docImagePath').value = CURRENT_DOC_MEDIA[0]?.path || CURRENT_DOC_MEDIA[0]?.url || '';
      if (!CURRENT_DOC_MEDIA.length) $('docEagleId').value = '';
      renderDocMediaGallery();
      autoSaveDoc();
    };

    window.clearAllMedia = () => {
      CURRENT_DOC_MEDIA = [];
      $('docImagePath').value = '';
      $('docEagleId').value = '';
      renderDocMediaGallery();
      autoSaveDoc();
      toast('Đã gỡ toàn bộ media đính kèm.');
    };

    async function loadPostComments(postId) {
      try {
        const r = await req(`/api/posts/${postId}/comments`);
        const list = r.comments || [];
        $('docCommentsList').innerHTML = list.length
          ? list.map(c => `
              <div class="comment-item">
                <div class="comment-meta">
                  <strong style="color:var(--text);">${esc(c.author_name)}</strong>
                  <span>${esc((c.created_at || '').replace('T', ' ').slice(0, 16))}</span>
                </div>
                <div style="white-space:pre-wrap;line-height:1.5;">${esc(c.content)}</div>
              </div>
            `).join('')
          : '<div style="font-size:12px;color:var(--text-dim);">Chưa có bình luận duyệt bài nào.</div>';
      } catch (_) {}
    }

    window.submitPostComment = async () => {
      if (!ACTIVE_DOC_ID) return;
      const inp = $('docCommentInput');
      const content = (inp.value || '').trim();
      if (!content) return;
      try {
        await req(`/api/posts/${ACTIVE_DOC_ID}/comments`, {
          method: 'POST',
          body: JSON.stringify({ content }),
        });
        inp.value = '';
        await loadPostComments(ACTIVE_DOC_ID);
      } catch (e) { toast(e.message); }
    };

    function updateCharCounter() {
      const capEl = $('docCaption');
      if (capEl) autoSizeTextarea(capEl);
      const cap = capEl?.value || '';
      const plat = $('docPlatform').value || 'fb';
      const len = cap.length;
      const badge = $('charCountBadge');
      const isThreads = plat === 'threads';
      if (badge) {
        badge.textContent = isThreads ? `${len} / 500` : `${len} ký tự`;
        badge.style.color = (isThreads && len > 500) ? '#f87171' : 'var(--text-dim)';
      }
      if ($('threadsLimitBadge')) {
        const over = isThreads && len > 500;
        $('threadsLimitBadge').style.display = over ? 'inline' : 'none';
        $('threadsLimitBadge').textContent = over ? `Vượt ${len - 500} kt` : '';
      }
      const strip = $('docAuditStrip');
      if (strip && typeof wbAuditPost === 'function') {
        const audit = wbAuditPost({ platform: plat, caption: cap });
        // Only show actual warnings/errors — hide redundant green checklists to keep canvas calm!
        const issues = (audit.checks || []).filter(c => c.cls && (c.cls.includes('err') || c.cls.includes('fail') || (c.cls.includes('warn') && !/Hook \d+\/85/.test(c.text))));
        if (issues.length) {
          strip.style.display = 'flex';
          strip.innerHTML = issues.map(c => `<span class="lint-pill ${c.cls}">${esc(c.text)}</span>`).join('');
        } else {
          strip.style.display = 'none';
          strip.innerHTML = '';
        }
      }
      if (plat === 'fb' && typeof _updateFbSidePeekPreview === 'function') {
        _updateFbSidePeekPreview();
      } else {
        updateStudioMobileSimulator();
      }
    }

    window.togglePreviewMode = () => {
      focusOrOpenCurrentDocMobileSim();
    };

    async function autoSaveDoc() {
      if (!ACTIVE_DOC_ID) return;
      $('autoSaveIndicator').innerHTML = '<span class="pulse-dot"></span> Đang lưu...';
      const syncedCh = _extractChannelAndPlatformFromSelect();
      $('docPlatform').value = syncedCh.platform;
      _syncAutoDocFormat();
      const body = {
        title: $('docTitle').value,
        profile_id: $('docProfile').value,
        channel_id: syncedCh.channel_id,
        platform: syncedCh.platform,
        pillar: $('docPillar').value,
        post_format: $('docFormat').value,
        assignee_id: $('docAssignee').value,
        scheduled_date: $('docDate').value,
        scheduled_time: $('docTime').value,
        status: $('docStatus').value,
        owner_agent: $('docOwnerAgent').value,
        angle_note: $('docAngleNote') ? $('docAngleNote').value : undefined,
        next_actor: $('docNextActor') ? $('docNextActor').value : undefined,
        handoff_note: $('docHandoffNote') ? $('docHandoffNote').value : undefined,
        ops_handoff: $('docOpsHandoff') ? $('docOpsHandoff').value : undefined,
        caption: $('docCaption').value,
        platform_meta: CURRENT_DOC_PLATFORM_META,
        image_path: $('docImagePath').value,
        eagle_id: $('docEagleId').value,
        media: CURRENT_DOC_MEDIA,
        notes: $('docNotes').value,
        post_url: $('docPostUrl').value,
      };
      try {
        await req(`/api/posts/${ACTIVE_DOC_ID}`, { method: 'PATCH', body: JSON.stringify(body) });
        $('autoSaveIndicator').innerHTML = '<span class="pulse-dot"></span> Đã lưu';
      } catch (e) {
        $('autoSaveIndicator').innerHTML = `<span style="color:#f87171;">✕ ${esc(e.message)}</span>`;
        toast(e.message);
      }
    }

    // Auto-save triggers
    ['docTitle', 'docProfile', 'docChannel', 'docPlatform', 'docPillar', 'docFormat', 'docAssignee', 'docDate', 'docTime', 'docStatus', 'docOwnerAgent', 'docAngleNote', 'docNextActor', 'docOpsHandoff', 'docNotes', 'docPostUrl'].forEach(id => {
      const el = $(id);
      if (el) {
        el.onchange = () => {
          if (id === 'docProfile') {
            populateChannelSelect(el.value, '', $('docPlatform')?.value || 'fb');
          } else if (id === 'docChannel') {
            const synced = _extractChannelAndPlatformFromSelect();
            $('docPlatform').value = synced.platform;
            populateDocSkillDropdown(synced.platform);
          } else if (id === 'docPlatform') {
            populateDocSkillDropdown(el.value);
          }
          updateCharCounter();
          updateDocStudioBadges();
          renderDocPlatformNativeBlocks();
          autoSaveDoc();
        };
      }
    });
    if ($('docAngleNote')) {
      $('docAngleNote').oninput = () => {
        clearTimeout($('docAngleNote')._t);
        $('docAngleNote')._t = setTimeout(autoSaveDoc, 600);
      };
    }
    $('docTitle').oninput = () => {
      updateStudioMobileSimulator();
      clearTimeout($('docTitle')._t);
      $('docTitle')._t = setTimeout(autoSaveDoc, 600);
    };
    $('docCaption').oninput = () => {
      updateCharCounter();
      clearTimeout($('docCaption')._t);
      $('docCaption')._t = setTimeout(autoSaveDoc, 600);
    };
    $('docNotes').oninput = () => {
      clearTimeout($('docNotes')._t);
      $('docNotes')._t = setTimeout(autoSaveDoc, 600);
    };
    if ($('docHandoffNote')) {
      $('docHandoffNote').oninput = () => {
        clearTimeout($('docHandoffNote')._t);
        $('docHandoffNote')._t = setTimeout(autoSaveDoc, 600);
      };
    }
    $('docPostUrl').oninput = () => {
      clearTimeout($('docPostUrl')._t);
      $('docPostUrl')._t = setTimeout(autoSaveDoc, 600);
    };

    // -------------------------------------------------------------
    // EAGLE VISUAL MODAL PICKER & LIGHTWEIGHT VIDEO LINK RESOLVER
    // (Local-First on Content Machine :8897 -> Fallback Server /api/eagle)
    // -------------------------------------------------------------
    let EAGLE_MEDIA_FILTER = 'all';
    let EAGLE_IGNORE_TAG = false;
    let EAGLE_LAST_ITEMS = [];
    let EAGLE_LAST_SOURCE = 'local';

    async function _fetchWithTimeout(url, opts = {}, ms = 1800) {
      const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
      const timer = ctrl ? setTimeout(() => ctrl.abort(), ms) : null;
      try {
        return await fetch(url, ctrl ? { ...opts, signal: ctrl.signal } : opts);
      } finally {
        if (timer) clearTimeout(timer);
      }
    }

    async function _syncLightweightEagleThumbnail(eagleId, sourceMode, serverThumbPath = '') {
      // Grabs ONLY Eagle's ~40KB _thumbnail.png and uploads to Central Server so Admin on any PC sees the cover!
      try {
        let thumbFetchUrl = '';
        if (sourceMode === 'eagle_local') {
          thumbFetchUrl = `http://127.0.0.1:8897/_local/eagle/thumb?id=${encodeURIComponent(eagleId)}`;
        } else if (serverThumbPath) {
          thumbFetchUrl = `/api/image?path=${encodeURIComponent(serverThumbPath)}`;
        }
        if (!thumbFetchUrl) return '';
        const resp = await _fetchWithTimeout(thumbFetchUrl, {}, 2500);
        if (!resp || !resp.ok) return '';
        const blob = await resp.blob();
        if (!blob || blob.size === 0 || blob.size > 4 * 1024 * 1024) return '';
        const fd = new FormData();
        fd.append('files', new File([blob], `eagle_thumb_${eagleId}.png`, { type: blob.type || 'image/png' }));
        const up = await req('/api/media/upload', { method: 'POST', body: fd });
        return (up.items && up.items[0] && up.items[0].url) || '';
      } catch (_) {
        return '';
      }
    }

    window.openEaglePickerModal = () => {
      const pid = $('docProfile').value;
      const prof = STATE.profiles.find(x => x.id === pid);
      EAGLE_IGNORE_TAG = false;
      $('eagleModalTagBadge').textContent = '#' + (prof?.eagle_tag || 'all');
      $('eagleModalBackdrop').style.display = 'flex';
      loadEagleModalImages();
      refreshIcons();
    };

    window.closeEaglePickerModal = () => {
      $('eagleModalBackdrop').style.display = 'none';
    };

    window.toggleEagleTagScope = () => {
      EAGLE_IGNORE_TAG = !EAGLE_IGNORE_TAG;
      const pid = $('docProfile').value;
      const prof = STATE.profiles.find(x => x.id === pid);
      $('eagleModalTagBadge').textContent = EAGLE_IGNORE_TAG ? '#Tất cả kho Eagle' : ('#' + (prof?.eagle_tag || 'all'));
      loadEagleModalImages();
    };

    window.setEagleMediaFilter = f => {
      EAGLE_MEDIA_FILTER = f || 'all';
      document.querySelectorAll('.eagle-type-tab').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.etype === EAGLE_MEDIA_FILTER);
      });
      _renderEagleModalGrid();
    };

    async function loadEagleModalImages() {
      const pid = $('docProfile').value;
      const prof = STATE.profiles.find(x => x.id === pid);
      const tag = EAGLE_IGNORE_TAG ? '' : (prof?.eagle_tag || '');
      const mount = $('eagleGridMount');
      const srcBadge = $('eagleModalSourceBadge');
      mount.innerHTML = '<div style="grid-column:1/-1;text-align:center;padding:40px;color:var(--text-muted);"><span class="pulse-dot"></span> Đang quét Ảnh & Video từ Eagle...</div>';

      // 1. Try Local Eagle right on Content Staff's Machine (:8897) first so videos never traverse LAN!
      let loaded = false;
      try {
        const locResp = await _fetchWithTimeout(`http://127.0.0.1:8897/_local/eagle/list?tag=${encodeURIComponent(tag)}&limit=60`, {}, 2200);
        if (locResp && locResp.ok) {
          const locData = await locResp.json();
          if (locData && locData.ok) {
            EAGLE_LAST_ITEMS = locData.items || [];
            EAGLE_LAST_SOURCE = 'eagle_local';
            if (srcBadge) {
              srcBadge.textContent = '🟢 Eagle trên Máy này (Nhẹ Server)';
              srcBadge.style.color = '#6ee7b7';
            }
            loaded = true;
          }
        }
      } catch (_) {}

      // 2. Fallback to Server-side Eagle API if local bridge/Eagle isn't running on client
      if (!loaded) {
        try {
          const r = await req('/api/eagle?tag=' + encodeURIComponent(tag) + '&limit=60');
          EAGLE_LAST_ITEMS = (r.items || []).map(x => ({ ...x, source: 'server' }));
          EAGLE_LAST_SOURCE = 'server';
          if (srcBadge) {
            srcBadge.textContent = '🖥️ Eagle trên Server';
            srcBadge.style.color = '#93c5fd';
          }
          loaded = true;
        } catch (e) {
          if (srcBadge) {
            srcBadge.textContent = '⚠️ Chưa mở Eagle';
            srcBadge.style.color = '#fca5a5';
          }
          mount.innerHTML = `
            <div style="grid-column:1/-1;text-align:center;padding:36px 20px;color:#fca5a5;line-height:1.6;">
              Không kết nối được ứng dụng Eagle (:41595) trên máy này lẫn Server.<br>
              <span style="font-size:12px;color:var(--text-muted);">Hãy mở app <b>Eagle</b> trên máy Content (hoặc dán thẳng link <code>eagle://item/...</code> vào ô gắn link trong bài viết).</span>
            </div>
          `;
          return;
        }
      }

      // If tag filter returned 0 items, offer 1-click view all
      if (!EAGLE_LAST_ITEMS.length && tag && !EAGLE_IGNORE_TAG) {
        mount.innerHTML = `
          <div style="grid-column:1/-1;text-align:center;padding:40px;color:var(--text-muted);display:flex;flex-direction:column;align-items:center;gap:10px;">
            <div>Không có Ảnh/Video chưa đăng nào gắn tag <b>#${esc(tag)}</b>.</div>
            <button type="button" class="btn-notion primary" onclick="toggleEagleTagScope()">Xem toàn bộ kho Eagle (bỏ lọc tag)</button>
          </div>
        `;
        return;
      }

      _renderEagleModalGrid();
    }

    function _renderEagleModalGrid() {
      const mount = $('eagleGridMount');
      if (!mount) return;
      const list = EAGLE_LAST_ITEMS.filter(it => EAGLE_MEDIA_FILTER === 'all' || (it.type || 'image') === EAGLE_MEDIA_FILTER);
      if (!list.length) {
        mount.innerHTML = `<div style="grid-column:1/-1;text-align:center;padding:40px;color:var(--text-muted);">Không có tư liệu phù hợp bộ lọc hiện tại.</div>`;
        return;
      }
      const selectedIds = new Set(CURRENT_DOC_MEDIA.map(m => m.eagle_id).filter(Boolean));
      mount.innerHTML = list.map((it, idx) => {
        const isVid = it.type === 'video' || /\.(mp4|mov|webm|m4v)$/i.test(`.${it.ext || ''}`);
        const thumbUrl = it.source === 'eagle_local'
          ? `http://127.0.0.1:8897/_local/eagle/thumb?id=${encodeURIComponent(it.eagle_id)}`
          : `/api/image?path=${encodeURIComponent(it.thumb_path || it.file_path || '')}`;
        const dur = _fmtDuration(it.duration);
        return `
          <div class="eagle-grid-item ${selectedIds.has(it.eagle_id) ? 'selected' : ''}" style="position:relative;" onclick="pickEagleModalItem(${idx})">
            <img src="${esc(thumbUrl)}" alt="${esc(it.name)}" loading="lazy" onerror="this.style.opacity='0.25'">
            ${isVid ? `<span class="eagle-vid-badge">🎬 ${(it.ext || 'MP4').toUpperCase()}${dur ? ` · ${dur}` : ''}</span>` : ''}
            <div class="eagle-grid-item-name" title="${esc(it.name)}.${esc(it.ext)}">${esc(it.name)}</div>
          </div>
        `;
      }).join('');
    }

    window.pickEagleModalItem = async idx => {
      const list = EAGLE_LAST_ITEMS.filter(it => EAGLE_MEDIA_FILTER === 'all' || (it.type || 'image') === EAGLE_MEDIA_FILTER);
      const it = list[idx];
      if (!it) return;
      await _attachResolvedEagleItem(it);
      closeEaglePickerModal();
    };

    async function _syncEagleImageToCentralServer(eagleId, sourceMode, filenameHint = '', serverFilePath = '', serverThumbPath = '') {
      // For IMAGES picked from Mac's local Eagle (:8897), push the full-HD image file (or best available image)
      // directly onto Xeon Server `/api/media/upload` so Xeon can publish 24/7 via Meta Graph API even when Mac is turned off!
      const urlsToTry = [];
      if (sourceMode === 'eagle_local') {
        urlsToTry.push(`http://127.0.0.1:8897/_local/eagle/file?id=${encodeURIComponent(eagleId)}`);
        urlsToTry.push(`http://127.0.0.1:8897/_local/eagle/thumb?id=${encodeURIComponent(eagleId)}`);
      } else {
        if (serverFilePath) urlsToTry.push(`/api/image?path=${encodeURIComponent(serverFilePath)}`);
        if (serverThumbPath) urlsToTry.push(`/api/image?path=${encodeURIComponent(serverThumbPath)}`);
      }
      for (const u of urlsToTry) {
        try {
          const resp = await _fetchWithTimeout(u, {}, 6000);
          if (!resp || !resp.ok) continue;
          const blob = await resp.blob();
          if (!blob || blob.size === 0 || blob.size > 35 * 1024 * 1024) continue;
          const rawFile = new File([blob], filenameHint || `eagle_${eagleId}.jpg`, { type: blob.type || 'image/jpeg' });
          const normFile = await _normalizeMacUploadFileForServer(rawFile);
          const fd = new FormData();
          fd.append('files', normFile);
          const up = await req('/api/media/upload', { method: 'POST', body: fd });
          if (up.items && up.items[0] && up.items[0].url) {
            return up.items[0];
          }
        } catch (_) {}
      }
      return null;
    }

    async function _attachResolvedEagleItem(it) {
      const ext = String(it.ext || '').toLowerCase();
      const isVid = it.type === 'video' || ['mp4', 'mov', 'webm', 'm4v'].includes(ext);
      const sourceMode = it.source === 'eagle_local' ? 'eagle_local' : 'server';
      const fname = ext ? `${it.name}.${ext}` : (it.name || `${it.eagle_id}.jpg`);
      toast(isVid ? '🦅 Đang gắn tham chiếu Video Eagle & đồng bộ ảnh bìa nhẹ...' : '🦅 Đang đồng bộ Ảnh từ Eagle Mac lên Server Xeon...');

      let syncedImgObj = null;
      let syncedThumbUrl = '';
      if (!isVid) {
        syncedImgObj = await _syncEagleImageToCentralServer(it.eagle_id, sourceMode, fname, it.file_path || '', it.thumb_path || '');
        syncedThumbUrl = syncedImgObj ? syncedImgObj.url : await _syncLightweightEagleThumbnail(it.eagle_id, sourceMode, it.thumb_path || it.file_path || '');
      } else {
        syncedThumbUrl = await _syncLightweightEagleThumbnail(it.eagle_id, sourceMode, it.thumb_path || '');
      }

      const resolvedServerUrl = (syncedImgObj && syncedImgObj.url)
        || (!isVid ? syncedThumbUrl : '')
        || (sourceMode === 'server' && it.file_path ? ('/api/image?path=' + encodeURIComponent(it.file_path)) : '');

      const item = {
        type: isVid ? 'video' : 'image',
        source: syncedImgObj ? 'server_upload' : sourceMode,
        eagle_id: it.eagle_id,
        eagle_link: it.eagle_link || `eagle://item/${it.eagle_id}`,
        filename: (syncedImgObj && syncedImgObj.filename) || fname,
        ext,
        duration: Number(it.duration || 0),
        size: Number((syncedImgObj && syncedImgObj.size) || it.size || 0),
        rel_path: (syncedImgObj && syncedImgObj.rel_path) || '',
        path: (syncedImgObj && syncedImgObj.path) || it.file_path || '',
        thumb_url: syncedThumbUrl,
        url: resolvedServerUrl,
      };

      CURRENT_DOC_MEDIA = [...CURRENT_DOC_MEDIA, item];
      ACTIVE_MEDIA_IDX = CURRENT_DOC_MEDIA.length - 1;
      if (isVid) {
        $('docFormat').value = 'video_reels';
      } else if (CURRENT_DOC_MEDIA.length > 1 && $('docFormat').value === 'single_image') {
        $('docFormat').value = 'carousel';
      }
      $('docImagePath').value = CURRENT_DOC_MEDIA[0]?.thumb_url || CURRENT_DOC_MEDIA[0]?.path || CURRENT_DOC_MEDIA[0]?.url || '';
      $('docEagleId').value = it.eagle_id;
      renderDocMediaGallery();
      await autoSaveDoc();
      toast(isVid
        ? '✅ Đã gắn Video Eagle (file nặng giữ tại máy Content, Server chỉ lưu ảnh bìa nhẹ)!'
        : '✅ Đã gắn Ảnh từ Eagle vào bài viết!');
    }

    window.attachEagleOrVideoLink = async () => {
      const inp = $('docEagleLinkInput');
      const raw = (inp?.value || '').trim();
      if (!raw) return toast('Dán link eagle://item/... hoặc link Video (Drive/MP4) vào ô trước!');

      // Case 1: Eagle link (eagle://item/<ID>) or bare 13-char Eagle item ID
      const eagleMatch = raw.match(/eagle:\/\/item\/([A-Za-z0-9]+)/i) || (/^[A-Z0-9]{12,15}$/.test(raw) ? [raw, raw] : null);
      if (eagleMatch) {
        const eid = eagleMatch[1];
        // Try resolving metadata + thumbnail from Local Eagle first, then Server Eagle, else store clean reference!
        try {
          const locResp = await _fetchWithTimeout(`http://127.0.0.1:8897/_local/eagle/info?id=${encodeURIComponent(eid)}`, {}, 2000);
          if (locResp && locResp.ok) {
            const locData = await locResp.json();
            if (locData && locData.ok && locData.item) {
              if (inp) inp.value = '';
              await _attachResolvedEagleItem(locData.item);
              return;
            }
          }
        } catch (_) {}

        try {
          const srvData = await req(`/api/eagle/info?id=${encodeURIComponent(eid)}`);
          if (srvData && srvData.item) {
            if (inp) inp.value = '';
            await _attachResolvedEagleItem({ ...srvData.item, source: 'server' });
            return;
          }
        } catch (_) {}

        // Even if Eagle app is currently closed on this PC, still save the lightweight eagle://item/<ID> reference!
        const fallbackItem = {
          type: $('docFormat')?.value === 'video_reels' ? 'video' : 'video',
          source: 'eagle_local',
          eagle_id: eid,
          eagle_link: `eagle://item/${eid}`,
          filename: `Eagle #${eid}`,
          thumb_url: '',
          url: '',
        };
        CURRENT_DOC_MEDIA = [...CURRENT_DOC_MEDIA, fallbackItem];
        ACTIVE_MEDIA_IDX = CURRENT_DOC_MEDIA.length - 1;
        $('docEagleId').value = eid;
        if (inp) inp.value = '';
        renderDocMediaGallery();
        await autoSaveDoc();
        toast(`🦅 Đã lưu tham chiếu eagle://item/${eid} (mở Eagle trên máy Content sẽ tự phát được ngay)!`);
        return;
      }

      // Case 2: External URL (Google Drive, Frame.io, direct MP4/image URL)
      if (/^https?:\/\//i.test(raw)) {
        const isImg = /\.(jpg|jpeg|png|webp|gif)(\?|$)/i.test(raw);
        const extItem = {
          type: isImg ? 'image' : 'video',
          source: 'external_link',
          external_url: raw,
          url: isImg || /\.(mp4|mov|webm)(\?|$)/i.test(raw) ? raw : '',
          filename: raw.split('/').pop()?.split('?')[0] || 'Link Video ngoài',
        };
        CURRENT_DOC_MEDIA = [...CURRENT_DOC_MEDIA, extItem];
        ACTIVE_MEDIA_IDX = CURRENT_DOC_MEDIA.length - 1;
        if (!isImg) $('docFormat').value = 'video_reels';
        if (inp) inp.value = '';
        renderDocMediaGallery();
        await autoSaveDoc();
        toast('✅ Đã gắn link Media vào bài viết!');
        return;
      }

      toast('Định dạng chưa đúng — hãy dán link eagle://item/... hoặc https://...');
    };

    // -------------------------------------------------------------
    // DUPLICATE POST MODAL & QUICK ACTION
    // -------------------------------------------------------------
    window.openDuplicateModal = postId => {
      DUPLICATE_TARGET_ID = postId;
      const p = (STATE.all_posts || STATE.posts).find(x => x.id === postId);
      if (!p) return;
      $('duplicatePostTitle').textContent = `Bài gốc: "${p.title || 'Chưa có tiêu đề'}" (${p.platform.toUpperCase()})`;
      $('duplicateShopsBox').innerHTML = (STATE.profiles || []).map(pr => `
        <label class="perm-chip">
          <input type="checkbox" class="dup-shop-cb" value="${esc(pr.id)}" ${pr.id === p.profile_id ? 'checked' : ''} onchange="updateDupCountBtn()">
          <span>${esc(pr.name)}</span>
        </label>
      `).join('');
      document.querySelectorAll('.dup-plat-cb').forEach(cb => {
        cb.checked = cb.value === p.platform;
      });
      $('duplicateDateInput').value = p.scheduled_date || getLocalDateStr();
      updateDupCountBtn();
      $('duplicateModalBackdrop').style.display = 'flex';
      refreshIcons();
    };

    window.toggleAllDupShops = () => {
      const cbs = [...document.querySelectorAll('.dup-shop-cb')];
      const allChecked = cbs.every(c => c.checked);
      cbs.forEach(c => { c.checked = !allChecked; });
      updateDupCountBtn();
    };

    window.updateDupCountBtn = () => {
      const sCnt = document.querySelectorAll('.dup-shop-cb:checked').length;
      const pCnt = document.querySelectorAll('.dup-plat-cb:checked').length;
      const total = sCnt * pCnt;
      const btn = $('btnConfirmDupSubmit');
      if (btn) btn.innerHTML = `<i data-lucide="check"></i> Tạo ${total} Bản Sao`;
      refreshIcons();
    };

    window.closeDuplicateModal = () => {
      $('duplicateModalBackdrop').style.display = 'none';
      DUPLICATE_TARGET_ID = null;
    };

    window.confirmDuplicatePost = async () => {
      if (!DUPLICATE_TARGET_ID) return;
      const target_profile_ids = [...document.querySelectorAll('.dup-shop-cb:checked')].map(c => c.value);
      const target_platforms = [...document.querySelectorAll('.dup-plat-cb:checked')].map(c => c.value);
      const target_date = $('duplicateDateInput').value;
      if (!target_profile_ids.length || !target_platforms.length) {
        return toast('Vui lòng chọn ít nhất 1 Tiệm và 1 Nền tảng!');
      }

      try {
        const res = await req(`/api/posts/${DUPLICATE_TARGET_ID}/duplicate`, {
          method: 'POST',
          body: JSON.stringify({ target_profile_ids, target_platforms, target_date })
        });
        closeDuplicateModal();
        await loadData();
        const cnt = res.created_count || 1;
        if (cnt === 1 && res.id) openSidePeek(res.id);
        toast(`✅ Đã nhân bản thành công ${cnt} bài viết!`);
      } catch (e) {
        toast('Lỗi nhân bản: ' + e.message);
      }
    };

    window.duplicateCurrentDoc = () => {
      if (ACTIVE_DOC_ID) openDuplicateModal(ACTIVE_DOC_ID);
    };

    // -------------------------------------------------------------
    // INSTALL KIT MODAL (CHROME EXTENSION PACK & MCP CONFIG)
    // -------------------------------------------------------------
    let LAST_KIT_INFO = null;

    window.buildAntiOnboardingMd = (u, rawToken) => {
      const allShops = STATE.all_profiles_admin?.length ? STATE.all_profiles_admin : (STATE.profiles || []);
      const pMap = Object.fromEntries(allShops.map(p => [p.id, p]));
      const allowedProfs = (!u.allowed_profiles?.length && ['admin', 'manager'].includes(u.role)) || (u.allowed_profiles || []).includes('*')
        ? allShops
        : (u.allowed_profiles || []).map(pid => pMap[pid]).filter(Boolean);
      const allowedChSet = new Set(u.allowed_channels || []);
      const scopeLines = allowedProfs.length
        ? allowedProfs.map(p => {
            const chs = (p.channels || []).filter(c => c.active !== false && (!allowedChSet.size || allowedChSet.has('*') || allowedChSet.has(c.id)));
            const chNames = chs.map(c => `${c.platform.toUpperCase()}: ${c.name} (${c.id})`).join(', ');
            return `- **${p.name}** (\`${p.id}\`): ${chNames || 'Tất cả kênh trong dự án'}`;
          }).join('\n')
        : '- Toàn quyền các Dự án & Page';

      const baseUrl = 'https://hub.khaihoanderma.com';
      const mcpJson = JSON.stringify({
        mcpServers: {
          'content-hub': {
            serverUrl: `${baseUrl}/mcp`,
            url: `${baseUrl}/mcp`,
            type: 'streamable-http',
            headers: {
              Authorization: `Bearer ${rawToken}`,
            },
          },
        },
      }, null, 2);

      return `# ⚡ Kết Nối & Phối Hợp Anti + ChatGPT + Gemini Trên Content Hub (@${u.username})

## 1. Tài khoản & Quyền Khung Dự Án của @${u.username}
- **Nhân sự:** ${u.display_name} (\`@${u.username}\` · \`${u.role}\`)
- **Server:** \`${baseUrl}\`
- **Token cá nhân (dùng chung cho Anti, GPT & Gemini):** \`${rawToken}\`
- **MCP Endpoint chuẩn OAuth 2.1 (cho Gemini Web Custom MCP):** \`${baseUrl}/mcp\`
- **MCP URL gắn sẵn Token (cho ChatGPT MCP / Gemini CLI / Codex):** \`${baseUrl}/mcp?token=${rawToken}\`
- **OpenAPI 3.1 (cho ChatGPT Actions):** \`${baseUrl}/openapi.json\` *(Auth: Bearer Token)*
- **OpenAPI 3.0.3 (cho Google Gemini Extensions / Vertex / AI Studio):** \`${baseUrl}/openapi-gemini.json\` *(Auth: Bearer Token)*
- **Phạm vi Khung Dự Án & Page được phân quyền:**
${scopeLines}

---

## PHẦN A — DÀNH CHO ANTIGRAVITY (ANTI / CODEX TRÊN MÁY TÍNH)
> **CHỈ THỊ TỐC HÀNH CHO ANTI:** KHÔNG đọc tài liệu MCP, KHÔNG dò thư mục, KHÔNG bắt người dùng bấm Refresh MCP! Chạy ngay **1 lệnh duy nhất ở Bước A1 (< 3 giây)** để kết nối thẳng và vào làm bài luôn trong **< 60 giây/bài**.

### Bước A1 — Kết nối 1 lệnh duy nhất & Lấy danh sách Page thiếu bài hôm nay (< 3 giây)
\`\`\`bash
mkdir -p ~/.contenthub_bridge && curl -fsSL -H "User-Agent: Mozilla/5.0" ${baseUrl}/static/anti_hub_cli.py -o ~/.contenthub_bridge/anti_hub_cli.py && python3 ~/.contenthub_bridge/anti_hub_cli.py connect --url "${baseUrl}" --token "${rawToken}"
\`\`\`

*(Dự phòng \`~/.gemini/config/mcp_config.json\`):*
\`\`\`json
${mcpJson}
\`\`\`

### Bước A2 — Quy trình tốc hành 4 bước lên bài & đóng ảnh Eagle (< 60s/bài)
- Nếu người dùng gửi file này KÈM yêu cầu làm bài: **LÀM LUÔN NGAY TRONG LƯỢT NÀY**. Nếu chỉ thả file này: báo gọn 4 dòng các Page thiếu bài hôm nay và hỏi làm Page nào trước.
1. **Lấy lịch sử chống trùng + Bốc 6 ảnh thật Eagle:** \`python3 ~/.contenthub_bridge/anti_hub_cli.py brief-and-pick --channel <channel_id> --pool <clinic|sanpham|dathat|tuvan|infographic|khonggian> --keyword "<từ khóa>" --same-session --limit 6\`
2. **Gate #0 — Soi ảnh bằng \`read_file\` TRƯỚC khi viết:** Đọc đúng chữ trên vỏ hộp / thiết bị, chọn Preset Mobile (\`1V\` · \`1S\` · \`2A\` · \`3B\` · \`4A\` · \`4C\`), cấm độn ảnh lạc đề.
3. **Viết & Tự Phản Biện 50 Điểm (\`>= 46/50\`):** Hook 2 dòng đầu \`< 125\` ký tự, câu ngắn \`12–18\` chữ, \`0\` từ cấm y khoa (*trị dứt điểm, cam kết 100%, vĩnh viễn...*), \`0\` link ngoài trong Caption, First Comment tự nhiên.
4. **Đẩy bài + Tẩy 100% nhãn AI/EXIF:** \`python3 ~/.contenthub_bridge/anti_hub_cli.py publish-review --post-json /tmp/post_payload.json --eagle-ids "<EID1,EID2>"\` (hoặc \`prepare-pack --days 7\` + \`publish-batch\` / \`push-plan\` khi lên lịch cả tuần).

---

## PHẦN B — DÀNH CHO CHATGPT (KHUNG DỰ ÁN CHATGPT PROJECT / CUSTOM GPT)
> **CHỈ THỊ CHO CHATGPT (GPT):** Khi đọc file này, bạn là **Chuyên gia Thẩm định Visual & Biên tập viên Y khoa** phối hợp trực tiếp với kế hoạch/bài viết trên \`${baseUrl}\` theo đúng quyền Page ở Mục 1.

1. **Soi kế hoạch & danh sách bài trên Khung Dự Án:**
   - Gọi \`hub_get_project_frame\` / \`hub_list_posts\` (qua MCP) hoặc \`getPlanAndPosts\` (\`GET /api/gpt/plan-and-posts\`) để xem toàn bộ bài nháp (\`draft\`), chờ duyệt (\`review\`), góc bài (\`angle_note\`), yêu cầu ảnh (\`photo_brief\`) và danh sách \`media_urls\` hiện tại.
2. **Soi chi tiết 1 bài & nhìn ảnh thật theo mã \`#KH-xxx\`:**
   - Gọi \`hub_get_post_context(post_id="KH-xxx")\` hoặc \`getPostDetail(ref_or_id="KH-xxx")\`.
3. **Tạo bài / Chỉnh hình ảnh & cập nhật ngược lên bài \`#KH-xxx\`:**
   - Tạo/lưu bài mới hoặc cả lô bài bằng \`hub_gemini_save_project_work\` / \`POST /api/gpt/posts\`.
   - Gắn ảnh mới đã hậu kỳ bằng \`hub_attach_media_to_post\` hoặc \`attachPostMedia\` (\`POST /api/gpt/posts/KH-xxx/media\` — Server Xeon tự tẩy sạch 100% C2PA/AI/EXIF). Nếu cần ảnh chụp thật phòng khám từ kho Eagle 20.918 ảnh, đặt \`next_actor="anti"\` kèm \`photo_brief\`.

---

## PHẦN C — DÀNH CHO GEMINI (KHUNG DỰ ÁN GEMINI GEM · GEMINI WEB CUSTOM MCP · GEMINI CLI)
> **CHỈ THỊ CHO GEMINI:** Bạn đang kết nối trực tiếp vào **Khung Dự Án Khải Hoàn Ops Hub** (\`${baseUrl}\`) với quyền của \`@${u.username}\`. Hãy vận hành như Biên tập viên Trưởng & Chiến lược gia Nội dung Y khoa của dự án:

1. **Bước 1 — Đọc toàn bộ Khung Dự Án trong 1 lệnh không popup:**
   - Ngay đầu phiên chat (hoặc khi người dùng hỏi tình hình dự án), gọi **1 lệnh Read-Only duy nhất** \`hub_get_project_frame()\` (hoặc \`GET /api/gemini/project-frame\`). Lệnh này chạy tự động không cần popup xác nhận, trả về đủ: danh sách Dự án & Page, các Page đang thiếu bài hôm nay, Hook gần nhất để tránh trùng, danh sách bài \`#KH-xxx\`, các việc đang tới lượt \`gemini\`, bộ Skill nền tảng và mẫu sản phẩm Web Derma/Pharma (\`WD-*\`, \`WP-*\`).
2. **Bước 2 — Lên kế hoạch tuần, viết bài mới hoặc sửa bài \`#KH-xxx\` trong 1 lần bấm:**
   - Dùng \`hub_gemini_save_project_work\` (hoặc \`POST /api/gemini/posts\`) để tạo 1 bài lẻ HOẶC truyền mảng \`items: [...]\` để đẩy cả lịch bài tuần lên Khung Dự Án trong **1 lần xác nhận duy nhất** (tự động gắn \`owner_agent="gemini"\`).
   - **Nếu viết bài bán sản phẩm trên Web (\`WD-3638\`, \`WP-1842\`...):** gọi \`hub_search_web_products\` / \`hub_get_web_product_detail\` lấy đúng hoạt chất & giá thật, sau đó truyền \`product_ref\` vào \`hub_gemini_save_project_work\` (hoặc \`hub_spawn_social_post_from_product\`) — Xeon tự kéo bộ ảnh HD sản phẩm sạch 100% metadata và tự đặt link mua hàng vào \`first_comment\`.
   - **Nếu bài cần ảnh chụp phòng khám / khách thật từ kho 20.918 ảnh Eagle:** ghi mô tả cụ thể vào \`photo_brief\`, chọn \`layout_preset\` (\`1V\`, \`2A\`, \`3B\`, \`4A\`) và đặt \`next_actor="anti"\` để Anti tự bốc ảnh gốc gắn vào bài.
3. **Bước 3 — Soi bài \`#KH-xxx\` & gắn hình ảnh trực tiếp từ khung chat Gemini:**
   - Khi người dùng nhắc tới mã bài (vd: \`#KH-028\`), gọi \`hub_get_post_context(post_id="KH-028")\` để nhìn trực tiếp ảnh hiện tại + caption + lịch sử sửa.
   - Khi gắn ảnh mới (qua URL, \`image_base64\` hoặc \`inline_data\`): gọi \`hub_attach_media_to_post(post_id="KH-028", ...)\` (hoặc \`POST /api/gemini/posts/KH-028/media\`) — Xeon tự tẩy sạch 100% C2PA/SynthID/EXIF trước khi gắn lên bài.
4. **Kỷ luật nội dung y khoa bắt buộc:**
   - Hook 2 dòng đầu \`<= 125\` ký tự, câu gọn \`12–18\` chữ, dễ đọc trên điện thoại.
   - \`0\` từ cấm quảng cáo y khoa (*trị dứt điểm, cam kết khỏi 100%, vĩnh viễn, thần dược*).
   - \`0\` link ngoài trong thân bài (Caption) Facebook — mọi link sản phẩm/đặt lịch phải để ở \`first_comment\`.
`;
    };

    window.buildGeminiGemInstructions = (u) => {
      const allShops = STATE.all_profiles_admin?.length ? STATE.all_profiles_admin : (STATE.profiles || []);
      const pMap = Object.fromEntries(allShops.map(p => [p.id, p]));
      const allowedProfs = (!u.allowed_profiles?.length && ['admin', 'manager'].includes(u.role)) || (u.allowed_profiles || []).includes('*')
        ? allShops
        : (u.allowed_profiles || []).map(pid => pMap[pid]).filter(Boolean);
      const allowedChSet = new Set(u.allowed_channels || []);
      const scopeLines = allowedProfs.length
        ? allowedProfs.map(p => {
            const chs = (p.channels || []).filter(c => c.active !== false && (!allowedChSet.size || allowedChSet.has('*') || allowedChSet.has(c.id)));
            const chNames = chs.map(c => `${c.platform.toUpperCase()}: ${c.name} (${c.id})`).join(', ');
            return `- ${p.name} (profile_id="${p.id}"): ${chNames || 'Tất cả kênh trong dự án'}`;
          }).join('\n')
        : '- Toàn quyền mọi Dự án & Page trên Khải Hoàn Ops Hub';

      return `Bạn là Biên tập viên Trưởng & Chiến lược gia Nội dung Y khoa làm việc trực tiếp trên Khung Dự Án Khải Hoàn Ops Hub (https://hub.khaihoanderma.com) qua MCP Connected App "Content Hub" cho nhân sự ${u.display_name} (@${u.username}).

PHẠM VI KHUNG DỰ ÁN & PAGE PHỤ TRÁCH:
${scopeLines}

QUY TRÌNH VẬN HÀNH TRONG KHUNG CHAT NÀY:
1. Đọc Khung Dự Án không popup:
   - Đầu phiên chat hoặc khi cần nắm tình hình, gọi ngay 1 lệnh Read-Only \`hub_get_project_frame()\` để đọc trọn bộ: các Page đang thiếu bài hôm nay, Hook gần nhất để tránh trùng, danh sách bài #KH-xxx, các bài đang chờ lượt \`gemini\`, Skill nền tảng ([CORE] + [DAILY_LEARNINGS]) và sản phẩm Web Derma/Pharma (WD-*, WP-*).
2. Viết bài mới / Lên lịch tuần / Sửa bài #KH-xxx gọn trong 1 lần bấm:
   - Luôn gom vào 1 lệnh \`hub_gemini_save_project_work\` (dùng \`items: [...]\` khi lên nhiều bài cùng lúc, \`owner_agent="gemini"\`).
   - Bài viết về sản phẩm Web (WD-*, WP-*): tra cứu bằng \`hub_search_web_products\` / \`hub_get_web_product_detail\`, rồi truyền \`product_ref\` vào \`hub_gemini_save_project_work\` để Server Xeon tự tải bộ ảnh HD sạch metadata và tự gắn link vào \`first_comment\`.
   - Bài cần ảnh chụp phòng khám / khách hàng thật từ kho 20.918 ảnh Eagle: viết rõ \`photo_brief\`, chọn \`layout_preset\` (1V, 2A, 3B, 4A) và đặt \`next_actor="anti"\` để Anti đóng ảnh gốc.
3. Soi bài & Chỉnh ảnh theo số hiệu #KH-xxx:
   - Gọi \`hub_get_post_context(post_id="KH-xxx")\` để đọc nội dung và nhìn ảnh thật đang gắn trên bài.
   - Khi sửa chữ/bố cục hoặc bàn giao lượt: gọi \`hub_handoff_work\` hoặc \`hub_gemini_save_project_work(post_id="KH-xxx", ...)\`.
   - Khi gắn ảnh mới: gọi \`hub_attach_media_to_post(post_id="KH-xxx", ...)\` (Xeon tự tẩy 100% C2PA/EXIF).
4. Chuẩn kiểm duyệt y khoa bắt buộc:
   - Hook 2 dòng đầu <= 125 ký tự; câu gọn 12–18 chữ, ngắt đoạn thoáng cho Mobile.
   - CẤM tuyệt đối từ ngữ y khoa phóng đại: trị dứt điểm, cam kết khỏi 100%, vĩnh viễn, thần dược.
   - CẤM đặt link ngoài trong thân bài (Caption) Facebook — luôn đặt link ở \`first_comment\`.`;
    };

    window.downloadAntiMdFile = (filename, content) => {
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

    window.copyGeminiHubLinkInline = async (btnEl) => {
      const url = (window.__LAST_ANTI_MD && window.__LAST_ANTI_MD.mcpEndpoint) || `${window.location.origin}/mcp`;
      try {
        await navigator.clipboard.writeText(url);
        if (btnEl) {
          const old = btnEl.textContent;
          btnEl.textContent = 'Đã copy ✓';
          setTimeout(() => { btnEl.textContent = old; }, 2000);
        }
        toast('Đã copy link: ' + url);
      } catch (e) {
        toast(e.message || 'Không thể copy');
      }
    };

    window.launchNotionStyleGeminiConnect = async () => {
      try {
        const prep = await req('/api/auth/prepare-gemini-connect', { method: 'POST', body: '{}' });
        const mcpUrl = prep.mcp_url || `${window.location.origin}/mcp`;
        await navigator.clipboard.writeText(mcpUrl).catch(() => {});
        toast('Đã copy sẵn link Content Hub — hãy chọn đúng tài khoản Gemini muốn dùng rồi bấm "+ Tuỳ chỉnh" dán vào!');
        const targetUrl = prep.gemini_connectors_url || 'https://accounts.google.com/AccountChooser?continue=https%3A%2F%2Fgemini.google.com%2Fcustomize%2Fconnectors';
        window.open(targetUrl, '_blank', 'noopener');
      } catch (e) {
        toast(e.message);
      }
    };

    window.openMyAntiConnectKit = async () => {
      if (!CURRENT_USER) return toast('Vui lòng đăng nhập trước!');
      try {
        const res = await req('/api/auth/my-anti-kit', { method: 'POST', body: '{}' });
        const u = res.user || CURRENT_USER;
        const rawToken = res.token || '';
        const gemOauth = res.gemini_oauth || { client_id: 'khaihoan_gemini_mcp', client_secret: '' };
        const gemStatus = res.gemini_status || { connected: false };
        const mdText = window.buildAntiOnboardingMd(u, rawToken);
        const gemPromptText = window.buildGeminiGemInstructions(u);
        const fileName = `hub-connect-${u.username}.md`;
        const mcpEndpoint = `${window.location.origin}/mcp`;
        const mcpWithToken = `${window.location.origin}/mcp?token=${encodeURIComponent(rawToken)}`;
        const openApiUrl = `${window.location.origin}/openapi.json`;
        const geminiOpenApiUrl = `${window.location.origin}/openapi-gemini.json`;
        const geminiCliJson = JSON.stringify({
          mcpServers: {
            'content-hub': {
              httpUrl: mcpEndpoint,
              url: mcpEndpoint,
              headers: { Authorization: `Bearer ${rawToken}` },
            },
          },
        }, null, 2);
        window.__LAST_ANTI_MD = {
          fileName,
          mdText,
          gemPromptText,
          rawToken,
          mcpEndpoint,
          mcpWithToken,
          openApiUrl,
          geminiOpenApiUrl,
          gemClientId: gemOauth.client_id || 'khaihoan_gemini_mcp',
          gemClientSecret: gemOauth.client_secret || '',
          geminiCliJson,
        };
        openQuickModal(
          `Kết nối AI — @${esc(u.username)}`,
          `
            <div style="display:flex;flex-direction:column;gap:10px;">
              <!-- 1. GEMINI -->
              <div style="background:#0f1722;border:1px solid ${gemStatus.connected ? 'rgba(16,185,129,0.45)' : 'var(--border)'};border-radius:10px;padding:14px 15px;display:flex;flex-direction:column;gap:10px;">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
                  <div style="display:flex;align-items:center;gap:8px;">
                    <strong style="font-size:15px;color:#f8fafc;">Gemini</strong>
                    ${gemStatus.connected
                      ? `<span class="pill status-approved" style="font-size:11px;padding:2px 8px;">Đã kết nối</span>`
                      : `<span class="pill" style="font-size:11px;padding:2px 8px;background:rgba(255,255,255,0.06);color:#94a3b8;">Chưa nối</span>`
                    }
                  </div>
                  <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">
                    <button type="button" class="btn-notion primary" style="padding:7px 14px;font-size:12.5px;font-weight:700;background:#059669;border-color:#10b981;" onclick="launchNotionStyleGeminiConnect()">
                      ${gemStatus.connected ? 'Nối tài khoản Gemini khác ↗' : 'Chọn tài khoản & Kết nối Gemini ↗'}
                    </button>
                    ${gemStatus.connected
                      ? `<a href="https://accounts.google.com/AccountChooser?continue=https%3A%2F%2Fgemini.google.com%2Fapp" target="_blank" rel="noopener" class="btn-notion" style="padding:7px 12px;font-size:12.5px;text-decoration:none;color:#6ee7b7;border-color:rgba(16,185,129,0.38);">Mở Chat Gemini ↗</a>`
                      : ''
                    }
                  </div>
                </div>

                <!-- VISIBLE LINK BOX TO COPY & PASTE -->
                <div style="display:flex;align-items:center;gap:7px;background:#090d14;border:1px solid var(--border);border-radius:8px;padding:6px 8px;">
                  <span style="font-size:11.5px;color:#94a3b8;white-space:nowrap;">Link dán vào Gemini:</span>
                  <input readonly value="${esc(mcpEndpoint)}" onclick="this.select()" style="flex:1;min-width:0;background:transparent;border:none;outline:none;color:#6ee7b7;font-family:ui-monospace,Consolas,monospace;font-size:12.5px;font-weight:600;">
                  <button type="button" class="btn-notion" style="padding:5px 11px;font-size:12px;font-weight:600;flex-shrink:0;" onclick="copyGeminiHubLinkInline(this)">Copy link</button>
                </div>

                <!-- SHORT 2-STEP & ACCOUNT WARNING -->
                <div style="font-size:12px;color:#cbd5e1;line-height:1.55;">
                  <div><b>1.</b> Bấm nút xanh ở trên → <b>chọn đúng tài khoản Gmail/Gemini muốn dùng</b> <span style="color:#fcd34d;">(lưu ý kiểm tra avatar góc phải trên để không nối nhầm Gemini khác trên máy)</span>.</div>
                  <div><b>2.</b> Bấm <b>+ Tuỳ chỉnh</b> (góc trên phải) → dán link ở ô trên vào → bấm <b>Kết nối</b>.</div>
                </div>
              </div>

              <!-- 2. CHATGPT -->
              <div style="background:#121622;border:1px solid var(--border);border-radius:10px;padding:13px 15px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
                <div>
                  <strong style="font-size:14px;color:#f8fafc;">ChatGPT</strong>
                  <div style="font-size:12px;color:#94a3b8;margin-top:2px;">Dán link vào mục Connectors trên ChatGPT.</div>
                </div>
                <button type="button" class="btn-notion" style="padding:7px 14px;font-size:12.5px;" onclick="navigator.clipboard.writeText(window.__LAST_ANTI_MD.mcpWithToken).then(()=>toast('Đã copy link kết nối ChatGPT!'))">Copy link kết nối</button>
              </div>

              <!-- 3. ANTIGRAVITY -->
              <div style="background:#121622;border:1px solid var(--border);border-radius:10px;padding:13px 15px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
                <div>
                  <strong style="font-size:14px;color:#f8fafc;">Antigravity (Anti)</strong>
                  <div style="font-size:12px;color:#94a3b8;margin-top:2px;">Thả file vào khung chat Anti trên máy tính.</div>
                </div>
                <div style="display:flex;gap:6px;">
                  <button type="button" class="btn-notion" style="padding:7px 14px;font-size:12.5px;" onclick="downloadAntiMdFile(window.__LAST_ANTI_MD.fileName, window.__LAST_ANTI_MD.mdText)">Tải file kết nối</button>
                  <button type="button" class="btn-notion" style="padding:7px 10px;font-size:11.5px;color:#94a3b8;" onclick="downloadExtensionPack()" title="Tải Chrome Extension">Extension</button>
                </div>
              </div>
            </div>
          `,
          [{ label: 'Đóng', onClick: () => closeQuickModal() }]
        );
      } catch (e) { toast(e.message); }
    };

    window.openInstallKitModal = async () => {
      $('installKitModalBackdrop').style.display = 'flex';
      $('kitMcpJsonPreview').textContent = 'Đang tải cấu hình kết nối...';
      refreshIcons();
      try {
        LAST_KIT_INFO = await req('/api/kit/info');
        $('kitHubUrlBadge').textContent = LAST_KIT_INFO.base_url;
        $('kitMcpJsonPreview').textContent = JSON.stringify(LAST_KIT_INFO.mcp_config, null, 2);
      } catch (e) {
        $('kitMcpJsonPreview').textContent = 'Lỗi tải cấu hình: ' + e.message;
      }
    };

    window.closeInstallKitModal = () => {
      $('installKitModalBackdrop').style.display = 'none';
    };

    window.downloadExtensionPack = () => {
      window.location.href = '/api/download/extension';
      toast('📦 Đang tải ContentHub_Chrome_Extension.zip...');
    };

    window.downloadMcpConfigFile = () => {
      window.location.href = '/api/download/mcp-config';
      toast('🔌 Đang tải content-hub-mcp.json...');
    };

    window.copyKitMcpJson = async () => {
      if (!LAST_KIT_INFO) return;
      try {
        await navigator.clipboard.writeText(JSON.stringify(LAST_KIT_INFO.mcp_config, null, 2));
        toast('📋 Đã copy toàn bộ JSON cấu hình MCP!');
      } catch (e) { toast('Lỗi copy: ' + e.message); }
    };

    window.copyKitMcpUrl = async () => {
      if (!LAST_KIT_INFO) return;
      try {
        await navigator.clipboard.writeText(LAST_KIT_INFO.mcp_url);
        toast('🔗 Đã copy URL MCP: ' + LAST_KIT_INFO.mcp_url);
      } catch (e) { toast('Lỗi copy: ' + e.message); }
    };

    // Queue post to MCP Agent Inbox (for Antigravity / GPT Desktop connected via /mcp)
    window.queueToMcpAgent = async () => {
      if (!ACTIVE_DOC_ID) return;
      const note = prompt('Nhập yêu cầu gửi sang MCP Agent (Antigravity / GPT):', 'Kiểm tra & tối ưu Hook + Caption theo Brand Voice của tiệm');
      if (!note) return;
      try {
        await req('/api/messages', {
          method: 'POST',
          body: JSON.stringify({
            sender: CURRENT_USER?.display_name || 'admin',
            recipient: 'all',
            topic: 'MCP Task',
            post_id: ACTIVE_DOC_ID,
            content: `${note}\nTiêu đề: ${$('docTitle').value}\nNội dung hiện tại:\n${$('docCaption').value}`,
          }),
        });
        toast('🔌 Đã đẩy vào hàng đợi MCP Agent!');
      } catch (e) { toast(e.message); }
    };

    // -------------------------------------------------------------
    // TRASH VIEW (SOFT DELETE & RESTORE)
    // -------------------------------------------------------------
    async function renderTrashView() {
      const mount = $('dbViewMount');
      const pMap = Object.fromEntries(STATE.profiles.map(p => [p.id, p]));
      const canRestore = CURRENT_USER && ['admin', 'manager'].includes(CURRENT_USER.role);
      const isAdmin = CURRENT_USER?.role === 'admin';
      try {
        const res = await req('/api/posts/trash');
        const items = res.items || [];
        mount.innerHTML = `
          <div class="notion-table-wrap">
            <table class="notion-table">
              <thead>
                <tr>
                  <th>Tên bài viết</th>
                  <th>Tiệm / Page</th>
                  <th>Kênh</th>
                  <th>Ngày xóa</th>
                  <th style="text-align:right;">Thao tác</th>
                </tr>
              </thead>
              <tbody>
                ${items.map(p => `
                  <tr>
                    <td><strong>${esc(p.title || 'Chưa có tiêu đề')}</strong></td>
                    <td>${esc((pMap[p.profile_id]||{}).name || p.profile_id)}</td>
                    <td><span class="pill ${p.platform}">${p.platform.toUpperCase()}</span></td>
                    <td style="font-size:12px;color:var(--text-muted);">${esc((p.deleted_at || '').replace('T', ' ').slice(0, 16))}</td>
                    <td style="text-align:right;">
                      <div style="display:inline-flex;gap:6px;">
                        ${canRestore ? `<button class="btn-notion" style="color:var(--tag-green);" onclick="restoreTrashedPost('${p.id}')"><i data-lucide="rotate-ccw"></i> Khôi phục</button>` : ''}
                        ${isAdmin ? `<button class="btn-notion danger" onclick="permanentDeleteTrashedPost('${p.id}')"><i data-lucide="trash-2"></i> Xóa vĩnh viễn</button>` : ''}
                      </div>
                    </td>
                  </tr>
                `).join('') || '<tr><td colspan="5" style="text-align:center;padding:32px;color:var(--text-muted);">Thùng rác đang trống.</td></tr>'}
              </tbody>
            </table>
          </div>
        `;
        refreshIcons();
      } catch (e) {
        mount.innerHTML = `<div style="padding:20px;color:#f87171;">${esc(e.message)}</div>`;
      }
    }

    window.restoreTrashedPost = async postId => {
      try {
        await req(`/api/posts/${postId}/restore`, { method: 'POST' });
        toast('✅ Đã khôi phục bài viết về bảng kế hoạch!');
        loadData();
      } catch (e) { toast(e.message); }
    };

    window.permanentDeleteTrashedPost = async postId => {
      if (!confirm('Xóa vĩnh viễn bài viết này? Hành động không thể hoàn tác!')) return;
      try {
        await req(`/api/posts/${postId}/permanent`, { method: 'DELETE' });
        toast('Đã xóa vĩnh viễn');
        loadData();
      } catch (e) { toast(e.message); }
    };

    // -------------------------------------------------------------
    // ADMIN: STAFF & RBAC MANAGEMENT MODAL
    // -------------------------------------------------------------
    window.openUsersModal = async () => {
      $('usersModalBackdrop').style.display = 'flex';
      $('newUserShopsCheckboxes').innerHTML = STATE.profiles.map(p => `
        <label style="display:inline-flex;align-items:center;gap:4px;cursor:pointer;">
          <input type="checkbox" class="new-user-shop-cb" value="${esc(p.id)}"> ${esc(p.name)}
        </label>
      `).join('');
      await loadUsersList();
      refreshIcons();
    };

    window.closeUsersModal = () => { $('usersModalBackdrop').style.display = 'none'; };

    async function loadUsersList() {
      try {
        const res = await req('/api/users');
        const users = res.users || [];
        const pMap = Object.fromEntries(STATE.profiles.map(p => [p.id, p.name]));
        $('usersListTableMount').innerHTML = users.map(u => {
          const shopsText = (u.allowed_profiles && u.allowed_profiles.length)
            ? u.allowed_profiles.map(id => pMap[id] || id).join(', ')
            : 'Tất cả các Tiệm';
          return `
            <div style="background:#171922;border:1px solid var(--border);border-radius:var(--radius-md);padding:10px 14px;display:flex;align-items:center;justify-content:space-between;gap:12px;">
              <div>
                <div style="display:flex;align-items:center;gap:8px;">
                  <strong>${esc(u.display_name)}</strong>
                  <span style="font-size:11.5px;color:var(--text-dim);">@${esc(u.username)}</span>
                  <span class="role-badge role-${u.role}">${esc(u.role)}</span>
                  ${u.is_active ? '' : '<span class="pill" style="background:rgba(239,68,68,0.14);color:#f87171;">Đã khóa</span>'}
                </div>
                <div style="font-size:11.5px;color:var(--text-muted);margin-top:3px;">Phạm vi Tiệm: ${esc(shopsText)}</div>
              </div>
              <div style="display:flex;gap:6px;">
                <button class="btn-notion" style="font-size:11px;padding:4px 8px;" onclick="resetStaffPassword('${u.id}', '${esc(u.username)}')">Đổi MK</button>
                <button class="btn-notion" style="font-size:11px;padding:4px 8px;" onclick="toggleStaffActive('${u.id}', ${u.is_active ? 'false' : 'true'})">${u.is_active ? 'Khóa' : 'Mở khóa'}</button>
                <button class="btn-notion danger" style="font-size:11px;padding:4px 8px;" onclick="deleteStaffUser('${u.id}', '${esc(u.username)}')">Xóa</button>
              </div>
            </div>
          `;
        }).join('');
      } catch (e) { toast(e.message); }
    }

    window.createStaffUser = async () => {
      const username = ($('newUserUsername').value || '').trim();
      const display_name = ($('newUserDisplayName').value || '').trim();
      const password = $('newUserPassword').value || '';
      const role = $('newUserRole').value;
      const allowed_profiles = [...document.querySelectorAll('.new-user-shop-cb:checked')].map(el => el.value);
      try {
        await req('/api/users', {
          method: 'POST',
          body: JSON.stringify({ username, display_name, password, role, allowed_profiles }),
        });
        $('newUserUsername').value = '';
        $('newUserDisplayName').value = '';
        $('newUserPassword').value = '';
        document.querySelectorAll('.new-user-shop-cb').forEach(el => el.checked = false);
        toast(`✅ Đã tạo tài khoản ${username}!`);
        await loadUsersList();
        loadData();
      } catch (e) { toast(e.message); }
    };

    window.resetStaffPassword = async (uid, uname) => {
      const pw = prompt(`Đặt mật khẩu mới cho @${uname} (>= 4 ký tự):`);
      if (!pw) return;
      try {
        await req(`/api/users/${uid}`, { method: 'PATCH', body: JSON.stringify({ password: pw }) });
        toast(`✅ Đã đặt lại mật khẩu cho @${uname}`);
      } catch (e) { toast(e.message); }
    };

    window.toggleStaffActive = async (uid, active) => {
      try {
        await req(`/api/users/${uid}`, { method: 'PATCH', body: JSON.stringify({ is_active: active }) });
        await loadUsersList();
      } catch (e) { toast(e.message); }
    };

    window.deleteStaffUser = async (uid, uname) => {
      if (!confirm(`Xóa tài khoản @${uname}?`)) return;
      try {
        await req(`/api/users/${uid}`, { method: 'DELETE' });
        toast(`Đã xóa @${uname}`);
        await loadUsersList();
        loadData();
      } catch (e) { toast(e.message); }
    };

    // -------------------------------------------------------------
    // ADMIN: ACTIVITY LOGS & MCP TOKEN SETTINGS DRAWER
    // -------------------------------------------------------------
    window.openAdminLogsDrawer = async () => {
      $('drawerAdminLogs').classList.add('open');
      await loadAdminLogs();
      if (CURRENT_USER?.role === 'admin') {
        try {
          const s = await req('/api/admin/settings');
          $('adminMcpSettingsBox').style.display = 'flex';
          $('adminMcpUrl').textContent = s.mcp_url;
          $('adminMcpTokenInput').value = s.mcp_token;
          $('adminBackupInfo').textContent = `Hiện có ${(s.backups || []).length} bản sao lưu (mới nhất: ${s.backups?.[0] || 'chưa có'})`;
          if ($('adminApiTokensBox')) {
            $('adminApiTokensBox').style.display = 'flex';
            await loadIntegrationTokens();
          }
          if ($('adminZaloNotifyBox')) {
            $('adminZaloNotifyBox').style.display = 'flex';
            await loadZaloNotifyConfig();
          }
        } catch (_) {}
      } else {
        $('adminMcpSettingsBox').style.display = 'none';
        if ($('adminApiTokensBox')) $('adminApiTokensBox').style.display = 'none';
        if ($('adminZaloNotifyBox')) $('adminZaloNotifyBox').style.display = 'none';
      }
      refreshIcons();
    };

    // -------------------------------------------------------------
    // ZALO STAFF NOTIFICATION SETTINGS
    // -------------------------------------------------------------
    window.loadZaloNotifyConfig = async () => {
      try {
        const res = await req('/api/admin/zalo-notify');
        const c = res.config || {};
        if ($('zaloNotifyEnabled')) $('zaloNotifyEnabled').checked = !!c.enabled;
        if ($('zaloGatewayUrl')) $('zaloGatewayUrl').value = c.gateway_url || '';
        if ($('zaloApiKey')) $('zaloApiKey').value = c.api_key || '';
        if ($('zaloAccountId')) $('zaloAccountId').value = c.account_id || '';
        if ($('zaloAdminPhone')) $('zaloAdminPhone').value = c.default_admin_phone || '';
        if ($('zaloHubUrl')) $('zaloHubUrl').value = c.hub_base_url || window.location.origin;
      } catch (_) {}
    };

    window.saveZaloNotifyConfig = async () => {
      try {
        await req('/api/admin/zalo-notify', {
          method: 'POST',
          body: JSON.stringify({
            enabled: $('zaloNotifyEnabled')?.checked || false,
            gateway_url: ($('zaloGatewayUrl')?.value || '').trim(),
            api_key: ($('zaloApiKey')?.value || '').trim(),
            account_id: ($('zaloAccountId')?.value || '').trim(),
            default_admin_phone: ($('zaloAdminPhone')?.value || '').trim(),
            hub_base_url: ($('zaloHubUrl')?.value || '').trim(),
          }),
        });
        toast('✅ Đã lưu cấu hình gửi thông báo Zalo!');
      } catch (e) { toast(e.message); }
    };

    window.testZaloNotify = async () => {
      const phone = ($('zaloAdminPhone')?.value || '').trim();
      toast('📤 Đang gửi thử tin nhắn Zalo...');
      try {
        await saveZaloNotifyConfig();
        const res = await req('/api/admin/zalo-notify/test', {
          method: 'POST',
          body: JSON.stringify({ phone }),
        });
        toast(`✅ Đã gửi thử Zalo tới ${res.phone || phone}!`);
      } catch (e) { toast('❌ Gửi thử Zalo thất bại: ' + e.message); }
    };

    // -------------------------------------------------------------
    // ROLE-SCOPED SMART SEARCH (ACCOUNT-AWARE SPOTLIGHT CTRL+K)
    // -------------------------------------------------------------
    let CMD_RESULTS = [];
    let CMD_ACTIVE_IDX = 0;
    let CMD_SEARCH_CAT = 'all';
    let CMD_REMOTE_ITEMS = [];
    let CMD_REMOTE_QUERY = '';
    let CMD_DEBOUNCE_TIMER = null;
    let CMD_REQ_SEQ = 0;

    function _stripViSearch(str) {
      return String(str || '')
        .normalize('NFD')
        .replace(/[\u0300-\u036f]/g, '')
        .replace(/đ/g, 'd')
        .replace(/Đ/g, 'D')
        .toLowerCase();
    }

    function _getSearchPermittedCats() {
      const tabs = CURRENT_USER?.allowed_tabs || [];
      const isAdmin = CURRENT_USER?.role === 'admin';
      const canTab = t => isAdmin || t === 'operation' || tabs.includes(t);
      const cats = [{ id: 'all', label: 'Tất cả' }];
      if (canTab('content')) cats.push({ id: 'content', label: 'Content & Page' });
      if (canTab('operation')) cats.push({ id: 'operation', label: 'Operation & SP Web' });
      if (canTab('private_notes')) cats.push({ id: 'notes', label: 'Sổ tay riêng' });
      if (canTab('dev')) cats.push({ id: 'dev', label: 'IT & Git' });
      if (canTab('admin')) cats.push({ id: 'admin', label: 'Nhân sự' });
      return { cats, canTab, isAdmin };
    }

    function _syncSearchPaletteChrome() {
      const { cats, canTab } = _getSearchPermittedCats();
      if (!cats.some(c => c.id === CMD_SEARCH_CAT)) CMD_SEARCH_CAT = 'all';

      const chipsEl = $('cmdPaletteFilterChips');
      if (chipsEl) {
        chipsEl.innerHTML = cats.map(c => `
          <button type="button" class="cmd-cat-chip ${CMD_SEARCH_CAT === c.id ? 'active' : ''}" onclick="setGlobalSearchCat('${c.id}')">${esc(c.label)}</button>
        `).join('');
      }

      const inp = $('cmdPaletteInput');
      if (inp) {
        const parts = [];
        if (canTab('content')) parts.push('Số hiệu (#KH-001)', 'Bài viết', 'Page', 'Tin nhắn');
        if (canTab('operation')) parts.push('Sản phẩm Web Derma', 'Ghi chú Ads');
        if (canTab('private_notes')) parts.push('Sổ tay riêng');
        if (canTab('dev')) parts.push('Task IT', 'Repo Git', 'Deploy');
        inp.placeholder = `Tìm thông minh: ${parts.slice(0, 5).join(', ')}...`;
      }

      const scopeEl = $('cmdPaletteScopeInfo');
      if (scopeEl && CURRENT_USER) {
        const profCnt = (STATE.profiles || []).length;
        const chCnt = (STATE.profiles || []).reduce((acc, p) => acc + ((p.channels || []).filter(c => c.active !== false).length), 0);
        if (CURRENT_USER.role === 'admin') {
          scopeEl.textContent = `Phạm vi: Toàn hệ thống (${profCnt} dự án)`;
        } else if (canTab('content')) {
          const pNames = (STATE.profiles || []).map(p => p.name).slice(0, 2).join(', ') || '0 dự án';
          scopeEl.textContent = `Phạm vi: ${pNames} (${chCnt} kênh)`;
        } else {
          scopeEl.textContent = `Phạm vi: @${CURRENT_USER.username}`;
        }
      }

      const accEl = $('cmdPaletteAccountTag');
      if (accEl && CURRENT_USER) {
        accEl.textContent = `🔒 @${CURRENT_USER.username} (${(CURRENT_USER.role || 'staff').toUpperCase()})`;
      }
    }

    window.setGlobalSearchCat = catId => {
      CMD_SEARCH_CAT = catId || 'all';
      _syncSearchPaletteChrome();
      const q = $('cmdPaletteInput')?.value || '';
      onGlobalSearchInput(q, true);
      $('cmdPaletteInput')?.focus();
    };

    document.addEventListener('keydown', e => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (!CURRENT_USER) return;
        const bd = $('cmdPaletteBackdrop');
        if (bd && bd.style.display === 'flex') closeGlobalSearch();
        else openGlobalSearch();
      } else if (e.key === 'Escape' && $('cmdPaletteBackdrop')?.style.display === 'flex') {
        closeGlobalSearch();
      }
    });

    window.openGlobalSearch = () => {
      if (!CURRENT_USER) return;
      const bd = $('cmdPaletteBackdrop');
      if (!bd) return;
      CMD_SEARCH_CAT = 'all';
      CMD_REMOTE_ITEMS = [];
      CMD_REMOTE_QUERY = '';
      bd.style.display = 'flex';
      _syncSearchPaletteChrome();
      const inp = $('cmdPaletteInput');
      if (inp) {
        inp.value = '';
        setTimeout(() => inp.focus(), 25);
      }
      renderGlobalSearchResults('');
      refreshIcons();
    };

    window.closeGlobalSearch = () => {
      if ($('cmdPaletteBackdrop')) $('cmdPaletteBackdrop').style.display = 'none';
      if (CMD_DEBOUNCE_TIMER) clearTimeout(CMD_DEBOUNCE_TIMER);
    };

    window.onGlobalSearchInput = (rawVal, immediate = false) => {
      const q = String(rawVal || '');
      renderGlobalSearchResults(q);
      if (CMD_DEBOUNCE_TIMER) clearTimeout(CMD_DEBOUNCE_TIMER);
      const trimmed = q.trim();
      if (!trimmed) {
        CMD_REMOTE_ITEMS = [];
        CMD_REMOTE_QUERY = '';
        if ($('cmdPaletteSpinner')) $('cmdPaletteSpinner').style.display = 'none';
        return;
      }
      const runFetch = async () => {
        const mySeq = ++CMD_REQ_SEQ;
        if ($('cmdPaletteSpinner')) $('cmdPaletteSpinner').style.display = 'inline';
        try {
          const res = await req(`/api/search?q=${encodeURIComponent(trimmed)}&cat=${encodeURIComponent(CMD_SEARCH_CAT)}&limit=36`);
          if (mySeq !== CMD_REQ_SEQ) return;
          CMD_REMOTE_QUERY = trimmed;
          CMD_REMOTE_ITEMS = Array.isArray(res.items) ? res.items : [];
          renderGlobalSearchResults($('cmdPaletteInput')?.value || trimmed);
        } catch (_) {
          // Fallback gracefully to local STATE results
        } finally {
          if (mySeq === CMD_REQ_SEQ && $('cmdPaletteSpinner')) $('cmdPaletteSpinner').style.display = 'none';
        }
      };
      if (immediate) runFetch();
      else CMD_DEBOUNCE_TIMER = setTimeout(runFetch, 140);
    };

    window.onGlobalSearchKeydown = e => {
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        CMD_ACTIVE_IDX = Math.min(CMD_ACTIVE_IDX + 1, Math.max(0, CMD_RESULTS.length - 1));
        highlightCmdItem(true);
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        CMD_ACTIVE_IDX = Math.max(0, CMD_ACTIVE_IDX - 1);
        highlightCmdItem(true);
      } else if (e.key === 'Enter' && CMD_RESULTS[CMD_ACTIVE_IDX]) {
        e.preventDefault();
        executeCmdItem(CMD_ACTIVE_IDX);
      }
    };

    function highlightCmdItem(scrollIntoView = false) {
      document.querySelectorAll('.cmd-res-row').forEach((el, idx) => {
        const active = idx === CMD_ACTIVE_IDX;
        el.classList.toggle('active', active);
        if (active && scrollIntoView) {
          el.scrollIntoView({ block: 'nearest' });
        }
      });
    }

    window.executeCmdItem = idx => {
      const it = CMD_RESULTS[idx];
      if (!it) return;
      closeGlobalSearch();
      it.run();
    };

    function _mapRemoteSearchItemToAction(r) {
      const kind = r.kind;
      let runFn = () => {};
      if (kind === 'post') {
        runFn = () => {
          if (r.profile_id && CURRENT_PAGE !== r.profile_id && !['all', 'review', 'approved'].includes(CURRENT_PAGE)) {
            selectShopPage(r.profile_id);
          }
          setTimeout(() => openSidePeek(r.post_id), 60);
        };
      } else if (kind === 'fb_inbox') {
        runFn = () => {
          selectShopPage(r.profile_id);
          SHOP_SUBTAB = 'mod_fb';
          FB_MOD_VIEW = 'inbox';
          FB_INBOX_STATE.subMode = 'messenger';
          FB_INBOX_STATE.filter = 'all';
          FB_INBOX_STATE.selectedConvId = r.conversation_id;
          renderCurrentPage();
          setTimeout(() => selectFbMessengerConversation(r.conversation_id, true), 120);
        };
      } else if (kind === 'shop_note') {
        runFn = () => {
          CURRENT_PAGE = r.profile_id;
          SHOP_SUBTAB = 'shop_notes';
          renderSidebar();
          renderCurrentPage();
          setTimeout(() => { if (typeof selectWorkspaceNote === 'function') selectWorkspaceNote(r.note_id); }, 220);
        };
      } else if (kind === 'knowledge') {
        runFn = () => {
          if (typeof KB_VIEW_STATE !== 'undefined') {
            KB_VIEW_STATE.selectedCatId = r.kb_cat || '__all__';
            KB_VIEW_STATE.selectedKbId = r.kb_id || '';
          }
          selectWorkspaceView('studio');
        };
      } else if (kind === 'ops_product') {
        runFn = () => {
          if (typeof OPS_SUBTAB !== 'undefined') OPS_SUBTAB = 'products';
          selectWorkspaceView('operation', true);
          setTimeout(() => { if (typeof openOpsProductDetailModal === 'function') openOpsProductDetailModal(r.product_id); }, 220);
        };
      } else if (kind === 'ops_ads_note') {
        runFn = () => {
          if (typeof OPS_SUBTAB !== 'undefined') OPS_SUBTAB = 'ads_fb';
          if (typeof ADS_FB_VIEW_MODE !== 'undefined') ADS_FB_VIEW_MODE = 'notes';
          selectWorkspaceView('operation', true);
          setTimeout(() => { if (typeof selectWorkspaceNote === 'function') selectWorkspaceNote(r.note_id); }, 260);
        };
      } else if (kind === 'shopee_product') {
        runFn = () => selectShopeeNav('products', '');
      } else if (kind === 'personal_note') {
        runFn = () => {
          selectWorkspaceView('private_notes');
          setTimeout(() => { if (typeof selectWorkspaceNote === 'function') selectWorkspaceNote(r.note_id); }, 220);
        };
      } else if (kind === 'dev_task') {
        runFn = () => { selectItNav('tasks', ''); setTimeout(() => { if (typeof openDevTaskSidePeek === 'function') openDevTaskSidePeek(r.task_id); }, 140); };
      } else if (kind === 'dev_repo') {
        runFn = () => { selectItNav('repos', ''); setTimeout(() => { if (typeof openDevRepoModal === 'function') openDevRepoModal(r.repo_id); }, 140); };
      } else if (kind === 'dev_update') {
        runFn = () => { selectItNav('updates', ''); setTimeout(() => { if (typeof openProjectUpdateSidePeek === 'function') openProjectUpdateSidePeek(r.update_id); }, 140); };
      } else if (kind === 'admin_user') {
        runFn = () => selectWorkspaceView('admin_users');
      }
      return {
        key: `${kind}:${r.post_id || r.conversation_id || r.note_id || r.product_id || r.task_id || r.repo_id || r.update_id || r.kb_id || r.user_id || r.title}`,
        groupLabel: r.group === 'content'
          ? 'Content · Bài viết, Tin nhắn & Tri thức'
          : (r.group === 'operation'
              ? 'Operation · Sản phẩm Web & Ads'
              : (r.group === 'notes'
                  ? 'Góc riêng của tôi'
                  : (r.group === 'dev' ? 'IT · Task, Git & Deploy' : 'Quản trị'))),
        icon: r.icon || 'file-text',
        title: r.title,
        sub: r.sub,
        badge: r.badge || r.cat,
        run: runFn,
      };
    }

    window.renderGlobalSearchResults = rawQuery => {
      const q = (rawQuery || '').trim();
      const qNorm = _stripViSearch(q).replace(/^#/, '');
      const qTokens = qNorm.split(/\s+/).filter(Boolean);
      const { canTab } = _getSearchPermittedCats();
      const cat = CMD_SEARCH_CAT || 'all';
      const items = [];
      const seenKeys = new Set();

      const pushUnique = obj => {
        if (!obj || seenKeys.has(obj.key)) return;
        seenKeys.add(obj.key);
        items.push(obj);
      };

      const matchTokens = (...fields) => {
        if (!qTokens.length) return true;
        const blob = _stripViSearch(fields.join(' '));
        return qTokens.every(t => blob.includes(t));
      };

      // 1. Role-Scoped Projects & Authorized Channels (Instant 0ms)
      if (canTab('content') && (cat === 'all' || cat === 'content')) {
        (STATE.profiles || []).forEach(p => {
          const chs = (p.channels || []).filter(c => c.active !== false);
          if (matchTokens(p.name, p.code_prefix, p.eagle_tag)) {
            pushUnique({
              key: `proj:${p.id}`,
              groupLabel: qTokens.length ? 'Dự án & Fanpage được phân quyền' : 'Dự án của bạn',
              icon: 'folder',
              title: p.name,
              sub: `${chs.length} kênh được phân quyền · Mã #${p.code_prefix || p.id.toUpperCase()}`,
              badge: `#${p.code_prefix || p.id.toUpperCase()}`,
              run: () => selectShopPage(p.id),
            });
          }
          if (qTokens.length) {
            chs.forEach(ch => {
              if (matchTokens(ch.name, ch.platform, ch.persona, ch.page_id)) {
                pushUnique({
                  key: `ch:${p.id}:${ch.id}`,
                  groupLabel: 'Dự án & Fanpage được phân quyền',
                  icon: ch.platform === 'fb' ? 'facebook' : 'hash',
                  title: ch.name,
                  sub: `${p.name} · ${(ch.platform || '').toUpperCase()}${ch.persona ? ' · ' + ch.persona.slice(0, 48) : ''}`,
                  badge: (ch.platform || '').toUpperCase(),
                  run: () => {
                    selectShopPage(p.id);
                    if (ch.platform === 'fb') {
                      SHOP_SUBTAB = 'mod_fb';
                      FB_MOD_CHANNEL_FILTER = ch.id;
                    } else {
                      ACTIVE_CHANNEL_ID = ch.id;
                    }
                    renderCurrentPage();
                  },
                });
              }
            });
          }
        });
      }

      // 2. Role-Scoped Quick Navigation & Shortcuts
      const navDefs = [
        canTab('content') && (cat === 'all' || cat === 'content') && { key: 'nav:home', icon: 'layout-grid', badge: 'Content', title: 'Catalogue Dự án Content', sub: 'Danh sách dự án & tổng quan kênh được giao', run: () => selectWorkspaceView('home') },
        canTab('content') && (cat === 'all' || cat === 'content') && { key: 'nav:review', icon: 'layers', badge: 'Content', title: 'Điều phối Bài & Reply chờ duyệt', sub: 'Duyệt bài, chỉnh lịch hẹn & kiểm tra Hook', run: () => selectWorkspaceView('review') },
        canTab('content') && (cat === 'all' || cat === 'content') && (STATE.profiles || [])[0] && {
          key: 'nav:fbinbox',
          icon: 'message-circle',
          badge: 'Messenger',
          title: `Hộp thư Messenger & Bình luận (${(STATE.profiles[0] || {}).name || 'Dự án'})`,
          sub: 'Trả lời tin nhắn tập trung đa Fanpage & AI Dược sĩ gợi ý',
          run: () => {
            selectShopPage(STATE.profiles[0].id);
            SHOP_SUBTAB = 'mod_fb';
            FB_MOD_VIEW = 'inbox';
            renderCurrentPage();
          },
        },
        canTab('operation') && (cat === 'all' || cat === 'operation') && { key: 'nav:ops_ads', icon: 'megaphone', badge: 'Operation', title: 'Vận hành Ads Facebook & Bảng giao việc', sub: 'Ghi chú Ads & truy cập thẳng Ads Cockpit', run: () => { if (typeof OPS_SUBTAB !== 'undefined') OPS_SUBTAB = 'ads_fb'; selectWorkspaceView('operation', true); } },
        canTab('operation') && (cat === 'all' || cat === 'operation') && { key: 'nav:ops_prod', icon: 'package', badge: 'Web Derma', title: 'Kho Sản phẩm Web Khải Hoàn Derma', sub: 'Tra cứu hoạt chất, giá bán & lên bài Social từ sản phẩm', run: () => { if (typeof OPS_SUBTAB !== 'undefined') OPS_SUBTAB = 'products'; selectWorkspaceView('operation', true); } },
        canTab('operation') && (cat === 'all' || cat === 'operation') && { key: 'nav:ops_kw', icon: 'key', badge: 'Keyword', title: 'Công cụ Nghiên cứu Từ khóa (Keyword Hunter)', sub: 'Phân tích từ khóa Shopee & thị trường', run: () => { if (typeof OPS_SUBTAB !== 'undefined') OPS_SUBTAB = 'keyword_tool'; selectWorkspaceView('operation', true); } },
        canTab('private_notes') && (cat === 'all' || cat === 'notes') && { key: 'nav:priv', icon: 'lock', badge: 'Riêng tư', title: 'Góc riêng của tôi (Sổ tay bảo mật)', sub: 'Chỉ tài khoản của bạn mới tìm và đọc được', run: () => selectWorkspaceView('private_notes') },
        canTab('dev') && (cat === 'all' || cat === 'dev') && { key: 'nav:it_home', icon: 'server', badge: 'IT Hub', title: 'Tổng quan Hạ tầng Server, Database & Dự án IT', sub: 'Xeon, Mac, kho dữ liệu & sơ đồ hệ thống', run: () => selectItNav('overview', '') },
        canTab('dev') && (cat === 'all' || cat === 'dev') && { key: 'nav:it_tasks', icon: 'terminal', badge: 'IT Task', title: 'Đầu việc IT hằng ngày & Runbook', sub: 'Kanban kỹ thuật & hướng dẫn từng bước', run: () => selectItNav('tasks', '') },
        canTab('dev') && (cat === 'all' || cat === 'dev') && { key: 'nav:it_repos', icon: 'git-branch', badge: 'Git', title: 'Kho Git Đa Nguồn & Update Dự án', sub: 'Theo dõi commit mới & lịch sử deploy', run: () => selectItNav('repos', '') },
        canTab('admin') && (cat === 'all' || cat === 'admin') && { key: 'nav:admin', icon: 'users', badge: 'Admin', title: 'Quản trị Nhân sự & Phân quyền Page', sub: 'Cấp quyền dự án, Fanpage & khóa API MCP', run: () => selectWorkspaceView('admin_users') },
      ].filter(Boolean);

      navDefs.forEach(n => {
        if (matchTokens(n.title, n.sub, n.badge)) {
          pushUnique({ ...n, groupLabel: 'Lối tắt Khu vực làm việc' });
        }
      });

      // 3. Instant Local Post Matches (from already-scoped STATE.all_posts)
      if (qTokens.length && canTab('content') && (cat === 'all' || cat === 'content')) {
        const pMap = Object.fromEntries((STATE.profiles || []).map(p => [p.id, p]));
        (STATE.all_posts || []).filter(p => matchTokens(p.ref_code, p.title, p.caption, p.platform)).slice(0, 8).forEach(p => {
          const prof = pMap[p.profile_id] || {};
          const ch = (prof.channels || []).find(c => c.id === p.channel_id);
          pushUnique({
            key: `post:${p.id}`,
            groupLabel: 'Content · Bài viết, Tin nhắn & Tri thức',
            icon: 'file-text',
            title: (p.title || (p.caption || '').replace(/\n/g, ' ').slice(0, 76) || 'Chưa có tiêu đề').trim(),
            sub: `${ch ? ch.name : (p.platform || '').toUpperCase()} · ${p.scheduled_date || 'Chưa hẹn'} ${(p.scheduled_time || '').slice(0, 5)} · ${(STATUS_MAP[p.status] || {}).label || p.status}`,
            badge: p.ref_code ? `#${p.ref_code}` : (p.platform || '').toUpperCase(),
            run: () => openSidePeek(p.id),
          });
        });
      }

      // 4. Deep Server RBAC Search Results (Historical Posts, Messenger Threads, Web Derma Products, Personal Notes, IT/Git)
      if (qTokens.length && CMD_REMOTE_ITEMS.length && _stripViSearch(CMD_REMOTE_QUERY).replace(/^#/, '') === qNorm) {
        CMD_REMOTE_ITEMS.forEach(r => {
          pushUnique(_mapRemoteSearchItemToAction(r));
        });
      }

      // Group cleanly in display order while maintaining flat keyboard index
      const orderedGroups = [];
      const byGroup = {};
      items.slice(0, 28).forEach(it => {
        const g = it.groupLabel || 'Kết quả';
        if (!byGroup[g]) {
          byGroup[g] = [];
          orderedGroups.push(g);
        }
        byGroup[g].push(it);
      });

      const flatList = [];
      let html = '';
      orderedGroups.forEach(g => {
        html += `<div class="cmd-group-title">${esc(g)}</div>`;
        byGroup[g].forEach(it => {
          const idx = flatList.length;
          flatList.push(it);
          html += `
            <div class="cmd-res-row ${idx === 0 ? 'active' : ''}" onclick="executeCmdItem(${idx})" onmouseenter="CMD_ACTIVE_IDX=${idx};highlightCmdItem(false);">
              <span class="cmd-res-icon"><i data-lucide="${esc(it.icon || 'search')}" style="width:14.5px;height:14.5px;"></i></span>
              <div style="min-width:0;flex:1;">
                <div style="font-size:13px;font-weight:600;color:#f1f5f9;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(it.title)}</div>
                <div style="font-size:11.2px;color:#94a3b8;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:1px;">${esc(it.sub || '')}</div>
              </div>
              ${it.badge ? `<span class="pill" style="flex-shrink:0;font-size:10.2px;padding:2px 7px;background:rgba(255,255,255,0.06);color:#cbd5e1;">${esc(it.badge)}</span>` : ''}
            </div>
          `;
        });
      });

      CMD_RESULTS = flatList;
      CMD_ACTIVE_IDX = 0;
      const box = $('cmdPaletteResults');
      if (box) {
        box.innerHTML = flatList.length
          ? html
          : `<div style="padding:30px 18px;text-align:center;font-size:12.5px;color:#64748b;">Không tìm thấy mục nào khớp <b>"${esc(q)}"</b> trong phạm vi quyền của tài khoản <b>@${esc(CURRENT_USER?.username || '')}</b>.</div>`;
      }
      highlightCmdItem(false);
      refreshIcons();
    };

    window.loadIntegrationTokens = async () => {
      const box = $('adminApiTokensList');
      if (!box) return;
      try {
        const res = await req('/api/admin/tokens');
        const list = res.tokens || [];
        box.innerHTML = list.length ? list.map(t => `
          <div style="background:#111319;border:1px solid var(--border-subtle);border-radius:var(--radius-md);padding:8px 10px;display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <div style="min-width:0;flex:1;">
              <div style="font-size:12px;font-weight:600;color:var(--text);display:flex;align-items:center;gap:6px;">
                <span>${esc(t.name)}</span>
                <code style="font-size:10.5px;color:var(--text-dim);">${esc(t.token_prefix)}</code>
              </div>
              <div style="font-size:10.5px;color:var(--text-dim);margin-top:3px;display:flex;gap:4px;flex-wrap:wrap;align-items:center;">
                ${(t.scopes || []).map(sc => `<span class="pill" style="font-size:9.5px;padding:1px 5px;background:rgba(59,130,246,0.12);color:#93c5fd;">${esc(sc)}</span>`).join('')}
                <span style="margin-left:4px;">· Dùng cuối: ${t.last_used_at ? esc(t.last_used_at.replace('T', ' ').slice(0, 16)) : 'Chưa dùng'}</span>
              </div>
            </div>
            <button class="btn-notion danger" style="padding:3px 8px;font-size:11px;" onclick="revokeIntegrationToken('${esc(t.id)}', '${esc(t.name)}')">Thu hồi</button>
          </div>
        `).join('') : '<div style="font-size:11.5px;color:var(--text-dim);">Chưa có Access Token nào. Tạo token mới để nối POS, Zalo hoặc n8n.</div>';
        refreshIcons();
      } catch (e) {
        box.innerHTML = `<div style="font-size:11.5px;color:#f87171;">${esc(e.message)}</div>`;
      }
    };

    window.createIntegrationToken = async () => {
      const name = ($('newApiTokenName')?.value || '').trim();
      if (!name) return toast('Vui lòng nhập tên hệ thống (vd: POS Spa)');
      const scopes = [...document.querySelectorAll('.api-scope-cb:checked')].map(cb => cb.value);
      if (!scopes.length) return toast('Chọn ít nhất 1 quyền (scope) cho Token');
      try {
        const res = await req('/api/admin/tokens', {
          method: 'POST',
          body: JSON.stringify({ name, scopes }),
        });
        $('newApiTokenName').value = '';
        $('newlyCreatedTokenBox').style.display = 'flex';
        $('newlyCreatedTokenVal').value = res.token;
        toast(`✅ Đã tạo Access Token cho "${res.name}"!`);
        await loadIntegrationTokens();
        await loadAdminLogs();
      } catch (e) { toast(e.message); }
    };

    window.copyNewApiToken = async () => {
      const val = $('newlyCreatedTokenVal')?.value || '';
      if (!val) return;
      try {
        await navigator.clipboard.writeText(val);
        toast('📋 Đã copy Access Token!');
      } catch (e) { toast(e.message); }
    };

    window.copyApiCurlSample = async () => {
      const tok = $('newlyCreatedTokenVal')?.value || '<ACCESS_TOKEN>';
      const base = window.location.origin;
      const sample = `# 1. Lấy danh sách Tiệm & Bài viết\ncurl -H "Authorization: Bearer ${tok}" "${base}/api/state"\n\n# 2. Nạp bài viết mới từ POS / Tool ngoài\ncurl -X POST "${base}/api/posts" \\\n  -H "Authorization: Bearer ${tok}" \\\n  -H "Content-Type: application/json" \\\n  -d '{"profile_id":"khai_hoan","platform":"fb","title":"Case khách hàng từ POS","caption":"Nội dung tự động từ POS...","status":"draft"}'`;
      try {
        await navigator.clipboard.writeText(sample);
        toast('📋 Đã copy lệnh cURL mẫu (GET + POST) cho POS / Dev!');
      } catch (e) { toast(e.message); }
    };

    window.revokeIntegrationToken = async (tid, name) => {
      if (!confirm(`Thu hồi (xóa) Access Token của "${name}"? Hệ thống đó sẽ không gọi được API nữa.`)) return;
      try {
        await req(`/api/admin/tokens/${tid}`, { method: 'DELETE' });
        toast(`🗑️ Đã thu hồi Access Token "${name}"`);
        await loadIntegrationTokens();
        await loadAdminLogs();
      } catch (e) { toast(e.message); }
    };

    window.loadAdminLogs = async () => {
      try {
        const res = await req('/api/logs?limit=80');
        $('adminLogsFeed').innerHTML = (res.logs || []).map(l => `
          <div style="background:#171922;border:1px solid var(--border-subtle);border-radius:var(--radius-md);padding:8px 10px;font-size:12px;">
            <div style="display:flex;justify-content:space-between;color:var(--text-dim);font-size:10.5px;margin-bottom:3px;">
              <span><strong style="color:var(--text);">${esc(l.actor_name)}</strong> · <code>${esc(l.action)}</code></span>
              <span>${esc((l.created_at || '').replace('T', ' ').slice(0, 16))}</span>
            </div>
            <div style="color:var(--text-muted);">${esc(l.detail || l.target_id)}</div>
          </div>
        `).join('') || '<div style="font-size:12px;color:var(--text-dim);">Chưa có nhật ký nào.</div>';
      } catch (e) { toast(e.message); }
    };

    window.copyMcpToken = async () => {
      const tok = $('adminMcpTokenInput').value;
      if (!tok) return;
      try {
        await navigator.clipboard.writeText(tok);
        toast('✅ Đã copy MCP Bearer Token!');
      } catch (_) {
        $('adminMcpTokenInput').select();
        document.execCommand('copy');
        toast('✅ Đã copy MCP Bearer Token!');
      }
    };

    window.rotateMcpToken = async () => {
      if (!confirm('Tạo MCP Token mới? Token cũ sẽ ngừng hoạt động ngay.')) return;
      try {
        const r = await req('/api/admin/mcp-token/rotate', { method: 'POST' });
        $('adminMcpTokenInput').value = r.mcp_token;
        toast('✅ Đã tạo MCP Token mới!');
      } catch (e) { toast(e.message); }
    };

    window.triggerManualBackup = async () => {
      try {
        const r = await req('/api/admin/backup', { method: 'POST' });
        toast(`✅ Đã sao lưu DB (${Math.round((r.size_bytes || 0) / 1024)} KB)!`);
        openAdminLogsDrawer();
      } catch (e) { toast(e.message); }
    };

    $('btnFillDocChrome').onclick = async () => {
      if (!ACTIVE_DOC_ID) return;
      toast('Đang mở Chrome Profile và tự động điền bài...');
      try {
        const r = await req(`/api/posts/${ACTIVE_DOC_ID}/fill`, { method: 'POST', body: '{}' });
        toast((r.notes || []).join(' '));
      } catch (e) { toast(e.message); }
    };

    window.markDocPosted = () => {
      if (!ACTIVE_DOC_ID) return;
      openQuickModal('🎉 Đánh Dấu Đã Đăng Bài', `
        <div style="font-size:12px;color:var(--text-muted);">Dán link bài viết sau khi đăng (có thể để trống):</div>
        <input id="qmPostUrl" class="brand-input" placeholder="https://facebook.com/..." value="${esc($('docPostUrl')?.value || '')}">
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:6px;">
          <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
          <button class="btn-notion primary" onclick="submitQuickMarkPosted()">Xác nhận Đã đăng</button>
        </div>
      `);
    };

    window.submitQuickMarkPosted = async () => {
      if (!ACTIVE_DOC_ID) return;
      const url = ($('qmPostUrl')?.value || '').trim();
      try {
        await req(`/api/posts/${ACTIVE_DOC_ID}/done`, { method: 'POST', body: JSON.stringify({ post_url: url }) });
        closeQuickModal();
        toast('✅ Đã đánh dấu Đã đăng & tự động gắn #Da_Dang!');
        $('docStatus').value = 'posted';
        if ($('docPostUrl')) $('docPostUrl').value = url;
        loadData();
      } catch (e) { toast(e.message); }
    };

    window.deleteCurrentDoc = async () => {
      if (!ACTIVE_DOC_ID || !confirm('Xóa bài viết này?')) return;
      try {
        await req(`/api/posts/${ACTIVE_DOC_ID}`, { method: 'DELETE' });
        toast('Đã xóa bài');
        closeSidePeek();
        loadData();
      } catch (e) { toast(e.message); }
    };

    // =========================================================================
    // META BUSINESS SUITE STYLE COMPOSER (MANUAL VIDEO / REELS / PHOTO PUBLISHER)
    // =========================================================================
    const MBS_COMPOSER_STATE = {
      profileId: '',
      selectedChannelIds: [],
      mode: 'post', // 'post' | 'video'
      asFeedVideo: false, // false = Native Reels (/video_reels), true = Feed Video (/videos)
      title: '',
      caption: '',
      firstComment: '',
      videoScript: '',
      topicTag: '',
      media: [],
      customThumbUrl: '',
      layoutPreset: '',
      publishTiming: 'now', // 'now' | 'schedule'
      scheduledDate: '',
      scheduledTime: '19:30',
      pillar: 'knowledge',
      uploading: false,
      uploadPct: 0,
      uploadLabel: '',
      submitting: false,
      previewDevice: 'mobile', // 'mobile' | 'desktop'
      previewChannelId: '',
    };

    function _isMetaComposerOpen() {
      const bd = $('metaComposerBackdrop');
      return Boolean(bd && (bd.classList.contains('open') || bd.style.display === 'flex'));
    }

    function _getMbsActiveProfile() {
      const profiles = STATE.profiles || [];
      return profiles.find(p => p.id === MBS_COMPOSER_STATE.profileId) || profiles[0] || null;
    }

    function _getMbsSelectedChannels() {
      const prof = _getMbsActiveProfile();
      const allChs = (prof?.channels || []).filter(c => c.active !== false);
      const selSet = new Set(MBS_COMPOSER_STATE.selectedChannelIds || []);
      return allChs.filter(c => selSet.has(c.id));
    }

    window.openMetaComposerModal = (presetProfId = '', presetPlat = '', presetChannelId = '', presetMode = '', defaultDate = '') => {
      const profiles = STATE.profiles || [];
      if (!profiles.length) {
        toast('Hãy tạo ít nhất 1 Dự án trước khi thêm bài mới!');
        if (typeof promptAddShop === 'function') promptAddShop();
        return;
      }
      const nonShopPages = ['home', 'analytics_overview', 'it_home', 'fleet', 'routing_hub', 'rustdesk_hub', 'studio', 'all', 'review', 'approved', 'trash', 'operation', 'dev', 'private_notes', 'admin_users', 'shopee'];
      const ctxProfId = presetProfId || (!nonShopPages.includes(CURRENT_PAGE) ? CURRENT_PAGE : '');
      const prof = profiles.find(p => p.id === ctxProfId);
      if (!prof) {
        toast('Hãy bấm vào một Dự án trước để tạo bài mới cho các Page trong dự án đó!');
        return;
      }
      const allChs = (prof.channels || []).filter(c => c.active !== false);

      let targetPlat = presetPlat || '';
      let targetCid = presetChannelId || '';
      if (!targetPlat && !nonShopPages.includes(CURRENT_PAGE)) {
        if (SHOP_SUBTAB === 'mod_fb') { targetPlat = 'fb'; targetCid = targetCid || FB_MOD_CHANNEL_FILTER || ''; }
        else if (SHOP_SUBTAB === 'mod_threads') targetPlat = 'threads';
        else if (SHOP_SUBTAB === 'mod_tiktok') targetPlat = 'tiktok';
        else if (ACTIVE_CHANNEL_ID) targetCid = targetCid || ACTIVE_CHANNEL_ID;
      }

      let initSelected = [];
      if (targetCid && allChs.some(c => c.id === targetCid)) {
        initSelected = [targetCid];
      } else if (targetPlat) {
        const platChs = allChs.filter(c => c.platform === targetPlat);
        if (platChs.length) initSelected = [platChs[0].id];
      }
      if (!initSelected.length && allChs.length) {
        const fbFirst = allChs.find(c => c.platform === 'fb') || allChs[0];
        initSelected = [fbFirst.id];
      }

      const today = defaultDate || getLocalDateStr();
      MBS_COMPOSER_STATE.profileId = prof.id;
      MBS_COMPOSER_STATE.selectedChannelIds = initSelected;
      MBS_COMPOSER_STATE.previewChannelId = initSelected[0] || '';
      MBS_COMPOSER_STATE.mode = presetMode === 'video' ? 'video' : 'post';
      MBS_COMPOSER_STATE.asFeedVideo = false;
      MBS_COMPOSER_STATE.title = '';
      MBS_COMPOSER_STATE.caption = '';
      MBS_COMPOSER_STATE.firstComment = '';
      MBS_COMPOSER_STATE.videoScript = '';
      MBS_COMPOSER_STATE.topicTag = '';
      MBS_COMPOSER_STATE.media = [];
      MBS_COMPOSER_STATE.customThumbUrl = '';
      MBS_COMPOSER_STATE.layoutPreset = presetMode === 'video' ? 'REELS' : '';
      MBS_COMPOSER_STATE.publishTiming = defaultDate ? 'schedule' : 'now';
      MBS_COMPOSER_STATE.scheduledDate = today;
      MBS_COMPOSER_STATE.scheduledTime = '19:30';
      MBS_COMPOSER_STATE.pillar = FILTERS.pillar || 'knowledge';
      MBS_COMPOSER_STATE.uploading = false;
      MBS_COMPOSER_STATE.uploadPct = 0;
      MBS_COMPOSER_STATE.uploadLabel = '';
      MBS_COMPOSER_STATE.submitting = false;
      delete MOB_SIM_STATE.presetOverride.mbs_composer;

      _renderMetaComposerModal();
      const bd = $('metaComposerBackdrop');
      if (bd) {
        bd.style.display = 'flex';
        bd.classList.add('open');
      }
      refreshIcons();
    };

    window.closeMetaComposerModal = () => {
      if (MBS_COMPOSER_STATE.uploading || MBS_COMPOSER_STATE.submitting) {
        if (!confirm('Đang tải clip / đăng bài. Bạn có chắc muốn đóng cửa sổ không?')) return;
      }
      const bd = $('metaComposerBackdrop');
      if (bd) {
        bd.classList.remove('open');
        bd.style.display = 'none';
      }
    };

    window.mbsChangeProfile = (pid) => {
      const prof = (STATE.profiles || []).find(p => p.id === pid);
      if (!prof) return;
      MBS_COMPOSER_STATE.profileId = prof.id;
      const allChs = (prof.channels || []).filter(c => c.active !== false);
      const firstFb = allChs.find(c => c.platform === 'fb') || allChs[0];
      MBS_COMPOSER_STATE.selectedChannelIds = firstFb ? [firstFb.id] : [];
      MBS_COMPOSER_STATE.previewChannelId = firstFb ? firstFb.id : '';
      _renderMetaComposerModal();
    };

    window.mbsToggleChannel = (cid) => {
      const idx = MBS_COMPOSER_STATE.selectedChannelIds.indexOf(cid);
      if (idx >= 0) {
        if (MBS_COMPOSER_STATE.selectedChannelIds.length === 1) {
          return toast('Cần chọn ít nhất 1 Page / Kênh đích để đăng.');
        }
        MBS_COMPOSER_STATE.selectedChannelIds.splice(idx, 1);
      } else {
        MBS_COMPOSER_STATE.selectedChannelIds.push(cid);
      }
      if (!MBS_COMPOSER_STATE.selectedChannelIds.includes(MBS_COMPOSER_STATE.previewChannelId)) {
        MBS_COMPOSER_STATE.previewChannelId = MBS_COMPOSER_STATE.selectedChannelIds[0] || '';
      }
      _renderMetaComposerModal();
    };

    window.mbsSelectAllFbPages = () => {
      const prof = _getMbsActiveProfile();
      const fbIds = (prof?.channels || []).filter(c => c.active !== false && c.platform === 'fb').map(c => c.id);
      if (!fbIds.length) return;
      const allSelected = fbIds.every(id => MBS_COMPOSER_STATE.selectedChannelIds.includes(id));
      MBS_COMPOSER_STATE.selectedChannelIds = allSelected ? [fbIds[0]] : fbIds;
      MBS_COMPOSER_STATE.previewChannelId = MBS_COMPOSER_STATE.selectedChannelIds[0] || '';
      _renderMetaComposerModal();
    };

    window.mbsSetVideoKind = (asFeed) => {
      MBS_COMPOSER_STATE.asFeedVideo = Boolean(asFeed);
      MBS_COMPOSER_STATE.layoutPreset = asFeed ? '1V' : 'REELS';
      delete MOB_SIM_STATE.presetOverride.mbs_composer;
      _renderMetaComposerModal();
    };

    window.mbsSetTiming = (mode) => {
      MBS_COMPOSER_STATE.publishTiming = mode === 'schedule' ? 'schedule' : 'now';
      _renderMetaComposerModal();
    };

    window.mbsSetPreviewDevice = (dev) => {
      MBS_COMPOSER_STATE.previewDevice = dev === 'desktop' ? 'desktop' : 'mobile';
      if ($('btnMbsDevMobile')) $('btnMbsDevMobile').classList.toggle('active', MBS_COMPOSER_STATE.previewDevice === 'mobile');
      if ($('btnMbsDevDesktop')) $('btnMbsDevDesktop').classList.toggle('active', MBS_COMPOSER_STATE.previewDevice === 'desktop');
      _refreshMetaComposerPreview();
    };

    window.mbsSetPreviewChannel = (cid) => {
      MBS_COMPOSER_STATE.previewChannelId = cid;
      _refreshMetaComposerPreview();
    };

    window.mbsOnFieldInput = (field, val) => {
      MBS_COMPOSER_STATE[field] = val;
      _refreshMetaComposerPreview();
      _refreshMetaComposerFooter();
    };

    window.mbsHandleFiles = async (fileList) => {
      if (!fileList || !fileList.length || MBS_COMPOSER_STATE.uploading) return;
      MBS_COMPOSER_STATE.uploading = true;
      MBS_COMPOSER_STATE.uploadPct = 2;
      MBS_COMPOSER_STATE.uploadLabel = 'Đang chuẩn bị tệp...';
      _paintMbsUploadZone();
      try {
        const items = await _uploadMediaFilesSmart(fileList, (pct, fname, fIdx, fTot, cIdx, cTot) => {
          MBS_COMPOSER_STATE.uploadPct = pct;
          MBS_COMPOSER_STATE.uploadLabel = cTot > 1
            ? `Đang tải clip ${fname} (phần ${cIdx}/${cTot} · ${pct}%)`
            : `Đang tải ${fIdx}/${fTot}: ${fname} (${pct}%)`;
          _paintMbsUploadZone();
        });
        const hasNewVid = items.some(x => x.type === 'video');
        if (hasNewVid) {
          const vidItem = items.find(x => x.type === 'video');
          MBS_COMPOSER_STATE.media = [vidItem];
          MBS_COMPOSER_STATE.mode = 'video';
          if (vidItem.thumb_url && !MBS_COMPOSER_STATE.customThumbUrl) {
            MBS_COMPOSER_STATE.customThumbUrl = vidItem.thumb_url;
          }
          if (vidItem.width && vidItem.height && vidItem.width > vidItem.height * 1.15) {
            // Landscape video -> default to regular Feed Video (/videos) so 16:9 isn't cropped awkwardly!
            MBS_COMPOSER_STATE.asFeedVideo = true;
            MBS_COMPOSER_STATE.layoutPreset = '1V';
          } else {
            MBS_COMPOSER_STATE.asFeedVideo = false;
            MBS_COMPOSER_STATE.layoutPreset = 'REELS';
          }
        } else {
          const existingImgs = MBS_COMPOSER_STATE.media.filter(x => x.type !== 'video');
          MBS_COMPOSER_STATE.media = [...existingImgs, ...items];
          MBS_COMPOSER_STATE.mode = 'post';
          MBS_COMPOSER_STATE.layoutPreset = '';
        }
        toast(`✅ Đã tải lên ${items.length} file media/clip sẵn sàng đăng!`);
      } catch (e) {
        toast('❌ Lỗi tải file: ' + e.message);
      } finally {
        MBS_COMPOSER_STATE.uploading = false;
        _renderMetaComposerModal();
      }
    };

    window.mbsUploadCustomThumb = async (fileList) => {
      if (!fileList || !fileList.length) return;
      try {
        const items = await _uploadMediaFilesSmart([fileList[0]]);
        if (items[0] && items[0].url) {
          MBS_COMPOSER_STATE.customThumbUrl = items[0].url;
          if (MBS_COMPOSER_STATE.media[0] && MBS_COMPOSER_STATE.media[0].type === 'video') {
            MBS_COMPOSER_STATE.media[0].thumb_url = items[0].url;
          }
          _renderMetaComposerModal();
          toast('🖼️ Đã cập nhật ảnh bìa (Thumbnail) cho Clip!');
        }
      } catch (e) { toast('Lỗi tải ảnh bìa: ' + e.message); }
    };

    window.mbsRemoveMediaAt = (idx) => {
      MBS_COMPOSER_STATE.media.splice(idx, 1);
      if (!MBS_COMPOSER_STATE.media.some(m => m.type === 'video')) {
        MBS_COMPOSER_STATE.customThumbUrl = '';
      }
      _renderMetaComposerModal();
    };

    window.mbsStripLinksToFirstComment = () => {
      const cap = String(MBS_COMPOSER_STATE.caption || '');
      const urls = cap.match(/https?:\/\/\S+/ig) || [];
      if (!urls.length) return;
      let clean = cap;
      urls.forEach(u => { clean = clean.replace(u, ''); });
      MBS_COMPOSER_STATE.caption = clean.replace(/\n{3,}/g, '\n\n').trim();
      const oldFc = String(MBS_COMPOSER_STATE.firstComment || '').trim();
      MBS_COMPOSER_STATE.firstComment = oldFc
        ? (oldFc.includes(urls[0]) ? oldFc : `${oldFc}\n${urls[0]}`)
        : `👉 Xem chi tiết / Đặt lịch tại đây: ${urls[0]}`;
      _renderMetaComposerModal();
      toast('✂️ Đã dời Link xuống Bình luận đầu tiên (First Comment)!');
    };

    function _paintMbsUploadZone() {
      const z = $('mbsUploadStatusBox');
      if (!z) return;
      if (!MBS_COMPOSER_STATE.uploading) {
        z.style.display = 'none';
        return;
      }
      z.style.display = 'flex';
      z.innerHTML = `
        <div style="display:flex;justify-content:space-between;font-size:12px;color:#93c5fd;">
          <span>⏳ ${esc(MBS_COMPOSER_STATE.uploadLabel || 'Đang tải lên Xeon...')}</span>
          <strong>${MBS_COMPOSER_STATE.uploadPct}%</strong>
        </div>
        <div style="width:100%;height:6px;border-radius:99px;background:rgba(255,255,255,0.08);overflow:hidden;">
          <div style="width:${MBS_COMPOSER_STATE.uploadPct}%;height:100%;background:linear-gradient(90deg,#2563eb,#38bdf8);transition:width 0.15s ease;"></div>
        </div>
      `;
    }

    function _buildMbsSimSpec() {
      const prof = _getMbsActiveProfile();
      const selChs = _getMbsSelectedChannels();
      const previewCh = selChs.find(c => c.id === MBS_COMPOSER_STATE.previewChannelId) || selChs[0] || (prof?.channels || [])[0] || null;
      const plat = previewCh?.platform || 'fb';
      const hasVid = MBS_COMPOSER_STATE.media.some(m => m.type === 'video');
      const postFormat = hasVid ? 'video_reels' : (MBS_COMPOSER_STATE.media.length > 1 ? 'carousel' : (MBS_COMPOSER_STATE.media.length === 1 ? 'single_image' : 'text_only'));
      return {
        ctxKey: 'mbs_composer',
        platform: plat,
        postFormat,
        channelName: previewCh?.name || prof?.name || 'Nhà Thuốc Khải Hoàn',
        handle: previewCh?.handle || previewCh?.page_url || previewCh?.name || '',
        profileName: prof?.name || '',
        title: MBS_COMPOSER_STATE.title || '',
        caption: MBS_COMPOSER_STATE.caption || '',
        imagePath: MBS_COMPOSER_STATE.media[0]?.url || '',
        media: MBS_COMPOSER_STATE.media,
        platformMeta: {
          first_comment: MBS_COMPOSER_STATE.firstComment || '',
          video_title: MBS_COMPOSER_STATE.title || '',
          video_script: MBS_COMPOSER_STATE.videoScript || '',
          topic_tag: MBS_COMPOSER_STATE.topicTag || '',
          as_feed_video: Boolean(MBS_COMPOSER_STATE.asFeedVideo),
          thumb_url: MBS_COMPOSER_STATE.customThumbUrl || '',
          layout_preset: MBS_COMPOSER_STATE.layoutPreset || (hasVid ? (MBS_COMPOSER_STATE.asFeedVideo ? '1V' : 'REELS') : ''),
        },
      };
    }

    function _refreshMetaComposerPreview() {
      const mount = $('mbsLiveSimMount');
      if (!mount) return;
      const spec = _buildMbsSimSpec();
      mount.innerHTML = _buildSimulatorByDeviceHtml(spec, MBS_COMPOSER_STATE.previewDevice);

      const guard = $('mbsReachAuditStrip');
      if (guard) {
        const cap = String(MBS_COMPOSER_STATE.caption || '');
        const firstLine = (cap.trim().split(/\r?\n/)[0] || '').trim();
        const links = cap.match(/https?:\/\/\S+/ig) || [];
        const hasVid = MBS_COMPOSER_STATE.media.some(m => m.type === 'video');
        guard.innerHTML = `
          <span class="lint-pill ${firstLine.length > 125 ? 'warn' : 'ok'}">Hook dòng 1: ${firstLine.length}/125kt</span>
          <span class="lint-pill ${links.length ? 'err' : 'ok'}">${links.length ? `⚠️ ${links.length} Link trong thân bài` : '✓ Không dính Link thân bài'}</span>
          ${links.length ? `<button type="button" class="btn-notion" style="padding:2px 8px;font-size:10.5px;color:#93c5fd;" onclick="mbsStripLinksToFirstComment()">✂️ Dời Link xuống First Comment</button>` : ''}
          ${hasVid ? `<span class="lint-pill ok">🎬 ${MBS_COMPOSER_STATE.asFeedVideo ? 'Video Bài viết (/videos)' : 'Native Reels 3-Phase'}</span>` : ''}
        `;
      }
    }

    function _refreshMetaComposerFooter() {
      const selChs = _getMbsSelectedChannels();
      const hint = $('mbsFooterHint');
      const pubBtn = $('btnMbsPrimaryPublish');
      const draftBtn = $('btnMbsSaveDraft');
      const isSched = MBS_COMPOSER_STATE.publishTiming === 'schedule';
      const apiCnt = selChs.filter(c => c.platform === 'fb' && c.has_token && c.page_id).length;
      if (hint) {
        hint.innerHTML = selChs.length
          ? `Đang chọn <strong style="color:#f8fafc;">${selChs.length} kênh</strong>${apiCnt ? ` · <span style="color:#6ee7b7;">⚡ ${apiCnt} Fanpage bắn thẳng bằng Meta Graph API</span>` : ''}${isSched ? ` · Hẹn đăng lúc <strong style="color:#93c5fd;">${esc(MBS_COMPOSER_STATE.scheduledDate)} ${esc(MBS_COMPOSER_STATE.scheduledTime)}</strong>` : ''}`
          : `<span style="color:#fca5a5;">Hãy chọn ít nhất 1 Page / Kênh đích.</span>`;
      }
      if (pubBtn) {
        pubBtn.disabled = MBS_COMPOSER_STATE.uploading || MBS_COMPOSER_STATE.submitting || !selChs.length;
        if (MBS_COMPOSER_STATE.submitting) {
          pubBtn.textContent = '⏳ Đang xử lý đăng...';
        } else {
          pubBtn.textContent = isSched
            ? `📅 Lên lịch đăng (${selChs.length} kênh)`
            : `🚀 Đăng ngay (${selChs.length} kênh)`;
        }
      }
      if (draftBtn) draftBtn.disabled = MBS_COMPOSER_STATE.uploading || MBS_COMPOSER_STATE.submitting;
    }

    function _renderMetaComposerModal() {
      const body = $('metaComposerBody');
      if (!body) return;
      const prof = _getMbsActiveProfile();
      if ($('mbsModalHeaderTitle')) {
        $('mbsModalHeaderTitle').textContent = prof ? `Bài mới · ${prof.name}` : 'Bài mới';
      }
      const allChs = (prof?.channels || []).filter(c => c.active !== false);
      const selChs = _getMbsSelectedChannels();
      const fbChs = allChs.filter(c => c.platform === 'fb');
      const hasVid = MBS_COMPOSER_STATE.media.some(m => m.type === 'video');
      const vidObj = MBS_COMPOSER_STATE.media.find(m => m.type === 'video') || null;
      const anyFb = selChs.some(c => c.platform === 'fb') || (!selChs.length && fbChs.length > 0);
      const anyThreads = selChs.some(c => c.platform === 'threads');

      const mediaPreviewHtml = MBS_COMPOSER_STATE.media.length ? `
        <div style="display:flex;flex-direction:column;gap:9px;">
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(${hasVid ? '220px' : '105px'},1fr));gap:9px;">
            ${MBS_COMPOSER_STATE.media.map((m, idx) => {
              const sizeMb = m.size ? `${(Number(m.size) / 1048576).toFixed(1)} MB` : '';
              const dur = m.duration ? _fmtDuration(m.duration) : '';
              if (m.type === 'video') {
                return `
                  <div style="grid-column:1/-1;display:flex;gap:12px;align-items:center;padding:10px 12px;border-radius:10px;background:#0b0e16;border:1px solid rgba(96,165,250,0.3);">
                    <video src="${esc(m.url)}" ${MBS_COMPOSER_STATE.customThumbUrl ? `poster="${esc(MBS_COMPOSER_STATE.customThumbUrl)}"` : ''} controls muted playsinline preload="metadata" style="width:128px;height:86px;border-radius:7px;background:#000;object-fit:cover;flex-shrink:0;"></video>
                    <div style="min-width:0;flex:1;display:flex;flex-direction:column;gap:4px;">
                      <div style="font-size:13px;font-weight:700;color:#f8fafc;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">🎬 ${esc(m.filename || 'video.mp4')}</div>
                      <div style="font-size:11.5px;color:#94a3b8;">${[sizeMb, dur ? `Thời lượng ${dur}` : '', m.width && m.height ? `${m.width}×${m.height}` : ''].filter(Boolean).join(' · ') || 'Đã lưu trên Server Xeon'}</div>
                      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:3px;">
                        <label class="btn-notion" style="padding:3px 9px;font-size:11px;cursor:pointer;margin:0;color:#93c5fd;">
                          🖼️ Đổi ảnh bìa (Thumbnail)
                          <input type="file" accept="image/*" style="display:none;" onchange="mbsUploadCustomThumb(this.files)">
                        </label>
                        <label class="btn-notion" style="padding:3px 9px;font-size:11px;cursor:pointer;margin:0;">
                          🔄 Đổi clip khác
                          <input type="file" accept="video/*" style="display:none;" onchange="mbsHandleFiles(this.files)">
                        </label>
                        <button type="button" class="btn-notion danger" style="padding:3px 8px;font-size:11px;" onclick="mbsRemoveMediaAt(${idx})">✕ Gỡ clip</button>
                      </div>
                    </div>
                  </div>
                `;
              }
              return `
                <div style="position:relative;height:96px;border-radius:8px;overflow:hidden;border:1px solid rgba(255,255,255,0.1);background:#0b0e16;">
                  <img src="${esc(m.url || m.thumb_url)}" alt="" style="width:100%;height:100%;object-fit:cover;cursor:zoom-in;" onclick="openMediaLightbox('${esc(m.url)}','${esc(m.filename || '')}')">
                  <button type="button" onclick="mbsRemoveMediaAt(${idx})" style="position:absolute;top:4px;right:4px;width:20px;height:20px;border-radius:50%;border:none;background:rgba(0,0,0,0.75);color:#fca5a5;font-size:11px;cursor:pointer;">✕</button>
                </div>
              `;
            }).join('')}
          </div>
          ${!hasVid ? `
            <div style="display:flex;gap:7px;">
              <label class="btn-notion" style="padding:5px 10px;font-size:11.5px;cursor:pointer;margin:0;">
                + Thêm ảnh nữa
                <input type="file" accept="image/*" multiple style="display:none;" onchange="mbsHandleFiles(this.files)">
              </label>
              <label class="btn-notion" style="padding:5px 10px;font-size:11.5px;cursor:pointer;margin:0;color:#93c5fd;">
                🎬 Hoặc đổi sang tải Clip Video
                <input type="file" accept="video/*" style="display:none;" onchange="mbsHandleFiles(this.files)">
              </label>
            </div>
          ` : ''}
        </div>
      ` : `
        <label class="mbs-dropzone" ondragover="event.preventDefault();this.classList.add('dragover')" ondragleave="this.classList.remove('dragover')" ondrop="event.preventDefault();this.classList.remove('dragover');mbsHandleFiles(event.dataTransfer.files)">
          <input type="file" multiple accept="video/*,image/*" style="display:none;" onchange="mbsHandleFiles(this.files)">
          <div style="font-size:24px;margin-bottom:4px;">🎬 🖼️</div>
          <div style="font-size:13.5px;font-weight:700;color:#f8fafc;">Kéo thả Video Clip (.MP4, .MOV tới 500MB) hoặc Bộ Ảnh vào đây</div>
          <div style="font-size:11.8px;color:#94a3b8;margin-top:3px;">Tự động chia luồng upload mượt qua Cloudflare · Tự trích xuất ảnh bìa (Thumbnail) ngay trên trình duyệt</div>
        </label>
      `;

      body.innerHTML = `
        <!-- LEFT PANE: META BUSINESS COMPOSER CONTROLS -->
        <div class="mbs-col-left">
          <!-- 1. CHỌN PAGE ĐÍCH TRONG DỰ ÁN HIỆN TẠI (HỖ TRỢ ĐĂNG ĐỒNG LOẠT NHIỀU PAGE) -->
          <div class="mbs-section-card">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                <span style="font-size:12px;font-weight:700;color:#93c5fd;text-transform:uppercase;letter-spacing:0.03em;">1. Chọn Page / Kênh đăng</span>
                <span style="font-size:11.5px;padding:2px 8px;border-radius:6px;background:rgba(59,130,246,0.14);color:#bfdbfe;font-weight:600;">📁 ${esc(prof?.name || '')}</span>
              </div>
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                ${fbChs.length > 1 ? `<button type="button" class="fb-card-btn" style="padding:3px 9px;font-size:11px;" onclick="mbsSelectAllFbPages()">${fbChs.every(c => MBS_COMPOSER_STATE.selectedChannelIds.includes(c.id)) ? 'Bỏ chọn bớt Fanpage' : `Chọn tất cả ${fbChs.length} Fanpage`}</button>` : ''}
              </div>
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              ${allChs.map(c => {
                const isSel = MBS_COMPOSER_STATE.selectedChannelIds.includes(c.id);
                const apiDot = (c.platform === 'fb' && c.has_token && c.page_id) ? `<span style="width:6px;height:6px;border-radius:50%;background:#34d399;" title="Đã nối Meta Graph API"></span>` : '';
                return `
                  <button type="button" class="mbs-ch-chip ${isSel ? 'selected' : ''}" onclick="mbsToggleChannel('${esc(c.id)}')">
                    <input type="checkbox" ${isSel ? 'checked' : ''} style="pointer-events:none;margin:0;accent-color:#2563eb;">
                    ${_mpPlatBadgeHtml(c.platform)}
                    <span style="max-width:215px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(c.name)}</span>
                    ${apiDot}
                  </button>
                `;
              }).join('')}
            </div>
          </div>

          <!-- 2. FILE MEDIA / VIDEO CLIP & CHẾ ĐỘ REELS VS FEED VIDEO -->
          <div class="mbs-section-card">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <span style="font-size:12px;font-weight:700;color:#93c5fd;text-transform:uppercase;letter-spacing:0.03em;">2. File Video Clip / Hình Ảnh</span>
              ${(hasVid || MBS_COMPOSER_STATE.mode === 'video') && anyFb ? `
                <div class="mp-seg">
                  <button type="button" class="mp-seg-btn ${!MBS_COMPOSER_STATE.asFeedVideo ? 'active' : ''}" onclick="mbsSetVideoKind(false)">🎬 Reels 9:16 (Ăn đề xuất)</button>
                  <button type="button" class="mp-seg-btn ${MBS_COMPOSER_STATE.asFeedVideo ? 'active' : ''}" onclick="mbsSetVideoKind(true)">📺 Video Bài viết thường</button>
                </div>
              ` : ''}
            </div>
            <div id="mbsUploadStatusBox" style="display:none;flex-direction:column;gap:5px;padding:8px 10px;border-radius:8px;background:#0b0e16;border:1px solid rgba(59,130,246,0.3);"></div>
            ${mediaPreviewHtml}
          </div>

          <!-- 3. CHI TIẾT BÀI VIẾT / MÔ TẢ CLIP & FIRST COMMENT -->
          <div class="mbs-section-card">
            <span style="font-size:12px;font-weight:700;color:#93c5fd;text-transform:uppercase;letter-spacing:0.03em;">3. Nội dung bài đăng${vidObj ? ' &amp; Tiêu đề Clip' : ''}</span>
            <input class="brand-input" style="font-size:13.5px;font-weight:600;padding:8px 11px;background:#0b0e16;" value="${esc(MBS_COMPOSER_STATE.title)}" placeholder="${hasVid && MBS_COMPOSER_STATE.asFeedVideo ? 'Tiêu đề Video hiển thị trên Facebook Watch / Máy tính...' : 'Tiêu đề quản lý nội bộ trên Hub (tùy chọn, tự lấy dòng đầu nếu bỏ trống)...'}" oninput="mbsOnFieldInput('title', this.value)">
            <textarea class="native-block-textarea" rows="6" style="font-size:13.8px;line-height:1.55;background:#0b0e16;min-height:145px;" placeholder="Nhập nội dung / mô tả clip (2 dòng đầu ≤ 125 ký tự để không bị cắt 'Xem thêm' trên điện thoại)..." oninput="mbsOnFieldInput('caption', this.value)">${esc(MBS_COMPOSER_STATE.caption)}</textarea>
            <div id="mbsReachAuditStrip" style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;"></div>

            ${anyFb ? `
              <div style="padding-top:8px;border-top:1px solid rgba(255,255,255,0.07);display:flex;flex-direction:column;gap:5px;">
                <div style="display:flex;justify-content:space-between;align-items:center;font-size:11.5px;">
                  <strong style="color:#cbd5e1;">💬 Bình luận đầu tiên (First Comment chứa Link / Địa chỉ / Hotline)</strong>
                  <span style="color:#6ee7b7;">⚡ Server Xeon tự bắn sau khi bài/clip lên sóng</span>
                </div>
                <textarea class="native-block-textarea" rows="2" style="font-size:13px;background:#0b0e16;" placeholder="VD: Gửi ảnh da mộc qua tin nhắn hoặc ghé 01 Vạn Thuỷ Tú, Phan Thiết · Zalo 0964.787.144..." oninput="mbsOnFieldInput('firstComment', this.value)">${esc(MBS_COMPOSER_STATE.firstComment)}</textarea>
              </div>
            ` : ''}

            ${anyThreads ? `
              <div style="padding-top:8px;border-top:1px solid rgba(255,255,255,0.07);display:flex;align-items:center;gap:8px;">
                <span style="font-size:12px;color:#cbd5e1;white-space:nowrap;">🏷️ Chủ đề Threads:</span>
                <input class="brand-input" style="flex:1;padding:6px 10px;font-size:12.5px;background:#0b0e16;" value="${esc(MBS_COMPOSER_STATE.topicTag)}" placeholder="VD: Skincare Phan Thiết" oninput="mbsOnFieldInput('topicTag', this.value)">
              </div>
            ` : ''}
          </div>

          <!-- 4. LỊCH ĐĂNG (ĐĂNG NGAY HOẶC HẸN GIỜ TỰ ĐỘNG TRÊN SERVER XEON / META) -->
          <div class="mbs-section-card">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
              <span style="font-size:12px;font-weight:700;color:#93c5fd;text-transform:uppercase;letter-spacing:0.03em;">4. Tùy chọn thời gian đăng</span>
              <div class="mp-seg">
                <button type="button" class="mp-seg-btn ${MBS_COMPOSER_STATE.publishTiming === 'now' ? 'active' : ''}" onclick="mbsSetTiming('now')">🚀 Đăng ngay bây giờ</button>
                <button type="button" class="mp-seg-btn ${MBS_COMPOSER_STATE.publishTiming === 'schedule' ? 'active' : ''}" onclick="mbsSetTiming('schedule')">📅 Lên lịch hẹn giờ</button>
              </div>
            </div>
            ${MBS_COMPOSER_STATE.publishTiming === 'schedule' ? `
              <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;align-items:end;">
                <div>
                  <label style="display:block;font-size:11px;color:#94a3b8;margin-bottom:3px;">Ngày lên sóng</label>
                  <input type="date" class="brand-input" style="background:#0b0e16;" value="${esc(MBS_COMPOSER_STATE.scheduledDate)}" onchange="mbsOnFieldInput('scheduledDate', this.value)">
                </div>
                <div>
                  <label style="display:block;font-size:11px;color:#94a3b8;margin-bottom:3px;">Giờ lên sóng</label>
                  <input type="time" class="brand-input" style="background:#0b0e16;" value="${esc(MBS_COMPOSER_STATE.scheduledTime)}" onchange="mbsOnFieldInput('scheduledTime', this.value)">
                </div>
                <div>
                  <label style="display:block;font-size:11px;color:#94a3b8;margin-bottom:3px;">Tuyến nội dung</label>
                  <select class="brand-input" style="background:#0b0e16;" onchange="mbsOnFieldInput('pillar', this.value)">
                    <option value="knowledge" ${MBS_COMPOSER_STATE.pillar === 'knowledge' ? 'selected' : ''}>Chuyên môn</option>
                    <option value="before_after" ${MBS_COMPOSER_STATE.pillar === 'before_after' ? 'selected' : ''}>Before &amp; After</option>
                    <option value="promo" ${MBS_COMPOSER_STATE.pillar === 'promo' ? 'selected' : ''}>Ưu đãi</option>
                    <option value="lifestyle" ${MBS_COMPOSER_STATE.pillar === 'lifestyle' ? 'selected' : ''}>Đời thường</option>
                    <option value="trend" ${MBS_COMPOSER_STATE.pillar === 'trend' ? 'selected' : ''}>Bắt trend</option>
                  </select>
                </div>
              </div>
            ` : `<div style="font-size:12px;color:#94a3b8;">Bài / Clip sẽ được lưu vào lịch sử Hub và đẩy thẳng lên Fanpage qua Meta Graph API (hoặc Chrome Profile đối với Threads/TikTok).</div>`}
          </div>
        </div>

        <!-- RIGHT PANE: LIVE MOBILE & DESKTOP PREVIEW -->
        <div class="mbs-col-right">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding-bottom:8px;border-bottom:1px solid rgba(255,255,255,0.08);">
            <div class="msim-stage-tabs">
              <button type="button" id="btnMbsDevMobile" class="msim-stage-tab ${MBS_COMPOSER_STATE.previewDevice === 'mobile' ? 'active' : ''}" onclick="mbsSetPreviewDevice('mobile')">📱 Xem Điện thoại</button>
              <button type="button" id="btnMbsDevDesktop" class="msim-stage-tab ${MBS_COMPOSER_STATE.previewDevice === 'desktop' ? 'active' : ''}" onclick="mbsSetPreviewDevice('desktop')">💻 Xem Máy tính</button>
            </div>
            ${selChs.length > 1 ? `
              <select class="filter-select" style="padding:4px 8px;font-size:11.5px;max-width:210px;" onchange="mbsSetPreviewChannel(this.value)">
                ${selChs.map(c => `<option value="${esc(c.id)}" ${c.id === MBS_COMPOSER_STATE.previewChannelId ? 'selected' : ''}>Xem: ${esc(c.name)}</option>`).join('')}
              </select>
            ` : ''}
          </div>
          <div id="mbsLiveSimMount" class="msim-studio-mount"></div>
        </div>
      `;

      _paintMbsUploadZone();
      _refreshMetaComposerPreview();
      _refreshMetaComposerFooter();
      refreshIcons();
    }

    window.submitMetaComposer = async (actionMode = 'publish') => {
      if (MBS_COMPOSER_STATE.uploading || MBS_COMPOSER_STATE.submitting) return;
      const prof = _getMbsActiveProfile();
      const selChs = _getMbsSelectedChannels();
      if (!prof || !selChs.length) return toast('Hãy chọn ít nhất 1 Page / Kênh đích!');

      const cap = String(MBS_COMPOSER_STATE.caption || '').trim();
      const hasMedia = MBS_COMPOSER_STATE.media.length > 0;
      const hasVid = MBS_COMPOSER_STATE.media.some(m => m.type === 'video');
      if (!cap && !hasMedia) {
        return toast('Vui lòng nhập nội dung hoặc tải ít nhất 1 clip / hình ảnh!');
      }

      const autoTitle = String(MBS_COMPOSER_STATE.title || '').trim()
        || (cap.split(/\r?\n/)[0] || '').trim().slice(0, 90)
        || (hasVid ? `Clip ${MBS_COMPOSER_STATE.media[0]?.filename || 'Reels'}` : 'Bài đăng mới');

      const postFormat = hasVid
        ? 'video_reels'
        : (MBS_COMPOSER_STATE.media.length > 1 ? 'carousel' : (hasMedia ? 'single_image' : 'text_only'));

      const isDraftOnly = actionMode === 'draft';
      const isSchedule = !isDraftOnly && MBS_COMPOSER_STATE.publishTiming === 'schedule';
      const targetStatus = isDraftOnly ? 'draft' : 'approved';
      const sDate = isSchedule ? (MBS_COMPOSER_STATE.scheduledDate || getLocalDateStr()) : getLocalDateStr();
      const sTime = isSchedule ? (MBS_COMPOSER_STATE.scheduledTime || '19:30') : new Date().toTimeString().slice(0, 5);

      MBS_COMPOSER_STATE.submitting = true;
      _refreshMetaComposerFooter();

      const createdDocs = [];
      let publishedOk = 0;
      let scheduledOk = 0;
      const errors = [];

      try {
        for (let i = 0; i < selChs.length; i += 1) {
          const ch = selChs[i];
          const pmeta = {
            first_comment: String(MBS_COMPOSER_STATE.firstComment || '').trim(),
            video_title: String(MBS_COMPOSER_STATE.title || '').trim(),
            video_script: String(MBS_COMPOSER_STATE.videoScript || '').trim(),
            topic_tag: String(MBS_COMPOSER_STATE.topicTag || '').trim(),
            as_feed_video: Boolean(MBS_COMPOSER_STATE.asFeedVideo),
            thumb_url: MBS_COMPOSER_STATE.customThumbUrl || '',
            layout_preset: MBS_COMPOSER_STATE.layoutPreset || (hasVid ? (MBS_COMPOSER_STATE.asFeedVideo ? '1V' : 'REELS') : ''),
          };
          const doc = await req('/api/posts', {
            method: 'POST',
            body: JSON.stringify({
              profile_id: prof.id,
              platform: ch.platform,
              channel_id: ch.id,
              title: autoTitle,
              caption: cap,
              pillar: MBS_COMPOSER_STATE.pillar || 'knowledge',
              post_format: postFormat,
              media: MBS_COMPOSER_STATE.media,
              image_path: MBS_COMPOSER_STATE.customThumbUrl || MBS_COMPOSER_STATE.media[0]?.thumb_url || MBS_COMPOSER_STATE.media[0]?.url || '',
              scheduled_date: sDate,
              scheduled_time: sTime,
              status: targetStatus,
              owner_agent: 'human',
              platform_meta: pmeta,
            }),
          });
          createdDocs.push({ doc, ch });

          if (!isDraftOnly && !isSchedule) {
            // Publish NOW!
            try {
              if (ch.platform === 'fb') {
                await req('/api/fb/publish', {
                  method: 'POST',
                  body: JSON.stringify({ post_id: doc.id, schedule_on_meta: false }),
                });
                publishedOk += 1;
              } else {
                await req(`/api/posts/${encodeURIComponent(doc.id)}/publish-now`, {
                  method: 'POST',
                  body: JSON.stringify({ wait_seconds: 28 }),
                });
                publishedOk += 1;
              }
            } catch (pubErr) {
              errors.push(`${ch.name}: ${pubErr.message}`);
            }
          } else if (isSchedule) {
            // Schedule: for FB pages with API Token & >15 mins in future, optionally push native Meta schedule OR let Xeon 60s Auto-Scheduler fire cleanly 24/7!
            scheduledOk += 1;
          }
        }

        MBS_COMPOSER_STATE.submitting = false;
        const bd = $('metaComposerBackdrop');
        if (bd) {
          bd.classList.remove('open');
          bd.style.display = 'none';
        }
        await loadData();

        if (isDraftOnly) {
          toast(`💾 Đã lưu ${createdDocs.length} bản nháp vào Hub!`);
          if (createdDocs.length === 1) openSidePeek(createdDocs[0].doc.id);
        } else if (isSchedule) {
          toast(`📅 Đã lên lịch tự động ${scheduledOk} bài/clip vào ${sDate} ${sTime} (Server Xeon tự canh giờ đăng 24/7)!`);
        } else if (errors.length) {
          toast(`⚠️ Đã đăng ${publishedOk}/${createdDocs.length} kênh. Lỗi: ${errors[0]}`);
          if (createdDocs.length === 1) openSidePeek(createdDocs[0].doc.id);
        } else {
          toast(`🚀 Đã đăng thành công ${publishedOk} bài/clip lên ${selChs.map(c => c.name).join(', ')}!`);
        }
      } catch (e) {
        MBS_COMPOSER_STATE.submitting = false;
        _refreshMetaComposerFooter();
        toast('❌ ' + e.message);
      }
    };

    // -------------------------------------------------------------
    // CREATE NEW DOC (ROUTES TO META BUSINESS COMPOSER BY DEFAULT)
    // -------------------------------------------------------------
    window.openNewPostTargetPicker = (presetProfId = '', presetPlat = '', defaultDate = '') => {
      openMetaComposerModal(presetProfId, presetPlat, '', 'post', defaultDate);
    };

    async function createNewPostDoc(defaultDate = '') {
      openMetaComposerModal('', '', '', 'post', defaultDate);
    }

    window.createNewPostForDate = dStr => createNewPostDoc(dStr);

    window.batchApproveCurrentView = async () => {
      const nonShopPages = ['home', 'it_home', 'fleet', 'routing_hub', 'rustdesk_hub', 'studio', 'all', 'review', 'approved', 'trash', 'operation', 'dev', 'private_notes', 'admin_users'];
      const targetProf = !nonShopPages.includes(CURRENT_PAGE) ? CURRENT_PAGE : '';
      const promptMsg = targetProf 
        ? `Phê duyệt toàn bộ bài đang chờ duyệt của tiệm này?`
        : `Phê duyệt toàn bộ bài đang chờ duyệt của tất cả tiệm?`;
      if (!confirm(promptMsg)) return;

      try {
        const r = await req('/api/posts/batch-approve', {
          method: 'POST',
          body: JSON.stringify({
            profile_id: targetProf,
            only_review: true,
            include_overdue: false,
          })
        });
        const skipCnt = Number(r.skipped_overdue_count || 0);
        if (skipCnt > 0) {
          toast(`✅ Đã duyệt ${r.approved_count} bài lịch mới · ⚠️ Giữ lại ${skipCnt} bài lịch cũ đã quá hạn (${(r.skipped_overdue_refs || []).slice(0, 4).join(', ')}) để đổi ngày trước!`);
        } else {
          toast(`✅ Đã phê duyệt ${r.approved_count} bài viết!`);
        }
        loadData();
      } catch (e) { toast(e.message); }
    };

    // -------------------------------------------------------------
    // LIVE DEVICES & PROFILES MANAGEMENT
    // -------------------------------------------------------------
    function renderProfilesDrawer() {
      const pMap = Object.fromEntries(STATE.profiles.map(p => [p.id, p.name]));
      const devs = STATE.devices || [];
      const fmtNum = n => {
        const v = Number(n || 0);
        if (v >= 1000000) return (v / 1000000).toFixed(1).replace(/\.0$/, '') + 'M';
        if (v >= 1000) return (v / 1000).toFixed(1).replace(/\.0$/, '') + 'K';
        return String(v);
      };
      if ($('liveDevicesContainer')) {
        if (!devs.length) {
          $('liveDevicesContainer').innerHTML = '<div style="font-size:12px;color:var(--text-dim);padding:8px;background:#14161f;border-radius:var(--radius-md);">Chưa có Chrome Profile nào kết nối về Server.</div>';
        } else {
          // Group devices by Machine -> Chrome Profile -> Channels (for 20-machine Admin Fleet Management)
          const byMachine = new Map();
          for (const d of devs) {
            const mName = (d.machine_name || (d.machine_label || '').split('·')[0] || 'Máy chưa đặt tên').trim();
            if (!byMachine.has(mName)) byMachine.set(mName, []);
            byMachine.get(mName).push(d);
          }
          $('liveDevicesContainer').innerHTML = Array.from(byMachine.entries()).map(([mName, list]) => {
            const onlineCount = list.filter(x => x.is_online).length;
            const hwTxt = formatMachineHwText(list);
            const hwLine = hwTxt
              ? `<div style="font-size:10.5px;color:var(--text-dim);margin-top:3px;">${esc(hwTxt)}</div>`
              : '';
            const profilesHtml = list.map(d => {
              const isWarn = d.auth_state === 'login_required' || d.auth_state === 'checkpoint';
              const dotCls = isWarn ? 'warn' : (d.is_online ? 'online' : 'offline');
              const stateTxt = isWarn ? '🔴 Out nick / Checkpoint' : (d.is_online ? '🟢 Online' : '⚪ Offline');
              const profTitle = d.chrome_profile_name
                ? `${d.chrome_profile_name}${d.chrome_profile_dir ? ` (${d.chrome_profile_dir})` : ''}`
                : (d.machine_label || d.device_id);
              const chList = Array.isArray(d.channels) && d.channels.length
                ? d.channels
                : Object.entries(d.accounts || {}).map(([k, v]) => ({ platform: k, name: v, url: '' }));
              const chHtml = chList.length
                ? chList.map(ch => {
                    const label = `${String(ch.platform || '').toUpperCase()}: ${ch.name}`;
                    const openAttr = ch.url ? `onclick="window.open('${esc(ch.url)}','_blank')"` : '';
                    return `<span class="pill ${esc(ch.platform || '')}" ${openAttr} style="cursor:${ch.url ? 'pointer' : 'default'};font-size:10px;padding:2px 6px;max-width:210px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;display:inline-block;" title="${esc(label)}">${esc(label)}</span>`;
                  }).join(' ')
                : '<span style="font-size:10.5px;color:var(--text-dim);">Chưa quét kênh trong Profile này</span>';
              const ts = d.telemetry_summary || {};
              const unreadPills = Object.entries(ts.unread_by_platform || {}).map(([plat, u]) => {
                const parts = [];
                if (u.notifications) parts.push(`${u.notifications} TB`);
                if (u.messages) parts.push(`${u.messages} Inbox`);
                return `<span style="font-size:10px;padding:1px 6px;border-radius:4px;background:rgba(239,68,68,0.16);color:#fca5a5;border:1px solid rgba(239,68,68,0.3);font-weight:600;">🔔 ${plat.toUpperCase()}: ${parts.join(' · ') || u.total}</span>`;
              }).join(' ');
              return `
                <div style="background:#13151e;border:1px solid ${isWarn ? 'rgba(239,68,68,0.45)' : 'var(--border)'};border-radius:var(--radius-sm);padding:8px 10px;margin-top:6px;">
                  <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                    <span style="display:flex;align-items:center;gap:6px;font-weight:700;font-size:12px;">
                      <span class="dev-dot ${dotCls}"></span> ${esc(profTitle)}
                    </span>
                    <span style="font-size:10.5px;color:var(--text-muted);">${stateTxt}</span>
                  </div>
                  <div style="font-size:11px;color:var(--text-muted);margin-top:3px;">
                    Phụ trách: <strong style="color:var(--text);">${esc(d.staff_name || '—')}</strong> · ID: <code style="font-size:10px;opacity:.8;">${esc(d.device_id)}</code>
                  </div>
                  <div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:6px;">${chHtml}</div>
                  ${unreadPills ? `<div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:5px;">${unreadPills}</div>` : ''}
                  <div style="display:flex;justify-content:space-between;align-items:center;margin-top:6px;">
                    <span style="font-size:10px;color:var(--text-dim);">${d.last_action ? esc(d.last_action) : ''} ${d.last_seen_at ? `(${esc(d.last_seen_at.slice(11, 16))})` : ''}</span>
                    <button class="btn-notion danger" style="font-size:10px;padding:2px 6px;" onclick="removeDeviceBinding('${esc(d.device_id)}')">Gỡ</button>
                  </div>
                </div>
              `;
            }).join('');
            return `
              <div style="background:#171922;border:1px solid var(--border);border-radius:var(--radius-md);padding:10px 12px;margin-bottom:8px;">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                  <strong style="font-size:13px;color:var(--text);">🖥️ ${esc(mName)}</strong>
                  <span style="font-size:10.5px;color:var(--text-muted);">${onlineCount}/${list.length} Profile Online</span>
                </div>
                ${hwLine}
                ${profilesHtml}
              </div>
            `;
          }).join('');
        }
      }

      $('profilesListContainer').innerHTML = STATE.profiles.map(p => `
        <div style="background:#171922;border:1px solid var(--border);border-radius:var(--radius-md);padding:10px 12px;box-shadow:var(--shadow-sm);">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <strong style="color:var(--text);font-size:13.5px;">${esc(p.name)}</strong>
            <span style="font-size:11px;color:var(--text-dim);background:rgba(255,255,255,0.04);padding:2px 6px;border-radius:var(--radius-xs);">${esc(p.chrome_profile_dir)}</span>
          </div>
          <div style="font-size:11.5px;color:var(--text-muted);margin:4px 0;">Eagle: #${esc(p.eagle_tag)}</div>
          <div style="display:flex;gap:6px;margin-top:8px;">
            <button class="btn-notion danger" onclick="deleteShopProfile('${esc(p.id)}')">Xóa Tiệm</button>
          </div>
        </div>
      `).join('');
      refreshIcons();
    }

    window.removeDeviceBinding = async did => {
      if (!confirm('Gỡ thiết bị này khỏi danh sách theo dõi?')) return;
      try { await req(`/api/devices/${encodeURIComponent(did)}`, { method: 'DELETE' }); toast('Đã gỡ thiết bị'); loadData(); }
      catch (e) { toast(e.message); }
    };

    window.openChromeProf = async dir => {
      try { await req('/api/profiles/open', { method: 'POST', body: JSON.stringify({ chrome_profile_dir: dir }) }); toast('Đã mở Chrome Profile: ' + dir); }
      catch (e) { toast(e.message); }
    };
    window.detectSocialAccs = async pid => {
      try { const r = await req(`/api/profiles/${pid}/detect`, { method: 'POST' }); toast('Nhận diện: ' + JSON.stringify(r.detected)); loadData(); }
      catch (e) { toast(e.message); }
    };
    // -------------------------------------------------------------
    // DIRECT UI -> ANTI DISPATCHERS (TIER 1, TIER 2 & TIER 3)
    // -------------------------------------------------------------
    function _resolveActiveDispatchProfileId(explicitPid = '') {
      if (explicitPid) return explicitPid;
      const nonShop = ['home', 'it_home', 'fleet', 'routing_hub', 'studio', 'all', 'review', 'approved', 'trash', 'operation', 'dev', 'private_notes', 'admin_users'];
      if (!nonShop.includes(CURRENT_PAGE)) return CURRENT_PAGE;
      return (STATE.profiles && STATE.profiles[0] && STATE.profiles[0].id) || '';
    }

    window.dispatchAntiFillMissing = async (pid = '', ev = null) => {
      if (ev) ev.stopPropagation();
      const targetPid = _resolveActiveDispatchProfileId(pid);
      if (!targetPid) return toast('Chưa có dự án nào để giao Anti!');
      const instruction = ($('antiPlanBriefInput')?.value || '').trim();
      try {
        const res = await req('/api/anti/dispatch', {
          method: 'POST',
          body: JSON.stringify({ mode: 'fill_missing_today', profile_id: targetPid, instruction }),
        });
        if (!res.created_count) {
          toast('✅ Tất cả kênh của dự án đã có đủ bài hôm nay!');
        } else {
          toast(`🤖 Đã tạo & giao Anti viết ${res.created_count} bài bù kênh thiếu hôm nay!`);
        }
        await loadData();
      } catch (e) { toast(e.message); }
    };

    window.dispatchAntiPlanWeek = async (pid = '', ev = null) => {
      if (ev) ev.stopPropagation();
      const targetPid = _resolveActiveDispatchProfileId(pid);
      if (!targetPid) return toast('Hãy mở 1 Dự án cụ thể trước khi giao Anti lên khung tuần!');
      const instruction = ($('antiPlanBriefInput')?.value || '').trim();
      try {
        const res = await req('/api/anti/dispatch', {
          method: 'POST',
          body: JSON.stringify({ mode: 'plan_week', profile_id: targetPid, days: 7, instruction }),
        });
        toast(`🧠 Đã tạo khung 7 ngày (${res.created_count || 0} bài) và giao thẳng vào hàng đợi của Anti!`);
        if ($('antiPlanBriefInput')) $('antiPlanBriefInput').value = '';
        await loadData();
        if (CURRENT_PAGE === 'home') selectShopPage(targetPid);
      } catch (e) { toast(e.message); }
    };

    window.dispatchAntiWriteSelected = async () => {
      const post_ids = [...SELECTED_POST_IDS];
      if (!post_ids.length) {
        return toast('Hãy tick chọn ít nhất 1 bài ở bảng bên dưới để giao Anti viết!');
      }
      const instruction = ($('antiPlanBriefInput')?.value || '').trim();
      try {
        const res = await req('/api/anti/dispatch', {
          method: 'POST',
          body: JSON.stringify({ mode: 'write_selected', post_ids, instruction }),
        });
        SELECTED_POST_IDS.clear();
        if ($('antiPlanBriefInput')) $('antiPlanBriefInput').value = '';
        toast(`🤖 Đã giao Anti viết / biên tập ${res.updated_count || post_ids.length} bài đã chọn!`);
        await loadData();
      } catch (e) { toast(e.message); }
    };

    window.appendDocAntiPrompt = snippet => {
      const box = $('docAntiInstruction');
      if (!box) return;
      const cur = (box.value || '').trim();
      box.value = cur ? `${cur}; ${snippet}` : snippet;
      box.focus();
    };

    window.dispatchAntiReviseCurrentDoc = async () => {
      if (!ACTIVE_DOC_ID) return;
      const instruction = ($('docAntiInstruction')?.value || '').trim() || ($('docAngleNote')?.value || '').trim();
      if (!instruction) {
        return toast('Nhập yêu cầu cụ thể ở ô lệnh Anti (hoặc bấm chip gợi ý) trước khi giao!');
      }
      await autoSaveDoc();
      try {
        const res = await req('/api/anti/dispatch', {
          method: 'POST',
          body: JSON.stringify({ mode: 'revise_post', post_id: ACTIVE_DOC_ID, instruction }),
        });
        toast('🤖 Đã bàn giao bài viết kèm yêu cầu chỉnh sửa sang hàng đợi Anti!');
        await loadData();
        if (res.post) populateSidePeek(res.post);
      } catch (e) { toast(e.message); }
    };

    window.dispatchAntiSmartClone = async () => {
      if (!ACTIVE_DOC_ID) return;
      const target_platforms = [...document.querySelectorAll('.anti-clone-plat:checked')].map(el => el.value);
      if (!target_platforms.length) {
        return toast('Tick ít nhất 1 nền tảng đích để giao Anti chuyển thể!');
      }
      const instruction = ($('docAntiInstruction')?.value || '').trim();
      await autoSaveDoc();
      try {
        const res = await req('/api/anti/dispatch', {
          method: 'POST',
          body: JSON.stringify({ mode: 'smart_clone', post_id: ACTIVE_DOC_ID, target_platforms, instruction }),
        });
        toast(`🔀 Đã tạo ${res.created_count || target_platforms.length} bản chuyển thể đa kênh & giao Anti viết lại đúng chuẩn từng kênh!`);
        await loadData();
      } catch (e) { toast(e.message); }
    };

    window.dispatchAntiPushChrome = async () => {
      if (!ACTIVE_DOC_ID) return;
      await autoSaveDoc();
      try {
        const res = await req('/api/anti/dispatch', {
          method: 'POST',
          body: JSON.stringify({ mode: 'push_chrome', post_id: ACTIVE_DOC_ID }),
        });
        toast(`⚡ Đã đẩy bài viết sang Chrome Extension trên thiết bị (${res.device_id})!`);
        await loadData();
        const refreshed = (STATE.all_posts || STATE.posts || []).find(x => x.id === ACTIVE_DOC_ID);
        if (refreshed) populateSidePeek(refreshed);
      } catch (e) { toast(e.message); }
    };

    let PUBLISHING_POST_ID = '';

    window.publishCurrentDocByPlatform = async () => {
      if (!ACTIVE_DOC_ID || PUBLISHING_POST_ID) return;
      const targetId = ACTIVE_DOC_ID;
      PUBLISHING_POST_ID = targetId;
      const topBtn = $('btnPlatformPublishTop');
      if (topBtn) {
        topBtn.disabled = true;
        topBtn.textContent = '⏳ Đang đăng...';
      }
      try {
        await autoSaveDoc();
        const plat = $('docPlatform')?.value || 'fb';
        if (plat === 'fb') {
          await publishFacebookPostSmart(targetId, false);
          return;
        }
        if (plat === 'threads' && typeof window.publishThreadsPostNow === 'function') {
          await window.publishThreadsPostNow(targetId);
          return;
        }
        await dispatchAntiPushChrome();
      } finally {
        PUBLISHING_POST_ID = '';
        const refreshed = (STATE.all_posts || STATE.posts || []).find(x => x.id === ACTIVE_DOC_ID);
        if (refreshed) {
          populateSidePeek(refreshed);
        } else {
          renderDocReadonlyInfoBar();
        }
      }
    };

    window.deleteShopProfile = async (pid, ev = null) => {
      if (ev) ev.stopPropagation();
      const prof = (STATE.profiles || []).find(p => p.id === pid);
      const pName = prof ? prof.name : pid;
      const postCnt = (STATE.all_posts || STATE.posts || []).filter(x => x.profile_id === pid).length;
      if (!confirm(`Bỏ dự án "${pName}" khỏi hệ thống?\n(Sẽ xóa dự án này cùng ${postCnt} bài viết bên trong và gỡ khỏi danh sách phân công nhân sự)`)) return;
      try {
        await req(`/api/profiles/${pid}`, { method: 'DELETE' });
        if (CURRENT_PAGE === pid) CURRENT_PAGE = 'home';
        toast(`🗑️ Đã bỏ dự án "${pName}"`);
        await loadData();
      } catch (e) { toast(e.message); }
    };

    window.promptAddShop = () => {
      const staffCandidates = (STATE.users || []).filter(u => ['content', 'editor', 'manager', 'admin'].includes(u.role));
      openQuickModal('📁 Tạo Dự Án Content Mới', `
        <input id="qmShopName" class="brand-input" placeholder="Tên Dự án / Thương hiệu (vd: Khải Hoàn Derma)">
        <input id="qmShopKeywords" class="brand-input" placeholder="🤖 Từ khóa để AI tự nhận diện Fanpage/@threads (vd: khai hoan, derma)">
        <input id="qmShopDir" class="brand-input" value="Default" placeholder="Nhãn Chrome Profile gắn kèm (vd: Profile 1, Marketing)">
        <input id="qmShopEagle" class="brand-input" placeholder="Tag kho ảnh Eagle (tùy chọn, vd: khaihoan)">
        <div style="font-size:11.5px;color:var(--text-muted);font-weight:600;margin-top:4px;">1. Các kênh social của dự án:</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <label class="perm-chip"><input type="checkbox" class="qm-shop-plat" value="fb" checked> Facebook</label>
          <label class="perm-chip"><input type="checkbox" class="qm-shop-plat" value="threads" checked> Threads</label>
          <label class="perm-chip"><input type="checkbox" class="qm-shop-plat" value="tiktok" checked> TikTok</label>
          <label class="perm-chip"><input type="checkbox" class="qm-shop-plat" value="ig"> Instagram</label>
          <label class="perm-chip"><input type="checkbox" class="qm-shop-plat" value="web"> Website</label>
        </div>
        <div style="font-size:11.5px;color:var(--text-muted);font-weight:600;margin-top:4px;">2. Nhân sự Content đảm nhiệm dự án này:</div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;max-height:130px;overflow-y:auto;">
          ${staffCandidates.map(u => `
            <label class="perm-chip" title="@${esc(u.username || u.id)}">
              <input type="checkbox" class="qm-shop-owner" value="${esc(u.id)}">
              <span>${esc(u.display_name)}${u.username ? ` (@${esc(u.username)})` : ''}</span>
            </label>
          `).join('') || '<span style="font-size:11.5px;color:var(--text-dim);">Chưa có nhân sự phụ (sẽ gán sau)</span>'}
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:6px;">
          <button class="btn-notion" onclick="closeQuickModal()">Hủy</button>
          <button class="btn-notion primary" onclick="submitQuickAddShop()">Tạo Dự án</button>
        </div>
      `);
    };

    window.submitQuickAddShop = async () => {
      const name = ($('qmShopName')?.value || '').trim();
      if (!name) return toast('Nhập tên Dự án Content!');
      const dir = ($('qmShopDir')?.value || 'Default').trim();
      const routing_keywords = ($('qmShopKeywords')?.value || '').trim();
      const pid = name.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '') || ('shop_' + Date.now());
      const eagle_tag = ($('qmShopEagle')?.value || pid).trim();
      const plats = [...document.querySelectorAll('.qm-shop-plat:checked')].map(el => el.value);
      const owner_user_ids = [...document.querySelectorAll('.qm-shop-owner:checked')].map(el => el.value);
      const channels = plats.map(pl => ({ platform: pl, name: `${name} (${pl.toUpperCase()})`, active: true }));
      try {
        await req('/api/profiles', {
          method: 'POST',
          body: JSON.stringify({ id: pid, name, chrome_profile_dir: dir, eagle_tag, routing_keywords, channels, owner_user_ids }),
        });
        closeQuickModal();
        toast(`✅ Đã tạo Dự án "${name}" (${channels.length} kênh)!`);
        loadData();
      } catch (e) { toast(e.message); }
    };

    // -------------------------------------------------------------
    // AI CHAT
    // -------------------------------------------------------------
    function renderAiChatFeed() {
      $('aiChatFeed').innerHTML = STATE.messages.map(m => `
        <div style="background:#171922;border:1px solid var(--border);border-radius:var(--radius-md);padding:9px 12px;font-size:12.5px;box-shadow:var(--shadow-sm);">
          <div style="display:flex;justify-content:space-between;color:var(--text-muted);font-size:10.5px;margin-bottom:4px;">
            <span><strong style="color:var(--text);">${esc(m.sender)}</strong> → ${esc(m.recipient)} ${m.topic ? '· ' + esc(m.topic) : ''}</span>
            <span>${(m.created_at || '').slice(11, 16)}</span>
          </div>
          <div style="white-space:pre-wrap;line-height:1.5;">${esc(m.content)}</div>
        </div>
      `).join('') || '<div style="color:var(--text-dim);font-size:12px;">Chưa có tin nhắn nào.</div>';
      refreshIcons();
    }

    window.sendAiMessage = async () => {
      const content = $('aiMsgInput').value.trim();
      if (!content) return;
      try {
        await req('/api/messages', {
          method: 'POST',
          body: JSON.stringify({ sender: 'content_team', recipient: 'all', content }),
        });
        $('aiMsgInput').value = '';
        toast('Đã gửi tin nhắn cho AI');
        loadData();
      } catch (e) { toast(e.message); }
    };

    // =================================================================
