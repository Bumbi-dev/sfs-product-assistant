from contextlib import closing
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import sqlite3
from time import perf_counter

from .citations import label_product
from .normalize import normalize


def build_catalogue(root: Path, database: Path, include_catalogues=True, progress=print):
    from .extract import extract_document

    root = root.resolve()
    if not (root / "Product Sheets").is_dir():
        raise ValueError("Dataset must contain the 'Product Sheets' folder.")
    files = sorted((root / "Product Sheets").rglob("*.pdf"))
    if include_catalogues:
        files += sorted((root / "Catalogues" / "DE").glob("*.pdf"))
    grouped, warnings, coverage = {}, [], []
    for index, path in enumerate(files, 1):
        try:
            observations, issues = extract_document(path, root)
        except Exception as error:
            warnings.append({"source_path": path.relative_to(root).as_posix(), "reason": f"{type(error).__name__}: {error}"})
            coverage.append({"source_path": path.relative_to(root).as_posix(), "rows": 0})
            continue
        warnings.extend(issues)
        coverage.append({"source_path": path.relative_to(root).as_posix(), "rows": len(observations)})
        for record in observations:
            key = record.article_number, normalize(record.product_code)
            source = {"source_path": record.source_path, "page": record.page, "excerpt": record.row_text}
            if key not in grouped:
                grouped[key] = {"article_number": record.article_number, "product_code": record.product_code, "family": record.family,
                                "description": record.description, "category": record.category, "attributes": dict(record.attributes),
                                "sources": [source], "conflicts": {},
                                "description_source": {"source_path": record.source_path, "page": 1, "excerpt": record.description} if record.description else None}
                continue
            product = grouped[key]
            if source not in product["sources"]:
                product["sources"].append(source)
            for name, fact in record.attributes.items():
                if name in product["conflicts"]:
                    if fact not in product["conflicts"][name]:
                        product["conflicts"][name].append(fact)
                elif name not in product["attributes"]:
                    product["attributes"][name] = fact
                elif product["attributes"][name]["value"] != fact["value"]:
                    product["conflicts"][name] = [product["attributes"].pop(name), fact]
        if index % 10 == 0 or index == len(files):
            progress(f"Processed {index}/{len(files)} PDFs; {len(grouped)} distinct article/code records")
    if not grouped:
        raise ValueError("No supported product rows were extracted; existing catalogue was not changed.")
    report = {"built_at": datetime.now(timezone.utc).isoformat(), "dataset_root": str(root), "products": len(grouped),
              "documents_scanned": len(files), "documents_with_products": sum(item["rows"] > 0 for item in coverage),
              "observations": sum(item["rows"] for item in coverage), "warnings": warnings, "coverage": coverage,
              "scope": "English product sheets and standalone German catalogue product ranges"}
    database.parent.mkdir(parents=True, exist_ok=True)
    # Construct in a sibling file; an interrupted extraction never destroys the
    # last working catalogue. SQLite statements and values are always separate.
    staging = database.with_suffix(database.suffix + ".building")
    with closing(sqlite3.connect(staging)) as connection:
        connection.executescript("""
            DROP TABLE IF EXISTS products_fts;
            DROP TABLE IF EXISTS products;
            DROP TABLE IF EXISTS metadata;
            CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE products (id INTEGER PRIMARY KEY, article_number TEXT NOT NULL,
                product_code TEXT NOT NULL, code_norm TEXT NOT NULL, family TEXT NOT NULL,
                family_norm TEXT NOT NULL, description TEXT NOT NULL, category TEXT NOT NULL,
                payload TEXT NOT NULL, UNIQUE(article_number, code_norm));
            CREATE INDEX article_lookup ON products(article_number);
            CREATE INDEX code_lookup ON products(code_norm);
            CREATE INDEX family_lookup ON products(family_norm);
            CREATE VIRTUAL TABLE products_fts USING fts5(product_code, family, description, category,
                content='products', content_rowid='id', tokenize='unicode61');
        """)
        for product in grouped.values():
            connection.execute("INSERT INTO products(article_number,product_code,code_norm,family,family_norm,description,category,payload) VALUES(?,?,?,?,?,?,?,?)",
                               (product["article_number"], product["product_code"], normalize(product["product_code"]), product["family"], normalize(product["family"]), product["description"], product["category"], json.dumps(product, ensure_ascii=False)))
        connection.execute("INSERT INTO products_fts(products_fts) VALUES('rebuild')")
        connection.execute("INSERT INTO metadata VALUES('report', ?)", (json.dumps(report, ensure_ascii=False),))
        connection.execute("PRAGMA user_version=1")
        connection.commit()
    staging.replace(database)
    database.with_suffix(".report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


SUBSTRATES = {"lightweight concrete": "lightweight concrete", "aerated concrete": "aerated concrete",
              "concrete": "concrete", "beton": "concrete", "béton": "concrete", "calcestruzzo": "concrete",
              "timber": "timber", "wood": "timber", "holz": "timber", "bois": "timber", "legno": "timber",
              "steel": "steel", "stahl": "steel", "acier": "steel", "acciaio": "steel"}
MATERIALS = {"stainless steel": "stainless", "stainless": "stainless", "edelstahl": "stainless", "inox": "stainless",
             "carbon steel": "carbon steel", "polypropylene": "polypropylene", "polyamide": "polyamide"}
STOPWORDS = {"a", "an", "the", "for", "with", "and", "in", "on", "of", "mm", "length", "long", "products", "product"}


def parse_requirements(query):
    remaining = query.casefold()
    filters = {}
    if re.search(r"\b(?:not|without|except|minimum|maximum|least|most|under|over|less|more|between)\b|[<>≤≥]", remaining):
        raise ValueError("Use an exact length in mm and positive material/substrate filters; ranges and exclusions need clarification.")
    lengths = list(re.finditer(r"(?<![\w.,])(\d+(?:[.,]\d+)?)\s*mm\b", remaining))
    if len(lengths) > 1:
        raise ValueError("More than one dimension was given. Use one exact length in mm.")
    if lengths:
        filters["length_mm"] = float(lengths[0].group(1).replace(",", "."))
        remaining = remaining[:lengths[0].start()] + " " + remaining[lengths[0].end():]
    for phrase in sorted(MATERIALS, key=len, reverse=True):
        if re.search(r"\b" + re.escape(phrase) + r"\b", remaining):
            if "material" in filters and filters["material"] != MATERIALS[phrase]:
                raise ValueError("Specify one material at a time.")
            filters["material"] = MATERIALS[phrase]
            remaining = re.sub(r"\b" + re.escape(phrase) + r"\b", " ", remaining)
    for phrase, canonical in SUBSTRATES.items():
        if re.search(r"\b" + re.escape(phrase) + r"\b", remaining):
            if "substrate" in filters and filters["substrate"] != canonical:
                raise ValueError("Specify one substrate at a time.")
            filters["substrate"] = canonical
            remaining = re.sub(r"\b" + re.escape(phrase) + r"\b", " ", remaining)
    tokens = re.findall(r"\w+", remaining)
    tokens = [{"fasteners": "fastener", "screws": "fastener", "screw": "fastener", "sleeves": "sleeve", "plates": "plate"}.get(t, t) for t in tokens if t not in STOPWORDS]
    return filters, tokens


class Catalogue:
    def __init__(self, path):
        self.path = Path(path).resolve()
        if not self.path.is_file():
            raise ValueError("Catalogue not found. Run 'sfs.py ingest' first.")
        self.connection = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
        self.connection.row_factory = sqlite3.Row
        version = self.connection.execute("PRAGMA user_version").fetchone()[0]
        if version != 1:
            self.close()
            raise ValueError("Unsupported catalogue version. Rebuild with 'sfs.py ingest'.")

    def close(self):
        self.connection.close()

    def report(self):
        return json.loads(self.connection.execute("SELECT value FROM metadata WHERE key='report'").fetchone()[0])

    def search(self, query="", *, length_mm=None, length_min_mm=None, length_max_mm=None,
               substrate=None, material=None, limit=25, offset=0):
        started = perf_counter()
        query = query.strip()
        if len(query) > 500:
            raise ValueError("Search text must be at most 500 characters.")
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Limit must be 1–100; offset must be zero or greater.")
        clauses, params, filters = [], [], {}
        key = normalize(query)
        if re.fullmatch(r"\d+", key):
            mode = "article_number"
            clauses.append("article_number = ?")
            params.append(key)
        elif (re.fullmatch(r"[a-z][a-z0-9./x+_\-\"¼]*", key) and any(c.isdigit() for c in key)
              and (not re.search(r"\s", query) or "-" in key or "/" in key)):
            mode = "product_code"
            escaped = key.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            clauses.append("(code_norm = ? OR family_norm = ? OR code_norm LIKE ? ESCAPE '\\' OR code_norm LIKE ? ESCAPE '\\')")
            params.extend([key, key, escaped + "x%", escaped + "-%"])
        else:
            mode = "requirements" if query else "filters"
            filters, tokens = parse_requirements(query)
            if tokens:
                clauses.append("id IN (SELECT rowid FROM products_fts WHERE products_fts MATCH ?)")
                params.append(" AND ".join('"' + token + '"' for token in tokens))
        for name, value in [("length_mm", length_mm), ("substrate", substrate), ("material", material)]:
            if value is not None and value != "":
                if name in filters and filters[name] != value:
                    raise ValueError(f"Conflicting {name} constraints.")
                filters[name] = value
        if length_min_mm is not None or length_max_mm is not None:
            if length_mm is not None or "length_mm" in filters or length_min_mm is None or length_max_mm is None:
                raise ValueError("Give either one exact length or both range bounds.")
            if not all(math.isfinite(float(value)) and float(value) > 0 for value in (length_min_mm, length_max_mm)) or float(length_min_mm) > float(length_max_mm):
                raise ValueError("Length range must have positive ordered bounds in mm.")
            filters.update(length_min_mm=float(length_min_mm), length_max_mm=float(length_max_mm))
        if "length_mm" in filters and (not math.isfinite(float(filters["length_mm"])) or float(filters["length_mm"]) <= 0):
            raise ValueError("Length must be a finite, positive number in mm.")
        if "substrate" in filters:
            filters["substrate"] = SUBSTRATES.get(str(filters["substrate"]).casefold(), str(filters["substrate"]).casefold())
        if not query and not filters:
            return {"query": query, "match_type": mode, "filters": {}, "total": 0, "results": [], "offset": offset, "limit": limit, "elapsed_ms": 0, "message": "Enter an article number, product code, or requirements."}
        sql = "SELECT payload FROM products" + (" WHERE " + " AND ".join(clauses) if clauses else "") + " ORDER BY code_norm, article_number"
        matches = []
        for row in self.connection.execute(sql, params):
            product = json.loads(row["payload"])
            attributes = product["attributes"]
            if "length_mm" in filters and attributes.get("length_mm", {}).get("value") != float(filters["length_mm"]):
                continue
            if "length_min_mm" in filters and not (filters["length_min_mm"] <= attributes.get("length_mm", {}).get("value", float("-inf")) <= filters["length_max_mm"]):
                continue
            if "substrate" in filters and filters["substrate"] not in attributes.get("substrates", {}).get("value", []):
                continue
            if "material" in filters and str(filters["material"]).casefold() not in str(attributes.get("material", {}).get("value", "")).casefold():
                continue
            matches.append(product)
        message = "" if matches else "No documented match in the indexed product ranges. Unknown or conflicting attributes are excluded by filters."
        if len(matches) > 1:
            message = "Multiple documented variants match. Compare article numbers, dimensions and source editions."
        return {"query": query, "match_type": mode, "filters": filters, "total": len(matches), "results": [label_product(p) for p in matches[offset:offset + limit]],
                "offset": offset, "limit": limit, "elapsed_ms": round((perf_counter() - started) * 1000, 2), "message": message}

    def source_file(self, relative):
        # Only indexed source files inside the dataset can be served, even if a
        # caller knows other local paths. Resolving also catches symlink escapes.
        from .systems import overview_paths
        from .evidence import indexed_source_paths
        known = set(overview_paths(self.report())) | indexed_source_paths(self)
        for row in self.connection.execute("SELECT payload FROM products"):
            product = json.loads(row[0])
            known.update(s["source_path"] for s in product["sources"])
            known.update(f["source_path"] for f in product["attributes"].values())
        root = Path(self.report()["dataset_root"]).resolve()
        candidate = (root / relative).resolve()
        if relative not in known or not candidate.is_relative_to(root) or candidate.suffix.casefold() not in {".pdf", ".xlsx"} or not candidate.is_file():
            raise FileNotFoundError("Source document is unavailable.")
        return candidate
