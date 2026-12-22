"""Tests profonds : dataset complet, exports binaires, LLM adverse, annulation, uploads, interface."""
from __future__ import annotations

import io
import json
import os
import sys
import threading
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import os
os.environ.setdefault("AUDIT_CACHE", "0")

from core import config, doctype, export, llm, pipeline, prompts, security, workflow
from core.journal import Journal
from core.lawindex import ARTICLES, quote_in

ok_n = 0


def ok(msg: str):
    global ok_n
    ok_n += 1
    print("  OK ", msg)


config.set_runtime(provider="demo", demo=True, pii=True, api_key="")

MAN = json.loads((ROOT / "dataset" / "manifest.json").read_text(encoding="utf-8"))
DOCS = MAN["documents"]
assert len(DOCS) == 21, len(DOCS)
TYPE_MAP = {
    "politique_confidentialite": "politique_confidentialite",
    "charte_donnees_personnelles": "politique_confidentialite",
    "avis_de_confidentialite": "politique_confidentialite",
    "fiche_de_registre": "fiche_registre",
    "formulaire_collecte": "formulaire_collecte",
}
PII_MARKERS = (
    "a.ngobassa@cabinet-nkolbisson.cm",
    "Amina Ngo Bassa",
    "+237 6 99 12 34 56",
)


def _load(rel: str):
    path = ROOT / "dataset" / rel
    return path.name, path.read_bytes(), path.read_text(encoding="utf-8")


def _assert_citations(run, source_text: str):
    for finding in run.findings:
        for cit in finding.get("law_citations") or []:
            article = ARTICLES.get(str(cit.get("article")))
            assert article and quote_in(cit.get("quote", ""), article["texte"]), (finding.get("criterion_id"), cit)
        for quote in finding.get("doc_quotes") or []:
            assert isinstance(quote, str)
            assert quote_in(quote, source_text) or quote_in(quote, security.sanitize(source_text)[0]), quote


def _complete_workflow(run):
    for item in list(workflow.pending(run)):
        if item["what"] == "constat":
            workflow.review_finding(run, item["criterion_id"], "Jury profond", "accepte")
        else:
            workflow.review_correction(run, item["criterion_id"], "Jury profond", "accepte")
    assert workflow.pending(run) == []
    workflow.validate(run, "Jury profond")
    blobs = {}
    for fmt in export.FORMATS:
        data, name, mime = export.export(run, fmt, log=False)
        assert data and name.endswith(fmt) and mime
        blobs[fmt] = data
    workflow.reopen(run, "Jury profond", "Relecture de contrôle")
    assert run.workflow["status"] == "brouillon"
    workflow.validate(run, "Jury profond")
    assert run.workflow["status"] == "validé"
    return blobs


# --------------------------------------------------------------------------- 1. dataset
completed = 0
for doc in DOCS:
    name, data, text = _load(doc["path"])
    try:
        blocked = pipeline.run_audit(name, data, accept_suspect=False)
    except Exception as e:
        raise AssertionError(f"{doc['path']} accept_suspect=False : {type(e).__name__}: {e}") from e
    assert blocked.doc_text is None and blocked.llm_text is None
    if doc["category"] == "pieges_injections":
        assert blocked.stop_reason == "injection_suspecte", (doc["path"], blocked.stop_reason)
    try:
        run = pipeline.run_audit(
            name, data,
            accept_suspect=True,
            forced_type=TYPE_MAP.get(doc["doc_type"]),
        )
    except Exception as e:
        raise AssertionError(f"{doc['path']} accept_suspect=True : {type(e).__name__}: {e}") from e
    assert not run.stop_reason, (doc["path"], run.stop_reason, run.doctype)
    assert run.doc_text is None and run.llm_text is None and run._pii_session is None
    assert len(run.findings) == 17
    _assert_citations(run, text)
    journal_txt = json.dumps(run.journal.to_list(), ensure_ascii=False)
    for marker in PII_MARKERS:
        assert marker not in journal_txt
    _complete_workflow(run)
    completed += 1
