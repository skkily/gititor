"""Markdown top-level block parser and semantic block-level diff engine."""

from __future__ import annotations

import difflib
import re
from typing import Any

from app.git_service import count_line_diff

FENCE_OPEN_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})([^\r\n]*)$")
INDENTED_FENCE_OPEN_RE = re.compile(r"^([ \t]*)(`{3,}|~{3,})([^\r\n]*)$")
HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*)$")
TABLE_SEP_RE = re.compile(r"^\s*\|?(\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$")
TABLE_SINGLE_SEP_RE = re.compile(r"^\s*\|\s*:?-{3,}:?\s*\|\s*$")
THEMATIC_BREAK_RE = re.compile(r"^[ \t]{0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$")
UNORDERED_LIST_RE = re.compile(r"^([ ]{0,3})([-*+])([ \t]+|$)")
ORDERED_LIST_RE = re.compile(r"^([ ]{0,3})(\d{1,9})([.)])([ \t]+|$)")
BLOCKQUOTE_RE = re.compile(r"^[ ]{0,3}>")


def _leading_indent(line: str) -> int:
    """Return visual leading indentation width, expanding tabs to multiples of 4."""
    col = 0
    for ch in line:
        if ch == " ":
            col += 1
        elif ch == "\t":
            col += 4 - (col % 4)
        else:
            break
    return col


def _match_list_item(line: str) -> dict[str, Any] | None:
    """Match a top-level Markdown list marker (indent 0..3), excluding thematic breaks."""
    if THEMATIC_BREAK_RE.match(line):
        return None
    um = UNORDERED_LIST_RE.match(line)
    if um:
        return {
            "ordered": False,
            "indent": len(um.group(1)),
            "delim": um.group(2),
            "number": None,
        }
    om = ORDERED_LIST_RE.match(line)
    if om:
        return {
            "ordered": True,
            "indent": len(om.group(1)),
            "delim": om.group(3),
            "number": int(om.group(2)),
        }
    return None


def _is_table_separator(line: str) -> bool:
    return bool(TABLE_SEP_RE.match(line) or TABLE_SINGLE_SEP_RE.match(line))


def _is_fence_close(line: str, fence_char: str, min_len: int) -> bool:
    pattern = rf"^\s{{0,3}}{re.escape(fence_char)}{{{min_len},}}\s*$"
    return bool(re.match(pattern, line))


