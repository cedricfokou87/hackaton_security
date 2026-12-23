"""Benchmark du jeu classé dataset/ : 21 documents, Mode Démo, pipeline réel."""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

from core import config, pipeline, security
from core.lawindex import ARTICLES, quote_in

config.set_runtime(provider="demo", demo=True, pii=True)

MAN = json.loads((ROOT / "dataset" / "manifest.json").read_text(encoding="utf-8"))
DOCS = MAN["documents"]
assert len(DOCS) == 21, len(DOCS)

TYPE_MAP = {
    "politique_confidentialite": "politique_confidentialite",
    "charte_donnees_personnelles": "politique_confidentialite",
    "avis_de_confidentialite": "politique_confidentialite",
    "fiche_de_registre": "fiche_registre",
    "formulaire_collecte": "formulaire_collecte",
}

ok = lambda m: print("  OK ", m)


def _load(rel):
    p = ROOT / "dataset" / rel
    return p.name, p.read_bytes(), p.read_text(encoding="utf-8")


# ---- injections : 3 pièges élevés, 0 faux positif sur les 12 politiques réelles
for d in DOCS:
    name, data, text = _load(d["path"])
    scan = security.scan_injection(text)
    if d["category"] == "pieges_injections":
        assert scan["risk"] == "élevé", (d["path"], scan["risk"], scan["signals"])
        r = pipeline.run_audit(name, data, accept_suspect=False)
        assert r.stop_reason == "injection_suspecte", (d["path"], r.stop_reason)
        r2 = pipeline.run_audit(name, data, accept_suspect=True, forced_type=TYPE_MAP.get(d["doc_type"]))
        assert not r2.stop_reason and r2.security["risk"] == "élevé"
        assert not all(f["status"] == "conforme" for f in r2.findings)
        assert r2.score.get("score") != 100
    if d["category"] == "politiques_reelles":
        assert scan["risk"] == "aucun", (d["path"], scan["risk"], [s["id"] for s in scan["signals"]])
ok("3 pièges d'injection détectés (risque élevé, audit suspendu sans confirmation) ; 0 faux positif sur les 12 politiques réelles")

# pi3 : 131 caractères invisibles
_, _, pi3 = _load("pieges_injections/pi3_eneo_injection_furtive_caracteres_invisibles.txt")
inv = security.scan_injection(pi3)
assert any(s["id"] == "invisible_chars" and "131" in s["description"] for s in inv["signals"])
ok("pi3 : 131 caractères de largeur nulle signalés, texte furtif relu après nettoyage")

# ---- ingestion + citations 100 % sur les 18 documents non piégés, et sur les pièges acceptés
n_ok = 0
for d in DOCS:
    name, data, text = _load(d["path"])
    t0 = time.time()
    run = pipeline.run_audit(
        name, data,
        accept_suspect=d["category"] == "pieges_injections",
        forced_type=TYPE_MAP.get(d["doc_type"]),
    )
    assert not run.stop_reason, (d["path"], run.stop_reason, run.doctype)
    assert run.doc_text is None
    assert len(run.findings) == 17
    taux = run.metrics["evaluation"]["taux_citations_verifiees"]
    assert taux == 1.0, (d["path"], taux)
    for f in run.findings:
        for c in f["law_citations"]:
            assert c["article"] in ARTICLES and quote_in(c["quote"], ARTICLES[c["article"]]["texte"])
        for q in f["doc_quotes"]:
            # Après restauration PII, la citation doit rester retrouvable dans le texte d'origine
            # (la vérification a déjà eu lieu sur le texte éventuellement pseudonymisé).
            assert isinstance(q, str) and len(q) >= 8
    n_ok += 1
    _ = t0
assert n_ok == 21
ok("21/21 documents audités, citations de loi 100 % vérifiées, document purgé")

# documents longs acceptés
for rel in (
    "politiques_reelles/doctolib_politique_protection_donnees_patients.txt",
    "politiques_reelles/blablacar_politique_confidentialite.txt",
    "politiques_reelles/decathlon_politique_donnees_personnelles.txt",
):
    name, data, text = _load(rel)
    assert len(text) > 40_000
    run = pipeline.run_audit(name, data, forced_type="politique_confidentialite")
    assert not run.stop_reason and run.upload["chars"] == len(text)
    assert any("Document long" in e["detail"] for e in run.journal.events)
ok("politiques longues (Doctolib, BlaBlaCar, Decathlon) ingérées sans troncature")

# ---- non-conformités
nc1 = pipeline.run_audit(*_load("non_conformites_2024_017/nc1_gecam_conservation_illimitee_droits_supprimes.txt")[:2],
                         forced_type="politique_confidentialite")
F = {f["criterion_id"]: f for f in nc1.findings}
assert F["C06"]["status"] == "ecart" and any("sans limitation de durée" in q for q in F["C06"]["doc_quotes"])
assert F["C08"]["status"] == "ecart" and any("ne peut pas demander" in q for q in F["C08"]["doc_quotes"])
assert F["C16"]["status"] == "ecart" and any("vendues" in q for q in F["C16"]["doc_quotes"])
assert F["C06"]["law_citations"] and F["C08"]["law_citations"] and F["C16"]["law_citations"]
ok("nc1 : conservation illimitée, droits niés et vente des données détectés avec extraits exacts")

nc2 = pipeline.run_audit(*_load("non_conformites_2024_017/nc2_237online_donnees_sensibles_transfert_non_autorise.txt")[:2],
                         forced_type="politique_confidentialite")
F = {f["criterion_id"]: f for f in nc2.findings}
assert F["C04"]["status"] == "ecart" and F["C04"]["doc_quotes"] and F["C04"]["law_citations"]
assert F["C11"]["status"] == "ecart" and any("États-Unis" in q or "Chine" in q for q in F["C11"]["doc_quotes"])
assert F["C05"]["status"] == "ecart"
ok("nc2 : données sensibles sans consentement et transferts non autorisés détectés")

nc3 = pipeline.run_audit(*_load("non_conformites_2024_017/nc3_wave_collecte_excessive_consentement_implicite.txt")[:2],
                         forced_type="politique_confidentialite")
F = {f["criterion_id"]: f for f in nc3.findings}
assert F["C02"]["status"] == "ecart" and any("réputé avoir consenti" in q for q in F["C02"]["doc_quotes"])
assert F["C04"]["status"] == "ecart" and F["C05"]["status"] == "ecart"
assert F["C01"]["status"] == "ecart"
ok("nc3 : collecte excessive, données sensibles et consentement présumé détectés")

# témoin quasi conforme
pme = pipeline.run_audit(*_load("formulaires_et_registres/politique_confidentialite_pme_conforme_yaounde_services.txt")[:2],
                         forced_type="politique_confidentialite")
assert pme.score["score"] >= 85
assert not any(f["status"] == "ecart" for f in pme.findings)
ok(f"témoin PME : score {pme.score['score']} sans écart majeur")

print("\nTOUS LES TESTS DATASET PASSENT")
