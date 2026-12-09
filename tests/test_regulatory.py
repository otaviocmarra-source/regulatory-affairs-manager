import asyncio
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.cookies import SimpleCookie
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit
from uuid import uuid4

import psycopg
from docx import Document
from openpyxl import load_workbook
from PIL import Image, ImageDraw, ImageFont
from psycopg import sql
from pypdf import PdfReader
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from starlette.requests import Request
from streamlit.testing.v1 import AppTest

from regulatory import ai, auth, communications, db, documents, lifecycle, ocr, review, session_routes, ui
from regulatory.comparison import LocalComparison, Source
from regulatory.export import pdf, sheets, word
from regulatory.reports_ui import report_groups
from regulatory.seed import example_content
from regulatory.templates import CHAPTERS


class LocalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, {
            "RAM_DATABASE_URL": "", "RAM_DB_PATH": str(Path(self.temp.name) / "local.sqlite3"),
            "RAM_DEPLOYMENT": "", "RAM_REQUIRE_AUTH": "0", "RAM_SETUP_TOKEN": "ficticio-teste-" * 3,
            "RAM_AI_MASTER_KEY": "chave-ficticia-teste-" * 4, "RAM_GEMINI_KEY": "",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        ui.set_scope(None)
        self.addCleanup(ui.set_scope, None)
        db.initialize(demo=True)

    def test_document_versions_and_comparison_locations(self):
        versions = db.versions(1)
        self.assertEqual(len(versions), 7)
        ifu = [row for row in versions if row["kind"] == "IFU"]
        self.assertEqual([row["version"] for row in ifu], ["2.0", "1.0"])
        self.assertTrue(ifu[0]["latest"])
        details = db.version_detail(ifu[0]["id"])
        location = json.loads(details["locations"])[2]
        self.assertIn("parágrafo", location["label"])
        sources = review.load_sources(1, [1, ifu[0]["id"], 5])
        structured = [Source(source["id"], tuple(source["locations"])) for source in sources]
        found = LocalComparison().compare(structured).findings
        self.assertEqual(len(found), 4)
        self.assertEqual(db.save_findings(1, found), 0)
        self.assertTrue(any("Página 1" in point.left.location for point in found))
        self.assertTrue(any("Aba" in point.right.location for point in found))
        with self.assertRaises(ValueError):
            review.load_sources(2, [ifu[0]["id"]])

    def test_models_and_internal_review_are_traceable(self):
        source = {"id": 2, "filename": "test.docx", "language": "Português", "notice": "",
                  "kind": "IFU", "locations": [{"label": "Tabela 1", "text": "Validade: 18 meses"},
                                               {"label": "Conclusão", "text": "Validade: 24 meses"}]}
        points, _ = review.local_review(review.MODES[3], "", [source])
        self.assertEqual([item.classification for item in points], ["Crítico"])
        self.assertEqual({item["location"] for item in points[0].evidence}, {"Tabela 1", "Conclusão"})
        sources = review.load_sources(1, [1, 3])
        points, limits = review.local_review(review.MODES[1], "", sources)
        run = review.save_run(1, review.MODES[1], "", sources, limits, "Revisão local", None, "Fictício", points, None, None)
        result = db.rows(review.POINT_QUERY + " WHERE po.run_id = ?", (run,))
        item = review.report_row(result[0])
        self.assertIn("DOC-", item["documents"])
        review.review_point(item["id"], "Aceito", None, "Fictício", "Confirmação simulada.")
        self.assertEqual(db.rows("SELECT action FROM analysis_events")[0]["action"].split(" · ")[0], "Aceito")

    def test_analysis_preserves_process_and_previous_analysis_scope(self):
        processes = db.rows("SELECT id, product_id FROM processes ORDER BY id")
        first = processes[0]
        other = next(item for item in processes if item["product_id"] != first["product_id"])
        run = review.save_run(first["product_id"], review.MODES[3], "", [], [], "Revisão local", None,
                              "Pessoa fictícia", [], None, first["id"])
        for prior, process in ((None, first["id"]), (run, other["id"])):
            with self.subTest(prior=prior, process=process), self.assertRaises(ValueError):
                review.save_run(other["product_id"], review.MODES[3], "", [], [], "Revisão local", None,
                                "Pessoa fictícia", [], prior, process)
        self.assertEqual(len(db.rows("SELECT id FROM analysis_runs")), 1)

