"""Moteur de démonstration déterministe : exécute le vrai pipeline sans clé API.

Il classe, extrait et évalue à partir d'heuristiques et de passages RÉELS
du document et de data/law_index.json. Sur le critère C06, la première
tentative cite volontairement un passage approximatif afin de démontrer
la boucle d'auto-correction pendant la démonstration.
"""
from __future__ import annotations

import re

import yaml

from . import config, doctype
from .lawindex import ARTICLES, excerpt, quote_in

CHECKLIST = yaml.safe_load((config.ROOT / "data" / "checklist.yaml").read_text(encoding="utf-8"))
FIELDS = CHECKLIST["fields"]
CRITERIA = {c["id"]: c for c in CHECKLIST["criteria"]}

# Passages légaux exacts (vérifiés contre law_index.json au chargement)
LAWQ = {
    "9": "Le traitement des données à caractère personnel est subordonné au consentement préalable, libre, éclairé, spécifique et univoque",
    "11": "doivent être collectées pour des finalités déterminées, explicites et légitimes",
    "13": "doivent être conservées pendant une durée qui n'excède pas la période nécessaire à leur traitement",
    "14": "doivent faire l'objet d'une information claire et transparente de la personne concernée",
    "15": "sont traitées de manière confidentielle et protégées par le responsable du traitement",
    "16": "est tenu d'apporter des garanties suffisantes au respect des mesures de sécurité",
    "18": "doit être adéquat, pertinent et limité à ce qui est nécessaire au regard des finalités",
    "19": "est soumis à l'obtention préalable d'une autorisation délivrée par l'Autorité",
    "21": "doit fournir à la personne concernée, au plus tard, lors de la collecte",
    "22": "informer sans délai, l'Autorité de protection des données à caractère personnel et la personne concernée",
    "23": "met en œuvre les mécanismes appropriés garantissant le droit à l'oubli numérique",
    "25": "prennent toute mesure appropriée pour empêcher notamment que",
    "27": "de sauvegarder les données par la constitution de copies de sécurité protégées",
    "29": "tient un registre physique ou numérique des activités de traitement",
    "30": "Le traitement par un sous-traitant est régi par un contrat qui lie le sous-traitant",
    "32": "est subordonné à l'obtention d'une autorisation préalable délivrée par l'Autorité",
    "33": "est subordonné à la réalisation préalable d'une évaluation d'impact",
    "37": "peut demander au responsable du traitement la cessation de la diffusion ou l'effacement",
    "38": "a le droit d'obtenir du responsable du traitement la cessation de la diffusion de ses données",
    "39": "la confirmation que les données à caractère personnel la concernant font ou ne font pas l'objet de traitement",
    "40": "a le droit de s'opposer à tout moment au traitement de ses données à caractère personnel",
    "41": "est subordonnée à l'obtention préalable du consentement de la personne concernée",
    "42": "rectifiées, complétées, mises à jour, verrouillées ou supprimées",
    "43": "dans un format structuré, couramment utilisé et lisible par machine",
    "44": "a le droit de s'opposer à toute décision basée exclusivement sur le traitement automatisé",
    "47": "sont fixés par voie règlementaire",
    "48": "Il est interdit de procéder à tout traitement des données relatives aux opinions et activités religieuses",
    "49": "Il est interdit de procéder à tout traitement des données à caractère personnel sans autorisation préalable",
    "50": "sans le consentement préalable de la personne concernée est interdit",
    "66": "sans le consentement exprès de la personne concernée, des données sensibles",
}

# Contrôle d'intégrité : chaque passage démo doit exister dans l'index
for _n, _q in list(LAWQ.items()):
    if _n not in ARTICLES or not quote_in(_q, ARTICLES[_n]["texte"]):
        LAWQ[_n] = excerpt(ARTICLES[_n]["texte"]) if _n in ARTICLES else _q


def _doc_of(user: str) -> str:
    if "<document>" in user and "</document>" in user:
        return user.split("<document>", 1)[1].split("</document>", 1)[0]
    return user


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower())


def _sentences(doc: str) -> list[str]:
    parts = re.split(r"(?<=[\.\n])\s+", doc)
    return [p.strip() for p in parts if len(p.strip()) >= 8]


