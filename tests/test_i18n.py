"""Parité français / anglais et rendu de l'interface dans les deux langues."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

from core import config, i18n, pipeline

ok = lambda m: print("  OK ", m)
_PH = re.compile(r"\{(\w+)")


def _placeholders(text: str) -> set[str]:
    return set(_PH.findall(text or ""))


tables = {
    "ui": i18n.UI,
    "stop": i18n.STOP_MSG,
    "step": i18n.STEP_LABEL,
    "status": i18n.STATUS_LABEL,
    "level": i18n.LEVEL_LABEL,
    "doctype": i18n.DOCTYPE_LABEL,
}
for name, table in tables.items():
    assert set(table) == {"fr", "en"}, name
    fr, en = table["fr"], table["en"]
    assert set(fr) == set(en), (name, set(fr) ^ set(en))
    for key in fr:
        assert fr[key] and en[key], (name, key)
        assert _placeholders(fr[key]) == _placeholders(en[key]), (name, key, fr[key], en[key])
assert i18n.t("launch") == "▶ Lancer l'audit"
assert "Resume the audit" in i18n.t("resume", "en", provider="demo", model="moteur-demo")
assert i18n.mapped("stop", "quota_atteint") == i18n.STOP_MSG["fr"]["quota_atteint"]
assert i18n.mapped("status", "conforme", "en") == "Compliant"
ok("parité exacte des clés, textes non vides et espaces réservés identiques")

from streamlit.testing.v1 import AppTest

config.set_runtime(provider="demo", demo=True, pii=True)
audit = pipeline.run_audit("fiche_01.txt", (ROOT / "samples/fiche_01.txt").read_bytes())
assert not audit.stop_reason

at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
at.session_state["run"] = audit
at.run()
assert not at.exception, at.exception
labels = " ".join(b.label or "" for b in at.button)
assert "▶ Lancer l'audit" in labels
assert "🗑️ Effacer la session" in labels
assert at.session_state["ui_lang"] == "fr"
assert at.session_state["run"].id == audit.id
ok("interface française par défaut, audit conservé")

kept_keys = dict(at.session_state.get("api_keys") or {"openai": "secrete"})
at.session_state["api_keys"] = kept_keys
at.session_state["audit_checkpoint"] = {"doctype": {"type": "fiche_registre"}}
at.session_state["ui_lang"] = "en"
at.run()
assert not at.exception, at.exception
assert at.session_state["run"].id == audit.id
assert at.session_state["api_keys"]["openai"] == "secrete"
assert at.session_state["audit_checkpoint"]["doctype"]["type"] == "fiche_registre"
text = " ".join((b.label or "") for b in at.button) + " " + " ".join(getattr(s, "value", "") or "" for s in at.subheader)
assert "Start audit" in text or "▶ Start audit" in text
assert "Import a document to audit" in text
ok("bascule anglais sans effacer l'audit, les clés ni le checkpoint")

quota = pipeline.AuditRun("quota.txt")
quota.stop_reason = "quota_atteint"
quota.provider = "gemini"
quota.model = "gemini-3.8-flash"
quota.quota_info = {"provider": "gemini", "model": "gemini-3.8-flash", "retry_after_s": 12, "hard_quota": False}
quota.upload = {"filename": "quota.txt", "size": 10, "kind": "texte", "sha256": "abc", "errors": [], "warnings": []}
quota.journal.add("erreur", "quota", status="refus", title="quota")
at.session_state["run"] = quota
at.session_state["ui_lang"] = "en"
at.session_state["audit_checkpoint"] = {
    "doctype": {"type": "fiche_registre"}, "extraction": {"finalites": {}},
    "findings_by_id": {"C01": {}}, "masked_text": "x", "filename": "quota.txt",
}
at.run()
assert not at.exception, at.exception
banner = " ".join(e.value or "" for e in at.error)
assert "Usage capacity reached" in banner
assert any((b.label or "").startswith("▶ Resume the audit") for b in at.button)
ok("bandeau de quota et bouton de reprise en anglais")

long_run = pipeline.AuditRun("long.txt")
long_run.stop_reason = "document_trop_long"
long_run.long_doc_info = {"chars": 220000, "limit": 200000, "parts": 2}
long_run.upload = {"filename": "long.txt", "size": 10, "kind": "texte", "sha256": "abc", "errors": [], "warnings": []}
long_run.journal.add("ingestion", "long", status="alerte", title="long")
at.session_state["run"] = long_run
at.session_state["audit_checkpoint"] = None
at.session_state["long_doc_payload"] = {"filename": "long.txt", "raw_bytes": b"x"}
at.session_state["ui_lang"] = "en"
at.run()
assert not at.exception, at.exception
warn = " ".join(w.value or "" for w in at.warning)
assert "220000" in warn and "characters" in warn
labels = [b.label or "" for b in at.button]
assert any("2 passes" in label for label in labels)
assert any("Truncate" in label for label in labels)
ok("avertissement document trop long en anglais")

at.session_state["run"] = audit
at.session_state["ui_lang"] = "en"
at.session_state["confirm_accept_all"] = False
at.run()
assert not at.exception, at.exception
next(b for b in at.button if b.key == "btn_accept_all_step1").click().run()
assert at.session_state["confirm_accept_all"] is True
warn = " ".join(w.value or "" for w in at.warning)
assert "accepted at once" in warn
assert any((b.label or "").startswith("✅ Confirm and accept all") for b in at.button)
ok("acceptation groupée en deux temps affichée en anglais")

print("\nTOUS LES TESTS D'INTERFACE BILINGUE PASSENT")
