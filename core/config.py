import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODEL = os.getenv("MODEL", "claude-sonnet-5-5")
PROMPT_VERSION = "v2"
STATUSES = ["conforme", "ecart", "information_manquante", "indetermine", "non_applicable"]
STATUS_LABEL = {
    "conforme": "Conforme",
    "ecart": "Écart",
    "information_manquante": "Information manquante",
    "indetermine": "Indéterminé (à valider)",
    "non_applicable": "Non applicable",
    "rejete": "Écarté par l'humain",
}
LEVELS = ["critique", "haute", "moyenne", "faible"]
LEVEL_WEIGHT = {"critique": 4, "haute": 3, "moyenne": 2, "faible": 1}

# Limites d'upload
ALLOWED_EXT = {".pdf", ".docx", ".txt", ".md"}
MAX_UPLOAD_MB = 10
MAX_PDF_PAGES = 100
MAX_TEXT_CHARS = 150_000
MIN_TEXT_CHARS = 200
