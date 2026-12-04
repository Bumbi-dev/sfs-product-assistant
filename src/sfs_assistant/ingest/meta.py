import re
from pathlib import Path

from ..codes import display, file_codes, squash

RULES = [
    (r"product\s*sheet", "Product Sheet"),
    (r"\bdops?\b|declaration", "Declaration of Performance"),
    (r"warrant", "Warranty"),
    (r"fr\s*infos?", "FR Info"),
    (r"fr\s*images?", "FR Image"),
    (r"catalog", "Catalogue"),
    (r"\bepds?\b", "EPD"),
    (r"\beta\b", "ETA"),
    (r"coc", "FM CoC"),
    (r"hardboard", "Hardboard recommendation"),
    (r"operating", "Operating instructions"),
    (r"contact", "Contact sheet"),
    (r"safety\s*factor", "Partial safety factors"),
    (r"roof\s*calculator", "Roof Calculator"),
    (r"pull-?\s*through", "Pull-through values"),
    (r"transcript|video", "Training video"),
]
COMPILED = [(re.compile(pattern, re.I), label) for pattern, label in RULES]
VERSION = re.compile(r"(?<![A-Za-z0-9])V\d+(?:[._]\d+)*(?![A-Za-z0-9])")
YEAR = re.compile(r"(?<!\d)(20[12]\d)(?!\d)")
LANG_TOKENS = {"EN", "DE", "FR", "IT"}


def doc_type(rel):
    parts = list(Path(rel).parts)
    parts[-1] = Path(parts[-1]).with_suffix("").name
    for part in parts:
        clean = re.sub(r"^\d+\s*", "", part)
        for pattern, label in COMPILED:
            if pattern.search(clean):
                return label
    return "Document"


def doc_lang(stem):
    if re.search(r"(?<![a-z0-9])dt-en(?![a-z])", stem.lower()):
        return "DE/EN"
    for token in re.split(r"[_.\s]+", stem.upper()):
        if token in LANG_TOKENS:
            return token
    return ""


def doc_meta(rel, lexicon):
    path = Path(rel)
    stem = path.with_suffix("").name
    codes = file_codes(rel)
    keys = [squash(code) for code in codes if squash(code) in lexicon]
    version = VERSION.search(stem)
    year = YEAR.search(stem) or YEAR.search(path.parent.as_posix())
    return {
        "path": path.as_posix(),
        "name": path.name,
        "stem": stem,
        "doc_type": doc_type(rel),
        "product": display(codes[0]) if codes else "",
        "keys": list(dict.fromkeys(keys)),
        "lang": "" if doc_type(rel) in ("FR Info", "FR Image") else doc_lang(stem),
        "version": version.group(0).replace("_", ".") if version else "",
        "year": int(year.group(1)) if year else 0,
        "ext": path.suffix.lower(),
    }


def build_label(doc, loc, section):
    head = doc["doc_type"]
    if doc["product"]:
        head = f"{head} {doc['product']}"
    elif doc["stem"]:
        head = f"{head}: {doc['stem'][:60]}"
    tail = ", ".join(p for p in (doc["version"], loc) if p)
    label = " | ".join(p for p in (head, doc["lang"], tail) if p)
    return f"{label} ({section})" if section else label
