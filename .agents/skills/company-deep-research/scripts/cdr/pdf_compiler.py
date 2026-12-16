"""Institutional ReportLab PDF compiler for company-deep-research v2 Markdown reports."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import functools
import io
import os
from pathlib import Path
import re
import threading
from typing import Any, Literal
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, StyleSheet1
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.platypus import (
    CondPageBreak, Flowable, HRFlowable, Image as RLImage, KeepTogether,
    PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

PAGE_WIDTH, PAGE_HEIGHT = letter
LEFT_MARGIN = RIGHT_MARGIN = 0.6 * inch
TOP_MARGIN, BOTTOM_MARGIN = 0.72 * inch, 0.68 * inch
USABLE_WIDTH = PAGE_WIDTH - LEFT_MARGIN - RIGHT_MARGIN

NAVY, TEAL, TEAL_LIGHT = colors.HexColor("#0F2942"), colors.HexColor("#0F766E"), colors.HexColor("#5EEAD4")
CHARCOAL, SLATE = colors.HexColor("#1E293B"), colors.HexColor("#475569")
LIGHT_TINT, TABLE_STRIPE, BORDER_GRAY = colors.HexColor("#F1F5F9"), colors.HexColor("#F8FAFC"), colors.HexColor("#CBD5E1")
AMBER_BG, AMBER_BORDER, AMBER_TEXT, WHITE = colors.HexColor("#FEF3C7"), colors.HexColor("#D97706"), colors.HexColor("#92400E"), colors.white

EPISTEMIC_BADGE_TEXT = "PURE COMPANY ANATOMY: HISTORICAL FACTS, DISCLOSED COMMITMENTS & STRUCTURAL MECHANICS ONLY"
FOOTER_DISCLAIMER_TEXT = "Historical & Structural Operating Anatomy Only | Zero Forecasts or Investment Advice"

_UNICODE_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("\u2265", ">="), ("\u2264", "<="), ("\u2260", "!="), ("\u2248", "~"),
    ("\u2192", "->"), ("\u2190", "<-"), ("\u2194", "<->"), ("\u21d2", "=>"),
    ("\u2713", "[OK]"), ("\u2714", "[OK]"), ("\u2717", "[X]"), ("\u2718", "[X]"),
    ("\u26a0\ufe0f", "[!]"), ("\u26a0", "[!]"), ("\u2011", "-"), ("\u2212", "-"),
    ("\u00a0", " "), ("\u202f", " "), ("\u200b", ""), ("\ufeff", ""),
)

Align = Literal["left", "center", "right"]


@dataclass(frozen=True)
class HeadingBlock:
    level: int
    text: str


@dataclass(frozen=True)
class ParagraphBlock:
    text: str


@dataclass(frozen=True)
class TableBlock:
    headers: list[str]
    alignments: list[Align]
    rows: list[list[str]]


@dataclass(frozen=True)
class BlockquoteBlock:
    paragraphs: list[str]
    is_warning: bool


@dataclass(frozen=True)
class ListItem:
    indent_level: int
    ordered: bool
    marker: str
    text: str


@dataclass(frozen=True)
class ListBlock:
    items: list[ListItem]


@dataclass(frozen=True)
class CodeBlock:
    language: str
    lines: list[str]


@dataclass(frozen=True)
class RuleBlock:
    pass


@dataclass(frozen=True)
class ImageBlock:
    alt_text: str
    path: str


MarkdownBlock = HeadingBlock | ParagraphBlock | TableBlock | BlockquoteBlock | ListBlock | CodeBlock | RuleBlock | ImageBlock

_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_MD_LINK_RE = re.compile(r"\[([^\[\]\n]+?)\]\(([^()\s]+?)\)")
_NUM_CIT_RE = re.compile(r"(?<!\!)\[(\d+(?:\s*[-,]\s*\d+)*)\](?!\s*(?:\((?:https?://|file://|#)|:\s*(?:https?://|file://|#)))")
_VERBOSE_CIT_RE = re.compile(
    r"(?<!\!)\[(?!\!)([^\]\n]{4,160})\](?!\s*(?:\((?:https?://|file://|#)|:\s*(?:https?://|file://|#)))"
)
_NON_CIT_TAGS = frozenset({
    "basis", "ok", "x", "n/a", "na", "tbd", "fy", "ltm", "ttm", "ytd",
    "q1", "q2", "q3", "q4", "h1", "h2", "unaudited", "audited",
})
_SOURCES_HEADING_RE = re.compile(r"^(?:sources|references|source\s+registry|bibliography|works\s+cited)\b", re.I)
_SOURCE_REF_CELL_RE = re.compile(r"^\s*\[?(\d+)\]?\.?\s*$")
_SOURCE_ITEM_PREFIX_RE = re.compile(r"^\s*(?:\[(\d+)\]|(\d+)\.)\s+")
_PILLAR_PREFIX_RE = re.compile(r"^(Pillar\s+\d+)\s*[:.\-]\s*(.+)$", re.I)
_EMPH_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\*\*\*(?=\S)(.+?)(?<=\S)\*\*\*"), r"<b><i>\1</i></b>"),
    (re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*"), r"<b>\1</b>"),
    (re.compile(r"(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)"), r"<b>\1</b>"),
    (re.compile(r"(?<!\*)\*(?!\*|\s)(.+?)(?<!\s)\*(?!\*)"), r"<i>\1</i>"),
    (re.compile(r"(?<!\w)_(?!_|\s)(.+?)(?<!\s)_(?!\w)"), r"<i>\1</i>"),
)
_STRIP_MD_RE = re.compile(r"`([^`]+)`|\[([^\]]+)\]\([^)]+\)|\*\*\*|\*\*|\*")
_ALERT_TAG_RE = re.compile(r"^\s*\[!(WARNING|IMPORTANT|CAUTION|NOTE|TIP)\]\s*", re.I)
_WARN_CALLOUT_RE = re.compile(r"\[!(WARNING|IMPORTANT|CAUTION)\]|\bblind[\s-]*spot\b|\bzone[\s-]?d\b|\bwarning\s*:", re.I)
_HEADING_RE = re.compile(r"^\s*(#{1,6})\s+(.+?)\s*#*\s*$")
_HR_RE = re.compile(r"^\s*(?:[-*_]\s*){3,}$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*(\S*)\s*$")
_QUOTE_RE = re.compile(r"^\s*>\s?(.*)$")
_UL_RE = re.compile(r"^(\s*)([-*+])\s+(.*)$")
_OL_RE = re.compile(r"^(\s*)(\d+[\.\)])\s+(.*)$")
_SEP_CELL_RE = re.compile(r"^:?-{2,}:?$")
_IMAGE_RE = re.compile(r"^!\[(?P<alt>[^\]]*)\]\((?P<path>[^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)\s*$")


def sanitize_text_for_pdf(text: str) -> str:
    """Normalize Unicode glyphs outside standard PDF WinAnsiEncoding."""
    out = text
    for src, dst in _UNICODE_REPLACEMENTS:
        if src in out:
            out = out.replace(src, dst)
    return "".join(ch if (ch in "\n\t" or ord(ch) >= 32) else " " for ch in out)


def convert_verbose_citations_to_numbered(markdown_text: str) -> str:
    """Convert verbose inline [Source A; Source B] citations to [1, 2] and append a ## Sources table.

    Returns the input unchanged when a ## Sources / ## References heading already exists or no
    verbose inline citations are detected. Preserves fenced code blocks, inline code spans,
    Markdown links, standalone image lines, GitHub alerts, and short structural tags like [Basis].
    """
    lines = markdown_text.splitlines()
    in_fence, fence_ch = False, ""
    for ln in lines:
        if fm := _FENCE_RE.match(ln):
            ch = fm.group(1)[0]
            in_fence, fence_ch = (True, ch) if not in_fence else ((False, "") if ch == fence_ch else (True, fence_ch))
            continue
        if not in_fence and (hm := _HEADING_RE.match(ln)) and len(hm.group(1)) == 2 and _SOURCES_HEADING_RE.match(hm.group(2).strip()):
            return markdown_text

    sources: list[str] = []
    source_idx: dict[str, int] = {}

    def _register(label: str) -> int:
        clean = re.sub(r"\s+", " ", label).strip()
        key = clean.lower()
        if key not in source_idx:
            sources.append(clean)
            source_idx[key] = len(sources)
        return source_idx[key]

    out_lines: list[str] = []
    in_fence, fence_ch = False, ""
    converted = False
    for ln in lines:
        if fm := _FENCE_RE.match(ln):
            ch = fm.group(1)[0]
            in_fence, fence_ch = (True, ch) if not in_fence else ((False, "") if ch == fence_ch else (True, fence_ch))
            out_lines.append(ln)
            continue
        if in_fence or _IMAGE_RE.match(ln.strip()) or _HEADING_RE.match(ln):
            out_lines.append(ln)
            continue

        code_stash: list[str] = []

        def _hide_code(m: re.Match[str]) -> str:
            code_stash.append(m.group(0))
            return f"\x00CODE{len(code_stash) - 1}\x00"

        link_stash: list[str] = []

        def _hide_link(m: re.Match[str]) -> str:
            link_stash.append(m.group(0))
            return f"\x00LINK{len(link_stash) - 1}\x00"

        masked = _MD_LINK_RE.sub(_hide_link, _INLINE_CODE_RE.sub(_hide_code, ln))

        def _repl_cit(m: re.Match[str]) -> str:
            nonlocal converted
            raw = m.group(1).strip()
            if not raw or raw.lower() in _NON_CIT_TAGS or re.fullmatch(r"\d+(?:\s*[-,]\s*\d+)*", raw):
                return m.group(0)
            parts = [p.strip() for p in raw.split(";") if p.strip()]
            if not parts or all(p.lower() in _NON_CIT_TAGS for p in parts):
                return m.group(0)
            ids = sorted({_register(p) for p in parts})
            converted = True
            return "[" + ", ".join(str(i) for i in ids) + "]"

        replaced = _VERBOSE_CIT_RE.sub(_repl_cit, masked)
        for idx, val in enumerate(link_stash):
            replaced = replaced.replace(f"\x00LINK{idx}\x00", val)
        for idx, val in enumerate(code_stash):
            replaced = replaced.replace(f"\x00CODE{idx}\x00", val)
        out_lines.append(replaced)

    if not converted or not sources:
        return markdown_text

    body = "\n".join(out_lines).rstrip()
    escaped_pipe = r"\|"
    table_lines = [
        "",
        "---",
        "",
        "## Sources",
        "",
        "| Ref | Source |",
        "| :---: | :--- |",
        *(f"| [{i}] | {src.replace('|', escaped_pipe)} |" for i, src in enumerate(sources, start=1)),
        "",
    ]
    return body + "\n" + "\n".join(table_lines)


def _apply_emphasis(text: str) -> str:
    for pat, repl in _EMPH_RULES:
        text = pat.sub(repl, text)
    return text


def format_inline_md(
    text: str,
    *,
    code_font_size: float = 8.5,
    on_dark: bool = False,
    on_amber: bool = False,
    active_source_ids: set[int] | None = None,
    link_citations: bool = True,
) -> str:
    """Convert inline Markdown to ReportLab XML safely with guaranteed foreground/background contrast."""
    escaped = xml_escape(sanitize_text_for_pdf(text))
    codes: list[str] = []
    links: list[str] = []
    cits: list[str] = []
    # Explicit high-contrast (WCAG >= 6.9:1) text/background pairs prevent white-on-light text in dark headers.
    if on_dark:
        code_fg, code_bg, link_fg = "#FFFFFF", "#1E3A5F", "#5EEAD4"
    elif on_amber:
        code_fg, code_bg, link_fg = "#78350F", "#FDE68A", "#0F766E"
    else:
        code_fg, code_bg, link_fg = "#0F2942", "#E2E8F0", "#0F766E"

    def _stash_code(m: re.Match[str]) -> str:
        raw_code = m.group(1)
        tag = f'<font name="Courier" size="{code_font_size:.1f}" color="{code_fg}" backColor="{code_bg}">'
        if len(raw_code) >= 14 and "_" in raw_code:
            parts = raw_code.split("_")
            segs = [f"{tag}{p}_</font>" for p in parts[:-1]] + [f"{tag}{parts[-1]}</font>"]
            rendered = '<font size="0.5"> </font>'.join(segs)
        else:
            rendered = f"{tag}{raw_code}</font>"
        codes.append(rendered)
        return f"\x00C{len(codes) - 1}\x00"

    def _stash_link(m: re.Match[str]) -> str:
        url = m.group(2)
        if not url.lower().startswith(("http://", "https://", "mailto:")):
            return m.group(0)
        links.append(f'<a href="{url.replace(chr(34), "&quot;")}" color="{link_fg}"><u>{_apply_emphasis(m.group(1))}</u></a>')
        return f"\x00L{len(links) - 1}\x00"

    def _stash_cit(m: re.Match[str]) -> str:
        assert active_source_ids is not None
        tokens = [tok.strip() for tok in m.group(1).split(",") if tok.strip()]
        rendered_parts: list[str] = []
        matched_any = False
        for tok in tokens:
            if "-" in tok:
                bounds = [b.strip() for b in tok.split("-", 1)]
                if len(bounds) == 2 and bounds[0].isdigit() and bounds[1].isdigit():
                    a, b = int(bounds[0]), int(bounds[1])
                    if a in active_source_ids:
                        matched_any = True
                        pa = f'<link href="#src_{a}" color="{link_fg}">{a}</link>'
                    else:
                        pa = str(a)
                    if b in active_source_ids:
                        matched_any = True
                        pb = f'<link href="#src_{b}" color="{link_fg}">{b}</link>'
                    else:
                        pb = str(b)
                    rendered_parts.append(f"{pa}-{pb}")
                    continue
            if tok.isdigit():
                num = int(tok)
                if num in active_source_ids:
                    matched_any = True
                    rendered_parts.append(f'<link href="#src_{num}" color="{link_fg}">{num}</link>')
                else:
                    rendered_parts.append(tok)
            else:
                rendered_parts.append(tok)
        if not matched_any:
            return m.group(0)
        cits.append(f'<font color="{link_fg}">[' + ",&#160;".join(rendered_parts) + "]</font>")
        return f"\x00R{len(cits) - 1}\x00"

    work = _MD_LINK_RE.sub(_stash_link, _INLINE_CODE_RE.sub(_stash_code, escaped))
    if link_citations and active_source_ids:
        work = _NUM_CIT_RE.sub(_stash_cit, work)
    w = _apply_emphasis(work)
    for i, s in enumerate(cits):
        w = w.replace(f"\x00R{i}\x00", s)
    for i, s in enumerate(links):
        w = w.replace(f"\x00L{i}\x00", s)
    for i, s in enumerate(codes):
        w = w.replace(f"\x00C{i}\x00", s)
    try:
        ET.fromstring(f"<para>{w}</para>")
        return w
    except ET.ParseError:
        return escaped


def _plain_len(cell: str) -> int:
    return len(_STRIP_MD_RE.sub(lambda m: m.group(1) or m.group(2) or "", cell).strip())


def _split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith(r"\|"):
        s = s[:-1]
    cells, buf, i, n = [], [], 0, len(s)
    while i < n:
        if s[i] == "\\" and i + 1 < n and s[i + 1] == "|":
            buf.append("|")
            i += 2
        elif s[i] == "|":
            cells.append("".join(buf).strip())
            buf, i = [], i + 1
        else:
            buf.append(s[i])
            i += 1
    cells.append("".join(buf).strip())
    return cells


def _parse_sep(line: str) -> list[Align] | None:
    if "|" not in line:
        return None
    cells = _split_row(line)
    if not cells or all(not c for c in cells):
        return None
    out: list[Align] = []
    for c in cells:
        k = c.replace(" ", "")
        if not _SEP_CELL_RE.match(k):
            return None
        out.append("center" if k.startswith(":") and k.endswith(":") else ("right" if k.endswith(":") else "left"))
    return out


def _is_block_start(lines: list[str], idx: int) -> bool:
    ln = lines[idx]
    st = ln.strip()
    if not st or any(r.match(ln) for r in (_HEADING_RE, _FENCE_RE, _HR_RE, _QUOTE_RE, _UL_RE, _OL_RE)) or _IMAGE_RE.match(st):
        return True
    return "|" in ln and idx + 1 < len(lines) and _parse_sep(lines[idx + 1]) is not None


def parse_markdown_blocks(markdown_text: str) -> list[MarkdownBlock]:
    lines, blocks = markdown_text.splitlines(), []
    i, n = 0, len(lines)
    while i < n:
        ln, st = lines[i], lines[i].strip()
        if not st:
            i += 1
            continue
        if fm := _FENCE_RE.match(ln):
            ch, fl, lang, code = fm.group(1)[0], len(fm.group(1)), fm.group(2).strip(), []
            i += 1
            while i < n:
                em = _FENCE_RE.match(lines[i])
                if em and em.group(1)[0] == ch and len(em.group(1)) >= fl and not em.group(2):
                    i += 1
                    break
                code.append(lines[i])
                i += 1
            blocks.append(CodeBlock(lang, code))
        elif hm := _HEADING_RE.match(ln):
            blocks.append(HeadingBlock(min(len(hm.group(1)), 4), hm.group(2).strip()))
            i += 1
        elif _HR_RE.match(ln):
            blocks.append(RuleBlock())
            i += 1
        elif im := _IMAGE_RE.match(st):
            blocks.append(ImageBlock(im.group("alt").strip(), im.group("path").strip()))
            i += 1
        elif "|" in ln and i + 1 < n and (aligns := _parse_sep(lines[i + 1])) is not None:
            hdrs = _split_row(ln)
            nc = max(len(hdrs), len(aligns))
            hdrs += [""] * (nc - len(hdrs))
            aligns += ["left"] * (nc - len(aligns))
            rows: list[list[str]] = []
            i += 2
            while i < n and lines[i].strip() and "|" in lines[i] and not (_HEADING_RE.match(lines[i]) or _FENCE_RE.match(lines[i])):
                cs = _split_row(lines[i])
                cs = cs + [""] * (nc - len(cs)) if len(cs) < nc else (cs[: nc - 1] + [" | ".join(cs[nc - 1 :])] if len(cs) > nc else cs)
                rows.append(cs)
                i += 1
            blocks.append(TableBlock(hdrs, aligns, rows))
        elif _QUOTE_RE.match(ln):
            q_raw: list[str] = []
            while i < n and (qm := _QUOTE_RE.match(lines[i])):
                q_raw.append(qm.group(1))
                i += 1
            paras, buf = [], []
            for ql in q_raw:
                qs = ql.strip()
                if not qs:
                    if buf:
                        paras.append(" ".join(buf))
                        buf = []
                elif am := _ALERT_TAG_RE.match(qs):
                    if buf:
                        paras.append(" ".join(buf))
                        buf = []
                    rem = qs[am.end() :].strip()
                    paras.append(f"**{am.group(1).upper()}:** {rem}" if rem else f"**{am.group(1).upper()}**")
                else:
                    buf.append(qs)
            if buf:
                paras.append(" ".join(buf))
            if paras:
                blocks.append(BlockquoteBlock(paras, bool(_WARN_CALLOUT_RE.search("\n".join(q_raw)))))
        elif _UL_RE.match(ln) or _OL_RE.match(ln):
            items: list[ListItem] = []
            while i < n:
                curr = lines[i]
                if not curr.strip():
                    if i + 1 < n and (_UL_RE.match(lines[i + 1]) or _OL_RE.match(lines[i + 1])):
                        i += 1
                        continue
                    break
                if um := _UL_RE.match(curr):
                    items.append(ListItem(min(len(um.group(1).expandtabs(2)) // 2, 3), False, "•", um.group(3).strip()))
                    i += 1
                elif om := _OL_RE.match(curr):
                    mk = om.group(2).rstrip(")")
                    items.append(ListItem(min(len(om.group(1).expandtabs(2)) // 2, 3), True, mk if mk.endswith(".") else f"{mk}.", om.group(3).strip()))
                    i += 1
                elif items and curr.startswith(("  ", "\t")) and not _is_block_start(lines, i):
                    last = items[-1]
                    items[-1] = ListItem(last.indent_level, last.ordered, last.marker, f"{last.text} {curr.strip()}")
                    i += 1
                else:
                    break
            if items:
                blocks.append(ListBlock(items))
        else:
            pl = [st]
            i += 1
            while i < n and not _is_block_start(lines, i):
                pl.append(lines[i].strip())
                i += 1
            blocks.append(ParagraphBlock(" ".join(pl)))
    return blocks


def _fit_pdf_text(text: str, font_name: str, font_size: float, max_width: float) -> str:
    """Truncate text cleanly at a word/separator boundary to fit within max_width points."""
    if not text or pdfmetrics.stringWidth(text, font_name, font_size) <= max_width:
        return text
    ell = "..."
    budget = max_width - pdfmetrics.stringWidth(ell, font_name, font_size)
    if budget <= 0:
        return ell
    words = text.split()
    out = ""
    for w in words:
        cand = f"{out} {w}".strip()
        if pdfmetrics.stringWidth(cand, font_name, font_size) <= budget:
            out = cand
        else:
            break
    if out:
        return out.rstrip(" |,:;-") + ell
    # Single unbreakable token fallback
    cut = text
    while cut and pdfmetrics.stringWidth(cut, font_name, font_size) > budget:
        cut = cut[:-1]
    return (cut or text[:1]) + ell


class NumberedCanvas(pdf_canvas.Canvas):
    """Canvas drawing running headers (page 2+) and Page X of Y footers.

    When ``total_pages`` is supplied (two-pass indexed build), chrome is drawn live in
    ``showPage()`` so every PDF internal link destination and outline points to the exact page.
    """

    def __init__(
        self,
        *args: Any,
        header_title: str = "Founder & CEO Operating Anatomy",
        header_meta: str = "",
        total_pages: int | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._header_title = sanitize_text_for_pdf(header_title)
        self._header_meta = sanitize_text_for_pdf(header_meta)
        self._known_total = total_pages
        self._saved_states: list[dict[str, Any]] = []
        self.total_pages = total_pages or 0

    def showPage(self) -> None:
        if self._known_total is not None:
            self._draw_chrome(self._pageNumber, self._known_total)
            super().showPage()
        else:
            self._saved_states.append(dict(self.__dict__))
            self._startPage()

    def save(self) -> None:
        if self._known_total is not None:
            self.total_pages = self._known_total
            super().save()
            return
        total = len(self._saved_states)
        for idx, state in enumerate(self._saved_states, start=1):
            self.__dict__.update(state)
            self._draw_chrome(idx, total)
            super().showPage()
        self.total_pages = total
        super().save()

    def _draw_chrome(self, page_num: int, page_count: int) -> None:
        self.saveState()
        if page_num >= 2:
            hy = PAGE_HEIGHT - 0.44 * inch
            gap = 14.0
            left_max = USABLE_WIDTH * (0.56 if self._header_meta else 1.0)
            left_txt = _fit_pdf_text(self._header_title, "Helvetica-Bold", 8.0, left_max)
            self.setFont("Helvetica-Bold", 8.0)
            self.setFillColor(NAVY)
            self.drawString(LEFT_MARGIN, hy, left_txt)
            if self._header_meta:
                left_used = pdfmetrics.stringWidth(left_txt, "Helvetica-Bold", 8.0)
                right_max = max(80.0, USABLE_WIDTH - left_used - gap)
                right_txt = _fit_pdf_text(self._header_meta, "Helvetica", 7.3, right_max)
                self.setFont("Helvetica", 7.3)
                self.setFillColor(SLATE)
                self.drawRightString(PAGE_WIDTH - RIGHT_MARGIN, hy, right_txt)
            self.setStrokeColor(BORDER_GRAY)
            self.setLineWidth(0.5)
            self.line(LEFT_MARGIN, hy - 5.5, PAGE_WIDTH - RIGHT_MARGIN, hy - 5.5)

        fy = 0.39 * inch
        self.setStrokeColor(BORDER_GRAY)
        self.setLineWidth(0.5)
        self.line(LEFT_MARGIN, fy + 10.5, PAGE_WIDTH - RIGHT_MARGIN, fy + 10.5)
        self.setFont("Helvetica", 7.3)
        self.setFillColor(SLATE)
        self.drawString(LEFT_MARGIN, fy, FOOTER_DISCLAIMER_TEXT)
        self.setFont("Helvetica-Bold", 7.5)
        self.setFillColor(NAVY)
        self.drawRightString(PAGE_WIDTH - RIGHT_MARGIN, fy, f"Page {page_num} of {page_count}")
        self.restoreState()


class _IndexedDocTemplate(SimpleDocTemplate):
    """SimpleDocTemplate subclass that captures real H2 section page numbers and registers PDF bookmarks."""

    def __init__(self, *args: Any, register_outlines: bool = True, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._register_outlines = register_outlines
        self.section_pages: dict[str, int] = {}

    def afterFlowable(self, flowable: Flowable) -> None:
        anchor = getattr(flowable, "_toc_anchor", None)
        if not anchor:
            return
        self.section_pages[anchor] = int(self.page)
        self.canv.bookmarkPage(anchor)
        if self._register_outlines:
            title = getattr(flowable, "_toc_title", anchor)
            self.canv.addOutlineEntry(sanitize_text_for_pdf(title), anchor, level=0, closed=False)


def _pad(t: float, b: float, l: float, r: float, r0: int = 0, r1: int = -1, c1: int = -1) -> list[tuple[Any, ...]]:
    return [
        ("TOPPADDING", (0, r0), (c1, r1), t), ("BOTTOMPADDING", (0, r0), (c1, r1), b),
        ("LEFTPADDING", (0, r0), (c1, r1), l), ("RIGHTPADDING", (0, r0), (c1, r1), r),
    ]


def _build_styles() -> StyleSheet1:
    sheet = StyleSheet1()
    defs: tuple[tuple[str, str, float, float, Any, dict[str, Any]], ...] = (
        ("Body", "Helvetica", 9.2, 13.2, CHARCOAL, {"spaceAfter": 5.5, "alignment": TA_LEFT}),
        ("MastheadEyebrow", "Helvetica-Bold", 7.5, 10.0, TEAL_LIGHT, {"spaceAfter": 3}),
        ("MastheadTitle", "Helvetica-Bold", 17.5, 21.5, WHITE, {"spaceAfter": 2}),
        ("MastheadSubtitle", "Helvetica", 9.3, 12.5, BORDER_GRAY, {"spaceBefore": 2}),
        ("MastheadMeta", "Helvetica-Bold", 8.0, 11.0, NAVY, {}),
        ("CoverEyebrow", "Helvetica-Bold", 8.2, 11.0, TEAL_LIGHT, {"spaceAfter": 5}),
        ("CoverTitle", "Helvetica-Bold", 21.0, 25.5, WHITE, {"spaceAfter": 4}),
        ("CoverSubtitle", "Helvetica", 10.0, 13.8, BORDER_GRAY, {"spaceBefore": 2}),
        ("CoverMeta", "Helvetica-Bold", 8.3, 11.8, NAVY, {}),
        ("EpistemicBadge", "Helvetica-Bold", 7.6, 10.5, AMBER_TEXT, {}),
        ("EpistemicNote", "Helvetica", 7.8, 10.8, AMBER_TEXT, {"spaceBefore": 2}),
        ("TocHeading", "Helvetica-Bold", 10.5, 13.5, NAVY, {}),
        ("TocSummary", "Helvetica", 8.0, 11.0, SLATE, {"alignment": TA_RIGHT}),
        ("TocHeaderLeft", "Helvetica-Bold", 8.2, 10.8, WHITE, {"alignment": TA_LEFT}),
        ("TocHeaderRight", "Helvetica-Bold", 8.2, 10.8, WHITE, {"alignment": TA_RIGHT}),
        ("TocItem", "Helvetica", 8.8, 11.8, CHARCOAL, {"alignment": TA_LEFT}),
        ("TocPage", "Helvetica-Bold", 8.8, 11.8, NAVY, {"alignment": TA_RIGHT}),
        ("CoverFooterNote", "Helvetica", 8.0, 11.4, SLATE, {}),
        ("H1", "Helvetica-Bold", 13.5, 17.5, NAVY, {"spaceBefore": 12, "spaceAfter": 5, "keepWithNext": True}),
        ("H2Banner", "Helvetica-Bold", 11.8, 15.0, NAVY, {"keepWithNext": True}),
        ("H3", "Helvetica-Bold", 10.3, 13.8, TEAL, {"spaceBefore": 9.5, "spaceAfter": 3.5, "keepWithNext": True}),
        ("H4", "Helvetica-Bold", 9.4, 12.8, NAVY, {"spaceBefore": 7, "spaceAfter": 2.5, "keepWithNext": True}),
        ("QuoteBody", "Helvetica", 8.8, 12.6, CHARCOAL, {}),
        ("QuoteWarningBody", "Helvetica", 8.8, 12.6, AMBER_TEXT, {}),
        ("CodeLine", "Courier", 7.8, 10.4, CHARCOAL, {"splitLongWords": 1}),
        ("ImageCaption", "Helvetica-Oblique", 8.0, 11.0, SLATE, {"alignment": TA_CENTER}),
    )
    for name, fn, fs, lead, col, extra in defs:
        sheet.add(ParagraphStyle(name=name, fontName=fn, fontSize=fs, leading=lead, textColor=col, **({"spaceBefore": 0, "spaceAfter": 0} | extra)))
    return sheet


def _strip_md_plain(text: str) -> str:
    return sanitize_text_for_pdf(_STRIP_MD_RE.sub(lambda m: m.group(1) or m.group(2) or "", text).strip())


def _extract_source_ids(blocks: list[MarkdownBlock]) -> set[int]:
    """Collect every numbered source ID defined inside a trailing ## Sources / ## References section."""
    ids: set[int] = set()
    in_sources = False
    for b in blocks:
        if isinstance(b, HeadingBlock):
            if b.level == 2:
                in_sources = bool(_SOURCES_HEADING_RE.match(b.text.strip()))
            continue
        if not in_sources:
            continue
        if isinstance(b, TableBlock):
            for row in b.rows:
                if row and (m := _SOURCE_REF_CELL_RE.match(row[0])):
                    ids.add(int(m.group(1)))
        elif isinstance(b, ListBlock):
            for it in b.items:
                if it.ordered and (mm := re.match(r"^(\d+)", it.marker.strip())):
                    ids.add(int(mm.group(1)))
                elif pm := _SOURCE_ITEM_PREFIX_RE.match(it.text):
                    ids.add(int(pm.group(1) or pm.group(2)))
        elif isinstance(b, ParagraphBlock):
            if pm := _SOURCE_ITEM_PREFIX_RE.match(b.text):
                ids.add(int(pm.group(1) or pm.group(2)))
    return ids


