"""Browser regression test for the editor and visual diff reading columns."""

import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from server import build_server

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


COMMON = """# Reading width

A regular paragraph.

> A quote with a nested quote.
>
> > Level two with a long inline identifier `long_identifier_long_identifier_long_identifier_long_identifier_long_identifier_`.

> [!NOTE]
> A callout.

---

![Local image](/vendor/vditor/dist/images/logo.png)

1. Ordered list

- Unordered list

```python
print("a code block")
```

| Field | Value |
| --- | --- |
| name | example |

```mermaid
graph LR
  A --> B
```

"""


@unittest.skipUnless(sync_playwright, "Install Playwright and Chromium for layout checks")
class TestVisualLayout(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        note = root / "read.md"
        note.write_text(COMMON + "> Deleted quote.\n\nAnchor.\n\nEnd.\n\n> Status before.\n", encoding="utf-8")
        for args in (["init", "-q"], ["add", "read.md"], ["commit", "-qm", "base"]):
            subprocess.run(
                ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
                cwd=root, check=True,
            )
        note.write_text(COMMON + "Anchor.\n\n> Added quote.\n\nEnd.\n\n> Status after.\n", encoding="utf-8")

        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        self.note = note
        with patch.dict(os.environ, GITITOR_STATE_DIR=state.name):
            server, _ = build_server(root, port=0)
        self.url = f"http://127.0.0.1:{server.server_port}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_EXECUTABLE"))
        self.addCleanup(browser.close)
        self.page = browser.new_page(viewport={"width": 1440, "height": 900})
        self.page.goto(f"http://127.0.0.1:{server.server_port}", wait_until="domcontentloaded")
        self.page.wait_for_selector(".diff-modified blockquote")
        self.page.wait_for_selector(".diff-unchanged svg.pele")

    def select_text(self, locator, start=0, end=None):
        return locator.evaluate("""(el, [start, end]) => {
            const range = document.createRange();
            range.selectNodeContents(el);
            if (start || end !== null) {
                range.setStart(el.firstChild, start);
                range.setEnd(el.firstChild, end ?? el.firstChild.length);
            }
            const selection = getSelection();
            selection.removeAllRanges();
            selection.addRange(range);
            return selection.toString().trim();
        }""", [start, end])

    def test_static_comment_button_and_selection_validation(self):
        page = self.page
        page.set_default_timeout(5000)
        button = page.locator("#new-comment")
        self.assertEqual(page.locator("#visual-layout-toggle #new-comment").count(), 0)
        metrics = page.evaluate("""() => {
            const btn = document.getElementById('new-comment').getBoundingClientRect();
            const toggle = document.getElementById('visual-layout-toggle').getBoundingClientRect();
            const prev = document.getElementById('btn-diff-prev').getBoundingClientRect();
            return {
                btnLeft: btn.left,
                toggleRight: toggle.right,
                gap: btn.left - toggle.right,
                btnH: Math.round(btn.height),
                toggleH: Math.round(toggle.height),
                prevH: Math.round(prev.height),
            };
        }""")
        self.assertGreaterEqual(metrics["gap"], 8)
        self.assertEqual(metrics["btnH"], 28)
        self.assertEqual(metrics["toggleH"], 28)
        self.assertEqual(metrics["prevH"], 28)

        def appearance():
            return button.evaluate("""el => {
                const style = getComputedStyle(el);
                return [el.disabled, el.textContent, style.color, style.backgroundColor, el.getBoundingClientRect().toJSON()];
            }""")

        paragraph = page.locator(".diff-unchanged p").first
        paragraph.hover()
        self.assertEqual(page.locator("#line-comment").count(), 0)
        before = appearance()
        button.click()
        page.wait_for_selector(".toast:text('Select some text')")
        self.assertFalse(page.is_visible("#comment-dialog"))
        # Drag backwards with a real mouse, then press the fixed toolbar button.
        x, y, width = paragraph.evaluate("""el => {
            const r = document.createRange();
            r.setStart(el.firstChild, 2);
            r.setEnd(el.firstChild, 9);
            const b = r.getBoundingClientRect();
            return [b.left, b.top + b.height / 2, b.width];
        }""")
        page.mouse.move(x + width, y)
        page.mouse.down()
        page.mouse.move(x, y, steps=8)
        page.mouse.up()
        self.assertEqual(page.evaluate("getSelection().toString()"), "regular")
        self.assertEqual(before, appearance())
        button.click()
        self.assertEqual(page.inner_text("#comment-quote"), "regular")
        page.click("#comment-cancel")
        self.select_text(page.locator("#current-file-path"))
        button.click()
        self.assertFalse(page.is_visible("#comment-dialog"))
        page.click("#btn-visual-split")
        page.wait_for_selector(".diff-unchanged [data-side=target] h1")
        page.evaluate("""() => {
            const [a,b] = document.querySelectorAll(".diff-unchanged h1");
            getSelection().setBaseAndExtent(a.firstChild, 0, b.firstChild, 3);
        }""")
        button.click()
        page.wait_for_selector(".toast:text('one version')")
        self.assertFalse(page.is_visible("#comment-dialog"))
        page.click("#mode-code-diff")
        self.assertFalse(button.is_visible())

    def test_multiline_selection_keeps_rendered_text_and_source_anchor(self):
        page = self.page
        page.set_default_timeout(7000)
        doc = "## 新章节\n\n段落第一行\n第二行有**重点**。\n\n下一段正文。\n"
        self.note.write_text(doc, encoding="utf-8")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector(".diff-added strong")
        selected = page.evaluate("""() => {
            const [a,b] = document.querySelectorAll('.diff-added p');
            getSelection().setBaseAndExtent(a.querySelector('strong').firstChild, 0, b.firstChild, 3);
            return getSelection().toString().trim();
        }""")
        self.assertIn("重点", selected)
        self.assertIn("下一段", selected)
        page.click("#new-comment")
        self.assertEqual(page.text_content("#comment-quote"), selected)
        self.assertEqual(page.inner_text("#comment-line"), "4")
        self.assertEqual(page.text_content("#comment-end-line"), "–6")
        page.fill("#comment-text", "解释这两处")
        page.click("#comment-save")
        page.wait_for_selector("#comment-count")
        page.reload(wait_until="domcontentloaded")
        page.click("#toggle-comments")
        self.assertEqual(page.text_content("#comments-open blockquote"), selected)
        self.assertIn("L4–L6", page.inner_text("#comments-open .review-card > button"))
        item = page.request.get(self.url + "/api/comments").json()["comments"][0]
        self.assertEqual((item["selectedText"], item["quote"], item["endLine"]), (selected, "第二行有**重点**。", 6))

    def test_multi_round_followup_base_fallback_and_commit_warning(self):
        page = self.page
        page.set_default_timeout(7000)
        self.select_text(page.locator(".diff-unchanged p").first, 0, 7)
        page.click("#new-comment")
        page.fill("#comment-text", "First round question")
        page.click("#comment-save")
        page.wait_for_selector("#comment-count")
        item = page.request.get(self.url + "/api/comments").json()["comments"][0]

        # AI replies and marks done via /messages.
        resp = page.request.post(
            f"{self.url}/api/comments/{item['id']}/messages",
            data={"author": "ai", "text": "Round 1 reply", "status": "done", "version": item["version"]},
        )
        self.assertTrue(resp.ok)
        page.click("#toggle-comments")
        page.locator("#review-comments summary").last.click()
        page.wait_for_selector("#done-actions:not(.hidden)")
        self.assertEqual(page.inner_text("#comments-done .review-reply"), "Round 1 reply")

        # Follow up reopens with full thread.
        page.locator("#comments-done .review-actions button", has_text="Follow up").click()
        page.fill("#comment-text", "Second round follow-up")
        page.click("#comment-save")
        page.wait_for_selector("#comments-open .review-thread")
        self.assertIn("Second round follow-up", page.inner_text("#comments-open .review-thread"))

        # Edit commented line on disk -> falls back to Base side (still clickable!).
        original = self.note.read_text(encoding="utf-8")
        self.note.write_text(original.replace("A regular", "A revised"), encoding="utf-8")
        page.reload(wait_until="domcontentloaded")
        page.click("#toggle-comments")
        page.wait_for_selector("#comments-open .review-card")
        jump_btn = page.locator("#comments-open .review-card > button")
        self.assertFalse(jump_btn.is_disabled())
        self.assertIn("Located on Base side", page.inner_text("#comments-open .review-card"))

        # Commit modal warns about open comments without blocking.
        page.click("#btn-commit")
        page.wait_for_selector("#commit-open-comments-warn:not(.hidden)")
        self.assertIn("1 open comment", page.inner_text("#commit-open-comments-warn"))

    def test_review_flow(self):
        page = self.page
        page.set_default_timeout(6000)
        self.assertFalse(page.is_visible("#comment-count"))
        self.select_text(page.locator(".diff-added blockquote p"), 6, 11)
        page.click("#new-comment")
        self.assertEqual(page.inner_text("#comment-line"), "35")
        self.assertEqual(page.text_content("#comment-quote"), "quote")
        page.fill("#comment-text", "Explain this line")
        page.click("#comment-save")
        page.wait_for_selector("#comment-count")
        self.assertFalse(page.is_visible("#review-panel"))
        page.click("#toggle-comments")
        page.wait_for_selector("#comments-open .review-card")
        self.assertEqual(page.inner_text("#comments-open blockquote"), "quote")
        self.assertEqual(page.inner_text("#comment-count"), "1 open")
        item = page.request.get(self.url + "/api/comments?status=open").json()["comments"][0]
        self.assertEqual(item["text"], "Explain this line")
        self.assertEqual((item["selectedText"], item["quote"]), ("quote", "> Added quote."))
        response = page.request.patch(self.url + "/api/comments/" + item["id"],
                                      data={"reply": "Clarified", "status": "done", "version": 1})
        self.assertTrue(response.ok)
        page.wait_for_selector("#comments-open .review-card", state="detached")
        self.assertFalse(page.is_visible("#comment-count"))
        page.locator("#review-comments summary").last.click()
        self.assertEqual(page.inner_text("#comments-done .review-reply"), "Clarified")
        page.locator("#comments-done .review-actions button").last.click()
        page.wait_for_selector("#comments-open .review-card")
        page.locator("#comments-open .review-actions button").first.click()
        self.assertEqual(page.inner_text("#comment-quote"), "quote")
        page.fill("#comment-text", "Recheck")
        page.click("#comment-save")
        page.wait_for_selector("#comments-open p:text('Recheck')")
        page.click("#toggle-comments")
        self.assertFalse(page.is_visible("#review-panel"))
        page.click("#toggle-outline")
        self.assertEqual(page.inner_text(".outline-link"), "Reading width")
        page.check("#chk-only-changes")
        page.click(".outline-link")
        page.wait_for_selector(".diff-unchanged h1")
        self.assertFalse(page.is_checked("#chk-only-changes"))
        page.click("#review-close")
        self.assertFalse(page.is_visible("#review-panel"))
        page.click("#toggle-comments")
        page.click("#toggle-outline")
        page.keyboard.press("Escape")
        self.assertFalse(page.is_visible("#review-panel"))
        page.click("#tab-git")
        page.click("#toggle-history")
        self.assertFalse(page.is_visible("#commit-list"))
        page.click("#toggle-history")
        self.assertTrue(page.is_visible("#commit-list"))
        self.note.write_text("Intro.\n\n" + self.note.read_text(encoding="utf-8"), encoding="utf-8")
        page.reload(wait_until="domcontentloaded")
        page.click("#toggle-comments")
        page.wait_for_selector("#comments-open .review-card")
        self.assertIn("L37", page.inner_text("#comments-open .review-card"))
        page.locator("#comments-open .review-card > button").click()
        self.assertEqual(page.inner_text(".has-comment"), "Added quote.")

    def test_review_locations_and_scrollbar(self):
        page = self.page
        page.set_default_timeout(6000)
        for layout in ("inline", "split"):
            page.click("#btn-visual-" + layout)
            page.wait_for_selector(".diff-modified [data-source-line]")
            for selector, line in ((".diff-removed p", 33),
                                   (".diff-modified [data-side=target] p", 39),
                                   (".diff-unchanged tbody tr td:last-child", 26),
                                   (".diff-unchanged pre code", 21),
                                   (".diff-unchanged .language-mermaid svg text", 28)):
                quote = self.select_text(page.locator(selector).first)
                page.click("#new-comment")
                self.assertEqual(page.text_content("#comment-quote"), quote)
                self.assertEqual(page.inner_text("#comment-line"), str(line))
                old = "removed" in selector or (layout == "split" and "unchanged" in selector)
                self.assertEqual(page.inner_text("#comment-ref"), "HEAD" if old else "WORKING")
                page.click("#comment-cancel")
            scroll = page.locator("#diff-scroll-area")
            scroll.evaluate("el => el.scrollTop = el.scrollHeight")
            self.assertTrue(scroll.evaluate("""el => {
                const bar = el.querySelector("#diff-overview-bar").getBoundingClientRect();
                const area = el.getBoundingClientRect();
                return el.scrollTop > 0 && Math.abs(area.top - bar.top) < 1 &&
                    Math.abs(area.left + el.clientWidth - bar.right) < 1 &&
                    Math.abs(el.clientHeight - bar.height) < 1;
            }"""))

    def test_large_review_document(self):
        page = self.page
        page.set_default_timeout(9000)
        section = "\n\n```mermaid\nflowchart TD\n A --> B\n```\n\n" + ("More content. " * 30 + "\n\n") * 6
        text = self.note.read_text(encoding="utf-8") + "\n"
        text += "".join(f"## Section {n}" + section for n in range(16))
        self.note.write_text(text, encoding="utf-8")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector(".diff-added h2:text-is('Section 15')")
        page.wait_for_selector("#diff-loading", state="hidden")
        self.assertEqual(page.locator(".diff-added h2").count(), 16)
        self.assertEqual(page.locator(".diff-added:has(h2)").count(), 1)
        self.assertEqual(page.locator(".diff-added gititor-diagram").count(), 16)
        self.assertLess(page.locator(".diff-added svg.pele").count(), 16)
        page.click("#toggle-outline")
        page.locator(".outline-link").last.click()
        page.locator(".diff-added gititor-diagram").last.locator("svg.pele").wait_for()
        title = page.locator(".diff-added h2").last
        self.assertLess(title.bounding_box()["y"], 900)
        self.select_text(title)
        page.click("#new-comment")
        self.assertEqual(page.text_content("#comment-quote"), "Section 15")
        self.assertEqual(int(page.inner_text("#comment-line")), text.splitlines().index("## Section 15") + 1)
        page.click("#comment-cancel")

        # Visit every diagram, then return to an evicted one. Keep the same
        # space in the document while the SVG is absent.
        diagrams = page.locator(".diff-added gititor-diagram")
        for diagram in diagrams.all():
            diagram.evaluate("host => host.scrollIntoView({block: 'center'})")
            diagram.locator("svg.pele").wait_for()
        diagrams.first.locator("svg.pele").wait_for(state="detached")
        placeholder = diagrams.first.bounding_box()["height"]
        diagrams.first.evaluate("host => host.scrollIntoView({block: 'center'})")
        diagrams.first.locator("svg.pele").wait_for()
        self.assertAlmostEqual(diagrams.first.bounding_box()["height"], placeholder, delta=1)
        page.click("#mode-code-diff")
        page.wait_for_selector("#diff-code-container .d2h-wrapper")
        self.assertEqual(page.locator("#diff-visual-container *").count(), 0)
        page.click("#mode-visual-diff")
        page.wait_for_selector(".diff-added h2:text-is('Section 15')")
        self.assertEqual(page.locator("#diff-code-container *").count(), 0)

    def test_reading_column(self):
        page = self.page
        page.click("#mode-edit")
        editor = page.locator(".vditor-ir pre.vditor-reset")
        editor.locator("blockquote").first.wait_for()
        self.assertEqual(page.locator("#diff-visual-container *").count(), 0)
        width = editor.locator(":scope > p").first.bounding_box()["width"]
        self.assertEqual(width, 800)
        self.assertEqual(editor.locator(":scope > blockquote").first.bounding_box()["width"], width)

        page.click("#mode-visual-diff")
        for layout in ("inline", "split"):
            page.click("#btn-visual-" + layout)
            page.wait_for_selector(".diff-modified blockquote")
            page.wait_for_selector(".diff-unchanged svg.pele")
            for viewport in (1440, 2560, 1024, 961, 960, 760, 641, 640, 390, 320):
                page.set_viewport_size({"width": viewport, "height": 900})
                for sidebar in (True, False):
                    with self.subTest(layout=layout, width=viewport, sidebar=sidebar):
                        self.check_columns(layout, width)
                    page.click("#btn-toggle-sidebar")

            page.set_viewport_size({"width": 1440, "height": 900})
            page.check("#chk-only-changes")
            page.locator(".collapsed-btn").first.click()
            page.wait_for_selector(".diff-unchanged svg.pele")
            self.check_columns(layout, width)
            page.uncheck("#chk-only-changes")

    def test_whole_document_added(self):
        page = self.page
        page.click("#btn-theme")
        page.click("#tab-git")
        page.select_option("#select-base-ref", "EMPTY")
        page.click("#btn-run-compare")
        page.wait_for_selector(".diff-added svg.pele")
        frame = page.locator(".diff-added").bounding_box()
        self.assertEqual(frame["width"], 800)
        body = page.locator(".diff-added .vditor-reset")
        prose = body.locator(":scope > p").first.bounding_box()
        for quote in body.locator(":scope > blockquote").all():
            box = quote.bounding_box()
            self.assertEqual((box["x"], box["width"]), (prose["x"], prose["width"]))

    def check_columns(self, layout, width):
        page = self.page
        # A width-only assertion misses quotes shifted left by a margin reset.
        mismatches = page.locator("#diff-visual-container").evaluate(
            """(root, {layout, width}) => {
                const errors = [];
                const rect = e => e.getBoundingClientRect();
                function aligned(el, ref) {
                    const a = rect(el), b = rect(ref);
                    if (Math.abs(a.left - b.left) > 0.5 || Math.abs(a.right - b.right) > 0.5)
                        errors.push([el.tagName, el.className, a.left, a.right, b.left, b.right]);
                }
                const area = root.parentElement;
                const style = getComputedStyle(area);
                const available = area.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
                const wide = innerWidth > 960;
                const split = layout === 'split' && wide;
                const expectedSingle = Math.min(available, width);
                const expectedWide = Math.min(available, wide ? width * 2 + 1 : width);
                if (Math.abs(rect(root).width - expectedWide) > 0.5 || area.scrollWidth > area.clientWidth)
                    errors.push(['column', rect(root).width, expectedWide, area.scrollWidth, area.clientWidth]);
                if (layout === 'split') aligned(root.querySelector('.diff-split-header'), root);
                for (const status of ['added', 'removed', 'modified', 'unchanged']) {
                    const row = root.querySelector('.diff-' + status);
                    if (split || status === 'modified') {
                        aligned(row, root);
                    } else {
                        const r = rect(row), rootR = rect(root);
                        const expectedCenter = rootR.left + rootR.width / 2;
                        const rowCenter = r.left + r.width / 2;
                        if (Math.abs(r.width - expectedSingle) > 0.5 || Math.abs(rowCenter - expectedCenter) > 0.5)
                            errors.push(['inline single row', status, r.width, expectedSingle, rowCenter, expectedCenter]);
                    }
                    for (const quote of row.querySelectorAll('.vditor-reset > blockquote')) {
                        if (quote.scrollWidth > quote.clientWidth) errors.push(['quote overflow', status]);
                    }
                }
                const unchangedRow = root.querySelector('.diff-unchanged');
                const bodies = unchangedRow.querySelectorAll('.vditor-reset');
                for (const [index, body] of bodies.entries()) {
                    const prose = body.querySelector(':scope > p');
                    if (!split) aligned(prose, unchangedRow);
                    else {
                        const edge = index === 0 ? 'left' : 'right';
                        if (Math.abs(rect(prose)[edge] - rect(root)[edge]) > 0.5)
                            errors.push(['split outer edge', edge]);
                    }
                    for (const el of body.children) aligned(el, prose);
                    for (const el of body.querySelectorAll('blockquote, svg.pele, table, img')) {
                        if (rect(el).left < rect(prose).left - 0.5 || rect(el).right > rect(prose).right + 0.5)
                            errors.push(['outside prose', el.tagName]);
                    }
                }
                if (layout === 'inline' && wide && available > width + 2) {
                    const modW = rect(root.querySelector('.diff-modified')).width;
                    const proseW = rect(unchangedRow).width;
                    if (modW <= proseW + 1) errors.push(['modified not expanded', modW, proseW]);
                }
                return errors;
            }""",
            {"layout": layout, "width": width},
        )
        self.assertEqual(mismatches, [])


