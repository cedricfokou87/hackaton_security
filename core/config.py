"""Configuration : chemins, fournisseurs de modèles, limites d'upload, options de session."""
import os
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Version des prompts (journalisée pour la traçabilité)
PROMPT_VERSION = "v3"

# Fournisseurs pris en charge. « demo » n'appelle aucune API.
PROVIDERS = {
    "demo": {
        "label": "Mode Démo (sans clé API)",
        "env_key": None,
        "default_model": "moteur-demo",
        "models": ["moteur-demo"],
    },
    "anthropic": {
        "label": "Anthropic",
        "env_key": "ANTHROPIC_API_KEY",
        "default_model": os.getenv("MODEL", "claude-sonnet-4-5"),
        "models": ["claude-sonnet-4-5", "claude-opus-4-5", "claude-haiku-4-5"],
    },
    "openai": {
        "label": "OpenAI",
        "env_key": "OPENAI_API_KEY",
        "default_model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        "models": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1"],
    },
    "gemini": {
        "label": "Google Gemini",
        "env_key": "GEMINI_API_KEY",
        "default_model": os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        "models": ["gemini-3.5-flash-lite", "gemini-3.8-flash"],
    },
    "groq": {
        "label": "Groq (compatible OpenAI)",
        "env_key": "GROQ_API_KEY",
        "default_model": os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
        "models": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
    },
}

# Rétrocompatibilité : MODEL reste le modèle Anthropic par défaut
MODEL = os.getenv("MODEL", PROVIDERS["anthropic"]["default_model"])

# Réessais sur erreurs transitoires d'API
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "3"))
LLM_RETRY_BASE_S = float(os.getenv("LLM_RETRY_BASE_S", "1.0"))
def _read_timeout():
    """None = pas de plafond de lecture, sauf si LLM_TIMEOUT_S est défini et strictement positif."""
    raw = os.getenv("LLM_TIMEOUT_S")
    if raw is None or not str(raw).strip():
        return None
    try:
        val = float(raw)
    except ValueError:
        return None
    return None if val <= 0 else val


LLM_TIMEOUT_S = _read_timeout()
# -1 = ne pas envoyer thinkingConfig (défaut : gemini-3.5-flash-lite refuse thinkingBudget 0)
# >= 0 = envoyer thinkingBudget uniquement si GEMINI_THINKING_BUDGET est défini explicitement
GEMINI_THINKING_BUDGET = int(os.getenv("GEMINI_THINKING_BUDGET", "-1"))

# Boucle d'auto-correction des citations (1 essai ciblé après un lot, pour rester rapide)
MAX_CORRECTION_RETRIES = int(os.getenv("MAX_CORRECTION_RETRIES", "1"))
EVAL_BATCH_SIZE = int(os.getenv("EVAL_BATCH_SIZE", "8"))
# Réessais Gemini avant bascule de modèle : 2 tentatives, pauses 1 s puis 2 s
GEMINI_MAX_RETRIES = int(os.getenv("GEMINI_MAX_RETRIES", "2"))

STATUSES = ["conforme", "ecart", "information_manquante", "indetermine", "non_applicable"]
STATUS_LABEL = {
    "conforme": "Conforme",
    "ecart": "Écart",
    "information_manquante": "Information manquante",
    "indetermine": "Indéterminé (à valider)",
    "non_applicable": "Non applicable",
    "rejete": "Écarté par l'humain",
}
LEVELS = ["critique", "haute", "moyenne", "faible"]
LEVEL_WEIGHT = {"critique": 4, "haute": 3, "moyenne": 2, "faible": 1}

# Limites d'upload
ALLOWED_EXT = {".pdf", ".docx", ".txt", ".md"}
MAX_UPLOAD_MB = 10
MAX_PDF_PAGES = 100
MAX_TEXT_CHARS = 200_000
MIN_TEXT_CHARS = 200
# Au-delà de ce seuil, le journal signale un document long ; le texte intégral reste analysé en mémoire.
LONG_DOC_CHARS = 40_000

# Options de session (surchargées par l'interface, jamais persistées sur disque)
_RUNTIME = {
    "provider": None,       # None = détection automatique
    "model": None,
    "demo": None,           # True / False / None (auto)
    "pii": True,            # pseudonymisation avant envoi au modèle
    "api_key": "",          # clé saisie dans l'interface, mémoire de session uniquement
}
_THREAD_RUNTIME = threading.local()


def _runtime_store() -> dict:
    local = getattr(_THREAD_RUNTIME, "runtime", None)
    return local if local is not None else _RUNTIME


def bind_thread_runtime(snapshot: dict | None = None) -> bool:
    """Isole le runtime de ce thread. Retourne True si ce thread vient d'être lié."""
    if getattr(_THREAD_RUNTIME, "runtime", None) is not None and snapshot is None:
        return False
    base = dict(snapshot) if snapshot is not None else dict(_runtime_store())
    _THREAD_RUNTIME.runtime = {k: base.get(k, _RUNTIME[k]) for k in _RUNTIME}
    return True


def unbind_thread_runtime():
    if hasattr(_THREAD_RUNTIME, "runtime"):
        del _THREAD_RUNTIME.runtime


def set_runtime(**kwargs):
    """Met à jour les options de session (fournisseur, modèle, démo, PII)."""
    store = _runtime_store()
    for k, v in kwargs.items():
        if k in _RUNTIME:
            store[k] = v


def get_runtime() -> dict:
    return dict(_runtime_store())


def env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "oui", "yes", "on"}


def api_key_for(provider: str) -> str:
    """Clé de session si elle vise ce fournisseur, sinon variable d'environnement. Jamais journalisée."""
    store = _runtime_store()
    runtime_key = (store.get("api_key") or "").strip()
    runtime_provider = store.get("provider")
    if runtime_key and (runtime_provider in (None, provider)):
        return runtime_key
    if provider == "gemini":
        return (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    env_key = (PROVIDERS.get(provider) or {}).get("env_key")
    return (os.getenv(env_key) or "").strip() if env_key else ""


def provider_has_key(provider: str) -> bool:
    meta = PROVIDERS.get(provider) or {}
    if not meta.get("env_key"):
        return True
    return bool(api_key_for(provider))


def detect_provider() -> str:
    """Choisit un fournisseur : option de session, puis variable LLM_PROVIDER, puis première clé disponible, sinon démo."""
    store = _runtime_store()
    if store.get("demo") is True or env_flag("DEMO_MODE"):
        return "demo"
    chosen = (store.get("provider") or os.getenv("LLM_PROVIDER") or "").strip().lower()
    if chosen in PROVIDERS:
        if chosen == "demo" or provider_has_key(chosen) or store.get("demo") is False:
            return chosen
        return "demo"
    if store.get("demo") is False:
        for name in ("anthropic", "openai", "gemini", "groq"):
            if provider_has_key(name):
                return name
        return "anthropic"
    for name in ("anthropic", "openai", "gemini", "groq"):
        if provider_has_key(name):
            return name
    return "demo"


def current_model(provider: str | None = None) -> str:
    provider = provider or detect_provider()
    store = _runtime_store()
    if store.get("model"):
        return store["model"]
    if provider == "anthropic" and os.getenv("MODEL"):
        return os.getenv("MODEL")
    return PROVIDERS.get(provider, {}).get("default_model") or MODEL


def pii_enabled() -> bool:
    if os.getenv("PII_MASKING") is not None:
        if os.getenv("PII_MASKING", "1").strip().lower() in {"0", "false", "non", "off"}:
            return False
    return bool(_runtime_store().get("pii", True))
