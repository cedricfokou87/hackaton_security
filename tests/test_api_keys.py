"""Détection immédiate des clés API dans la barre latérale."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

from core import config, llm

ok = lambda m: print("  OK ", m)

PROVIDERS = ("gemini", "anthropic", "openai", "groq", "xai", "openrouter")

from streamlit.testing.v1 import AppTest


def _options(at):
    box = next(s for s in at.selectbox if s.label in {"Fournisseur", "Provider"})
    return box, list(box.options)


def _label_for(options, needle):
    return next(opt for opt in options if needle in opt)


at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
at.run()
assert not at.exception, at.exception
demo = next(t for t in at.toggle if "Démo" in (t.label or "") or "Demo" in (t.label or ""))
demo.set_value(False).run()
box, options = _options(at)
xai_label = _label_for(options, "xAI")
assert "clé absente" in xai_label, xai_label
box.set_value(xai_label).run()
assert any("clé" in (w.value or "").lower() or "nécessaire" in (w.value or "").lower() for w in at.warning)
ok("xAI sans clé : le libellé indique que la clé est absente")

key_input = next(t for t in at.text_input if t.label and t.label.startswith("Clé API") and "xAI" in t.label)
key_input.set_value("xai-sidebar-secret").run()
assert not at.exception, at.exception
box, options = _options(at)
xai_label = _label_for(options, "xAI")
assert "clé absente" not in xai_label and "no key" not in xai_label, xai_label
assert any("Clé active (session)" in (s.value or "") for s in at.success)
assert config.api_key_for("xai") == "xai-sidebar-secret"
assert config.get_runtime().get("api_key") == "xai-sidebar-secret"
assert config.get_runtime().get("provider") == "xai"
ok("saisie xAI : libellé propre, statut session, clé transmise au runtime")

# La clé xAI doit arriver jusqu'au client compatible OpenAI.
seen = {}

class FakeOpenAI:
    def __init__(self, api_key=None, base_url=None, timeout=None, **kwargs):
        seen["api_key"] = api_key
        seen["base_url"] = base_url
        self.chat = self

    class _Msg:
        def __init__(self):
            self.tool_calls = []
            self.content = '{"ok": true}'

    class _Choice:
        def __init__(self):
            self.message = FakeOpenAI._Msg()

    class _Usage:
        prompt_tokens = 1
        completion_tokens = 1

    class _Resp:
        def __init__(self):
            self.choices = [FakeOpenAI._Choice()]
            self.usage = FakeOpenAI._Usage()

    @property
    def completions(self):
        return self

    def create(self, **kwargs):
        return FakeOpenAI._Resp()

import openai
real = openai.OpenAI
openai.OpenAI = FakeOpenAI
llm._clients.clear()
try:
    llm._openai_compatible_call("s", "u", {"name": "t", "input_schema": {"type": "object", "properties": {}}}, 20, "grok-3-mini", provider="xai")
finally:
    openai.OpenAI = real
    llm._clients.clear()
assert seen.get("api_key") == "xai-sidebar-secret"
assert seen.get("base_url") == "https://api.x.ai/v1"
ok("clé Grok de session transmise au client xAI")

# Changement de fournisseur puis retour : la clé xAI reste.
box, options = _options(at)
box.set_value(_label_for(options, "OpenAI")).run()
openai_key = next(t for t in at.text_input if t.label and "OpenAI" in t.label and t.label.startswith("Clé API"))
assert "xai-sidebar-secret" not in (openai_key.value or "")
box, options = _options(at)
assert "clé absente" not in _label_for(options, "xAI")
box.set_value(_label_for(options, "xAI")).run()
key_input = next(t for t in at.text_input if t.label and "xAI" in t.label and t.label.startswith("Clé API"))
assert key_input.value == "xai-sidebar-secret"
ok("changement de fournisseur : la clé xAI est conservée")

# Changement de langue : une session anglaise conserve la clé et le libellé propre.
en = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
en.session_state["ui_lang"] = "en"
en.session_state["demo_mode_toggle"] = False
en.session_state["provider_select"] = "xai"
en.session_state["api_keys"] = {pid: "" for pid in ("anthropic", "openai", "gemini", "groq", "xai", "openrouter", "custom")}
en.session_state["api_keys"]["xai"] = "xai-sidebar-secret"
en.session_state["api_key_input_xai"] = "xai-sidebar-secret"
en.run()
assert not en.exception, en.exception
box, options = _options(en)
xai_en = _label_for(options, "xAI")
assert "no key" not in xai_en and "clé absente" not in xai_en, xai_en
assert any("Key active (session)" in (s.value or "") for s in en.success)
key_input = next(t for t in en.text_input if t.label and "xAI" in t.label and "API key" in t.label)
assert key_input.value == "xai-sidebar-secret"
ok("changement de langue : clé conservée et libellé anglais à jour")

box, options = _options(at)
box.set_value(_label_for(options, "xAI")).run()
clear = next(b for b in at.button if (b.label or "") == "Effacer la clé")
clear.click().run()
assert not at.exception, at.exception
assert "StreamlitWidgetAlreadyInstantiatedError" not in str(at.exception or "")
key_input = next(t for t in at.text_input if t.label and "xAI" in t.label and t.label.startswith("Clé API"))
assert (key_input.value or "") == ""
box, options = _options(at)
assert "clé absente" in _label_for(options, "xAI")
assert config.api_key_for("xai") == ""
assert not any("Clé active (session)" in (s.value or "") for s in at.success)
ok("effacement : le clic vide le champ et le libellé revient à clé absente")

# Même clic sur Anthropic, le fournisseur du message d'erreur remonté.
box, options = _options(at)
box.set_value(_label_for(options, "Anthropic")).run()
anthropic_key = next(t for t in at.text_input if t.label and t.label.startswith("Clé API") and "Anthropic" in t.label)
anthropic_key.set_value("anthropic-session-key").run()
assert not at.exception, at.exception
box, options = _options(at)
box.set_value(_label_for(options, "Anthropic")).run()
clear = next(b for b in at.button if (b.label or "") == "Effacer la clé")
clear.click().run()
assert not at.exception, at.exception
anthropic_key = next(t for t in at.text_input if t.label and t.label.startswith("Clé API") and "Anthropic" in t.label)
assert (anthropic_key.value or "") == ""
box, options = _options(at)
assert "clé absente" in _label_for(options, "Anthropic")
ok("effacement Anthropic : aucune erreur de widget déjà instancié")

# Même détection pour chaque fournisseur.
needles = {
    "gemini": "Gemini",
    "anthropic": "Anthropic",
    "openai": "OpenAI",
    "groq": "Groq",
    "xai": "xAI",
    "openrouter": "OpenRouter",
}
for pid in PROVIDERS:
    box, options = _options(at)
    label = _label_for(options, needles[pid])
    assert "clé absente" in label, (pid, label)
    box.set_value(label).run()
    field = next(t for t in at.text_input if t.label and t.label.startswith("Clé API") and needles[pid] in t.label)
    secret = f"{pid}-session-key"
    field.set_value(secret).run()
    box, options = _options(at)
    label = _label_for(options, needles[pid])
    assert "clé absente" not in label, (pid, label)
    assert config.api_key_for(pid) == secret
ok("chaque fournisseur détecte immédiatement la clé saisie")

os.environ["XAI_API_KEY"] = "xai-env-secret"
config.set_runtime(provider=None, demo=False, api_key="", base_url="", model=None)
env_app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
env_app.session_state["demo_mode_toggle"] = False
env_app.session_state["provider_select"] = "xai"
env_app.run()
assert not env_app.exception, env_app.exception
box, options = _options(env_app)
assert "clé absente" not in _label_for(options, "xAI")
assert any("variable d'environnement" in (s.value or "") for s in env_app.success)
assert config.api_key_for("xai") == "xai-env-secret"
os.environ.pop("XAI_API_KEY", None)
ok("clé d'environnement xAI : libellé propre et statut environnement")

print("\nTOUS LES TESTS DE CLÉS API PASSENT")
