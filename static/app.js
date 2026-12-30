import "/diagrams.js";
import { rewriteLocalAssets } from "/assets.js";
import { Review } from "/review.js";
import { DiffViewController } from "/diff_view.js";
import { applyDomTranslations, detectInitialLang, getLang, setLang, t } from "/i18n.js";

const FILE_SORT_MODES = ["mtime-desc", "mtime-asc", "name-asc", "name-desc"];

function loadInitialFileSort() {
  try {
    const saved = localStorage.getItem("gititor_file_sort");
    if (FILE_SORT_MODES.includes(saved)) return saved;
  } catch {
    // Ignore storage errors.
  }
  return "mtime-desc";
}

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
  fileSort: loadInitialFileSort(),
  vditor: null,
  vditorReady: false,
  vditorInitPromise: null,
  vditorSyncedKey: "",
  collapsedDirs: new Set(),
  searchCollapsedDirs: new Set(),
  diffCtrl: null,
  diffRequest: 0,
  evtSource: null,
  suppressDirtyEvent: false,
  editorAssetMap: new Map(),
  editorAssetObserver: null,
  commitItems: [],
  commitStatusPromise: null,
};

let rewritingEditorAssets = false;

function rewriteEditorAssets() {
  if (rewritingEditorAssets || !state.currentPath) return;
  const mount = document.getElementById("vditor-mount");
  if (!mount) return;
  rewritingEditorAssets = true;
  try {
    rewriteLocalAssets(mount, state.currentPath, "WORKING", { assetMap: state.editorAssetMap });
  } finally {
    rewritingEditorAssets = false;
  }
}

function getEditorMarkdown() {
  if (!state.vditor) return "";
  let md = state.vditor.getValue();
  if (state.editorAssetMap.size > 0 && md.includes("/api/asset?")) {
    for (const [assetUrl, origSrc] of state.editorAssetMap.entries()) {
      md = md.replaceAll(assetUrl, origSrc);
      const htmlEscaped = assetUrl.replaceAll("&", "&amp;");
      if (htmlEscaped !== assetUrl) {
        md = md.replaceAll(htmlEscaped, origSrc);
      }
    }
  }
  return md;
}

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
    "btn-download",
    "btn-save",
    "btn-commit",
    "btn-lang",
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
    "file-sort",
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
    "new-comment",
    "btn-visual-split",
    "btn-visual-inline",
    "wrap-only-changes",
    "chk-only-changes",
    "code-format-toggle",
    "btn-code-sbs",
    "btn-code-line",
    "modal-commit",
    "commit-message",
    "commit-open-comments-warn",
    "commit-files-count",
    "btn-commit-select-current",
    "btn-commit-select-md",
    "btn-commit-select-all",
    "commit-file-list",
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
    const err = new Error((data && data.error) || t("err.requestFailed", { status: res.status }));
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
  const vditorLang = getLang() === "zh" ? "zh_CN" : "en_US";
  return new Promise((resolve) => {
    state.vditor = new window.Vditor("vditor-mount", {
      cdn: "/vendor/vditor",
      height: "100%",
      mode: "ir",
      lang: vditorLang,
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
      input: () => {
        if (state.suppressDirtyEvent) return;
        const dirty = getEditorMarkdown() !== state.editorBaseline;
        setDirty(dirty);
      },
      after: () => {
        state.vditorReady = true;
        const mount = document.getElementById("vditor-mount");
        if (mount) {
          if (state.editorAssetObserver) state.editorAssetObserver.disconnect();
          state.editorAssetObserver = new MutationObserver(() => rewriteEditorAssets());
          state.editorAssetObserver.observe(mount, {
            childList: true,
            subtree: true,
            attributes: true,
            attributeFilter: ["src"],
          });
        }
        resolve();
      },
    });
  });
}

