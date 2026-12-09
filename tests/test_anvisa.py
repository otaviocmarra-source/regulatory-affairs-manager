import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from regulatory import anvisa, db, lifecycle, ui


class AnvisaRegistrationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, {"RAM_DATABASE_URL": "", "RAM_DB_PATH": str(Path(folder.name) / "test.sqlite3")})
        env.start()
        self.addCleanup(env.stop)
        ui.set_scope(None)
        self.addCleanup(ui.set_scope, None)
        db.initialize(demo=False)

    def test_structured_copy_keeps_unknown_and_ambiguous_values_empty(self):
        fields, ambiguous = anvisa.parse("""
| Nome do dispositivo medico | Implante Fictício |
|---|---|
Nome Técnico
Dispositivo Fictício
**Número do Registro:** 99999999001
**Situação:** Estado para conferência
**Processo:** 99999.999999/2026-99
CNPJ	99.999.999/9999-00
País: Brasil
País: Outro país
Classificação de Risco: IV – Máximo risco
Data de início da vigência: 09/12/2026
Data de vencimento: não informada no conteúdo copiado.
""")
        self.assertEqual(ambiguous, ["country"])
        self.assertEqual(fields["name"], "Implante Fictício")
        self.assertEqual(fields["registration_number"], "99999999001")
        self.assertEqual(fields["process_number"], "99999.999999/2026-99")
        self.assertEqual(fields["technical_name"], "Dispositivo Fictício")
        self.assertEqual(fields["cnpj"], "99.999.999/9999-00")
        self.assertEqual(anvisa.risk(fields["risk_class"]), "IV")
        self.assertNotIn("valid_until", fields)

    def test_ficha_is_atomic_scoped_and_available_to_deadline_module(self):
        anvisa.save_option("registration_status", "Situação fictícia")
        status = db.rows("SELECT id FROM anvisa_options")[0]["id"]
        fictitious = {
            "registration_number": "99999999001", "process_number": "99999999999202699",
            "registration_status_id": status, "valid_until": db.today().isoformat(),
        }
        product = dict(code="", name="Implante de teste", risk_class="IV", category="", manufacturer_id=None,
                       status="Em desenvolvimento", owner="", notes="")
        maker = dict(name="Fabricante fictício", country="Brasil", identifier="QA-001", site="", contact="", notes="")
        holder = dict(name="Detentor fictício", cnpj="99.999.999/9999-00", afe="9.99.999-9")
        product_id = anvisa.save_registration(fictitious, "Auditor", product=product, manufacturer=maker,
                                              holder=holder, new_technical_name="Dispositivo de Teste", source="Texto da consulta")
        data = db.rows(anvisa.REGISTRATIONS)[0]
        self.assertEqual(data["process_number"], "99999.999999/2026-99")
        self.assertEqual(data["holder"], holder["name"])
        self.assertTrue(data["code"].startswith("RAM-"))
        self.assertEqual(data["technical_name"], "Dispositivo de Teste")
        self.assertEqual(len(ui.upcoming()), 1)
        with self.assertRaisesRegex(ValueError, "Outra pessoa"):
            anvisa.save_registration(fictitious, "Auditor", product_id=product_id)
        with self.assertRaisesRegex(ValueError, "não possui acesso"):
            anvisa.save_registration(fictitious, "Auditor", product_id=product_id, revision=1, scope=[])
        with self.assertRaises(db.INTEGRITY_ERRORS):
            anvisa.save_registration(fictitious, "Auditor", product=product,
                                     manufacturer={**maker, "name": "Fabricante que não deve ser gravado", "identifier": "QA-002"},
                                     holder={**holder, "cnpj": "99.999.999/9999-01"})
        event = db.rows("SELECT * FROM anvisa_registration_events")[0]
        self.assertEqual(json.loads(event["changes"])["holder"]["novo"], holder["name"])
        self.assertEqual(len(db.rows("SELECT id FROM manufacturers")), 1)
        self.assertEqual(len(db.rows("SELECT id FROM anvisa_holders")), 1)
        ui.set_scope(())
        self.assertEqual(ui.upcoming(), [])
        self.assertTrue(lifecycle.remove("products", product_id, "Auditor", "Teste").startswith("Arquivo"))
        self.assertEqual(len(db.rows("SELECT product_id FROM anvisa_registrations")), 1)
