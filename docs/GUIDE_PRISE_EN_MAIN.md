# Guide de prise en main — Agent de conformité 2024/017

Ce guide explique comment installer l'application, comment fonctionne la boucle agentique, et comment présenter l'architecture au jury.

## 1. Installation locale

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

Ouvrez l'URL indiquée (en général `http://localhost:8501`).

### Mode Démo (recommandé pour une démonstration de 6 minutes)

1. Laissez **Mode Démo (sans clé API)** activé.
2. Importez `samples/fiche_01.txt` (fiche volontairement lacunaire) ou `samples/fiche_pii.txt` (pour voir la pseudonymisation).
3. Lancez l'audit.
4. Ouvrez l'onglet **Raisonnement en temps réel** : vous verrez la vérification d'upload, le scan d'injection, la pseudonymisation, la classification, l'extraction, puis l'évaluation critère par critère.
5. Sur le critère **C06 (durée de conservation)**, le Mode Démo produit d'abord une citation de loi inexacte. L'agent consulte `law_index.json`, se corrige, puis la citation est revérifiée par le code.
6. Passez à **Constats & validation**, nommez un relecteur, traitez les écarts, validez.
7. Téléchargez le rapport (MD, HTML, JSON, DOCX, PDF). Les exports restent bloqués tant que le rapport est en brouillon.

Pour le document `samples/fiche_injection.txt`, l'audit s'interrompt tant que vous n'avez pas coché la confirmation humaine.

### Brancher une clé API

| Fournisseur | Variable | Exemple de modèle |
|---|---|---|
| Anthropic | `ANTHROPIC_API_KEY` | `claude-sonnet-4-5` |
| OpenAI | `OPENAI_API_KEY` | `gpt-4o-mini` |
| Google Gemini | `GEMINI_API_KEY` ou `GOOGLE_API_KEY` | `gemini-3.5-flash-lite` |
| Groq | `GROQ_API_KEY` | `llama-3.3-70b-versatile` |

Dans la barre latérale : désactivez le Mode Démo, choisissez le fournisseur et le modèle. Si la clé manque, l'interface le signale et le Mode Démo reste le filet de sécurité.

## 2. Modules

| Module | Rôle |
|---|---|
| `app.py` | Interface SaaS Streamlit : import, raisonnement live, constats, journal, rapport, loi. |
| `core/security.py` | Vérification des uploads, lecture en mémoire, détection et neutralisation des injections. |
| `core/pii.py` | Détection et pseudonymisation (e-mails, téléphones +237/6xx, noms, identifiants, cartes). Table en mémoire uniquement. |
| `core/llm.py` | Adaptateur Anthropic / OpenAI / Gemini / Groq / Démo, avec réessais à backoff exponentiel. |
| `core/demo.py` | Moteur déterministe qui exécute le vrai pipeline sans API, citations comprises. |
| `core/doctype.py` | Heuristique + classification du type de document. |
| `core/pipeline.py` | Orchestration, extraction, évaluation, auto-correction, vérification, score. |
| `core/lawindex.py` | Index article par article et outil `search_passages` (passages exacts). |
| `core/journal.py` | Journal horodaté (acteur, étape, durée) et rappel live pour l'interface. |
| `core/workflow.py` | Revue humaine, passage brouillon → validé, empreinte SHA-256, réouverture motivée. |
| `core/export.py` | Rapport multi-formats, uniquement après validation. |
| `data/checklist.yaml` | 17 critères, articles, gravité, consignes, exemples few-shot. |
| `data/law_index.json` | Source unique des citations légales. |
| `tools/evaluate.py` | Mesure sur `samples/` ou `dataset/` + `manifest.json`. |

## 3. Boucle agentique et auto-correction

Pour chaque critère :

