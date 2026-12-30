"""HTTP request handlers for REST API, SSE events, and static frontend assets."""

from __future__ import annotations

import json
import mimetypes
import queue
import re
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any

from app.comments import CommentConflict, CommentStore
from app.git_service import BadRequestError, ConflictError, GitError, GitService, resolve_safe_path
from app.md_diff import compute_block_diff
from app.watcher import RepoWatcher

ASSET_MIME_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".bmp": "image/bmp",
    ".ico": "image/x-icon",
    ".avif": "image/avif",
}

EXTRA_MIME_TYPES = {
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".eot": "application/vnd.ms-fontobject",
    ".wasm": "application/wasm",
    ".map": "application/json",
    ".md": "text/markdown; charset=utf-8",
}

for ext, mime in EXTRA_MIME_TYPES.items():
    mimetypes.add_type(mime, ext)


def _content_disposition_attachment(filename: str) -> str:
    """Build a safe Content-Disposition header with ASCII fallback and UTF-8 filename*."""
    clean_name = re.sub(r'[\r\n"\\/]+', "_", filename).strip() or "document.md"
    stem = Path(clean_name).stem
    suffix = Path(clean_name).suffix or ".md"
    ascii_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_")
    ascii_suffix = re.sub(r"[^A-Za-z0-9._-]+", "", suffix) or ".md"
    ascii_name = f"{ascii_stem}{ascii_suffix}" if ascii_stem else f"document{ascii_suffix}"
    encoded_utf8 = urllib.parse.quote(clean_name, safe="")
    return f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{encoded_utf8}'


class AppContext:
    """Shared runtime state injected into request handlers."""

    def __init__(self, git_service: GitService, watcher: RepoWatcher, static_dir: Path):
        self.git_service = git_service
        self.watcher = watcher
        self.comments = CommentStore(git_service, watcher)
        self.static_dir = static_dir.resolve()