    def test_edit_of_deleted_record_reports_that_it_is_unavailable(self):
        existing = db.rows("SELECT * FROM manufacturers ORDER BY id")[0]
        row = {key: existing[key] for key in db.TABLES["manufacturers"]}
        with self.assertRaisesRegex(ValueError, "não está mais disponível"):
            db.save("manufacturers", row, -1)
        self.assertEqual(db.rows("SELECT * FROM manufacturers ORDER BY id")[0], existing)

    def test_stale_edit_does_not_overwrite_a_saved_change(self):
        existing = db.rows("SELECT * FROM manufacturers ORDER BY id")[0]
        expected = {key: existing[key] for key in db.TABLES["manufacturers"]}
        db.save("manufacturers", expected | {"site": "Endereço fictício atualizado"}, existing["id"], expected=expected)
        with self.assertRaisesRegex(ValueError, "Outra pessoa atualizou"):
            db.save("manufacturers", expected | {"notes": "Edição desatualizada"}, existing["id"], expected=expected)
        current = db.rows("SELECT * FROM manufacturers WHERE id = ?", (existing["id"],))[0]
        self.assertEqual(current["site"], "Endereço fictício atualizado")
        self.assertEqual(current["notes"], expected["notes"])

    def test_first_product_and_manufacturer_are_saved_together(self):
        with tempfile.TemporaryDirectory() as empty, patch.dict(os.environ, {"RAM_DB_PATH": str(Path(empty) / "test.db")}):
            db.initialize(demo=False)
            product = dict(code="AUDIT-01", name="Produto fictício", risk_class="IV", category="Teste",
                           status="Em desenvolvimento", owner="", notes="")
            manufacturer = dict(name="Fabricante fictício", country="Brasil", identifier="", site="", contact="", notes="")
            with self.assertRaises(db.INTEGRITY_ERRORS):
                db.save_product_with_manufacturer(product | {"risk_class": "Inválida"}, manufacturer)
            self.assertEqual(db.rows("SELECT id FROM manufacturers"), [])
            ident = db.save_product_with_manufacturer(product, manufacturer)
            loaded = db.rows("SELECT p.id, m.name FROM products p JOIN manufacturers m ON m.id = p.manufacturer_id")
            self.assertEqual(loaded, [{"id": ident, "name": manufacturer["name"]}])
            with self.assertRaisesRegex(ValueError, "Já existe um fabricante"):
                db.save_product_with_manufacturer(product | {"code": "AUDIT-02"}, manufacturer)

    def test_pdf_and_word_keep_zero_values(self):
        groups = {"Indicadores": ({"open": "Abertos", "missing": "Pendentes"}, [{"open": 0, "missing": ""}])}
        output = PdfReader(BytesIO(pdf("Relatório fictício", groups))).pages[0].extract_text()
        self.assertIn("Abertos — 0", output)
        document = Document(BytesIO(word("Relatório fictício", groups)))
        self.assertIn("Abertos — 0", [paragraph.text for paragraph in document.paragraphs])

    def test_authorization_and_account_revocation(self):
        auth.bootstrap("ficticio-teste-" * 3, "adm_demo", "Administradora fictícia", "senha de teste 42")
        user = auth.authenticate("ADM_DEMO", "senha de teste 42")
        self.assertTrue(user.can_admin)
        staff_id = auth.add_account(user, "staff_demo", "Pessoa fictícia", "outra senha teste", "Editor")
        staff = auth.authenticate("staff_demo", "outra senha teste")
        self.assertTrue(staff.can_edit)
        self.assertFalse(staff.can_review)
        started = 1_900_000_000
        ticket = auth.begin_session(staff, now=started)
        self.assertIsNotNone(auth.resolve_session(ticket, now=started))
        self.assertIsNone(auth.resolve_session(ticket, now=started + auth.IDLE_LIMIT))
        with self.assertRaises(ValueError):
            auth.add_account(staff, "another", "Outro", "outra senha teste", "Administrador")
        auth.update_account(user, staff_id, "Consulta", True, [2])
        self.assertIsNone(auth.resolve_session(ticket, now=started))
        ui.set_scope(auth.product_grants(staff_id))
        self.assertEqual([r["id"] for r in ui.product_list()], [2])
        exports = report_groups(["Produtos", "Processos", "Comparação documental", "CBPF"], None)
        self.assertEqual(len(exports["Produtos"][1]), 1)
        self.assertEqual(len(exports["Comparação documental"][1]), 0)
        self.assertEqual(len(exports["CBPF"][1]), 1)

