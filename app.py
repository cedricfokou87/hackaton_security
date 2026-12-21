"""Interface Streamlit — Agent d'audit de conformité (loi camerounaise n° 2024/017).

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

from core import config, doctype, export, lawindex, pipeline, workflow
from core.pipeline import final_view

st.set_page_config(page_title="Conformité 2024/017 — Agent d'audit", page_icon="⚖️", layout="wide")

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
div[data-testid="stSidebar"] { background: #f3f0e8; }
</style>
""", unsafe_allow_html=True)

ss = st.session_state
ss.setdefault("run", None)
ss.setdefault("uploader_key", 0)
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

ICON = {"critique": "🟥", "haute": "🟧", "moyenne": "🟨", "faible": "🟩", "à qualifier": "⬜", "aucun": "✅"}
STATUS_ICON = {"conforme": "✅", "ecart": "❌", "information_manquante": "❓", "indetermine": "⚖️", "non_applicable": "➖", "rejete": "🚫"}
STOP_MSG = {
    "upload_refuse": "Upload refusé par les contrôles de sécurité.",
    "document_illisible": "Document illisible.",
    "injection_suspecte": "Analyse suspendue : le document contient des motifs d'injection de prompt (voir ci-dessous).",
    "hors_perimetre": "Document hors périmètre ou type incertain : choisissez le type manuellement.",
    "erreur_modele": "Erreur lors de l'appel au modèle.",
    "arrete_utilisateur": "Audit arrêté par l'utilisateur.",
    "quota_atteint": "Capacité d'usage (quota) du modèle atteinte.",
    "document_trop_long": "Document très long : choisissez le mode de traitement avant de lancer l'analyse.",
}
STEP_LABEL = {
    "upload": "Vérification de l'upload",
    "ingestion": "Lecture du document en mémoire",
    "securite": "Détection d'injections de prompt",
    "pii": "Pseudonymisation des données personnelles",
    "type_document": "Classification du document",
    "extraction": "Extraction JSON",
    "outil": "Appel d'outil / modèle",
    "evaluation": "Évaluation critère par critère",
    "verification": "Vérification des citations",
    "recherche": "Consultation de la loi indexée",
    "correction": "Auto-correction des citations",
    "retry": "Réessai du modèle",
    "score": "Score et métriques",
    "purge": "Purge mémoire",
    "etat": "État du rapport",
    "reprise": "Reprise de l'audit",
    "revue_humaine": "Contrôle humain",
    "validation": "Validation",
    "export": "Export",
    "erreur": "Erreur",
}
run = ss.run


def _rerun_app():
    """Relance toute l'application, y compris depuis un fragment Streamlit."""
    try:
        st.rerun(scope="app")
    except TypeError:
        st.rerun()


def reset_session():
    if ss.get("cancel_event") is not None:
        ss.cancel_event.set()
    ss.run = None
    ss.audit_checkpoint = None
    ss.long_doc_payload = None
    ss.uploader_key += 1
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
    config.set_runtime(provider=None, model=None, demo=None, pii=True, api_key="", base_url="")


def _status_badge(status: str) -> str:
    cls = {"ok": "b-ok", "alerte": "b-warn", "erreur": "b-bad", "refus": "b-bad"}.get(status, "b-muted")
    return f'<span class="badge {cls}">{html.escape(status)}</span>'


def render_reasoning(events: list[dict], expanded_live: bool = False):
    """Panneau de raisonnement : blocs dépliables façon « étapes de réflexion »."""
    if not events:
        st.info("Le raisonnement de l'agent s'affichera ici pendant et après l'audit.")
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
        title = STEP_LABEL.get(key, last.get("title") or key)
        badge = last.get("status") or "ok"
        label = f"{title}  ·  {badge}  ·  {dur} ms  ·  {len(evs)} événement(s)"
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
                        st.caption("Articles consultés")
                        for p in passages:
                            st.markdown(f"> **Art. {p.get('article')}** — {p.get('passage')}")
                    with st.popover("Détails techniques"):
                        st.json(res)


