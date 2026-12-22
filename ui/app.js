/* Agent Skill 工具箱前端交互逻辑（全面打磨版） */
const state = {
  view: "library", // "library" | "playsets" | "all" | tool_key
  category: "全部",
  search: "",
  sortBy: "name_asc",
  layout: "grid",
  fastDelete: false,
  prefsLoaded: false,

  tools: [],
  writableTools: [],
  categories: [],
  mods: [],
  skills: [],
  playsets: [],
  libraryDir: "",
  selectedPaths: new Set(),

  // 下载/导入弹窗
  discoverSessionId: "",
  discoverSourceUrl: "",
  discoverItems: [],

  // 详情弹窗
  detailTarget: null,
  detailOrigDesc: "",
  detailOrigBody: "",

  // 编辑态
  editingModId: "",
  copyingSkillPath: "",
  editingPlaysetId: "",
  applyingPlaysetId: "",
  pickedToolColor: "#6366F1",

  // 内嵌确认框回调
  confirmResolver: null,
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

async function api(path, body = null) {
  const opts = body === null
    ? { method: "GET" }
    : {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      };
  const res = await fetch(path, opts);
  const data = await res.json();
  if (!res.ok || data.error) {
    throw new Error(data.error || `请求失败 (${res.status})`);
  }
  return data;
}

function toast(msg, type = "") {
  const box = $("#toast-container");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    setTimeout(() => el.remove(), 220);
  }, 2900);
}

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function openModal(id) {
  $(`#${id}`).classList.remove("hidden");
}

function closeModal(id) {
  const el = $(`#${id}`);
  if (!el || el.classList.contains("hidden")) return;
  el.classList.add("hidden");
  if (id === "modal-workshop" && state.discoverSessionId) {
    api("/api/workshop/cleanup", { session_id: state.discoverSessionId }).catch(() => {});
    state.discoverSessionId = "";
  }
  if (id === "modal-confirm" && state.confirmResolver) {
    const r = state.confirmResolver;
    state.confirmResolver = null;
    r(false);
  }
}

/* -------------------- 统一内嵌确认弹窗 -------------------- */
function askConfirm({ title = "确认操作", message = "", confirmText = "确定", danger = true }) {
  return new Promise((resolve) => {
    state.confirmResolver = resolve;
    $("#confirm-title").textContent = title;
    $("#confirm-message").textContent = message;
    const okBtn = $("#btn-confirm-ok");
    okBtn.textContent = confirmText;
    okBtn.className = danger ? "btn btn-danger" : "btn btn-primary";
    openModal("modal-confirm");
  });
}

function resolveConfirm(val) {
  const r = state.confirmResolver;
  state.confirmResolver = null;
  $("#modal-confirm").classList.add("hidden");
  if (r) r(val);
}

/* -------------------- UI 偏好持久化 -------------------- */
function savePrefs(patch) {
  api("/api/prefs", patch).catch(() => {});
}

function applyPrefsToControls(prefs) {
  if (!prefs) return;
  state.layout = prefs.layout || "grid";
  state.sortBy = prefs.sort_by || "name_asc";
  state.fastDelete = Boolean(prefs.fast_delete);

  $("#select-sort").value = state.sortBy;
  $("#chk-fast-delete").checked = state.fastDelete;
  $$(".view-toggle-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.layout === state.layout);
  });
}

/* -------------------- 原生拖放桥接（供 PyQt5 调用） -------------------- */
window.__onDragState = (active) => {
  $("#drop-overlay").classList.toggle("hidden", !active);
};

window.__onNativeDrop = (localPath) => {
  if (!localPath) return;
  openWorkshopModal();
  const isZip = localPath.toLowerCase().endsWith(".zip");
  selectWorkshopTab(isZip ? "zip" : "local");
  if (isZip) {
    $("#input-zip-path").value = localPath;
    runDiscover("zip");
  } else {
    $("#input-local-path").value = localPath;
    runDiscover("local");
  }
};

/* -------------------- 数据加载（保持滚动位置） -------------------- */
async function refreshState(silent = false) {
  const scroller = $("#content-area");
  const prevScroll = silent ? scroller.scrollTop : 0;

  if (!silent) {
    $("#loading-box").classList.remove("hidden");
    $("#card-grid").classList.add("hidden");
    $("#empty-state").classList.add("hidden");
  }
  try {
    const data = await api("/api/state");
    state.tools = data.tools || [];
    state.writableTools = data.writable_tools || [];
    state.categories = data.categories || [];
    state.mods = data.mods || [];
    state.skills = data.skills || [];
    state.playsets = data.playsets || [];
    state.libraryDir = data.library_dir || "";
    if (!state.prefsLoaded && data.ui_prefs) {
      applyPrefsToControls(data.ui_prefs);
      state.prefsLoaded = true;
    }
    state.selectedPaths.clear();
    if (
      !["library", "playsets", "all"].includes(state.view) &&
      !state.tools.some((t) => t.key === state.view)
    ) {
      state.view = "library";
    }
    renderSidebar();
    renderMain();
    if (silent) {
      requestAnimationFrame(() => {
        scroller.scrollTop = prevScroll;
      });
    }
  } catch (err) {
    toast("扫描失败：" + err.message, "error");
  } finally {
    $("#loading-box").classList.add("hidden");
  }
}

/* -------------------- 左侧导航 -------------------- */
function renderSidebar() {
  $("#count-library").textContent = state.mods.length;
  $("#count-playsets").textContent = state.playsets.length;
  $("#count-all").textContent = state.skills.length;

  const toolCounts = {};
  for (const s of state.skills) {
    toolCounts[s.tool_key] = (toolCounts[s.tool_key] || 0) + 1;
  }

  const navTools = $("#nav-tools");
  navTools.innerHTML = state.tools
    .map((t) => {
      const active = state.view === t.key ? "active" : "";
      const ro = t.writable ? "" : `<span class="nav-ro-tag">只读</span>`;
      const customTag = t.is_custom ? `<span class="nav-ro-tag">自定</span>` : "";
      const cnt = toolCounts[t.key] || 0;
      return `
        <button class="nav-item ${active}" data-view="${esc(t.key)}">
          <span class="tool-dot" style="background:${esc(t.color)}"></span>
          <span class="nav-name">${esc(t.name)}</span>
          ${ro}${customTag}
          <span class="nav-badge">${cnt}</span>
        </button>
      `;
    })
    .join("");

  $$("#nav-primary .nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === state.view);
  });

  $$("#nav-tools .nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
}

function switchView(view) {
  state.view = view;
  state.selectedPaths.clear();
  $("#content-area").scrollTop = 0;
  renderSidebar();
  renderMain();
}

function setLayout(layout) {
  state.layout = layout;
  $$(".view-toggle-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.layout === layout);
  });
  savePrefs({ layout });
  renderMain();
}