def split_markdown_blocks(text: str) -> list[dict[str, Any]]:
    """Split Markdown document into ordered semantic top-level blocks.

    Block kinds:
      - heading: ATX headings (# .. ######)
      - mermaid: fenced ```mermaid / ~~~mermaid code blocks
      - code: other fenced code blocks
      - table: GFM pipe tables
      - content: blank-line separated paragraphs, lists, blockquotes, rules
    """
    lines = text.splitlines()
    n = len(lines)
    blocks: list[dict[str, Any]] = []
    heading_context = ""
    ordered_ctx: tuple[int, str, int] | None = None
    i = 0

    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue

        # 1. Fenced code / mermaid block
        fence_match = FENCE_OPEN_RE.match(line)
        if fence_match:
            ordered_ctx = None
            fence = fence_match.group(1)
            info = fence_match.group(2).strip()
            lang = info.split()[0].lower() if info else ""
            fence_char = fence[0]
            fence_len = len(fence)
            start = i
            i += 1
            while i < n and not _is_fence_close(lines[i], fence_char, fence_len):
                i += 1
            if i < n:
                i += 1  # consume closing fence
            kind = "mermaid" if lang == "mermaid" else "code"
            block_text = "\n".join(lines[start:i])
            blocks.append(
                {
                    "kind": kind,
                    "text": block_text,
                    "headingContext": heading_context,
                    "startLine": start + 1,
                    "endLine": i,
                    "listStart": None,
                }
            )
            continue

        # 2. ATX heading
        heading_match = HEADING_RE.match(line)
        if heading_match:
            ordered_ctx = None
            level = len(heading_match.group(1))
            title = heading_match.group(2).strip()
            heading_context = f"{'#' * level} {title}"
            blocks.append(
                {
                    "kind": "heading",
                    "text": line,
                    "headingContext": heading_context,
                    "startLine": i + 1,
                    "endLine": i + 1,
                    "listStart": None,
                }
            )
            i += 1
            continue

        # 3. GFM table (header line with '|' + separator line)
        if "|" in line and i + 1 < n and _is_table_separator(lines[i + 1]):
            ordered_ctx = None
            start = i
            i += 2
            while i < n and lines[i].strip() and "|" in lines[i]:
                if FENCE_OPEN_RE.match(lines[i]) or HEADING_RE.match(lines[i]):
                    break
                i += 1
            blocks.append(
                {
                    "kind": "table",
                    "text": "\n".join(lines[start:i]),
                    "headingContext": heading_context,
                    "startLine": start + 1,
                    "endLine": i,
                    "listStart": None,
                }
            )
            continue

        # 4. Top-level list item (preserves nested lists, multi-line & fenced code inside item)
        item_info = _match_list_item(line)
        if item_info is not None:
            base_indent = item_info["indent"]
            cont_indent = base_indent + 2
            if item_info["ordered"]:
                if ordered_ctx is not None and ordered_ctx[0] == base_indent and ordered_ctx[1] == item_info["delim"]:
                    ordinal = ordered_ctx[2]
                else:
                    ordinal = item_info["number"]
                ordered_ctx = (base_indent, item_info["delim"], ordinal + 1)
                list_start: int | None = ordinal
            else:
                ordered_ctx = None
                list_start = None

            start = i
            i += 1
            in_fence: tuple[str, int] | None = None
            while i < n:
                cur = lines[i]
                if in_fence is not None:
                    i += 1
                    close_re = rf"^[ \t]*{re.escape(in_fence[0])}{{{in_fence[1]},}}[ \t]*$"
                    if re.match(close_re, cur):
                        in_fence = None
                    continue

                if not cur.strip():
                    k = i + 1
                    while k < n and not lines[k].strip():
                        k += 1
                    if k < n and _leading_indent(lines[k]) >= cont_indent:
                        i = k
                        continue
                    break

                cur_indent = _leading_indent(cur)
                if cur_indent >= cont_indent:
                    fm = INDENTED_FENCE_OPEN_RE.match(cur)
                    if fm:
                        fence = fm.group(2)
                        in_fence = (fence[0], len(fence))
                    i += 1
                    continue

                if (
                    FENCE_OPEN_RE.match(cur)
                    or HEADING_RE.match(cur)
                    or THEMATIC_BREAK_RE.match(cur)
                    or BLOCKQUOTE_RE.match(cur)
                    or ("|" in cur and i + 1 < n and _is_table_separator(lines[i + 1]))
                ):
                    break

                next_item = _match_list_item(cur)
                if next_item is not None and next_item["indent"] <= base_indent:
                    break

                i += 1

            blocks.append(
                {
                    "kind": "content",
                    "text": "\n".join(lines[start:i]),
                    "headingContext": heading_context,
                    "startLine": start + 1,
                    "endLine": i,
                    "listStart": list_start,
                }
            )
            continue

        # 5. General blank-line separated content (paragraphs, blockquotes, hr)
        ordered_ctx = None
        is_bq = bool(BLOCKQUOTE_RE.match(line))
        start = i
        i += 1
        while i < n and lines[i].strip():
            if FENCE_OPEN_RE.match(lines[i]) or HEADING_RE.match(lines[i]):
                break
            if "|" in lines[i] and i + 1 < n and _is_table_separator(lines[i + 1]):
                break
            if not is_bq:
                next_item = _match_list_item(lines[i])
                if next_item is not None and (not next_item["ordered"] or next_item["number"] == 1):
                    break
            i += 1
        blocks.append(
            {
                "kind": "content",
                "text": "\n".join(lines[start:i]),
                "headingContext": heading_context,
                "startLine": start + 1,
                "endLine": i,
                "listStart": None,
            }
        )

    return blocks


def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def _run_text(blocks: list[dict[str, Any]], lines: list[str]) -> str:
    """Keep the original Markdown spacing between consecutive blocks."""
    return "\n".join(lines[blocks[0]["startLine"] - 1 : blocks[-1]["endLine"]])


def _block_run(
    status: str,
    blocks: list[dict[str, Any]],
    new_lines: list[str],
    *,
    old_text: str = "",
    old_start_line: int | None = None,
    old_list_start: int | None = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "kind": blocks[0]["kind"] if len(blocks) == 1 else "group",
        "headingContext": blocks[0]["headingContext"],
        "oldText": old_text,
        "newText": _run_text(blocks, new_lines),
        "oldStartLine": old_start_line,
        "newStartLine": blocks[0]["startLine"],
        "oldListStart": old_list_start,
        "newListStart": blocks[0].get("listStart"),
    }


