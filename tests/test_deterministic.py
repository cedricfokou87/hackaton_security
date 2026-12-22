"""Évaluation déterministe, score reproductible et cache SHA-256."""
import os
import sys
from pathlib import Path

os.environ["AUDIT_CACHE"] = "1"

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import audit_cache, config, llm, pipeline

ok = lambda m: print("  OK ", m)


def _finding(cid, status, severity="haute", quotes=None, nature="legal"):
    return {
        "criterion_id": cid,
        "status": status,
        "severity": severity,
        "nature": nature,
        "doc_quotes": quotes if quotes is not None else (["passage vérifié du document"] if status == "conforme" else []),
        "human": {"decision": None, "final_status": None, "final_justification": None, "correction_decision": None, "correction_text": None},
        "justification": "",
        "correction": "",
    }


all_ok = [_finding(f"C{i:02d}", "conforme", "critique") for i in range(1, 5)]
score = pipeline.compute_score(all_ok)
assert score["score"] == 100.0, score
all_bad = [_finding(f"C{i:02d}", "ecart", "haute") for i in range(1, 5)]
assert pipeline.compute_score(all_bad)["score"] == 0.0
mixed = [
    _finding("C01", "conforme", "critique"),
    _finding("C02", "information_manquante", "critique"),
    _finding("C03", "ecart", "faible"),
    _finding("C04", "non_applicable", "haute"),
    _finding("C05", "indetermine", "haute"),
]
# poids 4 + 4 + 1 = 9 ; valeurs 1, 0.5, 0 ; num = 4 + 2 + 0 = 6 ; score = 66.7
partial = pipeline.compute_score(mixed)
assert partial["score"] == 66.7, partial
assert partial["counts"]["conforme"] == 1 and partial["counts"]["partiel"] == 1 and partial["counts"]["non_conforme"] == 1
assert partial["applicable"] == 3
# monotone : un conforme de plus ne baisse pas le score
better = mixed + [_finding("C06", "conforme", "faible")]
assert pipeline.compute_score(better)["score"] > partial["score"]
# conforme sans citation vérifiée : règle déterministe PARTIEL
unproven = [_finding("C01", "conforme", "haute", quotes=[])]
assert pipeline.compute_score(unproven)["score"] == 50.0
ok("score Python : 100, 0, partiel, N/A, monotonie et citation manquante")

assert config.LLM_TEMPERATURE == 0.0
assert config.LLM_SEED == 42
assert config.LLM_TOP_P == 1.0
assert config.LLM_TOP_K == 1

import httpx

class FakeResp:
    status_code = 200
    text = ""
    headers = {}
    def json(self):
        return {
            "candidates": [{"content": {"parts": [{"functionCall": {"name": "t", "args": {"ok": True}}}]}}],
            "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1},
        }

seen = {}
class FakeClient:
    def __init__(self, timeout=None):
        pass
    def post(self, url, headers=None, json=None):
        seen["json"] = json
        return FakeResp()
    def close(self):
        pass

original = httpx.Client
httpx.Client = FakeClient
config.set_runtime(provider="gemini", demo=False, api_key="k", session_keys={}, key_sources={})
try:
    llm._gemini_call("s", "u", {"name": "t", "input_schema": {"type": "object", "properties": {}}}, 20, "gemini-3.8-flash")
finally:
    httpx.Client = original
gen = seen["json"]["generationConfig"]
assert gen["temperature"] == 0.0 and gen["seed"] == 42 and gen["topP"] == 1.0 and gen["topK"] == 1
ok("Gemini : temperature 0, topP 1, topK 1, seed 42")

audit_cache.clear()
config.set_runtime(provider="demo", demo=True, pii=True, api_key="")
raw = (ROOT / "samples/fiche_01.txt").read_bytes()
first = pipeline.run_audit("fiche_01.txt", raw, forced_type="fiche_registre", language="fr")
second = pipeline.run_audit("fiche_01.txt", raw, forced_type="fiche_registre", language="fr")
assert not first.stop_reason and not second.stop_reason
assert first.score["score"] == second.score["score"]
assert [f["status"] for f in first.findings] == [f["status"] for f in second.findings]
assert [f["criterion_id"] for f in first.findings] == sorted(f["criterion_id"] for f in first.findings)
assert second.cache_hit is True
assert any(e.get("step") == "cache" for e in second.journal.to_list())
third = pipeline.run_audit("fiche_01.txt", raw, forced_type="fiche_registre", language="fr", force_reeval=True)
assert third.cache_hit is False
assert third.score["score"] == first.score["score"]
assert [f["status"] for f in third.findings] == [f["status"] for f in first.findings]
ok("deux évaluations du même document : même score, mêmes verdicts, cache SHA-256")

print("\nTOUS LES TESTS DÉTERMINISTES PASSENT")
