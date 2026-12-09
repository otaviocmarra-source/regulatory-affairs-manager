import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from regulatory import assistant_agent as agent, auth, db, form_config, ui


class AssistantAgentTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, {
            "RAM_DATABASE_URL": "", "RAM_DB_PATH": str(Path(temp.name) / "assistant.sqlite"), "RAM_DEPLOYMENT": "",
            "RAM_REQUIRE_AUTH": "1", "RAM_SETUP_TOKEN": "setup-somente-de-teste-ficticio",
        })
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(ui.set_scope, None)
        db.initialize(demo=False)
        auth.bootstrap(os.environ["RAM_SETUP_TOKEN"], "admin_qa", "Admin fictício", "senha de teste fictícia!")
        self.admin = auth.authenticate("admin_qa", "senha de teste fictícia!")
        auth.add_account(self.admin, "consulta_qa", "Consulta fictícia", "senha de consulta fictícia!", "Consulta")
        self.reader = auth.authenticate("consulta_qa", "senha de consulta fictícia!")

    def test_command_requires_confirmation_and_is_persisted_once(self):
        conversation = agent.start(self.admin)
        agent.ask(self.admin, conversation, "Crie um evento denominado Reunião fictícia em 21/12/2026")
        _, proposals = agent.conversation_messages(self.admin, conversation)
        self.assertEqual(proposals[0]["state"], "Pendente")
        self.assertEqual(db.rows("SELECT id FROM calendar_events"), [])
        with self.assertRaises(ValueError):
            agent.decide(self.reader, proposals[0]["id"], True)
        url = agent.decide(self.admin, proposals[0]["id"], True)
        self.assertIn("2026-12-21", url)
        _, proposals = agent.conversation_messages(self.admin, conversation)
        self.assertEqual(proposals[0]["state"], "Aplicada")
        self.assertEqual(ui.scheduled_deadlines()[0]["title"], "Reunião fictícia")
        with self.assertRaises(ValueError):
            agent.decide(self.admin, proposals[0]["id"], True)
        self.assertEqual(len(db.rows("SELECT id FROM calendar_events")), 1)
        self.assertEqual(db.rows("SELECT outcome FROM assistant_audit ORDER BY id DESC")[0]["outcome"], "Gravada no banco")

    def test_admin_criterion_respects_current_configuration(self):
        command = 'Crie um campo denominado "Exemplo fictício" no formulário de Produtos'
        other = agent.start(self.reader)
        agent.ask(self.reader, other, command)
        messages, proposals = agent.conversation_messages(self.reader, other)
        self.assertFalse(proposals)
        self.assertIn("não pode", messages[-1]["content"])
        with self.assertRaises(ValueError):
            agent.conversation_messages(self.admin, other)
        conversation = agent.start(self.admin)
        agent.ask(self.admin, conversation, command)
        _, proposals = agent.conversation_messages(self.admin, conversation)
        self.assertEqual(form_config.structure("products").items, [])
        agent.decide(self.admin, proposals[0]["id"], True)
        self.assertEqual(form_config.structure("products").items[0]["title"], "Exemplo fictício")

    def test_read_does_not_create_a_proposal(self):
        conversation = agent.start(self.reader)
        agent.ask(self.reader, conversation, "Mostre todos os produtos")
        messages, proposals = agent.conversation_messages(self.reader, conversation)
        self.assertFalse(proposals)
        self.assertIn("Nenhum produto autorizado", messages[-1]["content"])

    def test_local_registration_and_editor_persist_with_permissions(self):
        from regulatory import page_config

        conversation = agent.start(self.admin)

        def apply(command):
            agent.ask(self.admin, conversation, command)
            _, proposals = agent.conversation_messages(self.admin, conversation)
            return agent.decide(self.admin, proposals[0]["id"], True)

        apply('Cadastre um fabricante chamado "Controle Fictício"\nPaís: Brasil')
        apply('Cadastre um produto chamado "Dispositivo de Teste"\nClasse de risco III ou IV: IV\nNome ou código do fabricante: Controle Fictício')
        code = db.rows("SELECT code FROM products")[0]["code"]
        apply(f'Cadastre um processo\nCódigo interno do produto: {code}\nAssunto: Regularização de teste\nNúmero do processo: 25351.123456/2026-01')
        apply('Cadastre uma exigência chamada "Resposta fictícia"\nNúmero do processo: 25351.123456/2026-01\nPrazo: 31/12/2026')
        self.assertEqual(db.rows("SELECT due FROM requirements")[0]["due"], "2026-12-31")
        report = 'Crie um campo de referência chamado "Fabricante alternativo"\nMódulo: Produtos\nCadastro de origem: Fabricantes'
        apply(report)
        item = form_config.structure("products").items[0]
        self.assertEqual((item["kind"], item["target"]), ("reference", "manufacturers"))
        page_config.save_draft(self.admin, "page:produtos", {"title": "Portfólio de teste"})
        with self.assertRaises(ValueError):
            page_config.private_draft(self.reader, "page:produtos")
        page_config.publish("produtos", 0, {"title": "Portfólio publicado"}, self.admin)
        db.initialize(demo=False)
        self.assertEqual(page_config.published()["produtos"]["title"], "Portfólio publicado")
        self.assertIsNone(page_config.private_draft(self.admin, "page:produtos"))
        with self.assertRaises(ValueError):
            page_config.publish("produtos", 0, {"title": "Versão antiga"}, self.admin)
        page_config.publish("produtos", 1, {}, self.admin, restore=0)
        self.assertEqual(page_config.published()["produtos"]["title"], "")
        self.assertEqual(db.rows("SELECT code FROM products")[0]["code"], code)

    def test_private_drafts_and_conditional_anvisa_requiredness(self):
        from regulatory import anvisa, record_drafts

        record_drafts.save(self.admin, "anvisa:new", {"product": {"name": "Cadastro fictício incompleto"}})
        self.assertTrue(record_drafts.load(self.admin, "anvisa:new"))
        self.assertEqual(record_drafts.load(self.reader, "anvisa:new"), {})
        with self.assertRaises(ValueError):
            record_drafts.save(self.reader, "anvisa:new", {})
        rule = {"registration_number": {"required": False, "required_if": {"field": "status", "value": "Registrado"}}}
        form_config.publish("products", [], {}, 0, self.admin, rules=rule)
        maker = dict(name="Fabricante fictício", country="Brasil", identifier="", site="", contact="", notes="")
        product = dict(code="", name="Dispositivo fictício", risk_class="III", category="", manufacturer_id=None,
                       status="Registrado", owner="", notes="")
        values = {key: None for key in anvisa.DETAIL_FIELDS}
        with self.assertRaisesRegex(ValueError, "número do registro ANVISA"):
            anvisa.save_registration(values, self.admin.name, product=product, manufacturer=maker)
        self.assertFalse(db.rows("SELECT id FROM manufacturers"))
        anvisa.save_registration(values, self.admin.name, product=product | {"status": "Em desenvolvimento"}, manufacturer=maker)
        self.assertEqual(db.rows("SELECT status FROM products")[0]["status"], "Em desenvolvimento")
        record_drafts.clear(self.admin, "anvisa:new")
        self.assertFalse(record_drafts.load(self.admin, "anvisa:new"))
