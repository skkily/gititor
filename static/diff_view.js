/**
 * Visual (Side-by-Side Split / Inline block-level with rendered Mermaid & tables)
 * and Code (diff2html) Diff controller, plus VS Code-style wide Change Overview Progress Bar.
 */

import { t } from "/i18n.js";
import { rewriteLocalAssets } from "/assets.js";

const KIND_KEYS = {
  mermaid: "diff.kindMermaid",
  table: "diff.kindTable",
  code: "diff.kindCode",
  heading: "diff.kindHeading",
  content: "diff.kindContent",
};

const STATUS_KEYS = {
  added: "diff.statusAdded",
  modified: "diff.statusModified",
  removed: "diff.statusRemoved",
};

const REF_KEYS = {
  WORKING: "diff.refWorking",
  PREV_DISK: "diff.refPrevDisk",
  EMPTY: "diff.refEmpty",
};

function getKindLabel(kind) {
  return t(KIND_KEYS[kind] || "diff.kindContent");
}

function getStatusLabel(status) {
  return t(STATUS_KEYS[status] || status);
}

export function formatRefLabel(ref) {
  if (!ref) return "";
  if (REF_KEYS[ref]) return t(REF_KEYS[ref]);
  if (ref.length > 10 && /^[0-9a-f]+$/i.test(ref)) {
    return ref.slice(0, 7);
  }
  return ref;
}

const DASH_THEMATIC_BREAK_RE = /^([ \t]{0,3})-{3,}[ \t]*$/;
const ORDERED_LIST_START_RE = /^([ \t]{0,3})(\d{1,9})([.)])([ \t]+|$)/;

export function prepareFragmentForPreview(markdown, { allowFrontMatter = false, listStart = null } = {}) {
  if (!markdown) return markdown;
  const lines = String(markdown).split(/\r?\n/);
  const firstIdx = lines.findIndex((line) => line.trim().length > 0);
  if (firstIdx < 0) return markdown;

  let changed = false;
  if (!allowFrontMatter) {
    const hrMatch = lines[firstIdx].match(DASH_THEMATIC_BREAK_RE);
    if (hrMatch) {
      // Render-only rewrite: '***' renders as the exact same <hr> without triggering Lute YAML front matter.
      lines[firstIdx] = `${hrMatch[1]}***`;
      changed = true;
    }
  }

  if (listStart != null && listStart > 1) {
    const olMatch = lines[firstIdx].match(ORDERED_LIST_START_RE);
    if (olMatch && Number(olMatch[2]) !== listStart) {
      // Render-only rewrite: preserve continuous <ol start="N"> numbering for auto-numbered items.
      lines[firstIdx] = lines[firstIdx].replace(
        ORDERED_LIST_START_RE,
        `${olMatch[1]}${listStart}${olMatch[3]}${olMatch[4]}`
      );
      changed = true;
    }
  }

  return changed ? lines.join("\n") : markdown;
}

function makePreviewText(raw) {
  if (!raw) return "";
  const lines = String(raw)
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);
  if (lines.length === 0) return "";
  const first = lines[0];
  return first.length > 60 ? `${first.slice(0, 59)}…` : first;
}

function getPreviewOptions(theme) {
  const isDark = theme === "dark";
  return {
    cdn: "/vendor/vditor",
    mode: isDark ? "dark" : "light",
    theme: {
      current: isDark ? "dark" : "light",
      path: "/vendor/vditor/dist/css/content-theme",
    },
    hljs: {
      style: isDark ? "github-dark" : "github",
      lineNumber: true,
    },
    math: {
      engine: "KaTeX",
    },
    markdown: {
      toc: false,
      mark: true,
      footnotes: true,
      autoSpace: true,
    },
  };
}

