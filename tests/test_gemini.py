"""Tests unitaires Gemini : thinkingConfig, repli 400/503, délai, annulation, clé de session."""
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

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
SUCCESS_JSON = {
    "candidates": [{"content": {"parts": [{"text": "{\"status\": \"ecart\"}"}]}}],
    "usageMetadata": {"promptTokenCount": 11, "candidatesTokenCount": 3},
}
GENERIC_400 = '{"error":{"code":400,"message":"Request contains an invalid argument.","status":"INVALID_ARGUMENT"}}'


class FakeClient:
    handler = None
    last_timeout = None
    closed = False

    def __init__(self, timeout=None):
        FakeClient.last_timeout = timeout
        FakeClient.closed = False

    def post(self, url, params=None, json=None, headers=None):
        return FakeClient.handler(url, params=params, json=json, timeout=FakeClient.last_timeout, headers=headers)

    def close(self):
        FakeClient.closed = True


def _run(handler, model="gemini-3.8-flash", cancel_event=None):
    os.environ["GEMINI_API_KEY"] = "test-key-env"
    config.set_runtime(api_key="", provider="gemini", demo=False)
    original = httpx.Client
    FakeClient.handler = handler
    httpx.Client = FakeClient
    try:
        return llm._gemini_call("systeme", "utilisateur", TOOL, 500, model, cancel_event=cancel_event)
    finally:
        httpx.Client = original


# Plafond de lecture fini par défaut
assert config.LLM_TIMEOUT_S == 60
assert config.read_timeout_for("classer_document") == 45
assert config.read_timeout_for("enregistrer_constats_lot") == 90
assert config.read_timeout_for(None) == 60
seen = []

def post_ok(url, params=None, json=None, timeout=None, headers=None):
    seen.append({"json": json, "timeout": timeout, "params": params, "headers": headers or {}})
    return FakeResp(200, SUCCESS)

out, usage = _run(post_ok)
assert out["status"] == "ecart" and usage["input_tokens"] == 11
gen = seen[0]["json"]["generationConfig"]
assert gen["maxOutputTokens"] >= 4096
if "GEMINI_THINKING_BUDGET" not in os.environ:
    assert config.GEMINI_THINKING_BUDGET == -1
if config.GEMINI_THINKING_BUDGET < 0:
    assert "thinkingConfig" not in gen
assert isinstance(seen[0]["timeout"], httpx.Timeout)
assert seen[0]["timeout"].read == 60
ok("appel Gemini par défaut sans thinkingConfig et timeout de lecture fini")

# HTTP 400 thinkingConfig : un seul nouvel essai
old_budget = config.GEMINI_THINKING_BUDGET
config.GEMINI_THINKING_BUDGET = 0
calls = []

def post_400(url, params=None, json=None, timeout=None, headers=None):
    calls.append({"generationConfig": dict(json["generationConfig"])})
    if "thinkingConfig" in json["generationConfig"]:
        return FakeResp(400, text="Invalid JSON payload: unknown field thinkingBudget")
    return FakeResp(200, SUCCESS)

out, _ = _run(post_400)
assert out["status"] == "ecart" and len(calls) == 2
assert "thinkingConfig" in calls[0]["generationConfig"]
assert "thinkingConfig" not in calls[1]["generationConfig"]
ok("repli automatique si le modèle refuse thinkingConfig")

# 400 générique de flash-lite : réessai sans thinkingConfig
calls.clear()

def post_generic_400(url, params=None, json=None, timeout=None, headers=None):
    calls.append({
        "generationConfig": dict(json["generationConfig"]),
        "tools": json.get("tools"),
        "user": json["contents"][0]["parts"][0]["text"],
    })
    if "thinkingConfig" in json["generationConfig"]:
        return FakeResp(400, text=GENERIC_400)
    return FakeResp(200, SUCCESS)

out, _ = _run(post_generic_400, model="gemini-3.5-flash-lite")
assert out["status"] == "ecart" and len(calls) == 2
assert calls[0]["generationConfig"]["thinkingConfig"]["thinkingBudget"] == 0
assert "thinkingConfig" not in calls[1]["generationConfig"]
assert calls[1]["tools"]
ok("400 générique avec GEMINI_THINKING_BUDGET=0 : réessai sans thinkingConfig")
config.GEMINI_THINKING_BUDGET = old_budget

# 400 sur tools/toolConfig : repli JSON
calls = []

def post_tools_400(url, params=None, json=None, timeout=None, headers=None):
    calls.append({
        "tools": json.get("tools"),
        "toolConfig": json.get("toolConfig"),
        "generationConfig": dict(json["generationConfig"]),
        "user": json["contents"][0]["parts"][0]["text"],
    })
    if json.get("tools") or json.get("toolConfig"):
        return FakeResp(400, text=GENERIC_400)
    return FakeResp(200, SUCCESS_JSON)

