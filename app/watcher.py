"""Polling file & Git state watcher with SSE broadcast support."""

from __future__ import annotations

import queue
import threading
from pathlib import Path
from typing import Any

from app.git_service import BadRequestError, GitService, count_line_diff, resolve_safe_path, sha256_text


def _file_sig(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


class RepoWatcher:
    """Watches Markdown files and Git metadata without external dependencies."""

    def __init__(self, git_service: GitService, poll_interval: float = 0.5):
        self.git_service = git_service
        self.poll_interval = max(0.2, float(poll_interval))
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        # { rel_path: (mtime_ns, size, sha256, content) }
        self._files: dict[str, tuple[int, int, str, str]] = {}
        # { rel_path: previous_disk_content_before_last_external_write }
        self._prev_disk: dict[str, str] = {}
        self._git_sig: tuple[Any, ...] | None = None
        self._subscribers: list[queue.Queue[tuple[str, dict[str, Any]]]] = []

        self._init_snapshot()

    def _compute_git_sig(self) -> tuple[Any, ...] | None:
        git_dir = self.git_service.root_dir / ".git"
        if not git_dir.exists():
            return None
        if git_dir.is_file():
            # Worktree / submodule pointer file
            return (_file_sig(git_dir),)

        head_path = git_dir / "HEAD"
        head_sig = _file_sig(head_path)
        ref_sig = None
        head_target = ""
        try:
            head_text = head_path.read_text(encoding="utf-8", errors="replace").strip()
            head_target = head_text
            if head_text.startswith("ref: "):
                ref_rel = head_text[5:].strip()
                ref_sig = _file_sig(git_dir / ref_rel)
        except OSError:
            pass

        return (
            head_sig,
            head_target,
            ref_sig,
            _file_sig(git_dir / "packed-refs"),
            _file_sig(git_dir / "index"),
        )

    def _read_tracked(self, rel_path: str) -> tuple[int, int, str, str] | None:
        full_path = self.git_service.root_dir / rel_path
        try:
            st = full_path.stat()
            content = full_path.read_text(encoding="utf-8", errors="replace")
            return (st.st_mtime_ns, st.st_size, sha256_text(content), content)
        except OSError:
            return None

    def _init_snapshot(self) -> None:
        with self._lock:
            self._files.clear()
            for rel_path in self.git_service.iter_markdown_paths():
                entry = self._read_tracked(rel_path)
                if entry is not None:
                    self._files[rel_path] = entry
            self._git_sig = self._compute_git_sig()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="repo-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def subscribe(self) -> queue.Queue[tuple[str, dict[str, Any]]]:
        q: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue(maxsize=100)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[tuple[str, dict[str, Any]]]) -> None:
        with self._lock:
            try:
                self._subscribers.remove(q)
            except ValueError:
                pass

    def _broadcast(self, event_name: str, payload: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait((event_name, payload))
            except queue.Full:
                # Drop oldest event so slow clients don't stall broadcaster.
                try:
                    q.get_nowait()
                    q.put_nowait((event_name, payload))
                except queue.Empty:
                    pass

    def notify_comments(self, rel_path: str) -> None:
        self._broadcast("comments_changed", {"path": rel_path})

    def record_self_write(self, rel_path: str, sha256: str, content: str) -> None:
        """Update tracked snapshot after browser-initiated save to prevent self-trigger."""
        full_path = self.git_service.root_dir / rel_path
        try:
            st = full_path.stat()
            mtime_ns, size = st.st_mtime_ns, st.st_size
        except OSError:
            mtime_ns, size = 0, len(content.encode("utf-8"))
        with self._lock:
            self._files[rel_path] = (mtime_ns, size, sha256, content)

    def get_prev_disk(self, rel_path: str) -> str | None:
        with self._lock:
            return self._prev_disk.get(rel_path)

    def clear_prev_disk(self, paths: list[str] | None = None) -> None:
        """Clear stale PREV_DISK snapshots after a commit."""
        with self._lock:
            if not paths:
                self._prev_disk.clear()
                return
            for p in paths:
                try:
                    _, norm_rel = resolve_safe_path(self.git_service.root_dir, p)
                except BadRequestError:
                    continue
                self._prev_disk.pop(norm_rel, None)

    def has_prev_disk(self, rel_path: str) -> bool:
        with self._lock:
            if rel_path not in self._prev_disk:
                return False
            prev = self._prev_disk[rel_path]
            cur_entry = self._files.get(rel_path)
            if cur_entry is None:
                return False
            return cur_entry[3] != prev

    def scan_once(self) -> None:
        """Perform a single poll scan (also callable directly from tests)."""
        events: list[tuple[str, dict[str, Any]]] = []
        current_paths = self.git_service.iter_markdown_paths()
        current_set = set(current_paths)

        with self._lock:
            old_set = set(self._files.keys())
            added = sorted(current_set - old_set)
            removed = sorted(old_set - current_set)

            for rel_path in removed:
                self._files.pop(rel_path, None)
                self._prev_disk.pop(rel_path, None)

            for rel_path in added:
                entry = self._read_tracked(rel_path)
                if entry is not None:
                    self._files[rel_path] = entry

            if added or removed:
                events.append(("tree_changed", {"added": added, "removed": removed}))

            for rel_path in sorted(current_set & old_set):
                full_path = self.git_service.root_dir / rel_path
                sig = _file_sig(full_path)
                if sig is None:
                    continue
                old_mtime_ns, old_size, old_sha, old_content = self._files[rel_path]
                if sig[0] == old_mtime_ns and sig[1] == old_size:
                    continue

                entry = self._read_tracked(rel_path)
                if entry is None:
                    continue
                new_mtime_ns, new_size, new_sha, new_content = entry
                self._files[rel_path] = entry

                if new_sha != old_sha:
                    self._prev_disk[rel_path] = old_content
                    added_lines, removed_lines = count_line_diff(old_content, new_content)
                    mtime_sec = new_mtime_ns / 1_000_000_000 if new_mtime_ns else 0.0
                    events.append(
                        (
                            "file_changed",
                            {
                                "path": rel_path,
                                "sha256": new_sha,
                                "addedLines": added_lines,
                                "removedLines": removed_lines,
                                "hasPrevDisk": True,
                                "mtime": mtime_sec,
                            },
                        )
                    )

            new_git_sig = self._compute_git_sig()
            git_dirty_event = False
            if new_git_sig != self._git_sig:
                self._git_sig = new_git_sig
                git_dirty_event = True

        if git_dirty_event or any(name in ("file_changed", "tree_changed") for name, _ in events):
            info = self.git_service.get_repo_info()
            events.append(
                (
                    "git_changed",
                    {
                        "branch": info["branch"],
                        "headShortSha": info["headShortSha"],
                        "dirtyCount": info["dirtyCount"],
                        "isGitRepo": info["isGitRepo"],
                        "hasHead": info["hasHead"],
                    },
                )
            )

        for event_name, payload in events:
            self._broadcast(event_name, payload)

    def _run_loop(self) -> None:
        while not self._stop_event.wait(self.poll_interval):
            try:
                self.scan_once()
            except Exception:
                # Keep watcher alive even if a transient editor swap file disappears mid-read.
                continue
