"""Git repository and safe filesystem operations for Markdown notes."""

from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import os
import posixpath
import re
import subprocess
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any

SAFE_REF_RE = re.compile(r"^[A-Za-z0-9._/~^@+-]+$")
SPECIAL_REFS = frozenset({"WORKING", "PREV_DISK", "EMPTY"})
SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", ".venv", "venv"})
COMMIT_MARKER = "__COMMIT__\x1f"
IMAGE_ASSET_EXTS = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".ico", ".avif"})
_FENCE_STRIP_RE = re.compile(r"(?ms)^[ \t]{0,3}(`{3,}|~{3,})[^\r\n]*\r?\n.*?^[ \t]{0,3}\1[ \t]*$")
_MD_IMAGE_RE = re.compile(
    r"!\[[^\]]*\]\(\s*(?:<([^>\r\n]+)>|([^\s)\r\n]+))(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*\)"
)
_HTML_IMG_RE = re.compile(
    r"<img\b[^>]*?\bsrc\s*=\s*(?:\"([^\"]+)\"|'([^']+)'|([^\s\"'=<>`]+))",
    re.IGNORECASE,
)
_EXTERNAL_URL_RE = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//|#)", re.IGNORECASE)


def _normalize_asset_ref(raw_src: str, doc_path: str) -> str | None:
    cleaned = raw_src.strip()
    if not cleaned or _EXTERNAL_URL_RE.match(cleaned):
        return None
    path_part = cleaned.split("#", 1)[0].split("?", 1)[0]
    if not path_part:
        return None
    decoded = urllib.parse.unquote(path_part).replace("\\", "/")
    if decoded.startswith("/"):
        stack: list[str] = []
    else:
        stack = [p for p in doc_path.replace("\\", "/").split("/") if p][:-1]
    for seg in decoded.split("/"):
        if not seg or seg == ".":
            continue
        if seg == "..":
            if not stack:
                return None
            stack.pop()
        else:
            stack.append(seg)
    resolved = "/".join(stack)
    if not resolved or Path(resolved).suffix.lower() not in IMAGE_ASSET_EXTS:
        return None
    return resolved


def extract_referenced_assets(doc_path: str, content: str) -> set[str]:
    """Return repo-relative local image/SVG paths referenced by a Markdown document."""
    if not doc_path or not content:
        return set()
    stripped = _FENCE_STRIP_RE.sub("", content)
    assets: set[str] = set()
    for m in _MD_IMAGE_RE.finditer(stripped):
        raw = m.group(1) or m.group(2) or ""
        norm = _normalize_asset_ref(raw, doc_path)
        if norm:
            assets.add(norm)
    for m in _HTML_IMG_RE.finditer(stripped):
        raw = m.group(1) or m.group(2) or m.group(3) or ""
        norm = _normalize_asset_ref(raw, doc_path)
        if norm:
            assets.add(norm)
    return assets


def _parse_status_line(line: str) -> tuple[str, str, str] | None:
    if len(line) < 4:
        return None
    code = line[:2]
    raw_path = line[3:]
    old_path = ""
    if " -> " in raw_path and ("R" in code or "C" in code):
        old_raw, raw_path = raw_path.split(" -> ", 1)
        old_path = old_raw.strip('"').replace("\\", "/")
    # Strip surrounding quotes if git ever emits them despite quotepath=false.
    if raw_path.startswith('"') and raw_path.endswith('"'):
        raw_path = raw_path[1:-1]
    norm_path = raw_path.replace("\\", "/")
    if code == "??":
        status = "??"
    elif "U" in code:
        status = "U"
    elif "D" in code:
        status = "D"
    elif "A" in code:
        status = "A"
    elif "R" in code:
        status = "R"
    elif "M" in code:
        status = "M"
    else:
        status = code.strip() or "M"
    return norm_path, status, old_path


class BadRequestError(Exception):
    """Raised when client input (path, ref, payload) is invalid."""


class ConflictError(Exception):
    """Raised when saving a file whose disk content changed since load."""

    def __init__(self, message: str, latest_content: str, latest_sha256: str, mtime: float):
        super().__init__(message)
        self.latest_content = latest_content
        self.latest_sha256 = latest_sha256
        self.mtime = mtime