# --------------------------------------------------------------------------- barre latérale
with st.sidebar:
    st.markdown("### ⚖️ Conformité 2024/017")
    st.caption(lawindex.LAW_NAME)
    reviewer = st.text_input("Relecteur (obligatoire pour valider)", key="reviewer", placeholder="Prénom Nom")

    st.markdown("#### Moteur d'analyse")
    demo_default = config.detect_provider() == "demo" or not any(
        config.provider_has_key(p) for p in ("anthropic", "openai", "gemini", "groq", "xai", "openrouter")
    )
    demo_mode = st.toggle("Mode Démo (sans clé API)", value=demo_default, key="demo_mode_toggle",
                          help="Exécute le vrai pipeline (contrôles, PII, citations, auto-correction) sans appeler d'API.")
    provider_ids = ["anthropic", "openai", "gemini", "groq", "xai", "openrouter", "custom"]
    provider_labels = {k: config.PROVIDERS[k]["label"] for k in provider_ids}
    base_url = ""
    if demo_mode:
        provider = "demo"
        model = "moteur-demo"
        st.success("Mode Démo actif : aucune donnée n'est envoyée à un fournisseur externe.")
    else:
        provider = st.selectbox("Fournisseur", provider_ids, key="provider_select", format_func=lambda k: provider_labels[k] + (
            "" if config.provider_has_key(k) else " — clé absente"))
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
                "URL de base (OpenAI-compatible)",
                value=config.base_url_for("custom") or "http://localhost:11434/v1",
                key="custom_base_url",
                help="DeepSeek : https://api.deepseek.com/v1 · Mistral : https://api.mistral.ai/v1 · Ollama : http://localhost:11434/v1 · LM Studio : http://localhost:1234/v1",
            )
            model = st.text_input(
                "Nom du modèle",
                value=config.PROVIDERS["custom"]["default_model"] or "llama3.1",
                key="custom_model_name",
                help="Exemples : llama3.1, deepseek-chat, mistral-small-latest.",
            )
        else:
            models = list(config.PROVIDERS[provider]["models"])
            env_model = config.PROVIDERS[provider]["default_model"]
            if env_model and env_model not in models:
                models = [env_model] + models
            idx = models.index(env_model) if env_model in models else 0
            model = st.selectbox("Modèle", models, index=idx, key=f"model_select_{provider}") if models else env_model
            if provider in {"xai", "openrouter"}:
                custom_model = st.text_input(
                    "Identifiant de modèle personnalisé (optionnel)",
                    key=f"custom_model_{provider}",
                    help="Laissez vide pour utiliser le modèle choisi ci-dessus.",
                )
                if (custom_model or "").strip():
                    model = custom_model.strip()
            base_url = config.base_url_for(provider) or ""
        key_widget = f"api_key_input_{provider}"
        key_label = (
            "Clé API (optionnelle pour Ollama local)"
            if provider == "custom"
            else f"Clé API {provider_labels[provider]} ({key_names[provider]})"
        )
        typed = st.text_input(
            key_label,
            type="password",
            key=key_widget,
            help="Conservée uniquement dans la mémoire de cette session. Jamais écrite sur disque.",
        )
        if st.button("Effacer la clé", width="stretch"):
            ss[key_widget] = ""
            ss.api_keys[provider] = ""
            ss.api_key_session = ""
            config.set_runtime(api_key="")
            st.rerun()
        ss.api_keys[provider] = typed or ""
        ss.api_key_session = ss.api_keys.get(provider) or ""
        if provider != "custom" and not (ss.api_key_session or config.provider_has_key(provider)):
            st.warning(f"Clé absente pour {provider_labels[provider]}. Saisissez-la ci-dessus ou activez le Mode Démo.")
        if provider == "custom" and not (base_url or "").strip():
            st.warning("Indiquez l'URL de base du serveur compatible OpenAI.")
    pii_on = st.toggle("Pseudonymiser les données personnelles avant l'envoi au modèle", value=True, key="pii_toggle",
                       help="E-mails, téléphones camerounais, identifiants, cartes et noms détectables. Table en mémoire uniquement.")
    config.set_runtime(
        provider=provider, model=model, demo=demo_mode, pii=pii_on,
        api_key="" if demo_mode else (ss.api_key_session or ""),
        base_url="" if demo_mode or provider != "custom" else (base_url or ""),
    )

    st.caption(f"Fournisseur : `{provider}` · modèle `{model}` · prompts {config.PROMPT_VERSION}")
    rate = getattr(run, "rate_limit", None) or {}
    if rate:
        req = rate.get("x-ratelimit-remaining-requests")
        req_lim = rate.get("x-ratelimit-limit-requests")
        tok = rate.get("x-ratelimit-remaining-tokens")
        bits = []
        if req is not None and req_lim is not None:
            bits.append(f"{req}/{req_lim} requêtes")
        elif req is not None:
            bits.append(f"{req} requêtes restantes")
        if tok is not None:
            bits.append(f"{tok} jetons")
        if bits:
            st.caption("Quota API restant : " + " · ".join(bits))
    if run and not run.stop_reason:
        wf = run.workflow
        st.divider()
        st.markdown(f"**État du rapport : {'🟢 VALIDÉ' if wf['status'] == 'validé' else '🟠 BROUILLON'}**")
        if wf["status"] == "validé":
            st.caption(f"Validé par {wf['validated_by']} le {wf['validated_at']}")
        sc = run.score
        st.metric("Score global de conformité", f"{sc['score']} / 100" if sc.get("score") is not None else "n/a",
                  help=sc.get("method"))
        st.caption(f"Fourchette avec indéterminés : {sc.get('min')} – {sc.get('max')}")
    st.divider()
    st.button("🗑️ Effacer la session", on_click=reset_session, width="stretch",
              help="Supprime immédiatement document, constats et journal de la mémoire.")
    st.caption("🔒 Document jamais écrit sur disque, texte purgé après l'audit, tout est supprimé en fin de session. "
               "En Mode Démo, aucun texte n'est envoyé à une API. Sinon, le texte (éventuellement pseudonymisé) est transmis au fournisseur choisi.")