    def test_dashboard_renders_for_new_database_and_empty_user_scope(self):
        checks = (
            "from regulatory import ui; ui.set_scope([]); ui.dashboard()",
            "from regulatory import ui; ui.dashboard()",
        )
        with tempfile.TemporaryDirectory() as empty:
            for index, script in enumerate(checks):
                with self.subTest(script=script), patch.dict(os.environ, {"RAM_DB_PATH": str(Path(empty) / str(index))}):
                    db.initialize(demo=index == 0)
                    result = AppTest.from_string(script).run()
                    self.assertFalse(result.exception)
                    panels = [item.proto.body for item in result.get("html")]
                    self.assertTrue(any("Nenhum processo cadastrado" in panel and "Agenda regulatória" in panel
                                        for panel in panels))

    def test_browser_session_sets_secure_cookie_and_revokes_it_at_logout(self):
        auth.bootstrap("ficticio-teste-" * 3, "adm_demo", "Admin fictícia", "senha de teste 42")

        def post(handler, *, origin="https://ram.test", fields=None, cookie=""):
            body = urlencode(fields or {}).encode()
            headers = [
                (b"host", b"ram.test"), (b"origin", origin.encode()),
                (b"content-type", b"application/x-www-form-urlencoded"),
                (b"cookie", cookie.encode()),
            ]

            async def receive():
                return {"type": "http.request", "body": body, "more_body": False}

            request = Request({"type": "http", "method": "POST", "scheme": "https", "path": "/api/session",
                               "headers": headers}, receive)
            return asyncio.run(handler(request))

        form = {"usuario": "adm_demo", "senha": "senha de teste 42", "pagina": "documentos", "manter": "1"}
        with patch.dict(os.environ, {"RAM_REQUIRE_AUTH": "1"}):
            self.assertEqual(post(session_routes.login, origin="https://sitio.test", fields=form).status_code, 403)
            response = post(session_routes.login, fields=form)
            self.assertEqual(response.status_code, 303)
            self.assertEqual(response.headers["location"], "/?pagina=documentos")
            cookie = SimpleCookie(response.headers["set-cookie"])[auth.session_cookie_name()]
            self.assertTrue(cookie["httponly"])
            self.assertTrue(cookie["secure"])
            self.assertEqual(cookie["samesite"], "lax")
            self.assertEqual(int(cookie["max-age"]), auth.SESSION_LIMIT)
            self.assertEqual(auth.resolve_session(cookie.value).username, "adm_demo")
            self.assertNotEqual(db.rows("SELECT token_hash FROM browser_sessions")[0]["token_hash"], cookie.value)

            raw_cookie = f"{cookie.key}={cookie.value}"
            self.assertEqual(post(session_routes.logout, origin="https://sitio.test", cookie=raw_cookie).status_code, 403)
            self.assertIsNotNone(auth.resolve_session(cookie.value))
            self.assertEqual(post(session_routes.logout, cookie=raw_cookie).status_code, 303)
            self.assertIsNone(auth.resolve_session(cookie.value))

    def test_access_admin_loads_for_an_account_without_invitations(self):
        with tempfile.TemporaryDirectory() as empty, patch.dict(os.environ, {"RAM_DB_PATH": str(Path(empty) / "test.db")}):
            db.initialize(demo=False)
            auth.bootstrap("ficticio-teste-" * 3, "adm_demo", "Admin fictícia", "senha de teste 42")
            result = AppTest.from_string(
                "from regulatory import accounts_ui, auth; "
                "accounts_ui.administration(auth.authenticate('adm_demo', 'senha de teste 42'))"
            ).run()
            self.assertFalse(result.exception)