def _build_masthead(
    styles: StyleSheet1, *, company_display: str, subtitle: str | None,
    jurisdiction: str | None, archetype: str | None, as_of_date: str | None,
) -> list[Flowable]:
    hero: list[Flowable] = [
        Paragraph("FOUNDER &amp; CEO OPERATING ANATOMY BRIEFING", styles["MastheadEyebrow"]),
        Paragraph(format_inline_md(company_display, on_dark=True), styles["MastheadTitle"]),
    ]
    if subtitle:
        hero.append(Paragraph(format_inline_md(subtitle, on_dark=True), styles["MastheadSubtitle"]))
    meta = [p for p in (
        f"Jurisdiction: {jurisdiction}" if jurisdiction else None,
        f"Sector Archetype: {archetype}" if archetype else None,
        f"Data Cut-off: {as_of_date}" if as_of_date else None,
        f"Prepared: {date.today().isoformat()}",
    ) if p]
    banner = Table([
        [hero],
        [Paragraph(format_inline_md("   |   ".join(meta)), styles["MastheadMeta"])],
        [Paragraph(xml_escape(EPISTEMIC_BADGE_TEXT), styles["EpistemicBadge"])],
    ], colWidths=[USABLE_WIDTH], spaceBefore=0, spaceAfter=10)
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), NAVY), *_pad(12, 11, 13, 13, 0, 0, 0),
        ("BACKGROUND", (0, 1), (0, 1), LIGHT_TINT), *_pad(6, 6, 13, 13, 1, 1, 0),
        ("LINEABOVE", (0, 1), (0, 1), 2.0, TEAL),
        ("BACKGROUND", (0, 2), (0, 2), AMBER_BG), *_pad(5.5, 5.5, 11, 11, 2, 2, 0),
        ("LINEBEFORE", (0, 2), (0, 2), 3.0, AMBER_BORDER),
        ("BOX", (0, 0), (-1, -1), 0.6, BORDER_GRAY), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    return [banner]


