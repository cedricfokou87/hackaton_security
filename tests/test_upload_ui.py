"""Upload unique : la zone disparaît après dépôt et revient après suppression."""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

ok = lambda m: print("  OK ", m)

source = (ROOT / "core" / "i18n.py").read_text(encoding="utf-8")
tree = ast.parse(source)
for node in tree.body:
    if not isinstance(node, ast.Assign):
        continue
    name = getattr(node.targets[0], "id", "")
    if name not in {"UI", "STOP_MSG", "STEP_LABEL", "STATUS_LABEL", "LEVEL_LABEL", "DOCTYPE_LABEL"}:
        continue
    langs = {}
    for key_node, value_node in zip(node.value.keys, node.value.values):
        keys = [k.value for k in value_node.keys]
        assert len(keys) == len(set(keys)), (name, key_node.value)
        langs[key_node.value] = set(keys)
    assert langs["fr"] == langs["en"], (name, langs["fr"] ^ langs["en"])
ok("i18n : aucune clé dupliquée, parité FR/EN")

from streamlit.testing.v1 import AppTest

payload = (ROOT / "samples/fiche_01.txt").read_bytes()
at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
at.run()
assert not at.exception, at.exception
assert len(at.file_uploader) == 1
launch = next(b for b in at.button if (b.label or "").startswith("▶ Lancer"))
assert launch.disabled
ok("état initial : zone d'upload visible")

at.file_uploader[0].upload("fiche_01.txt", payload, "text/plain").run()
assert not at.exception, at.exception
assert len(at.file_uploader) == 0, "la zone d'upload doit disparaître après le dépôt"
page = " ".join(
    [getattr(x, "value", "") or "" for x in at.markdown]
    + [b.label or "" for b in at.button]
)
assert "fiche_01.txt" in page
assert any((b.label or "") == "✕ Supprimer" for b in at.button)
launch = next(b for b in at.button if (b.label or "").startswith("▶ Lancer"))
assert not launch.disabled
assert at.session_state["uploaded_doc"]["name"] == "fiche_01.txt"
assert at.session_state["uploaded_doc"]["data"] == payload
ok("après upload : zone masquée, fichier affiché, lancement possible")

remove = next(b for b in at.button if (b.label or "") == "✕ Supprimer")
remove.click().run()
assert not at.exception, at.exception
assert at.session_state["uploaded_doc"] is None
assert len(at.file_uploader) == 1
assert not any((b.label or "") == "✕ Supprimer" for b in at.button)
launch = next(b for b in at.button if (b.label or "").startswith("▶ Lancer"))
assert launch.disabled
ok("après suppression : zone d'upload de nouveau visible")

print("\nTOUS LES TESTS D'UPLOAD PASSENT")
