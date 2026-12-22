"""Nouveau audit vidé, repli Gemini partagé, acceptation groupée en deux temps."""
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

from core import config, llm, pipeline, workflow

ok = lambda m: print("  OK ", m)

config.set_runtime(provider="demo", demo=True, pii=True, api_key="", model=None)

# --- acceptation groupée
run = pipeline.run_audit("fiche_01.txt", (ROOT / "samples/fiche_01.txt").read_bytes())
assert not run.stop_reason and workflow.pending(run)
try:
    workflow.accept_all_pending(run, "  ")
    raise AssertionError("relecteur vide accepté")
except workflow.WorkflowError as e:
    assert "relecteur" in str(e).lower()

first = next(f for f in run.findings if f["human"]["decision"] is None and workflow.pending(run))
# Décision déjà prise : elle doit être conservée.
kept = next(item for item in workflow.pending(run) if item["what"] == "constat")
workflow.review_finding(run, kept["criterion_id"], "Jury", "rejete", "Hors sujet pour ce document")
before = dict(next(f for f in run.findings if f["criterion_id"] == kept["criterion_id"])["human"])
counts = workflow.accept_all_pending(run, "Jury")
assert counts["findings"] >= 1 and counts["corrections"] >= 0
after = next(f for f in run.findings if f["criterion_id"] == kept["criterion_id"])["human"]
assert after["decision"] == "rejete" and after["comment"] == before["comment"]
assert workflow.pending(run) == []
assert any(e["step"] == "revue_humaine" and "groupée" in e["detail"] for e in run.journal.events)
workflow.validate(run, "Jury")
assert run.workflow["status"] == "validé"
try:
    workflow.accept_all_pending(run, "Jury")
    raise AssertionError("rapport verrouillé accepté")
except workflow.WorkflowError as e:
    assert "verrouillé" in str(e).lower() or "validé" in str(e).lower()
ok("accept_all_pending : relecteur, verrou, conservation, journal, validation immédiate")

# --- repli Gemini propagé aux threads de lots
seen = []
seen_lock = threading.Lock()
real_gemini = llm._gemini_call


def _fake_gemini(system, user, tool, max_tokens, model, cancel_event=None):
    with seen_lock:
        seen.append((threading.current_thread().name, model, tool["name"]))
    from core import demo
    out, usage = demo.call_tool(system, user, tool, max_tokens=max_tokens)
    return out, usage


llm._gemini_call = _fake_gemini
config.set_runtime(provider="gemini", demo=False, model="gemini-3.8-flash", api_key="test-key", pii=False)
import os
os.environ["GEMINI_API_KEY"] = "test-key"
try:
    llm.begin_audit()
    llm.set_remembered_gemini_model("gemini-3.5-flash-lite")
    run_g = pipeline.AuditRun("fiche_01.txt")
    run_g.provider = "gemini"
    run_g.model = "gemini-3.8-flash"
    run_g.extraction = {k: {"present": False, "value": "", "evidence": []} for k in pipeline.FIELDS}
    text = (ROOT / "samples/fiche_01.txt").read_text(encoding="utf-8")
    findings = pipeline.evaluate_in_batches(run_g, text, "fiche_registre", "Fiche de registre des traitements")
finally:
    llm._gemini_call = real_gemini
    config.set_runtime(provider="demo", demo=True, model=None, api_key="")
assert len(findings) == 17
batch_models = {model for _, model, name in seen if name in {"enregistrer_constats_lot", "enregistrer_constat"}}
assert batch_models == {"gemini-3.5-flash-lite"}, batch_models
assert any(name == "enregistrer_constats_lot" for _, _, name in seen)
worker_threads = {thread for thread, _, name in seen if name == "enregistrer_constats_lot"}
assert len(worker_threads) >= 1
ok("repli Gemini du parent : les lots parallèles appellent gemini-3.5-flash-lite seulement")

# --- interface
from streamlit.testing.v1 import AppTest

config.set_runtime(provider="demo", demo=True, pii=True)
ui_run = pipeline.run_audit("fiche_01.txt", (ROOT / "samples/fiche_01.txt").read_bytes())
at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
at.session_state["run"] = ui_run
at.run()
assert not at.exception, at.exception
pending_before = len(workflow.pending(ui_run))
assert pending_before > 0
btn = next(b for b in at.button if b.key == "btn_accept_all_step1")
btn.click().run()
assert at.session_state["confirm_accept_all"] is True
assert workflow.pending(at.session_state["run"])
assert any("acceptés d'un coup" in (w.value or "") for w in at.warning)
ok("interface : le premier clic affiche l'avertissement sans accepter")

at.text_input(key="reviewer").set_value("Jury UI").run()
confirm = next(b for b in at.button if b.key == "btn_accept_all_step2")
confirm.click().run()
assert not at.exception, at.exception
assert workflow.pending(at.session_state["run"]) == []
assert at.session_state["confirm_accept_all"] is False
ok("interface : le second clic accepte tous les éléments en attente")

# Nouveau lancement : l'ancien audit disparaît tout de suite.
old_id = at.session_state["run"].id
demo = next(t for t in at.toggle if "Démo" in (t.label or ""))
if not demo.value:
    demo.set_value(True).run()
pick = next(s for s in at.selectbox if "jeu de test" in (s.label or ""))
choice = next(opt for opt in pick.options if "orange_cameroun" in opt)
pick.set_value(choice).run()
launch = next(b for b in at.button if "Lancer l'audit" in (b.label or ""))
launch.click().run()
if at.session_state["audit_running"]:
    assert at.session_state["run"] is None
else:
    assert at.session_state["run"] is None or at.session_state["run"].id != old_id
ok("interface : lancer un nouvel audit efface l'audit précédent")

print("\nTOUS LES TESTS D'AMÉLIORATIONS PASSENT")
