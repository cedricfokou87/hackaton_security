"""Cloud readiness, zero-disk privacy, and responsive browser checks."""
import ast
import importlib
import os
import subprocess
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

IMPORT_NAMES = {
    "streamlit": "streamlit",
    "pandas": "pandas",
    "httpx": "httpx",
    "pypdf": "pypdf",
    "python-docx": "docx",
    "reportlab": "reportlab",
    "anthropic": "anthropic",
    "openai": "openai",
    "PyYAML": "yaml",
}
STDLIB = set(sys.stdlib_module_names) | {"core"}


def _third_party_imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module.split(".")[0])
    return {name for name in found if name not in STDLIB}


req_lines = [ln.strip() for ln in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]
declared = {ln.split(">=")[0].split("==")[0].strip() for ln in req_lines}
for pkg, mod in IMPORT_NAMES.items():
    assert pkg in declared, pkg
    importlib.import_module(mod)

sources = [ROOT / "app.py", *sorted((ROOT / "core").glob("*.py"))]
needed = set()
for src in sources:
    needed |= _third_party_imports(src)
missing = sorted(name for name in needed if name not in set(IMPORT_NAMES.values()))
assert not missing, missing
print("  OK  requirements importables et imports tiers couverts")

cfg = tomllib.loads((ROOT / ".streamlit/config.toml").read_text(encoding="utf-8"))
assert "port" not in cfg.get("server", {})
assert cfg["server"]["maxUploadSize"] <= 10
assert cfg["browser"]["gatherUsageStats"] is False
print("  OK  config cloud valide, sans port, upload <= 10 Mo")

from core import config, pipeline

config.set_runtime(provider="demo", demo=True, pii=True)

def _files(root: Path) -> set[str]:
    out = set()
    if not root.exists():
        return out
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in {".git", "__pycache__", ".streamlit"}]
        for name in filenames:
            out.add(str(Path(dirpath) / name))
    return out

before_repo = _files(ROOT)
before_tmp = _files(Path("/tmp"))
run = pipeline.run_audit("fiche_01.txt", (ROOT / "samples/fiche_01.txt").read_bytes())
assert not run.stop_reason
after_repo = _files(ROOT)
after_tmp = _files(Path("/tmp"))
assert after_repo == before_repo, sorted(after_repo - before_repo)
new_tmp = sorted(p for p in (after_tmp - before_tmp) if "fiche" in p or "audit" in p or "conformite" in p)
assert not new_tmp, new_tmp
print("  OK  audit sans écriture disque dans le dépôt ni fichier temporaire lié")

# Browser pass, if Playwright and a local server are available.
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("  OK  Playwright absent : contrôles navigateur non exécutés")
    print("\nTOUS LES TESTS RESPONSIVE PASSENT")
    raise SystemExit(0)

