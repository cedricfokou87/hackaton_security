"""Classification automatique, arrêt d'audit, clé de session."""
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

from core import config, doctype, pipeline

ok = lambda m: print("  OK ", m)

config.set_runtime(provider="demo", demo=True, pii=True, api_key="")

# Automatique : confiance calibrée, jamais 1.0, constats différenciés
docs = [
    ROOT / "dataset/politiques_reelles/orange_cameroun_politique_protection_donnees.txt",
    ROOT / "dataset/politiques_reelles/gecam_legecam_politique_confidentialite.txt",
    ROOT / "dataset/formulaires_et_registres/formulaire_collecte_fidelite_supermarche.txt",
]
scores = []
for path in docs:
    text = path.read_text(encoding="utf-8")
    h = doctype.heuristic(text)
    assert h["best"] != "autre"
    assert 0.40 <= h["confidence"] <= 0.94, (path.name, h)
    assert h["confidence"] != 1.0
    run = pipeline.run_audit(path.name, path.read_bytes())  # pas de forced_type
    assert not run.stop_reason, (path.name, run.stop_reason, run.doctype)
    assert run.doctype["method"] != "manuel"
    assert run.doctype["confidence"] < 1.0
    assert run.doctype["rationale"] != "Type imposé par l'utilisateur."
    scores.append(run.score["score"])
assert len(set(scores)) >= 2, scores
ok(f"classification automatique calibrée, scores différenciés {scores}")

# Type imposé seulement si demandé explicitement
run = pipeline.run_audit("x.txt", docs[0].read_bytes(), forced_type="politique_confidentialite")
assert run.doctype["method"] == "manuel" and run.doctype["confidence"] == 1.0
ok("le type manuel à 100 % n'existe que si l'utilisateur l'impose")

# Arrêt coopératif : journal partiel conservé
cancel = threading.Event()
cancel.set()
run = pipeline.run_audit("orange.txt", docs[0].read_bytes(), cancel_event=cancel)
assert run.stop_reason == "arrete_utilisateur"
assert run.journal.events
assert any(e["step"] == "arret" for e in run.journal.events)
ok("arrêt utilisateur : message dédié et journal partiel conservé")

print("\nTOUS LES TESTS RUNTIME PASSENT")