out, _ = _run(post_tools_400, model="gemini-3.5-flash-lite")
assert out["status"] == "ecart" and len(calls) == 2
assert calls[0]["tools"] and calls[0]["toolConfig"]
assert calls[1]["tools"] is None and calls[1]["toolConfig"] is None
assert calls[1]["generationConfig"]["responseMimeType"] == "application/json"
assert "strictement conforme" in calls[1]["user"]
assert '"status"' in calls[1]["user"]
ok("400 sur tools/toolConfig : repli responseMimeType application/json")

# Clé de session utilisée sans variable d'environnement
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("GOOGLE_API_KEY", None)
config.set_runtime(provider="gemini", demo=False, api_key="cle-session-ui")
assert config.api_key_for("gemini") == "cle-session-ui"
assert config.provider_has_key("gemini")
seen.clear()
original = httpx.Client
FakeClient.handler = post_ok
httpx.Client = FakeClient
try:
    llm._gemini_call("systeme", "utilisateur", TOOL, 500, "gemini-2.5-flash")
finally:
    httpx.Client = original
assert (seen[0].get("headers") or {}).get("x-goog-api-key") == "cle-session-ui"
assert not (seen[0].get("params") or {}).get("key")
config.set_runtime(api_key="")
ok("clé API de session utilisée sans variable d'environnement")

# Annulation : fermeture du client pendant un appel lent
started = threading.Event()

def post_slow(url, params=None, json=None, timeout=None, headers=None):
    started.set()
    time.sleep(2.0)
    if FakeClient.closed:
        raise RuntimeError("client closed")
    return FakeResp(200, SUCCESS)

os.environ["GEMINI_API_KEY"] = "test-key-env"
cancel = threading.Event()
original = httpx.Client
FakeClient.handler = post_slow
httpx.Client = FakeClient
err = {}

def _worker():
    try:
        llm._gemini_call("systeme", "utilisateur", TOOL, 500, "gemini-2.5-flash", cancel_event=cancel)
    except Exception as e:
        err["e"] = e

th = threading.Thread(target=_worker)
th.start()
assert started.wait(2)
cancel.set()
llm.request_cancel()
th.join(3)
httpx.Client = original
assert not th.is_alive()
assert isinstance(err.get("e"), llm.AuditCancelled)
ok("cancel_event interrompt l'appel HTTP en cours")

# Bascule 503 vers le modèle suivant
llm.begin_audit()
config.set_runtime(provider="gemini", model="gemini-3.8-flash", demo=False, api_key="")
os.environ["GEMINI_API_KEY"] = "test-key-env"
urls = []

def post_503_then_ok(url, params=None, json=None, timeout=None, headers=None):
    urls.append(url)
    if "gemini-3.8-flash" in url:
        return FakeResp(503, text="UNAVAILABLE high demand")
    return FakeResp(200, SUCCESS)

from core.journal import Journal
journal = Journal()
original = httpx.Client
FakeClient.handler = post_503_then_ok
httpx.Client = FakeClient
# retries would sleep; reduce for the test
old_retries, old_base = config.LLM_MAX_RETRIES, config.LLM_RETRY_BASE_S
config.LLM_MAX_RETRIES = 1
config.LLM_RETRY_BASE_S = 0.01
try:
    out, _ = llm.call_tool("systeme", "utilisateur", TOOL, journal=journal)
finally:
    httpx.Client = original
    config.LLM_MAX_RETRIES = old_retries
    config.LLM_RETRY_BASE_S = old_base
assert out["status"] == "ecart"
assert any("gemini-3.8-flash" in u for u in urls)
assert any("gemini-3.5-flash-lite" in u for u in urls)
assert any("bascule automatique" in e["detail"] for e in journal.events)
assert llm.remembered_gemini_model() == "gemini-3.5-flash-lite"
ok("HTTP 503 : bascule automatique vers le modèle Gemini suivant")

# Le modèle de repli est mémorisé pour l'appel suivant
urls.clear()
FakeClient.handler = post_503_then_ok
httpx.Client = FakeClient
try:
    llm.call_tool("systeme", "utilisateur", TOOL, journal=Journal())
finally:
    httpx.Client = original
assert urls and all("gemini-3.5-flash-lite" in u for u in urls)
assert not any("gemini-3.8-flash" in u for u in urls)
ok("le modèle de repli est réutilisé pour le reste de l'audit")

