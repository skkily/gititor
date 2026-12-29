import { t } from "/i18n.js";

const byId = id => document.getElementById(id);
const hidden = (el, value) => el.classList.toggle("hidden", value);
function element(tag, text, cls) {
  const el = document.createElement(tag);
  el.textContent = text;
  if (cls) el.className = cls;
  return el;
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
function locate(item, side) {
  if (item.sha256 === side.sha256) return item.line;
  if (item.ref !== side.ref || !item.quote.trim()) return null;
  if (!side.positions) {
    side.positions = new Map();
    side.lines.forEach((text, line) => {
      if (!side.positions.has(text)) side.positions.set(text, []);
      side.positions.get(text).push(line);
    });
  }
  const hits = side.positions.get(item.quote) || [];
  if (hits.length === 1) return hits[0];
  const matches = hits.filter(n => (side.lines[n - 1] ?? (n === 1 ? null : "")) === item.previousLine &&
    (side.lines[n + 1] ?? (n + 1 === side.lines.length ? null : "")) === item.nextLine);
  return matches.length === 1 ? matches[0] : null;
}

function pointedLine(node, side, x, y) {
  const first = Number(node.dataset.sourceLine);
  const last = Number(node.dataset.endLine);
  if (last <= first || node.querySelector("gititor-diagram")) return first;
  if (node.matches("pre")) {
    const code = node.querySelector("code") || node;
    const style = getComputedStyle(code);
    const offset = y - code.getBoundingClientRect().top - parseFloat(style.paddingTop) + code.scrollTop;
    return Math.max(first, Math.min(last, first + 1 + Math.floor(offset / (parseFloat(style.lineHeight) || 22))));
  }
  const pos = document.caretPositionFromPoint?.(x, y);
  const caret = pos ? null : document.caretRangeFromPoint?.(x, y);
  const target = pos?.offsetNode || caret?.startContainer;
  if (!target || !node.contains(target)) return first;
  const range = document.createRange();
  range.setStart(node, 0);
  range.setEnd(target, pos?.offset ?? caret.startOffset);
  let offset = plain(range.toString()).length;
  for (let line = first; line < last; line++) {
    offset -= plain(side.lines[line]).length;
    if (offset < 0) return line;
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
    this.dialog.onclose = () => {
      this.draft = null;
      byId("comment-line").oninput = null;
    };
    this.plus = byId("line-comment");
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
    byId("new-comment").onclick = () => {
      const side = this.target.lines.length ? this.target : this.base;
      const first = side.lines.findIndex(line => line?.trim());
      if (first > 0) this.compose(side, first);
      else this.toast(t("review.unavailable"), true);
    };
    this.root.addEventListener("pointermove", event => this.onPoint(event));
    this.root.addEventListener("pointerup", event => {
      if (event.pointerType === "touch") this.onPoint(event);
    });
    this.root.addEventListener("pointerleave", () => {
      clearTimeout(this.hideTimer);
      this.hideTimer = setTimeout(() => hidden(this.plus, true), 360);
    });
    this.plus.onpointerenter = () => clearTimeout(this.hideTimer);
    this.plus.onpointerleave = () => hidden(this.plus, true);
    this.area = byId("diff-scroll-area");
    this.area.addEventListener("scroll", () => {
      if (this.area.scrollTop !== this.pointScrollTop) hidden(this.plus, true);
    }, { passive: true });
  }

  show(tab) {
    this.tab = tab;
    hidden(this.panel, !tab);
    hidden(this.plus, true);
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
    this.plus.onclick = null;
    this.jumpAfterExpand = null;
    byId("toggle-outline").disabled = byId("toggle-comments").disabled = true;
    for (const id of ["review-outline", "comments-open", "comments-done"]) byId(id).replaceChildren();
  }

  begin(data, isSplit) {
    this.plus.onclick = null;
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

  onPoint(event) {
    clearTimeout(this.hideTimer);
    const node = event.target.closest("[data-source-line]");
    const body = node?.closest(".vditor-reset[data-side]");
    if (!body) {
      if (!this.plus.classList.contains("hidden")) {
        const rect = this.plus.getBoundingClientRect();
        if (event.clientY < rect.top || event.clientY > rect.bottom) hidden(this.plus, true);
      }
      return;
    }
    const side = this[body.dataset.side];
    const line = pointedLine(node, side, event.clientX, event.clientY);
    if (!side?.lines[line]?.trim()) return;
    this.pointScrollTop = this.area.scrollTop;
    const area = this.plus.parentElement.getBoundingClientRect();
    const rect = node.getBoundingClientRect();
    const top = Math.max(rect.top + 10, Math.min(rect.bottom - 10, event.clientY));
    this.plus.style.top = Math.max(0, top - area.top - 10) + "px";
    this.plus.style.left = Math.max(0, body.getBoundingClientRect().left - area.left - 21) + "px";
    this.plus.title = t("review.add") + " · " + side.ref + " L" + line;
    this.plus.onclick = () => this.compose(side, line);
    hidden(this.plus, false);
  }

  compose(side, line, item = null) {
    this.draft = { side, item, path: this.path };
    hidden(this.plus, true);
    byId("comment-title").textContent = t(item ? "review.edit" : "review.add");
    byId("comment-ref").textContent = item?.ref ?? side.ref;
    const input = byId("comment-line");
    input.disabled = !!item;
    input.max = item ? item.line : side.lines.length - 1;
    input.value = line;
    input.oninput = () => {
      const quote = item?.quote ?? side.lines[input.value];
      byId("comment-quote").textContent = quote?.trim() ? quote : t("review.unavailable");
      byId("comment-save").disabled = !quote?.trim();
    };
    input.oninput();
    byId("comment-text").value = item?.text || "";
    byId("comment-reply").value = item?.reply || "";
    hidden(byId("reply-label"), !item);
    hidden(byId("comment-reply"), !item);
    hidden(byId("comment-error"), true);
    this.dialog.showModal();
  }

  async submit(event) {
    event.preventDefault();
    const { side, item, path } = this.draft;
    const text = byId("comment-text").value.trim();
    if (!text) {
      byId("comment-text").focus();
      return;
    }
    byId("comment-save").disabled = true;
    try {
      if (item) {
        await this.patch(item, { text, reply: byId("comment-reply").value });
      } else {
        const body = { path, ref: side.ref, sha256: side.sha256, line: Number(byId("comment-line").value), text };
        await this.api("/api/comments", { method: "POST", body: JSON.stringify(body) });
      }
      this.dialog.close();
      this.show("comments");
      byId("comments-open").parentElement.open = true;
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
    for (const item of this.items) {
      const active = item.status === "open";
      const name = item.ref === this.target.ref ? "target" : "base";
      let side = name, line = locate(item, this[name]);
      if (!line && item.ref !== this[name].ref) {
        side = name === "target" ? "base" : "target";
        line = locate(item, this[side]);
      }
      if (line && active) this[side].nodes.get(line)?.classList.add("has-comment");
      if (this.tab !== "comments") continue;
      const row = element("article", "", "review-card");
      const link = element("button", item.ref + " · L" + (line || item.line), "link-btn");
      link.disabled = !line;
      link.onclick = () => this.jump(side, line);
      row.append(link, element("blockquote", item.quote), element("p", item.text));
      if (item.reply) row.append(element("p", item.reply, "review-reply"));
      if (!line) row.append(element("small", t("review.moved")));
      const actions = element("div", "", "review-actions");
      const edit = element("button", t("review.edit"), "link-btn");
      edit.onclick = () => this.compose(this[side], item.line, item);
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
      actions.append(edit, toggle);
      row.append(actions);
      (active ? open : done).append(row);
    }
    if (this.tab !== "comments") return;
    for (const group of [open, done]) {
      if (!group.childElementCount) group.append(element("p", t("review.empty"), "review-hint"));
    }
  }
}
