from contextlib import closing
from html import escape
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from secrets import token_urlsafe
import shutil
from threading import RLock
from time import monotonic
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from .catalogue import Catalogue
from .citations import citation_label
from .assistant import ProductAssistant, model_failure_message
from .llm import ApertusClient, AssistantError, ConfigurationError, Settings


def source_link(source):
    suffix = "" if source["source_path"].casefold().endswith(".xlsx") else "#page=" + str(source["page"])
    return "/source?path=" + quote(source["source_path"], safe="") + suffix


def cite(source):
    return f'<a target="_blank" rel="noopener" href="{escape(source_link(source), quote=True)}">{escape(source.get("citation") or citation_label(source))} ↗</a>'


def quoted_excerpt(value):
    text = str(value).strip()
    if not text.startswith('"'):
        text = '"' + text
    if not text.endswith('"'):
        text += '"'
    return escape(text)


def history_response(result):
    parts = [paragraph.get("text", "").strip() for paragraph in result.get("paragraphs", []) if paragraph.get("text", "").strip()]
    message = (result.get("clarification") or result.get("message") or "").strip()
    if message:
        parts.append(message)
    products = [product.get("product_code", "") for product in result.get("products", []) if product.get("product_code")]
    if products and not parts:
        parts.append("Products: " + ", ".join(products))
    return "\n".join(parts) or result.get("status", "No answer")


def product_title(product):
    category = product.get("category", "product")
    name = category.title() if category and category != "product" else "Common name unknown"
    if category == "fastener":
        # Only refine the documented category from the description's subject,
        # not from a referenced accessory (e.g. "fastener for screws").
        subject = re.split(r"\b(?:for|with|without|to|used)\b", product.get("description", ""), maxsplit=1, flags=re.I)[0]
        match = re.search(r"\b(screw|bolt|rivet|nail|anchor)s?\b", subject, re.I)
        if match:
            name = match.group(1).capitalize()
    return product["product_code"] + " - " + name


