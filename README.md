**English** | [简体中文](./README.zh-CN.md)

# Gititor

**Git + [Vditor](https://github.com/Vanessa219/vditor)** — a zero-dependency local Markdown research and Git diff workbench.

Designed for the workflow of **"letting an external AI iteratively edit local Markdown notes while you review diffs, inspect diagrams/tables, and make manual edits in the browser"** (for example, studying Linux kernel internals with evolving outlines, comparison tables, and Mermaid diagrams). There is no built-in chat panel — Gititor stays focused, lightweight, and decoupled from whichever AI CLI, IDE, or editor you prefer.

![Gititor Screenshot](./docs/screenshot.jpg)

---

## Key Features

- **Visual Diff First (`HEAD → WORKING`)**
  - Opens directly into a rendered diff comparing `HEAD` with your working tree (`EMPTY → WORKING` if the file has no commits yet). Switch anytime in the **Git History** sidebar to `HEAD~1 → HEAD`, any commit, or `PREV_DISK → WORKING` (latest external write only).
  - Defaults to a clean **Inline** reading flow with a one-click toggle to **Split** (side-by-side) view.
- **Semantic Block-Level Diff (Mermaid & Tables)**
  - Splits Markdown into top-level blocks (headings, paragraphs/lists, GFM tables, code blocks, and Mermaid diagrams) so diagram diffs never break SVG rendering.
  - Displays consecutive additions together with a single “Added” label and counts them as one change in the summary and navigation.
  - Keeps unchanged text in a continuous reading flow without individual paragraph cards, including when you expand context in “Changes only” mode.
  - **Mermaid diagrams** use [Pele](https://pele.run/) in both the editor and visual diff. Diagrams adapt to the text column as you resize the window or toggle the sidebar. Click a diagram in the diff or use the expand button in the editor to switch between actual size and fit to window. Click the diagram itself in the editor to edit its source.
  - **GFM tables** wrap cell contents first and scroll horizontally only when the columns cannot fit. Modified tables scroll in sync across the two versions.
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
  - Automatically reloads clean files with a non-blocking update banner, and never silently overwrites unsaved edits.
- **Auto-Detected Bilingual UI (`EN` / `中文`)**
  - Automatically detects browser language on first visit and lets you toggle between English and Simplified Chinese anytime from the top bar (updating Vditor's toolbar locale as well).
- **Zero Runtime Dependencies & Offline-Ready**
  - Pure Python standard-library backend + Vanilla ES Modules frontend with locally vendored Vditor, Pele and diff2html assets (no build step, no external CDN required).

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
4. **Review live diffs in the browser**: Inspect `HEAD → WORKING` changes block-by-block with the 38px overview bar, or click **Compare latest** in the update banner for `PREV_DISK → WORKING`.
5. **Refine and commit**: Switch to **Edit** to tweak wording and press `Ctrl+S`, then click **Commit** to save a milestone before diving deeper.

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
│   ├── git_service.py         # Safe paths, atomic I/O, Git log/diff/commit
│   ├── md_diff.py             # Markdown block parser, noise filtering & format preservation
│   ├── watcher.py             # Polling watcher, SSE broadcaster & PREV_DISK snapshots
│   └── handlers.py            # REST API, SSE stream & static file server
├── static/
│   ├── index.html             # Single-page workbench shell
│   ├── styles.css             # Light/dark themes, inline/split diff & overview bar styles
│   ├── i18n.js                # Browser-detected EN/ZH localization dictionary
│   ├── app.js                 # App state, lazy Vditor init, Git panel & SSE sync
│   ├── diagrams.js            # Shared Pele renderer and diagram viewer
│   ├── diff_view.js           # Visual Diff (inline/split) & Code Diff controller
│   └── vendor/                # Locally fetched Vditor, Pele & diff2html (gitignored)
├── docs/
│   └── screenshot.jpg         # README screenshot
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
