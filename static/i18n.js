/**
 * Lightweight bilingual (Chinese / English) i18n helper with browser auto-detection.
 */

const STORAGE_KEY = "gititor_lang";

const MESSAGES = {
  zh: {
    "page.title": "Gititor — Markdown 研究与 Git Diff 工作台",
    "sidebar.toggle": "折叠/展开侧栏",
    "sidebar.files": "文档目录",
    "sidebar.git": "Git 版本",
    "repo.badgeTitle": "Git 仓库状态",
    "repo.loading": "加载中…",
    "repo.notGit": "非 Git 目录",
    "file.noneSelected": "未选择文件",
    "status.ready": "就绪",
    "status.saved": "已保存",
    "status.saving": "保存中…",
    "status.dirty": "未保存 *",
    "status.conflict": "存在冲突",
    "status.saveFailed": "保存失败",
    "status.externalUpdated": "外部已更新",
    "view.aria": "视图模式",
    "view.visualDiff": "渲染对比",
    "view.codeDiff": "源码对比",
    "view.edit": "编辑",
    "action.save": "保存",
    "action.saveTitle": "保存 (Ctrl+S)",
    "action.commit": "Git 提交",
    "action.commitTitle": "提交到 Git 仓库",
    "action.langTitle": "Switch to English",
    "action.themeTitle": "切换浅色/深色主题",
    "action.themeAria": "切换主题",
    "action.close": "关闭",
    "action.cancel": "取消",
    "files.searchPlaceholder": "筛选 .md 文件…",
    "files.new": "+ 新建",
    "files.newTitle": "新建 Markdown 文件",
    "files.empty": "没有匹配的 .md 文档",
    "git.nonGitDesc": "当前目录还不是 Git 仓库，初始化后即可追踪每次研究改动与版本对比。",
    "git.initRepo": "初始化 Git 仓库",
    "git.presetPrevDisk": "仅看本次外部更新 (PREV_DISK → WORKING)",
    "git.presetWorking": "当前工作区对比 (HEAD → WORKING)",
    "git.presetLatestCommit": "最近一次提交 (HEAD~1 → HEAD)",
    "git.compareSelected": "对比所选版本",
    "git.commitHistory": "提交历史",
    "git.refresh": "刷新",
    "git.refreshTitle": "刷新历史",
    "git.noCommits": "暂无提交记录",
    "git.shortWorking": "工作区",
    "git.msgWorkingModified": "当前工作区（未提交改动）",
    "git.msgWorkingUntracked": "当前工作区（未跟踪新文件）",
    "git.optPrevDisk": "PREV_DISK · 上次磁盘版本",
    "git.optWorking": "WORKING · 当前工作区",
    "git.optEmpty": "EMPTY · 空文档",
    "empty.title": "选择一个 Markdown 文档开始研究",
    "empty.prefix": "在左侧目录选择现有",
    "empty.suffix": "文件，或点击「+ 新建」创建大纲文档。",
    "diff.layoutInline": "单栏",
    "diff.layoutSplit": "左右分栏",
    "diff.onlyChanges": "仅看改动",
    "diff.codeSideBySide": "并排",
    "diff.codeLineByLine": "逐行",
    "diff.prev": "↑ 上一处",
    "diff.prevTitle": "上一处改动",
    "diff.next": "↓ 下一处",
    "diff.nextTitle": "下一处改动",
    "diff.loading": "正在渲染差异…",
    "diff.overviewAria": "变更总览进度条",
    "diff.noSelection": "未选择对比",
    "diff.pickVersions": "请选择要对比的版本。",
    "diff.identical": "两个版本内容完全一致，无差异。",
    "diff.bothEmpty": "两个版本均为空文档。",
    "diff.noChangedBlocks": "两个版本内容完全一致，没有检测到改动块。",
    "diff.diff2htmlMissing": "diff2html 资源未加载，请运行 scripts/fetch_vendor.sh。",
    "diff.emptyCell": "（空）",
    "diff.expandUnchanged": "展开未改动内容",
    "diff.rendering": "正在渲染…",
    "diff.statBlocksAdded": "+{n} 块",
    "diff.statBlocksModified": "~{n} 块",
    "diff.statBlocksRemoved": "-{n} 块",
    "diff.statLinesRemoved": "-{n} 行",
    "diff.baseCol": "旧版本 Base",
    "diff.targetCol": "新版本 Target",
    "diff.baseHeader": "旧版本 Base · {ref}",
    "diff.targetHeader": "新版本 Target · {ref}",
    "diff.badgeRemoved": "- 删除 · {kind}",
    "diff.badgeModified": "~ 修改 · {kind}",
    "diff.badgeModBefore": "~ 修改前 · {kind}",
    "diff.badgeModAfter": "~ 修改后 · {kind}",
    "diff.statusAdded": "+ 新增",
    "diff.statusModified": "~ 修改",
    "diff.statusRemoved": "- 删除",
    "diff.kindMermaid": "Mermaid 图",
    "diff.kindTable": "表格",
    "diff.kindCode": "代码块",
    "diff.kindHeading": "标题",
    "diff.kindContent": "段落",
    "diff.refWorking": "工作区 (WORKING)",
    "diff.refPrevDisk": "上次磁盘版本 (PREV_DISK)",
    "diff.refEmpty": "空文档 (EMPTY)",
    "modal.commitTitle": "提交到 Git",
    "modal.commitMsgLabel": "提交信息",
    "modal.commitMsgPlaceholder": "例如：docs: 补充 Linux 虚拟内存四级页表说明与 Mermaid 图",
    "modal.commitScopeCurrent": "仅提交当前文件",
    "modal.commitScopeAll": "提交全部改动",
    "modal.commitConfirm": "确认提交",
    "modal.commitDefaultMsg": "docs: 更新 {path}",
    "modal.commitEmptyError": "请输入提交信息",
    "modal.newFileTitle": "新建 Markdown 文档",
    "modal.newFilePathLabel": "相对路径（自动补全 .md）",
    "modal.newFilePathPlaceholder": "例如：sched/cfs-notes.md",
    "modal.newFileConfirm": "创建并打开",
    "modal.newFileEmptyError": "请输入文件名或相对路径",
    "confirm.switchDirty": "当前文档 {path} 有未保存修改，确定切换吗？",
    "banner.saveConflict": "保存冲突：文件在外部已被修改（例如 AI 刚写入了新内容）。",
    "banner.externalReloaded": "检测到外部更新 {summary}，已自动刷新内容。",
    "banner.externalDirty": "检测到外部更新 {summary}，但你当前有未保存修改，未自动覆盖。",
    "banner.viewExternal": "查看外部改动",
    "banner.compareLatest": "对比本次改动",
    "banner.compareHead": "对比 HEAD",
    "banner.discardAndLoad": "放弃本地并加载最新",
    "banner.forceOverwrite": "强制覆盖磁盘",
    "banner.keepLocal": "保留本地",
    "banner.diffSummary": "(+{added} / -{removed} 行)",
    "toast.saved": "已保存到磁盘",
    "toast.alreadySaved": "当前内容已保存",
    "toast.loadedDiskLatest": "已加载磁盘最新版本",
    "toast.loadedExternalLatest": "已加载外部最新版本",
    "toast.gitInitialized": "已初始化 Git 仓库",
    "toast.committed": "已提交 {sha}: {msg}",
    "toast.created": "已创建 {path}",
    "toast.initFailed": "初始化失败: {msg}",
    "err.requestFailed": "请求失败 ({status})",
  },
  en: {
    "page.title": "Gititor — Markdown Research & Git Diff Workbench",
    "sidebar.toggle": "Toggle sidebar",
    "sidebar.files": "Files",
    "sidebar.git": "Git History",
    "repo.badgeTitle": "Git repository status",
    "repo.loading": "Loading…",
    "repo.notGit": "Not a Git repo",
    "file.noneSelected": "No file selected",
    "status.ready": "Ready",
    "status.saved": "Saved",
    "status.saving": "Saving…",
    "status.dirty": "Unsaved *",
    "status.conflict": "Conflict",
    "status.saveFailed": "Save failed",
    "status.externalUpdated": "Changed on disk",
    "view.aria": "View mode",
    "view.visualDiff": "Visual Diff",
    "view.codeDiff": "Code Diff",
    "view.edit": "Edit",
    "action.save": "Save",
    "action.saveTitle": "Save (Ctrl+S)",
    "action.commit": "Commit",
    "action.commitTitle": "Commit changes to Git",
    "action.langTitle": "切换为中文",
    "action.themeTitle": "Toggle light / dark theme",
    "action.themeAria": "Toggle theme",
    "action.close": "Close",
    "action.cancel": "Cancel",
    "files.searchPlaceholder": "Filter .md files…",
    "files.new": "+ New",
    "files.newTitle": "Create new Markdown file",
    "files.empty": "No matching .md files",
    "git.nonGitDesc": "This folder is not a Git repository yet. Initialize Git to track edits and compare versions.",
    "git.initRepo": "Initialize Git Repo",
    "git.presetPrevDisk": "Latest External Update (PREV_DISK → WORKING)",
    "git.presetWorking": "Working Tree Diff (HEAD → WORKING)",
    "git.presetLatestCommit": "Latest Commit (HEAD~1 → HEAD)",
    "git.compareSelected": "Compare Selected",
    "git.commitHistory": "Commit History",
    "git.refresh": "Refresh",
    "git.refreshTitle": "Refresh commit history",
    "git.noCommits": "No commits yet",
    "git.shortWorking": "Working",
    "git.msgWorkingModified": "Working tree (uncommitted changes)",
    "git.msgWorkingUntracked": "Working tree (untracked new file)",
    "git.optPrevDisk": "PREV_DISK · Previous disk snapshot",
    "git.optWorking": "WORKING · Working tree",
    "git.optEmpty": "EMPTY · Empty document",
    "empty.title": "Select a Markdown document to start",
    "empty.prefix": "Choose an existing",
    "empty.suffix": "file on the left, or click \"+ New\" to create an outline.",
    "diff.layoutInline": "Inline",
    "diff.layoutSplit": "Split",
    "diff.onlyChanges": "Changes only",
    "diff.codeSideBySide": "Split",
    "diff.codeLineByLine": "Unified",
    "diff.prev": "↑ Prev",
    "diff.prevTitle": "Previous change",
    "diff.next": "↓ Next",
    "diff.nextTitle": "Next change",
    "diff.loading": "Rendering diff…",
    "diff.overviewAria": "Change overview bar",
    "diff.noSelection": "No diff selected",
    "diff.pickVersions": "Select versions to compare.",
    "diff.identical": "Both versions are identical.",
    "diff.bothEmpty": "Both versions are empty.",
    "diff.noChangedBlocks": "Both versions are identical — no changed blocks detected.",
    "diff.diff2htmlMissing": "diff2html assets not loaded. Run scripts/fetch_vendor.sh.",
    "diff.emptyCell": "(empty)",
    "diff.expandUnchanged": "Show unchanged content",
    "diff.rendering": "Rendering…",
    "diff.statBlocksAdded": "+{n} blk",
    "diff.statBlocksModified": "~{n} blk",
    "diff.statBlocksRemoved": "-{n} blk",
    "diff.statLinesRemoved": "-{n} lines",
    "diff.baseCol": "Base",
    "diff.targetCol": "Target",
    "diff.baseHeader": "Base · {ref}",
    "diff.targetHeader": "Target · {ref}",
    "diff.badgeRemoved": "- Removed · {kind}",
    "diff.badgeModified": "~ Modified · {kind}",
    "diff.badgeModBefore": "~ Before · {kind}",
    "diff.badgeModAfter": "~ After · {kind}",
    "diff.statusAdded": "+ Added",
    "diff.statusModified": "~ Modified",
    "diff.statusRemoved": "- Removed",
    "diff.kindMermaid": "Mermaid",
    "diff.kindTable": "Table",
    "diff.kindCode": "Code",
    "diff.kindHeading": "Heading",
    "diff.kindContent": "Paragraph",
    "diff.refWorking": "WORKING",
    "diff.refPrevDisk": "PREV_DISK",
    "diff.refEmpty": "EMPTY",
    "modal.commitTitle": "Commit to Git",
    "modal.commitMsgLabel": "Commit message",
    "modal.commitMsgPlaceholder": "e.g., docs: add Linux virtual memory page table notes and Mermaid diagram",
    "modal.commitScopeCurrent": "Current file only",
    "modal.commitScopeAll": "All changes",
    "modal.commitConfirm": "Commit",
    "modal.commitDefaultMsg": "docs: update {path}",
    "modal.commitEmptyError": "Please enter a commit message",
    "modal.newFileTitle": "New Markdown Document",
    "modal.newFilePathLabel": "Relative path (.md appended automatically)",
    "modal.newFilePathPlaceholder": "e.g., sched/cfs-notes.md",
    "modal.newFileConfirm": "Create & Open",
    "modal.newFileEmptyError": "Please enter a file name or relative path",
    "confirm.switchDirty": "You have unsaved changes in {path}. Switch anyway?",
    "banner.saveConflict": "Save conflict: this file was modified on disk (e.g. by an external AI edit).",
    "banner.externalReloaded": "External update detected {summary}. Content reloaded.",
    "banner.externalDirty": "External update detected {summary}, but you have unsaved edits. Not overwritten.",
    "banner.viewExternal": "View changes",
    "banner.compareLatest": "Compare latest",
    "banner.compareHead": "Compare HEAD",
    "banner.discardAndLoad": "Discard local & reload",
    "banner.forceOverwrite": "Overwrite disk",
    "banner.keepLocal": "Keep local",
    "banner.diffSummary": "(+{added} / -{removed} lines)",
    "toast.saved": "Saved to disk",
    "toast.alreadySaved": "Already saved",
    "toast.loadedDiskLatest": "Loaded latest version from disk",
    "toast.loadedExternalLatest": "Loaded latest external version",
    "toast.gitInitialized": "Initialized Git repository",
    "toast.committed": "Committed {sha}: {msg}",
    "toast.created": "Created {path}",
    "toast.initFailed": "Initialization failed: {msg}",
    "err.requestFailed": "Request failed ({status})",
  },
};