def _build_title_page_and_index(
    styles: StyleSheet1,
    *,
    company_display: str,
    subtitle: str | None,
    jurisdiction: str | None,
    archetype: str | None,
    as_of_date: str | None,
    toc_entries: list[tuple[str, str]],
    section_pages: dict[str, int] | None,
    source_count: int,
) -> list[Flowable]:
    """Build dedicated Page 1 executive cover page with clickable Index and verified page numbers."""
    cover_sub = subtitle or "Institutional Operating, Financial, Competitive, and Governance Manual"
    hero: list[Flowable] = [
        Paragraph("FOUNDER &amp; CEO OPERATING ANATOMY DOSSIER", styles["CoverEyebrow"]),
        Paragraph(format_inline_md(company_display, on_dark=True, link_citations=False), styles["CoverTitle"]),
        Paragraph(format_inline_md(cover_sub, on_dark=True, link_citations=False), styles["CoverSubtitle"]),
    ]
    meta = [p for p in (
        f"Jurisdiction: {jurisdiction}" if jurisdiction else None,
        f"Sector Archetype: {archetype}" if archetype else None,
        f"Data Cut-off: {as_of_date}" if as_of_date else None,
        f"Prepared: {date.today().isoformat()}",
    ) if p]
    scope_cell: list[Flowable] = [
        Paragraph(xml_escape(EPISTEMIC_BADGE_TEXT), styles["EpistemicBadge"]),
        Paragraph(
            "Zones A (historical facts), B (attributed management commitments), and C (observable structural mechanics) only. "
            "Zero forward forecasts, DCF valuations, price targets, or investment recommendations.",
            styles["EpistemicNote"],
        ),
    ]
    cover_card = Table([
        [hero],
        [Paragraph(format_inline_md("   |   ".join(meta), link_citations=False), styles["CoverMeta"])],
        [scope_cell],
    ], colWidths=[USABLE_WIDTH], spaceBefore=0, spaceAfter=14)
    cover_card.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), NAVY), *_pad(20, 18, 16, 16, 0, 0, 0),
        ("BACKGROUND", (0, 1), (0, 1), LIGHT_TINT), *_pad(8, 8, 16, 16, 1, 1, 0),
        ("LINEABOVE", (0, 1), (0, 1), 2.5, TEAL),
        ("BACKGROUND", (0, 2), (0, 2), AMBER_BG), *_pad(7, 7, 13, 13, 2, 2, 0),
        ("LINEBEFORE", (0, 2), (0, 2), 3.5, AMBER_BORDER),
        ("BOX", (0, 0), (-1, -1), 0.7, BORDER_GRAY), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))

    summary_parts = [f"{len(toc_entries)} Sections"]
    if source_count > 0:
        summary_parts.append(f"{source_count} Numbered Sources")
    idx_hdr = Table(
        [[
            Paragraph("REPORT INDEX", styles["TocHeading"]),
            Paragraph(" | ".join(summary_parts), styles["TocSummary"]),
        ]],
        colWidths=[USABLE_WIDTH * 0.55, USABLE_WIDTH * 0.45],
        spaceBefore=0,
        spaceAfter=5,
    )
    idx_hdr.setStyle(TableStyle([
        *_pad(0, 4, 0, 0),
        ("LINEBELOW", (0, 0), (-1, 0), 1.5, TEAL),
        ("VALIGN", (0, 0), (-1, 0), "BOTTOM"),
    ]))

    page_col_w = 48.0
    toc_rows: list[list[Flowable]] = [[
        Paragraph("Section", styles["TocHeaderLeft"]),
        Paragraph("Page", styles["TocHeaderRight"]),
    ]]
    for anchor, raw_title in toc_entries:
        plain = _strip_md_plain(raw_title)
        if pm := _PILLAR_PREFIX_RE.match(plain):
            label_xml = (
                f'<link href="#{anchor}" color="#0F2942">'
                f'<b><font color="#0F766E">{xml_escape(pm.group(1))}:</font></b> '
                f'{xml_escape(pm.group(2))}</link>'
            )
        else:
            label_xml = f'<link href="#{anchor}" color="#0F2942"><b>{xml_escape(plain)}</b></link>'
        page_str = str(section_pages[anchor]) if (section_pages and anchor in section_pages) else "00"
        page_xml = f'<link href="#{anchor}" color="#0F2942">{page_str}</link>'
        toc_rows.append([
            Paragraph(label_xml, styles["TocItem"]),
            Paragraph(page_xml, styles["TocPage"]),
        ])

    pad_v = 5.2 if len(toc_entries) <= 13 else (4.1 if len(toc_entries) <= 17 else 3.0)
    toc_tbl = Table(
        toc_rows,
        colWidths=[USABLE_WIDTH - page_col_w, page_col_w],
        repeatRows=1,
        splitByRow=1,
        spaceBefore=0,
        spaceAfter=12,
    )
    toc_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("LINEBELOW", (0, 0), (-1, 0), 1.2, TEAL),
        *_pad(5.0, 5.0, 9, 9, 0, 0),
        *_pad(pad_v, pad_v, 9, 9, 1, -1),
        ("LINEBELOW", (0, 1), (-1, -2), 0.4, BORDER_GRAY),
        ("BOX", (0, 0), (-1, -1), 0.6, BORDER_GRAY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        *(("BACKGROUND", (0, r), (-1, r), TABLE_STRIPE if r % 2 == 0 else WHITE) for r in range(1, len(toc_rows))),
    ]))

    nav_text = (
        "<b>Navigation:</b> Click any section in the Index above to jump directly to that pillar. "
        "Numbered inline citations (for example, [1], [2, 5]) link directly to their corresponding primary source entry "
        "in the Sources section at the end of this report."
        if source_count > 0
        else "<b>Navigation:</b> Click any section in the Index above to jump directly to that section."
    )
    nav_box = Table([[Paragraph(nav_text, styles["CoverFooterNote"])]], colWidths=[USABLE_WIDTH], spaceBefore=0, spaceAfter=0)
    nav_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), TABLE_STRIPE),
        ("LINEBEFORE", (0, 0), (0, -1), 2.5, TEAL),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
        *_pad(6, 6, 10, 10),
    ]))
    return [cover_card, idx_hdr, toc_tbl, nav_box, PageBreak()]


