"""Prompts et outils d'évaluation par lot (jusqu'à 8 critères par appel)."""
from __future__ import annotations

import json

from . import config
from .lawindex import ARTICLES


def batch_tool() -> dict:
    return {
        "name": "enregistrer_constats_lot",
        "description": "Enregistre les constats d'un lot de critères.",
        "input_schema": {
            "type": "object",
            "properties": {
                "constats": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "criterion_id": {"type": "string"},
                            "statut": {"type": "string", "enum": config.STATUSES},
                            "resume": {"type": "string"},
                            "citations_document": {"type": "array", "items": {"type": "string"}},
                            "citations_loi": {"type": "array", "items": {"type": "object", "properties": {
                                "article": {"type": "string"}, "quote": {"type": "string"}}, "required": ["article", "quote"]}},
                            "recommandation": {"type": "string"},
                            "extrait_avant": {"type": "string"},
                            "proposition_apres": {"type": "string"},
                            "elements_manquants": {"type": "array", "items": {"type": "string"}},
                            "ambiguite_juridique": {"type": "string"},
                            "injection_signalee": {"type": "string"},
                        },
                        "required": ["criterion_id", "statut", "resume", "citations_document", "citations_loi"],
                    },
                }
            },
            "required": ["constats"],
        },
    }


def build_batch_prompt(criteria: list[dict], doc: str, extraction: dict, doc_label: str, few_shot_fn) -> str:
    blocks = []
    for c in criteria:
        arts = "\n".join(f"Article {a} : {ARTICLES[a]['texte']}" for a in c["articles"] if a in ARTICLES)
        ex = {k: {"present": extraction[k]["present"], "value": extraction[k]["value"]} for k in c["fields"] if k in extraction}
        items = ("\nÉléments à vérifier :\n- " + "\n- ".join(c["checklist_items"])) if c.get("checklist_items") else ""
        blocks.append(
            f"""CRITÈRE {c['id']} : {c['label']}
Nature : {c['nature']} | Applicabilité : {c['applicability']}
Consigne : {c['guidance']}{items}{few_shot_fn(c)}
ARTICLES AUTORISÉS
{arts}
PRÉ-EXTRACTION
{json.dumps(ex, ensure_ascii=False)}"""
        )
    joined = "\n\n-----\n\n".join(blocks)
    ids = ", ".join(c["id"] for c in criteria)
    return f"""Évalue ce lot de critères ({ids}) pour un document de type : {doc_label}.
Pour CHAQUE critère du lot, renvoie un objet dans constats avec criterion_id exact.
statut, resume, citations_document (extraits mot pour mot), citations_loi (article + passage mot pour mot),
recommandation, extrait_avant, proposition_apres.
N'omets aucun criterion_id du lot.

{joined}

<document>
{doc}
</document>"""


def build_group_correction_prompt(criteria: list[dict], doc: str, findings: dict, doc_label: str) -> str:
    """Consigne d'auto-correction groupée : un seul appel pour tous les critères en échec."""
    blocks = []
    for c in criteria:
        finding = findings.get(c["id"]) or {}
        arts = "\n".join(f"Article {a} : {ARTICLES[a]['texte']}" for a in c["articles"] if a in ARTICLES)
        issues = "\n".join(f"- {i}" for i in finding.get("verification_issues") or []) or "- citations non vérifiées"
        blocks.append(
            f"""CRITÈRE {c['id']} : {c['label']}
ERREURS DE VÉRIFICATION
{issues}
CONSTAT PRÉCÉDENT
statut={finding.get("status")}
justification={finding.get("justification")}
ARTICLES AUTORISÉS
{arts}"""
        )
    joined = "\n\n-----\n\n".join(blocks)
    ids = ", ".join(c["id"] for c in criteria)
    return f"""AUTO-CORRECTION GROUPÉE des critères ({ids}) pour un document de type : {doc_label}.
Le vérificateur PAR CODE a rejeté des preuves. Pour CHAQUE critère, renvoie un objet dans constats avec criterion_id exact,
des citations mot pour mot, et un statut prudent. N'omets aucun criterion_id.

{joined}

<document>
{doc}
</document>"""


def normalize_batch_item(item: dict) -> dict:
    """Ramène un constat de lot au format interne du pipeline."""
    from .llm import as_str_list, coerce_status

    if not isinstance(item, dict):
        item = {}
    law = item.get("citations_loi") or item.get("law_citations") or []
    if isinstance(law, dict):
        law = [law]
    if not isinstance(law, list):
        law = []
    norm_law = []
    for cit in law:
        if isinstance(cit, dict):
            quote = cit.get("quote", "")
            norm_law.append({"article": str(cit.get("article") or ""), "quote": quote if isinstance(quote, str) else ""})
    status = coerce_status(item.get("statut") or item.get("status"))
    return {
        "status": status,
        "justification": str(item.get("resume") or item.get("justification") or ""),
        "doc_quotes": as_str_list(item.get("citations_document") if item.get("citations_document") is not None else item.get("doc_quotes")),
        "law_citations": norm_law,
        "correction": str(item.get("proposition_apres") or item.get("recommandation") or item.get("correction") or ""),
        "elements_manquants": as_str_list(item.get("elements_manquants")),
        "ambiguite_juridique": str(item.get("ambiguite_juridique") or ""),
        "injection_signalee": str(item.get("injection_signalee") or ""),
        "extrait_avant": str(item.get("extrait_avant") or ""),
    }
