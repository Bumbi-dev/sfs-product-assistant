import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import pymupdf
from sfs_lookup.assistant import ProductAssistant
from sfs_lookup.citations import citation_label
from sfs_lookup.systems import compare_systems, requested_systems


class FirstMilestoneTests(unittest.TestCase):
    def test_exact_article_cites_row_without_model_filters(self):
        source = {"source_path": "example.pdf", "page": 2, "excerpt": "AX-100 9990001"}
        product = {"article_number": "9990001", "product_code": "AX-100", "sources": [source],
                   "attributes": {}, "conflicts": {}}
        catalogue, client = Mock(), Mock()
        catalogue.search.return_value = {"total": 1, "results": [product]}
        result = ProductAssistant(catalogue, client).ask("What is article 9990001?")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["sources"][0]["page"], 2)
        catalogue.search.assert_called_once_with(query="9990001", limit=6)
        client.complete.assert_not_called()

    def test_citation_section_depends_on_row_evidence(self):
        source = {"source_path": "BS-6.1_Product Sheet_EN_V3.01.pdf", "page": 2}
        self.assertEqual(citation_label(source, range_row=True), "Product Sheet BS-6,1 | EN | V3.01, p. 2 (Product Range)")
        self.assertNotIn("Product Range", citation_label(source))

    def test_system_header_columns_stay_with_their_system(self):
        question = "Was ist der Unterschied zwischen isotak und isofast?"
        names = requested_systems(question)
        self.assertEqual(names, ["isotak", "isofast"])
        self.assertFalse(requested_systems("Compare the load capacity of isotak and isofast"))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "overview.pdf"
            with pymupdf.open() as pdf:
                page = pdf.new_page(width=800)
                for x, name, method, component in [(30, "isofast", "Seam", "Full metallic system"),
                                                    (280, "isotak", "Seam", "Sleeve system"),
                                                    (540, "isoweld", "Field", "Full metallic system")]:
                    for y, line in [(100, name), (125, method + " fastening system"), (150, component)]:
                        page.insert_text((x, y), line)
                pdf.save(path)
            catalogue, client = Mock(), Mock()
            catalogue.report.return_value = {"coverage": [{"source_path": "Product Sheets/overview/System and Product Overview_demo_EN_V1.0.pdf"}]}
            catalogue.source_file.return_value = path
            client.complete.return_value = json.dumps({"isotak": "Sleeve system", "isofast": "Full metallic system"})
            result = compare_systems(catalogue, client, question, names)
            self.assertIn("Sleeve system", result["sources"][0]["excerpt"])
            self.assertNotIn("Full metallic", result["sources"][0]["excerpt"])
            self.assertIn("Full metallic", result["sources"][1]["excerpt"])
            self.assertIn("Saumbefestigung", result["paragraphs"][0]["text"])
