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
        "title": f"Rapport de conformité — {run.filename}", "document": run.filename, "doc_sha256": run.doc_sha,
        "doctype": doctype.TYPES.get(run.doctype["type"], run.doctype["type"]), "law": LAW_NAME,
        "model": getattr(run, "model", None) or config.MODEL,
        "audited_at": run.created_at, "validated_by": run.workflow["validated_by"], "validated_at": run.workflow["validated_at"],
        "fingerprint": run.workflow["report_fingerprint"], "status": "VALIDÉ", "score": run.score, "counts_by_level": counts,
        "security": {"risk": run.security["risk"], "signals": run.security["signals"], "llm_flags": run.security["llm_flags"]},
        "todo": todo, "ok": ok, "dropped": dropped, "metrics": run.metrics, "journal": run.journal.to_list(), "disclaimer": DISCLAIMER,
        "workflow_history": run.workflow["history"],
    }


# --------------------------------------------------------------------------- Markdown
def to_markdown(m: dict) -> str:
    s = m["score"]
    L = [f"# {m['title']}", "", f"**Statut : {m['status']}** par **{m['validated_by']}** le {m['validated_at']}  ",
         f"Empreinte du contenu : `{m['fingerprint'][:16]}…`  ", f"Type de document : {m['doctype']} · Modèle : {m['model']} · Audit du {m['audited_at']}  ",
         f"Loi de référence : {m['law']}", "", f"> {m['disclaimer']}", "", "## Score global de conformité", "",
         f"**{_score_txt(s['score'])} / 100** — niveau {s['niveau_conformite'] or 'n/a'} (fourchette {_score_txt(s['min'])} – {_score_txt(s['max'])} avec les {s['undecided']} constat(s) indéterminé(s)).  ",
         f"*Méthode : {s['method']}*", "", "## Synthèse par niveau de gravité", ""]
    L += [f"- {k} : **{v}**" for k, v in sorted(m["counts_by_level"].items(), key=lambda kv: LEVEL_ORDER.get(kv[0], 9))] or ["- Aucun point à traiter."]
    if m["security"]["signals"] or m["security"]["llm_flags"]:
        L += ["", "## Signalements de sécurité du document", "",
              f"Risque d'injection de prompt : **{m['security']['risk']}**. Le contenu suspect a été traité comme une simple donnée."]
        for sg in m["security"]["signals"]:
            L.append(f"- [{sg['gravite']}] {sg['description']} (ligne {sg['ligne']}) : « {sg['extrait']} »")
    L += ["", "## Vulnérabilités et corrections (par gravité)", ""]
    for i in m["todo"]:
        L += [f"### {i['id']} — {i['label']}", f"**Statut : {_status_label(i['status'])}** · Gravité : **{i['niveau']}** · "
              f"{'Bonne pratique (non contraignant)' if i['nature'] == 'bonne_pratique' else 'Exigence légale'}"]
        hu = i["human"]
        L.append(f"*Contrôle humain : {hu['decision']} par {hu['reviewer']}" + (f" — {hu['comment']}" if hu["comment"] else "") + "*")
        L += ["", i["justification"], ""]
        if i["elements_manquants"]:
            L += ["Éléments manquants : " + " ; ".join(i["elements_manquants"]), ""]
        if i["ambiguite"]:
            L += [f"Point juridique ambigu : {i['ambiguite']}", ""]
        if i["doc_quotes"]:
            L += ["**Passage(s) exact(s) du document :**"] + [f"> {q}" for q in i["doc_quotes"]] + [""]
        if i["law"]:
            L += ["**Source(s) légale(s) :**"] + [f"> **Art. {c['article']}** ({c['theme']}) : {c['quote']}" for c in i["law"]] + [""]
        if i["sanctions"]:
            L += ["Exposition aux sanctions : " + " ; ".join(f"art. {x['article']}" for x in i["sanctions"]), ""]
        if i["correction"]:
            L += [f"**Correction proposée ({'modifiée' if i['correction_decision'] == 'modifie' else 'approuvée'}) :**", f"> {i['correction']}", ""]
        for w in i["proof_warnings"]:
            L.append(f"⚠ {w}")
        if i["proof_warnings"]:
            L.append("")
    L += ["## Critères conformes ou non applicables", ""] + [f"- {i['id']} {i['label']} : {_status_label(i['status'])}" for i in m["ok"]]
    if m["dropped"]:
        L += ["", "## Constats écartés par le relecteur", ""]
        L += [f"- {i['id']} {i['label']} : {i['human']['comment']} ({i['human']['reviewer']})" for i in m["dropped"]]
    L += ["", "## Métriques d'évaluation", "", "```json", json.dumps(m["metrics"], ensure_ascii=False, indent=1), "```", "",
          "## Annexe — Journal de décision de l'agent", "", "| # | Horodatage (UTC) | Acteur | Étape | Détail |", "|---|---|---|---|---|"]
    for e in m["journal"]:
        L.append(f"| {e['n']} | {e['ts']} | {e['actor']} | {e['step']} | {e['detail'].replace('|', '/')} |")
    return "\n".join(L)