    def test_invitation_is_scoped_single_use_and_revocable(self):
        auth.bootstrap("ficticio-teste-" * 3, "adm_demo", "Admin fictícia", "senha de teste 42")
        owner = auth.authenticate("adm_demo", "senha de teste 42")
        code = auth.create_invitation(owner, "convite_demo", "Consulta", [2])
        self.assertNotIn(code, db.rows("SELECT code_hash FROM invitations")[0]["code_hash"])
        auth.accept_invitation(code, "convite_demo", "Colaborador fictício", "senha do convite")
        invited = auth.authenticate("convite_demo", "senha do convite")
        self.assertEqual(auth.product_grants(invited.id), [2])
        with self.assertRaises(ValueError):
            auth.accept_invitation(code, "convite_demo", "Colaborador fictício", "senha do convite")
        code = auth.create_invitation(owner, "revogado_demo", "Consulta", [])
        ident = db.rows("SELECT id FROM invitations WHERE username = 'revogado_demo'")[0]["id"]
        auth.revoke_invitation(owner, ident)
        with self.assertRaises(ValueError):
            auth.accept_invitation(code, "revogado_demo", "Colaborador fictício", "senha do convite")

    def test_recovery_rotates_session_and_uses_code_once(self):
        auth.bootstrap("ficticio-teste-" * 3, "adm_demo", "Admin fictícia", "senha de teste 42")
        user = auth.authenticate("adm_demo", "senha de teste 42")
        ticket = auth.begin_session(user)
        code = "recuperacao-ficticia-" * 3
        with patch.dict(os.environ, {"RAM_ADMIN_RECOVERY_TOKEN": code}):
            auth.recover_administrator(code, "adm_demo", "nova senha ficticia")
            with self.assertRaises(ValueError):
                auth.recover_administrator(code, "adm_demo", "outra senha ficticia")
        self.assertIsNone(auth.resolve_session(ticket))
        self.assertIsNotNone(auth.authenticate("adm_demo", "nova senha ficticia"))

    def test_login_rate_limit(self):
        auth.bootstrap("ficticio-teste-" * 3, "adm_demo", "Admin fictícia", "senha de teste 42")
        for _ in range(auth.MAX_FAILURES):
            self.assertIsNone(auth.authenticate("adm_demo", "wrong secret"))
        self.assertIsNone(auth.authenticate("adm_demo", "senha de teste 42"))

    @patch("regulatory.budget.inference_allowed", return_value=True)
    def test_ai_disabled_and_confirmed_use_restricts_quota(self, allowed):
        with self.assertRaises(ai.AIError):
            ai.run("Dados fictícios", [], consent=True, synthetic=True, purpose="Teste")
        ai.save_configuration(ai.Config(enabled=True, daily=1), "chave-de-teste-do-provedor")
        config = ai.config()
        self.assertNotIn("chave-de-teste-do-provedor", config.api_secret)
        with patch.object(ai.PROVIDERS["gemini"], "generate", return_value={"points": []}) as provider:
            for consent, synthetic in ((False, True), (True, False)):
                with self.assertRaises(ai.AIError):
                    ai.run("Dados fictícios", [], consent=consent, synthetic=synthetic, purpose="Teste")
            provider.assert_not_called()
            ai.run("Dados fictícios", [], consent=True, synthetic=True, purpose="Teste")
            with self.assertRaises(ai.AIError):
                ai.run("Dados fictícios", [], consent=True, synthetic=True, purpose="Teste")
            provider.assert_called_once()

    def test_gemini_drops_unverifiable_evidence(self):
        sources = review.load_sources(1, [1], include_raw=True)
        location = sources[0]["locations"][0]
        fields = {"classification": "Crítico", "nature": "Suspeita de inconsistência",
                  "summary": "Leitura fictícia", "justification": "Justificativa fictícia",
                  "impact": "", "question": "", "correction": "", "norm": ""}
        cit = {"version_id": 1, "location": location["label"], "excerpt": "Validade: 24 meses", "translation": ""}
        result = {"points": [fields | {"evidence": [cit]}, fields | {"evidence": [cit | {"location": "Página 999"}]}]}
        with patch.object(ai, "run", return_value=(result, "Simulação")):
            points, limits, _ = review.ai_review(review.MODES[3], "", sources, "", True, None)
        self.assertEqual(len(points), 1)
        self.assertEqual(points[0].evidence[0]["excerpt"], "Validade: 24 meses")
        self.assertTrue(any("descartadas" in item for item in limits))