/* -------------------- 主内容渲染 -------------------- */
function renderMain() {
  const isLib = state.view === "library";
  const isPs = state.view === "playsets";
  const isSkills = !isLib && !isPs;

  $("#subbar-library").classList.toggle("hidden", !isLib);
  $("#subbar-playsets").classList.toggle("hidden", !isPs);
  $("#subbar-skills").classList.toggle("hidden", !isSkills);

  const grid = $("#card-grid");
  grid.classList.toggle("list-layout", !isPs && state.layout === "list");

  if (isLib) {
    $("#view-title").textContent = "我的模组库";
    $("#view-subtitle").textContent = `本地仓库：${state.libraryDir}（可直接拖入 ZIP 压缩包或 Skill 文件夹导入）`;
    renderCategoryPills();
    renderLibraryItems();
  } else if (isPs) {
    $("#view-title").textContent = "播放集方案";
    $("#view-subtitle").textContent = "将多组 Skill 组合为播放集，一键覆盖同步或追加应用到任意 AI 工具，支持 JSON 导入导出";
    renderPlaysets();
  } else if (state.view === "all") {
    $("#view-title").textContent = "全部已装 Skill";
    $("#view-subtitle").textContent = `共检测到 ${state.skills.length} 个已安装的 Skill（删除操作统一移入系统回收站）`;
    $("#btn-save-tool-as-playset").classList.add("hidden");
    $("#btn-remove-custom-tool").classList.add("hidden");
    renderSkillItems(state.skills);
  } else {
    const t = state.tools.find((x) => x.key === state.view);
    const list = state.skills.filter((s) => s.tool_key === state.view);
    $("#view-title").textContent = t ? t.name : state.view;
    const rootsText = t ? t.roots.join(" | ") : "";
    $("#view-subtitle").textContent = t && !t.writable
      ? `目录：${rootsText}（插件缓存目录，仅支持查看与收入模组库）`
      : `目录：${rootsText}`;
    $("#btn-save-tool-as-playset").classList.toggle("hidden", !(t && t.writable));
    $("#btn-remove-custom-tool").classList.toggle("hidden", !(t && t.is_custom));
    renderSkillItems(list);
  }
}

function renderCategoryPills() {
  const counts = {};
  for (const m of state.mods) {
    counts[m.category] = (counts[m.category] || 0) + 1;
  }
  const allCats = ["全部", ...state.categories];
  if (!allCats.includes(state.category)) state.category = "全部";

  $("#cat-pills").innerHTML = allCats
    .map((c) => {
      const n = c === "全部" ? state.mods.length : (counts[c] || 0);
      const act = c === state.category ? "active" : "";
      return `<button class="cat-pill ${act}" data-cat="${esc(c)}">${esc(c)} <span class="pill-num">${n}</span></button>`;
    })
    .join("");

  $$("#cat-pills .cat-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.category = btn.dataset.cat;
      renderCategoryPills();
      renderLibraryItems();
    });
  });
}

function matchSearch(item, q) {
  if (!q) return true;
  const hay = `${item.name || ""} ${item.description || ""} ${item.category || ""} ${item.tool_name || ""}`.toLowerCase();
  return hay.includes(q);
}

function sortMods(list) {
  const arr = [...list];
  switch (state.sortBy) {
    case "name_desc":
      return arr.sort((a, b) => b.name.localeCompare(a.name, "zh-CN"));
    case "added_desc":
      return arr.sort((a, b) => (b.added_at || "").localeCompare(a.added_at || ""));
    case "enabled_desc":
      return arr.sort((a, b) => (b.enabled_tools?.length || 0) - (a.enabled_tools?.length || 0) || a.name.localeCompare(b.name, "zh-CN"));
    case "size_desc":
      return arr.sort((a, b) => (b.size_kb || 0) - (a.size_kb || 0));
    default:
      return arr.sort((a, b) => a.name.localeCompare(b.name, "zh-CN"));
  }
}

function renderLibraryItems() {
  const q = state.search.trim().toLowerCase();
  const filtered = state.mods.filter((m) => {
    if (state.category !== "全部" && m.category !== state.category) return false;
    return matchSearch(m, q);
  });
  const list = sortMods(filtered);

  const grid = $("#card-grid");
  const empty = $("#empty-state");

  if (!list.length) {
    grid.classList.add("hidden");
    empty.classList.remove("hidden");
    empty.innerHTML = state.mods.length === 0
      ? `
        <div class="empty-state-icon">📦</div>
        <h3>模组库还没有任何 Skill</h3>
        <p>你可以直接把 .zip 压缩包或文件夹拖进窗口，或点击下方按钮从 GitHub 下载入库。</p>
        <button class="btn btn-primary" id="btn-empty-download">＋ 下载 / 导入 Skill</button>
      `
      : `
        <div class="empty-state-icon">🔍</div>
        <h3>当前筛选条件下没有匹配的模组</h3>
        <p>试试切换分类或清空搜索关键词。</p>
      `;
    const btn = $("#btn-empty-download");
    if (btn) btn.addEventListener("click", openWorkshopModal);
    return;
  }

  empty.classList.add("hidden");
  grid.classList.remove("hidden");

  grid.innerHTML = state.layout === "list"
    ? list.map((m) => renderModListRow(m)).join("")
    : list.map((m) => renderModCard(m)).join("");
}

function buildModTogglesHtml(m) {
  return state.writableTools
    .map((t) => {
      const on = (m.enabled_tools || []).includes(t.key);
      return `
        <button class="tool-toggle ${on ? "enabled" : ""}"
                data-action="toggle-mod"
                data-mod-id="${esc(m.mod_id)}"
                data-tool-key="${esc(t.key)}"
                title="${on ? "点击从该工具停用（移入回收站）" : "点击启用复制到该工具"}">
          <span class="state-dot"></span>
          <span>${esc(t.short_name)}</span>
        </button>
      `;
    })
    .join("");
}

function buildEnabledCountBadge(m) {
  const n = (m.enabled_tools || []).length;
  return n > 0
    ? `<span class="badge badge-active-count">已在 ${n} 个 AI 中启用</span>`
    : `<span class="badge badge-inactive-count">未在任何 AI 中启用</span>`;
}

function renderModCard(m) {
  const warn = m.valid ? "" : `<span class="badge badge-warn" title="${esc(m.error)}">⚠ 格式警告</span>`;
  return `
    <article class="card">
      <div class="card-head">
        <div class="card-title-wrap">
          <div class="card-title" title="${esc(m.name)}">${esc(m.name)}</div>
          ${warn}
        </div>
        <span class="badge badge-cat" data-action="edit-cat" data-mod-id="${esc(m.mod_id)}" title="点击修改分类">${esc(m.category)}</span>
      </div>
      <div class="card-meta">
        ${buildEnabledCountBadge(m)}
        <span>${m.size_kb} KB</span>
        ${m.added_at ? `<span>入库：${esc(m.added_at)}</span>` : ""}
      </div>
      <div class="card-desc" title="${esc(m.description)}">${esc(m.description || "（无简介）")}</div>
      <div class="tool-toggles">
        <div class="tool-toggles-label">
          <span>启用到 AI 工具（点击一键开关）</span>
        </div>
        <div class="tool-pills">${buildModTogglesHtml(m)}</div>
      </div>
      <div class="card-foot">
        <div class="card-foot-left">
          <button class="btn btn-xs btn-outline" data-action="detail" data-md="${esc(m.md_path)}" data-dir="${esc(m.source)}" data-name="${esc(m.name)}" data-desc="${esc(m.description)}">详情 / 翻译</button>
          <button class="btn btn-xs btn-ghost" data-action="open-dir" data-dir="${esc(m.source)}">目录</button>
        </div>
        <div class="card-foot-right">
          <button class="btn btn-xs btn-danger-soft" data-action="delete-mod" data-mod-id="${esc(m.mod_id)}" data-name="${esc(m.name)}">移出仓库</button>
        </div>
      </div>
    </article>
  `;
}

