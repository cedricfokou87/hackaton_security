# Agent de conformité — Loi n° 2024/017 (Cameroun)

Application web d'aide à l'audit des fiches de registre, formulaires de collecte et politiques de confidentialité.
L'agent produit des constats **sourcés** (passage du document + article de loi), vérifiés **par le code**, puis un humain valide avant tout export.

## Lancer

```bash
pip install -r requirements.txt
streamlit run app.py
```

Sans clé API, laissez le **Mode Démo** activé : le pipeline réel s'exécute (contrôles d'upload, injections, pseudonymisation, classification, extraction, évaluation, auto-correction des citations, score, journal, validation humaine, exports).

Avec une clé, désactivez le Mode Démo et choisissez le fournisseur dans la barre latérale :

```bash
export ANTHROPIC_API_KEY=...     # ou OPENAI_API_KEY / GEMINI_API_KEY / GROQ_API_KEY / XAI_API_KEY / OPENROUTER_API_KEY
# optionnel :
export LLM_PROVIDER=anthropic   # anthropic | openai | gemini | groq | xai | openrouter | custom | demo
export CUSTOM_BASE_URL=http://localhost:11434/v1   # DeepSeek, Mistral, Ollama, LM Studio…
export CUSTOM_MODEL=llama3.1
export MODEL=claude-sonnet-4-5
export DEMO_MODE=1              # force le Mode Démo
export PII_MASKING=1            # 0 pour désactiver la pseudonymisation par défaut
```

## Tests et évaluation

```bash
python tests/test_e2e.py         # sécurité, pipeline, PII, démo, auto-correction, workflow, exports
python tests/test_ui_smoke.py    # smoke test de l'interface
python tools/evaluate.py --demo  # performance sur samples/ (Mode Démo)
python tests/test_dataset.py         # benchmark des 21 documents classés
python tools/benchmark_dataset.py    # régénère docs/RESULTATS_TESTS.md
python tools/evaluate.py --dataset dataset --demo
python tools/build_law_index.py  # régénère data/law_index.json
```

Le dossier `dataset/` contient 21 documents classés (`manifest.json`, politiques réelles, témoins synthétiques, non-conformités, pièges d'injection). L'interface permet de les choisir sans les téléverser. Les résultats du banc d'essai sont dans [`docs/RESULTATS_TESTS.md`](docs/RESULTATS_TESTS.md).

## Fonctionnalités → code

| Fonctionnalité | Où |
|---|---|
| Import en mémoire (pdf, docx, txt, md) | `core/security.py`, `app.py` |
| Vérification stricte des uploads | `security.verify_upload` |
| Défense contre les injections de prompt | `security.scan_injection / sanitize`, prompts |
| Pseudonymisation PII avant tout appel externe | `core/pii.py` |
| Multi-fournisseurs + réessais | `core/llm.py`, `core/config.py` |
| Mode Démo hors ligne | `core/demo.py` |
| Classification du type de document | `core/doctype.py` |
| Extraction JSON avec extraits exacts | `pipeline.extract` |
| Grille + few-shot | `data/checklist.yaml`, `pipeline.build_eval_prompt` |
| Boucle d'auto-correction des citations | `pipeline.evaluate_one`, `lawindex.search_passages` |
| Vérification déterministe des citations | `pipeline.verify` |
| Journal horodaté + rappel live | `core/journal.py`, onglet Raisonnement |
| Contrôle humain brouillon → validé + empreinte SHA-256 | `core/workflow.py` |
| Exports MD, HTML, JSON, DOCX, PDF après validation | `core/export.py` |
| Évaluation sur samples ou dataset | `tools/evaluate.py` |

## Architecture en une phrase (pour le jury)

Le document n'est jamais écrit sur disque. Il est contrôlé, éventuellement pseudonymisé, puis lu critère par critère. Toute citation est recopiée puis vérifiée contre le texte source ; si elle est fausse, l'agent consulte l'index de la loi et se corrige (1 à 2 essais) avant de basculer en « indéterminé ». Un humain nommé valide le brouillon ; l'empreinte SHA-256 verrouille le rapport ; les exports restent fermés jusque-là.

## Documentation

Guide détaillé : [`docs/GUIDE_PRISE_EN_MAIN.md`](docs/GUIDE_PRISE_EN_MAIN.md)

## Limites à connaître

- `data/law_index.json` est une transcription du PDF scanné : à relire mot à mot.
- `data/checklist.yaml` doit être validé par un juriste (surtout C02, C04, C05).
- Les textes réglementaires (référentiel de l'Autorité, durées maximales, délais) ne sont pas fournis : l'agent doit répondre « à confronter ».
- La détection d'injection et la pseudonymisation sont des couches de défense, pas des garanties absolues.
- En Mode Démo, les verdicts sont heuristiques : ils servent la démonstration, pas un avis juridique.
- PDF scannés : OCR à faire avant import.
- Les statuts attendus de `samples/expected.json` restent à faire valider avant de présenter des chiffres de performance.
