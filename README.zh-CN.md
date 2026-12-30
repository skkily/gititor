[English](./README.md) | **简体中文**

# Gititor

**Git + [Vditor](https://github.com/Vanessa219/vditor)** —— 一个零运行依赖的本地 Markdown 研究与 Git Diff 工作台。

让外部 AI 修改本地 Markdown，在浏览器里直接审阅渲染结果。你可以框选文字提出意见，让 AI 通过[本地 API](#行批注大纲和本地-api) 读取并回复批注，确认修改后再提交到 Git。

![单栏审阅天文观测计划，右侧显示待处理的行批注和已完成的曝光时间讨论](./docs/review-zh.png)

---

## 核心特性

- **默认进入渲染对比（`HEAD → WORKING`）**
  - 打开文档默认直接对比最新提交 `HEAD` 与当前工作区 `WORKING`（若文件尚未提交过则为 `EMPTY → WORKING`），可在左侧「Git 版本」栏对比当前文件最近两次提交，按提交 ID 选择版本，或用 `PREV_DISK → WORKING` 单独查看最近一次外部写入。
  - 默认采用阅读更舒适的**单栏**模式，也可一键切换到**左右分栏**视图对照旧/新版本。
- **语义级分块 Diff（Mermaid & 表格友好）**
  - 按标题、段落/列表、GFM 表格、代码块与 Mermaid 图进行顶层分块比对，避免对渲染后的 SVG 直接做 HTML Diff 导致错乱。
  - 连续新增的内容按原文一起显示，只标一次「新增」，在变更统计和导航中也只算一处。
  - 未改动的内容按原文连续排版，段落之间没有卡片边框。在「仅看改动」中也可以展开阅读上下文。
  - 编辑和渲染对比中的 **Mermaid 图**统一由 [Pele](https://pele.run/) 绘制。调整窗口或开关侧栏时，图表会按正文宽度自动调整。在对比中点击图表，或在编辑器中使用图表右上角的放大按钮，可切换原始大小和适应窗口。编辑器中点击图表本身仍可修改源码。
  - **GFM 表格**优先换行，列数过多时可在表格内横向滚动。对比修改过的表格时，旧版和新版同步横向滚动。
  - **本地图片与 SVG**：相对路径引用（`./`、`../` 及子目录）在渲染对比（按版本读取对应提交资源）和编辑模式下均可正常显示，且不改动保存的 Markdown 原始路径。
  - 自动过滤并在保存时保护未改动的表格（对齐空格 / `-` 数量）与待办清单（`[x]` / `[X]` 空格），避免 Vditor / Lute 重排版污染 `git diff`。
- **VS Code 风格宽版变更总览进度条（38px）**
  - 常驻对比视图右侧（在渲染对比与源码对比中均可用），按真实渲染高度以 **绿（新增）/ 黄（修改）/ 红（删除）** 标出全部变更块。
  - 支持当前视口滑块同步、悬停预览气泡、点击直接定位高亮（与 `↑ 上一处 / ↓ 下一处` 联动）及按住轨道拖动滚动。
- **源码级对比（Code Diff）**
  - 集成 [`diff2html`](https://github.com/rtfpessoa/diff2html)，支持并排 / 逐行两种视图，精确检查文本与 Mermaid 语法增删。
- **简洁单栏编辑模式（Vditor 即时渲染）**
  - 按需切到 **编辑** 模式（延迟初始化，加快首屏加载），支持即时渲染 / 所见即所得 / 分屏源码、大纲目录、KaTeX 公式、代码高亮、`Ctrl+S` 保存、SHA-256 乐观锁冲突检测及一键 Git 提交。
- **实时文件监听与 SSE 推送**
  - 后台轮询监听 `.md` 文件与 `.git` 状态变化（兼容 Linux 与 WSL2 文件系统）。
  - 外部更新后自动刷新，只有存在未保存修改时才提示冲突，并保留编辑中的内容。
- **中英文界面自动识别与切换（`EN` / `中文`）**
  - 首次访问自动根据浏览器语言选择中文或英文，也可随时在顶部右上角一键切换（同步切换 Vditor 编辑器语言）。
- **零运行依赖、完全离线可用**
  - 后端仅使用 Python 3.12+ 标准库，前端为 Vanilla ES Modules，无构建步骤；Vditor、Pele 与 diff2html 静态资源本地化存放，不依赖外部 CDN。

---

## 界面示例

**左右分栏对比流程图和表格**。旧流程直接丢弃不合格的原片，新流程将它们标记为待复查。下方表格同时展示了筛选阈值的变化。

![左右分栏展示两个版本的 Mermaid 流程图和质量标准表格](./docs/compare-zh.png)

**深色模式下浏览长文档**。在左侧选择 Git 版本，从右侧大纲跳到指定章节，中间的时序图随正文宽度调整。

![深色模式下的 Git 提交历史、数据归档时序图和文档大纲](./docs/outline-zh.png)

---

## 环境要求

- Python `3.10+`（开发验证环境为 `3.12.3`，无需 `pip` 安装第三方包）
- Git `2.20+`
- `curl` 与 `tar`（运行 `./scripts/fetch_vendor.sh` 下载前端静态资源时需要）

---

## 快速开始

### 1. 克隆仓库并拉取前端静态资源

```bash
git clone https://github.com/skkily/gititor.git
cd gititor
./scripts/fetch_vendor.sh
```

脚本会从官方 npm tarball 提取 `vditor@4.0.1`、`pele@1.13.0` 与 `diff2html@3.8.32` 到 `static/vendor/`（已加入 `.gitignore`，不入库）。已有安装升级后，请重新运行 `./scripts/fetch_vendor.sh` 补齐 Pele，然后刷新页面。

文档仍使用标准的 Mermaid 代码块。Pele 有自己的布局和样式，部分 Mermaid 配置、HTML 标签和外部插件的支持情况见[兼容性说明](https://pele.run/compatibility)。

### 2. （可选）生成 Linux 内核示例 Git 仓库

```bash
./scripts/create_demo_repo.sh
```

这会在 `./demo-notes` 生成一个带 3 次提交 + 1 处未提交草稿的示例仓库，包含 Mermaid 架构图、状态机、四级页表流程图与表格变更，便于立即体验。

### 3. 启动工作台

```bash
# 若 ./demo-notes 存在则默认打开它
python3 server.py

# 或指向任意你自己的 Git 笔记仓库
python3 server.py --dir /path/to/your/notes --port 8765
```

浏览器打开终端输出的地址（默认 `http://127.0.0.1:8765`）。

---

## 推荐工作流

1. **初始化大纲**：在你的笔记目录执行 `git init`，让 AI 写出初始大纲 `.md` 并提交为首个 commit。
2. **启动 Gititor**：运行 `python3 server.py --dir /path/to/notes`。
3. **与外部 AI 多轮对话**：让 AI 逐步深入并修改本地 `.md` 文件（补充子系统、表格、Mermaid 图等）。
4. **在网页端实时审查**：默认就在 `HEAD → WORKING` 渲染对比视图中实时看到新增/修改/删除的块，结合右侧 38px 进度条快速浏览与定位；也可在「Git 版本」中点「仅看本次外部更新」只看最近一次外部写入（`PREV_DISK → WORKING`）。
5. **手动微调与提交**：切到 **编辑** 模式直接修改并 `Ctrl+S` 保存；点击右上角 **Git 提交** 即可勾选全部变更文件（自动关联当前文档引用的本地图片/SVG，也可单独勾选或提交其他非 `.md` 文件）。

---

## 文档目录

目录树显示包含 Markdown 文件的文件夹，支持多级折叠和按相对路径筛选。新建时输入 `项目/章节/笔记.md` 会自动创建缺少的父目录。空目录和隐藏目录不显示。移动、重命名或删除文件夹请使用系统文件管理器。

## 行批注、大纲和本地 API

在**渲染对比**中框选文字，再点击工具栏的**添加批注**。按钮始终显示。没有选中文字时，点击只会提示先框选。可在同一版本内跨段选择，批注定位到选区起始的 Markdown 源码行。保存后，侧栏保持原来的开合状态。

- 点击**批注**或**大纲**展开面板。再次点击当前标签、点击「收起侧栏」或按 Esc 即可关闭。批注旁只显示当前文件的待处理条数。待处理、已完成和左侧 Git 提交历史可以分别折叠。点击批注行号或大纲标题跳转，必要时自动展开未改动内容。
- 批注及原文片段保存在本机 SQLite 数据库，按工作目录的绝对路径隔离。默认目录为 `${XDG_STATE_HOME:-~/.local/state}/gititor`，可用 `GITITOR_STATE_DIR` 指定其他目录。批注不会改写 Markdown 或触发 Git 提交。
- 图较多时，页面先绘制少量图，其余随滚动加载。预加载范围外最多缓存 8 张图，更早的图会释放并保留原有高度，滚回时重新绘制。长文档分批渲染，正文保持连续。

外部 AI 工具可以直接调用当前服务端口。Gititor 不会主动把文档或批注发送给 AI。服务没有登录鉴权，请只在可信本机使用，默认监听 `127.0.0.1`。

| 请求 | 用途 |
| --- | --- |
| `GET /api/comments?status=open&path=notes.md` | 返回 `{"comments":[...]}`。可选筛选：`path`、`status`（`open`/`done`）、`awaiting`（`ai`/`user`/`none`）、`existingOnly=1`（过滤已删除/重命名文件的批注）。 |
| `GET /api/comments/{id}` | 读取单条批注、固定锚点（`ref`、`commitSha`、`line`、`endLine`）、实时状态（`currentLine`、`currentEndLine`、`anchorStatus`、`fileExists`、`targetSide`、`awaiting`）、多轮 `messages` 线程与 `version`。 |
| `POST /api/comments` | 发送 `{"path":"notes.md","line":3,"endLine":5,"text":"请解释这个结论"}`。默认 `ref` 为 `WORKING`（传入 `HEAD` 等浮动引用时后端会自动固定为 commit SHA），可选传 `author`（`user`/`ai`）、`selectedText` 和 `sha256`。 |
| `POST /api/comments/{id}/messages` | 追加多轮消息：`{"author":"ai","text":"已补充依据并检查图示","status":"done","version":1}`（或 `author:"user"`、`status:"open"` 追加追问）。会同步更新 `reply`、`messages`、`awaiting` 与 `resolvedSha256`/`resolvedCommit`。 |
| `PATCH /api/comments/{id}` | 可更新 `text`、`reply`、`status`（`open`/`done`）、`resolvedSha256`、`resolvedCommit`。建议带上最近读取的 `version`。 |
| `DELETE /api/comments/{id}` | 删除单条批注（例如清理已删/改名文档的旧批注）。 |
| `DELETE /api/comments?status=done&path=notes.md` | 批量清理已完成批注（必须带 `status=done`，`path` 可选）。 |

举例，先查询当前文件存在且等待 AI 处理的待处理批注，核实并完成修改后，通过 `/messages` 追加回复并标记完成：

```bash
base=http://127.0.0.1:8765
curl -sS "$base/api/comments?status=open&awaiting=ai&existingOnly=1"
curl -sS -X POST "$base/api/comments/<id>/messages" -H 'Content-Type: application/json' \
  -d '{"author":"ai","version":1,"text":"已补充依据并检查图示","status":"done"}'
```

网页创建的批注在 `selectedText` 中保存选中的可见文字，`quote` 保留起始行完整的 Markdown 源码，并用 `line`–`endLine` 记录选区起止行号。旧批注或只指定行号的 API 批注中，`selectedText` 为空、`endLine` 默认等于 `line`。在 `HEAD` 等历史版本上创建的批注会自动固定为当时的不可变 commit SHA，避免后续提交导致引用漂移。每次 `GET /api/comments` 还会基于当前工作区实时计算 `currentLine`、`currentEndLine`、`anchorStatus`（`exact` / `relocated` / `changed` / `file_missing`）、`fileExists`、`workingSha256`、`targetSide`（`working` / `historical`）和 `awaiting`（`ai` / `user` / `none`）。修改文档前先用 `GET /api/file?path=notes.md&ref=WORKING` 核对当前内容；若返回 HTTP 409，请重新读取后再操作。页面会通过 SSE 自动接收批注变更。

---

## 命令行参数

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--dir` | `./demo-notes`（若存在）或当前目录 | 目标 Markdown / Git 仓库路径 |
| `--host` | `127.0.0.1` | 绑定监听地址 |
| `--port` | `8765` | 监听端口 |
| `--poll` | `0.5` | 文件与 Git 状态轮询间隔（秒） |

---

## 运行测试

```bash
python3 -m unittest discover -s tests -v
```

安装 Playwright 后，上述命令会同时运行浏览器布局测试。可在测试虚拟环境中执行 `python3 -m pip install playwright` 和 `python3 -m playwright install chromium`。已有 Chromium 时，也可将 `CHROMIUM_EXECUTABLE` 设为其可执行文件路径。

---

## 项目结构

```text
gititor/
├── server.py                  # 启动入口（ThreadingHTTPServer）
├── app/
│   ├── comments.py            # 本机 SQLite 批注存储
│   ├── git_service.py         # 安全路径校验、原子读写、Git 日志/对比/提交
│   ├── md_diff.py             # Markdown 语义分块、去噪对比与格式保护
│   ├── watcher.py             # 文件与 Git 状态轮询器 + SSE 广播 + PREV_DISK 快照
│   └── handlers.py            # REST API、SSE 事件流、静态资源服务
├── static/
│   ├── index.html             # 单页工作台结构
│   ├── styles.css             # 浅色/深色主题、分栏/单栏 Diff 与进度条样式
│   ├── i18n.js                # 浏览器语言自动识别与中英文词典
│   ├── app.js                 # 状态管理、延迟初始化 Vditor、Git 面板、SSE 同步
│   ├── review.js              # 行批注与文档大纲
│   ├── diagrams.js            # 编辑和对比共用的 Pele 渲染与放大查看
│   ├── diff_view.js           # 渲染对比（单栏/左右分栏）与源码对比控制器
│   └── vendor/                # 本地化 Vditor、Pele 与 diff2html（通过脚本拉取，不入库）
├── docs/
│   └── *.png                  # 中英文界面截图
├── scripts/
│   ├── fetch_vendor.sh        # 拉取官方 npm 静态资源包
│   ├── create_demo_repo.sh    # 生成 Linux 内核示例 Git 仓库
│   └── push_github.sh         # 测试、提交并自动推送到 GitHub（支持 SSH-443 回退）
├── tests/
│   ├── test_md_diff.py        # Markdown 分块、语义 Diff 与格式保护单元测试
│   ├── test_visual_layout.py  # 正文、引用与变更框的浏览器布局测试
│   └── test_api.py            # HTTP API、冲突检测、Git 操作、DOM 与 i18n 校验测试
├── LICENSE                    # MIT 开源协议
├── README.md                  # 英文 README
└── README.zh-CN.md            # 简体中文 README
```

---

## 致谢与开源引用

本项目在设计上直接基于并集成以下优秀开源项目（均通过官方发布包本地化引入，未修改上游源码）：

- **[Vanessa219/vditor](https://github.com/Vanessa219/vditor)**（[MIT License](https://github.com/Vanessa219/vditor/blob/master/LICENSE)）— 提供核心 Markdown 编辑器与渲染引擎（IR / WYSIWYG / SV 模式、Lute 解析、KaTeX 公式、代码高亮与文档大纲）。
- **[obsidianmd/pele](https://github.com/obsidianmd/pele)**（[MIT License](https://github.com/obsidianmd/pele/blob/main/LICENSE)）— 将 Mermaid 代码渲染为适应正文宽度的 SVG 图表。
- **[rtfpessoa/diff2html](https://github.com/rtfpessoa/diff2html)**（[MIT License](https://github.com/rtfpessoa/diff2html/blob/main/LICENSE)）— 提供源码级并排 / 逐行 Diff 视图渲染。

---

## 开源协议

本项目基于 [MIT License](./LICENSE) 开源。
