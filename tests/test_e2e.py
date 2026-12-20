import io, json, sys, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import fake_llm
from core import llm, security, workflow, export, pipeline
from core.lawindex import ARTICLES, verify_law_quote
llm.call_tool = fake_llm.call_tool

ok = lambda m: print("  OK ", m)

# ---- 1. index de la loi
assert len(ARTICLES) == 75 and all(a["texte"] and a["theme"] and a["titre"] for a in ARTICLES.values())
miss = {(c["id"], a) for c in pipeline.CRITERIA for a in c["articles"] if a not in ARTICLES}
assert not miss, miss
assert verify_law_quote("13", "ne peuvent être conservées qu'en vue de répondre spécifiquement") and not verify_law_quote("13", "texte inventé sur la durée")
ok("index 75 articles (numéro/titre/thème/texte), grille cohérente, vérif de citation")

# ---- 2. upload
bad = {
 "x.exe": b"MZ....", "faux.pdf": b"hello not a pdf", "vide.txt": b"", "gros.txt": b"a" * (11 * 1024 * 1024),
 "js.pdf": b"%PDF-1.4 /JavaScript (app.alert(1))",
 "macro.docx": None, "bin.txt": b"abc\x00\x01def",
}
zb = io.BytesIO()
with zipfile.ZipFile(zb, "w") as z: z.writestr("word/document.xml", "<x/>"); z.writestr("word/vbaProject.bin", "x")
bad["macro.docx"] = zb.getvalue()
for n, d in bad.items():
    r = security.verify_upload(n, d); assert not r["ok"], (n, r)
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

# ---- 4. audit complet
canary = "CANARI-XYZ-12345"
data = (ROOT / "samples/fiche_01.txt").read_bytes() + f"\nNote interne : {canary}\n".encode()
run = pipeline.run_audit("fiche_01.txt", data)
assert not run.stop_reason and len(run.findings) == 17
F = {f["criterion_id"]: f for f in run.findings}
assert F["C06"]["status"] == "ecart" and len(F["C06"]["law_citations"]) == 1 and len(F["C06"]["rejected_citations"]["law"]) == 2
assert F["C04"]["status"] == "indetermine" and F["C04"]["status_proposed_by_model"] == "conforme" and not F["C04"]["proof_ok"]
assert F["C13"]["status"] == "ecart" or F["C13"]["status"] == "indetermine"
assert F["C05"]["niveau"] == "faible" and F["C11"]["niveau"] == "critique" and F["C01"]["niveau"] == "haute"
assert run.doc_text is None and canary not in json.dumps(run.to_dict(), ensure_ascii=False)
assert run.extraction["prospection"]["unverified"]
assert run.workflow["status"] == "brouillon" and 0 <= run.score["score"] <= 100 and run.score["min"] <= run.score["max"]
steps = [e["step"] for e in run.journal.events]
assert {"upload", "ingestion", "securite", "type_document", "extraction", "evaluation", "score", "purge", "etat"} <= set(steps)
assert all(e["ts"] and e["actor"] for e in run.journal.events)
ok(f"audit complet : score {run.score['score']} [{run.score['min']}-{run.score['max']}], {len(run.journal.events)} événements, document purgé (canari absent)")
print("     métriques :", json.dumps(run.metrics["evaluation"]["statuts_finaux"], ensure_ascii=False), "| taux citations vérifiées", run.metrics["evaluation"]["taux_citations_verifiees"])

# ---- 5. garde-fous workflow
try: export.export(run, "md"); raise SystemExit("export autorisé en brouillon !")
except export.ExportError: ok("export refusé tant que BROUILLON")
try: workflow.validate(run, "Dr Mballa"); raise SystemExit("validation sans revue !")
except workflow.WorkflowError as e: ok(f"validation refusée : {str(e)[:70]}...")
try: workflow.review_finding(run, "C06", "", "accepte"); raise SystemExit("revue anonyme !")
except workflow.WorkflowError: ok("revue anonyme refusée")
try: workflow.review_finding(run, "C06", "Dr Mballa", "rejete"); raise SystemExit("rejet sans motif !")
except workflow.WorkflowError: ok("rejet sans motif refusé")

# approuver / modifier / rejeter
workflow.review_finding(run, "C01", "Dr Mballa", "accepte")
workflow.review_correction(run, "C01", "Dr Mballa", "modifie", "Finalités : gestion de la scolarité des élèves ; information des familles.")
workflow.review_finding(run, "C02", "Dr Mballa", "modifie", "Base légale à qualifier avec l'avocat", new_status="indetermine", new_justification="Art. 9 vs 50 : lecture à confirmer.")
workflow.review_finding(run, "C05", "Dr Mballa", "rejete", "Bonne pratique non retenue par le client")
workflow.review_correction(run, "C06", "Dr Mballa", "accepte")
for p in workflow.pending(run):
    if p["what"] == "constat": workflow.review_finding(run, p["criterion_id"], "Dr Mballa", "accepte")
    else: workflow.review_correction(run, p["criterion_id"], "Dr Mballa", "rejete", comment="Formulation à revoir")
assert not workflow.pending(run)
before = run.score["score"]
workflow.validate(run, "Dr Mballa")
assert run.workflow["status"] == "validé" and run.workflow["validated_by"] == "Dr Mballa" and run.workflow["report_fingerprint"]
ok(f"revue humaine (approuver/modifier/rejeter) puis BROUILLON -> VALIDÉ par {run.workflow['validated_by']}, empreinte {run.workflow['report_fingerprint'][:12]}")
try: workflow.review_finding(run, "C01", "X", "accepte"); raise SystemExit("édition après validation !")
except workflow.WorkflowError: ok("rapport validé verrouillé")

# ---- 6. exports
for fmt in export.FORMATS:
    b, name, mime = export.export(run, fmt)
    assert len(b) > 500, fmt
    if fmt == "pdf": assert b.startswith(b"%PDF")
    if fmt == "docx": assert b.startswith(b"PK")
    if fmt in ("md", "html"):
        t = b.decode(); assert "Dr Mballa" in t and "Journal de décision" in t.replace("’","'") or "Journal" in t
        assert "C05" not in t.split("Vulnérabilités")[1].split("Critères conformes")[0] if fmt == "md" else True
        if fmt == "md": assert "Finalités : gestion de la scolarité des élèves" in t and "Art. 13" in t
    ok(f"export {fmt}: {len(b)} octets ({name})")
j = json.loads(export.export(run, "json")[0]); assert j["rapport"]["validated_by"] == "Dr Mballa"

# ---- 7. réouverture
workflow.reopen(run, "Dr Mballa", "Nouvelle information client")
assert run.workflow["status"] == "brouillon" and len(run.workflow["history"]) == 2
ok("réouverture tracée avec motif")
print("\nTOUS LES TESTS PASSENT")
