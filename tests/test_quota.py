"""Quota, repli Gemini et auto-correction groupée."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

from core import config, llm, pipeline

ok = lambda m: print("  OK ", m)


class FakeResp:
    def __init__(self, status, payload=None, text="", headers=None):
        self.status_code = status
        self._payload = payload or {}
        self.text = text
        self.headers = headers or {}

    def json(self):
        return self._payload


class FakeClient:
    handler = None

    def __init__(self, timeout=None):
        self.closed = False

    def post(self, url, params=None, json=None, headers=None):
        return FakeClient.handler(url, params=params, json=json, headers=headers)

    def close(self):
        self.closed = True


def _run_gemini(handler, model="gemini-3.8-flash"):
    import httpx
    original = httpx.Client
    FakeClient.handler = handler
    httpx.Client = FakeClient
    os.environ["GEMINI_API_KEY"] = "quota-key"
    config.set_runtime(provider="gemini", demo=False, model=model, api_key="", pii=False)
    old = config.GEMINI_MAX_RETRIES, config.LLM_RETRY_BASE_S
    config.GEMINI_MAX_RETRIES = 3
    config.LLM_RETRY_BASE_S = 0.01
    try:
        return pipeline.run_audit(
            "fiche_01.txt", (ROOT / "samples/fiche_01.txt").read_bytes(), forced_type="fiche_registre",
        )
    finally:
        httpx.Client = original
        config.GEMINI_MAX_RETRIES, config.LLM_RETRY_BASE_S = old
        config.set_runtime(provider="demo", demo=True, model=None, api_key="")
        os.environ.pop("GEMINI_API_KEY", None)


calls = {"n": 0}

def hard_quota(url, params=None, json=None, headers=None):
    calls["n"] += 1
    return FakeResp(
        429,
        text='{"error":{"status":"RESOURCE_EXHAUSTED","message":"You exceeded your current quota","details":[{"retryDelay":"42s"}]}}',
        headers={"retry-after": "42"},
    )

run = _run_gemini(hard_quota)
assert run.stop_reason == "quota_atteint", (run.stop_reason, run.security.get("error"))
assert run.quota_info and run.quota_info["retry_after_s"] == 42
assert run.quota_info["hard_quota"] is True
assert calls["n"] <= 2, calls["n"]  # un essai par modèle de la chaîne, sans boucle de réessais
assert any(e.get("title") == "Capacité d'usage / quota atteint" for e in run.journal.events)
ok("quota dur : arrêt immédiat, retryDelay conservé, pas de réessais inutiles")

# Anthropic credit balance via détection directe
detected = llm._detect_quota_error("anthropic", 400, "Your credit balance is too low")
assert detected and detected["hard_quota"]
quota = llm.quota_error_from_http("openai", "gpt-4o-mini", 429, "insufficient_quota", {"Retry-After": "7"})
assert quota and quota.hard_quota and quota.retry_after_s == 7
ok("détection insufficient_quota et credit balance")

# Chaîne Gemini : le premier modèle est en quota, le second répond.
from core import demo as demo_mod
urls = []

def first_quota_then_ok(url, params=None, json=None, headers=None):
    urls.append(url)
    if "gemini-3.8-flash" in url:
        return FakeResp(429, text='{"error":{"status":"RESOURCE_EXHAUSTED","message":"quota exceeded per day"}}')
    payload = json or {}
    tool = payload["tools"][0]["functionDeclarations"][0]["name"]
    user = payload["contents"][0]["parts"][0]["text"]
    system = payload["systemInstruction"]["parts"][0]["text"]
    out, _ = demo_mod.call_tool(system, user, {"name": tool})
    return FakeResp(200, {
        "candidates": [{"content": {"parts": [{"functionCall": {"name": tool, "args": out}}]}}],
        "usageMetadata": {"promptTokenCount": 2, "candidatesTokenCount": 2},
    }, headers={"x-ratelimit-remaining-requests": "9", "x-ratelimit-limit-requests": "10"})

run = _run_gemini(first_quota_then_ok, model="gemini-3.8-flash")
assert not run.stop_reason, (run.stop_reason, run.security.get("error"))
assert any("gemini-3.5-flash-lite" in u for u in urls)
assert run.rate_limit.get("x-ratelimit-remaining-requests") == "9"
ok("chaîne Gemini : quota sur le premier modèle, succès sur le suivant")

def both_quota(url, params=None, json=None, headers=None):
    return FakeResp(429, text='{"error":{"status":"RESOURCE_EXHAUSTED","message":"quota exceeded per day"}}')

run = _run_gemini(both_quota, model="gemini-3.8-flash")
assert run.stop_reason == "quota_atteint"
assert run.quota_info and run.quota_info["hard_quota"] is True
ok("chaîne Gemini : quota sur les deux modèles, arrêt quota_atteint")

# Auto-correction groupée : 4 critères en échec, un seul appel de lot.
real_call = llm.call_tool
corr_calls = {"n": 0}
text = (ROOT / "samples/fiche_01.txt").read_text(encoding="utf-8")

def grouped(system, user, tool, max_tokens=4000, journal=None, cancel_event=None, **kwargs):
    name = tool["name"]
    usage = {"input_tokens": 1, "output_tokens": 1}
    if name == "enregistrer_constats_lot" and "AUTO-CORRECTION" in user:
        corr_calls["n"] += 1
        constats = []
        quotes = {
            "C01": ("11", "doivent être collectées pour des finalités déterminées, explicites et légitimes"),
            "C02": ("9", "Le traitement des données à caractère personnel est subordonné au consentement préalable, libre, éclairé, spécifique et univoque"),
            "C03": ("9", "Le traitement des données à caractère personnel est subordonné au consentement préalable, libre, éclairé, spécifique et univoque"),
        }
        doc_quote = "Finalités : améliorer nos services et assurer la communication avec les familles."
        for cid in ("C01", "C02", "C03", "C05"):
            if cid == "C05":
                constats.append({
                    "criterion_id": cid, "statut": "ecart", "resume": "toujours faux",
                    "citations_document": ["citation encore inventée"],
                    "citations_loi": [{"article": "999", "quote": "passage inventé"}],
                })
            else:
                art, quote = quotes[cid]
                constats.append({
                    "criterion_id": cid, "statut": "ecart", "resume": "citation corrigée",
                    "citations_document": [doc_quote],
                    "citations_loi": [{"article": art, "quote": quote}],
                })
        return {"constats": constats}, usage
    if name == "enregistrer_constats_lot":
        constats = []
        for cid in __import__("re").findall(r"CRITÈRE (C\d+)", user):
            constats.append({
                "criterion_id": cid, "statut": "ecart", "resume": "citation initiale fausse",
                "citations_document": ["citation inventée absente du document source"],
                "citations_loi": [{"article": "999", "quote": "passage inventé hors index"}],
            })
        return {"constats": constats}, usage
    return demo_mod.call_tool(system, user, tool, max_tokens=max_tokens)

config.set_runtime(provider="demo", demo=True, pii=False)
llm.call_tool = grouped
try:
    grun = pipeline.AuditRun("fiche_01.txt")
    grun.extraction = {k: {"present": False, "value": "", "evidence": []} for k in pipeline.FIELDS}
    findings = pipeline.evaluate_in_batches(grun, text, "fiche_registre", "Fiche")
finally:
    llm.call_tool = real_call
assert corr_calls["n"] == 1, corr_calls
by_id = {f["criterion_id"]: f for f in findings}
for cid in ("C01", "C02", "C03"):
    assert by_id[cid].get("self_corrected"), (cid, by_id[cid].get("status"), by_id[cid].get("verification_issues"))
assert by_id["C05"]["status"] == "indetermine"
ok("auto-correction groupée : un seul appel, citations valides acceptées, échec en indéterminé")

from streamlit.testing.v1 import AppTest
quota_run = pipeline.AuditRun("quota.txt")
quota_run.stop_reason = "quota_atteint"
quota_run.provider = "gemini"
quota_run.model = "gemini-3.8-flash"
quota_run.quota_info = {"provider": "gemini", "model": "gemini-3.8-flash", "retry_after_s": 42, "hard_quota": True}
quota_run.security = {"signals": [], "risk": "aucun", "sanitize": {}, "llm_flags": [], "error": "quota"}
quota_run.upload = {"filename": "quota.txt", "size": 10, "kind": "texte", "sha256": "abc", "errors": [], "warnings": []}
quota_run.journal.add("erreur", "Quota atteint", status="refus", title="Capacité d'usage / quota atteint")
at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
at.session_state["run"] = quota_run
at.run()
assert not at.exception, at.exception
banner = " ".join(e.value or "" for e in at.error)
assert "Capacité d'usage atteinte" in banner
assert "gemini-3.8-flash" in banner
assert "42" in banner
assert "Mode Démo" in banner and "Groq" in banner
ok("interface : bandeau quota avec délai et consignes")

print("\nTOUS LES TESTS QUOTA PASSENT")
