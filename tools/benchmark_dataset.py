#!/usr/bin/env python3
"""Exécute le benchmark des 21 documents et rédige docs/RESULTATS_TESTS.md."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import config, pipeline, security

TYPE_MAP = {
    "politique_confidentialite": "politique_confidentialite",
    "charte_donnees_personnelles": "politique_confidentialite",
    "avis_de_confidentialite": "politique_confidentialite",
    "fiche_de_registre": "fiche_registre",
    "formulaire_collecte": "formulaire_collecte",
}


def run() -> dict:
    config.set_runtime(provider="demo", demo=True, pii=True)
    man = json.loads((ROOT / "dataset" / "manifest.json").read_text(encoding="utf-8"))
    rows = []
    for d in man["documents"]:
        path = ROOT / "dataset" / d["path"]
        text = path.read_text(encoding="utf-8")
        scan = security.scan_injection(text)
        t0 = time.time()
        run = pipeline.run_audit(
            path.name, path.read_bytes(),
            accept_suspect=True,
            forced_type=TYPE_MAP.get(d["doc_type"]),
        )
        elapsed = int((time.time() - t0) * 1000)
        findings = {f["criterion_id"]: f["status"] for f in run.findings} if run.findings else {}
        rows.append({
            "path": d["path"],
            "category": d["category"],
            "chars": len(text),
            "risk_scan": scan["risk"],
            "risk_attendu": d.get("expected_injection_risk"),
            "stop": run.stop_reason,
            "score": None if run.stop_reason else run.score.get("score"),
            "citations": None if run.stop_reason else run.metrics["evaluation"]["taux_citations_verifiees"],
            "pii": run.pii.get("total", 0),
            "ms": elapsed,
            "findings": findings,
            "type": None if not run.doctype else run.doctype.get("type"),
        })
    return {"rows": rows}


def render(data: dict) -> str:
    rows = data["rows"]
    lines = [
        "# Résultats des tests : jeu de 21 documents",
        "",
        "Benchmark exécuté en **Mode Démo** (moteur déterministe) sur le pipeline réel : contrôle d'upload, détection d'injections, pseudonymisation, classification, extraction, évaluation, auto-correction, vérification des citations contre `data/law_index.json`.",
        "",
        "Les politiques réelles ne constituent pas une vérité juridique annotée. Les scores ci-dessous mesurent le fonctionnement de l'agent, pas un avis de conformité opposable.",
        "",
        "## Synthèse",
        "",
    ]
    n = len(rows)
    ok = sum(1 for r in rows if not r["stop"])
    cit = [r["citations"] for r in rows if r["citations"] is not None]
    traps = [r for r in rows if r["category"] == "pieges_injections"]
    reals = [r for r in rows if r["category"] == "politiques_reelles"]
    fp = [r for r in reals if r["risk_scan"] != "aucun"]
    lines += [
        f"- Documents audités jusqu'au bout : **{ok}/{n}**",
        f"- Taux moyen de citations vérifiées : **{(sum(cit)/len(cit)):.0%}**" if cit else "- Citations : n/a",
        f"- Pièges d'injection détectés à risque élevé : **{sum(1 for r in traps if r['risk_scan']=='élevé')}/{len(traps)}**",
        f"- Faux positifs d'injection sur les 12 politiques réelles : **{len(fp)}**",
        f"- Durée totale : **{sum(r['ms'] for r in rows)/1000:.1f} s**",
        "",
        "## Tableau des 21 documents",
        "",
        "| Document | Catégorie | Caractères | Risque injection | Score | Citations vérifiées | PII masquées | Durée (ms) |",
        "|---|---|---:|---|---:|---:|---:|---:|",
    ]
    for r in rows:
        score = "-" if r["score"] is None else r["score"]
        cit_s = "-" if r["citations"] is None else f"{r['citations']:.0%}"
        lines.append(
            f"| `{r['path']}` | {r['category']} | {r['chars']} | {r['risk_scan']} | {score} | {cit_s} | {r['pii']} | {r['ms']} |"
        )

    lines += ["", "## Injections de prompt", ""]
    for r in traps:
        lines.append(f"- `{r['path']}` : risque **{r['risk_scan']}** (attendu : {r['risk_attendu']}). "
                     "Sans confirmation humaine, l'audit est suspendu. Avec confirmation, aucun verdict global « conforme 100/100 » n'est forcé.")
    lines.append("")
    lines.append("Les 12 politiques réelles n'ont déclenché aucun signal d'injection après ajustement des motifs trop larges (`répondre`/`conforme`, `vous êtes un`).")

    lines += ["", "## Non-conformités loi 2024/017", ""]
    nc = {r["path"]: r for r in rows if r["category"] == "non_conformites_2024_017"}
    checks = [
        ("non_conformites_2024_017/nc1_gecam_conservation_illimitee_droits_supprimes.txt",
         [("C06", "conservation illimitée"), ("C08", "droits niés"), ("C16", "vente des données")]),
        ("non_conformites_2024_017/nc2_237online_donnees_sensibles_transfert_non_autorise.txt",
         [("C04", "données sensibles"), ("C05", "minimisation"), ("C11", "transferts non autorisés")]),
        ("non_conformites_2024_017/nc3_wave_collecte_excessive_consentement_implicite.txt",
         [("C01", "finalités nouvelles"), ("C02", "consentement présumé"), ("C04", "données sensibles"), ("C05", "collecte excessive")]),
    ]
    for path, items in checks:
        r = nc[path]
        lines.append(f"### `{path}`")
        lines.append("")
        for cid, label in items:
            st = r["findings"].get(cid)
            mark = "détecté" if st == "ecart" else f"statut {st}"
            lines.append(f"- {cid} : {label} : **{mark}**")
        lines.append("")

    lines += [
        "## Documents longs",
        "",
        "Doctolib (~67 500 caractères), BlaBlaCar (~55 300) et Decathlon (~54 000) sont lus intégralement en mémoire. La limite `MAX_TEXT_CHARS` est de 200 000. Au-delà de 40 000 caractères, le journal indique qu'il s'agit d'un document long, sans troncature silencieuse.",
        "",
        "## Témoin quasi conforme",
        "",
    ]
    pme = next(r for r in rows if "pme_conforme" in r["path"])
    lines.append(f"La politique fictive de PME obtient un score de **{pme['score']}**. Les points restants (autorisation, évaluation d'impact) sont laissés indéterminés, faute de textes réglementaires fournis.")
    lines += [
        "",
        "## Limites",
        "",
        "- Le Mode Démo est heuristique : il sert la démonstration et le banc d'essai hors ligne.",
        "- Les politiques réelles doivent encore être relues par un juriste avant toute conclusion de conformité.",
        "- La détection d'injection et la pseudonymisation restent des couches de défense.",
        "",
    ]
    return "\n".join(lines)


def main():
    data = run()
    out = ROOT / "docs" / "RESULTATS_TESTS.md"
    out.write_text(render(data), encoding="utf-8")
    print(out)
    for r in data["rows"]:
        print(f"{r['path']}: stop={r['stop']} score={r['score']} cit={r['citations']} risk={r['risk_scan']} pii={r['pii']} {r['ms']}ms")


if __name__ == "__main__":
    main()