# HTTP 404 (modèle retiré) bascule aussi
llm.begin_audit()
config.set_runtime(provider="gemini", model="gemini-3.5-flash-lite", demo=False)
urls.clear()

def post_404_then_ok(url, params=None, json=None, timeout=None, headers=None):
    urls.append(url)
    if "gemini-3.5-flash-lite" in url:
        return FakeResp(404, text="models/gemini-3.5-flash-lite is not found. Please update your code")
    return FakeResp(200, SUCCESS)

FakeClient.handler = post_404_then_ok
httpx.Client = FakeClient
try:
    out, _ = llm.call_tool("systeme", "utilisateur", TOOL, journal=Journal())
finally:
    httpx.Client = original
assert out["status"] == "ecart"
assert any("gemini-3.8-flash" in u for u in urls)
ok("HTTP 404 : bascule vers l'autre modèle Gemini actif")

# Classification : thinkingBudget 0, puis repli sans thinkingConfig si 400
llm.begin_audit()
calls = []

def post_classify(url, params=None, json=None, timeout=None, headers=None):
    calls.append(dict(json["generationConfig"]))
    if "thinkingConfig" in json["generationConfig"]:
        return FakeResp(400, text=GENERIC_400)
    payload = {
        "candidates": [{"content": {"parts": [{"functionCall": {"name": "classer_document", "args": {"type": "politique"}}}]}}],
        "usageMetadata": {"promptTokenCount": 4, "candidatesTokenCount": 2},
    }
    return FakeResp(200, payload)

classify_tool = {"name": "classer_document", "description": "Classe", "input_schema": {"type": "object", "properties": {"type": {"type": "string"}}}}
original = httpx.Client
FakeClient.handler = post_classify
httpx.Client = FakeClient
llm.set_read_timeout("classer_document")
try:
    out, _ = llm._gemini_call("systeme", "utilisateur", classify_tool, 200, "gemini-3.8-flash")
finally:
    httpx.Client = original
assert out["type"] == "politique"
assert calls[0]["thinkingConfig"]["thinkingBudget"] == 0
assert "thinkingConfig" not in calls[1]
assert FakeClient.last_timeout.read == 45
ok("classer_document envoie thinkingBudget 0 et un timeout court")

# Le journal de réessai contient la vraie cause
llm.begin_audit()
config.set_runtime(provider="gemini", model="gemini-3.8-flash", demo=False, api_key="")
journal = Journal()
urls = []

def post_timeout_then_ok(url, params=None, json=None, timeout=None, headers=None):
    urls.append(url)
    if "gemini-3.8-flash" in url:
        raise httpx.ReadTimeout("timed out")
    return FakeResp(200, SUCCESS)

old_retries, old_base = config.GEMINI_MAX_RETRIES, config.LLM_RETRY_BASE_S
config.GEMINI_MAX_RETRIES = 1
config.LLM_RETRY_BASE_S = 0.01
FakeClient.handler = post_timeout_then_ok
httpx.Client = FakeClient
try:
    out, _ = llm.call_tool("systeme", "utilisateur", TOOL, journal=journal)
finally:
    httpx.Client = original
    config.GEMINI_MAX_RETRIES = old_retries
    config.LLM_RETRY_BASE_S = old_base
assert out["status"] == "ecart"
retry_txt = " ".join(e["detail"] for e in journal.events)
assert "Timeout après" in retry_txt
assert "LLMError)" not in retry_txt
assert any("gemini-3.5-flash-lite" in u for u in urls)
assert any("bascule automatique" in e["detail"] for e in journal.events)
ok("timeout : cause visible dans le journal et bascule vers flash-lite")

# 429 : bascule aussi
llm.begin_audit()
config.set_runtime(provider="gemini", model="gemini-3.8-flash", demo=False, api_key="")
urls.clear()

def post_429_then_ok(url, params=None, json=None, timeout=None, headers=None):
    urls.append(url)
    if "gemini-3.8-flash" in url:
        return FakeResp(429, text='{"error":{"code":429,"message":"quota","status":"RESOURCE_EXHAUSTED"}}')
    return FakeResp(200, SUCCESS)

FakeClient.handler = post_429_then_ok
httpx.Client = FakeClient
journal = Journal()
try:
    out, _ = llm.call_tool("systeme", "utilisateur", TOOL, journal=journal)
finally:
    httpx.Client = original
assert out["status"] == "ecart"
assert any("gemini-3.5-flash-lite" in u for u in urls)
assert any("bascule automatique" in e["detail"] for e in journal.events)
ok("HTTP 429 : bascule automatique vers gemini-3.5-flash-lite")

print("\nTOUS LES TESTS GEMINI PASSENT")
