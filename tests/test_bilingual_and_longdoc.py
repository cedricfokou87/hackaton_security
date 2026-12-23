"""Politiques anglaises, documents bilingues et documents trop longs."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

from core import config, export, llm, pipeline, workflow
from core.lawindex import ARTICLES, quote_in

ok = lambda m: print("  OK ", m)

ENGLISH = """Privacy Policy

Data controller: Sahel Digital Ltd, Yaounde.
Purposes: we collect personal data to provide customer accounts and to answer support requests.
Legal basis: consent of the data subject, freely given and specific.
Personal data: name, email address and account identifier.
Third parties: hosting sub-processors acting on our instructions.
Retention period: 5 years after the end of the customer contract.
Security measures: encryption of personal data at rest and access control by role.
Data subject rights: right to access, rectification, erasure, objection and portability.
Contact the data protection officer at privacy@sahel-digital.cm to exercise your rights.
International transfer: personal data may be transferred to Ireland as a third country.
We do not collect health data or biometric data. This service is not directed at children or minors.
"""

config.set_runtime(provider="demo", demo=True, pii=True)
en_run = pipeline.run_audit("privacy_en.txt", ENGLISH.encode("utf-8"))
assert not en_run.stop_reason, (en_run.stop_reason, en_run.security.get("error"), en_run.doctype)
assert en_run.doctype["type"] == "politique_confidentialite"
quotes = [q for f in en_run.findings for q in (f.get("doc_quotes") or [])]
assert any("Data controller" in q or "Retention period" in q or "Purposes" in q for q in quotes), quotes[:6]
assert all(quote_in(q, ENGLISH) for q in quotes)
laws = [c for f in en_run.findings for c in (f.get("law_citations") or [])]
assert laws and all(quote_in(c["quote"], ARTICLES[c["article"]]["texte"]) for c in laws)
workflow.accept_all_pending(en_run, "Jury")
workflow.validate(en_run, "Jury")
for fmt in ("md", "json", "docx", "pdf"):
    data, name, _ = export.export(en_run, fmt, log=False)
    assert data and name.endswith(fmt)
assert export.to_pdf(export.build_model(en_run)).startswith(b"%PDF")
ok("politique anglaise en Mode Démo : citations vérifiées et exports")

real_call = llm.call_tool
seen = {"n": 0}

def _mock(system, user, tool, max_tokens=4000, journal=None, cancel_event=None, **kwargs):
    seen["n"] += 1
    from core import demo as demo_mod
    return demo_mod.call_tool(system, user, tool, max_tokens=max_tokens)

llm.call_tool = _mock
try:
    mocked = pipeline.run_audit("privacy_en.txt", ENGLISH.encode("utf-8"))
finally:
    llm.call_tool = real_call
assert not mocked.stop_reason and seen["n"] >= 1
assert any("Purposes" in q or "Legal basis" in q for f in mocked.findings for q in f.get("doc_quotes") or [])
ok("politique anglaise avec modèle simulé : extraits anglais conservés")

MIXED = """Politique de confidentialité / Privacy Policy

