"""Smoke test de l'interface Streamlit (sans navigateur) avec le Mode Démo (pipeline réel, sans clé API)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")
from core import config, pipeline, workflow

config.set_runtime(provider="demo", demo=True, pii=True)
from streamlit.testing.v1 import AppTest

run = pipeline.run_audit("fiche_01.txt", (ROOT / "samples/fiche_01.txt").read_bytes())
assert not run.stop_reason
at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
at.session_state["run"] = run
at.run()
assert not at.exception, at.exception
print("OK brouillon : onglets", len(at.tabs), "| expanders", len(at.expander), "| formulaires/boutons", len(at.button))
assert len(at.tabs) >= 6

# décision via le formulaire du premier constat critique affiché (C04 en Mode Démo)
cid = "C04"
at.text_input(key="reviewer").set_value("Dr Mballa")
at.radio(key=f"d1_{cid}").set_value("Accepter")
at.radio(key=f"d2_{cid}").set_value("Modifier")
at.text_area(key=f"ct_{cid}").set_value("Collecter les données sensibles uniquement avec consentement exprès.")
# Le premier bouton Enregistrer correspond au premier constat critique affiché
[b for b in at.button if b.label == "Enregistrer"][0].click().run()
assert not at.exception and not at.error, (at.exception, [e.value for e in at.error])
h = next(f for f in run.findings if f["criterion_id"] == cid)["human"]
assert h["decision"] == "accepte" and h["reviewer"] == "Dr Mballa" and h["correction_decision"] == "modifie"
print("OK décision enregistrée via l'interface (constat accepté, correction modifiée, relecteur tracé)")

# état validé : exports visibles
for p in workflow.pending(run):
    (workflow.review_finding if p["what"] == "constat" else workflow.review_correction)(run, p["criterion_id"], "Dr Mballa", "accepte")
workflow.validate(run, "Dr Mballa")
at.session_state["run"] = run
at.run()
assert not at.exception, at.exception
print("OK rapport validé : affichage et exports sans exception")
