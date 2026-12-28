"""Unit tests for Markdown block splitting and semantic block-level diffing."""

from __future__ import annotations

import unittest

from app.md_diff import compute_block_diff, preserve_untouched_formatting, split_markdown_blocks


class TestMarkdownBlockDiff(unittest.TestCase):
    def test_split_blocks_kinds_and_context(self) -> None:
        md = """# 内核总览

这是一段简介。

```mermaid
graph TD
    A[User] --> B[Kernel]
```

| 子系统 | 目录 |
| --- | --- |
| 调度 | kernel/sched |

```c
int main(void) { return 0; }
```
"""
        blocks = split_markdown_blocks(md)
        kinds = [b["kind"] for b in blocks]
        self.assertEqual(kinds, ["heading", "content", "mermaid", "table", "code"])
        self.assertEqual(blocks[2]["headingContext"], "# 内核总览")
        self.assertEqual(blocks[3]["headingContext"], "# 内核总览")

    def test_diff_detects_modified_mermaid_and_table_and_added_section(self) -> None:
        old_md = """# 架构

```mermaid
graph TD
    A --> B
```

| 模块 | 状态 |
| --- | --- |
| 调度 | 待办 |
"""
        new_md = """# 架构

```mermaid
graph TD
    A --> B
    B --> C
```

| 模块 | 状态 |
| --- | --- |
| 调度 | 完成 |
| 内存 | 进行中 |

## 新章节

补充说明。
"""
        res = compute_block_diff(old_md, new_md)
        blocks = res["blocks"]
        stats = res["stats"]

        self.assertEqual(stats["modifiedBlocks"], 2)
        self.assertEqual(stats["addedBlocks"], 2)
        self.assertEqual(stats["removedBlocks"], 0)
        self.assertGreater(stats["addedLines"], 0)

        mermaid_mods = [b for b in blocks if b["status"] == "modified" and b["kind"] == "mermaid"]
        table_mods = [b for b in blocks if b["status"] == "modified" and b["kind"] == "table"]
        self.assertEqual(len(mermaid_mods), 1)
        self.assertIn("B --> C", mermaid_mods[0]["newText"])
        self.assertNotIn("B --> C", mermaid_mods[0]["oldText"])
        self.assertEqual(len(table_mods), 1)
        self.assertIn("内存", table_mods[0]["newText"])

    def test_tilde_fence_mermaid(self) -> None:
        md = """~~~mermaid
flowchart LR
    X --> Y
~~~
"""
        blocks = split_markdown_blocks(md)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["kind"], "mermaid")

    def test_identical_documents_have_zero_changes(self) -> None:
        md = "# 标题\n\n内容行。\n"
        res = compute_block_diff(md, md)
        self.assertEqual(res["stats"]["totalChanges"], 0)
        self.assertEqual(res["stats"]["addedLines"], 0)
        self.assertEqual(res["stats"]["removedLines"], 0)

    def test_table_padding_and_checklist_noise_ignored(self) -> None:
        old_md = """| 层次 | 备注 |
| --- | --- |
| PGD | 页全局目录 |
| PTE | 物理页帧 |

- [x] 任务一
- [ ] 任务二
"""
        new_md = """| 层次 | 备注       |
| ---- | ---------- |
| PGD  | 页全局目录 |
| PTE  | 物理页帧   |

- [X]  任务一
- [ ]  任务二
"""
        res = compute_block_diff(old_md, new_md)
        self.assertEqual(res["stats"]["totalChanges"], 0)
        self.assertTrue(all(b["status"] == "unchanged" for b in res["blocks"]))

    def test_real_table_and_checkbox_changes_detected(self) -> None:
        old_md = """| 层次 | 备注 |
| --- | --- |
| PGD | 页全局目录 |

- [ ] 任务一
"""
        new_md = """| 层次 | 备注       |
| ---- | ---------- |
| PGD  | 顶级页目录 |

- [x]  任务一
"""
        res = compute_block_diff(old_md, new_md)
        self.assertEqual(res["stats"]["modifiedBlocks"], 2)
        kinds = {b["kind"] for b in res["blocks"] if b["status"] == "modified"}
        self.assertEqual(kinds, {"table", "content"})

    def test_preserve_untouched_formatting(self) -> None:
        old_md = """# 标题

这是原段落。

| 层次 | 备注 |
| --- | --- |
| PGD | 页全局目录 |

- [x] 已完成
- [ ] 未完成
"""
        vditor_saved = """# 标题

这是修改后的段落。

| 层次 | 备注       |
| ---- | ---------- |
| PGD  | 页全局目录 |

- [X]  已完成
- [ ]  未完成
"""
        cleaned = preserve_untouched_formatting(old_md, vditor_saved)
        self.assertIn("这是修改后的段落。", cleaned)
        self.assertIn("| --- | --- |", cleaned)
        self.assertIn("| PGD | 页全局目录 |", cleaned)
        self.assertIn("- [x] 已完成", cleaned)
        self.assertIn("- [ ] 未完成", cleaned)


if __name__ == "__main__":
    unittest.main()
