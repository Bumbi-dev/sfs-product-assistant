import argparse
import asyncio
import csv
import json
from pathlib import Path

from .config import settings


def read_questions(path):
    path = Path(path)
    rows = []
    if path.suffix.lower() == ".jsonl":
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    elif path.suffix.lower() in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook

        sheet = load_workbook(path, read_only=True, data_only=True).worksheets[0]
        data = list(sheet.iter_rows(values_only=True))
        header = [str(h or "").strip() for h in data[0]]
        rows = [dict(zip(header, r)) for r in data[1:] if any(r)]
    elif path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
    else:
        rows = [{"question": line.strip()} for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    questions = []
    for number, row in enumerate(rows, start=1):
        lowered = {str(k).strip().lower().replace(" ", "_"): v for k, v in row.items()}
        text = next((lowered[k] for k in ("question", "frage", "query", "prompt") if lowered.get(k)), None)
        if text is None:
            text = next((v for v in lowered.values() if isinstance(v, str) and v.strip()), "")
        ident = lowered.get("id") or lowered.get("qid") or f"Q{number:03d}"
        if str(text).strip():
            questions.append({"id": str(ident), "question": str(text).strip()})
    return questions


def source_labels(result):
    chosen = [s for s in result["sources"] if s["cited"]]
    if not chosen and result["status"] == "ANSWERED":
        chosen = result["sources"][:3]
    return chosen


async def run_batch(input_path, output_path):
    from openpyxl import Workbook

    from .engine import Engine

    engine = Engine()
    if not engine.ready:
        raise SystemExit(engine.error)
    questions = read_questions(input_path)
    records = []
    for item in questions:
        result = await engine.ask(item["question"])
        sources = source_labels(result)
        record = {
            "id": item["id"],
            "question": item["question"],
            "status": result["status"],
            "answer": result["answer"] or result.get("error", ""),
            "sources": "\n".join(f"[{s['n']}] {s['label']}  ({s['file']})" for s in sources),
            "response_time_s": result["timings"].get("total_s"),
        }
        records.append(record)
        print(f"{item['id']}  {record['status']:<20} {record['response_time_s']}s")
    output = Path(output_path or Path(input_path).with_name(f"{Path(input_path).stem}_answers.xlsx"))
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "answers"
    columns = ["id", "question", "status", "answer", "sources", "response_time_s"]
    sheet.append(columns)
    for record in records:
        sheet.append([record[c] for c in columns])
    for column, width in zip("ABCDEF", (10, 50, 20, 90, 70, 16)):
        sheet.column_dimensions[column].width = width
    workbook.save(output)
    output.with_suffix(".jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8"
    )
    print(f"Wrote {output} and {output.with_suffix('.jsonl')}")


async def run_ask(question):
    from .engine import Engine

    engine = Engine()
    result = await engine.ask(question)
    print(f"[{result['status']}] {result['timings'].get('total_s')}s\n")
    print(result["answer"] or result.get("error", ""))
    shown = [s for s in result["sources"] if s["cited"]] or result["sources"][:3]
    if shown:
        print("\nSources")
        for source in shown:
            print(f"  [{source['n']}] {source['label']}  <{source['file']}>")


def main():
    parser = argparse.ArgumentParser(prog="sfs_assistant")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve")
    ingest = commands.add_parser("ingest")
    ingest.add_argument("--workers", type=int, default=0)
    ask = commands.add_parser("ask")
    ask.add_argument("question", nargs="+")
    batch = commands.add_parser("batch")
    batch.add_argument("input")
    batch.add_argument("-o", "--output")
    evaluate = commands.add_parser("evaluate")
    evaluate.add_argument("path", nargs="?")
    evaluate.add_argument("--judge", action="store_true")
    commands.add_parser("stats")
    args = parser.parse_args()

    if args.command == "serve":
        import uvicorn

        uvicorn.run("sfs_assistant.api:app", host=settings.host, port=settings.port, log_level="info")
    elif args.command == "ingest":
        from .ingest.pipeline import run

        run(args.workers)
    elif args.command == "ask":
        asyncio.run(run_ask(" ".join(args.question)))
    elif args.command == "batch":
        asyncio.run(run_batch(args.input, args.output))
    elif args.command == "evaluate":
        from .evaluate import run_evaluation

        asyncio.run(run_evaluation(args.path, args.judge))
    elif args.command == "stats":
        from .store import Store

        print(json.dumps(Store(settings.index_dir).stats(), indent=2, ensure_ascii=False))