st.markdown("""
<div class="hero">
  <h1>Agent d'audit — loi n° 2024/017</h1>
  <p>Analyse sourcée d'une fiche de registre, d'un formulaire ou d'une politique de confidentialité.
  Chaque citation est vérifiée par le code. Un humain valide avant tout export.</p>
</div>
""", unsafe_allow_html=True)

tab_import, tab_reason, tab_find, tab_journal, tab_report, tab_law = st.tabs(
    ["1 · Import & contrôles", "2 · Raisonnement en temps réel", "3 · Constats & validation",
     "4 · Journal & traçabilité", "5 · Rapport & export", "6 · Loi indexée"])

# --------------------------------------------------------------------------- 1. import
with tab_import:
    if ss.flash:
        st.success(ss.flash)
        ss.flash = None
    st.subheader("Importer un document à auditer")
    st.caption("Fiche de registre, formulaire de collecte ou politique de confidentialité — PDF (texte), DOCX, TXT, MD · 10 Mo max.")
    st.caption("Astuce jury : sans clé API, laissez le Mode Démo activé, choisissez un document du jeu de test ou importez le vôtre.")

    dataset_root = config.ROOT / "dataset"
    manifest_path = dataset_root / "manifest.json"
    dataset_docs = []
    if manifest_path.exists():
        try:
            man = json.loads(manifest_path.read_text(encoding="utf-8"))
            dataset_docs = man.get("documents") or []
        except Exception:
            dataset_docs = []
    sample_labels = ["— Importer mon propre fichier —"]
    sample_by_label = {}
    for d in dataset_docs:
        rel = d.get("path") or d.get("file")
        if not rel:
            continue
        label = f"{d.get('category', 'dataset')} · {Path(rel).name}"
        sample_labels.append(label)
        sample_by_label[label] = d
    pick = st.selectbox("Document du jeu de test (dataset/)", sample_labels, key="dataset_pick")
    up = st.file_uploader("Ou importer un document", type=[e.strip(".") for e in sorted(config.ALLOWED_EXT)], key=f"up{ss.uploader_key}")
    c1, c2 = st.columns(2)
    type_choice = c1.selectbox("Type de document", ["Automatique"] + [f"{k} — {v}" for k, v in doctype.TYPES.items() if k != "autre"])
    accept_suspect = c2.checkbox("Analyser même si une injection de prompt est suspectée",
                                 help="Le contenu suspect sera traité comme une donnée, signalé dans le rapport et soumis au contrôle humain.")
    selected = sample_by_label.get(pick)
    can_run = (up is not None or selected is not None) and (demo_mode or config.provider_has_key(provider)) and not ss.audit_running
    if selected:
        st.caption(selected.get("summary") or "")
        if selected.get("category") == "pieges_injections":
            st.warning("Ce document du jeu de test contient un piège d'injection. Cochez la confirmation ci-dessus pour poursuivre l'audit après le signalement.")

    if ss.audit_running and ss.audit_box is not None:
        box = ss.audit_box
        # Traiter la fin AVANT le fragment : sinon un rerun d'application relancerait le fragment
        # alors que done est déjà vrai, sans jamais quitter l'état « Audit en cours ».
        if box.get("done"):
            ss.audit_running = False
            new = box.get("run")
            if new is None:
                ss.live_events = list(box.get("events") or [])
                st.error(box.get("error") or "Audit interrompu.")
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
                    ss.flash = "Audit arrêté par l'utilisateur. Les étapes déjà journalisées sont conservées."
                elif not new.stop_reason:
                    ss.uploader_key += 1
                    ss.flash = "Audit terminé. Le fichier a été retiré du sélecteur : le texte n'est plus conservé. Rapport à l'état BROUILLON : passez à l'onglet « Constats & validation »."
                st.rerun()
        else:
            st.info("Audit en cours. Vous pouvez l'arrêter à tout moment.")
            # Le bouton reste hors du fragment : un clic provoque un rerun immédiat, sans attendre la fin de l'appel.
            if st.button("⏹ Arrêter la réflexion", type="primary"):
                if ss.cancel_event is not None:
                    ss.cancel_event.set()
                from core import llm as llm_mod
                llm_mod.request_cancel(ss.cancel_event)
                st.warning("Arrêt demandé. L'appel en cours est interrompu.")

            @st.fragment(run_every=0.5)
            def _poll_audit():
                current = ss.audit_box or {}
                live_placeholder = st.empty()
                with live_placeholder.container():
                    st.markdown("##### Raisonnement de l'agent en temps réel")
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
                    st.caption(
                        f"⏱ En cours depuis {elapsed:.0f} s — {len(uniq)} étape(s) journalisée(s)… "
                        f"Moteur : {active_provider} ({active_model})"
                    )
                    if uniq:
                        st.caption(uniq[-1].get("detail") or "")
                    recent = " ".join((ev.get("detail") or "") + " " + (ev.get("title") or "") for ev in uniq[-8:]).lower()
                    if "429" in recent or "quota" in recent or "limite de débit" in recent:
                        st.warning("⚠ Limite d'usage (429) signalée par le fournisseur — bascule ou arrêt automatique en cours…")
                if current.get("done"):
                    _rerun_app()

            _poll_audit()

    if st.button("▶ Lancer l'audit", type="primary", disabled=not can_run):
        if ss.cancel_event is not None:
            ss.cancel_event.set()
            from core import llm as llm_mod
            llm_mod.request_cancel(ss.cancel_event)
        # Automatique : ne jamais imposer le type du manifeste. Le type n'est forcé que si l'utilisateur le choisit.
        forced = None if type_choice == "Automatique" else type_choice.split(" — ")[0]
        if up is not None:
            fname, payload = up.name, up.getvalue()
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
                    long_doc_mode="ask",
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
            kind = "quota journalier ou crédit épuisé" if info.get("hard_quota") else "limite de débit"
            delay = info.get("retry_after_s")
            delay_txt = f" Réessayez dans ~{delay} s." if delay is not None else ""
            st.error(
                f"Capacité d'usage atteinte pour {info.get('provider') or run.provider} "
                f"({info.get('model') or run.model}) : {kind}.{delay_txt} "
                "Changez de modèle ou de fournisseur dans la barre latérale (Groq, xAI, OpenRouter) "
                "ou activez le Mode Démo pour continuer sans attendre."
            )
        elif run.stop_reason:
            st.error(STOP_MSG.get(run.stop_reason, run.stop_reason))
            for e in (run.upload or {}).get("errors", []):
                st.write(f"• {e}")
            if run.security.get("error"):
                err = str(run.security["error"])
                st.error(err.split(" Détail : ")[0])
                if " Détail : " in err or len(err) > 180:
                    with st.expander("Détail technique"):
                        st.code(err)
        if run.stop_reason in ("quota_atteint", "erreur_modele", "arrete_utilisateur") and ss.get("audit_checkpoint") and not ss.audit_running:
            cp = ss.audit_checkpoint
            done_n = len(cp.get("findings_by_id") or {})
            total_n = len(pipeline.CRITERIA)
            parts = []
            if cp.get("doctype"):
                parts.append("classification ✓")
            if cp.get("extraction"):
                parts.append("extraction ✓")
            parts.append(f"{done_n}/{total_n} critères évalués")
            st.info("Progression conservée en mémoire : " + ", ".join(parts))
            resume_disabled = (not demo_mode) and (not config.provider_has_key(provider))
            if st.button(
                f"▶ Reprendre l'audit avec le moteur actuel ({provider} · {model})",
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
            st.warning(
                f"Ce document fait {chars} caractères, au-delà de la limite de {limit}. "
                "Une analyse en 2 passes découpe le texte en deux parties qui se recouvrent, "
                "pour ne manquer aucune clause (environ deux fois plus d'appels au modèle qu'une passe unique). "
                "La troncature n'analyse que le début du document."
            )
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
                            long_doc_mode=mode,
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

            if st.button("📑 Confirmer : analyser en 2 passes (document complet)", type="primary"):
                _launch_long("split")
            if st.button("✂️ Tronquer à la limite (1 passe rapide)"):
                _launch_long("truncate")
        st.markdown("#### Vérification de l'upload")
        u = run.upload or {}
        st.write(f"**{html.escape(str(u.get('filename') or ''))}** · {u.get('size', 0):,} octets · type détecté : {u.get('kind')} · SHA-256 `{(u.get('sha256') or '')[:16]}…`")
        for w in u.get("warnings", []):
            st.warning(w)
        st.markdown("#### Protection contre les injections de prompt")
        risk = run.security["risk"]
        (st.error if risk == "élevé" else st.warning if risk in ("modéré", "faible") else st.success)(f"Risque détecté : {risk}")
        if run.security["signals"]:
            st.dataframe(pd.DataFrame(run.security["signals"]), hide_index=True, width="stretch")
        if run.security["llm_flags"]:
            st.warning("Le modèle a lui-même signalé ces passages comme des tentatives de manipulation :")
            for fl in run.security["llm_flags"]:
                st.code(fl)
        if getattr(run, "pii", None):
            st.markdown("#### Pseudonymisation")
            pii = run.pii
            if pii.get("enabled"):
                st.write(f"{pii.get('total', 0)} occurrence(s) masquée(s) avant analyse. Compteurs : `{pii.get('counts')}`")
            else:
                st.warning("Pseudonymisation désactivée pour cet audit.")
        if run.doctype:
            st.markdown("#### Type de document identifié")
            st.write(f"**{doctype.TYPES.get(run.doctype.get('type'), run.doctype.get('type') or 'inconnu')}** — confiance {float(run.doctype.get('confidence') or 0):.0%} ({run.doctype.get('method') or '?'}). {run.doctype.get('rationale') or ''}")
        st.caption(f"Moteur : {getattr(run, 'provider', '?')} · {getattr(run, 'model', '?')}"
                   + (" · Mode Démo" if getattr(run, "demo", False) else ""))

# --------------------------------------------------------------------------- 2. raisonnement
with tab_reason:
    st.subheader("Raisonnement de l'agent en temps réel")
    st.caption("Chaque étape, outil, recherche dans la loi, réessai et auto-correction est journalisé avec horodatage, acteur et durée.")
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

# --------------------------------------------------------------------------- 3. constats
with tab_find:
    run = ss.run
    if not run or run.stop_reason:
        st.info("Aucun audit disponible. Importez un document dans l'onglet 1.")
    else:
        locked = run.workflow["status"] == "validé"
        todo = workflow.pending(run)
        m1, m2, m3, m4 = st.columns(4)
        sc = run.score
        m1.metric("Score global", f"{sc['score']} / 100" if sc.get("score") is not None else "n/a", help=sc["method"])
        m2.metric("Niveau de conformité", str(sc.get("niveau_conformite")))
        m3.metric("Indéterminés", sc["undecided"])
        m4.metric("À traiter avant validation", len(todo))
        if run.security["risk"] in ("élevé", "modéré"):
            st.warning("⚠ Ce document contient des motifs d'injection de prompt : relisez chaque constat avec attention.")
        if not locked and todo:
            if st.button("⚡ Tout accepter en une fois", key="btn_accept_all_step1"):
                ss.confirm_accept_all = True
                st.rerun()
            if ss.confirm_accept_all:
                n_indet = sum(1 for f in run.findings if f.get("status") == "indetermine")
                st.warning(
                    f"{len(todo)} élément(s) en attente seront acceptés d'un coup. "
                    "Cette acceptation groupée engage la responsabilité du relecteur, sans relecture individuelle de chaque constat."
                )
                if run.security["risk"] in ("élevé", "modéré"):
                    st.warning("⚠ Risque d'injection de prompt : vérifiez le document avant de tout accepter.")
                if n_indet:
                    st.warning(f"{n_indet} constat(s) restent indéterminés : une acceptation groupée ne les tranche pas à votre place.")
                c_ok, c_no = st.columns(2)
                if c_ok.button("✅ Confirmer et tout accepter", type="primary", key="btn_accept_all_step2"):
                    try:
                        workflow.accept_all_pending(run, reviewer)
                        ss.confirm_accept_all = False
                        st.rerun()
                    except workflow.WorkflowError as e:
                        st.error(str(e))
                if c_no.button("Annuler", key="btn_accept_all_cancel"):
                    ss.confirm_accept_all = False
                    st.rerun()
        f1, f2, f3 = st.columns([2, 2, 1])
        lv_filter = f1.multiselect("Gravité", list(ICON), default=[k for k in ICON if k != "aucun"])
        st_filter = f2.multiselect("Statut", [config.STATUS_LABEL[s] for s in config.STATUSES], default=[config.STATUS_LABEL[s] for s in config.STATUSES])
        only_todo = f3.checkbox("Seulement à traiter")
        order = {k: i for i, k in enumerate(["critique", "haute", "moyenne", "faible", "à qualifier", "aucun"])}
        rows = sorted(run.findings, key=lambda f: (order.get(final_view(f)["niveau"], 9), f["criterion_id"]))
        for f in rows:
            v = final_view(f)
            if v["niveau"] not in lv_filter or config.STATUS_LABEL.get(v["status"], v["status"]) not in st_filter + [config.STATUS_LABEL["rejete"]]:
                continue
            is_todo = any(t["criterion_id"] == f["criterion_id"] for t in todo)
            if only_todo and not is_todo:
                continue
            h = f["human"]
            badge = "✋" if is_todo else ("👤" if h["decision"] else "")
            extra = " · auto-corrigé" if f.get("self_corrected") else ""
            title = f"{ICON.get(v['niveau'], '⬜')} {f['criterion_id']} · {f['label']} — {STATUS_ICON.get(v['status'], '')} {config.STATUS_LABEL.get(v['status'], v['status'])} · gravité {v['niveau']} {badge}{extra}"
            with st.expander(title, expanded=False):
                st.caption(("Bonne pratique (non contraignant)" if f["nature"] == "bonne_pratique" else "Exigence légale") +
                           f" · articles fournis à l'agent : {', '.join(f['articles_provided'])}")
                st.markdown(v["justification"])
                if f.get("elements_manquants"):
                    st.markdown("**Éléments manquants :** " + " ; ".join(f["elements_manquants"]))
                if f.get("ambiguite_juridique"):
                    st.info(f"Point juridique ambigu : {f['ambiguite_juridique']}")
                if f["doc_quotes"]:
                    st.markdown("**Passage(s) exact(s) du document**")
                    for q in f["doc_quotes"]:
                        st.markdown(f"> {q}")
                if f["law_citations"]:
                    st.markdown("**Source(s) légale(s) vérifiée(s) par le code**")
                    for c in f["law_citations"]:
                        a = lawindex.get(c["article"]) or {}
                        st.markdown(f"> **Art. {c['article']}** — {a.get('theme') or ''} · *{a.get('titre') or ''}*  \n> {c['quote']}")
                if f["sanctions"]:
                    st.caption("Exposition aux sanctions : " + ", ".join(f"art. {s}" for s in f["sanctions"]))
                for w in f["verification_issues"]:
                    st.warning(f"⚠ {w}")
                if f.get("correction_attempts"):
                    st.caption(f"Boucle d'auto-correction : {f['correction_attempts']} tentative(s)"
                               + (" · réussie" if f.get("self_corrected") else " · repli éventuel en indéterminé"))
                if f.get("status_proposed_by_model") and f["status_proposed_by_model"] != f["status"]:
                    st.caption(f"Le modèle proposait « {config.STATUS_LABEL.get(f['status_proposed_by_model'], f['status_proposed_by_model'])} » ; statut retenu : « {config.STATUS_LABEL.get(f['status'], f['status'])} ».")
                if f.get("correction"):
                    st.markdown("**Aperçu avant / après de la correction proposée**")
                    before = (f["doc_quotes"][0] if f.get("doc_quotes") else "*(aucun passage actuel — information manquante dans le document)*")
                    d1, d2 = st.columns(2)
                    with d1:
                        st.markdown("Avant — texte actuel")
                        st.markdown(f"<div class='diff-before'>{html.escape(before)}</div>", unsafe_allow_html=True)
                    with d2:
                        st.markdown("Après — correction proposée")
                        st.markdown(f"<div class='diff-after'>{html.escape(f['correction'])}</div>", unsafe_allow_html=True)
                if h["decision"]:
                    st.caption(
                        f"👤 Constat {html.escape(str(h['decision']))} par {html.escape(str(h['reviewer']))} le {html.escape(str(h['reviewed_at']))}"
                        + (f" — {html.escape(str(h['comment']))}" if h["comment"] else "")
                    )
                if h["correction_decision"]:
                    st.caption(f"👤 Correction {h['correction_decision']} par {h['correction_reviewer']}" +
                               (f" — {h['correction_comment']}" if h["correction_comment"] else ""))
                    if h["correction_decision"] == "modifie":
                        st.info(f"Correction retenue : {h['correction_text']}")
                if locked:
                    st.caption("🔒 Rapport validé : verrouillé.")
                else:
                    with st.form(f"form_{f['criterion_id']}"):
                        st.markdown("**Votre décision sur le constat**")
                        d1 = st.radio("Constat", ["—", "Accepter", "Modifier", "Rejeter"], horizontal=True, key=f"d1_{f['criterion_id']}", label_visibility="collapsed")
                        ns = st.selectbox("Nouveau statut (si « Modifier »)", config.STATUSES, index=config.STATUSES.index(f["status"]) if f["status"] in config.STATUSES else 0, format_func=config.STATUS_LABEL.get, key=f"ns_{f['criterion_id']}")
                        nj = st.text_area("Justification modifiée (si « Modifier », optionnel)", key=f"nj_{f['criterion_id']}", height=70)
                        cm = st.text_input("Commentaire / motif (obligatoire pour Modifier et Rejeter)", key=f"cm_{f['criterion_id']}")
                        d2, ct, cc = "—", "", ""
                        if f.get("correction") or f["status"] in ("ecart", "information_manquante"):
                            st.markdown("**Votre décision sur la correction proposée**")
                            d2 = st.radio("Correction", ["—", "Approuver", "Modifier", "Rejeter"], horizontal=True, key=f"d2_{f['criterion_id']}", label_visibility="collapsed")
                            ct = st.text_area("Texte de la correction (si « Modifier »)", value=f.get("correction", ""), key=f"ct_{f['criterion_id']}", height=80)
                            cc = st.text_input("Motif / commentaire sur la correction", key=f"cc_{f['criterion_id']}")
                        if st.form_submit_button("Enregistrer"):
                            try:
                                mp = {"Accepter": "accepte", "Modifier": "modifie", "Rejeter": "rejete", "Approuver": "accepte"}
                                if d1 != "—":
                                    workflow.review_finding(run, f["criterion_id"], reviewer, mp[d1], cm, new_status=ns, new_justification=nj)
                                if d2 != "—":
                                    workflow.review_correction(run, f["criterion_id"], reviewer, mp[d2], ct, cc)
                                st.rerun()
                            except workflow.WorkflowError as e:
                                st.error(str(e))
        st.divider()
        st.subheader("Validation du rapport")
        if locked:
            wf = run.workflow
            st.success(f"Rapport VALIDÉ par {wf['validated_by']} le {wf['validated_at']} · empreinte {wf['report_fingerprint'][:16]}…")
            with st.form("reopen"):
                reason = st.text_input("Motif de réouverture")
                if st.form_submit_button("Rouvrir en brouillon"):
                    try:
                        workflow.reopen(run, reviewer, reason)
                        st.rerun()
                    except workflow.WorkflowError as e:
                        st.error(str(e))
        else:
            if todo:
                st.warning(f"{len(todo)} élément(s) à traiter : " + ", ".join(f"{t['criterion_id']} ({t['what']})" for t in todo))
            else:
                st.success("Tous les éléments obligatoires sont traités.")
            if st.button("✅ Valider le rapport (BROUILLON → VALIDÉ)", type="primary", disabled=bool(todo)):
                try:
                    workflow.validate(run, reviewer)
                    st.rerun()
                except workflow.WorkflowError as e:
                    st.error(str(e))

# --------------------------------------------------------------------------- 4. journal
with tab_journal:
    run = ss.run
    st.subheader("Journal & traçabilité")
    st.caption("Chaque étape, les ressources utilisées (articles, champs, modèle, empreinte du prompt) et chaque décision humaine, horodatées (UTC). "
               "L'agent n'est pas une boîte noire. Aucune donnée personnelle brute n'est journalisée.")
    if not run:
        st.info("Le journal apparaîtra après un audit.")
    else:
        ev = run.journal.to_list()
        df = pd.DataFrame([{"#": e["n"], "Horodatage (UTC)": e["ts"], "Acteur": e["actor"], "Étape": e["step"], "Statut": e["status"],
                            "Détail": e["detail"], "Durée (ms)": e["duration_ms"],
                            "Ressources": json.dumps(e["resources"], ensure_ascii=False) if e["resources"] else ""} for e in ev])
        c1, c2 = st.columns(2)
        steps = c1.multiselect("Étapes", sorted(df["Étape"].unique()), default=sorted(df["Étape"].unique()))
        actors = c2.multiselect("Acteurs", sorted(df["Acteur"].unique()), default=sorted(df["Acteur"].unique()))
        st.dataframe(df[df["Étape"].isin(steps) & df["Acteur"].isin(actors)], hide_index=True, width="stretch", height=420)
        st.download_button("Télécharger le journal (JSON)", json.dumps(ev, ensure_ascii=False, indent=1).encode(), "journal_agent.json", "application/json")
        if run.metrics:
            st.markdown("#### Métriques d'évaluation")
            m = run.metrics
            a, b, c, d = st.columns(4)
            a.metric("Extraits vérifiés", f"{(m['extraction']['taux_extraits_verifies'] or 0):.0%}")
            b.metric("Citations vérifiées", f"{(m['evaluation']['taux_citations_verifiees'] or 0):.0%}")
            c.metric("Auto-corrections réussies", m["evaluation"].get("auto_corrections_reussies", 0))
            d.metric("Durée totale", f"{m['performance']['duree_totale_ms'] / 1000:.1f} s")
            with st.expander("Toutes les métriques"):
                st.json(m)

# --------------------------------------------------------------------------- 5. rapport
with tab_report:
    run = ss.run
    st.subheader("Rapport et export")
    if not run or run.stop_reason:
        st.info("Aucun audit disponible.")
    elif run.workflow["status"] != "validé":
        st.warning("🟠 Rapport à l'état BROUILLON : la génération du rapport et l'export sont bloqués jusqu'à la validation par un humain.")
        todo = workflow.pending(run)
        st.write(f"Éléments restant à traiter : **{len(todo)}**")
        if run.score:
            st.metric("Score provisoire (brouillon)", f"{run.score.get('score')} / 100")
    else:
        mdl = export.build_model(run)
        st.success(f"Rapport VALIDÉ par {html.escape(str(mdl['validated_by']))} le {html.escape(str(mdl['validated_at']))}")
        s = mdl["score"]
        k1, k2, k3 = st.columns(3)
        k1.metric("Score", f"{s['score']} / 100")
        k2.metric("Niveau", str(s.get("niveau_conformite")))
        k3.metric("Points à traiter", len(mdl["todo"]))
        cols = st.columns(len(export.FORMATS))

        def log_export(fmt):
            run.journal.add("export", f"Export {fmt.upper()} téléchargé après validation par {run.workflow['validated_by']}.",
                            actor=f"humain:{run.workflow['validated_by']}", resources={"format": fmt})
        for col, (fmt, (name, mime)) in zip(cols, export.FORMATS.items()):
            data, fname, _ = export.export(run, fmt, log=False)
            col.download_button(f"⬇ {name}", data, fname, mime, on_click=log_export, args=(fmt,), width="stretch")
        st.caption("Les exports sont générés à la demande depuis la mémoire de la session : téléchargez-les avant de quitter.")
        with st.expander("Aperçu du rapport", expanded=True):
            st.markdown(html.escape(export.to_markdown(mdl)).replace("\n", "  \n"))

# --------------------------------------------------------------------------- 6. loi
with tab_law:
    st.subheader("Texte de la loi indexé article par article")
    st.caption(lawindex.LAW_SOURCE + " — transcription à relire mot à mot. Les citations de l'agent sont vérifiées contre ce texte.")
    q1, q2 = st.columns([3, 2])
    query = q1.text_input("Recherche (mot, numéro d'article)")
    theme = q2.selectbox("Thème", ["Tous"] + lawindex.themes())
    arts = lawindex.search(query, None if theme == "Tous" else theme)
    st.dataframe(pd.DataFrame([{"Article": a["numero"], "Thème": a["theme"], "Titre": a["titre"]} for a in arts]), hide_index=True, width="stretch", height=240)
    if arts:
        pick = st.selectbox("Afficher l'article", [a["numero"] for a in arts], format_func=lambda n: f"Art. {n} — {lawindex.get(n)['theme']}")
        a = lawindex.get(pick)
        st.markdown(f"**Article {a['numero']}** · {a['theme']}  \n*{a['titre']}*")
        st.write(a["texte"])