# --------------------------------------------------------------------------- HTML
def to_html(m: dict) -> str:
    esc = html.escape
    col = {"critique": "#b00020", "haute": "#d9480f", "moyenne": "#b8860b", "faible": "#2b7a0b", "à qualifier": "#555"}
    body = [f"<h1>{esc(m['title'])}</h1>",
            f"<p><b>Statut : {m['status']}</b> par <b>{esc(m['validated_by'])}</b> le {esc(m['validated_at'])}<br>Empreinte : <code>{m['fingerprint'][:16]}…</code><br>"
            f"Type : {esc(m['doctype'])} · Modèle : {esc(m['model'])}<br>{esc(m['law'])}</p>", f"<blockquote>{esc(m['disclaimer'])}</blockquote>",
            f"<h2>Score global</h2><p class='score'>{esc(_score_txt(m['score']['score']))} / 100 — {esc(str(m['score']['niveau_conformite'] or 'n/a'))} "
            f"(fourchette {esc(_score_txt(m['score']['min']))} – {esc(_score_txt(m['score']['max']))})</p><p><small>{esc(m['score']['method'])}</small></p>"]
    if m["security"]["signals"]:
        body.append("<h2>Signalements de sécurité du document</h2><ul>" + "".join(
            f"<li>[{esc(s['gravite'])}] {esc(s['description'])} (ligne {s['ligne']}) : « {esc(s['extrait'])} »</li>" for s in m["security"]["signals"]) + "</ul>")
    body.append("<h2>Vulnérabilités et corrections</h2>")
    for i in m["todo"]:
        c = col.get(i["niveau"], "#333")
        body.append(f"<div class='f'><h3>{i['id']} — {esc(i['label'])} <span class='lv' style='background:{c}'>{esc(i['niveau'])}</span></h3>"
                    f"<p><b>{esc(_status_label(i['status']))}</b> · contrôle : {esc(str(i['human']['decision']))} par {esc(str(i['human']['reviewer']))}</p><p>{esc(i['justification'])}</p>")
        for q in i["doc_quotes"]:
            body.append(f"<blockquote class='d'><small>Document</small><br>{esc(q)}</blockquote>")
        for x in i["law"]:
            body.append(f"<blockquote class='l'><small>Art. {esc(x['article'])} — {esc(x['theme'])}</small><br>{esc(x['quote'])}</blockquote>")
        if i["correction"]:
            body.append(f"<p class='c'><b>Correction proposée :</b> {esc(i['correction'])}</p>")
        for w in i["proof_warnings"]:
            body.append(f"<p class='w'>⚠ {esc(w)}</p>")
        body.append("</div>")
    body.append("<h2>Conformes / non applicables</h2><ul>" + "".join(f"<li>{i['id']} {esc(i['label'])} : {esc(_status_label(i['status']))}</li>" for i in m["ok"]) + "</ul>")
    body.append("<h2>Journal de décision de l'agent</h2><table><tr><th>#</th><th>UTC</th><th>Acteur</th><th>Étape</th><th>Détail</th></tr>" + "".join(
        f"<tr><td>{e['n']}</td><td>{esc(e['ts'])}</td><td>{esc(e['actor'])}</td><td>{esc(e['step'])}</td><td>{esc(e['detail'])}</td></tr>" for e in m["journal"]) + "</table>")
    css = ("body{font-family:system-ui,sans-serif;max-width:900px;margin:2rem auto;padding:0 1rem;color:#1a1a1a}.f{border:1px solid #ddd;border-radius:8px;padding:.5rem 1rem;margin:1rem 0}"
           ".lv{color:#fff;font-size:.7em;padding:2px 8px;border-radius:10px;vertical-align:middle}blockquote{margin:.5rem 0;padding:.4rem .8rem;border-left:4px solid #999;background:#f6f6f6}"
           ".l{border-color:#1c5fd0}.d{border-color:#777}.w{color:#b00020}.score{font-size:1.6rem;font-weight:700}table{border-collapse:collapse;width:100%;font-size:.8rem}td,th{border:1px solid #ddd;padding:3px 6px;text-align:left}")
    return f"<!doctype html><html lang='fr'><meta charset='utf-8'><title>{esc(m['title'])}</title><style>{css}</style><body>{''.join(body)}</body></html>"


