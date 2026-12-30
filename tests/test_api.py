"""Integration tests for the HTTP API, Git operations, conflict handling, and static assets."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from server import build_server


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "core.quotepath=false", *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
        text=True,
    )


class TestWorkbenchAPI(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        _git(self.repo, "init", "-b", "main")
        _git(self.repo, "config", "user.name", "Test User")
        _git(self.repo, "config", "user.email", "test@example.com")

        self.zh_name = "内核笔记.md"
        doc = self.repo / self.zh_name
        doc.write_text("# 大纲\n\n```mermaid\ngraph TD\n  A --> B\n```\n", encoding="utf-8")
        _git(self.repo, "add", self.zh_name)
        _git(self.repo, "commit", "-m", "init: 初始大纲")

        doc.write_text(
            "# 大纲\n\n```mermaid\ngraph TD\n  A --> B\n  B --> C\n```\n\n| 层 | 作用 |\n| --- | --- |\n| MM | 内存 |\n",
            encoding="utf-8",
        )
        _git(self.repo, "add", self.zh_name)
        _git(self.repo, "commit", "-m", "docs: 补充图和表")

        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        self.state_dir = Path(state.name)
        with patch.dict(os.environ, GITITOR_STATE_DIR=state.name):
            self.server, self.watcher = build_server(self.repo, host="127.0.0.1", port=0, poll_interval=5.0)
        port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.watcher.stop()
        self.tmp.cleanup()

    def _req(self, path: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict | bytes, str]:
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read()
                ctype = resp.headers.get("Content-Type", "")
                if "application/json" in ctype:
                    return resp.status, json.loads(raw.decode("utf-8")), ctype
                return resp.status, raw, ctype
        except urllib.error.HTTPError as err:
            raw = err.read()
            ctype = err.headers.get("Content-Type", "")
            if "application/json" in ctype:
                return err.code, json.loads(raw.decode("utf-8")), ctype
            return err.code, raw, ctype

    def test_review_api(self):
        path = urllib.parse.quote(self.zh_name)
        base = "/api/comments"
        self.assertEqual(self._req(base)[1], {"comments": []})
        diff = self._req(f"/api/git/diff?path={path}&base=HEAD&target=WORKING")[1]
        body = {"path": self.zh_name, "text": "检查这一行", "line": 11, "sha256": diff["targetSha256"]}
        code, item, _ = self._req(base, "POST", body)
        self.assertEqual(code, 201)
        self.assertEqual((item["quote"], item["ref"], item["status"]), ("| MM | 内存 |", "WORKING", "open"))
        url = base + "/" + item["id"]
        self.assertEqual(self._req(url)[1], item)
        self.assertEqual(self._req(f"{base}?path={path}&status=open")[1]["comments"], [item])
        self.assertEqual(self._req(base + "?path=other.md")[1]["comments"], [])
        update = {"text": "检查术语", "reply": "已核实", "status": "done", "version": item["version"]}
        code, done, _ = self._req(url, "PATCH", update)
        self.assertEqual((code, done["status"], done["reply"], done["version"]), (200, "done", "已核实", 2))
        self.assertEqual(self._req(url, "PATCH", update)[0], 409)
        self.assertEqual(self._req(base + "?status=open")[1]["comments"], [])
        self.assertEqual(self._req(base + "?status=done")[1]["comments"], [done])
        self.assertEqual(self._req(url, "PATCH", {"status": "open"})[1]["text"], "检查术语")
        self.assertEqual(self._req("/api/info")[1]["dirtyCount"], 0)
        self.assertEqual(list(self.repo.glob("*.sqlite3")), [])

    def test_review_selection_and_legacy_database(self):
        from app.git_service import sha256_text

        db = self.state_dir / (sha256_text(str(self.repo.resolve())) + ".sqlite3")
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("""CREATE TABLE comments (
                id TEXT PRIMARY KEY, path TEXT, ref TEXT, line INTEGER, sha256 TEXT, quote TEXT,
                previousLine TEXT, nextLine TEXT, text TEXT, reply TEXT DEFAULT '',
                status TEXT DEFAULT 'open', version INTEGER DEFAULT 1, createdAt TEXT, updatedAt TEXT
            )""")
            conn.execute("INSERT INTO comments (id,path,quote,text) VALUES ('old',?,'# 大纲','原批注')",
                         (self.zh_name,))
        code, legacy, _ = self._req("/api/comments/old")
        self.assertEqual((code, legacy["quote"], legacy["selectedText"]), (200, "# 大纲", ""))
        self.assertEqual(self._req("/api/comments/old", "PATCH", {"status": "done"})[1]["text"], "原批注")
        body = {"path": self.zh_name, "line": 11, "text": "术语", "selectedText": "内存"}
        code, item, _ = self._req("/api/comments", "POST", body)
        self.assertEqual((code, item["selectedText"], item["quote"]), (201, "内存", "| MM | 内存 |"))
        self.assertEqual(self._req("/api/comments/" + item["id"])[1]["selectedText"], "内存")
        for invalid in (123, "a" * 16001):
            self.assertEqual(self._req("/api/comments", "POST", body | {"selectedText": invalid})[0], 400)

    def test_review_validation_and_historical_versions(self):
        path = urllib.parse.quote(self.zh_name)
        base = "/api/comments"
        body = {"path": self.zh_name, "text": "内容", "line": 1}
        for invalid in ({"path": "../other.md"}, {"path": "note.txt"}, {"line": True},
                        {"line": 0}, {"line": 2}, {"line": 1000}, {"text": " "}, {"ref": []}):
            with self.subTest(invalid=invalid):
                self.assertEqual(self._req(base, "POST", body | invalid)[0], 400)
        self.assertEqual(self._req(base + "?status=unknown")[0], 400)
        self.assertEqual(self._req(base + "/unknown")[0], 404)
        self.assertEqual(self._req(base + "/unknown", "PATCH", {"status": "done"})[0], 404)
        sha = self._req(f"/api/file?path={path}")[1]["sha256"]
        (self.repo / self.zh_name).write_text("# 另一个标题", encoding="utf-8")
        self.assertEqual(self._req(base, "POST", body | {"sha256": sha})[0], 409)
        head_sha = self._req("/api/info")[1]["headSha"]
        code, item, _ = self._req(base, "POST", body | {"ref": "HEAD", "sha256": sha})
        self.assertEqual(
            (code, item["ref"], item["commitSha"], item["targetSide"], item["quote"]),
            (201, head_sha, head_sha, "historical", "# 大纲"),
        )
        for invalid in ({"line": 5}, {"status": "closed"}, {"reply": 42}, {"text": ""}):
            self.assertEqual(self._req(base + "/" + item["id"], "PATCH", invalid)[0], 400)

    def test_review_pinned_ref_live_relocation_and_commits(self):
        path = urllib.parse.quote(self.zh_name)
        base = "/api/comments"
        orig_head = self._req("/api/info")[1]["headSha"]

        # Create one comment on HEAD (should pin to orig_head) and one multi-line on WORKING.
        code, head_item, _ = self._req(
            base, "POST", {"path": self.zh_name, "ref": "HEAD", "line": 1, "endLine": 3, "text": "旧版意见"}
        )
        self.assertEqual(code, 201)
        self.assertEqual((head_item["ref"], head_item["commitSha"], head_item["endLine"]), (orig_head, orig_head, 3))
        self.assertEqual((head_item["targetSide"], head_item["anchorStatus"]), ("historical", "exact"))

        code, work_item, _ = self._req(
            base, "POST", {"path": self.zh_name, "ref": "WORKING", "line": 9, "endLine": 11, "text": "核对表格"}
        )
        self.assertEqual(code, 201)
        self.assertEqual((work_item["targetSide"], work_item["anchorStatus"], work_item["currentLine"], work_item["currentEndLine"]), ("working", "exact", 9, 11))

        # Validation: endLine < line and endLine > len(lines) rejected.
        self.assertEqual(self._req(base, "POST", {"path": self.zh_name, "line": 11, "endLine": 10, "text": "bad"})[0], 400)
        self.assertEqual(self._req(base, "POST", {"path": self.zh_name, "line": 11, "endLine": 12, "text": "bad"})[0], 400)

        # Shift lines down and modify line 1's heading, then commit.
        doc = self.repo / self.zh_name
        updated = "前置说明。\n\n" + doc.read_text(encoding="utf-8").replace("# 大纲", "# 新大纲")
        doc.write_text(updated, encoding="utf-8")
        commit_res = self._req("/api/git/commit", "POST", {"message": "docs: shift", "paths": [self.zh_name]})[1]
        self.assertNotEqual(commit_res["shortSha"], orig_head[:7])

        # HEAD comment stays pinned to orig_head and reports anchorStatus=changed.
        h_after = self._req(f"{base}/{head_item['id']}")[1]
        self.assertEqual(h_after["ref"], orig_head)
        self.assertEqual((h_after["anchorStatus"], h_after["currentLine"], h_after["fileExists"]), ("changed", None, True))

        # WORKING comment relocates cleanly by +2 lines.
        w_after = self._req(f"{base}/{work_item['id']}")[1]
        self.assertEqual((w_after["anchorStatus"], w_after["currentLine"], w_after["currentEndLine"]), ("relocated", 11, 13))

        # Create a comment on a temporary file, then delete the file -> file_missing filtered by existingOnly=1.
        tmp_name = "ephemeral.md"
        (self.repo / tmp_name).write_text("# Temp\n", encoding="utf-8")
        ghost = self._req(base, "POST", {"path": tmp_name, "line": 1, "text": "待删"})[1]
        (self.repo / tmp_name).unlink()
        g_after = self._req(f"{base}/{ghost['id']}")[1]
        self.assertEqual((g_after["fileExists"], g_after["anchorStatus"], g_after["currentLine"]), (False, "file_missing", None))
        existing_ids = [c["id"] for c in self._req(f"{base}?status=open&existingOnly=1")[1]["comments"]]
        self.assertNotIn(ghost["id"], existing_ids)
        self.assertIn(work_item["id"], existing_ids)

    def test_review_multi_round_messages_and_delete(self):
        base = "/api/comments"
        item = self._req(base, "POST", {"path": self.zh_name, "line": 1, "text": "第一轮提问"})[1]
        self.assertEqual(item["awaiting"], "ai")
        self.assertEqual(len(item["messages"]), 1)
        self.assertEqual(item["messages"][0]["author"], "user")

        # Invalid author / bad payload rejected.
        self.assertEqual(self._req(f"{base}/{item['id']}/messages", "POST", {"author": "bot", "text": "hi"})[0], 400)
        self.assertEqual(self._req(f"{base}/{item['id']}/messages", "POST", {"author": "ai", "text": "   "})[0], 400)

        # Round 1: AI replies and marks done.
        code, r1, _ = self._req(
            f"{base}/{item['id']}/messages",
            "POST",
            {"author": "ai", "text": "已补充说明", "status": "done", "version": item["version"]},
        )
        self.assertEqual(code, 200)
        self.assertEqual((r1["status"], r1["awaiting"], r1["reply"], r1["version"]), ("done", "none", "已补充说明", 2))
        self.assertTrue(r1["resolvedSha256"])
        self.assertTrue(r1["resolvedCommit"])
        self.assertEqual(len(r1["messages"]), 2)

        # Stale version conflict returns 409.
        self.assertEqual(
            self._req(
                f"{base}/{item['id']}/messages",
                "POST",
                {"author": "user", "text": "冲突追问", "version": item["version"]},
            )[0],
            409,
        )

        # Round 2: user follows up and reopens -> awaiting switches back to ai, resolved cleared.
        code, r2, _ = self._req(
            f"{base}/{item['id']}/messages",
            "POST",
            {"author": "user", "text": "请再补充边界条件", "status": "open", "version": r1["version"]},
        )
        self.assertEqual(code, 200)
        self.assertEqual((r2["status"], r2["awaiting"], r2["resolvedSha256"], r2["resolvedCommit"]), ("open", "ai", "", ""))
        self.assertEqual([m["author"] for m in r2["messages"]], ["user", "ai", "user"])
        self.assertIn(item["id"], [c["id"] for c in self._req(f"{base}?status=open&awaiting=ai")[1]["comments"]])

        # Round 2 AI reply while keeping open -> awaiting=user.
        r2_ai = self._req(
            f"{base}/{item['id']}/messages",
            "POST",
            {"author": "ai", "text": "边界条件已更新", "version": r2["version"]},
        )[1]
        self.assertEqual((r2_ai["status"], r2_ai["awaiting"]), ("open", "user"))
        self.assertEqual([c["id"] for c in self._req(f"{base}?awaiting=user")[1]["comments"]], [item["id"]])

        # Clear-done refuses status=open.
        self.assertEqual(self._req(f"{base}?status=open", "DELETE")[0], 400)

        # Create a second done comment and clear only done comments.
        done_item = self._req(base, "POST", {"path": self.zh_name, "line": 1, "text": "已完成项"})[1]
        self._req(f"{base}/{done_item['id']}", "PATCH", {"status": "done"})
        del_res = self._req(f"{base}?status=done&path={urllib.parse.quote(self.zh_name)}", "DELETE")[1]
        self.assertEqual(del_res["deletedCount"], 1)
        self.assertIsNone(self._req(f"{base}/{done_item['id']}")[1].get("id"))
        self.assertEqual(self._req(f"{base}/{item['id']}")[0], 200)

        # Single delete.
        self.assertEqual(self._req(f"{base}/{item['id']}", "DELETE")[0], 200)
        self.assertEqual(self._req(f"{base}/{item['id']}", "DELETE")[0], 404)

    def test_info_and_tree(self) -> None:
        code, info, _ = self._req("/api/info")
        self.assertEqual(code, 200)
        self.assertTrue(info["isGitRepo"])
        self.assertTrue(info["hasHead"])
        self.assertEqual(info["branch"], "main")
        self.assertEqual(info["dirtyCount"], 0)

        code, tree, _ = self._req("/api/tree")
        self.assertEqual(code, 200)
        self.assertEqual([x["path"] for x in tree["items"]], [self.zh_name])

    def test_tree_skips_directory_links_and_empty_folders(self):
        (self.repo / "empty").mkdir()
        nested = self.repo / "notes" / "sub"
        nested.mkdir(parents=True)
        (nested / "new.md").write_text("# New", encoding="utf-8")
        try:
            (nested / "back").symlink_to(self.repo, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Directory links unavailable")
        code, tree, _ = self._req("/api/tree")
        self.assertEqual(code, 200)
        self.assertEqual([item["path"] for item in tree["items"]], ["notes", self.zh_name])
        children = tree["items"][0]["children"][0]["children"]
        self.assertEqual([item["path"] for item in children], ["notes/sub/new.md"])
        file_mtime = children[0]["mtime"]
        self.assertGreater(file_mtime, 0)
        self.assertEqual(tree["items"][0]["mtime"], file_mtime)

    def test_file_read_write_conflict_and_force(self) -> None:
        qpath = urllib.parse.quote(self.zh_name)
        code, fdata, _ = self._req(f"/api/file?path={qpath}&ref=WORKING")
        self.assertEqual(code, 200)
        orig_sha = fdata["sha256"]

        # Simulate external write on disk
        doc = self.repo / self.zh_name
        doc.write_text(fdata["content"] + "\n外部新增行。\n", encoding="utf-8")
        self.watcher.scan_once()

        # Save with stale sha -> 409 conflict
        code, err_data, _ = self._req(
            "/api/file",
            method="PUT",
            body={"path": self.zh_name, "content": "# 覆盖内容\n", "baseSha256": orig_sha},
        )
        self.assertEqual(code, 409)
        self.assertTrue(err_data["conflict"])
        self.assertIn("外部新增行", err_data["latestContent"])

        # PREV_DISK -> WORKING diff should show the external line
        code, prev_diff, _ = self._req(f"/api/git/diff?path={qpath}&base=PREV_DISK&target=WORKING")
        self.assertEqual(code, 200)
        self.assertIn("+外部新增行。", prev_diff["unifiedDiff"])

        # Force save succeeds
        code, save_ok, _ = self._req(
            "/api/file",
            method="PUT",
            body={"path": self.zh_name, "content": "# 强制保存\n", "baseSha256": orig_sha, "force": True},
        )
        self.assertEqual(code, 200)
        self.assertNotEqual(save_ok["sha256"], orig_sha)

    def test_git_log_diff_and_commit(self) -> None:
        qpath = urllib.parse.quote(self.zh_name)
        # Modify working file so WORKING virtual entry appears and PREV_DISK snapshot is recorded
        doc = self.repo / self.zh_name
        doc.write_text(doc.read_text(encoding="utf-8") + "\n## 临时小节\n", encoding="utf-8")
        self.watcher.scan_once()

        code, log_data, _ = self._req(f"/api/git/log?path={qpath}")
        self.assertEqual(code, 200)
        self.assertTrue(log_data["hasWorkingChanges"])
        self.assertTrue(log_data["hasPrevDisk"])
        self.assertEqual(log_data["commits"][0]["ref"], "WORKING")
        self.assertEqual(len(log_data["commits"]), 3)  # WORKING + 2 commits

        # HEAD -> WORKING diff
        code, d1, _ = self._req(f"/api/git/diff?path={qpath}&base=HEAD&target=WORKING")
        self.assertEqual(code, 200)
        self.assertIn("## 临时小节", d1["unifiedDiff"])
        self.assertGreaterEqual(d1["stats"]["addedBlocks"], 1)

        # HEAD~1 -> HEAD diff (contains modified mermaid)
        code, d2, _ = self._req(f"/api/git/diff?path={qpath}&base=HEAD~1&target=HEAD")
        self.assertEqual(code, 200)
        self.assertIn("B --> C", d2["unifiedDiff"])
        mermaid_mods = [b for b in d2["blockDiff"]["blocks"] if b["status"] == "modified" and b["kind"] == "mermaid"]
        self.assertEqual(len(mermaid_mods), 1)

        # Commit working change
        code, commit_res, _ = self._req(
            "/api/git/commit",
            method="POST",
            body={"message": "docs: 提交临时小节", "paths": [self.zh_name]},
        )
        self.assertEqual(code, 200)
        self.assertTrue(commit_res["shortSha"])

        code, log_after, _ = self._req(f"/api/git/log?path={qpath}")
        self.assertEqual(code, 200)
        self.assertFalse(log_after["hasWorkingChanges"])
        self.assertFalse(log_after["hasPrevDisk"])
        self.assertEqual(len(log_after["commits"]), 3)

    def test_path_traversal_and_static_assets(self) -> None:
        code, _, _ = self._req("/api/file?path=../secret.md")
        self.assertEqual(code, 400)

        code, _, _ = self._req("/api/file?path=.git/config")
        self.assertEqual(code, 400)

        code, _, _ = self._req(f"/api/git/diff?path={urllib.parse.quote(self.zh_name)}&base=-evil&target=WORKING")
        self.assertEqual(code, 400)

        code, raw, ctype = self._req("/vendor/vditor/dist/index.min.js")
        self.assertEqual(code, 200)
        self.assertIn("javascript", ctype)
        self.assertGreater(len(raw), 10_000)

    def test_local_diagram_renderer(self) -> None:
        code, raw, _ = self._req("/")
        self.assertEqual(code, 200)
        html = raw.decode("utf-8")
        # Vditor checks this ID before loading its own Mermaid.js bundle.
        script = re.search(r'<script id="vditorMermaidScript" src="(/vendor/pele/[^"]+)"', html)
        self.assertIsNotNone(script)
        self.assertLess(script.start(), html.index('src="/app.js"'))
        for path in (script.group(1), "/diagrams.js"):
            with self.subTest(path=path):
                code, raw, ctype = self._req(path)
                self.assertEqual(code, 200)
                self.assertIn("javascript", ctype)
                self.assertTrue(raw)

    def test_git_init_on_non_git_directory(self) -> None:
        with tempfile.TemporaryDirectory() as plain_dir:
            srv, w = build_server(Path(plain_dir), host="127.0.0.1", port=0, poll_interval=5.0)
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                url = f"http://127.0.0.1:{srv.server_address[1]}"
                with urllib.request.urlopen(f"{url}/api/info", timeout=5) as r:
                    info = json.loads(r.read().decode("utf-8"))
                self.assertFalse(info["isGitRepo"])

                req = urllib.request.Request(
                    f"{url}/api/git/init",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as r:
                    init_info = json.loads(r.read().decode("utf-8"))
                self.assertTrue(init_info["isGitRepo"])
            finally:
                srv.shutdown()
                srv.server_close()
                w.stop()

    def test_frontend_dom_ids_consistent(self) -> None:
        code, raw, ctype = self._req("/")
        self.assertEqual(code, 200)
        self.assertIn("text/html", ctype)
        html = raw.decode("utf-8")

        for required_id in (
            "diff-overview-bar",
            "overview-track",
            "overview-viewport",
            "overview-markers",
            "overview-tooltip",
            "btn-visual-split",
            "btn-visual-inline",
            "mode-visual-diff",
            "btn-lang",
        ):
            self.assertIn(f'id="{required_id}"', html)

        # Ensure traffic-light legend above overview bar was removed
        self.assertNotIn("overview-legend", html)

        # Ensure Visual Diff tab and inline layout are active by default
        self.assertRegex(html, r'id="mode-visual-diff"[^>]*class="[^"]*\bactive\b')
        self.assertRegex(html, r'id="btn-visual-inline"[^>]*class="[^"]*\bactive\b')

        # Ensure i18n module is served cleanly
        i18n_code, i18n_raw, i18n_ct = self._req("/i18n.js")
        self.assertEqual(i18n_code, 200)
        self.assertIn("javascript", i18n_ct)
        i18n_js = i18n_raw.decode("utf-8")

        html_ids = set(re.findall(r'\bid="([^"]+)"', html))
        static_dir = Path(__file__).resolve().parent.parent / "static"
        app_js = (static_dir / "app.js").read_text(encoding="utf-8")
        diff_js = (static_dir / "diff_view.js").read_text(encoding="utf-8")
        diagrams_js = (static_dir / "diagrams.js").read_text(encoding="utf-8")
        review_js = (static_dir / "review.js").read_text(encoding="utf-8")
        frontend_js = "\n".join((app_js, diff_js, diagrams_js, review_js))

        cache_block = re.search(r"const ids = \[(.*?)\];", app_js, re.DOTALL)
        self.assertIsNotNone(cache_block, "cacheElements ids array not found in app.js")
        app_ids = set(re.findall(r'"([^"]+)"', cache_block.group(1)))
        dom_ids = set(re.findall(r'document\.getElementById\("([^"]+)"\)', frontend_js))

        dom_ids.update(re.findall(r'byId\("([^"]+)"\)', review_js))
        missing_ids = sorted((app_ids | dom_ids) - html_ids)
        self.assertEqual(missing_ids, [], f"Missing DOM IDs in index.html: {missing_ids}")

        # Verify i18n key coverage and zh/en parity
        zh_block = re.search(r"zh:\s*\{(.*?)\n  \},\n  en:", i18n_js, re.DOTALL)
        en_block = re.search(r"en:\s*\{(.*?)\n  \},\n\};", i18n_js, re.DOTALL)
        self.assertIsNotNone(zh_block, "zh dictionary not found in i18n.js")
        self.assertIsNotNone(en_block, "en dictionary not found in i18n.js")
        zh_keys = set(re.findall(r'^\s*"([^"]+)":', zh_block.group(1), re.MULTILINE))
        en_keys = set(re.findall(r'^\s*"([^"]+)":', en_block.group(1), re.MULTILINE))
        self.assertEqual(sorted(zh_keys - en_keys), [], "Keys missing in en dictionary")
        self.assertEqual(sorted(en_keys - zh_keys), [], "Keys missing in zh dictionary")

        used_html_keys = set(re.findall(r'data-i18n(?:-[a-z]+)?="([^"]+)"', html))
        used_js_keys = set(re.findall(r'\bt\("([^"]+)"', frontend_js))
        used_js_keys |= set(re.findall(r':\s*"(diff\.(?:kind|status|ref)[A-Za-z]+)"', diff_js))
        missing_i18n = sorted((used_html_keys | used_js_keys) - (zh_keys & en_keys))
        self.assertEqual(missing_i18n, [], f"Missing i18n keys: {missing_i18n}")

    def test_put_file_preserves_untouched_table_formatting(self) -> None:
        name = "format-test.md"
        original = (
            "# 文档\n\n"
            "第一段原文。\n\n"
            "| 列A | 列B |\n"
            "| --- | --- |\n"
            "| 1 | 2 |\n"
        )
        (self.repo / name).write_text(original, encoding="utf-8")
        qpath = urllib.parse.quote(name)
        code, fdata, _ = self._req(f"/api/file?path={qpath}&ref=WORKING")
        self.assertEqual(code, 200)

        vditor_output = (
            "# 文档\n\n"
            "第一段改动后。\n\n"
            "| 列A | 列B |\n"
            "| ---- | ---- |\n"
            "| 1    | 2    |\n"
        )
        code, res, _ = self._req(
            "/api/file",
            method="PUT",
            body={"path": name, "content": vditor_output, "baseSha256": fdata["sha256"]},
        )
        self.assertEqual(code, 200)
        on_disk = (self.repo / name).read_text(encoding="utf-8")
        self.assertIn("第一段改动后。", on_disk)
        self.assertIn("| --- | --- |", on_disk)
        self.assertIn("| 1 | 2 |", on_disk)
        self.assertEqual(res["content"], on_disk)

    def test_put_file_uses_editor_baseline_and_guards_stale_force_overwrite(self) -> None:
        name = "baseline-test.md"
        original = (
            "# 设计\n\n"
            "[TOC]\n\n"
            "## 1.2 参数\n"
            "| 键 | 值 |\n"
            "| --- | --- |\n"
            "| A | 1 |\n"
            "| B | 2 |\n\n"
            "## 7.1 信号\n"
            "| ID | 备注 |\n"
            "| --- | --- |\n"
            "| 1 | 保留 |\n"
        )
        doc = self.repo / name
        doc.write_text(original, encoding="utf-8")
        qpath = urllib.parse.quote(name)
        code, fdata, _ = self._req(f"/api/file?path={qpath}&ref=WORKING")
        self.assertEqual(code, 200)

        baseline = (
            "# 设计\n\n"
            "[toc]\n\n"
            "## 1.2 参数\n\n"
            "| 键 | 值 |\n"
            "| -- | -- |\n"
            "| A  | 1  |\n"
            "| B  | 2  |\n\n"
            "## 7.1 信号\n\n"
            "| ID | 备注 |\n"
            "| -- | ---- |\n"
            "| 1  | 保留 |\n"
        )
        edited = baseline.replace("| A  | 1  |", "| A  | 9  |")
        code, res, _ = self._req(
            "/api/file",
            method="PUT",
            body={
                "path": name,
                "content": edited,
                "baseSha256": fdata["sha256"],
                "editorBaseline": baseline,
            },
        )
        self.assertEqual(code, 200)
        on_disk = doc.read_text(encoding="utf-8")
        self.assertIn("[TOC]", on_disk)
        self.assertIn("## 1.2 参数\n| 键 | 值 |\n| --- | --- |", on_disk)
        self.assertIn("## 7.1 信号\n| ID | 备注 |\n| --- | --- |\n| 1 | 保留 |", on_disk)
        self.assertIn("9", on_disk)
        self.assertEqual(res["content"], on_disk)

        # Simulate an external edit modifying section 7.1 before a forced overwrite.
        external = original.replace("| 1 | 保留 |", "| 1 | 外部新内容 |")
        doc.write_text(external, encoding="utf-8")
        code, _res2, _ = self._req(
            "/api/file",
            method="PUT",
            body={
                "path": name,
                "content": edited,
                "baseSha256": fdata["sha256"],
                "editorBaseline": baseline,
                "force": True,
            },
        )
        self.assertEqual(code, 200)
        forced_disk = doc.read_text(encoding="utf-8")
        # Stale baseline must NOT resurrect the external disk content on a forced overwrite.
        self.assertNotIn("外部新内容", forced_disk)
        self.assertIn("保留", forced_disk)

    def test_file_download_working_historical_and_validation(self) -> None:
        qpath = urllib.parse.quote(self.zh_name)
        url = f"{self.base_url}/api/file/download?path={qpath}&ref=WORKING"
        with urllib.request.urlopen(url, timeout=5) as resp:
            body = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            disp = resp.headers.get("Content-Disposition", "")
        self.assertIn("text/markdown", ctype)
        self.assertIn("attachment;", disp)
        self.assertIn(f"filename*=UTF-8''{urllib.parse.quote(self.zh_name, safe='')}", disp)
        self.assertEqual(body, (self.repo / self.zh_name).read_bytes())

        # Historical ref download appends sanitized ref suffix and returns old content.
        hist_url = f"{self.base_url}/api/file/download?path={qpath}&ref=HEAD~1"
        with urllib.request.urlopen(hist_url, timeout=5) as resp:
            hist_body = resp.read().decode("utf-8")
            hist_disp = resp.headers.get("Content-Disposition", "")
        self.assertIn("-HEAD-1.md", urllib.parse.unquote(hist_disp))
        self.assertNotIn("B --> C", hist_body)

        # Validation: path traversal -> 400, non-.md -> 400, missing .md -> 404.
        self.assertEqual(self._req("/api/file/download?path=../secret.md")[0], 400)
        (self.repo / "plain.txt").write_text("hi", encoding="utf-8")
        self.assertEqual(self._req("/api/file/download?path=plain.txt")[0], 400)
        self.assertEqual(self._req("/api/file/download?path=missing.md")[0], 404)

    def test_local_image_and_svg_assets_across_revisions(self) -> None:
        assets_dir = self.repo / "docs" / "assets"
        assets_dir.mkdir(parents=True)
        svg_v1 = b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect fill="red" width="40" height="20"/></svg>'
        svg_v2 = b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect fill="green" width="40" height="20"/></svg>'
        # Minimal valid 1x1 PNG
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
            b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        svg_path = assets_dir / "diagram.svg"
        png_name = "图 1.png"
        png_path = assets_dir / png_name
        svg_path.write_bytes(svg_v1)
        png_path.write_bytes(png_bytes)
        _git(self.repo, "add", "docs/assets")
        _git(self.repo, "commit", "-m", "assets: add v1")

        # Update SVG in WORKING while HEAD retains v1.
        svg_path.write_bytes(svg_v2)

        with urllib.request.urlopen(f"{self.base_url}/api/asset?path=docs/assets/diagram.svg&ref=WORKING", timeout=5) as r:
            self.assertEqual(r.read(), svg_v2)
            self.assertEqual(r.headers.get("Content-Type"), "image/svg+xml")
            self.assertEqual(r.headers.get("Content-Security-Policy"), "sandbox")
            self.assertEqual(r.headers.get("X-Content-Type-Options"), "nosniff")

        with urllib.request.urlopen(f"{self.base_url}/api/asset?path=docs/assets/diagram.svg&ref=HEAD", timeout=5) as r:
            self.assertEqual(r.read(), svg_v1)

        enc_png = urllib.parse.quote(f"docs/assets/{png_name}")
        with urllib.request.urlopen(f"{self.base_url}/api/asset?path={enc_png}&ref=WORKING", timeout=5) as r:
            self.assertEqual(r.read(), png_bytes)
            self.assertEqual(r.headers.get("Content-Type"), "image/png")

        # Security and validation checks.
        self.assertEqual(self._req("/api/asset?path=../escape.png")[0], 400)
        self.assertEqual(self._req(f"/api/asset?path={urllib.parse.quote(self.zh_name)}")[0], 400)
        self.assertEqual(self._req("/api/asset?path=docs/assets/missing.png")[0], 404)

        code, raw, ctype = self._req("/assets.js")
        self.assertEqual(code, 200)
        self.assertIn("javascript", ctype)
        self.assertTrue(raw)

    def test_git_status_lists_non_md_files_links_assets_and_commits_selected_paths(self) -> None:
        (self.repo / "docs" / "sub" / "img").mkdir(parents=True)
        (self.repo / "docs" / "assets").mkdir(parents=True)
        (self.repo / "scripts").mkdir(parents=True)

        note_path = self.repo / "docs" / "sub" / "note.md"
        note_path.write_text(
            "# Notes\n\n"
            "![arch](../assets/arch.svg)\n\n"
            '<img src="./img/pic.png" alt="pic">\n\n'
            "```markdown\n"
            "![ignored](../assets/ignored.svg)\n"
            "```\n",
            encoding="utf-8",
        )
        svg_path = self.repo / "docs" / "assets" / "arch.svg"
        svg_path.write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding="utf-8")
        (self.repo / "docs" / "sub" / "img" / "pic.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (self.repo / "docs" / "assets" / "ignored.svg").write_text("<svg/>", encoding="utf-8")
        (self.repo / "scripts" / "tool.py").write_text("print('hi')\n", encoding="utf-8")

        qdoc = urllib.parse.quote("docs/sub/note.md")
        code, status, _ = self._req(f"/api/git/status?path={qdoc}")
        self.assertEqual(code, 200)
        by_path = {item["path"]: item for item in status["items"]}
        self.assertEqual(
            set(by_path),
            {
                "docs/sub/note.md",
                "docs/assets/arch.svg",
                "docs/sub/img/pic.png",
                "docs/assets/ignored.svg",
                "scripts/tool.py",
            },
        )
        self.assertTrue(by_path["docs/sub/note.md"]["isCurrent"])
        self.assertTrue(by_path["docs/sub/note.md"]["isMarkdown"])
        self.assertTrue(by_path["docs/assets/arch.svg"]["linkedToCurrent"])
        self.assertTrue(by_path["docs/assets/arch.svg"]["isAsset"])
        self.assertTrue(by_path["docs/sub/img/pic.png"]["linkedToCurrent"])
        self.assertFalse(by_path["docs/assets/ignored.svg"]["linkedToCurrent"])
        self.assertFalse(by_path["scripts/tool.py"]["linkedToCurrent"])
        self.assertFalse(by_path["scripts/tool.py"]["isMarkdown"])

        # Commit only note + linked assets; unrelated files stay uncommitted.
        code, _, _ = self._req(
            "/api/git/commit",
            "POST",
            {
                "message": "docs: add note with assets",
                "paths": ["docs/sub/note.md", "docs/assets/arch.svg", "docs/sub/img/pic.png"],
            },
        )
        self.assertEqual(code, 200)
        rem = [x["path"] for x in self._req("/api/git/status")[1]["items"]]
        self.assertEqual(set(rem), {"docs/assets/ignored.svg", "scripts/tool.py"})

        # Deleting a tracked non-Markdown file shows status="D" and commits cleanly via paths.
        svg_path.unlink()
        after_del = {x["path"]: x for x in self._req("/api/git/status")[1]["items"]}
        self.assertEqual(after_del["docs/assets/arch.svg"]["status"], "D")
        code, _, _ = self._req(
            "/api/git/commit",
            "POST",
            {"message": "chore: remove old svg", "paths": ["docs/assets/arch.svg"]},
        )
        self.assertEqual(code, 200)
        rem2 = [x["path"] for x in self._req("/api/git/status")[1]["items"]]
        self.assertNotIn("docs/assets/arch.svg", rem2)
        self.assertEqual(set(rem2), {"docs/assets/ignored.svg", "scripts/tool.py"})


if __name__ == "__main__":
    unittest.main()