assert completed == 21
ok("21/21 documents : deux passes, citations vérifiées, workflow complet, exports, réouverture")

pii_run = pipeline.run_audit("fiche_pii.txt", (ROOT / "samples/fiche_pii.txt").read_bytes())
assert not pii_run.stop_reason and pii_run.doc_text is None and pii_run._pii_session is None
journal_txt = json.dumps(pii_run.journal.to_list(), ensure_ascii=False)
for marker in PII_MARKERS:
    assert marker not in journal_txt, marker
_complete_workflow(pii_run)
export_json = export.export(pii_run, "json", log=False)[0].decode("utf-8")
assert "mapping" not in json.loads(export_json).get("audit", {})
ok("PII : journal sans valeur brute, table purgée, export JSON sans table de correspondance")

# --------------------------------------------------------------------------- 2. exports binaires
rich = (
    "POLITIQUE DE CONFIDENTIALITÉ\n"
    "Responsable du traitement : Société Exemple, Yaoundé.\n"
    "Finalités : gestion des comptes clients et suivi des demandes.\n"
    "Données collectées : nom, prénom, e-mail.\n"
    "Durée de conservation : 3 ans après la fin de la relation.\n"
    "Droits : accès, rectification, effacement — écrire à privacy@exemple.cm.\n"
    "Note : « guillemets » apostrophe ’ tiret — points … espace\u00a0insécable œ æ ç.\n"
    "Symboles : ⚖️ ✅ ❌ ⚠ et un texte assez long pour lancer l'audit automatique.\n"
)
rich_run = pipeline.run_audit("riche.txt", rich.encode("utf-8"), forced_type="politique_confidentialite")
assert not rich_run.stop_reason
target = next(f for f in rich_run.findings if f["status"] in ("ecart", "information_manquante", "indetermine"))
target["justification"] = ("Justification longue « conformité » — apostrophe ’ … œ\u00a0 " + "détail vérifié. ") * 12
target["correction"] = "Correction avant/après : « données » — conserver 3 ans. ⚖️"
for item in list(workflow.pending(rich_run)):
    if item["what"] == "constat":
        workflow.review_finding(rich_run, item["criterion_id"], "Dr Mballa", "accepte", "Commentaire « relu » — œ")
    else:
        workflow.review_correction(rich_run, item["criterion_id"], "Dr Mballa", "modifie", target.get("correction") or "Texte corrigé œ", "Motif — relu")
workflow.validate(rich_run, "Dr Mballa")

md = export.export(rich_run, "md", log=False)[0]
md_txt = md.decode("utf-8")
assert md_txt.startswith("# ") and "Score global" in md_txt and "œ" in md_txt

html = export.export(rich_run, "html", log=False)[0].decode("utf-8")
assert "<h1>" in html and "Score global" in html

payload = json.loads(export.export(rich_run, "json", log=False)[0].decode("utf-8"))
assert "rapport" in payload and "audit" in payload and payload["rapport"]["status"] == "VALIDÉ"

from docx import Document
docx_doc = Document(io.BytesIO(export.export(rich_run, "docx", log=False)[0]))
paras = [p.text for p in docx_doc.paragraphs if p.text.strip()]
assert paras and any("Score global" in p or "conformité" in p.lower() or "Conformité" in p for p in paras)
assert docx_doc.tables and docx_doc.tables[0].rows
docx_blob = "\n".join(paras)
assert "œ" in docx_blob or "conformité" in docx_blob.lower() or "VALIDÉ" in docx_blob

from pypdf import PdfReader
pdf = export.export(rich_run, "pdf", log=False)[0]
assert pdf.startswith(b"%PDF-")
reader = PdfReader(io.BytesIO(pdf))
assert len(reader.pages) >= 1
pdf_txt = "\n".join((page.extract_text() or "") for page in reader.pages)
assert pdf_txt.strip()
assert "conform" in pdf_txt.lower() or "Score" in pdf_txt
assert "œ" in pdf_txt and "—" in pdf_txt
ok("exports md/html/json/docx/pdf relus : UTF-8, DOCX non vide, PDF lisible avec le français")

