import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from regulatory import auth, db, form_config, page_config, visual_config


def tile(ident, kind, title, **values):
    return {"id": ident, "kind": kind, "title": title, "children": []} | values


class VisualConfigTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        env = patch.dict(os.environ, {"RAM_DATABASE_URL": "", "RAM_DEPLOYMENT": "", "RAM_REQUIRE_AUTH": "1",
                                      "RAM_DB_PATH": str(Path(directory.name) / "visual.sqlite")})
        env.start()
        self.addCleanup(env.stop)
        db.initialize(demo=False)
        with db.connect() as con:
            auth.create_account(con, None, "visual-admin", "Admin visual", "Senha de testes visuais 2026!", "Administrador")
            auth.create_account(con, None, "visual-reader", "Consulta visual", "Senha de testes visuais 2026!", "Consulta")
        self.actor = auth.authenticate("visual-admin", "Senha de testes visuais 2026!")
        self.reader = auth.authenticate("visual-reader", "Senha de testes visuais 2026!")

    def current(self, route="produtos"):
        with db.connect() as con:
            return visual_config.state(con, route)

    def test_restore_keeps_field_identity_reference_and_hidden_values(self):
        draft = self.current()
        draft["values"]["title"] = "Portfólio fictício"
        field = tile("c_cc11cc11", "text", "Certificação", required=True)
        group = tile("c_aa11aa11", "group", "Quadro teste", children=[field])
        draft["forms"]["manufacturers"]["nodes"].append(group)
        visual_config.save("produtos", self.actor, draft, draft=True)
        self.assertEqual(self.current()["revision"], 0)
        self.assertEqual(page_config.private_draft(self.actor, "visual:produtos")["values"]["title"], "Portfólio fictício")
        with self.assertRaisesRegex(ValueError, "Permissão"):
            visual_config.save("produtos", self.reader, draft)
        published = visual_config.save("produtos", self.actor, draft)
        self.assertEqual(published["revision"], 1)
        maker = {"name": "Fabricante fictício", "country": "Brasil", "identifier": "", "site": "", "contact": "", "notes": ""}
        record = db.save("manufacturers", maker, custom=form_config.Submission(1, 0, {"c_cc11cc11": "Valor original"}, None))

        published["forms"]["manufacturers"]["nodes"][0]["removed"] = True
        hidden = visual_config.save("produtos", self.actor, published)
        layout, values = form_config.open_record("manufacturers", record)
        self.assertTrue(layout.items[1]["concealed"])
        db.save("manufacturers", maker | {"notes": "Editado"}, record,
                custom=form_config.Submission(layout.revision, values.revision, {}, None))
        self.assertEqual(form_config.open_record("manufacturers", record)[1].fields[field["id"]], "Valor original")
        restored = visual_config.save("produtos", self.actor, hidden, restore=1)
        self.assertEqual(restored["revision"], 3)
        self.assertFalse(form_config.structure("manufacturers").items[1]["concealed"])
        self.assertEqual(form_config.open_record("manufacturers", record)[1].fields[field["id"]], "Valor original")
        self.assertEqual(page_config.history("produtos")[0]["restored_from"], 1)
        with self.assertRaisesRegex(ValueError, "Outra publicação"):
            visual_config.save("produtos", self.actor, hidden)

    def test_incompatible_form_rolls_back_all_configuration_writes(self):
        draft = self.current()
        field = tile("c_cc11cc11", "text", "Anotação")
        draft["forms"]["manufacturers"]["nodes"].append(field)
        version = visual_config.save("produtos", self.actor, draft)
        maker = {"name": "Fabricante fictício", "country": "Brasil", "identifier": "", "site": "", "contact": "", "notes": ""}
        db.save("manufacturers", maker, custom=form_config.Submission(1, 0, {field["id"]: "Texto"}, None))

        version["values"]["title"] = "Alteração inválida"
        version["forms"]["products"]["titles"]["name"] = "Nome alternativo"
        version["forms"]["manufacturers"]["nodes"][0]["kind"] = "number"
        with self.assertRaisesRegex(ValueError, "incompatível"):
            visual_config.save("produtos", self.actor, version)
        self.assertEqual(self.current()["revision"], 1)
        self.assertEqual(form_config.structure("products").revision, 0)

    def test_protected_native_tools_and_untrusted_assets(self):
        draft = self.current("documentos")
        draft["nodes"] = [tile("canvas_outer", "group", "Documentação", hidden=True, children=draft["nodes"])]
        with self.assertRaisesRegex(ValueError, "visíveis"):
            visual_config.save("documentos", self.actor, draft)
        draft["nodes"][0]["hidden"] = False
        draft["nodes"].append(tile("bad_link", "button", "Link", url="javascript:alert(1)"))
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            visual_config.save("documentos", self.actor, draft)
        self.assertEqual(self.current("documentos")["revision"], 0)
