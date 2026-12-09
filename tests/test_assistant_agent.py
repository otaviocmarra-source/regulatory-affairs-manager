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