function renderModListRow(m) {
  const initial = (m.name || "?").trim().slice(0, 1).toUpperCase();
  const warn = m.valid ? "" : `<span class="badge badge-warn" title="${esc(m.error)}">⚠</span>`;
  return `
    <div class="list-row">
      <div class="list-avatar">${esc(initial)}</div>
      <div class="list-main">
        <div class="list-top">
          <span class="card-title" style="max-width:260px" title="${esc(m.name)}">${esc(m.name)}</span>
          ${warn}
          <span class="badge badge-cat" data-action="edit-cat" data-mod-id="${esc(m.mod_id)}" title="点击修改分类">${esc(m.category)}</span>
          ${buildEnabledCountBadge(m)}
        </div>
        <div class="list-sub">
          <span>${m.size_kb} KB</span>
          ${m.added_at ? `<span>入库：${esc(m.added_at)}</span>` : ""}
          <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:340px" title="${esc(m.description)}">${esc(m.description || "无简介")}</span>
        </div>
      </div>
      <div class="list-toggles">${buildModTogglesHtml(m)}</div>
      <div class="list-actions">
        <button class="btn btn-xs btn-outline" data-action="detail" data-md="${esc(m.md_path)}" data-dir="${esc(m.source)}" data-name="${esc(m.name)}" data-desc="${esc(m.description)}">详情</button>
        <button class="btn btn-xs btn-ghost" data-action="open-dir" data-dir="${esc(m.source)}">目录</button>
        <button class="btn btn-xs btn-danger-soft" data-action="delete-mod" data-mod-id="${esc(m.mod_id)}" data-name="${esc(m.name)}">移出</button>
      </div>
    </div>
  `;
}

/* -------------------- 播放集方案视图 -------------------- */
function renderPlaysets() {
  const q = state.search.trim().toLowerCase();
  const list = state.playsets.filter((p) => {
    if (!q) return true;
    return `${p.name} ${p.description} ${(p.mod_ids || []).join(" ")}`.toLowerCase().includes(q);
  });

  const grid = $("#card-grid");
  const empty = $("#empty-state");

  if (!list.length) {
    grid.classList.add("hidden");
    empty.classList.remove("hidden");
    empty.innerHTML = `
      <div class="empty-state-icon">🎬</div>
      <h3>还没有创建播放集方案</h3>
      <p>你可以把多组 Skill 编为“开发套组”“写作套组”等播放集，一键切换某个 AI 工具启用的全部 Skill，也可以导出 JSON 分享备份。</p>
      <button class="btn btn-primary" id="btn-empty-new-ps">＋ 新增播放集</button>
    `;
    const btn = $("#btn-empty-new-ps");
    if (btn) btn.addEventListener("click", () => openPlaysetModal(null));
    return;
  }

  empty.classList.add("hidden");
  grid.classList.remove("hidden");

  const modsMap = new Map(state.mods.map((m) => [m.mod_id, m]));
  const toolsMap = new Map(state.tools.map((t) => [t.key, t]));

  grid.innerHTML = list
    .map((ps) => {
      const defTool = toolsMap.get(ps.default_tool);
      const tagsHtml = (ps.mod_ids || []).length
        ? ps.mod_ids
            .map((mid) => {
              const found = modsMap.get(mid);
              return found
                ? `<span class="ps-mod-tag">${esc(found.name)}</span>`
                : `<span class="ps-mod-tag missing" title="本地模组库缺少此模组">${esc(mid)} (缺失)</span>`;
            })
            .join("")
        : `<span class="hint-inline">（暂无模组）</span>`;

      return `
        <article class="card">
          <div class="card-head">
            <div class="card-title-wrap">
              <div class="card-title" title="${esc(ps.name)}">🎬 ${esc(ps.name)}</div>
            </div>
            <span class="badge badge-active-count">${(ps.mod_ids || []).length} 个模组</span>
          </div>
          <div class="card-meta">
            ${defTool ? `<span>默认目标：${esc(defTool.name)}</span>` : `<span>适用：任意 AI 工具</span>`}
            ${ps.updated_at ? `<span>更新：${esc(ps.updated_at)}</span>` : ""}
          </div>
          <div class="card-desc" style="min-height:24px">${esc(ps.description || "无备注说明")}</div>
          <div class="ps-mod-tags">${tagsHtml}</div>
          <div class="card-foot">
            <div class="card-foot-left">
              <button class="btn btn-xs btn-primary" data-action="apply-ps" data-ps-id="${esc(ps.id)}">▶ 应用到 AI</button>
              <button class="btn btn-xs btn-outline" data-action="edit-ps" data-ps-id="${esc(ps.id)}">编辑</button>
              <button class="btn btn-xs btn-ghost" data-action="export-ps" data-ps-id="${esc(ps.id)}">导出 JSON</button>
            </div>
            <div class="card-foot-right">
              <button class="btn btn-xs btn-danger-soft" data-action="delete-ps" data-ps-id="${esc(ps.id)}" data-name="${esc(ps.name)}">删除</button>
            </div>
          </div>
        </article>
      `;
    })
    .join("");
}

