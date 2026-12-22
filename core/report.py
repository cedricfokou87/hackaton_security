"""Présentation du rapport d'audit : PDF, Markdown, HTML, JSON et Word."""
from __future__ import annotations

import html
import io
import json
from datetime import datetime
from pathlib import Path

LABELS = {
    "fr": {
        "title": "Rapport d'audit de conformité",
        "law": "Loi n° 2024/017 du 23 décembre 2024 — Cameroun",
        "validated": "VALIDÉ",
        "draft": "BROUILLON",
        "reviewer": "Relecteur",
        "date": "Date",
        "doctype": "Type de document",
        "model": "Modèle IA",
        "fingerprint": "Empreinte SHA-256",
        "document": "Document",
        "score": "Score global",
        "range": "Fourchette",
        "method": "Somme (poids × valeur) / Somme poids. CONFORME=1, PARTIEL=0,5, NON_CONFORME=0. Poids : critique 4, haute 3, moyenne 2, faible 1.",
        "score_detail": "{conforme} conformes · {partiel} partiels · {non_conforme} non conformes sur {applicable} applicables",
        "determinism": "Score déterministe calculé en Python",
        "conforme": "Conforme",
        "ecart": "Écart",
        "indetermine": "Indéterminé",
        "non_applicable": "Non applicable",
        "information_manquante": "Information manquante",
        "kpi_conforme": "Conformes",
        "kpi_ecart": "Écarts",
        "kpi_indetermine": "Indéterminés",
        "kpi_non_applicable": "Non applicables",
        "summary": "Synthèse des critères",
        "code": "Code",
        "criterion": "Critère",
        "verdict": "Verdict",
        "severity": "Gravité",
        "control": "Contrôle",
        "gaps": "Écarts et points à corriger",
        "undecided": "Indéterminés à valider",
        "compliant": "Points conformes",
        "na": "Non applicables",
        "dropped": "Constats écartés",
        "doc_quote": "Extrait du document",
        "law_quote": "Art. {article} — Loi n° 2024/017",
        "correction": "Correction proposée",
        "warning": "Alerte de vérification",
        "journal": "Annexe — Journal et traçabilité",
        "hour": "Heure",
        "actor": "Acteur",
        "step": "Étape",
        "detail": "Détail",
        "footer": "Conformité Loi n° 2024/017 (Cameroun) · Rapport d'audit",
        "page": "Page {page} / {total}",
        "accepted": "Accepté",
        "modified": "Modifié",
        "rejected": "Écarté",
        "by": "par",
        "at": "à",
        "security": "Signalements de sécurité",
        "disclaimer": "Rapport d'aide à l'audit, validé par le relecteur indiqué. Ce document ne constitue pas un avis juridique.",
        "audit_duration": "Durée de l'audit",
        "audit_duration_note": "hors validation humaine",
    },
    "en": {
        "title": "Compliance audit report",
        "law": "Law No. 2024/017 of 23 December 2024 — Cameroon",
        "validated": "VALIDATED",
        "draft": "DRAFT",
        "reviewer": "Reviewer",
        "date": "Date",
        "doctype": "Document type",
        "model": "AI model",
        "fingerprint": "SHA-256 fingerprint",
        "document": "Document",
        "score": "Overall score",
        "range": "Range",
        "method": "Sum (weight × value) / Sum of weights. COMPLIANT=1, PARTIAL=0.5, NON_COMPLIANT=0. Weights: critical 4, high 3, medium 2, low 1.",
        "score_detail": "{conforme} compliant · {partiel} partial · {non_conforme} non-compliant out of {applicable} applicable",
        "determinism": "Deterministic score computed in Python",
        "conforme": "Compliant",
        "ecart": "Gap",
        "indetermine": "Undetermined",
        "non_applicable": "Not applicable",
        "information_manquante": "Missing information",
        "kpi_conforme": "Compliant",
        "kpi_ecart": "Gaps",
        "kpi_indetermine": "Undetermined",
        "kpi_non_applicable": "Not applicable",
        "summary": "Criteria summary",
        "code": "Code",
        "criterion": "Criterion",
        "verdict": "Verdict",
        "severity": "Severity",
        "control": "Review",
        "gaps": "Gaps and corrections",
        "undecided": "Undetermined items to validate",
        "compliant": "Compliant points",
        "na": "Not applicable",
        "dropped": "Findings set aside",
        "doc_quote": "Document excerpt",
        "law_quote": "Art. {article} — Law No. 2024/017",
        "correction": "Proposed correction",
        "warning": "Verification alert",
        "journal": "Appendix — Decision log and traceability",
        "hour": "Time",
        "actor": "Actor",
        "step": "Step",
        "detail": "Detail",
        "footer": "Compliance with Law No. 2024/017 (Cameroon) · Audit report",
        "page": "Page {page} / {total}",
        "accepted": "Accepted",
        "modified": "Modified",
        "rejected": "Set aside",
        "by": "by",
        "at": "at",
        "security": "Security flags",
        "disclaimer": "Audit support report, validated by the named reviewer. This document is not a legal opinion.",
        "audit_duration": "Audit duration",
        "audit_duration_note": "excluding human validation",
    },
}