def _pair_replace_blocks(
    old_slice: list[dict[str, Any]],
    new_slice: list[dict[str, Any]],
    new_lines: list[str],
) -> list[dict[str, Any]]:
    """Pair replaced blocks intelligently by kind and textual similarity."""
    len_new = len(new_slice)

    # Candidate pairs restricted to identical kind.
    candidates: list[tuple[float, int, int]] = []
    for oi, ob in enumerate(old_slice):
        for ni, nb in enumerate(new_slice):
            if ob["kind"] != nb["kind"]:
                continue
            ratio = _similarity(ob["text"], nb["text"])
            # For structured blocks (mermaid/table/code), prefer pairing same-kind blocks even if heavily edited.
            threshold = 0.05 if ob["kind"] in ("mermaid", "table", "code") else 0.18
            if ratio >= threshold:
                candidates.append((ratio, oi, ni))

    # Greedy descending similarity while preserving relative order roughly.
    candidates.sort(key=lambda item: item[0], reverse=True)
    old_to_new: dict[int, int] = {}
    used_new: set[int] = set()
    for _, oi, ni in candidates:
        if oi in old_to_new or ni in used_new:
            continue
        # Ensure crossing matches are avoided so output order remains intuitive.
        crossing = any(
            (ex_o < oi and ex_n > ni) or (ex_o > oi and ex_n < ni)
            for ex_o, ex_n in old_to_new.items()
        )
        if crossing:
            continue
        old_to_new[oi] = ni
        used_new.add(ni)

    emitted: list[dict[str, Any]] = []
    ni_cursor = 0
    for oi, ob in enumerate(old_slice):
        if oi in old_to_new:
            target_ni = old_to_new[oi]
            # Matches never cross, so the entire gap is one insertion.
            if ni_cursor < target_ni:
                emitted.append(_block_run("added", new_slice[ni_cursor:target_ni], new_lines))
            nb = new_slice[target_ni]
            emitted.append(
                {
                    "status": "modified",
                    "kind": nb["kind"],
                    "headingContext": nb["headingContext"] or ob["headingContext"],
                    "oldText": ob["text"],
                    "newText": nb["text"],
                    "oldStartLine": ob["startLine"],
                    "newStartLine": nb["startLine"],
                    "oldListStart": ob.get("listStart"),
                    "newListStart": nb.get("listStart"),
                }
            )
            ni_cursor = target_ni + 1
        else:
            emitted.append(
                {
                    "status": "removed",
                    "kind": ob["kind"],
                    "headingContext": ob["headingContext"],
                    "oldText": ob["text"],
                    "newText": "",
                    "oldStartLine": ob["startLine"],
                    "newStartLine": None,
                    "oldListStart": ob.get("listStart"),
                    "newListStart": None,
                }
            )

    if ni_cursor < len_new:
        emitted.append(_block_run("added", new_slice[ni_cursor:], new_lines))

    return emitted


def _normalize_sep_cell(cell: str) -> str:
    stripped = cell.strip()
    if stripped.startswith(":") and stripped.endswith(":"):
        return ":---:"
    if stripped.startswith(":"):
        return ":---"
    if stripped.endswith(":"):
        return "---:"
    return "---"


def _normalize_table_for_diff(text: str) -> str:
    raw_lines = [ln for ln in text.replace("\r\n", "\n").splitlines() if ln.strip()]
    norm_rows: list[str] = []
    for idx, line in enumerate(raw_lines):
        s = line.strip()
        if s.startswith("|"):
            s = s[1:]
        if s.endswith("|"):
            s = s[:-1]
        cells = [c.strip() for c in s.split("|")]
        if idx == 1:
            cells = [_normalize_sep_cell(c) for c in cells]
        norm_rows.append("| " + " | ".join(cells) + " |")
    return "\n".join(norm_rows)


def _normalize_content_for_diff(text: str) -> str:
    norm_lines: list[str] = []
    for line in text.replace("\r\n", "\n").splitlines():
        s = line.rstrip(" \t")
        # Normalize GFM task list checkbox casing and trailing spaces (preserving checked state).
        s = re.sub(
            r"^(\s*[-*+]\s+)\[([ xX])\]\s+",
            lambda m: f"{m.group(1)}[{m.group(2).lower()}] ",
            s,
        )
        # Collapse extra spaces immediately following a list marker.
        s = re.sub(r"^(\s*[-*+])\s+", r"\1 ", s)
        norm_lines.append(s)
    return "\n".join(norm_lines)


def _normalize_heading_for_diff(text: str) -> str:
    s = text.replace("\r\n", "\n").strip()
    # Strip optional closing ATX hashes (e.g., "## Title ##" -> "## Title").
    s = re.sub(r"\s+#+\s*$", "", s)
    return s


def semantic_block_key(block: dict[str, Any]) -> tuple[str, str]:
    """Return a canonical comparison key that ignores harmless Markdown reformatting."""
    kind = block["kind"]
    text = block["text"]
    if kind == "table":
        return (kind, _normalize_table_for_diff(text))
    if kind == "content":
        return (kind, _normalize_content_for_diff(text))
    if kind == "heading":
        return (kind, _normalize_heading_for_diff(text))
    return (kind, text.replace("\r\n", "\n").strip())