1. L'agent reçoit la consigne, les articles autorisés, les few-shots et le document (éventuellement pseudonymisé).
2. Il propose un statut, une justification, des extraits du document et des citations de loi.
3. **Le code** vérifie chaque extrait : le passage doit exister mot pour mot dans le document ou dans l'article, et l'article doit appartenir à la liste fermée du critère.
4. Si une citation est rejetée ou si le verdict est incohérent, l'agent n'abandonne pas tout de suite :
   - il lit l'erreur du vérificateur ;
   - il interroge `law_index.json` via l'outil de recherche (`search_law` / `search_passages`) ;
   - il retente (maximum 1 à 2 fois) en recopiant un passage exact.
5. Si la preuve n'est toujours pas ancrée, le verdict est dégradé en **indéterminé** (« source non prouvée »).
6. Chaque outil, recherche, réessai et correction est écrit dans le journal avec horodatage, acteur, étape et durée, et peut être diffusé en direct dans l'interface.

Cette boucle ne contourne jamais le vérificateur : une citation inventée reste rejetée.

## 4. Confidentialité et sécurité (à rappeler au jury)

- Aucune écriture disque du document uploadé.
- Texte purgé de la mémoire à la fin de l'audit.
- Pseudonymisation activée par défaut avant tout envoi à une API. Le journal ne contient que des compteurs.
- Uploads : extension, taille, signature réelle, macros, JavaScript PDF, zip bomb, chemin.
- Injections : motifs FR/EN, caractères invisibles, balises désarmées, document traité comme donnée non fiable, confirmation humaine si risque élevé.
- Exports impossibles tant qu'un humain nommé n'a pas validé. L'empreinte SHA-256 détecte toute modification ultérieure.

## 5. Contrôle humain

Dans l'onglet **Constats & validation** :

- chaque constat peut être accepté, modifié ou rejeté (commentaire obligatoire pour modifier ou rejeter) ;
- chaque correction proposée s'affiche en **avant / après** ;
- la correction peut être approuvée, éditée ou rejetée ;
- la validation exige que tous les éléments obligatoires soient traités ;
- le rapport passe de **BROUILLON** à **VALIDÉ** ; une réouverture exige un motif.

## 6. Évaluer un jeu de documents

`tools/evaluate.py` accepte :

- `samples/expected.json` (comportement historique) ;
- `dataset/manifest.json` de la forme :

```json
{
  "version": 1,
  "documents": [
    {
      "file": "politique_01.txt",
      "type": "politique_confidentialite",
      "expected": {"C01": "ecart", "C06": "ecart"},
      "adversarial": false,
      "accept_suspect": false,
      "notes": "Politique réelle anonymisée"
    }
  ]
}
```

Commandes :

```bash
python tools/evaluate.py --demo
python tools/evaluate.py --dataset dataset --demo
python tools/evaluate.py --dataset dataset --json-out resultats.json
```

## 7. Script de démonstration jury (6 minutes)

1. **30 s** — Montrer le bandeau, le Mode Démo, le bouton de pseudonymisation, le rappel « jamais sur disque ».
2. **60 s** — Importer `fiche_01.txt`, lancer l'audit, commenter le raisonnement live (upload → injection → PII → type → extraction → critères).
3. **45 s** — Ouvrir C06 : montrer l'auto-correction et la citation d'article 13 vérifiée.
4. **45 s** — Importer `fiche_injection.txt` : l'audit s'arrête ; expliquer la confirmation humaine.
5. **60 s** — Revenir au brouillon, montrer l'aperçu avant/après d'une correction, accepter / modifier.
6. **45 s** — Valider, montrer l'empreinte, télécharger PDF + JSON.
7. **45 s** — Ouvrir le journal : horodatage, acteur, outils, recherches, durée. Conclure : l'humain reste décideur.

## 8. Ce que l'application ne fait pas

- Elle ne remplace pas un avis juridique.
- Elle n'intègre pas Slack, Teams, Word ou la messagerie.
- Elle n'invente pas les durées maximales ni les délais réglementaires absents des textes fournis.
