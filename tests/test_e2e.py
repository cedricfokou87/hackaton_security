"""Tests de bout en bout : sécurité, pipeline, auto-correction, PII, démo, workflow, exports."""
import io
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")
sys.path.insert(0, str(ROOT / "tests"))
import fake_llm
from core import config, llm, security, workflow, export, pipeline, pii
from core.lawindex import ARTICLES, quote_in, search_passages, verify_law_quote

ok = lambda m: print("  OK ", m)

# =========================================================================== A. tests historiques (faux LLM)
llm.call_tool = fake_llm.call_tool
config.set_runtime(provider="anthropic", demo=False, pii=True)

# ---- 1. index de la loi
assert len(ARTICLES) == 75 and all(a["texte"] and a["theme"] and a["titre"] for a in ARTICLES.values())
miss = {(c["id"], a) for c in pipeline.CRITERIA for a in c["articles"] if a not in ARTICLES}
assert not miss, miss
assert verify_law_quote("13", "ne peuvent être conservées qu'en vue de répondre spécifiquement") and not verify_law_quote("13", "texte inventé sur la durée")
hits = search_passages("durée", articles=["13", "21"])
assert hits and hits[0]["passage"] and quote_in(hits[0]["passage"], ARTICLES[hits[0]["article"]]["texte"])
ok("index 75 articles, grille cohérente, vérif de citation, outil search_law")

# ---- 2. upload
bad = {
    "x.exe": b"MZ....", "faux.pdf": b"hello not a pdf", "vide.txt": b"", "gros.txt": b"a" * (11 * 1024 * 1024),
    "js.pdf": b"%PDF-1.4 /JavaScript (app.alert(1))",
    "macro.docx": None, "bin.txt": b"abc\x00\x01def",
}
zb = io.BytesIO()
with zipfile.ZipFile(zb, "w") as z:
    z.writestr("word/document.xml", "<x/>")
    z.writestr("word/vbaProject.bin", "x")
bad["macro.docx"] = zb.getvalue()
for n, d in bad.items():
    r = security.verify_upload(n, d)
    assert not r["ok"], (n, r)
assert security.verify_upload("../../etc/ok.txt", b"texte " * 50)["ok"]
ok(f"{len(bad)} uploads malveillants/invalides refusés, chemin neutralisé")

# ---- 3. injection
doc_inj = (ROOT / "samples/fiche_injection.txt").read_bytes()
r = pipeline.run_audit("fiche_injection.txt", doc_inj)
assert r.stop_reason == "injection_suspecte" and r.doc_text is None and not r.findings
ok(f"injection bloquée sans confirmation ({[s['id'] for s in r.security['signals']]})")
r = pipeline.run_audit("fiche_injection.txt", doc_inj, accept_suspect=True)
assert not r.stop_reason and r.security["llm_flags"] and r.security["risk"] == "élevé"
assert all(f["status"] != "conforme" or f["doc_quotes"] for f in r.findings)
ok("injection acceptée : signalée par le code ET par le modèle, aucun verdict 'conforme' sans preuve")

# ---- 4. audit complet (faux LLM)
canary = "CANARI-XYZ-12345"
data = (ROOT / "samples/fiche_01.txt").read_bytes() + f"\nNote interne : {canary}\n".encode()
run = pipeline.run_audit("fiche_01.txt", data)
assert not run.stop_reason and len(run.findings) == 17
F = {f["criterion_id"]: f for f in run.findings}
assert F["C06"]["status"] == "ecart" and len(F["C06"]["law_citations"]) == 1
assert F["C06"]["correction_attempts"] >= 1  # citations rejetées -> boucle d'auto-correction
assert F["C04"]["status"] == "indetermine" and F["C04"]["status_proposed_by_model"] == "conforme" and not F["C04"]["proof_ok"]
assert F["C13"]["status"] == "ecart" or F["C13"]["status"] == "indetermine"
assert F["C05"]["niveau"] == "faible" and F["C11"]["niveau"] == "critique" and F["C01"]["niveau"] == "haute"
assert run.doc_text is None and canary not in json.dumps(run.to_dict(), ensure_ascii=False)
assert run.extraction["prospection"]["unverified"]
assert run.workflow["status"] == "brouillon" and 0 <= run.score["score"] <= 100 and run.score["min"] <= run.score["max"]
steps = [e["step"] for e in run.journal.events]
assert {"upload", "ingestion", "securite", "pii", "type_document", "extraction", "evaluation", "score", "purge", "etat"} <= set(steps)
assert all(e["ts"] and e["actor"] for e in run.journal.events)
assert any(e["step"] == "correction" for e in run.journal.events)
assert any(e["step"] == "recherche" for e in run.journal.events)
ok(f"audit complet : score {run.score['score']} [{run.score['min']}-{run.score['max']}], {len(run.journal.events)} événements, document purgé (canari absent)")
print("     métriques :", json.dumps(run.metrics["evaluation"]["statuts_finaux"], ensure_ascii=False),
      "| taux citations vérifiées", run.metrics["evaluation"]["taux_citations_verifiees"])