/* -------------------- 已装 Skill 视图 -------------------- */
function renderSkillItems(rawList) {
  const q = state.search.trim().toLowerCase();
  const list = rawList.filter((s) => matchSearch(s, q));

  const grid = $("#card-grid");
  const empty = $("#empty-state");
  updateBatchBar(list);

  if (!list.length) {
    grid.classList.add("hidden");
    empty.classList.remove("hidden");
    empty.innerHTML = `
      <div class="empty-state-icon">📭</div>
      <h3>这里暂无已安装的 Skill</h3>
      <p>你可以到左侧「我的模组库」一键开关启用到此工具，或使用「播放集方案」一键同步。</p>
    `;
    return;
  }

  empty.classList.add("hidden");
  grid.classList.remove("hidden");

  if (state.layout === "list") {
    grid.innerHTML = list
      .map((s) => {
        const checked = state.selectedPaths.has(s.source);
        const roTag = s.deletable ? "" : `<span class="badge badge-ro">只读</span>`;
        return `
          <div class="list-row ${checked ? "selected" : ""}">
            ${s.deletable
              ? `<input type="checkbox" class="skill-chk" data-path="${esc(s.source)}" ${checked ? "checked" : ""} />`
              : `<span style="width:16px"></span>`}
            <div class="list-main">
              <div class="list-top">
                <span class="card-title">${esc(s.name)}</span>
                <span class="badge badge-tool" style="background:${esc(s.tool_color)}">${esc(s.tool_name)}</span>
                ${roTag}
              </div>
              <div class="list-sub">
                <span>${s.size_kb} KB</span>
                <span>${esc(s.root_desc || "用户技能")}</span>
                <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:420px">${esc(s.description || "无简介")}</span>
              </div>
            </div>
            <div class="list-actions">
              <button class="btn btn-xs btn-outline" data-action="detail" data-md="${esc(s.md_path)}" data-dir="${esc(s.source)}" data-name="${esc(s.name)}" data-desc="${esc(s.description)}">详情</button>
              <button class="btn btn-xs btn-outline" data-action="collect-one" data-dir="${esc(s.source)}" data-name="${esc(s.name)}">入库</button>
              <button class="btn btn-xs btn-ghost" data-action="copy-to" data-dir="${esc(s.source)}" data-name="${esc(s.name)}">复制</button>
              <button class="btn btn-xs btn-ghost" data-action="open-dir" data-dir="${esc(s.source)}">目录</button>
              ${s.deletable ? `<button class="btn btn-xs btn-danger-soft" data-action="delete-skill" data-path="${esc(s.source)}" data-name="${esc(s.name)}">删除</button>` : ""}
            </div>
          </div>
        `;
      })
      .join("");
    return;
  }

  grid.innerHTML = list
    .map((s) => {
      const checked = state.selectedPaths.has(s.source);
      const warn = s.valid ? "" : `<span class="badge badge-warn" title="${esc(s.error)}">⚠ 格式警告</span>`;
      const roTag = s.deletable ? "" : `<span class="badge badge-ro">只读</span>`;
      return `
        <article class="card ${checked ? "selected" : ""}">
          <div class="card-head">
            <div class="card-title-wrap">
              ${s.deletable
                ? `<input type="checkbox" class="skill-chk" data-path="${esc(s.source)}" ${checked ? "checked" : ""} />`
                : ""}
              <div class="card-title" title="${esc(s.name)}">${esc(s.name)}</div>
              ${warn}
            </div>
            <span class="badge badge-tool" style="background:${esc(s.tool_color)}">${esc(s.tool_name)}</span>
          </div>
          <div class="card-meta">
            <span>${s.size_kb} KB</span>
            <span>${esc(s.root_desc || "用户技能")}</span>
            ${roTag}
          </div>
          <div class="card-desc" title="${esc(s.description)}">${esc(s.description || "（无简介）")}</div>
          <div class="card-foot">
            <div class="card-foot-left">
              <button class="btn btn-xs btn-outline" data-action="detail" data-md="${esc(s.md_path)}" data-dir="${esc(s.source)}" data-name="${esc(s.name)}" data-desc="${esc(s.description)}">详情 / 翻译</button>
              <button class="btn btn-xs btn-outline" data-action="collect-one" data-dir="${esc(s.source)}" data-name="${esc(s.name)}">收入模组库</button>
              <button class="btn btn-xs btn-ghost" data-action="copy-to" data-dir="${esc(s.source)}" data-name="${esc(s.name)}">复制</button>
              <button class="btn btn-xs btn-ghost" data-action="open-dir" data-dir="${esc(s.source)}">目录</button>
            </div>
            <div class="card-foot-right">
              ${s.deletable
                ? `<button class="btn btn-xs btn-danger-soft" data-action="delete-skill" data-path="${esc(s.source)}" data-name="${esc(s.name)}">删除</button>`
                : ""}
            </div>
          </div>
        </article>
      `;
    })
    .join("");
}

function updateBatchBar(currentList) {
  const deletable = currentList.filter((s) => s.deletable);
  const count = state.selectedPaths.size;
  $("#selected-count").textContent = count;
  $("#btn-batch-delete").disabled = count === 0;
  $("#btn-batch-collect").disabled = count === 0;
  const allChk = $("#chk-select-all");
  allChk.checked = deletable.length > 0 && deletable.every((s) => state.selectedPaths.has(s.source));
}

