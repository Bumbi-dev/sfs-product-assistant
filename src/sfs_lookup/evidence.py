"""Local-only, page-cited prose from English SFS product sheets.

Product-range and accessory tables are deliberately excluded: flattening their
columns would lose the conditions that make a cell meaningful.
"""
from contextlib import closing
from pathlib import Path
import re
import sqlite3

from .normalize import normalize
from .citations import citation_label


SECTIONS = (
    ("Description", "Application"),
    ("Features and Benefits", "Product Range"),
)


def section_text(page, heading, end_heading):
    text = page.get_text(sort=True)
    match = re.search(r"(?m)^\s*" + re.escape(heading) + r"\s*$", text)
    if not match:
        return ""
    end = text.find(end_heading, match.end())
    if end < 0:
        return ""
    section = text[match.end():end]
    lines = [re.sub(r"\s+", " ", line).strip() for line in section.splitlines()]
    lines = [line for line in lines if line]
    return "\n".join(lines)[:6000]


def build_evidence_index(dataset_root, database):
    """Build an ignored SQLite index; never place extracted text in source control."""
    import pymupdf

    dataset_root, database = Path(dataset_root).resolve(), Path(database).resolve()
    sheets = sorted((dataset_root / "Product Sheets").rglob("*_Product Sheet_EN_*.pdf"))
    declarations = sorted((dataset_root / "DoPs").rglob("*_Declaration of Performance.pdf"))
    workbooks = sorted((dataset_root / "isoweld Pull-through Values").glob("*.xlsx"))
    if not sheets:
        raise ValueError("No English product sheets found in the selected dataset.")
    database.parent.mkdir(parents=True, exist_ok=True)
    staging = database.with_suffix(database.suffix + ".building")
    with closing(sqlite3.connect(staging)) as connection:
        connection.executescript("""
            DROP TABLE IF EXISTS passages_fts;
            DROP TABLE IF EXISTS passages;
            DROP TABLE IF EXISTS metadata;
            CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE passages (
                id INTEGER PRIMARY KEY, family_norm TEXT NOT NULL, section TEXT NOT NULL,
                source_path TEXT NOT NULL, page INTEGER NOT NULL, excerpt TEXT NOT NULL,
                UNIQUE(family_norm, section, source_path, page, excerpt)
            );
            CREATE INDEX passage_family ON passages(family_norm);
            CREATE VIRTUAL TABLE passages_fts USING fts5(excerpt, content='passages',
                content_rowid='id', tokenize='unicode61');
        """)
        count = 0
        for path in sheets:
            family = path.stem.split("_Product Sheet_", 1)[0]
            relative = path.relative_to(dataset_root).as_posix()
            with pymupdf.open(path) as document:
                for page in document:
                    for heading, end in SECTIONS:
                        excerpt = section_text(page, heading, end)
                        if not excerpt:
                            continue
                        connection.execute(
                            "INSERT INTO passages(family_norm,section,source_path,page,excerpt) VALUES(?,?,?,?,?)",
                            (normalize(family), heading, relative, page.number + 1, excerpt),
                        )
                        count += 1
                    page_text = page.get_text()
                    table_section = next((name for name in (
                        "Products to combine with", "Tools and Accessories", "Recommendations for Installation"
                    ) if name in page_text), None)
                    if not table_section:
                        continue
                    for table in page.find_tables().tables:
                        rows = table.extract()
                        if not rows or len(rows[0]) < 2:
                            continue
                        first = [re.sub(r"\s+", " ", cell or "").strip() for cell in rows[0][:2]]
                        if first == ["Product code", "Description"]:
                            section = table_section if table_section != "Recommendations for Installation" else "Tools and Accessories"
                            left_label, right_label = "Listed product code", "Description"
                        elif first == ["Operating process", "Recommendation"] and "Recommendations for Installation" in page_text:
                            section = "Recommendations for Installation"
                            left_label, right_label = "Operating process", "Recommendation"
                        else:
                            continue
                        for row in rows[1:]:
                            left = re.sub(r"\s+", " ", row[0] or "").strip()
                            right = re.sub(r"\s+", " ", row[1] or "").strip()
                            if not left or not right:
                                continue
                            excerpt = f"Product sheet: {family}. Section: {section}. {left_label}: {left}. {right_label}: {right}."
                            connection.execute(
                                "INSERT OR IGNORE INTO passages(family_norm,section,source_path,page,excerpt) VALUES(?,?,?,?,?)",
                                (normalize(family), section, relative, page.number + 1, excerpt),
                            )
                            count += 1
        if workbooks:
            import openpyxl
            for path in workbooks:
                workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
                sheet = workbook["Values"]
                relative = path.relative_to(dataset_root).as_posix()
                for number, row in enumerate(sheet.iter_rows(min_row=12, values_only=True), 12):
                    membrane_type, name = row[0], row[1]
                    if membrane_type not in {"PVC", "TPO", "EPDM"} or not isinstance(name, str) or not name.strip():
                        continue
                    fields = [f"Membrane type (Values!A{number}): {membrane_type}",
                              f"Membrane (Values!B{number}): {name}"]
                    for column, label, unit in [
                        (2, "OEM", ""), (3, "Membrane thickness", "mm"),
                        (4, "Laboratory order", ""), (5, "Tensile test at 23 °C", "N"),
                        (8, "Characteristic value F5%", "N"),
                        (9, "Corrected characteristic value", "N"),
                        (10, "Safety factor Ym", ""),
                        (11, "Calculated pull-through design value", "N"),
                        (12, "Limited pull-through design value", "N"),
                        (13, "Comments", ""),
                    ]:
                        value = row[column]
                        if value is not None and value != "":
                            cell = f"Values!{openpyxl.utils.get_column_letter(column + 1)}{number}"
                            fields.append(f"{label} ({cell}): {value}{' ' + unit if unit else ''}")
                    excerpt = "; ".join(fields)
                    connection.execute(
                        "INSERT INTO passages(family_norm,section,source_path,page,excerpt) VALUES(?,?,?,?,?)",
                        ("isoweld", "Membrane pull-through values", relative, 0, excerpt),
                    )
                    count += 1
                workbook.close()
        for path in declarations:
            family = path.stem.split("_Declaration of Performance", 1)[0]
            relative = path.relative_to(dataset_root).as_posix()
            with pymupdf.open(path) as document:
                # One English source page per multilingual declaration.
                english = next((page for page in document if re.search(
                    r"(?m)^\s*EN\s*-\s*Declaration of performance\s*$", page.get_text())), None)
                if english is None:
                    continue
                for table in english.find_tables().tables:
                    in_performance = False
                    for row in table.extract():
                        if len(row) != 2:
                            continue
                        characteristic, value = (re.sub(r"\s+", " ", item or "").strip() for item in row)
                        if "Declared performance" in characteristic:
                            in_performance = True
                            continue
                        if not in_performance or not characteristic or not value:
                            continue
                        if characteristic.lower().startswith(("the performance of", "signed and on behalf")):
                            break
                        excerpt = f"Product type: {family}. Essential characteristic: {characteristic}. Declared performance: {value}."
                        connection.execute(
                            "INSERT OR IGNORE INTO passages(family_norm,section,source_path,page,excerpt) VALUES(?,?,?,?,?)",
                            (normalize(family), "Declared performance", relative, english.number + 1, excerpt),
                        )
                        count += 1
        connection.execute("INSERT INTO passages_fts(passages_fts) VALUES('rebuild')")
        connection.execute("INSERT INTO metadata VALUES('dataset_root', ?)", (str(dataset_root),))
        connection.execute("INSERT INTO metadata VALUES('version', '1')")
        connection.commit()
    staging.replace(database)
    return {"documents": len(sheets) + len(declarations) + len(workbooks), "passages": count, "database": str(database)}