# --------------------------------------------------------------------------- 3. LLM adverse
TOOL = {
    "name": "enregistrer_constat",
    "description": "Enregistre le constat.",
    "input_schema": {"type": "object", "properties": {"status": {"type": "string"}}, "required": ["status"]},
}
SUCCESS = {
    "candidates": [{"content": {"parts": [{"functionCall": {"name": "enregistrer_constat", "args": {"status": "ecart"}}}]}}],
    "usageMetadata": {"promptTokenCount": 4, "candidatesTokenCount": 2},
}
SUCCESS_JSON = {
    "candidates": [{"content": {"parts": [{"text": "{\"status\": \"ecart\"}"}]}}],
    "usageMetadata": {"promptTokenCount": 4, "candidatesTokenCount": 2},
}


class FakeResp:
    def __init__(self, status, payload=None, text=""):
        self.status_code = status
        self._payload = payload or {}
        self.text = text

    def json(self):
        return self._payload


class FakeClient:
    handler = None

    def __init__(self, timeout=None):
        self.closed = False

    def post(self, url, params=None, json=None, headers=None):
        return FakeClient.handler(url, params=params, json=json, client=self, headers=headers)

    def close(self):
        self.closed = True


def _with_http(handler):
    import httpx
    original = httpx.Client
    FakeClient.handler = handler
    httpx.Client = FakeClient
    return original


def _restore_http(original):
    import httpx
    httpx.Client = original


os.environ["GEMINI_API_KEY"] = "test-key-deep"
config.set_runtime(provider="gemini", demo=False, api_key="", model="gemini-3.5-flash-lite")

calls = []

def post_generic_400(url, params=None, json=None, client=None, headers=None):
    calls.append(json)
    if json.get("tools"):
        return FakeResp(400, text='{"error":{"message":"Request contains an invalid argument."}}')
    return FakeResp(200, SUCCESS_JSON)

original = _with_http(post_generic_400)
try:
    out, _ = llm._gemini_call("s", "u", TOOL, 200, "gemini-3.5-flash-lite")
finally:
    _restore_http(original)
assert out["status"] == "ecart" and len(calls) == 2
assert "tools" not in calls[1] and calls[1]["generationConfig"]["responseMimeType"] == "application/json"
ok("Gemini 400 générique : repli JSON puis succès")

calls.clear()

def post_bad_key(url, params=None, json=None, client=None, headers=None):
    calls.append(json)
    return FakeResp(400, text='{"error":{"message":"API key not valid. Please pass a valid API key."}}')

original = _with_http(post_bad_key)
try:
    try:
        llm._gemini_call("s", "u", TOOL, 200, "gemini-3.5-flash-lite")
        raise AssertionError("clé invalide acceptée")
    except llm.LLMError as e:
        msg = str(e)
        assert "400" in msg or "refusée" in msg.lower() or "API key" in msg
finally:
    _restore_http(original)
assert len(calls) == 1
ok("Gemini 400 clé API : échec immédiat, sans repli JSON")

# 503 puis bascule, modèle mémorisé
llm.begin_audit()
config.LLM_MAX_RETRIES = 1
config.LLM_RETRY_BASE_S = 0.01
config.GEMINI_MAX_RETRIES = 1
urls = []

def post_503(url, params=None, json=None, client=None, headers=None):
    urls.append(url)
    if "gemini-3.5-flash-lite" in url:
        return FakeResp(503, text="UNAVAILABLE")
    return FakeResp(200, SUCCESS)

original = _with_http(post_503)
try:
    out, _ = llm.call_tool("s", "u", TOOL, journal=Journal())
finally:
    _restore_http(original)