class GitError(Exception):
    """Raised when a Git command fails in a user-actionable way."""


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def count_line_diff(old_text: str, new_text: str) -> tuple[int, int]:
    """Return (added_lines, removed_lines) between two strings."""
    if old_text == new_text:
        return 0, 0
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    added = 0
    removed = 0
    for line in difflib.unified_diff(old_lines, new_lines, n=0):
        if line.startswith("+++") or line.startswith("---") or line.startswith("@@"):
            continue
        if line.startswith("+"):
            added += 1
        elif line.startswith("-"):
            removed += 1
    return added, removed


def resolve_safe_path(root: Path, rel_path: str) -> tuple[Path, str]:
    """Validate and resolve a POSIX relative path strictly inside root."""
    if not isinstance(rel_path, str):
        raise BadRequestError("文件路径必须是字符串")
    raw = rel_path.strip().replace("\\", "/")
    if not raw or "\x00" in raw:
        raise BadRequestError("文件路径不能为空或包含非法字符")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise BadRequestError("不允许使用绝对路径")

    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if not parts:
        raise BadRequestError("文件路径无效")
    for part in parts:
        if part == "..":
            raise BadRequestError("不允许路径穿越 (..)")
        if part == ".git":
            raise BadRequestError("不允许访问 .git 目录")

    norm_rel = posixpath.normpath("/".join(parts))
    if norm_rel in (".", "..") or norm_rel.startswith("../"):
        raise BadRequestError("文件路径超出工作目录范围")

    root_resolved = root.resolve()
    target = (root_resolved / norm_rel).resolve()
    try:
        target.relative_to(root_resolved)
    except ValueError as exc:
        raise BadRequestError("文件路径超出工作目录范围") from exc

    return target, norm_rel


def validate_git_ref(ref: str) -> str:
    """Validate a git revision string (or special virtual ref)."""
    if not isinstance(ref, str):
        raise BadRequestError("版本引用必须是字符串")
    cleaned = ref.strip()
    if not cleaned:
        raise BadRequestError("版本引用不能为空")
    if cleaned in SPECIAL_REFS:
        return cleaned
    if cleaned.startswith("-") or ".." in cleaned or not SAFE_REF_RE.match(cleaned):
        raise BadRequestError(f"非法的 Git 版本引用: {cleaned}")
    return cleaned


def _iso_from_mtime(mtime: float) -> str:
    return dt.datetime.fromtimestamp(mtime, tz=dt.timezone.utc).astimezone().isoformat(timespec="seconds")


