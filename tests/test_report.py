"""Rapports PDF, Markdown, HTML et JSON, en français et en anglais."""
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

from core import config, export, pipeline, report, workflow
from pypdf import PdfReader

ok = lambda m: print("  OK ", m)

config.set_runtime(provider="demo", demo=True, pii=True)
path = ROOT / "dataset/politiques_reelles/gecam_legecam_politique_confidentialite.txt"
run = pipeline.run_audit(path.name, path.read_bytes())
assert not run.stop_reason
run.findings[0]["justification"] = (run.findings[0].get("justification") or "") + " L’utilisateur — « contrôle » · 12 € · l’exécution."
workflow.accept_all_pending(run, "cedric")
workflow.validate(run, "cedric")

pdf = export.export(run, "pdf", log=False, lang="fr")[0]
assert pdf.startswith(b"%PDF")
text = "\n".join((page.extract_text() or "") for page in PdfReader(io.BytesIO(pdf)).pages)
assert text.count("?") == 0, text[text.find("?" ) - 40: text.find("?") + 40] if "?" in text else ""
assert "Somme" in text
assert "Accepté" in text
assert "Page 1 /" in text
assert "L’utilisateur" in text or "L'utilisateur" in text
assert "€" in text
assert "—" in text
ok("PDF GECAM : aucun ? parasite, formule Somme, accents et page X / Y")

md = export.export(run, "md", log=False, lang="fr")[0].decode("utf-8")
assert md.startswith("# ")
assert "Score global" in md
assert "Somme" in md and "Σ" not in md
assert "🟢" in md and "| C01 |" in md
assert "Accepté" in md
ok("Markdown : synthèse, pastilles et contrôles accentués")

html = export.export(run, "html", log=False, lang="fr")[0].decode("utf-8")
assert "<h1>" in html and "Score global" in html
assert "Synthèse des critères" in html
assert "@media print" in html
ok("HTML autonome : en-tête, synthèse et style d'impression")

payload = json.loads(export.export(run, "json", log=False, lang="fr")[0].decode("utf-8"))
assert "rapport" in payload and "audit" in payload
assert payload["synthese"]["relecteur"] == "cedric"
assert "date_lisible" in payload["synthese"] and "compteurs" in payload["synthese"]
assert payload["constats"] and payload["journal"]
raw = export.export(run, "json", log=False)[0].decode("utf-8")
assert "\n  \"" in raw
ok("JSON : synthèse ajoutée, clés historiques conservées, indentation 2")

en_pdf = export.to_pdf(export.build_model(run), "en")
en_text = "\n".join((page.extract_text() or "") for page in PdfReader(io.BytesIO(en_pdf)).pages)
assert "Compliance audit report" in en_text
assert en_text.count("?") == 0
en_md = report.to_markdown(export.build_model(run), "en")
assert "Overall score" in en_md or "Score global" in en_md
assert "Accepted" in en_md
en_html = report.render_html(export.build_model(run), "en")
assert "Compliance audit report" in en_html and "Accepted" in en_html
ok("exports anglais : PDF, Markdown et HTML")

# Le repli WinAnsi ne remplace pas une apostrophe par ?
saved = report._FONTS
report._FONTS = ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", False)
try:
    safe = report.pdf_text("l’utilisateur — Σ « devis » œ")
    assert "?" not in safe
    assert "l'utilisateur" in safe
    assert "Somme" in safe
finally:
    report._FONTS = saved
ok("repli typographique : apostrophe, tiret et Somme sans ?")

print("\nTOUS LES TESTS DE RAPPORT PASSENT")
