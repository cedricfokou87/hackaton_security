"""Adaptateur multi-fournisseurs : Anthropic, OpenAI, Gemini, Groq, et Mode Démo.

Une seule fonction publique : call_tool() force une sortie JSON via un outil.
Les tests peuvent remplacer call_tool par un faux LLM.
Les erreurs transitoires sont réessayées avec un backoff exponentiel.
"""
from __future__ import annotations

import json
import time
from typing import Any

from . import config

_clients: dict[str, Any] = {}


class LLMError(RuntimeError):
    """Erreur d'appel au modèle, déjà formulée en français."""


def reset_clients():
    _clients.clear()


def _is_transient(exc: Exception) -> bool:
    msg = str(exc).lower()
    codes = ("429", "500", "502", "503", "504", "timeout", "timed out", "temporarily",
             "overloaded", "rate limit", "connection", "unavailable")
    return any(c in msg for c in codes)


def _with_retry(fn, *, journal=None, label: str = "appel_modele"):
    """Réessaie les erreurs transitoires avec un backoff exponentiel."""
    attempts = max(1, config.LLM_MAX_RETRIES)
    last = None
    for i in range(attempts):
        t0 = time.time()
        try:
            return fn()
        except Exception as e:
            last = e
            transient = _is_transient(e)
            if journal is not None:
                journal.add(
                    "retry",
                    f"{label} : tentative {i + 1}/{attempts} en échec ({type(e).__name__})."
                    + (" Nouvel essai après pause." if transient and i + 1 < attempts else " Abandon."),
                    status="alerte" if transient else "erreur",
                    kind="retry",
                    title="Réessai du modèle",
                    resources={"tentative": i + 1, "transitoire": transient},
                    duration_ms=int((time.time() - t0) * 1000),
                )
            if not transient or i + 1 >= attempts:
                break
            time.sleep(config.LLM_RETRY_BASE_S * (2 ** i))
    raise LLMError(f"Échec de l'appel au modèle après {attempts} tentative(s) : {last}") from last


def _anthropic_call(system: str, user: str, tool: dict, max_tokens: int, model: str):
    if "anthropic" not in _clients:
        from anthropic import Anthropic
        _clients["anthropic"] = Anthropic(timeout=config.LLM_TIMEOUT_S)
    resp = _clients["anthropic"].messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system,
        tools=[tool],
        tool_choice={"type": "tool", "name": tool["name"]},
        messages=[{"role": "user", "content": user}],
    )
    usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}
    for block in resp.content:
        if block.type == "tool_use":
            return block.input, usage
    raise LLMError("Le modèle Anthropic n'a pas renvoyé de sortie structurée.")


def _openai_compatible_call(system: str, user: str, tool: dict, max_tokens: int, model: str, *, groq: bool = False):
    key_name = "groq" if groq else "openai"
    if key_name not in _clients:
        from openai import OpenAI
        import os
        if groq:
            _clients[key_name] = OpenAI(
                api_key=os.getenv("GROQ_API_KEY"),
                base_url="https://api.groq.com/openai/v1",
                timeout=config.LLM_TIMEOUT_S,
            )
        else:
            _clients[key_name] = OpenAI(timeout=config.LLM_TIMEOUT_S)
    client = _clients[key_name]
    fn = {
        "type": "function",
        "function": {
            "name": tool["name"],
            "description": tool.get("description") or tool["name"],
            "parameters": tool["input_schema"],
        },
    }
    resp = client.chat.completions.create(
        model=model,
        max_tokens=max_tokens,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        tools=[fn],
        tool_choice={"type": "function", "function": {"name": tool["name"]}},
    )
    usage_raw = resp.usage
    usage = {
        "input_tokens": getattr(usage_raw, "prompt_tokens", 0) or 0,
        "output_tokens": getattr(usage_raw, "completion_tokens", 0) or 0,
    }
    choice = resp.choices[0].message
    if choice.tool_calls:
        raw = choice.tool_calls[0].function.arguments
        data = json.loads(raw) if isinstance(raw, str) else raw
        return data, usage
    # Repli : certains modèles renvoient le JSON dans le contenu
    if choice.content:
        try:
            return json.loads(choice.content), usage
        except json.JSONDecodeError:
            pass
    raise LLMError("Le modèle n'a pas renvoyé de sortie structurée.")


