"""Tests de non-régression issus de l'audit : cache de clé, schéma Gemini, PII, encodage, exports."""
import io
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

from core import config, export, llm, pipeline, pii, security, workflow
from core.lawindex import quote_in

ok = lambda m: print("  OK ", m)

# Cache client : deux clés distinctes ne doivent pas partager le même client
k1 = llm._cache_key("openai", "sk-aaaaaa-111")
k2 = llm._cache_key("openai", "sk-aaaaaa-222")
assert k1 != k2
assert "sk-aaaaaa" not in k1
ok("cache client indexé par empreinte complète de la clé")

# Schéma Gemini : clés refusées retirées, union de types aplatie
schema = {
    "type": "object",
    "additionalProperties": False,
    "$schema": "https://json-schema.org",
    "properties": {
        "statut": {"type": ["string", "null"], "default": "ecart"},
        "notes": {"type": "array", "items": {"type": "string"}, "minItems": 1},
    },
}
clean = llm.sanitize_gemini_schema(schema)
assert "additionalProperties" not in clean and "$schema" not in clean
assert clean["properties"]["statut"]["type"] == "string"
assert "default" not in clean["properties"]["statut"]
assert "minItems" not in clean["properties"]["notes"]
ok("schéma Gemini nettoyé")

# JSON dans une clôture Markdown
assert llm.parse_json_payload("```json\n{\"status\": \"ecart\"}\n```")["status"] == "ecart"
msg = llm.friendly_error("gemini", 503, '{"error":{"code":503,"message":"high demand"}}')
assert "indisponible" in msg and "high demand" in msg and "503" in msg and not msg.strip().startswith("{")
generic = llm.friendly_error(
    "gemini",
    400,
    '{"error":{"code":400,"message":"Request contains an invalid argument.","details":[{"fieldViolations":[{"field":"generation_config.thinking_config","description":"Unknown name thinkingBudget"}]}]}}',
)
assert "thinking_config" in generic and "thinkingBudget" in generic
ok("erreur fournisseur reformulée en français")

# PII : la loi et les titres ne sont pas des téléphones ni des noms ; une citation masquée se vérifie
sess = pii.PiiSession()
law = "Loi n° 2024/017 du 23 décembre 2024. POLITIQUE DE CONFIDENTIALITÉ."
assert sess.mask(law).text == law
doc = "Contact : Mme Amina Ngo Bassa. Courriel : a.ngobassa@cabinet.cm."
masked = sess.mask(doc)
assert "⟦NOM_" in masked.text and "⟦EMAIL_" in masked.text
quote = "Courriel : ⟦EMAIL_1⟧."
assert quote_in(quote, masked.text)
assert not quote_in(quote, doc)
assert "a.ngobassa@cabinet.cm" in sess.restore(quote)
ok("citations vérifiées sur le texte masqué, puis restaurées")

# Encodage Windows-1252
raw = "Politique de confidentialité — données personnelles des clients et durée de conservation.".encode("cp1252")
# assez long pour MIN? read_document exige 50 caractères
raw = (raw.decode("cp1252") + " " + "Texte complémentaire pour dépasser le seuil minimal de lecture. " * 3).encode("cp1252")
up = security.verify_upload("note.txt", raw)
assert up["ok"]
text, _ = security.read_document(up, raw)
assert "confidentialité" in text and "—" in text
ok("fichier Windows-1252 lu sans casser les accents ni le tiret cadratin")

# DOCX avec tableau
from docx import Document
buf = io.BytesIO()
d = Document()
d.add_paragraph("Fiche de registre des traitements")
table = d.add_table(rows=2, cols=2)
table.cell(0, 0).text = "Responsable du traitement"
table.cell(0, 1).text = "Clinique Exemple"
table.cell(1, 0).text = "Finalités"
table.cell(1, 1).text = "Suivi des patients et gestion des rendez-vous de la clinique"
d.save(buf)
data = buf.getvalue()
up = security.verify_upload("fiche.docx", data)
assert up["ok"], up
text, _ = security.read_document(up, data)
assert "Clinique Exemple" in text and "Finalités" in text
ok("DOCX : texte des tableaux extrait")