def _compile_heading(
    block: HeadingBlock,
    styles: StyleSheet1,
    *,
    anchor: str | None = None,
    first_after_cover: bool = False,
) -> list[Flowable]:
    fmt = format_inline_md(block.text, link_citations=False)
    if block.level == 1:
        p = Paragraph(fmt, styles["H1"])
        p.keepWithNext = True
        return [p, HRFlowable(width="100%", thickness=1.0, color=TEAL, spaceBefore=0, spaceAfter=6)]
    if block.level == 2:
        sb = 0 if first_after_cover else 14
        tbl = Table([[Paragraph(fmt, styles["H2Banner"])]], colWidths=[USABLE_WIDTH], spaceBefore=sb, spaceAfter=6)
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (0, 0), TABLE_STRIPE), ("LINEBEFORE", (0, 0), (0, 0), 3.2, TEAL),
            ("LINEBELOW", (0, 0), (0, 0), 1.0, NAVY), *_pad(5.5, 5.5, 9, 8, 0, 0, 0), ("VALIGN", (0, 0), (0, 0), "MIDDLE"),
        ]))
        tbl.keepWithNext = True
        if anchor:
            tbl._toc_anchor = anchor  # type: ignore[attr-defined]
            tbl._toc_title = _strip_md_plain(block.text)  # type: ignore[attr-defined]
        txt = block.text.strip()
        if not first_after_cover and (re.match(r"^pillar\s+\d+", txt, re.I) or _SOURCES_HEADING_RE.match(txt)):
            return [CondPageBreak(2.6 * inch), tbl]
        return [tbl]
    return [Paragraph(fmt, styles["H3" if block.level == 3 else "H4"])]


