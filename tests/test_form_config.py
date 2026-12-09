import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from regulatory import db, form_config as forms


def field(ident, kind, title, **kwargs):
    return {"id": ident, "kind": kind, "title": title, "default": None, "active": True,
            "required": False, "width": 50, "options": [], "target": "", "formula": ""} | kwargs


class FormConfigTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = patch.dict(os.environ, {"RAM_DATABASE_URL": "", "RAM_DEPLOYMENT": "", "RAM_REQUIRE_AUTH": "0",
                                               "RAM_DB_PATH": str(Path(directory.name) / "test.sqlite")})
        environment.start()
        self.addCleanup(environment.stop)
        db.initialize(demo=False)
        self.maker = dict(name="Fabricante teste", country="Brasil", identifier="", site="", contact="", notes="")

    def test_incompatible_options_restore_and_record_isolation(self):
        criterion = field("c_a", "choice", "Situação", required=True, options=["Válido", "Vencido"])
        self.assertEqual(forms.publish("manufacturers", [criterion], {}, 0, None), 1)
        self.assertFalse(forms.structure("products").items)
        with self.assertRaisesRegex(ValueError, "obrigatório"):
            db.save("manufacturers", self.maker, custom=forms.Submission(1, 0, {}, None))
        self.assertFalse(db.rows("SELECT id FROM manufacturers"))
        ident = db.save("manufacturers", self.maker, custom=forms.Submission(1, 0, {"c_a": "Válido"}, None))
        with self.assertRaisesRegex(ValueError, "incompatível"):
            forms.publish("manufacturers", [criterion | {"options": ["Vencido"]}], {}, 1, None)
        self.assertEqual(forms.publish("manufacturers", [criterion | {"title": "Certificação"}], {}, 1, None), 2)
        with self.assertRaisesRegex(ValueError, "atualizados"):
            db.save("manufacturers", self.maker, ident, custom=forms.Submission(1, 1, {"c_a": "Vencido"}, None))
        self.assertEqual(forms.publish("manufacturers", [], {}, 2, None, restore=1), 3)
        layout, value = forms.open_record("manufacturers", ident)
        self.assertEqual(layout.items[0]["title"], "Situação")
        self.assertEqual(value.fields["c_a"], "Válido")

    def test_calculation_accepts_arithmetic_and_scope_blocks_unknown_refs(self):
        calculation = field("c_total", "calculated", "Total", formula="c_qtd * 3 + 2")
        self.assertEqual(forms.calculate(calculation, {"c_qtd": 4}), 14)
        with self.assertRaises(ValueError):
            forms.calculate(calculation | {"formula": "open(1)"}, {"c_qtd": 4})
        other = db.save("manufacturers", self.maker)
        linked = field("c_link", "reference", "Fabricante de referência", target="manufacturers")
        forms.publish("projects", [linked], {}, 0, None)
        with db.connect() as connection:
            self.assertEqual(forms.linked_records(connection, "manufacturers", []), [])
            self.assertEqual(forms.linked_records(connection, "manufacturers", None)[0]["id"], other)
