"""Adaptateur multi-fournisseurs : Anthropic, OpenAI, Gemini, Groq, et Mode Démo.

Une seule fonction publique : call_tool() force une sortie JSON via un outil.
Les tests peuvent remplacer call_tool par un faux LLM.
Les erreurs transitoires sont réessayées avec un backoff exponentiel.
Un événement d'annulation permet d'interrompre un appel HTTP en cours.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from typing import Any

from . import config

_clients: dict[str, Any] = {}
_http_lock = threading.Lock()
_active_http = None
_remembered_gemini = threading.local()


def begin_audit():
    """Oublie le modèle Gemini de l'audit précédent, pour ce thread seulement."""
    _remembered_gemini.model = None


def remembered_gemini_model() -> str | None:
    return getattr(_remembered_gemini, "model", None)


def set_remembered_gemini_model(model: str | None):
    """Fixe le modèle Gemini mémorisé pour le thread courant."""
    _remembered_gemini.model = model


def _remember_gemini_model(model: str | None):
    set_remembered_gemini_model(model)


class LLMError(RuntimeError):
    """Erreur d'appel au modèle, déjà formulée en français."""


class AuditCancelled(LLMError):
    """L'utilisateur a demandé l'arrêt de l'audit."""


class QuotaExceededError(LLMError):
    """Quota ou limite d'usage atteint : inutile de relancer le même modèle."""

    def __init__(self, message: str, *, provider: str, model: str, retry_after_s=None, hard_quota: bool = False, detail: str = ""):
        super().__init__(message)
        self.provider = provider
        self.model = model
        self.retry_after_s = retry_after_s
        self.hard_quota = hard_quota
        self.detail = detail


_rate_limit_local = threading.local()
_HARD_QUOTA_MARKERS = (
    "exceeded your current quota",
    "insufficient_quota",
    "credit balance",
    "limit: 0",
    "quota_exceeded",
    "billing",
    "daily limit",
    "per day",
)


def last_rate_limit_info() -> dict:
    return dict(getattr(_rate_limit_local, "info", {}) or {})


_SECRET_PATTERNS = (
    re.compile(r"(?i)([?&]key=)[^&\s\"']+"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-+/=]+"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{10,}"),
    re.compile(r"\bgsk_[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\bxai-[A-Za-z0-9_\-]{8,}"),
)


def redact_secrets(text, api_key: str | None = None) -> str:
    """Masque les clés API dans un message d'erreur ou de journal."""
    out = "" if text is None else str(text)
    key = (api_key or "").strip()
    if not key:
        try:
            provider = config.detect_provider()
            key = config.api_key_for(provider) if provider != "demo" else ""
        except Exception:
            key = ""
    if key and len(key) >= 6:
        out = out.replace(key, "[clé masquée]")
    for rx in _SECRET_PATTERNS:
        if rx.groups:
            out = rx.sub(lambda m: (m.group(1) if m.lastindex else "") + "[clé masquée]", out)
        else:
            out = rx.sub("[clé masquée]", out)
    return out


def redact_obj(value, api_key: str | None = None):
    if isinstance(value, str):
        return redact_secrets(value, api_key)
    if isinstance(value, list):
        return [redact_obj(v, api_key) for v in value]
    if isinstance(value, dict):
        return {k: redact_obj(v, api_key) for k, v in value.items()}
    return value


def _header_map(headers) -> dict:
    if not headers:
        return {}
    try:
        items = headers.items()
    except Exception:
        return {}
    return {str(k).lower(): str(v) for k, v in items}


def capture_rate_limit_headers(headers) -> dict:
    mapped = _header_map(headers)
    info = {}
    for key in (
        "x-ratelimit-remaining-requests",
        "x-ratelimit-limit-requests",
        "x-ratelimit-remaining-tokens",
        "x-ratelimit-limit-tokens",
        "retry-after",
    ):
        if key in mapped and mapped[key] != "":
            info[key] = mapped[key]
    if info:
        _rate_limit_local.info = info
    return info


def _parse_retry_after(headers, body: str):
    mapped = _header_map(headers)
    raw = mapped.get("retry-after")
    if raw:
        try:
            return max(0, int(float(raw)))
        except ValueError:
            pass
    text = body or ""
    match = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', text)
    if match:
        return max(0, int(float(match.group(1))))
    match = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", text)
    if match:
        return max(0, int(float(match.group(1))))
    return None


