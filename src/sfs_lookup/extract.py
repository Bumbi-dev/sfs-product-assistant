"""Conservative positional extraction of explicitly labelled product tables.

Only standalone product ranges are accepted. Combination, load and installation
tables are intentionally excluded. No values are propagated between table rows.
"""
from dataclasses import asdict, dataclass, field
from pathlib import Path
import re

import pymupdf

from .normalize import number


@dataclass
class Record:
    article_number: str
    product_code: str
    family: str
    description: str
    category: str
    source_path: str
    page: int
    row_text: str
    attributes: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def center(word):
    return (word[1] + word[3]) / 2


def same_row(words, anchor, tolerance=3):
    return sorted((w for w in words if abs(center(w) - center(anchor)) <= tolerance), key=lambda w: w[0])


def evidence(value, path, page, excerpt):
    return {"value": value, "source_path": path, "page": page, "excerpt": excerpt}


def sheet_metadata(page, path):
    text = page.get_text(sort=True)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    family = lines[0] if lines else Path(path).stem.split("_Product")[0]
    match = re.search(r"\bDescription\s*\n(.*?)(?=\n\s*Application\b|\n\s*Material\b|\n\s*Product Range\b)", text, re.S)
    description = re.sub(r"\s+", " ", match.group(1)).strip() if match else ""
    category = next((name for hint, name in [("02 Fasteners", "fastener"), ("03 Sleeves", "sleeve"), ("04 Stress Plates", "stress plate"), ("05 Tools", "tool")] if hint in path), "product")
    if category == "product":
        category = next((name for name in ["fastener", "sleeve", "stress plate"] if name in description.casefold()), "product")
    attributes = {}
    words = page.get_text("words")
    # The labelled Substrate row is distinct from thickness, quality and examples.
    for label in words:
        if label[4] == "Substrate":
            row = same_row(words, label)
            rest = [w[4] for w in row if w[0] > label[2] + 2]
            if rest and rest[0].casefold() not in {"quality", "thickness"}:
                excerpt = " ".join(w[4] for w in row)
                values = []
                joined = " ".join(rest).casefold()
                for term in ["steel", "timber", "concrete", "aerated concrete", "lightweight concrete"]:
                    if re.search(r"\b" + re.escape(term) + r"\b", joined):
                        values.append(term)
                # Do not turn lightweight/aerated concrete into ordinary concrete.
                if any(v in values for v in ["aerated concrete", "lightweight concrete"]):
                    values = [v for v in values if v != "concrete"]
                if values:
                    attributes["substrates"] = evidence(values, path, 1, excerpt)
                break
    # Bound the material cell by the next labelled row and the neighbouring
    # Approvals column. Its logos often share the material's vertical position.
    material = next((w for w in words if w[4] == "Material:"), None)
    if material:
        approvals = [w[0] for w in words if w[4] == "Approvals" and w[0] > page.rect.width * .4]
        right = min(approvals) - 4 if approvals else page.rect.width * .5
        bottom = min([w[1] - 1 for w in words if w[0] < material[2] and w[1] > material[3] and w[4] in {"Corrosion", "Recommendations", "All"}] or [min(material[3] + 70, page.rect.height - 45)])
        value = page.get_text(clip=pymupdf.Rect(material[2] + 2, material[1] - 1, right, bottom), sort=True)
        value = re.sub(r"\s+", " ", value).strip()
        if value:
            attributes["material"] = evidence(value, path, 1, "Material: " + value)
    return family, description, category, attributes


def extract_range(page, source_path, page_number, metadata=None):
    words = page.get_text("words")
    text = page.get_text(sort=True)
    english = "Material no." in text and "Product code" in text
    german = "Produktpalette" in text and "Art.-Nr." in text
    if not (english or german):
        return [], None
    article_headers = [w for w in words if w[4] == ("Material" if english else "Art.-Nr.")]
    if english:
        article_headers = [w for w in article_headers if any(v[4] == "no." for v in same_row(words, w))]
    if not article_headers:
        return [], "No supported article-number header; skipped"
    records, issues = [], []
    article_headers.sort(key=lambda w: w[1])
    for index, header in enumerate(article_headers):
        end = article_headers[index + 1][1] - 20 if index + 1 < len(article_headers) else page.rect.height - 30
        found, issue = extract_table(page, words, header, source_path, page_number, metadata, english, end)
        records.extend(found)
        if issue:
            issues.append(issue)
    return records, "; ".join(issues) if issues else None