async function switchLanguage() {
  const nextLang = getLang() === "zh" ? "en" : "zh";
  setLang(nextLang);
  applyDomTranslations(document);

  // Preserve editor content/dirty state when re-mounting Vditor for the new locale.
  if (state.vditor && state.vditorReady) {
    const preservedValue = getEditorMarkdown();
    const preservedBaseline = state.editorBaseline;
    const preservedDirty = state.isDirty;
    if (state.editorAssetObserver) {
      state.editorAssetObserver.disconnect();
      state.editorAssetObserver = null;
    }
    try {
      state.vditor.destroy();
    } catch {
      // Ignore destroy errors from partially torn down nodes.
    }
    state.vditor = null;
    state.vditorReady = false;
    state.vditorInitPromise = null;
    state.vditorSyncedKey = "";
    document.getElementById("vditor-mount").innerHTML = "";

    if (state.viewMode === "edit" && state.currentPath) {
      await ensureVditorReady();
      setEditorContent(preservedValue, false);
      if (preservedDirty) {
        state.editorBaseline = preservedBaseline;
      }
      state.vditorSyncedKey = `${state.currentPath}:${state.currentSha256}`;
      setDirty(preservedDirty);
    }
  }

  updateRepoUI();
  setDirty(state.isDirty);
  if (!state.currentPath) {
    el["current-file-path"].textContent = t("file.noneSelected");
  }
  renderTree();
  populateRefSelectors();
  renderCommitList();
  if (state.viewMode !== "edit" && state.diffCtrl && state.diffCtrl.lastDiffData) {
    await state.diffCtrl.renderDiff(state.diffCtrl.lastDiffData, {
      mode: state.viewMode === "code-diff" ? "code" : "visual",
      visualLayout: state.visualLayout,
      onlyChanges: state.onlyChanges,
      codeFormat: state.codeFormat,
      theme: state.theme,
    });
  }
}

function setSaveStatus(label, cls) {
  el["save-status"].textContent = label;
  el["save-status"].className = `status-pill ${cls}`;
}

