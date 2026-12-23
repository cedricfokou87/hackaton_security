"""Génération du rapport et export multi-formats (md, html, json, docx, pdf).

Garde-fou : AUCUN rapport n'est généré tant que le statut n'est pas « validé » par un humain identifié.
"""
import html
import io
import json
from pathlib import Path

from . import config, doctype
from .lawindex import LAW_NAME, get as get_article
from .pipeline import AuditRun, final_view, refresh

FORMATS = {"md": ("Markdown", "text/markdown"), "html": ("HTML", "text/html"), "json": ("JSON", "application/json"),
           "docx": ("Word (.docx)", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"), "pdf": ("PDF", "application/pdf")}
LEVEL_ORDER = {"critique": 0, "haute": 1, "moyenne": 2, "faible": 3, "à qualifier": 4, "aucun": 5}
DISCLAIMER = ("Rapport d'aide à l'audit, validé par le relecteur indiqué. Les durées maximales, modalités d'autorisation, délais de réponse et critères "
              "d'évaluation d'impact relèvent de textes réglementaires et du référentiel de l'Autorité, non pris en compte ici. "
              "Ce document ne constitue pas un avis juridique.")


class ExportError(Exception):
    pass


def _score_txt(value) -> str:
    return "n/a" if value is None else str(value)


def _status_label(status: str) -> str:
    return config.STATUS_LABEL.get(status, status or "indetermine")


_PDF_FONT = None
_PDF_FONT_BOLD = None


def _ensure_pdf_fonts() -> tuple[str, str]:
    """Police Unicode pour le PDF ; Helvetica seulement si aucune TTF n'est disponible."""
    global _PDF_FONT, _PDF_FONT_BOLD
    if _PDF_FONT:
        return _PDF_FONT, _PDF_FONT_BOLD
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    pairs = [
        (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")),
        (Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"), Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf")),
    ]
    for regular, bold in pairs:
        if regular.exists():
            pdfmetrics.registerFont(TTFont("AuditSans", str(regular)))
            pdfmetrics.registerFont(TTFont("AuditSans-Bold", str(bold if bold.exists() else regular)))
            _PDF_FONT, _PDF_FONT_BOLD = "AuditSans", "AuditSans-Bold"
            return _PDF_FONT, _PDF_FONT_BOLD
    _PDF_FONT, _PDF_FONT_BOLD = "Helvetica", "Helvetica-Bold"
    return _PDF_FONT, _PDF_FONT_BOLD


def _pdf_safe(text) -> str:
    """Retire les glyphes absents de la police PDF pour éviter les cases vides, sans planter."""
    raw = str(text or "").replace("✅", "[ok]").replace("\ufe0f", "")
    font_name, _ = _ensure_pdf_fonts()
    if font_name == "Helvetica":
        return raw.encode("latin-1", "replace").decode("latin-1")
    from reportlab.pdfbase import pdfmetrics
    face = pdfmetrics.getFont(font_name).face
    return "".join(ch if ord(ch) in face.charToGlyph or ch in "\n\t" else "?" for ch in raw)


def build_model(run: AuditRun) -> dict:
    if run.workflow["status"] != "validé":
        raise ExportError("Export refusé : le rapport est à l'état BROUILLON. Il doit être validé par un humain avant génération.")
    refresh(run)
    items = []
    for f in run.findings:
        v = final_view(f)
        h = f["human"]
        items.append({
            "id": f["criterion_id"], "label": f["label"], "nature": f["nature"], "status": v["status"], "niveau": v["niveau"],
            "excluded": v["excluded"], "justification": v["justification"], "correction": v["correction"],
            "correction_decision": h["correction_decision"], "elements_manquants": f.get("elements_manquants", []),
            "ambiguite": f.get("ambiguite_juridique", ""),
            "doc_quotes": f["doc_quotes"],
            "law": [{"article": c["article"], "quote": c["quote"], "theme": (get_article(c["article"]) or {}).get("theme", ""),
                     "titre": (get_article(c["article"]) or {}).get("titre", "")} for c in f["law_citations"]],
            "sanctions": [{"article": s, "extrait": (get_article(s) or {}).get("texte", "")[:230]} for s in f["sanctions"]],
            "proof_warnings": f["verification_issues"], "ai_status": f["status_proposed_by_model"] if f.get("status_proposed_by_model") else f["status"],
            "human": {k: h[k] for k in ("decision", "comment", "reviewer", "reviewed_at", "correction_decision", "correction_comment")},
        })
    todo = sorted([i for i in items if i["status"] in ("ecart", "information_manquante", "indetermine") and not i["excluded"]],
                  key=lambda i: (LEVEL_ORDER.get(i["niveau"], 9), i["id"]))
    ok = [i for i in items if i["status"] in ("conforme", "non_applicable") and not i["excluded"]]
    dropped = [i for i in items if i["excluded"]]
    counts = {}
    for i in todo:
        counts[i["niveau"]] = counts.get(i["niveau"], 0) + 1
    return {
        "title": f"Rapport de conformité : {run.filename}", "document": run.filename, "doc_sha256": run.doc_sha,
        "doctype": doctype.TYPES.get(run.doctype["type"], run.doctype["type"]), "law": LAW_NAME,
        "model": getattr(run, "model", None) or config.MODEL,
        "audited_at": run.created_at, "validated_by": run.workflow["validated_by"], "validated_at": run.workflow["validated_at"],
        "fingerprint": run.workflow["report_fingerprint"], "status": "VALIDÉ", "score": run.score, "counts_by_level": counts,
        "cache_hit": bool(getattr(run, "cache_hit", False)),
        "security": {"risk": run.security["risk"], "signals": run.security["signals"], "llm_flags": run.security["llm_flags"]},
        "todo": todo, "ok": ok, "dropped": dropped, "items": items, "metrics": run.metrics, "journal": run.journal.to_list(), "disclaimer": DISCLAIMER,
        "workflow_history": run.workflow["history"],
        "audit_duration_ms": int(getattr(run, "audit_duration_ms", 0) or 0),
        "audit_duration_s": float(getattr(run, "audit_duration_s", 0) or 0),
    }


def to_markdown(m: dict, lang: str = "fr") -> str:
    from .report import to_markdown as render
    return render(m, lang)


def to_html(m: dict, lang: str = "fr") -> str:
    from .report import render_html
    return render_html(m, lang)


def to_pdf(m: dict, lang: str = "fr") -> bytes:
    from .report import to_pdf as render
    return render(m, lang)


def to_docx(m: dict, lang: str = "fr") -> bytes:
    from .report import to_docx as render
    return render(m, lang)


def export(run: AuditRun, fmt: str, log: bool = True, lang: str = "fr") -> tuple[bytes, str, str]:
    """Retourne (octets, nom de fichier, mime). Lève ExportError si le rapport n'est pas validé."""
    from . import report

    m = build_model(run)
    base = f"rapport_conformite_{run.id}"
    if fmt == "md":
        data = report.to_markdown(m, lang).encode("utf-8")
    elif fmt == "html":
        data = report.render_html(m, lang).encode("utf-8")
    elif fmt == "json":
        data = report.to_json(m, run.to_dict(), lang)
    elif fmt == "docx":
        data = report.to_docx(m, lang)
    elif fmt == "pdf":
        data = report.to_pdf(m, lang)
    else:
        raise ExportError(f"Format inconnu : {fmt}")
    if log:
        run.journal.add("export", f"Export {fmt.upper()} généré ({len(data)} octets) après validation par {run.workflow['validated_by']}.", resources={"format": fmt})
    return data, f"{base}.{fmt}", FORMATS[fmt][1]