@unittest.skipUnless(sync_playwright, "Install Playwright and Chromium for layout checks")
class TestMidDocumentHorizontalRule(unittest.TestCase):
    def _open_repo_note(self, old_text: str, new_text: str):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        note = root / "note.md"
        note.write_text(old_text, encoding="utf-8")
        for args in (["init", "-q"], ["add", "note.md"], ["commit", "-qm", "base"]):
            subprocess.run(
                ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
                cwd=root, check=True,
            )
        note.write_text(new_text, encoding="utf-8")

        server, _ = build_server(root, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_EXECUTABLE"))
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(f"http://127.0.0.1:{server.server_port}", wait_until="domcontentloaded")
        page.wait_for_selector("#diff-visual-container .diff-modified")
        page.wait_for_selector("#diff-loading.hidden", state="attached")
        return page

    def test_mid_document_thematic_breaks_not_yaml_front_matter(self):
        old_text = """## 2. 上一节

修改前。

---

## 3. MR 访问和信号调节

Debug 66…不使用单端时钟

---

## 4. 后续章节

正常内容。
"""
        new_text = """## 2. 上一节

修改后。

---

## 3. MR 访问和信号调节

Debug 66…不使用单端时钟

---

## 4. 后续章节

正常内容。

---

## 5. 新增小节

新增内容。

---
"""
        page = self._open_repo_note(old_text, new_text)
        for layout in ("inline", "split"):
            with self.subTest(layout=layout):
                page.click(f"#btn-visual-{layout}")
                page.wait_for_selector("#diff-loading.hidden", state="attached")
                info = page.locator("#diff-visual-container").evaluate(
                    """(root) => ({
                        yamlNodes: root.querySelectorAll('[data-type="yaml-front-matter"], .vditor-yml-front-matter, code.language-yaml').length,
                        unchangedH2: Array.from(root.querySelectorAll('.diff-unchanged h2')).map(el => el.textContent.trim()),
                        unchangedP: Array.from(root.querySelectorAll('.diff-unchanged p')).map(el => el.textContent.trim()),
                        unchangedHr: root.querySelectorAll('.diff-unchanged .vditor-reset hr').length,
                        addedH2: Array.from(root.querySelectorAll('.diff-added h2')).map(el => el.textContent.trim()),
                        addedHr: root.querySelectorAll('.diff-added .vditor-reset hr').length,
                    })"""
                )
                self.assertEqual(info["yamlNodes"], 0)
                self.assertIn("3. MR 访问和信号调节", info["unchangedH2"])
                self.assertIn("Debug 66…不使用单端时钟", info["unchangedP"])
                self.assertGreaterEqual(info["unchangedHr"], 2 if layout == "inline" else 4)
                self.assertIn("5. 新增小节", info["addedH2"])
                self.assertEqual(info["addedHr"], 2)

    def test_real_line_one_yaml_front_matter_preserved(self):
        old_text = """---
title: Hardware Note
---

## 1. 概述

旧内容。

---

## 3. MR 访问和信号调节

Debug 66…不使用单端时钟

---
"""
        new_text = old_text.replace("旧内容。", "新内容。")
        page = self._open_repo_note(old_text, new_text)
        info = page.locator("#diff-visual-container").evaluate(
            """(root) => ({
                yamlCount: root.querySelectorAll('[data-type="yaml-front-matter"], code.language-yaml').length,
                unchangedH2: Array.from(root.querySelectorAll('.diff-unchanged h2')).map(el => el.textContent.trim()),
                unchangedHr: root.querySelectorAll('.diff-unchanged .vditor-reset hr').length,
            })"""
        )
        self.assertGreaterEqual(info["yamlCount"], 1)
        self.assertIn("3. MR 访问和信号调节", info["unchangedH2"])
        self.assertEqual(info["unchangedHr"], 2)


@unittest.skipUnless(sync_playwright, "Install Playwright and Chromium for layout checks")
class TestListItemDiff(unittest.TestCase):
    def _open_repo_note(self, old_text: str, new_text: str):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        note = root / "list.md"
        note.write_text(old_text, encoding="utf-8")
        for args in (["init", "-q"], ["add", "list.md"], ["commit", "-qm", "base"]):
            subprocess.run(
                ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
                cwd=root, check=True,
            )
        note.write_text(new_text, encoding="utf-8")

        server, _ = build_server(root, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_EXECUTABLE"))
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(f"http://127.0.0.1:{server.server_port}", wait_until="domcontentloaded")
        page.wait_for_selector("#diff-visual-container .diff-added")
        page.wait_for_selector("#diff-loading.hidden", state="attached")
        return page

    def test_appended_list_items_keep_original_unchanged_and_preserve_nesting(self):
        old_text = (
            "- Debug 43… 原文\n"
            "  续行内容。\n"
            "  - 嵌套旧项\n"
        )
        new_text = (
            old_text
            + "- SCL/AVL… 第一条\n"
            + "  - 嵌套新项\n"
            + "- SCL/AVL… 第二条\n"
        )
        page = self._open_repo_note(old_text, new_text)
        for layout in ("inline", "split"):
            with self.subTest(layout=layout):
                page.click(f"#btn-visual-{layout}")
                page.wait_for_selector("#diff-loading.hidden", state="attached")
                info = page.locator("#diff-visual-container").evaluate(
                    """(root) => ({
                        modified: root.querySelectorAll('.diff-modified').length,
                        removed: root.querySelectorAll('.diff-removed').length,
                        unchanged: root.querySelectorAll('.diff-unchanged').length,
                        added: root.querySelectorAll('.diff-added').length,
                        unchangedNestedUl: root.querySelectorAll('.diff-unchanged ul ul').length,
                        addedNestedUl: root.querySelectorAll('.diff-added ul ul').length,
                        addedTopLi: root.querySelectorAll('.diff-added .vditor-reset > ul > li').length,
                        addedText: (root.querySelector('.diff-added')?.textContent || ''),
                    })"""
                )
                self.assertEqual(info["modified"], 0)
                self.assertEqual(info["removed"], 0)
                self.assertEqual(info["unchanged"], 1)
                self.assertEqual(info["added"], 1)
                self.assertGreaterEqual(info["unchangedNestedUl"], 1)
                self.assertEqual(info["addedNestedUl"], 1)
                self.assertEqual(info["addedTopLi"], 2)
                self.assertIn("SCL/AVL… 第一条", info["addedText"])
                self.assertIn("SCL/AVL… 第二条", info["addedText"])

    def test_appended_ordered_list_items_keep_continuous_numbering(self):
        old_text = "1. First\n1. Second\n"
        new_text = "1. First\n1. Second\n1. Third\n1. Fourth\n"
        page = self._open_repo_note(old_text, new_text)
        info = page.locator("#diff-visual-container").evaluate(
            """(root) => ({
                modified: root.querySelectorAll('.diff-modified').length,
                addedStart: root.querySelector('.diff-added ol')?.getAttribute('start'),
                addedItems: Array.from(root.querySelectorAll('.diff-added .vditor-reset > ol > li')).map(li => li.textContent.trim()),
            })"""
        )
        self.assertEqual(info["modified"], 0)
        self.assertEqual(info["addedStart"], "3")
        self.assertEqual(info["addedItems"], ["Third", "Fourth"])


@unittest.skipUnless(sync_playwright, "Install Playwright and Chromium for layout checks")
class TestReloadAndWebCommit(unittest.TestCase):
    def _setup_server(self, root: Path):
        server, watcher = build_server(root, port=0, poll_interval=0.2)
        watcher.start()
        self.addCleanup(watcher.stop)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_EXECUTABLE"))
        self.addCleanup(browser.close)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        return f"http://127.0.0.1:{server.server_port}", page

    def _init_git(self, root: Path, files: dict[str, str]):
        for name, content in files.items():
            (root / name).write_text(content, encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        subprocess.run(["git", "commit", "-qm", "base"], cwd=root, check=True)

    def test_picker_uses_file_commits_not_repository_parents(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self._init_git(root, {"note.md": "# Original\n"})
        first = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        (root / "note.md").write_text("# Updated\n", encoding="utf-8")
        subprocess.run(["git", "commit", "-qam", "second version"], cwd=root, check=True)
        second = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        (root / "other.md").write_text("# Other\n", encoding="utf-8")
        subprocess.run(["git", "add", "other.md"], cwd=root, check=True)
        subprocess.run(["git", "commit", "-qm", "unrelated"], cwd=root, check=True)
        base_url, page = self._setup_server(root)
        page.set_default_timeout(8000)
        page.goto(base_url + "/?file=note.md", wait_until="domcontentloaded")
        page.wait_for_selector(".diff-unchanged h1")
        page.click("#tab-git")
        for select in ["#select-base-ref", "#select-target-ref"]:
            self.assertEqual(page.locator(select + " option").evaluate_all("opts => opts.map(o => o.value)"),
                             ["WORKING", second, first, "EMPTY"])
        self.assertEqual(page.input_value("#select-base-ref"), second)
        page.click("#preset-latest-commit")
        page.wait_for_selector("#diff-visual-container h1:text-is('Original')")
        page.wait_for_selector("#diff-visual-container h1:text-is('Updated')")
        self.assertEqual(page.input_value("#select-base-ref"), first)
        self.assertEqual(page.input_value("#select-target-ref"), second)
        page.click("#preset-working")
        page.wait_for_selector(".diff-unchanged h1")
        self.assertEqual(page.input_value("#select-base-ref"), second)
        self.assertEqual(page.input_value("#select-target-ref"), "WORKING")

    def test_external_updates_are_quiet_unless_dirty(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self._init_git(root, {"note.md": "# Note\n\nOriginal paragraph.\n"})
        base_url, page = self._setup_server(root)
        page.set_default_timeout(10000)
        page.goto(base_url, wait_until="domcontentloaded")
        page.wait_for_selector(".diff-unchanged h1")
        (root / "note.md").write_text("# Note\n\nFrom disk.\n", encoding="utf-8")
        page.wait_for_selector("#diff-visual-container p:text-is('From disk.')")
        self.assertFalse(page.is_visible("#update-banner"))
        page.click("#mode-edit")
        editor = page.locator(".vditor-ir pre.vditor-reset")
        editor.locator("p").last.click()
        page.keyboard.press("End")
        page.keyboard.type(" My draft")
        page.wait_for_selector("#btn-save:enabled")
        (root / "note.md").write_text("# Note\n\nSecond disk update.\n", encoding="utf-8")
        page.wait_for_selector("#update-banner.banner-warn")
        self.assertIn("My draft", editor.inner_text())
        self.assertNotIn("Second disk update", editor.inner_text())

    def test_nested_file_creation_and_search_collapse(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "notes" / "deep").mkdir(parents=True)
        self._init_git(root, {"notes/deep/first.md": "# Nested\n"})
        base_url, page = self._setup_server(root)
        page.set_default_timeout(9000)
        page.goto(base_url, wait_until="domcontentloaded")
        page.wait_for_selector(".diff-unchanged h1")
        folder = page.locator(".tree-dir-row").first
        folder.click()
        self.assertEqual(page.locator(".tree-file-row").count(), 0)
        page.fill("#file-search", "deep/first")
        page.wait_for_selector(".tree-file-row")
        folder.click()
        self.assertEqual(page.locator(".tree-file-row").count(), 0)
        folder.click()
        page.fill("#file-search", "")
        self.assertEqual(page.locator(".tree-file-row").count(), 0)
        page.fill("#file-search", "unrelated")
        page.click("#btn-new-file")
        page.fill("#new-file-path", "notes/deep/sub/second")
        page.click("#btn-confirm-new-file")
        page.wait_for_selector(".tree-file-row.active[title='notes/deep/sub/second.md']")
        self.assertEqual(page.input_value("#file-search"), "")
        self.assertTrue((root / "notes/deep/sub/second.md").exists())

    def test_reload_preserves_opened_markdown_file(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self._init_git(root, {"a-first.md": "# First\n", "z-second.md": "# Second\n"})
        base_url, page = self._setup_server(root)

        page.goto(base_url, wait_until="domcontentloaded")
        page.wait_for_function("document.getElementById('current-file-path').textContent === 'a-first.md'")
        page.locator(".tree-file-row", has_text="z-second.md").click()
        page.wait_for_function("document.getElementById('current-file-path').textContent === 'z-second.md'")
        self.assertIn("file=z-second.md", page.url)

        page.reload(wait_until="domcontentloaded")
        page.wait_for_function("document.getElementById('current-file-path').textContent === 'z-second.md'")

        # Even visiting bare "/" should restore the last opened file from localStorage.
        page.goto(base_url, wait_until="domcontentloaded")
        page.wait_for_function("document.getElementById('current-file-path').textContent === 'z-second.md'")

    def test_web_commit_updates_diff_tree_and_badges_without_reload(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self._init_git(root, {"note.md": "# Note\n\nOriginal paragraph.\n"})
        (root / "note.md").write_text("# Note\n\nOriginal paragraph.\n\nNew section.\n", encoding="utf-8")
        base_url, page = self._setup_server(root)

        # Case 1: Modified tracked file
        page.goto(base_url, wait_until="domcontentloaded")
        page.wait_for_selector("#diff-visual-container .diff-added")
        page.click("#btn-commit")
        page.wait_for_selector("#modal-commit:not(.hidden)")
        page.click("#btn-confirm-commit")
        page.wait_for_selector("#modal-commit.hidden", state="attached")
        page.wait_for_function(
            """() =>
                document.getElementById('repo-dirty-badge').classList.contains('hidden') &&
                document.querySelectorAll('.tree-file-row .git-badge').length === 0 &&
                document.querySelectorAll('#diff-visual-container .diff-added, #diff-visual-container .diff-modified, #diff-visual-container .diff-removed').length === 0 &&
                document.querySelectorAll('#overview-markers .overview-marker').length === 0
            """
        )

        # Case 2: Brand-new untracked file (starts as EMPTY -> WORKING)
        (root / "fresh.md").write_text("# Fresh\n\nBrand new note.\n", encoding="utf-8")
        page.goto(f"{base_url}/?file=fresh.md", wait_until="domcontentloaded")
        page.wait_for_selector("#diff-visual-container .diff-added")
        page.click("#btn-commit")
        page.wait_for_selector("#modal-commit:not(.hidden)")
        page.click("#btn-confirm-commit")
        page.wait_for_selector("#modal-commit.hidden", state="attached")
        page.wait_for_function(
            """() => {
                const summary = document.getElementById('diff-ref-summary').textContent || '';
                return summary.includes('HEAD') &&
                    !summary.includes('EMPTY') &&
                    document.querySelectorAll('#diff-visual-container .diff-added').length === 0 &&
                    document.getElementById('repo-dirty-badge').classList.contains('hidden');
            }"""
        )

    def test_vditor_save_preserves_toc_blank_lines_and_short_table_separators(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        original = (
            "# XP6 XDDR 设计\n\n"
            "[TOC]\n\n"
            "## 1.2 参数\n"
            "| 参数 | 数值 | 说明 |\n"
            "| --- | --- | --- |\n"
            "| CLK | 1600 | 默认 |\n"
            "| BUS | 64 | 稳定 |\n\n"
            "## 7.1 信号\n"
            "| ID | 说明 |\n"
            "| --- | --- |\n"
            "| 1 | 保留 |\n\n"
            "## 7.2 约束\n"
            "| ID | 说明 |\n"
            "| --- | --- |\n"
            "| 2 | 保留 |\n"
        )
        self._init_git(root, {"xp6_xddr_design.md": original})
        base_url, page = self._setup_server(root)
        page.set_default_timeout(10000)
        page.goto(base_url, wait_until="domcontentloaded")
        page.wait_for_selector("#diff-visual-container .diff-unchanged")

        page.click("#mode-edit")
        editor = page.locator(".vditor-ir pre.vditor-reset")
        editor.wait_for(state="visible")

        # Edit one cell in section 1.2 table (first table in the document).
        cell = editor.locator("table").first.locator("tbody tr").first.locator("td").nth(1)
        cell.click()
        page.keyboard.type("X")
        page.wait_for_selector("#btn-save:enabled")
        page.click("#btn-save")
        page.wait_for_selector("#btn-save:disabled")

        saved_once = (root / "xp6_xddr_design.md").read_text(encoding="utf-8")
        self.assertIn("[TOC]", saved_once)
        self.assertNotIn("[toc]", saved_once)
        self.assertIn("## 1.2 参数\n| 参数 | 数值 | 说明 |\n| --- | --- | --- |", saved_once)
        self.assertIn("## 7.1 信号\n| ID | 说明 |\n| --- | --- |\n| 1 | 保留 |", saved_once)
        self.assertIn("## 7.2 约束\n| ID | 说明 |\n| --- | --- |\n| 2 | 保留 |", saved_once)
        self.assertIn("| BUS | 64 | 稳定 |", saved_once)
        self.assertIn("X", saved_once)

        # Visual diff should report exactly 1 modified block, 0 added, 0 removed.
        page.click("#mode-visual-diff")
        page.wait_for_selector("#diff-visual-container .diff-modified")
        page.wait_for_selector("#diff-loading.hidden", state="attached")
        counts = page.locator("#diff-visual-container").evaluate(
            """(root) => ({
                modified: root.querySelectorAll('.diff-modified').length,
                added: root.querySelectorAll('.diff-added').length,
                removed: root.querySelectorAll('.diff-removed').length,
            })"""
        )
        self.assertEqual(counts, {"modified": 1, "added": 0, "removed": 0})

        # Second consecutive edit & save in Edit mode must continue preserving untouched sections.
        page.click("#mode-edit")
        editor.wait_for(state="visible")
        cell2 = editor.locator("table").first.locator("tbody tr").first.locator("td").nth(1)
        cell2.click()
        page.keyboard.type("Y")
        page.wait_for_selector("#btn-save:enabled")
        page.click("#btn-save")
        page.wait_for_selector("#btn-save:disabled")

        saved_twice = (root / "xp6_xddr_design.md").read_text(encoding="utf-8")
        self.assertIn("[TOC]", saved_twice)
        self.assertNotIn("[toc]", saved_twice)
        self.assertIn("## 1.2 参数\n| 参数 | 数值 | 说明 |\n| --- | --- | --- |", saved_twice)
        self.assertIn("## 7.1 信号\n| ID | 说明 |\n| --- | --- |\n| 1 | 保留 |", saved_twice)
        self.assertIn("## 7.2 约束\n| ID | 说明 |\n| --- | --- |\n| 2 | 保留 |", saved_twice)
        self.assertIn("| BUS | 64 | 稳定 |", saved_twice)
        self.assertIn("Y", saved_twice)