STATUS_MARK = {
    "conforme": "🟢",
    "ecart": "🔴",
    "indetermine": "🟡",
    "information_manquante": "🟠",
    "non_applicable": "⚪",
    "rejete": "⚪",
}
VERDICT_COLOR = {
    "conforme": "#047857",
    "ecart": "#B91C1C",
    "indetermine": "#B45309",
    "information_manquante": "#C2410C",
    "non_applicable": "#475569",
    "rejete": "#475569",
}
_FALLBACK = str.maketrans({
    "’": "'", "‘": "'", "“": '"', "”": '"', "—": "-", "–": "-", "…": "...",
    "œ": "oe", "Œ": "OE", "«": '"', "»": '"', "•": "-", "Σ": "S",
    "\u00a0": " ", "\u202f": " ",
})


def labels(lang: str) -> dict:
    return LABELS["en" if lang == "en" else "fr"]


def readable_date(value, lang: str = "fr") -> str:
    raw = str(value or "").strip()
    if not raw:
        return "—"
    try:
        stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return raw
    clock = stamp.strftime("%H:%M")
    if lang == "en":
        return stamp.strftime("%d/%m/%Y") + f" at {clock} UTC"
    return stamp.strftime("%d/%m/%Y") + f" à {clock} UTC"


def decision_label(decision, lang: str = "fr") -> str:
    lab = labels(lang)
    if not decision:
        return "—"
    return {"accepte": lab["accepted"], "modifie": lab["modified"], "rejete": lab["rejected"]}.get(decision, decision)


def status_label(status: str, lang: str = "fr") -> str:
    return labels(lang).get(status, status or "")


def method_text(method: str, lang: str = "fr") -> str:
    text = (method or "").replace("Σ", "Somme" if lang != "en" else "Sum")
    return text


def all_items(model: dict) -> list[dict]:
    if model.get("items"):
        return list(model["items"])
    return list(model.get("todo") or []) + list(model.get("ok") or []) + list(model.get("dropped") or [])


def verdict_counts(model: dict) -> dict:
    counts = {key: 0 for key in ("conforme", "ecart", "indetermine", "information_manquante", "non_applicable")}
    for item in all_items(model):
        if item.get("excluded"):
            continue
        status = item.get("status")
        if status in counts:
            counts[status] += 1
    return counts


def grouped(model: dict) -> dict:
    items = [item for item in all_items(model) if not item.get("excluded")]
    return {
        "gaps": [i for i in items if i["status"] in ("ecart", "information_manquante")],
        "undecided": [i for i in items if i["status"] == "indetermine"],
        "compliant": [i for i in items if i["status"] == "conforme"],
        "na": [i for i in items if i["status"] == "non_applicable"],
        "dropped": [i for i in all_items(model) if i.get("excluded")],
    }


def synthesis(model: dict, lang: str = "fr") -> dict:
    score = model.get("score") or {}
    return {
        "score": score.get("score"),
        "min": score.get("min"),
        "max": score.get("max"),
        "niveau": score.get("niveau_conformite"),
        "compteurs": verdict_counts(model),
        "score_counts": (model.get("score") or {}).get("counts") or {},
        "applicable": (model.get("score") or {}).get("applicable"),
        "scoring_version": (model.get("score") or {}).get("scoring_version"),
        "deterministic": True,
        "cache_hit": bool(model.get("cache_hit")),
        "relecteur": model.get("validated_by"),
        "date_lisible": readable_date(model.get("validated_at"), lang),
        "date_iso": model.get("validated_at"),
        "reference_legale": labels(lang)["law"],
        "document": model.get("document"),
        "empreinte": model.get("fingerprint"),
        "audit_duration_ms": int(model.get("audit_duration_ms") or 0),
        "audit_duration_label": duration_label(model, lang),
        "duree_audit_ms": int(model.get("audit_duration_ms") or 0),
        "duree_audit": duration_label(model, lang),
    }


def duration_label(model: dict, lang: str = "fr") -> str:
    from .pipeline import format_audit_duration
    shown = format_audit_duration(model.get("audit_duration_ms") or 0, lang)
    return f"{shown} ({labels(lang)['audit_duration_note']})"


# --------------------------------------------------------------------------- PDF fonts
_FONTS = None


def _font_candidates():
    roots = [
        Path("/usr/share/fonts/truetype/dejavu"),
        Path("/usr/share/fonts/truetype/liberation"),
        Path("C:/Windows/Fonts"),
        Path("/Library/Fonts"),
        Path("/System/Library/Fonts/Supplemental"),
    ]
    names = [
        ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans-Oblique.ttf"),
        ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf", "LiberationSans-Italic.ttf"),
        ("arial.ttf", "arialbd.ttf", "ariali.ttf"),
        ("calibri.ttf", "calibrib.ttf", "calibrii.ttf"),
    ]
    for root in roots:
        for regular, bold, oblique in names:
            if (root / regular).exists():
                yield root / regular, root / bold, root / oblique