STYLE = """
:root{--sfs-red:#eb3c24;--sfs-red-dark:#c92f1b;--sfs-ink:#191919;--sfs-text:#292929;--sfs-muted:#656565;--sfs-border:#e1e1e1;--sfs-soft:#fff1ee;font:16px/1.6 system-ui,-apple-system,Segoe UI,sans-serif;color:var(--sfs-text);background:#f5f5f5}
*{box-sizing:border-box}body{margin:0}header{background:#fff;color:var(--sfs-ink);border-top:6px solid var(--sfs-red);box-shadow:0 2px 12px #0000000a}
header>div,main{max-width:1120px;margin:auto;padding:30px 28px}header p{color:var(--sfs-muted);margin:5px 0}
.eyebrow{font-size:12px;text-transform:uppercase;letter-spacing:2px;font-weight:750;color:var(--sfs-red)}h1{font-size:34px;line-height:1.2;margin:12px 0}
h2{font-size:22px;line-height:1.3;margin:0 0 6px}p{margin:8px 0}form,.card,.empty{background:#fff;border:1px solid var(--sfs-border);border-radius:14px;padding:24px;margin-bottom:20px;box-shadow:0 3px 14px #00000008}
label{font-size:13px;font-weight:650;display:block}input,select,button,textarea{font:inherit;border:1px solid #c9c9c9;border-radius:8px;padding:11px 13px;width:100%;background:#fff;color:var(--sfs-text)}
input:focus,select:focus,button:focus,a:focus,textarea:focus{outline:3px solid #eb3c2440;outline-offset:2px;border-color:var(--sfs-red)}
.search{display:grid;grid-template-columns:1fr 120px;gap:12px;align-items:end}button{background:var(--sfs-red);color:#fff;border-color:var(--sfs-red);cursor:pointer;font-weight:700;transition:background .15s,transform .15s}button:hover{background:var(--sfs-red-dark);border-color:var(--sfs-red-dark)}button:active{transform:translateY(1px)}
.filters{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin-top:18px}.hint,.meta{color:var(--sfs-muted);font-size:13px}.hint{margin-top:10px}
.summary{display:flex;justify-content:space-between;gap:12px;margin:22px 0 12px}.article{display:inline-block;padding:4px 10px;background:var(--sfs-soft);color:var(--sfs-red-dark);border-radius:999px;font-size:13px;font-weight:650}
.description{max-width:900px;color:#4a4a4a}.facts{display:flex;gap:24px;flex-wrap:wrap;border-top:1px solid var(--sfs-border);padding-top:12px;margin-top:16px}.fact{min-width:100px}.fact b{display:block;font-size:12px;color:var(--sfs-muted);font-weight:650}
a{color:#c92f1b;text-decoration-thickness:1px;text-underline-offset:3px}a:hover{color:#9e2114}.sources{border-top:1px solid var(--sfs-border);margin-top:18px;padding-top:12px;font-size:13px}.sources a{display:inline-block;margin:3px 14px 3px 0}
details{margin-top:12px;font-size:13px}summary{cursor:pointer;font-weight:650;color:var(--sfs-ink)}blockquote{margin:10px 0;padding:12px 15px;background:#f7f7f7;border-left:3px solid var(--sfs-red);border-radius:0 8px 8px 0;overflow-wrap:anywhere}
.empty{color:var(--sfs-muted);text-align:center;padding:46px}.notice{background:var(--sfs-soft);padding:12px 16px;border-left:3px solid var(--sfs-red);border-radius:8px;color:#57312a;font-size:14px}.pagination{display:flex;gap:22px;justify-content:center;margin:24px}
.answer-card{border-radius:14px;overflow-wrap:anywhere;border-top:3px solid var(--sfs-red)}.answer-card .summary{margin:0 0 18px}.answer-product+.answer-product{border-top:1px solid var(--sfs-border);margin-top:18px;padding-top:18px}.answer-product .sources{border:0;margin:6px 0 0;padding:0}.answer-card>details.sources{margin-top:20px}.answer-card>details.sources summary{font-weight:700}.conversation{border-left:3px solid var(--sfs-red);background:#fff8f6;padding:12px 16px;margin:12px 0 24px;border-radius:0 10px 10px 0}.conversation p{margin:4px 0}.conversation-entry{margin:0 0 14px}.reset-link{font-size:13px;margin-left:12px}
footer{font-size:12px;color:var(--sfs-muted);padding:22px 0;border-top:1px solid var(--sfs-border)}code{font-family:ui-monospace,monospace}nav.tabs{display:flex;gap:8px;margin:0 0 20px;border-bottom:1px solid var(--sfs-border);padding-bottom:10px}nav.tabs a{padding:7px 12px;border-radius:7px;text-decoration:none;font-weight:650}nav.tabs a[aria-current="page"]{background:var(--sfs-soft);color:var(--sfs-red-dark)}.ask-button{width:auto;min-width:170px;margin-top:12px}textarea{resize:vertical;min-height:110px}.answer-paragraph{margin:16px 0}sup a{padding:0 3px} @media(max-width:650px){.filters{grid-template-columns:1fr}.search{grid-template-columns:1fr}header>div,main{padding:24px 16px}h1{font-size:28px}.summary{display:block}.card{padding:18px}}
"""


def render_page(report, params, result=None, error=""):
    def value(name):
        return escape(params.get(name, [""])[0], quote=True)

    options = '<option value="">Any documented substrate</option>'
    for substrate in ["steel", "timber", "concrete", "aerated concrete", "lightweight concrete"]:
        selected = " selected" if params.get("substrate", [""])[0] == substrate else ""
        options += f'<option value="{substrate}"{selected}>{substrate.title()}</option>'
    body = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SFS Product Lookup</title><style>{STYLE}</style></head>