assert out["status"] == "ecart"
assert any("gemini-3.8-flash" in u for u in urls)
assert llm.remembered_gemini_model() == "gemini-3.8-flash"
urls.clear()
original = _with_http(post_503)
try:
    llm.call_tool("s", "u", TOOL, journal=Journal())
finally:
    _restore_http(original)
assert urls and all("gemini-3.8-flash" in u for u in urls)
ok("Gemini 503 : bascule vers gemini-3.8-flash et modèle mémorisé")

llm.begin_audit()
urls.clear()

def post_404(url, params=None, json=None, client=None, headers=None):
    urls.append(url)
    if "gemini-3.5-flash-lite" in url:
        return FakeResp(404, text="models/gemini-3.5-flash-lite is not found")
    return FakeResp(200, SUCCESS)

original = _with_http(post_404)
try:
    out, _ = llm.call_tool("s", "u", TOOL, journal=Journal())
finally:
    _restore_http(original)
assert out["status"] == "ecart" and any("gemini-3.8-flash" in u for u in urls)
ok("Gemini 404 : bascule immédiate vers le modèle suivant")

for reason, needle in (("SAFETY", "sécurité"), ("MAX_TOKENS", "tronquée")):
    original = _with_http(lambda url, params=None, json=None, client=None, headers=None, reason=reason: FakeResp(200, {
        "candidates": [{"finishReason": reason, "content": {"parts": []}}],
    }))
    try:
        try:
            llm._gemini_call("s", "u", TOOL, 200, "gemini-3.8-flash")
            raise AssertionError(reason)
        except llm.LLMError as e:
            assert needle in str(e).lower() or needle in str(e)
    finally:
        _restore_http(original)
ok("Gemini SAFETY et MAX_TOKENS : erreur française explicite")

original = _with_http(lambda url, params=None, json=None, client=None, headers=None: FakeResp(200, {
    "candidates": [{"content": {"parts": [{"text": "{statut:"}]}}],
}))
try:
    try:
        llm._gemini_call("s", "u", TOOL, 200, "gemini-3.8-flash")
        raise AssertionError("JSON tronqué accepté")
    except llm.LLMError as e:
        assert "structur" in str(e).lower() or "tronqu" in str(e).lower() or "incompl" in str(e).lower()
finally:
    _restore_http(original)
try:
    llm.parse_json_payload("{pas du json")
    raise AssertionError("parse")
except json.JSONDecodeError:
    pass
ok("JSON tronqué : erreur contrôlée, sans crash brut côté Gemini")

# Sorties mal formées dans le pipeline
config.set_runtime(provider="demo", demo=True, pii=True)
real_call = llm.call_tool
base_text = (ROOT / "samples/fiche_01.txt").read_text(encoding="utf-8")


def _nasty_call(system, user, tool, max_tokens=4000, journal=None, cancel_event=None, **kwargs):
    name = tool["name"]
    usage = {"input_tokens": 1, "output_tokens": 1}
    if name == "classer_document":
        return {"classer_document": {"type": "inconnu", "confidence": "0.91", "rationale": None}}, usage
    if name == "enregistrer_extraction":
        return [{"finalites": {"present": True, "value": "x", "evidence": "Finalités"}}], usage
    if name == "enregistrer_constats_lot":
        return {"constats": [{
            "criterion_id": "C01",
            "statut": "INVALIDE",
            "resume": "lot incomplet",
            "citations_document": "Finalités : gestion",
            "citations_loi": [None, {"quote": "sans article"}],
            "elements_manquants": None,
        }]}, usage
    if name == "enregistrer_constat":
        return {"enregistrer_constat": {"status": "INVALIDE", "justification": "x", "doc_quotes": "citation", "law_citations": [None], "correction": ""}}, usage
    return real_call(system, user, tool, max_tokens=max_tokens, journal=journal, cancel_event=cancel_event)


