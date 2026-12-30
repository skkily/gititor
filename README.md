**English** | [简体中文](./README.zh-CN.md)

# Gititor

**Git + [Vditor](https://github.com/Vanessa219/vditor)** — a zero-dependency local Markdown research and Git diff workbench.

Review your AI assistant’s Markdown edits as rendered pages. Select text and add a comment, let the assistant reply through the [local API](#line-comments-outline-and-local-api), then check the changes and commit from the browser.

![Visual Diff showing an observing plan, a revised exposure table, an open line comment and a resolved discussion](./docs/review-en.png)

---

## Key Features

- **Visual Diff First (`HEAD → WORKING`)**
  - Opens directly into a rendered diff comparing `HEAD` with your working tree (`EMPTY → WORKING` if the file has no commits yet). Use **Git History** to compare the last two revisions of this file, select commits by ID, or inspect the latest external write with `PREV_DISK → WORKING`.
  - Defaults to a clean **Inline** reading flow with a one-click toggle to **Split** (side-by-side) view.
- **Semantic Block-Level Diff (Mermaid & Tables)**
  - Splits Markdown into top-level blocks (headings, paragraphs/lists, GFM tables, code blocks, and Mermaid diagrams) so diagram diffs never break SVG rendering.
  - Displays consecutive additions together with a single “Added” label and counts them as one change in the summary and navigation.
  - Keeps unchanged text in a continuous reading flow without individual paragraph cards, including when you expand context in “Changes only” mode.
  - **Mermaid diagrams** use [Pele](https://pele.run/) in both the editor and visual diff. Diagrams adapt to the text column as you resize the window or toggle the sidebar. Click a diagram in the diff or use the expand button in the editor to switch between actual size and fit to window. Click the diagram itself in the editor to edit its source.
  - **GFM tables** wrap cell contents first and scroll horizontally only when the columns cannot fit. Modified tables scroll in sync across the two versions.
  - **Local images & SVGs**: relative paths (`./`, `../`, subdirectories) render in both Visual Diff (version-aware across commits) and Edit mode without altering saved Markdown paths.
  - Normalizes and preserves untouched formatting (table padding/dashes, checklist spacing/casing) so Vditor/Lute saves don't pollute `git diff`.
- **Wide VS Code-Style Change Overview Bar (38px)**
  - Docked on the right side of both Visual Diff and Code Diff, proportionally marking **Added (green)**, **Modified (amber)**, and **Removed (red)** blocks.
  - Includes a live viewport slider, hover preview tooltip, click-to-jump (synced with `↑ Prev / ↓ Next`), and drag-to-scrub navigation.
- **Source Code Diff (`diff2html`)**
  - Integrated [`diff2html`](https://github.com/rtfpessoa/diff2html) view with Split and Unified modes for exact text and Mermaid syntax inspection.
- **Single-Pane Vditor Editor**
  - Lazy-initialized when switching to **Edit** mode for faster startup. Supports IR / WYSIWYG / Split editing, document outline, KaTeX math, syntax highlighting, `Ctrl+S` saving, SHA-256 optimistic-lock conflict detection, and one-click Git commits.
- **Live File Watching & SSE**
  - Polling watcher tracks `.md` files and `.git` state (works reliably on Linux and WSL2).
  - Reloads clean files quietly. If you have unsaved edits, a conflict warning lets you decide how to proceed.
- **Auto-Detected Bilingual UI (`EN` / `中文`)**
  - Automatically detects browser language on first visit and lets you toggle between English and Simplified Chinese anytime from the top bar (updating Vditor's toolbar locale as well).
- **Zero Runtime Dependencies & Offline-Ready**
  - Pure Python standard-library backend + Vanilla ES Modules frontend with locally vendored Vditor, Pele and diff2html assets (no build step, no external CDN required).

---

## A closer look

**Compare diagrams and tables side by side.** The revised workflow flags blurry frames for review. The table below it shows the new quality thresholds.

![Split view comparing two rendered Mermaid flowcharts and their quality criteria](./docs/compare-en.png)

**Navigate a long document in dark mode.** Pick a revision on the left and jump to a section on the right. The sequence diagram stays in the reading column.

![Git history, a data transfer sequence diagram and the document outline in dark mode](./docs/outline-en.png)

---

## Requirements

- Python `3.10+` (verified on `3.12.3`, standard library only)
- Git `2.20+`
- `curl` and `tar` (needed to run `./scripts/fetch_vendor.sh`)

---

## Quick Start

### 1. Clone and fetch local frontend bundles

```bash
git clone https://github.com/skkily/gititor.git
cd gititor
./scripts/fetch_vendor.sh
```

This extracts `vditor@4.0.1`, `pele@1.13.0` and `diff2html@3.8.32` from official npm tarballs into `static/vendor/` (gitignored). If you already have Gititor installed, run `./scripts/fetch_vendor.sh` again after upgrading to fetch the new Pele bundle, then reload the page.

Mermaid code fences stay portable. Pele has its own layout and styling, so some Mermaid settings, HTML labels and external plugins [differ in support](https://pele.run/compatibility).

### 2. (Optional) Generate the demo Linux kernel notes repo

```bash
./scripts/create_demo_repo.sh
```

Creates `./demo-notes` with 3 commits and 1 unstaged draft featuring Mermaid architecture diagrams, state diagrams, page-table flowcharts, and table diffs.

### 3. Start the server

```bash
# Opens ./demo-notes by default if present
python3 server.py

# Or point to any local Git notes repository
python3 server.py --dir /path/to/your/notes --port 8765
```

Open the URL printed in the terminal (default: `http://127.0.0.1:8765`).

---

## Recommended Workflow

1. **Create a repo and outline**: Run `git init` in your notes directory, have your AI create an initial outline `.md`, and commit it.
2. **Launch Gititor**: Run `python3 server.py --dir /path/to/notes`.
3. **Iterate with AI externally**: Ask your AI tool to expand sections, add comparison tables, and draw Mermaid diagrams directly into the `.md` files.
4. **Review live diffs in the browser**: Inspect `HEAD → WORKING` changes block-by-block with the 38px overview bar, or choose **Latest External Update** in **Git History** for `PREV_DISK → WORKING`.
5. **Refine and commit**: Switch to **Edit** to tweak wording and press `Ctrl+S`, then click **Commit** to review all changed files (including non-Markdown files and linked local images/SVGs) and choose exactly what to commit.

---

## File tree

The tree shows nested folders containing Markdown files. Filter by relative path or collapse individual folders. Entering `project/chapter/note.md` in **New** creates missing parent folders. Empty and hidden folders stay out of the tree. Use your system file manager to move, rename or delete folders.

## Line comments, outline and local API

In **Visual Diff**, select text and click **Add comment** in the diff toolbar. The button stays visible. Clicking it without a selection prompts you to select text first. You can select across paragraphs within one revision. The comment links to the first Markdown source line of the selection. Saving leaves the side panel open or closed as you had it.

- Select **Comments** or **Outline** to open the panel. Click the active tab again, choose **Close panel** or press Esc to dismiss it. The count shows open comments for this file. Open comments, completed comments and Git history collapse independently. Click a line number or heading to jump there, expanding hidden context if needed.
- Comments and source excerpts live in a local SQLite database keyed by the absolute workspace path. The default directory is `${XDG_STATE_HOME:-~/.local/state}/gititor`. Set `GITITOR_STATE_DIR` to change it. Adding a comment leaves Markdown files and Git history untouched.
- In diagram-heavy files, only a few diagrams render immediately. Others load as you scroll. The page keeps up to eight diagrams beyond the preload area and reclaims older ones, reserving their height so you can scroll back. Long sections render in batches within the same continuous reading view.

An external AI tool can use the existing server port. Gititor does not send documents or comments to an AI service automatically. The server has no login or API authentication. Keep it on a trusted local machine with the default bind address of `127.0.0.1`.

| Request | Usage |
| --- | --- |
| `GET /api/comments?status=open&path=notes.md` | Returns `{"comments":[...]}`. Optional filters: `path`, `status` (`open`/`done`), `awaiting` (`ai`/`user`/`none`), `existingOnly=1` (skip deleted/renamed files). |
| `GET /api/comments/{id}` | Read the comment, pinned anchor (`ref`, `commitSha`, `line`, `endLine`), live status (`currentLine`, `currentEndLine`, `anchorStatus`, `fileExists`, `targetSide`, `awaiting`), `messages` thread, and `version`. |
| `POST /api/comments` | Send `{"path":"notes.md","line":3,"endLine":5,"text":"Explain the reasoning"}`. Optionally pass `ref` (default `WORKING`; symbolic refs like `HEAD` are pinned to commit SHA), `author` (`user`/`ai`), `selectedText`, and `sha256`. |
| `POST /api/comments/{id}/messages` | Append a multi-round message: `{"author":"ai","text":"Added evidence","status":"done","version":1}` (or `author:"user"`, `status:"open"` for follow-ups). Updates `reply`, `messages`, `awaiting`, and `resolvedSha256`/`resolvedCommit`. |
| `PATCH /api/comments/{id}` | Update any of `text`, `reply`, `status` (`open` or `done`), `resolvedSha256`, `resolvedCommit`. Include the latest `version` to detect concurrent updates. |
| `DELETE /api/comments/{id}` | Delete a single comment (useful for stale comments after file deletion or rename). |
| `DELETE /api/comments?status=done&path=notes.md` | Clear completed comments (`status=done` is required; `path` is optional). |

Fetch open comments awaiting AI first. After making and verifying an edit, reply via `/messages` with the returned ID and version:

```bash
base=http://127.0.0.1:8765
curl -sS "$base/api/comments?status=open&awaiting=ai&existingOnly=1"
curl -sS -X POST "$base/api/comments/<id>/messages" -H 'Content-Type: application/json' \
  -d '{"author":"ai","version":1,"text":"Added evidence and checked the diagram","status":"done"}'
```

Browser comments store the visible selection in `selectedText`, the full first Markdown source line in `quote`, and the selection range in `line`–`endLine`. For older comments and API comments with only a line number, `selectedText` is empty and `endLine` defaults to `line`. Historical refs such as `HEAD` are resolved and pinned to an immutable commit SHA so later commits never shift them. Each `GET /api/comments` response also computes `currentLine`, `currentEndLine`, `anchorStatus` (`exact` / `relocated` / `changed` / `file_missing`), `fileExists`, `workingSha256`, `targetSide` (`working` / `historical`), and `awaiting` (`ai` / `user` / `none`) against the current working file. Read the document with `GET /api/file?path=notes.md&ref=WORKING` before editing. On HTTP 409, read the latest version before retrying. Server-sent events keep browser comments up to date.

---

## CLI Options

| Flag | Default | Description |
| --- | --- | --- |
| `--dir` | `./demo-notes` (if present) or cwd | Target Markdown / Git repository directory |
| `--host` | `127.0.0.1` | Bind host |
| `--port` | `8765` | Bind port |
| `--poll` | `0.5` | File & Git polling interval (seconds) |

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

The browser tests run when Playwright is installed. In a test virtual environment, run `python3 -m pip install playwright` and `python3 -m playwright install chromium` before the same test command. To use an existing Chromium binary, set `CHROMIUM_EXECUTABLE` to its path.

---

## Project Structure

```text
gititor/
├── server.py                  # Entry point (ThreadingHTTPServer)
├── app/
│   ├── comments.py            # Local SQLite comment store
│   ├── git_service.py         # Safe paths, atomic I/O, Git log/diff/commit
│   ├── md_diff.py             # Markdown block parser, noise filtering & format preservation
│   ├── watcher.py             # Polling watcher, SSE broadcaster & PREV_DISK snapshots
│   └── handlers.py            # REST API, SSE stream & static file server
├── static/
│   ├── index.html             # Single-page workbench shell
│   ├── styles.css             # Light/dark themes, inline/split diff & overview bar styles
│   ├── i18n.js                # Browser-detected EN/ZH localization dictionary
│   ├── app.js                 # App state, lazy Vditor init, Git panel & SSE sync
│   ├── review.js              # Line comments and document outline
│   ├── diagrams.js            # Shared Pele renderer and diagram viewer
│   ├── diff_view.js           # Visual Diff (inline/split) & Code Diff controller
│   └── vendor/                # Locally fetched Vditor, Pele & diff2html (gitignored)
├── docs/
│   └── *.png                  # English and Chinese UI screenshots
├── scripts/
│   ├── fetch_vendor.sh        # Fetches official npm static assets
│   ├── create_demo_repo.sh    # Generates sample Linux kernel Git repo
│   └── push_github.sh         # Tests, commits, and pushes to GitHub (SSH-443 fallback)
├── tests/
│   ├── test_md_diff.py        # Block diff & formatting preservation unit tests
│   ├── test_visual_layout.py  # Browser checks for reading width, quotes & change frames
│   └── test_api.py            # API, Git, conflict, DOM & i18n parity tests
├── LICENSE                    # MIT License
├── README.md                  # English README
└── README.zh-CN.md            # Simplified Chinese README
```

---

## Acknowledgements

Gititor builds directly on these open-source projects (vendored from official releases without modifying upstream source code):

- **[Vanessa219/vditor](https://github.com/Vanessa219/vditor)** ([MIT License](https://github.com/Vanessa219/vditor/blob/master/LICENSE)) — Markdown editor and rendering engine (IR / WYSIWYG / SV, Lute, KaTeX, syntax highlighting, and outline).
- **[obsidianmd/pele](https://github.com/obsidianmd/pele)** ([MIT License](https://github.com/obsidianmd/pele/blob/main/LICENSE)) — renders Mermaid syntax as responsive SVG diagrams.
- **[rtfpessoa/diff2html](https://github.com/rtfpessoa/diff2html)** ([MIT License](https://github.com/rtfpessoa/diff2html/blob/main/LICENSE)) — Side-by-side and unified source diff renderer.

---

## License

Released under the [MIT License](./LICENSE).
