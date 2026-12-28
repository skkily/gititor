import { DiffViewController } from "/diff_view.js";

const state = {
  repoInfo: null,
  tree: [],
  currentPath: "",
  loadedContent: "",
  editorBaseline: "",
  currentSha256: "",
  isDirty: false,
  isSaving: false,
  hasPrevDisk: false,
  commits: [],
  viewMode: "visual-diff", // "visual-diff" | "code-diff" | "edit"
  visualLayout: localStorage.getItem("md_git_visual_layout") || "inline", // "inline" | "split"
  baseRef: "HEAD",
  targetRef: "WORKING",
  onlyChanges: false,
  codeFormat: "side-by-side",
  theme: localStorage.getItem("md_git_theme") || "light",
  vditor: null,
  vditorReady: false,
  vditorInitPromise: null,
  vditorSyncedKey: "",
  collapsedDirs: new Set(),
  diffCtrl: null,
  evtSource: null,
  suppressDirtyEvent: false,
};

const el = {};

function cacheElements() {
  const ids = [
    "btn-toggle-sidebar",
    "sidebar",
    "repo-branch",
    "repo-dirty-badge",
    "current-file-path",
    "save-status",
    "mode-edit",
    "mode-visual-diff",
    "mode-code-diff",
    "btn-save",
    "btn-commit",
    "btn-theme",
    "theme-icon-sun",
    "theme-icon-moon",
    "update-banner",
    "update-banner-text",
    "update-banner-actions",
    "tab-files",
    "tab-git",
    "panel-files",
    "panel-git",
    "file-search",
    "btn-new-file",
    "file-tree",
    "non-git-notice",
    "btn-init-git",
    "preset-prev-disk",
    "preset-working",
    "preset-latest-commit",
    "select-base-ref",
    "select-target-ref",
    "btn-run-compare",
    "btn-refresh-log",
    "commit-list",
    "empty-state",
    "editor-pane",
    "diff-pane",
    "visual-layout-toggle",
    "btn-visual-split",
    "btn-visual-inline",
    "wrap-only-changes",
    "chk-only-changes",
    "code-format-toggle",
    "btn-code-sbs",
    "btn-code-line",
    "modal-commit",
    "commit-message",
    "commit-error",
    "btn-confirm-commit",
    "modal-new-file",
    "new-file-path",
    "new-file-error",
    "btn-confirm-new-file",
    "toast-container",
  ];
  for (const id of ids) {
    el[id] = document.getElementById(id);
  }
}

function toast(message, isError = false) {
  const node = document.createElement("div");
  node.className = `toast${isError ? " toast-error" : ""}`;
  node.textContent = message;
  el["toast-container"].appendChild(node);
  requestAnimationFrame(() => node.classList.add("show"));
  setTimeout(() => {
    node.classList.remove("show");
    setTimeout(() => node.remove(), 220);
  }, 3000);
}