Responsable du traitement : Sahel Digital, Yaoundé. Data controller: Sahel Digital Ltd.
Finalités : gestion des comptes clients. Purposes: customer account management.
Base légale : consentement préalable. Legal basis: specific consent.
Données collectées : nom et adresse. Personal data: name and address.
Durée de conservation : 3 ans. Retention period: 3 years after the contract ends.
Sécurité : chiffrement. Security measures: encryption and access control.
Droits : accès, rectification et effacement. Data subject rights: right to access, rectification and erasure.
Contact : privacy@sahel-digital.cm
"""
mixed = pipeline.run_audit("bilingue.txt", MIXED.encode("utf-8"))
assert not mixed.stop_reason, mixed.stop_reason
text_quotes = " ".join(q for f in mixed.findings for q in f.get("doc_quotes") or [])
assert "Finalités" in text_quotes and "Purposes" in text_quotes
assert "Retention period" in text_quotes and "Durée de conservation" in text_quotes
ok("document bilingue français / anglais audité")

# Document trop long : clauses exclusives de chaque moitié
filler = ("This privacy policy describes personal data processing for customer accounts. " * 40 + "\n")
half = config.MAX_TEXT_CHARS // 2
body = (
    "Privacy Policy\nData controller: Sahel Digital Ltd, Yaounde.\n"
    "Retention period: 5 years after the end of the customer contract.\n"
    + (filler * ((half // len(filler)) + 2))
)
while len(body) < config.MAX_TEXT_CHARS + 5000:
    body += filler
body += (
    "\nInternational transfer: personal data may be transferred to Ireland as a third country.\n"
    "Data subject rights: right to access, rectification, erasure and objection by writing to privacy@sahel-digital.cm.\n"
)
assert len(body) > config.MAX_TEXT_CHARS
part1_clause = "Retention period: 5 years after the end of the customer contract."
part2_clause = "International transfer: personal data may be transferred to Ireland as a third country."
assert body.find(part1_clause) < config.MAX_TEXT_CHARS // 2
assert body.find(part2_clause) > config.MAX_TEXT_CHARS

calls = {"n": 0}

def _count(system, user, tool, max_tokens=4000, journal=None, cancel_event=None, **kwargs):
    calls["n"] += 1
    from core import demo as demo_mod
    return demo_mod.call_tool(system, user, tool, max_tokens=max_tokens)

llm.call_tool = _count
try:
    asked = pipeline.run_audit("long.txt", body.encode("utf-8"), long_doc_mode="ask", forced_type="politique_confidentialite")
finally:
    llm.call_tool = real_call
assert asked.stop_reason == "document_trop_long"
assert calls["n"] == 0
assert asked.long_doc_info["chars"] > config.MAX_TEXT_CHARS
assert asked.long_doc_payload and asked.long_doc_payload["raw_bytes"]
ok("mode ask : arrêt avant tout appel au modèle")

llm.call_tool = _count
calls["n"] = 0
try:
    split = pipeline.run_audit("long.txt", asked.long_doc_payload["raw_bytes"], long_doc_mode="split", forced_type="politique_confidentialite")
finally:
    llm.call_tool = real_call
assert not split.stop_reason, (split.stop_reason, split.security.get("error"))
joined = " ".join(q for f in split.findings for q in f.get("doc_quotes") or [])
assert "Retention period" in joined, joined[:400]
assert "International transfer" in joined or "Data subject rights" in joined
assert all(quote_in(q, body) for f in split.findings for q in f.get("doc_quotes") or [])
assert split.long_doc_payload is None
assert any("2 passes" in (e.get("detail") or "") or "partie 1" in (e.get("detail") or "").lower() or "Passe 1/2" in (e.get("detail") or "") for e in split.journal.events)
ok("mode split : les deux moitiés sont fusionnées et les extraits restent vérifiés")

trunc = pipeline.run_audit("long.txt", body.encode("utf-8"), long_doc_mode="truncate", forced_type="politique_confidentialite")
assert not trunc.stop_reason, trunc.stop_reason
assert any("tronqué" in (e.get("detail") or "") for e in trunc.journal.events)
assert trunc.long_doc_payload is None
ok("mode truncate : troncature journalisée")

from streamlit.testing.v1 import AppTest
config.set_runtime(provider="demo", demo=True, pii=True)
ui = pipeline.AuditRun("long.txt")
ui.stop_reason = "document_trop_long"
ui.long_doc_info = {"chars": 220000, "limit": config.MAX_TEXT_CHARS, "parts": 2}
ui.upload = {"filename": "long.txt", "size": 220000, "kind": "texte", "sha256": "abc", "errors": [], "warnings": []}
ui.journal.add("ingestion", "Document trop long", status="alerte", title="Document trop long")
at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
at.session_state["run"] = ui
at.session_state["long_doc_payload"] = {"filename": "long.txt", "raw_bytes": b"x", "accept_suspect": False, "forced_type": None, "pii_enabled": True}
at.run()
assert not at.exception, at.exception
assert any("caractères" in (w.value or "") for w in at.warning)
labels = [b.label for b in at.button]
assert any(label.startswith("📑 Confirmer : analyser en 2 passes") for label in labels)
assert any(label.startswith("✂️ Tronquer") for label in labels)
next(b for b in at.button if "Effacer la session" in (b.label or "")).click().run()
assert at.session_state["run"] is None
assert at.session_state["long_doc_payload"] is None
ok("interface : choix 2 passes ou troncature, puis purge à l'effacement de session")

print("\nTOUS LES TESTS BILINGUES ET DOCUMENTS LONGS PASSENT")
