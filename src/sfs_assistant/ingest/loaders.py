import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path


@dataclass
class Block:
    loc: str
    page: int
    text: str
    section: str = ""
    atomic: bool = False
    lang: str = "xx"


def _join_row(row):
    row.sort(key=lambda w: w[0])
    out = [row[0][4]]
    for prev, cur in zip(row, row[1:]):
        gap = cur[0] - prev[2]
        width = (prev[2] - prev[0]) / max(len(prev[4]), 1)
        out.append(" | " if gap > max(width * 2.5, 9.0) else " ")
        out.append(cur[4])
    return "".join(out)


def _pdf_rows(page):
    words = page.get_text("words")
    if not words:
        return []
    words.sort(key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    heights = sorted(w[3] - w[1] for w in words)
    median = heights[len(heights) // 2] or 8.0
    tolerance = median * 0.55
    rows, current, ref = [], [], None
    for word in words:
        centre = (word[1] + word[3]) / 2
        if ref is None or abs(centre - ref) <= tolerance:
            current.append(word)
            ref = centre if ref is None else (ref * (len(current) - 1) + centre) / len(current)
        else:
            rows.append((ref, current))
            current, ref = [word], centre
    if current:
        rows.append((ref, current))
    lines, previous = [], None
    for centre, row in rows:
        if previous is not None and centre - previous > median * 2.4:
            lines.append("")
        lines.append(_join_row(row))
        previous = centre
    return lines


def _pdf_text(page):
    lines = _pdf_rows(page)
    rows = [line for line in lines if line]
    tabular = [line for line in rows if " | " in line]
    if len(tabular) >= 2 and len(tabular) / max(len(rows), 1) >= 0.12:
        prose = [line for line in tabular if all(len(cell) >= 30 for cell in line.split(" | "))]
        if len(prose) / len(tabular) < 0.5:
            return "\n".join(lines)
    return page.get_text("text")


def load_pdf(path):
    import pymupdf as fitz

    blocks = []
    with fitz.open(path) as pdf:
        for number, page in enumerate(pdf, start=1):
            text = _pdf_text(page).strip()
            if len(text) >= 15:
                blocks.append(Block(loc=f"p. {number}", page=number, text=text))
    return blocks


def _cells(row):
    seen, out = None, []
    for cell in row:
        text = " ".join(cell.text.split())
        if text and text != seen:
            out.append(text)
        seen = text or seen
    return out


def load_docx(path):
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = Document(str(path))
    blocks, lines, title, part = [], [], "", 0

    def flush():
        nonlocal lines, part
        if lines:
            part += 1
            blocks.append(Block(loc=f"part {part}", page=part, text="\n".join(lines), section=title))
        lines = []

    for child in document.element.body.iterchildren():
        if child.tag.endswith("}p"):
            paragraph = Paragraph(child, document)
            text = paragraph.text.strip()
            if not text:
                continue
            if (paragraph.style.name or "").lower().startswith(("heading", "title")):
                flush()
                title = text
            lines.append(text)
        elif child.tag.endswith("}tbl"):
            table = Table(child, document)
            for row in table.rows:
                cells = _cells(row.cells)
                if cells:
                    lines.append(" | ".join(cells))
    flush()
    return blocks


def _format(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, (datetime, date)):
        return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
    return " ".join(str(value).split())[:140]


def load_xlsx(path):
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter

    blocks = []
    for data_only in (True, False):
        workbook = load_workbook(str(path), read_only=True, data_only=data_only)
        found = False
        for sheet in workbook.worksheets:
            rows = []
            for number, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                if number > 4000:
                    break
                cells = [
                    f"{get_column_letter(i)}: {_format(v)}"
                    for i, v in enumerate(row, start=1)
                    if _format(v)
                ]
                if cells:
                    rows.append((number, f"Row {number} | " + " | ".join(cells)))
            if not rows:
                continue
            found = True
            context = "\n".join(line for _, line in rows[:6])[:700]
            group, size, start = [], 0, rows[0][0]
            for number, line in rows[6:]:
                if size + len(line) > 1300 and group:
                    blocks.append(_sheet_block(sheet.title, start, group_end(group), context, group))
                    group, size, start = [], 0, number
                if not group:
                    start = number
                group.append((number, line))
                size += len(line) + 1
            if group:
                blocks.append(_sheet_block(sheet.title, start, group_end(group), context, group))
            elif len(rows) <= 6:
                blocks.append(_sheet_block(sheet.title, rows[0][0], rows[-1][0], "", rows))
        workbook.close()
        if found:
            break
        blocks = []
    return blocks


def group_end(group):
    return group[-1][0]


def _sheet_block(sheet, start, end, context, group):
    body = "\n".join(line for _, line in group)
    text = f"Sheet {sheet}\n{context}\n...\n{body}" if context else f"Sheet {sheet}\n{body}"
    return Block(
        loc=f"sheet '{sheet}', rows {start}-{end}",
        page=start,
        text=text,
        section=sheet,
        atomic=True,
    )


def load_pptx(path):
    from pptx import Presentation

    blocks = []
    for number, slide in enumerate(Presentation(str(path)).slides, start=1):
        lines = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                lines.extend(p.text.strip() for p in shape.text_frame.paragraphs if p.text.strip())
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    cells = _cells(row.cells)
                    if cells:
                        lines.append(" | ".join(cells))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            note = slide.notes_slide.notes_text_frame.text.strip()
            if note:
                lines.append(note)
        if lines:
            blocks.append(Block(loc=f"slide {number}", page=number, text="\n".join(lines)))
    return blocks


SRT_TIME = re.compile(r"(\d\d:\d\d:\d\d)[,.]\d{3}\s*-->\s*(\d\d:\d\d:\d\d)[,.]\d{3}")


def load_text(path):
    raw = Path(path).read_text(encoding="utf-8", errors="replace")
    if SRT_TIME.search(raw):
        return _load_srt(raw)
    blocks = []
    for number, part in enumerate(re.split(r"\n\s*\n", raw), start=1):
        part = part.strip()
        if len(part) >= 20:
            blocks.append(Block(loc=f"part {number}", page=number, text=part))
    return blocks


def _load_srt(raw):
    cues = []
    for chunk in re.split(r"\n\s*\n", raw.replace("\r", "")):
        lines = [line for line in chunk.split("\n") if line.strip()]
        for i, line in enumerate(lines):
            match = SRT_TIME.search(line)
            if match:
                text = " ".join(l.strip() for l in lines[i + 1 :])
                if text:
                    cues.append((match.group(1), match.group(2), text))
                break
    blocks, buffer, size, start, end = [], [], 0, "", ""
    for begin, finish, text in cues:
        if not buffer:
            start = begin
        buffer.append(text)
        end = finish
        size += len(text) + 1
        if size >= 1100:
            blocks.append(Block(loc=f"{start}-{end}", page=len(blocks) + 1, text=" ".join(buffer), atomic=True))
            buffer, size = [], 0
    if buffer:
        blocks.append(Block(loc=f"{start}-{end}", page=len(blocks) + 1, text=" ".join(buffer), atomic=True))
    return blocks


LOADERS = {
    ".pdf": load_pdf,
    ".docx": load_docx,
    ".xlsx": load_xlsx,
    ".xlsm": load_xlsx,
    ".pptx": load_pptx,
    ".txt": load_text,
    ".srt": load_text,
    ".vtt": load_text,
    ".md": load_text,
}
