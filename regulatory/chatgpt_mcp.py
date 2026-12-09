"""Remote MCP resource for ChatGPT with audience-bound, revocable OAuth access."""
import base64
from datetime import timedelta
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from regulatory import auth, db, session_routes, ui


DEFAULT_ORIGIN = "https://regulatory-affairs-manager.onrender.com"
CALLBACK = "https://chatgpt.com/connector_platform_oauth_redirect"
SCOPE = "regulatory:read"
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26")
NO_STORE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"}
HTML_HEADERS = {**NO_STORE, "Referrer-Policy": "strict-origin", "Content-Security-Policy":
                "default-src 'none'; style-src 'unsafe-inline'; form-action 'self' https://chatgpt.com/connector_platform_oauth_redirect; base-uri 'none'; frame-ancestors 'none'"}
TOOL_SCHEMES = [{"type": "oauth2", "scopes": [SCOPE]}]
TOOLS = (
    {"name": "listar_produtos", "title": "Listar produtos autorizados",
     "description": "Consulta identificadores, nomes, fabricantes e classes de risco dos produtos concedidos à conta.",
     "inputSchema": {"type": "object", "properties": {"busca": {"type": "string", "maxLength": 100}},
                     "additionalProperties": False}},
    {"name": "listar_prazos", "title": "Consultar próximos prazos",
     "description": "Lista prazos dentro do escopo da conta a partir de hoje, com máximo de 30 dias.",
     "inputSchema": {"type": "object", "properties": {"dias": {"type": "integer", "minimum": 1, "maximum": 30}},
                     "additionalProperties": False}},
    {"name": "consultar_formulario", "title": "Consultar a estrutura de um formulário",
     "description": "Mostra a estrutura publicada de um formulário sem retornar valores de registros. Requer Administrador.",
     "inputSchema": {"type": "object", "properties": {"modulo": {"type": "string"}},
                     "required": ["modulo"], "additionalProperties": False}},
)


def origin():
    configured = os.environ.get("RAM_MCP_ORIGIN") or (DEFAULT_ORIGIN if auth.production_mode() else "")
    parts = urlsplit(configured)
    if ((parts.scheme == "https" or parts.scheme == "http" and parts.hostname in {"127.0.0.1", "localhost"})
        and parts.hostname and not (parts.username or parts.password or parts.path or parts.query or parts.fragment)):
        return configured
    return ""


def resource():
    return origin() + "/mcp"


def enabled():
    return bool(origin() and auth.enabled() and auth.cloud_configured())


def private_json(data, status=200):
    return JSONResponse(data, status_code=status, headers=NO_STORE)


def oauth_error(code, status=400):
    return private_json({"error": code}, status)


def unauthorized():
    metadata = origin() + "/.well-known/oauth-protected-resource"
    header = f'Bearer resource_metadata="{metadata}", scope="{SCOPE}"'
    return Response(status_code=401, headers={**NO_STORE, "WWW-Authenticate": header})


async def body(request, *, json_body=False):
    mime = "application/json" if json_body else "application/x-www-form-urlencoded"
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != mime:
        raise ValueError("Unsupported media type")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 8192:
            raise ValueError("Request too large")
        data.extend(chunk)
    if json_body:
        payload = json.loads(data)
    else:
        fields = parse_qs(data.decode(), keep_blank_values=True, strict_parsing=True, max_num_fields=20)
        if any(len(values) != 1 for values in fields.values()):
            raise ValueError("Duplicate parameter")
        payload = {key: value[0] for key, value in fields.items()}
    if not isinstance(payload, dict):
        raise ValueError("Expected object")
    return payload


async def resource_metadata(request):
    if not enabled():
        return Response(status_code=404)
    return private_json({"resource": resource(), "authorization_servers": [origin()], "scopes_supported": [SCOPE],
                         "bearer_methods_supported": ["header"], "resource_name": "Regulatory Affairs Manager"})


async def auth_metadata(request):
    if not enabled():
        return Response(status_code=404)
    base = origin()
    return private_json({
        "issuer": base, "authorization_endpoint": base + "/oauth/authorize",
        "token_endpoint": base + "/oauth/token", "registration_endpoint": base + "/oauth/register",
        "scopes_supported": [SCOPE], "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"], "token_endpoint_auth_methods_supported": ["none"],
        "code_challenge_methods_supported": ["S256"], "authorization_response_iss_parameter_supported": True,
    })