def pdf_fonts():
    global _FONTS
    if _FONTS:
        return _FONTS
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    for regular, bold, oblique in _font_candidates():
        pdfmetrics.registerFont(TTFont("ReportSans", str(regular)))
        pdfmetrics.registerFont(TTFont("ReportSans-Bold", str(bold if bold.exists() else regular)))
        italic = oblique if oblique.exists() else regular
        pdfmetrics.registerFont(TTFont("ReportSans-Italic", str(italic)))
        _FONTS = ("ReportSans", "ReportSans-Bold", "ReportSans-Italic", True)
        return _FONTS
    _FONTS = ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", False)
    return _FONTS


def pdf_text(value) -> str:
    """Garde le glyphe s'il existe, sinon une translittération lisible. Jamais un ? de remplacement."""
    raw = str(value or "").replace("✅", "").replace("⚠", "").replace("\ufe0f", "")
    raw = raw.replace("Σ", "Somme")
    _regular, _bold, _italic, unicode_ok = pdf_fonts()
    if not unicode_ok:
        return raw.translate(_FALLBACK).encode("latin-1", "replace").decode("latin-1").replace("?", "")
    from reportlab.pdfbase import pdfmetrics
    face = pdfmetrics.getFont("ReportSans").face
    out = []
    for ch in raw:
        if ch in "\n\t" or ord(ch) in face.charToGlyph:
            out.append(ch)
        else:
            mapped = ch.translate(_FALLBACK)
            out.append(mapped if mapped != "?" else "")
    return "".join(out)


def _score_color(score) -> str:
    if score is None:
        return "#475569"
    if score >= 75:
        return "#047857"
    if score >= 40:
        return "#B45309"
    return "#B91C1C"