def _col_widths(headers: list[str], rows: list[list[str]], aligns: list[Align], total: float) -> list[float]:
    nc = len(headers)
    if nc == 1:
        return [total]
    weights = []
    for c in range(nc):
        lens = sorted([_plain_len(headers[c])] + [_plain_len(r[c]) for r in rows if c < len(r)])
        rep = max(lens[0], lens[min(len(lens) - 1, int(len(lens) * 0.85))], min(lens[-1], 68))
        w = max(4.0, float(rep) ** 0.65)
        weights.append(max(w, 5.2) if aligns[c] == "right" else w)
    min_w = min(max(36.0, total / (nc * 1.85)), total / nc)
    max_w = max(total * (0.72 if nc == 2 else 0.46 if nc <= 5 else 0.34), total / nc)
    widths, locked, rem = [0.0] * nc, set(), total
    for _ in range(nc + 2):
        free = [c for c in range(nc) if c not in locked]
        if not free:
            break
        ws, changed = sum(weights[c] for c in free), False
        for c in free:
            prop = rem * (weights[c] / ws)
            if prop < min_w:
                widths[c], rem, changed = min_w, rem - min_w, True
                locked.add(c)
            elif prop > max_w:
                widths[c], rem, changed = max_w, rem - max_w, True
                locked.add(c)
        if not changed:
            for c in free:
                widths[c] = rem * (weights[c] / ws)
            break
    cur = sum(widths)
    return [w * (total / cur) for w in widths] if cur > 0 else [total / nc] * nc


