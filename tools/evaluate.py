#!/usr/bin/env python3
"""Mesure la performance de l'agent sur des fiches dont les défauts sont connus (samples/expected.json).

Usage : python tools/evaluate.py            (nécessite ANTHROPIC_API_KEY)
Sortie : détection des écarts (rappel), fausses alertes, précision par critère, taux de citations vérifiées.
"""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import pipeline

exp = json.loads((ROOT / "samples" / "expected.json").read_text(encoding="utf-8"))
BAD = {"ecart", "information_manquante"}
tp = fn = fp = exact = total = 0
cit = []
for name, expected in exp.items():
    if name.startswith("_"):
        continue
    run = pipeline.run_audit(name, (ROOT / "samples" / name).read_bytes(), accept_suspect=True)
    if run.stop_reason:
        print(name, "interrompu :", run.stop_reason); continue
    got = {f["criterion_id"]: f["status"] for f in run.findings}
    for cid, want in expected.items():
        total += 1
        exact += got.get(cid) == want
        if want in BAD:
            if got.get(cid) in BAD: tp += 1
            else: fn += 1
    fp += sum(1 for cid, st in got.items() if st in BAD and cid not in expected)
    cit.append(run.metrics["evaluation"]["taux_citations_verifiees"] or 0)
    print(f"\n{name} : score {run.score['score']} [{run.score['min']}-{run.score['max']}]")
    for cid, want in expected.items():
        print(f"  {cid} attendu={want:<22} obtenu={got.get(cid)}")
print(f"\nRappel des défauts : {tp}/{tp+fn} = {tp/max(1,tp+fn):.0%} | écarts non attendus (à relire) : {fp} | statut exact : {exact}/{total}")
if cit: print(f"Taux moyen de citations vérifiées : {sum(cit)/len(cit):.0%}")