def to_pdf(model: dict, lang: str = "fr") -> bytes:
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        CondPageBreak, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
    )

    lab = labels(lang)
    font, bold, italic, _unicode = pdf_fonts()
    E = lambda value: escape(pdf_text(value))

    def P(text, style):
        return Paragraph(text, style)

    title = ParagraphStyle("t", fontName=bold, fontSize=16, leading=20, textColor=colors.white)
    sub = ParagraphStyle("s", fontName=font, fontSize=9, leading=12, textColor=colors.HexColor("#ECFDF5"))
    h = ParagraphStyle("h", fontName=bold, fontSize=12, leading=15, textColor=colors.HexColor("#065F46"), spaceBefore=8, spaceAfter=4)
    body = ParagraphStyle("b", fontName=font, fontSize=9, leading=12, textColor=colors.HexColor("#0F172A"))
    small = ParagraphStyle("sm", fontName=font, fontSize=8, leading=10, textColor=colors.HexColor("#475569"))
    quote = ParagraphStyle("q", fontName=font, fontSize=8.5, leading=11, textColor=colors.HexColor("#0F172A"), leftIndent=4)
    cell = ParagraphStyle("c", fontName=font, fontSize=7.5, leading=9.5, textColor=colors.HexColor("#0F172A"))
    cell_b = ParagraphStyle("cb", fontName=bold, fontSize=7.5, leading=9.5, textColor=colors.white)

    score = model.get("score") or {}
    counts = verdict_counts(model)
    story = []

    banner = Table(
        [[P(E(lab["title"]), title)],
         [P(E(lab["law"]), sub)],
         [P(E(model.get("document")), sub)],
         [P(E(lab["validated"] if model.get("status") == "VALIDÉ" else lab["draft"]), sub)]],
        colWidths=[170 * mm],
    )
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#065F46")),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, 0), 10),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 8),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story += [banner, Spacer(1, 8)]

    meta = [
        [P(f"<b>{E(lab['reviewer'])}</b>", small), P(E(model.get("validated_by")), body),
         P(f"<b>{E(lab['date'])}</b>", small), P(E(readable_date(model.get("validated_at"), lang)), body)],
        [P(f"<b>{E(lab['doctype'])}</b>", small), P(E(model.get("doctype")), body),
         P(f"<b>{E(lab['model'])}</b>", small), P(E(model.get("model")), body)],
        [P(f"<b>{E(lab['fingerprint'])}</b>", small), P(E(str(model.get("fingerprint") or "")[:32]), body),
         P(f"<b>{E(lab['document'])}</b>", small), P(E(model.get("document")), body)],
        [P(f"<b>{E(lab['audit_duration'])}</b>", small), P(E(duration_label(model, lang)), body),
         P("", small), P("", body)],
    ]
    meta_table = Table(meta, colWidths=[32 * mm, 53 * mm, 32 * mm, 53 * mm])
    meta_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
        ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story += [meta_table, Spacer(1, 6)]
    disclaimer = Table([[P(E(lab["disclaimer"]), small)]], colWidths=[170 * mm])
    disclaimer.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F1F5F9")),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story += [disclaimer, Spacer(1, 8), P(E(lab["score"]), h)]

    score_value = score.get("score")
    shown = "n/a" if score_value is None else f"{score_value} / 100"
    width = 0 if score_value is None else max(0, min(100, float(score_value)))
    bar_color = colors.HexColor(_score_color(score_value))
    bar = Table(
        [["", ""]],
        colWidths=[max(6, 170 * mm * width / 100), max(6, 170 * mm * (100 - width) / 100)],
        rowHeights=[8],
    )
    bar.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), bar_color),
        ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#E2E8F0")),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(P(f"<font color='{_score_color(score_value)}'><b>{E(shown)}</b></font> · {E(score.get('niveau_conformite') or 'n/a')}", body))
    story.append(Spacer(1, 3))
    story.append(bar)
    story.append(Spacer(1, 4))
    story.append(P(
        f"{E(lab['range'])} {E(score.get('min'))} – {E(score.get('max'))} · {E(lab['method'])}",
        small,
    ))
    counts_score = score.get("counts") or {}
    if counts_score:
        story.append(P(E(lab["score_detail"].format(
            conforme=counts_score.get("conforme", 0),
            partiel=counts_score.get("partiel", 0),
            non_conforme=counts_score.get("non_conforme", 0),
            applicable=score.get("applicable", 0),
        )), small))
    story.append(P(E(lab["determinism"] + (f" · {score.get('scoring_version')}" if score.get("scoring_version") else "")), small))
    story.append(Spacer(1, 6))

    kpi = [[
        P(f"<b>{counts['conforme']}</b><br/>{E(lab['kpi_conforme'])}", body),
        P(f"<b>{counts['ecart'] + counts['information_manquante']}</b><br/>{E(lab['kpi_ecart'])}", body),
        P(f"<b>{counts['indetermine']}</b><br/>{E(lab['kpi_indetermine'])}", body),
        P(f"<b>{counts['non_applicable']}</b><br/>{E(lab['kpi_non_applicable'])}", body),
    ]]
    kpi_table = Table(kpi, colWidths=[42.5 * mm] * 4)
    kpi_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
        ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#E2E8F0")),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story += [kpi_table, Spacer(1, 8), P(E(lab["summary"]), h)]

    header = [P(E(lab[key]), cell_b) for key in ("code", "criterion", "verdict", "severity", "control")]
    rows = [header]
    for item in all_items(model):
        control = decision_label((item.get("human") or {}).get("decision"), lang)
        reviewer = (item.get("human") or {}).get("reviewer") or ""
        control_txt = control if control == "—" or not reviewer else f"{control} {lab['by']} {reviewer}"
        rows.append([
            P(E(item["id"]), cell),
            P(E(item["label"]), cell),
            P(f"<font color='{VERDICT_COLOR.get(item['status'], '#0F172A')}'><b>{E(status_label(item['status'], lang))}</b></font>", cell),
            P(E(item.get("niveau")), cell),
            P(E(control_txt), cell),
        ])
    summary = Table(rows, colWidths=[16 * mm, 62 * mm, 32 * mm, 24 * mm, 36 * mm], repeatRows=1)
    style_cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F766E")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#E2E8F0")),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    for idx in range(1, len(rows)):
        if idx % 2 == 0:
            style_cmds.append(("BACKGROUND", (0, idx), (-1, idx), colors.HexColor("#F8FAFC")))
    summary.setStyle(TableStyle(style_cmds))
    story += [summary, Spacer(1, 8)]

    if (model.get("security") or {}).get("signals"):
        story.append(P(E(lab["security"]), h))
        for signal in model["security"]["signals"]:
            story.append(P(E(f"{signal.get('gravite')} — {signal.get('description')}"), small))

    groups = grouped(model)
    sections = (
        ("gaps", groups["gaps"]),
        ("undecided", groups["undecided"]),
        ("compliant", groups["compliant"]),
        ("na", groups["na"]),
    )
    for key, items in sections:
        if not items:
            continue
        story.append(CondPageBreak(55 * mm))
        story.append(P(E(lab[key]), h))
        for item in items:
            story.append(CondPageBreak(42 * mm))
            story.extend(_finding_card(item, lab, lang, E, body, small, quote, font, bold))

    if groups["dropped"]:
        story.append(P(E(lab["dropped"]), h))
        for item in groups["dropped"]:
            story.append(P(E(f"{item['id']} — {item['label']}"), body))

    story += [Spacer(1, 8), P(E(lab["journal"]), h)]
    j_header = [P(E(x), cell_b) for x in ("#", lab["hour"], lab["actor"], lab["step"], lab["detail"])]
    j_rows = [j_header]
    for event in model.get("journal") or []:
        j_rows.append([
            P(E(event.get("n")), cell),
            P(E(readable_date(event.get("ts"), lang)), cell),
            P(E(event.get("actor")), cell),
            P(E(event.get("step")), cell),
            P(E(event.get("detail")), cell),
        ])
    journal = Table(j_rows, colWidths=[10 * mm, 32 * mm, 28 * mm, 28 * mm, 72 * mm], repeatRows=1)
    j_style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.2, colors.HexColor("#E2E8F0")),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]
    for idx in range(1, len(j_rows)):
        if idx % 2 == 0:
            j_style.append(("BACKGROUND", (0, idx), (-1, idx), colors.HexColor("#F8FAFC")))
    journal.setStyle(TableStyle(j_style))
    story.append(journal)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
        title=lab["title"],
    )

    def _footer( canv, doc_):
        canv.saveState()
        canv.setFillColor(colors.HexColor("#065F46"))
        canv.rect(0, A4[1] - 8 * mm, A4[0], 8 * mm, fill=1, stroke=0)
        canv.setFillColor(colors.HexColor("#475569"))
        canv.setFont(font, 8)
        canv.drawString(18 * mm, 8 * mm, pdf_text(lab["footer"]))
        canv.restoreState()

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer, canvasmaker=_numbered_canvas(font, lab))
    return buf.getvalue()