def _gemini_call(system: str, user: str, tool: dict, max_tokens: int, model: str):
    import os
    import httpx

    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise LLMError("GEMINI_API_KEY (ou GOOGLE_API_KEY) absente.")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    schema = tool["input_schema"]
    payload = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "tools": [{"functionDeclarations": [{
            "name": tool["name"],
            "description": tool.get("description") or tool["name"],
            "parameters": schema,
        }]}],
        "toolConfig": {"functionCallingConfig": {"mode": "ANY", "allowedFunctionNames": [tool["name"]]}},
        "generationConfig": {"maxOutputTokens": max(max_tokens, 4096), "temperature": 0.1},
    }
    use_thinking = config.GEMINI_THINKING_BUDGET >= 0
    if use_thinking:
        payload["generationConfig"]["thinkingConfig"] = {"thinkingBudget": config.GEMINI_THINKING_BUDGET}
    timeout = httpx.Timeout(connect=15.0, read=config.LLM_TIMEOUT_S, write=30.0, pool=15.0)
    r = httpx.post(url, params={"key": api_key}, json=payload, timeout=timeout)
    # Certains modèles refusent thinkingConfig : un seul nouvel essai sans ce champ
    if r.status_code == 400 and use_thinking and ("thinkingConfig" in r.text or "thinkingBudget" in r.text):
        payload["generationConfig"].pop("thinkingConfig", None)
        r = httpx.post(url, params={"key": api_key}, json=payload, timeout=timeout)
    if r.status_code >= 400:
        raise LLMError(f"Gemini HTTP {r.status_code} : {r.text[:300]}")
    data = r.json()
    usage_meta = data.get("usageMetadata") or {}
    usage = {
        "input_tokens": usage_meta.get("promptTokenCount", 0),
        "output_tokens": usage_meta.get("candidatesTokenCount", 0),
    }
    for cand in data.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            fc = part.get("functionCall")
            if fc and fc.get("name") == tool["name"]:
                args = fc.get("args") or {}
                if isinstance(args, str):
                    args = json.loads(args)
                return args, usage
            if part.get("text"):
                try:
                    return json.loads(part["text"]), usage
                except json.JSONDecodeError:
                    continue
    raise LLMError("Gemini n'a pas renvoyé de sortie structurée.")


def call_tool(system: str, user: str, tool: dict, max_tokens: int = 4000, journal=None):
    """Retourne (sortie_structurée, usage{input_tokens, output_tokens})."""
    provider = config.detect_provider()
    model = config.current_model(provider)

    if provider == "demo":
        from . import demo
        t0 = time.time()
        out, usage = demo.call_tool(system, user, tool, max_tokens=max_tokens)
        if journal is not None:
            journal.add(
                "outil",
                f"Mode Démo : moteur déterministe « {tool['name']} » (aucune donnée envoyée à une API).",
                kind="outil",
                title="Appel du moteur de démonstration",
                resources={"outil": tool["name"], "fournisseur": "demo", "modele": model},
                duration_ms=int((time.time() - t0) * 1000),
            )
        return out, usage

    if not config.provider_has_key(provider) and provider != "demo":
        raise LLMError(
            f"Clé API absente pour {config.PROVIDERS[provider]['label']}. "
            "Renseignez la variable d'environnement ou activez le Mode Démo."
        )

    def _invoke():
        if provider == "anthropic":
            return _anthropic_call(system, user, tool, max_tokens, model)
        if provider == "openai":
            return _openai_compatible_call(system, user, tool, max_tokens, model, groq=False)
        if provider == "groq":
            return _openai_compatible_call(system, user, tool, max_tokens, model, groq=True)
        if provider == "gemini":
            return _gemini_call(system, user, tool, max_tokens, model)
        raise LLMError(f"Fournisseur inconnu : {provider}")

    t0 = time.time()
    out, usage = _with_retry(_invoke, journal=journal, label=f"{provider}/{tool['name']}")
    if journal is not None:
        journal.add(
            "outil",
            f"Appel {config.PROVIDERS[provider]['label']} · outil « {tool['name']} » · modèle {model}.",
            kind="outil",
            title="Appel du modèle",
            resources={"outil": tool["name"], "fournisseur": provider, "modele": model,
                       "jetons_entree": usage.get("input_tokens"), "jetons_sortie": usage.get("output_tokens")},
            duration_ms=int((time.time() - t0) * 1000),
        )
    return out, usage