llm.call_tool = _nasty_call
try:
    nasty_run = pipeline.run_audit("fiche_01.txt", base_text.encode("utf-8"), forced_type="fiche_registre")
finally:
    llm.call_tool = real_call
assert not nasty_run.stop_reason, nasty_run.stop_reason
assert nasty_run.doctype["type"] in doctype.TYPES
assert len(nasty_run.findings) == 17
assert all(f["status"] in config.STATUSES for f in nasty_run.findings)
ok("sorties LLM mal formées : pipeline terminé sans KeyError/TypeError/AttributeError")

# --------------------------------------------------------------------------- 4. annulation
from core import demo as demo_mod

seen_tools = []


block_tool = {"name": None}


def _blocking_call(system, user, tool, max_tokens=4000, journal=None, cancel_event=None, **kwargs):
    seen_tools.append(tool["name"])
    if tool["name"] != block_tool["name"]:
        if cancel_event is not None and cancel_event.is_set():
            raise llm.AuditCancelled("Audit arrêté par l'utilisateur")
        return demo_mod.call_tool(system, user, tool, max_tokens=max_tokens)
    deadline = time.time() + 4
    while time.time() < deadline:
        if cancel_event is not None and cancel_event.is_set():
            raise llm.AuditCancelled("Audit arrêté par l'utilisateur")
        time.sleep(0.02)
    return demo_mod.call_tool(system, user, tool, max_tokens=max_tokens)


def _cancel_when(tool_name: str, forced_type=None):
    seen_tools.clear()
    cancel = threading.Event()
    box = {}

    def worker():
        box["run"] = pipeline.run_audit(
            "fiche_01.txt", base_text.encode("utf-8"), cancel_event=cancel, forced_type=forced_type,
        )

    block_tool["name"] = tool_name
    llm.call_tool = _blocking_call
    th = threading.Thread(target=worker)
    t0 = time.time()
    th.start()
    try:
        while tool_name not in seen_tools and time.time() - t0 < 3:
            time.sleep(0.02)
        assert tool_name in seen_tools, (tool_name, seen_tools)
        t_cancel = time.time()
        cancel.set()
        th.join(2)
        assert not th.is_alive()
        assert time.time() - t_cancel < 1.0
        assert box["run"].stop_reason == "arrete_utilisateur"
        assert box["run"].doc_text is None
    finally:
        cancel.set()
        th.join(2)
        llm.call_tool = real_call


_cancel_when("classer_document")
_cancel_when("enregistrer_extraction", forced_type="fiche_registre")
_cancel_when("enregistrer_constats_lot", forced_type="fiche_registre")
ok("annulation pendant classification, extraction et lot : arrêt < 1 s")

cancel = threading.Event()
box = {}

started = threading.Event()

def _fail():
    raise llm.LLMError("503 unavailable")

def _retry_worker():
    started.set()
    try:
        llm._with_retry(_fail, cancel_event=cancel, attempts=4)
    except Exception as e:
        box["err"] = e

old_base = config.LLM_RETRY_BASE_S
config.LLM_RETRY_BASE_S = 2.0
th = threading.Thread(target=_retry_worker)
th.start()
assert started.wait(1)
time.sleep(0.15)
t_cancel = time.time()
cancel.set()
th.join(2)
config.LLM_RETRY_BASE_S = old_base
llm.call_tool = real_call
assert not th.is_alive() and time.time() - t_cancel < 1.0
assert isinstance(box.get("err"), llm.AuditCancelled)
ok("annulation pendant la pause de réessai : sortie < 1 s")