def _numbered_canvas(font, lab):
    from reportlab.pdfgen import canvas as pdfcanvas

    class Numbered(pdfcanvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved = []

        def showPage(self):
            self._saved.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._saved)
            for state in self._saved:
                self.__dict__.update(state)
                self.setFillColorRGB(0.28, 0.33, 0.41)
                self.setFont(font, 8)
                self.drawRightString(A4_WIDTH - 18 * MM, 8 * MM, pdf_text(lab["page"].format(page=self._pageNumber, total=total)))
                super().showPage()
            super().save()

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    A4_WIDTH = A4[0]
    MM = mm
    return Numbered


def _finding_card(item, lab, lang, E, body, small, quote, font, bold):
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, Paragraph, Table, TableStyle

    color = VERDICT_COLOR.get(item["status"], "#0F766E")
    human = item.get("human") or {}
    head = ParagraphStyle("fh", fontName=bold, fontSize=10, leading=13, textColor=colors.HexColor("#0F172A"))
    bits = [
        Paragraph(E(f"{item['id']} — {item['label']}"), head),
        Paragraph(
            E(f"{status_label(item['status'], lang)} · {item.get('niveau')} · {decision_label(human.get('decision'), lang)} {lab['by']} {human.get('reviewer') or ''}"),
            small,
        ),
        Paragraph(E(item.get("justification")), body),
    ]
    blocks = [bits]
    for quote_text in item.get("doc_quotes") or []:
        blocks.append([Paragraph(f"<b>{E(lab['doc_quote'])}</b><br/>{E(quote_text)}", quote)])
    for citation in item.get("law") or []:
        blocks.append([Paragraph(f"<b>{E(lab['law_quote'].format(article=citation.get('article')))}</b><br/>{E(citation.get('quote'))}", quote)])
    if item.get("correction"):
        blocks.append([Paragraph(f"<b>{E(lab['correction'])}</b><br/>{E(item.get('correction'))}", quote)])
    for warning in item.get("proof_warnings") or []:
        blocks.append([Paragraph(f"<b>{E(lab['warning'])}</b> {E(warning)}", small)])

    flow = []
    head_table = Table([[bits]], colWidths=[166 * mm])
    head_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
        ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor(color)),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    flow.append(KeepTogether([head_table]))
    for block in blocks[1:]:
        bg = "#ECFDF5" if lab["correction"] in block[0].getPlainText() else ("#FFFBEB" if lab["warning"] in block[0].getPlainText() else "#F8FAFC")
        border = "#10B981" if bg == "#ECFDF5" else ("#F59E0B" if bg == "#FFFBEB" else "#BFDBFE")
        table = Table([block], colWidths=[166 * mm])
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bg)),
            ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor(border)),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        flow.append(table)
    return flow


