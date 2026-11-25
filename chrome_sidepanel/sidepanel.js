// Content Hub v2 — Chrome SidePanel (Server Auth + Profile Binding + Live Heartbeat + Multi-Media Inject)
const $ = id => document.getElementById(id);

let CONFIG = {
  hub_url: "http://127.0.0.1:8896",
  auth_token: "",
  device_id: "",
  bound_profile_id: "",
  machine_label: "",
};

let STATE = { user: null, profiles: [], all_posts: [], posts: [] };
let SELECTED_POST = null;
let CURRENT_TAB_INFO = { platform: "", url: "", auth_state: "ok", account_name: "" };

function toast(msg, err = false) {
  const el = $("toast");
  el.textContent = msg;
  el.style.display = "block";
  el.style.borderColor = err ? "var(--red)" : "var(--accent)";
  el.style.color = err ? "var(--red)" : "var(--accent)";
  clearTimeout(el._t);
  el._t = setTimeout(() => (el.style.display = "none"), 4000);
}

function esc(s) {
  return String(s || "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function getLocalDateStr() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

async function saveConfig() {
  await chrome.storage.local.set({ ch_v2_config: CONFIG });
}

async function loadConfig() {
  const res = await chrome.storage.local.get("ch_v2_config");
  if (res.ch_v2_config) CONFIG = { ...CONFIG, ...res.ch_v2_config };
  if (!CONFIG.device_id) {
    CONFIG.device_id = "dev_" + Math.random().toString(36).slice(2, 10) + "_" + Date.now().toString(36);
    await saveConfig();
  }
  $("serverUrlInput").value = CONFIG.hub_url || "http://127.0.0.1:8896";
  $("machineLabelInput").value = CONFIG.machine_label || "";
}

async function req(path, opts = {}) {
  const base = (CONFIG.hub_url || "http://127.0.0.1:8896").replace(/\/+$/, "");
  const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
  if (CONFIG.auth_token) headers["Authorization"] = `Bearer ${CONFIG.auth_token}`;
  const r = await fetch(base + path, { ...opts, headers });
  let data = {};
  try { data = await r.json(); } catch (_) {}
  if (r.status === 401) {
    CONFIG.auth_token = "";
    await saveConfig();
    showAuthView("Phiên đăng nhập hết hạn. Vui lòng đăng nhập lại.");
    throw new Error(data.error || "Unauthorized");
  }
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}

function showAuthView(errMsg = "") {
  $("authSection").style.display = "flex";
  $("mainApp").style.display = "none";
  $("hubStatus").textContent = "Chưa đăng nhập";
  $("hubStatus").className = "badge";
  if (errMsg) {
    $("authError").textContent = errMsg;
    $("authError").style.display = "block";
  } else {
    $("authError").style.display = "none";
  }
}

function showMainApp() {
  $("authSection").style.display = "none";
  $("mainApp").style.display = "flex";
  $("hubStatus").textContent = "Server Online";
  $("hubStatus").className = "badge ok";
}

async function pingActiveTab() {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab) return;
    const url = tab.url || "";
    let plat = "";
    if (url.includes("facebook.com")) plat = "fb";
    else if (url.includes("instagram.com")) plat = "ig";
    else if (url.includes("threads.net") || url.includes("threads.com")) plat = "threads";
    else if (url.includes("tiktok.com")) plat = "tiktok";

    $("platBadge").textContent = plat ? `Tab: ${plat.toUpperCase()}` : "Tab: Khác";
    CURRENT_TAB_INFO = { platform: plat, url, auth_state: "ok", account_name: "" };

    if (plat) {
      chrome.tabs.sendMessage(tab.id, { action: "PING" }, resp => {
        if (!chrome.runtime.lastError && resp) {
          CURRENT_TAB_INFO = resp;
          if (resp.auth_state === "login_required" || resp.auth_state === "checkpoint") {
            $("syncStateBadge").textContent = "🔴 Out nick / Checkpoint";
            $("syncStateBadge").className = "badge";
          } else {
            $("syncStateBadge").textContent = "🟢 Online";
            $("syncStateBadge").className = "badge ok";
          }
        }
      });
    }
  } catch (_) {}
}

async function sendHeartbeat(lastAction = "") {
  if (!CONFIG.auth_token) return;
  try {
    await new Promise(resolve => {
      chrome.runtime.sendMessage({ action: "SYNC_ALL_TABS_NOW", lastAction }, () => resolve());
    });
  } catch (_) {}
}

