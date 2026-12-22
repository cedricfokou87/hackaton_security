"""Interface Streamlit : Agent d'audit de conformité (loi camerounaise n° 2024/017).

Lancer :  streamlit run app.py
Confidentialité : le document n'est jamais écrit sur disque, son texte est purgé de la mémoire dès la fin de l'audit,
et tout (constats, journal) disparaît à la fermeture de la session ou au clic sur « Effacer la session ».
"""
import html
import json
import os
import threading
import time
from pathlib import Path

import pandas as pd
import streamlit as st

from core import config, doctype, export, i18n, lawindex, llm, pipeline, workflow
from core.pipeline import final_view

st.set_page_config(page_title="Conformité 2024/017 : Agent d'audit", page_icon="⚖️", layout="wide")

# --------------------------------------------------------------------------- style SaaS
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Source+Sans+3:wght@400;600;700&family=Fraunces:opsz,wght@9..144,600&display=swap');
html, body, [class*="css"] { font-family: "Source Sans 3", "Segoe UI", sans-serif; }
.block-container { padding-top: 1.2rem; max-width: 1280px; }
h1, h2, h3 { font-family: "Fraunces", Georgia, serif; letter-spacing: -0.02em; }
.hero {
  background: linear-gradient(135deg, #0f3d34 0%, #0f6e56 55%, #1b8a6b 100%);
  color: #f6f4ef; border-radius: 18px; padding: 1.3rem 1.5rem 1.15rem; margin-bottom: 1rem;
  box-shadow: 0 10px 30px rgba(15, 61, 52, 0.18);
}
.hero h1 { color: #fff; margin: 0 0 .35rem 0; font-size: 1.7rem; }
.hero p { margin: 0; opacity: .92; }
.badge {
  display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: .78rem;
  font-weight: 700; letter-spacing: .02em; margin-right: .35rem;
}
.b-ok { background: #d8f3e4; color: #0f6e56; }
.b-warn { background: #fff3cd; color: #8a6d1b; }
.b-bad { background: #f8d7da; color: #842029; }
.b-info { background: #e7eefc; color: #1c4b8a; }
.b-muted { background: #eceae4; color: #444; }
.reason-card {
  border: 1px solid #e4e0d6; border-radius: 12px; padding: .7rem .9rem; margin: .45rem 0;
  background: #fff;
}
.diff-before { background: #f8efe8; border-left: 4px solid #c46b3a; padding: .6rem .8rem; border-radius: 8px; }
.diff-after { background: #e8f6ef; border-left: 4px solid #0f6e56; padding: .6rem .8rem; border-radius: 8px; }
.small-muted { color: #5c675f; font-size: .88rem; }
.upload-file {
  display: flex; align-items: center; gap: .7rem; min-width: 0;
}
.upload-file-icon {
  flex: 0 0 auto; width: 2.3rem; height: 2.3rem; border-radius: 10px;
  display: flex; align-items: center; justify-content: center;
  background: #e8f6ef; font-size: 1.15rem;
}
.upload-file-text { min-width: 0; }
.upload-file-name {
  display: block; font-weight: 700; color: #0f3d34; line-height: 1.3;
  overflow-wrap: anywhere; word-break: break-word;
}
.upload-file-meta {
  display: block; margin-top: .28rem; color: #5c675f; font-size: .86rem; line-height: 1.3;
}
.upload-ext {
  display: inline-block; margin-left: .4rem; padding: 0 .4rem; border-radius: 999px;
  background: #f3f0e8; color: #0f6e56; font-size: .72rem; font-weight: 700; letter-spacing: .03em;
  vertical-align: middle;
}
div[data-testid="stButton"] button[kind="secondary"]:hover {
  border-color: #0f6e56; color: #0f6e56;
}
div[data-testid="stSidebar"] { background: #f3f0e8; }
@media (max-width: 768px) {
  .block-container { padding: 0.75rem; }
  .hero { padding: 0.9rem 1rem 0.85rem; border-radius: 14px; }
  .hero h1 { font-size: 1.3rem; }
  div[data-testid="stTabs"] [role="tablist"] {
    overflow-x: auto; flex-wrap: nowrap; -webkit-overflow-scrolling: touch; gap: 0.25rem;
  }
  div[data-testid="stTabs"] [role="tablist"] button { white-space: nowrap; }
  .stButton > button, div[data-testid="stButton"] button, div[data-testid="stFormSubmitButton"] button,
  div[data-testid="stDownloadButton"] button, div[data-testid="stFileUploader"] button,
  div[data-testid="stTabs"] [role="tab"],
  [data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapseButton"],
  [data-testid="stHeader"] button, [data-testid="stBaseButton-header"] {
    min-height: 44px;
  }
  @media (max-width: 480px) {
    div[data-testid="stHorizontalBlock"]:has(.upload-file) { flex-direction: column; align-items: stretch; }
    div[data-testid="stHorizontalBlock"]:has(.upload-file) div[data-testid="stButton"] button { width: 100%; }
  }
  .diff-before, .diff-after { margin-bottom: 0.5rem; }
  .reason-card, .diff-before, .diff-after, blockquote, .upload-card {
    overflow-wrap: anywhere; word-break: break-word;
  }
  div[data-testid="stMetric"] { padding: 0.25rem 0.15rem; }
  div[data-testid="stMetric"] [data-testid="stMetricValue"] { font-size: 1.15rem; }
  div[data-testid="stMetric"] [data-testid="stMetricLabel"] { font-size: 0.78rem; }
}
</style>
""", unsafe_allow_html=True)

ss = st.session_state
ss.setdefault("run", None)
ss.setdefault("uploader_key", 0)
ss.setdefault("uploaded_doc", None)
ss.setdefault("flash", None)
ss.setdefault("live_events", [])
ss.setdefault("audit_running", False)
ss.setdefault("audit_box", None)
ss.setdefault("cancel_event", None)
ss.setdefault("api_key_session", "")
ss.setdefault("api_keys", {})
ss.setdefault("confirm_accept_all", False)
ss.setdefault("audit_checkpoint", None)
ss.setdefault("long_doc_payload", None)
ss.setdefault("ui_lang", "fr")

ICON = {"critique": "🟥", "haute": "🟧", "moyenne": "🟨", "faible": "🟩", "à qualifier": "⬜", "aucun": "✅"}
STATUS_ICON = {"conforme": "✅", "ecart": "❌", "information_manquante": "❓", "indetermine": "⚖️", "non_applicable": "➖", "rejete": "🚫"}
run = ss.run


def _lang() -> str:
    return ss.get("ui_lang") or "fr"


def tr(key: str, **kwargs) -> str:
    return i18n.t(key, _lang(), **kwargs)


_KEY_PROVIDERS = ("anthropic", "openai", "gemini", "groq", "xai", "openrouter", "custom")


def _secret_value(name: str) -> str:
    try:
        return str(st.secrets.get(name) or "").strip()
    except Exception:
        return ""


def _external_key(provider: str) -> str:
    env = config.env_api_key(provider)
    if env:
        return env
    if provider == "gemini":
        return _secret_value("GEMINI_API_KEY") or _secret_value("GOOGLE_API_KEY")
    env_name = (config.PROVIDERS.get(provider) or {}).get("env_key")
    return _secret_value(env_name) if env_name else ""


def _sync_session_keys():
    """Lit les champs de clé déjà présents dans la session, avant tout affichage."""
    keys = {str(pid): str(value or "").strip() for pid, value in dict(ss.get("api_keys") or {}).items()}
    for pid in _KEY_PROVIDERS:
        widget = f"api_key_input_{pid}"
        if widget in ss:
            keys[pid] = str(ss.get(widget) or "").strip()
    ss.api_keys = keys
    return keys


def _session_key(provider: str) -> str:
    return str((ss.get("api_keys") or {}).get(provider) or "").strip()


def _publish_session_keys():
    """Publie les clés de session avant le sélecteur, pour un libellé immédiat."""
    keys = _sync_session_keys()
    published = {}
    sources = {}
    for pid in _KEY_PROVIDERS:
        session_key = keys.get(pid) or ""
        if session_key:
            published[pid] = session_key
            sources[pid] = "session"
        else:
            external = _external_key(pid)
            published[pid] = external
            sources[pid] = "env" if external else "none"
    config.set_runtime(session_keys=published, key_sources=sources)
    return keys


def _provider_ready(provider: str) -> bool:
    if provider == "custom":
        return bool((ss.get("custom_base_url") or config.base_url_for("custom") or "").strip())
    return bool(config.resolve_api_key(provider)[0])


def _rerun_app():
    """Relance toute l'application, y compris depuis un fragment Streamlit."""
    try:
        st.rerun(scope="app")
    except TypeError:
        st.rerun()


def _human_size(size: int, lang: str) -> str:
    size = int(size or 0)
    if size >= 1024 * 1024:
        value = size / (1024 * 1024)
        unit = "MB" if lang == "en" else "Mo"
    else:
        value = size / 1024
        unit = "KB" if lang == "en" else "Ko"
    text = f"{value:.1f}"
    if lang != "en":
        text = text.replace(".", ",")
    return f"{text} {unit}"


def _store_uploaded_doc():
    uploaded = ss.get(f"up{ss.uploader_key}")
    if uploaded is None:
        return
    data = uploaded.getvalue()
    ss.uploaded_doc = {"name": uploaded.name, "data": data, "size": len(data)}


def _clear_uploaded_doc():
    ss.uploaded_doc = None
    ss.uploader_key += 1


def reset_session():
    if ss.get("cancel_event") is not None:
        ss.cancel_event.set()
    ss.run = None
    ss.audit_checkpoint = None
    ss.long_doc_payload = None
    ss.uploader_key += 1
    ss.uploaded_doc = None
    ss.flash = None
    ss.live_events = []
    ss.audit_running = False
    ss.audit_box = None
    ss.cancel_event = None
    ss.confirm_accept_all = False
    ss.api_key_session = ""
    ss.api_keys = {}
    for key_name in list(ss.keys()):
        if str(key_name).startswith("api_key_input"):
            ss[key_name] = ""
    if "custom_base_url" in ss:
        ss.custom_base_url = ""
    if "custom_model_name" in ss:
        ss.custom_model_name = ""
    config.set_runtime(provider=None, model=None, demo=None, pii=True, api_key="", base_url="", session_keys={}, key_sources={})


def _status_badge(status: str) -> str:
    cls = {"ok": "b-ok", "alerte": "b-warn", "erreur": "b-bad", "refus": "b-bad"}.get(status, "b-muted")
    return f'<span class="badge {cls}">{html.escape(status)}</span>'


def render_reasoning(events: list[dict], expanded_live: bool = False):
    """Panneau de raisonnement : blocs dépliables, une étape par bloc."""
    if not events:
        st.info(tr("reason_empty"))
        return
    groups: dict[str, list] = {}
    order = []
    for e in events:
        key = e.get("step") or "etape"
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(e)
    for key in order:
        evs = groups[key]
        last = evs[-1]
        dur = sum(x.get("duration_ms") or 0 for x in evs)
        title = i18n.mapped("step", key, _lang()) if key in i18n.STEP_LABEL["fr"] else (last.get("title") or key)
        badge = last.get("status") or "ok"
        label = f"{title}  ·  {badge}  ·  {dur} ms  ·  {tr('events', n=len(evs))}"
        with st.expander(label, expanded=expanded_live and key in ("outil", "evaluation", "correction", "recherche")):
            for e in evs:
                st.markdown(
                    f"{_status_badge(e.get('status') or 'ok')} "
                    f"**{html.escape(e.get('title') or e.get('step') or '')}** "
                    f"<span class='small-muted'>{html.escape(e.get('ts') or '')} · {html.escape(e.get('actor') or '')}"
                    + (f" · {e['duration_ms']} ms" if e.get("duration_ms") else "")
                    + "</span>",
                    unsafe_allow_html=True,
                )
                st.write(e.get("detail") or "")
                res = e.get("resources") or {}
                if res:
                    # N'affiche jamais de PII : le journal n'en contient déjà pas
                    passages = res.get("passages")
                    if passages:
                        st.caption(tr("articles"))
                        for p in passages:
                            st.markdown(f"> **Art. {p.get('article')}** : {p.get('passage')}")
                    with st.popover(tr("tech")):
                        st.json(res)


# --------------------------------------------------------------------------- barre latérale
with st.sidebar:
    st.radio(
        tr("lang_label"),
        list(i18n.LANGS),
        format_func=lambda k: "🇫🇷 Français" if k == "fr" else "🇬🇧 English",
        horizontal=True,
        key="ui_lang",
    )
    st.markdown(tr("sidebar_title"))
    st.caption(lawindex.LAW_NAME)
    reviewer = st.text_input(tr("reviewer"), key="reviewer", placeholder=tr("reviewer_ph"))

    st.markdown(tr("engine"))
    _publish_session_keys()
    demo_default = config.detect_provider() == "demo" or not any(
        _provider_ready(p) for p in ("anthropic", "openai", "gemini", "groq", "xai", "openrouter")
    )
    demo_mode = st.toggle(tr("demo_toggle"), value=demo_default, key="demo_mode_toggle", help=tr("demo_help"))
    provider_ids = ["anthropic", "openai", "gemini", "groq", "xai", "openrouter", "custom"]
    provider_labels = {k: config.PROVIDERS[k]["label"] for k in provider_ids}
    base_url = ""
    if demo_mode:
        provider = "demo"
        model = "moteur-demo"
        st.success(tr("demo_on"))
    else:
        provider = st.selectbox(tr("provider"), provider_ids, key="provider_select", format_func=lambda k: provider_labels[k] + (
            "" if (k == "custom" or config.resolve_api_key(k)[0]) else tr("key_missing_suffix")))
        key_names = {
            "anthropic": "ANTHROPIC_API_KEY",
            "openai": "OPENAI_API_KEY",
            "gemini": "GEMINI_API_KEY",
            "groq": "GROQ_API_KEY",
            "xai": "XAI_API_KEY",
            "openrouter": "OPENROUTER_API_KEY",
            "custom": "CUSTOM_API_KEY",
        }
        if provider == "custom":
            base_url = st.text_input(
                tr("base_url"),
                value=config.base_url_for("custom") or "http://localhost:11434/v1",
                key="custom_base_url",
                help=tr("base_url_help"),
            )
            model = st.text_input(
                tr("model_name"),
                value=config.PROVIDERS["custom"]["default_model"] or "llama3.1",
                key="custom_model_name",
                help=tr("model_name_help"),
            )
        else:
            models = list(config.PROVIDERS[provider]["models"])
            env_model = config.PROVIDERS[provider]["default_model"]
            if env_model and env_model not in models:
                models = [env_model] + models
            idx = models.index(env_model) if env_model in models else 0
            discovered = [m for m in (ss.get(f"models_{provider}") or []) if m]
            if discovered:
                models = discovered
                if env_model and env_model not in models:
                    models = [env_model] + models
                idx = models.index(env_model) if env_model in models else 0
            model_key = f"model_select_{provider}"
            if models and model_key in ss and ss.get(model_key) not in models:
                ss[model_key] = models[0]
            model = st.selectbox(tr("model"), models, index=idx, key=model_key) if models else env_model
            if provider in {"anthropic", "openai", "gemini", "xai", "openrouter", "groq"}:
                custom_model = st.text_input(
                    tr("custom_model"),
                    key=f"custom_model_{provider}",
                    help=tr("custom_model_help"),
                )
                if (custom_model or "").strip():
                    model = custom_model.strip()
            base_url = config.base_url_for(provider) or ""
        key_widget = f"api_key_input_{provider}"
        if key_widget not in ss and _session_key(provider):
            ss[key_widget] = _session_key(provider)
        key_label = (
            tr("api_key_optional")
            if provider == "custom"
            else tr("api_key", label=provider_labels[provider], env=key_names[provider])
        )

        def _store_typed_key(pid=provider, widget=key_widget):
            ss.api_keys[pid] = str(ss.get(widget) or "").strip()
            ss.api_key_session = ss.api_keys[pid]

        def _clear_api_key(pid=provider, widget=key_widget):
            # Le callback s'exécute avant les widgets : le champ peut être vidé sans erreur d'instanciation.
            ss[widget] = ""
            keys = dict(ss.get("api_keys") or {})
            keys[pid] = ""
            ss.api_keys = keys
            ss.api_key_session = ""
            published = dict(config.get_runtime().get("session_keys") or {})
            sources = dict(config.get_runtime().get("key_sources") or {})
            external = _external_key(pid)
            published[pid] = external
            sources[pid] = "env" if external else "none"
            config.set_runtime(api_key="", session_keys=published, key_sources=sources)

        typed = st.text_input(
            key_label,
            type="password",
            key=key_widget,
            help=tr("api_key_help"),
            on_change=_store_typed_key,
        )
        ss.api_keys[provider] = (typed or "").strip()
        ss.api_key_session = ss.api_keys[provider]
        st.button(tr("validate_key"), width="stretch", on_click=_store_typed_key)
        st.button(tr("clear_key"), width="stretch", on_click=_clear_api_key)
        _key, key_source = config.resolve_api_key(provider)
        if key_source == "session":
            st.success(tr("key_active_session"))
        elif key_source == "env":
            st.success(tr("key_active_env"))
        elif provider != "custom":
            st.warning(tr("key_needed"))
        if provider != "custom" and key_source != "none" and st.button(tr("load_models"), width="stretch"):
            loaded = llm.list_accessible_models(provider)
            if loaded:
                ss[f"models_{provider}"] = loaded
                ss["models_notice"] = tr("models_loaded")
            else:
                ss["models_notice"] = tr("models_fallback")
            st.rerun()
        if ss.get("models_notice") and provider != "demo":
            st.caption(ss.models_notice)
        if provider == "custom" and not (base_url or "").strip():
            st.warning(tr("base_url_required"))
    pii_on = st.toggle(tr("pii_toggle"), value=True, key="pii_toggle", help=tr("pii_help"))
    config.set_runtime(
        provider=provider, model=model, demo=demo_mode, pii=pii_on,
        api_key="" if demo_mode else config.resolve_api_key(provider)[0],
        base_url="" if demo_mode or provider != "custom" else (base_url or ""),
    )

    st.caption(tr("runtime_caption", provider=provider, model=model, version=config.PROMPT_VERSION))
    rate = getattr(run, "rate_limit", None) or {}
    if rate:
        req = rate.get("x-ratelimit-remaining-requests")
        req_lim = rate.get("x-ratelimit-limit-requests")
        tok = rate.get("x-ratelimit-remaining-tokens")
        bits = []
        if req is not None and req_lim is not None:
            bits.append(tr("rate_both", req=req, limit=req_lim))
        elif req is not None:
            bits.append(tr("rate_req", req=req))
        if tok is not None:
            bits.append(tr("rate_tok", tok=tok))
        if bits:
            st.caption(tr("rate_caption", bits=" · ".join(bits)))
    if run and not run.stop_reason:
        wf = run.workflow
        st.divider()
        st.markdown(tr("report_validated") if wf["status"] == "validé" else tr("report_draft"))
        if wf["status"] == "validé":
            st.caption(tr("validated_by", by=html.escape(str(wf["validated_by"])), at=html.escape(str(wf["validated_at"]))))
        sc = run.score
        st.metric(tr("global_score"), f"{sc['score']} / 100" if sc.get("score") is not None else "n/a",
                  help=sc.get("method"))
        st.caption(tr("score_range", min=sc.get("min"), max=sc.get("max")))
    st.divider()
    st.button(tr("clear_session"), on_click=reset_session, width="stretch", help=tr("clear_session_help"))
    st.caption(tr("privacy"))

st.markdown(
    f"<div class='hero'><h1>{html.escape(tr('hero_title'))}</h1><p>{html.escape(tr('hero_body'))}</p></div>",
    unsafe_allow_html=True,
)

tab_import, tab_reason, tab_find, tab_journal, tab_report, tab_law = st.tabs(
    [tr("tab1"), tr("tab2"), tr("tab3"), tr("tab4"), tr("tab5"), tr("tab6")])

# --------------------------------------------------------------------------- 1. import
with tab_import:
    if ss.flash:
        st.success(ss.flash)
        ss.flash = None
    st.subheader(tr("import_title"))
    st.caption(tr("import_caption"))
    st.caption(tr("import_hint"))

    dataset_root = config.ROOT / "dataset"
    manifest_path = dataset_root / "manifest.json"
    dataset_docs = []
    if manifest_path.exists():
        try:
            man = json.loads(manifest_path.read_text(encoding="utf-8"))
            dataset_docs = man.get("documents") or []
        except Exception:
            dataset_docs = []
    sample_labels = [tr("own_file")]
    sample_by_label = {}
    for d in dataset_docs:
        rel = d.get("path") or d.get("file")
        if not rel:
            continue
        label = f"{d.get('category', 'dataset')} · {Path(rel).name}"
        sample_labels.append(label)
        sample_by_label[label] = d
    pick = st.selectbox(tr("dataset"), sample_labels, key="dataset_pick")
    uploaded_doc = ss.get("uploaded_doc")
    if uploaded_doc:
        size_txt = _human_size(uploaded_doc.get("size") or len(uploaded_doc.get("data") or b""), _lang())
        filename = str(uploaded_doc.get("name") or "")
        ext = Path(filename).suffix.replace(".", "").upper() or "FILE"
        with st.container(border=True):
            left, right = st.columns([5, 1.4], vertical_alignment="center")
            with left:
                st.markdown(
                    '<div class="upload-file">'
                    '<div class="upload-file-icon">📄</div>'
                    '<div class="upload-file-text">'
                    f'<span class="upload-file-name">{html.escape(filename)}<span class="upload-ext">{html.escape(ext)}</span></span>'
                    f'<span class="upload-file-meta">{html.escape(tr("uploaded_doc"))} · {html.escape(size_txt)}</span>'
                    "</div></div>",
                    unsafe_allow_html=True,
                )
            with right:
                st.button(tr("remove_upload"), key="remove_uploaded_doc", on_click=_clear_uploaded_doc, width="stretch")
    else:
        uploaded = st.file_uploader(
            tr("upload"),
            type=[e.strip(".") for e in sorted(config.ALLOWED_EXT)],
            key=f"up{ss.uploader_key}",
            on_change=_store_uploaded_doc,
        )
        if uploaded is not None:
            _store_uploaded_doc()
            st.rerun()
    c1, c2 = st.columns(2)
    type_choice = c1.selectbox(tr("doc_type"), [tr("auto_type")] + [f"{k} : {i18n.mapped('doctype', k, _lang())}" for k in doctype.TYPES if k != "autre"])
    accept_suspect = c2.checkbox(tr("accept_injection"), help=tr("accept_injection_help"))
    force_reeval = st.checkbox(tr("force_reeval"), value=False, key="force_reeval")
    selected = sample_by_label.get(pick)
    can_run = (bool(ss.get("uploaded_doc")) or selected is not None) and (demo_mode or _provider_ready(provider)) and not ss.audit_running
    if selected:
        st.caption(selected.get("summary") or "")
        if selected.get("category") == "pieges_injections":
            st.warning(tr("injection_sample"))

    if ss.audit_running and ss.audit_box is not None:
        box = ss.audit_box
        # Traiter la fin AVANT le fragment : sinon un rerun d'application relancerait le fragment
        # alors que done est déjà vrai, sans jamais quitter l'état « Audit en cours ».
        if box.get("done"):
            ss.audit_running = False
            new = box.get("run")
            if new is None:
                ss.live_events = list(box.get("events") or [])
                st.error(box.get("error") or tr("audit_interrupted"))
            else:
                ss.run = new
                ss.live_events = new.journal.to_list()
                if new.stop_reason in ("quota_atteint", "erreur_modele", "arrete_utilisateur") and getattr(new, "checkpoint", None):
                    ss.audit_checkpoint = new.checkpoint
                else:
                    ss.audit_checkpoint = None
                if new.stop_reason == "document_trop_long" and getattr(new, "long_doc_payload", None):
                    ss.long_doc_payload = new.long_doc_payload
                else:
                    ss.long_doc_payload = None
                if new.stop_reason == "arrete_utilisateur":
                    ss.flash = tr("flash_stopped")
                elif not new.stop_reason:
                    ss.uploader_key += 1
                    ss.uploaded_doc = None
                    ss.flash = tr("flash_done")
                st.rerun()
        else:
            st.info(tr("audit_running"))
            # Le bouton reste hors du fragment : un clic provoque un rerun immédiat, sans attendre la fin de l'appel.
            if st.button(tr("stop"), type="primary"):
                if ss.cancel_event is not None:
                    ss.cancel_event.set()
                from core import llm as llm_mod
                llm_mod.request_cancel(ss.cancel_event)
                st.warning(tr("stop_asked"))

            @st.fragment(run_every=0.5)
            def _poll_audit():
                current = ss.audit_box or {}
                live_placeholder = st.empty()
                with live_placeholder.container():
                    st.markdown(tr("live_title"))
                    events = list(current.get("events") or [])
                    uniq, seen = [], set()
                    for ev in events:
                        key = ev.get("n")
                        if key in seen:
                            continue
                        seen.add(key)
                        uniq.append(ev)
                    render_reasoning(uniq[-16:], expanded_live=True)
                    started = current.get("started_at") or time.time()
                    elapsed = max(0.0, time.time() - started)
                    active_provider = current.get("provider") or "?"
                    active_model = current.get("model") or "?"
                    st.caption(tr("elapsed", elapsed=elapsed, steps=len(uniq), provider=active_provider, model=active_model))
                    if uniq:
                        st.caption(uniq[-1].get("detail") or "")
                    recent = " ".join((ev.get("detail") or "") + " " + (ev.get("title") or "") for ev in uniq[-8:]).lower()
                    if "429" in recent or "quota" in recent or "limite de débit" in recent:
                        st.warning(tr("live_429"))
                if current.get("done"):
                    _rerun_app()

            _poll_audit()

    if st.button(tr("launch"), type="primary", disabled=not can_run):
        if ss.cancel_event is not None:
            ss.cancel_event.set()
            from core import llm as llm_mod
            llm_mod.request_cancel(ss.cancel_event)
        # Automatique : ne jamais imposer le type du manifeste. Le type n'est forcé que si l'utilisateur le choisit.
        forced = None if type_choice == tr("auto_type") else type_choice.split(" : ")[0]
        uploaded_doc = ss.get("uploaded_doc")
        if uploaded_doc:
            fname, payload = uploaded_doc["name"], uploaded_doc["data"]
        else:
            rel = selected.get("path") or selected.get("file")
            fpath = dataset_root / rel
            fname, payload = Path(rel).name, fpath.read_bytes()
        cancel = threading.Event()
        box = {
            "events": [], "run": None, "error": None, "done": False,
            "started_at": time.time(),
            "provider": provider, "model": model,
        }
        runtime = config.get_runtime()
        events_lock = threading.Lock()

        def _worker():
            # Le thread ne touche jamais st.session_state : uniquement le dict partagé `box`.
            try:
                config.bind_thread_runtime(runtime)
                def _on_event(ev):
                    with events_lock:
                        box["events"].append(ev)
                box["run"] = pipeline.run_audit(
                    fname, payload, accept_suspect=accept_suspect, forced_type=forced,
                    on_event=_on_event, pii_enabled=pii_on, cancel_event=cancel,
                    long_doc_mode="ask", language=_lang(), force_reeval=force_reeval,
                )
            except Exception as e:
                box["error"] = str(e)
            finally:
                config.unbind_thread_runtime()
                box["done"] = True

        ss.run = None
        ss.audit_checkpoint = None
        ss.long_doc_payload = None
        ss.confirm_accept_all = False
        ss.live_events = []
        ss.cancel_event = cancel
        ss.audit_box = box
        ss.audit_running = True
        threading.Thread(target=_worker, daemon=True).start()
        st.rerun()
    run = ss.run
    if run:
        if run.stop_reason == "quota_atteint":
            info = getattr(run, "quota_info", None) or {}
            kind = tr("quota_hard") if info.get("hard_quota") else tr("quota_soft")
            delay = info.get("retry_after_s")
            delay_txt = tr("quota_delay", delay=delay) if delay is not None else ""
            st.error(tr(
                "quota_banner",
                provider=info.get("provider") or run.provider,
                model=info.get("model") or run.model,
                kind=kind,
                delay=delay_txt,
            ))
        elif run.stop_reason:
            st.error(i18n.mapped("stop", run.stop_reason, _lang()))
            for e in (run.upload or {}).get("errors", []):
                st.write(f"• {e}")
            if run.security.get("error"):
                err = str(run.security["error"])
                shown = err.split(" Détail : ")[0]
                if shown.startswith("PDF_SCANNED:"):
                    shown = i18n.mapped("stop", "pdf_scanned", _lang())
                elif "PDF illisible ou corrompu" in shown:
                    shown = i18n.mapped("stop", "pdf_corrupt", _lang())
                elif "PDF chiffré" in shown:
                    shown = i18n.mapped("stop", "pdf_encrypted", _lang())
                elif "DOCX illisible" in shown:
                    shown = i18n.mapped("stop", "docx_corrupt", _lang())
                elif "trop court" in shown:
                    shown = i18n.mapped("stop", "doc_too_short", _lang())
                st.error(shown)
                if " Détail : " in err or len(err) > 180:
                    with st.expander("Détail technique"):
                        st.code(err)
        if run.stop_reason in ("quota_atteint", "erreur_modele", "arrete_utilisateur") and ss.get("audit_checkpoint") and not ss.audit_running:
            cp = ss.audit_checkpoint
            done_n = len(cp.get("findings_by_id") or {})
            total_n = len(pipeline.CRITERIA)
            parts = []
            if cp.get("doctype"):
                parts.append(tr("progress_class"))
            if cp.get("extraction"):
                parts.append(tr("progress_extract"))
            parts.append(tr("progress_criteria", done=done_n, total=total_n))
            st.info(tr("progress", parts=", ".join(parts)))
            resume_disabled = (not demo_mode) and (not _provider_ready(provider))
            if st.button(
                tr("resume", provider=provider, model=model),
                type="primary",
                disabled=resume_disabled,
            ):
                cancel = threading.Event()
                box = {
                    "events": [], "run": None, "error": None, "done": False,
                    "started_at": time.time(),
                    "provider": provider, "model": model,
                }
                runtime = config.get_runtime()
                events_lock = threading.Lock()
                saved = cp

                def _resume_worker():
                    try:
                        config.bind_thread_runtime(runtime)
                        def _on_event(ev):
                            with events_lock:
                                box["events"].append(ev)
                        box["run"] = pipeline.run_audit(
                            saved.get("filename") or "document", b"",
                            checkpoint=saved, on_event=_on_event, cancel_event=cancel,
                        )
                    except Exception as e:
                        box["error"] = str(e)
                    finally:
                        config.unbind_thread_runtime()
                        box["done"] = True

                ss.run = None
                ss.live_events = []
                ss.cancel_event = cancel
                ss.audit_box = box
                ss.audit_running = True
                threading.Thread(target=_resume_worker, daemon=True).start()
                st.rerun()
        if run.stop_reason == "document_trop_long" and ss.get("long_doc_payload") and not ss.audit_running:
            info = getattr(run, "long_doc_info", None) or {}
            chars = info.get("chars") or "?"
            limit = info.get("limit") or config.MAX_TEXT_CHARS
            st.warning(tr("long_warning", chars=chars, limit=limit))
            payload = ss.long_doc_payload

            def _launch_long(mode: str):
                cancel = threading.Event()
                box = {
                    "events": [], "run": None, "error": None, "done": False,
                    "started_at": time.time(), "provider": provider, "model": model,
                }
                runtime = config.get_runtime()
                events_lock = threading.Lock()
                saved = dict(payload)

                def _long_worker():
                    try:
                        config.bind_thread_runtime(runtime)
                        def _on_event(ev):
                            with events_lock:
                                box["events"].append(ev)
                        box["run"] = pipeline.run_audit(
                            saved.get("filename") or "document",
                            saved.get("raw_bytes") or b"",
                            accept_suspect=bool(saved.get("accept_suspect")),
                            forced_type=saved.get("forced_type"),
                            pii_enabled=saved.get("pii_enabled"),
                            on_event=_on_event, cancel_event=cancel,
                            long_doc_mode=mode, language=_lang(), force_reeval=force_reeval,
                        )
                    except Exception as e:
                        box["error"] = str(e)
                    finally:
                        config.unbind_thread_runtime()
                        box["done"] = True

                ss.long_doc_payload = None
                ss.run = None
                ss.live_events = []
                ss.cancel_event = cancel
                ss.audit_box = box
                ss.audit_running = True
                threading.Thread(target=_long_worker, daemon=True).start()
                st.rerun()

            if st.button(tr("long_split"), type="primary"):
                _launch_long("split")
            if st.button(tr("long_truncate")):
                _launch_long("truncate")
        st.markdown(tr("upload_check"))
        u = run.upload or {}
        st.write(tr("upload_line", name=html.escape(str(u.get("filename") or "")), size=u.get("size", 0), kind=u.get("kind"), sha=(u.get("sha256") or "")[:16]))
        for w in u.get("warnings", []):
            st.warning(w)
        st.markdown(tr("injection_title"))
        risk = run.security["risk"]
        (st.error if risk == "élevé" else st.warning if risk in ("modéré", "faible") else st.success)(tr("risk", risk=risk))
        if run.security["signals"]:
            st.dataframe(pd.DataFrame(run.security["signals"]), hide_index=True, width="stretch")
        if run.security["llm_flags"]:
            st.warning(tr("llm_flags"))
            for fl in run.security["llm_flags"]:
                st.code(fl)
        if getattr(run, "pii", None):
            st.markdown(tr("pii_title"))
            pii = run.pii
            if pii.get("enabled"):
                st.write(tr("pii_on", total=pii.get("total", 0), counts=pii.get("counts")))
            else:
                st.warning(tr("pii_off"))
        if run.doctype:
            st.markdown(tr("doctype_title"))
            dtype = run.doctype.get("type")
            st.write(tr(
                "doctype_line",
                label=i18n.mapped("doctype", dtype, _lang()) if dtype else tr("unknown"),
                conf=float(run.doctype.get("confidence") or 0),
                method=run.doctype.get("method") or "?",
                rationale=run.doctype.get("rationale") or "",
            ))
        st.caption(tr("engine_line", provider=getattr(run, "provider", "?"), model=getattr(run, "model", "?"))
                   + (tr("engine_demo") if getattr(run, "demo", False) else ""))
        if getattr(run, "audit_duration_ms", None) is not None and not run.stop_reason:
            st.metric(tr("audit_time"), pipeline.format_audit_duration(run.audit_duration_ms, _lang()), help=tr("audit_time_help"))

# --------------------------------------------------------------------------- 2. raisonnement
with tab_reason:
    st.subheader(tr("reason_title"))
    st.caption(tr("reason_caption"))
    if ss.audit_running and ss.audit_box is not None:
        @st.fragment(run_every=0.5)
        def _live_reason_tab():
            current = ss.audit_box or {}
            render_reasoning(list(current.get("events") or []), expanded_live=True)
            if current.get("done"):
                _rerun_app()
        _live_reason_tab()
    else:
        run = ss.run
        events = (run.journal.to_list() if run else None) or ss.live_events or list((ss.audit_box or {}).get("events") or [])
        render_reasoning(events, expanded_live=False)
        if run and not run.stop_reason and getattr(run, "audit_duration_ms", None):
            st.metric(tr("audit_time"), pipeline.format_audit_duration(run.audit_duration_ms, _lang()), help=tr("audit_time_help"))

# --------------------------------------------------------------------------- 3. constats
with tab_find:
    run = ss.run
    if not run or run.stop_reason:
        st.info(tr("no_audit"))
    else:
        locked = run.workflow["status"] == "validé"
        todo = workflow.pending(run)
        m1, m2, m3, m4 = st.columns(4)
        sc = run.score
        m1.metric(tr("score_short"), f"{sc['score']} / 100" if sc.get("score") is not None else "n/a", help=sc["method"])
        m2.metric(tr("level_metric"), str(sc.get("niveau_conformite")))
        m3.metric(tr("undecided"), sc["undecided"])
        m4.metric(tr("todo_metric"), len(todo))
        st.caption(tr("audit_time") + " : " + pipeline.format_audit_duration(getattr(run, "audit_duration_ms", 0), _lang()) + " · " + tr("audit_time_note"))
        counts = (sc or {}).get("counts") or {}
        if counts:
            st.caption(tr(
                "score_detail",
                conforme=counts.get("conforme", 0),
                partiel=counts.get("partiel", 0),
                non_conforme=counts.get("non_conforme", 0),
                applicable=(sc or {}).get("applicable", 0),
                version=(sc or {}).get("scoring_version") or config.SCORING_VERSION,
            ))
            st.caption(sc.get("method") or "")
        if getattr(run, "cache_hit", False):
            st.info(tr("cache_hit"))
        if (run.security.get("risk") or "aucun") != "aucun" or run.security.get("signals"):
            st.warning(tr("injection_review"))
        if not locked and todo:
            if st.button(tr("accept_all"), key="btn_accept_all_step1"):
                ss.confirm_accept_all = True
                st.rerun()
            if ss.confirm_accept_all:
                n_indet = sum(1 for f in run.findings if f.get("status") == "indetermine")
                st.warning(tr("accept_warn", n=len(todo)))
                if run.security["risk"] in ("élevé", "modéré"):
                    st.warning(tr("accept_injection_warn"))
                if n_indet:
                    st.warning(tr("accept_indet", n=n_indet))
                c_ok, c_no = st.columns(2)
                if c_ok.button(tr("accept_confirm"), type="primary", key="btn_accept_all_step2"):
                    try:
                        workflow.accept_all_pending(run, reviewer)
                        ss.confirm_accept_all = False
                        st.rerun()
                    except workflow.WorkflowError as e:
                        st.error(str(e))
                if c_no.button(tr("cancel"), key="btn_accept_all_cancel"):
                    ss.confirm_accept_all = False
                    st.rerun()
        f1, f2, f3 = st.columns([2, 2, 1])
        lang = _lang()
        level_labels = {k: i18n.mapped("level", k, lang) for k in ICON}
        level_codes = {label: code for code, label in level_labels.items()}
        shown_levels = f1.multiselect(
            tr("severity"), list(level_labels.values()),
            default=[level_labels[k] for k in ICON if k != "aucun"],
            key=f"lv_filter_{lang}",
        )
        lv_filter = [level_codes[label] for label in shown_levels]
        status_choices = [i18n.mapped("status", s, lang) for s in config.STATUSES]
        st_filter = f2.multiselect(tr("status"), status_choices, default=status_choices, key=f"st_filter_{lang}")
        only_todo = f3.checkbox(tr("only_todo"))
        order = {k: i for i, k in enumerate(["critique", "haute", "moyenne", "faible", "à qualifier", "aucun"])}
        rows = sorted(run.findings, key=lambda f: (order.get(final_view(f)["niveau"], 9), f["criterion_id"]))
        for f in rows:
            v = final_view(f)
            shown_status = i18n.mapped("status", v["status"], _lang())
            if v["niveau"] not in lv_filter or shown_status not in st_filter + [i18n.mapped("status", "rejete", _lang())]:
                continue
            is_todo = any(t["criterion_id"] == f["criterion_id"] for t in todo)
            if only_todo and not is_todo:
                continue
            h = f["human"]
            badge = "✋" if is_todo else ("👤" if h["decision"] else "")
            extra = tr("self_corrected") if f.get("self_corrected") else ""
            title = f"{ICON.get(v['niveau'], '⬜')} {f['criterion_id']} · {f['label']} : {STATUS_ICON.get(v['status'], '')} {shown_status} · {tr('severity_word')} {i18n.mapped('level', v['niveau'], _lang())} {badge}{extra}"
            with st.expander(title, expanded=False):
                st.caption((tr("good_practice") if f["nature"] == "bonne_pratique" else tr("legal")) +
                           f" · {tr('articles_given')} : {', '.join(f['articles_provided'])}")
                st.markdown(v["justification"])
                if f.get("elements_manquants"):
                    st.markdown(tr("missing", items=" ; ".join(f["elements_manquants"])))
                if f.get("ambiguite_juridique"):
                    st.info(tr("ambiguity", text=f["ambiguite_juridique"]))
                if f["doc_quotes"]:
                    st.markdown(tr("doc_quotes"))
                    for q in f["doc_quotes"]:
                        st.markdown(f"> {q}")
                if f["law_citations"]:
                    st.markdown(tr("law_quotes"))
                    for c in f["law_citations"]:
                        a = lawindex.get(c["article"]) or {}
                        st.markdown(f"> **Art. {c['article']}** : {a.get('theme') or ''} · *{a.get('titre') or ''}*  \n> {c['quote']}")
                if f["sanctions"]:
                    st.caption(tr("sanctions", items=", ".join(f"art. {s}" for s in f["sanctions"])))
                for w in f["verification_issues"]:
                    st.warning(f"⚠ {w}")
                if f.get("correction_attempts"):
                    st.caption(tr(
                        "correction_loop", n=f["correction_attempts"],
                        extra=tr("correction_ok") if f.get("self_corrected") else tr("correction_fail"),
                    ))
                if f.get("status_proposed_by_model") and f["status_proposed_by_model"] != f["status"]:
                    st.caption(tr(
                        "model_status",
                        proposed=i18n.mapped("status", f["status_proposed_by_model"], _lang()),
                        kept=i18n.mapped("status", f["status"], _lang()),
                    ))
                if f.get("correction"):
                    st.markdown(tr("diff_title"))
                    before = (f["doc_quotes"][0] if f.get("doc_quotes") else tr("diff_empty"))
                    d1, d2 = st.columns(2)
                    with d1:
                        st.markdown(tr("before"))
                        st.markdown(f"<div class='diff-before'>{html.escape(before)}</div>", unsafe_allow_html=True)
                    with d2:
                        st.markdown(tr("after"))
                        st.markdown(f"<div class='diff-after'>{html.escape(f['correction'])}</div>", unsafe_allow_html=True)
                if h["decision"]:
                    st.caption(tr(
                        "finding_by",
                        decision=html.escape(str(h["decision"])),
                        reviewer=html.escape(str(h["reviewer"])),
                        at=html.escape(str(h["reviewed_at"])),
                        comment=(" : " + html.escape(str(h["comment"]))) if h["comment"] else "",
                    ))
                if h["correction_decision"]:
                    st.caption(tr(
                        "correction_by",
                        decision=html.escape(str(h["correction_decision"])),
                        reviewer=html.escape(str(h["correction_reviewer"] or "")),
                        comment=(" : " + html.escape(str(h["correction_comment"]))) if h["correction_comment"] else "",
                    ))
                    if h["correction_decision"] == "modifie":
                        st.info(tr("correction_kept", text=h["correction_text"]))
                if locked:
                    st.caption(tr("locked"))
                else:
                    with st.form(f"form_{f['criterion_id']}"):
                        st.markdown(tr("your_finding"))
                        choices = [tr("dash"), tr("accept"), tr("modify"), tr("reject")]
                        d1 = st.radio(tr("finding_radio"), choices, horizontal=True, key=f"d1_{f['criterion_id']}", label_visibility="collapsed")
                        status_labels = [i18n.mapped("status", s, _lang()) for s in config.STATUSES]
                        status_codes = {i18n.mapped("status", s, _lang()): s for s in config.STATUSES}
                        current_status = i18n.mapped("status", f["status"] if f["status"] in config.STATUSES else "indetermine", _lang())
                        ns_label = st.selectbox(tr("new_status"), status_labels, index=status_labels.index(current_status), key=f"ns_{f['criterion_id']}_{_lang()}")
                        ns = status_codes[ns_label]
                        nj = st.text_area(tr("new_justification"), key=f"nj_{f['criterion_id']}", height=70)
                        cm = st.text_input(tr("comment"), key=f"cm_{f['criterion_id']}")
                        d2, ct, cc = tr("dash"), "", ""
                        if f.get("correction") or f["status"] in ("ecart", "information_manquante"):
                            st.markdown(tr("your_correction"))
                            d2 = st.radio(tr("correction_radio"), [tr("dash"), tr("approve"), tr("modify"), tr("reject")], horizontal=True, key=f"d2_{f['criterion_id']}", label_visibility="collapsed")
                            ct = st.text_area(tr("correction_text"), value=f.get("correction", ""), key=f"ct_{f['criterion_id']}", height=80)
                            cc = st.text_input(tr("correction_comment"), key=f"cc_{f['criterion_id']}")
                        if st.form_submit_button(tr("save")):
                            try:
                                mp = {tr("accept"): "accepte", tr("modify"): "modifie", tr("reject"): "rejete", tr("approve"): "accepte"}
                                if d1 != tr("dash"):
                                    workflow.review_finding(run, f["criterion_id"], reviewer, mp[d1], cm, new_status=ns, new_justification=nj)
                                if d2 != tr("dash"):
                                    workflow.review_correction(run, f["criterion_id"], reviewer, mp[d2], ct, cc)
                                st.rerun()
                            except workflow.WorkflowError as e:
                                st.error(str(e))
        st.divider()
        st.subheader(tr("validation_title"))
        if locked:
            wf = run.workflow
            st.success(tr("validated_banner", by=html.escape(str(wf["validated_by"])), at=html.escape(str(wf["validated_at"])), fp=wf["report_fingerprint"][:16]))
            with st.form("reopen"):
                reason = st.text_input(tr("reopen_reason"))
                if st.form_submit_button(tr("reopen")):
                    try:
                        workflow.reopen(run, reviewer, reason)
                        st.rerun()
                    except workflow.WorkflowError as e:
                        st.error(str(e))
        else:
            if todo:
                st.warning(tr("pending", n=len(todo), items=", ".join(f"{t['criterion_id']} ({t['what']})" for t in todo)))
            else:
                st.success(tr("all_done"))
            if st.button(tr("validate"), type="primary", disabled=bool(todo)):
                try:
                    workflow.validate(run, reviewer)
                    st.rerun()
                except workflow.WorkflowError as e:
                    st.error(str(e))

# --------------------------------------------------------------------------- 4. journal
with tab_journal:
    run = ss.run
    st.subheader(tr("journal_title"))
    st.caption(tr("journal_caption"))
    if not run:
        st.info(tr("journal_empty"))
    else:
        ev = run.journal.to_list()
        col_step, col_actor = tr("col_step"), tr("col_actor")
        df = pd.DataFrame([{"#": e["n"], tr("col_time"): e["ts"], col_actor: e["actor"], col_step: e["step"], tr("col_status"): e["status"],
                            tr("col_detail"): e["detail"], tr("col_duration"): e["duration_ms"],
                            tr("col_resources"): json.dumps(e["resources"], ensure_ascii=False) if e["resources"] else ""} for e in ev])
        c1, c2 = st.columns(2)
        steps = c1.multiselect(tr("filter_steps"), sorted(df[col_step].unique()), default=sorted(df[col_step].unique()))
        actors = c2.multiselect(tr("filter_actors"), sorted(df[col_actor].unique()), default=sorted(df[col_actor].unique()))
        st.dataframe(df[df[col_step].isin(steps) & df[col_actor].isin(actors)], hide_index=True, width="stretch", height=420)
        st.download_button(tr("download_journal"), json.dumps(ev, ensure_ascii=False, indent=1).encode(), "journal_agent.json", "application/json")
        if run.metrics:
            st.markdown(tr("metrics_title"))
            m = run.metrics
            a, b, c, d = st.columns(4)
            a.metric(tr("metric_extracts"), f"{(m['extraction']['taux_extraits_verifies'] or 0):.0%}")
            b.metric(tr("metric_citations"), f"{(m['evaluation']['taux_citations_verifiees'] or 0):.0%}")
            c.metric(tr("metric_corrections"), m["evaluation"].get("auto_corrections_reussies", 0))
            d.metric(tr("audit_time"), pipeline.format_audit_duration(m["performance"].get("audit_duration_ms") or getattr(run, "audit_duration_ms", 0), _lang()), help=tr("audit_time_help"))
            with st.expander(tr("all_metrics")):
                st.json(m)

# --------------------------------------------------------------------------- 5. rapport
with tab_report:
    run = ss.run
    st.subheader(tr("report_title"))
    if not run or run.stop_reason:
        st.info(tr("no_report"))
    elif run.workflow["status"] != "validé":
        st.warning(tr("draft_warn"))
        todo = workflow.pending(run)
        st.write(tr("remaining", n=len(todo)))
        if run.score:
            st.metric(tr("provisional"), f"{run.score.get('score')} / 100")
    else:
        mdl = export.build_model(run)
        lang = _lang()
        st.success(tr("validated_export", by=html.escape(str(mdl["validated_by"])), at=html.escape(str(mdl["validated_at"]))))
        s = mdl["score"]
        k1, k2, k3 = st.columns(3)
        k1.metric(tr("score"), f"{s['score']} / 100")
        k2.metric(tr("level"), str(s.get("niveau_conformite")))
        k3.metric(tr("points"), len(mdl["todo"]))
        st.metric(tr("audit_time"), pipeline.format_audit_duration(mdl.get("audit_duration_ms") or 0, _lang()), help=tr("audit_time_help"))
        if s.get("score") is not None:
            st.progress(min(1.0, max(0.0, float(s["score"]) / 100)))
        from core.report import all_items, decision_label, status_label
        st.markdown(f"**{tr('summary_table')}**")
        st.dataframe(
            pd.DataFrame([
                {
                    "Code": item["id"],
                    "Critère": item["label"],
                    "Verdict": status_label(item["status"], lang),
                    "Gravité": item.get("niveau"),
                    "Contrôle": f"{decision_label((item.get('human') or {}).get('decision'), lang)} {(item.get('human') or {}).get('reviewer') or ''}".strip(),
                }
                for item in all_items(mdl)
            ]),
            hide_index=True,
            width="stretch",
        )
        cols = st.columns(len(export.FORMATS))

        def log_export(fmt):
            run.journal.add("export", f"Export {fmt.upper()} téléchargé après validation par {run.workflow['validated_by']}.",
                            actor=f"humain:{run.workflow['validated_by']}", resources={"format": fmt})
        for col, (fmt, (name, mime)) in zip(cols, export.FORMATS.items()):
            data, fname, _ = export.export(run, fmt, log=False, lang=lang)
            label = tr("download_html") if fmt == "html" else f"⬇ {name}"
            col.download_button(label, data, fname, mime, on_click=log_export, args=(fmt,), width="stretch")
        st.caption(tr("export_caption"))
        with st.expander(tr("preview"), expanded=True):
            st.html(export.to_html(mdl, lang))

# --------------------------------------------------------------------------- 6. loi
with tab_law:
    st.subheader(tr("law_title"))
    st.caption(tr("law_caption", source=lawindex.LAW_SOURCE))
    q1, q2 = st.columns([3, 2])
    query = q1.text_input(tr("search"))
    theme = q2.selectbox(tr("theme"), [tr("all_themes")] + lawindex.themes())
    arts = lawindex.search(query, None if theme == tr("all_themes") else theme)
    st.dataframe(pd.DataFrame([{tr("col_article"): a["numero"], tr("col_theme"): a["theme"], tr("col_title"): a["titre"]} for a in arts]), hide_index=True, width="stretch", height=240)
    if arts:
        pick = st.selectbox(tr("show_article"), [a["numero"] for a in arts], format_func=lambda n: f"Art. {n} : {lawindex.get(n)['theme']}")
        a = lawindex.get(pick)
        st.markdown(tr("article_line", n=a["numero"], theme=a["theme"], title=a["titre"]))
        st.write(a["texte"])
