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
    s = s.replace("\u00ad", "")
    s = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", s)
    s = re.sub(r"\(\d+\)", " ", s)
    s = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]", "", s)
    s = re.sub(r"[’‘`´]", "'", s)
    s = re.sub(r"[;:,.!?()\[\]{}«»“”\"…–—\-/|•*_]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def quote_in(quote: str, source: str, min_len: int = 8) -> bool:
    if not isinstance(quote, str) or not isinstance(source, str):
        return False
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


def excerpt(texte: str, hint: str = "", min_words: int = 8, max_words: int = 36) -> str:
    """Extrait un passage MOT POUR MOT de 8 à 40 mots, éventuellement autour d'un indice."""
    words = (texte or "").split()
    if not words:
        return ""
    if len(words) <= max_words:
        return " ".join(words)
    start = 0
    if hint:
        hn = norm(hint)
        joined = " ".join(words)
        # Recherche grossière de l'indice dans le texte original
        idx = norm(joined).find(hn[:40]) if hn else -1
        if idx >= 0:
            # Approxime l'index de mot
            prefix = norm(joined)[:idx]
            start = max(0, len(prefix.split()) - 2)
    chunk = words[start: start + max_words]
    if len(chunk) < min_words:
        chunk = words[:max_words]
    return " ".join(chunk)


def search_passages(query: str = "", articles: list[str] | None = None, limit: int = 6) -> list[dict]:
    """Outil de recherche pour l'agent : passages exacts issus de law_index.json.

    Retourne [{article, theme, titre, passage, texte}] : le passage est copié du texte indexé.
    """
    q = (query or "").strip()
    pool = []
    if articles:
        for n in articles:
            a = get(str(n))
            if a:
                pool.append(a)
    if q:
        found = search(q)
        # Si la requête est un numéro d'article
        if q.isdigit() and get(q):
            found = [get(q)] + [a for a in found if a["numero"] != q]
        for a in found:
            if a not in pool:
                pool.append(a)
    if not pool:
        pool = [ARTICLES[n] for n in (articles or []) if n in ARTICLES]
    out = []
    for a in pool[:limit]:
        passage = excerpt(a["texte"], hint=q)
        out.append({
            "article": a["numero"],
            "theme": a["theme"],
            "titre": a["titre"],
            "passage": passage,
            "texte": a["texte"],
        })
    return out


def passages_for_articles(numeros: list[str]) -> list[dict]:
    """Passages exacts pour une liste fermée d'articles (boucle d'auto-correction)."""
    return search_passages("", articles=[str(n) for n in numeros], limit=len(numeros) or 1)
