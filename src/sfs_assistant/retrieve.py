import re
from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from .codes import find_keys, normalise
from .config import settings
from .lang import STOPWORDS_ALL, detect_query

INTENT_PATTERNS = {
    "price": r"\b(price|prices|pricing|cost|costs|preis|preise|preisliste|kostet|kosten|prix|coûte|coût|tarif|prezzo|prezzi|costa|quanto costa)\b",
    "warranty": r"warrant|garantie|garanzia|gewährleist",
    "dop": r"declaration of performance|\bdops?\b|leistungserkl|déclaration des performances|dichiarazione di prestazione",
    "compare": r"differen|compar|versus|\bvs\.?\b|unterschied|vergleich|différence|differenza|confront",
    "material": r"(same|identical)\s+(material|steel)|(gleich|selb)\w*\s+(werkstoff|material)|aus\s+demselben|m[eê]me\s+mat[ée]riau|stesso\s+materiale|made\s+(of|from)\s+the\s+same",
}
INTENT_RE = {name: re.compile(pattern, re.I) for name, pattern in INTENT_PATTERNS.items()}
PRODUCT_SPECIFIC = {"Product Sheet", "Declaration of Performance", "Warranty"}
MATERIAL = re.compile(r"(?:Material|Werkstoff|Mat[ée]riau|Materiale)\s*:\s*\|?\s*([^|\n]{3,90})", re.I)
GLOSSARY = {
    "länge laenge longueur lunghezza": "length l",
    "materialnummer artikelnummer artikelnr numéro article articolo codice": "material no code",
    "garantie garantía garanzia gewährleistung": "warranty",
    "zulassung zulassungen agrément agréments omologazione omologazioni approbation": "approval approvals eta",
    "schraube schrauben vis vite": "screw fastener",
    "hülse hülsen douille douilles manicotto manicotti": "sleeve",
    "teller rondelle rondelles piastra piastre lastra": "plate stress",
    "untergrund unterkonstruktion support supporto": "substrate",
    "stahl acier acciaio": "steel",
    "beton béton calcestruzzo": "concrete",
    "holz bois legno": "timber",
    "verpackungseinheit unité unità imballo": "pu packing",
    "leistungserklärung performances prestazione prestazioni": "declaration performance",
    "werkstoff matériau materiale": "material",
    "korrosionsschutz corrosion corrosione": "corrosion protection",
    "dicke épaisseur spessore stärke": "thickness",
    "durchmesser diamètre diametro": "diameter",
    "einschraubtiefe profondeur profondità": "setting depth",
    "membran membrane membrana": "membrane",
    "dämmung isolation isolamento dämmstoff": "insulation",
    "unterschied différence differenza": "difference",
    "durchknöpfwerte durchknöpfen": "pull-through",
    "flachdach toiture tetto": "flat roof",
}
EXPAND = {}
for _keys, _english in GLOSSARY.items():
    for _word in _keys.split():
        EXPAND[_word] = _english.split()
MATERIAL_CUT = re.compile(r"\b(approvals?|corrosion|zulassungen?|korrosion|agr[ée]ments?|omologazioni|protection)\b", re.I)


@dataclass
class Analysis:
    lang: str
    keys: list
    articles: list
    intents: set
    terms: list
    highlight: list = field(default_factory=list)


@dataclass
class Hit:
    idx: int
    score: float
    text: str


@dataclass
class Retrieval:
    hits: list
    best_dense: float
    lexical: bool


def analyse(question, store, default_lang="en"):
    lang = detect_query(question, default_lang)
    keys, articles = find_keys(question, store.lexicon)
    intents = {name for name, pattern in INTENT_RE.items() if pattern.search(question)}
    words = [w for w in re.findall(r"[^\W_]+", normalise(question).lower()) if len(w) > 1 and w not in STOPWORDS_ALL]
    terms = list(dict.fromkeys(words))[:24]
    extra = [e for w in terms for e in EXPAND.get(w, [])]
    terms = list(dict.fromkeys(terms + extra))[:40]
    highlight = []
    for key in keys:
        shown = store.lexicon[key]
        highlight.extend([shown, shown.replace(",", ".")])
    highlight.extend([w for w in terms if len(w) >= 4 and not w.isdigit()][:5])
    return Analysis(lang, keys, articles, intents, terms, list(dict.fromkeys(highlight)))


def build_fts(terms, keys, articles):
    parts = []
    if terms:
        parts.append("body:(" + " OR ".join(f'"{t}"' for t in terms) + ")")
    codes = list(dict.fromkeys(list(articles) + list(keys)))
    if codes:
        parts.append("codes:(" + " OR ".join(f'"{c}"' for c in codes) + ")")
    return " OR ".join(parts)


