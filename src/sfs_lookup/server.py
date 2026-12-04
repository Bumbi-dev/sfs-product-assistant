from contextlib import closing
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from .catalogue import Catalogue


def source_link(source):
    return "/source?path=" + quote(source["source_path"], safe="") + "#page=" + str(source["page"])


def cite(source):
    return f'<a target="_blank" rel="noopener" href="{escape(source_link(source), quote=True)}">{escape(Path(source["source_path"]).name)} · PDF page {source["page"]} ↗</a>'


STYLE = """
:root{font:16px/1.6 system-ui,-apple-system,Segoe UI,sans-serif;color:#20252a;background:#f3f4f4}
*{box-sizing:border-box}body{margin:0}header{background:#172028;color:white;border-top:5px solid #d62931}
header>div,main{max-width:1120px;margin:auto;padding:30px 28px}header p{color:#c5ced5;margin:5px 0}
.eyebrow{font-size:12px;text-transform:uppercase;letter-spacing:2px;font-weight:700}h1{font-size:34px;line-height:1.2;margin:12px 0}
h2{font-size:22px;line-height:1.3;margin:0 0 6px}p{margin:8px 0}form,.card,.empty{background:white;border:1px solid #dce0e2;border-radius:12px;padding:24px;margin-bottom:20px}
label{font-size:13px;font-weight:650;display:block}input,select,button{font:inherit;border:1px solid #bec6ca;border-radius:6px;padding:10px 12px;width:100%;background:white;color:#20252a}
input:focus,select:focus,button:focus,a:focus{outline:3px solid #eea8ac;outline-offset:2px}
.search{display:grid;grid-template-columns:1fr 120px;gap:12px;align-items:end}button{background:#ba2029;color:white;border-color:#ba2029;cursor:pointer;font-weight:650}
.filters{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin-top:18px}.hint,.meta{color:#626e77;font-size:13px}.hint{margin-top:10px}
.summary{display:flex;justify-content:space-between;gap:12px;margin:22px 0 12px}.article{display:inline-block;padding:4px 10px;background:#edf1f3;border-radius:5px;font-size:13px}
.description{max-width:900px;color:#4a565f}.facts{display:flex;gap:24px;flex-wrap:wrap;border-top:1px solid #eee;padding-top:12px;margin-top:16px}.fact{min-width:100px}.fact b{display:block;font-size:12px;color:#69747c;font-weight:600}
a{color:#a81923;text-decoration-thickness:1px;text-underline-offset:3px}.sources{border-top:1px solid #eee;margin-top:18px;padding-top:12px;font-size:13px}.sources a{display:inline-block;margin:3px 14px 3px 0}
details{margin-top:12px;font-size:13px}summary{cursor:pointer}blockquote{margin:10px 0;padding:10px 14px;background:#f6f7f8;overflow-wrap:anywhere}
.empty{color:#626e77;text-align:center;padding:46px}.notice{background:#fff4df;padding:12px 16px;border-radius:8px;color:#694b15;font-size:14px}.pagination{display:flex;gap:22px;justify-content:center;margin:24px}
footer{font-size:12px;color:#69747c;padding:22px 0}code{font-family:ui-monospace,monospace} @media(max-width:650px){.filters{grid-template-columns:1fr}.search{grid-template-columns:1fr}header>div,main{padding:24px 16px}h1{font-size:28px}.summary{display:block}.card{padding:18px}}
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
<form action="/" method="get"><div class="search"><label>Article number, product code or requirements<input name="q" value="{value('q')}" placeholder="1814780 · BS-6,1 · fasteners for concrete, 100 mm" maxlength="500"></label><button type="submit">Search</button></div>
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
            body += f'<article class="card"><h2>{escape(product["product_code"])}</h2><span class="article">Article {escape(product["article_number"])}</span><p class="description">{escape(product["description"] or product["family"])}</p><div class="facts">'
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
                body += cite(source) + '<blockquote>' + escape(source["excerpt"]) + '</blockquote>'
            for name, fact in product["attributes"].items():
                body += '<p><strong>' + escape(name.replace("_", " ")) + '</strong> · ' + cite(fact) + '</p><blockquote>' + escape(fact["excerpt"]) + '</blockquote>'
            if product.get("description_source"):
                body += '<p><strong>Description</strong> · ' + cite(product["description_source"]) + '</p>'
            for name, facts in product["conflicts"].items():
                body += '<p><strong>Conflicting ' + escape(name.replace("_", " ")) + '</strong></p>'
                for fact in facts:
                    body += '<p>' + escape(str(fact["value"])) + ' · ' + cite(fact) + '</p><blockquote>' + escape(fact["excerpt"]) + '</blockquote>'
            body += '</details>'
            if product["conflicts"]:
                body += '<p class="notice">Sources disagree on: ' + escape(", ".join(product["conflicts"])) + '. These attributes are excluded from filters.</p>'
            body += '</article>'
        body += '<nav class="pagination" aria-label="Search pages">'
        for offset, label in [(result["offset"] - result["limit"], "← Previous"), (result["offset"] + result["limit"], "Next →")]:
            if 0 <= offset < result["total"]:
                updated = {k: v[0] for k, v in params.items()}
                updated["offset"] = str(offset)
                body += '<a href="/?' + escape(urlencode(updated), quote=True) + '">' + label + '</a>'
        body += '</nav>'
    else:
        body += '<div class="empty"><h2>Start with an identifier.</h2><p>Enter an article number for an exact match, or a product code to compare its available variants.</p></div>'
    body += f'<footer>{report["products"]:,} indexed article/code records · {report["documents_with_products"]} source documents · Local document lookup<br>Scope: English product sheets and standalone German catalogue ranges. Hackathon prototype; verify source documentation before engineering use.</footer></main></body></html>'
    return body.encode("utf-8")


def make_server(database, port=8765):
    database = Path(database).resolve()
    with closing(Catalogue(database)) as catalogue:
        report = catalogue.report()

    class Handler(BaseHTTPRequestHandler):
        def send_body(self, status, body, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            request = urlsplit(self.path)
            params = parse_qs(request.query, keep_blank_values=True)
            if self.headers.get("Host", "").split(":")[0] not in {"localhost", "127.0.0.1"}:
                self.send_error(403)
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
                        self.send_header("Content-Type", "application/pdf")
                        self.send_header("Content-Length", str(path.stat().st_size))
                        self.send_header("Content-Disposition", "inline; filename*=UTF-8''" + quote(path.name))
                        self.send_header("X-Content-Type-Options", "nosniff")
                        self.end_headers()
                        shutil.copyfileobj(stream, self.wfile)
                    return
                if request.path == "/api/stats":
                    public_report = {k: report[k] for k in ["built_at", "products", "documents_scanned", "documents_with_products", "observations", "scope"]}
                    self.send_body(200, json.dumps(public_report).encode(), "application/json; charset=utf-8")
                    return
                if request.path not in {"/", "/api/search"}:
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

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve_catalogue(database, port):
    server = make_server(database, port)
    print(f"SFS Product Lookup: http://127.0.0.1:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
