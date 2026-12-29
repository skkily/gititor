"""Local review notes, kept outside the Markdown working tree."""

from __future__ import annotations

import datetime as dt
import os
import sqlite3
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from app.git_service import BadRequestError, GitService, resolve_safe_path, sha256_text
from app.watcher import RepoWatcher


class CommentConflict(Exception):
    """The document or comment changed while the author was composing."""


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


def _text(value: object, *, optional: bool = False) -> str:
    if not isinstance(value, str) or len(value) > 16000 or (not optional and not value.strip()):
        raise BadRequestError("批注不能为空，且不能超过 16000 字符")
    return value.strip()


class CommentStore:
    def __init__(self, git: GitService, watcher: RepoWatcher):
        self.git = git
        self.watcher = watcher
        state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
        directory = Path(os.environ.get("GITITOR_STATE_DIR") or state / "gititor")
        self.db = directory / (sha256_text(str(git.root_dir)) + ".sqlite3")

    @contextmanager
    def _connect(self):
        self.db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("""CREATE TABLE IF NOT EXISTS comments (
                id TEXT PRIMARY KEY, path TEXT NOT NULL, ref TEXT NOT NULL,
                line INTEGER NOT NULL, sha256 TEXT NOT NULL, quote TEXT NOT NULL,
                selectedText TEXT NOT NULL DEFAULT '',
                previousLine TEXT, nextLine TEXT, text TEXT NOT NULL, reply TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open', version INTEGER NOT NULL DEFAULT 1,
                createdAt TEXT NOT NULL, updatedAt TEXT NOT NULL
            )""")
            # Preserve the original Markdown line for relocation. The visible
            # selection may span paragraphs or omit Markdown formatting.
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                db.execute("BEGIN IMMEDIATE")
                if not any(col["name"] == "selectedText" for col in db.execute("PRAGMA table_info(comments)")):
                    db.execute("ALTER TABLE comments ADD COLUMN selectedText TEXT NOT NULL DEFAULT ''")
                db.execute("PRAGMA user_version = 1")
                db.commit()
            db.execute("CREATE INDEX IF NOT EXISTS comments_by_path ON comments(path)")
            yield db

    def _path(self, path: str) -> str:
        _, path = resolve_safe_path(self.git.root_dir, path)
        if not path.lower().endswith(".md"):
            raise BadRequestError("批注仅支持 Markdown 文件")
        return path

    def list(self, path: str = "", status: str = "") -> list[dict]:
        if path:
            path = self._path(path)
        if status not in ("", "open", "done"):
            raise BadRequestError("status 必须为 open 或 done")
        if not self.db.exists():
            return []
        filters = {key: value for key, value in (("path", path), ("status", status)) if value}
        where = " AND ".join(f"{key}=?" for key in filters) or "1"
        with self._connect() as db:
            rows = db.execute(f"SELECT * FROM comments WHERE {where} ORDER BY createdAt, id", tuple(filters.values()))
            return [dict(row) for row in rows]

    def get(self, cid: str) -> dict | None:
        if not self.db.exists():
            return None
        with self._connect() as db:
            row = db.execute("SELECT * FROM comments WHERE id=?", (cid,)).fetchone()
            return dict(row) if row else None

    def create(self, body: dict) -> dict:
        path = self._path(body.get("path"))
        text = _text(body.get("text"))
        selection = body.get("selectedText", "")
        if not isinstance(selection, str) or len(selection) > 16000:
            raise BadRequestError("选中文字必须为字符串，且不能超过 16000 字符")
        ref = body.get("ref", "WORKING")
        data = self.git.read_file_at_ref(path, ref, self.watcher.get_prev_disk(path))
        if "sha256" in body and body["sha256"] != data["sha256"]:
            raise CommentConflict("该版本已更新，请刷新后重新确认行号")
        lines = data["content"].splitlines()
        line = body.get("line")
        if type(line) is not int or not 1 <= line <= len(lines):
            raise BadRequestError("行号超出文件范围")
        if not lines[line - 1].strip():
            raise BadRequestError("请对非空行添加批注")
        cid, now = uuid.uuid4().hex, _now()
        with self._connect() as db:
            db.execute("""INSERT INTO comments
                (id,path,ref,line,sha256,quote,previousLine,nextLine,selectedText,text,createdAt,updatedAt)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", (
                cid, path, data["ref"], line, data["sha256"], lines[line - 1],
                lines[line - 2] if line > 1 else None, lines[line] if line < len(lines) else None,
                selection, text, now, now,
            ))
            return dict(db.execute("SELECT * FROM comments WHERE id=?", (cid,)).fetchone())

    def update(self, cid: str, body: dict) -> dict | None:
        changes = {}
        if "text" in body:
            changes["text"] = _text(body["text"])
        if "reply" in body:
            changes["reply"] = _text(body["reply"], optional=True)
        if "status" in body:
            if body["status"] not in ("open", "done"):
                raise BadRequestError("status 必须为 open 或 done")
            changes["status"] = body["status"]
        if not changes or body.keys() - {"text", "reply", "status", "version"}:
            raise BadRequestError("可更新 text、reply 或 status")
        if "version" in body and type(body["version"]) is not int:
            raise BadRequestError("version 必须为整数")
        if not self.db.exists():
            return None
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM comments WHERE id=?", (cid,)).fetchone()
            if not row:
                return None
            if "version" in body and row["version"] != body["version"]:
                raise CommentConflict("批注已更新，请重新读取后再修改")
            changes["updatedAt"] = _now()
            changes["version"] = row["version"] + 1
            fields = ", ".join(f"{key}=?" for key in changes)
            db.execute(f"UPDATE comments SET {fields} WHERE id=?", (*changes.values(), cid))
            return {**dict(row), **changes}