def _detect_quota_error(provider: str, status, body: str, headers=None) -> dict | None:
    """Repère un quota dur ou une limite 429, avec le délai de réessai s'il est fourni."""
    text = (body or "").lower()
    retry_after_s = _parse_retry_after(headers, body or "")
    hard = any(marker in text for marker in _HARD_QUOTA_MARKERS)
    resource = "resource_exhausted" in text or "resource exhausted" in text
    if resource and (retry_after_s is None or retry_after_s > 60):
        hard = True
    if status == 429 or hard or resource or "rate limit" in text:
        return {
            "hard_quota": bool(hard),
            "retry_after_s": retry_after_s,
            "detail": (body or "")[:400],
            "provider": provider,
        }
    return None


def quota_error_from_http(provider: str, model: str, status, body: str, headers=None) -> QuotaExceededError | None:
    capture_rate_limit_headers(headers)
    detected = _detect_quota_error(provider, status, body, headers)
    if not detected:
        return None
    kind = "Quota journalier ou crédit épuisé" if detected["hard_quota"] else "Limite de débit atteinte"
    delay = detected["retry_after_s"]
    suffix = f" Réessayez dans ~{delay} s." if delay is not None else ""
    message = f"{kind} pour {provider} ({model}).{suffix}"
    return QuotaExceededError(
        message,
        provider=provider,
        model=model,
        retry_after_s=delay,
        hard_quota=detected["hard_quota"],
        detail=detected["detail"],
    )


def reset_clients():
    _clients.clear()


def list_accessible_models(provider: str, timeout: float = 3.0) -> list[str]:
    """Liste les modèles accessibles par la clé courante. Échec silencieux : liste vide."""
    key = config.api_key_for(provider)
    if provider == "custom" and not key:
        key = "local"
    if not key:
        return []
    try:
        import httpx

        if provider == "gemini":
            response = httpx.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                headers={"x-goog-api-key": key},
                timeout=timeout,
            )
            if response.status_code >= 400:
                return []
            names = []
            for item in response.json().get("models") or []:
                name = str(item.get("name") or "")
                if name.startswith("models/"):
                    name = name.split("/", 1)[1]
                if name and name not in names:
                    names.append(name)
            return names
        if provider == "anthropic":
            response = httpx.get(
                "https://api.anthropic.com/v1/models",
                headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                timeout=timeout,
            )
        else:
            base = config.base_url_for(provider)
            if provider == "openai" and not base:
                base = "https://api.openai.com/v1"
            if not base:
                return []
            response = httpx.get(
                base.rstrip("/") + "/models",
                headers={"Authorization": f"Bearer {key}"},
                timeout=timeout,
            )
        if response.status_code >= 400:
            return []
        payload = response.json()
        rows = payload.get("data") or payload.get("models") or []
        names = []
        for item in rows:
            name = str((item or {}).get("id") or (item or {}).get("name") or "")
            if name.startswith("models/"):
                name = name.split("/", 1)[1]
            if name and name not in names:
                names.append(name)
        return names
    except Exception:
        return []


def _cache_key(provider: str, api_key: str, base_url: str | None = None) -> str:
    digest = hashlib.sha256((api_key or "").encode("utf-8")).hexdigest()
    return f"{provider}:{digest}:{base_url or ''}:{config.LLM_TIMEOUT_S}"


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
        500: "Le fournisseur a rencontré une erreur interne. Réessayez dans un instant.",
        502: "Le fournisseur est injoignable (passerelle). Réessayez dans un instant.",
        503: "Le fournisseur est temporairement indisponible (forte demande).",
        504: "Le fournisseur n'a pas répondu à temps. Réessayez dans un instant.",
    }
    if not status:
        base = "Connexion au fournisseur impossible. Vérifiez le réseau puis relancez l'audit."
    else:
        base = labels.get(status, f"Erreur du fournisseur {provider}.")
    prefix = f"HTTP {status} : " if status else ""
    if detail:
        return redact_secrets(f"{prefix}{base} Détail : {detail[:400]}")
    if not status and body:
        return redact_secrets(f"{base} Détail : {str(body)[:400]}")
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