def extract_table(page, words, header, source_path, page_number, metadata, english, end):
    header_words = same_row(words, header, 5)
    code_header = next((w for w in header_words if w[4] == ("Product" if english else "Bezeichnung")), None)
    if code_header is None:
        # Some assembled-product tables place Product code one line higher.
        code_header = next((w for w in words if w[4] == "Product" and 0 < header[1] - w[1] < 20 and w[0] < 100), None)
        if code_header:
            header_words += same_row(words, code_header, 3)
    if code_header is None:
        return [], "No aligned product-code header; skipped"
    # Positions come from column headings, never from the order of numbers.
    length_header = next((w for w in header_words if w[4] == ("L" if english else "Länge")), None)
    thread_header = next((w for w in header_words if w[4] == ("TL" if english else "Gewindelänge")), None)
    pack_header = next((w for w in header_words if w[4] in {"PU", "VPE", "VPE [St.]"}), None)
    other_headers = [w for w in header_words if w[4] in {"Description", "Colour", "min.", "max.", "ma×.", "Sleeve", "Clamping", "CL"}]
    next_columns = [w[0] for w in [length_header, thread_header, pack_header] + other_headers if w is not None]
    code_end = min(next_columns) - 8 if next_columns else header[0] - 10
    # Complex multi-line headers (e.g. assembled ASTL sleeves) still yield code
    # and article number, but their dimensions are deliberately left unknown.
    if any(w[4] in {"Clamping", "Sleeve"} for w in header_words):
        length_header = None
    records = []
    candidates = [w for w in words if re.fullmatch(r"\d{5,9}", w[4]) and w[0] >= header[0] - 6 and w[1] > header[3] + 2 and w[3] < end]
    for article in candidates:
        row = same_row(words, article)
        code_words = [w[4] for w in row if code_header[0] - 3 <= w[0] < code_end]
        code = " ".join(code_words).strip().rstrip("*†")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9,./×xX_+\-–\"¼]+", code):
            continue
        family, description, category, common = metadata or (code.split("×")[0], "", "product", {})
        attributes = dict(common)
        excerpt = " ".join(w[4] for w in row)
        for key, col in [("length_mm", length_header), ("thread_length_mm", thread_header)]:
            if col is None:
                continue
            next_column = min([w[0] for w in [length_header, thread_header, pack_header, header] + other_headers if w is not None and w[0] > col[0]] or [header[0]])
            heading_right = max([col[2]] + [w[2] for w in header_words if col[0] < w[0] < min(next_column, col[0] + 85) and w[4] in {"mm", "[mm]", "L", "TL"}])
            right = (heading_right + next_column) / 2
            values = [w[4] for w in row if col[0] - 6 <= w[0] < right]
            value = number(values[0]) if len(values) == 1 else None
            if value is not None:
                attributes[key] = evidence(value, source_path, page_number, excerpt)
        records.append(Record(article[4], code, family, description, category, source_path, page_number, excerpt, attributes))
    return records, None if records else "Recognised range table contains no supported rows"


def extract_document(path: Path, root: Path):
    relative = path.relative_to(root).as_posix()
    records, warnings = [], []
    with pymupdf.open(path) as document:
        metadata = sheet_metadata(document[0], relative) if relative.startswith("Product Sheets/") and len(document) else None
        for index, page in enumerate(document):
            found, warning = extract_range(page, relative, index + 1, metadata)
            records.extend(found)
            if warning:
                warnings.append({"source_path": relative, "page": index + 1, "reason": warning})
    return records, warnings
