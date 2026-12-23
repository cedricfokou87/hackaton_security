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
        "default_model": os.getenv("MODEL", "claude-sonnet-5-6"),
        "models": ["claude-sonnet-5-6", "claude-haiku-5-5", "claude-opus-5-6", "claude-sonnet-4-6"],
    },
    "openai": {
        "label": "OpenAI",
        "env_key": "OPENAI_API_KEY",
        "default_model": os.getenv("OPENAI_MODEL", "gpt-5-mini"),
        "models": ["gpt-5-mini", "gpt-5-nano", "gpt-5.2", "gpt-4.1", "gpt-6.2-sol"],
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
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
        "models": ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3-32b", "qwen/qwen3.8-27b"],
    },
    "xai": {
        "label": "xAI (Grok)",
        "env_key": "XAI_API_KEY",
        "base_url": "https://api.x.ai/v1",
        "default_model": os.getenv("XAI_MODEL", "grok-4.3"),
        "models": ["grok-4.3", "grok-4.20", "grok-4.7", "grok-4", "grok-3-mini"],
    },
    "openrouter": {
        "label": "OpenRouter",
        "env_key": "OPENROUTER_API_KEY",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": os.getenv("OPENROUTER_MODEL", "openai/gpt-5-mini"),
        "models": ["anthropic/claude-sonnet-5-6", "openai/gpt-5-mini", "google/gemini-3.5-flash-lite", "x-ai/grok-4.3", "qwen/qwen3-32b"],
    },
    "custom": {
        "label": "Compatible OpenAI personnalisé (DeepSeek, Ollama…)",
        "env_key": "CUSTOM_API_KEY",
        "base_url": os.getenv("CUSTOM_BASE_URL", "http://localhost:11434/v1"),
        "default_model": os.getenv("CUSTOM_MODEL", "llama3.1"),
        "models": [],
    },
}

# Rétrocompatibilité : MODEL reste le modèle Anthropic par défaut
MODEL = os.getenv("MODEL", PROVIDERS["anthropic"]["default_model"])

# Réessais sur erreurs transitoires d'API
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "3"))
LLM_RETRY_BASE_S = float(os.getenv("LLM_RETRY_BASE_S", "1.0"))
def _positive_seconds(name: str):
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return None
    try:
        val = float(raw)
    except ValueError:
        return None
    return val if val > 0 else None


# Plafond de lecture fini. LLM_READ_TIMEOUT (ou l'ancien LLM_TIMEOUT_S) surcharge tous les appels.
LLM_READ_TIMEOUT = _positive_seconds("LLM_READ_TIMEOUT") or _positive_seconds("LLM_TIMEOUT_S")
LLM_TIMEOUT_S = LLM_READ_TIMEOUT or 60.0
LLM_READ_TIMEOUT_LIGHT = 45.0
LLM_READ_TIMEOUT_BATCH = 90.0
_LIGHT_TOOLS = {"classer_document", "enregistrer_extraction", "extraire_faits"}
_BATCH_TOOLS = {"enregistrer_constats_lot", "enregistrer_constat"}


def read_timeout_for(tool_name: str | None = None) -> float:
    """Timeout de lecture en secondes, jamais illimité."""
    if LLM_READ_TIMEOUT:
        return float(LLM_READ_TIMEOUT)
    if tool_name in _LIGHT_TOOLS:
        return LLM_READ_TIMEOUT_LIGHT
    if tool_name in _BATCH_TOOLS:
        return LLM_READ_TIMEOUT_BATCH
    return float(LLM_TIMEOUT_S)
# -1 = ne pas envoyer thinkingConfig (défaut : gemini-3.5-flash-lite refuse thinkingBudget 0)
# >= 0 = envoyer thinkingBudget uniquement si GEMINI_THINKING_BUDGET est défini explicitement
GEMINI_THINKING_BUDGET = int(os.getenv("GEMINI_THINKING_BUDGET", "-1"))