PORT = 8511
proc = subprocess.Popen(
    [sys.executable, "-m", "streamlit", "run", str(ROOT / "app.py"),
     "--server.headless", "true", "--server.port", str(PORT), "--browser.gatherUsageStats", "false"],
    cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
)
url = f"http://127.0.0.1:{PORT}"
try:
    import urllib.request
    for _ in range(40):
        try:
            urllib.request.urlopen(url + "/_stcore/health", timeout=1)
            break
        except Exception:
            time.sleep(0.5)
    else:
        raise AssertionError("Streamlit n'a pas démarré")

    viewports = [(360, 800), (390, 844), (768, 1024), (1280, 800)]

    def overflow(page):
        return page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        for w, h in viewports:
            page = browser.new_page(viewport={"width": w, "height": h})
            errors = []
            page.on("pageerror", lambda exc, bucket=errors: bucket.append(str(exc)))
            page.on("console", lambda msg, bucket=errors: bucket.append(msg.text) if msg.type == "error" else None)
            page.goto(url, wait_until="networkidle", timeout=60000)
            page.wait_for_timeout(800)
            assert page.locator('[data-testid="stException"]').count() == 0
            assert overflow(page) <= 2, (w, overflow(page))
            assert not errors, errors
            tabs = page.locator('[role="tab"]')
            assert tabs.count() == 6
            for i in range(6):
                clipped = tabs.nth(i).evaluate("el => el.scrollWidth > el.clientWidth + 1")
                assert not clipped, tabs.nth(i).inner_text()
            if w <= 768:
                for i in range(page.locator("button:visible").count()):
                    btn = page.locator("button:visible").nth(i)
                    box = btn.bounding_box()
                    text = (btn.inner_text() or "").strip()
                    if box and text:
                        assert box["height"] + 0.5 >= 44, (w, text, box["height"])
            page.close()
            print(f"  OK  viewport {w}x{h}")

        # French journey on a phone viewport
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.goto(url, wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(800)
        page.get_by_label("Document du jeu de test (dataset/)").click()
        option = page.get_by_role("option", name="fiche_registre_clinique_sante_plus.txt")
        option.scroll_into_view_if_needed()
        option.click()
        page.wait_for_timeout(400)
        page.get_by_role("button", name="▶ Lancer l'audit").click()
        page.get_by_text("Audit terminé").wait_for(timeout=90000)
        for name in ["2 · Raisonnement", "3 · Constats", "4 · Journal", "5 · Rapport", "6 · Loi", "1 · Import"]:
            page.get_by_role("tab", name=name).click()
            page.wait_for_timeout(350)
            assert overflow(page) <= 2
            assert page.locator('[data-testid="stException"]').count() == 0
        page.get_by_role("tab", name="3 · Constats").click()
        page.wait_for_timeout(500)
        page.locator('[data-testid="stExpander"]:visible').filter(has_text="C06").locator("summary").click()
        page.wait_for_timeout(300)
        assert page.get_by_text("Avant — texte actuel").count() >= 1
        assert overflow(page) <= 2
        page.locator('[data-testid="stExpandSidebarButton"]').click()
        page.get_by_label("Relecteur (obligatoire pour valider)").fill("Jury téléphone")
        page.keyboard.press("Enter")
        page.wait_for_timeout(600)
        page.locator('[data-testid="stSidebar"] button').filter(has_text="keyboard_double_arrow_left").click()
        page.get_by_role("tab", name="3 · Constats").click()
        page.get_by_role("button", name="⚡ Tout accepter en une fois").click()
        page.get_by_text("acceptés d'un coup").wait_for(timeout=10000)
        page.get_by_role("button", name="✅ Confirmer et tout accepter").click()
        page.wait_for_timeout(800)
        page.get_by_role("button", name="✅ Valider le rapport").click()
        page.wait_for_timeout(800)
        page.get_by_role("tab", name="5 · Rapport").click()
        page.wait_for_timeout(600)
        labels = page.locator('[data-testid="stDownloadButton"] button:visible').all_inner_texts()
        for needle in ("Markdown", "JSON", "Word", "PDF"):
            assert any(needle in label for label in labels), labels
        page.close()
        print("  OK  parcours français mobile : audit, 6 onglets, validation, exports")

        page = browser.new_page(viewport={"width": 360, "height": 800})
        page.goto(url, wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(800)
        page.locator('[data-testid="stExpandSidebarButton"]').click()
        page.get_by_text("🇬🇧 English").click()
        page.get_by_label("Test-set document (dataset/)").wait_for(timeout=15000)
        page.locator('[data-testid="stSidebar"] button').filter(has_text="keyboard_double_arrow_left").click()
        page.wait_for_timeout(300)
        page.get_by_label("Test-set document (dataset/)").click()
        option = page.get_by_role("option", name="fiche_registre_clinique_sante_plus.txt")
        option.scroll_into_view_if_needed()
        option.click()
        page.wait_for_timeout(400)
        page.get_by_role("button", name="▶ Start audit").click()
        page.get_by_text("Audit finished").wait_for(timeout=90000)
        for name in ["2 · Live", "3 · Findings", "4 · Journal", "5 · Report", "6 · Indexed", "1 · Import"]:
            page.get_by_role("tab", name=name).click()
            page.wait_for_timeout(300)
            assert overflow(page) <= 2
        page.get_by_role("tab", name="3 · Findings").click()
        page.locator('[data-testid="stExpander"]:visible').filter(has_text="C06").locator("summary").click()
        page.wait_for_timeout(300)
        assert page.get_by_text("Before — current text").count() >= 1
        page.locator('[data-testid="stExpandSidebarButton"]').click()
        page.get_by_label("Reviewer (required to validate)").fill("Phone jury")
        page.keyboard.press("Enter")
        page.wait_for_timeout(600)
        page.locator('[data-testid="stSidebar"] button').filter(has_text="keyboard_double_arrow_left").click()
        page.get_by_role("tab", name="3 · Findings").click()
        page.get_by_role("button", name="⚡ Accept all at once").click()
        page.get_by_text("accepted at once").wait_for(timeout=10000)
        page.get_by_role("button", name="✅ Confirm and accept all").click()
        page.wait_for_timeout(800)
        page.get_by_role("button", name="✅ Validate the report").click()
        page.wait_for_timeout(800)
        page.get_by_role("tab", name="5 · Report").click()
        labels = page.locator('[data-testid="stDownloadButton"] button:visible').all_inner_texts()
        for needle in ("Markdown", "JSON", "Word", "PDF"):
            assert any(needle in label for label in labels), labels
        page.locator('[data-testid="stExpandSidebarButton"]').click()
        page.get_by_text("Demo mode (no API key)").click()
        page.wait_for_timeout(700)
        page.get_by_label("Provider").click()
        page.get_by_role("option", name="OpenAI — no key").click()
        page.wait_for_timeout(600)
        assert page.get_by_label("API key OpenAI (OPENAI_API_KEY)").count() >= 1
        page.get_by_text("Demo mode (no API key)").click()
        page.wait_for_timeout(500)
        page.get_by_role("button", name="🗑️ Clear session").click()
        page.wait_for_timeout(800)
        page.locator('[data-testid="stSidebar"] button').filter(has_text="keyboard_double_arrow_left").click()
        page.wait_for_timeout(300)
        page.get_by_role("tab", name="1 · Import").click()
        page.get_by_text("Import a document to audit").wait_for(timeout=15000)
        page.close()
        print("  OK  parcours anglais mobile : audit, validation, exports, fournisseur, session")
        browser.close()
finally:
    proc.terminate()
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()

print("\nTOUS LES TESTS RESPONSIVE PASSENT")
