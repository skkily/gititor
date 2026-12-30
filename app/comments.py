"""Local review notes, kept outside the Markdown working tree."""

from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import uuid
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from app.git_service import BadRequestError, GitService, resolve_safe_path, sha256_text
from app.watcher import RepoWatcher

SPECIAL_COMMENT_REFS = {"WORKING", "PREV_DISK", "EMPTY"}
MIGRATION_COLUMNS = (
    ("selectedText", "TEXT NOT NULL DEFAULT ''"),
    ("endLine", "INTEGER NOT NULL DEFAULT 0"),
    ("commitSha", "TEXT NOT NULL DEFAULT ''"),
    ("resolvedSha256", "TEXT NOT NULL DEFAULT ''"),
    ("resolvedCommit", "TEXT NOT NULL DEFAULT ''"),
    ("messagesJson", "TEXT NOT NULL DEFAULT '[]'"),
)


class CommentConflict(Exception):
    """The document or comment changed while the author was composing."""


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


def _text(value: object, *, optional: bool = False) -> str:
    if not isinstance(value, str) or len(value) > 16000 or (not optional and not value.strip()):
        raise BadRequestError("批注不能为空，且不能超过 16000 字符")
    return value.strip()


def _author(value: object, *, default: str = "user") -> str:
    if value is None:
        return default
    if value not in ("user", "ai"):
        raise BadRequestError("author 必须为 user 或 ai")
    return str(value)


def _optional_ref_token(value: object, field: str) -> str:
    if not isinstance(value, str) or len(value) > 128:
        raise BadRequestError(f"{field} 必须为字符串，且不能超过 128 字符")
    return value.strip()


def _parse_messages(row: dict[str, Any]) -> list[dict[str, Any]]:
    raw = row.get("messagesJson")
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list) and parsed:
                return parsed
        except json.JSONDecodeError:
            pass
    # Synthesize thread for legacy rows created before messagesJson existed.
    messages: list[dict[str, Any]] = []
    created_at = row.get("createdAt") or ""
    updated_at = row.get("updatedAt") or created_at
    sha = row.get("sha256") or ""
    if row.get("text"):
        messages.append(
            {
                "id": "legacy-user",
                "author": "user",
                "text": row["text"],
                "createdAt": created_at,
                "sha256": sha,
            }
        )
    if row.get("reply"):
        messages.append(
            {
                "id": "legacy-ai",
                "author": "ai",
                "text": row["reply"],
                "createdAt": updated_at,
                "sha256": sha,
            }
        )
    return messages


