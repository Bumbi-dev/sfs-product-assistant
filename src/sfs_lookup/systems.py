"""Ground comparisons of fastening systems in the overview's table headers."""
import json
from pathlib import Path
import re
from urllib.parse import quote

from .llm import AssistantError, read_json


NAMES = {"isofast", "isotak", "isoweld"}
TERMS = {
    "Seam fastening system": ("Saumbefestigung", "Fixation en lisière", "Fissaggio nel sormonto"),
    "Field fastening system": ("Feldbefestigung", "Fixation en plein champ", "Fissaggio in campo"),
    "Full metallic system": ("Vollmetallsystem", "Système entièrement métallique", "Sistema interamente metallico"),
    "Sleeve system": ("Tüllensystem", "Système à douille", "Sistema con manicotto"),
    "Stress plate": ("Lastverteilteller", "Plaquette de répartition", "Piastra di ripartizione"),
    "Sleeve": ("Tülle", "Douille", "Manicotto"),
}
COMPARISON_WORDS = set("""what is are the difference differences between and compare versus vs systems
    was ist der die unterschied unterschiede zwischen und vergleiche systeme
    quelle quelles est sont la les différence différences entre et comparer systèmes
    qual quale quali è sono le il differenza differenze tra fra e confronta sistemi""".split())


def requested_systems(question):
    words = re.findall(r"\w+", question.casefold())
    names = list(dict.fromkeys(word for word in words if word in NAMES))
    if len(names) >= 2 and set(words) <= NAMES | COMPARISON_WORDS:
        return names
    return []


def overview_paths(report):
    return [row["source_path"] for row in report.get("coverage", [])
            if re.fullmatch(r"Product Sheets/[^/]+/System and Product Overview_[^/]+_EN_V[\d.]+\.pdf",
                            row["source_path"], re.I)]


def header_evidence(path):
    import pymupdf

    with pymupdf.open(path) as document:
        lines = []
        for block in document[0].get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)["blocks"]:
            for line in block.get("lines", []):
                text = "".join(span["text"] for span in line["spans"]).strip()
                lines.append((line["bbox"][0], line["bbox"][1], text))
    anchors = sorted((x, y, text.replace("®", "").strip().lower()) for x, y, text in lines
                     if text.replace("®", "").strip().lower() in NAMES)
    if len(anchors) != 3 or {name for _, _, name in anchors} != NAMES or max(a[1] for a in anchors) - min(a[1] for a in anchors) > 3:
        return {}
    headers = {"Seam fastening system", "Field fastening system", "Full metallic system",
               "Sleeve system", "Sleeve", "Stress plate", "Sleeve + stress plate"}
    result = {}
    for i, (left, top, name) in enumerate(anchors):
        right = anchors[i + 1][0] - 1 if i + 1 < len(anchors) else float("inf")
        # Stop at the first non-header row, before the product codes and matrix.
        column = sorted((y, x, text) for x, y, text in lines if left - 1 <= x < right and y > top + 3)
        rows = []
        for y, x, text in column:
            if text not in headers:
                break
            rows.append((x, y, text))
        if not rows or rows[0][2] not in {"Seam fastening system", "Field fastening system"}:
            return {}
        method = rows[0][2]
        options = [(x, y, text) for x, y, text in rows if text in {"Full metallic system", "Sleeve system"}]
        choices = []
        for j, (x, y, option) in enumerate(options):
            end = options[j + 1][0] - 1 if j + 1 < len(options) else right
            parts = [text for cx, cy, text in rows if cy > y + 3 and x - 1 <= cx < end]
            choices.append(option + (" with " + " OR ".join(parts) if parts else ""))
        if not choices:
            return {}
        result[name] = [method] + choices
    return result


def compare_systems(catalogue, client, question, names):
    paths = overview_paths(catalogue.report())
    if len(paths) != 1:
        return None
    relative = paths[0]
    try:
        evidence = header_evidence(catalogue.source_file(relative))
    except (OSError, ValueError, RuntimeError):
        return None
    if any(name not in evidence for name in names):
        return None
    language = "German" if re.search(r"\b(was|unterschiede?|vergleiche|und)\b", question, re.I) else (
        "French" if re.search(r"\b(quelle|quelles|comparer|et)\b", question, re.I) else (
        "Italian" if re.search(r"\b(qual|quale|quali|differenz[ae]|confronta|tra|fra)\b", question, re.I) else "English"))
    prompt = ("Compare the named systems using only their table headings. For each system select the "
              "heading that best distinguishes it from the other requested systems. Return only a single "
              "JSON object mapping each system name to one exact heading from its own list.")
    content = json.dumps({"question": question, "headings": {name: evidence[name] for name in names}}, ensure_ascii=False)
    # Keep a deterministic evidence-grounded fallback when the endpoint returns
    # malformed JSON or is temporarily unavailable. The model is still used when
    # it responds correctly; the fallback exposes all documented alternatives
    # rather than crashing the browser request.
    answers = {name: evidence[name][1] for name in names}
    try:
        raw = client.complete([{"role": "system", "content": prompt}, {"role": "user", "content": content}], max_tokens=650)
        parsed = read_json(raw.strip().removeprefix("```json").removesuffix("```").strip())
        if not isinstance(parsed, dict) or set(parsed) != set(names):
            raise ValueError()
        for name in names:
            answer = parsed[name]
            if not isinstance(answer, str):
                raise ValueError()
            heading = next((h for h in evidence[name] if h.casefold() == answer.strip().casefold()), None)
            if not heading:
                raise ValueError()
            answers[name] = heading
    except (AssistantError, OSError, ValueError, TypeError, AttributeError, json.JSONDecodeError):
        pass
    title, source_language, version = Path(relative).stem.rsplit("_", 2)
    label = f"{title.replace('_', ' ')} | {source_language} | {version}, p. 1 (system header row)"
    paragraphs, sources = [], []
    for i, name in enumerate(names, 1):
        sid = f"S{i}"
        sources.append({"id": sid, "source_path": relative, "page": 1, "citation": label,
                        "excerpt": name + " — " + " · ".join(evidence[name]),
                        "url": "/source?path=" + quote(relative, safe="") + "#page=1"})
        # Show the selected option first and preserve all documented alternatives.
        options = sorted(evidence[name][1:], key=lambda choice: choice != answers[name])
        parts = [evidence[name][0]] + options
        if language != "English":
            i_lang = ("German", "French", "Italian").index(language)
            for term, translations in TERMS.items():
                parts = [re.sub(re.escape(term), translations[i_lang], part, flags=re.I) for part in parts]
            join_with, join_or = [(" mit ", " oder "), (" avec ", " ou "), (" con ", " o ")][i_lang]
            parts = [part.replace(" with ", join_with).replace(" OR ", join_or) for part in parts]
        text = f"{name} — {parts[0]}. " + " / ".join(parts[1:]) + "."
        paragraphs.append({"text": text, "citations": [sid],
                           "facts": [{"system": name, "headings": evidence[name]}]})
    return {"status": "answered", "paragraphs": paragraphs, "sources": sources}
