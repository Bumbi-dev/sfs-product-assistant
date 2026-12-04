import json
import re
import time
import unicodedata
from pathlib import Path

from .cli import source_labels
from .codes import find_keys
from .config import settings
from .engine import Engine


def fold(text):
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [p.strip(" -•\t") for p in re.split(r"[\n;•|]+", str(value)) if p.strip(" -•\t")]


def contains(answer, fact):
    a, f = fold(answer), fold(fact)
    if not f:
        return False
    if f in a:
        return True
    tokens = [t for t in f.split() if len(t) > 1]
    return bool(tokens) and sum(t in a.split() for t in tokens) / len(tokens) >= 0.8


def load_set(path):
    path = Path(path)
    rows = []
    if path.suffix.lower() == ".jsonl":
        raw = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    else:
        from openpyxl import load_workbook

        data = list(load_workbook(path, read_only=True, data_only=True).worksheets[0].iter_rows(values_only=True))
        header = [str(h or "") for h in data[0]]
        raw = [dict(zip(header, r)) for r in data[1:] if any(r)]
    for number, row in enumerate(raw, start=1):
        low = {str(k).strip().lower().replace(" ", "_"): v for k, v in row.items()}
        pick = lambda *names: next((low[n] for n in names if low.get(n) not in (None, "")), None)
        question = pick("question", "frage")
        if not question:
            continue
        rows.append(
            {
                "id": str(pick("id", "qid") or f"{path.stem}-{number}"),
                "set": path.stem,
                "question": str(question),
                "golden": pick("golden_answer", "answer", "expected_answer", "reference_answer") or "",
                "must": as_list(pick("must_have_facts", "must_have", "musthave")),
                "must_not": as_list(pick("must_not_say", "must_not", "mustnot")),
                "source": str(pick("source_of_truth", "source", "source_document", "sources") or ""),
            }
        )
    return rows


async def judge(engine, item, answer):
    messages = [
        {"role": "system", "content": "You grade answers. Reply with a single digit from 1 (wrong) to 5 (fully correct and complete)."},
        {
            "role": "user",
            "content": f"Question: {item['question']}\n\nReference answer: {item['golden']}\n\nCandidate answer: {answer}\n\nScore:",
        },
    ]
    try:
        reply = await engine.llm.complete(messages, max_tokens=4, temperature=0.0)
        match = re.search(r"[1-5]", reply)
        return int(match.group(0)) if match else None
    except Exception:
        return None


def score_item(engine, item, result):
    answer = result["answer"]
    must = item["must"]
    recall = sum(contains(answer, f) for f in must) / len(must) if must else None
    violations = [f for f in item["must_not"] if contains(answer, f)]
    keys, _ = find_keys(item["source"], engine.store.lexicon) if item["source"] else ([], [])
    cited_keys = set()
    for source in source_labels(result):
        cited_keys |= engine.store.docs[source["doc_id"]]["keys"]
    source_hit = (bool(set(keys) & cited_keys) if keys else None)
    pages = {int(p) for p in re.findall(r"(?:\bp\.?|\bS\.|\bpage|\bpag\.?)\s*(\d+)", item["source"], re.I)}
    page_hit = (any(s["page"] in pages for s in source_labels(result)) if pages else None)
    return {"fact_recall": recall, "violations": violations, "source_hit": source_hit, "page_hit": page_hit}


def mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def fmt(value, pct=True):
    if value is None:
        return "n/a"
    return f"{value * 100:.0f}%" if pct else f"{value:.1f}"


async def run_evaluation(path=None, use_judge=False):
    engine = Engine()
    if not engine.ready:
        raise SystemExit(engine.error)
    target = Path(path) if path else settings.practice_dir
    files = sorted(target.glob("*.jsonl")) if target.is_dir() else [target]
    items = [item for f in files for item in load_set(f)]
    if not items:
        raise SystemExit(f"No questions found in {target}")
    rows = []
    for item in items:
        result = await engine.ask(item["question"])
        metrics = score_item(engine, item, result)
        grade = await judge(engine, item, result["answer"]) if use_judge and item["golden"] else None
        row = {
            **{k: item[k] for k in ("id", "set", "question")},
            "status": result["status"],
            "answer": result["answer"],
            "sources": [s["label"] for s in source_labels(result)],
            "seconds": result["timings"].get("total_s"),
            "judge": grade,
            **metrics,
        }
        rows.append(row)
        print(
            f"{row['id']:<12} {row['status']:<20} recall={fmt(metrics['fact_recall'])} "
            f"source={fmt(metrics['source_hit'] and 1.0 if metrics['source_hit'] is not None else None)} "
            f"violations={len(metrics['violations'])} {row['seconds']}s"
        )
    summary = {
        "questions": len(rows),
        "fact_recall": mean(r["fact_recall"] for r in rows),
        "source_hit": mean(None if r["source_hit"] is None else float(r["source_hit"]) for r in rows),
        "page_hit": mean(None if r["page_hit"] is None else float(r["page_hit"]) for r in rows),
        "must_not_violations": sum(len(r["violations"]) for r in rows),
        "mean_seconds": mean(r["seconds"] for r in rows),
        "judge_mean": mean(r["judge"] for r in rows),
    }
    print("\nSummary")
    print(f"  questions        {summary['questions']}")
    print(f"  fact recall      {fmt(summary['fact_recall'])}")
    print(f"  source hit       {fmt(summary['source_hit'])}")
    print(f"  page hit         {fmt(summary['page_hit'])}")
    print(f"  must-not hits    {summary['must_not_violations']}")
    print(f"  mean latency     {fmt(summary['mean_seconds'], pct=False)}s")
    if use_judge:
        print(f"  judge (1-5)      {fmt(summary['judge_mean'], pct=False)}")
    out_dir = settings.index_dir.parent / "eval"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"results-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nDetails: {out}")