def as_str_list(value) -> list[str]:
    """Ramène une citation ou une liste éventuellement mal typée à une liste de chaînes."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            if isinstance(item, str) and item.strip():
                out.append(item)
            elif isinstance(item, (int, float)):
                out.append(str(item))
        return out
    return []


def coerce_status(value) -> str:
    status = str(value or "").strip()
    return status if status in config.STATUSES else "indetermine"


def coerce_tool_output(out, tool_name: str = ""):
    """Déballe une sortie d'outil : liste, enveloppe {nom_outil: {...}}, ou objet."""
    if isinstance(out, str):
        try:
            out = parse_json_payload(out)
        except json.JSONDecodeError as e:
            raise LLMError("La réponse structurée du modèle est incomplète ou tronquée. Relancez l'audit.") from e
    if isinstance(out, list):
        dicts = [x for x in out if isinstance(x, dict)]
        if tool_name == "enregistrer_constats_lot":
            return {"constats": dicts}
        if len(dicts) == 1:
            out = dicts[0]
        else:
            raise LLMError("Le modèle a renvoyé une liste au lieu d'un objet structuré.")
    if not isinstance(out, dict):
        raise LLMError("Le modèle n'a pas renvoyé de sortie structurée.")
    if tool_name and isinstance(out.get(tool_name), dict):
        inner = out[tool_name]
        if len(out) == 1 or not any(k in out for k in ("type", "status", "statut", "constats", "finalites")):
            out = inner
    elif tool_name and isinstance(out.get(tool_name), list) and tool_name == "enregistrer_constats_lot":
        out = {"constats": [x for x in out[tool_name] if isinstance(x, dict)]}
    elif len(out) == 1:
        only_key, only_val = next(iter(out.items()))
        if isinstance(only_val, dict) and only_key in {
            "classer_document", "enregistrer_extraction", "enregistrer_constat", "enregistrer_constats_lot", "result", "output",
        }:
            out = only_val
        elif isinstance(only_val, list) and tool_name == "enregistrer_constats_lot":
            out = {"constats": [x for x in only_val if isinstance(x, dict)]}
    if tool_name == "enregistrer_constats_lot" and not isinstance(out.get("constats"), list):
        if isinstance(out.get("constats"), dict):
            items = []
            for cid, item in out["constats"].items():
                if isinstance(item, dict):
                    row = dict(item)
                    row.setdefault("criterion_id", cid)
                    items.append(row)
            out = {"constats": items}
        else:
            out = {"constats": []}
    return out


