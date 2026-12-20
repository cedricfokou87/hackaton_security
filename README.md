# Agent de conformité — Loi n° 2024/017 (Cameroun)

## Lancer
    pip install -r requirements.txt
    export ANTHROPIC_API_KEY=...          # optionnel : export MODEL=claude-sonnet-5-5
    streamlit run app.py
    python tests/test_e2e.py              # tests sans clé API (faux LLM) : sécurité, pipeline, workflow, exports
    python tests/test_ui_smoke.py         # smoke test de l'interface
    python tools/evaluate.py              # performance sur fiches à défauts connus (clé API requise)
    python tools/build_law_index.py       # régénère data/law_index.json

## Fonctionnalités → code
| Fonctionnalité | Où |
|---|---|
| Import de document (pdf, docx, txt, md) en mémoire | `core/security.py: read_document`, `app.py` onglet 1 |
| Vérification des uploads (extension, taille, signature, macros, JS PDF, zip bomb, chemin) | `security.verify_upload` |
| Protection et signalement des injections de prompt (détection FR/EN, caractères invisibles, désarmement des balises, consigne « donnée non fiable », signalement par le modèle, confirmation humaine si risque élevé) | `security.scan_injection / sanitize`, prompts, `pipeline.run_audit` |
| Identification du type de document (heuristique + modèle) | `core/doctype.py` |
| Extraction JSON avec extrait exact par champ (20 champs) | `pipeline.extract` |
| Grille de contrôle (17 critères, articles, gravité, consignes) | `data/checklist.yaml` |
| Vérification critère par critère | `pipeline.evaluate_one` |
| Métriques d'évaluation | `pipeline.compute_metrics`, `tools/evaluate.py` |
| Citations : article + passage exact de la loi + passage exact du document, vérifiés par code | `pipeline.verify`, `lawindex.py` |
| Classification par niveau de gravité | `pipeline.level_for` |
| Score global (pondéré, avec fourchette min/max pour les indéterminés) | `pipeline.compute_score` |
| Journal horodaté (étapes, ressources, acteur), affiché dans l'interface | `core/journal.py`, onglet 3 |
| Garde-fous : jamais d'article inventé, « source non prouvée » signalée, verdicts dégradés | `pipeline.verify`, prompts |
| Index de la loi article par article (numéro, titre, thème, texte exact) | `data/law_index.json`, onglet 5 |
| Approuver / rejeter / modifier chaque constat et chaque correction | `core/workflow.py`, onglet 2 |
| BROUILLON → VALIDÉ avec le nom du relecteur, horodatage, empreinte ; réouverture motivée | `workflow.validate / reopen` |
| Rapport et exports (MD, HTML, JSON, DOCX, PDF) **uniquement après validation** | `core/export.py` |
| Aucune conservation au-delà de la session | texte purgé après l'audit, aucune écriture disque, bouton « Effacer la session » |

## Limites à connaître / à faire
- `data/law_index.json` est une transcription du PDF scanné : à relire mot à mot (les citations sont vérifiées contre ce fichier).
- `data/checklist.yaml` doit être validé par un juriste (surtout C02 base légale, C04 données sensibles, C05 minimisation).
- Textes réglementaires non fournis (référentiel de l'Autorité, décret, durées maximales) : l'agent doit répondre « à confronter », jamais inventer.
- Détection d'injection : couche de défense, pas une garantie. Elle est complétée par la vérification des citations et la validation humaine.
- Le texte du document est envoyé à l'API du modèle pour analyse : à mentionner aux utilisateurs.
- PDF scannés : OCR à faire avant import.
- Les statuts attendus de `samples/expected.json` sont à faire valider avant de présenter des chiffres de performance.