def to_markdown(model: dict, lang: str = "fr") -> str:
    lab = labels(lang)
    score = model.get("score") or {}
    counts = verdict_counts(model)
    lines = [
        f"# {lab['title']}",
        "",
        f"**{model.get('document')}**",
        "",
        "| | |",
        "|---|---|",
        f"| {lab['reviewer']} | {model.get('validated_by')} |",
        f"| {lab['date']} | {readable_date(model.get('validated_at'), lang)} |",
        f"| {lab['doctype']} | {model.get('doctype')} |",
        f"| {lab['model']} | {model.get('model')} |",
        f"| {lab['fingerprint']} | `{str(model.get('fingerprint') or '')[:32]}` |",
        f"| {lab['audit_duration']} | {duration_label(model, lang)} |",
        f"| Statut | {lab['validated']} |",
        "",
        f"> {lab['disclaimer']}",
        "",
        "## Score global",
        "",
        f"**{score.get('score')} / 100** — {score.get('niveau_conformite') or 'n/a'}",
        "",
        f"{lab['range']} : {score.get('min')} – {score.get('max')}",
        "",
        f"{lab['method']}",
        "",
        lab["score_detail"].format(
            conforme=(score.get("counts") or {}).get("conforme", 0),
            partiel=(score.get("counts") or {}).get("partiel", 0),
            non_conforme=(score.get("counts") or {}).get("non_conforme", 0),
            applicable=score.get("applicable", 0),
        ),
        "",
        f"{lab['determinism']} · {score.get('scoring_version') or ''}".strip(" ·"),
        "",
        f"- {lab['kpi_conforme']} : **{counts['conforme']}**",
        f"- {lab['kpi_ecart']} : **{counts['ecart'] + counts['information_manquante']}**",
        f"- {lab['kpi_indetermine']} : **{counts['indetermine']}**",
        f"- {lab['kpi_non_applicable']} : **{counts['non_applicable']}**",
        "",
        f"## {lab['summary']}",
        "",
        f"| {lab['code']} | {lab['criterion']} | {lab['verdict']} | {lab['severity']} | {lab['control']} |",
        "|---|---|---|---|---|",
    ]
    for item in all_items(model):
        mark = STATUS_MARK.get(item["status"], "")
        human = item.get("human") or {}
        lines.append(
            f"| {item['id']} | {item['label']} | {mark} {status_label(item['status'], lang)} | {item.get('niveau')} | "
            f"{decision_label(human.get('decision'), lang)} {lab['by']} {human.get('reviewer') or ''} |"
        )
    groups = grouped(model)
    for key in ("gaps", "undecided", "compliant", "na"):
        if not groups[key]:
            continue
        lines += ["", f"## {lab[key]}", ""]
        for item in groups[key]:
            human = item.get("human") or {}
            lines += [
                f"### {item['id']} — {item['label']}",
                "",
                f"**{status_label(item['status'], lang)}** · {item.get('niveau')} · {decision_label(human.get('decision'), lang)} {lab['by']} {human.get('reviewer') or ''}",
                "",
                item.get("justification") or "",
                "",
            ]
            for quote in item.get("doc_quotes") or []:
                lines += [f"> **{lab['doc_quote']}**", f"> {quote}", ""]
            for citation in item.get("law") or []:
                lines += [f"> **{lab['law_quote'].format(article=citation.get('article'))}**", f"> {citation.get('quote')}", ""]
            if item.get("correction"):
                lines += [f"**{lab['correction']}**", "", f"> {item['correction']}", ""]
            for warning in item.get("proof_warnings") or []:
                lines.append(f"- {lab['warning']} : {warning}")
    lines += ["", f"## {lab['journal']}", "", f"| # | {lab['hour']} | {lab['actor']} | {lab['step']} | {lab['detail']} |", "|---|---|---|---|---|"]
    for event in model.get("journal") or []:
        detail = str(event.get("detail") or "").replace("|", "/")
        lines.append(f"| {event.get('n')} | {readable_date(event.get('ts'), lang)} | {event.get('actor')} | {event.get('step')} | {detail} |")
    return "\n".join(lines)