    def test_communication_approval_preserves_history(self):
        product = ui.product_list()[0]
        sources = review.load_sources(product["id"], [1, 3])
        points, limits = review.local_review(review.MODES[1], "", sources)
        rid = review.save_run(product["id"], review.MODES[1], "", sources, limits, "Revisão local", None, "Fictício",
                              points, None, 1)
        point = db.rows("SELECT id FROM analysis_points WHERE run_id = ?", (rid,))[0]["id"]
        draft = communications.template(product["name"], communications.PURPOSES[0], "Coreano", "Cordial", "SIM-01", "12/12/2026")
        self.assertIn("문서 요청", draft["subject"])
        self.assertIn("SIM-01", draft["portuguese"])
        ident = communications.save(product, 1, "Recebida", "Resposta", "Ficção", "Coreano", "", "SIM-01 foi revisado", "",
                                    [point], "", "2026-12-09", None)
        record = db.rows("SELECT * FROM communications WHERE id = ?", (ident,))[0]
        communications.approve_response(record, point, "Atendida", None, "Pessoa fictícia", "Parecer de teste")
        state = db.rows("SELECT status FROM analysis_points WHERE id = ?", (point,))[0]["status"]
        self.assertEqual(state, "Em tratamento")
        self.assertEqual(len(db.rows("SELECT id FROM analysis_events WHERE point_id = ?", (point,))), 1)

    def test_complex_exports_and_spreadsheet_literal(self):
        groups = {"Inventário": ({"name": "Produto", "ref": "Evidência"}, [{"name": "=1+1", "ref": "정확한 값 · revisão"}])}
        workbook = load_workbook(BytesIO(sheets(groups)))
        self.assertEqual(workbook.active["A2"].data_type, "s")
        self.assertEqual(workbook.active["A2"].value, "=1+1")
        pages = PdfReader(BytesIO(pdf("Relatório de revisão", groups))).pages
        self.assertIn("revisão", pages[0].extract_text())
        paragraphs = Document(BytesIO(word("Relatório de revisão", groups))).paragraphs
        self.assertTrue(any("정확한 값" in paragraph.text for paragraph in paragraphs))

    def test_purge_examples_keeps_user_records_and_references(self):
        manufacturer = db.save("manufacturers", dict(name="Cadastro do usuário", country="Brasil", identifier="",
                                                     site="", contact="", notes=""))
        self.assertGreater(lifecycle.purge_demo(), 10)
        self.assertEqual(db.rows("SELECT id FROM manufacturers"), [{"id": manufacturer}])
        self.assertEqual(db.rows("SELECT id FROM products"), [])
        self.assertEqual(len(db.rows("SELECT id FROM laws")), 6)
        db.initialize()
        self.assertEqual(db.rows("SELECT id FROM products"), [])

    def test_removal_preserves_linked_versions_and_cleans_unlinked(self):
        original = len(db.versions(1))
        message = lifecycle.remove("versions", 1, "Responsável fictício", "Arquivo superado")
        self.assertIn("preservados", message)
        self.assertEqual(len(db.versions(1)), original - 1)
        self.assertIsNotNone(db.version_detail(1))
        lifecycle.restore("versions", 1)
        self.assertEqual(len(db.versions(1)), original)
        lifecycle.remove("versions", 9, "Responsável fictício", "Excluir amostra")
        self.assertIsNone(db.version_detail(9))

    def test_dossier_and_empty_production(self):
        self.assertEqual(len(CHAPTERS), 6)
        self.assertEqual(len(db.rows("SELECT id FROM chapters WHERE product_id = 1")), 6)
        with patch.dict(os.environ, {
            "RAM_DB_PATH": str(Path(self.temp.name) / "prod.sqlite3"), "RAM_DEPLOYMENT": "online", "RAM_DEMO": "1",
        }):
            db.initialize()
            self.assertFalse(db.rows("SELECT id FROM products"))
            self.assertFalse(db.rows("SELECT id FROM manufacturers"))
            self.assertFalse(db.rows("SELECT id FROM versions"))
            self.assertEqual(db.rows("SELECT value FROM settings WHERE key = 'initialized'")[0]["value"], "local")
            with self.assertRaises(ValueError):
                lifecycle.validate_upload(False)
            with self.assertRaises(ValueError):
                lifecycle.validate_upload(True)

