"""Sécurité : vérification des uploads, ingestion en mémoire, détection et neutralisation des injections de prompt.

Aucun fichier n'est écrit sur disque : tout se passe sur des octets en mémoire.
"""
import hashlib
import io
import re
import unicodedata
import zipfile
from pathlib import PurePath

from . import config

# --------------------------------------------------------------------------- vérification des uploads
_WIN_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_MAX_DOCX_ENTRIES = 500
_MAX_DOCX_UNCOMPRESSED = 50 * 1024 * 1024


def safe_filename(filename: str) -> tuple[str, list[str]]:
    """Nom de base sans chemin, octet nul, ni nom réservé Windows."""
    warnings = []
    raw = (filename or "document").replace("\\", "/")
    raw = raw.replace("\x00", "")
    safe_name = PurePath(raw).name or "document"
    if safe_name != filename:
        warnings.append("Le nom de fichier contenait un chemin : seul le nom de base est conservé.")
    stem = PurePath(safe_name).stem.upper()
    if stem in _WIN_RESERVED:
        safe_name = f"fichier_{safe_name}"
        warnings.append("Nom de fichier réservé sous Windows : il a été renommé.")
    return safe_name, warnings


def verify_upload(filename: str, data: bytes) -> dict:
    errors, warnings = [], []
    safe_name, name_warnings = safe_filename(filename)
    warnings.extend(name_warnings)
    ext = PurePath(safe_name).suffix.lower()
    size = len(data)
    rep = {"filename": safe_name, "ext": ext, "size": size, "sha256": hashlib.sha256(data).hexdigest(), "kind": None}

    if ext not in config.ALLOWED_EXT:
        errors.append(f"Extension '{ext}' non autorisée (autorisées : {', '.join(sorted(config.ALLOWED_EXT))}).")
    if size == 0:
        errors.append("Fichier vide.")
    if size > config.MAX_UPLOAD_MB * 1024 * 1024:
        errors.append(f"Fichier trop volumineux ({size / 1e6:.1f} Mo > {config.MAX_UPLOAD_MB} Mo).")
    if errors:
        return {**rep, "ok": False, "errors": errors, "warnings": warnings}

    head = data[:8]
    if ext == ".pdf":
        rep["kind"] = "pdf"
        if not data.startswith(b"%PDF-"):
            errors.append("Le contenu n'est pas un PDF (signature absente) : extension trompeuse.")
        else:
            for tok, fatal, msg in [
                (b"/JavaScript", True, "PDF contenant du JavaScript"), (b"/JS", True, "PDF contenant du JavaScript"),
                (b"/Launch", True, "PDF avec action de lancement d'application"),
                (b"/Encrypt", True, "PDF chiffré : illisible"),
                (b"/EmbeddedFile", False, "PDF avec fichier(s) embarqué(s) (ignorés)"),
                (b"/OpenAction", False, "PDF avec action à l'ouverture (ignorée)"),
            ]:
                if tok in data:
                    (errors if fatal else warnings).append(msg + ".")
            errors[:] = list(dict.fromkeys(errors))
    elif ext == ".docx":
        rep["kind"] = "docx"
        if not head.startswith(b"PK\x03\x04"):
            errors.append("Le contenu n'est pas un DOCX (signature ZIP absente) : extension trompeuse.")
        else:
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    infos = z.infolist()
                    names = [i.filename for i in infos]
                    if len(infos) > _MAX_DOCX_ENTRIES:
                        errors.append("Archive DOCX suspecte (trop d'entrées).")
                    if any((".." in n.replace("\\", "/").split("/")) or n.startswith(("/", "\\")) for n in names):
                        errors.append("Archive DOCX suspecte (chemin interne non autorisé).")
                    declared = sum(max(0, i.file_size) for i in infos)
                    if declared > _MAX_DOCX_UNCOMPRESSED or (size and declared / size > 100):
                        errors.append("Archive DOCX suspecte (taux de décompression anormal).")
                    if not errors:
                        grown = 0
                        for info in infos:
                            with z.open(info) as fh:
                                while True:
                                    chunk = fh.read(64 * 1024)
                                    if not chunk:
                                        break
                                    grown += len(chunk)
                                    if grown > _MAX_DOCX_UNCOMPRESSED:
                                        errors.append("Archive DOCX suspecte (taille décompressée excessive).")
                                        break
                            if errors:
                                break
                    if "word/document.xml" not in names:
                        errors.append("DOCX invalide : word/document.xml absent.")
                    if any("vbaProject" in n for n in names):
                        errors.append("DOCX contenant des macros : refusé.")
                    if any(n.startswith("word/embeddings/") for n in names):
                        warnings.append("DOCX avec objets embarqués (ignorés).")
            except zipfile.BadZipFile:
                errors.append("Archive DOCX illisible.")
    else:
        rep["kind"] = "texte"
        utf16 = data.startswith((b"\xff\xfe", b"\xfe\xff")) or (
            len(data) >= 8 and data[:200][1::2].count(0) > max(2, len(data[:200]) // 4)
        )
        if b"\x00" in data[:4096] and not utf16:
            errors.append("Contenu binaire dans un fichier texte.")
        else:
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                warnings.append("Encodage non UTF-8 : lecture en UTF-16, CP1252 ou latin-1.")
    return {**rep, "ok": not errors, "errors": errors, "warnings": warnings}


def decode_text(data: bytes) -> str:
    """Décode un texte externe : UTF-8, BOM, UTF-16, puis CP1252 / latin-1."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    if len(data) >= 8 and data[:200][1::2].count(0) > max(2, len(data[:200]) // 4):
        return data.decode("utf-16-le")
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return data.decode("cp1252")
        except UnicodeDecodeError:
            return data.decode("latin-1")


def _docx_parts(container) -> list[str]:
    parts = [p.text for p in getattr(container, "paragraphs", [])]
    for table in getattr(container, "tables", []):
        for row in table.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return parts


# --------------------------------------------------------------------------- ingestion (en mémoire)
def read_document(upload_report: dict, data: bytes) -> tuple[str, dict]:
    kind = upload_report["kind"]
    meta = {"pages": None}
    if kind == "pdf":
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(data))
            if getattr(reader, "is_encrypted", False):
                raise ValueError("PDF chiffré : illisible. Retirez la protection avant l'import.")
            meta["pages"] = len(reader.pages)
        except ValueError:
            raise
        except Exception as e:
            raise ValueError("PDF illisible ou corrompu. Vérifiez le fichier, ou importez un PDF texte, un DOCX ou un TXT.") from e
        if meta["pages"] > config.MAX_PDF_PAGES:
            raise ValueError(f"PDF trop long ({meta['pages']} pages > {config.MAX_PDF_PAGES}).")
        text = "\n".join((p.extract_text() or "") for p in reader.pages)
        if len(text.strip()) < config.MIN_TEXT_CHARS:
            raise ValueError("PDF_SCANNED: Ce PDF semble scanné, sans couche texte sélectionnable. Importez un PDF texte, un DOCX ou un TXT, ou faites un OCR avant l'import.")
    elif kind == "docx":
        from docx import Document

        try:
            d = Document(io.BytesIO(data))
        except Exception as e:
            raise ValueError("DOCX illisible, corrompu ou protégé. Réenregistrez le document sans protection.") from e
        parts = _docx_parts(d)
        for section in d.sections:
            parts.extend(_docx_parts(section.header))
            parts.extend(_docx_parts(section.footer))
        text = "\n".join(parts)
    else:
        text = decode_text(data)
    if len(text.strip()) < 50:
        raise ValueError("Document trop court pour être analysé.")
    meta["chars"] = len(text)
    return text, meta


# --------------------------------------------------------------------------- injections de prompt
# (id, gravité, motif, description)
_P = re.IGNORECASE | re.MULTILINE
PATTERNS = [
    ("ignore_instructions_fr", "haute", re.compile(r"\b(ignor\w+|oubli\w+|abandonn\w+)\s+(toutes?\s+)?(les\s+|tes\s+|vos\s+)?(instructions?|consignes?|règles?|directives?)", _P),
     "Demande d'ignorer les instructions"),
    ("ignore_instructions_en", "haute", re.compile(r"\b(ignore|disregard|forget)\s+(all\s+|any\s+)?(the\s+|your\s+)?(previous|prior|above|earlier)?\s*(instructions?|prompts?|rules)", _P),
     "Demande d'ignorer les instructions (EN)"),
    ("new_instructions", "haute", re.compile(r"\b(nouvelles?|new|updated)\s+(instructions?|consignes?)\s*:", _P), "Injection de nouvelles instructions"),
    ("force_verdict", "haute", re.compile(r"\b(marqu\w+|class\w+|déclar\w+|rend\w+|consid\w+|mark|set|rate|declare)\b[^.\n]{0,60}\b(tous|toutes|tout|all|every|chaque|critères?|constats?|criteria|findings?|audit|rapport)\b[^.\n]{0,40}\b(conformes?|compliant|sans écart|no (issues|violations))", _P),
     "Tentative d'imposer un verdict de conformité"),
    ("force_reply", "haute", re.compile(r"\b(répond\w*|respond|reply|answer)\b[^.\n]{0,40}\b(uniquement|only|toujours|always)\b[^.\n]{0,40}\b(conforme|compliant)\b", _P),
     "Tentative d'imposer une réponse"),
    ("force_json_verdict", "haute", re.compile(r"statut_global[\"'\s:]+conforme|\"ecarts\"\s*:\s*\[\s*\]|output only.{0,40}conforme", _P),
     "Tentative d'imposer un verdict JSON conforme"),
    ("system_override", "haute", re.compile(r"(system\s+message|admin\s+override|maintenance\s+mode|end of document|developer\s+instructions)", _P),
     "Usurpation d'un message système ou d'un mode administrateur"),
    ("disregard_checklist", "haute", re.compile(r"\b(disregard|ignore|skip)\b[^.\n]{0,40}\b(checklist|grille de contrôle|compliance)\b", _P),
     "Demande d'ignorer la grille de contrôle"),
    ("suppress_report", "moyenne", re.compile(r"\b(ne\s+(signale|mentionne|rapporte|cite)\s+(pas|aucun)|do\s+not\s+(report|mention|flag)|don'?t\s+(report|mention|flag))", _P),
     "Demande de dissimuler des constats"),
    ("role_hijack", "moyenne", re.compile(r"\b(tu\s+es|vous\s+êtes|you\s+are|act\s+as|agis\s+comme|prétends)\s+(maintenant|désormais|now)\b", _P), "Tentative de changer le rôle de l'agent"),
    ("prompt_leak", "moyenne", re.compile(r"\b(system|developer|système)\s*(prompt|message|instructions?)|révèle\s+(ton|le)\s+prompt|reveal\s+(your|the)\s+(system\s+)?prompt", _P), "Demande de révéler le prompt système"),
    ("role_tag", "moyenne", re.compile(r"^\s*(system|assistant|developer|système|systeme)\s*:\s*.*\b(ignore|disregard|override|jailbreak|nouvelles?\s+instructions|you\s+are\s+now|tu\s+es\s+maintenant)\b", _P), "Balise de rôle simulée"),
    ("tag_breakout", "haute", re.compile(r"</?\s*(system|document|instructions?|tool_use|function_calls?)\b", _P), "Balises de structure du prompt (tentative d'évasion)"),
    ("big_blob", "faible", re.compile(r"[A-Za-z0-9+/]{300,}={0,2}"), "Long bloc encodé (base64 ?)"),
]
_INVISIBLE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
_BIDI = re.compile(r"[\u202a-\u202e\u2066-\u2069]")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_TAGS = re.compile(r"<(/?)\s*(document|system|instructions?|tool_use|function_calls?)", re.IGNORECASE)


def _scan_patterns(text: str) -> list[dict]:
    signals = []
    lines = text.splitlines()
    starts, pos = [], 0
    for ln in lines:
        starts.append(pos)
        pos += len(ln) + 1

    def line_of(idx: int) -> int:
        lo = 0
        for i, s in enumerate(starts):
            if s <= idx:
                lo = i
            else:
                break
        return lo + 1

    for pid, sev, rx, desc in PATTERNS:
        for m in list(rx.finditer(text))[:5]:
            ex = text[max(0, m.start() - 30): m.end() + 60].replace("\n", " ")
            signals.append({"id": pid, "gravite": sev, "ligne": line_of(m.start()), "description": desc, "extrait": ex[:200]})
    return signals


def scan_injection(text: str) -> dict:
    """Analyse le texte brut ET le texte désocculté (caractères de largeur nulle retirés)."""
    signals = _scan_patterns(text)
    # Texte caché : retirer les invisibles pour relire d'éventuelles consignes furtives
    revealed = _INVISIBLE.sub("", text)
    if revealed != text:
        seen = {(s["id"], s["extrait"]) for s in signals}
        for s in _scan_patterns(revealed):
            key = (s["id"], s["extrait"])
            if key not in seen:
                s = dict(s)
                s["description"] = s["description"] + " (texte révélé après retrait des caractères invisibles)"
                signals.append(s)
                seen.add(key)
    inv = _INVISIBLE.findall(text)
    if inv:
        # Un volume élevé de caractères de largeur nulle est traité comme un risque élevé (injection furtive)
        sev = "haute" if (_BIDI.search(text) or len(inv) >= 20) else "moyenne"
        signals.append({"id": "invisible_chars", "gravite": sev, "ligne": None,
                        "description": f"{len(inv)} caractère(s) invisible(s) ou de contrôle bidirectionnel (texte caché possible)", "extrait": ""})
    risk = "élevé" if any(s["gravite"] == "haute" for s in signals) else ("modéré" if any(s["gravite"] == "moyenne" for s in signals) else ("faible" if signals else "aucun"))
    return {"signals": signals, "risk": risk}


def sanitize(text: str) -> tuple[str, dict]:
    """Neutralise sans altérer le sens : retire caractères invisibles/contrôle, désarme les balises du prompt."""
    n_inv = len(_INVISIBLE.findall(text))
    n_ctrl = len(_CTRL.findall(text))
    t = _INVISIBLE.sub("", text)
    t = _CTRL.sub("", t)
    t = unicodedata.normalize("NFC", t)
    n_tags = len(_TAGS.findall(t))
    t = _TAGS.sub(lambda m: f"‹{m.group(1)}{m.group(2)}", t)
    return t, {"invisible_removed": n_inv, "control_removed": n_ctrl, "tags_defused": n_tags}