<body><header><div><span class="eyebrow">SFS / Product knowledge</span><h1>Find the right product record.</h1><p>Search article numbers, product codes and documented requirements.</p></div></header><main>
<nav class="tabs"><a href="/assistant">Ask SFS Assistant</a><a href="/lookup">Product lookup</a></nav>
<form action="/lookup" method="get"><div class="search"><label>Article number, product code or requirements<input name="q" value="{value('q')}" placeholder="1814780 · BS-6,1 · fasteners for concrete, 100 mm" maxlength="500"></label><button type="submit">Search</button></div>
<div class="filters"><label>Exact length (mm)<input name="length_mm" type="number" min="0.01" step="any" value="{value('length_mm')}" placeholder="e.g. 100"></label><label>Substrate<select name="substrate">{options}</select></label><label>Material contains<input name="material" value="{value('material')}" placeholder="e.g. carbon steel"></label></div>
<p class="hint">Try <a href="/?q=1814780">1814780</a> or <a href="/?q=BS-6%2C1">BS-6,1</a>. Filters require explicit evidence; unknown values are excluded.</p></form>
"""
    if error:
        body += '<p class="notice" role="alert">' + escape(error) + '</p>'
    elif result and (result["query"] or result["filters"]):
        body += f'<div class="summary" role="status"><strong>{result["total"]} matching records</strong><span class="meta">{escape(result["match_type"].replace("_", " "))} · {result["elapsed_ms"]} ms</span></div>'
        if result["message"]:
            body += '<p class="notice">' + escape(result["message"]) + '</p>'
        for product in result["results"]:
            body += f'<article class="card"><h2>{escape(product_title(product))}</h2><span class="article">Article {escape(product["article_number"])}</span><p class="description">{escape(product["description"] or product["family"])}</p><div class="facts">'
            for name, label in [("length_mm", "Length (mm)"), ("thread_length_mm", "Thread length (mm)"), ("material", "Material"), ("substrates", "Substrates")]:
                fact = product["attributes"].get(name)
                content = "Unknown"
                if fact:
                    val = fact["value"]
                    if isinstance(val, list):
                        val = ", ".join(val)
                    elif isinstance(val, float):
                        val = f"{val:g}"
                    content = f'<a title="Supporting evidence · PDF page {fact["page"]}" href="{escape(source_link(fact), quote=True)}" target="_blank" rel="noopener">{escape(str(val))}</a>'
                body += f'<div class="fact"><b>{label}</b>{content}</div>'
            body += '</div><div class="sources"><strong>Source rows</strong><br>' + " ".join(cite(s) for s in product["sources"]) + '</div>'
            body += '<details><summary>Show documented evidence</summary>'
            for source in product["sources"]:
                body += cite(source) + '<blockquote>' + quoted_excerpt(source["excerpt"]) + '</blockquote>'
            for name, fact in product["attributes"].items():
                    body += '<p><strong>' + escape(name.replace("_", " ")) + '</strong> · ' + cite(fact) + '</p><blockquote>' + quoted_excerpt(fact["excerpt"]) + '</blockquote>'
            if product.get("description_source"):
                body += '<p><strong>Description</strong> · ' + cite(product["description_source"]) + '</p>'
            for name, facts in product["conflicts"].items():
                body += '<p><strong>Conflicting ' + escape(name.replace("_", " ")) + '</strong></p>'
                for fact in facts:
                    body += '<p>' + escape(str(fact["value"])) + ' · ' + cite(fact) + '</p><blockquote>' + quoted_excerpt(fact["excerpt"]) + '</blockquote>'
            body += '</details>'
            if product["conflicts"]:
                body += '<p class="notice">Sources disagree on: ' + escape(", ".join(product["conflicts"])) + '. These attributes are excluded from filters.</p>'
            body += '</article>'
        body += '<nav class="pagination" aria-label="Search pages">'
        for offset, label in [(result["offset"] - result["limit"], "← Previous"), (result["offset"] + result["limit"], "Next →")]:
            if 0 <= offset < result["total"]:
                updated = {k: v[0] for k, v in params.items()}
                updated["offset"] = str(offset)
                body += '<a href="/lookup?' + escape(urlencode(updated), quote=True) + '">' + label + '</a>'
        body += '</nav>'
    else:
        body += '<div class="empty"><h2>Start with an identifier.</h2><p>Enter an article number for an exact match, or a product code to compare its available variants.</p></div>'
    body += f'<footer>{report["products"]:,} indexed article/code records · {report["documents_with_products"]} source documents · Local document lookup<br>Scope: English product sheets and standalone German catalogue ranges. Hackathon prototype; verify source documentation before engineering use.</footer></main></body></html>'
    return body.encode("utf-8")


def render_assistant_page(report, question="", result=None, error="", configuration_error="", history=()):
    body = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>SFS Assistant</title><style>{STYLE}</style></head>
<body><header><div><span class="eyebrow">SFS / Product Assistant</span><h1>Ask about your products.</h1><p>Answers and comparisons grounded in the local catalogue, with document sources.</p></div></header><main>
<nav class="tabs"><a href="/assistant" aria-current="page">Ask SFS Assistant</a><a href="/lookup">Product lookup</a></nav>
<form action="/assistant" method="post"><label>Your product question<textarea name="question" required maxlength="3000" rows="4" placeholder="What is article 1814780? Compare two article numbers, or ask for fasteners for concrete, 100 mm.">{escape(question)}</textarea></label><button class="ask-button" type="submit">Ask SFS Assistant</button><a class="reset-link" href="/assistant?new=1">Start a new question</a><p class="hint">Ask about documented identifiers, dimensions, material and substrates. Missing evidence stays unknown.</p></form>'''
    if history:
        body += '<section class="conversation" aria-label="Conversation history"><h2>Conversation history</h2>'
        for turn in history:
            body += '<div class="conversation-entry"><p><strong>You:</strong> ' + escape(turn["question"]) + '</p><p><strong>Assistant:</strong> ' + escape(turn.get("response", "")) + '</p></div>'
        body += '</section>'
    if configuration_error:
        body += '<p class="notice" role="status">' + escape(configuration_error) + '</p>'
    if error:
        body += '<p class="notice" role="alert">' + escape(error) + '</p>'
    if result:
        body += '<section class="card answer-card" aria-label="Product answer">'
        for product in result["products"]:
            body += '<div class="answer-product"><h2>' + escape(product_title(product)) + '</h2>'
            if product.get("description"):
                body += '<p class="description">' + escape(product["description"])
                if product.get("description_source"):
                    body += ' ' + cite(product["description_source"])
                body += '</p>'
            else:
                body += '<p class="description">Description not documented.</p>'
            body += '<span class="article">Article ' + escape(product["article_number"]) + '</span><div class="sources">' + " ".join(cite(source) for source in product["sources"]) + '</div></div>'
        if not result["products"]:
            body += '<h2>Answer</h2>'
        body += '<div class="summary" role="status"><strong>' + escape(result["status"].replace("_", " ").title()) + '</strong><span class="meta">SFS Assistant | ' + f'{result["elapsed_ms"]} ms</span></div>'
        if result["message"] or result["clarification"]:
            body += '<p class="notice">' + escape(result["clarification"] or result["message"]) + '</p>'
        if result["paragraphs"] and result["model"] != "SQLite":
            for paragraph in result["paragraphs"]:
                citations = " ".join(f'<a href="#citation-{escape(identifier, quote=True)}">[{escape(identifier)}]</a>' for identifier in paragraph["citations"])
                body += '<p class="answer-paragraph">' + escape(paragraph["text"]) + '<sup>' + citations + '</sup></p>'
        if result["status"] == "answered" and any(item["truncated"] for item in result["retrieval"]):
            body += '<p class="notice">This answer uses a limited selection of matching records. Narrow the question to exact article numbers for a full comparison of those variants.</p>'
        if result["sources"]:
            body += '<details class="sources"><summary>Supporting evidence</summary>'
            for source in result["sources"]:
                body += '<div id="citation-' + escape(source["id"], quote=True) + '"><strong>[' + escape(source["id"]) + ']</strong> ' + cite(source) + '<blockquote>' + quoted_excerpt(source["excerpt"]) + '</blockquote></div>'
            body += '</details>'
        body += '</section>'
    elif not error and not configuration_error:
        body += '<div class="empty"><h2>Start with a product or project.</h2><p>The SFS Assistant searches the catalogue and supporting documents before answering.</p></div>'
    body += f'<footer>{report["products"]:,} catalogue records | SFS Assistant | Verify source documentation before engineering use.</footer></main></body></html>'
    return body.encode("utf-8")


def make_server(database, port=8765, *, config_path=None, client_factory=None):
    database = Path(database).resolve()
    with closing(Catalogue(database)) as catalogue:
        report = catalogue.report()
    conversations = {}
    conversation_lock = RLock()

    class Handler(BaseHTTPRequestHandler):
        def conversation_id(self):
            try:
                cookie = SimpleCookie(self.headers.get("Cookie", ""))
                identifier = cookie["sfs_conversation"].value
                return identifier if re.fullmatch(r"[A-Za-z0-9_-]{20,100}", identifier) else None
            except (KeyError, ValueError):
                return None

        def conversation(self):
            identifier = self.conversation_id()
            with conversation_lock:
                cutoff = monotonic() - 7200
                for key in list(conversations):
                    if conversations[key]["updated"] < cutoff:
                        del conversations[key]
                state = conversations.get(identifier)
                return identifier, dict(state) if state else None

        def trusted_origin(self):
            try:
                host = urlsplit("http://" + self.headers.get("Host", ""))
                if host.hostname not in {"localhost", "127.0.0.1"} or host.port != self.server.server_port:
                    return False
                origin = self.headers.get("Origin")
                if origin and origin != "http://" + self.headers["Host"]:
                    return False
                return True
            except ValueError:
                return False

        def client(self):
            return client_factory() if client_factory else ApertusClient(Settings.load(config_path))

        def send_body(self, status, body, content_type, *, cookie=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            request = urlsplit(self.path)
            params = parse_qs(request.query, keep_blank_values=True)
            if not self.trusted_origin():
                self.send_error(403)
                return
            if request.path == "/assistant" or (request.path == "/" and not params):
                identifier, state = self.conversation()
                if params.get("new") == ["1"]:
                    with conversation_lock:
                        conversations.pop(identifier, None)
                    state = None
                configuration_error = ""
                try:
                    self.client()
                except ConfigurationError as error:
                    configuration_error = str(error)
                self.send_body(200, render_assistant_page(
                    report, result=state.get("result") if state else None,
                    history=state.get("history", ()) if state else (),
                    configuration_error=configuration_error
                ), "text/html; charset=utf-8", cookie="sfs_conversation=; Path=/assistant; Max-Age=0; HttpOnly; SameSite=Lax" if params.get("new") == ["1"] else None)
                return
            with closing(Catalogue(database)) as catalogue:
                if request.path == "/source":
                    try:
                        path = catalogue.source_file(params.get("path", [""])[0])
                        stream = path.open("rb")
                    except (ValueError, OSError):
                        self.send_error(404, "Source document unavailable")
                        return
                    with stream:
                        self.send_response(200)
                        self.send_header("Content-Type", "application/pdf" if path.suffix.casefold() == ".pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                        self.send_header("Content-Length", str(path.stat().st_size))
                        self.send_header("Content-Disposition", ("inline" if path.suffix.casefold() == ".pdf" else "attachment") + "; filename*=UTF-8''" + quote(path.name))
                        self.send_header("X-Content-Type-Options", "nosniff")
                        self.end_headers()
                        shutil.copyfileobj(stream, self.wfile)
                    return
                if request.path == "/api/stats":
                    public_report = {k: report[k] for k in ["built_at", "products", "documents_scanned", "documents_with_products", "observations", "scope"]}
                    self.send_body(200, json.dumps(public_report).encode(), "application/json; charset=utf-8")
                    return
                if request.path not in {"/", "/lookup", "/api/search"}:
                    self.send_error(404)
                    return
                try:
                    def get(name):
                        return params.get(name, [""])[0]
                    result = catalogue.search(get("q"), length_mm=float(get("length_mm")) if get("length_mm") else None,
                                              substrate=get("substrate") or None, material=get("material") or None,
                                              limit=int(get("limit") or 25), offset=int(get("offset") or 0))
                except ValueError as error:
                    if request.path == "/api/search":
                        self.send_body(400, json.dumps({"error": str(error)}).encode(), "application/json; charset=utf-8")
                    else:
                        self.send_body(400, render_page(report, params, error=str(error)), "text/html; charset=utf-8")
                    return
                if request.path == "/api/search":
                    for product in result["results"]:
                        for source in product["sources"]:
                            source["url"] = source_link(source)
                    self.send_body(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                else:
                    self.send_body(200, render_page(report, params, result), "text/html; charset=utf-8")

        def do_POST(self):
            request = urlsplit(self.path)
            if not self.trusted_origin():
                self.send_error(403)
                return
            if request.path not in {"/assistant", "/api/ask"}:
                self.send_error(404)
                return
            api = request.path == "/api/ask"
            question = ""
            identifier, state = self.conversation() if not api else (None, None)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 16_384:
                    raise ValueError("Provide a question in a request body no larger than 16 KB.")
                raw = self.rfile.read(length).decode("utf-8")
                content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip()
                if api:
                    if content_type != "application/json":
                        raise ValueError("Use application/json for /api/ask.")
                    payload = json.loads(raw)
                    if not isinstance(payload, dict) or set(payload) != {"question"}:
                        raise ValueError("Provide a JSON object containing only question.")
                    question = payload["question"]
                else:
                    if content_type != "application/x-www-form-urlencoded":
                        raise ValueError("Use the assistant question form.")
                    question = parse_qs(raw, keep_blank_values=True).get("question", [""])[0]
                if not isinstance(question, str) or not 1 <= len(question.strip()) <= 3000:
                    raise ValueError("Ask a product question between 1 and 3000 characters.")
                with closing(Catalogue(database)) as catalogue:
                    prior_turns = (state.get("questions") or state.get("pending") or ())[-4:] if state else ()
                    result = ProductAssistant(catalogue, self.client()).ask(question, history=prior_turns)
            except (ValueError, UnicodeError) as error:
                status, message = 400, "Invalid question or request format. " + (str(error) if not isinstance(error, (json.JSONDecodeError, UnicodeError)) else "Check the request encoding.")
            except AssistantError as error:
                status = error.status_code
                message = model_failure_message(question) if "invalid structured response" in str(error).casefold() else str(error)
            else:
                if api:
                    self.send_body(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                else:
                    earlier = state.get("history", []) if state else []
                    turn = {"question": question, "response": history_response(result)}
                    history = (earlier + [turn])[-20:]
                    questions = history[-4:]
                    identifier = identifier if state else token_urlsafe(24)
                    with conversation_lock:
                        if len(conversations) >= 50 and identifier not in conversations:
                            oldest = min(conversations, key=lambda key: conversations[key]["updated"])
                            del conversations[oldest]
                        conversations[identifier] = {"history": history, "questions": questions,
                                                     "result": result, "updated": monotonic()}
                    self.send_body(200, render_assistant_page(report, "", result, history=earlier),
                                   "text/html; charset=utf-8", cookie=f"sfs_conversation={identifier}; Path=/assistant; HttpOnly; SameSite=Lax")
                return
            if api:
                self.send_body(status, json.dumps({"error": message}).encode("utf-8"), "application/json; charset=utf-8")
            else:
                self.send_body(status, render_assistant_page(report, question if isinstance(question, str) else "", error=message), "text/html; charset=utf-8")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve_catalogue(database, port, config_path=None):
    server = make_server(database, port, config_path=config_path)
    print(f"SFS Product Lookup: http://127.0.0.1:{server.server_port}", flush=True)
    print(f"Ask SFS Assistant: http://127.0.0.1:{server.server_port}/assistant", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