def focus(text, needle, width=420):
    position = text.lower().find(needle.lower())
    if position < 0:
        return text[: width * 2]
    start = max(0, position - width // 3)
    snippet = text[start : start + width]
    if start > 0 and "\n" in snippet:
        snippet = snippet.split("\n", 1)[1]
    return snippet


class Retriever:
    def __init__(self, store, embedder):
        self.store = store
        self.embedder = embedder

    def search(self, question, analysis, limit=None):
        store = self.store
        keyset = set(analysis.keys)
        limit = limit or settings.top_k
        if len(keyset) > 1:
            limit = min(14, limit + 3 * (len(keyset) - 1))
        query_vec = self.embedder.encode([question])[0]
        sims = store.vectors @ query_vec
        fts = build_fts(analysis.terms, analysis.keys, analysis.articles)
        lexical = store.search_fts(fts, 120)
        width = min(80, len(sims) - 1)
        dense_top = np.argpartition(-sims, width)[: width + 1] if width > 0 else np.arange(len(sims))
        pool = set(lexical) | {int(i) for i in dense_top}
        for key in keyset:
            pool.update(store.by_doc_key.get(key, [])[:200])
        missing = [i for i in pool if i not in lexical]
        if missing and fts:
            lexical.update(store.search_fts(fts, len(missing), ids=missing))
        top_lex = max(lexical.values(), default=0.0) or 1.0
        pool_sims = sims[list(pool)]
        low, span = float(pool_sims.min()), float(pool_sims.max() - pool_sims.min()) + 1e-9
        allowed = {analysis.lang, "en"}
        scored = []
        for i in pool:
            chunk = store.chunks[i]
            doc = store.docs[chunk["doc_id"]]
            if doc["multilang"] and chunk["lang"] not in allowed:
                continue
            score = 0.5 * (lexical.get(i, 0.0) / top_lex) + 0.5 * ((float(sims[i]) - low) / span)
            if keyset:
                if keyset & doc["keys"]:
                    score += 0.35
                elif keyset & chunk["keys"]:
                    score += 0.2
                elif doc["doc_type"] in PRODUCT_SPECIFIC and doc["keys"]:
                    score -= 0.25
            if "warranty" in analysis.intents:
                score += 0.2 if doc["doc_type"] == "Warranty" else -0.05
            if "dop" in analysis.intents:
                score += 0.2 if doc["doc_type"] == "Declaration of Performance" else -0.03
            if chunk["lang"] == analysis.lang:
                score += 0.03
            elif chunk["lang"] not in ("xx", "en", analysis.lang):
                score -= 0.04
            if doc["doc_type"] == "FR Info" and doc["year"]:
                score += 0.004 * (doc["year"] - 2015)
            scored.append((i, score))
        scored.sort(key=lambda item: -item[1])
        picked, seen, per_doc = [], set(), Counter()

        def take(i, score):
            chunk = store.chunks[i]
            if chunk["hash"] in seen or per_doc[chunk["doc_id"]] >= 5:
                return False
            seen.add(chunk["hash"])
            per_doc[chunk["doc_id"]] += 1
            picked.append(Hit(i, score, chunk["text"][:1800]))
            return True

        if len(keyset) > 1:
            for key in analysis.keys[:4]:
                taken = 0
                for i, score in scored:
                    chunk = store.chunks[i]
                    if key in store.docs[chunk["doc_id"]]["keys"] or key in chunk["keys"]:
                        taken += take(i, score)
                        if taken >= 3:
                            break
        for i, score in scored:
            if len(picked) >= limit:
                break
            take(i, score)
        picked.sort(key=lambda h: -h.score)
        if "material" in analysis.intents and keyset:
            picked = self.expand_material(picked, analysis, seen) or picked
        return Retrieval(picked, float(sims.max()), bool(lexical))

    def expand_material(self, hits, analysis, seen):
        store = self.store
        phrase = ""
        for hit in hits:
            chunk = store.chunks[hit.idx]
            doc = store.docs[chunk["doc_id"]]
            if doc["doc_type"] != "Product Sheet" or not (set(analysis.keys) & doc["keys"]):
                continue
            for match in MATERIAL.finditer(chunk["text"]):
                value = MATERIAL_CUT.split(match.group(1))[0]
                tokens = re.findall(r"[^\W_]+", value.lower())[:5]
                if len(tokens) >= 2:
                    phrase = " ".join(tokens)
                    break
            if phrase:
                break
        if not phrase:
            return None
        own = [h for h in hits if set(analysis.keys) & store.docs[store.chunks[h.idx]["doc_id"]]["keys"]][:4]
        found = store.search_fts(f'body:"{phrase}"', 300)
        extra, docs_seen = [], {store.chunks[h.idx]["doc_id"] for h in own}
        for i, score in sorted(found.items(), key=lambda kv: -kv[1]):
            chunk = store.chunks[i]
            doc = store.docs[chunk["doc_id"]]
            if doc["doc_type"] != "Product Sheet" or chunk["doc_id"] in docs_seen:
                continue
            match = MATERIAL.search(chunk["text"])
            if not match:
                continue
            docs_seen.add(chunk["doc_id"])
            extra.append(Hit(i, 0.5, focus(chunk["text"], match.group(0), 380)))
            if len(extra) >= 20:
                break
        return own + extra if extra else None
