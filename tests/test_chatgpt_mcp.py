import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

from starlette.requests import Request

from regulatory import auth, chatgpt_mcp as mcp, db


def request(method, path="/", payload=None, query="", headers=None, media="application/json"):
    raw = (json.dumps(payload) if media == "application/json" else urlencode(payload)).encode() if payload is not None else b""

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    headers = (headers or {}) | {"content-type": media}
    return Request({"type": "http", "method": method, "path": path, "query_string": query.encode(),
                    "scheme": "http", "server": ("127.0.0.1", 3051),
                    "headers": [(key.encode(), value.encode()) for key, value in headers.items()]}, receive)


class ChatGPTConnectorTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = patch.dict(os.environ, {
            "RAM_DATABASE_URL": "", "RAM_DB_PATH": str(Path(directory.name) / "test.sqlite"),
            "RAM_DEPLOYMENT": "", "RAM_REQUIRE_AUTH": "1", "RAM_MCP_ORIGIN": "http://127.0.0.1:3051",
            "RAM_SETUP_TOKEN": "setup-apenas-para-teste-ficticio",
        })
        environment.start()
        self.addCleanup(environment.stop)
        db.initialize(demo=False)
        auth.bootstrap(os.environ["RAM_SETUP_TOKEN"], "teste_admin", "Admin fictício", "senha fictícia 18 caracteres!")
        self.admin = auth.authenticate("teste_admin", "senha fictícia 18 caracteres!")
        auth.add_account(self.admin, "leitor_qa", "Consulta de teste", "consulta fictícia 18 caracteres!", "Consulta")
        self.user = auth.authenticate("leitor_qa", "consulta fictícia 18 caracteres!")
        maker_id = db.save("manufacturers", dict(name="Fabricante de teste", country="Brasil", identifier="", site="", contact="", notes=""))
        self.product = db.save("products", dict(code="QA-1", name="Dispositivo fictício", risk_class="IV", category="",
                                                manufacturer_id=maker_id, status="Em desenvolvimento", owner="", notes=""))
        self.verifier = "x" * 47
        self.challenge = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).decode().rstrip("=")

    def rpc(self, method, key=None, params=None):
        headers = {"authorization": "Bearer " + key} if key else {}
        return asyncio.run(mcp.mcp(request("POST", "/mcp",
                  {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, headers=headers)))

    def test_official_pkce_consent_scoped_access_and_rotation(self):
        discovery = asyncio.run(mcp.auth_metadata(request("GET")))
        self.assertTrue(json.loads(discovery.body)["authorization_response_iss_parameter_supported"])
        self.assertEqual(self.rpc("initialize").status_code, 200)
        self.assertEqual(self.rpc("tools/call", params={"name": "listar_produtos"}).status_code, 401)
        registration = asyncio.run(mcp.register(request("POST", "/oauth/register", {"redirect_uris": [mcp.CALLBACK]})))
        client = json.loads(registration.body)["client_id"]
        bad = asyncio.run(mcp.register(request("POST", "/oauth/register", {"redirect_uris": ["https://example.test/redirect"]})))
        self.assertEqual(bad.status_code, 400)
        payload = {"client_id": client, "redirect_uri": mcp.CALLBACK, "response_type": "code", "state": "test",
                   "code_challenge": self.challenge, "code_challenge_method": "S256", "resource": mcp.resource(), "scope": mcp.SCOPE}
        cookie = auth.begin_session(self.user)
        headers = {"cookie": f"{auth.session_cookie_name()}={cookie}", "origin": mcp.origin()}
        consent = asyncio.run(mcp.authorize(request("GET", query=urlencode(payload), headers=headers)))
        self.assertIn("Autorizar consultas", consent.body.decode())
        self.assertEqual(consent.headers["referrer-policy"], "strict-origin")
        direct = asyncio.run(mcp.authorize(request("GET", "/oauth/authorize")))
        self.assertEqual(direct.headers["location"], "/?pagina=chatgpt")
        approval = payload | {"acao": "autorizar", "confirmacao": mcp.consent_signature(cookie, payload)}
        forged = asyncio.run(mcp.authorize(request("POST", payload=approval | {"confirmacao": "invalid"},
                                                   headers=headers, media="application/x-www-form-urlencoded")))
        self.assertEqual(forged.status_code, 403)
        cross_origin = asyncio.run(mcp.authorize(request("POST", payload=approval,
                                                        headers=headers | {"origin": "null"},
                                                        media="application/x-www-form-urlencoded")))
        self.assertEqual(cross_origin.status_code, 403)
        accepted = asyncio.run(mcp.authorize(request("POST", payload=approval, headers=headers,
                                                     media="application/x-www-form-urlencoded")))
        parsed = parse_qs(urlsplit(accepted.headers["location"]).query)
        self.assertEqual(parsed["iss"], [mcp.origin()])
        exchange = {"grant_type": "authorization_code", "client_id": client, "redirect_uri": mcp.CALLBACK,
                    "code": parsed["code"][0], "resource": mcp.resource(), "code_verifier": self.verifier}
        self.assertIsNone(mcp.exchange(exchange | {"code_verifier": "y" * 47}))
        issued = mcp.exchange(exchange)
        self.assertIsNone(mcp.exchange(exchange))
        output = self.rpc("tools/call", issued["access_token"], {"name": "listar_produtos"})
        self.assertEqual(json.loads(output.body)["result"]["structuredContent"]["produtos"], [])
        refresh = {"grant_type": "refresh_token", "client_id": client, "resource": mcp.resource(),
                   "refresh_token": issued["refresh_token"]}
        new = mcp.exchange(refresh)
        self.assertTrue(new["access_token"])
        self.assertIsNone(mcp.exchange(refresh))
        self.assertEqual(self.rpc("tools/call", new["access_token"], {"name": "listar_produtos"}).status_code, 401)

        auth.update_account(self.admin, self.user.id, "Consulta", True, [self.product])
        self.user = auth.authenticate("leitor_qa", "consulta fictícia 18 caracteres!")
        exchange["code"] = mcp.issue_code(payload, self.user)
        issued = mcp.exchange(exchange)
        result = self.rpc("tools/call", issued["access_token"], {"name": "listar_produtos"})
        self.assertEqual(json.loads(result.body)["result"]["structuredContent"]["produtos"][0]["code"], "QA-1")
        mcp.revoke(self.user, mcp.current_grants(self.user)[0]["id"])
        self.assertEqual(self.rpc("tools/call", issued["access_token"], {"name": "listar_produtos"}).status_code, 401)