def make_handler_class(ctx: AppContext) -> type[BaseHTTPRequestHandler]:
    """Create a BaseHTTPRequestHandler subclass bound to ctx."""

    class WorkbenchHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def handle(self) -> None:
            # Browsers can close keep-alive sockets during navigation or reload.
            try:
                super().handle()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.close_connection = True

        def log_message(self, format: str, *args: Any) -> None:
            # Keep terminal output concise unless an error occurs.
            return

        def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_error_json(self, message: str, status: int = HTTPStatus.BAD_REQUEST, extra: dict[str, Any] | None = None) -> None:
            data: dict[str, Any] = {"error": message}
            if extra:
                data.update(extra)
            self._send_json(data, status=status)

        def _read_json_body(self) -> dict[str, Any]:
            length_raw = self.headers.get("Content-Length", "0")
            try:
                length = int(length_raw)
            except ValueError as exc:
                raise BadRequestError("无效的 Content-Length") from exc
            if length <= 0:
                return {}
            if length > 20 * 1024 * 1024:
                raise BadRequestError("请求体过大")
            raw = self.rfile.read(length)
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise BadRequestError("请求体不是合法 JSON") from exc
            if not isinstance(parsed, dict):
                raise BadRequestError("JSON 请求体必须是对象")
            return parsed

        def _handle_sse(self) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            sub = ctx.watcher.subscribe()
            try:
                # Notify client immediately that connection is live.
                self.wfile.write(b": connected\n\n")
                self.wfile.flush()
                while True:
                    try:
                        event_name, payload = sub.get(timeout=15.0)
                        data = json.dumps(payload, ensure_ascii=False)
                        chunk = f"event: {event_name}\ndata: {data}\n\n".encode("utf-8")
                    except queue.Empty:
                        chunk = b": ping\n\n"
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                return
            finally:
                ctx.watcher.unsubscribe(sub)

        def _serve_static(self, req_path: str) -> None:
            decoded = urllib.parse.unquote(req_path)
            if decoded in ("/", ""):
                decoded = "/index.html"
            rel = decoded.lstrip("/")
            if not rel or "\x00" in rel:
                self._send_error_json("无效路径", HTTPStatus.BAD_REQUEST)
                return

            candidate = (ctx.static_dir / rel).resolve()
            try:
                candidate.relative_to(ctx.static_dir)
            except ValueError:
                self._send_error_json("禁止访问该路径", HTTPStatus.FORBIDDEN)
                return

            if candidate.is_dir():
                candidate = (candidate / "index.html").resolve()
                try:
                    candidate.relative_to(ctx.static_dir)
                except ValueError:
                    self._send_error_json("禁止访问该路径", HTTPStatus.FORBIDDEN)
                    return

            if not candidate.exists() or not candidate.is_file():
                self._send_error_json(f"静态资源不存在: {req_path}", HTTPStatus.NOT_FOUND)
                return

            ext = candidate.suffix.lower()
            content_type = EXTRA_MIME_TYPES.get(ext) or mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
            data = candidate.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            if rel.startswith("vendor/"):
                self.send_header("Cache-Control", "public, max-age=86400")
            else:
                self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            params = urllib.parse.parse_qs(parsed.query)

            def qparam(name: str, default: str = "") -> str:
                values = params.get(name)
                return values[0] if values else default

            try:
                if path == "/api/events":
                    self._handle_sse()
                    return

                if path == "/api/comments":
                    existing_only = qparam("existingOnly").lower() in ("1", "true", "yes")
                    self._send_json(
                        {
                            "comments": ctx.comments.list(
                                qparam("path"),
                                qparam("status"),
                                existing_only=existing_only,
                                awaiting=qparam("awaiting"),
                            )
                        }
                    )
                    return

                if path.startswith("/api/comments/"):
                    comment = ctx.comments.get(path.removeprefix("/api/comments/"))
                    if comment is None:
                        self._send_error_json("批注不存在", HTTPStatus.NOT_FOUND)
                    else:
                        self._send_json(comment)
                    return

                if path == "/api/info":
                    self._send_json(ctx.git_service.get_repo_info())
                    return

                if path == "/api/tree":
                    self._send_json({"items": ctx.git_service.list_markdown_tree()})
                    return

                if path == "/api/asset":
                    rel_path = qparam("path")
                    ref = qparam("ref", "WORKING")
                    _, norm_rel = resolve_safe_path(ctx.git_service.root_dir, rel_path)
                    ext = Path(norm_rel).suffix.lower()
                    mime = ASSET_MIME_TYPES.get(ext)
                    if not mime:
                        raise BadRequestError("仅支持图片与 SVG 资源")
                    data = ctx.git_service.read_asset_at_ref(norm_rel, ref)
                    if not data["exists"]:
                        self._send_error_json("资源不存在", HTTPStatus.NOT_FOUND)
                        return
                    raw = data["data"]
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", mime)
                    self.send_header("X-Content-Type-Options", "nosniff")
                    if ext == ".svg":
                        self.send_header("Content-Security-Policy", "sandbox")
                    if re.fullmatch(r"[0-9a-f]{40}", data["ref"], re.IGNORECASE):
                        self.send_header("Cache-Control", "private, max-age=3600")
                    else:
                        self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return

                if path == "/api/file/download":
                    rel_path = qparam("path")
                    ref = qparam("ref", "WORKING")
                    prev_content = ctx.watcher.get_prev_disk(rel_path) if ref == "PREV_DISK" else None
                    data = ctx.git_service.read_file_at_ref(rel_path, ref, prev_disk_content=prev_content)
                    if not data["path"].lower().endswith(".md"):
                        raise BadRequestError("仅支持下载 Markdown 文件")
                    if not data["exists"]:
                        self._send_error_json("文件不存在", HTTPStatus.NOT_FOUND)
                        return
                    base_name = Path(data["path"]).name
                    if data["ref"] not in ("WORKING", "PREV_DISK", "EMPTY"):
                        short_ref = (
                            data["ref"][:7]
                            if re.fullmatch(r"[0-9a-f]{40}", data["ref"], re.IGNORECASE)
                            else re.sub(r"[/~^]+", "-", data["ref"])
                        )
                        dl_name = f"{Path(base_name).stem}-{short_ref}{Path(base_name).suffix}"
                    else:
                        dl_name = base_name
                    payload = data["content"].encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/markdown; charset=utf-8")
                    self.send_header("Content-Disposition", _content_disposition_attachment(dl_name))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return

                if path == "/api/file":
                    rel_path = qparam("path")
                    ref = qparam("ref", "WORKING")
                    prev_content = ctx.watcher.get_prev_disk(rel_path) if ref == "PREV_DISK" else None
                    data = ctx.git_service.read_file_at_ref(rel_path, ref, prev_disk_content=prev_content)
                    data["hasPrevDisk"] = ctx.watcher.has_prev_disk(data["path"])
                    self._send_json(data)
                    return

                if path == "/api/git/status":
                    self._send_json(ctx.git_service.get_working_status(qparam("path")))
                    return

                if path == "/api/git/log":
                    rel_path = qparam("path")
                    try:
                        limit = int(qparam("limit", "50"))
                    except ValueError:
                        limit = 50
                    has_prev = ctx.watcher.has_prev_disk(rel_path)
                    prev_content = ctx.watcher.get_prev_disk(rel_path) if has_prev else None
                    commits = ctx.git_service.get_file_log(
                        rel_path,
                        limit=limit,
                        has_prev_disk=has_prev,
                        prev_disk_content=prev_content,
                    )
                    info = ctx.git_service.get_repo_info()
                    self._send_json(
                        {
                            "path": rel_path,
                            "commits": commits,
                            "hasPrevDisk": has_prev,
                            "hasWorkingChanges": any(c.get("ref") == "WORKING" for c in commits),
                            "isGitRepo": info["isGitRepo"],
                            "hasHead": info["hasHead"],
                        }
                    )
                    return

                if path == "/api/git/diff":
                    rel_path = qparam("path")
                    base_ref = qparam("base", "HEAD")
                    target_ref = qparam("target", "WORKING")
                    prev_content = ctx.watcher.get_prev_disk(rel_path)
                    base_data = ctx.git_service.read_file_at_ref(rel_path, base_ref, prev_disk_content=prev_content)
                    target_data = ctx.git_service.read_file_at_ref(rel_path, target_ref, prev_disk_content=prev_content)
                    unified = ctx.git_service.compute_unified_diff(
                        rel_path,
                        base_data["ref"],
                        target_data["ref"],
                        base_data["content"],
                        target_data["content"],
                    )
                    block_diff = compute_block_diff(base_data["content"], target_data["content"])
                    self._send_json(
                        {
                            "path": base_data["path"],
                            "baseRef": base_data["ref"],
                            "targetRef": target_data["ref"],
                            "baseSha256": base_data["sha256"],
                            "targetSha256": target_data["sha256"],
                            "baseExists": base_data["exists"],
                            "targetExists": target_data["exists"],
                            "unifiedDiff": unified,
                            "blockDiff": block_diff,
                            "stats": block_diff["stats"],
                        }
                    )
                    return

                if path.startswith("/api/"):
                    self._send_error_json(f"未知 API 路径: {path}", HTTPStatus.NOT_FOUND)
                    return

                self._serve_static(path)
            except BadRequestError as exc:
                self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            except GitError as exc:
                self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.close_connection = True
            except Exception as exc:
                self._send_error_json(f"服务器内部错误: {exc}", HTTPStatus.INTERNAL_SERVER_ERROR)

        def do_PUT(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            try:
                if path == "/api/asset":
                    rel_path = qparam("path")
                    ref = qparam("ref", "WORKING")
                    _, norm_rel = resolve_safe_path(ctx.git_service.root_dir, rel_path)
                    ext = Path(norm_rel).suffix.lower()
                    mime = ASSET_MIME_TYPES.get(ext)
                    if not mime:
                        raise BadRequestError("仅支持图片与 SVG 资源")
                    data = ctx.git_service.read_asset_at_ref(norm_rel, ref)
                    if not data["exists"]:
                        self._send_error_json("资源不存在", HTTPStatus.NOT_FOUND)
                        return
                    raw = data["data"]
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", mime)
                    self.send_header("X-Content-Type-Options", "nosniff")
                    if ext == ".svg":
                        self.send_header("Content-Security-Policy", "sandbox")
                    if re.fullmatch(r"[0-9a-f]{40}", data["ref"], re.IGNORECASE):
                        self.send_header("Cache-Control", "private, max-age=3600")
                    else:
                        self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return

                if path == "/api/file/download":
                    rel_path = qparam("path")
                    ref = qparam("ref", "WORKING")
                    prev_content = ctx.watcher.get_prev_disk(rel_path) if ref == "PREV_DISK" else None
                    data = ctx.git_service.read_file_at_ref(rel_path, ref, prev_disk_content=prev_content)
                    if not data["path"].lower().endswith(".md"):
                        raise BadRequestError("仅支持下载 Markdown 文件")
                    if not data["exists"]:
                        self._send_error_json("文件不存在", HTTPStatus.NOT_FOUND)
                        return
                    base_name = Path(data["path"]).name
                    if data["ref"] not in ("WORKING", "PREV_DISK", "EMPTY"):
                        short_ref = (
                            data["ref"][:7]
                            if re.fullmatch(r"[0-9a-f]{40}", data["ref"], re.IGNORECASE)
                            else re.sub(r"[/~^]+", "-", data["ref"])
                        )
                        dl_name = f"{Path(base_name).stem}-{short_ref}{Path(base_name).suffix}"
                    else:
                        dl_name = base_name
                    payload = data["content"].encode("utf-8")
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/markdown; charset=utf-8")
                    self.send_header("Content-Disposition", _content_disposition_attachment(dl_name))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return

                if path == "/api/file":
                    body = self._read_json_body()
                    rel_path = body.get("path", "")
                    content = body.get("content", "")
                    base_sha256 = body.get("baseSha256")
                    force = bool(body.get("force", False))
                    preserve_formatting = bool(body.get("preserveFormatting", True))
                    raw_baseline = body.get("editorBaseline")
                    editor_baseline = raw_baseline if isinstance(raw_baseline, str) else None
                    result = ctx.git_service.write_working_file(
                        rel_path,
                        content,
                        base_sha256=base_sha256,
                        force=force,
                        preserve_formatting=preserve_formatting,
                        editor_baseline=editor_baseline,
                    )
                    ctx.watcher.record_self_write(result["path"], result["sha256"], result["content"])
                    self._send_json(result)
                    return

                self._send_error_json(f"未知 API 路径: {path}", HTTPStatus.NOT_FOUND)
            except ConflictError as exc:
                self._send_error_json(
                    str(exc),
                    HTTPStatus.CONFLICT,
                    extra={
                        "conflict": True,
                        "latestContent": exc.latest_content,
                        "latestSha256": exc.latest_sha256,
                        "mtime": exc.mtime,
                    },
                )
            except BadRequestError as exc:
                self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            except GitError as exc:
                self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.close_connection = True
            except Exception as exc:
                self._send_error_json(f"服务器内部错误: {exc}", HTTPStatus.INTERNAL_SERVER_ERROR)

        def _write_comment(self, cid: str | None = None, *, is_message: bool = False) -> None:
            try:
                body = self._read_json_body()
                if self.headers.get_content_type() != "application/json":
                    self._send_error_json("Expected application/json", HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
                    return
                if is_message and cid is not None:
                    item = ctx.comments.add_message(cid, body)
                elif cid is None:
                    item = ctx.comments.create(body)
                else:
                    item = ctx.comments.update(cid, body)
                if item is None:
                    self._send_error_json("批注不存在", HTTPStatus.NOT_FOUND)
                    return
                ctx.watcher.notify_comments(item["path"])
                self._send_json(item, HTTPStatus.CREATED if cid is None else HTTPStatus.OK)
            except CommentConflict as exc:
                self._send_error_json(str(exc), HTTPStatus.CONFLICT)
            except (BadRequestError, GitError) as exc:
                self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.close_connection = True
            except Exception as exc:
                self._send_error_json(str(exc), HTTPStatus.INTERNAL_SERVER_ERROR)

        def do_DELETE(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            params = urllib.parse.parse_qs(parsed.query)
            try:
                if path == "/api/comments":
                    status = params.get("status", [""])[0]
                    if status != "done":
                        self._send_error_json("仅支持批量清理 status=done 的批注", HTTPStatus.BAD_REQUEST)
                        return
                    rel_path = params.get("path", [""])[0]
                    result = ctx.comments.clear_done(rel_path)
                    for affected in result["paths"]:
                        ctx.watcher.notify_comments(affected)
                    self._send_json(result)
                    return

                if path.startswith("/api/comments/"):
                    cid = path.removeprefix("/api/comments/")
                    if not cid or "/" in cid:
                        self._send_error_json("未知 API 路径", HTTPStatus.NOT_FOUND)
                        return
                    result = ctx.comments.delete(cid)
                    if result is None:
                        self._send_error_json("批注不存在", HTTPStatus.NOT_FOUND)
                        return
                    ctx.watcher.notify_comments(result["path"])
                    self._send_json(result)
                    return

                self._send_error_json(f"未知 API 路径: {path}", HTTPStatus.NOT_FOUND)
            except (BadRequestError, GitError) as exc:
                self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.close_connection = True
            except Exception as exc:
                self._send_error_json(f"服务器内部错误: {exc}", HTTPStatus.INTERNAL_SERVER_ERROR)

        def do_PATCH(self) -> None:
            path = urllib.parse.urlsplit(self.path).path
            if path.startswith("/api/comments/"):
                self._write_comment(path.removeprefix("/api/comments/"))
            else:
                self._send_error_json("未知 API 路径", HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            try:
                if path == "/api/comments":
                    self._write_comment()
                    return

                if path.startswith("/api/comments/") and path.endswith("/messages"):
                    parts = path.split("/")
                    if len(parts) == 5 and parts[3]:
                        self._write_comment(parts[3], is_message=True)
                        return
                    self._send_error_json("未知 API 路径", HTTPStatus.NOT_FOUND)
                    return

                if path == "/api/file/new":
                    body = self._read_json_body()
                    rel_path = body.get("path", "")
                    content = body.get("content", "")
                    result = ctx.git_service.create_new_file(rel_path, content)
                    ctx.watcher.record_self_write(result["path"], result["sha256"], result["content"])
                    ctx.watcher.scan_once()
                    self._send_json(result, status=HTTPStatus.CREATED)
                    return

                if path == "/api/git/commit":
                    body = self._read_json_body()
                    message = body.get("message", "")
                    paths = body.get("paths")
                    if paths is not None and not isinstance(paths, list):
                        raise BadRequestError("paths 必须是数组")
                    result = ctx.git_service.commit_changes(message, paths=paths)
                    ctx.watcher.clear_prev_disk(paths)
                    ctx.watcher.scan_once()
                    self._send_json(result)
                    return

                if path == "/api/git/init":
                    info = ctx.git_service.init_repo()
                    ctx.watcher.scan_once()
                    self._send_json(info)
                    return

                self._send_error_json(f"未知 API 路径: {path}", HTTPStatus.NOT_FOUND)
            except BadRequestError as exc:
                self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            except GitError as exc:
                self._send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.close_connection = True
            except Exception as exc:
                self._send_error_json(f"服务器内部错误: {exc}", HTTPStatus.INTERNAL_SERVER_ERROR)

    return WorkbenchHandler