def gemini_block_reason(data: dict) -> str | None:
    """Message français si Gemini a bloqué ou tronqué la réponse."""
    feedback = data.get("promptFeedback") or {}
    block = str(feedback.get("blockReason") or "").upper()
    reasons = [str(c.get("finishReason") or "").upper() for c in (data.get("candidates") or []) if isinstance(c, dict)]
    if block in {"SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "OTHER"} or "SAFETY" in reasons:
        return "Gemini a bloqué la réponse pour motif de sécurité. Reformulez ou relancez l'audit."
    if "MAX_TOKENS" in reasons:
        return "La réponse Gemini a été tronquée (limite de jetons). Relancez l'audit ou réduisez le lot."
    if "RECITATION" in reasons:
        return "Gemini a interrompu la réponse (récitation). Relancez l'audit."
    return None


_http_by_event: dict[int, Any] = {}


def request_cancel(cancel_event=None):
    """Ferme le client HTTP de cet audit uniquement, pour ne pas couper un audit suivant."""
    with _http_lock:
        if cancel_event is None:
            client = _active_http
        else:
            client = _http_by_event.get(id(cancel_event))
    if client is not None:
        try:
            client.close()
        except Exception:
            pass


def _check_cancel(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        request_cancel(cancel_event)
        raise AuditCancelled("Audit arrêté par l'utilisateur")


_read_timeout_local = threading.local()


def set_read_timeout(tool_name: str | None = None) -> float:
    value = config.read_timeout_for(tool_name)
    _read_timeout_local.value = value
    return value


def current_read_timeout() -> float:
    value = getattr(_read_timeout_local, "value", None)
    return float(value) if value else float(config.LLM_TIMEOUT_S)


def _client_timeout():
    """Timeout de lecture fini, jamais None."""
    return current_read_timeout()


def _httpx_timeout():
    import httpx
    read = current_read_timeout()
    return httpx.Timeout(connect=15.0, read=read, write=30.0, pool=15.0)


def error_summary(exc: Exception) -> str:
    """Résumé court de la cause, sans clé API."""
    text = redact_secrets(str(exc or ""))
    low = text.lower()
    status = http_status(exc)
    if isinstance(exc, QuotaExceededError) or status == 429 or "429" in text:
        return "HTTP 429 quota"
    if "timeout" in low or "timed out" in low or "délai" in low:
        return f"Timeout après {int(current_read_timeout())} s"
    labels = {
        500: "HTTP 500 Internal Server Error",
        502: "HTTP 502 Bad Gateway",
        503: "HTTP 503 Service Unavailable",
        504: "HTTP 504 Gateway Timeout",
        401: "HTTP 401 clé refusée",
        403: "HTTP 403 accès refusé",
        404: "HTTP 404 modèle introuvable",
        400: "HTTP 400 requête refusée",
    }
    if status in labels:
        return labels[status]
    for code, label in labels.items():
        if f"http {code}" in low or f" {code} " in f" {low} ":
            return label
    if "safety" in low or "blocked" in low:
        return "Réponse bloquée (SAFETY)"
    if "json" in low:
        return "JSON invalide"
    compact = " ".join(text.split())
    return compact[:180] or type(exc).__name__


def http_status(exc: Exception) -> int | None:
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    return status if isinstance(status, int) else None


def is_auth_error(exc: Exception) -> bool:
    status = http_status(exc)
    if status in {401, 403}:
        return True
    msg = str(exc).lower()
    return any(tok in msg for tok in ("error code: 401", "error code: 403", "http 401", "http 403", "invalid api key", "incorrect api key"))


def is_model_missing(exc: Exception) -> bool:
    if is_auth_error(exc):
        return False
    status = http_status(exc)
    if status == 404:
        return True
    msg = str(exc).lower()
    return "error code: 404" in msg or "http 404" in msg or "model_not_found" in msg or "does not exist" in msg


def _no_retry(exc: Exception) -> bool:
    return is_auth_error(exc) or is_model_missing(exc) or http_status(exc) in {401, 403, 404}


def _is_transient(exc: Exception) -> bool:
    if _no_retry(exc):
        return False
    if isinstance(exc, QuotaExceededError):
        return not exc.hard_quota and (exc.retry_after_s is None or exc.retry_after_s <= 20)
    msg = str(exc).lower()
    codes = ("429", "500", "502", "503", "504", "timeout", "timed out", "temporarily",
             "overloaded", "rate limit", "connection", "unavailable", "high demand")
    return any(c in msg for c in codes)


def _is_unavailable(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(c in msg for c in (
        "503", "429", "404", "unavailable", "overloaded", "high demand", "resource_exhausted",
        "not found", "is not found", "update your code",
        "timeout", "timed out", "500", "502", "504", "délai",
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
                request_cancel(cancel_event)
                raise AuditCancelled("Audit arrêté par l'utilisateur") from e
            if isinstance(e, QuotaExceededError) and (e.hard_quota or (e.retry_after_s is not None and e.retry_after_s > 20)):
                raise
            if _no_retry(e):
                if journal is not None:
                    journal.add(
                        "retry",
                        f"{label} : arrêt immédiat ({error_summary(e)}), sans nouvel essai.",
                        status="erreur",
                        kind="retry",
                        title="Réessai du modèle",
                        resources={"tentative": i + 1, "transitoire": False},
                        duration_ms=int((time.time() - t0) * 1000),
                    )
                raise
            transient = _is_transient(e)
            if journal is not None:
                journal.add(
                    "retry",
                    f"{label} : tentative {i + 1}/{attempts} en échec ({error_summary(e)})."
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
    if isinstance(last, QuotaExceededError):
        last.detail = redact_secrets(last.detail)
        raise last
    raise LLMError(redact_secrets(f"Échec de l'appel au modèle après {attempts} tentative(s) : {last}")) from last


def _anthropic_call(system: str, user: str, tool: dict, max_tokens: int, model: str, cancel_event=None):
    _check_cancel(cancel_event)
    key = config.api_key_for("anthropic")
    cache_key = _cache_key("anthropic", key)
    if cache_key not in _clients:
        from anthropic import Anthropic
        _clients[cache_key] = Anthropic(api_key=key or None, timeout=_client_timeout(), max_retries=0)
    create_kwargs = dict(
        model=model,
        max_tokens=max_tokens,
        system=system,
        tools=[tool],
        tool_choice={"type": "tool", "name": tool["name"]},
        messages=[{"role": "user", "content": user}],
        temperature=config.LLM_TEMPERATURE,
    )
    try:
        resp = _clients[cache_key].messages.create(**create_kwargs)
    except Exception as e:
        if "temperature" not in str(e).lower():
            raise
        create_kwargs.pop("temperature", None)
        resp = _clients[cache_key].messages.create(**create_kwargs)
    _check_cancel(cancel_event)
    usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}
    if getattr(resp, "stop_reason", None) == "max_tokens":
        raise LLMError("La réponse Anthropic a été tronquée (limite de jetons). Relancez l'audit.")
    for block in resp.content:
        if block.type == "tool_use":
            return block.input, usage
    raise LLMError("Le modèle Anthropic n'a pas renvoyé de sortie structurée.")


def _tool_choice_rejected(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None)
    msg = str(exc).lower()
    if status not in (400, 422) and "400" not in msg and "422" not in msg:
        return False
    return any(tok in msg for tok in ("tool_choice", "tools", "tool", "function", "unsupported", "invalid"))


def _openai_compatible_call(system: str, user: str, tool: dict, max_tokens: int, model: str, *, provider: str = "openai", groq: bool = False, cancel_event=None):
    _check_cancel(cancel_event)
    if groq:
        provider = "groq"
    key = config.api_key_for(provider)
    if provider == "custom" and not key:
        key = "local"
    base_url = config.base_url_for(provider)
    if provider == "custom":
        base_url = config.require_http_base_url(base_url)
    cache_key = _cache_key(provider, key, base_url)
    if cache_key not in _clients:
        from openai import OpenAI
        kwargs = {"api_key": key or None, "timeout": _client_timeout(), "max_retries": 0}
        if base_url:
            kwargs["base_url"] = base_url
        _clients[cache_key] = OpenAI(**kwargs)
    client = _clients[cache_key]
    fn = {
        "type": "function",
        "function": {
            "name": tool["name"],
            "description": tool.get("description") or tool["name"],
            "parameters": tool["input_schema"],
        },
    }
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def _create(**kwargs):
        try:
            return client.chat.completions.create(**kwargs, timeout=current_read_timeout())
        except Exception as e:
            msg = str(e).lower()
            adapted = dict(kwargs)
            changed = False
            if "max_tokens" in adapted and ("max_completion_tokens" in msg or "max_tokens" in msg and "not supported" in msg):
                adapted["max_completion_tokens"] = adapted.pop("max_tokens")
                changed = True
            if "temperature" in adapted and "temperature" in msg and "unsupported" in msg:
                # Garder temperature=0 si le fournisseur l'accepte ; ne la retirer que si elle est refusée.
                adapted.pop("temperature", None)
                changed = True
            for optional in ("seed", "top_k", "top_p"):
                if optional in adapted and optional in msg:
                    adapted.pop(optional, None)
                    changed = True
            if not changed:
                raise
            return client.chat.completions.create(**adapted, timeout=current_read_timeout())

    try:
        resp = _create(
            model=model,
            max_tokens=max_tokens,
            messages=messages,
            tools=[fn],
            tool_choice={"type": "function", "function": {"name": tool["name"]}},
            temperature=config.LLM_TEMPERATURE,
            top_p=config.LLM_TOP_P,
            top_k=config.LLM_TOP_K,
            seed=config.LLM_SEED,
        )
    except Exception as e:
        if not _tool_choice_rejected(e):
            raise
        schema_txt = json.dumps(tool.get("input_schema") or {}, ensure_ascii=False)
        fallback_user = (
            user
            + "\n\nRéponds uniquement par un objet JSON strictement conforme à ce schéma, sans texte autour : "
            + schema_txt
        )
        resp = _create(
            model=model,
            max_tokens=max_tokens,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": fallback_user}],
            response_format={"type": "json_object"},
            temperature=config.LLM_TEMPERATURE,
            top_p=config.LLM_TOP_P,
            top_k=config.LLM_TOP_K,
            seed=config.LLM_SEED,
        )
    _check_cancel(cancel_event)
    usage_raw = resp.usage
    usage = {
        "input_tokens": getattr(usage_raw, "prompt_tokens", 0) or 0,
        "output_tokens": getattr(usage_raw, "completion_tokens", 0) or 0,
    }
    finish = getattr(resp.choices[0], "finish_reason", None) if resp.choices else None
    if finish == "length":
        raise LLMError("La réponse du modèle a été tronquée (limite de jetons). Relancez l'audit.")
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
        if cancel_event is not None:
            _http_by_event[id(cancel_event)] = client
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
        response = client.post(url, headers={"x-goog-api-key": api_key}, json=payload)
        _check_cancel(cancel_event)
        return response
    except AuditCancelled:
        raise
    except Exception as e:
        if cancel_event is not None and cancel_event.is_set():
            raise AuditCancelled("Audit arrêté par l'utilisateur") from e
        raise LLMError(redact_secrets(f"Connexion au fournisseur impossible. Détail : {e}", api_key)) from e
    finally:
        stop.set()
        with _http_lock:
            if _active_http is client:
                _active_http = None
            if cancel_event is not None and _http_by_event.get(id(cancel_event)) is client:
                _http_by_event.pop(id(cancel_event), None)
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
        "generationConfig": {
            "maxOutputTokens": max(max_tokens, 4096),
            "temperature": config.LLM_TEMPERATURE,
            "topP": config.LLM_TOP_P,
            "topK": config.LLM_TOP_K,
            "seed": config.LLM_SEED,
        },
    }
    thinking_budget = config.GEMINI_THINKING_BUDGET
    if os.getenv("GEMINI_THINKING_BUDGET") is None and tool.get("name") in config._LIGHT_TOOLS:
        thinking_budget = 0
    if thinking_budget >= 0:
        payload["generationConfig"]["thinkingConfig"] = {"thinkingBudget": thinking_budget}
    r = _gemini_post(url, api_key, payload, cancel_event=cancel_event)
    # gemini-3.5-flash-lite renvoie un 400 générique, sans citer thinkingConfig.
    if r.status_code == 400 and not _api_key_rejected(r.text):
        dropped = False
        for field in ("seed", "topK", "topP"):
            if field in payload["generationConfig"] and field.lower() in (r.text or "").lower():
                payload["generationConfig"].pop(field, None)
                dropped = True
        if dropped:
            payload["generationConfig"]["temperature"] = config.LLM_TEMPERATURE
            r = _gemini_post(url, api_key, payload, cancel_event=cancel_event)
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
    capture_rate_limit_headers(getattr(r, "headers", None))
    if r.status_code >= 400:
        quota = quota_error_from_http("gemini", model, r.status_code, r.text, getattr(r, "headers", None))
        if quota is not None and (quota.hard_quota or r.status_code == 429):
            raise quota
        raise LLMError(friendly_error("gemini", r.status_code, r.text))
    data = r.json()
    usage_meta = data.get("usageMetadata") or {}
    usage = {
        "input_tokens": usage_meta.get("promptTokenCount", 0),
        "output_tokens": usage_meta.get("candidatesTokenCount", 0),
    }
    parsed = None
    for cand in data.get("candidates") or []:
        if not isinstance(cand, dict):
            continue
        for part in (cand.get("content") or {}).get("parts") or []:
            if not isinstance(part, dict):
                continue
            fc = part.get("functionCall")
            if fc and fc.get("name") == tool["name"]:
                args = fc.get("args") or {}
                if isinstance(args, str):
                    try:
                        args = parse_json_payload(args)
                    except json.JSONDecodeError as e:
                        raise LLMError("La réponse structurée de Gemini est incomplète ou tronquée. Relancez l'audit.") from e
                parsed = args
                break
            if part.get("thought"):
                continue
            if part.get("text"):
                try:
                    parsed = parse_json_payload(part["text"])
                    break
                except json.JSONDecodeError:
                    continue
        if parsed is not None:
            break
    if parsed is not None:
        return parsed, usage
    blocked = gemini_block_reason(data if isinstance(data, dict) else {})
    if blocked:
        raise LLMError(blocked)
    raise LLMError("Gemini n'a pas renvoyé de sortie structurée.")


def gemini_fallback_chain(model: str) -> list[str]:
    models = list(config.PROVIDERS["gemini"]["models"])
    if model in models:
        start = models.index(model)
        return models[start:] + [m for m in models[:start] if m != model]
    return [model] + [m for m in models if m != model]


def call_tool(system: str, user: str, tool: dict, max_tokens: int = 4000, journal=None, cancel_event=None):
    """Retourne (sortie_structurée, usage{input_tokens, output_tokens})."""
    _check_cancel(cancel_event)
    set_read_timeout(tool.get("name") if isinstance(tool, dict) else None)
    provider = config.detect_provider()
    remembered = remembered_gemini_model()
    model = remembered if provider == "gemini" and remembered else config.current_model(provider)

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
        return coerce_tool_output(out, tool.get("name") or ""), usage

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
                _remember_gemini_model(candidate)
                break
            except AuditCancelled:
                raise
            except QuotaExceededError as e:
                last = e
                if i + 1 < len(chain):
                    nxt = chain[i + 1]
                    if journal is not None:
                        journal.add(
                            "repli",
                            f"{candidate} indisponible (429) → bascule automatique sur {nxt}",
                            status="alerte",
                            kind="retry",
                            title="Bascule de modèle Gemini",
                            resources={"modele_indisponible": candidate, "modele_suivant": nxt, "code": "429"},
                        )
                    continue
                raise
            except Exception as e:
                last = e
                if i + 1 < len(chain) and _is_unavailable(e):
                    nxt = chain[i + 1]
                    code = error_summary(e)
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
            if isinstance(last, QuotaExceededError):
                raise last
            raise LLMError(f"Échec de l'appel Gemini après bascule de modèles : {last}")
    else:
        def _invoke(candidate):
            try:
                if provider == "anthropic":
                    return _anthropic_call(system, user, tool, max_tokens, candidate, cancel_event=cancel_event)
                if provider in {"openai", "groq", "xai", "openrouter", "custom"}:
                    return _openai_compatible_call(system, user, tool, max_tokens, candidate, provider=provider, cancel_event=cancel_event)
                raise LLMError(f"Fournisseur inconnu : {provider}")
            except AuditCancelled:
                raise
            except QuotaExceededError:
                raise
            except Exception as e:
                status = getattr(e, "status_code", None)
                body = str(e)
                headers = getattr(getattr(e, "response", None), "headers", None)
                quota = quota_error_from_http(provider, candidate, status, body, headers)
                if quota is not None and (quota.hard_quota or status == 429 or "429" in body):
                    raise quota from e
                raise

        compat = provider in {"anthropic", "openai", "groq", "xai", "openrouter", "custom"}
        candidates = [model]
        if compat:
            for item in (config.PROVIDERS.get(provider) or {}).get("models") or []:
                if item and item not in candidates:
                    candidates.append(item)
        tried = []
        discovered = False
        last = None
        index = 0
        out = usage = None
        while index < len(candidates):
            candidate = candidates[index]
            index += 1
            tried.append(candidate)
            try:
                out, usage = _with_retry(
                    lambda candidate=candidate: _invoke(candidate),
                    journal=journal, label=f"{provider}/{candidate}/{tool['name']}", cancel_event=cancel_event,
                )
                model = candidate
                break
            except AuditCancelled:
                raise
            except QuotaExceededError:
                raise
            except Exception as e:
                last = e
                if is_auth_error(e) or not compat or not is_model_missing(e):
                    quota = quota_error_from_http(provider, candidate, 429 if "429" in str(e) else None, str(e))
                    if quota is not None:
                        raise quota from e
                    raise
                if index >= len(candidates) and not discovered:
                    discovered = True
                    for item in list_accessible_models(provider):
                        if item not in candidates:
                            candidates.append(item)
                if index < len(candidates):
                    nxt = candidates[index]
                    if journal is not None:
                        journal.add(
                            "repli",
                            f"{candidate} indisponible (404) → bascule automatique sur {nxt}",
                            status="alerte",
                            kind="retry",
                            title="Bascule de modèle",
                            resources={"modele_indisponible": candidate, "modele_suivant": nxt, "code": "404"},
                        )
                    continue
                label = (config.PROVIDERS.get(provider) or {}).get("label") or provider
                tried_txt = ", ".join(tried)
                raise LLMError(
                    f"Aucun modèle accessible pour {label}. Modèles essayés : {tried_txt}. "
                    "Choisissez un autre modèle ou un autre fournisseur. / "
                    f"No accessible model for {label}. Models tried: {tried_txt}. "
                    "Choose another model or provider."
                ) from e
        if out is None:
            raise LLMError(redact_secrets(f"Échec de l'appel au modèle : {last}"))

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
    return coerce_tool_output(out, tool.get("name") or ""), usage
