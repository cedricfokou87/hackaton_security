"""Interface Streamlit — Agent d'audit de conformité (loi camerounaise n° 2024/017).

Lancer :  streamlit run app.py
Confidentialité : le document n'est jamais écrit sur disque, son texte est purgé de la mémoire dès la fin de l'audit,
et tout (constats, journal) disparaît à la fermeture de la session ou au clic sur « Effacer la session ».
"""
import json
import os

import pandas as pd
import streamlit as st

from core import config, doctype, export, lawindex, pipeline, workflow
from core.pipeline import final_view

st.set_page_config(page_title="Agent de conformité — Loi 2024/017", page_icon="⚖️", layout="wide")
ss = st.session_state
ss.setdefault("run", None)
ss.setdefault("uploader_key", 0)
ss.setdefault("flash", None)

ICON = {"critique": "🟥", "haute": "🟧", "moyenne": "🟨", "faible": "🟩", "à qualifier": "⬜", "aucun": "✅"}
STATUS_ICON = {"conforme": "✅", "ecart": "❌", "information_manquante": "❓", "indetermine": "⚖️", "non_applicable": "➖", "rejete": "🚫"}
STOP_MSG = {
    "upload_refuse": "Upload refusé par les contrôles de sécurité.",
    "document_illisible": "Document illisible.",
    "injection_suspecte": "Analyse suspendue : le document contient des motifs d'injection de prompt (voir ci-dessous).",
    "hors_perimetre": "Document hors périmètre ou type incertain : choisissez le type manuellement.",
    "erreur_modele": "Erreur lors de l'appel au modèle.",
}
run = ss.run


def reset_session():
    ss.run = None
    ss.uploader_key += 1
    ss.flash = None


# --------------------------------------------------------------------------- barre latérale
with st.sidebar:
    st.title("⚖️ Agent de conformité")
    st.caption(lawindex.LAW_NAME)
    reviewer = st.text_input("Relecteur (obligatoire pour valider)", key="reviewer", placeholder="Prénom Nom")
    if not os.getenv("ANTHROPIC_API_KEY"):
        st.warning("ANTHROPIC_API_KEY absente : l'audit ne pourra pas appeler le modèle.")
    st.caption(f"Modèle : `{config.MODEL}` · prompts {config.PROMPT_VERSION}")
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
               "Le texte est transmis au fournisseur du modèle pour l'analyse.")

tab_import, tab_find, tab_journal, tab_report, tab_law = st.tabs(
    ["1 · Import & contrôles", "2 · Constats & validation", "3 · Journal de l'agent", "4 · Rapport & export", "5 · Loi indexée"])

# --------------------------------------------------------------------------- 1. import
with tab_import:
    if ss.flash:
        st.success(ss.flash)
        ss.flash = None
    st.subheader("Importer un document à auditer")
    st.caption("Fiche de registre, formulaire de collecte ou politique de confidentialité — PDF (texte), DOCX, TXT, MD · 10 Mo max.")
    up = st.file_uploader("Document", type=[e.strip(".") for e in sorted(config.ALLOWED_EXT)], key=f"up{ss.uploader_key}")
    c1, c2 = st.columns(2)
    type_choice = c1.selectbox("Type de document", ["Automatique"] + [f"{k} — {v}" for k, v in doctype.TYPES.items() if k != "autre"])
    accept_suspect = c2.checkbox("Analyser même si une injection de prompt est suspectée",
                                 help="Le contenu suspect sera traité comme une donnée, signalé dans le rapport et soumis au contrôle humain.")
    if st.button("▶ Lancer l'audit", type="primary", disabled=up is None):
        forced = None if type_choice == "Automatique" else type_choice.split(" — ")[0]
        with st.status("Audit en cours…", expanded=True) as stt:
            new = pipeline.run_audit(up.name, up.getvalue(), accept_suspect=accept_suspect, forced_type=forced,
                                     progress=lambda m: stt.write(f"• {m}"))
            stt.update(label="Audit terminé" if not new.stop_reason else "Audit interrompu", state="complete" if not new.stop_reason else "error")
        ss.run = new
        if not new.stop_reason:
            ss.uploader_key += 1  # vide le widget : le fichier n'est plus retenu
            ss.flash = "Audit terminé. Rapport à l'état BROUILLON : passez à l'onglet « Constats & validation »."
        st.rerun()
    run = ss.run
    if run:
        if run.stop_reason:
            st.error(STOP_MSG.get(run.stop_reason, run.stop_reason))
            for e in (run.upload or {}).get("errors", []):
                st.write(f"• {e}")
            if run.security.get("error"):
                st.code(run.security["error"])
        st.markdown("#### Vérification de l'upload")
        u = run.upload or {}
        st.write(f"**{u.get('filename')}** · {u.get('size', 0):,} octets · type détecté : {u.get('kind')} · SHA-256 `{(u.get('sha256') or '')[:16]}…`")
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
        if run.doctype:
            st.markdown("#### Type de document identifié")
            st.write(f"**{doctype.TYPES[run.doctype['type']]}** — confiance {run.doctype['confidence']:.0%} ({run.doctype['method']}). {run.doctype['rationale']}")