# PDF vide / illisible
bad_pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
up = security.verify_upload("scan.pdf", bad_pdf)
# peut être accepté à la vérif puis refusé à la lecture
if up["ok"]:
    try:
        security.read_document(up, bad_pdf)
        raise SystemExit("PDF vide accepté")
    except Exception as e:
        assert "PDF" in str(e) or "texte" in str(e).lower() or "court" in str(e).lower()
ok("PDF sans texte ou corrompu refusé avec un message lisible")

# Exports : accents, script, unicode
config.set_runtime(provider="demo", demo=True, pii=True)
sample = (
    "POLITIQUE DE CONFIDENTIALITÉ\n"
    "Responsable du traitement : Société Exemple, Yaoundé.\n"
    "Finalités : gestion des comptes clients.\n"
    "Données collectées : nom, prénom, e-mail.\n"
    "Durée de conservation : 3 ans après la fin de la relation.\n"
    "Droits : accès, rectification, effacement — écrire à privacy@exemple.cm.\n"
    "Note : « guillemets » et apostrophe ’ ainsi qu’une flèche →.\n"
    "Injection : <script>alert(1)</script> et texte assez long pour l'audit automatique du document.\n"
)
run = pipeline.run_audit("unicode.txt", sample.encode("utf-8"), forced_type="politique_confidentialite")
assert not run.stop_reason, run.stop_reason
# injecter un extrait hostile dans un constat pour tester l'échappement HTML
cible = next(f for f in run.findings if f["status"] in ("ecart", "information_manquante", "indetermine"))
cible["doc_quotes"] = ["<script>alert(1)</script> « citation » — suite"]
for p in workflow.pending(run):
    if p["what"] == "constat":
        workflow.review_finding(run, p["criterion_id"], "Jury", "accepte")
    else:
        workflow.review_correction(run, p["criterion_id"], "Jury", "accepte")
workflow.validate(run, "Jury")
html = export.export(run, "html")[0].decode("utf-8")
assert "<script>alert(1)</script>" not in html
assert "&lt;script&gt;" in html
for fmt in ("md", "json", "docx", "pdf"):
    blob, _, _ = export.export(run, fmt)
    assert len(blob) > 200, fmt
assert export.export(run, "pdf")[0].startswith(b"%PDF")
ok("exports MD/HTML/JSON/DOCX/PDF : Unicode conservé, HTML échappé")

# Régressions d'audit : classification tolérante, journal/annulation transmis, sorties mal formées
from core import doctype
seen = {}
orig_call = llm.call_tool

def _spy(system, user, tool, max_tokens=4000, journal=None, cancel_event=None, **kwargs):
    seen["journal"] = journal
    seen["cancel"] = cancel_event
    return {"classer_document": {"type": "inconnu", "confidence": "0.9", "rationale": None}}, {"input_tokens": 1, "output_tokens": 1}

llm.call_tool = _spy
marker = object()
cancel = object()
res, _ = doctype.classify("Politique de confidentialité. Nous collectons des données personnelles. Vos droits. " * 8, journal=marker, cancel_event=cancel)
llm.call_tool = orig_call
assert seen["journal"] is marker and seen["cancel"] is cancel
assert res["type"] in doctype.TYPES
assert isinstance(res["rationale"], str) and res["rationale"]
ok("classification : journal et annulation transmis, type inconnu et confiance texte tolérés")

wrapped = llm.coerce_tool_output({"enregistrer_constats_lot": {"constats": {"C01": {"statut": "INVALIDE"}}}}, "enregistrer_constats_lot")
assert wrapped["constats"][0]["criterion_id"] == "C01"
norm = __import__("core.prompts", fromlist=["normalize_batch_item"]).normalize_batch_item({
    "statut": "INVALIDE", "citations_document": "extrait unique assez long", "citations_loi": [None, {"quote": "x"}], "elements_manquants": None,
})
assert norm["status"] == "indetermine" and norm["doc_quotes"] == ["extrait unique assez long"] and norm["elements_manquants"] == []
ok("sorties de lot mal formées normalisées sans exception")

print("\nTOUS LES TESTS D'AUDIT PASSENT")