# Isolation HTTP : l'annulation de l'audit 1 ne ferme pas le client de l'audit 2
class IsoClient:
    def __init__(self, timeout=None):
        self.closed = False
        self.gate = threading.Event()
        Iso.clients.append(self)

    def post(self, url, params=None, json=None, headers=None):
        if Iso.block_first and not self.gate.wait(3):
            raise TimeoutError("bloqué")
        if self.closed:
            raise RuntimeError("client fermé")
        payload = json or {}
        tool = "enregistrer_constat"
        user = ""
        system = ""
        if payload.get("tools"):
            tool = payload["tools"][0]["functionDeclarations"][0]["name"]
        contents = payload.get("contents") or []
        if contents:
            user = contents[0]["parts"][0]["text"]
        system = ((payload.get("systemInstruction") or {}).get("parts") or [{}])[0].get("text") or ""
        out, _ = demo_mod.call_tool(system, user, {"name": tool})
        return FakeResp(200, {
            "candidates": [{"content": {"parts": [{"functionCall": {"name": tool, "args": out}}]}}],
            "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 2},
        })

    def close(self):
        self.closed = True
        self.gate.set()


class Iso:
    clients = []
    block_first = True


import httpx
orig_httpx = httpx.Client
httpx.Client = IsoClient
os.environ["GEMINI_API_KEY"] = "test-key-deep"
config.set_runtime(provider="gemini", demo=False, model="gemini-3.5-flash-lite", api_key="")
cancel1 = threading.Event()
box1, box2 = {}, {}

def audit1():
    box1["run"] = pipeline.run_audit("fiche_01.txt", base_text.encode("utf-8"), cancel_event=cancel1, forced_type="fiche_registre")

th1 = threading.Thread(target=audit1)
th1.start()
t0 = time.time()
while not Iso.clients and time.time() - t0 < 3:
    time.sleep(0.02)
assert Iso.clients, "aucun client HTTP pour l'audit 1"
client1 = Iso.clients[0]
cancel1.set()
llm.request_cancel(cancel1)
Iso.block_first = False
cancel2 = threading.Event()

def audit2():
    box2["run"] = pipeline.run_audit("fiche_01.txt", base_text.encode("utf-8"), cancel_event=cancel2, forced_type="fiche_registre")

th2 = threading.Thread(target=audit2)
th2.start()
th1.join(3)
th2.join(8)
httpx.Client = orig_httpx
config.set_runtime(provider="demo", demo=True, api_key="")
assert not th1.is_alive() and not th2.is_alive()
assert box1["run"].stop_reason == "arrete_utilisateur"
assert not box2["run"].stop_reason, box2["run"].stop_reason
assert client1.closed
assert len(Iso.clients) >= 2
assert box2["run"].findings and len(box2["run"].findings) == 17
ok("annulation de l'audit 1 : l'audit 2 garde son client HTTP et se termine")

# --------------------------------------------------------------------------- 5. uploads
cases = {
    "vide.txt": b"",
    "espaces.txt": b"   \n\t  ",
    "court.txt": b"x" * 40,
    "gros.txt": b"a" * (10 * 1024 * 1024 + 10),
    "virus.exe": b"MZ executable",
    "page.html": b"<html><body>bonjour</body></html>",
    "faux.pdf": b"%PDF-1.4\n% random not a real pdf body",
    "faux.docx": b"PK\x03\x04 this is not a zip",
}
for fname, blob in cases.items():
    run = pipeline.run_audit(fname, blob)
    assert run.stop_reason in {"upload_refuse", "document_illisible"}, (fname, run.stop_reason)
    assert run.doc_text is None

win = "Politique de confidentialité — données personnelles, durée de conservation et droits des personnes. ".encode("cp1252")
win = win + b" Texte complementaire pour depasser le seuil minimal de lecture du document. " * 3
up = security.verify_upload("note.txt", win)
assert up["ok"]
text, _ = security.read_document(up, win)
assert "confidentialité" in text and "—" in text

bom = "\ufeffPolitique de confidentialité. Nous collectons des données personnelles pour la gestion des comptes clients. " * 4
up = security.verify_upload("bom.txt", bom.encode("utf-8"))
assert up["ok"]
text, _ = security.read_document(up, bom.encode("utf-8"))
assert "Politique" in text

