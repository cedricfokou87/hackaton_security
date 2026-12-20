"""Index de la loi, article par article : numéro, titre, thème, texte exact. Source unique des citations."""
import json
import re
import unicodedata

from . import config

_DATA = json.loads((config.ROOT / "data" / "law_index.json").read_text(encoding="utf-8"))
LAW_NAME = _DATA["loi"]
LAW_SOURCE = _DATA["source"]
ARTICLES = {a["numero"]: a for a in _DATA["articles"]}


def norm(s: str) -> str:
    """Normalisation tolérante à la ponctuation (jamais aux mots) pour comparer citation et source."""
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"\(\d+\)", " ", s)
    s = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]", "", s)
    s = re.sub(r"[’‘`´]", "'", s)
    s = re.sub(r"[;:,.!?()\[\]{}«»“”\"…–—\-/|•*_]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def quote_in(quote: str, source: str, min_len: int = 8) -> bool:
    q = norm(quote)
    return len(q) >= min_len and q in norm(source)


def get(numero: str):
    return ARTICLES.get(str(numero).strip())


def verify_law_quote(numero: str, quote: str) -> bool:
    a = get(numero)
    return bool(a and quote_in(quote, a["texte"]))


def themes() -> list[str]:
    return sorted({a["theme"] for a in ARTICLES.values()})


def search(query: str = "", theme: str | None = None) -> list[dict]:
    q = norm(query)
    out = []
    for a in ARTICLES.values():
        if theme and a["theme"] != theme:
            continue
        if q and q not in norm(a["texte"]) and q not in norm(a["theme"]) and q != a["numero"]:
            continue
        out.append(a)
    return sorted(out, key=lambda a: int(a["numero"]))


def label(numero: str) -> str:
    a = get(numero)
    return f"Art. {numero} ({a['theme']})" if a else f"Art. {numero}"