// Yield at section boundaries inside very large runs, without adding diff cards.
// Keep Markdown with cross-section references, raw HTML or display math intact.
function renderSections(item, source) {
  if (item.md.length < 24000 || /^ *(?:\[.+?\]:|<|\$\$)/m.test(item.md)) return [item];
  const plainProse = !/^(?:[ \t>#|`~*+-]|\d+[.)]\s)/m.test(item.md);
  const lines = item.md.split("\n");
  const sections = [];
  let start = 0, size = 0;
  for (let i = 0; i <= lines.length; i++) {
    if (i === lines.length ||
        (size >= 11000 && !lines[i - 1].trim() && lines[i].trim() &&
         (plainProse || source.headings.has(item.start + i)))) {
      const el = start ? item.el.cloneNode(false) : item.el;
      if (start) sections.at(-1).el.after(el);
      sections.push({
        ...item, el, md: lines.slice(start, i).join("\n"), start: item.start + start,
        allowFrontMatter: !start && item.allowFrontMatter, listStart: start ? null : item.listStart,
      });
      size = 0;
      start = i;
    }
    size += lines[i]?.length || 0;
  }
  return sections;
}

export class DiffViewController {
  constructor(review) {
    this.review = review;
    this.visualContainer = document.getElementById("diff-visual-container");
    this.codeContainer = document.getElementById("diff-code-container");
    this.scrollArea = document.getElementById("diff-scroll-area");
    this.loadingEl = document.getElementById("diff-loading");
    this.refSummaryEl = document.getElementById("diff-ref-summary");
    this.statsEl = document.getElementById("diff-stats");
    this.navCounterEl = document.getElementById("diff-nav-counter");
    this.prevBtn = document.getElementById("btn-diff-prev");
    this.nextBtn = document.getElementById("btn-diff-next");

    this.overviewBar = document.getElementById("diff-overview-bar");
    this.overviewTrack = document.getElementById("overview-track");
    this.overviewViewport = document.getElementById("overview-viewport");
    this.overviewMarkers = document.getElementById("overview-markers");
    this.overviewTooltip = document.getElementById("overview-tooltip");

    this.renderSeq = 0;
    this.changeItems = [];
    this.markerEls = [];
    this.activeChangeIdx = -1;
    this.lastDiffData = null;
    this.lastOptions = null;

    this._overviewRaf = 0;
    this._viewportRaf = 0;
    this._isScrubbing = false;

    this.prevBtn.addEventListener("click", () => this.stepChange(-1));
    this.nextBtn.addEventListener("click", () => this.stepChange(1));

    this._bindOverviewEvents();
  }

  _bindOverviewEvents() {
    this.scrollArea.addEventListener(
      "scroll",
      () => {
        if (this._viewportRaf) return;
        this._viewportRaf = requestAnimationFrame(() => {
          this._viewportRaf = 0;
          this.updateOverviewViewport();
        });
      },
      { passive: true }
    );

    if (typeof ResizeObserver !== "undefined") {
      this._resizeObserver = new ResizeObserver(() => {
        this.scheduleOverviewRefresh();
      });
      this._resizeObserver.observe(this.scrollArea);
      this._resizeObserver.observe(this.visualContainer);
      this._resizeObserver.observe(this.codeContainer);
    }

    const scrubTo = (clientY) => {
      const rect = this.overviewTrack.getBoundingClientRect();
      if (rect.height <= 0) return;
      const ratio = Math.max(0, Math.min(1, (clientY - rect.top) / rect.height));
      const maxScroll = Math.max(0, this.scrollArea.scrollHeight - this.scrollArea.clientHeight);
      const target = ratio * this.scrollArea.scrollHeight - this.scrollArea.clientHeight * 0.5;
      this.scrollArea.scrollTop = Math.max(0, Math.min(maxScroll, target));
    };

    this.overviewTrack.addEventListener("pointerdown", (e) => {
      if (e.target.closest(".overview-marker")) return;
      if (e.button !== 0) return;
      this._isScrubbing = true;
      this.overviewTrack.setPointerCapture?.(e.pointerId);
      scrubTo(e.clientY);
    });

    this.overviewTrack.addEventListener("pointermove", (e) => {
      if (!this._isScrubbing) return;
      scrubTo(e.clientY);
    });

    const endScrub = (e) => {
      if (!this._isScrubbing) return;
      this._isScrubbing = false;
      try {
        this.overviewTrack.releasePointerCapture?.(e.pointerId);
      } catch {
        // Ignore release errors if pointer capture was already cleared.
      }
    };
    this.overviewTrack.addEventListener("pointerup", endScrub);
    this.overviewTrack.addEventListener("pointercancel", endScrub);
  }

  scheduleOverviewRefresh() {
    if (this._overviewRaf) return;
    this._overviewRaf = requestAnimationFrame(() => {
      this._overviewRaf = 0;
      this.updateOverviewViewport();
      this.renderOverviewMarkers();
    });
  }

  updateOverviewViewport() {
    const trackH = this.overviewTrack.clientHeight;
    const scrollH = this.scrollArea.scrollHeight;
    const clientH = this.scrollArea.clientHeight;
    if (trackH <= 0 || scrollH <= 0) {
      this.overviewViewport.style.display = "none";
      return;
    }
    if (scrollH <= clientH + 1) {
      this.overviewViewport.style.display = "block";
      this.overviewViewport.style.top = "0px";
      this.overviewViewport.style.height = `${trackH}px`;
      return;
    }
    const topPx = (this.scrollArea.scrollTop / scrollH) * trackH;
    const heightPx = Math.max(16, (clientH / scrollH) * trackH);
    const clampedTop = Math.max(0, Math.min(trackH - heightPx, topPx));
    this.overviewViewport.style.display = "block";
    this.overviewViewport.style.top = `${clampedTop}px`;
    this.overviewViewport.style.height = `${heightPx}px`;
  }

  _showTooltip(item, markerEl) {
    const showKind = item.status !== "added" && item.kind;
    const badgeText = `${getStatusLabel(item.status)}${showKind ? ` · ${getKindLabel(item.kind)}` : ""}`;
    this.overviewTooltip.innerHTML = "";

    const badge = document.createElement("div");
    badge.className = `ov-tip-badge tip-${item.status}`;
    badge.textContent = badgeText;
    this.overviewTooltip.appendChild(badge);

    if (item.headingContext && item.headingContext !== item.preview) {
      const ctx = document.createElement("div");
      ctx.className = "ov-tip-ctx";
      ctx.textContent = item.headingContext;
      this.overviewTooltip.appendChild(ctx);
    }

    if (item.preview) {
      const prev = document.createElement("div");
      prev.className = "ov-tip-preview";
      prev.textContent = item.preview;
      this.overviewTooltip.appendChild(prev);
    }

    this.overviewTooltip.classList.remove("hidden");

    const markerRect = markerEl.getBoundingClientRect();
    const barRect = this.overviewBar.getBoundingClientRect();
    const tipRect = this.overviewTooltip.getBoundingClientRect();

    let top = markerRect.top + markerRect.height / 2 - tipRect.height / 2;
    top = Math.max(8, Math.min(window.innerHeight - tipRect.height - 8, top));
    const left = Math.max(8, barRect.left - tipRect.width - 8);

    this.overviewTooltip.style.top = `${top}px`;
    this.overviewTooltip.style.left = `${left}px`;
  }

  _hideTooltip() {
    this.overviewTooltip.classList.add("hidden");
  }

  renderOverviewMarkers() {
    this.overviewMarkers.innerHTML = "";
    this.markerEls = [];

    const trackH = this.overviewTrack.clientHeight;
    const scrollH = this.scrollArea.scrollHeight;
    if (trackH <= 0 || scrollH <= 0 || this.changeItems.length === 0) {
      return;
    }

    const scrollRect = this.scrollArea.getBoundingClientRect();
    const scrollTop = this.scrollArea.scrollTop;
    const frag = document.createDocumentFragment();

    this.changeItems.forEach((item, idx) => {
      if (!item.el || !item.el.isConnected) {
        this.markerEls.push(null);
        return;
      }
      const startRect = item.el.getBoundingClientRect();
      const endEl = item.endEl && item.endEl.isConnected ? item.endEl : item.el;
      const endRect = endEl.getBoundingClientRect();

      const relTop = startRect.top - scrollRect.top + scrollTop;
      const relBottom = endRect.bottom - scrollRect.top + scrollTop;
      const rawTop = (relTop / scrollH) * trackH;
      const rawHeight = ((relBottom - relTop) / scrollH) * trackH;

      const minHeight = 8;
      const height = Math.max(minHeight, Math.min(trackH, rawHeight));
      const top = Math.max(0, Math.min(trackH - height, rawTop));

      const marker = document.createElement("div");
      marker.className = `overview-marker mk-${item.status}${idx === this.activeChangeIdx ? " active" : ""}`;
      marker.style.top = `${top}px`;
      marker.style.height = `${height}px`;
      marker.dataset.index = String(idx);

      marker.addEventListener("click", (e) => {
        e.stopPropagation();
        this.focusChange(idx);
      });
      marker.addEventListener("mouseenter", () => this._showTooltip(item, marker));
      marker.addEventListener("mouseleave", () => this._hideTooltip());

      frag.appendChild(marker);
      this.markerEls.push(marker);
    });

    this.overviewMarkers.appendChild(frag);
  }

  _updateNavUI() {
    const total = this.changeItems.length;
    if (total === 0) {
      this.navCounterEl.textContent = "0 / 0";
      this.prevBtn.disabled = true;
      this.nextBtn.disabled = true;
      return;
    }
    const displayIdx = this.activeChangeIdx >= 0 ? this.activeChangeIdx + 1 : 0;
    this.navCounterEl.textContent = `${displayIdx} / ${total}`;
    this.prevBtn.disabled = false;
    this.nextBtn.disabled = false;
  }

  focusChange(idx) {
    const total = this.changeItems.length;
    if (total === 0) return;

    const prevItem = this.changeItems[this.activeChangeIdx];
    if (prevItem && prevItem.el) {
      prevItem.el.classList.remove("diff-focused");
    }
    if (this.markerEls[this.activeChangeIdx]) {
      this.markerEls[this.activeChangeIdx].classList.remove("active");
    }

    const normalized = ((idx % total) + total) % total;
    this.activeChangeIdx = normalized;

    const item = this.changeItems[normalized];
    if (item && item.el) {
      item.el.classList.add("diff-focused");
      const headerHeight = this.visualContainer.querySelector(".diff-split-header")?.offsetHeight || 0;
      if (item.el.offsetHeight + headerHeight > this.scrollArea.clientHeight) {
        // Start long additions below the sticky split header.
        const offset = item.el.getBoundingClientRect().top - this.scrollArea.getBoundingClientRect().top;
        this.scrollArea.scrollTo({ top: this.scrollArea.scrollTop + offset - headerHeight - 8, behavior: "smooth" });
      } else {
        item.el.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    }
    if (this.markerEls[normalized]) {
      this.markerEls[normalized].classList.add("active");
    }
    this._updateNavUI();
  }

  stepChange(delta) {
    const total = this.changeItems.length;
    if (total === 0) return;
    if (this.activeChangeIdx < 0) {
      this.focusChange(delta >= 0 ? 0 : total - 1);
    } else {
      this.focusChange(this.activeChangeIdx + delta);
    }
  }

  // Switching back fetches a fresh comparison. Release the previous DOM,
  // source indexes and marker callbacks before mounting another view.
  release() {
    this.renderSeq++;
    this.review.release();
    this.lastDiffData = null;
    this.changeItems = [];
    this.markerEls = [];
    this.overviewMarkers.replaceChildren();
    this.visualContainer.replaceChildren();
    this.codeContainer.replaceChildren();
    this.loadingEl.classList.add("hidden");
    this._hideTooltip();
  }

  async renderDiff(diffData, options = {}) {
    const seq = ++this.renderSeq;
    const mode = options.mode || "visual";
    const visualLayout = options.visualLayout || "inline";
    const onlyChanges = Boolean(options.onlyChanges);
    const codeFormat = options.codeFormat || "side-by-side";
    const theme = options.theme || "light";

    this.lastDiffData = diffData;
    this.lastOptions = { mode, visualLayout, onlyChanges, codeFormat, theme };
    this.changeItems = [];
    this.markerEls = [];
    this.activeChangeIdx = -1;
    this._hideTooltip();

    if (!diffData) {
      this.refSummaryEl.textContent = t("diff.noSelection");
      this.statsEl.innerHTML = "";
      this.visualContainer.innerHTML = `<div class="diff-empty">${t("diff.pickVersions")}</div>`;
      this.codeContainer.innerHTML = "";
      this._updateNavUI();
      this.scheduleOverviewRefresh();
      return;
    }

    this.refSummaryEl.textContent = `${formatRefLabel(diffData.baseRef)} → ${formatRefLabel(diffData.targetRef)}`;
    const st = diffData.stats || {};
    this.statsEl.innerHTML = [
      `<span class="stat-add">${t("diff.statBlocksAdded", { n: st.addedBlocks || 0 })}</span>`,
      `<span class="stat-mod">${t("diff.statBlocksModified", { n: st.modifiedBlocks || 0 })}</span>`,
      `<span class="stat-del">${t("diff.statBlocksRemoved", { n: st.removedBlocks || 0 })}</span>`,
      `<span class="divider-v" style="height:12px"></span>`,
      `<span class="stat-add">+${st.addedLines || 0}</span>`,
      `<span class="stat-del">${t("diff.statLinesRemoved", { n: st.removedLines || 0 })}</span>`,
    ].join("");

    if (mode === "code") {
      this.visualContainer.classList.add("hidden");
      this.codeContainer.classList.remove("hidden");
      this.loadingEl.classList.add("hidden");
      this._renderCodeDiff(diffData, codeFormat);
      return;
    }

    this.codeContainer.classList.add("hidden");
    this.visualContainer.classList.remove("hidden");
    await this._renderVisualDiff(diffData, onlyChanges, visualLayout, theme, seq);
  }

  _collectCodeDiffChanges(codeFormat) {
    const items = [];
    const hasCls = (tr, cls) => Boolean(tr && (tr.classList.contains(cls) || tr.querySelector(`.${cls}`)));

    if (codeFormat === "side-by-side") {
      const sideTables = this.codeContainer.querySelectorAll(".d2h-file-side-diff tbody");
      if (sideTables.length >= 2) {
        const leftRows = Array.from(sideTables[0].querySelectorAll("tr"));
        const rightRows = Array.from(sideTables[1].querySelectorAll("tr"));
        const len = Math.max(leftRows.length, rightRows.length);
        let group = null;

        const flush = () => {
          if (!group) return;
          const status = group.hasDel && group.hasIns ? "modified" : group.hasIns ? "added" : "removed";
          const sampleRow = status === "removed" ? group.firstLeft : group.firstRight || group.firstLeft;
          const preview = makePreviewText(sampleRow?.querySelector(".d2h-code-line-ctn")?.textContent || "");
          items.push({
            el: group.firstLeft || group.firstRight,
            endEl: group.lastLeft || group.lastRight,
            status,
            kind: "code",
            headingContext: group.hunk || "",
            preview,
          });
          group = null;
        };

        let curHunk = "";
        for (let i = 0; i < len; i += 1) {
          const l = leftRows[i];
          const r = rightRows[i];
          if (hasCls(l, "d2h-info") || hasCls(r, "d2h-info")) {
            flush();
            curHunk = makePreviewText((l || r).textContent);
            continue;
          }
          const isDel = hasCls(l, "d2h-del");
          const isIns = hasCls(r, "d2h-ins");
          if (isDel || isIns) {
            if (!group) {
              group = {
                firstLeft: l || r,
                lastLeft: l || r,
                firstRight: r || l,
                lastRight: r || l,
                hasDel: isDel,
                hasIns: isIns,
                hunk: curHunk,
              };
            } else {
              group.lastLeft = l || r;
              group.lastRight = r || l;
              group.hasDel = group.hasDel || isDel;
              group.hasIns = group.hasIns || isIns;
            }
          } else {
            flush();
          }
        }
        flush();
      }
    } else {
      const rows = Array.from(this.codeContainer.querySelectorAll(".d2h-diff-tbody tr"));
      let group = null;
      let curHunk = "";

      const flush = () => {
        if (!group) return;
        const status = group.hasDel && group.hasIns ? "modified" : group.hasIns ? "added" : "removed";
        const preview = makePreviewText(group.first.querySelector(".d2h-code-line-ctn")?.textContent || "");
        items.push({
          el: group.first,
          endEl: group.last,
          status,
          kind: "code",
          headingContext: group.hunk || "",
          preview,
        });
        group = null;
      };

      for (const tr of rows) {
        if (hasCls(tr, "d2h-info")) {
          flush();
          curHunk = makePreviewText(tr.textContent);
          continue;
        }
        const isDel = hasCls(tr, "d2h-del");
        const isIns = hasCls(tr, "d2h-ins");
        if (isDel || isIns) {
          if (!group) {
            group = { first: tr, last: tr, hasDel: isDel, hasIns: isIns, hunk: curHunk };
          } else {
            group.last = tr;
            group.hasDel = group.hasDel || isDel;
            group.hasIns = group.hasIns || isIns;
          }
        } else {
          flush();
        }
      }
      flush();
    }

    if (items.length === 0) {
      const infoRows = Array.from(this.codeContainer.querySelectorAll("tr.d2h-info"));
      for (const tr of infoRows) {
        items.push({
          el: tr,
          endEl: tr,
          status: "modified",
          kind: "code",
          headingContext: "",
          preview: makePreviewText(tr.textContent),
        });
      }
    }

    return items;
  }

  _renderCodeDiff(diffData, codeFormat) {
    if (!diffData.unifiedDiff || !diffData.unifiedDiff.trim()) {
      this.codeContainer.innerHTML = `<div class="diff-empty">${t("diff.identical")}</div>`;
      this._updateNavUI();
      this.scheduleOverviewRefresh();
      return;
    }

    if (!window.Diff2Html || typeof window.Diff2Html.html !== "function") {
      this.codeContainer.innerHTML = `<div class="diff-empty">${t("diff.diff2htmlMissing")}</div>`;
      this._updateNavUI();
      this.scheduleOverviewRefresh();
      return;
    }

    const html = window.Diff2Html.html(diffData.unifiedDiff, {
      drawFileList: false,
      matching: "lines",
      outputFormat: codeFormat,
    });
    this.codeContainer.innerHTML = html;

    this.changeItems = this._collectCodeDiffChanges(codeFormat);
    this._updateNavUI();
    this.scheduleOverviewRefresh();
  }

  async _renderMarkdownInto(
    el,
    markdown,
    previewOpts,
    seq,
    { allowFrontMatter = false, listStart = null, docPath = "", ref = "WORKING" } = {}
  ) {
    if (seq !== this.renderSeq) return;
    if (!markdown || !markdown.trim()) {
      el.innerHTML = `<span style="color:var(--text-subtle);font-style:italic">${t("diff.emptyCell")}</span>`;
      return;
    }
    const renderMd = prepareFragmentForPreview(markdown, { allowFrontMatter, listStart });
    try {
      await window.Vditor.preview(el, renderMd, previewOpts);
      if (seq === this.renderSeq && docPath) {
        rewriteLocalAssets(el, docPath, ref, { onLoad: () => this.scheduleOverviewRefresh() });
      }
    } catch (err) {
      el.textContent = markdown;
      console.warn("Vditor.preview failed for block:", err);
    }
  }

  _linkHorizontalScroll(elA, elB) {
    let syncing = false;
    const sync = (src, dst) => {
      if (syncing) return;
      syncing = true;
      dst.scrollLeft = src.scrollLeft;
      syncing = false;
    };
    elA.addEventListener("scroll", () => sync(elA, elB), { passive: true });
    elB.addEventListener("scroll", () => sync(elB, elA), { passive: true });
  }

  _createSplitHeader(baseRef, targetRef) {
    const header = document.createElement("div");
    header.className = "diff-split-header";

    const left = document.createElement("div");
    left.className = "diff-split-header-cell hdr-old";
    left.textContent = t("diff.baseHeader", { ref: formatRefLabel(baseRef) });

    const right = document.createElement("div");
    right.className = "diff-split-header-cell hdr-new";
    right.textContent = t("diff.targetHeader", { ref: formatRefLabel(targetRef) });

    header.appendChild(left);
    header.appendChild(right);
    return header;
  }

  _createSplitCellHeader(text, headingContext, cls) {
    const header = document.createElement("div");
    header.className = `split-cell-header ${cls}`;
    const badge = document.createElement("span");
    badge.className = "diff-badge";
    badge.textContent = text;
    const ctx = document.createElement("span");
    ctx.className = "diff-context";
    ctx.textContent = headingContext || "";
    header.appendChild(badge);
    header.appendChild(ctx);
    return header;
  }

  _createSplitRow(block) {
    const row = document.createElement("div");
    row.className = `diff-split-row diff-${block.status}`;
    row.dataset.blockId = block.id || "";

    const kindLabel = getKindLabel(block.kind);
    const leftCell = document.createElement("div");
    leftCell.className = "split-cell";
    const rightCell = document.createElement("div");
    rightCell.className = "split-cell";

    const targets = [];

    if (block.status === "unchanged") {
      const leftBody = document.createElement("div");
      leftBody.className = "split-cell-body vditor-reset";
      const rightBody = document.createElement("div");
      rightBody.className = "split-cell-body vditor-reset";
      leftCell.appendChild(leftBody);
      rightCell.appendChild(rightBody);

      // Either side can contain diagrams with unique SVG IDs and async rendering.
      targets.push({
        el: leftBody,
        md: block.oldText,
        allowFrontMatter: block.oldStartLine === 1,
        listStart: block.oldListStart ?? null,
      });
      targets.push({
        el: rightBody,
        md: block.newText,
        allowFrontMatter: block.newStartLine === 1,
        listStart: block.newListStart ?? null,
      });
    } else if (block.status === "added") {
      leftCell.classList.add("split-cell-empty");
      rightCell.classList.add("split-cell-added");
      rightCell.appendChild(this._createSplitCellHeader(t("diff.statusAdded"), "", "hdr-added"));
      const rightBody = document.createElement("div");
      rightBody.className = "split-cell-body vditor-reset";
      rightCell.appendChild(rightBody);
      targets.push({
        el: rightBody,
        md: block.newText,
        allowFrontMatter: block.newStartLine === 1,
        listStart: block.newListStart ?? null,
      });
    } else if (block.status === "removed") {
      leftCell.classList.add("split-cell-removed");
      leftCell.appendChild(this._createSplitCellHeader(t("diff.badgeRemoved", { kind: kindLabel }), block.headingContext, "hdr-removed"));
      const leftBody = document.createElement("div");
      leftBody.className = "split-cell-body vditor-reset";
      leftCell.appendChild(leftBody);
      rightCell.classList.add("split-cell-empty");
      targets.push({
        el: leftBody,
        md: block.oldText,
        allowFrontMatter: block.oldStartLine === 1,
        listStart: block.oldListStart ?? null,
      });
    } else {
      // modified
      leftCell.classList.add("split-cell-removed");
      leftCell.appendChild(this._createSplitCellHeader(t("diff.badgeModBefore", { kind: kindLabel }), block.headingContext, "hdr-mod-old"));
      const leftBody = document.createElement("div");
      leftBody.className = "split-cell-body vditor-reset";
      leftCell.appendChild(leftBody);

      rightCell.classList.add("split-cell-added");
      rightCell.appendChild(this._createSplitCellHeader(t("diff.badgeModAfter", { kind: kindLabel }), block.headingContext, "hdr-mod-new"));
      const rightBody = document.createElement("div");
      rightBody.className = "split-cell-body vditor-reset";
      rightCell.appendChild(rightBody);

      targets.push({
        el: leftBody,
        md: block.oldText,
        allowFrontMatter: block.oldStartLine === 1,
        listStart: block.oldListStart ?? null,
      });
      targets.push({
        el: rightBody,
        md: block.newText,
        allowFrontMatter: block.newStartLine === 1,
        listStart: block.newListStart ?? null,
      });
      this._linkHorizontalScroll(leftBody, rightBody);
    }

    row.appendChild(leftCell);
    row.appendChild(rightCell);
    return { el: row, targets };
  }

  _createBlockCard(block) {
    const card = document.createElement("div");
    card.className = `diff-block diff-${block.status}`;
    card.dataset.blockId = block.id || "";

    const kindLabel = getKindLabel(block.kind);
    if (block.status === "unchanged") {
      const body = document.createElement("div");
      body.className = "diff-block-body vditor-reset";
      card.appendChild(body);
      return {
        el: card,
        targets: [{
          el: body,
          md: block.newText,
          allowFrontMatter: block.newStartLine === 1,
          listStart: block.newListStart ?? null,
        }],
      };
    }

    const header = document.createElement("div");
    header.className = "diff-block-header";
    const badge = document.createElement("span");
    badge.className = "diff-badge";
    if (block.status === "added") badge.textContent = t("diff.statusAdded");
    else if (block.status === "removed") badge.textContent = t("diff.badgeRemoved", { kind: kindLabel });
    else badge.textContent = t("diff.badgeModified", { kind: kindLabel });

    const ctx = document.createElement("span");
    ctx.className = "diff-context";
    ctx.textContent = block.status === "added" ? "" : block.headingContext || "";
    header.appendChild(badge);
    header.appendChild(ctx);
    card.appendChild(header);

    if (block.status === "modified") {
      const sbs = document.createElement("div");
      sbs.className = "diff-side-by-side";

      const oldCol = document.createElement("div");
      oldCol.className = "diff-side-col col-old";
      const oldLabel = document.createElement("div");
      oldLabel.className = "diff-col-label";
      oldLabel.textContent = t("diff.baseCol");
      const oldBody = document.createElement("div");
      oldBody.className = "diff-col-content vditor-reset";
      oldCol.appendChild(oldLabel);
      oldCol.appendChild(oldBody);

      const newCol = document.createElement("div");
      newCol.className = "diff-side-col col-new";
      const newLabel = document.createElement("div");
      newLabel.className = "diff-col-label";
      newLabel.textContent = t("diff.targetCol");
      const newBody = document.createElement("div");
      newBody.className = "diff-col-content vditor-reset";
      newCol.appendChild(newLabel);
      newCol.appendChild(newBody);

      sbs.appendChild(oldCol);
      sbs.appendChild(newCol);
      card.appendChild(sbs);
      this._linkHorizontalScroll(oldBody, newBody);

      return {
        el: card,
        targets: [
          {
            el: oldBody,
            md: block.oldText,
            allowFrontMatter: block.oldStartLine === 1,
            listStart: block.oldListStart ?? null,
          },
          {
            el: newBody,
            md: block.newText,
            allowFrontMatter: block.newStartLine === 1,
            listStart: block.newListStart ?? null,
          },
        ],
      };
    }

    const body = document.createElement("div");
    body.className = "diff-block-body vditor-reset";
    card.appendChild(body);
    const md = block.status === "removed" ? block.oldText : block.newText;
    const allowFrontMatter = block.status === "removed" ? block.oldStartLine === 1 : block.newStartLine === 1;
    const listStart = block.status === "removed" ? (block.oldListStart ?? null) : (block.newListStart ?? null);
    return { el: card, targets: [{ el: body, md, allowFrontMatter, listStart }] };
  }

  async _processRenderQueue(renderQueue, previewOpts, seq) {
    let start = performance.now();
    for (const item of renderQueue) {
      if (performance.now() - start >= 14) {
        await new Promise(resolve => setTimeout(resolve, 0));
        start = performance.now();
      }
      if (seq !== this.renderSeq) {
        return;
      }
      await this._renderMarkdownInto(item.el, item.md, previewOpts, seq, {
        allowFrontMatter: Boolean(item.allowFrontMatter),
        listStart: item.listStart ?? null,
        docPath: item.docPath || "",
        ref: item.ref || "WORKING",
      });
      if (seq !== this.renderSeq) {
        return;
      }
      this.review.index(item);
    }
    this.review.finish();
    this.scheduleOverviewRefresh();
  }

  async _renderVisualDiff(diffData, onlyChanges, visualLayout, theme, seq) {
    const blocks = diffData.blockDiff?.blocks || [];
    const totalChanges = diffData.stats?.totalChanges || 0;
    const isSplit = visualLayout === "split";

    this.visualContainer.classList.toggle("layout-split", isSplit);
    this.visualContainer.innerHTML = "";
    this.review.begin(diffData, isSplit);

    if (blocks.length === 0) {
      this.loadingEl.classList.add("hidden");
      this.visualContainer.innerHTML = `<div class="diff-empty">${t("diff.bothEmpty")}</div>`;
      this._updateNavUI();
      this.scheduleOverviewRefresh();
      return;
    }

    if (totalChanges === 0 && onlyChanges) {
      this.loadingEl.classList.add("hidden");
      this.visualContainer.innerHTML = `<div class="diff-empty">${t("diff.noChangedBlocks")}</div>`;
      this._updateNavUI();
      this.scheduleOverviewRefresh();
      return;
    }

    const previewOpts = getPreviewOptions(theme);
    const renderQueue = [];
    const frag = document.createDocumentFragment();
    const changeItems = [];

    if (isSplit) {
      frag.appendChild(this._createSplitHeader(diffData.baseRef, diffData.targetRef));
    }

    const buildNode = (blk) => {
      const built = isSplit ? this._createSplitRow(blk) : this._createBlockCard(blk);
      const columns = built.targets.map((item, idx) => {
        item.old = blk.status === "removed" || (built.targets.length === 2 && idx === 0);
        item.start = item.old ? blk.oldStartLine : blk.newStartLine;
        item.docPath = diffData.path;
        item.ref = item.old ? diffData.baseRef : diffData.targetRef;
        return renderSections(item, item.old ? this.review.base : this.review.target);
      });
      // Alternate columns so both sides become readable at the same time.
      built.targets = [];
      for (let i = 0; columns.some(parts => i < parts.length); i++) {
        for (const parts of columns) if (parts[i]) built.targets.push(parts[i]);
      }
      return built;
    };

    for (const blk of blocks) {
      if (onlyChanges && blk.status === "unchanged") {
        const wrapper = document.createElement("div");
        wrapper.className = "collapsed-group";
        const btn = document.createElement("button");
        btn.className = "collapsed-btn";
        btn.textContent = t("diff.expandUnchanged");
        btn.addEventListener("click", async () => {
          btn.disabled = true;
          btn.textContent = t("diff.rendering");
          const built = buildNode(blk);
          wrapper.replaceWith(built.el);
          await this._processRenderQueue(built.targets, previewOpts, seq);
          this.scheduleOverviewRefresh();
        });
        wrapper.appendChild(btn);
        frag.appendChild(wrapper);
        continue;
      }

      const built = buildNode(blk);
      frag.appendChild(built.el);
      if (blk.status !== "unchanged") {
        changeItems.push({
          el: built.el,
          endEl: built.el,
          status: blk.status,
          kind: blk.kind,
          headingContext: blk.headingContext || "",
          preview: makePreviewText(blk.newText || blk.oldText),
        });
      }
      renderQueue.push(...built.targets);
    }

    this.visualContainer.appendChild(frag);
    this.changeItems = changeItems;
    this._updateNavUI();
    this.scheduleOverviewRefresh();

    // Render in document order and yield between batches on large diffs.
    this.loadingEl.classList.remove("hidden");
    await this._processRenderQueue(renderQueue, previewOpts, seq);
    if (seq === this.renderSeq) {
      this.loadingEl.classList.add("hidden");
      this.scheduleOverviewRefresh();
    }
  }
}
