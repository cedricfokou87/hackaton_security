"""Adaptateur multi-fournisseurs : Anthropic, OpenAI, Gemini, Groq, et Mode Démo.

Une seule fonction publique : call_tool() force une sortie JSON via un outil.
Les tests peuvent remplacer call_tool par un faux LLM.
Les erreurs transitoires sont réessayées avec un backoff exponentiel.
Un événement d'annulation permet d'interrompre un appel HTTP en cours.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from typing import Any

from . import config

_clients: dict[str, Any] = {}
_http_lock = threading.Lock()
_active_http = None
_remembered_gemini_model: str | None = None


def begin_audit():
    """Oublie le modèle Gemini de l'audit précédent."""
    global _remembered_gemini_model
    _remembered_gemini_model = None


def remembered_gemini_model() -> str | None:
    return _remembered_gemini_model


class LLMError(RuntimeError):
    """Erreur d'appel au modèle, déjà formulée en français."""


class AuditCancelled(LLMError):
    """L'utilisateur a demandé l'arrêt de l'audit."""


def reset_clients():
    _clients.clear()


def _cache_key(provider: str, api_key: str) -> str:
    digest = hashlib.sha256((api_key or "").encode("utf-8")).hexdigest()
    return f"{provider}:{digest}:{config.LLM_TIMEOUT_S}"


def friendly_error(provider: str, status: int | None, body: str) -> str:
    """Message court en français ; le détail technique reste disponible séparément."""
    detail = ""
    try:
        data = json.loads(body) if body and body.strip().startswith("{") else {}
        err = data.get("error") if isinstance(data, dict) else None
        if isinstance(err, dict):
            detail = str(err.get("message") or err.get("status") or "")
            extra = _gemini_details_summary(err.get("details"))
            if extra and "request contains an invalid argument" in detail.lower():
                detail = f"{detail} {extra}"
        elif isinstance(err, str):
            detail = err
    except json.JSONDecodeError:
        detail = ""
    labels = {
        400: "La requête a été refusée par le fournisseur (schéma ou paramètre non accepté).",
        401: "Clé API refusée. Vérifiez la clé saisie dans la barre latérale.",
        403: "Accès refusé par le fournisseur. Vérifiez les droits de la clé.",
        404: "Modèle introuvable ou retiré. Choisissez un autre modèle dans la liste.",
        429: "Quota ou limite de débit atteint. Réessayez dans un instant.",
        503: "Le fournisseur est temporairement indisponible (forte demande).",
    }
    base = labels.get(status or 0, f"Erreur du fournisseur {provider}.")
    prefix = f"HTTP {status} — " if status else ""
    if detail:
        return f"{prefix}{base} Détail : {detail[:400]}"
    return prefix + base


def _gemini_details_summary(details) -> str:
    """Résumé court de error.details pour un 400 Gemini au message générique."""
    if not details:
        return ""
    items = details if isinstance(details, list) else [details]
    bits = []
    for item in items:
        if isinstance(item, dict):
            violations = item.get("fieldViolations") or item.get("field_violations") or []
            if violations:
                for viol in violations:
                    if isinstance(viol, dict):
                        field = str(viol.get("field") or "").strip()
                        desc = str(viol.get("description") or "").strip()
                        bits.append(": ".join(x for x in (field, desc) if x))
                    else:
                        bits.append(str(viol))
            else:
                bits.append(json.dumps(item, ensure_ascii=False))
        else:
            bits.append(str(item))
    return " | ".join(b for b in bits if b)[:240]


def _api_key_rejected(text: str) -> bool:
    return "api key" in (text or "").lower()


_SCHEMA_DROP = {
    "additionalProperties", "default", "minItems", "maxItems", "minimum", "maximum",
    "$schema", "examples", "exclusiveMinimum", "exclusiveMaximum", "patternProperties",
}


def sanitize_gemini_schema(schema):
    """Retire les clés JSON Schema refusées par Gemini, y compris les types union."""
    if isinstance(schema, list):
        return [sanitize_gemini_schema(x) for x in schema]
    if not isinstance(schema, dict):
        return schema
    out = {}
    for k, v in schema.items():
        if k in _SCHEMA_DROP:
            continue
        if k == "type" and isinstance(v, list):
            non_null = [t for t in v if t != "null"]
            out[k] = non_null[0] if non_null else "string"
            continue
        out[k] = sanitize_gemini_schema(v)
    return out


def parse_json_payload(text: str):
    """Lit un JSON éventuellement entouré de balises Markdown."""
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    return json.loads(raw)


