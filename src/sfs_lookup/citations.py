"""Display labels for existing and newly ingested catalogue evidence."""
from pathlib import PurePosixPath
import re


def citation_label(source, *, range_row=False):
    stem = PurePosixPath(source["source_path"]).stem
    fields = re.fullmatch(r"(.+?)_Product Sheet_([A-Za-z]{2})_(V\d+(?:\.\d+)*)", stem, re.I)
    if fields:
        family, language, version = fields.groups()
        family = re.sub(r"(?<=\d)\.(?=\d)", ",", family)
        document = f"Product Sheet {family} | {language.upper()} | {version}"
    else:
        document = stem.replace("_", " ")
    label = f"{document}, p. {source['page']}"
    if fields and range_row:
        label += " (Product Range)"
    return label


def label_product(product):
    for source in product["sources"]:
        source["citation"] = citation_label(source, range_row=True)
    return product