/* -------------------- 卡片与列表事件委托 -------------------- */
$("#card-grid").addEventListener("click", async (e) => {
  const chk = e.target.closest(".skill-chk");
  if (chk) {
    const p = chk.dataset.path;
    if (chk.checked) state.selectedPaths.add(p);
    else state.selectedPaths.delete(p);
    const wrap = chk.closest(".card, .list-row");
    if (wrap) wrap.classList.toggle("selected", chk.checked);
    const currentList = state.view === "all"
      ? state.skills
      : state.skills.filter((s) => s.tool_key === state.view);
    updateBatchBar(currentList.filter((s) => matchSearch(s, state.search.trim().toLowerCase())));
    return;
  }

  const btn = e.target.closest("[data-action]");
  if (!btn) return;
  const act = btn.dataset.action;

  if (act === "toggle-mod") {
    btn.disabled = true;
    try {
      const res = await api("/api/mods/toggle", {
        mod_id: btn.dataset.modId,
        tool_key: btn.dataset.toolKey,
      });
      toast(res.enabled ? `已启用到 ${res.tool_name}` : `已从 ${res.tool_name} 停用（移入回收站）`, "success");
      await refreshState(true);
    } catch (err) {
      toast("切换失败：" + err.message, "error");
      btn.disabled = false;
    }
  } else if (act === "edit-cat") {
    const mod = state.mods.find((m) => m.mod_id === btn.dataset.modId);
    if (!mod) return;
    state.editingModId = mod.mod_id;
    $("#cat-modal-name").textContent = `模组：${mod.name}`;
    $("#cat-modal-select").innerHTML = state.categories
      .map((c) => `<option value="${esc(c)}" ${c === mod.category ? "selected" : ""}>${esc(c)}</option>`)
      .join("");
    $("#cat-modal-new").value = "";
    openModal("modal-category");
  } else if (act === "delete-mod") {
    const ok = await askConfirm({
      title: "移出本地模组库",
      message: `确定将模组「${btn.dataset.name}」移出本地模组库吗？\n文件将安全移入系统回收站，不影响各 AI 工具已启用的副本。`,
      confirmText: "移入回收站",
    });
    if (!ok) return;
    try {
      await api("/api/mods/delete", { mod_id: btn.dataset.modId });
      toast(`已将「${btn.dataset.name}」移入回收站`, "success");
      await refreshState(true);
    } catch (err) {
      toast("删除失败：" + err.message, "error");
    }
  } else if (act === "delete-skill") {
    if (!state.fastDelete) {
      const ok = await askConfirm({
        title: "删除 Skill",
        message: `确定删除 Skill「${btn.dataset.name}」吗？\n文件将安全移入系统回收站。`,
        confirmText: "移入回收站",
      });
      if (!ok) return;
    }
    try {
      await api("/api/skills/delete", { paths: [btn.dataset.path] });
      toast(`已删除「${btn.dataset.name}」（已移入回收站）`, "success");
      await refreshState(true);
    } catch (err) {
      toast("删除失败：" + err.message, "error");
    }
  } else if (act === "collect-one") {
    try {
      await api("/api/skills/save_to_library", {
        path: btn.dataset.dir,
        category: "未分类",
        overwrite: true,
      });
      toast(`已将「${btn.dataset.name}」收入我的模组库`, "success");
      await refreshState(true);
    } catch (err) {
      toast("入库失败：" + err.message, "error");
    }
  } else if (act === "copy-to") {
    state.copyingSkillPath = btn.dataset.dir;
    $("#copy-modal-name").textContent = `选择要将「${btn.dataset.name}」复制到的目标 AI 工具：`;
    $("#copy-tools-list").innerHTML = state.writableTools
      .map((t) => `
        <label class="checkbox-inline">
          <input type="checkbox" class="copy-tool-chk" value="${esc(t.key)}" />
          <span class="tool-dot" style="background:${esc(t.color)}"></span>
          <span>${esc(t.name)}</span>
        </label>
      `)
      .join("");
    openModal("modal-copy");
  } else if (act === "open-dir") {
    api("/api/skills/open_folder", { path: btn.dataset.dir }).catch((err) => toast(err.message, "error"));
  } else if (act === "detail") {
    openDetailModal(btn.dataset.md, btn.dataset.dir, btn.dataset.name, btn.dataset.desc);
  } else if (act === "edit-ps") {
    const ps = state.playsets.find((x) => x.id === btn.dataset.psId);
    if (ps) openPlaysetModal(ps);
  } else if (act === "apply-ps") {
    const ps = state.playsets.find((x) => x.id === btn.dataset.psId);
    if (!ps) return;
    state.applyingPlaysetId = ps.id;
    $("#apply-ps-label").textContent = `播放集「${ps.name}」（共 ${(ps.mod_ids || []).length} 个模组）`;
    $("#select-apply-tool").innerHTML = state.writableTools
      .map((t) => `<option value="${esc(t.key)}" ${t.key === ps.default_tool ? "selected" : ""}>${esc(t.name)}</option>`)
      .join("");
    openModal("modal-apply-playset");
  } else if (act === "export-ps") {
    try {
      const res = await api("/api/playsets/export", { id: btn.dataset.psId });
      if (res.saved_path) toast("播放集已导出到：" + res.saved_path, "success");
    } catch (err) {
      toast("导出失败：" + err.message, "error");
    }
  } else if (act === "delete-ps") {
    const ok = await askConfirm({
      title: "删除播放集方案",
      message: `确定删除播放集方案「${btn.dataset.name}」吗？\n仅删除方案配置，不会删除模组库里的文件。`,
      confirmText: "删除方案",
    });
    if (!ok) return;
    try {
      await api("/api/playsets/delete", { id: btn.dataset.psId });
      toast(`已删除播放集「${btn.dataset.name}」`, "success");
      await refreshState(true);
    } catch (err) {
      toast("删除失败：" + err.message, "error");
    }
  }
});

/* -------------------- 播放集编辑弹窗 -------------------- */
function openPlaysetModal(ps, preselectModIds = null, defaultTool = "") {
  state.editingPlaysetId = ps ? ps.id : "";
  $("#playset-modal-title").textContent = ps ? "编辑播放集方案" : "新增播放集方案";
  $("#input-ps-name").value = ps ? ps.name : "";
  $("#input-ps-desc").value = ps ? (ps.description || "") : "";

  const chosenTool = ps ? (ps.default_tool || "") : defaultTool;
  $("#select-ps-tool").innerHTML =
    `<option value="">不限定（应用时再选）</option>` +
    state.writableTools
      .map((t) => `<option value="${esc(t.key)}" ${t.key === chosenTool ? "selected" : ""}>${esc(t.name)}</option>`)
      .join("");

  const checkedSet = new Set(ps ? (ps.mod_ids || []) : (preselectModIds || []));
  if (!state.mods.length) {
    $("#ps-mod-list").innerHTML = `<div style="padding:14px;color:#6b7280;font-size:13px">模组库目前为空，请先下载或收入 Skill 到模组库。</div>`;
  } else {
    $("#ps-mod-list").innerHTML = state.mods
      .map((m) => `
        <label class="discover-item">
          <input type="checkbox" class="ps-mod-chk" value="${esc(m.mod_id)}" ${checkedSet.has(m.mod_id) ? "checked" : ""} />
          <div class="discover-item-info">
            <div class="discover-item-name">${esc(m.name)} <span class="badge badge-cat" style="margin-left:6px">${esc(m.category)}</span></div>
            <div class="discover-item-desc">${esc(m.description || "无简介")}</div>
          </div>
        </label>
      `)
      .join("");
  }
  openModal("modal-playset");
}

/* -------------------- 下载 / 导入弹窗 -------------------- */
function resetDiscoverArea() {
  if (state.discoverSessionId) {
    api("/api/workshop/cleanup", { session_id: state.discoverSessionId }).catch(() => {});
    state.discoverSessionId = "";
  }
  state.discoverSourceUrl = "";
  state.discoverItems = [];
  $("#discover-status").classList.add("hidden");
  $("#discover-section").classList.add("hidden");
  $("#btn-confirm-import").disabled = true;
}

function selectWorkshopTab(tab) {
  $$("#modal-workshop .tab-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tab);
  });
  $("#tab-github").classList.toggle("hidden", tab !== "github");
  $("#tab-zip").classList.toggle("hidden", tab !== "zip");
  $("#tab-local").classList.toggle("hidden", tab !== "local");
  resetDiscoverArea();
}

function openWorkshopModal() {
  resetDiscoverArea();
  $("#input-github-url").value = "";
  $("#input-zip-path").value = "";
  $("#input-local-path").value = "";

  $("#select-import-cat").innerHTML = state.categories
    .map((c) => `<option value="${esc(c)}">${esc(c)}</option>`)
    .join("");
  $("#input-new-cat-inline").value = "";

  $("#import-enable-tools").innerHTML = state.writableTools
    .map((t) => `
      <label class="checkbox-inline">
        <input type="checkbox" class="import-tool-chk" value="${esc(t.key)}" />
        <span>${esc(t.short_name)}</span>
      </label>
    `)
    .join("");

  openModal("modal-workshop");
}

