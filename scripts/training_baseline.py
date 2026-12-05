"""Run the two public training sets. References are attached only after inference."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sys
from time import perf_counter

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))
from sfs_lookup.assistant import ProductAssistant
from sfs_lookup.catalogue import Catalogue
from sfs_lookup.llm import ApertusClient, AssistantError, Settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New local JSONL results file")
    args = parser.parse_args()
    questions = []
    for name in ("SFS_training_set_10", "SFS_extra_training_set_10"):
        path = PROJECT / "practice_set" / (name + ".jsonl")
        remaining = path.read_text(encoding="utf-8-sig").strip()
        decoder = json.JSONDecoder()
        while remaining:
            row, end = decoder.raw_decode(remaining)
            questions.append(row)
            remaining = remaining[end:].lstrip()
    if len(questions) != 20 or len({q["ID"] for q in questions}) != 20:
        raise ValueError("Expected 20 distinct training questions.")
    client = ApertusClient(Settings.load())
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with closing(Catalogue(PROJECT / "data/catalogue.sqlite3")) as cat, args.output.open("x", encoding="utf-8") as out:
        assistant = ProductAssistant(cat, client)
        for row in questions:
            start = perf_counter()
            try:
                answer = assistant.ask(row["Question"])
                response = {key: answer[key] for key in ("model", "status", "paragraphs", "sources", "clarification", "message", "retrieval")}
            except (AssistantError, ValueError) as error:
                response = {"status": "error", "message": str(error)}
            result = {"reference": row, "response": response, "model": client.model,
                      "elapsed_ms": round(1000 * (perf_counter() - start))}
            out.write(json.dumps(result, ensure_ascii=False) + "\n")
            out.flush()
            print(row["ID"], response["status"], result["elapsed_ms"], flush=True)


if __name__ == "__main__":
    main()
