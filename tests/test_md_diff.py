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
        self.assertEqual(stats["addedBlocks"], 1)
        self.assertEqual(blocks[-1]["newText"], "## 新章节\n\n补充说明。")
        self.assertEqual(stats["removedBlocks"], 0)
        self.assertGreater(stats["addedLines"], 0)

        mermaid_mods = [b for b in blocks if b["status"] == "modified" and b["kind"] == "mermaid"]
        table_mods = [b for b in blocks if b["status"] == "modified" and b["kind"] == "table"]
        self.assertEqual(len(mermaid_mods), 1)
        self.assertIn("B --> C", mermaid_mods[0]["newText"])
        self.assertNotIn("B --> C", mermaid_mods[0]["oldText"])
        self.assertEqual(len(table_mods), 1)
        self.assertIn("内存", table_mods[0]["newText"])

    def test_whole_new_document_is_one_addition_with_original_spacing(self) -> None:
        md = (
            "# 标题\n第一段\n第二行\n\n\n第二段\n\n"
            "| A | B |\n| --- | --- |\n| 1 | 2 |\n"
            "```mermaid\ngraph TD\nA --> B\n```\n\n## 小节\n- 列表"
        )
        result = compute_block_diff("", md)
        self.assertEqual(result["stats"]["totalChanges"], 1)
        self.assertEqual(result["stats"]["addedLines"], len(md.splitlines()))
        self.assertEqual(len(result["blocks"]), 1)
        self.assertEqual(result["blocks"][0]["status"], "added")
        self.assertEqual(result["blocks"][0]["newText"], md)

    def test_unchanged_block_separates_additions(self) -> None:
        result = compute_block_diff("原文", "甲\n\n乙\n\n原文\n\n丙\n\n丁")
        self.assertEqual(result["stats"]["addedBlocks"], 2)
        self.assertEqual(
            [(b["status"], b["newText"]) for b in result["blocks"]],
            [("added", "甲\n\n乙"), ("unchanged", "原文"), ("added", "丙\n\n丁")],
        )

    def test_insertions_on_both_sides_of_a_modified_block(self) -> None:
        result = compute_block_diff("## 旧标题", "甲\n\n乙\n\n## 新标题\n丙\n\n丁")
        self.assertEqual(result["stats"]["totalChanges"], 3)
        self.assertEqual(
            [(b["status"], b["newText"]) for b in result["blocks"]],
            [("added", "甲\n\n乙"), ("modified", "## 新标题"), ("added", "丙\n\n丁")],
        )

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
        md = "# 标题\n\n内容行。\n\n\n第二段。\n\n```mermaid\ngraph LR\nA --> B\n```\n"
        res = compute_block_diff(md, md)
        self.assertEqual(res["stats"]["totalChanges"], 0)
        self.assertEqual(res["stats"]["addedLines"], 0)
        self.assertEqual(res["stats"]["removedLines"], 0)
        self.assertEqual(len(res["blocks"]), 1)
        self.assertEqual(res["blocks"][0]["status"], "unchanged")
        self.assertEqual(res["blocks"][0]["newText"], md.rstrip("\n"))

    def test_change_separates_two_continuous_unchanged_sections(self) -> None:
        before = "# 第一节\n正文。\n\n- 甲\n- 乙"
        after = "## 第二节\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\n结语。"
        old = f"{before}\n\n原有描述。\n\n{after}"
        new = old.replace("原有描述", "修订描述")
        result = compute_block_diff(old, new)
        self.assertEqual(result["stats"]["totalChanges"], 1)
        self.assertEqual(
            [(b["status"], b["newText"]) for b in result["blocks"]],
            [("unchanged", before), ("modified", "修订描述。"), ("unchanged", after)],
        )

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
        self.assertEqual(len(res["blocks"]), 1)
        self.assertEqual(res["blocks"][0]["status"], "unchanged")
        self.assertEqual(res["blocks"][0]["oldText"], old_md.rstrip("\n"))
        self.assertEqual(res["blocks"][0]["newText"], new_md.rstrip("\n"))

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

    def test_start_lines_distinguish_document_top_from_mid_document_hr(self) -> None:
        old_md = """## 2. 旧节

修改前。

---

## 3. MR 访问和信号调节

Debug 66…不使用单端时钟

---

## 4. 后续章节

正文。
"""
        new_md = """## 2. 旧节

修改后。

---

## 3. MR 访问和信号调节

Debug 66…不使用单端时钟

---

## 4. 后续章节

正文。

---

## 5. 新增章节

新增说明。

---
"""
        res = compute_block_diff(old_md, new_md)
        unchanged_hr = [
            b for b in res["blocks"]
            if b["status"] == "unchanged" and b["newText"].startswith("---")
        ]
        self.assertEqual(len(unchanged_hr), 1)
        self.assertGreater(unchanged_hr[0]["oldStartLine"], 1)
        self.assertGreater(unchanged_hr[0]["newStartLine"], 1)

        added_hr = [
            b for b in res["blocks"]
            if b["status"] == "added" and b["newText"].startswith("---")
        ]
        self.assertEqual(len(added_hr), 1)
        self.assertIsNone(added_hr[0]["oldStartLine"])
        self.assertGreater(added_hr[0]["newStartLine"], 1)

        fm_doc = "---\ntitle: Demo\n---\n\n# Heading\n"
        fm_res = compute_block_diff(fm_doc, fm_doc)
        self.assertEqual(fm_res["blocks"][0]["oldStartLine"], 1)
        self.assertEqual(fm_res["blocks"][0]["newStartLine"], 1)

    def test_list_append_marks_original_unchanged_and_merges_added_items(self) -> None:
        old_md = "- Debug 43… 原文\n"
        new_md = "- Debug 43… 原文\n- SCL/AVL… 第一条\n- SCL/AVL… 第二条\n"
        res = compute_block_diff(old_md, new_md)
        self.assertEqual(res["stats"]["modifiedBlocks"], 0)
        self.assertEqual(res["stats"]["removedBlocks"], 0)
        self.assertEqual(res["stats"]["addedBlocks"], 1)
        self.assertEqual(
            [(b["status"], b["newText"]) for b in res["blocks"]],
            [
                ("unchanged", "- Debug 43… 原文"),
                ("added", "- SCL/AVL… 第一条\n- SCL/AVL… 第二条"),
            ],
        )

    def test_list_item_preserves_nested_sublists_multiline_and_fenced_code(self) -> None:
        orig_item = (
            "- Debug 43… 原文\n"
            "  续行说明。\n"
            "\n"
            "  第二段说明。\n"
            "  - 嵌套子项 A\n"
            "  - 嵌套子项 B\n"
            "  ```c\n"
            "  int x = 1;\n"
            "\n"
            "  - not a list item\n"
            "  ```"
        )
        added_items = (
            "- SCL/AVL… 第一条\n"
            "  - 子说明 1\n"
            "- SCL/AVL… 第二条\n"
            "  多行续写。"
        )
        old_md = orig_item + "\n"
        new_md = f"{orig_item}\n{added_items}\n"
        res = compute_block_diff(old_md, new_md)
        self.assertEqual(res["stats"]["modifiedBlocks"], 0)
        self.assertEqual(res["stats"]["removedBlocks"], 0)
        self.assertEqual(res["stats"]["addedBlocks"], 1)
        self.assertEqual(
            [(b["status"], b["newText"]) for b in res["blocks"]],
            [("unchanged", orig_item), ("added", added_items)],
        )

    def test_ordered_list_tracks_list_start_for_appended_items(self) -> None:
        old_md = "1. A\n1. B\n"
        new_md = "1. A\n1. B\n1. C\n1. D\n"
        res = compute_block_diff(old_md, new_md)
        self.assertEqual(res["stats"]["modifiedBlocks"], 0)
        self.assertEqual(res["stats"]["addedBlocks"], 1)
        self.assertEqual(res["blocks"][0]["status"], "unchanged")
        self.assertEqual(res["blocks"][0]["newListStart"], 1)
        self.assertEqual(res["blocks"][1]["status"], "added")
        self.assertEqual(res["blocks"][1]["newListStart"], 3)

    def test_single_list_item_modified_does_not_mark_siblings_modified(self) -> None:
        old_md = "- 第一条\n- 第二条原文\n- 第三条\n"
        new_md = "- 第一条\n- 第二条修改后\n- 第三条\n"
        res = compute_block_diff(old_md, new_md)
        self.assertEqual(
            [(b["status"], b["oldText"], b["newText"]) for b in res["blocks"]],
            [
                ("unchanged", "- 第一条", "- 第一条"),
                ("modified", "- 第二条原文", "- 第二条修改后"),
                ("unchanged", "- 第三条", "- 第三条"),
            ],
        )

    def test_gfm_short_hyphen_table_separators(self) -> None:
        old_md = (
            "| ID | 说明 |\n"
            "| --- | --- |\n"
            "| 1 | 保留 |\n"
        )
        new_md = (
            "| ID | 说明 |\n"
            "| -- | - |\n"
            "| 1 | 保留 |\n"
        )
        blocks = split_markdown_blocks(new_md)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["kind"], "table")
        res = compute_block_diff(old_md, new_md)
        self.assertEqual(res["stats"]["totalChanges"], 0)
        self.assertEqual(res["stats"]["removedBlocks"], 0)
        self.assertEqual(res["stats"]["addedBlocks"], 0)

        # Alignment variants and single-column table with short hyphens.
        align_md = (
            "| A | B | C |\n"
            "| :- | -: | :-: |\n"
            "| 1 | 2 | 3 |\n\n"
            "| Solo |\n"
            "| -- |\n"
            "| val |\n"
        )
        self.assertEqual([b["kind"] for b in split_markdown_blocks(align_md)], ["table", "table"])

        # Real edit to a narrow table stays a single modified table (never removed + added).
        edited_md = (
            "| ID | 说明 |\n"
            "| -- | - |\n"
            "| 1 | 修改 |\n"
        )
        mod_res = compute_block_diff(old_md, edited_md)
        self.assertEqual(mod_res["stats"]["modifiedBlocks"], 1)
        self.assertEqual(mod_res["stats"]["removedBlocks"], 0)
        self.assertEqual(mod_res["stats"]["addedBlocks"], 0)
        self.assertEqual(mod_res["blocks"][0]["kind"], "table")

        # Mismatched column counts must not be parsed as tables.
        bad_md = (
            "| A | B |\n"
            "| --- |\n"
            "| 1 | 2 |\n"
        )
        self.assertNotIn("table", [b["kind"] for b in split_markdown_blocks(bad_md)])

    def test_toc_marker_case_insensitive(self) -> None:
        old_md = "# 标题\n\n[TOC]\n\n正文。\n"
        new_md = "# 标题\n\n[toc]\n\n正文。\n"
        res = compute_block_diff(old_md, new_md)
        self.assertEqual(res["stats"]["totalChanges"], 0)
        self.assertEqual(preserve_untouched_formatting(old_md, new_md), old_md)

    def test_preserve_untouched_formatting_no_spurious_rewrites_on_xp6_scenario(self) -> None:
        disk = (
            "# XP6 XDDR 设计\n\n"
            "[TOC]\n\n"
            "## 1.2 关键参数\n"
            "| 参数 | 值 | 备注 |\n"
            "| --- | --- | --- |\n"
            "| CLK | 1600 | 默认 |\n"
            "| BUS | 64 | 稳定 |\n\n"
            "## 7.1 信号清单\n"
            "| ID | 说明 |\n"
            "| --- | --- |\n"
            "| 1 | 保留 |\n\n"
            "## 7.2 约束清单\n"
            "| ID | 说明 |\n"
            "| --- | --- |\n"
            "| 2 | 保留 |\n"
        )
        lute_baseline = (
            "# XP6 XDDR 设计\n\n"
            "[toc]\n\n"
            "## 1.2 关键参数\n\n"
            "| 参数 | 值   | 备注 |\n"
            "| ---- | ---- | ---- |\n"
            "| CLK  | 1600 | 默认 |\n"
            "| BUS  | 64   | 稳定 |\n\n"
            "## 7.1 信号清单\n\n"
            "| ID | 说明 |\n"
            "| -- | ---- |\n"
            "| 1  | 保留 |\n\n"
            "## 7.2 约束清单\n\n"
            "| ID | 说明 |\n"
            "| -- | ---- |\n"
            "| 2  | 保留 |\n"
        )
        # 1. Zero-edit round-trip is byte-for-byte identical in both 2-way and 3-way modes.
        self.assertEqual(preserve_untouched_formatting(disk, lute_baseline), disk)
        self.assertEqual(
            preserve_untouched_formatting(disk, lute_baseline, editor_baseline=lute_baseline),
            disk,
        )

        # 2. Editing one cell in 1.2 keeps [TOC], original gaps, and untouched rows/tables intact.
        edited = lute_baseline.replace("| CLK  | 1600 | 默认 |", "| CLK  | 2400 | 默认 |")
        saved_3way = preserve_untouched_formatting(disk, edited, editor_baseline=lute_baseline)
        expected_3way = disk.replace("| CLK | 1600 | 默认 |", "| CLK  | 2400 | 默认 |")
        self.assertEqual(saved_3way, expected_3way)

        saved_2way = preserve_untouched_formatting(disk, edited)
        self.assertIn("[TOC]", saved_2way)
        self.assertIn("## 7.1 信号清单\n| ID | 说明 |\n| --- | --- |\n| 1 | 保留 |", saved_2way)
        self.assertIn("## 7.2 约束清单\n| ID | 说明 |\n| --- | --- |\n| 2 | 保留 |", saved_2way)
        self.assertIn("| --- | --- | --- |", saved_2way)
        self.assertIn("| BUS | 64 | 稳定 |", saved_2way)
        self.assertEqual(compute_block_diff(disk, saved_3way)["stats"]["totalChanges"], 1)
        self.assertEqual(compute_block_diff(disk, saved_2way)["stats"]["totalChanges"], 1)

    def test_preserve_untouched_formatting_three_way_edge_cases(self) -> None:
        # Arbitrary Lute rewrites (* -> -, _em_ -> *em*, ~~~ -> ```) stay untouched.
        disk = (
            "# 标题\r\n\r\n"
            "* 项目一\r\n"
            "* 项目二\r\n\r\n"
            "这是 _强调_ 文本。\r\n\r\n"
            "~~~txt\r\n"
            "hello\r\n"
            "~~~\r\n\r\n"
            "末尾段落。\r\n"
        )
        baseline = (
            "# 标题\n\n"
            "- 项目一\n"
            "- 项目二\n\n"
            "这是 *强调* 文本。\n\n"
            "```txt\n"
            "hello\n"
            "```\n\n"
            "末尾段落。\n"
        )
        edited = baseline.replace("末尾段落。", "末尾已编辑。")
        saved = preserve_untouched_formatting(disk, edited, editor_baseline=baseline)
        self.assertEqual(saved, disk.replace("末尾段落。", "末尾已编辑。"))

        # Block insertion preserves surrounding untouched blocks and CRLF.
        inserted = baseline.replace("末尾段落。", "插入的新段落。\n\n末尾段落。")
        saved_ins = preserve_untouched_formatting(disk, inserted, editor_baseline=baseline)
        self.assertEqual(
            saved_ins,
            disk.replace("末尾段落。", "插入的新段落。\r\n\r\n末尾段落。"),
        )

        # Block deletion preserves remaining untouched blocks.
        deleted = baseline.replace("这是 *强调* 文本。\n\n", "")
        saved_del = preserve_untouched_formatting(disk, deleted, editor_baseline=baseline)
        self.assertIn("* 项目一\r\n* 项目二", saved_del)
        self.assertIn("~~~txt\r\nhello\r\n~~~", saved_del)
        self.assertNotIn("强调", saved_del)

        # Intentional SV-mode blank-line / formatting edit is respected.
        disk_sv = "# A\n| K | V |\n| --- | --- |\n| 1 | 2 |\n"
        base_sv = disk_sv
        edited_sv = "# A\n\n| K | V  |\n| - | -- |\n| 1 | 2  |\n"
        self.assertEqual(
            preserve_untouched_formatting(disk_sv, edited_sv, editor_baseline=base_sv),
            edited_sv,
        )


if __name__ == "__main__":
    unittest.main()