def render_html(model: dict, lang: str = "fr") -> str:
    lab = labels(lang)
    esc = html.escape
    score = model.get("score") or {}
    counts = verdict_counts(model)
    score_value = score.get("score")
    width = 0 if score_value is None else max(0, min(100, float(score_value)))
    rows = []
    for item in all_items(model):
        human = item.get("human") or {}
        color = VERDICT_COLOR.get(item["status"], "#0F172A")
        rows.append(
            "<tr>"
            f"<td>{esc(item['id'])}</td><td>{esc(item['label'])}</td>"
            f"<td style='color:{color};font-weight:700'>{esc(status_label(item['status'], lang))}</td>"
            f"<td>{esc(str(item.get('niveau') or ''))}</td>"
            f"<td>{esc(decision_label(human.get('decision'), lang))} {esc(lab['by'])} {esc(str(human.get('reviewer') or ''))}</td>"
            "</tr>"
        )
    sections = []
    groups = grouped(model)
    for key in ("gaps", "undecided", "compliant", "na"):
        if not groups[key]:
            continue
        sections.append(f"<h2>{esc(lab[key])}</h2>")
        for item in groups[key]:
            human = item.get("human") or {}
            color = VERDICT_COLOR.get(item["status"], "#0F766E")
            sections.append(f"<article class='card' style='border-left-color:{color}'>")
            sections.append(f"<h3>{esc(item['id'])} — {esc(item['label'])}</h3>")
            sections.append(
                f"<p class='meta'>{esc(status_label(item['status'], lang))} · {esc(str(item.get('niveau') or ''))} · "
                f"{esc(decision_label(human.get('decision'), lang))} {esc(lab['by'])} {esc(str(human.get('reviewer') or ''))}</p>"
            )
            sections.append(f"<p>{esc(item.get('justification') or '')}</p>")
            for quote in item.get("doc_quotes") or []:
                sections.append(f"<blockquote><b>{esc(lab['doc_quote'])}</b><br>{esc(quote)}</blockquote>")
            for citation in item.get("law") or []:
                sections.append(
                    f"<blockquote class='law'><b>{esc(lab['law_quote'].format(article=citation.get('article')))}</b><br>{esc(citation.get('quote') or '')}</blockquote>"
                )
            if item.get("correction"):
                sections.append(f"<div class='fix'><b>{esc(lab['correction'])}</b><br>{esc(item['correction'])}</div>")
            for warning in item.get("proof_warnings") or []:
                sections.append(f"<div class='warn'><b>{esc(lab['warning'])}</b> {esc(warning)}</div>")
            sections.append("</article>")
    journal_rows = "".join(
        f"<tr><td>{esc(str(event.get('n')))}</td><td>{esc(readable_date(event.get('ts'), lang))}</td>"
        f"<td>{esc(str(event.get('actor') or ''))}</td><td>{esc(str(event.get('step') or ''))}</td>"
        f"<td>{esc(str(event.get('detail') or ''))}</td></tr>"
        for event in model.get("journal") or []
    )
    css = """
    :root { color-scheme: light; }
    body { margin:0; font-family: "Segoe UI", "DejaVu Sans", sans-serif; background:#F8FAFC; color:#0F172A; }
    main { max-width: 980px; margin: 0 auto; padding: 24px; }
    header { background: linear-gradient(135deg,#065F46,#0F766E); color:white; border-radius:16px; padding:22px 24px; }
    header h1 { margin:0 0 6px; font-size:1.6rem; }
    header p { margin:2px 0; opacity:.95; }
    .badge { display:inline-block; background:#ECFDF5; color:#065F46; border-radius:999px; padding:2px 10px; font-weight:700; }
    .meta-grid { display:grid; grid-template-columns:1fr 1fr; gap:8px 18px; background:white; border:1px solid #E2E8F0; border-radius:12px; padding:14px; margin:14px 0; }
    .note { background:#F1F5F9; color:#475569; border-radius:10px; padding:10px 12px; }
    .score { font-size:2rem; font-weight:800; }
    .bar { height:12px; background:#E2E8F0; border-radius:999px; overflow:hidden; margin:8px 0 12px; }
    .bar > span { display:block; height:100%; }
    .kpis { display:grid; grid-template-columns:repeat(4,1fr); gap:10px; }
    .kpis div { background:white; border:1px solid #E2E8F0; border-radius:12px; padding:12px; text-align:center; }
    table { width:100%; border-collapse:collapse; background:white; font-size:.92rem; }
    th { background:#0F766E; color:white; text-align:left; padding:8px; }
    td { padding:7px 8px; border-bottom:1px solid #E2E8F0; vertical-align:top; }
    tr:nth-child(even) td { background:#F8FAFC; }
    .card { background:white; border:1px solid #E2E8F0; border-left:5px solid #0F766E; border-radius:12px; padding:12px 14px; margin:12px 0; }
    blockquote { background:#F8FAFC; border-left:4px solid #93C5FD; margin:8px 0; padding:8px 10px; }
    .fix { background:#ECFDF5; border:1px solid #10B981; border-radius:10px; padding:8px 10px; margin:8px 0; }
    .warn { background:#FFFBEB; border:1px solid #F59E0B; border-radius:10px; padding:8px 10px; margin:8px 0; }
    @media (max-width: 720px) { .meta-grid, .kpis { grid-template-columns:1fr 1fr; } }
    @media print { body { background:white; } header, .card, table { break-inside: avoid; } }
    """
    return f"""<!doctype html>
<html lang="{ 'en' if lang == 'en' else 'fr' }"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(lab['title'])}</title><style>{css}</style></head>
<body><main>
<header>
<h1>{esc(lab['title'])}</h1>
<p>{esc(lab['law'])}</p>
<p>{esc(str(model.get('document') or ''))}</p>
<p><span class="badge">{esc(lab['validated'])}</span></p>
</header>
<section class="meta-grid">
<div><b>{esc(lab['reviewer'])}</b><br>{esc(str(model.get('validated_by') or ''))}</div>
<div><b>{esc(lab['date'])}</b><br>{esc(readable_date(model.get('validated_at'), lang))}</div>
<div><b>{esc(lab['doctype'])}</b><br>{esc(str(model.get('doctype') or ''))}</div>
<div><b>{esc(lab['model'])}</b><br>{esc(str(model.get('model') or ''))}</div>
<div><b>{esc(lab['fingerprint'])}</b><br><code>{esc(str(model.get('fingerprint') or '')[:32])}</code></div>
<div><b>{esc(lab['document'])}</b><br>{esc(str(model.get('document') or ''))}</div>
<div><b>{esc(lab['audit_duration'])}</b><br>{esc(duration_label(model, lang))}</div>
</section>
<p class="note">{esc(lab['disclaimer'])}</p>
<h2>{esc(lab['score'])}</h2>
<p class="score" style="color:{_score_color(score_value)}">{esc(str(score_value))} / 100</p>
<div class="bar"><span style="width:{width}%;background:{_score_color(score_value)}"></span></div>
<p>{esc(lab['range'])} {esc(str(score.get('min')))} – {esc(str(score.get('max')))} · {esc(lab['method'])}</p>
<p>{esc(lab['score_detail'].format(conforme=(score.get('counts') or {}).get('conforme', 0), partiel=(score.get('counts') or {}).get('partiel', 0), non_conforme=(score.get('counts') or {}).get('non_conforme', 0), applicable=score.get('applicable', 0)))}</p>
<p>{esc(lab['determinism'])} · {esc(str(score.get('scoring_version') or ''))}</p>
<section class="kpis">
<div><b>{counts['conforme']}</b><br>{esc(lab['kpi_conforme'])}</div>
<div><b>{counts['ecart'] + counts['information_manquante']}</b><br>{esc(lab['kpi_ecart'])}</div>
<div><b>{counts['indetermine']}</b><br>{esc(lab['kpi_indetermine'])}</div>
<div><b>{counts['non_applicable']}</b><br>{esc(lab['kpi_non_applicable'])}</div>
</section>
<h2>{esc(lab['summary'])}</h2>
<table><thead><tr><th>{esc(lab['code'])}</th><th>{esc(lab['criterion'])}</th><th>{esc(lab['verdict'])}</th><th>{esc(lab['severity'])}</th><th>{esc(lab['control'])}</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
{''.join(sections)}
<h2>{esc(lab['journal'])}</h2>
<table><thead><tr><th>#</th><th>{esc(lab['hour'])}</th><th>{esc(lab['actor'])}</th><th>{esc(lab['step'])}</th><th>{esc(lab['detail'])}</th></tr></thead>
<tbody>{journal_rows}</tbody></table>
</main></body></html>"""


