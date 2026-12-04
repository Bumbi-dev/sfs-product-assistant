import re

MAX_CHARS = 1300
MIN_CHARS = 40

HEADINGS = {
    "description", "application", "product range", "features and benefits", "material",
    "approvals", "technical data", "installation", "packaging", "declaration of performance",
    "beschreibung", "anwendung", "produktprogramm", "merkmale und vorteile", "werkstoff",
    "zulassungen", "technische daten", "descrizione", "applicazione", "gamma di prodotti",
    "materiale", "omologazioni", "caratteristiche e vantaggi", "gamme de produits",
    "matériau", "agréments", "caractéristiques et avantages",
}


def _is_pipe(line):
    return line.count(" | ") >= 2


def _is_header(line):
    return _is_pipe(line) and sum(c.isdigit() for c in line) / max(len(line), 1) < 0.15


def _explode(line):
    if len(line) <= MAX_CHARS * 1.5:
        return [line]
    pieces, buffer = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+", line):
        if len(buffer) + len(sentence) > MAX_CHARS and buffer:
            pieces.append(buffer)
            buffer = ""
        buffer = f"{buffer} {sentence}".strip()
    if buffer:
        pieces.append(buffer)
    return pieces


def split_text(text, max_chars=MAX_CHARS):
    chunks, buffer, size, header = [], [], 0, None

    def flush():
        nonlocal buffer, size
        if buffer:
            chunks.append("\n".join(buffer).strip())
        buffer, size = [], 0

    for raw in text.splitlines():
        for line in _explode(raw.strip()):
            if not line:
                if size >= max_chars * 0.7:
                    flush()
                continue
            if _is_header(line):
                header = line
            if size + len(line) > max_chars and buffer:
                flush()
                if header and _is_pipe(line) and line != header:
                    buffer.append(header)
                    size += len(header)
            buffer.append(line)
            size += len(line) + 1
    flush()
    if len(chunks) > 1 and len(chunks[-1]) < 200:
        tail = chunks.pop()
        chunks[-1] = f"{chunks[-1]}\n{tail}"
    return [c for c in chunks if len(c) >= MIN_CHARS]


def dominant_heading(text):
    best, best_size, current, size = "", 0, "", 0
    for line in text.splitlines():
        candidate = line.strip().strip(":").strip()
        if candidate.lower() in HEADINGS:
            if current and size > best_size:
                best, best_size = current, size
            current, size = candidate, 0
        elif line.strip():
            size += 1
    if current and size > best_size:
        best = current
    return best or current
