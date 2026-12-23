"""Fournisseurs xAI, OpenRouter et compatible OpenAI personnalisé."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

from core import config, llm

ok = lambda m: print("  OK ", m)

assert config.PROVIDERS["xai"]["env_key"] == "XAI_API_KEY"
assert config.PROVIDERS["xai"]["base_url"] == "https://api.x.ai/v1"
assert config.PROVIDERS["openrouter"]["base_url"] == "https://openrouter.ai/api/v1"
assert config.PROVIDERS["custom"]["models"] == []
ok("fournisseurs xAI, OpenRouter et personnalisé déclarés")

config.set_runtime(provider="custom", demo=False, api_key="", base_url="http://localhost:11434/v1", model="llama3.1")
assert config.base_url_for("custom") == "http://localhost:11434/v1"
assert config.provider_has_key("custom") is True
assert config.api_key_for("custom") == ""
config.set_runtime(base_url="https://api.deepseek.com/v1")
assert config.base_url_for("custom") == "https://api.deepseek.com/v1"
assert config.base_url_for("xai") == "https://api.x.ai/v1"
ok("URL personnalisée résolue, clé Ollama facultative")

k1 = llm._cache_key("custom", "local", "http://localhost:11434/v1")
k2 = llm._cache_key("custom", "local", "https://api.deepseek.com/v1")
assert k1 != k2
ok("cache client isolé quand l'URL de base change")

# Détection : une clé xAI suffit, le fournisseur personnalisé n'est pas choisi tout seul.
for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "XAI_API_KEY"):
    os.environ.pop(name, None)
os.environ["XAI_API_KEY"] = "xai-test-key"
config.set_runtime(provider=None, demo=False, api_key="", base_url="", model=None)
assert config.detect_provider() == "xai"
os.environ.pop("XAI_API_KEY", None)
os.environ["OPENROUTER_API_KEY"] = "or-test-key"
assert config.detect_provider() == "openrouter"
os.environ.pop("OPENROUTER_API_KEY", None)
config.set_runtime(provider="demo", demo=True)
ok("détection automatique : xAI puis OpenRouter")

TOOL = {
    "name": "enregistrer_constat",
    "description": "Enregistre le constat.",
    "input_schema": {"type": "object", "properties": {"status": {"type": "string"}}, "required": ["status"]},
}


class FakeUsage:
    prompt_tokens = 3
    completion_tokens = 2


class FakeFn:
    def __init__(self, arguments):
        self.arguments = arguments


class FakeCall:
    def __init__(self, arguments):
        self.function = FakeFn(arguments)


class FakeMessage:
    def __init__(self, tool_calls=None, content=None):
        self.tool_calls = tool_calls
        self.content = content


class FakeChoice:
    def __init__(self, message):
        self.message = message
        self.finish_reason = "stop"


class FakeResp:
    def __init__(self, message):
        self.choices = [FakeChoice(message)]
        self.usage = FakeUsage()


class FakeCompletions:
    def __init__(self, owner):
        self.owner = owner

    def create(self, **kwargs):
        self.owner.calls.append(kwargs)
        if self.owner.reject_tools and kwargs.get("tools"):
            err = RuntimeError("400 tool_choice is not supported")
            err.status_code = 400
            raise err
        if kwargs.get("tools"):
            return FakeResp(FakeMessage(tool_calls=[FakeCall('{"status":"ecart"}')]))
        return FakeResp(FakeMessage(content='{"status":"ecart"}'))


class FakeChat:
    def __init__(self, owner):
        self.completions = FakeCompletions(owner)


class FakeOpenAI:
    instances = []
    reject_tools = False

    def __init__(self, api_key=None, base_url=None, timeout=None, **kwargs):
        self.api_key = api_key
        self.base_url = base_url
        self.timeout = timeout
        self.calls = []
        self.reject_tools = FakeOpenAI.reject_tools
        self.chat = FakeChat(self)
        FakeOpenAI.instances.append(self)


import openai
original_openai = openai.OpenAI
openai.OpenAI = FakeOpenAI
llm.reset_clients()
try:
    config.set_runtime(provider="xai", demo=False, api_key="xai-secret", model="grok-3-mini", base_url="")
    out, _ = llm._openai_compatible_call("s", "u", TOOL, 100, "grok-3-mini", provider="xai")
    assert out["status"] == "ecart"
    assert FakeOpenAI.instances[-1].base_url == "https://api.x.ai/v1"
    assert FakeOpenAI.instances[-1].api_key == "xai-secret"

    config.set_runtime(provider="openrouter", demo=False, api_key="or-secret", model="openai/gpt-4o-mini")
    llm._openai_compatible_call("s", "u", TOOL, 100, "openai/gpt-4o-mini", provider="openrouter")
    assert FakeOpenAI.instances[-1].base_url == "https://openrouter.ai/api/v1"

    config.set_runtime(provider="custom", demo=False, api_key="", base_url="http://localhost:11434/v1", model="llama3.1")
    llm._openai_compatible_call("s", "u", TOOL, 100, "llama3.1", provider="custom")
    local_client = FakeOpenAI.instances[-1]
    assert local_client.base_url == "http://localhost:11434/v1"
    assert local_client.api_key == "local"

    config.set_runtime(base_url="https://api.deepseek.com/v1")
    llm._openai_compatible_call("s", "u", TOOL, 100, "deepseek-chat", provider="custom")
    assert FakeOpenAI.instances[-1].base_url == "https://api.deepseek.com/v1"
    assert FakeOpenAI.instances[-1] is not local_client

    FakeOpenAI.reject_tools = True
    llm.reset_clients()
    config.set_runtime(provider="groq", demo=False, api_key="groq-secret", model="llama-3.3-70b-versatile")
    out, _ = llm._openai_compatible_call("s", "u", TOOL, 100, "llama-3.3-70b-versatile", provider="groq")
    assert out["status"] == "ecart"
    assert any(c.get("response_format") == {"type": "json_object"} for c in FakeOpenAI.instances[-1].calls)
finally:
    openai.OpenAI = original_openai
    FakeOpenAI.reject_tools = False
    llm.reset_clients()
    config.set_runtime(provider="demo", demo=True, api_key="", base_url="", model=None)
ok("routage xAI / OpenRouter / Ollama, cache d'URL, repli JSON si tool_choice est refusé")

from streamlit.testing.v1 import AppTest

at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
at.run()
assert not at.exception, at.exception
demo = next(t for t in at.toggle if "Démo" in (t.label or ""))
demo.set_value(False).run()
provider_box = next(s for s in at.selectbox if s.label == "Fournisseur")
assert any("xAI" in opt for opt in provider_box.options)
assert any(opt.startswith("OpenRouter") for opt in provider_box.options)
assert any("personnalisé" in opt for opt in provider_box.options)
provider_box.set_value(next(opt for opt in provider_box.options if "xAI" in opt)).run()
key_input = next(t for t in at.text_input if t.label and t.label.startswith("Clé API"))
key_input.set_value("xai-ui-secret").run()
provider_box = next(s for s in at.selectbox if s.label == "Fournisseur")
provider_box.set_value(next(opt for opt in provider_box.options if opt.startswith("OpenRouter"))).run()
or_key = next(t for t in at.text_input if t.label and "OpenRouter" in (t.label or ""))
assert "xai-ui-secret" not in (or_key.value or "")
provider_box = next(s for s in at.selectbox if s.label == "Fournisseur")
provider_box.set_value(next(opt for opt in provider_box.options if "personnalisé" in opt)).run()
assert any((t.label or "").startswith("URL de base") for t in at.text_input)
assert any((t.label or "") == "Nom du modèle" for t in at.text_input)
custom_key = next(t for t in at.text_input if "optionnelle" in (t.label or ""))
assert "xai-ui-secret" not in (custom_key.value or "")
assert not at.exception, at.exception
ok("interface : xAI, OpenRouter et personnalisé isolent leurs clés")

print("\nTOUS LES TESTS FOURNISSEURS PASSENT")
