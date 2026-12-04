"""Synthetic fixtures only: no SFS document text or extracted dataset in Git."""
from contextlib import closing
import json
from pathlib import Path
import sys
import tempfile
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pymupdf

from sfs_lookup.catalogue import Catalogue, build_catalogue
from sfs_lookup.normalize import normalize
from sfs_lookup.server import make_server


def fixture(path, rows, *, second_table=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open() as doc:
        page = doc.new_page()
        for x, y, text in [(30, 40, "AX-6,1"), (30, 80, "Description"), (30, 100, "Synthetic carbon steel fastener for tests."),
                           (30, 130, "Application"), (30, 155, "Substrate"), (180, 155, "Steel"), (270, 155, "Timber"),
                           (30, 200, "Material:"), (90, 200, "carbon steel")]:
            page.insert_text((x, y), text, fontsize=10)
        page = doc.new_page()

        def table(y, values):
            for x, text in [(30, "Product code"), (180, "L"), (190, "mm"), (490, "PU"), (520, "Material no.")]:
                page.insert_text((x, y), text, fontsize=9)
            for index, (code, length, pack, article) in enumerate(values, 1):
                for x, text in [(30, code), (183, length), (482, pack), (532, article)]:
                    if text:
                        page.insert_text((x, y + index * 20), text, fontsize=9)

        table(80, rows)
        if second_table:
            table(260, [("AX-M-6,1×200", "200", "500", "9000099")])
        doc.save(path)


class LookupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.source = cls.root / "Product Sheets/02 Fasteners/synthetic.pdf"
        fixture(cls.source, [("AX-6,1×100", "100", "1500", "9000001"), ("AX-6,1×120", "120", "", "9000002"),
                             ("AX-6,1×150-B", "", "3000", "9000003")], second_table=True)
        cls.database = cls.root / "catalogue.sqlite3"
        build_catalogue(cls.root, cls.database, False, progress=lambda _: None)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_exact_article_and_positioned_length_not_pack_quantity(self):
        with closing(Catalogue(self.database)) as cat:
            result = cat.search("9000001")
            self.assertEqual(result["total"], 1)
            record = result["results"][0]
            self.assertEqual(record["product_code"], "AX-6,1×100")
            self.assertEqual(record["attributes"]["length_mm"]["value"], 100)
            self.assertEqual(record["attributes"]["length_mm"]["page"], 2)

    def test_case_decimal_multiplication_and_space_normalization(self):
        with closing(Catalogue(self.database)) as cat:
            for query in ["AX-6,1×100", "ax-6.1x100", " AX - 6.1 X 100 "]:
                with self.subTest(query=query):
                    self.assertEqual(cat.search(query)["results"][0]["article_number"], "9000001")
            self.assertEqual(cat.search("ax-6.1")["total"], 4)
            self.assertEqual(normalize("BS–6,1 × 100"), "bs-6.1x100")

    def test_blank_dimension_stays_unknown(self):
        with closing(Catalogue(self.database)) as cat:
            record = cat.search("9000003")["results"][0]
            self.assertNotIn("length_mm", record["attributes"])
            self.assertEqual(cat.search("9000003", length_mm=150)["total"], 0)

    def test_two_tables_do_not_cross_assign_rows(self):
        with closing(Catalogue(self.database)) as cat:
            record = cat.search("9000099")["results"][0]
            self.assertEqual(record["product_code"], "AX-M-6,1×200")
            self.assertEqual(record["attributes"]["length_mm"]["value"], 200)

    def test_requirement_filters_require_all_documented_conditions(self):
        with closing(Catalogue(self.database)) as cat:
            result = cat.search("fasteners for steel, 100 mm")
            self.assertEqual(result["total"], 1)
            self.assertEqual(result["results"][0]["article_number"], "9000001")
            self.assertEqual(cat.search("fasteners for concrete, 100 mm")["total"], 0)
            self.assertEqual(cat.search("", material="stainless", length_mm=100)["total"], 0)

    def test_unknown_identifiers_do_not_fall_back_to_similar_products(self):
        with closing(Catalogue(self.database)) as cat:
            self.assertEqual(cat.search("900000")["total"], 0)
            self.assertEqual(cat.search("AX-6,1×999")["total"], 0)

    def test_source_access_is_confined_to_referenced_pdfs(self):
        with closing(Catalogue(self.database)) as cat:
            self.assertEqual(cat.source_file("Product Sheets/02 Fasteners/synthetic.pdf"), self.source)
            for path in ["../secrets.pdf", str(self.source), "catalogue.sqlite3"]:
                with self.subTest(path=path), self.assertRaises(FileNotFoundError):
                    cat.source_file(path)

    def test_invalid_and_ambiguous_constraints(self):
        with closing(Catalogue(self.database)) as cat:
            for kwargs in [{"length_mm": float("nan")}, {"length_mm": -1}, {"limit": 0}, {"offset": -1}]:
                with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                    cat.search("AX-6,1", **kwargs)
            for query in ["at least 100 mm", "100 mm and 200 mm", "steel or timber fasteners"]:
                with self.subTest(query=query), self.assertRaises(ValueError):
                    cat.search(query)

    def test_conflicting_sources_are_visible_and_not_used_as_filters(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fixture(root / "Product Sheets/02 Fasteners/first.pdf", [("AX-6,1×100", "100", "", "9000001")])
            fixture(root / "Product Sheets/02 Fasteners/second.pdf", [("AX-6,1×100", "120", "", "9000001")])
            db = root / "index.sqlite3"
            build_catalogue(root, db, False, progress=lambda _: None)
            with closing(Catalogue(db)) as cat:
                record = cat.search("9000001")["results"][0]
                self.assertIn("length_mm", record["conflicts"])
                self.assertNotIn("length_mm", record["attributes"])
                self.assertEqual(len(record["sources"]), 2)
                self.assertEqual(cat.search("9000001", length_mm=100)["total"], 0)

    def test_http_lookup_evidence_links_validation_and_html_escaping(self):
        server = make_server(self.database, 0)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with urlopen(base + "/api/search?q=9000001") as response:
                result = json.load(response)
            self.assertEqual(result["total"], 1)
            with urlopen(base + result["results"][0]["sources"][0]["url"]) as response:
                self.assertEqual(response.headers["Content-Type"], "application/pdf")
                self.assertTrue(response.read(5).startswith(b"%PDF"))
            with urlopen(base + "/?q=9000001&material=%3Cscript%3E") as response:
                html = response.read().decode()
                self.assertNotIn("<script>", html)
                self.assertIn("&lt;script&gt;", html)
            with self.assertRaises(HTTPError) as error:
                urlopen(base + "/api/search?length_mm=nan")
            self.assertEqual(error.exception.code, 400)
            with self.assertRaises(HTTPError) as error:
                urlopen(base + "/source?path=..%2Fsecrets.pdf")
            self.assertEqual(error.exception.code, 404)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