async function runDiscover(mode) {
  let source = "";
  if (mode === "github") source = $("#input-github-url").value.trim();
  else if (mode === "zip") source = $("#input-zip-path").value.trim();
  else source = $("#input-local-path").value.trim();

  if (!source) {
    const tip = mode === "github" ? "请先粘贴 GitHub 链接" : mode === "zip" ? "请先选择 ZIP 压缩包" : "请先选择本地文件夹";
    toast(tip, "error");
    return;
  }

  resetDiscoverArea();
  const st = $("#discover-status");
  st.classList.remove("hidden", "error");
  st.textContent = mode === "github"
    ? "正在克隆 GitHub 仓库并扫描 SKILL.md，请稍候…"
    : mode === "zip"
      ? "正在解压 ZIP 并扫描 SKILL.md…"
      : "正在扫描本地目录…";

  try {
    const res = await api("/api/workshop/discover", { mode, source });
    state.discoverSessionId = res.session_id || "";
    state.discoverSourceUrl = res.source_url || "";
    state.discoverItems = res.skills || [];

    if (!state.discoverItems.length) {
      st.classList.add("error");
      st.textContent = "未在该来源中发现包含 SKILL.md 的目录。";
      return;
    }

    st.classList.add("hidden");
    $("#discover-count").textContent = state.discoverItems.length;
    $("#discover-list").innerHTML = state.discoverItems
      .map((item, idx) => `
        <label class="discover-item">
          <input type="checkbox" class="discover-chk" value="${idx}" checked />
          <div class="discover-item-info">
            <div class="discover-item-name">${esc(item.name)} <span style="font-weight:400;color:#6b7280;font-size:12px">(${item.size_kb} KB)</span></div>
            <div class="discover-item-desc">${esc(item.description || item.error || "无简介")}</div>
          </div>
        </label>
      `)
      .join("");
    $("#chk-discover-all").checked = true;
    $("#discover-section").classList.remove("hidden");
    $("#btn-confirm-import").disabled = false;
  } catch (err) {
    st.classList.add("error");
    st.textContent = "获取失败：" + err.message;
  }
}

/* -------------------- 详情与翻译弹窗 -------------------- */
async function openDetailModal(mdPath, dirPath, name, desc) {
  state.detailTarget = { mdPath, dirPath, name, desc };
  $("#detail-title").textContent = name;
  $("#detail-meta").textContent = mdPath;
  $("#detail-desc-box").textContent = desc || "（无简介）";
  $("#detail-content").textContent = "正在读取 SKILL.md …";
  $("#trans-status").textContent = "";
  $("#btn-trans-orig").classList.add("hidden");
  openModal("modal-detail");

  try {
    const res = await api("/api/skills/detail", { md_path: mdPath });
    state.detailOrigDesc = desc || "";
    state.detailOrigBody = res.body || "（正文为空）";
    $("#detail-content").textContent = state.detailOrigBody;
  } catch (err) {
    $("#detail-content").textContent = "读取失败：" + err.message;
  }
}

async function runTranslate(target) {
  $("#trans-status").textContent = target === "zh" ? "正在翻译为中文…" : "正在翻译为英文…";
  try {
    const full = (state.detailOrigDesc ? `【简介】\n${state.detailOrigDesc}\n\n【正文】\n` : "") + state.detailOrigBody;
    const res = await api("/api/translate/run", { text: full, target });
    $("#detail-content").textContent = res.translated;
    $("#trans-status").textContent = res.backend === "skip" ? "原文已是目标语言" : `已完成（${res.backend_label}）`;
    $("#btn-trans-orig").classList.remove("hidden");
  } catch (err) {
    $("#trans-status").textContent = "翻译失败：" + err.message;
  }
}

/* -------------------- 绑定全局事件与快捷键 -------------------- */
function bindEnter(inputId, fn) {
  $(inputId).addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      fn();
    }
  });
}