function setDirty(dirty) {
  state.isDirty = dirty;
  el["btn-download"].disabled = !state.currentPath;
  el["btn-save"].disabled = !state.currentPath || (!dirty && !state.isSaving);
  if (dirty) {
    setSaveStatus(t("status.dirty"), "status-dirty");
  } else if (state.currentPath) {
    setSaveStatus(t("status.saved"), "status-saved");
  } else {
    setSaveStatus(t("status.ready"), "status-idle");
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
    el["repo-branch"].textContent = t("repo.notGit");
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

function sortTreeNodes(nodes, mode) {
  const cmp = (a, b) => {
    const nameCmp = (a.name || "").localeCompare(b.name || "", undefined, {
      numeric: true,
      sensitivity: "base",
    });
    if (mode === "mtime-desc") return (b.mtime || 0) - (a.mtime || 0) || nameCmp;
    if (mode === "mtime-asc") return (a.mtime || 0) - (b.mtime || 0) || nameCmp;
    if (mode === "name-desc") return -nameCmp;
    return nameCmp;
  };
  const dirs = [];
  const files = [];
  for (const node of nodes || []) {
    if (node.type === "dir") dirs.push(node);
    else files.push(node);
  }
  dirs.sort(cmp);
  files.sort(cmp);
  return [...dirs, ...files];
}

function renderTree() {
  const filter = el["file-search"].value.trim().toLowerCase();
  const collapsed = filter ? state.searchCollapsedDirs : state.collapsedDirs;
  el["file-tree"].innerHTML = "";

  const matchesFilter = (item) => {
    if (!filter) return true;
    if (item.type === "file") return item.path.toLowerCase().includes(filter);
    return (item.children || []).some(matchesFilter);
  };

  const renderNodes = (nodes, container) => {
    for (const node of sortTreeNodes(nodes, state.fileSort)) {
      if (!matchesFilter(node)) continue;
      if (node.type === "dir") {
        const isCollapsed = collapsed.has(node.path);
        const row = document.createElement("div");
        row.className = "tree-dir-row";
        row.title = node.path;
        row.innerHTML = `<span class="tree-label"><span class="tree-caret">${isCollapsed ? "▸" : "▾"}</span><span>📁 ${escapeHtml(node.name)}</span></span>`;
        row.addEventListener("click", () => {
          if (isCollapsed) collapsed.delete(node.path);
          else collapsed.add(node.path);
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
    el["file-tree"].innerHTML = `<div style="padding:14px;color:var(--text-subtle);font-size:12px;text-align:center">${escapeHtml(t("files.empty"))}</div>`;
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
  state.editorAssetMap.clear();
  state.vditor.setValue(markdown, !preserveScroll);
  rewriteEditorAssets();
  state.editorBaseline = getEditorMarkdown();
  state.suppressDirtyEvent = false;

  if (preserveScroll) {
    requestAnimationFrame(() => {
      const nextEl = getActiveVditorScrollEl();
      if (nextEl) nextEl.scrollTop = prevScrollTop;
    });
  }
}

function lastFileStorageKey() {
  return `gititor_last_file:${(state.repoInfo && state.repoInfo.root) || ""}`;
}

function persistCurrentFile(relPath) {
  if (!relPath) return;
  try {
    localStorage.setItem(lastFileStorageKey(), relPath);
  } catch {
    // Ignore storage quota or private-mode errors.
  }
  const url = new URL(window.location.href);
  if (url.searchParams.get("file") !== relPath) {
    url.searchParams.set("file", relPath);
    window.history.replaceState(null, "", url.toString());
  }
}

function pickInitialFile(files) {
  if (!files.length) return "";
  const available = new Set(files.map((f) => f.path));
  const fromUrl = new URLSearchParams(window.location.search).get("file");
  if (fromUrl && available.has(fromUrl)) return fromUrl;
  try {
    const fromStorage = localStorage.getItem(lastFileStorageKey());
    if (fromStorage && available.has(fromStorage)) return fromStorage;
  } catch {
    // Ignore storage read errors.
  }
  return files[0].path;
}

async function openFile(relPath, options = {}) {
  if (!relPath) return;
  if (state.isDirty && relPath !== state.currentPath && !options.skipConfirm) {
    const ok = window.confirm(t("confirm.switchDirty", { path: state.currentPath }));
    if (!ok) return;
  }

  const data = await apiFetch(`/api/file?path=${encodeURIComponent(relPath)}&ref=WORKING`);
  state.currentPath = data.path;
  for (const dir of state.collapsedDirs) {
    if (data.path.startsWith(dir + "/")) state.collapsedDirs.delete(dir);
  }
  persistCurrentFile(data.path);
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
  if (!state.currentPath || !state.vditorReady) return false;
  const content = getEditorMarkdown();
  state.isSaving = true;
  setSaveStatus(t("status.saving"), "status-idle");
  el["btn-save"].disabled = true;

  try {
    const res = await apiFetch("/api/file", {
      method: "PUT",
      body: JSON.stringify({
        path: state.currentPath,
        content,
        baseSha256: state.currentSha256,
        force,
        editorBaseline: state.editorBaseline,
      }),
    });
    state.loadedContent = res.content != null ? res.content : content;
    state.editorBaseline = content;
    state.currentSha256 = res.sha256;
    state.vditorSyncedKey = `${state.currentPath}:${state.currentSha256}`;
    setDirty(false);
    hideBanner();
    toast(t("toast.saved"));
    await Promise.all([refreshRepoInfo(), refreshTree(), refreshFileLog()]);
    if (
      state.viewMode !== "edit" &&
      (state.baseRef === "WORKING" || state.targetRef === "WORKING")
    ) {
      await runDiff(state.baseRef, state.targetRef);
    }
    return true;
  } catch (err) {
    if (err.status === 409 && err.data && err.data.conflict) {
      setSaveStatus(t("status.conflict"), "status-conflict");
      showBanner(
        t("banner.saveConflict"),
        [
          {
            label: t("banner.viewExternal"),
            primary: true,
            onClick: () => openDiffPreset("HEAD", "WORKING", "visual-diff"),
          },
          {
            label: t("banner.discardAndLoad"),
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
              toast(t("toast.loadedDiskLatest"));
            },
          },
          {
            label: t("banner.forceOverwrite"),
            onClick: () => saveCurrentFile(true),
          },
        ],
        true
      );
    } else {
      setSaveStatus(t("status.saveFailed"), "status-conflict");
      toast(err.message, true);
    }
    return false;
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

// The default comparison follows HEAD. The picker lists the file's actual
// commits once, even when unrelated commits have advanced the repository.
function pickerRef(ref) {
  if (ref !== "HEAD") return ref;
  return state.commits.find(c => !c.isVirtual)?.ref ?? "EMPTY";
}

function populateRefSelectors(resetDefault = false) {
  const opts = [];
  if (state.hasPrevDisk) opts.push({ value: "PREV_DISK", label: t("git.optPrevDisk") });
  opts.push({ value: "WORKING", label: t("git.optWorking") });
  for (const c of state.commits) {
    if (!c.isVirtual) opts.push({ value: c.ref, label: `${c.shortRef} · ${c.message.slice(0, 26)}` });
  }
  opts.push({ value: "EMPTY", label: t("git.optEmpty") });

  const available = ref => opts.some(o => o.value === pickerRef(ref));
  if (resetDefault || !available(state.baseRef)) {
    state.baseRef = pickerRef("HEAD") === "EMPTY" ? "EMPTY" : "HEAD";
  }
  if (resetDefault || !available(state.targetRef)) state.targetRef = "WORKING";
  for (const [select, ref] of [[el["select-base-ref"], state.baseRef], [el["select-target-ref"], state.targetRef]]) {
    select.replaceChildren(...opts.map(o => new Option(o.label, o.value)));
    select.value = pickerRef(ref);
  }
}

function renderCommitList() {
  const commits = state.commits;
  const realCommits = commits.filter(c => !c.isVirtual);
  el["preset-prev-disk"].disabled = !state.hasPrevDisk;
  el["preset-working"].disabled = realCommits.length < 1;
  el["preset-latest-commit"].disabled = realCommits.length < 2;

  el["commit-list"].innerHTML = "";
  if (commits.length === 0) {
    el["commit-list"].innerHTML = `<div style="padding:14px;color:var(--text-subtle);font-size:12px;text-align:center">${escapeHtml(t("git.noCommits"))}</div>`;
    return;
  }

  commits.forEach((c, idx) => {
    const item = document.createElement("div");
    const isActive = state.targetRef === c.ref && state.viewMode !== "edit";
    item.className = `commit-item${c.isVirtual ? " virtual" : ""}${isActive ? " active" : ""}`;

    const msg = document.createElement("div");
    msg.className = "commit-msg";
    msg.textContent = c.isVirtual
      ? (c.isUntracked ? t("git.msgWorkingUntracked") : t("git.msgWorkingModified"))
      : c.message;

    const shortRef = c.isVirtual ? t("git.shortWorking") : c.shortRef;
    const meta = document.createElement("div");
    meta.className = "commit-meta";
    meta.innerHTML = `<span>${escapeHtml(shortRef)} · ${escapeHtml(formatShortDate(c.date))}</span><span><span class="stat-add">+${c.added}</span> <span class="stat-del">-${c.removed}</span></span>`;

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
  if (data.path !== state.currentPath) return;
  state.commits = data.commits || [];
  state.hasPrevDisk = Boolean(data.hasPrevDisk);
  populateRefSelectors(resetDefault);
  renderCommitList();
}

async function setViewMode(mode) {
  if (state.viewMode !== mode) {
    state.diffRequest++;
    state.diffCtrl.release();
  }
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
  document.getElementById("review-tools").classList.toggle("hidden", mode !== "visual-diff");
  el["new-comment"].classList.toggle("hidden", mode !== "visual-diff");
  el["visual-layout-toggle"].classList.toggle("hidden", mode !== "visual-diff");
  el["wrap-only-changes"].classList.toggle("hidden", mode !== "visual-diff");
  el["code-format-toggle"].classList.toggle("hidden", mode !== "code-diff");
  document.querySelectorAll(".diff-toolbar [data-visual-only]").forEach((s) => s.classList.toggle("hidden", mode !== "visual-diff"));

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
  el["select-base-ref"].value = pickerRef(baseRef);
  el["select-target-ref"].value = pickerRef(targetRef);

  const request = ++state.diffRequest;
  const data = await apiFetch(
    `/api/git/diff?path=${encodeURIComponent(state.currentPath)}&base=${encodeURIComponent(baseRef)}&target=${encodeURIComponent(targetRef)}`
  );
  if (request !== state.diffRequest || data.path !== state.currentPath || state.viewMode === "edit") return;
  await state.diffCtrl.renderDiff(data, {
    mode: state.viewMode === "code-diff" ? "code" : "visual",
    visualLayout: state.visualLayout,
    onlyChanges: state.onlyChanges,
    codeFormat: state.codeFormat,
    theme: state.theme,
  });
  renderCommitList();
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

  es.addEventListener("comments_changed", event => {
    const review = state.diffCtrl.review;
    if (JSON.parse(event.data).path === review.path) review.refresh();
  });
  es.addEventListener("open", () => state.diffCtrl.review.refresh());

  es.addEventListener("tree_changed", async () => {
    await Promise.all([refreshTree(), refreshRepoInfo()]);
  });

  es.addEventListener("git_changed", async (evt) => {
    try {
      const payload = JSON.parse(evt.data);
      const prevHead = (state.repoInfo && state.repoInfo.headShortSha) || "";
      const prevDirty = state.repoInfo ? state.repoInfo.dirtyCount : -1;
      if (state.repoInfo) {
        state.repoInfo = { ...state.repoInfo, ...payload };
        updateRepoUI();
      } else {
        await refreshRepoInfo();
      }
      await refreshTree();
      const headChanged = Boolean(payload.headShortSha && payload.headShortSha !== prevHead);
      const dirtyChanged = payload.dirtyCount !== prevDirty;
      if (state.currentPath) {
        await refreshFileLog(headChanged && state.baseRef === "EMPTY" && state.targetRef === "WORKING");
        const refsInvolveLive =
          ["HEAD", "WORKING", "EMPTY", "PREV_DISK"].includes(state.baseRef) ||
          ["HEAD", "WORKING", "PREV_DISK"].includes(state.targetRef);
        if (state.viewMode !== "edit" && (headChanged || dirtyChanged) && refsInvolveLive) {
          await runDiff(state.baseRef, state.targetRef);
        }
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

    await refreshFileLog();
    if (payload.path !== state.currentPath) return;

    const latest = state.isDirty ? null :
      await apiFetch(`/api/file?path=${encodeURIComponent(payload.path)}&ref=WORKING`);
    // The user may have switched documents or started editing during the fetch.
    if (payload.path !== state.currentPath) return;
    if (latest && !state.isDirty) {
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
      hideBanner();
    } else if (state.isDirty) {
      const diffSummary = t("banner.diffSummary", {
        added: payload.addedLines || 0,
        removed: payload.removedLines || 0,
      });
      setSaveStatus(t("status.externalUpdated"), "status-conflict");
      showBanner(
        t("banner.externalDirty", { summary: diffSummary }),
        [
          {
            label: t("banner.viewExternal"),
            primary: true,
            onClick: () =>
              openDiffPreset(
                state.hasPrevDisk ? "PREV_DISK" : "HEAD",
                "WORKING",
                "visual-diff"
              ),
          },
          {
            label: t("banner.discardAndLoad"),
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
              toast(t("toast.loadedExternalLatest"));
            },
          },
          { label: t("banner.keepLocal"), onClick: hideBanner },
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

function downloadCurrentFile() {
  if (!state.currentPath) return;
  const parts = state.currentPath.split("/");
  const baseName = parts[parts.length - 1] || "document.md";
  if (state.isDirty && state.vditorReady) {
    const blob = new Blob([getEditorMarkdown()], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = baseName;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return;
  }
  const ref =
    state.viewMode !== "edit" && state.targetRef && state.targetRef !== "EMPTY"
      ? state.targetRef
      : "WORKING";
  const a = document.createElement("a");
  a.href = `/api/file/download?path=${encodeURIComponent(state.currentPath)}&ref=${encodeURIComponent(ref)}`;
  a.download = "";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

function updateCommitCount() {
  const boxes = el["commit-file-list"].querySelectorAll('input[type="checkbox"]');
  const checked = el["commit-file-list"].querySelectorAll('input[type="checkbox"]:checked');
  el["commit-files-count"].textContent = boxes.length
    ? t("modal.commitFilesCount", { selected: checked.length, total: boxes.length })
    : "";
}

function applyCommitSelection(mode) {
  const byPath = new Map(state.commitItems.map((item) => [item.path, item]));
  el["commit-file-list"].querySelectorAll('input[type="checkbox"]').forEach((box) => {
    const item = byPath.get(box.dataset.path);
    if (!item) return;
    if (mode === "current") {
      box.checked = Boolean(item.isCurrent || item.linkedToCurrent);
    } else if (mode === "md") {
      box.checked = Boolean(item.isMarkdown);
    } else {
      box.checked = true;
    }
  });
  updateCommitCount();
}

function renderCommitFileList(items) {
  const list = el["commit-file-list"];
  list.innerHTML = "";
  const hasCurrentGroup = Boolean(state.currentPath) && items.some((x) => x.isCurrent || x.linkedToCurrent);
  el["btn-commit-select-current"].classList.toggle("hidden", !hasCurrentGroup);
  if (!items.length) {
    const empty = document.createElement("div");
    empty.className = "commit-file-empty";
    empty.textContent = t("modal.commitNoFiles");
    list.appendChild(empty);
    updateCommitCount();
    return;
  }
  for (const item of items) {
    const label = document.createElement("label");
    label.className = "commit-file-item";
    label.title = item.oldPath ? `${item.oldPath} → ${item.path}` : item.path;

    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.dataset.path = item.path;
    if (item.oldPath) cb.dataset.oldPath = item.oldPath;
    cb.addEventListener("change", updateCommitCount);
    label.appendChild(cb);

    const badge = document.createElement("span");
    badge.className = `git-badge git-${item.status}`;
    badge.textContent = item.status;
    label.appendChild(badge);

    const pathSpan = document.createElement("span");
    pathSpan.className = "commit-file-path";
    pathSpan.textContent = item.oldPath ? `${item.oldPath} → ${item.path}` : item.path;
    label.appendChild(pathSpan);

    if (item.isCurrent) {
      const tag = document.createElement("span");
      tag.className = "commit-file-tag tag-current";
      tag.textContent = t("modal.commitBadgeCurrent");
      label.appendChild(tag);
    } else if (item.linkedToCurrent) {
      const tag = document.createElement("span");
      tag.className = "commit-file-tag tag-linked";
      tag.textContent = t("modal.commitBadgeLinked");
      label.appendChild(tag);
    }

    list.appendChild(label);
  }
  updateCommitCount();
}

function bindEvents() {
  el["btn-toggle-sidebar"].addEventListener("click", () => {
    el["sidebar"].classList.toggle("collapsed");
  });

  document.getElementById("toggle-history").addEventListener("click", event => {
    const collapsed = el["commit-list"].classList.toggle("hidden");
    event.currentTarget.setAttribute("aria-expanded", String(!collapsed));
  });
  el["tab-files"].addEventListener("click", () => switchSidebarTab("files"));
  el["tab-git"].addEventListener("click", () => switchSidebarTab("git"));
  el["file-search"].addEventListener("input", () => {
    state.searchCollapsedDirs.clear();
    renderTree();
  });

  el["file-sort"].addEventListener("change", () => {
    const mode = el["file-sort"].value;
    state.fileSort = FILE_SORT_MODES.includes(mode) ? mode : "mtime-desc";
    try {
      localStorage.setItem("gititor_file_sort", state.fileSort);
    } catch {
      // Ignore storage errors.
    }
    renderTree();
  });

  el["btn-lang"].addEventListener("click", () => {
    switchLanguage();
  });

  el["btn-theme"].addEventListener("click", () => {
    applyTheme(state.theme === "dark" ? "light" : "dark");
  });

  el["btn-download"].addEventListener("click", downloadCurrentFile);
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
  el["preset-latest-commit"].addEventListener("click", () => {
    const [latest, previous] = state.commits.filter(c => !c.isVirtual);
    if (previous) openDiffPreset(previous.ref, latest.ref, state.viewMode === "code-diff" ? "code-diff" : "visual-diff");
  });

  el["btn-run-compare"].addEventListener("click", () => {
    const base = el["select-base-ref"].value;
    const target = el["select-target-ref"].value;
    if (!base || !target) return;
    openDiffPreset(base, target, state.viewMode === "code-diff" ? "code-diff" : "visual-diff");
  });

  el["btn-refresh-log"].addEventListener("click", () => refreshFileLog());

  el["btn-init-git"].addEventListener("click", async () => {
    try {
      state.repoInfo = await apiFetch("/api/git/init", { method: "POST" });
      updateRepoUI();
      await Promise.all([refreshTree(), refreshFileLog()]);
      toast(t("toast.gitInitialized"));
    } catch (err) {
      toast(err.message, true);
    }
  });

  // Modals
  document.querySelectorAll(".modal-close").forEach((btn) => {
    btn.addEventListener("click", () => closeModal(btn.dataset.close));
  });

  el["btn-commit"].addEventListener("click", async () => {
    el["commit-error"].classList.add("hidden");
    el["commit-open-comments-warn"].classList.add("hidden");
    const defaultMsg = state.currentPath
      ? t("modal.commitDefaultMsg", { path: state.currentPath })
      : t("modal.commitDefaultRepoMsg");
    el["commit-message"].value = defaultMsg;
    state.commitItems = [];
    el["commit-files-count"].textContent = "";
    el["commit-file-list"].innerHTML = `<div class="commit-file-empty">${escapeHtml(t("modal.commitLoadingFiles"))}</div>`;
    openModal("modal-commit");
    el["commit-message"].focus();
    el["commit-message"].select();

    const targetPath = state.currentPath;
    const statusUrl = targetPath
      ? `/api/git/status?path=${encodeURIComponent(targetPath)}`
      : "/api/git/status";
    const statusTask = (async () => {
      try {
        const data = await apiFetch(statusUrl);
        let items = Array.isArray(data.items) ? data.items : [];
        if (state.isDirty && targetPath && !items.some((x) => x.path === targetPath)) {
          items = [
            {
              path: targetPath,
              oldPath: "",
              status: "M",
              isMarkdown: true,
              isAsset: false,
              isCurrent: true,
              linkedToCurrent: false,
            },
            ...items,
          ];
        }
        if (state.currentPath !== targetPath) return;
        state.commitItems = items;
        renderCommitFileList(items);
        const hasCurrentGroup = items.some((x) => x.isCurrent || x.linkedToCurrent);
        applyCommitSelection(hasCurrentGroup ? "current" : "all");
        if (!hasCurrentGroup && items.length > 0 && el["commit-message"].value === defaultMsg) {
          el["commit-message"].value = t("modal.commitDefaultRepoMsg");
          el["commit-message"].select();
        }
      } catch (err) {
        if (state.currentPath !== targetPath) return;
        el["commit-file-list"].innerHTML = `<div class="commit-file-empty">${escapeHtml(err.message)}</div>`;
      }
    })();
    state.commitStatusPromise = statusTask;

    const commentTask = (async () => {
      if (!targetPath) return;
      let openCount = 0;
      const review = state.diffCtrl && state.diffCtrl.review;
      if (review && review.path === targetPath && Array.isArray(review.items)) {
        openCount = review.items.filter((c) => c.status === "open").length;
      } else {
        try {
          const data = await apiFetch(`/api/comments?path=${encodeURIComponent(targetPath)}&status=open`);
          openCount = (data.comments || []).length;
        } catch {
          openCount = 0;
        }
      }
      if (state.currentPath === targetPath && openCount > 0) {
        el["commit-open-comments-warn"].textContent = t("modal.commitOpenComments", { n: openCount });
        el["commit-open-comments-warn"].classList.remove("hidden");
      }
    })();
    await Promise.all([statusTask, commentTask]);
  });

  el["btn-commit-select-current"].addEventListener("click", () => applyCommitSelection("current"));
  el["btn-commit-select-md"].addEventListener("click", () => applyCommitSelection("md"));
  el["btn-commit-select-all"].addEventListener("click", () => applyCommitSelection("all"));

  el["btn-confirm-commit"].addEventListener("click", async () => {
    const msg = el["commit-message"].value.trim();
    if (!msg) {
      el["commit-error"].textContent = t("modal.commitEmptyError");
      el["commit-error"].classList.remove("hidden");
      return;
    }
    el["btn-confirm-commit"].disabled = true;
    el["commit-error"].classList.add("hidden");
    try {
      if (state.commitStatusPromise) {
        await state.commitStatusPromise;
      }
      const checkedBoxes = Array.from(
        el["commit-file-list"].querySelectorAll('input[type="checkbox"]:checked')
      );
      const pathSet = new Set();
      for (const box of checkedBoxes) {
        if (box.dataset.oldPath) pathSet.add(box.dataset.oldPath);
        if (box.dataset.path) pathSet.add(box.dataset.path);
      }
      const paths = Array.from(pathSet);
      if (paths.length === 0) {
        el["commit-error"].textContent = t("modal.commitNoneSelected");
        el["commit-error"].classList.remove("hidden");
        return;
      }
      if (state.isDirty && state.currentPath && state.vditorReady && pathSet.has(state.currentPath)) {
        const saved = await saveCurrentFile(false);
        if (!saved) return;
      }
      const res = await apiFetch("/api/git/commit", {
        method: "POST",
        body: JSON.stringify({ message: msg, paths }),
      });
      closeModal("modal-commit");
      hideBanner();
      toast(t("toast.committed", { sha: res.shortSha, msg: res.message }));
      await Promise.all([refreshRepoInfo(), refreshTree()]);
      if (state.currentPath) {
        await refreshFileLog(true);
        if (state.viewMode !== "edit") {
          await runDiff(state.baseRef, state.targetRef);
        }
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
      el["new-file-error"].textContent = t("modal.newFileEmptyError");
      el["new-file-error"].classList.remove("hidden");
      return;
    }
    if (state.isDirty && !window.confirm(t("confirm.switchDirty", { path: state.currentPath }))) return;
    try {
      const res = await apiFetch("/api/file/new", {
        method: "POST",
        body: JSON.stringify({ path: relPath }),
      });
      closeModal("modal-new-file");
      el["file-search"].value = "";
      state.searchCollapsedDirs.clear();
      await refreshTree();
      await openFile(res.path, { skipConfirm: true });
      el["file-tree"].querySelector(".tree-file-row.active")?.scrollIntoView({ block: "nearest" });
      await setViewMode("edit");
      toast(t("toast.created", { path: res.path }));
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
        toast(t("toast.alreadySaved"));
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
  setLang(detectInitialLang());
  state.diffCtrl = new DiffViewController(new Review(apiFetch, toast));
  applyTheme(state.theme);
  el["file-sort"].value = state.fileSort;
  syncVisualLayoutUI();
  bindEvents();

  await Promise.all([refreshRepoInfo(), refreshTree()]);

  const files = flattenFiles(state.tree);
  if (files.length > 0) {
    await openFile(pickInitialFile(files), { skipConfirm: true });
  } else {
    el["empty-state"].classList.remove("hidden");
    el["editor-pane"].classList.add("hidden");
    el["diff-pane"].classList.add("hidden");
  }

  connectSSE();
}

bootstrap().catch((err) => {
  console.error("Bootstrap error:", err);
  toast(t("toast.initFailed", { msg: err.message }), true);
});
