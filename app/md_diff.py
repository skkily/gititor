"""Markdown top-level block parser and semantic block-level diff engine."""

from __future__ import annotations

import difflib
import re
from typing import Any

from app.git_service import count_line_diff

FENCE_OPEN_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})([^\r\n]*)$")
INDENTED_FENCE_OPEN_RE = re.compile(r"^([ \t]*)(`{3,}|~{3,})([^\r\n]*)$")
HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*)$")
TABLE_SEP_RE = re.compile(r"^\s*\|?(\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$")
TABLE_SINGLE_SEP_RE = re.compile(r"^\s*\|\s*:?-+:?\s*\|\s*$")
TOC_MARKER_RE = re.compile(r"^\s*\[toc\]\s*$", re.IGNORECASE)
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


def _split_table_cells(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return re.split(r"(?<!\\)\|", s)


def _is_table_separator(line: str) -> bool:
    return bool(TABLE_SEP_RE.match(line) or TABLE_SINGLE_SEP_RE.match(line))


def _is_table_start(header_line: str, sep_line: str) -> bool:
    return (
        "|" in header_line
        and _is_table_separator(sep_line)
        and len(_split_table_cells(header_line)) == len(_split_table_cells(sep_line))
    )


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

        # 3. GFM table (header line with '|' + matching separator line)
        if i + 1 < n and _is_table_start(line, lines[i + 1]):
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
                    or (i + 1 < n and _is_table_start(cur, lines[i + 1]))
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
            if i + 1 < n and _is_table_start(lines[i], lines[i + 1]):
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


def _normalize_table_row(line: str, is_sep: bool = False) -> str:
    cells = [c.strip() for c in _split_table_cells(line)]
    if is_sep:
        cells = [_normalize_sep_cell(c) for c in cells]
    return "| " + " | ".join(cells) + " |"


def _normalize_table_for_diff(text: str) -> str:
    raw_lines = [ln for ln in text.replace("\r\n", "\n").splitlines() if ln.strip()]
    return "\n".join(
        _normalize_table_row(line, is_sep=(idx == 1))
        for idx, line in enumerate(raw_lines)
    )


def _normalize_content_for_diff(text: str) -> str:
    norm_lines: list[str] = []
    for line in text.replace("\r\n", "\n").splitlines():
        s = line.rstrip(" \t")
        if TOC_MARKER_RE.match(s):
            s = "[toc]"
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


def _split_trailing_eol(s: str) -> tuple[str, str]:
    if s.endswith("\r\n"):
        return s[:-2], "\r\n"
    if s.endswith(("\n", "\r")):
        return s[:-1], s[-1]
    return s, ""


def _match_eol(text: str, nl: str) -> str:
    if nl == "\r\n":
        return text.replace("\r\n", "\n").replace("\n", "\r\n")
    return text


def _decompose_blocks(text: str) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Decompose text into (blocks, bodies, gaps) that concatenate back byte-for-byte."""
    blocks = split_markdown_blocks(text)
    if not blocks:
        return [], [], [text]
    lines = text.splitlines(keepends=True)
    bodies: list[str] = []
    gaps: list[str] = []
    prev_end = 0
    prev_eol = ""
    for b in blocks:
        start = b["startLine"] - 1
        end = b["endLine"]
        gaps.append(prev_eol + "".join(lines[prev_end:start]))
        last_body, last_eol = _split_trailing_eol(lines[end - 1])
        bodies.append("".join(lines[start : end - 1]) + last_body)
        prev_end = end
        prev_eol = last_eol
    gaps.append(prev_eol + "".join(lines[prev_end:]))
    return blocks, bodies, gaps


def _preserve_table_rows(old_table: str, new_table: str, nl: str) -> str:
    """Keep untouched header, separator, and body rows verbatim when editing a table."""
    old_lines = old_table.replace("\r\n", "\n").splitlines()
    new_lines = new_table.replace("\r\n", "\n").splitlines()
    if len(old_lines) < 2 or len(new_lines) < 2:
        return _match_eol(new_table, nl)
    if len(_split_table_cells(old_lines[0])) != len(_split_table_cells(new_lines[0])):
        return _match_eol(new_table, nl)

    out: list[str] = []
    if _normalize_table_row(old_lines[0]) == _normalize_table_row(new_lines[0]):
        out.append(old_lines[0])
    else:
        out.append(new_lines[0])

    if _normalize_table_row(old_lines[1], is_sep=True) == _normalize_table_row(new_lines[1], is_sep=True):
        out.append(old_lines[1])
    else:
        out.append(new_lines[1])

    old_body = old_lines[2:]
    new_body = new_lines[2:]
    old_keys = [_normalize_table_row(ln) for ln in old_body]
    new_keys = [_normalize_table_row(ln) for ln in new_body]
    matcher = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            out.extend(old_body[i1:i2])
        elif tag in ("insert", "replace"):
            out.extend(new_body[j1:j2])
    return nl.join(out)


def _preserve_three_way(
    disk_blocks: list[dict[str, Any]],
    disk_bodies: list[str],
    disk_gaps: list[str],
    new_blocks: list[dict[str, Any]],
    new_bodies: list[str],
    new_gaps: list[str],
    base_blocks: list[dict[str, Any]],
    base_bodies: list[str],
    base_gaps: list[str],
    disk_nl: str,
) -> str:
    disk_keys = [semantic_block_key(b) for b in disk_blocks]
    base_keys = [semantic_block_key(b) for b in base_blocks]

    # Step 1: align disk <-> editor baseline semantically (handles Lute reformatting).
    base_to_disk: dict[int, int] = {}
    span_map: dict[tuple[int, int], tuple[int, int]] = {}
    for tag, d1, d2, b1, b2 in difflib.SequenceMatcher(None, disk_keys, base_keys, autojunk=False).get_opcodes():
        if tag == "equal":
            for k in range(b2 - b1):
                base_to_disk[b1 + k] = d1 + k
        elif tag == "replace":
            if (d2 - d1) == (b2 - b1) and all(
                disk_blocks[d1 + k]["kind"] == base_blocks[b1 + k]["kind"] for k in range(b2 - b1)
            ):
                for k in range(b2 - b1):
                    base_to_disk[b1 + k] = d1 + k
            else:
                span_map[(b1, b2)] = (d1, d2)

    # Step 2: align editor baseline <-> saved text exactly (same Vditor/Lute instance).
    new_origin: list[tuple[str, int | None]] = [("inserted", None)] * len(new_blocks)
    for tag, b1, b2, n1, n2 in difflib.SequenceMatcher(None, base_bodies, new_bodies, autojunk=False).get_opcodes():
        if tag == "equal":
            for k in range(n2 - n1):
                new_origin[n1 + k] = ("equal", b1 + k)
        elif tag == "replace":
            if (b2 - b1) == (n2 - n1):
                for k in range(n2 - n1):
                    if base_blocks[b1 + k]["kind"] == new_blocks[n1 + k]["kind"]:
                        new_origin[n1 + k] = ("modified", b1 + k)
                    else:
                        new_origin[n1 + k] = ("edited", None)
            elif (b2 - b1) == 1:
                best_ratio = 0.0
                best_idx: int | None = None
                target_kind = base_blocks[b1]["kind"]
                for n_idx in range(n1, n2):
                    if new_blocks[n_idx]["kind"] != target_kind:
                        continue
                    ratio = _similarity(base_bodies[b1], new_bodies[n_idx])
                    if ratio >= 0.25 and ratio > best_ratio:
                        best_ratio = ratio
                        best_idx = n_idx
                for n_idx in range(n1, n2):
                    if n_idx == best_idx:
                        new_origin[n_idx] = ("modified", b1)
                    else:
                        new_origin[n_idx] = ("edited", None)
            else:
                for n_idx in range(n1, n2):
                    new_origin[n_idx] = ("edited", None)

    # Step 3: assemble preserved segments (including intact split/merged spans).
    span_by_start = {b1: (b2, d1, d2) for (b1, b2), (d1, d2) in span_map.items()}
    # Tuple: (body, n_start, first_base, last_base, first_disk, last_disk)
    segments: list[tuple[str, int, int | None, int | None, int | None, int | None]] = []
    n_idx = 0
    while n_idx < len(new_blocks):
        status, b_idx = new_origin[n_idx]
        if status == "equal" and b_idx in span_by_start:
            b2, d1, d2 = span_by_start[b_idx]
            span_len = b2 - b_idx
            if n_idx + span_len <= len(new_blocks):
                all_equal = all(new_origin[n_idx + k] == ("equal", b_idx + k) for k in range(span_len))
                all_gaps = all(new_gaps[n_idx + k] == base_gaps[b_idx + k] for k in range(1, span_len))
                if all_equal and all_gaps:
                    span_parts = [disk_bodies[d1]]
                    for dk in range(d1 + 1, d2):
                        span_parts.append(disk_gaps[dk])
                        span_parts.append(disk_bodies[dk])
                    segments.append(("".join(span_parts), n_idx, b_idx, b2 - 1, d1, d2 - 1))
                    n_idx += span_len
                    continue

        d_idx = base_to_disk.get(b_idx) if b_idx is not None else None
        if status == "equal" and d_idx is not None:
            body = disk_bodies[d_idx]
        elif (
            status == "modified"
            and b_idx is not None
            and d_idx is not None
            and disk_blocks[d_idx]["kind"] == "table"
            and new_blocks[n_idx]["kind"] == "table"
            and _normalize_table_for_diff(base_bodies[b_idx]) != _normalize_table_for_diff(new_bodies[n_idx])
        ):
            body = _preserve_table_rows(disk_bodies[d_idx], new_bodies[n_idx], disk_nl)
        else:
            body = _match_eol(new_bodies[n_idx], disk_nl)
        segments.append((body, n_idx, b_idx, b_idx, d_idx, d_idx))
        n_idx += 1

    # Step 4: reconstruct text with gap preservation.
    parts: list[str] = []
    if segments[0][2] == 0 and segments[0][4] == 0 and new_gaps[0] == base_gaps[0]:
        parts.append(disk_gaps[0])
    else:
        parts.append(_match_eol(new_gaps[0], disk_nl))

    for s_idx, seg in enumerate(segments):
        if s_idx > 0:
            prev = segments[s_idx - 1]
            ng_idx = seg[1]
            if (
                prev[3] is not None
                and seg[2] == prev[3] + 1
                and prev[5] is not None
                and seg[4] == prev[5] + 1
                and new_gaps[ng_idx] == base_gaps[seg[2]]
            ):
                parts.append(disk_gaps[seg[4]])
            else:
                parts.append(_match_eol(new_gaps[ng_idx], disk_nl))
        parts.append(seg[0])

    last = segments[-1]
    if (
        last[3] == len(base_blocks) - 1
        and last[5] == len(disk_blocks) - 1
        and new_gaps[len(new_blocks)] == base_gaps[len(base_blocks)]
    ):
        parts.append(disk_gaps[len(disk_blocks)])
    else:
        parts.append(_match_eol(new_gaps[len(new_blocks)], disk_nl))

    return "".join(parts)


def preserve_untouched_formatting(
    old_text: str,
    new_text: str,
    editor_baseline: str | None = None,
) -> str:
    """Restore original raw formatting of semantically unchanged blocks and gaps.

    When editor_baseline is provided (the exact editor serialization before user edits),
    uses 3-way preservation so arbitrary editor rewrites on untouched blocks and
    inter-block blank lines never pollute git diff.
    """
    if not old_text or old_text == new_text:
        return new_text
    if editor_baseline is not None and new_text == editor_baseline:
        return old_text

    disk_blocks, disk_bodies, disk_gaps = _decompose_blocks(old_text)
    new_blocks, new_bodies, new_gaps = _decompose_blocks(new_text)
    if not disk_blocks or not new_blocks:
        return new_text

    disk_nl = "\r\n" if "\r\n" in old_text else "\n"

    if editor_baseline is not None:
        base_blocks, base_bodies, base_gaps = _decompose_blocks(editor_baseline)
        if base_blocks:
            return _preserve_three_way(
                disk_blocks,
                disk_bodies,
                disk_gaps,
                new_blocks,
                new_bodies,
                new_gaps,
                base_blocks,
                base_bodies,
                base_gaps,
                disk_nl,
            )

    # 2-way fallback when no editor baseline is available.
    disk_keys = [semantic_block_key(b) for b in disk_blocks]
    new_keys = [semantic_block_key(b) for b in new_blocks]
    out_bodies = [_match_eol(body, disk_nl) for body in new_bodies]
    equal_map: dict[int, int] = {}

    for tag, d1, d2, n1, n2 in difflib.SequenceMatcher(None, disk_keys, new_keys, autojunk=False).get_opcodes():
        if tag == "equal":
            for k in range(d2 - d1):
                out_bodies[n1 + k] = disk_bodies[d1 + k]
                equal_map[n1 + k] = d1 + k
        elif (
            tag == "replace"
            and (d2 - d1) == 1
            and (n2 - n1) == 1
            and disk_blocks[d1]["kind"] == "table"
            and new_blocks[n1]["kind"] == "table"
        ):
            out_bodies[n1] = _preserve_table_rows(disk_bodies[d1], new_bodies[n1], disk_nl)

    parts: list[str] = []
    if equal_map.get(0) == 0:
        parts.append(disk_gaps[0])
    else:
        parts.append(_match_eol(new_gaps[0], disk_nl))

    for n_idx, body in enumerate(out_bodies):
        if n_idx > 0:
            prev_d = equal_map.get(n_idx - 1)
            curr_d = equal_map.get(n_idx)
            if prev_d is not None and curr_d == prev_d + 1:
                parts.append(disk_gaps[curr_d])
            else:
                parts.append(_match_eol(new_gaps[n_idx], disk_nl))
        parts.append(body)

    if equal_map.get(len(new_blocks) - 1) == len(disk_blocks) - 1:
        parts.append(disk_gaps[len(disk_blocks)])
    else:
        parts.append(_match_eol(new_gaps[len(new_blocks)], disk_nl))

    return "".join(parts)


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