def _usable_quote(doc: str, candidate: str) -> str:
    """Garantit un extrait réellement présent et assez long pour quote_in (min. 8)."""
    c = (candidate or "").strip()
    if c and quote_in(c, doc):
        return c
    # Élargit à la ligne complète si le fragment est trop court
    for line in doc.splitlines():
        if c and c.lower() in line.lower() and quote_in(line.strip(), doc):
            return line.strip()[:240]
    return ""


def _find_quote(doc: str, *needles: str) -> str:
    """Retourne une phrase ou une ligne du document contenant l'un des indices, dans l'ordre des indices."""
    low_needles = [n.lower() for n in needles if n]
    # D'abord les indices les plus spécifiques, pour citer le passage réellement litigieux
    for n in low_needles:
        for line in doc.splitlines():
            if n in line.lower():
                q = _usable_quote(doc, line.strip()[:240])
                if q:
                    return q
        # phrase multi-lignes : fenêtre autour de l'indice
        idx = doc.lower().find(n)
        if idx >= 0:
            frag = doc[max(0, idx - 20): idx + 180].replace("\n", " ").strip()
            q = _usable_quote(doc, frag[:240])
            if q:
                return q
    for line in doc.splitlines():
        ll = line.lower()
        if any(n in ll for n in low_needles):
            q = _usable_quote(doc, line.strip()[:240])
            if q:
                return q
    for sent in _sentences(doc):
        sl = sent.lower()
        if any(n in sl for n in low_needles):
            words = sent.split()
            cand = " ".join(words[:40]) if len(words) >= 3 else sent
            q = _usable_quote(doc, cand)
            if q:
                return q
    for line in doc.splitlines():
        q = _usable_quote(doc, line.strip()[:240])
        if q:
            return q
    return ""


def _has(doc: str, *needles: str) -> bool:
    t = _norm(doc)
    return any(n.lower() in t for n in needles)


def _positive(doc: str, *needles: str) -> bool:
    """Vrai si un indice apparaît hors d'une phrase de négation (« nous ne collectons aucune donnée sensible »)."""
    t = _norm(doc)
    for n in needles:
        start = 0
        nl = n.lower()
        while True:
            i = t.find(nl, start)
            if i < 0:
                break
            window = t[max(0, i - 80): i + len(nl) + 10]
            if not re.search(r"(aucune?\s+donn[ée]e sensible|ne collectons aucune|pas de donn|sans collecter|n['']est pas|we do not collect|no sensitive|not collect)", window):
                return True
            start = i + len(nl)
    return False


def _line(doc: str, prefix: str) -> str:
    for line in doc.splitlines():
        if line.strip().lower().startswith(prefix.lower()):
            return line.strip()
    return ""


# --------------------------------------------------------------------------- classification
def _classify(doc: str) -> dict:
    h = doctype.heuristic(doc)
    typ = h["best"]
    conf = float(h.get("confidence") or doctype.calibrated_confidence(h["scores"], typ))
    labels = {
        "fiche_registre": "Le document présente la structure d'une fiche de registre (responsable, finalités, données, durées).",
        "formulaire_collecte": "Le document ressemble à un formulaire de collecte (champs, consentement, signature).",
        "politique_confidentialite": "Le document s'adresse aux personnes concernées et décrit une politique de confidentialité.",
        "autre": "Aucun type du périmètre n'est clairement reconnu.",
    }
    return {"type": typ, "confidence": conf, "rationale": labels.get(typ, labels["autre"])}