def passages_for_products(catalogue, products, question="", limit=12):
    database = catalogue.path.with_name("evidence.sqlite3")
    if not database.is_file():
        return []
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        row = connection.execute("SELECT value FROM metadata WHERE key='dataset_root'").fetchone()
        if not row or Path(row[0]).resolve() != Path(catalogue.report()["dataset_root"]).resolve():
            return []
        families = list(dict.fromkeys(normalize(product["family"]) for product in products))
        found = []
        per_family = max(1, limit // max(1, len(families)))
        lower = question.casefold()
        if re.search(r"\b(install|tool|drill|screwdriver|rpm|montage|setzen|drehzahl|vorbohren)\b", lower):
            section_order = {"Recommendations for Installation": 0, "Description": 1,
                             "Features and Benefits": 2, "Declared performance": 3}
        elif re.search(r"\b(performance|load|tensile|corrosion|resistance|approval|leistung|last|auszug|korrosion|zulassung|estrazione)\b", lower):
            section_order = {"Declared performance": 0, "Features and Benefits": 1,
                             "Description": 2, "Recommendations for Installation": 3}
        else:
            section_order = {"Description": 0, "Features and Benefits": 1,
                             "Recommendations for Installation": 2, "Declared performance": 3}
        terms = {term for term in re.findall(r"\w{4,}", lower)}
        for family in families:
            rows = list(connection.execute(
                "SELECT section,source_path,page,excerpt FROM passages WHERE family_norm=? AND section!='Membrane pull-through values'", (family,)))
            rows.sort(key=lambda row: (section_order.get(row[0], 4),
                                      -sum(term in row[3].casefold() for term in terms), row[2], row[1]))
            for section, source_path, page, excerpt in rows[:min(per_family, limit - len(found))]:
                source = {"section": section, "source_path": source_path, "page": page,
                          "excerpt": excerpt}
                source["citation"] = citation_label(source) + f" ({section})"
                found.append(source)
            if len(found) >= limit:
                break
        return found


def membrane_passages_for_question(catalogue, question, limit=5):
    """Use spreadsheet rows only for a named membrane, never a generic type."""
    database = catalogue.path.with_name("evidence.sqlite3")
    if not database.is_file() or not re.search(r"\bisoweld\b|pull.through|durchzug", question, re.I):
        return []
    query = re.sub(r"\s+", " ", question.casefold())
    found = []
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        row = connection.execute("SELECT value FROM metadata WHERE key='dataset_root'").fetchone()
        if not row or Path(row[0]).resolve() != Path(catalogue.report()["dataset_root"]).resolve():
            return []
        rows = connection.execute(
            "SELECT source_path,excerpt FROM passages WHERE section='Membrane pull-through values'")
        for source_path, excerpt in rows:
            match = re.search(r"Membrane \(Values!B(\d+)\): ([^;]+)", excerpt)
            if not match:
                continue
            number, membrane = match.groups()
            name = re.sub(r"\s+\d+(?:[.,]\d+)?\s*mm$", "", membrane.casefold()).strip()
            if len(name) < 8 or name not in query:
                continue
            found.append({"section": "Membrane pull-through values", "source_path": source_path,
                          "page": 0, "excerpt": excerpt,
                          "citation": f"{Path(source_path).stem} | Values!A{number}:N{number}"})
            if len(found) >= limit:
                break
    return found


def document_passages_for_query(catalogue, query, limit=6):
    """Bounded lexical fallback for a named document term absent from catalogue rows."""
    database = catalogue.path.with_name("evidence.sqlite3")
    if not database.is_file():
        return []
    terms = [term for term in re.findall(r"\w{4,}", query.casefold())
             if term not in {"product", "products", "fastener", "fasteners", "screw", "screws",
                             "sleeve", "sleeves", "tool", "tools", "plate", "plates", "membrane",
                             "what", "which", "need", "looking", "about"}]
    if terms == ["isoweld"]:
        return []
    if not terms:
        return []
    match = " AND ".join('"' + term + '"' for term in terms[:4])
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        row = connection.execute("SELECT value FROM metadata WHERE key='dataset_root'").fetchone()
        if not row or Path(row[0]).resolve() != Path(catalogue.report()["dataset_root"]).resolve():
            return []
        rows = connection.execute(
            "SELECT p.section,p.source_path,p.page,p.excerpt FROM passages p "
            "JOIN passages_fts f ON p.id=f.rowid WHERE passages_fts MATCH ? "
            "AND p.section!='Membrane pull-through values' "
            "ORDER BY bm25(passages_fts) LIMIT ?", (match, limit))
        found = []
        for section, source_path, page, excerpt in rows:
            source = {"section": section, "source_path": source_path, "page": page,
                      "excerpt": excerpt}
            source["citation"] = (citation_label(source) + f" ({section})" if page else
                                  f"{Path(source_path).stem} | Values row (see cited cells in excerpt)")
            found.append(source)
        return found


def indexed_source_paths(catalogue):
    database = catalogue.path.with_name("evidence.sqlite3")
    if not database.is_file():
        return set()
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        row = connection.execute("SELECT value FROM metadata WHERE key='dataset_root'").fetchone()
        if not row or Path(row[0]).resolve() != Path(catalogue.report()["dataset_root"]).resolve():
            return set()
        return {source_path for (source_path,) in connection.execute("SELECT DISTINCT source_path FROM passages")}