# --------------------------------------------------------------------------- 2. constats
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
        f1, f2, f3 = st.columns([2, 2, 1])
        lv_filter = f1.multiselect("Gravité", list(ICON), default=[k for k in ICON if k != "aucun"])
        st_filter = f2.multiselect("Statut", [config.STATUS_LABEL[s] for s in config.STATUSES], default=[config.STATUS_LABEL[s] for s in config.STATUSES])
        only_todo = f3.checkbox("Seulement à traiter")
        order = {k: i for i, k in enumerate(["critique", "haute", "moyenne", "faible", "à qualifier", "aucun"])}
        rows = sorted(run.findings, key=lambda f: (order[final_view(f)["niveau"]], f["criterion_id"]))
        for f in rows:
            v = final_view(f)
            if v["niveau"] not in lv_filter or config.STATUS_LABEL.get(v["status"], v["status"]) not in st_filter + [config.STATUS_LABEL["rejete"]]:
                continue
            is_todo = any(t["criterion_id"] == f["criterion_id"] for t in todo)
            if only_todo and not is_todo:
                continue
            h = f["human"]
            badge = "✋" if is_todo else ("👤" if h["decision"] else "")
            title = f"{ICON[v['niveau']]} {f['criterion_id']} · {f['label']} — {STATUS_ICON.get(v['status'], '')} {config.STATUS_LABEL[v['status']]} · gravité {v['niveau']} {badge}"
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
                        a = lawindex.get(c["article"])
                        st.markdown(f"> **Art. {c['article']}** — {a['theme']} · *{a['titre']}*  \n> {c['quote']}")
                if f["sanctions"]:
                    st.caption("Exposition aux sanctions : " + ", ".join(f"art. {s}" for s in f["sanctions"]))
                for w in f["verification_issues"]:
                    st.warning(f"⚠ {w}")
                if f.get("status_proposed_by_model") and f["status_proposed_by_model"] != f["status"]:
                    st.caption(f"Le modèle proposait « {config.STATUS_LABEL[f['status_proposed_by_model']]} » ; dégradé par le vérificateur.")
                if f.get("correction"):
                    st.markdown("**Correction proposée par l'agent**")
                    st.success(f["correction"])
                if h["decision"]:
                    st.caption(f"👤 Constat {h['decision']} par {h['reviewer']} le {h['reviewed_at']}" + (f" — {h['comment']}" if h["comment"] else ""))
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
                        ns = st.selectbox("Nouveau statut (si « Modifier »)", config.STATUSES, index=config.STATUSES.index(f["status"]), format_func=config.STATUS_LABEL.get, key=f"ns_{f['criterion_id']}")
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

# --------------------------------------------------------------------------- 3. journal
with tab_journal:
    run = ss.run
    st.subheader("Journal de décision de l'agent")
    st.caption("Chaque étape, les ressources utilisées (articles, champs, modèle, empreinte du prompt) et chaque décision humaine, horodatées (UTC). "
               "L'agent n'est pas une boîte noire.")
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
            c.metric("Verdicts dégradés", m["evaluation"]["verdicts_degrades_par_verificateur"])
            d.metric("Durée totale", f"{m['performance']['duree_totale_ms'] / 1000:.1f} s")
            with st.expander("Toutes les métriques"):
                st.json(m)

# --------------------------------------------------------------------------- 4. rapport
with tab_report:
    run = ss.run
    st.subheader("Rapport et export")
    if not run or run.stop_reason:
        st.info("Aucun audit disponible.")
    elif run.workflow["status"] != "validé":
        st.warning("🟠 Rapport à l'état BROUILLON : la génération du rapport et l'export sont bloqués jusqu'à la validation par un humain.")
        todo = workflow.pending(run)
        st.write(f"Éléments restant à traiter : **{len(todo)}**")
    else:
        mdl = export.build_model(run)
        st.success(f"Rapport VALIDÉ par {mdl['validated_by']} le {mdl['validated_at']}")
        cols = st.columns(len(export.FORMATS))

        def log_export(fmt):
            run.journal.add("export", f"Export {fmt.upper()} téléchargé après validation par {run.workflow['validated_by']}.",
                            actor=f"humain:{run.workflow['validated_by']}", resources={"format": fmt})
        for col, (fmt, (name, mime)) in zip(cols, export.FORMATS.items()):
            data, fname, _ = export.export(run, fmt, log=False)
            col.download_button(f"⬇ {name}", data, fname, mime, on_click=log_export, args=(fmt,), width="stretch")
        st.caption("Les exports sont générés à la demande depuis la mémoire de la session : téléchargez-les avant de quitter.")
        with st.expander("Aperçu du rapport", expanded=True):
            st.markdown(export.to_markdown(mdl))

# --------------------------------------------------------------------------- 5. loi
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