function bindEvents() {
  $$("#nav-primary .nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  $$("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => closeModal(btn.dataset.close));
  });

  // 点击弹窗遮罩空白处关闭
  $$(".modal-backdrop").forEach((bd) => {
    bd.addEventListener("click", (e) => {
      if (e.target === bd) closeModal(bd.id);
    });
  });

  // 按 Esc 关闭当前最顶层打开的弹窗
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (!$("#modal-confirm").classList.contains("hidden")) {
      resolveConfirm(false);
      return;
    }
    const openOnes = $$(".modal-backdrop:not(.hidden)");
    if (openOnes.length) {
      closeModal(openOnes[openOnes.length - 1].id);
    }
  });

  // 内嵌确认框按钮
  $("#btn-confirm-ok").addEventListener("click", () => resolveConfirm(true));
  $("#btn-confirm-cancel").addEventListener("click", () => resolveConfirm(false));
  $("#btn-confirm-close").addEventListener("click", () => resolveConfirm(false));

  // 搜索框
  $("#search-input").addEventListener("input", (e) => {
    state.search = e.target.value;
    $("#search-clear").classList.toggle("hidden", !state.search);
    renderMain();
  });
  $("#search-clear").addEventListener("click", () => {
    state.search = "";
    $("#search-input").value = "";
    $("#search-clear").classList.add("hidden");
    renderMain();
  });

  // 排序与视图切换（自动持久化）
  $("#select-sort").addEventListener("change", (e) => {
    state.sortBy = e.target.value;
    savePrefs({ sort_by: state.sortBy });
    renderLibraryItems();
  });
  $$(".view-toggle-btn").forEach((btn) => {
    btn.addEventListener("click", () => setLayout(btn.dataset.layout));
  });

  $("#btn-refresh").addEventListener("click", () => refreshState(false));
  $("#btn-workshop-download").addEventListener("click", openWorkshopModal);

  // 新增 / 移除自定义 AI 工具
  $("#btn-add-tool").addEventListener("click", () => {
    $("#input-tool-name").value = "";
    $("#input-tool-path").value = "";
    openModal("modal-add-tool");
    setTimeout(() => $("#input-tool-name").focus(), 40);
  });
  $$("#tool-color-swatches .swatch").forEach((sw) => {
    sw.addEventListener("click", () => {
      $$("#tool-color-swatches .swatch").forEach((x) => x.classList.remove("active"));
      sw.classList.add("active");
      state.pickedToolColor = sw.dataset.color;
    });
  });
  $("#btn-pick-tool-path").addEventListener("click", async () => {
    try {
      const res = await api("/api/dialog/pick_dir", { title: "选择该 AI 工具的 Skill 存放目录" });
      if (res.path) $("#input-tool-path").value = res.path;
    } catch (err) {
      toast(err.message, "error");
    }
  });
  const submitAddTool = async () => {
    const name = $("#input-tool-name").value.trim();
    const path = $("#input-tool-path").value.trim();
    if (!name || !path) {
      toast("请填写工具名称并选择目录路径", "error");
      return;
    }
    try {
      await api("/api/tools/add", { name, path, color: state.pickedToolColor });
      closeModal("modal-add-tool");
      toast(`已添加 AI 工具「${name}」`, "success");
      await refreshState(true);
    } catch (err) {
      toast("添加失败：" + err.message, "error");
    }
  };
  $("#btn-confirm-add-tool").addEventListener("click", submitAddTool);
  bindEnter("#input-tool-name", submitAddTool);
  bindEnter("#input-tool-path", submitAddTool);

  $("#btn-remove-custom-tool").addEventListener("click", async () => {
    const t = state.tools.find((x) => x.key === state.view);
    if (!t || !t.is_custom) return;
    const ok = await askConfirm({
      title: "移除自定义 AI 工具",
      message: `确定从侧边栏移除「${t.name}」吗？\n仅移除配置，不会删除你磁盘上的文件夹。`,
      confirmText: "移除配置",
    });
    if (!ok) return;
    try {
      await api("/api/tools/remove", { key: t.key });
      toast(`已移除自定义工具「${t.name}」`, "success");
      state.view = "library";
      await refreshState(true);
    } catch (err) {
      toast("移除失败：" + err.message, "error");
    }
  });

  // 播放集相关按钮
  $("#btn-new-playset").addEventListener("click", () => openPlaysetModal(null));
  $("#btn-import-playset").addEventListener("click", async () => {
    try {
      const res = await api("/api/playsets/import_file", {});
      if (res.cancelled) return;
      const missTip = res.missing?.length ? `（${res.missing.length} 个模组尚未在本地库中）` : "";
      toast(`已导入播放集「${res.playset.name}」${missTip}`, "success");
      await refreshState(true);
    } catch (err) {
      toast("导入失败：" + err.message, "error");
    }
  });
  const submitPlayset = async () => {
    const name = $("#input-ps-name").value.trim();
    const description = $("#input-ps-desc").value.trim();
    const default_tool = $("#select-ps-tool").value;
    const mod_ids = $$(".ps-mod-chk:checked").map((c) => c.value);
    if (!name) {
      toast("请输入播放集名称", "error");
      return;
    }
    try {
      await api("/api/playsets/save", {
        id: state.editingPlaysetId,
        name,
        description,
        default_tool,
        mod_ids,
      });
      closeModal("modal-playset");
      toast(`播放集「${name}」已保存`, "success");
      state.view = "playsets";
      await refreshState(true);
    } catch (err) {
      toast("保存失败：" + err.message, "error");
    }
  };
  $("#btn-save-playset").addEventListener("click", submitPlayset);
  bindEnter("#input-ps-name", submitPlayset);

  $("#btn-confirm-apply-ps").addEventListener("click", async () => {
    const tool_key = $("#select-apply-tool").value;
    const mode = document.querySelector('input[name="apply-mode"]:checked')?.value || "sync";
    try {
      const res = await api("/api/playsets/apply", {
        id: state.applyingPlaysetId,
        tool_key,
        mode,
      });
      closeModal("modal-apply-playset");
      const msg = `应用完成：启用 ${res.enabled} 个` +
        (res.removed ? `，停用 ${res.removed} 个` : "") +
        (res.missing?.length ? `，${res.missing.length} 个缺失` : "");
      toast(msg, "success");
      await refreshState(true);
    } catch (err) {
      toast("应用失败：" + err.message, "error");
    }
  });

  // 从当前 AI 工具存为播放集（自动把未入库的先收入模组库）
  $("#btn-save-tool-as-playset").addEventListener("click", async () => {
    const toolKey = state.view;
    try {
      const res = await api("/api/tools/collect_all", { tool_key: toolKey });
      if (!res.mod_ids?.length) {
        toast("当前 AI 工具里暂无可保存的 Skill", "error");
        return;
      }
      if (res.newly_collected > 0) {
        toast(`已自动把 ${res.newly_collected} 个未入库的 Skill 补收入模组库`, "success");
      }
      await refreshState(true);
      openPlaysetModal(null, res.mod_ids, toolKey);
    } catch (err) {
      toast("准备播放集失败：" + err.message, "error");
    }
  });

  // 侧边栏底部按钮
  $("#btn-open-library").addEventListener("click", () => {
    if (state.libraryDir) {
      api("/api/skills/open_folder", { path: state.libraryDir }).catch((e) => toast(e.message, "error"));
    }
  });

  $("#btn-export-md").addEventListener("click", async () => {
    const lines = [
      "# Agent Skill 清单导出",
      "",
      `## 我的模组库 (${state.mods.length})`,
      ...state.mods.map((m) => `- **${m.name}** [${m.category}] (${m.size_kb} KB) — 已启用: ${(m.enabled_tools || []).join(", ") || "未启用"}\n  - ${m.description || "无简介"}`),
      "",
      `## 播放集方案 (${state.playsets.length})`,
      ...state.playsets.map((p) => `- **${p.name}** (${(p.mod_ids || []).length} 个模组): ${(p.mod_ids || []).join(", ")}`),
      "",
      `## 各 AI 工具已安装 Skill (${state.skills.length})`,
      ...state.skills.map((s) => `- **${s.name}** (${s.tool_name}, ${s.size_kb} KB) — ${s.description || "无简介"}`),
    ];
    try {
      const res = await api("/api/dialog/save_md", {
        default_name: "agent_skills_清单.md",
        content: lines.join("\n"),
      });
      if (res.saved_path) toast("已导出清单到：" + res.saved_path, "success");
    } catch (err) {
      toast("导出失败：" + err.message, "error");
    }
  });

  // 批量选择与删除
  $("#chk-select-all").addEventListener("change", (e) => {
    const q = state.search.trim().toLowerCase();
    const list = (state.view === "all" ? state.skills : state.skills.filter((s) => s.tool_key === state.view))
      .filter((s) => s.deletable && matchSearch(s, q));
    if (e.target.checked) list.forEach((s) => state.selectedPaths.add(s.source));
    else list.forEach((s) => state.selectedPaths.delete(s.source));
    renderMain();
  });

  $("#chk-fast-delete").addEventListener("change", (e) => {
    state.fastDelete = e.target.checked;
    savePrefs({ fast_delete: state.fastDelete });
    toast(state.fastDelete ? "已开启极速删除（点击删除直接移入回收站）" : "已关闭极速删除");
  });

  $("#btn-batch-delete").addEventListener("click", async () => {
    const paths = Array.from(state.selectedPaths);
    if (!paths.length) return;
    if (!state.fastDelete) {
      const ok = await askConfirm({
        title: "批量删除 Skill",
        message: `确定将选中的 ${paths.length} 个 Skill 移入系统回收站吗？`,
        confirmText: `移入回收站 (${paths.length})`,
      });
      if (!ok) return;
    }
    try {
      await api("/api/skills/delete", { paths });
      toast(`已将 ${paths.length} 个 Skill 移入回收站`, "success");
      await refreshState(true);
    } catch (err) {
      toast("批量删除失败：" + err.message, "error");
    }
  });

  $("#btn-batch-collect").addEventListener("click", async () => {
    const paths = Array.from(state.selectedPaths);
    if (!paths.length) return;
    let ok = 0;
    for (const p of paths) {
      try {
        await api("/api/skills/save_to_library", { path: p, category: "未分类", overwrite: true });
        ok++;
      } catch (_) {}
    }
    toast(`已将 ${ok} 个 Skill 收入我的模组库`, "success");
    await refreshState(true);
  });

  // 下载弹窗 Tabs（切换时清理残留）
  $$("#modal-workshop .tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => selectWorkshopTab(btn.dataset.tab));
  });

  $("#btn-fetch-github").addEventListener("click", () => runDiscover("github"));
  $("#btn-scan-zip").addEventListener("click", () => runDiscover("zip"));
  $("#btn-scan-local").addEventListener("click", () => runDiscover("local"));
  bindEnter("#input-github-url", () => runDiscover("github"));
  bindEnter("#input-zip-path", () => runDiscover("zip"));
  bindEnter("#input-local-path", () => runDiscover("local"));

  $("#btn-pick-zip").addEventListener("click", async () => {
    try {
      const res = await api("/api/dialog/pick_zip", {});
      if (res.path) {
        $("#input-zip-path").value = res.path;
        runDiscover("zip");
      }
    } catch (err) {
      toast("选择 ZIP 失败：" + err.message, "error");
    }
  });

  $("#btn-pick-local").addEventListener("click", async () => {
    try {
      const res = await api("/api/dialog/pick_dir", { title: "选择包含 SKILL.md 的文件夹" });
      if (res.path) {
        $("#input-local-path").value = res.path;
        runDiscover("local");
      }
    } catch (err) {
      toast("打开文件夹失败：" + err.message, "error");
    }
  });

  $("#chk-discover-all").addEventListener("change", (e) => {
    $$(".discover-chk").forEach((c) => { c.checked = e.target.checked; });
  });

  $("#btn-confirm-import").addEventListener("click", async () => {
    const indices = $$(".discover-chk:checked").map((c) => Number(c.value));
    if (!indices.length) {
      toast("请至少勾选一个 Skill", "error");
      return;
    }
    const dirs = indices.map((i) => state.discoverItems[i].dir);
    const category = $("#input-new-cat-inline").value.trim() || $("#select-import-cat").value || "未分类";
    const enableTools = $$(".import-tool-chk:checked").map((c) => c.value);
    const overwrite = $("#chk-import-overwrite").checked;

    const btn = $("#btn-confirm-import");
    btn.disabled = true;
    btn.textContent = "正在入库…";
    try {
      const res = await api("/api/workshop/import", {
        session_id: state.discoverSessionId,
        source_url: state.discoverSourceUrl,
        dirs,
        category,
        enable_tools: enableTools,
        overwrite,
      });
      state.discoverSessionId = "";
      closeModal("modal-workshop");
      toast(`成功入库 ${res.imported} 个 Skill` + (enableTools.length ? " 并已启用到所选工具" : ""), "success");
      state.view = "library";
      await refreshState(true);
    } catch (err) {
      toast("入库失败：" + err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "存入模组库";
    }
  });

  // 新建分类
  $("#btn-add-category").addEventListener("click", () => {
    $("#input-create-cat").value = "";
    openModal("modal-new-cat");
    setTimeout(() => $("#input-create-cat").focus(), 40);
  });
  const submitNewCat = async () => {
    const name = $("#input-create-cat").value.trim();
    if (!name) return;
    try {
      await api("/api/categories/add", { name });
      closeModal("modal-new-cat");
      toast(`已创建分类「${name}」`, "success");
      await refreshState(true);
    } catch (err) {
      toast("创建失败：" + err.message, "error");
    }
  };
  $("#btn-confirm-new-cat").addEventListener("click", submitNewCat);
  bindEnter("#input-create-cat", submitNewCat);

  // 保存分类修改
  const submitEditCat = async () => {
    const cat = $("#cat-modal-new").value.trim() || $("#cat-modal-select").value;
    try {
      await api("/api/mods/category", { mod_id: state.editingModId, category: cat });
      closeModal("modal-category");
      toast(`已归类到「${cat}」`, "success");
      await refreshState(true);
    } catch (err) {
      toast("修改失败：" + err.message, "error");
    }
  };
  $("#btn-save-category").addEventListener("click", submitEditCat);
  bindEnter("#cat-modal-new", submitEditCat);

  // 复制到其他工具
  $("#btn-confirm-copy").addEventListener("click", async () => {
    const toolKeys = $$(".copy-tool-chk:checked").map((c) => c.value);
    if (!toolKeys.length) {
      toast("请至少勾选一个目标工具", "error");
      return;
    }
    try {
      const res = await api("/api/skills/copy_to_tools", {
        path: state.copyingSkillPath,
        tool_keys: toolKeys,
        overwrite: $("#chk-copy-overwrite").checked,
      });
      closeModal("modal-copy");
      toast(`已复制到 ${res.copied} 个工具`, "success");
      await refreshState(true);
    } catch (err) {
      toast("复制失败：" + err.message, "error");
    }
  });

  // 详情翻译按钮
  $("#btn-trans-zh").addEventListener("click", () => runTranslate("zh"));
  $("#btn-trans-en").addEventListener("click", () => runTranslate("en"));
  $("#btn-trans-orig").addEventListener("click", () => {
    $("#detail-content").textContent = state.detailOrigBody;
    $("#trans-status").textContent = "已切回原文";
    $("#btn-trans-orig").classList.add("hidden");
  });
  $("#btn-detail-open-dir").addEventListener("click", () => {
    if (state.detailTarget?.dirPath) {
      api("/api/skills/open_folder", { path: state.detailTarget.dirPath }).catch(() => {});
    }
  });

  // 翻译设置弹窗
  $("#btn-translate-cfg").addEventListener("click", async () => {
    try {
      const cfg = await api("/api/translate/config");
      $("#cfg-backend").value = cfg.backend || "auto";
      $("#cfg-ollama-url").value = cfg.ollama_url || "";
      $("#cfg-ollama-model").value = cfg.ollama_model || "";
      $("#cfg-api-url").value = cfg.api_url || "";
      $("#cfg-api-model").value = cfg.api_model || "";
      $("#cfg-api-key").value = cfg.api_key || "";
      $("#cfg-test-result").classList.add("hidden");
      openModal("modal-translate");
    } catch (err) {
      toast("读取翻译配置失败：" + err.message, "error");
    }
  });

  const collectTransCfg = () => ({
    backend: $("#cfg-backend").value,
    ollama_url: $("#cfg-ollama-url").value.trim(),
    ollama_model: $("#cfg-ollama-model").value.trim(),
    api_url: $("#cfg-api-url").value.trim(),
    api_model: $("#cfg-api-model").value.trim(),
    api_key: $("#cfg-api-key").value.trim(),
  });

  $("#btn-test-translate").addEventListener("click", async () => {
    const box = $("#cfg-test-result");
    box.classList.remove("hidden");
    box.textContent = "正在测试翻译通道连接…";
    try {
      const res = await api("/api/translate/test", collectTransCfg());
      box.textContent = res.message;
    } catch (err) {
      box.textContent = "测试失败：" + err.message;
    }
  });

  $("#btn-save-translate").addEventListener("click", async () => {
    try {
      await api("/api/translate/config", collectTransCfg());
      closeModal("modal-translate");
      toast("翻译设置已保存", "success");
    } catch (err) {
      toast("保存失败：" + err.message, "error");
    }
  });
}

bindEvents();
refreshState(false);