def _compile_table(
    block: TableBlock,
    *,
    active_source_ids: set[int] | None = None,
    in_sources: bool = False,
    emitted_anchors: set[int] | None = None,
) -> list[Flowable]:
    nc = len(block.headers)
    fs, lead, pv, ph = (8.0, 10.5, 4.0, 5.0) if nc <= 5 else ((7.5, 9.8, 3.8, 4.2) if nc == 6 else ((7.2, 9.2, 3.5, 3.5) if nc <= 8 else (6.7, 8.5, 3.0, 3.0)))
    amap, cfs = {"left": TA_LEFT, "center": TA_CENTER, "right": TA_RIGHT}, max(6.5, fs - 0.5)
    is_sources_ref_table = in_sources and nc >= 2 and any(_SOURCE_REF_CELL_RE.match(r[0]) for r in block.rows if r)
    hst = [ParagraphStyle(f"TH_{c}", fontName="Helvetica-Bold", fontSize=fs, leading=lead, textColor=WHITE, alignment=amap[block.alignments[c]], splitLongWords=1) for c in range(nc)]
    cst = [
        ParagraphStyle(
            f"TC_{c}",
            fontName="Helvetica-Bold" if (is_sources_ref_table and c == 0) else "Helvetica",
            fontSize=fs,
            leading=lead,
            textColor=TEAL if (is_sources_ref_table and c == 0) else CHARCOAL,
            alignment=TA_CENTER if (is_sources_ref_table and c == 0) else amap[block.alignments[c]],
            splitLongWords=1,
        )
        for c in range(nc)
    ]
    data = [[Paragraph(format_inline_md(h, code_font_size=cfs, on_dark=True, link_citations=False), hst[c]) for c, h in enumerate(block.headers)]]
    for r in block.rows:
        row_cells: list[Flowable] = []
        for c, cell in enumerate(r):
            if is_sources_ref_table and c == 0:
                prefix = ""
                if (sm := _SOURCE_REF_CELL_RE.match(cell)) and emitted_anchors is not None:
                    sid = int(sm.group(1))
                    if sid not in emitted_anchors:
                        emitted_anchors.add(sid)
                        prefix = f'<a name="src_{sid}"/>'
                row_cells.append(Paragraph(prefix + format_inline_md(cell, code_font_size=cfs, link_citations=False), cst[c]))
            else:
                row_cells.append(Paragraph(
                    format_inline_md(cell, code_font_size=cfs, active_source_ids=active_source_ids, link_citations=not in_sources),
                    cst[c],
                ))
        data.append(row_cells)

    if is_sources_ref_table and nc == 2:
        col_w = [44.0, USABLE_WIDTH - 44.0]
    elif is_sources_ref_table and nc == 3:
        rem = USABLE_WIDTH - 44.0
        col_w = [44.0, rem * 0.66, rem * 0.34]
    else:
        col_w = _col_widths(block.headers, block.rows, block.alignments, USABLE_WIDTH)

    tbl = Table(data, colWidths=col_w, repeatRows=1, splitByRow=1, spaceBefore=5, spaceAfter=8)
    cmds: list[tuple[Any, ...]] = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY), ("LINEBELOW", (0, 0), (-1, 0), 1.2, TEAL),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), *_pad(pv, pv, ph, ph),
        ("LINEBELOW", (0, 1), (-1, -2), 0.4, BORDER_GRAY), ("BOX", (0, 0), (-1, -1), 0.6, BORDER_GRAY),
        *(("BACKGROUND", (0, r), (-1, r), TABLE_STRIPE if r % 2 == 0 else WHITE) for r in range(1, len(data))),
    ]
    tbl.setStyle(TableStyle(cmds))
    return [tbl]


