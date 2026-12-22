"""Vérifie le CSS mobile et la configuration cloud."""
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
app = (ROOT / "app.py").read_text(encoding="utf-8")
assert "@media (max-width: 768px)" in app
assert "overflow-x: auto" in app
assert "min-height: 44px" in app

cfg = tomllib.loads((ROOT / ".streamlit/config.toml").read_text(encoding="utf-8"))
assert cfg["theme"]["primaryColor"].lower() == "#0f6e56"
assert cfg["server"]["maxUploadSize"] == 10
assert cfg["browser"]["gatherUsageStats"] is False
assert "port" not in cfg.get("server", {})

req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
for name in ("streamlit", "pandas", "httpx", "pypdf", "python-docx", "reportlab", "anthropic", "openai", "PyYAML"):
    assert name in req, name

print("TOUS LES CONTRÔLES MOBILE ET CLOUD PASSENT")
