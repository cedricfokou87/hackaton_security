"""Smoke test de l'interface Streamlit (sans navigateur) avec un faux LLM."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import fake_llm
from core import llm, pipeline, workflow
llm.call_tool = fake_llm.call_tool
from streamlit.testing.v1 import AppTest

run = pipeline.run_audit("fiche_01.txt", (ROOT / "samples/fiche_01.txt").read_bytes())
at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
at.session_state["run"] = run
at.run()
assert not at.exception, at.exception
print("OK brouillon : onglets", len(at.tabs), "| expanders", len(at.expander), "| formulaires/boutons", len(at.button))

# décision via le formulaire du premier constat affiché (C11, gravité critique)
at.text_input(key="reviewer").set_value("Dr Mballa")
at.radio(key="d1_C11").set_value("Accepter")
at.radio(key="d2_C11").set_value("Modifier")
at.text_area(key="ct_C11").set_value("Demander l'autorisation de l'Autorité avant tout transfert vers l'Europe.")
[b for b in at.button if b.label == "Enregistrer"][0].click().run()
assert not at.exception and not at.error, (at.exception, [e.value for e in at.error])
h = next(f for f in run.findings if f["criterion_id"] == "C11")["human"]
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