def _compile_blockquote(block: BlockquoteBlock, styles: StyleSheet1, *, active_source_ids: set[int] | None = None) -> list[Flowable]:
    bg, bar = (AMBER_BG, AMBER_BORDER) if block.is_warning else (LIGHT_TINT, TEAL)
    st = styles["QuoteWarningBody" if block.is_warning else "QuoteBody"]
    tbl = Table(
        [[Paragraph(format_inline_md(p, on_amber=block.is_warning, active_source_ids=active_source_ids), st)] for p in block.paragraphs],
        colWidths=[USABLE_WIDTH], splitByRow=1, spaceBefore=5, spaceAfter=7,
    )
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), bg), ("LINEBEFORE", (0, 0), (0, -1), 3.0, bar),
        *_pad(3.5, 3.5, 10, 10), ("TOPPADDING", (0, 0), (-1, 0), 6), ("BOTTOMPADDING", (0, -1), (-1, -1), 6), ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return [tbl]


def _compile_list(
    block: ListBlock,
    *,
    active_source_ids: set[int] | None = None,
    in_sources: bool = False,
    emitted_anchors: set[int] | None = None,
) -> list[Flowable]:
    glyphs = ("•", "–", "·", "·")
    out: list[Flowable] = []
    for idx, it in enumerate(block.items):
        d = min(max(it.indent_level, 0), 3)
        st = ParagraphStyle(f"LI_{d}_{idx}", fontName="Helvetica", fontSize=9.1, leading=13.0, textColor=CHARCOAL, leftIndent=14 + d * 12, bulletIndent=4 + d * 12, spaceBefore=1.0, spaceAfter=2.5)
        anchor_xml = ""
        if in_sources and emitted_anchors is not None:
            sid: int | None = None
            if it.ordered and (mm := re.match(r"^(\d+)", it.marker.strip())):
                sid = int(mm.group(1))
            elif pm := _SOURCE_ITEM_PREFIX_RE.match(it.text):
                sid = int(pm.group(1) or pm.group(2))
            if sid is not None and sid not in emitted_anchors:
                emitted_anchors.add(sid)
                anchor_xml = f'<a name="src_{sid}"/>'
        body_xml = format_inline_md(it.text, active_source_ids=active_source_ids, link_citations=not in_sources)
        out.append(Paragraph(f"<bullet>{xml_escape(it.marker if it.ordered else glyphs[d])}</bullet>{anchor_xml}{body_xml}", st))
    out.append(Spacer(1, 3))
    return out


def _compile_code_block(block: CodeBlock, styles: StyleSheet1) -> list[Flowable]:
    rows = []
    for raw in block.lines or [""]:
        esc = xml_escape(sanitize_text_for_pdf(raw.expandtabs(4)))
        lead = len(esc) - len(esc.lstrip(" "))
        esc = ("&nbsp;" * lead) + esc[lead:] if lead else esc
        rows.append([Paragraph(esc or "&nbsp;", styles["CodeLine"])])
    tbl = Table(rows, colWidths=[USABLE_WIDTH], splitByRow=1, spaceBefore=5, spaceAfter=7)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), TABLE_STRIPE), ("BOX", (0, 0), (-1, -1), 0.6, BORDER_GRAY),
        *_pad(1.5, 1.5, 8, 8), ("TOPPADDING", (0, 0), (-1, 0), 6), ("BOTTOMPADDING", (0, -1), (-1, -1), 6), ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return [tbl]


def _build_image_flowable(block: ImageBlock, styles: StyleSheet1, base_dir: Path | None, *, allow_missing_images: bool = False) -> Flowable:
    raw = Path(block.path)
    resolved = (base_dir / raw) if (not raw.is_absolute() and base_dir is not None) else raw
    if not resolved.is_file():
        if not allow_missing_images:
            raise FileNotFoundError(f"Embedded chart image not found: {resolved}")
        suf = f" ({block.alt_text})" if block.alt_text else ""
        tbl = Table([[Paragraph(format_inline_md(f"**Missing Embedded Chart:** `{block.path}`{suf} was not found on disk.", on_amber=True), styles["QuoteWarningBody"])]], colWidths=[USABLE_WIDTH], spaceBefore=5, spaceAfter=7)
        tbl.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), AMBER_BG), ("LINEBEFORE", (0, 0), (0, -1), 3.0, AMBER_BORDER), *_pad(6, 6, 10, 10), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return tbl

    with PILImage.open(resolved) as im:
        ow, oh = im.size
    if ow <= 0 or oh <= 0:
        raise ValueError(f"Invalid image dimensions ({ow}x{oh}): {resolved}")
    max_w, max_h = USABLE_WIDTH - 4.0, 4.65 * inch
    sc = min(max_w / float(ow), max_h / float(oh))
    rows: list[list[Flowable]] = [[RLImage(str(resolved), width=min(ow * sc, max_w), height=min(oh * sc, max_h))]]
    cmds: list[tuple[Any, ...]] = [
        ("BACKGROUND", (0, 0), (0, 0), WHITE), ("ALIGN", (0, 0), (0, 0), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), *_pad(4, 4, 2, 2, 0, 0, 0), ("BOX", (0, 0), (-1, -1), 0.6, BORDER_GRAY),
    ]
    if block.alt_text:
        rows.append([Paragraph(format_inline_md(block.alt_text, link_citations=False), styles["ImageCaption"])])
        cmds.extend([("BACKGROUND", (0, 1), (0, 1), TABLE_STRIPE), ("LINEABOVE", (0, 1), (0, 1), 0.5, BORDER_GRAY), *_pad(4, 4, 6, 6, 1, 1, 0)])
    card = Table(rows, colWidths=[USABLE_WIDTH])
    card.setStyle(TableStyle(cmds))
    return KeepTogether([Spacer(1, 4), card, Spacer(1, 6)])


def _resolve_cover_title(blocks: list[MarkdownBlock], company_name: str | None, ticker: str | None) -> tuple[str, str, bool]:
    first_h1 = blocks[0].text.strip() if blocks and isinstance(blocks[0], HeadingBlock) and blocks[0].level == 1 else ""
    if company_name:
        cn, ct = company_name.strip(), (ticker or "").strip().upper()
        masthead = f"{cn} ({ct})" if (ct and f"({ct})" not in cn.upper()) else cn
    else:
        masthead = first_h1 or (ticker.strip().upper() if ticker else "Company Operating Anatomy")
    header_title = masthead if "operating anatomy" in masthead.lower() else f"{masthead} - Founder & CEO Operating Anatomy"
    low = first_h1.lower()
    is_content = any(kw in low for kw in ("executive anatomy", "1-page", "anatomy card", "pillar "))
    suppress = bool(first_h1 and not is_content and (not company_name or company_name.strip().lower() in low or (ticker and ticker.strip().lower() in low)))
    return masthead, header_title, suppress


