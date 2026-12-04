import re
import unicodedata
from pathlib import Path

TOKEN = re.compile(r"[^\s()\[\]{}<>;:\"'«»„“”?!|/\\]+")
SIZE = re.compile(r"[x×]\d+(?:[.,]\d+)?$", re.I)
VERSION = re.compile(r"v\d+(?:[.,]\d+)*", re.I)
DATE = re.compile(r"\d{2}[-.]\d{4}|\d{4}[-.]\d{2}")
STOP_TOKENS = {"product", "sheet", "sheets", "dop", "pdf", "version", "page", "copy"}
NOT_PRODUCT = re.compile(r"wd-?\d+|c\d{3}", re.I)


def squash(value):
    return re.sub(r"[^a-z0-9]", "", value.lower())


def normalise(text):
    text = unicodedata.normalize("NFKC", text).replace("×", "x")
    return re.sub(r"(?<=\d),(?=\d)", ".", text)


def display(code):
    return re.sub(r"(?<=\d)\.(?=\d)", ",", code)


def is_code(token):
    token = token.strip(".,;:!?()")
    if not 2 <= len(token) <= 24:
        return False
    if token.lower() in STOP_TOKENS or VERSION.fullmatch(token) or DATE.search(token) or NOT_PRODUCT.fullmatch(token):
        return False
    return bool(re.search(r"[A-Za-z]", token) and re.search(r"\d", token))


def path_tokens(path):
    parts = Path(path).parts
    for part in parts[:-1]:
        yield from re.split(r"[_\s]+", part)
    stem = Path(parts[-1]).with_suffix("").name
    yield from re.split(r"[_\s]+", stem)


def file_codes(path):
    found = []
    for token in path_tokens(path):
        token = token.strip(".,;:!?()")
        if is_code(token):
            found.append(token)
    return found


def build_lexicon(paths):
    lexicon = {}
    for path in paths:
        for token in file_codes(path):
            lexicon.setdefault(squash(token), display(token))
    return lexicon


def find_keys(text, lexicon):
    tokens = [t.strip(".,") for t in TOKEN.findall(normalise(text))]
    products, articles = {}, {}
    count = len(tokens)
    for i in range(count):
        for span in (1, 2, 3):
            if i + span > count:
                break
            raw = "".join(tokens[i : i + span])
            base = SIZE.sub("", raw)
            key = squash(base)
            if key in lexicon:
                products.setdefault(key, None)
                if base != raw:
                    articles.setdefault(squash(raw), None)
    return list(products), list(articles)
