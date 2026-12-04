import re

_RAW = {
    "en": "the and of to is are what which with for how does do can that this from by be it at or not between there have has you when where who why",
    "de": "der die das und ist sind was welche welcher welches mit für von zu ein eine einen im auf wie nicht den dem des bei oder auch gibt wird kann bis zwischen unterschied welchen wann wo wer warum ich sie",
    "fr": "le la les des du et est sont quel quelle quels quelles avec pour dans sur comment une un que qui pas par au aux ou entre différence quand où pourquoi je vous nous",
    "it": "il lo gli dei del della delle di è sono quale quali con per su come una un che non tra fra differenza nel nella anche quando dove chi perché io noi",
    "es": "el los las del y es con para en por una que no entre diferencia cuando donde quién",
    "nl": "de het een van en is voor met niet op naar zijn wat welke tussen verschil",
    "pt": "o os as do da dos das e é com para em uma não entre diferença quando onde",
}

STOP = {lang: set(words.split()) for lang, words in _RAW.items()}
STOPWORDS_ALL = set().union(*(STOP[k] for k in ("en", "de", "fr", "it")))
LANG_NAMES = {"en": "English", "de": "German", "fr": "French", "it": "Italian"}
WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


def scores(text):
    words = [w.lower() for w in WORD.findall(text)]
    return {lang: sum(1 for w in words if w in sw) for lang, sw in STOP.items()}


def detect_query(text, default="en"):
    found = scores(text)
    best = max(found, key=found.get)
    if found[best] == 0:
        return default
    ties = [lang for lang, value in found.items() if value == found[best]]
    if len(ties) > 1:
        for preferred in (default, "en", "de", "fr", "it"):
            if preferred in ties:
                return preferred
    return best if best in LANG_NAMES else default


def detect_page(text):
    found = scores(text)
    ranked = sorted(found.items(), key=lambda item: -item[1])
    (top, hits), (_, second) = ranked[0], ranked[1]
    if hits < 3 or hits < 1.3 * second:
        return "xx"
    return top