def request_cancel():
    """Ferme le client HTTP actif pour interrompre un appel Gemini en cours."""
    with _http_lock:
        client = _active_http
    if client is not None:
        try:
            client.close()
        except Exception:
            pass


def _check_cancel(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        request_cancel()
        raise AuditCancelled("Audit arrêté par l'utilisateur")


def _client_timeout():
    """None = pas de plafond, pour Anthropic / OpenAI / Groq."""
    return config.LLM_TIMEOUT_S


def _httpx_timeout():
    import httpx
    read = config.LLM_TIMEOUT_S
    return httpx.Timeout(connect=15.0, read=read, write=30.0, pool=15.0)


def _is_transient(exc: Exception) -> bool:
    msg = str(exc).lower()
    codes = ("429", "500", "502", "503", "504", "timeout", "timed out", "temporarily",
             "overloaded", "rate limit", "connection", "unavailable", "high demand")
    return any(c in msg for c in codes)


def _is_unavailable(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(c in msg for c in (
        "503", "429", "404", "unavailable", "overloaded", "high demand", "resource_exhausted",
        "not found", "is not found", "update your code",
    ))


def _with_retry(fn, *, journal=None, label: str = "appel_modele", cancel_event=None, attempts: int | None = None):
    """Réessaie les erreurs transitoires avec un backoff exponentiel."""
    attempts = max(1, attempts if attempts is not None else config.LLM_MAX_RETRIES)
    last = None
    for i in range(attempts):
        _check_cancel(cancel_event)
        t0 = time.time()
        try:
            return fn()
        except AuditCancelled:
            raise
        except Exception as e:
            last = e
            if cancel_event is not None and cancel_event.is_set():
                raise AuditCancelled("Audit arrêté par l'utilisateur") from e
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
            # Pause interruptible
            deadline = time.time() + config.LLM_RETRY_BASE_S * (2 ** i)
            while time.time() < deadline:
                _check_cancel(cancel_event)
                time.sleep(0.1)
    raise LLMError(f"Échec de l'appel au modèle après {attempts} tentative(s) : {last}") from last


def _anthropic_call(system: str, user: str, tool: dict, max_tokens: int, model: str):
    key = config.api_key_for("anthropic")
    cache_key = _cache_key("anthropic", key)
    if cache_key not in _clients:
        from anthropic import Anthropic
        _clients[cache_key] = Anthropic(api_key=key or None, timeout=_client_timeout())
    resp = _clients[cache_key].messages.create(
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
    import os
    provider = "groq" if groq else "openai"
    key = config.api_key_for(provider)
    cache_key = _cache_key(provider, key)
    if cache_key not in _clients:
        from openai import OpenAI
        if groq:
            _clients[cache_key] = OpenAI(
                api_key=key or os.getenv("GROQ_API_KEY"),
                base_url="https://api.groq.com/openai/v1",
                timeout=_client_timeout(),
            )
        else:
            _clients[cache_key] = OpenAI(api_key=key or None, timeout=_client_timeout())
    client = _clients[cache_key]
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
        try:
            data = parse_json_payload(raw) if isinstance(raw, str) else raw
        except json.JSONDecodeError as e:
            raise LLMError("La réponse structurée du modèle est incomplète ou tronquée. Relancez l'audit.") from e
        return data, usage
    if choice.content:
        try:
            return parse_json_payload(choice.content), usage
        except json.JSONDecodeError:
            pass
    raise LLMError("Le modèle n'a pas renvoyé de sortie structurée.")


def _gemini_post(url: str, api_key: str, payload: dict, cancel_event=None):
    """POST annulable : la fermeture du client interrompt la lecture en cours."""
    import httpx

    global _active_http
    _check_cancel(cancel_event)
    client = httpx.Client(timeout=_httpx_timeout())
    with _http_lock:
        _active_http = client
    stop = threading.Event()

    def _watch():
        while not stop.wait(0.15):
            if cancel_event is not None and cancel_event.is_set():
                try:
                    client.close()
                except Exception:
                    pass
                return

    watcher = None
    if cancel_event is not None:
        watcher = threading.Thread(target=_watch, daemon=True)
        watcher.start()
    try:
        return client.post(url, params={"key": api_key}, json=payload)
    except Exception as e:
        if cancel_event is not None and cancel_event.is_set():
            raise AuditCancelled("Audit arrêté par l'utilisateur") from e
        raise
    finally:
        stop.set()
        with _http_lock:
            if _active_http is client:
                _active_http = None
        try:
            client.close()
        except Exception:
            pass


def _gemini_call(system: str, user: str, tool: dict, max_tokens: int, model: str, cancel_event=None):
    api_key = config.api_key_for("gemini")
    if not api_key:
        raise LLMError("GEMINI_API_KEY (ou GOOGLE_API_KEY) absente.")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    schema = sanitize_gemini_schema(tool["input_schema"])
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
    r = _gemini_post(url, api_key, payload, cancel_event=cancel_event)
    # gemini-3.5-flash-lite renvoie un 400 générique, sans citer thinkingConfig.
    if r.status_code == 400 and "thinkingConfig" in payload["generationConfig"] and not _api_key_rejected(r.text):
        payload["generationConfig"].pop("thinkingConfig", None)
        r = _gemini_post(url, api_key, payload, cancel_event=cancel_event)
    if r.status_code == 400 and not _api_key_rejected(r.text):
        payload.pop("tools", None)
        payload.pop("toolConfig", None)
        payload["generationConfig"]["responseMimeType"] = "application/json"
        schema_txt = json.dumps(schema, ensure_ascii=False)
        payload["contents"][0]["parts"][0]["text"] = (
            user
            + "\n\nRéponds uniquement par un objet JSON strictement conforme à ce schéma, sans texte autour : "
            + schema_txt
        )
        r = _gemini_post(url, api_key, payload, cancel_event=cancel_event)
    if r.status_code >= 400:
        raise LLMError(friendly_error("gemini", r.status_code, r.text))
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
            if part.get("thought"):
                continue
            if part.get("text"):
                try:
                    return parse_json_payload(part["text"]), usage
                except json.JSONDecodeError:
                    continue
    raise LLMError("Gemini n'a pas renvoyé de sortie structurée.")


def gemini_fallback_chain(model: str) -> list[str]:
    models = list(config.PROVIDERS["gemini"]["models"])
    if model in models:
        start = models.index(model)
        return models[start:] + [m for m in models[:start] if m != model]
    return [model] + [m for m in models if m != model]


def call_tool(system: str, user: str, tool: dict, max_tokens: int = 4000, journal=None, cancel_event=None):
    """Retourne (sortie_structurée, usage{input_tokens, output_tokens})."""
    global _remembered_gemini_model
    _check_cancel(cancel_event)
    provider = config.detect_provider()
    model = _remembered_gemini_model if provider == "gemini" and _remembered_gemini_model else config.current_model(provider)

    def _journal_in_flight():
        if journal is None:
            return
        journal.add(
            "outil",
            f"Appel en cours vers {provider} ({model}) pour {tool['name']}…",
            kind="outil",
            title="Appel en cours",
            resources={"fournisseur": provider, "modele": model, "outil": tool["name"], "en_cours": True},
        )

    if provider == "demo":
        from . import demo
        _journal_in_flight()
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
            "Saisissez la clé dans la barre latérale, renseignez la variable d'environnement, ou activez le Mode Démo."
        )

    _journal_in_flight()
    t0 = time.time()
    if provider == "gemini":
        chain = gemini_fallback_chain(model)
        out = usage = None
        last = None
        for i, candidate in enumerate(chain):
            try:
                out, usage = _with_retry(
                    lambda candidate=candidate: _gemini_call(system, user, tool, max_tokens, candidate, cancel_event=cancel_event),
                    journal=journal, label=f"gemini/{candidate}/{tool['name']}", cancel_event=cancel_event,
                    attempts=config.GEMINI_MAX_RETRIES,
                )
                model = candidate
                _remembered_gemini_model = candidate
                break
            except AuditCancelled:
                raise
            except Exception as e:
                last = e
                if i + 1 < len(chain) and _is_unavailable(e):
                    nxt = chain[i + 1]
                    code = "404" if "404" in str(e) else ("429" if "429" in str(e) else "503")
                    if journal is not None:
                        journal.add(
                            "repli",
                            f"{candidate} indisponible ({code}) → bascule automatique sur {nxt}",
                            status="alerte",
                            kind="retry",
                            title="Bascule de modèle Gemini",
                            resources={"modele_indisponible": candidate, "modele_suivant": nxt, "code": code},
                        )
                    continue
                raise
        if out is None:
            raise LLMError(f"Échec de l'appel Gemini après bascule de modèles : {last}")
    else:
        def _invoke():
            if provider == "anthropic":
                return _anthropic_call(system, user, tool, max_tokens, model)
            if provider == "openai":
                return _openai_compatible_call(system, user, tool, max_tokens, model, groq=False)
            if provider == "groq":
                return _openai_compatible_call(system, user, tool, max_tokens, model, groq=True)
            raise LLMError(f"Fournisseur inconnu : {provider}")

        out, usage = _with_retry(_invoke, journal=journal, label=f"{provider}/{tool['name']}", cancel_event=cancel_event)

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
