"""Synthetic data and local simulated model responses; no live model or API key."""
from contextlib import closing, contextmanager
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sfs_lookup.assistant import ProductAssistant, evidence_context, validate_answer
from sfs_lookup.catalogue import Catalogue, build_catalogue
from sfs_lookup.llm import ApertusClient, AssistantError, ConfigurationError, Settings
from sfs_lookup.server import make_server
from test_lookup import fixture


MODEL = "swiss-ai/Apertus-v1.5-8B"
PLAN = {"action": "search", "queries": [{"query": "AX-6,1", "length_mm": 100}], "question": ""}


def grounded_answer(context):
    records = context["records"]
    facts, citations, identifiers = [], [], []
    for record in records:
        identifier = record["record_id"]
        identifiers.append(identifier)
        for field in ["product_code", "length_mm"]:
            fact = record["facts"][field]
            facts.append({"record_id": identifier, "field": field, "value": fact["value"]})
            citations.extend(fact["source_ids"][:1])
    return {"status": "answered", "paragraphs": [{"text": "These are the documented product codes and lengths.",
            "citations": list(dict.fromkeys(citations)), "facts": facts}], "record_ids": identifiers, "question": ""}


class ScriptedClient:
    model = MODEL

    def __init__(self, plan=None, answer=None):
        self.plan = deepcopy(plan if plan is not None else PLAN)
        self.answer = answer
        self.calls = []

    def complete(self, messages, max_tokens=1800):
        self.calls.append(messages)
        if len(self.calls) == 1:
            return json.dumps(self.plan)
        context = json.loads(messages[-1]["content"])
        return json.dumps(self.answer if self.answer is not None else grounded_answer(context))