async function loadHubState() {
  if (!CONFIG.auth_token) return showAuthView();
  try {
    const data = await req("/api/state?date=" + getLocalDateStr());
    STATE = data;
    showMainApp();
    $("staffLabel").textContent = `👤 ${STATE.user?.display_name || ""} (${STATE.user?.role || ""})`;
    renderProfiles();
    renderPosts();
    sendHeartbeat();
  } catch (e) {
    $("hubStatus").textContent = "Lỗi kết nối Server";
    $("hubStatus").className = "badge";
  }
}

function renderProfiles() {
  const sel = $("profileSelect");
  const profiles = STATE.profiles || [];
  sel.innerHTML = '<option value="">-- Chọn Tiệm gắn với Chrome Profile này --</option>' +
    profiles.map(p => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
  if (CONFIG.bound_profile_id && profiles.some(p => p.id === CONFIG.bound_profile_id)) {
    sel.value = CONFIG.bound_profile_id;
  } else if (profiles.length && !CONFIG.bound_profile_id) {
    CONFIG.bound_profile_id = profiles[0].id;
    sel.value = CONFIG.bound_profile_id;
    saveConfig();
  }
  const prof = profiles.find(p => p.id === CONFIG.bound_profile_id);
  const channels = prof?.channels || [];
  const accs = channels.length
    ? channels.map(ch => `<span class="tag ${ch.platform}">${ch.platform.toUpperCase()}: ${esc(ch.name)}</span>`).join(" ")
    : Object.entries(prof?.accounts || {})
        .filter(([, v]) => v)
        .map(([k, v]) => `<span class="tag ${k}">${k.toUpperCase()}: ${esc(v)}</span>`)
        .join(" ");
  $("profileAccs").innerHTML = accs || "Chưa gắn kênh MXH — thêm kênh trên Hub hoặc mở tab FB/Threads/TikTok.";
}

function renderPosts() {
  const today = getLocalDateStr();
  const pid = CONFIG.bound_profile_id;
  const activePlat = CURRENT_TAB_INFO.platform || "";
  const list = (STATE.all_posts || []).filter(p => {
    if (pid && p.profile_id !== pid) return false;
    return p.status === "approved" || p.status === "filled" || p.scheduled_date === today;
  });
  // Sort posts matching currently open tab platform (FB/Threads/TikTok/IG) to the top!
  list.sort((a, b) => {
    const aMatch = activePlat && a.platform === activePlat ? 0 : 1;
    const bMatch = activePlat && b.platform === activePlat ? 0 : 1;
    if (aMatch !== bMatch) return aMatch - bMatch;
    return `${a.scheduled_date} ${a.scheduled_time}`.localeCompare(`${b.scheduled_date} ${b.scheduled_time}`);
  });

  $("postCount").textContent = `${list.length} bài`;
  $("todayPostList").innerHTML = list.length
    ? list.map(p => `
        <div class="post-card ${SELECTED_POST?.id === p.id ? "active" : ""}" data-id="${p.id}">
          <div class="row" style="justify-content:space-between;">
            <span class="tag ${p.platform}">${p.platform.toUpperCase()}</span>
            <span style="font-size:10px;color:var(--muted);">${esc(p.scheduled_date.slice(5))} ${esc(p.scheduled_time || "")} · ${esc(p.status)}</span>
          </div>
          <div style="font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(p.title || (p.caption || "").slice(0, 42) || "Chưa có tiêu đề")}</div>
        </div>
      `).join("")
    : '<div style="color:var(--muted);font-size:11px;">Chưa có bài Đã duyệt / Hôm nay cho Tiệm này.</div>';

  $("todayPostList").querySelectorAll(".post-card").forEach(el => {
    el.onclick = () => {
      const p = list.find(x => x.id === el.dataset.id);
      if (!p) return;
      SELECTED_POST = p;
      $("captionBox").value = p.caption || "";
      $("selectedPostStatus").textContent = `${p.platform.toUpperCase()} · ${p.status}`;
      renderMediaStrip(p);
      renderPosts();
    };
  });
}

function renderMediaStrip(post) {
  const base = (CONFIG.hub_url || "http://127.0.0.1:8896").replace(/\/+$/, "");
  const media = Array.isArray(post?.media) ? post.media : [];
  $("mediaCountBadge").textContent = `${media.length} file`;
  if (!media.length) {
    $("mediaStrip").innerHTML = '<div style="color:var(--muted);font-size:11px;padding:6px;">Bài này chưa có ảnh/video đính kèm.</div>';
    return;
  }
  $("mediaStrip").innerHTML = media.map(m => {
    const url = m.url?.startsWith("http") ? m.url : (base + (m.url || ""));
    if (m.type === "video") {
      return `<video class="eagle-thumb selected" src="${url}" muted playsinline title="${esc(m.filename || "Video")}"></video>`;
    }
    return `<img class="eagle-thumb selected" src="${url}" title="${esc(m.filename || "Ảnh")}">`;
  }).join("");
}

// EVENTS
$("btnLogin").onclick = async () => {
  CONFIG.hub_url = ($("serverUrlInput").value || "http://127.0.0.1:8896").trim().replace(/\/+$/, "");
  const username = ($("loginUserInput").value || "").trim();
  const password = $("loginPassInput").value || "";
  try {
    const r = await fetch(CONFIG.hub_url + "/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || "Đăng nhập thất bại");
    CONFIG.auth_token = data.token;
    await saveConfig();
    toast(`Xin chào ${data.user.display_name}!`);
    await loadHubState();
  } catch (e) {
    showAuthView(e.message);
  }
};

$("btnLogout").onclick = async () => {
  try { await req("/api/auth/logout", { method: "POST" }); } catch (_) {}
  CONFIG.auth_token = "";
  await saveConfig();
  showAuthView();
};

$("btnOpenHub").onclick = () => chrome.tabs.create({ url: CONFIG.hub_url + "/" });

$("profileSelect").onchange = async () => {
  CONFIG.bound_profile_id = $("profileSelect").value;
  await saveConfig();
  SELECTED_POST = null;
  renderProfiles();
  renderPosts();
  sendHeartbeat("Chuyển gắn Tiệm");
};

$("machineLabelInput").onchange = async () => {
  CONFIG.machine_label = $("machineLabelInput").value.trim();
  await saveConfig();
  sendHeartbeat();
  toast("Đã lưu nhãn máy/Profile!");
};

$("btnSyncNow").onclick = async () => {
  await pingActiveTab();
  await loadHubState();
  toast("Đã đồng bộ với Server!");
};

$("btnInjectPost").onclick = async () => {
  const caption = $("captionBox").value.trim();
  const base = (CONFIG.hub_url || "http://127.0.0.1:8896").replace(/\/+$/, "");
  const media_files = (SELECTED_POST?.media || []).map(m => ({
    url: m.url?.startsWith("http") ? m.url : (base + (m.url || "")),
    filename: m.filename || "media.jpg",
    type: m.type || "image",
  }));

  if (!caption && !media_files.length) return toast("Chọn bài hoặc nhập caption trước!", true);
  if (SELECTED_POST && CONFIG.bound_profile_id && SELECTED_POST.profile_id !== CONFIG.bound_profile_id) {
    if (!confirm("⚠ Bài này thuộc Tiệm khác với Tiệm đang gắn trên Chrome Profile này! Vẫn tiếp tục đổ bài?")) return;
  }

  toast("Đang đổ media & caption vào trang...");
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab) return toast("Không tìm thấy tab đang mở", true);

  chrome.tabs.sendMessage(tab.id, {
    action: "INJECT_POST",
    payload: { caption, media_files, auth_token: CONFIG.auth_token },
  }, async resp => {
    if (chrome.runtime.lastError) {
      return toast("Hãy mở tab FB/IG/Threads/TikTok rồi tải lại trang: " + chrome.runtime.lastError.message, true);
    }
    toast((resp?.notes || ["Đã đổ bài vào trang!"]).join(" "));
    if (SELECTED_POST) {
      await req(`/api/posts/${SELECTED_POST.id}`, { method: "PATCH", body: JSON.stringify({ status: "filled" }) }).catch(() => {});
      await sendHeartbeat(`Đã đổ bài "${SELECTED_POST.title || SELECTED_POST.id}" lên ${(resp?.platform || "").toUpperCase()}`);
      loadHubState();
    }
  });
};

$("btnMarkDone").onclick = async () => {
  if (!SELECTED_POST) return toast("Hãy chọn 1 bài trước!", true);
  const url = prompt("Dán link bài vừa đăng (có thể bỏ trống):") || "";
  try {
    await req(`/api/posts/${SELECTED_POST.id}/done`, { method: "POST", body: JSON.stringify({ post_url: url }) });
    await sendHeartbeat(`Đánh dấu Đã đăng: ${SELECTED_POST.title || SELECTED_POST.id}`);
    toast("✓ Đã đánh dấu Đã đăng!");
    SELECTED_POST = null;
    loadHubState();
  } catch (e) { toast(e.message, true); }
};

(async function init() {
  await loadConfig();
  await pingActiveTab();
  await loadHubState();
  setInterval(pingActiveTab, 5000);
  setInterval(() => sendHeartbeat(), 35000);
})();