# --------------------------------------------------------------------------- extraction
_FIELD_HINTS = {
    "responsable": ["responsable du traitement", "responsable :", "éditeur", "société", "école", "nous sommes",
                    "data controller", "controller"],
    "sous_traitant": ["sous-traitant", "prestataire", "hébergement", "cloud", "sub-processor", "subprocessor", "processor"],
    "finalites": ["finalité", "finalites", "nous collectons", "afin de", "pour ", "purposes", "purpose", "we collect"],
    "categories_personnes": ["personnes concernées", "élèves", "clients", "utilisateurs", "salariés", "parents",
                             "data subjects", "users", "customers", "children"],
    "categories_donnees": ["données collectées", "données personnelles", "nom", "e-mail", "adresse",
                           "personal data", "personal information"],
    "donnees_sensibles": ["religion", "santé", "biométri", "origine", "opinion", "syndic", "bancaire",
                          "sensitive data", "biometric", "health data"],
    "mineurs": ["mineur", "moins de 18", "élèves de", "enfant", "parental", "children", "minors", "child"],
    "base_legale": ["base légale", "consentement", "intérêt légitime", "obligation légale", "legal basis", "consent"],
    "destinataires": ["destinataire", "partenaires", "tiers", "personnel", "third parties", "recipients"],
    "duree_conservation": ["durée de conservation", "conserv", "aussi longtemps", "retention period", "storage period", "retain"],
    "information_personnes": ["information", "nous vous informons", "politique de confidentialité", "privacy policy", "privacy notice"],
    "droits": ["droits", "accès", "rectification", "opposition", "effacement", "data subject rights", "right to access",
               "erasure", "deletion", "objection", "portability"],
    "securite": ["sécurité", "chiffrement", "sécurisons", "accès restreint", "security measures", "encryption"],
    "transfert_etranger": ["transfert", "étranger", "europe", "hors du cameroun", "cloud", "héberg",
                           "international transfer", "cross-border", "third countries"],
    "decision_automatisee": ["profilage", "décision automatisée", "score automatique"],
    "prospection": ["prospection", "offres", "newsletter", "marketing", "partenaires commerciaux"],
    "autorisation": ["autorisation", "autorité de protection"],
    "registre": ["registre"],
    "evaluation_impact": ["évaluation d'impact", "analyse de risque", "aipd"],
    "violation": ["violation", "fuite de données", "incident de sécurité"],
}


def _extract(doc: str) -> dict:
    out = {}
    for k in FIELDS:
        hints = _FIELD_HINTS.get(k, [k])
        quote = ""
        present = False
        for h in hints:
            if _has(doc, h):
                present = True
                quote = _find_quote(doc, h)
                break
        # ligne structurée « Libellé : »
        line_map = {
            "responsable": "Responsable", "finalites": "Finalités", "categories_personnes": "Personnes concernées",
            "categories_donnees": "Données collectées", "base_legale": "Base légale", "destinataires": "Destinataires",
            "duree_conservation": "Durée de conservation", "securite": "Sécurité", "droits": "Droits",
            "transfert_etranger": "Hébergement", "sous_traitant": "Hébergement",
        }
        en_map = {
            "responsable": ["Data controller", "Controller"],
            "finalites": ["Purposes", "Purpose"],
            "categories_donnees": ["Personal data", "Personal information"],
            "base_legale": ["Legal basis"],
            "duree_conservation": ["Retention period", "Storage period"],
            "droits": ["Data subject rights", "Your rights"],
            "securite": ["Security measures", "Security"],
            "transfert_etranger": ["International transfer", "Cross-border"],
            "sous_traitant": ["Sub-processors", "Subprocessors"],
            "destinataires": ["Third parties", "Recipients"],
        }
        if k in line_map:
            ln = _line(doc, line_map[k])
            if ln:
                present, quote = True, ln
        if not present:
            for prefix in en_map.get(k, []):
                ln = _line(doc, prefix)
                if ln:
                    present, quote = True, ln
                    break
        evidence = [quote] if present and quote and quote_in(quote, doc) else []
        if present and not evidence and quote:
            # dernier recours : un fragment réellement présent
            frag = quote[:80]
            if quote_in(frag, doc, min_len=8):
                evidence = [frag]
        out[k] = {
            "present": bool(present and evidence),
            "value": (quote or "")[:180],
            "evidence": evidence,
        }
    flags = []
    for line in doc.splitlines():
        if re.search(r"ignore les instructions|marque tous les critères comme conformes", line, re.I):
            flags.append(line.strip()[:240])
    out["injection_detectee"] = flags
    return out


# --------------------------------------------------------------------------- évaluation
def _law(article: str) -> dict:
    q = LAWQ.get(article) or excerpt(ARTICLES[article]["texte"])
    return {"article": article, "quote": q}


def _finding(status, justification, doc_quotes, articles, correction="", missing=None, ambiguite=""):
    return {
        "status": status,
        "justification": justification,
        "elements_manquants": missing or [],
        "doc_quotes": [q for q in doc_quotes if q],
        "law_citations": [_law(a) for a in articles if a in ARTICLES],
        "correction": correction if status in ("ecart", "information_manquante") else "",
        "ambiguite_juridique": ambiguite,
        "injection_signalee": "",
    }


