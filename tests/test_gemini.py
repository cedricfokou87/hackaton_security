"""Tests unitaires de l'appel Gemini : thinkingConfig, repli HTTP 400, délai."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx
from core import config, llm

ok = lambda m: print("  OK ", m)

TOOL = {
    "name": "enregistrer_constat",
    "description": "Enregistre le constat.",
    "input_schema": {"type": "object", "properties": {"status": {"type": "string"}}, "required": ["status"]},
}


class FakeResp:
    def __init__(self, status, payload=None, text=""):
        self.status_code = status
        self._payload = payload or {}
        self.text = text

    def json(self):
        return self._payload


SUCCESS = {
    "candidates": [{"content": {"parts": [{"functionCall": {"name": "enregistrer_constat", "args": {"status": "ecart"}}}]}}],
    "usageMetadata": {"promptTokenCount": 11, "candidatesTokenCount": 3},
}


def _run(fake_post):
    os.environ["GEMINI_API_KEY"] = "test-key"
    original = httpx.post
    httpx.post = fake_post
    try:
        return llm._gemini_call("systeme", "utilisateur", TOOL, 500, "gemini-3.8-flash")
    finally:
        httpx.post = original


# thinkingConfig présent, maxOutputTokens au moins 4096, délai de lecture configurable
seen = []

def post_ok(url, params=None, json=None, timeout=None):
    seen.append({"json": json, "timeout": timeout})
    return FakeResp(200, SUCCESS)

out, usage = _run(post_ok)
assert out["status"] == "ecart" and usage["input_tokens"] == 11
gen = seen[0]["json"]["generationConfig"]
assert gen["maxOutputTokens"] >= 4096
assert gen["thinkingConfig"]["thinkingBudget"] == config.GEMINI_THINKING_BUDGET
assert isinstance(seen[0]["timeout"], httpx.Timeout)
assert seen[0]["timeout"].read == config.LLM_TIMEOUT_S
ok("thinkingConfig, maxOutputTokens et délai de lecture transmis")

# HTTP 400 mentionnant thinkingConfig : un seul nouvel essai sans ce champ
calls = []

def post_400(url, params=None, json=None, timeout=None):
    calls.append({"generationConfig": dict(json["generationConfig"])})
    if "thinkingConfig" in json["generationConfig"]:
        return FakeResp(400, text="Invalid JSON payload: unknown field thinkingBudget")
    return FakeResp(200, SUCCESS)

out, _ = _run(post_400)
assert out["status"] == "ecart"
assert len(calls) == 2
assert "thinkingConfig" in calls[0]["generationConfig"]
assert "thinkingConfig" not in calls[1]["generationConfig"]
ok("repli automatique si le modèle refuse thinkingConfig")

# Un 400 sans lien avec thinkingConfig n'est pas retenté
calls.clear()

def post_other_400(url, params=None, json=None, timeout=None):
    calls.append({"generationConfig": dict(json["generationConfig"])})
    return FakeResp(400, text="API key not valid")

try:
    _run(post_other_400)
    raise SystemExit("un 400 ordinaire aurait dû échouer")
except llm.LLMError as e:
    assert "400" in str(e)
assert len(calls) == 1
ok("un HTTP 400 sans thinkingConfig n'est pas retenté")

print("\nTOUS LES TESTS GEMINI PASSENT")