def preserve_untouched_formatting(old_text: str, new_text: str) -> str:
    """Restore original raw formatting of semantically unchanged blocks.

    Prevents WYSIWYG/IR editors (like Vditor/Lute) from creating noisy git diffs
    on untouched tables (padding/dashes) or task lists (`- [X]  `).
    """
    if not old_text or old_text == new_text:
        return new_text

    old_blocks = split_markdown_blocks(old_text)
    new_blocks = split_markdown_blocks(new_text)
    if not old_blocks or not new_blocks:
        return new_text

    old_keys = [semantic_block_key(b) for b in old_blocks]
    new_keys = [semantic_block_key(b) for b in new_blocks]

    matcher = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False)
    replacements: list[tuple[int, int, str]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            continue
        for offset in range(i2 - i1):
            ob = old_blocks[i1 + offset]
            nb = new_blocks[j1 + offset]
            if nb["text"] != ob["text"]:
                replacements.append((nb["startLine"] - 1, nb["endLine"], ob["text"]))

    if not replacements:
        return new_text

    nl = "\r\n" if "\r\n" in new_text else "\n"
    new_lines = new_text.splitlines(keepends=True)

    # Apply replacements in reverse order so earlier indices remain valid.
    for start_idx, end_idx, old_block_text in reversed(replacements):
        if start_idx < 0 or end_idx > len(new_lines):
            continue
        slice_had_trailing_nl = new_lines[end_idx - 1].endswith(("\n", "\r"))
        old_raw_lines = old_block_text.replace("\r\n", "\n").splitlines()
        new_slice: list[str] = []
        for li, raw_line in enumerate(old_raw_lines):
            is_last = li == len(old_raw_lines) - 1
            if not is_last or slice_had_trailing_nl:
                new_slice.append(raw_line + nl)
            else:
                new_slice.append(raw_line)
        new_lines[start_idx:end_idx] = new_slice

    return "".join(new_lines)


def compute_block_diff(old_text: str, new_text: str) -> dict[str, Any]:
    """Compute semantic block-level diff suitable for rich Visual Diff rendering."""
    new_blocks = split_markdown_blocks(new_text)
    new_lines = new_text.splitlines()
    if old_text == new_text:
        # Avoid quadratic matching on long documents with repeated paragraphs.
        old_blocks, old_lines = new_blocks, new_lines
        n = len(new_blocks)
        opcodes = [("equal", 0, n, 0, n)] if n else []
    else:
        old_blocks = split_markdown_blocks(old_text)
        old_lines = old_text.splitlines()
        old_keys = [semantic_block_key(b) for b in old_blocks]
        new_keys = [semantic_block_key(b) for b in new_blocks]
        opcodes = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False).get_opcodes()

    diff_blocks: list[dict[str, Any]] = []

    for tag, i1, i2, j1, j2 in opcodes:
        if tag == "equal":
            diff_blocks.append(
                _block_run(
                    "unchanged", new_blocks[j1:j2], new_lines,
                    old_text=_run_text(old_blocks[i1:i2], old_lines),
                    old_start_line=old_blocks[i1]["startLine"],
                    old_list_start=old_blocks[i1].get("listStart"),
                )
            )
        elif tag == "insert":
            diff_blocks.append(_block_run("added", new_blocks[j1:j2], new_lines))
        elif tag == "delete":
            for ob in old_blocks[i1:i2]:
                diff_blocks.append(
                    {
                        "status": "removed",
                        "kind": ob["kind"],
                        "headingContext": ob["headingContext"],
                        "oldText": ob["text"],
                        "newText": "",
                        "oldStartLine": ob["startLine"],
                        "newStartLine": None,
                        "oldListStart": ob.get("listStart"),
                        "newListStart": None,
                    }
                )
        elif tag == "replace":
            diff_blocks.extend(_pair_replace_blocks(old_blocks[i1:i2], new_blocks[j1:j2], new_lines))

    added_blocks = 0
    removed_blocks = 0
    modified_blocks = 0
    for idx, blk in enumerate(diff_blocks):
        blk["id"] = f"b-{idx}"
        if blk["status"] == "added":
            added_blocks += 1
        elif blk["status"] == "removed":
            removed_blocks += 1
        elif blk["status"] == "modified":
            modified_blocks += 1

    added_lines, removed_lines = count_line_diff(old_text, new_text)
    return {
        "stats": {
            "addedBlocks": added_blocks,
            "removedBlocks": removed_blocks,
            "modifiedBlocks": modified_blocks,
            "totalChanges": added_blocks + removed_blocks + modified_blocks,
            "addedLines": added_lines,
            "removedLines": removed_lines,
        },
        "blocks": diff_blocks,
    }