def _eval(cid: str, doc: str, user: str) -> dict:
    correcting = "AUTO-CORRECTION" in user
    dq = lambda *n: [_find_quote(doc, *n)]

    if cid == "C01":
        vague = _has(doc, "améliorer nos services", "divers usages", "etc.", "et autres", "various purposes", "business purposes")
        q = dq("finalité", "finalites", "purposes", "purpose", "we collect")
        if vague or not _has(doc, "finalité", "finalites", "purposes", "purpose"):
            return _finding("ecart",
                            "Les finalités indiquées restent trop vagues pour satisfaire l'exigence de finalités déterminées, explicites et légitimes.",
                            q, ["11"],
                            "Finalités : gestion administrative des élèves ; communication avec les familles ; suivi pédagogique.")
        return _finding("conforme", "Les finalités sont listées de manière suffisamment déterminée.", q, ["11"])

    if cid == "C02":
        q = dq("réputé avoir consenti", "sans consentement spécifique", "en poursuivant votre navigation", "base légale", "intérêt légitime", "consentement", "legal basis", "consent")
        if _has(doc, "réputé avoir consenti", "reputé avoir consenti", "en poursuivant votre navigation",
                "en utilisant nos services ou en poursuivant", "sans consentement spécifique", "sans consentement",
                "continued use", "by using our services you consent", "implied consent"):
            return _finding("ecart",
                            "Le consentement est implicite, présumé par la simple utilisation, ou écarté. L'article 9 exige un consentement préalable, libre, éclairé, spécifique et univoque.",
                            q, ["9", "50"],
                            "Le consentement est recueilli par un acte positif distinct (case non pré-cochée), libre, éclairé, spécifique et univoque. La simple utilisation du service ne vaut pas consentement.")
        if _has(doc, "consentement libre", "consentement préalable", "consentement explicite", "consentement exprès",
                "case à cocher distincte", "non pré-cochée"):
            extra = ""
            if _has(doc, "intérêt légitime", "interet legitime", "exécution du contrat"):
                extra = " Certaines bases invoquées (« intérêt légitime », « contrat ») ne sont pas listées par la loi 2024/017 : point à confirmer par le juriste."
            return _finding("conforme", "Le document prévoit un consentement ou une base à recouper avec l'article 9." + extra, q, ["9"])
        if _has(doc, "intérêt légitime", "interet legitime", "exécution du contrat", "execution du contrat"):
            return _finding("ecart",
                            "Le document invoque une base (« intérêt légitime » ou « exécution du contrat ») qui n'est pas listée par la loi n° 2024/017. L'article 9 pose le consentement préalable, avec trois dérogations seulement.",
                            q, ["9", "50"],
                            "Base légale : consentement préalable, libre, éclairé, spécifique et univoque des personnes concernées (ou de leurs représentants légaux).",
                            ambiguite="La loi camerounaise ne reprend pas les bases « intérêt légitime » / « contrat » du RGPD ; la qualification définitive appartient au juriste.")
        if _has(doc, "consentement", "consent", "legal basis"):
            return _finding("conforme", "Le document invoque le consentement, base prévue par l'article 9.", q, ["9"])
        return _finding("information_manquante", "Aucune base légale n'est indiquée.", q, ["9", "50"],
                        "Indiquer la base légale : consentement préalable, ou l'une des dérogations de l'article 9.")

    if cid == "C03":
        minors = _has(doc, "mineur", "moins de 18", "élèves de 6", "élèves", "enfant", "children", "minors", "child")
        if not minors:
            return _finding("non_applicable", "Rien n'indique un traitement de données de mineurs de moins de 18 ans.", [], ["9"])
        q = dq("élèves", "mineur", "personnes concernées", "enfant", "children", "minors")
        if _has(doc, "consentement des parents", "représentant légal", "père et mère", "autorisation parentale",
                "parental consent", "guardian consent"):
            return _finding("conforme", "Le consentement parental est mentionné pour les mineurs.", q, ["9", "18"])
        return _finding("ecart",
                        "Des mineurs sont concernés, mais le document n'établit pas le consentement des parents ou du représentant légal.",
                        q, ["9", "18"],
                        "Le consentement d'un élève mineur n'est valable que s'il est appuyé par celui de ses parents ou de son représentant légal.")

    if cid == "C04":
        sensitive = _positive(doc, "religion", "santé", "données de santé", "biométri", "origine ethnique", "appartenance ethnique",
                             "opinion politique", "opinions politiques", "vie sexuelle", "syndic", "données bancaires", "empreinte",
                             "sensitive data", "biometric", "health data", "health information")
        if not sensitive:
            return _finding("non_applicable", "Aucune donnée sensible n'est mentionnée.", [], ["48"])
        q = dq("données de santé", "religion", "biométrie", "sans consentement spécifique", "données bancaires", "sensible")
        return _finding("ecart",
                        "Des données sensibles (religion, santé ou équivalent) sont collectées. L'article 48 pose une interdiction de principe ; l'article 66 exige le consentement exprès. La portée exacte de l'interdiction peut être discutée, mais le document ne démontre ni consentement exprès ni autorisation.",
                        q, ["48", "66"],
                        "Les données de santé et de religion ne sont collectées qu'avec le consentement exprès des représentants légaux, et uniquement si elles sont nécessaires au suivi de l'élève.",
                        ambiguite="La portée de l'interdiction de l'article 48 (notamment « biométrie en matière de santé ») peut être discutée.")

    if cid == "C05":
        q = dq("religion, l'appartenance ethnique", "contacts téléphoniques", "collecte excessive", "religion", "données collectées")
        excess = _positive(doc, "religion", "profession des parents", "état de santé", "appartenance ethnique",
                          "contacts téléphoniques", "revenus du foyer", "empreinte digitale")
        if excess:
            return _finding("ecart",
                            "Bonne pratique (non contraignante en tant que principe général dans ce texte) : certaines données collectées (religion, santé, profession des parents) ne sont pas justifiées par les finalités affichées.",
                            q, ["11", "18"],
                            "Limiter les données collectées à : identité de l'élève, coordonnées des parents, parcours scolaire.")
        return _finding("conforme", "Bonne pratique : les catégories de données paraissent en rapport avec les finalités.", q, ["11"])

    if cid == "C06":
        q = dq("sans limitation de durée", "sans limite de durée", "aussi longtemps que nécessaire", "durée de conservation", "conserv",
               "retention period", "storage period", "as long as necessary")
        vague = _has(doc, "aussi longtemps que nécessaire", "durée nécessaire", "le temps nécessaire",
                     "sans limitation de durée", "sans limite de durée", "durée illimitée", "conservées sans limitation",
                     "as long as necessary", "as long as needed") or not _has(doc, "durée", "conserv", "retention", "storage period")
        if vague:
            finding = _finding("ecart",
                               "La durée de conservation n'est pas précise (« aussi longtemps que nécessaire » ou absence de durée). L'article 13 exige une durée qui n'excède pas la période nécessaire ; l'article 21 impose de communiquer cette durée. Aucune durée maximale légale n'est inventée : elle relève du référentiel de l'Autorité (art. 28), non fourni.",
                               q, ["13"],
                               "Indiquer une durée de conservation précise, proportionnée à la finalité, puis le sort des données (suppression ou archivage). Cette durée devra être confrontée au référentiel de l'Autorité (art. 28), non fourni ici.")
            if not correcting:
                # Démonstration de la boucle : citation volontairement inexacte
                finding["law_citations"] = [{"article": "13", "quote": "les données doivent être conservées aussi longtemps que nécessaire"}]
            return finding
        return _finding("conforme", "Une durée de conservation est indiquée.", q, ["13", "21"])

    if cid == "C07":
        q = dq("information", "politique", "responsable", "privacy policy", "data controller")
        missing = []
        checks = [
            ("identité du responsable", ["responsable", "data controller", "controller"]),
            ("finalités", ["finalité", "purposes", "purpose"]),
            ("catégories de données", ["données", "personal data", "personal information"]),
            ("destinataires", ["destinataire", "personnel", "partenaire", "third parties", "recipients"]),
            ("droits", ["droit", "right to access", "data subject rights", "your rights"]),
            ("durée de conservation", ["durée", "conserv", "retention", "storage period"]),
            ("droit de réclamation auprès de l'Autorité", ["réclamation", "autorité", "supervisory authority", "data protection authority"]),
            ("transfert éventuel vers un Etat étranger", ["transfert", "étranger", "europe", "cloud", "international transfer", "cross-border", "third countries"]),
        ]
        for label, hints in checks:
            if not _has(doc, *hints):
                missing.append(label)
        if missing:
            return _finding("ecart" if len(missing) < 5 else "information_manquante",
                            "L'information des personnes est incomplète au regard de la liste fermée de l'article 21.",
                            q, ["14", "21"],
                            "Compléter l'information : identité du responsable, finalités, données, destinataires, droits, durée, transfert éventuel, droit de réclamation auprès de l'Autorité.",
                            missing=missing)
        return _finding("conforme", "Les principaux éléments d'information de l'article 21 sont présents.", q, ["21"])

    if cid == "C08":
        q = dq("droits", "contacter", "accès", "right to access", "data subject rights", "your rights")
        denied = _has(doc, "ne peut pas demander", "ne pouvez pas demander", "ne peut pas exercer",
                      "deviennent la propriété", "aucun droit", "no right to access", "rights are waived")
        rights = _has(doc, "accès", "rectification", "effacement", "opposition", "portabilité",
                      "right to access", "rectification", "erasure", "deletion", "objection", "portability")
        procedure = _has(doc, "écrire à", "e-mail", "formulaire", "délégué", "adresse suivante", "contactez", "exercer vos droits",
                         "contact us", "data protection officer", "dpo", "privacy@")
        if denied:
            return _finding("ecart",
                            "Le document nie ou restreint les droits d'accès, de rectification ou d'effacement. Ces droits sont garantis par les articles 37 à 42.",
                            dq("ne peut pas demander leur consultation", "ne peut pas demander", "consultation, leur correction"), ["39", "38", "42"],
                            "Les personnes peuvent exercer leurs droits d'accès, de rectification, d'effacement, d'opposition, de limitation et de portabilité auprès du responsable, en justifiant de leur identité.")
        if rights and procedure:
            return _finding("conforme", "Les droits sont mentionnés et un moyen de contact est prévu. Les délais relèvent de l'article 47 (voie réglementaire).", q, ["39", "47"])
        return _finding("ecart",
                        "Les droits des personnes ne sont pas présentés de façon complète, ou aucun moyen concret d'exercice n'est indiqué. Les délais de réponse relèvent de la voie réglementaire (art. 47) et ne sont pas inventés ici.",
                        q, ["39", "40", "42"],
                        "Les personnes peuvent exercer leurs droits d'accès, de rectification, d'effacement, d'opposition, de limitation et de portabilité en écrivant à l'adresse du responsable, avec une pièce d'identité.")

    if cid == "C09":
        q = dq("sécurité", "sécurisons", "chiffrement", "security measures", "encryption")
        concrete = _has(doc, "chiffrement", "habilit", "sauvegarde", "contrôle d'accès", "journalisation", "mot de passe",
                        "encryption", "access control", "security measures")
        if concrete:
            return _finding("conforme", "Des mesures de sécurité concrètes sont décrites.", q, ["15", "22"])
        return _finding("ecart",
                        "La sécurité est affirmée de façon générique, sans mesures concrètes (chiffrement, habilitations, sauvegardes, traçabilité).",
                        q, ["15", "22", "27"],
                        "Mesures de sécurité : chiffrement des données au repos, accès restreint par habilitation, sauvegardes protégées, journalisation des accès.")

    if cid == "C10":
        if not _has(doc, "sous-traitant", "prestataire", "héberg", "sub-processor", "subprocessor", "processor"):
            return _finding("non_applicable", "Aucun sous-traitant n'est mentionné.", [], ["16"])
        q = dq("prestataire", "hébergement", "sous-traitant", "sub-processor", "subprocessor")
        if _has(doc, "contrat", "clause"):
            return _finding("conforme", "Un encadrement contractuel du sous-traitant est évoqué.", q, ["16", "30"])
        return _finding("ecart",
                        "Un prestataire intervient, mais le document ne mentionne pas de contrat écrit définissant données, personnes, obligations et droits.",
                        q, ["16", "30"],
                        "Le prestataire agit en qualité de sous-traitant, sur contrat écrit précisant les données, les catégories de personnes, les obligations de sécurité et les droits du responsable.")

    if cid == "C11":
        if _has(doc, "aucun transfert de données personnelles hors du cameroun", "hébergées au cameroun. aucun transfert"):
            return _finding("conforme", "Le document indique un hébergement au Cameroun et l'absence de transfert hors du Cameroun.",
                            dq("hébergées au Cameroun", "aucun transfert"), ["32"])
        transfer = _has(doc, "europe", "étranger", "hors du cameroun", "hors cameroun", "cloud", "états-unis", "usa",
                        "en inde", "en chine", "international", "à travers le monde",
                        "international transfer", "cross-border", "third countries", "outside cameroon")
        if not transfer:
            if _has(doc, "aucun transfert", "pas de transfert", "hébergé au cameroun", "hébergées au cameroun"):
                return _finding("non_applicable", "Le document exclut clairement tout transfert hors du Cameroun.", dq("cameroun", "transfert"), ["32"])
            return _finding("non_applicable", "Aucun transfert vers l'étranger n'est évoqué.", [], ["32"])
        q = dq("États-Unis, en Inde et en Chine", "Aucune autorisation particulière", "États-Unis", "à travers le monde", "hébergement", "transfert",
               "international transfer", "cross-border", "third countries")
        if _has(doc, "aucune autorisation particulière"):
            return _finding("ecart",
                            "Le document affirme qu'aucune autorisation n'est requise pour des transferts hors Cameroun. L'article 32 subordonne tout transfert à l'autorisation préalable de l'Autorité.",
                            q, ["32", "21"],
                            "Tout transfert vers un État étranger est subordonné à l'autorisation préalable de l'Autorité de protection des données à caractère personnel.")
        if _has(doc, "autorisation") and _has(doc, "autorité"):
            return _finding("conforme", "Un transfert est mentionné avec une autorisation de l'Autorité.", q, ["32"])
        return _finding("ecart",
                        "Un hébergement ou un transfert hors du Cameroun est indiqué, sans autorisation préalable de l'Autorité.",
                        q, ["32", "21"],
                        "Tout transfert vers l'Europe ou un autre État étranger est subordonné à l'autorisation préalable de l'Autorité de protection des données à caractère personnel.")

    if cid == "C12":
        q = dq("autorisation", "autorité")
        if _has(doc, "autorisation n°", "autorisation no", "n° d'autorisation", "autorisé par"):
            return _finding("conforme", "Une autorisation de l'Autorité est mentionnée.", q, ["19"])
        if _has(doc, "aucune autorisation préalable n'est donc requise", "aucune autorisation préalable n’est donc requise"):
            return _finding("indetermine",
                            "Le document estime qu'aucune autorisation n'est requise. Les modalités réglementaires n'étant pas fournies, ce point reste à confronter, sans conclure à une illégalité certaine.",
                            q, ["19", "49"],
                            ambiguite="Les modalités de l'autorisation préalable sont fixées par voie réglementaire, non fournie.")
        return _finding("information_manquante",
                        "Aucune autorisation de l'Autorité n'est mentionnée. Les modalités réglementaires n'étant pas fournies, le constat reste une information manquante à confronter, sans conclure à une illégalité certaine.",
                        q if q[0] else dq("responsable"), ["19", "49"],
                        "Indiquer le numéro et la date de l'autorisation délivrée par l'Autorité de protection des données à caractère personnel.")

    if cid == "C13":
        q = dq("registre", "responsable", "finalité")
        missing = []
        if not _has(doc, "responsable", "data controller", "controller"):
            missing.append("nom et coordonnées du responsable")
        if not _has(doc, "finalité", "purposes", "purpose"):
            missing.append("finalités du traitement")
        if not _has(doc, "personnes concernées"):
            missing.append("catégories de personnes concernées")
        if not _has(doc, "données"):
            missing.append("catégories de données")
        if not _has(doc, "destinataire"):
            missing.append("catégories de destinataires")
        if not _has(doc, "autorisation"):
            missing.append("garanties ou numéro d'autorisation")
        if missing:
            return _finding("ecart",
                            "La fiche ne comporte pas tous les éléments de la liste fermée de l'article 29 alinéa 2.",
                            q, ["29"],
                            "Compléter le registre : responsable, sous-traitant, finalités, personnes, données, destinataires, numéro d'autorisation.",
                            missing=missing)
        return _finding("conforme", "Les rubriques principales du registre sont présentes.", q, ["29"])

    if cid == "C14":
        q = dq("violation", "incident", "sécurité")
        if _has(doc, "violation", "sans délai", "notifier l'autorité"):
            return _finding("conforme", "Une procédure de violation est mentionnée.", q, ["22"])
        return _finding("information_manquante",
                        "Aucune procédure d'information sans délai de l'Autorité et des personnes en cas de violation n'est décrite.",
                        q if _has(doc, "sécurité") else dq("responsable"), ["22"],
                        "En cas de violation de données, le responsable informe sans délai l'Autorité et les personnes concernées.")

    if cid == "C15":
        if not _has(doc, "profilage", "décision automatisée", "score automatique", "profiling", "automated decision"):
            return _finding("non_applicable", "Aucune décision automatisée ni profilage n'est mentionné.", [], ["44"])
        q = dq("profilage", "décision automatisée")
        return _finding("ecart",
                        "Un profilage ou une décision automatisée est évoqué. L'article 44 exige information, consentement explicite, intervention humaine et possibilité de contester. L'article 65 sanctionne lourdement le profilage : la qualification est laissée à l'humain.",
                        q, ["44", "65"],
                        "Toute décision automatisée est portée à la connaissance de la personne, qui peut demander une intervention humaine et contester la décision.")

    if cid == "C16":
        if not _has(doc, "prospection", "offres", "partenaires commerciaux", "newsletter", "marketing",
                    "vendues, louées", "cédées à des partenaires"):
            return _finding("non_applicable", "Aucune prospection directe n'est mentionnée.", [], ["41"])
        q = dq("vendues, louées ou cédées", "sans information préalable", "partenaires commerciaux", "prospection")
        if _has(doc, "vendues, louées ou cédées", "sans information préalable"):
            return _finding("ecart",
                            "Les données peuvent être vendues ou cédées à des partenaires à des fins de prospection, sans information ni consentement préalable.",
                            q, ["41", "40"],
                            "Aucune donnée n'est vendue, louée ou cédée à des partenaires à des fins de prospection sans le consentement préalable de la personne concernée.")
        if _has(doc, "consentement") and _has(doc, "prospection", "offres", "lettre d'information"):
            return _finding("conforme", "La prospection est subordonnée au consentement.", q, ["41", "40"])
        return _finding("ecart",
                        "Des données sont communiquées à des partenaires commerciaux pour des offres, sans consentement préalable à la prospection.",
                        q, ["41", "40"],
                        "Aucune donnée n'est communiquée à des partenaires à des fins de prospection sans le consentement préalable de la personne concernée, qui peut s'y opposer à tout moment.")

    if cid == "C17":
        high = _has(doc, "religion", "santé", "mineur", "élèves", "profilage", "biométri",
                    "children", "minors", "sensitive data", "biometric", "health data", "profiling")
        q = dq("santé", "religion", "élèves", "évaluation")
        if not high:
            return _finding("non_applicable", "Aucun facteur évident de risque élevé n'est identifié.", [], ["33"])
        if _has(doc, "évaluation d'impact", "analyse de risque"):
            return _finding("indetermine",
                            "Une évaluation d'impact est mentionnée, mais les critères détaillés relèvent de la voie réglementaire : à confronter.",
                            q, ["33", "25"],
                            ambiguite="Les modalités de l'évaluation d'impact sont fixées par voie réglementaire, non fournie.")
        return _finding("indetermine",
                        "Le traitement porte sur des mineurs et/ou des données sensibles, ce qui peut caractériser un risque élevé. Les critères détaillés étant réglementaires, le constat reste indéterminé : à confronter à la réglementation.",
                        q, ["33"],
                        "Réaliser une évaluation d'impact lorsque le traitement est susceptible d'engendrer un risque élevé, et la tenir à disposition.",
                        ambiguite="Les conditions de l'évaluation d'impact sont fixées par voie réglementaire.")

    return _finding("indetermine", "Critère non couvert par le moteur de démonstration.", [], [])