class GitService:
    """Encapsulates safe Markdown file I/O and Git inspection/commit commands."""

    def __init__(self, root_dir: Path | str):
        self.root_dir = Path(root_dir).resolve()
        if not self.root_dir.exists():
            raise FileNotFoundError(f"工作目录不存在: {self.root_dir}")

    def _run_git_bytes(self, args: list[str]) -> subprocess.CompletedProcess[bytes]:
        cmd = ["git", "-c", "core.quotepath=false", *args]
        return subprocess.run(
            cmd,
            cwd=str(self.root_dir),
            shell=False,
            capture_output=True,
            text=False,
        )

    def _run_git(self, args: list[str], check: bool = False) -> subprocess.CompletedProcess[str]:
        cmd = ["git", "-c", "core.quotepath=false", *args]
        proc = subprocess.run(
            cmd,
            cwd=str(self.root_dir),
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if check and proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip() or f"git {' '.join(args)} failed"
            raise GitError(err)
        return proc

    def is_git_repo(self) -> bool:
        proc = self._run_git(["rev-parse", "--is-inside-work-tree"])
        return proc.returncode == 0 and proc.stdout.strip() == "true"

    def has_head(self) -> bool:
        if not self.is_git_repo():
            return False
        proc = self._run_git(["rev-parse", "--verify", "HEAD"])
        return proc.returncode == 0

    def resolve_commit_sha(self, ref: str) -> str:
        """Resolve a Git ref to its immutable 40-char commit SHA, or empty string."""
        if not ref or ref in SPECIAL_REFS or not self.is_git_repo():
            return ""
        try:
            valid_ref = validate_git_ref(ref)
        except BadRequestError:
            return ""
        proc = self._run_git(["rev-parse", "--verify", f"{valid_ref}^{{commit}}"])
        return proc.stdout.strip() if proc.returncode == 0 else ""

    def get_head_sha(self) -> str:
        return self.resolve_commit_sha("HEAD") if self.has_head() else ""

    def get_repo_info(self) -> dict[str, Any]:
        is_repo = self.is_git_repo()
        if not is_repo:
            return {
                "root": str(self.root_dir),
                "isGitRepo": False,
                "hasHead": False,
                "branch": "",
                "headSha": "",
                "headShortSha": "",
                "dirtyCount": 0,
            }

        has_h = self.has_head()
        branch_proc = self._run_git(["branch", "--show-current"])
        branch = branch_proc.stdout.strip() if branch_proc.returncode == 0 else ""
        if not branch:
            sym = self._run_git(["symbolic-ref", "--short", "HEAD"])
            branch = sym.stdout.strip() if sym.returncode == 0 else ("(HEAD detached)" if has_h else "(unborn)")

        head_sha = ""
        head_short = ""
        if has_h:
            head_sha = self._run_git(["rev-parse", "HEAD"]).stdout.strip()
            head_short = self._run_git(["rev-parse", "--short", "HEAD"]).stdout.strip()

        status_map = self.get_status_map()
        return {
            "root": str(self.root_dir),
            "isGitRepo": True,
            "hasHead": has_h,
            "branch": branch,
            "headSha": head_sha,
            "headShortSha": head_short,
            "dirtyCount": len(status_map),
        }

    def get_status_map(self) -> dict[str, str]:
        if not self.is_git_repo():
            return {}
        proc = self._run_git(["status", "--porcelain=v1", "-uall"])
        if proc.returncode != 0:
            return {}

        statuses: dict[str, str] = {}
        for line in proc.stdout.splitlines():
            parsed = _parse_status_line(line)
            if parsed is not None:
                norm_path, status, _ = parsed
                statuses[norm_path] = status
        return statuses

    def get_working_status(self, current_path: str = "") -> dict[str, Any]:
        """Return all uncommitted repo files (including non-Markdown) with asset links."""
        if not self.is_git_repo():
            return {"isGitRepo": False, "currentPath": "", "items": []}

        norm_current = ""
        linked_assets: set[str] = set()
        if current_path:
            try:
                target, norm_current = resolve_safe_path(self.root_dir, current_path)
                if norm_current.lower().endswith(".md") and target.exists() and target.is_file():
                    linked_assets = extract_referenced_assets(
                        norm_current, target.read_text(encoding="utf-8", errors="replace")
                    )
            except BadRequestError:
                norm_current = ""

        proc = self._run_git(["status", "--porcelain=v1", "-uall"])
        if proc.returncode != 0:
            return {"isGitRepo": True, "currentPath": norm_current, "items": []}

        items: list[dict[str, Any]] = []
        for line in proc.stdout.splitlines():
            parsed = _parse_status_line(line)
            if parsed is None:
                continue
            norm_path, status, old_path = parsed
            ext = Path(norm_path).suffix.lower()
            items.append(
                {
                    "path": norm_path,
                    "oldPath": old_path,
                    "status": status,
                    "isMarkdown": ext == ".md",
                    "isAsset": ext in IMAGE_ASSET_EXTS,
                    "isCurrent": bool(norm_current and norm_path == norm_current),
                    "linkedToCurrent": bool(norm_path in linked_assets),
                }
            )

        items.sort(
            key=lambda x: (
                not x["isCurrent"],
                not x["linkedToCurrent"],
                not x["isMarkdown"],
                x["path"].lower(),
            )
        )
        return {"isGitRepo": True, "currentPath": norm_current, "items": items}

    def iter_markdown_paths(self) -> list[str]:
        """Return sorted POSIX relative paths of all non-hidden .md files."""
        results: list[str] = []
        root_str = str(self.root_dir)
        for dirpath, dirnames, filenames in os.walk(root_str):
            dirnames[:] = sorted(
                d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")
            )
            rel_dir = Path(dirpath).relative_to(self.root_dir)
            for fname in sorted(filenames):
                if fname.startswith("."):
                    continue
                if fname.lower().endswith(".md"):
                    rel_path = (rel_dir / fname).as_posix() if str(rel_dir) != "." else fname
                    results.append(rel_path)
        return results

    def list_markdown_tree(self) -> list[dict[str, Any]]:
        status_map = self.get_status_map()

        def build_dir(current: Path) -> list[dict[str, Any]]:
            dirs: list[dict[str, Any]] = []
            files: list[dict[str, Any]] = []
            try:
                entries = sorted(current.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                return []

            for entry in entries:
                name = entry.name
                if name.startswith(".") or name in SKIP_DIRS:
                    continue
                if entry.is_dir():
                    # Match the watcher's os.walk, which doesn't follow directory links.
                    if entry.is_symlink():
                        continue
                    children = build_dir(entry)
                    if children:
                        rel_path = entry.relative_to(self.root_dir).as_posix()
                        dir_mtime = max((c.get("mtime", 0.0) for c in children), default=0.0)
                        dirs.append(
                            {
                                "name": name,
                                "path": rel_path,
                                "type": "dir",
                                "mtime": dir_mtime,
                                "children": children,
                            }
                        )
                elif entry.is_file() and name.lower().endswith(".md"):
                    rel_path = entry.relative_to(self.root_dir).as_posix()
                    try:
                        st = entry.stat()
                        mtime = st.st_mtime
                        size = st.st_size
                    except OSError:
                        mtime = 0.0
                        size = 0
                    files.append(
                        {
                            "name": name,
                            "path": rel_path,
                            "type": "file",
                            "gitStatus": status_map.get(rel_path, ""),
                            "mtime": mtime,
                            "size": size,
                        }
                    )
            return dirs + files

        return build_dir(self.root_dir)

    def read_working_file(self, rel_path: str) -> dict[str, Any]:
        target, norm_rel = resolve_safe_path(self.root_dir, rel_path)
        if not target.exists() or not target.is_file():
            return {
                "path": norm_rel,
                "exists": False,
                "content": "",
                "sha256": sha256_text(""),
                "mtime": 0.0,
            }
        content = target.read_text(encoding="utf-8", errors="replace")
        st = target.stat()
        return {
            "path": norm_rel,
            "exists": True,
            "content": content,
            "sha256": sha256_text(content),
            "mtime": st.st_mtime,
        }

    def write_working_file(
        self,
        rel_path: str,
        content: str,
        base_sha256: str | None = None,
        force: bool = False,
        preserve_formatting: bool = False,
        editor_baseline: str | None = None,
    ) -> dict[str, Any]:
        target, norm_rel = resolve_safe_path(self.root_dir, rel_path)
        if not isinstance(content, str):
            raise BadRequestError("文件内容必须是字符串")

        cur_content: str | None = None
        cur_sha: str | None = None
        if target.exists() and target.is_file() and (preserve_formatting or (base_sha256 and not force)):
            cur_content = target.read_text(encoding="utf-8", errors="replace")
            cur_sha = sha256_text(cur_content)

        if cur_content is not None and base_sha256 and not force:
            if cur_sha != base_sha256:
                st = target.stat()
                raise ConflictError(
                    "文件在外部已被修改，请先查看差异或选择强制覆盖",
                    latest_content=cur_content,
                    latest_sha256=cur_sha,
                    mtime=st.st_mtime,
                )

        if preserve_formatting and cur_content is not None:
            from app.md_diff import preserve_untouched_formatting

            # Guard against applying a stale baseline during a forced overwrite of external edits.
            effective_baseline = (
                editor_baseline
                if (isinstance(editor_baseline, str) and (not base_sha256 or cur_sha == base_sha256))
                else None
            )
            content = preserve_untouched_formatting(cur_content, content, editor_baseline=effective_baseline)

        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".ai_editer_", suffix=".tmp", dir=str(target.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, target)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

        st = target.stat()
        return {
            "path": norm_rel,
            "sha256": sha256_text(content),
            "mtime": st.st_mtime,
            "content": content,
        }

    def create_new_file(self, rel_path: str, content: str = "") -> dict[str, Any]:
        target, norm_rel = resolve_safe_path(self.root_dir, rel_path)
        if not norm_rel.lower().endswith(".md"):
            norm_rel = f"{norm_rel}.md"
            target, norm_rel = resolve_safe_path(self.root_dir, norm_rel)
        if target.exists():
            raise BadRequestError(f"文件已存在: {norm_rel}")
        if not content:
            stem = Path(norm_rel).stem
            content = f"# {stem}\n\n"
        res = self.write_working_file(norm_rel, content, force=True)
        res["content"] = content
        return res

    def read_file_at_ref(
        self,
        rel_path: str,
        ref: str,
        prev_disk_content: str | None = None,
    ) -> dict[str, Any]:
        _, norm_rel = resolve_safe_path(self.root_dir, rel_path)
        valid_ref = validate_git_ref(ref)

        if valid_ref == "EMPTY":
            return {
                "path": norm_rel,
                "ref": "EMPTY",
                "exists": False,
                "content": "",
                "sha256": sha256_text(""),
                "mtime": 0.0,
            }

        if valid_ref == "WORKING":
            data = self.read_working_file(norm_rel)
            data["ref"] = "WORKING"
            return data

        if valid_ref == "PREV_DISK":
            if prev_disk_content is not None:
                return {
                    "path": norm_rel,
                    "ref": "PREV_DISK",
                    "exists": True,
                    "content": prev_disk_content,
                    "sha256": sha256_text(prev_disk_content),
                    "mtime": 0.0,
                }
            if self.has_head():
                fallback = self.read_file_at_ref(norm_rel, "HEAD")
                fallback["ref"] = "PREV_DISK"
                return fallback
            return {
                "path": norm_rel,
                "ref": "PREV_DISK",
                "exists": False,
                "content": "",
                "sha256": sha256_text(""),
                "mtime": 0.0,
            }

        if not self.is_git_repo():
            return {
                "path": norm_rel,
                "ref": valid_ref,
                "exists": False,
                "content": "",
                "sha256": sha256_text(""),
                "mtime": 0.0,
            }

        proc = self._run_git(["show", f"{valid_ref}:{norm_rel}"])
        if proc.returncode != 0:
            return {
                "path": norm_rel,
                "ref": valid_ref,
                "exists": False,
                "content": "",
                "sha256": sha256_text(""),
                "mtime": 0.0,
            }
        content = proc.stdout
        return {
            "path": norm_rel,
            "ref": valid_ref,
            "exists": True,
            "content": content,
            "sha256": sha256_text(content),
            "mtime": 0.0,
        }

    def read_asset_at_ref(
        self,
        rel_path: str,
        ref: str = "WORKING",
        *,
        max_bytes: int = 50 * 1024 * 1024,
    ) -> dict[str, Any]:
        """Read a binary image/SVG asset from WORKING or a Git revision."""
        target, norm_rel = resolve_safe_path(self.root_dir, rel_path)
        valid_ref = validate_git_ref(ref)

        if valid_ref == "EMPTY":
            return {"path": norm_rel, "ref": "EMPTY", "exists": False, "data": b""}

        if valid_ref in ("WORKING", "PREV_DISK"):
            if target.exists() and target.is_file():
                if target.stat().st_size > max_bytes:
                    raise BadRequestError("资源文件过大")
                return {
                    "path": norm_rel,
                    "ref": valid_ref,
                    "exists": True,
                    "data": target.read_bytes(),
                }
            if valid_ref == "PREV_DISK" and self.has_head():
                fallback = self.read_asset_at_ref(norm_rel, "HEAD", max_bytes=max_bytes)
                fallback["ref"] = "PREV_DISK"
                return fallback
            return {"path": norm_rel, "ref": valid_ref, "exists": False, "data": b""}

        if not self.is_git_repo():
            return {"path": norm_rel, "ref": valid_ref, "exists": False, "data": b""}

        proc = self._run_git_bytes(["show", f"{valid_ref}:{norm_rel}"])
        if proc.returncode != 0:
            return {"path": norm_rel, "ref": valid_ref, "exists": False, "data": b""}
        if len(proc.stdout) > max_bytes:
            raise BadRequestError("资源文件过大")
        return {"path": norm_rel, "ref": valid_ref, "exists": True, "data": proc.stdout}

    def get_file_log(
        self,
        rel_path: str,
        limit: int = 50,
        has_prev_disk: bool = False,
        prev_disk_content: str | None = None,
    ) -> list[dict[str, Any]]:
        _, norm_rel = resolve_safe_path(self.root_dir, rel_path)
        limit = max(1, min(int(limit), 200))
        entries: list[dict[str, Any]] = []

        if self.is_git_repo() and self.has_head():
            fmt = "__COMMIT__%x1f%H%x1f%h%x1f%an%x1f%aI%x1f%s"
            proc = self._run_git(
                ["log", "--follow", "-n", str(limit), "--numstat", f"--format={fmt}", "--", norm_rel]
            )
            if proc.returncode == 0 and proc.stdout.strip():
                current: dict[str, Any] | None = None
                for raw_line in proc.stdout.splitlines():
                    if raw_line.startswith(COMMIT_MARKER):
                        if current is not None:
                            entries.append(current)
                        parts = raw_line[len(COMMIT_MARKER) :].split("\x1f")
                        if len(parts) >= 5:
                            current = {
                                "ref": parts[0],
                                "shortRef": parts[1],
                                "author": parts[2],
                                "date": parts[3],
                                "message": parts[4],
                                "added": 0,
                                "removed": 0,
                                "isVirtual": False,
                            }
                        else:
                            current = None
                    elif current is not None and raw_line.strip():
                        cols = raw_line.split("\t")
                        if len(cols) >= 3:
                            if cols[0].isdigit():
                                current["added"] += int(cols[0])
                            if cols[1].isdigit():
                                current["removed"] += int(cols[1])
                if current is not None:
                    entries.append(current)

        working = self.read_working_file(norm_rel)
        head_data = self.read_file_at_ref(norm_rel, "HEAD") if self.has_head() else {"exists": False, "content": ""}

        working_dirty = False
        if working["exists"] and not head_data["exists"]:
            working_dirty = True
        elif working["exists"] and head_data["exists"] and working["content"] != head_data["content"]:
            working_dirty = True
        elif not working["exists"] and head_data["exists"]:
            working_dirty = True

        if working_dirty:
            added, removed = count_line_diff(head_data["content"], working["content"])
            message = "当前工作区（未提交改动）" if head_data["exists"] else "当前工作区（未跟踪新文件）"
            entries.insert(
                0,
                {
                    "ref": "WORKING",
                    "shortRef": "工作区",
                    "author": "Local",
                    "date": _iso_from_mtime(working["mtime"]) if working["mtime"] else "",
                    "message": message,
                    "added": added,
                    "removed": removed,
                    "isVirtual": True,
                    "isUntracked": not head_data["exists"],
                },
            )

        _ = (has_prev_disk, prev_disk_content)
        return entries

    def compute_unified_diff(
        self,
        rel_path: str,
        base_ref: str,
        target_ref: str,
        base_text: str,
        target_text: str,
    ) -> str:
        _, norm_rel = resolve_safe_path(self.root_dir, rel_path)
        if base_text == target_text:
            return ""

        base_lines = base_text.splitlines(keepends=True)
        target_lines = target_text.splitlines(keepends=True)
        # Ensure last line newline consistency doesn't confuse diff2html hunks.
        if base_lines and not base_lines[-1].endswith("\n"):
            base_lines[-1] += "\n"
        if target_lines and not target_lines[-1].endswith("\n"):
            target_lines[-1] += "\n"

        diff_lines = list(
            difflib.unified_diff(
                base_lines,
                target_lines,
                fromfile=f"a/{norm_rel}",
                tofile=f"b/{norm_rel}",
                n=3,
            )
        )
        if not diff_lines:
            return ""

        header = [
            f"diff --git a/{norm_rel} b/{norm_rel}\n",
            f"# base: {base_ref} -> target: {target_ref}\n",
        ]
        # diff2html expects standard git diff header without extra comment lines before ---.
        _ = header
        return f"diff --git a/{norm_rel} b/{norm_rel}\n" + "".join(diff_lines)

    def commit_changes(self, message: str, paths: list[str] | None = None) -> dict[str, Any]:
        if not self.is_git_repo():
            raise GitError("当前目录不是 Git 仓库，请先初始化 Git 仓库")

        msg = (message or "").strip()
        if not msg:
            raise BadRequestError("提交信息不能为空")

        if paths:
            safe_paths: list[str] = []
            for p in paths:
                _, norm_rel = resolve_safe_path(self.root_dir, p)
                safe_paths.append(norm_rel)
            add_proc = self._run_git(["add", "-A", "--", *safe_paths])
        else:
            add_proc = self._run_git(["add", "-A"])

        if add_proc.returncode != 0:
            err = (add_proc.stderr or add_proc.stdout).strip()
            raise GitError(f"git add 失败: {err}")

        # Ensure there is actually something staged to commit.
        cached_proc = self._run_git(["diff", "--cached", "--quiet"])
        if cached_proc.returncode == 0:
            raise GitError("没有可提交的改动")

        commit_proc = self._run_git(["commit", "-m", msg])
        if commit_proc.returncode != 0:
            err = (commit_proc.stderr or commit_proc.stdout).strip()
            if "unable to auto-detect email address" in err.lower() or "author identity unknown" in err.lower():
                raise GitError(
                    "Git 未配置用户身份。请先在目标仓库执行: "
                    'git config user.name "Your Name" && git config user.email "you@example.com"'
                )
            raise GitError(f"git commit 失败: {err}")

        sha = self._run_git(["rev-parse", "HEAD"]).stdout.strip()
        short_sha = self._run_git(["rev-parse", "--short", "HEAD"]).stdout.strip()
        return {"sha": sha, "shortSha": short_sha, "message": msg}

    def init_repo(self) -> dict[str, Any]:
        if self.is_git_repo():
            return self.get_repo_info()
        proc = self._run_git(["init"])
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip()
            raise GitError(f"git init 失败: {err}")
        return self.get_repo_info()
