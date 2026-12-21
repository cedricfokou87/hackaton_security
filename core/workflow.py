"""Contrôle humain : approuver / rejeter / modifier chaque constat et chaque correction ; passage brouillon -> validé tracé."""
import hashlib
import json

from . import config
from .journal import now
from .pipeline import AuditRun, final_view, refresh

DECISIONS = ("accepte", "modifie", "rejete")
NEEDS_REVIEW = ("ecart", "information_manquante", "indetermine")


class WorkflowError(Exception):
    pass


def _find(run: AuditRun, cid: str) -> dict:
    for f in run.findings:
        if f["criterion_id"] == cid:
            return f
    raise WorkflowError(f"Critère inconnu : {cid}")


def _check_editable(run: AuditRun):
    if run.workflow["status"] == "validé":
        raise WorkflowError("Rapport validé : verrouillé. Rouvrir le brouillon (avec motif) pour modifier.")
    if run.stop_reason:
        raise WorkflowError("Audit incomplet : rien à valider.")


def _who(reviewer: str) -> str:
    r = (reviewer or "").strip()
    if not r:
        raise WorkflowError("Le nom du relecteur est obligatoire (traçabilité).")
    return r


def review_finding(run: AuditRun, cid: str, reviewer: str, decision: str, comment: str = "",
                   new_status: str | None = None, new_justification: str | None = None) -> dict:
    _check_editable(run)
    who = _who(reviewer)
    if decision not in DECISIONS:
        raise WorkflowError("Décision invalide.")
    f = _find(run, cid)
    h = f["human"]
    if decision == "modifie":
        if new_status not in config.STATUSES:
            raise WorkflowError("Un nouveau statut valide est requis pour modifier un constat.")
        if not (comment or "").strip():
            raise WorkflowError("Un commentaire est requis pour modifier un constat.")
    if decision == "rejete" and not (comment or "").strip():
        raise WorkflowError("Un motif est requis pour rejeter un constat.")
    before = final_view(f)["status"]
    h.update(decision=decision, comment=comment.strip(), reviewer=who, reviewed_at=now(),
             final_status=new_status if decision == "modifie" else None,
             final_justification=(new_justification or None) if decision == "modifie" else None)
    after = final_view(f)
    run.journal.add("revue_humaine", f"{cid} : constat {decision} (statut {before} -> {after['status']}).",
                    actor=f"humain:{who}", resources={"criterion": cid, "commentaire": comment.strip()})
    refresh(run)
    return f


def review_correction(run: AuditRun, cid: str, reviewer: str, decision: str, text: str | None = None, comment: str = "") -> dict:
    _check_editable(run)
    who = _who(reviewer)
    if decision not in DECISIONS:
        raise WorkflowError("Décision invalide.")
    f = _find(run, cid)
    if decision == "modifie" and not (text or "").strip():
        raise WorkflowError("Le texte modifié de la correction est requis.")
    if decision == "rejete" and not (comment or "").strip():
        raise WorkflowError("Un motif est requis pour rejeter une correction.")
    h = f["human"]
    h.update(correction_decision=decision, correction_text=(text or "").strip() if decision == "modifie" else None,
             correction_comment=(comment or "").strip(), correction_reviewer=who, correction_reviewed_at=now())
    run.journal.add("revue_humaine", f"{cid} : correction proposée {decision}.", actor=f"humain:{who}",
                    resources={"criterion": cid, "commentaire": (comment or "").strip()})
    refresh(run)
    return f


def pending(run: AuditRun) -> list[dict]:
    """Éléments à traiter avant validation : constats non tranchés par l'humain, corrections non revues."""
    out = []
    for f in run.findings:
        v = final_view(f)
        h = f["human"]
        if f["status"] in NEEDS_REVIEW or not f.get("proof_ok", True):
            if h["decision"] is None:
                out.append({"criterion_id": f["criterion_id"], "label": f["label"], "what": "constat"})
        if f.get("correction") and f["status"] in ("ecart", "information_manquante") and v["status"] in ("ecart", "information_manquante"):
            if h["correction_decision"] is None and h["decision"] != "rejete":
                out.append({"criterion_id": f["criterion_id"], "label": f["label"], "what": "correction"})
    return out


def accept_all_pending(run: AuditRun, reviewer: str, comment: str = "Acceptation groupée après avertissement") -> dict:
    """Accepte d'un coup les constats et corrections encore en attente, sans écraser une décision déjà prise."""
    _check_editable(run)
    who = _who(reviewer)
    note = (comment or "").strip() or "Acceptation groupée après avertissement"
    n_findings = n_corrections = 0
    for item in pending(run):
        f = _find(run, item["criterion_id"])
        h = f["human"]
        if item["what"] == "constat" and h["decision"] is None:
            h.update(
                decision="accepte", comment=note, reviewer=who, reviewed_at=now(),
                final_status=None, final_justification=None,
            )
            n_findings += 1
        elif item["what"] == "correction" and h["correction_decision"] is None and h["decision"] != "rejete":
            h.update(
                correction_decision="accepte", correction_text=None, correction_comment=note,
                correction_reviewer=who, correction_reviewed_at=now(),
            )
            n_corrections += 1
    refresh(run)
    run.journal.add(
        "revue_humaine",
        f"Acceptation groupée par {who} : {n_findings} constat(s) et {n_corrections} correction(s).",
        actor=f"humain:{who}",
        resources={"constats": n_findings, "corrections": n_corrections, "commentaire": note},
    )
    return {"findings": n_findings, "corrections": n_corrections}


def fingerprint(run: AuditRun) -> str:
    """Empreinte du contenu validé (constats finaux + score) : détecte toute modification ultérieure."""
    payload = [{"id": f["criterion_id"], **final_view(f), "doc": f["doc_quotes"], "law": f["law_citations"]} for f in run.findings]
    return hashlib.sha256(json.dumps([payload, run.score.get("score")], ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def validate(run: AuditRun, reviewer: str) -> AuditRun:
    _check_editable(run)
    who = _who(reviewer)
    todo = pending(run)
    if todo:
        raise WorkflowError(f"{len(todo)} élément(s) restent à traiter : " + ", ".join(f"{p['criterion_id']} ({p['what']})" for p in todo[:8]))
    refresh(run)
    fp = fingerprint(run)
    ts = now()
    run.workflow.update(status="validé", validated_by=who, validated_at=ts, report_fingerprint=fp)
    run.workflow["history"].append({"ts": ts, "from": "brouillon", "to": "validé", "by": who})
    run.journal.add("validation", f"Rapport passé de BROUILLON à VALIDÉ par {who}.", actor=f"humain:{who}",
                    resources={"empreinte": fp[:16], "score": run.score.get("score")})
    return run


def reopen(run: AuditRun, reviewer: str, reason: str) -> AuditRun:
    who = _who(reviewer)
    if run.workflow["status"] != "validé":
        raise WorkflowError("Le rapport n'est pas validé.")
    if not (reason or "").strip():
        raise WorkflowError("Un motif est requis pour rouvrir le rapport.")
    ts = now()
    run.workflow.update(status="brouillon", validated_by=None, validated_at=None, report_fingerprint=None)
    run.workflow["history"].append({"ts": ts, "from": "validé", "to": "brouillon", "by": who, "reason": reason.strip()})
    run.journal.add("validation", f"Rapport rouvert (retour à BROUILLON) par {who} : {reason.strip()}", actor=f"humain:{who}", status="alerte")
    return run