def _assemble_story(
    blocks: list[MarkdownBlock],
    styles: StyleSheet1,
    *,
    masthead: str,
    subtitle: str | None,
    jurisdiction: str | None,
    archetype: str | None,
    as_of_date: str | None,
    resolved_base: Path | None,
    allow_missing_images: bool,
    suppress_h1: bool,
    has_title_page: bool,
    toc_entries: list[tuple[str, str]],
    section_pages: dict[str, int] | None,
    active_source_ids: set[int],
) -> list[Flowable]:
    if has_title_page:
        story: list[Flowable] = _build_title_page_and_index(
            styles,
            company_display=masthead,
            subtitle=subtitle,
            jurisdiction=jurisdiction,
            archetype=archetype,
            as_of_date=as_of_date,
            toc_entries=toc_entries,
            section_pages=section_pages,
            source_count=len(active_source_ids),
        )
    else:
        story = _build_masthead(
            styles,
            company_display=masthead,
            subtitle=subtitle,
            jurisdiction=jurisdiction,
            archetype=archetype,
            as_of_date=as_of_date,
        )

    body_blocks = blocks[1:] if suppress_h1 else blocks
    h2_idx = 0
    in_sources = False
    emitted_anchors: set[int] = set()
    first_body_block = True
    for b in body_blocks:
        if isinstance(b, HeadingBlock):
            anchor: str | None = None
            if b.level == 2:
                anchor = f"sec_{h2_idx}"
                h2_idx += 1
                in_sources = bool(_SOURCES_HEADING_RE.match(b.text.strip()))
            story.extend(_compile_heading(b, styles, anchor=anchor, first_after_cover=(has_title_page and first_body_block)))
        elif isinstance(b, ParagraphBlock):
            anchor_xml = ""
            if in_sources and (pm := _SOURCE_ITEM_PREFIX_RE.match(b.text)):
                sid = int(pm.group(1) or pm.group(2))
                if sid not in emitted_anchors:
                    emitted_anchors.add(sid)
                    anchor_xml = f'<a name="src_{sid}"/>'
            story.append(Paragraph(
                anchor_xml + format_inline_md(b.text, active_source_ids=active_source_ids, link_citations=not in_sources),
                styles["Body"],
            ))
        elif isinstance(b, TableBlock):
            story.extend(_compile_table(b, active_source_ids=active_source_ids, in_sources=in_sources, emitted_anchors=emitted_anchors))
        elif isinstance(b, BlockquoteBlock):
            story.extend(_compile_blockquote(b, styles, active_source_ids=active_source_ids))
        elif isinstance(b, ListBlock):
            story.extend(_compile_list(b, active_source_ids=active_source_ids, in_sources=in_sources, emitted_anchors=emitted_anchors))
        elif isinstance(b, CodeBlock):
            story.extend(_compile_code_block(b, styles))
        elif isinstance(b, ImageBlock):
            story.append(_build_image_flowable(b, styles, resolved_base, allow_missing_images=allow_missing_images))
        elif isinstance(b, RuleBlock):
            story.append(HRFlowable(width="100%", thickness=0.5, color=BORDER_GRAY, spaceBefore=6, spaceAfter=6))
        first_body_block = False

    if len(story) == 1:
        story.append(Spacer(1, 6))
    return story


def markdown_to_pdf_bytes(
    markdown_text: str,
    *,
    company_name: str | None = None,
    ticker: str | None = None,
    subtitle: str | None = None,
    jurisdiction: str | None = None,
    archetype: str | None = None,
    as_of_date: str | None = None,
    base_dir: Path | str | None = None,
    allow_missing_images: bool = False,
    include_title_page: bool | None = None,
    auto_number_citations: bool = True,
) -> tuple[bytes, int]:
    """Compile Markdown into an institutional ReportLab PDF buffer and return (pdf_bytes, page_count)."""
    effective_md = convert_verbose_citations_to_numbered(markdown_text) if auto_number_citations else markdown_text
    blocks, styles = parse_markdown_blocks(effective_md), _build_styles()
    resolved_base = Path(base_dir) if base_dir is not None else None
    masthead, header_title, suppress_h1 = _resolve_cover_title(blocks, company_name, ticker)

    body_blocks = blocks[1:] if suppress_h1 else blocks
    toc_entries = [(f"sec_{idx}", b.text.strip()) for idx, b in enumerate(b for b in body_blocks if isinstance(b, HeadingBlock) and b.level == 2)]
    active_source_ids = _extract_source_ids(body_blocks)
    has_title_page = bool(include_title_page) if include_title_page is not None else (len(toc_entries) >= 2)

    meta = [p for p in (jurisdiction, archetype, f"As of {as_of_date}" if as_of_date else None) if p]
    header_meta = " | ".join(meta)
    doc_title = sanitize_text_for_pdf(masthead)
    doc_author = "Company Deep Research - Founder & CEO Operating Anatomy"

    def _run_pass(section_pages: dict[str, int] | None, known_total: int | None, *, outlines: bool) -> tuple[bytes, int, dict[str, int]]:
        story = _assemble_story(
            blocks,
            styles,
            masthead=masthead,
            subtitle=subtitle,
            jurisdiction=jurisdiction,
            archetype=archetype,
            as_of_date=as_of_date,
            resolved_base=resolved_base,
            allow_missing_images=allow_missing_images,
            suppress_h1=suppress_h1,
            has_title_page=has_title_page,
            toc_entries=toc_entries,
            section_pages=section_pages,
            active_source_ids=active_source_ids,
        )
        buf = io.BytesIO()
        doc = _IndexedDocTemplate(
            buf,
            pagesize=letter,
            leftMargin=LEFT_MARGIN,
            rightMargin=RIGHT_MARGIN,
            topMargin=TOP_MARGIN,
            bottomMargin=BOTTOM_MARGIN,
            title=doc_title,
            author=doc_author,
            register_outlines=outlines,
        )
        doc.build(
            story,
            canvasmaker=functools.partial(
                NumberedCanvas,
                header_title=header_title,
                header_meta=header_meta,
                total_pages=known_total,
            ),
        )
        return buf.getvalue(), int(doc.page), dict(doc.section_pages)

    if has_title_page or active_source_ids:
        _, total_pages, sec_pages = _run_pass(None, None, outlines=False)
        pdf_bytes, final_pages, final_sec_pages = _run_pass(sec_pages, total_pages, outlines=True)
        if final_pages != total_pages or final_sec_pages != sec_pages:
            pdf_bytes, final_pages, _ = _run_pass(final_sec_pages, final_pages, outlines=True)
        return pdf_bytes, final_pages

    pdf_bytes, final_pages, _ = _run_pass(None, None, outlines=bool(toc_entries))
    return pdf_bytes, final_pages


def render_markdown_to_pdf(
    md_path: Path | str,
    pdf_path: Path | str,
    *,
    company_name: str | None = None,
    ticker: str | None = None,
    subtitle: str | None = None,
    jurisdiction: str | None = None,
    archetype: str | None = None,
    as_of_date: str | None = None,
    base_dir: Path | str | None = None,
    allow_missing_images: bool = False,
    include_title_page: bool | None = None,
    auto_number_citations: bool = True,
) -> dict[str, Any]:
    """Read Markdown from disk, compile institutional PDF, write atomically, and return metadata."""
    in_path, out_path = Path(md_path), Path(pdf_path)
    if not in_path.is_file():
        raise FileNotFoundError(f"Markdown input file not found: {in_path}")
    eff_base = Path(base_dir) if base_dir is not None else in_path.resolve().parent
    pdf_bytes, page_count = markdown_to_pdf_bytes(
        in_path.read_text(encoding="utf-8"),
        company_name=company_name, ticker=ticker, subtitle=subtitle,
        jurisdiction=jurisdiction, archetype=archetype, as_of_date=as_of_date,
        base_dir=eff_base, allow_missing_images=allow_missing_images,
        include_title_page=include_title_page, auto_number_citations=auto_number_citations,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.parent / f".{out_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        tmp_path.write_bytes(pdf_bytes)
        os.replace(tmp_path, out_path)
    finally:
        tmp_path.unlink(missing_ok=True)
    return {
        "input_path": str(in_path), "output_path": str(out_path), "pages": page_count, "bytes": len(pdf_bytes),
        "company_name": company_name, "ticker": ticker, "jurisdiction": jurisdiction,
        "archetype": archetype, "as_of_date": as_of_date,
    }
