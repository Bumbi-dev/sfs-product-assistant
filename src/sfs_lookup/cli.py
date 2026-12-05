import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sys

from .catalogue import Catalogue, build_catalogue
from .llm import AssistantError


PROJECT = Path(__file__).resolve().parents[2]


def find_dataset():
    if os.environ.get("SFS_DATASET_DIR"):
        return Path(os.environ["SFS_DATASET_DIR"])
    roots = [PROJECT]
    git_file = PROJECT / ".git"
    if git_file.is_file():
        gitdir = Path(git_file.read_text(encoding="utf-8").strip().removeprefix("gitdir: "))
        if not gitdir.is_absolute():
            gitdir = PROJECT / gitdir
        roots.append(gitdir.resolve().parents[2])
    for root in roots:
        for candidate in sorted(root.glob("SFS_HackApertus*")):
            if (candidate / "Product Sheets").is_dir():
                return candidate
    raise ValueError("Dataset not found. Pass --dataset PATH or set SFS_DATASET_DIR.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Local SFS product lookup with document evidence")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("ingest", help="Build a local catalogue from PDFs")
    ingest.add_argument("--dataset", type=Path)
    ingest.add_argument("--sheets-only", action="store_true", help="Omit the German catalogue")
    evidence = commands.add_parser("index-evidence", help="Build local page-cited product-sheet prose index")
    evidence.add_argument("--dataset", type=Path)
    search = commands.add_parser("search", help="Search the catalogue")
    search.add_argument("query", nargs="?", default="")
    search.add_argument("--length-mm", type=float)
    search.add_argument("--substrate")
    search.add_argument("--material")
    search.add_argument("--limit", type=int, default=25)
    search.add_argument("--offset", type=int, default=0)
    search.add_argument("--json", action="store_true")
    serve = commands.add_parser("serve", help="Open the local browser interface and JSON API")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--config", type=Path, help="Apertus JSONC settings (default: config/apertus.local.jsonc)")
    ask = commands.add_parser("ask", help="Ask SFS Assistant a question grounded in the local catalogue")
    ask.add_argument("question")
    ask.add_argument("--config", type=Path)
    ask.add_argument("--json", action="store_true")
    stats = commands.add_parser("stats", help="Show extraction coverage and warnings")
    for command in [ingest, evidence, search, serve, ask, stats]:
        command.add_argument("--db", type=Path, default=Path(os.environ.get("SFS_DB_PATH", PROJECT / "data" / "catalogue.sqlite3")))
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        if args.command == "ingest":
            report = build_catalogue(args.dataset or find_dataset(), args.db, not args.sheets_only)
            from .evidence import build_evidence_index
            evidence_report = build_evidence_index(args.dataset or find_dataset(), args.db.with_name("evidence.sqlite3"))
            print(f"Indexed {report['products']} article/code records from {report['documents_with_products']}/{report['documents_scanned']} PDFs.")
            print(f"Indexed {evidence_report['passages']} cited evidence passages from {evidence_report['documents']} local source documents.")
            print(f"Catalogue: {args.db.resolve()}")
            print(f"Coverage report: {args.db.with_suffix('.report.json').resolve()}")
        elif args.command == "index-evidence":
            from .evidence import build_evidence_index
            result = build_evidence_index(args.dataset or find_dataset(), args.db.with_name("evidence.sqlite3"))
            print(f"Indexed {result['passages']} cited evidence passages from {result['documents']} local source documents.")
            print(f"Local evidence index: {result['database']}")
        elif args.command == "serve":
            from .server import serve_catalogue
            serve_catalogue(args.db, args.port, args.config)
        else:
            with closing(Catalogue(args.db)) as catalogue:
                if args.command == "stats":
                    print(json.dumps(catalogue.report(), ensure_ascii=False, indent=2))
                    return 0
                if args.command == "ask":
                    from .assistant import ProductAssistant
                    from .llm import ApertusClient, Settings
                    result = ProductAssistant(catalogue, ApertusClient(Settings.load(args.config))).ask(args.question)
                    if args.json:
                        print(json.dumps(result, ensure_ascii=False, indent=2))
                    else:
                        print(f"SFS Assistant | {result['status']} | {result['elapsed_ms']} ms")
                        for paragraph in result["paragraphs"]:
                            print("\n" + paragraph["text"] + " " + " ".join(f"[{source}]" for source in paragraph["citations"]))
                        if result["clarification"] or result["message"]:
                            print(result["clarification"] or result["message"])
                        for source in result["sources"]:
                            path = catalogue.source_file(source["source_path"])
                            suffix = "" if path.suffix.casefold() == ".xlsx" else f"#page={source['page']}"
                            print(f"[{source['id']}] {source['citation']} · {path.as_uri()}{suffix}")
                    return 0
                result = catalogue.search(args.query, length_mm=args.length_mm, substrate=args.substrate, material=args.material, limit=args.limit, offset=args.offset)
                if args.json:
                    print(json.dumps(result, ensure_ascii=False, indent=2))
                else:
                    print(f"{result['total']} match(es) | {result['match_type']} | {result['elapsed_ms']} ms")
                    for product in result["results"]:
                        print(f"\n{product['product_code']} | Article {product['article_number']}")
                        print(product["description"])
                        for key, fact in product["attributes"].items():
                            print(f"  {key}: {fact['value']} [{fact['source_path']}, PDF page {fact['page']}]")
                        for source in product["sources"]:
                            path = catalogue.source_file(source["source_path"])
                            print(f"  {source['citation']} · {path.as_uri()}#page={source['page']}")
                    if result["message"]:
                        print(result["message"])
        return 0
    except (AssistantError, ValueError, OSError) as error:
        parser.error(str(error))
    return 2
