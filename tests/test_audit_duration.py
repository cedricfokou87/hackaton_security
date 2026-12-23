"""Temps total d'audit, hors validation humaine et hors attente de reprise."""
import ast
import io
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

from core import config, export, llm, pipeline, workflow
from core.journal import Journal
from pypdf import PdfReader

ok = lambda m: print("  OK ", m)

assert pipeline.format_audit_duration(400) == "0,4 s"
assert pipeline.format_audit_duration(18400) == "18,4 s"
assert pipeline.format_audit_duration(72000) == "1 min 12 s"
assert pipeline.format_audit_duration(400, "en") == "0.4 s"
ok("format lisible de la durée")

config.set_runtime(provider="demo", demo=True, pii=True)
run = pipeline.run_audit("fiche_01.txt", (ROOT / "samples/fiche_01.txt").read_bytes(), forced_type="fiche_registre")
assert not run.stop_reason
assert run.audit_duration_ms > 0
assert run.metrics["performance"]["audit_duration_ms"] == run.audit_duration_ms
assert any(e.get("step") == "duree" and "hors validation humaine" in (e.get("detail") or "") for e in run.journal.to_list())
ok("durée renseignée à la fin de l'analyse et journalisée")

frozen = run.audit_duration_ms
time.sleep(0.35)
workflow.accept_all_pending(run, "Jury")
workflow.validate(run, "Jury")
pipeline.refresh(run)
assert run.audit_duration_ms == frozen
assert run.metrics["performance"]["audit_duration_ms"] == frozen
ok("la validation humaine n'augmente pas la durée")

# Reprise : le temps d'attente entre l'arrêt et la reprise n'est pas compté.
from core import demo as demo_mod

real_call = llm.call_tool


def _quota(system, user, tool, max_tokens=4000, journal=None, cancel_event=None, **kwargs):
    if tool["name"] == "enregistrer_constats_lot" and "CRITÈRE C09" in user:
        raise llm.QuotaExceededError("quota", provider="gemini", model="gemini-3.8-flash", retry_after_s=1, hard_quota=True, detail="quota")
    return demo_mod.call_tool(system, user, tool, max_tokens=max_tokens)


llm.call_tool = _quota
try:
    stopped = pipeline.run_audit("fiche_01.txt", (ROOT / "samples/fiche_01.txt").read_bytes(), forced_type="fiche_registre")
finally:
    llm.call_tool = real_call
assert stopped.stop_reason == "quota_atteint"
assert stopped.audit_duration_ms > 0
assert stopped.checkpoint and stopped.checkpoint.get("audit_duration_ms") == stopped.audit_duration_ms
prior = stopped.audit_duration_ms
time.sleep(0.8)
t0 = time.monotonic()
resumed = pipeline.run_audit("fiche_01.txt", b"", checkpoint=stopped.checkpoint)
resume_wall_ms = int((time.monotonic() - t0) * 1000)
assert not resumed.stop_reason
assert resumed.audit_duration_ms >= prior
assert resumed.audit_duration_ms <= prior + resume_wall_ms + 250
assert resumed.audit_duration_ms < prior + 800 + resume_wall_ms
ok("reprise : durée cumulée sans le temps d'attente")

model = export.build_model(run)
label_fr = pipeline.format_audit_duration(run.audit_duration_ms, "fr")
pdf = export.export(run, "pdf", log=False, lang="fr")[0]
pdf_text = "\n".join((page.extract_text() or "") for page in PdfReader(io.BytesIO(pdf)).pages)
assert "Durée de l'audit" in pdf_text
assert label_fr in pdf_text
html = export.export(run, "html", log=False, lang="fr")[0].decode("utf-8")
assert "Durée de l" in html and label_fr in html
md = export.export(run, "md", log=False, lang="fr")[0].decode("utf-8")
assert "Durée de l'audit" in md and label_fr in md
from docx import Document
docx = Document(io.BytesIO(export.export(run, "docx", log=False, lang="fr")[0]))
docx_text = "\n".join(p.text for p in docx.paragraphs)
assert "Durée de l'audit" in docx_text and label_fr in docx_text
payload = json.loads(export.export(run, "json", log=False, lang="fr")[0].decode("utf-8"))
assert payload["synthese"]["audit_duration_ms"] == run.audit_duration_ms
assert payload["synthese"]["duree_audit_ms"] == run.audit_duration_ms
assert label_fr in payload["synthese"]["audit_duration_label"]
assert label_fr in payload["synthese"]["duree_audit"]
ok("durée présente dans PDF, HTML, Markdown, DOCX et JSON en français")

pdf_en = export.to_pdf(model, "en")
en_text = "\n".join((page.extract_text() or "") for page in PdfReader(io.BytesIO(pdf_en)).pages)
label_en = pipeline.format_audit_duration(run.audit_duration_ms, "en")
assert "Audit duration" in en_text and label_en in en_text
assert "Audit duration" in export.to_html(model, "en")
assert "Audit duration" in export.to_markdown(model, "en")
ok("durée présente dans les rapports anglais")

source = (ROOT / "core" / "i18n.py").read_text(encoding="utf-8")
tree = ast.parse(source)
for node in tree.body:
    if not isinstance(node, ast.Assign):
        continue
    name = getattr(node.targets[0], "id", "")
    if name not in {"UI", "STOP_MSG", "STEP_LABEL", "STATUS_LABEL", "LEVEL_LABEL", "DOCTYPE_LABEL"}:
        continue
    langs = {}
    for key_node, value_node in zip(node.value.keys, node.value.values):
        keys = [k.value for k in value_node.keys]
        assert len(keys) == len(set(keys)), (name, key_node.value)
        langs[key_node.value] = set(keys)
    assert langs["fr"] == langs["en"], (name, langs["fr"] ^ langs["en"])
ok("i18n : aucune clé dupliquée, parité FR/EN")

print("\nTOUS LES TESTS DE DURÉE D'AUDIT PASSENT")
