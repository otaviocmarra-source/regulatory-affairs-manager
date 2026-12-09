import asyncio
from dataclasses import replace
from base64 import urlsafe_b64encode
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

from cryptography.hazmat.primitives.asymmetric import rsa
import jwt

from regulatory import auth, db, siwc, siwc_plan, siwc_web, ui
from test_chatgpt_mcp import request


BASE = "http://127.0.0.1:3051"
CLIENT_ID = "oaiapp_example_test"
METADATA = {"authorize": siwc.ISSUER + "/api/accounts/authorize", "token": siwc.ISSUER + "/api/accounts/oauth/token",
            "jwks": siwc.ISSUER + "/.well-known/jwks.json", "revoke": siwc.ISSUER + "/api/accounts/oauth/revoke"}


class SignInWithChatGPTTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = patch.dict(os.environ, {
            "RAM_DATABASE_URL": "", "RAM_DB_PATH": str(Path(directory.name) / "test.sqlite"),
            "RAM_DEPLOYMENT": "", "RAM_REQUIRE_AUTH": "1", "RAM_SIWC_ORIGIN": BASE,
            "RAM_SETUP_TOKEN": "setup-apenas-para-teste-ficticio", "RAM_AI_MASTER_KEY": "chave-local-de-teste-ficticia" * 2,
            "RAM_SIWC_CLIENT_ID": CLIENT_ID, "RAM_SIWC_PLAN_ENABLED": "0", "RAM_SIWC_CLIENT_AUTH": "none",
            "RAM_SIWC_CLIENT_SECRET": "",
        })
        environment.start()
        self.addCleanup(environment.stop)
        db.initialize(demo=False)
        auth.bootstrap(os.environ["RAM_SETUP_TOKEN"], "admin@example.test", "Admin fictício", "senha fictícia 18 caracteres!")
        self.admin = auth.authenticate("admin@example.test", "senha fictícia 18 caracteres!")
        auth.add_account(self.admin, "leitor", "Consulta de teste", "consulta fictícia 18 caracteres!", "Consulta")
        self.reader = auth.authenticate("leitor", "consulta fictícia 18 caracteres!")
        self.native = auth.begin_session(self.admin)
        self.reader_session = auth.begin_session(self.reader)
        self.settings = siwc.client()
        discovery = patch.object(siwc, "metadata", return_value=METADATA)
        discovery.start()
        self.addCleanup(discovery.stop)
        keys = patch.object(siwc, "signing_keys")
        keys.start().return_value.get_signing_key_from_jwt.return_value.key = self.private_key.public_key()
        self.addCleanup(keys.stop)

    def signed_identity(self, expected_nonce, **overrides):
        now = int(time.time())
        claims = {"iss": siwc.ISSUER, "aud": CLIENT_ID, "sub": "openai_ficticio_123", "iat": now,
                  "exp": now + 120, "nonce": expected_nonce, "email": "admin@example.test", "email_verified": True,
                  "sid": "provider-session-test"}
        return jwt.encode(claims | overrides, self.private_key, algorithm="RS256", headers={"kid": "test-signing-key"})

    def test_token_exchange_uses_the_registered_client_authentication_method(self):
        data = {"grant_type": "authorization_code", "code": "code-fixture"}
        reply = SimpleNamespace(status_code=200, json=lambda: {})
        with patch.object(siwc.requests, "post", return_value=reply) as post:
            siwc.token_request(self.settings, data)
            args, options = post.call_args
            self.assertEqual(args, (METADATA["token"],))
            self.assertEqual(options["data"], {"client_id": CLIENT_ID, **data})
            self.assertNotIn("Authorization", options["headers"])
            self.assertFalse(options["allow_redirects"])
            confidential = replace(self.settings, auth_method="client_secret_basic", secret="test-fixture")
            siwc.token_request(confidential, data)
            options = post.call_args.kwargs
            self.assertEqual(options["data"], data)
            self.assertEqual(options["headers"]["Authorization"], siwc.token_headers(confidential)["Authorization"])
            self.assertTrue(options["headers"]["Authorization"].startswith("Basic "))

    @staticmethod
    def response_cookie(response, name):
        from http.cookies import SimpleCookie
        for key, value in response.raw_headers:
            if key == b"set-cookie":
                cookies = SimpleCookie(value.decode())
                if name in cookies and cookies[name].value:
                    return cookies[name].value
        return None

    @staticmethod
    def cookie_header(flow=None, local=None, **headers):
        values = {siwc.session_cookie(): flow, auth.session_cookie_name(): local}
        return {"cookie": "; ".join(f"{key}={value}" for key, value in values.items() if value), **headers}

    def browser_start(self, local=None):
        response = asyncio.run(siwc_web.start(request("GET", "/auth/openai", headers=self.cookie_header(local=local))))
        params = {key: value[0] for key, value in parse_qs(urlsplit(response.headers["location"]).query).items()}
        return self.response_cookie(response, siwc.session_cookie()), params

    def browser_callback(self, flow, params, local=None, *, subject="openai_ficticio_123", email="admin@example.test"):
        tokens = {"id_token": self.signed_identity(params["nonce"], sub=subject, email=email)}
        with patch.object(siwc, "token_request", return_value=tokens) as exchange:
            response = asyncio.run(siwc_web.callback(request(
                "GET", siwc.CALLBACK, query=urlencode({"state": params["state"], "code": "code-fixture"}),
                headers=self.cookie_header(flow, local),
            )))
            if exchange.called:
                body = exchange.call_args.args[1]
                challenge = urlsafe_b64encode(hashlib.sha256(body["code_verifier"].encode()).digest()).decode().rstrip("=")
                self.assertEqual(body["redirect_uri"], BASE + siwc.CALLBACK)
                self.assertEqual(params["code_challenge_method"], "S256")
                self.assertEqual(challenge, params["code_challenge"])
        return response

    def browser_link(self):
        flow, params = self.browser_start(self.native)
        pending = self.browser_callback(flow, params, self.native)
        self.assertEqual(pending.status_code, 200)
        self.assertEqual(pending.headers["referrer-policy"], "strict-origin")
        self.assertIn("Confirmar vínculo", pending.body.decode())
        self.assertEqual(db.rows("SELECT id FROM siwc_links"), [])
        confirmation = re.search(rb'name="confirmation" type="hidden" value="([^"]+)"', pending.body)[1].decode()

        def confirm(local, origin=BASE):
            return asyncio.run(siwc_web.link(request(
                "POST", "/auth/openai/link", {"confirmation": confirmation},
                headers=self.cookie_header(flow, local, origin=origin), media="application/x-www-form-urlencoded",
            )))

        self.assertEqual(confirm(self.native, "https://example.test").status_code, 403)
        self.assertIn("siwc=failed", confirm(self.reader_session).headers["location"])
        finished = confirm(self.native)
        self.assertIn("siwc=linked", finished.headers["location"])
        self.assertIn("siwc=failed", confirm(self.native).headers["location"])
        return self.response_cookie(finished, auth.session_cookie_name())

    def test_account_link_requires_local_session_and_explicit_confirmation(self):
        flow, params = self.browser_start()
        self.assertEqual(params["scope"], "openid profile email")
        before_link = self.browser_callback(flow, params)
        self.assertIn("siwc=unlinked", before_link.headers["location"])
        self.assertIsNone(self.response_cookie(before_link, auth.session_cookie_name()))

        linked_token = self.browser_link()
        user = auth.resolve_session(linked_token)
        self.assertEqual((user.id, user.role), (self.admin.id, self.admin.role))
        self.assertIsNone(auth.resolve_session(self.native))

        flow, params = self.browser_start()
        after_link = self.browser_callback(flow, params, email="outro-email@example.test")
        self.assertEqual(after_link.headers["location"], "/")
        last_token = self.response_cookie(after_link, auth.session_cookie_name())
        self.assertEqual(auth.resolve_session(last_token).id, self.admin.id)
        self.assertIn("siwc=failed", self.browser_callback(flow, params).headers["location"])

        independent = auth.begin_session(self.admin)
        self.assertEqual(siwc.disconnect(self.settings, independent, unlink=True), "")
        self.assertIsNone(auth.resolve_session(linked_token))
        self.assertIsNone(auth.resolve_session(last_token))
        self.assertEqual(auth.resolve_session(independent).id, self.admin.id)
        self.assertEqual(db.rows("SELECT id FROM siwc_links"), [])
        self.assertTrue(db.rows("SELECT id FROM account_audit WHERE action='Identidade ChatGPT desvinculada'"))

    def test_state_is_bound_to_browser_short_lived_and_atomic(self):
        flow, params = self.browser_start()
        with self.assertRaises(siwc.SignInError):
            siwc.consume(self.settings, secrets.token_urlsafe(32), params["state"])

        def consume():
            try:
                return siwc.consume(self.settings, flow, params["state"])["mode"]
            except siwc.SignInError:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(lambda _: consume(), range(2))).count("login"), 1)
        flow, params = self.browser_start()
        with self.assertRaises(siwc.SignInError):
            siwc.consume(self.settings, flow, params["state"], now=int(time.time()) + siwc.FLOW_SECONDS + 1)

    def test_oidc_checks_signature_issuer_audience_expiry_nonce_and_email(self):
        nonce = "nonce-teste"
        fixtures = (
            {"nonce": "wrong"}, {"aud": "different_client"}, {"iss": "https://example.test"},
            {"exp": int(time.time()) - 60}, {"aud": [CLIENT_ID, "different_client"]}, {"sub": ""},
        )
        for claims in fixtures:
            with self.subTest(claims=claims), self.assertRaises(siwc.SignInError):
                siwc.verify_identity(self.signed_identity(nonce, **claims), nonce, self.settings)
        signature = self.signed_identity(nonce).rsplit(".", 1)[0] + "." + "A" * 100
        with self.assertRaises(siwc.SignInError):
            siwc.verify_identity(signature, nonce, self.settings)
        identity = siwc.verify_identity(self.signed_identity(nonce, email_verified=False), nonce, self.settings)
        self.assertEqual(identity.email, "")
        self.assertEqual(identity.subject, "openai_ficticio_123")

    def test_activation_disabled_without_complete_client(self):
        with patch.dict(os.environ, {"RAM_SIWC_CLIENT_ID": ""}):
            self.assertFalse(ui.chatgpt_sign_in_link())
            response = asyncio.run(siwc_web.start(request("GET", "/auth/openai")))
        self.assertIn("siwc=unavailable", response.headers["location"])
        with patch.dict(os.environ, {"RAM_SIWC_CLIENT_AUTH": "client_secret_basic"}):
            self.assertIsNone(siwc.client())
        self.assertIn("data-oai-siwc-button", ui.chatgpt_sign_in_link())
        with patch.dict(os.environ, {"RAM_SIWC_ORIGIN": "https://regulatory-app.example.test"}):
            response = asyncio.run(siwc_web.start(request("GET", "/auth/openai")))
            self.assertIn("Secure", response.headers["set-cookie"])
            self.assertIn("HttpOnly", response.headers["set-cookie"])
            self.assertIn("SameSite=lax", response.headers["set-cookie"])

    def test_plan_requires_separate_grant_and_keeps_credentials_encrypted(self):
        linked = self.browser_link()
        self.assertFalse(siwc.link_info(self.admin, self.settings)["plan"])
        self.assertFalse(self.settings.plan_enabled)
        with self.assertRaises(siwc.SignInError):
            siwc.access_token(self.admin, self.settings)
        with patch.dict(os.environ, {"RAM_SIWC_PLAN_ENABLED": "1"}), patch("regulatory.budget.inference_allowed", return_value=True):
            settings = siwc.client()
            headers = self.cookie_header(local=linked, origin=BASE)
            denied = asyncio.run(siwc_web.plan(request("POST", "/auth/openai/plan", {"credits_off": "no"}, headers=headers,
                                                        media="application/x-www-form-urlencoded")))
            self.assertIn("siwc=plan_pending", denied.headers["location"])
            authorized = asyncio.run(siwc_web.plan(request("POST", "/auth/openai/plan", {"credits_off": "yes"}, headers=headers,
                                                            media="application/x-www-form-urlencoded")))
            params = parse_qs(urlsplit(authorized.headers["location"]).query)
            self.assertEqual(params["resource"], [siwc.RESOURCE])
            self.assertTrue(siwc.PLAN_SCOPE <= set(params["scope"][0].split()))
            transaction = siwc.consume(settings, self.response_cookie(authorized, siwc.session_cookie()), params["state"][0])
            tokens = {"access_token": "fictitious-oauth-access", "refresh_token": "fictitious-oauth-refresh",
                      "expires_in": 60, "token_type": "Bearer"}
            with self.assertRaises(siwc.SignInError):
                siwc.consent_plan(settings, linked, transaction, siwc.Identity("openai_ficticio_123"), tokens)
            tokens["scope"] = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
            with self.assertRaises(siwc.SignInError):
                siwc.consent_plan(settings, linked, transaction, siwc.Identity("outra_conta"), tokens)
            now = int(time.time())
            siwc.consent_plan(settings, linked, transaction, siwc.Identity("openai_ficticio_123"), tokens, now=now)
            encrypted = db.rows("SELECT encrypted_tokens FROM siwc_plan_grants")[0]["encrypted_tokens"]
            self.assertNotIn(tokens["access_token"], encrypted)
            self.assertNotIn(tokens["refresh_token"], encrypted)
            self.assertEqual(siwc.access_token(self.admin, settings, now=now), tokens["access_token"])
            with patch.object(siwc, "token_request", return_value={
                "access_token": "updated-fictitious-access", "refresh_token": "updated-fictitious-refresh",
                "expires_in": 3600, "token_type": "Bearer",
            }) as exchange:
                self.assertEqual(siwc.access_token(self.admin, settings, now=now + 40), "updated-fictitious-access")
                self.assertEqual(exchange.call_args.args[1]["refresh_token"], tokens["refresh_token"])
            self.assertEqual(siwc.disconnect(settings, linked, unlink=False), "updated-fictitious-refresh")
            self.assertIsNotNone(auth.resolve_session(linked))
            self.assertFalse(siwc.link_info(self.admin, settings)["plan"])

    @patch("regulatory.budget.inference_allowed", return_value=True)
    def test_plan_stream_requires_completion_and_does_not_use_api_key(self, allowed):
        def fake_stream(*types):
            data = [line for entry in types for line in (b"data: " + json.dumps(entry).encode(), b"")]
            return SimpleNamespace(headers={"content-type": "text/event-stream"}, iter_lines=lambda **_: iter(data))

        delta = {"type": "response.output_text.delta", "delta": '{"message":"ok"}'}
        with self.assertRaises(siwc.SignInError):
            siwc_plan.stream_text(fake_stream(delta), deadline=time.monotonic() + 5)
        self.assertEqual(siwc_plan.stream_text(fake_stream(delta, {"type": "response.completed"}), deadline=time.monotonic() + 5),
                         '{"message":"ok"}')
        response = fake_stream(delta, {"type": "response.completed"})
        response.status_code = 200
        with patch.object(siwc, "access_token", return_value="oauth-ficticio"), patch("regulatory.siwc_plan.requests.post") as post:
            post.return_value.__enter__.return_value = response
            with self.assertRaises(siwc.SignInError):
                siwc_plan.run(self.admin, "modelo", "conteúdo", purpose="Teste", consent=True, synthetic=False)
            post.assert_not_called()
            result, source = siwc_plan.run(self.admin, "modelo", "conteúdo fictício", purpose="Teste", consent=True, synthetic=True)
            self.assertEqual((result["message"], source), ("ok", "ChatGPT · modelo"))
            self.assertEqual(post.call_args.args[0], "https://api.openai.com/v1/responses")
            self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer oauth-ficticio")
            self.assertEqual((post.call_args.kwargs["json"]["store"], post.call_args.kwargs["json"]["stream"]), (False, True))
            self.assertEqual(db.rows("SELECT provider FROM ai_usage")[0]["provider"], "chatgpt_plan")

    def test_zero_budget_blocks_provider_paths_with_credentials_and_environment_switches(self):
        from regulatory import ai, assistant_provider
        with patch.dict(os.environ, {"RAM_SIWC_PLAN_ENABLED": "1", "RAM_GEMINI_KEY": "teste"}), \
                patch("requests.post") as send, patch("requests.request") as request_api:
            self.assertFalse(siwc.client().plan_enabled)
            self.assertFalse(ai.allowed(ai.Config(enabled=True)))
            blocked = (
                lambda: ai.run("teste", [], consent=True, synthetic=True, purpose="Teste"),
                lambda: ai.Gemini().generate(ai.DEFAULT_MODEL, "teste", "teste", []),
                lambda: assistant_provider.http("POST", "responses", assistant_provider.Settings(secret="teste")),
                lambda: siwc_plan.run(self.admin, "modelo", "teste", purpose="Teste", consent=True, synthetic=True),
                lambda: siwc_plan.catalog(self.admin),
            )
            for action in blocked:
                with self.assertRaisesRegex(ValueError, r"R\$ 0,00"):
                    action()
            send.assert_not_called()
            request_api.assert_not_called()
            self.assertFalse(db.rows("SELECT provider FROM ai_usage"))
