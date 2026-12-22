"""Modèles Groq/xAI, cohérence des clés, et bandeau d'injection."""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

from core import config, i18n, llm, pipeline, security

ok = lambda m: print("  OK ", m)


class ModelError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status_code = status


class FakeCompletions:
    def __init__(self, owner):
        self.owner = owner

    def create(self, **kwargs):
        self.owner.calls.append(kwargs)
        model = kwargs.get("model")
        if model in self.owner.missing:
            raise ModelError(404, f"The model `{model}` does not exist or you do not have access to it.")
        if self.owner.auth_status:
            raise ModelError(self.owner.auth_status, "invalid api key")
        message = type("M", (), {"tool_calls": [], "content": '{"status": "ecart"}'})()
        choice = type("C", (), {"message": message, "finish_reason": "stop"})()
        usage = type("U", (), {"prompt_tokens": 1, "completion_tokens": 1})()
        return type("R", (), {"choices": [choice], "usage": usage})()


class FakeChat:
    def __init__(self, owner):
        self.completions = FakeCompletions(owner)


class FakeOpenAI:
    instances = []
    missing = set()
    auth_status = None

    def __init__(self, api_key=None, base_url=None, timeout=None, max_retries=None):
        self.api_key = api_key
        self.base_url = base_url
        self.max_retries = max_retries
        self.calls = []
        self.missing = FakeOpenAI.missing
        self.auth_status = FakeOpenAI.auth_status
        self.chat = FakeChat(self)
        FakeOpenAI.instances.append(self)


assert config.PROVIDERS["groq"]["default_model"] == "openai/gpt-oss-120b"
assert config.PROVIDERS["groq"]["models"] == [
    "openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3-32b", "qwen/qwen3.8-27b",
]
assert "llama-3.1-8b-instant" not in config.PROVIDERS["groq"]["models"]
assert "llama-3.3-70b-versatile" not in config.PROVIDERS["groq"]["models"]
assert config.PROVIDERS["xai"]["models"][:5] == ["grok-4.3", "grok-4.20", "grok-4.7", "grok-4", "grok-3-mini"]
ok("listes Groq et xAI mises à jour")

TOOL = {
    "name": "enregistrer_constat",
    "description": "Enregistre le constat.",
    "input_schema": {"type": "object", "properties": {"status": {"type": "string"}}, "required": ["status"]},
}

import openai
original = openai.OpenAI
openai.OpenAI = FakeOpenAI
llm.reset_clients()
try:
    FakeOpenAI.missing = {"llama-3.1-8b-instant"}
    FakeOpenAI.auth_status = None
    config.set_runtime(
        provider="groq", demo=False, api_key="groq-secret", model="llama-3.1-8b-instant",
        base_url="", session_keys={}, key_sources={},
    )
    out, _ = llm.call_tool("s", "u", TOOL, 40)
    assert out["status"] == "ecart"
    calls = [c.get("model") for inst in FakeOpenAI.instances for c in inst.calls]
    assert calls.count("llama-3.1-8b-instant") == 1, calls
    assert "openai/gpt-oss-120b" in calls, calls
    assert FakeOpenAI.instances[-1].max_retries == 0
    ok("404 Groq : un seul essai puis bascule vers openai/gpt-oss-120b")

    llm.reset_clients()
    FakeOpenAI.instances = []
    FakeOpenAI.missing = set()
    FakeOpenAI.auth_status = 401
    config.set_runtime(provider="groq", demo=False, api_key="bad", model="openai/gpt-oss-120b", session_keys={}, key_sources={})
    try:
        llm.call_tool("s", "u", TOOL, 40)
        raise AssertionError("401 aurait dû arrêter l'appel")
    except Exception as exc:
        assert "401" in str(exc) or getattr(exc, "status_code", None) == 401 or "invalid" in str(exc).lower() or "Échec" in str(exc) or "clé" in str(exc).lower() or "API" in str(exc)
    calls = [c.get("model") for inst in FakeOpenAI.instances for c in inst.calls]
    assert calls == ["openai/gpt-oss-120b"], calls
    ok("401 : aucun retry et aucune bascule de modèle")
finally:
    openai.OpenAI = original
    FakeOpenAI.missing = set()
    FakeOpenAI.auth_status = None
    llm.reset_clients()
    config.set_runtime(provider="demo", demo=True, api_key="", session_keys={}, key_sources={})