# Boucle d'auto-correction des citations (1 essai ciblé après un lot, pour rester rapide)
MAX_CORRECTION_RETRIES = int(os.getenv("MAX_CORRECTION_RETRIES", "1"))
EVAL_BATCH_SIZE = int(os.getenv("EVAL_BATCH_SIZE", "8"))
SCORING_VERSION = "v2"
LLM_TEMPERATURE = 0.0
LLM_TOP_P = 1.0
LLM_TOP_K = 1
LLM_SEED = 42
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
    "base_url": "",         # URL du fournisseur compatible OpenAI personnalisé
    "session_keys": {},     # clés par fournisseur, mémoire uniquement
    "key_sources": {},      # session | env | none, aligné sur session_keys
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
    copied = {}
    for k in _RUNTIME:
        val = base.get(k, _RUNTIME[k])
        copied[k] = dict(val) if isinstance(_RUNTIME[k], dict) else val
    _THREAD_RUNTIME.runtime = copied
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


def env_api_key(provider: str) -> str:
    """Clé lue dans l'environnement, jamais journalisée."""
    if provider == "gemini":
        return (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    env_key = (PROVIDERS.get(provider) or {}).get("env_key")
    return (os.getenv(env_key) or "").strip() if env_key else ""


def resolve_api_key(provider: str) -> tuple[str, str]:
    """Retourne (clé, source) avec source parmi session, env, none. Jamais journalisée.

    Dès que l'interface a publié key_sources, cette publication fait foi : une clé
    runtime laissée par le rendu précédent ne peut plus contredire le champ vide.
    """
    store = _runtime_store()
    sources = store.get("key_sources") or {}
    published = store.get("session_keys") or {}
    if provider in sources:
        source = sources.get(provider) or "none"
        key = str(published.get(provider) or "").strip()
        if source in {"session", "env"} and key:
            return key, source
        return "", "none"
    runtime_key = (store.get("api_key") or "").strip()
    runtime_provider = store.get("provider")
    if runtime_key and runtime_provider in (None, provider):
        return runtime_key, "session"
    env = env_api_key(provider)
    if env:
        return env, "env"
    return "", "none"


def api_key_for(provider: str) -> str:
    """Clé retenue pour ce fournisseur. Jamais journalisée."""
    return resolve_api_key(provider)[0]


def require_http_base_url(url: str | None) -> str:
    """N'accepte qu'une URL http(s) pour le fournisseur compatible OpenAI personnalisé."""
    from .llm import LLMError

    raw = (url or "").strip()
    lowered = raw.lower()
    if not (lowered.startswith("http://") or lowered.startswith("https://")):
        raise LLMError(
            "URL de base refusée : seuls les schémas http:// et https:// sont autorisés "
            "(file://, ftp:// et javascript: sont interdits)."
        )
    return raw


def base_url_for(provider: str) -> str | None:
    """URL de base : runtime pour le fournisseur personnalisé, sinon celle déclarée."""
    store = _runtime_store()
    if provider == "custom":
        runtime_url = (store.get("base_url") or "").strip()
        if runtime_url and store.get("provider") in (None, "custom"):
            return runtime_url
        return (os.getenv("CUSTOM_BASE_URL") or PROVIDERS["custom"].get("base_url") or "").strip() or None
    url = (PROVIDERS.get(provider) or {}).get("base_url")
    return url or None


def provider_has_key(provider: str) -> bool:
    meta = PROVIDERS.get(provider) or {}
    if not meta.get("env_key"):
        return True
    if provider == "custom":
        return bool(base_url_for("custom"))
    return bool(resolve_api_key(provider)[0])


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
        for name in ("anthropic", "openai", "gemini", "groq", "xai", "openrouter"):
            if provider_has_key(name):
                return name
        return "anthropic"
    for name in ("anthropic", "openai", "gemini", "groq", "xai", "openrouter"):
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