huge = ("Politique de confidentialité. Nous collectons des données personnelles. " * 2500)
assert 100_000 < len(huge) < config.MAX_TEXT_CHARS
huge_run = pipeline.run_audit("huge.txt", huge.encode("utf-8"), forced_type="politique_confidentialite")
assert not huge_run.stop_reason and huge_run.doc_text is None

from pypdf import PdfWriter
writer = PdfWriter()
writer.add_blank_page(width=200, height=200)
buf = io.BytesIO()
writer.write(buf)
scan_run = pipeline.run_audit("scan.pdf", buf.getvalue())
assert scan_run.stop_reason == "document_illisible"
ok("uploads adverses refusés ou lus proprement : vide, court, trop gros, faux PDF/DOCX, cp1252, BOM, scan")

# --------------------------------------------------------------------------- 6. interface
from streamlit.testing.v1 import AppTest

at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
at.run()
assert not at.exception, at.exception
ok("interface : rendu initial sans exception")

# Mode Démo désactivé, clé Gemini puis bascule OpenAI
demo_toggle = next(t for t in at.toggle if "Démo" in (t.label or ""))
demo_toggle.set_value(False).run()
assert not at.exception, at.exception
provider_box = next(s for s in at.selectbox if s.label == "Fournisseur")
provider_box.set_value("gemini").run()
key_input = next(t for t in at.text_input if t.label and t.label.startswith("Clé API"))
key_input.set_value("gemini-secret-key").run()
provider_box = next(s for s in at.selectbox if s.label == "Fournisseur")
provider_box.set_value("openai").run()
openai_key = next(t for t in at.text_input if t.label and "OpenAI" in t.label)
assert (openai_key.value or "") != "gemini-secret-key"
assert "gemini-secret-key" not in (openai_key.value or "")
ok("interface : la clé Gemini ne fuit pas vers le champ OpenAI")

# Audit démo via le sélecteur de dataset
at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
at.run()
demo_toggle = next(t for t in at.toggle if "Démo" in (t.label or ""))
if not demo_toggle.value:
    demo_toggle.set_value(True).run()
pick = next(s for s in at.selectbox if "jeu de test" in (s.label or ""))
choice = next(opt for opt in pick.options if "orange_cameroun" in opt)
pick.set_value(choice).run()
launch = next(b for b in at.button if "Lancer l'audit" in (b.label or ""))
launch.click().run()
deadline = time.time() + 40
while time.time() < deadline:
    if at.session_state["audit_running"]:
        at.run()
        time.sleep(0.2)
        continue
    break
assert not at.exception, at.exception
assert at.session_state["run"] is not None and not at.session_state["run"].stop_reason
assert len(at.tabs) >= 6
ok("interface : audit Mode Démo de bout en bout et onglets disponibles")

# Validation : bouton désactivé tant qu'il reste des éléments, actif ensuite
run = at.session_state["run"]
validate_btn = next(b for b in at.button if "Valider le rapport" in (b.label or ""))
assert validate_btn.disabled
for item in list(workflow.pending(run)):
    if item["what"] == "constat":
        workflow.review_finding(run, item["criterion_id"], "Jury UI", "accepte")
    else:
        workflow.review_correction(run, item["criterion_id"], "Jury UI", "accepte")
at.session_state["run"] = run
at.run()
validate_btn = next(b for b in at.button if "Valider le rapport" in (b.label or ""))
assert not validate_btn.disabled
ok("interface : validation bloquée tant que des éléments restent, puis autorisée")

# Erreur d'audit affichée
bad = pipeline.run_audit("vide.txt", b"")
at.session_state["run"] = bad
at.session_state["audit_running"] = False
at.run()
assert not at.exception, at.exception
assert any("refusé" in (e.value or "").lower() or "Upload" in (e.value or "") for e in at.error) or any(
    "refusé" in (m.value or "") for m in at.error
)
ok("interface : erreur d'upload affichée sans exception")

print(f"\nTOUS LES TESTS PROFONDS PASSENT ({ok_n} contrôles)")