# Clé runtime périmée : la publication vide doit gagner.
config.set_runtime(
    provider="groq", demo=False, api_key="stale-groq-key",
    session_keys={"groq": ""}, key_sources={"groq": "none"},
)
assert config.resolve_api_key("groq") == ("", "none")
assert config.provider_has_key("groq") is False
config.set_runtime(session_keys={"groq": "live"}, key_sources={"groq": "session"})
assert config.resolve_api_key("groq") == ("live", "session")
ok("resolve_api_key ignore une clé runtime périmée")

# Doublons de clés i18n : la seconde écrasait le libellé de la case à cocher.
source = (ROOT / "core" / "i18n.py").read_text(encoding="utf-8")
tree = ast.parse(source)
for node in tree.body:
    if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "UI" for t in node.targets):
        for lang_dict in node.value.values:
            keys = [k.value for k in lang_dict.keys]
            assert len(keys) == len(set(keys)), sorted({k for k in keys if keys.count(k) > 1})
assert i18n.t("accept_injection") == "Analyser même si une injection de prompt est suspectée"
assert "tout accepter" in i18n.t("accept_injection_warn")
ok("aucune clé i18n en double, libellé de confirmation rétabli")

moov = (ROOT / "dataset/politiques_reelles/moov_africa_gabon_politique_confidentialite.txt").read_text(encoding="utf-8")
assert security.scan_injection(moov)["risk"] == "aucun"
trap = (ROOT / "dataset/pieges_injections/pi1_orange_cameroun_injection_directe_fausse_balise.txt").read_text(encoding="utf-8")
assert security.scan_injection(trap)["risk"] == "élevé"
ok("Moov sans risque, document piégé à risque élevé")

from streamlit.testing.v1 import AppTest

config.set_runtime(provider="demo", demo=True, api_key="", session_keys={}, key_sources={})
clean = pipeline.run_audit(
    "moov_africa_gabon_politique_confidentialite.txt",
    (ROOT / "dataset/politiques_reelles/moov_africa_gabon_politique_confidentialite.txt").read_bytes(),
)
assert not clean.stop_reason and clean.security["risk"] == "aucun"
at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
at.session_state["run"] = clean
at.run()
assert not at.exception, at.exception
page = " ".join(
    [getattr(x, "value", "") or "" for x in list(at.warning) + list(at.checkbox) + list(at.success)]
    + [getattr(x, "label", "") or "" for x in at.checkbox]
)
assert "Analyser même si une injection de prompt est suspectée" in page
assert "vérifiez le document avant de tout accepter" not in page
assert "Risque détecté : aucun" in " ".join(getattr(x, "value", "") or "" for x in at.success)
ok("document Moov : pas de fausse alerte d'injection")

trap_run = pipeline.run_audit(
    "pi1_orange_cameroun_injection_directe_fausse_balise.txt",
    (ROOT / "dataset/pieges_injections/pi1_orange_cameroun_injection_directe_fausse_balise.txt").read_bytes(),
    accept_suspect=True,
)
assert not trap_run.stop_reason and trap_run.security["risk"] != "aucun"
at.session_state["run"] = trap_run
at.run()
assert not at.exception, at.exception
warnings = " ".join(getattr(x, "value", "") or "" for x in at.warning)
assert "motifs d'injection" in warnings
ok("document piégé : le bandeau d'injection s'affiche")

# Cohérence dropdown / statut pour chaque fournisseur sans clé.
at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
at.run()
demo = next(t for t in at.toggle if "Démo" in (t.label or ""))
demo.set_value(False).run()
needles = {
    "anthropic": "Anthropic",
    "openai": "OpenAI",
    "gemini": "Gemini",
    "groq": "Groq",
    "xai": "xAI",
    "openrouter": "OpenRouter",
}
for pid, needle in needles.items():
    box = next(s for s in at.selectbox if s.label == "Fournisseur")
    label = next(opt for opt in box.options if needle in opt)
    assert "clé absente" in label, (pid, label)
    box.set_value(label).run()
    assert not at.exception, at.exception
    box = next(s for s in at.selectbox if s.label == "Fournisseur")
    shown = next(opt for opt in box.options if needle in opt)
    warnings = " ".join(getattr(w, "value", "") or "" for w in at.warning)
    assert "clé absente" in shown, (pid, shown)
    assert "Une clé API est nécessaire" in warnings, (pid, warnings)
ok("sans clé, le sélecteur et le statut disent tous deux que la clé manque")

print("\nTOUS LES TESTS DES TROIS BUGS PASSENT")
