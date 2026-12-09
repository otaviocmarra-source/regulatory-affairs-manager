from datetime import date, datetime
from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

from regulatory import auth, db, export
from regulatory.tracking import analytics, model as m, routes, workbook


def fixture():
    xlsx = Workbook()
    dash = xlsx.active
    dash.title = "Dashboard"
    dash.append(["LEVANTAMENTO DASHBOARD"])
    dash.append(["DASHBOARD | INDICADORES 2026"])
    dash.append(["Pós-registros em exigência", 3, "Artes homologadas", 6, "Materiais de Marketing", 4])
    national = xlsx.create_sheet("Dados Nacionais")
    national.append(["Categoria", "Produto", "Código do Assunto/Tipo", "Fabricante", "Data de protocolo",
                     "Número do processo", "Número do expediente", "Status", "Posição na fila", "Data da atualização", "Observações"])
    national.append(["Pós-registro protocolados", "Dispositivo fictício", "Atualização", "Fabricante de demonstração",
                     datetime(2026, 6, 1), "00000000001", "0008", "Deferido", "10", 46175, ""])
    national.append(["Pós-registro em exigência", "Dispositivo fictício", "Exigência", "Fabricante de demonstração",
                     "21/12/2026", "00000000001", "0008", "Em exigência", "9", None, "Exigência recebida em 17/10/2026"])
    national.append(["Artes homologadas", "Dispositivo fictício", "Rótulo", "Fabricante de demonstração", "Agosto", "", "", 4])
    national.append(["Artes homologadas", "Dispositivo fictício", "Instruções de uso", "Fabricante de demonstração", "Setembro", "", "", 2])
    international = xlsx.create_sheet("Dados Internacional")
    international.append(["Categoria", "Produto", "Assunto", "País", "Fabricante", "Data de protocolo"])
    international.append(["Registros protocolados", "Dispositivo de teste", "Notificação", "", "Fabricante de demonstração", "09/2026"])
    file = BytesIO()
    xlsx.save(file)
    return file.getvalue()


class TrackingTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        env = patch.dict(os.environ, {"RAM_DATABASE_URL": "", "RAM_DEPLOYMENT": "", "RAM_REQUIRE_AUTH": "1",
                                      "RAM_DB_PATH": str(Path(directory.name) / "tracking.sqlite")})
        env.start()
        self.addCleanup(env.stop)
        db.initialize(demo=False)
        with db.connect() as con:
            auth.create_account(con, None, "track-admin", "Administrador de teste", "Senha fictícia para testes 2026!", "Administrador")
            auth.create_account(con, None, "track-staff", "Editor de teste", "Senha fictícia para testes 2026!", "Editor")
        self.admin = auth.authenticate("track-admin", "Senha fictícia para testes 2026!")
        self.staff = auth.authenticate("track-staff", "Senha fictícia para testes 2026!")

    def test_real_shape_preview_preserves_source_and_ambiguity(self):
        raw = fixture()
        original = workbook.preview(self.admin, raw, "Indicadores fictícios.xlsx")
        related = original["records"][1]
        self.assertEqual(related["fields"]["receipt"], "2026-10-17")
        self.assertEqual(related["fields"]["source_date"], "2026-12-21")
        self.assertNotIn("protocol", related["fields"])
        self.assertNotIn("regulatory_due", related["fields"])
        self.assertEqual(original["records"][2]["fields"]["date"], "2026-08")
        self.assertEqual(original["records"][4]["fields"]["protocol"], "2026-09")
        self.assertEqual(original["summary"]["unknown_countries"], 1)
        self.assertEqual(original["summary"]["art_units"], 6)
        self.assertEqual(original["summary"]["reconciliation"][0]["difference"], -2)
        self.assertEqual(len(original["summary"]["duplicate_groups"]), 1)
        self.assertFalse(db.rows("SELECT id FROM tracking_records"))
        with self.assertRaises(ValueError):
            workbook.commit(self.admin, raw, "Indicadores fictícios.xlsx", "digest-inválido")
        with self.assertRaises(PermissionError):
            workbook.preview(self.staff, raw, "Indicadores fictícios.xlsx")
        batch = workbook.commit(self.admin, raw, "Indicadores fictícios.xlsx", original["digest"])
        self.assertEqual(batch["rows"], 5)
        with self.assertRaises(m.Conflict):
            workbook.commit(self.admin, raw, "Indicadores fictícios.xlsx", original["digest"])
        self.assertEqual(len(db.rows("SELECT id FROM tracking_records")), 5)
        self.assertEqual(len(db.rows("SELECT id FROM tracking_history")), 5)

    def test_edit_preserves_protocol_updates_metrics_and_moves_calendar(self):
        first = m.mutate(self.admin,[{"action":"create","kind":m.NATIONAL,"fields":{
            "category":"Pós-registros protocolados","product":"Dispositivo fictício","protocol":"2026-01-23",
            "queue":"20","updated":"2026-02-01","status":"Protocolado"}}])[0]
        new = m.mutate(self.admin,[{"action":"edit","id":first["id"],"revision":1,"fields":{
            "receipt":"2026-02-04","regulatory_due":"2026-02-28","status":"Em exigência","queue":"12","updated":"2026-02-05"}}])[0]
        view = routes.state(self.admin,{"year":2026})
        national = view["indicators"]["cards"]["Protocolos e atividades nacionais"]
        self.assertEqual(next(x["value"] for x in national if x["label"] == "Pós-registros protocolados"), 1)
        self.assertEqual(next(x["value"] for x in national if x["label"] == "Pós-registros em exigência"), 1)
        self.assertEqual(view["indicators"]["events"][0]["date"], "2026-02-28")
        self.assertEqual(view["queue"][first["id"]][-1]["change"], -8)
        final = m.mutate(self.admin,[{"action":"edit","id":first["id"],"revision":2,"fields":{
            "fulfillment":"2026-02-20","regulatory_due":"2026-03-05","status":"Aguardando manifestação da ANVISA"}}])[0]
        self.assertEqual(final["fields"]["protocol"], "2026-01-23")
        self.assertEqual(final["fields"]["receipt"], "2026-02-04")
        self.assertFalse(routes.state(self.admin,{"year":2026})["indicators"]["events"])
        self.assertEqual(len(routes.history_page(self.admin,first["id"],30)["events"]), 3)
        with self.assertRaises(m.Conflict):
            m.mutate(self.admin,[{"action":"edit","id":first["id"],"revision":new["revision"],"fields":{"status":"Errado"}}])
        restored = m.mutate(self.admin,[{"action":"undo","id":first["id"],"revision":3}])[0]
        self.assertEqual(restored["fields"]["regulatory_due"],"2026-02-28")
        self.assertEqual(restored["revision"],4)
        movement = m.mutate(self.admin,[{"action":"movement","id":first["id"],"revision":4,"detail":{
            "type":"Aditamento","date":"2026-03-01","dispatch":"FICTICIO-01","notes":"Anotação de teste"}}])[0]
        self.assertEqual(movement["fields"]["protocol"],"2026-01-23")
        latest = routes.history_page(self.admin,first["id"],30)["events"][0]
        self.assertEqual((latest["action"],latest["detail"]["dispatch"]),("Aditamento","FICTICIO-01"))

    def test_scope_historical_visibility_and_archival(self):
        row = m.mutate(self.admin,[{"action":"create","kind":m.NATIONAL,"fields":{"product":"Produto reservado"}}])[0]
        self.assertEqual(routes.state(self.staff,{})["rows"],[])
        m.grant(self.admin,self.staff.id,["Produto reservado"])
        self.assertEqual(routes.state(self.staff,{})["rows"][0]["id"],row["id"])
        with self.assertRaises(PermissionError):
            m.mutate(self.staff,[{"action":"edit","id":row["id"],"revision":1,"fields":{"product":"Produto fora do escopo"}}])
        archived = m.mutate(self.staff,[{"action":"archive","id":row["id"],"revision":1}])[0]
        self.assertTrue(archived["archived"])
        restored = m.mutate(self.staff,[{"action":"restore","id":row["id"],"revision":2}])[0]
        self.assertFalse(restored["archived"])

    def test_workday_rule_and_export(self):
        layout = m.default_config()
        layout["rules"]["post"] = {"days": 3, "calendar": "segunda-sexta", "reference": "Regra de teste"}
        m.save_config(self.admin,0,layout)
        row = m.mutate(self.admin,[{"action":"create","kind":m.REQUIREMENTS,"fields":{
            "category":"Pós-registros em exigência","receipt":"2026-12-04","subject":"=1+1"}}])[0]
        self.assertEqual(row["fields"]["regulatory_due"],"2026-12-09")
        rows = routes.groups_for_export(self.admin,"requirements",{"year":2026})
        with BytesIO(export.sheets(rows)) as stream:
            result = load_workbook(stream)
            expressions = [cell for row in result.active for cell in row if cell.value == "=1+1"]
            self.assertEqual(expressions[0].data_type,"s")
        self.assertTrue(export.pdf("Relatório fictício",rows).startswith(b"%PDF"))

    def test_partial_months_and_distinct_current_and_historical_metrics(self):
        filt = {"year":2026,"month":9,"start":"2026-09-12","end":"2026-09-30"}
        self.assertTrue(analytics.in_period("2026-09",filt))
        self.assertFalse(analytics.in_period("2026-08",filt))
        stats = analytics.summary([],{"year":2027},m.default_config(),today=date(2026,12,9))
        self.assertEqual(stats["cards"]["Entregas"][0]["value"],0)