def _relocate_in_lines(
    lines: list[str],
    quote: str,
    prev_line: str | None,
    next_line: str | None,
) -> int | None:
    if not quote or not quote.strip():
        return None
    hits = [i for i, ln in enumerate(lines, 1) if ln == quote]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        return None
    matches = [
        n
        for n in hits
        if (lines[n - 2] if n > 1 else None) == prev_line
        and (lines[n] if n < len(lines) else None) == next_line
    ]
    return matches[0] if len(matches) == 1 else None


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
                line INTEGER NOT NULL, endLine INTEGER NOT NULL DEFAULT 0,
                sha256 TEXT NOT NULL, quote TEXT NOT NULL,
                selectedText TEXT NOT NULL DEFAULT '',
                previousLine TEXT, nextLine TEXT,
                commitSha TEXT NOT NULL DEFAULT '',
                text TEXT NOT NULL, reply TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open', version INTEGER NOT NULL DEFAULT 1,
                resolvedSha256 TEXT NOT NULL DEFAULT '',
                resolvedCommit TEXT NOT NULL DEFAULT '',
                messagesJson TEXT NOT NULL DEFAULT '[]',
                createdAt TEXT NOT NULL, updatedAt TEXT NOT NULL
            )""")
            # Idempotent upgrade for databases created by earlier versions.
            if db.execute("PRAGMA user_version").fetchone()[0] < 2:
                db.execute("BEGIN IMMEDIATE")
                existing = {col["name"] for col in db.execute("PRAGMA table_info(comments)")}
                for col_name, col_def in MIGRATION_COLUMNS:
                    if col_name not in existing:
                        db.execute(f"ALTER TABLE comments ADD COLUMN {col_name} {col_def}")
                db.execute("PRAGMA user_version = 2")
                db.commit()
            db.execute("CREATE INDEX IF NOT EXISTS comments_by_path ON comments(path)")
            yield db

    def _path(self, path: str) -> str:
        _, path = resolve_safe_path(self.git.root_dir, path)
        if not path.lower().endswith(".md"):
            raise BadRequestError("批注仅支持 Markdown 文件")
        return path

    def _working_info(
        self,
        rel_path: str,
        cache: dict[str, tuple[dict[str, Any], list[str]]] | None = None,
    ) -> tuple[dict[str, Any], list[str]]:
        if cache is not None and rel_path in cache:
            return cache[rel_path]
        try:
            data = self.git.read_working_file(rel_path)
        except BadRequestError:
            data = {"exists": False, "content": "", "sha256": ""}
        lines = data["content"].splitlines() if data.get("exists") else []
        entry = (data, lines)
        if cache is not None:
            cache[rel_path] = entry
        return entry

    def _enrich(
        self,
        row: dict[str, Any],
        working_cache: dict[str, tuple[dict[str, Any], list[str]]] | None = None,
    ) -> dict[str, Any]:
        messages = _parse_messages(row)
        row.pop("messagesJson", None)

        line = row.get("line")
        raw_end = row.get("endLine")
        end_line = raw_end if isinstance(raw_end, int) and raw_end > 0 else line
        row["endLine"] = end_line
        row["selectedText"] = row.get("selectedText") or ""
        row["commitSha"] = row.get("commitSha") or ""
        row["resolvedSha256"] = row.get("resolvedSha256") or ""
        row["resolvedCommit"] = row.get("resolvedCommit") or ""
        row["messages"] = messages

        work, work_lines = self._working_info(row["path"], working_cache)
        file_exists = bool(work.get("exists"))
        working_sha = work.get("sha256", "") if file_exists else ""
        ref = row.get("ref") or ""
        target_side = "working" if ref == "WORKING" else "historical"

        if not file_exists:
            anchor_status = "file_missing"
            current_line: int | None = None
            current_end_line: int | None = None
        elif row.get("sha256") and working_sha == row["sha256"] and isinstance(line, int):
            anchor_status = "exact"
            current_line = line
            current_end_line = end_line
        else:
            hit = _relocate_in_lines(
                work_lines,
                row.get("quote") or "",
                row.get("previousLine"),
                row.get("nextLine"),
            )
            if hit is not None:
                anchor_status = "relocated"
                current_line = hit
                span = max(0, (end_line or hit) - (line or hit)) if isinstance(line, int) else 0
                current_end_line = min(len(work_lines), hit + span)
            else:
                anchor_status = "changed"
                current_line = None
                current_end_line = None

        if row.get("status") == "done":
            awaiting = "none"
        elif messages and messages[-1].get("author") == "ai":
            awaiting = "user"
        else:
            awaiting = "ai"

        row["fileExists"] = file_exists
        row["workingSha256"] = working_sha
        row["targetSide"] = target_side
        row["anchorStatus"] = anchor_status
        row["currentLine"] = current_line
        row["currentEndLine"] = current_end_line
        row["awaiting"] = awaiting
        return row

    def list(
        self,
        path: str = "",
        status: str = "",
        *,
        existing_only: bool = False,
        awaiting: str = "",
    ) -> list[dict[str, Any]]:
        if path:
            path = self._path(path)
        if status not in ("", "open", "done"):
            raise BadRequestError("status 必须为 open 或 done")
        if awaiting not in ("", "ai", "user", "none"):
            raise BadRequestError("awaiting 必须为 ai、user 或 none")
        if not self.db.exists():
            return []
        filters = {key: value for key, value in (("path", path), ("status", status)) if value}
        where = " AND ".join(f"{key}=?" for key in filters) or "1"
        with self._connect() as db:
            rows = db.execute(
                f"SELECT * FROM comments WHERE {where} ORDER BY createdAt, id",
                tuple(filters.values()),
            ).fetchall()
        working_cache: dict[str, tuple[dict[str, Any], list[str]]] = {}
        items = [self._enrich(dict(row), working_cache) for row in rows]
        if existing_only:
            items = [item for item in items if item["fileExists"]]
        if awaiting:
            items = [item for item in items if item["awaiting"] == awaiting]
        return items

    def get(self, cid: str) -> dict[str, Any] | None:
        if not self.db.exists():
            return None
        with self._connect() as db:
            row = db.execute("SELECT * FROM comments WHERE id=?", (cid,)).fetchone()
        return self._enrich(dict(row)) if row else None

    def create(self, body: dict[str, Any]) -> dict[str, Any]:
        path = self._path(body.get("path"))
        text = _text(body.get("text"))
        author = _author(body.get("author"), default="user")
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
        raw_end = body.get("endLine")
        if raw_end is None:
            end_line = line
        elif type(raw_end) is not int or not line <= raw_end <= len(lines):
            raise BadRequestError("endLine 必须为大于等于 line 且不超过文件行数的整数")
        else:
            end_line = raw_end

        if data["ref"] not in SPECIAL_COMMENT_REFS:
            commit_sha = self.git.resolve_commit_sha(data["ref"])
            stored_ref = commit_sha or data["ref"]
        else:
            stored_ref = data["ref"]
            commit_sha = self.git.get_head_sha()

        cid, now = uuid.uuid4().hex, _now()
        messages = [
            {
                "id": uuid.uuid4().hex[:12],
                "author": author,
                "text": text,
                "createdAt": now,
                "sha256": data["sha256"],
            }
        ]
        with self._connect() as db:
            db.execute(
                """INSERT INTO comments
                (id,path,ref,line,endLine,sha256,quote,previousLine,nextLine,
                 selectedText,commitSha,text,messagesJson,createdAt,updatedAt)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    cid,
                    path,
                    stored_ref,
                    line,
                    end_line,
                    data["sha256"],
                    lines[line - 1],
                    lines[line - 2] if line > 1 else None,
                    lines[line] if line < len(lines) else None,
                    selection,
                    commit_sha,
                    text,
                    json.dumps(messages, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            row = dict(db.execute("SELECT * FROM comments WHERE id=?", (cid,)).fetchone())
        return self._enrich(row)

    def update(self, cid: str, body: dict[str, Any]) -> dict[str, Any] | None:
        changes: dict[str, Any] = {}
        if "text" in body:
            changes["text"] = _text(body["text"])
        if "reply" in body:
            changes["reply"] = _text(body["reply"], optional=True)
        if "status" in body:
            if body["status"] not in ("open", "done"):
                raise BadRequestError("status 必须为 open 或 done")
            changes["status"] = body["status"]
        allowed = {"text", "reply", "status", "version", "resolvedSha256", "resolvedCommit"}
        if not changes or body.keys() - allowed:
            raise BadRequestError("可更新 text、reply 或 status")
        if "version" in body and type(body["version"]) is not int:
            raise BadRequestError("version 必须为整数")
        if "resolvedSha256" in body:
            req_resolved_sha = _optional_ref_token(body["resolvedSha256"], "resolvedSha256")
        else:
            req_resolved_sha = None
        if "resolvedCommit" in body:
            req_resolved_commit = _optional_ref_token(body["resolvedCommit"], "resolvedCommit")
        else:
            req_resolved_commit = None

        if not self.db.exists():
            return None
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM comments WHERE id=?", (cid,)).fetchone()
            if not row:
                return None
            row_dict = dict(row)
            if "version" in body and row_dict["version"] != body["version"]:
                raise CommentConflict("批注已更新，请重新读取后再修改")

            now = _now()
            work, _ = self._working_info(row_dict["path"])
            working_sha = work.get("sha256", "") if work.get("exists") else ""

            messages = _parse_messages(row_dict)
            messages_changed = False
            if "text" in changes:
                first_user = next((m for m in messages if m.get("author") == "user"), None)
                if first_user is not None:
                    if first_user.get("text") != changes["text"]:
                        first_user["text"] = changes["text"]
                        messages_changed = True
                else:
                    messages.insert(
                        0,
                        {
                            "id": uuid.uuid4().hex[:12],
                            "author": "user",
                            "text": changes["text"],
                            "createdAt": row_dict.get("createdAt") or now,
                            "sha256": row_dict.get("sha256") or "",
                        },
                    )
                    messages_changed = True

            if "reply" in changes and changes["reply"]:
                last_ai = next((m for m in reversed(messages) if m.get("author") == "ai"), None)
                if last_ai is None or last_ai.get("text") != changes["reply"]:
                    messages.append(
                        {
                            "id": uuid.uuid4().hex[:12],
                            "author": "ai",
                            "text": changes["reply"],
                            "createdAt": now,
                            "sha256": working_sha,
                        }
                    )
                    messages_changed = True

            if messages_changed:
                changes["messagesJson"] = json.dumps(messages, ensure_ascii=False)

            if changes.get("status") == "done":
                changes["resolvedSha256"] = req_resolved_sha if req_resolved_sha is not None else working_sha
                changes["resolvedCommit"] = (
                    req_resolved_commit if req_resolved_commit is not None else self.git.get_head_sha()
                )
            elif changes.get("status") == "open":
                changes["resolvedSha256"] = ""
                changes["resolvedCommit"] = ""

            changes["updatedAt"] = now
            changes["version"] = row_dict["version"] + 1
            fields = ", ".join(f"{key}=?" for key in changes)
            db.execute(f"UPDATE comments SET {fields} WHERE id=?", (*changes.values(), cid))
            updated = {**row_dict, **changes}
        return self._enrich(updated)

    def add_message(self, cid: str, body: dict[str, Any]) -> dict[str, Any] | None:
        if body.keys() - {"text", "author", "status", "version"}:
            raise BadRequestError("可传入 text、author、status 或 version")
        text = _text(body.get("text"))
        author = _author(body.get("author"), default="user")
        status: str | None = None
        if "status" in body:
            if body["status"] not in ("open", "done"):
                raise BadRequestError("status 必须为 open 或 done")
            status = body["status"]
        if "version" in body and type(body["version"]) is not int:
            raise BadRequestError("version 必须为整数")
        if not self.db.exists():
            return None

        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM comments WHERE id=?", (cid,)).fetchone()
            if not row:
                return None
            row_dict = dict(row)
            if "version" in body and row_dict["version"] != body["version"]:
                raise CommentConflict("批注已更新，请重新读取后再修改")

            now = _now()
            work, _ = self._working_info(row_dict["path"])
            working_sha = work.get("sha256", "") if work.get("exists") else ""

            messages = _parse_messages(row_dict)
            messages.append(
                {
                    "id": uuid.uuid4().hex[:12],
                    "author": author,
                    "text": text,
                    "createdAt": now,
                    "sha256": working_sha,
                }
            )
            changes: dict[str, Any] = {
                "messagesJson": json.dumps(messages, ensure_ascii=False),
                "updatedAt": now,
                "version": row_dict["version"] + 1,
            }
            if author == "ai":
                changes["reply"] = text
            if status is not None:
                changes["status"] = status
                if status == "done":
                    changes["resolvedSha256"] = working_sha
                    changes["resolvedCommit"] = self.git.get_head_sha()
                else:
                    changes["resolvedSha256"] = ""
                    changes["resolvedCommit"] = ""

            fields = ", ".join(f"{key}=?" for key in changes)
            db.execute(f"UPDATE comments SET {fields} WHERE id=?", (*changes.values(), cid))
            updated = {**row_dict, **changes}
        return self._enrich(updated)

    def delete(self, cid: str) -> dict[str, Any] | None:
        if not self.db.exists():
            return None
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT path FROM comments WHERE id=?", (cid,)).fetchone()
            if not row:
                return None
            db.execute("DELETE FROM comments WHERE id=?", (cid,))
            return {"deleted": True, "id": cid, "path": row["path"]}

    def clear_done(self, path: str = "") -> dict[str, Any]:
        norm_path = self._path(path) if path else ""
        if not self.db.exists():
            return {"deletedCount": 0, "paths": []}
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if norm_path:
                rows = db.execute(
                    "SELECT DISTINCT path FROM comments WHERE status='done' AND path=?",
                    (norm_path,),
                ).fetchall()
                cur = db.execute(
                    "DELETE FROM comments WHERE status='done' AND path=?",
                    (norm_path,),
                )
            else:
                rows = db.execute("SELECT DISTINCT path FROM comments WHERE status='done'").fetchall()
                cur = db.execute("DELETE FROM comments WHERE status='done'")
            return {"deletedCount": cur.rowcount, "paths": [r["path"] for r in rows]}