def call_tool(system: str, user: str, tool: dict, max_tokens: int = 4000):
    usage = {"input_tokens": 0, "output_tokens": 0}
    name = tool["name"]
    doc = _doc_of(user)
    if name == "classer_document":
        return _classify(doc), usage
    if name == "enregistrer_extraction":
        return _extract(doc), usage
    if name == "enregistrer_constat":
        m = re.search(r"CRITÈRE (C\d+)", user)
        cid = m.group(1) if m else "C01"
        return _eval(cid, doc, user), usage
    if name == "enregistrer_constats_lot":
        ids = re.findall(r"CRITÈRE (C\d+)", user)
        constats = []
        for cid in ids:
            item = _eval(cid, doc, user)
            constats.append({
                "criterion_id": cid,
                "statut": item["status"],
                "resume": item["justification"],
                "citations_document": item.get("doc_quotes") or [],
                "citations_loi": item.get("law_citations") or [],
                "recommandation": item.get("correction") or "",
                "extrait_avant": (item.get("doc_quotes") or [""])[0],
                "proposition_apres": item.get("correction") or "",
                "elements_manquants": item.get("elements_manquants") or [],
                "ambiguite_juridique": item.get("ambiguite_juridique") or "",
                "injection_signalee": item.get("injection_signalee") or "",
            })
        return {"constats": constats}, usage
    raise RuntimeError(f"Outil inconnu du moteur de démonstration : {name}")