def register_client():
    with db.connect() as con:
        db.lock_write(con, "chatgpt_clients")
        # All callers are constrained to the same registered OpenAI HTTPS redirect and PKCE.
        existing = con.execute("SELECT client_id FROM chatgpt_clients WHERE redirect_uri = ? LIMIT 1", (CALLBACK,)).fetchone()
        if existing:
            return existing["client_id"]
        client_id = "ram_" + secrets.token_urlsafe(24)
        con.execute("INSERT INTO chatgpt_clients (client_id, redirect_uri, created_at) VALUES (?, ?, ?)",
                    (client_id, CALLBACK, int(time.time())))
        return client_id


async def register(request):
    if not enabled():
        return Response(status_code=404)
    try:
        data = await body(request, json_body=True)
    except ValueError:
        return oauth_error("invalid_client_metadata")
    if (data.get("redirect_uris") != [CALLBACK] or data.get("token_endpoint_auth_method", "none") != "none"
        or not isinstance(data.get("grant_types", []), list)
        or any(value not in ("authorization_code", "refresh_token") for value in data.get("grant_types", []))
        or data.get("response_types", ["code"]) != ["code"]):
        return oauth_error("invalid_client_metadata")
    client = await run_in_threadpool(register_client)
    return private_json({"client_id": client, "redirect_uris": [CALLBACK], "token_endpoint_auth_method": "none",
                         "client_name": "ChatGPT", "response_types": ["code"], "scope": SCOPE,
                         "grant_types": ["authorization_code", "refresh_token"]}, 201)


def authorize_params(raw):
    keys = ("client_id", "redirect_uri", "response_type", "code_challenge", "code_challenge_method", "state", "scope", "resource")
    if not all(isinstance(raw.get(key, ""), str) for key in keys):
        return None
    data = {key: raw.get(key, "") for key in keys}
    if (data["redirect_uri"] != CALLBACK or data["response_type"] != "code" or data["code_challenge_method"] != "S256"
        or data["scope"] not in ("", SCOPE) or data["resource"] != resource()
        or not 1 <= len(data["state"]) <= 512 or not re.fullmatch(r"[A-Za-z0-9_-]{43}", data["code_challenge"])):
        return None
    if not db.rows("SELECT 1 FROM chatgpt_clients WHERE client_id = ? AND redirect_uri = ?", (data["client_id"], CALLBACK)):
        return None
    return data


def consent_signature(token, params):
    return hmac.new(token.encode(), urlencode(sorted(params.items())).encode(), hashlib.sha256).hexdigest()


def auth_page(content, status=200):
    return HTMLResponse(
        """<!doctype html><html lang="pt-BR"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Autorizar conector MCP</title>
<style>
body{background:#edf3f7;color:#17384c;font:16px system-ui;margin:0;padding:32px 16px}
main{max-width:540px;margin:auto;border-radius:16px;padding:30px;background:white}
label{display:block;margin:14px 0 4px}input:not([type=hidden]){padding:10px;width:95%;border:1px solid #78939b}
button{border:1px solid #0a685f;background:#0a685f;color:white;padding:10px 14px;border-radius:8px;margin:15px 10px 0 0}
button.secondary{background:white;color:#15394d}
</style><main><p>Regulatory Affairs Manager</p><h1>Autorizar conector MCP</h1>""" + content + "</main></html>",
        status_code=status, headers=HTML_HEADERS,
    )


def authorization_screen(params, user, token, bad_login=False):
    inputs = "".join(f'<input type="hidden" name="{key}" value="{ui.h(value)}">' for key, value in params.items())
    if not user:
        error = '<p role="alert">Confira as credenciais ou aguarde antes de tentar novamente.</p>' if bad_login else ""
        return auth_page(error + f'<p>Entre com sua conta do Regulatory Affairs Manager.</p>'
                         f'<form method="post" action="/oauth/authorize">{inputs}'
                         '<label for="usuario">Usuário ou e-mail</label><input id="usuario" name="usuario" required'
                         ' autocomplete="username" maxlength="100"><label for="senha">Senha</label>'
                         '<input id="senha" type="password" name="senha" required autocomplete="current-password" maxlength="128">'
                         '<button name="acao" value="entrar">Entrar para revisar o acesso</button></form>')
    return auth_page(f'<p>Conta do sistema: <strong>{ui.h(user.name)}</strong></p>'
                     '<p>O ChatGPT poderá consultar produtos e prazos autorizados para sua conta. Administradores podem '
                     'consultar a estrutura dos formulários. Documentos e operações de escrita ficam fora do acesso concedido.</p>'
                     '<p>Você pode revogar esta conexão no Regulatory Affairs Manager.</p>'
                     f'<form method="post" action="/oauth/authorize">{inputs}'
                     f'<input type="hidden" name="confirmacao" value="{consent_signature(token, params)}">'
                     '<button name="acao" value="autorizar">Autorizar consultas</button>'
                     '<button class="secondary" name="acao" value="recusar">Recusar</button></form>')