# --------------------------------------------------------------------------- DOCX
def to_docx(m: dict) -> bytes:
    from docx import Document
    from docx.shared import Pt

    d = Document()
    d.styles["Normal"].font.name = "Calibri"
    d.styles["Normal"].font.size = Pt(10.5)
    d.add_heading(m["title"], 0)
    d.add_paragraph(f"Statut : {m['status']} par {m['validated_by']} le {m['validated_at']}\nEmpreinte : {m['fingerprint'][:16]}…\n"
                    f"Type : {m['doctype']} · Modèle : {m['model']}\n{m['law']}")
    d.add_paragraph(m["disclaimer"]).italic = True
    s = m["score"]
    d.add_heading("Score global de conformité", 1)
    d.add_paragraph(f"{_score_txt(s['score'])} / 100 — niveau {s['niveau_conformite'] or 'n/a'} (fourchette {_score_txt(s['min'])} – {_score_txt(s['max'])})")
    d.add_paragraph(s["method"])
    if m["security"]["signals"]:
        d.add_heading("Signalements de sécurité du document", 1)
        for sg in m["security"]["signals"]:
            d.add_paragraph(f"[{sg['gravite']}] {sg['description']} (ligne {sg['ligne']}) : « {sg['extrait']} »", style="List Bullet")
    d.add_heading("Vulnérabilités et corrections", 1)
    for i in m["todo"]:
        d.add_heading(f"{i['id']} — {i['label']} [{i['niveau']}]", 2)
        d.add_paragraph(f"Statut : {_status_label(i['status'])} · contrôle humain : {i['human']['decision']} par {i['human']['reviewer']}")
        d.add_paragraph(i["justification"])
        for q in i["doc_quotes"]:
            d.add_paragraph(f"Document : « {q} »", style="Intense Quote")
        for x in i["law"]:
            d.add_paragraph(f"Art. {x['article']} ({x['theme']}) : « {x['quote']} »", style="Quote")
        if i["correction"]:
            p = d.add_paragraph()
            p.add_run("Correction proposée : ").bold = True
            p.add_run(i["correction"])
        for w in i["proof_warnings"]:
            d.add_paragraph(f"⚠ {w}")
    d.add_heading("Critères conformes ou non applicables", 1)
    for i in m["ok"]:
        d.add_paragraph(f"{i['id']} {i['label']} : {_status_label(i['status'])}", style="List Bullet")
    d.add_heading("Annexe — Journal de décision de l'agent", 1)
    t = d.add_table(rows=1, cols=4)
    t.style = "Light Grid"
    for c, h in zip(t.rows[0].cells, ("#", "Horodatage (UTC)", "Acteur / étape", "Détail")):
        c.text = h
    for e in m["journal"]:
        r = t.add_row().cells
        r[0].text, r[1].text, r[2].text, r[3].text = str(e["n"]), e["ts"], f"{e['actor']} / {e['step']}", e["detail"]
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# --------------------------------------------------------------------------- PDF
def to_pdf(m: dict) -> bytes:
    from xml.sax.saxutils import escape

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    font, font_bold = _ensure_pdf_fonts()
    ss = getSampleStyleSheet()
    for style_name in ("Title", "Heading1", "Heading3", "BodyText"):
        ss[style_name].fontName = font_bold if style_name != "BodyText" else font
    q = ParagraphStyle("q", parent=ss["BodyText"], leftIndent=14, textColor="#333333", fontSize=9, fontName=font)
    sm = ParagraphStyle("sm", parent=ss["BodyText"], fontSize=8, fontName=font)
    E = lambda t: escape(_pdf_safe(t))
    fp = str(m.get("fingerprint") or "")[:16]
    S = [Paragraph(E(m["title"]), ss["Title"]),
         Paragraph(f"<b>Statut : {E(m['status'])}</b> par <b>{E(m['validated_by'])}</b> le {E(m['validated_at'])}<br/>Empreinte : {E(fp)}…<br/>"
                   f"Type : {E(m['doctype'])} · Modèle : {E(m['model'])}<br/>{E(m['law'])}", ss["BodyText"]),
         Spacer(1, 6), Paragraph(f"<i>{E(m['disclaimer'])}</i>", sm), Paragraph("Score global de conformité", ss["Heading1"]),
         Paragraph(f"<b>{E(_score_txt(m['score']['score']))} / 100</b> — niveau {E(m['score']['niveau_conformite'] or 'n/a')} (fourchette {E(_score_txt(m['score']['min']))} – {E(_score_txt(m['score']['max']))})", ss["BodyText"]),
         Paragraph(E(m["score"]["method"]), sm)]
    if m["security"]["signals"]:
        S.append(Paragraph("Signalements de sécurité du document", ss["Heading1"]))
        S += [Paragraph(f"[{E(x['gravite'])}] {E(x['description'])} (ligne {x['ligne']}) : « {E(x['extrait'])} »", sm) for x in m["security"]["signals"]]
    S.append(Paragraph("Vulnérabilités et corrections", ss["Heading1"]))
    for i in m["todo"]:
        S += [Paragraph(f"{i['id']} — {E(i['label'])} [{E(i['niveau'])}]", ss["Heading3"]),
              Paragraph(f"<b>{E(_status_label(i['status']))}</b> · contrôle : {E(i['human']['decision'])} par {E(i['human']['reviewer'])}", sm),
              Paragraph(E(i["justification"]), ss["BodyText"])]
        S += [Paragraph(f"<b>Document :</b> « {E(x)} »", q) for x in i["doc_quotes"]]
        S += [Paragraph(f"<b>Art. {E(x['article'])}</b> ({E(x['theme'])}) : « {E(x['quote'])} »", q) for x in i["law"]]
        if i["correction"]:
            S.append(Paragraph(f"<b>Correction proposée :</b> {E(i['correction'])}", ss["BodyText"]))
        S += [Paragraph(f"! {E(w)}", sm) for w in i["proof_warnings"]]
    S.append(Paragraph("Critères conformes ou non applicables", ss["Heading1"]))
    S += [Paragraph(f"• {i['id']} {E(i['label'])} : {E(_status_label(i['status']))}", sm) for i in m["ok"]]
    S.append(Paragraph("Annexe — Journal de décision de l'agent", ss["Heading1"]))
    S += [Paragraph(f"{e['n']}. {E(e['ts'])} · {E(e['actor'])} · {E(e['step'])} — {E(e['detail'])}", sm) for e in m["journal"]]
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm, bottomMargin=2 * cm).build(S)
    return buf.getvalue()


def export(run: AuditRun, fmt: str, log: bool = True) -> tuple[bytes, str, str]:
    """Retourne (octets, nom de fichier, mime). Lève ExportError si le rapport n'est pas validé."""
    m = build_model(run)
    base = f"rapport_conformite_{run.id}"
    if fmt == "md":
        data = to_markdown(m).encode("utf-8")
    elif fmt == "html":
        data = to_html(m).encode("utf-8")
    elif fmt == "json":
        full = {k: v for k, v in run.to_dict().items()}
        data = json.dumps({"rapport": m, "audit": full}, ensure_ascii=False, indent=1).encode("utf-8")
    elif fmt == "docx":
        data = to_docx(m)
    elif fmt == "pdf":
        data = to_pdf(m)
    else:
        raise ExportError(f"Format inconnu : {fmt}")
    if log:
        run.journal.add("export", f"Export {fmt.upper()} généré ({len(data)} octets) après validation par {run.workflow['validated_by']}.", resources={"format": fmt})
    return data, f"{base}.{fmt}", FORMATS[fmt][1]