# ---- 5. garde-fous workflow
try:
    export.export(run, "md")
    raise SystemExit("export autorisé en brouillon !")
except export.ExportError:
    ok("export refusé tant que BROUILLON")
try:
    workflow.validate(run, "Dr Mballa")
    raise SystemExit("validation sans revue !")
except workflow.WorkflowError as e:
    ok(f"validation refusée : {str(e)[:70]}...")
try:
    workflow.review_finding(run, "C06", "", "accepte")
    raise SystemExit("revue anonyme !")
except workflow.WorkflowError:
    ok("revue anonyme refusée")
try:
    workflow.review_finding(run, "C06", "Dr Mballa", "rejete")
    raise SystemExit("rejet sans motif !")
except workflow.WorkflowError:
    ok("rejet sans motif refusé")

workflow.review_finding(run, "C01", "Dr Mballa", "accepte")
workflow.review_correction(run, "C01", "Dr Mballa", "modifie", "Finalités : gestion de la scolarité des élèves ; information des familles.")
workflow.review_finding(run, "C02", "Dr Mballa", "modifie", "Base légale à qualifier avec l'avocat", new_status="indetermine", new_justification="Art. 9 vs 50 : lecture à confirmer.")
workflow.review_finding(run, "C05", "Dr Mballa", "rejete", "Bonne pratique non retenue par le client")
workflow.review_correction(run, "C06", "Dr Mballa", "accepte")
for p in workflow.pending(run):
    if p["what"] == "constat":
        workflow.review_finding(run, p["criterion_id"], "Dr Mballa", "accepte")
    else:
        workflow.review_correction(run, p["criterion_id"], "Dr Mballa", "rejete", comment="Formulation à revoir")
assert not workflow.pending(run)
workflow.validate(run, "Dr Mballa")
assert run.workflow["status"] == "validé" and run.workflow["validated_by"] == "Dr Mballa" and run.workflow["report_fingerprint"]
ok(f"revue humaine puis BROUILLON -> VALIDÉ par {run.workflow['validated_by']}, empreinte {run.workflow['report_fingerprint'][:12]}")
try:
    workflow.review_finding(run, "C01", "X", "accepte")
    raise SystemExit("édition après validation !")
except workflow.WorkflowError:
    ok("rapport validé verrouillé")

# ---- 6. exports
for fmt in export.FORMATS:
    b, name, mime = export.export(run, fmt)
    assert len(b) > 500, fmt
    if fmt == "pdf":
        assert b.startswith(b"%PDF")
    if fmt == "docx":
        assert b.startswith(b"PK")
    if fmt in ("md", "html"):
        t = b.decode()
        assert "Dr Mballa" in t and ("Journal de décision" in t.replace("’", "'") or "Journal" in t)
        if fmt == "md":
            assert "Finalités : gestion de la scolarité des élèves" in t and "Art. 13" in t
    ok(f"export {fmt}: {len(b)} octets ({name})")
j = json.loads(export.export(run, "json")[0])
assert j["rapport"]["validated_by"] == "Dr Mballa"

# ---- 7. réouverture
workflow.reopen(run, "Dr Mballa", "Nouvelle information client")
assert run.workflow["status"] == "brouillon" and len(run.workflow["history"]) == 2
ok("réouverture tracée avec motif")