def to_html(model: dict, lang: str = "fr") -> str:
    return render_html(model, lang)


def to_json(model: dict, audit: dict, lang: str = "fr") -> bytes:
    payload = {
        "synthese": synthesis(model, lang),
        "constats": all_items(model),
        "journal": model.get("journal") or [],
        "rapport": model,
        "audit": audit,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def to_docx(model: dict, lang: str = "fr") -> bytes:
    from docx import Document
    from docx.shared import Pt, RGBColor

    lab = labels(lang)
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10.5)
    heading = doc.add_heading(lab["title"], 0)
    heading.runs[0].font.color.rgb = RGBColor(0x06, 0x5F, 0x46)
    doc.add_paragraph(lab["law"])
    doc.add_paragraph(str(model.get("document") or ""))
    doc.add_paragraph(f"{lab['validated']} — {lab['reviewer']} : {model.get('validated_by')} — {readable_date(model.get('validated_at'), lang)}")
    doc.add_paragraph(f"{lab['audit_duration']} : {duration_label(model, lang)}")
    doc.add_paragraph(lab["disclaimer"])
    score = model.get("score") or {}
    doc.add_heading("Score global", 1)
    doc.add_paragraph(f"{score.get('score')} / 100 — {lab['range']} {score.get('min')} – {score.get('max')}")
    doc.add_paragraph(lab["method"])
    doc.add_paragraph(lab["score_detail"].format(
        conforme=(score.get("counts") or {}).get("conforme", 0),
        partiel=(score.get("counts") or {}).get("partiel", 0),
        non_conforme=(score.get("counts") or {}).get("non_conforme", 0),
        applicable=score.get("applicable", 0),
    ))
    doc.add_paragraph(f"{lab['determinism']} · {score.get('scoring_version') or ''}".strip(" ·"))
    doc.add_heading(lab["summary"], 1)
    table = doc.add_table(rows=1, cols=5)
    table.style = "Light Grid"
    for cell, key in zip(table.rows[0].cells, ("code", "criterion", "verdict", "severity", "control")):
        cell.text = lab[key]
    for item in all_items(model):
        row = table.add_row().cells
        human = item.get("human") or {}
        row[0].text = item["id"]
        row[1].text = item["label"]
        row[2].text = status_label(item["status"], lang)
        row[3].text = str(item.get("niveau") or "")
        row[4].text = f"{decision_label(human.get('decision'), lang)} {lab['by']} {human.get('reviewer') or ''}"
    groups = grouped(model)
    for key in ("gaps", "undecided", "compliant", "na"):
        if not groups[key]:
            continue
        doc.add_heading(lab[key], 1)
        for item in groups[key]:
            doc.add_heading(f"{item['id']} — {item['label']}", 2)
            doc.add_paragraph(item.get("justification") or "")
            for quote in item.get("doc_quotes") or []:
                doc.add_paragraph(f"{lab['doc_quote']} : {quote}")
            for citation in item.get("law") or []:
                doc.add_paragraph(f"{lab['law_quote'].format(article=citation.get('article'))} : {citation.get('quote')}")
            if item.get("correction"):
                doc.add_paragraph(f"{lab['correction']} : {item['correction']}")
    doc.add_heading(lab["journal"], 1)
    journal = doc.add_table(rows=1, cols=5)
    journal.style = "Light Grid"
    for cell, text in zip(journal.rows[0].cells, ("#", lab["hour"], lab["actor"], lab["step"], lab["detail"])):
        cell.text = text
    for event in model.get("journal") or []:
        row = journal.add_row().cells
        row[0].text = str(event.get("n"))
        row[1].text = readable_date(event.get("ts"), lang)
        row[2].text = str(event.get("actor") or "")
        row[3].text = str(event.get("step") or "")
        row[4].text = str(event.get("detail") or "")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