async function apiFetch(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (!res.ok) {
    const err = new Error((data && data.error) || `请求失败 (${res.status})`);
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

function applyTheme(theme) {
  state.theme = theme === "dark" ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", state.theme);
  localStorage.setItem("md_git_theme", state.theme);

  const isDark = state.theme === "dark";
  el["theme-icon-sun"].classList.toggle("hidden", isDark);
  el["theme-icon-moon"].classList.toggle("hidden", !isDark);

  if (state.vditor && state.vditorReady) {
    state.vditor.setTheme(
      isDark ? "dark" : "classic",
      isDark ? "dark" : "light",
      isDark ? "github-dark" : "github",
      "/vendor/vditor/dist/css/content-theme"
    );
  }
  if (state.viewMode !== "edit" && state.diffCtrl.lastDiffData) {
    state.diffCtrl.renderDiff(state.diffCtrl.lastDiffData, {
      mode: state.viewMode === "code-diff" ? "code" : "visual",
      visualLayout: state.visualLayout,
      onlyChanges: state.onlyChanges,
      codeFormat: state.codeFormat,
      theme: state.theme,
    });
  }
}

function ensureVditorReady() {
  if (state.vditorReady) return Promise.resolve();
  if (!state.vditorInitPromise) {
    state.vditorInitPromise = initVditor();
  }
  return state.vditorInitPromise;
}

function syncVisualLayoutUI() {
  const isSplit = state.visualLayout === "split";
  el["btn-visual-split"].classList.toggle("active", isSplit);
  el["btn-visual-inline"].classList.toggle("active", !isSplit);
}

function initVditor() {
  const isDark = state.theme === "dark";
  return new Promise((resolve) => {
    state.vditor = new window.Vditor("vditor-mount", {
      cdn: "/vendor/vditor",
      height: "100%",
      mode: "ir",
      lang: "zh_CN",
      theme: isDark ? "dark" : "classic",
      cache: {
        enable: false,
      },
      outline: {
        enable: true,
        position: "right",
      },
      preview: {
        theme: {
          current: isDark ? "dark" : "light",
          path: "/vendor/vditor/dist/css/content-theme",
        },
        hljs: {
          enable: true,
          lineNumber: true,
          style: isDark ? "github-dark" : "github",
        },
        math: {
          engine: "KaTeX",
        },
        markdown: {
          toc: true,
          mark: true,
          footnotes: true,
          autoSpace: true,
        },
      },
      toolbar: [
        "emoji",
        "headings",
        "bold",
        "italic",
        "strike",
        "link",
        "|",
        "list",
        "ordered-list",
        "check",
        "quote",
        "code",
        "inline-code",
        "table",
        "|",
        "undo",
        "redo",
        "|",
        "edit-mode",
        "outline",
        "preview",
        "fullscreen",
      ],
      input: (value) => {
        if (state.suppressDirtyEvent) return;
        const dirty = value !== state.editorBaseline;
        setDirty(dirty);
      },
      after: () => {
        state.vditorReady = true;
        resolve();
      },
    });
  });
}

function setSaveStatus(label, cls) {
  el["save-status"].textContent = label;
  el["save-status"].className = `status-pill ${cls}`;
}

function setDirty(dirty) {
  state.isDirty = dirty;
  el["btn-save"].disabled = !state.currentPath || (!dirty && !state.isSaving);
  if (dirty) {
    setSaveStatus("未保存 *", "status-dirty");
  } else if (state.currentPath) {
    setSaveStatus("已保存", "status-saved");
  } else {
    setSaveStatus("就绪", "status-idle");
  }
}

function showBanner(text, actions, isWarn = false) {
  el["update-banner-text"].textContent = text;
  el["update-banner-actions"].innerHTML = "";
  for (const act of actions) {
    const btn = document.createElement("button");
    btn.className = `btn btn-sm ${act.primary ? "btn-primary" : "btn-secondary"}`;
    btn.textContent = act.label;
    btn.addEventListener("click", act.onClick);
    el["update-banner-actions"].appendChild(btn);
  }
  el["update-banner"].classList.toggle("banner-warn", isWarn);
  el["update-banner"].classList.remove("hidden");
}

function hideBanner() {
  el["update-banner"].classList.add("hidden");
}

function updateRepoUI() {
  const info = state.repoInfo;
  if (!info) return;
  if (!info.isGitRepo) {
    el["repo-branch"].textContent = "非 Git 目录";
    el["repo-dirty-badge"].classList.add("hidden");
    el["non-git-notice"].classList.remove("hidden");
    el["btn-commit"].disabled = true;
  } else {
    el["repo-branch"].textContent = `⎇ ${info.branch || "HEAD"}`;
    el["non-git-notice"].classList.add("hidden");
    el["btn-commit"].disabled = false;
    if (info.dirtyCount > 0) {
      el["repo-dirty-badge"].textContent = String(info.dirtyCount);
      el["repo-dirty-badge"].classList.remove("hidden");
    } else {
      el["repo-dirty-badge"].classList.add("hidden");
    }
  }
}

async function refreshRepoInfo() {
  state.repoInfo = await apiFetch("/api/info");
  updateRepoUI();
}

function flattenFiles(items, out = []) {
  for (const item of items) {
    if (item.type === "file") out.push(item);
    else if (item.children) flattenFiles(item.children, out);
  }
  return out;
}

function renderTree() {
  const filter = el["file-search"].value.trim().toLowerCase();
  el["file-tree"].innerHTML = "";

  const matchesFilter = (item) => {
    if (!filter) return true;
    if (item.type === "file") return item.path.toLowerCase().includes(filter);
    return (item.children || []).some(matchesFilter);
  };

  const renderNodes = (nodes, container) => {
    for (const node of nodes) {
      if (!matchesFilter(node)) continue;
      if (node.type === "dir") {
        const isCollapsed = !filter && state.collapsedDirs.has(node.path);
        const row = document.createElement("div");
        row.className = "tree-dir-row";
        row.innerHTML = `<span class="tree-label"><span class="tree-caret">${isCollapsed ? "▸" : "▾"}</span><span>📁 ${escapeHtml(node.name)}</span></span>`;
        row.addEventListener("click", () => {
          if (state.collapsedDirs.has(node.path)) state.collapsedDirs.delete(node.path);
          else state.collapsedDirs.add(node.path);
          renderTree();
        });
        container.appendChild(row);
        if (!isCollapsed) {
          const childrenBox = document.createElement("div");
          childrenBox.className = "tree-children";
          renderNodes(node.children || [], childrenBox);
          container.appendChild(childrenBox);
        }
      } else {
        const row = document.createElement("div");
        row.className = `tree-file-row${node.path === state.currentPath ? " active" : ""}`;
        const label = document.createElement("span");
        label.className = "tree-label";
        label.textContent = `📄 ${node.name}`;
        row.appendChild(label);
        if (node.gitStatus) {
          const badge = document.createElement("span");
          badge.className = `git-badge git-${node.gitStatus}`;
          badge.textContent = node.gitStatus;
          row.appendChild(badge);
        }
        row.title = node.path;
        row.addEventListener("click", () => openFile(node.path));
        container.appendChild(row);
      }
    }
  };

  renderNodes(state.tree, el["file-tree"]);
  if (!el["file-tree"].hasChildNodes()) {
    el["file-tree"].innerHTML = `<div style="padding:14px;color:var(--text-subtle);font-size:12px;text-align:center">没有匹配的 .md 文档</div>`;
  }
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[ch]);
}

async function refreshTree() {
  const data = await apiFetch("/api/tree");
  state.tree = data.items || [];
  renderTree();
}

function getActiveVditorScrollEl() {
  if (!state.vditorReady) return null;
  const mode = state.vditor.getCurrentMode();
  if (mode === "ir") return document.querySelector("#vditor-mount .vditor-ir pre.vditor-reset");
  if (mode === "wysiwyg") return document.querySelector("#vditor-mount .vditor-wysiwyg pre.vditor-reset");
  return document.querySelector("#vditor-mount .vditor-sv");
}

function setEditorContent(markdown, preserveScroll = false) {
  const scrollEl = preserveScroll ? getActiveVditorScrollEl() : null;
  const prevScrollTop = scrollEl ? scrollEl.scrollTop : 0;

  state.suppressDirtyEvent = true;
  state.vditor.setValue(markdown, !preserveScroll);
  state.editorBaseline = state.vditor.getValue();
  state.suppressDirtyEvent = false;

  if (preserveScroll) {
    requestAnimationFrame(() => {
      const nextEl = getActiveVditorScrollEl();
      if (nextEl) nextEl.scrollTop = prevScrollTop;
    });
  }
}

async function openFile(relPath, options = {}) {
  if (!relPath) return;
  if (state.isDirty && relPath !== state.currentPath && !options.skipConfirm) {
    const ok = window.confirm(`当前文档 ${state.currentPath} 有未保存修改，确定切换吗？`);
    if (!ok) return;
  }

  const data = await apiFetch(`/api/file?path=${encodeURIComponent(relPath)}&ref=WORKING`);
  state.currentPath = data.path;
  state.loadedContent = data.content || "";
  state.currentSha256 = data.sha256 || "";
  state.hasPrevDisk = Boolean(data.hasPrevDisk);

  el["current-file-path"].textContent = data.path;
  el["empty-state"].classList.add("hidden");
  hideBanner();

  if (state.vditorReady) {
    setEditorContent(state.loadedContent, false);
    state.vditorSyncedKey = `${state.currentPath}:${state.currentSha256}`;
  } else {
    state.vditorSyncedKey = "";
  }
  setDirty(false);
  renderTree();
  await refreshFileLog(true);
  await setViewMode(state.viewMode);

  if (state.viewMode !== "edit") {
    await runDiff(state.baseRef, state.targetRef);
  }
}

async function saveCurrentFile(force = false) {
  if (!state.currentPath || !state.vditorReady) return;
  const content = state.vditor.getValue();
  state.isSaving = true;
  setSaveStatus("保存中…", "status-idle");
  el["btn-save"].disabled = true;

  try {
    const res = await apiFetch("/api/file", {
      method: "PUT",
      body: JSON.stringify({
        path: state.currentPath,
        content,
        baseSha256: state.currentSha256,
        force,
      }),
    });
    state.loadedContent = res.content != null ? res.content : content;
    state.editorBaseline = content;
    state.currentSha256 = res.sha256;
    state.vditorSyncedKey = `${state.currentPath}:${state.currentSha256}`;
    setDirty(false);
    hideBanner();
    toast("已保存到磁盘");
    await Promise.all([refreshRepoInfo(), refreshTree(), refreshFileLog()]);
    if (
      state.viewMode !== "edit" &&
      (state.baseRef === "WORKING" || state.targetRef === "WORKING")
    ) {
      await runDiff(state.baseRef, state.targetRef);
    }
  } catch (err) {
    if (err.status === 409 && err.data && err.data.conflict) {
      setSaveStatus("存在冲突", "status-conflict");
      showBanner(
        "保存冲突：文件在外部已被修改（例如 AI 刚写入了新内容）。",
        [
          {
            label: "查看外部改动",
            primary: true,
            onClick: () => openDiffPreset("HEAD", "WORKING", "visual-diff"),
          },
          {
            label: "放弃本地并加载最新",
            onClick: () => {
              state.loadedContent = err.data.latestContent;
              state.currentSha256 = err.data.latestSha256;
              if (state.vditorReady) {
                setEditorContent(state.loadedContent, true);
                state.vditorSyncedKey = `${state.currentPath}:${state.currentSha256}`;
              } else {
                state.vditorSyncedKey = "";
              }
              setDirty(false);
              hideBanner();
              toast("已加载磁盘最新版本");
            },
          },
          {
            label: "强制覆盖磁盘",
            onClick: () => saveCurrentFile(true),
          },
        ],
        true
      );
    } else {
      setSaveStatus("保存失败", "status-conflict");
      toast(err.message, true);
    }
  } finally {
    state.isSaving = false;
    el["btn-save"].disabled = !state.currentPath || !state.isDirty;
  }
}

function formatShortDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function populateRefSelectors(commits, hasPrevDisk, hasWorkingChanges, resetDefault = false) {
  const prevBase = state.baseRef;
  const prevTarget = state.targetRef;

  const opts = [];
  if (hasPrevDisk) {
    opts.push({ value: "PREV_DISK", label: "PREV_DISK · 上次磁盘版本" });
  }
  opts.push({ value: "WORKING", label: "WORKING · 当前工作区" });

  const realCommits = commits.filter((c) => !c.isVirtual);
  if (realCommits.length >= 1) {
    opts.push({ value: "HEAD", label: `HEAD (${realCommits[0].shortRef})` });
  }
  if (realCommits.length >= 2) {
    opts.push({ value: "HEAD~1", label: `HEAD~1 (${realCommits[1].shortRef})` });
  }
  for (const c of realCommits) {
    opts.push({ value: c.ref, label: `${c.shortRef} · ${c.message.slice(0, 26)}` });
  }
  opts.push({ value: "EMPTY", label: "EMPTY · 空文档" });

  const build = (selectEl, selected) => {
    selectEl.innerHTML = "";
    for (const o of opts) {
      const opt = document.createElement("option");
      opt.value = o.value;
      opt.textContent = o.label;
      selectEl.appendChild(opt);
    }
    if (opts.some((o) => o.value === selected)) {
      selectEl.value = selected;
    }
  };

  let defaultBase = prevBase;
  let defaultTarget = prevTarget;

  if (resetDefault) {
    defaultBase = realCommits.length >= 1 ? "HEAD" : "EMPTY";
    defaultTarget = "WORKING";
  } else {
    if (!opts.some((o) => o.value === defaultBase)) {
      defaultBase = realCommits.length >= 1 ? "HEAD" : "EMPTY";
    }
    if (!opts.some((o) => o.value === defaultTarget)) {
      defaultTarget = "WORKING";
    }
  }

  state.baseRef = defaultBase;
  state.targetRef = defaultTarget;
  build(el["select-base-ref"], defaultBase);
  build(el["select-target-ref"], defaultTarget);
}

function renderCommitList(commits, hasPrevDisk, hasWorkingChanges) {
  const realCommits = commits.filter((c) => !c.isVirtual);
  el["preset-prev-disk"].disabled = !hasPrevDisk;
  el["preset-working"].disabled = realCommits.length < 1;
  el["preset-latest-commit"].disabled = realCommits.length < 2;

  el["commit-list"].innerHTML = "";
  if (commits.length === 0) {
    el["commit-list"].innerHTML = `<div style="padding:14px;color:var(--text-subtle);font-size:12px;text-align:center">暂无提交记录</div>`;
    return;
  }

  commits.forEach((c, idx) => {
    const item = document.createElement("div");
    const isActive = state.targetRef === c.ref && state.viewMode !== "edit";
    item.className = `commit-item${c.isVirtual ? " virtual" : ""}${isActive ? " active" : ""}`;

    const msg = document.createElement("div");
    msg.className = "commit-msg";
    msg.textContent = c.message;

    const meta = document.createElement("div");
    meta.className = "commit-meta";
    meta.innerHTML = `<span>${escapeHtml(c.shortRef)} · ${escapeHtml(formatShortDate(c.date))}</span><span><span class="stat-add">+${c.added}</span> <span class="stat-del">-${c.removed}</span></span>`;

    item.appendChild(msg);
    item.appendChild(meta);
    item.addEventListener("click", () => {
      if (c.isVirtual) {
        const base = realCommits.length >= 1 ? "HEAD" : "EMPTY";
        openDiffPreset(base, "WORKING", state.viewMode === "code-diff" ? "code-diff" : "visual-diff");
      } else {
        const nextOlder = commits.slice(idx + 1).find((x) => !x.isVirtual);
        const base = nextOlder ? nextOlder.ref : "EMPTY";
        openDiffPreset(base, c.ref, state.viewMode === "code-diff" ? "code-diff" : "visual-diff");
      }
    });
    el["commit-list"].appendChild(item);
  });
}

async function refreshFileLog(resetDefault = false) {
  if (!state.currentPath) {
    state.commits = [];
    el["commit-list"].innerHTML = "";
    return;
  }
  const data = await apiFetch(`/api/git/log?path=${encodeURIComponent(state.currentPath)}&limit=50`);
  state.commits = data.commits || [];
  state.hasPrevDisk = Boolean(data.hasPrevDisk);
  const hasWorkingChanges = Boolean(data.hasWorkingChanges);
  populateRefSelectors(state.commits, state.hasPrevDisk, hasWorkingChanges, resetDefault);
  renderCommitList(state.commits, state.hasPrevDisk, hasWorkingChanges);
}

async function setViewMode(mode) {
  state.viewMode = mode;
  el["mode-edit"].classList.toggle("active", mode === "edit");
  el["mode-visual-diff"].classList.toggle("active", mode === "visual-diff");
  el["mode-code-diff"].classList.toggle("active", mode === "code-diff");

  el["mode-edit"].setAttribute("aria-selected", String(mode === "edit"));
  el["mode-visual-diff"].setAttribute("aria-selected", String(mode === "visual-diff"));
  el["mode-code-diff"].setAttribute("aria-selected", String(mode === "code-diff"));

  if (!state.currentPath) {
    el["editor-pane"].classList.add("hidden");
    el["diff-pane"].classList.add("hidden");
    el["empty-state"].classList.remove("hidden");
    return;
  }

  el["empty-state"].classList.add("hidden");
  const isEdit = mode === "edit";
  el["editor-pane"].classList.toggle("hidden", !isEdit);
  el["diff-pane"].classList.toggle("hidden", isEdit);
  el["visual-layout-toggle"].classList.toggle("hidden", mode !== "visual-diff");
  el["wrap-only-changes"].classList.toggle("hidden", mode !== "visual-diff");
  el["code-format-toggle"].classList.toggle("hidden", mode !== "code-diff");

  if (isEdit) {
    await ensureVditorReady();
    const syncKey = `${state.currentPath}:${state.currentSha256}`;
    if (!state.isDirty && state.vditorSyncedKey !== syncKey) {
      setEditorContent(state.loadedContent, false);
      state.vditorSyncedKey = syncKey;
    }
  } else if (state.diffCtrl) {
    state.diffCtrl.scheduleOverviewRefresh();
  }
}

async function runDiff(baseRef, targetRef) {
  if (!state.currentPath) return;
  state.baseRef = baseRef;
  state.targetRef = targetRef;
  el["select-base-ref"].value = baseRef;
  el["select-target-ref"].value = targetRef;

  const data = await apiFetch(
    `/api/git/diff?path=${encodeURIComponent(state.currentPath)}&base=${encodeURIComponent(baseRef)}&target=${encodeURIComponent(targetRef)}`
  );
  await state.diffCtrl.renderDiff(data, {
    mode: state.viewMode === "code-diff" ? "code" : "visual",
    visualLayout: state.visualLayout,
    onlyChanges: state.onlyChanges,
    codeFormat: state.codeFormat,
    theme: state.theme,
  });
  renderCommitList(
    state.commits,
    state.hasPrevDisk,
    state.commits.some((c) => c.ref === "WORKING")
  );
}

async function openDiffPreset(baseRef, targetRef, targetMode = "visual-diff") {
  await setViewMode(targetMode);
  await runDiff(baseRef, targetRef);
}

function switchSidebarTab(tabName) {
  const isFiles = tabName === "files";
  el["tab-files"].classList.toggle("active", isFiles);
  el["tab-git"].classList.toggle("active", !isFiles);
  el["panel-files"].classList.toggle("hidden", !isFiles);
  el["panel-git"].classList.toggle("hidden", isFiles);
}

function openModal(id) {
  document.getElementById(id).classList.remove("hidden");
}

function closeModal(id) {
  document.getElementById(id).classList.add("hidden");
}

function connectSSE() {
  if (state.evtSource) {
    state.evtSource.close();
  }
  const es = new EventSource("/api/events");
  state.evtSource = es;

  es.addEventListener("tree_changed", async () => {
    await Promise.all([refreshTree(), refreshRepoInfo()]);
  });

  es.addEventListener("git_changed", async (evt) => {
    try {
      const payload = JSON.parse(evt.data);
      if (state.repoInfo) {
        state.repoInfo = { ...state.repoInfo, ...payload };
        updateRepoUI();
      } else {
        await refreshRepoInfo();
      }
      await refreshTree();
      if (state.currentPath) {
        await refreshFileLog();
      }
    } catch {
      await refreshRepoInfo();
    }
  });

  es.addEventListener("file_changed", async (evt) => {
    let payload = null;
    try {
      payload = JSON.parse(evt.data);
    } catch {
      return;
    }
    await refreshTree();
    if (payload.path !== state.currentPath) {
      return;
    }

    const diffSummary = `(+${payload.addedLines || 0} / -${payload.removedLines || 0} 行)`;
    await refreshFileLog();

    if (!state.isDirty) {
      const latest = await apiFetch(`/api/file?path=${encodeURIComponent(state.currentPath)}&ref=WORKING`);
      state.loadedContent = latest.content;
      state.currentSha256 = latest.sha256;
      state.hasPrevDisk = Boolean(payload.hasPrevDisk || latest.hasPrevDisk);
      if (state.vditorReady) {
        setEditorContent(state.loadedContent, true);
        state.vditorSyncedKey = `${state.currentPath}:${state.currentSha256}`;
      } else {
        state.vditorSyncedKey = "";
      }
      setDirty(false);

      const actions = [];
      if (state.hasPrevDisk) {
        actions.push({
          label: "对比本次改动",
          primary: true,
          onClick: () => openDiffPreset("PREV_DISK", "WORKING", "visual-diff"),
        });
      }
      if (state.repoInfo && state.repoInfo.hasHead) {
        actions.push({
          label: "对比 HEAD",
          primary: !state.hasPrevDisk,
          onClick: () => openDiffPreset("HEAD", "WORKING", "visual-diff"),
        });
      }
      actions.push({ label: "关闭", onClick: hideBanner });
      showBanner(`检测到外部更新 ${diffSummary}，已自动刷新内容。`, actions, false);
    } else {
      setSaveStatus("外部已更新", "status-conflict");
      showBanner(
        `检测到外部更新 ${diffSummary}，但你当前有未保存修改，未自动覆盖。`,
        [
          {
            label: "查看外部改动",
            primary: true,
            onClick: () =>
              openDiffPreset(
                state.hasPrevDisk ? "PREV_DISK" : "HEAD",
                "WORKING",
                "visual-diff"
              ),
          },
          {
            label: "放弃本地并加载最新",
            onClick: async () => {
              const latest = await apiFetch(`/api/file?path=${encodeURIComponent(state.currentPath)}&ref=WORKING`);
              state.loadedContent = latest.content;
              state.currentSha256 = latest.sha256;
              if (state.vditorReady) {
                setEditorContent(state.loadedContent, true);
                state.vditorSyncedKey = `${state.currentPath}:${state.currentSha256}`;
              } else {
                state.vditorSyncedKey = "";
              }
              setDirty(false);
              hideBanner();
              toast("已加载外部最新版本");
            },
          },
          { label: "保留本地", onClick: hideBanner },
        ],
        true
      );
    }

    if (
      state.viewMode !== "edit" &&
      (state.targetRef === "WORKING" || state.baseRef === "WORKING")
    ) {
      await runDiff(state.baseRef, state.targetRef);
    }
  });
}

function bindEvents() {
  el["btn-toggle-sidebar"].addEventListener("click", () => {
    el["sidebar"].classList.toggle("collapsed");
  });

  el["tab-files"].addEventListener("click", () => switchSidebarTab("files"));
  el["tab-git"].addEventListener("click", () => switchSidebarTab("git"));
  el["file-search"].addEventListener("input", renderTree);

  el["btn-theme"].addEventListener("click", () => {
    applyTheme(state.theme === "dark" ? "light" : "dark");
  });

  el["btn-save"].addEventListener("click", () => saveCurrentFile(false));

  el["mode-edit"].addEventListener("click", async () => {
    await setViewMode("edit");
  });
  el["mode-visual-diff"].addEventListener("click", async () => {
    await setViewMode("visual-diff");
    await runDiff(state.baseRef, state.targetRef);
  });
  el["mode-code-diff"].addEventListener("click", async () => {
    await setViewMode("code-diff");
    await runDiff(state.baseRef, state.targetRef);
  });

  el["btn-visual-split"].addEventListener("click", () => {
    state.visualLayout = "split";
    localStorage.setItem("md_git_visual_layout", "split");
    syncVisualLayoutUI();
    if (state.viewMode === "visual-diff" && state.diffCtrl.lastDiffData) {
      state.diffCtrl.renderDiff(state.diffCtrl.lastDiffData, {
        mode: "visual",
        visualLayout: state.visualLayout,
        onlyChanges: state.onlyChanges,
        codeFormat: state.codeFormat,
        theme: state.theme,
      });
    }
  });

  el["btn-visual-inline"].addEventListener("click", () => {
    state.visualLayout = "inline";
    localStorage.setItem("md_git_visual_layout", "inline");
    syncVisualLayoutUI();
    if (state.viewMode === "visual-diff" && state.diffCtrl.lastDiffData) {
      state.diffCtrl.renderDiff(state.diffCtrl.lastDiffData, {
        mode: "visual",
        visualLayout: state.visualLayout,
        onlyChanges: state.onlyChanges,
        codeFormat: state.codeFormat,
        theme: state.theme,
      });
    }
  });

  el["chk-only-changes"].addEventListener("change", () => {
    state.onlyChanges = el["chk-only-changes"].checked;
    if (state.viewMode === "visual-diff" && state.diffCtrl.lastDiffData) {
      state.diffCtrl.renderDiff(state.diffCtrl.lastDiffData, {
        mode: "visual",
        visualLayout: state.visualLayout,
        onlyChanges: state.onlyChanges,
        codeFormat: state.codeFormat,
        theme: state.theme,
      });
    }
  });

  el["btn-code-sbs"].addEventListener("click", () => {
    state.codeFormat = "side-by-side";
    el["btn-code-sbs"].classList.add("active");
    el["btn-code-line"].classList.remove("active");
    if (state.viewMode === "code-diff" && state.diffCtrl.lastDiffData) {
      state.diffCtrl.renderDiff(state.diffCtrl.lastDiffData, {
        mode: "code",
        codeFormat: state.codeFormat,
        theme: state.theme,
      });
    }
  });

  el["btn-code-line"].addEventListener("click", () => {
    state.codeFormat = "line-by-line";
    el["btn-code-line"].classList.add("active");
    el["btn-code-sbs"].classList.remove("active");
    if (state.viewMode === "code-diff" && state.diffCtrl.lastDiffData) {
      state.diffCtrl.renderDiff(state.diffCtrl.lastDiffData, {
        mode: "code",
        codeFormat: state.codeFormat,
        theme: state.theme,
      });
    }
  });

  el["preset-prev-disk"].addEventListener("click", () =>
    openDiffPreset("PREV_DISK", "WORKING", state.viewMode === "code-diff" ? "code-diff" : "visual-diff")
  );
  el["preset-working"].addEventListener("click", () =>
    openDiffPreset("HEAD", "WORKING", state.viewMode === "code-diff" ? "code-diff" : "visual-diff")
  );
  el["preset-latest-commit"].addEventListener("click", () =>
    openDiffPreset("HEAD~1", "HEAD", state.viewMode === "code-diff" ? "code-diff" : "visual-diff")
  );

  el["btn-run-compare"].addEventListener("click", () => {
    const base = el["select-base-ref"].value;
    const target = el["select-target-ref"].value;
    if (!base || !target) return;
    openDiffPreset(base, target, state.viewMode === "code-diff" ? "code-diff" : "visual-diff");
  });

  el["btn-refresh-log"].addEventListener("click", refreshFileLog);

  el["btn-init-git"].addEventListener("click", async () => {
    try {
      state.repoInfo = await apiFetch("/api/git/init", { method: "POST" });
      updateRepoUI();
      await Promise.all([refreshTree(), refreshFileLog()]);
      toast("已初始化 Git 仓库");
    } catch (err) {
      toast(err.message, true);
    }
  });

  // Modals
  document.querySelectorAll(".modal-close").forEach((btn) => {
    btn.addEventListener("click", () => closeModal(btn.dataset.close));
  });

  el["btn-commit"].addEventListener("click", () => {
    el["commit-error"].classList.add("hidden");
    el["commit-message"].value = state.currentPath
      ? `docs: 更新 ${state.currentPath}`
      : "";
    openModal("modal-commit");
    el["commit-message"].focus();
    el["commit-message"].select();
  });

  el["btn-confirm-commit"].addEventListener("click", async () => {
    const msg = el["commit-message"].value.trim();
    const scope = document.querySelector('input[name="commit-scope"]:checked')?.value || "current";
    if (!msg) {
      el["commit-error"].textContent = "请输入提交信息";
      el["commit-error"].classList.remove("hidden");
      return;
    }
    el["btn-confirm-commit"].disabled = true;
    el["commit-error"].classList.add("hidden");
    try {
      const payload = {
        message: msg,
        paths: scope === "current" && state.currentPath ? [state.currentPath] : null,
      };
      const res = await apiFetch("/api/git/commit", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      closeModal("modal-commit");
      toast(`已提交 ${res.shortSha}: ${res.message}`);
      await Promise.all([refreshRepoInfo(), refreshTree(), refreshFileLog()]);
      if (
        state.viewMode !== "edit" &&
        (state.baseRef === "WORKING" || state.targetRef === "WORKING")
      ) {
        await runDiff(state.baseRef, state.targetRef);
      }
    } catch (err) {
      el["commit-error"].textContent = err.message;
      el["commit-error"].classList.remove("hidden");
    } finally {
      el["btn-confirm-commit"].disabled = false;
    }
  });

  el["btn-new-file"].addEventListener("click", () => {
    el["new-file-error"].classList.add("hidden");
    el["new-file-path"].value = "";
    openModal("modal-new-file");
    el["new-file-path"].focus();
  });

  el["btn-confirm-new-file"].addEventListener("click", async () => {
    const relPath = el["new-file-path"].value.trim();
    if (!relPath) {
      el["new-file-error"].textContent = "请输入文件名或相对路径";
      el["new-file-error"].classList.remove("hidden");
      return;
    }
    try {
      const res = await apiFetch("/api/file/new", {
        method: "POST",
        body: JSON.stringify({ path: relPath }),
      });
      closeModal("modal-new-file");
      await refreshTree();
      await openFile(res.path, { skipConfirm: true });
      await setViewMode("edit");
      toast(`已创建 ${res.path}`);
    } catch (err) {
      el["new-file-error"].textContent = err.message;
      el["new-file-error"].classList.remove("hidden");
    }
  });

  el["new-file-path"].addEventListener("keydown", (e) => {
    if (e.key === "Enter") el["btn-confirm-new-file"].click();
  });

  // Global keyboard shortcuts
  window.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      if (state.currentPath && state.isDirty) {
        saveCurrentFile(false);
      } else if (state.currentPath) {
        toast("当前内容已保存");
      }
    }
  });

  window.addEventListener("beforeunload", (e) => {
    if (state.isDirty) {
      e.preventDefault();
      e.returnValue = "";
    }
  });
}

async function bootstrap() {
  cacheElements();
  state.diffCtrl = new DiffViewController();
  applyTheme(state.theme);
  syncVisualLayoutUI();
  bindEvents();

  await Promise.all([refreshRepoInfo(), refreshTree()]);

  const files = flattenFiles(state.tree);
  if (files.length > 0) {
    await openFile(files[0].path, { skipConfirm: true });
  } else {
    el["empty-state"].classList.remove("hidden");
    el["editor-pane"].classList.add("hidden");
    el["diff-pane"].classList.add("hidden");
  }

  connectSSE();
}

bootstrap().catch((err) => {
  console.error("Bootstrap error:", err);
  toast(`初始化失败: ${err.message}`, true);
});