    def test_ocr_scanned_pdf_and_language_detection(self):
        if "eng" not in ocr.configuration()[1]:
            self.skipTest("Tesseract não está instalado no ambiente de teste.")
        font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
        if not font_path.exists():
            self.skipTest("Fonte de teste indisponível.")
        image = Image.new("RGB", (1050, 420), "white")
        draw = ImageDraw.Draw(image)
        draw.text((50, 100), "Storage conditions: 15 to 25 degrees Celsius", fill="black",
                  font=ImageFont.truetype(str(font_path), 37))
        buf = BytesIO()
        report = canvas.Canvas(buf)
        report.drawImage(ImageReader(image), 10, 400, width=575, height=230)
        report.showPage()
        report.save()
        extraction = documents.extract("example_scan.pdf", buf.getvalue())
        self.assertIn("OCR", extraction.locations[0].label)
        self.assertIn("Storage", extraction.locations[0].text)
        self.assertEqual(ocr.language("이 문서는 의료기기의 사용 방법과 보관 조건을 설명합니다."), "Coreano")
        self.assertEqual(ocr.language("The clinical report describes the intended patient population and storage conditions."), "Inglês")


@unittest.skipUnless(os.environ.get("RAM_TEST_POSTGRES_URL"), "Banco PostgreSQL de testes indisponível.")
class PostgresTests(unittest.TestCase):
    def isolated_database(self):
        url = os.environ["RAM_TEST_POSTGRES_URL"]
        schema = f"test_ram_{uuid4().hex[:10]}"
        with psycopg.connect(url, autocommit=True) as con:
            con.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        self.addCleanup(self.drop_schema, url, schema)
        address = urlsplit(url)
        return urlunsplit(address._replace(query=urlencode(parse_qsl(address.query) + [("options", f"-c search_path={schema}")], quote_via=quote)))

    def test_simultaneous_version_writes_survive_reinitialization(self):
        scoped = self.isolated_database()
        with patch.dict(os.environ, {"RAM_DATABASE_URL": scoped, "RAM_DEPLOYMENT": ""}):
            db.initialize(demo=True)
            document = next(row for row in db.versions(1) if row["kind"] == "IFU")

            def save(index):
                content = example_content("Documento teste", [("Validade", f"{index} meses")], "docx")
                extraction = documents.extract("teste.docx", content)
                with db.connect() as con:
                    db.lock_write(con, "document:1")
                    return db.store_version(con, 1, "IFU", "Instruções de uso", f"teste-{index}",
                                            "teste.docx", content, extraction, document["document_id"])

            with ThreadPoolExecutor(max_workers=4) as pool:
                saved = list(pool.map(save, range(5)))
            self.assertEqual(len(set(saved)), 5)
            db.initialize(demo=True)
            revisions = [row["revision"] for row in db.versions(1) if row["document_id"] == document["document_id"]]
            self.assertEqual(revisions, [7, 6, 5, 4, 3, 2, 1])

    def test_supervisor_draft_and_publications_persist_in_postgres(self):
        from regulatory import form_config, page_config

        scoped = self.isolated_database()
        setup = "configuracao-ficticia-db-supervisor"
        with patch.dict(os.environ, {"RAM_DATABASE_URL": scoped, "RAM_DEPLOYMENT": "", "RAM_SETUP_TOKEN": setup}):
            db.initialize(demo=False)
            auth.bootstrap(setup, "supervisor_ficticio", "Controle fictício", "senha fictícia de validação")
            actor = auth.authenticate("supervisor_ficticio", "senha fictícia de validação")
            draft = {"revision": 0, "values": {"title": "Portfólio fictício", "sections": {"registration": "Ficha de teste"}}}
            page_config.save_draft(actor, "page:produtos", draft)
            db.initialize(demo=False)
            self.assertEqual(page_config.private_draft(actor, "page:produtos"), draft)
            page_config.publish("produtos", 0, draft["values"], actor)
            page_config.save_form("manufacturers", actor, {"revision": 0, "items": [], "titles": {"name": "Fabricante oficial *"},
                                                                "order": ["name", "country"], "rules": {}})
            db.initialize(demo=False)
            self.assertEqual(page_config.published()["produtos"]["sections"], {"registration": "Ficha de teste"})
            self.assertEqual(form_config.structure("manufacturers").order, ["name", "country"])
            self.assertIsNone(page_config.private_draft(actor, "page:produtos"))

    @staticmethod
    def drop_schema(url, schema):
        with psycopg.connect(url, autocommit=True) as con:
            con.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
