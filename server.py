#!/usr/bin/env python3
"""Entry point for the local Markdown research & Git-diff workbench."""

from __future__ import annotations

import argparse
from http.server import ThreadingHTTPServer
from pathlib import Path

from app.git_service import GitService
from app.handlers import AppContext, make_handler_class
from app.watcher import RepoWatcher


class ReuseThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def build_server(
    notes_dir: Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    poll_interval: float = 0.5,
    static_dir: Path | None = None,
) -> tuple[ReuseThreadingHTTPServer, RepoWatcher]:
    base_dir = Path(__file__).resolve().parent
    resolved_static = (static_dir or (base_dir / "static")).resolve()
    git_service = GitService(notes_dir)
    watcher = RepoWatcher(git_service, poll_interval=poll_interval)
    ctx = AppContext(git_service=git_service, watcher=watcher, static_dir=resolved_static)
    handler_cls = make_handler_class(ctx)
    server = ReuseThreadingHTTPServer((host, port), handler_cls)
    return server, watcher


def main() -> None:
    project_root = Path(__file__).resolve().parent
    default_demo = project_root / "demo-notes"
    default_dir = default_demo if default_demo.exists() else Path.cwd()

    parser = argparse.ArgumentParser(
        description="Local Vditor Markdown Research & Git Diff Workbench"
    )
    parser.add_argument(
        "--dir",
        type=Path,
        default=default_dir,
        help="Target Markdown/Git repository directory (default: ./demo-notes if present, else cwd)",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    parser.add_argument(
        "--poll",
        type=float,
        default=0.5,
        help="File watcher polling interval in seconds (default: 0.5)",
    )
    args = parser.parse_args()

    target_dir = args.dir.expanduser().resolve()
    server, watcher = build_server(
        notes_dir=target_dir,
        host=args.host,
        port=args.port,
        poll_interval=args.poll,
    )
    watcher.start()
    bound_host, bound_port = server.server_address[:2]
    print(f"Markdown Git Workbench started at http://{bound_host}:{bound_port}")
    print(f"Watching directory: {target_dir}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        watcher.stop()
        server.server_close()


if __name__ == "__main__":
    main()
