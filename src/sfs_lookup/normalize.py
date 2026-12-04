import re
import unicodedata


def normalize(value: str) -> str:
    """Search form only: identifiers displayed to users retain source spelling."""
    value = unicodedata.normalize("NFKC", value).casefold()
    value = value.translate(str.maketrans({"×": "x", "✕": "x", "–": "-", "−": "-", "‑": "-"}))
    value = re.sub(r"(?<=\d),(?=\d)", ".", value)
    return re.sub(r"\s+", "", value)


def number(value: str) -> float | None:
    value = value.strip()
    if not re.fullmatch(r"\d+(?:[.,]\d+)?", value):
        return None
    return float(value.replace(",", "."))