let currentLang = "en";

export function detectInitialLang() {
  const saved = localStorage.getItem(STORAGE_KEY);
  if (saved === "zh" || saved === "en") {
    return saved;
  }
  const browserLang = (navigator.languages && navigator.languages[0]) || navigator.language || "en";
  return browserLang.toLowerCase().startsWith("zh") ? "zh" : "en";
}

export function getLang() {
  return currentLang;
}

export function t(key, vars = {}) {
  const table = MESSAGES[currentLang] || MESSAGES.en;
  const fallback = MESSAGES.en[key];
  let str = table[key] !== undefined ? table[key] : (fallback !== undefined ? fallback : key);
  for (const [k, v] of Object.entries(vars)) {
    str = str.replaceAll(`{${k}}`, String(v));
  }
  return str;
}

export function applyDomTranslations(root = document) {
  root.querySelectorAll("[data-i18n]").forEach((node) => {
    node.textContent = t(node.dataset.i18n);
  });
  root.querySelectorAll("[data-i18n-placeholder]").forEach((node) => {
    node.setAttribute("placeholder", t(node.dataset.i18nPlaceholder));
  });
  root.querySelectorAll("[data-i18n-title]").forEach((node) => {
    node.setAttribute("title", t(node.dataset.i18nTitle));
  });
  root.querySelectorAll("[data-i18n-aria]").forEach((node) => {
    node.setAttribute("aria-label", t(node.dataset.i18nAria));
  });
  const langBtn = document.getElementById("btn-lang");
  if (langBtn) {
    langBtn.textContent = currentLang === "zh" ? "EN" : "中文";
  }
}

export function setLang(lang) {
  currentLang = lang === "zh" ? "zh" : "en";
  localStorage.setItem(STORAGE_KEY, currentLang);
  document.documentElement.lang = currentLang === "zh" ? "zh-CN" : "en";
  document.title = t("page.title");
  applyDomTranslations(document);
  return currentLang;
}
