import { t } from "/i18n.js";

const byId = id => document.getElementById(id);
const hidden = (el, value) => el.classList.toggle("hidden", value);
function element(tag, text, cls) {
  const el = document.createElement(tag);
  el.textContent = text;
  if (cls) el.className = cls;
  return el;
}

function formatRef(ref) {
  if (!ref) return "";
  return /^[0-9a-f]{40}$/i.test(ref) ? ref.slice(0, 7) : ref;
}

// A contiguous diff run may include hundreds of paragraphs. Vditor doesn't
// emit source positions. Match rendered blocks in source order within each
// run, keeping the original Markdown (including blank lines) for confirmation.
function plain(text) {
  return text.replace(/!?(?:\[([^\]]*)\])\([^)]*\)/g, "$1")
    .replace(/^\s*(?:>\s*)*(?:\d+[.)]\s+|[-+*]\s+)?(?:\[[ xX]\]\s*)?/, "")
    .replace(/[\s#*_~`|>]/g, "");
}

function indexBody(body, source, start, length) {
  const lines = source.lines;
  const end = start + length;
  let cursor = start;
  const nodes = body.querySelectorAll("h1,h2,h3,h4,h5,h6,p,li,tr,pre,hr,.language-mermaid");
  for (const node of nodes) {
    if (node.closest("pre") !== null && node.tagName !== "PRE") continue;
    if (node.matches("li") && node.firstElementChild?.matches("p")) continue;
    while (cursor < end && !lines[cursor]?.trim()) cursor++;
    if (cursor >= end) break;
    const code = node.matches("pre,.language-mermaid");
    const title = node.matches("h1,h2,h3,h4,h5,h6");
    const content = plain(node.textContent);
    // Bounded lookahead avoids quadratic work on unmatched generated nodes.
    for (let n = cursor; n < Math.min(cursor + 10, end); n++) {
      if (!lines[n]) continue;
      const key = plain(lines[n]);
      if (code ? /^\s*(?:>\s*)*(?:`{3,}|~{3,})/.test(lines[n])
          : key && (content.startsWith(key) || key.startsWith(content) && content)) {
        cursor = n;
        break;
      }
    }
    const first = cursor++;
    if (code) {
      const fence = lines[first].match(/(?:`{3,}|~{3,})/)?.[0];
      if (fence) {
        while (cursor < end && !lines[cursor]?.replace(/^[>\s]+/, "").startsWith(fence)) cursor++;
        if (cursor < end) cursor++;
      }
    } else if (node.matches("p")) {
      let offset = plain(lines[first]).length;
      while (cursor < end && lines[cursor]?.trim() && offset < content.length) {
        const key = plain(lines[cursor]);
        if (!key || !content.startsWith(key, offset)) break;
        offset += key.length;
        cursor++;
      }
    }
    node.dataset.sourceLine = first;
    node.dataset.endLine = cursor - 1;
    if (title) source.headings.set(first, { level: Number(node.tagName[1]), text: node.textContent });
    for (let n = first; n < cursor; n++) source.nodes.set(n, node);
  }
}

function sourceSide(data, old) {
  const lines = [];
  const headings = new Map();
  for (const block of data.blockDiff.blocks) {
    const start = old ? block.oldStartLine : block.newStartLine;
    if (!start) continue;
    const text = old ? block.oldText : block.newText;
    let fence = "";
    for (const [i, line] of text.split("\n").entries()) {
      lines[start + i] = line;
      const marker = line.match(/^\s*(`{3,}|~{3,})/)?.[1];
      if (marker) {
        if (!fence) fence = marker;
        else if (marker.startsWith(fence)) fence = "";
      }
      // Keep headings navigable even when unchanged blocks are collapsed.
      const match = !fence && line.match(/^ {0,3}(#{1,6})\s+(.+)/);
      if (match) headings.set(start + i, { level: match[1].length, text: match[2] });
    }
  }
  return {
    ref: old ? data.baseRef : data.targetRef,
    sha256: old ? data.baseSha256 : data.targetSha256,
    lines, headings, nodes: new Map(),
  };
}

// Never guess between repeated quotations when the document has changed.
function locate(item, side, { allowCrossRef = false } = {}) {
  if (item.sha256 && item.sha256 === side.sha256 && item.line) return item.line;
  if ((!allowCrossRef && item.ref !== side.ref) || !item.quote?.trim()) return null;
  if (!side.positions) {
    side.positions = new Map();
    side.lines.forEach((text, line) => {
      if (!side.positions.has(text)) side.positions.set(text, []);
      side.positions.get(text).push(line);
    });
  }
  const hits = side.positions.get(item.quote) || [];
  if (hits.length === 1) return hits[0];
  const matches = hits.filter(n => {
    const prev = side.lines[n - 1] ?? (n === 1 ? null : "");
    const next = side.lines[n + 1] ?? (n + 1 >= side.lines.length ? (item.nextLine === "" ? "" : null) : "");
    return prev === item.previousLine && next === item.nextLine;
  });
  return matches.length === 1 ? matches[0] : null;
}

// Track both first and last selected non-whitespace characters in document order,
// enforcing that the entire selection lives within one revision side.
function selectionBounds(range) {
  const root = range.commonAncestorContainer;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  let start = null;
  let end = null;
  for (let text = root.nodeType === Node.TEXT_NODE ? root : walker.nextNode(); text; text = walker.nextNode()) {
    if (!range.intersectsNode(text)) continue;
    const from = text === range.startContainer ? range.startOffset : 0;
    const to = text === range.endContainer ? range.endOffset : text.length;
    const slice = text.data.slice(from, to);
    const firstNonWs = slice.search(/\S/);
    if (firstNonWs < 0) continue;
    const lastNonWs = slice.search(/\S\s*$/);
    const node = text.parentElement.closest("[data-source-line]");
    const name = node?.closest(".vditor-reset[data-side]")?.dataset.side;
    if (!name || (start && name !== start.name)) return null;
    if (!start) start = { name, node, text, offset: from + firstNonWs };
    end = { name, node, text, offset: from + (lastNonWs >= 0 ? lastNonWs : firstNonWs) };
  }
  return start && end ? { start, end } : null;
}

function sourceLine({ node, text, offset }, side) {
  const first = Number(node.dataset.sourceLine);
  const last = Number(node.dataset.endLine);
  if (last <= first || node.querySelector("gititor-diagram")) return first;
  const prefix = document.createRange();
  prefix.selectNodeContents(node);
  prefix.setEnd(text, offset);
  if (node.matches("pre")) {
    // The first source line is the opening code fence.
    return Math.min(last, first + prefix.toString().split("\n").length);
  }
  let remaining = plain(prefix.toString()).length;
  for (let line = first; line < last; line++) {
    remaining -= plain(side.lines[line]).length;
    if (remaining < 0) return line;
  }
  return last;
}

export class Review {
  constructor(api, toast) {
    this.api = api;
    this.toast = toast;
    this.items = [];
    this.requestId = 0;
    this.panel = byId("review-panel");
    this.dialog = byId("comment-dialog");
    this.dialog.onclose = () => { this.draft = null; };
    this.root = byId("diff-visual-container");
    for (const name of ["outline", "comments"]) {
      byId("toggle-" + name).onclick = () => this.show(this.tab === name ? null : name);
    }
    byId("review-close").onclick = () => this.show(null);
    document.addEventListener("keydown", event => {
      if (event.key !== "Escape" || !this.tab || document.querySelector("dialog[open], .modal-backdrop:not(.hidden)")) return;
      const trigger = byId("toggle-" + this.tab);
      this.show(null);
      trigger.focus();
    });
    byId("comment-close").onclick = byId("comment-cancel").onclick = () => this.dialog.close();
    byId("comment-form").onsubmit = event => this.submit(event);
    byId("clear-done-comments").onclick = async () => {
      if (!this.path) return;
      try {
        await this.api("/api/comments?status=done&path=" + encodeURIComponent(this.path), { method: "DELETE" });
        await this.refresh();
      } catch (err) {
        this.toast(err.message, true);
      }
    };
    // Keep the browser selection when the toolbar button is pressed. No
    // selectionchange listener or hover state is needed while reading.
    const add = byId("new-comment");
    add.onmousedown = event => event.preventDefault();
    add.onclick = () => this.commentSelection();
  }

  show(tab) {
    this.tab = tab;
    hidden(this.panel, !tab);
    for (const name of ["outline", "comments"]) {
      const btn = byId("toggle-" + name);
      btn.setAttribute("aria-expanded", String(tab === name));
      btn.classList.toggle("active", tab === name);
      hidden(byId("review-" + name), tab !== name);
    }
    if (tab) byId("review-title").textContent = t(tab === "outline" ? "review.outline" : "review.comments");
    if (tab === "outline") this.renderOutline();
    if (tab === "comments") this.renderComments();
  }

  release() {
    this.show(null);
    this.requestId++;
    this.path = null;
    this.base = this.target = this.shared = null;
    this.items = [];
    this.jumpAfterExpand = null;
    byId("toggle-outline").disabled = byId("toggle-comments").disabled = true;
    for (const id of ["review-outline", "comments-open", "comments-done"]) byId(id).replaceChildren();
    hidden(byId("done-actions"), true);
  }

  begin(data, isSplit) {
    if (this.path !== data.path) {
      this.items = [];
      this.jumpAfterExpand = null;
      this.path = data.path;
      this.refresh();
    }
    this.base = sourceSide(data, true);
    this.target = sourceSide(data, false);
    // Inline unchanged blocks have one DOM node for both revisions. Blank
    // lines can differ even in semantically identical Markdown.
    this.shared = new Map();
    if (!isSplit) {
      for (const block of data.blockDiff.blocks) {
        if (block.status !== "unchanged") continue;
        let old = block.oldStartLine;
        for (const [i, line] of block.newText.split("\n").entries()) {
          if (!line.trim()) continue;
          while (old < this.base.lines.length && !this.base.lines[old]?.trim()) old++;
          this.shared.set(old++, block.newStartLine + i);
        }
      }
    }
    byId("toggle-outline").disabled = false;
    byId("toggle-comments").disabled = false;
    this.show(this.tab);
    if (this.tab !== "comments") this.renderComments();
  }

  index(item) {
    const side = item.old ? this.base : this.target;
    item.el.dataset.side = item.old ? "base" : "target";
    indexBody(item.el, side, item.start, item.md.split("\n").length);
  }

  finish() {
    for (const [old, current] of this.shared) {
      const node = this.target.nodes.get(current);
      if (node) this.base.nodes.set(old, node);
    }
    if (this.tab === "outline") this.renderOutline();
    this.renderComments();
    if (this.jumpAfterExpand) {
      const jump = this.jumpAfterExpand;
      this.jumpAfterExpand = null;
      if (this[jump[0]].nodes.has(jump[1])) this.jump(...jump);
      else this.toast(t("review.moved"), true);
    }
  }

  async refresh() {
    if (!this.path) return;
    const id = ++this.requestId;
    try {
      const data = await this.api("/api/comments?path=" + encodeURIComponent(this.path));
      if (id !== this.requestId) return;
      this.items = data.comments;
      this.renderComments();
    } catch (err) {
      if (id === this.requestId) this.toast(t("review.missing") + " · " + err.message, true);
    }
  }

  commentSelection() {
    const selection = window.getSelection();
    if (!selection || selection.rangeCount !== 1 || selection.isCollapsed ||
        !this.root.contains(selection.getRangeAt(0).commonAncestorContainer)) {
      return this.toast(t("review.unavailable"));
    }
    const selectedText = selection.toString().trim();
    if (!selectedText) return this.toast(t("review.unavailable"));
    if (selectedText.length > 32000 || Array.from(selectedText).length > 16000) return this.toast(t("review.tooLong"));
    const bounds = selectionBounds(selection.getRangeAt(0));
    if (!bounds) return this.toast(t("review.oneSide"));
    const side = this[bounds.start.name];
    const line = sourceLine(bounds.start, side);
    const endLine = Math.max(line, sourceLine(bounds.end, side));
    if (!side.lines[line]?.trim()) return this.toast(t("review.unavailable"));
    this.compose({ ref: side.ref, sha256: side.sha256, line, endLine, selectedText }, "create");
  }

  compose(anchor, mode = anchor.id ? "edit" : "create") {
    const isEdit = mode === "edit";
    const isFollowUp = mode === "followUp";
    this.draft = { anchor, path: this.path, mode };
    byId("comment-title").textContent = t(
      isFollowUp ? "review.followUpTitle" : (isEdit ? "review.edit" : "review.add")
    );
    byId("comment-text-label").textContent = t(isFollowUp ? "review.followUpLabel" : "review.comments");
    byId("comment-ref").textContent = mode === "create" ? anchor.ref : formatRef(anchor.ref);
    byId("comment-line").textContent = String(anchor.line);
    const endSpan = byId("comment-end-line");
    if (anchor.endLine && anchor.endLine > anchor.line) {
      endSpan.textContent = `–${anchor.endLine}`;
      hidden(endSpan, false);
    } else {
      endSpan.textContent = "";
      hidden(endSpan, true);
    }
    const refNote = byId("comment-ref-note");
    if (mode === "create" && anchor.ref !== "WORKING") {
      refNote.textContent = t("review.historicalNote", { ref: formatRef(anchor.ref) });
      hidden(refNote, false);
    } else {
      refNote.textContent = "";
      hidden(refNote, true);
    }
    byId("comment-quote").textContent = anchor.selectedText || anchor.quote;
    byId("comment-text").value = isEdit ? (anchor.text || "") : "";
    byId("comment-reply").value = isEdit ? (anchor.reply || "") : "";
    hidden(byId("reply-label"), !isEdit);
    hidden(byId("comment-reply"), !isEdit);
    hidden(byId("comment-error"), true);
    this.dialog.showModal();
  }

  async submit(event) {
    event.preventDefault();
    const { anchor, path, mode } = this.draft;
    const text = byId("comment-text").value.trim();
    if (!text) {
      byId("comment-text").focus();
      return;
    }
    byId("comment-save").disabled = true;
    try {
      if (mode === "followUp") {
        await this.api("/api/comments/" + anchor.id + "/messages", {
          method: "POST",
          body: JSON.stringify({ author: "user", text, status: "open", version: anchor.version }),
        });
      } else if (mode === "edit") {
        await this.patch(anchor, { text, reply: byId("comment-reply").value });
      } else {
        const body = { path, ...anchor, text };
        await this.api("/api/comments", { method: "POST", body: JSON.stringify(body) });
      }
      this.dialog.close();
      if (mode !== "edit" && this.tab === "comments") byId("comments-open").parentElement.open = true;
      await this.refresh();
    } catch (err) {
      byId("comment-error").textContent = err.message;
      hidden(byId("comment-error"), false);
    } finally {
      byId("comment-save").disabled = false;
    }
  }

  patch(item, changes) {
    return this.api("/api/comments/" + item.id, {
      method: "PATCH", body: JSON.stringify({ ...changes, version: item.version }),
    });
  }

  resolveCardAnchor(item) {
    if (item.sha256 && item.sha256 === this.target.sha256 && item.line) {
      return { side: "target", line: item.line, onBaseFallback: false };
    }
    if (item.sha256 && item.sha256 === this.base.sha256 && item.line) {
      return {
        side: "base",
        line: item.line,
        onBaseFallback: item.ref === "WORKING" || item.ref === this.target.ref,
      };
    }
    const preferred = item.ref === this.target.ref ? "target" : "base";
    let line = locate(item, this[preferred], { allowCrossRef: false });
    if (line) return { side: preferred, line, onBaseFallback: false };
    for (const side of ["target", "base"]) {
      line = locate(item, this[side], { allowCrossRef: true });
      if (line) {
        return {
          side,
          line,
          onBaseFallback: side === "base" && (item.ref === "WORKING" || item.ref === this.target.ref),
        };
      }
    }
    return { side: preferred, line: null, onBaseFallback: false };
  }

  jump(name, line) {
    const side = this[name];
    const node = side.nodes.get(line);
    if (!node && byId("chk-only-changes").checked) {
      this.jumpAfterExpand = [name, line];
      byId("chk-only-changes").click();
      return;
    }
    if (!node && !byId("diff-loading").classList.contains("hidden")) {
      this.jumpAfterExpand = [name, line];
      return;
    }
    if (!node) return this.toast(t("review.moved"), true);
    if (matchMedia("(max-width: 1100px)").matches) this.show(null);
    node.scrollIntoView({ block: "center" });
    node.animate([{ backgroundColor: "var(--mod-badge-bg)" }, { backgroundColor: "transparent" }], 1700);
  }

  renderOutline() {
    const list = byId("review-outline");
    list.replaceChildren();
    const name = this.target.lines.length ? "target" : "base";
    const headings = Array.from(this[name].headings).sort(([a], [b]) => a - b);
    for (const [line, heading] of headings) {
      const btn = element("button", heading.text, "outline-link");
      btn.style.paddingLeft = (12 + (heading.level - 1) * 13) + "px";
      btn.title = "L" + line + " · " + heading.text;
      btn.onclick = () => this.jump(name, line);
      list.append(btn);
    }
    if (!headings.length) list.append(element("p", t("review.noHeadings"), "review-hint"));
  }

  renderComments() {
    const open = byId("comments-open"), done = byId("comments-done");
    open.replaceChildren();
    done.replaceChildren();
    const count = this.items.filter(c => c.status === "open").length;
    byId("comment-count").textContent = count ? t("review.pending", { n: count }) : "";
    hidden(byId("comment-count"), !count);
    for (const node of this.root.querySelectorAll(".has-comment")) node.classList.remove("has-comment");

    const openEntries = [];
    const doneEntries = [];
    for (const item of this.items) {
      const resolved = this.resolveCardAnchor(item);
      if (resolved.line && item.status === "open") {
        this[resolved.side].nodes.get(resolved.line)?.classList.add("has-comment");
      }
      if (this.tab !== "comments") continue;
      (item.status === "open" ? openEntries : doneEntries).push({ item, ...resolved });
    }
    if (this.tab !== "comments") return;

    doneEntries.sort((a, b) => Number(Boolean(b.line)) - Number(Boolean(a.line)));
    hidden(byId("done-actions"), doneEntries.length === 0);

    const buildCard = ({ item, side, line, onBaseFallback }) => {
      const active = item.status === "open";
      const row = element("article", "", `review-card${!line && !active ? " review-card-historical" : ""}`);
      const displayLine = line || item.line;
      const span = Math.max(0, (item.endLine || item.line || 0) - (item.line || 0));
      const rangeSuffix = span > 0 && displayLine ? `–L${displayLine + span}` : "";
      const link = element("button", `${formatRef(item.ref)} · L${displayLine}${rangeSuffix}`, "link-btn");
      link.disabled = !line;
      link.onclick = () => this.jump(side, line);
      row.append(link, element("blockquote", item.selectedText || item.quote), element("p", item.text));

      const messages = Array.isArray(item.messages) ? item.messages : [];
      if (messages.length > 1) {
        const thread = element("div", "", "review-thread");
        for (const msg of messages.slice(1)) {
          const isAi = msg.author === "ai";
          const meta = element("div", "", "thread-meta");
          meta.append(
            element("span", t(isAi ? "review.authorAi" : "review.authorUser"), isAi ? "thread-role-ai" : "thread-role-user")
          );
          thread.append(meta, element("p", msg.text, isAi ? "review-reply" : ""));
        }
        row.append(thread);
      } else if (item.reply) {
        row.append(element("p", item.reply, "review-reply"));
      }

      if (!line) row.append(element("small", t("review.moved")));
      else if (onBaseFallback) row.append(element("small", t("review.locatedOnBase")));

      const actions = element("div", "", "review-actions");
      const edit = element("button", t("review.edit"), "link-btn");
      edit.onclick = () => this.compose(item, "edit");
      const followUp = element("button", t("review.followUp"), "link-btn");
      followUp.onclick = () => this.compose(item, "followUp");
      const del = element("button", t("review.delete"), "link-btn");
      del.onclick = async () => {
        del.disabled = true;
        try {
          await this.api("/api/comments/" + item.id, { method: "DELETE" });
        } catch (err) {
          this.toast(err.message, true);
        } finally {
          this.refresh();
        }
      };
      const toggle = element("button", t(active ? "review.resolve" : "review.reopen"), "link-btn");
      toggle.onclick = async () => {
        toggle.disabled = true;
        try {
          await this.patch(item, { status: active ? "done" : "open" });
        } catch (err) {
          this.toast(err.message, true);
        } finally {
          this.refresh();
        }
      };
      actions.append(edit, followUp, del, toggle);
      row.append(actions);
      return row;
    };

    for (const entry of openEntries) open.append(buildCard(entry));
    for (const entry of doneEntries) done.append(buildCard(entry));
    for (const group of [open, done]) {
      if (!group.childElementCount) group.append(element("p", t("review.empty"), "review-hint"));
    }
  }
}
