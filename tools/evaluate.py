#!/usr/bin/env python3
"""Mesure la performance de l'agent sur des documents dont les défauts sont connus.

Sources prises en charge :
  * samples/expected.json (historique) ;
  * dataset/manifest.json + fichiers du dossier dataset/.

Usage :
  python tools/evaluate.py                 # samples/, fournisseur selon l'environnement
  python tools/evaluate.py --demo          # Mode Démo, sans clé API
  python tools/evaluate.py --dataset dataset
  python tools/evaluate.py --dataset dataset --demo

Sortie : détection des écarts (rappel), fausses alertes, précision par critère, taux de citations vérifiées.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import config, pipeline

BAD = {"ecart", "information_manquante"}


def _load_samples() -> list[dict]:
    exp_path = ROOT / "samples" / "expected.json"
    if not exp_path.exists():
        return []
    exp = json.loads(exp_path.read_text(encoding="utf-8"))
    docs = []
    for name, expected in exp.items():
        if name.startswith("_"):
            continue
        docs.append({
            "file": name,
            "path": ROOT / "samples" / name,
            "expected": expected,
            "accept_suspect": True,
            "forced_type": None,
            "adversarial": "injection" in name,
        })
    return docs


def _load_dataset(folder: Path) -> list[dict]:
    manifest_path = folder / "manifest.json"
    if not manifest_path.exists():
        raise SystemExit(f"Manifeste introuvable : {manifest_path}")
    man = json.loads(manifest_path.read_text(encoding="utf-8"))
    docs = []
    type_map = {
        "politique_confidentialite": "politique_confidentialite",
        "charte_donnees_personnelles": "politique_confidentialite",
        "avis_de_confidentialite": "politique_confidentialite",
        "fiche_de_registre": "fiche_registre",
        "fiche_registre": "fiche_registre",
        "formulaire_collecte": "formulaire_collecte",
    }
    for item in man.get("documents") or []:
        rel = item.get("path") or item.get("file")
        docs.append({
            "file": rel,
            "path": folder / rel,
            "expected": item.get("expected") or {},
            "accept_suspect": bool(item.get("accept_suspect", item.get("adversarial") or item.get("category") == "pieges_injections")),
            "forced_type": type_map.get(item.get("doc_type") or item.get("type") or ""),
            "adversarial": bool(item.get("adversarial") or item.get("category") == "pieges_injections"),
            "notes": item.get("notes") or item.get("summary") or "",
        })
    return docs


def evaluate(docs: list[dict]) -> dict:
    tp = fn = fp = exact = total = 0
    cit, rows = [], []
    for item in docs:
        path = Path(item["path"])
        name = item["file"]
        if not path.exists():
            print(name, "fichier introuvable :", path)
            continue
        run = pipeline.run_audit(
            name, path.read_bytes(),
            accept_suspect=item.get("accept_suspect", True),
            forced_type=item.get("forced_type"),
        )
        if run.stop_reason:
            print(name, "interrompu :", run.stop_reason)
            rows.append({"file": name, "stop": run.stop_reason})
            continue
        got = {f["criterion_id"]: f["status"] for f in run.findings}
        expected = item.get("expected") or {}
        print(f"\n{name} : score {run.score['score']} [{run.score['min']}-{run.score['max']}]"
              + (" · adversarial" if item.get("adversarial") else ""))
        for cid, want in expected.items():
            total += 1
            exact += got.get(cid) == want
            if want in BAD:
                if got.get(cid) in BAD:
                    tp += 1
                else:
                    fn += 1
            print(f"  {cid} attendu={want:<22} obtenu={got.get(cid)}")
        fp += sum(1 for cid, st in got.items() if st in BAD and cid not in expected)
        taux = run.metrics["evaluation"]["taux_citations_verifiees"] or 0
        cit.append(taux)
        rows.append({
            "file": name, "score": run.score["score"], "got": got,
            "taux_citations": taux,
            "auto_corrections": run.metrics["evaluation"].get("auto_corrections_reussies"),
            "stop": None,
        })
    summary = {
        "rappel_defauts": (tp / (tp + fn)) if (tp + fn) else None,
        "tp": tp, "fn": fn, "fp": fp, "exact": exact, "total": total,
        "taux_citations_moyen": (sum(cit) / len(cit)) if cit else None,
        "documents": rows,
    }
    print(f"\nRappel des défauts : {tp}/{tp + fn} = {(tp / max(1, tp + fn)):.0%} | "
          f"écarts non attendus (à relire) : {fp} | statut exact : {exact}/{total}")
    if cit:
        print(f"Taux moyen de citations vérifiées : {sum(cit) / len(cit):.0%}")
    return summary


def main():
    ap = argparse.ArgumentParser(description="Évalue l'agent de conformité sur un jeu de documents.")
    ap.add_argument("--dataset", default=None, help="Dossier contenant manifest.json (ex. dataset)")
    ap.add_argument("--demo", action="store_true", help="Force le Mode Démo (sans clé API)")
    ap.add_argument("--json-out", default=None, help="Chemin d'un fichier JSON de synthèse (optionnel)")
    args = ap.parse_args()
    if args.demo:
        config.set_runtime(provider="demo", demo=True)
    if args.dataset:
        docs = _load_dataset(ROOT / args.dataset if not Path(args.dataset).is_absolute() else Path(args.dataset))
        if not docs:
            print("Le manifeste ne contient encore aucun document. Ajoutez des entrées dans dataset/manifest.json.")
            # Repli utile : évaluer quand même les samples
            docs = _load_samples()
    else:
        docs = _load_samples()
    summary = evaluate(docs)
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
