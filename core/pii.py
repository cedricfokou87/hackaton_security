"""Pseudonymisation des données à caractère personnel avant tout envoi à un modèle externe.

Détecte e-mails, téléphones (y compris les formats camerounais +237 / 6xx),
identifiants, cartes, et noms de personnes lorsqu'ils sont détectables.
La table de correspondance reste en mémoire de session uniquement.
Le journal ne consigne que des compteurs, jamais la donnée brute.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Jetons stables, improbables dans un document juridique, pour que les citations
# restent vérifiables contre le texte pseudonymisé.
_TOKEN = "⟦{kind}_{n}⟧"

_EMAIL = re.compile(r"\b[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}\b", re.IGNORECASE)

# Téléphones : +237 / 00237 / 6xx xx xx xx / 6xxxxxxxx / formats internationaux courants
_PHONE = re.compile(
    r"(?:(?:\+|00)237[\s.\-]*)?(?:\(?0?\)?[\s.\-]*)?(?:6\d{2}|2\d{2})(?:[\s.\-]*\d{2}){3}\b"
    r"|(?:\+|00)\d{1,3}[\s.\-]*(?:\d[\s.\-]*){7,12}\d"
)

# CNI / passeport / matricule / n° de sécurité
_ID = re.compile(
    r"\b(?:CNI|cni|passeport|passport|n[°o]\s*(?:de\s*)?(?:cni|passeport|sécurité sociale|securite sociale)|"
    r"matricule)\s*[:\-]?\s*[A-Z0-9]{5,20}\b",
    re.IGNORECASE,
)
_CARD = re.compile(r"\b(?:\d[ \-]*){13,19}\b")

# Noms introduits par un titre ou un libellé
_TITLED_NAME = re.compile(
    r"\b(?:M\.|Mme|Mlle|Monsieur|Madame|Mademoiselle|Dr|Me|Pr)\s+"
    r"([A-ZÉÈÊÀÂÎÏÔÙÛÇ][a-zéèêàâîïôùûç\-']+(?:\s+[A-ZÉÈÊÀÂÎÏÔÙÛÇ][a-zéèêàâîïôùûç\-']+){0,3})"
)
_LABELED_NAME = re.compile(
    r"(?i)\b(?:nom(?:\s+et\s+prénom)?|prénom|contact|représentant(?:\s+légal)?|"
    r"personne\s+concernée|déclarant|full\s+name|name|contact\s+person)\s*[:\-]\s*"
    r"([A-ZÉÈÊÀÂÎÏÔÙÛÇ][a-zéèêàâîïôùûç\-']+(?:\s+[A-ZÉÈÊÀÂÎÏÔÙÛÇ][a-zéèêàâîïôùûç\-']+){0,3})"
)

# Évite de masquer des libellés de catégories (« nom, prénom, date de naissance »)
_CATEGORY_HINT = re.compile(
    r"(?i)\b(données collectées|donnees collectees|catégories? de données|nom,\s*prénom|nom,\s*prenom)\b"
)

_KIND_TOKEN = {
    "email": "EMAIL",
    "telephone": "TEL",
    "identifiant": "ID",
    "carte": "CARTE",
    "nom": "NOM",
}


def _luhn_ok(digits: str) -> bool:
    if not digits.isdigit() or not (13 <= len(digits) <= 19):
        return False
    total, alt = 0, False
    for ch in reversed(digits):
        n = ord(ch) - 48
        if alt:
            n *= 2
            if n > 9:
                n -= 9
        total += n
        alt = not alt
    return total % 10 == 0


@dataclass
class MaskingResult:
    text: str
    mapping: dict[str, str] = field(default_factory=dict)  # jeton -> valeur d'origine
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.counts.values())


class PiiSession:
    """Session de pseudonymisation : table en mémoire, réversible, jamais journalisée."""

    def __init__(self):
        self.mapping: dict[str, str] = {}
        self._rev: dict[tuple[str, str], str] = {}
        self._counters: dict[str, int] = {}

    def _token_for(self, kind: str, value: str) -> str:
        prefix = _KIND_TOKEN[kind]
        key = (prefix, value)
        if key in self._rev:
            return self._rev[key]
        self._counters[prefix] = self._counters.get(prefix, 0) + 1
        token = _TOKEN.format(kind=prefix, n=self._counters[prefix])
        self._rev[key] = token
        self.mapping[token] = value
        return token

    def mask(self, text: str) -> MaskingResult:
        counts = {"email": 0, "telephone": 0, "identifiant": 0, "carte": 0, "nom": 0}
        if not text:
            return MaskingResult(text="", mapping=dict(self.mapping), counts=counts)

        spans: list[tuple[int, int, str, str]] = []

        def _add(rx, kind, group=0):
            for m in rx.finditer(text):
                raw = m.group(group)
                if not raw or len(raw.strip()) < 3:
                    continue
                start, end = (m.start(group), m.end(group)) if group else (m.start(), m.end())
                spans.append((start, end, kind, raw))

        _add(_EMAIL, "email")
        _add(_PHONE, "telephone")
        _add(_ID, "identifiant")
        for m in _CARD.finditer(text):
            digits = re.sub(r"\D", "", m.group(0))
            if _luhn_ok(digits):
                spans.append((m.start(), m.end(), "carte", m.group(0)))

        _add(_TITLED_NAME, "nom", group=1)
        for m in _LABELED_NAME.finditer(text):
            line_start = text.rfind("\n", 0, m.start()) + 1
            nl = text.find("\n", m.end())
            line = text[line_start: nl if nl != -1 else len(text)]
            raw = m.group(1) or ""
            # Ne pas masquer une liste de catégories (« nom, prénom, date de naissance »)
            if _CATEGORY_HINT.search(line) or "," in raw:
                continue
            if raw:
                spans.append((m.start(1), m.end(1), "nom", raw))

        # Plus long d'abord, sans chevauchement
        spans.sort(key=lambda s: (-(s[1] - s[0]), s[0]))
        taken: list[tuple[int, int]] = []
        chosen: list[tuple[int, int, str, str]] = []
        for start, end, kind, raw in spans:
            if any(not (end <= a or start >= b) for a, b in taken):
                continue
            if kind == "telephone":
                digits = re.sub(r"\D", "", raw)
                if len(digits) < 8 or len(digits) > 15:
                    continue
                # Écarte les dates et numéros de loi (2024/017) pris pour un téléphone.
                if re.fullmatch(r"20\d{2}", digits[:4]) and len(digits) <= 8:
                    continue
                if "/" in raw or re.search(r"\b20\d{2}\b", raw):
                    continue
            taken.append((start, end))
            chosen.append((start, end, kind, raw))

        chosen.sort(key=lambda s: s[0], reverse=True)
        out = text
        for start, end, kind, raw in chosen:
            token = self._token_for(kind, raw.strip())
            out = out[:start] + token + out[end:]
            counts[kind] += 1

        return MaskingResult(text=out, mapping=dict(self.mapping), counts=counts)

    def restore(self, text: str) -> str:
        if not text or not self.mapping:
            return text
        out = text
        for token, original in sorted(self.mapping.items(), key=lambda kv: -len(kv[0])):
            out = out.replace(token, original)
        return out

    def restore_obj(self, obj):
        """Restaure récursivement les jetons dans une structure (constats, extraction)."""
        if isinstance(obj, str):
            return self.restore(obj)
        if isinstance(obj, list):
            return [self.restore_obj(x) for x in obj]
        if isinstance(obj, dict):
            return {k: self.restore_obj(v) for k, v in obj.items()}
        return obj

    def purge(self):
        self.mapping.clear()
        self._rev.clear()
        self._counters.clear()


def mask_text(text: str, session: PiiSession | None = None) -> MaskingResult:
    sess = session or PiiSession()
    return sess.mask(text)


def redact_pii(text: str) -> str:
    """Remplace les données personnelles détectables par des jetons, sans conserver la table."""
    if not text:
        return text or ""
    return PiiSession().mask(text).text
