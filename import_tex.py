#!/usr/bin/env python3
r"""Import a single LaTeX .tex manuscript (local file or Overleaf MCP) into data/manuscript.json.

Supports two extraction granularities:
  - section (default): one review item per top-level \section (if it has no \subsection)
    or one item per \subsection, matching the Three-Pane Studio workflow.
  - paragraph: fine-grained extraction of individual paragraphs and LaTeX environments.

Limitation:
  Multi-file LaTeX directives (\input{...}, \include{...}, \subfile{...}) are NOT
  recursively expanded in v2.0.2. If detected, a warning is printed and each child
  .tex file can be imported individually with `--tex-file <relative/path.tex>`.

Usage examples:
  python3 import_tex.py examples/demo_paper/main.tex --brand "MyPaper" --venue "NeurIPS"
  python3 import_tex.py path/to/main.tex --granularity paragraph --out data/manuscript.json
  python3 import_tex.py --from-overleaf --tex-file main.tex --brand "MyPaper"

Zero third-party dependencies (Python 3.10+ standard library only).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from overleaf_client import OverleafMCPClient

ROOT = Path(__file__).resolve().parent
DEFAULT_OUT = ROOT / "data" / "manuscript.json"

ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII"]


def sha12(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def slugify(text: str, fallback: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return s[:28] or fallback


def strip_tex_braces(text: str) -> str:
    s = re.sub(r"\\[a-zA-Z]+\*?\{([^}]*)\}", r"\1", text)
    s = s.replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", s).strip()


def extract_title(tex: str) -> str:
    m = re.search(r"\\title(?:\[[^\]]*\])?\{((?:[^{}]|\{[^{}]*\})+)\}", tex, re.S)
    return strip_tex_braces(m.group(1)) if m else "Untitled LaTeX Manuscript"


def detect_external_inputs(tex: str) -> list[str]:
    """Detect non-comment \\input{...}, \\include{...}, or \\subfile{...} references."""
    found: list[str] = []
    for line in tex.splitlines():
        code = re.split(r"(?<!\\)%", line, maxsplit=1)[0]
        for m in re.finditer(r"\\(?:input|include|subfile)\{([^}]+)\}", code):
            target = m.group(1).strip()
            if target and target not in found:
                found.append(target)
    return found


def is_meaningful_block(block: str, min_chars: int) -> bool:
    lines = [ln for ln in block.splitlines() if not ln.lstrip().startswith("%")]
    clean = "\n".join(lines).strip()
    if len(clean) < min_chars:
        return False
    if re.fullmatch(
        r"(?:\\(?:label|bibliography|bibliographystyle|newpage|clearpage|vspace|hspace|noindent|centering|maketitle|IEEEpeerreviewmaketitle)\b[^\n]*\s*)+",
        clean,
    ):
        return False
    return True


def trim_blank_edges(chunk: str, start_offset: int, full_tex: str) -> tuple[str, int, int]:
    """Strip leading and trailing blank lines while keeping exact verbatim inner slice and line numbers."""
    lines = chunk.splitlines(keepends=True)
    lo = 0
    hi = len(lines)
    while lo < hi and not lines[lo].strip():
        lo += 1
    while hi > lo and not lines[hi - 1].strip():
        hi -= 1
    if lo >= hi:
        return "", 0, 0
    lead_len = sum(len(x) for x in lines[:lo])
    raw = "".join(lines[lo:hi]).rstrip("\r\n")
    abs_start = start_offset + lead_len
    abs_end = abs_start + len(raw)
    l1 = full_tex.count("\n", 0, abs_start) + 1
    l2 = full_tex.count("\n", 0, max(abs_start, abs_end - 1)) + 1
    return raw, l1, l2


def split_blocks_with_lines(text: str, start_line: int) -> list[tuple[str, int, int]]:
    """Split LaTeX chunk into paragraph/environment blocks preserving exact verbatim text and line numbers."""
    lines = text.splitlines()
    blocks: list[tuple[str, int, int]] = []
    cur: list[str] = []
    cur_start = start_line
    env_depth = 0
    keep_envs = ("itemize", "enumerate", "equation", "align", "figure", "table", "algorithm")

    def flush(end_line: int) -> None:
        nonlocal cur
        while cur and not cur[0].strip():
            cur.pop(0)
        while cur and not cur[-1].strip():
            cur.pop()
        if cur:
            raw = "\n".join(cur)
            blocks.append((raw, cur_start, end_line))
        cur = []

    for offset, ln in enumerate(lines):
        lineno = start_line + offset
        stripped = ln.strip()

        if any(re.search(rf"\\begin\{{{e}\*?\}}", stripped) for e in keep_envs):
            if env_depth == 0 and cur:
                flush(lineno - 1)
                cur_start = lineno
            env_depth += 1

        if env_depth == 0 and not stripped:
            if cur:
                flush(lineno - 1)
            cur_start = lineno + 1
            continue

        if not cur:
            cur_start = lineno
        cur.append(ln)

        if any(re.search(rf"\\end\{{{e}\*?\}}", stripped) for e in keep_envs):
            env_depth = max(0, env_depth - 1)
            if env_depth == 0:
                flush(lineno)
                cur_start = lineno + 1

    if cur:
        flush(start_line + len(lines) - 1)
    return blocks


def parse_manuscript(
    tex_raw: str,
    *,
    brand_name: str,
    target_venue: str,
    tex_file: str,
    granularity: str = "section",
    overleaf_project_id: str = "",
    overleaf_url: str = "",
    min_chars: int = 60,
) -> dict[str, Any]:
    tex = tex_raw.replace("\r\n", "\n")
    paper_title = extract_title(tex)
    external_inputs = detect_external_inputs(tex)

    sections: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    used_ids: set[str] = set()

    def unique_id(base: str) -> str:
        cid = base
        k = 2
        while cid in used_ids:
            cid = f"{base}-{k}"
            k += 1
        used_ids.add(cid)
        return cid

    def line_of(char_idx: int) -> int:
        return tex.count("\n", 0, char_idx) + 1

    zh_placeholder = "（尚未填写中文译文，可点击「校对原稿译文」补充，或在下方英文 LaTeX 三栏中直接修订）"

    # 1. Abstract
    m_abs = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", tex, re.S)
    if m_abs:
        abs_raw, l1, l2 = trim_blank_edges(m_abs.group(1), m_abs.start(1), tex)
        if abs_raw and tex.count(abs_raw) == 1:
            sections.append({
                "id": "abstract",
                "code": "ABS",
                "title": "Abstract",
                "title_zh": "摘要",
                "order": 0,
            })
            items.append({
                "id": unique_id("abs-main"),
                "section": "abstract",
                "code": "Abstract",
                "title": "全文摘要",
                "orig_zh": zh_placeholder,
                "rev_zh": zh_placeholder,
                "orig_en": abs_raw,
                "rev_en": abs_raw,
                "hasProposal": False,
                "changes": [],
                "evidenceNote": "",
                "lineRange": f"L{l1}–L{l2}",
                "origSha": sha12(abs_raw),
            })

    # 2. Top-level \section{...}
    body_end_m = re.search(r"\\end\{document\}", tex)
    body_end = body_end_m.start() if body_end_m else len(tex)
    sec_matches = list(re.finditer(r"\\section\*?\{([^}]+)\}", tex[:body_end]))

    for idx, sm in enumerate(sec_matches):
        sec_title = strip_tex_braces(sm.group(1))
        sec_id = slugify(sec_title, f"sec-{idx + 1}")
        sec_code = ROMAN[idx] if idx < len(ROMAN) else str(idx + 1)
        sec_num = idx + 1
        sections.append({
            "id": sec_id,
            "code": sec_code,
            "title": sec_title,
            "title_zh": sec_title,
            "order": len(sections),
        })

        chunk_start = sm.end()
        chunk_end = sec_matches[idx + 1].start() if idx + 1 < len(sec_matches) else body_end
        chunk = tex[chunk_start:chunk_end]
        bib_m = re.search(r"\\bibliography(?:style)?\{", chunk)
        if bib_m:
            chunk = chunk[: bib_m.start()]

        if granularity == "section":
            sub_matches = list(re.finditer(r"\\subsection\*?\{([^}]+)\}", chunk))
            if not sub_matches:
                raw_sec, l1, l2 = trim_blank_edges(chunk, chunk_start, tex)
                if raw_sec and is_meaningful_block(raw_sec, min_chars) and tex.count(raw_sec) == 1:
                    items.append({
                        "id": unique_id(f"{sec_id}-full"),
                        "section": sec_id,
                        "code": f"{sec_code}. {sec_title[:14]}",
                        "title": f"{sec_code}. {sec_title}",
                        "orig_zh": zh_placeholder,
                        "rev_zh": zh_placeholder,
                        "orig_en": raw_sec,
                        "rev_en": raw_sec,
                        "hasProposal": False,
                        "changes": [],
                        "evidenceNote": "",
                        "lineRange": f"L{l1}–L{l2}",
                        "origSha": sha12(raw_sec),
                    })
            else:
                lead_chunk = chunk[: sub_matches[0].start()]
                lead_raw, l1, l2 = trim_blank_edges(lead_chunk, chunk_start, tex)
                if lead_raw and is_meaningful_block(lead_raw, min_chars) and tex.count(lead_raw) == 1:
                    items.append({
                        "id": unique_id(f"{sec_id}-lead"),
                        "section": sec_id,
                        "code": f"{sec_code} · 0",
                        "title": f"{sec_title}（引语）",
                        "orig_zh": zh_placeholder,
                        "rev_zh": zh_placeholder,
                        "orig_en": lead_raw,
                        "rev_en": lead_raw,
                        "hasProposal": False,
                        "changes": [],
                        "evidenceNote": "",
                        "lineRange": f"L{l1}–L{l2}",
                        "origSha": sha12(lead_raw),
                    })
                for sidx, subm in enumerate(sub_matches):
                    sub_title = strip_tex_braces(subm.group(1))
                    s_start = subm.start()
                    s_end = sub_matches[sidx + 1].start() if sidx + 1 < len(sub_matches) else len(chunk)
                    sub_raw, sl1, sl2 = trim_blank_edges(chunk[s_start:s_end], chunk_start + s_start, tex)
                    if sub_raw and is_meaningful_block(sub_raw, min_chars) and tex.count(sub_raw) == 1:
                        items.append({
                            "id": unique_id(f"{sec_id}-{sidx + 1}"),
                            "section": sec_id,
                            "code": f"{sec_code} · {sec_num}.{sidx + 1}",
                            "title": f"{sec_num}.{sidx + 1} {sub_title}",
                            "orig_zh": zh_placeholder,
                            "rev_zh": zh_placeholder,
                            "orig_en": sub_raw,
                            "rev_en": sub_raw,
                            "hasProposal": False,
                            "changes": [],
                            "evidenceNote": "",
                            "lineRange": f"L{sl1}–L{sl2}",
                            "origSha": sha12(sub_raw),
                        })
        else:
            blocks = split_blocks_with_lines(chunk, line_of(chunk_start))
            p_num = 0
            for raw_block, l1, l2 in blocks:
                if not is_meaningful_block(raw_block, min_chars=min_chars):
                    continue
                if tex.count(raw_block) != 1:
                    continue
                p_num += 1
                short_title = f"第 {p_num} 段"
                sub_m = re.match(r"\\subsection\*?\{([^}]+)\}", raw_block.strip())
                if sub_m:
                    short_title = strip_tex_braces(sub_m.group(1))
                elif "\\begin{figure" in raw_block:
                    short_title = f"图环境 · 块 {p_num}"
                elif "\\begin{table" in raw_block:
                    short_title = f"表环境 · 块 {p_num}"

                items.append({
                    "id": unique_id(f"{sec_id}-p{p_num}"),
                    "section": sec_id,
                    "code": f"{sec_code} · P{p_num}",
                    "title": f"{sec_title} · {short_title}",
                    "orig_zh": zh_placeholder,
                    "rev_zh": zh_placeholder,
                    "orig_en": raw_block,
                    "rev_en": raw_block,
                    "hasProposal": False,
                    "changes": [],
                    "evidenceNote": "",
                    "lineRange": f"L{l1}–L{l2}",
                    "origSha": sha12(raw_block),
                })

    brand_mark = re.sub(r"[^A-Za-z0-9]", "", brand_name)[:2].upper() or "PR"
    result: dict[str, Any] = {
        "schema": "paper-revision-manuscript-v2",
        "brandName": brand_name,
        "brandMark": brand_mark,
        "projectTitle": f"{brand_name} · 论文修改工作台",
        "paperTitle": paper_title,
        "targetVenue": target_venue,
        "overleafProjectId": overleaf_project_id,
        "overleafUrl": overleaf_url,
        "texFile": tex_file,
        "texSha256": hashlib.sha256(tex.encode("utf-8")).hexdigest(),
        "sections": sections,
        "items": items,
    }
    if external_inputs:
        result["externalInputsNotExpanded"] = external_inputs
    return result


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import a single LaTeX .tex file into Paper Revision Studio manuscript.json"
    )
    parser.add_argument(
        "tex_path", nargs="?", type=Path, help="Local path to main.tex (omit if using --from-overleaf)"
    )
    parser.add_argument(
        "--from-overleaf", action="store_true", help="Read .tex directly from configured Overleaf MCP"
    )
    parser.add_argument("--env-file", type=Path, default=None, help="Path to .overleaf.env when using --from-overleaf")
    parser.add_argument("--tex-file", default="main.tex", help="Target .tex filename in Overleaf (default: main.tex)")
    parser.add_argument(
        "--granularity",
        choices=("section", "paragraph"),
        default="section",
        help="Split granularity: section/subsection (default) or paragraph",
    )
    parser.add_argument("--brand", default="MyPaper", help="Short project/paper name shown in topbar")
    parser.add_argument("--venue", default="LaTeX Manuscript", help="Target journal/conference label")
    parser.add_argument("--min-chars", type=int, default=60, help="Minimum characters per extracted block")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output manuscript.json path")
    args = parser.parse_args()

    ol_id = ""
    ol_url = ""
    if args.from_overleaf:
        client = OverleafMCPClient(env_file=args.env_file)
        tex_raw = client.read_file(args.tex_file)
        ol_id = client.project_id
        ol_url = client.project_url
        tex_file = args.tex_file
    elif args.tex_path and args.tex_path.is_file():
        tex_raw = args.tex_path.read_text(encoding="utf-8")
        tex_file = args.tex_file or args.tex_path.name
    else:
        parser.error("Provide a valid local tex_path or pass --from-overleaf.")
        return

    data = parse_manuscript(
        tex_raw,
        brand_name=args.brand,
        target_venue=args.venue,
        tex_file=tex_file,
        granularity=args.granularity,
        overleaf_project_id=ol_id,
        overleaf_url=ol_url,
        min_chars=args.min_chars,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"[import_tex] Wrote {args.out} "
        f"(granularity={args.granularity}, sections={len(data['sections'])}, "
        f"items={len(data['items'])}, title={data['paperTitle']!r})"
    )
    if data.get("externalInputsNotExpanded"):
        refs = ", ".join(data["externalInputsNotExpanded"])
        print(
            f"[import_tex] Warning: detected \\input/\\include/\\subfile directives ({refs}). "
            "Multi-file LaTeX projects are NOT recursively expanded; import individual child .tex files "
            "with --tex-file if needed."
        )


if __name__ == "__main__":
    main()