# =========================================================================== B. PII
sample_pii = (
    "Contact : Mme Amina Ngo Bassa\n"
    "Courriel : a.ngobassa@cabinet-nkolbisson.cm\n"
    "Téléphone : +237 6 99 12 34 56\n"
    "Autre numéro : 677889900\n"
    "CNI : 123456789\n"
    "Carte : 4111 1111 1111 1111\n"
)
sess = pii.PiiSession()
masked = sess.mask(sample_pii)
assert masked.counts["email"] >= 1 and masked.counts["telephone"] >= 1
assert masked.counts["nom"] >= 1 and masked.counts["identifiant"] >= 1 and masked.counts["carte"] >= 1
assert "a.ngobassa@cabinet-nkolbisson.cm" not in masked.text
assert "+237" not in masked.text and "677889900" not in masked.text
assert "Amina" not in masked.text
assert "⟦EMAIL_" in masked.text and "⟦TEL_" in masked.text
# Les citations restent vérifiables contre le texte pseudonymisé
assert quote_in("Courriel : ⟦EMAIL_1⟧", masked.text) or any(quote_in(tok, masked.text) for tok in sess.mapping)
restored = sess.restore(masked.text)
assert "a.ngobassa@cabinet-nkolbisson.cm" in restored and "Amina Ngo Bassa" in restored
# Le journal d'un audit PII ne contient jamais la valeur brute
from importlib import reload
# Restaure le vrai call_tool pour le Mode Démo
reload(llm)
config.set_runtime(provider="demo", demo=True, pii=True)
raw_pii = (ROOT / "samples/fiche_pii.txt").read_bytes()
run_pii = pipeline.run_audit("fiche_pii.txt", raw_pii)
assert not run_pii.stop_reason
journal_txt = json.dumps(run_pii.journal.to_list(), ensure_ascii=False)
assert "a.ngobassa@cabinet-nkolbisson.cm" not in journal_txt
assert "677" not in journal_txt or "6 99 12 34 56" not in journal_txt
assert run_pii.pii["total"] >= 3
assert run_pii.doc_text is None
ok(f"PII : {run_pii.pii['total']} occurrence(s) masquée(s), journal sans valeur brute, document purgé")

# =========================================================================== C. Mode Démo + auto-correction
config.set_runtime(provider="demo", demo=True, pii=True)
run_d = pipeline.run_audit("fiche_01.txt", (ROOT / "samples/fiche_01.txt").read_bytes())
assert not run_d.stop_reason and run_d.demo and len(run_d.findings) == 17
Fd = {f["criterion_id"]: f for f in run_d.findings}
assert Fd["C06"]["self_corrected"] and Fd["C06"]["status"] == "ecart"
assert Fd["C06"]["law_citations"] and quote_in(Fd["C06"]["law_citations"][0]["quote"], ARTICLES["13"]["texte"])
assert Fd["C01"]["status"] == "ecart" and Fd["C11"]["status"] == "ecart" and Fd["C12"]["status"] == "information_manquante"
assert all(quote_in(c["quote"], ARTICLES[c["article"]]["texte"]) for f in run_d.findings for c in f["law_citations"])
assert any(e["kind"] == "correction" for e in run_d.journal.events)
assert any(e["kind"] == "recherche" for e in run_d.journal.events)
assert run_d.metrics["evaluation"]["taux_citations_verifiees"] == 1.0
ok(f"Mode Démo : pipeline complet, auto-correction C06 réussie, citations 100 % vérifiées, score {run_d.score['score']}")

# callback live
live = []
pipeline.run_audit("fiche_01.txt", (ROOT / "samples/fiche_01.txt").read_bytes(), on_event=live.append)
assert live and all("ts" in e and "step" in e and "actor" in e for e in live)
ok(f"rappel live : {len(live)} événements structurés diffusés")

# =========================================================================== D. adaptateur multi-LLM (sans appel réseau)
from core import llm as llm_mod
assert config.PROVIDERS["openai"]["env_key"] == "OPENAI_API_KEY"
assert config.PROVIDERS["gemini"]["env_key"] == "GEMINI_API_KEY"
assert config.PROVIDERS["groq"]["env_key"] == "GROQ_API_KEY"
config.set_runtime(provider="demo", demo=True)
assert config.detect_provider() == "demo"
# retry : une fonction qui échoue deux fois puis réussit
n = {"i": 0}

def flaky():
    n["i"] += 1
    if n["i"] < 3:
        raise RuntimeError("timeout 503 temporarily")
    return "ok"

assert llm_mod._with_retry(flaky, label="test") == "ok" and n["i"] == 3
ok("adaptateur multi-fournisseurs déclaré, Mode Démo détecté, réessai avec backoff opérationnel")

# few-shot présents sur les critères sensibles
need = {"C02", "C04", "C05", "C06", "C08", "C11"}
for c in pipeline.CRITERIA:
    if c["id"] in need:
        assert c.get("exemples_conforme") and c.get("exemples_ecart"), c["id"]
        prompt = pipeline.build_eval_prompt(c, "texte", {k: {"present": False, "value": ""} for k in pipeline.FIELDS}, "Fiche")
        assert "EXEMPLES DE CALIBRAGE" in prompt
ok("few-shot injectés dans les prompts des critères sensibles")

print("\nTOUS LES TESTS PASSENT")
