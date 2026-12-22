"""Appels LLM bornés, checkpoint mémoire et reprise sur un autre moteur."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

from core import config, llm, pipeline

ok = lambda m: print("  OK ", m)

config.set_runtime(provider="demo", demo=True, pii=True)
real_call = llm.call_tool
counted = {"n": 0, "tools": []}


def _counting(system, user, tool, max_tokens=4000, journal=None, cancel_event=None, **kwargs):
    counted["n"] += 1
    counted["tools"].append(tool["name"])
    return real_call(system, user, tool, max_tokens=max_tokens, journal=journal, cancel_event=cancel_event)


llm.call_tool = _counting
try:
    full = pipeline.run_audit("fiche_01.txt", (ROOT / "samples/fiche_01.txt").read_bytes())
finally:
    llm.call_tool = real_call
assert not full.stop_reason, full.stop_reason
assert full.checkpoint is None
assert counted["n"] <= 5, (counted["n"], counted["tools"])
assert counted["tools"].count("classer_document") == 1
assert counted["tools"].count("enregistrer_extraction") == 1
assert "enregistrer_constat" not in counted["tools"]
assert counted["tools"].count("enregistrer_constats_lot") <= 3
ok(f"audit complet : {counted['n']} appel(s) LLM, lots groupés uniquement")

# Quota après le premier lot de 8 critères.
from core import demo as demo_mod

calls = []


def _quota_after_first_batch(system, user, tool, max_tokens=4000, journal=None, cancel_event=None, **kwargs):
    calls.append(tool["name"])
    if tool["name"] == "enregistrer_constats_lot" and "CRITÈRE C09" in user:
        raise llm.QuotaExceededError(
            "quota", provider="gemini", model="gemini-3.8-flash", retry_after_s=42, hard_quota=True, detail="quota",
        )
    return demo_mod.call_tool(system, user, tool, max_tokens=max_tokens)


config.set_runtime(provider="demo", demo=True, pii=False)
llm.call_tool = _quota_after_first_batch
try:
    stopped = pipeline.run_audit(
        "fiche_01.txt", (ROOT / "samples/fiche_01.txt").read_bytes(), forced_type="fiche_registre",
    )
finally:
    llm.call_tool = real_call
assert stopped.stop_reason == "quota_atteint", (stopped.stop_reason, stopped.security.get("error"))
cp = stopped.checkpoint
assert cp and cp.get("doctype") and cp.get("extraction")
assert len(cp.get("findings_by_id") or {}) == 8, sorted(cp.get("findings_by_id") or {})
assert cp.get("masked_text")
assert stopped.llm_text is None
ok("quota après le premier lot : checkpoint avec classification, extraction et 8 constats")

resume_tools = []


def _resume_spy(system, user, tool, max_tokens=4000, journal=None, cancel_event=None, **kwargs):
    resume_tools.append(tool["name"])
    if tool["name"] == "enregistrer_constats_lot" and "AUTO-CORRECTION" not in user:
        assert "CRITÈRE C01" not in user
        assert "CRITÈRE C09" in user
    return demo_mod.call_tool(system, user, tool, max_tokens=max_tokens)


config.set_runtime(provider="demo", demo=True, model="moteur-demo", pii=False)
llm.call_tool = _resume_spy
try:
    resumed = pipeline.run_audit("fiche_01.txt", b"", checkpoint=cp)
finally:
    llm.call_tool = real_call
assert not resumed.stop_reason, (resumed.stop_reason, resumed.security.get("error"))
assert "classer_document" not in resume_tools
assert "enregistrer_extraction" not in resume_tools
assert resume_tools.count("enregistrer_constats_lot") >= 1
assert len(resumed.findings) == 17
assert resumed.checkpoint is None
assert resumed.llm_text is None
assert any(e.get("step") == "reprise" for e in resumed.journal.events)
ok("reprise : ni classification ni extraction, critères restants évalués, checkpoint purgé")

from streamlit.testing.v1 import AppTest

config.set_runtime(provider="demo", demo=True, pii=True)
ui_run = pipeline.AuditRun("fiche_01.txt")
ui_run.stop_reason = "quota_atteint"
ui_run.provider = "gemini"
ui_run.model = "gemini-3.8-flash"
ui_run.quota_info = {"provider": "gemini", "model": "gemini-3.8-flash", "retry_after_s": 42, "hard_quota": True}
ui_run.upload = {"filename": "fiche_01.txt", "size": 10, "kind": "texte", "sha256": "abc", "errors": [], "warnings": []}
ui_run.journal.add("erreur", "Quota atteint", status="refus", title="Capacité d'usage / quota atteint")
at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
at.session_state["run"] = ui_run
at.session_state["audit_checkpoint"] = {
    "doctype": {"type": "fiche_registre"},
    "extraction": {"finalites": {}},
    "findings_by_id": {f"C{i:02d}": {} for i in range(1, 9)},
    "masked_text": "texte",
    "filename": "fiche_01.txt",
}
at.run()
assert not at.exception, at.exception
infos = " ".join(i.value or "" for i in at.info)
assert "Progression conservée en mémoire" in infos
assert "classification ✓" in infos and "extraction ✓" in infos
assert "8/17 critères évalués" in infos
labels = [b.label for b in at.button]
assert any(label.startswith("▶ Reprendre l'audit avec le moteur actuel") for label in labels), labels
ok("interface : progression conservée et bouton de reprise")

print("\nTOUS LES TESTS DE REPRISE PASSENT")