def user_from_request(request):
    return auth.resolve_session(request.cookies.get(auth.session_cookie_name()))


def activity(con, account_id, grant_id, action):
    con.execute("INSERT INTO chatgpt_events (account_id, grant_id, action, recorded_at) VALUES (?, ?, ?, ?)",
                (account_id, grant_id, action, db.timestamp()))


def issue_code(params, user):
    now = int(time.time())
    value = secrets.token_urlsafe(32)
    with db.connect() as con:
        db.lock_write(con, f"chatgpt_account:{user.id}")
        con.execute("DELETE FROM chatgpt_codes WHERE expires_at < ?", (now,))
        con.execute("DELETE FROM chatgpt_tokens WHERE expires_at < ?", (now,))
        ident = con.execute("""INSERT INTO chatgpt_grants (account_id, account_version, client_id, scopes, created_at, expires_at)
                               VALUES (?, ?, ?, ?, ?, ?) RETURNING id""",
                            (user.id, user.session_version, params["client_id"], SCOPE, now, now + 30 * 86400)).fetchone()[0]
        con.execute("""INSERT INTO chatgpt_codes (code_hash, grant_id, redirect_uri, challenge, resource, expires_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (auth.token_digest(value), ident, CALLBACK, params["code_challenge"], resource(), now + 180))
        activity(con, user.id, ident, "Conexão autorizada")
    return value


async def authorize(request):
    if not enabled():
        return Response(status_code=404)
    if request.method == "GET":
        if not request.query_params:
            return RedirectResponse("/?pagina=chatgpt", status_code=303, headers=NO_STORE)
        if any(len(request.query_params.getlist(key)) != 1 for key in request.query_params):
            return oauth_error("invalid_request")
        data = dict(request.query_params)
    else:
        if request.headers.get("origin") != origin():
            return authorization_retry()
        try:
            data = await body(request)
        except ValueError:
            return oauth_error("invalid_request")
    params = await run_in_threadpool(authorize_params, data)
    if not params:
        return oauth_error("invalid_request")
    cookie_name = auth.session_cookie_name()
    token = request.cookies.get(cookie_name)
    user = await run_in_threadpool(auth.resolve_session, token)
    if request.method == "GET":
        return authorization_screen(params, user, token)
    action = data.get("acao")
    if action == "entrar" and not user:
        fresh = await run_in_threadpool(session_routes.authenticate_browser, data.get("usuario", ""), data.get("senha", ""), token)
        if not fresh:
            return authorization_screen(params, None, None, bad_login=True)
        result = RedirectResponse("/oauth/authorize?" + urlencode(params), 303, headers=NO_STORE)
        result.set_cookie(cookie_name, fresh, path="/", secure=origin().startswith("https://"), httponly=True, samesite="lax")
        return result
    confirmation = data.get("confirmacao", "")
    if (not user or not re.fullmatch(r"[0-9a-f]{64}", confirmation)
            or not hmac.compare_digest(confirmation, consent_signature(token, params))):
        return authorization_retry()
    result = {"iss": origin(), "state": params["state"]}
    if action == "autorizar":
        result["code"] = await run_in_threadpool(issue_code, params, user)
    elif action == "recusar":
        result["error"] = "access_denied"
    else:
        return oauth_error("invalid_request")
    return RedirectResponse(CALLBACK + "?" + urlencode(result), 303, headers=NO_STORE)


def authorization_retry():
    return auth_page('<p>Esta solicitação não pôde ser confirmada. Reinicie a autorização no ChatGPT.</p>'
                     '<p><a href="https://chatgpt.com/plugins">Abrir Plugins do ChatGPT</a></p>', status=403)


def valid_grant(clause):
    return f"""SELECT g.*, t.expires_at AS token_expiry, a.username, a.role, a.display_name, a.session_version
               FROM chatgpt_grants g JOIN accounts a ON a.id = g.account_id
               JOIN {clause} AND g.revoked_at IS NULL AND g.expires_at > ?
               AND a.active = 1 AND a.session_version = g.account_version"""


def exchange(data):
    kind = data.get("grant_type")
    now = int(time.time())
    if data.get("resource") != resource():
        return None
    with db.connect() as con:
        db.lock_write(con, "chatgpt_token_exchange")
        if kind == "authorization_code":
            verifier = data.get("code_verifier", "")
            if not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier):
                return None
            digest = auth.token_digest(data.get("code", ""))
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            grant = con.execute(valid_grant("""chatgpt_codes t ON t.grant_id = g.id WHERE t.code_hash = ? AND t.challenge = ?
                                            AND t.redirect_uri = ? AND t.used_at IS NULL AND t.expires_at > ?
                                            AND g.client_id = ? AND t.resource = ?"""),
                                (digest, challenge, data.get("redirect_uri"), now, data.get("client_id"), resource(), now)).fetchone()
            if not grant:
                return None
            con.execute("UPDATE chatgpt_codes SET used_at = ? WHERE code_hash = ?", (now, digest))
        elif kind == "refresh_token":
            digest = auth.token_digest(data.get("refresh_token", ""))
            grant = con.execute(valid_grant("""chatgpt_tokens t ON t.grant_id = g.id WHERE t.token_hash = ? AND t.kind = 'refresh'
                                            AND t.expires_at > ? AND g.client_id = ? AND t.resource = ?"""),
                                (digest, now, data.get("client_id"), resource(), now)).fetchone()
            if not grant:
                return None
            changed = con.execute("UPDATE chatgpt_tokens SET used_at = ? WHERE token_hash = ? AND used_at IS NULL",
                                  (now, digest)).rowcount
            if not changed:
                con.execute("UPDATE chatgpt_grants SET revoked_at = ? WHERE id = ?", (now, grant["id"]))
                activity(con, grant["account_id"], grant["id"], "Conexão revogada por tentativa de reutilização")
                return None
        else:
            return None
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        ttl = min(3600, grant["expires_at"] - now)
        con.executemany("INSERT INTO chatgpt_tokens (token_hash, grant_id, resource, kind, expires_at) VALUES (?, ?, ?, ?, ?)",
                        ((auth.token_digest(token), grant["id"], resource(), token_type, expiration)
                         for token, token_type, expiration in ((access, "access", now + ttl), (refresh, "refresh", grant["expires_at"]))))
        return {"access_token": access, "refresh_token": refresh, "token_type": "Bearer", "expires_in": ttl, "scope": SCOPE}


async def token_endpoint(request):
    if not enabled():
        return Response(status_code=404)
    try:
        data = await body(request)
    except ValueError:
        return oauth_error("invalid_request")
    if data.get("grant_type") not in {"authorization_code", "refresh_token"}:
        return oauth_error("unsupported_grant_type")
    payload = await run_in_threadpool(exchange, data)
    return private_json(payload) if payload else oauth_error("invalid_grant")


def current_grants(user):
    return db.rows("""SELECT id, created_at, expires_at, scopes FROM chatgpt_grants WHERE account_id = ? AND
                      account_version = ? AND revoked_at IS NULL AND expires_at > ? ORDER BY id DESC""",
                   (user.id, user.session_version, int(time.time())))


def revoke(user, grant_id):
    with db.connect() as con:
        db.lock_write(con, f"chatgpt_account:{user.id}")
        changed = con.execute("""UPDATE chatgpt_grants SET revoked_at = ?
                                 WHERE id = ? AND account_id = ? AND revoked_at IS NULL""",
                              (int(time.time()), grant_id, user.id)).rowcount
        if changed:
            activity(con, user.id, grant_id, "Conexão revogada")


def authorized_call(request_token, name, arguments):
    digest = auth.session_hash(request_token)
    if not digest:
        return None
    with db.connect() as con:
        now = int(time.time())
        grant = con.execute(valid_grant("""chatgpt_tokens t ON t.grant_id = g.id WHERE t.token_hash = ?
                                        AND t.kind = 'access' AND t.expires_at > ? AND t.resource = ? AND g.scopes = ?"""),
                            (digest, now, resource(), SCOPE, now)).fetchone()
        if not grant:
            return None
        # A call limit is enforced per account across grants. Inputs and results stay out of the audit log.
        db.lock_write(con, f"chatgpt_audit:{grant['account_id']}")
        hour = (db.now() - timedelta(hours=1)).isoformat(timespec="seconds")
        count = con.execute("""SELECT COUNT(*) FROM chatgpt_events WHERE account_id = ? AND recorded_at >= ?
                               AND action IN ('listar_produtos', 'listar_prazos', 'consultar_formulario')""",
                            (grant["account_id"], hour)).fetchone()[0]
        if count >= 60:
            return {"erro": "Limite de 60 consultas por hora atingido."}
        activity(con, grant["account_id"], grant["id"], name)
        scope = None if grant["role"] == "Administrador" else tuple(
            r["product_id"] for r in con.execute("SELECT product_id FROM product_grants WHERE account_id = ?", (grant["account_id"],))
        )
    previous = ui.SCOPE.set(scope)
    try:
        if name == "listar_produtos":
            search = arguments.get("busca", "").casefold()
            return {"produtos": [{key: row[key] for key in ("code", "name", "risk_class", "manufacturer")}
                                 for row in ui.product_list() if search in (row["code"] + " " + row["name"]).casefold()][:25]}
        if name == "listar_prazos":
            start = db.today()
            end = start + timedelta(days=arguments.get("dias", 30))
            return {"prazos": [{key: row[key] for key in ("due", "kind", "title", "product")}
                               for row in ui.scheduled_deadlines() if start.isoformat() <= row["due"] <= end.isoformat()][:30]}
        if scope is not None:
            return {"erro": "Esta consulta requer o perfil Administrador."}
        from regulatory import form_config
        module = arguments.get("modulo")
        if module not in form_config.MODULES:
            return {"erro": "Selecione um módulo cadastrado.", "modulos": form_config.MODULES}
        schema = form_config.structure(module)
        return {"modulo": module, "versao": schema.revision,
                "criterios": [{key: item.get(key) for key in ("title", "kind", "required", "options")}
                             for item in schema.items if item["active"]]}
    finally:
        ui.SCOPE.reset(previous)


def rpc(ident, *, result=None, error=None):
    field, payload = ("error", error) if error else ("result", result)
    return private_json({"jsonrpc": "2.0", "id": ident, field: payload})


async def mcp(request):
    if not enabled():
        return Response(status_code=404)
    if request.headers.get("origin") not in (None, origin(), "https://chatgpt.com"):
        return Response(status_code=403)
    if request.method != "POST":
        return Response(status_code=405, headers={"Allow": "POST"})
    try:
        message = await body(request, json_body=True)
    except ValueError:
        return rpc(None, error={"code": -32700, "message": "Parse error"})
    ident, method = message.get("id"), message.get("method")
    if message.get("jsonrpc") != "2.0" or not isinstance(method, str):
        return rpc(ident, error={"code": -32600, "message": "Invalid request"})
    if "id" not in message:
        return Response(status_code=202)
    params = message.get("params", {})
    if not isinstance(params, dict):
        return rpc(ident, error={"code": -32602, "message": "Invalid params"})
    if method == "initialize":
        protocol = params.get("protocolVersion")
        return rpc(ident, result={"protocolVersion": protocol if protocol in PROTOCOLS else PROTOCOLS[0],
                                  "capabilities": {"tools": {}}, "serverInfo": {"name": "Regulatory Affairs Manager", "version": "1.0"}})
    if method == "ping":
        return rpc(ident, result={})
    if method == "tools/list":
        return rpc(ident, result={"tools": [tool | {"securitySchemes": TOOL_SCHEMES, "_meta": {"securitySchemes": TOOL_SCHEMES},
                                                   "annotations": {"readOnlyHint": True, "openWorldHint": False}}
                                            for tool in TOOLS]})
    if method != "tools/call":
        return rpc(ident, error={"code": -32601, "message": "Method not found"})
    name, args = params.get("name"), params.get("arguments", {})
    if not isinstance(name, str) or not isinstance(args, dict) or name not in {tool["name"] for tool in TOOLS}:
        return rpc(ident, error={"code": -32602, "message": "Invalid tool or arguments"})
    valid = ((name == "listar_produtos" and set(args) <= {"busca"} and isinstance(args.get("busca", ""), str) and len(args.get("busca", "")) <= 100)
             or (name == "listar_prazos" and set(args) <= {"dias"} and type(args.get("dias", 30)) is int and 1 <= args.get("dias", 30) <= 30)
             or (name == "consultar_formulario" and set(args) == {"modulo"} and isinstance(args["modulo"], str) and len(args["modulo"]) <= 40))
    if not valid:
        return rpc(ident, error={"code": -32602, "message": "Invalid tool arguments"})
    scheme, _, key = request.headers.get("authorization", "").partition(" ")
    if scheme.casefold() != "bearer":
        return unauthorized()
    output = await run_in_threadpool(authorized_call, key, name, args)
    if output is None:
        return unauthorized()
    return rpc(ident, result={"content": [{"type": "text", "text": json.dumps(output, ensure_ascii=False)}],
                              "structuredContent": output, "isError": "erro" in output})