@contextmanager
def model_endpoint(*, status=200, response_model=MODEL, finish_reason="stop"):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append({"path": self.path, "payload": payload, "authorization": self.headers.get("Authorization")})
            context = json.loads(payload["messages"][-1]["content"])
            content = grounded_answer(context) if "records" in context else PLAN
            body = json.dumps({"model": response_model, "choices": [{"finish_reason": finish_reason,
                               "message": {"role": "assistant", "content": json.dumps(content)}}]}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=lambda: server.serve_forever(poll_interval=.02), daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1", seen
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


class AssistantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        fixture(cls.root / "Product Sheets/02 Fasteners/synthetic.pdf",
                [("AX-6,1×100", "100", "1500", "9000001"), ("AX-6,1×120", "120", "", "9000002")])
        cls.database = cls.root / "catalogue.sqlite3"
        build_catalogue(cls.root, cls.database, False, progress=lambda _: None)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_apertus_plans_search_and_synthesizes_with_grounded_facts(self):
        client = ScriptedClient()
        with closing(Catalogue(self.database)) as cat:
            result = ProductAssistant(cat, client).ask("Find the synthetic 100 mm fastener")
        self.assertEqual(len(client.calls), 2)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["products"][0]["article_number"], "9000001")
        self.assertTrue(result["sources"][0]["url"].endswith("#page=2"))
        self.assertTrue(result["paragraphs"][0]["facts"])

    def test_comparison_retrieves_both_requested_articles(self):
        client = ScriptedClient({"action": "search", "queries": [{"query": "9000001"}, {"query": "9000002"}]})
        with closing(Catalogue(self.database)) as cat:
            result = ProductAssistant(cat, client).ask("Compare articles 9000001 and 9000002")
        self.assertEqual({p["article_number"] for p in result["products"]}, {"9000001", "9000002"})
        self.assertEqual(len(client.calls), 2)

    def test_no_match_and_incomplete_comparison_abstain_before_synthesis(self):
        for queries in [[{"query": "9999999"}], [{"query": "9000001"}, {"query": "9999999"}]]:
            client = ScriptedClient({"action": "search", "queries": queries})
            with closing(Catalogue(self.database)) as cat:
                result = ProductAssistant(cat, client).ask("Find these articles")
            self.assertEqual(result["status"], "insufficient_evidence")
            self.assertEqual(result["products"], [])
            self.assertEqual(len(client.calls), 1)

    def test_clarification_and_out_of_scope_do_not_invent_products(self):
        for action in ["clarify", "out_of_scope"]:
            client = ScriptedClient({"action": action, "queries": [], "question": "Which exact length do you need?"})
            with closing(Catalogue(self.database)) as cat:
                result = ProductAssistant(cat, client).ask("Unclear or unrelated question")
            self.assertEqual(result["products"], [])
            self.assertEqual(len(client.calls), 1)
            self.assertEqual(result["status"], "needs_clarification" if action == "clarify" else "out_of_scope")

    def test_arbitrary_sql_filters_and_excessive_queries_are_rejected(self):
        queries = [[{"query": "AX", "sql": "SELECT * FROM products"}], [{"query": "AX", "diameter": 6}],
                   [{"query": "AX", "length_mm": True}], [{"query": "AX"}] * 5]
        for query in queries:
            with self.subTest(query=query), closing(Catalogue(self.database)) as cat, self.assertRaises(AssistantError):
                ProductAssistant(cat, ScriptedClient({"action": "search", "queries": query})).ask("Find a product")

    def test_citations_values_unknown_fields_and_unretrieved_records_are_checked(self):
        with closing(Catalogue(self.database)) as cat:
            records, sources = evidence_context(cat.search("9000001")["results"])
        valid = grounded_answer({"records": list(records.values())})
        validate_answer(valid, records, sources)
        invalid = []
        answer = deepcopy(valid)
        answer["paragraphs"][0]["citations"] = ["S999"]
        invalid.append(answer)
        answer = deepcopy(valid)
        answer["paragraphs"][0]["facts"][1]["value"] = 999
        invalid.append(answer)
        answer = deepcopy(valid)
        answer["paragraphs"][0]["facts"][1]["field"] = "load_capacity"
        invalid.append(answer)
        answer = deepcopy(valid)
        answer["record_ids"] = ["P999"]
        invalid.append(answer)
        answer = deepcopy(valid)
        answer["paragraphs"][0]["facts"] = []
        invalid.append(answer)
        for answer in invalid:
            with self.subTest(answer=answer), self.assertRaises(AssistantError):
                validate_answer(answer, records, sources)

    def test_fact_cannot_cite_a_different_field_source(self):
        with closing(Catalogue(self.database)) as cat:
            records, sources = evidence_context(cat.search("9000001")["results"])
        answer = grounded_answer({"records": list(records.values())})
        answer["paragraphs"][0]["citations"] = records["P1"]["facts"]["material"]["source_ids"]
        with self.assertRaises(AssistantError):
            validate_answer(answer, records, sources)

    def test_empty_and_oversized_questions_do_not_call_model(self):
        client = ScriptedClient()
        with closing(Catalogue(self.database)) as cat:
            assistant = ProductAssistant(cat, client)
            for question in ["", " " * 4, "x" * 3001, None]:
                with self.subTest(question=str(question)[:10]), self.assertRaises(ValueError):
                    assistant.ask(question)
        self.assertEqual(client.calls, [])

    def test_jsonc_configuration_empty_token_environment_override_and_no_secret_repr(self):
        config = self.root / "test-settings.jsonc"
        config.write_text('//TODO: Add token later\n{"base_url":"http://localhost:8000/v1", "model":"' + MODEL + '", "api_key":""}', encoding="utf-8")
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(Settings.load(config).api_key, "")
        with patch.dict(os.environ, {"LLM_API_KEY": "synthetic-test-value"}, clear=True):
            settings = Settings.load(config)
            self.assertEqual(settings.api_key, "synthetic-test-value")
            self.assertNotIn("synthetic-test-value", repr(settings))

    def test_missing_endpoint_and_non_apertus_configuration_are_rejected(self):
        for settings in [Settings(), Settings(base_url="http://localhost/v1", model="another-model"),
                         Settings(base_url="file:///tmp/model"), Settings(base_url="http://localhost/v1", timeout_seconds=0)]:
            with self.subTest(settings=settings), self.assertRaises(ConfigurationError):
                ApertusClient(settings)

    def test_http_client_uses_only_configured_apertus_and_omits_empty_authorization(self):
        with model_endpoint() as (base, seen), closing(Catalogue(self.database)) as cat:
            result = ProductAssistant(cat, ApertusClient(Settings(base_url=base))).ask("Find a 100 mm fastener")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(len(seen), 2)
        self.assertTrue(all(item["path"] == "/v1/chat/completions" for item in seen))
        self.assertTrue(all(item["payload"]["model"] == MODEL for item in seen))
        self.assertTrue(all(item["authorization"] is None for item in seen))

    def test_authentication_error_does_not_expose_token(self):
        with model_endpoint(status=401) as (base, _):
            client = ApertusClient(Settings(base_url=base, api_key="synthetic-test-value"))
            with self.assertRaises(ConfigurationError) as error:
                client.complete([{"role": "user", "content": '{"question":"test"}'}])
            self.assertNotIn("synthetic-test-value", str(error.exception))

    def test_wrong_model_and_truncated_response_are_rejected_without_fallback(self):
        for args in [{"response_model": "another-model"}, {"finish_reason": "length"}]:
            with self.subTest(args=args), model_endpoint(**args) as (base, seen):
                client = ApertusClient(Settings(base_url=base))
                with self.assertRaises(AssistantError):
                    client.complete([{"role": "user", "content": '{"question":"test"}'}])
                self.assertEqual(len(seen), 1)

    def test_unconfigured_assistant_api_returns_actionable_503_without_inference(self):
        def unconfigured():
            return ApertusClient(Settings())

        server = make_server(self.database, 0, client_factory=unconfigured)
        thread = Thread(target=lambda: server.serve_forever(poll_interval=.02), daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with urlopen(base + "/assistant") as response:
                self.assertIn("not configured", response.read().decode())
            request = Request(base + "/api/ask", data=b'{"question":"Find a product"}', headers={"Content-Type": "application/json"})
            with self.assertRaises(HTTPError) as error:
                urlopen(request)
            self.assertEqual(error.exception.code, 503)
            self.assertIn("base_url", json.load(error.exception)["error"])
            request = Request(base + "/api/ask", data=b'{"question":null}', headers={"Content-Type": "application/json"})
            with self.assertRaises(HTTPError) as error:
                urlopen(request)
            self.assertEqual(error.exception.code, 400)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_malformed_model_json_is_rejected(self):
        client = ScriptedClient()
        client.complete = lambda *args, **kwargs: 'This is not a JSON retrieval plan.'
        with closing(Catalogue(self.database)) as cat, self.assertRaises(AssistantError):
            ProductAssistant(cat, client).ask("Find a product")

    def test_assistant_api_html_source_links_and_cross_origin_post(self):
        with model_endpoint() as (model_base, _):
            server = make_server(self.database, 0, client_factory=lambda: ApertusClient(Settings(base_url=model_base)))
            thread = Thread(target=lambda: server.serve_forever(poll_interval=.02), daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                with urlopen(base + "/assistant") as response:
                    self.assertIn("Ask Apertus", response.read().decode())
                request = Request(base + "/api/ask", data=json.dumps({"question": "Find the 100 mm fastener"}).encode(), headers={"Content-Type": "application/json"})
                with urlopen(request) as response:
                    result = json.load(response)
                self.assertEqual(result["status"], "answered")
                with urlopen(base + result["sources"][0]["url"]) as response:
                    self.assertEqual(response.read(5), b"%PDF-")
                request = Request(base + "/assistant", data=urlencode({"question": '<script>alert("test")</script>'}).encode(), headers={"Content-Type": "application/x-www-form-urlencoded"})
                with urlopen(request) as response:
                    html = response.read().decode()
                    self.assertIn("&lt;script&gt;", html)
                    self.assertNotIn("<script>", html)
                request = Request(base + "/api/ask", data=b'{"question":"test"}', headers={"Content-Type": "application/json", "Origin": "https://untrusted.example"})
                with self.assertRaises(HTTPError) as error:
                    urlopen(request)
                self.assertEqual(error.exception.code, 403)
            finally:
                server.shutdown()
                server.server_close()
                thread.join()


if __name__ == "__main__":
    unittest.main()
