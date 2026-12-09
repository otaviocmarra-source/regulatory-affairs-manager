"""First-party account linking and OAuth grants for Sign in with ChatGPT."""

import base64
from dataclasses import dataclass, field
from functools import lru_cache
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from urllib.parse import quote_plus, urlencode, urlsplit

import jwt
import requests
from cryptography.fernet import InvalidToken

from regulatory import auth, budget, db


DEFAULT_ORIGIN = "https://regulatory-affairs-manager.onrender.com"
ISSUER = "https://auth.openai.com"
CALLBACK = "/auth/openai/callback"
DISCOVERY = ISSUER + "/.well-known/openid-configuration"
RESOURCE = "https://api.openai.com/v1"
IDENTITY_SCOPE = "openid profile email"
PLAN_SCOPE = frozenset(("resource.invoke", "chatgpt.tokens.use.direct"))
PLAN_SETTINGS_URL = "https://chatgpt.com/settings/usage"
TRIAL_URL = "https://openai.com/form/sign-in-with-chatgpt-interest/"
OAUTH_APPS_URL = "https://platform.openai.com/oauth-apps"
FLOW_SECONDS = 600
TOKEN_PATTERN = r"[A-Za-z0-9_-]{43}"
FAILURE = "Não foi possível verificar a conexão com o ChatGPT. Inicie o processo novamente."


@dataclass(frozen=True)
class Client:
    origin: str
    client_id: str
    auth_method: str
    secret: str = field(repr=False)
    plan_enabled: bool = False

    @property
    def callback(self):
        return self.origin + CALLBACK


@dataclass(frozen=True)
class Identity:
    subject: str
    email: str = ""
    sid: str = ""


class SignInError(ValueError):
    pass


def origin():
    raw = os.environ.get("RAM_SIWC_ORIGIN", DEFAULT_ORIGIN if auth.production_mode() else "").strip()
    try:
        parts = urlsplit(raw)
        valid = parts.hostname and parts.port != 0 and (
            parts.scheme == "https" or not auth.production_mode() and parts.scheme == "http"
            and parts.hostname in {"localhost", "127.0.0.1", "::1"}
        ) and not (parts.username or parts.password or parts.path or parts.query or parts.fragment)
    except ValueError:
        valid = False
    return raw if valid else ""


def client():
    base = origin()
    client_id = os.environ.get("RAM_SIWC_CLIENT_ID", "").strip()
    method = os.environ.get("RAM_SIWC_CLIENT_AUTH", "none").strip()
    secret = os.environ.get("RAM_SIWC_CLIENT_SECRET", "").strip()
    if not (auth.enabled() and base and re.fullmatch(r"[A-Za-z0-9_.-]{8,160}", client_id)):
        return None
    if method not in {"none", "client_secret_basic"} or (method == "client_secret_basic" and not secret):
        return None
    return Client(base, client_id, method, secret if method == "client_secret_basic" else "",
                  budget.inference_allowed() and os.environ.get("RAM_SIWC_PLAN_ENABLED") == "1")


def browser_token(value):
    return value if isinstance(value, str) and re.fullmatch(TOKEN_PATTERN, value) else None


def session_cookie():
    return "__Host-ram_siwc" if auth.production_mode() else "ram_siwc"


def checked_endpoint(value, *, required_path=None):
    if not isinstance(value, str):
        raise SignInError(FAILURE)
    parts = urlsplit(value)
    if (parts.scheme != "https" or parts.netloc != "auth.openai.com" or parts.query or parts.fragment
            or (required_path and parts.path != required_path) or not parts.path.startswith("/")):
        raise SignInError(FAILURE)
    return value


def json_object(response):
    if response.status_code != 200:
        raise SignInError(FAILURE)
    try:
        data = response.json()
    except ValueError as exc:
        raise SignInError(FAILURE) from exc
    if not isinstance(data, dict):
        raise SignInError(FAILURE)
    return data


@lru_cache(maxsize=1)
def metadata():
    try:
        data = json_object(requests.get(DISCOVERY, allow_redirects=False, timeout=(4, 8)))
        if data.get("issuer") != ISSUER or "S256" not in data.get("code_challenge_methods_supported", []):
            raise SignInError(FAILURE)
        return {
            "authorize": checked_endpoint(data.get("authorization_endpoint"), required_path="/api/accounts/authorize"),
            "token": checked_endpoint(data.get("token_endpoint"), required_path="/api/accounts/oauth/token"),
            "jwks": checked_endpoint(data.get("jwks_uri"), required_path="/.well-known/jwks.json"),
            "revoke": checked_endpoint(data["revocation_endpoint"]) if data.get("revocation_endpoint") else None,
        }
    except (requests.RequestException, TypeError, ValueError) as exc:
        raise SignInError(FAILURE) from exc


@lru_cache(maxsize=1)
def signing_keys(uri):
    return jwt.PyJWKClient(uri, lifespan=300, timeout=8)


def verify_identity(id_token, nonce, settings):
    if not isinstance(id_token, str) or not 1 <= len(id_token) <= 16000:
        raise SignInError(FAILURE)
    try:
        header = jwt.get_unverified_header(id_token)
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str) or not header["kid"]:
            raise jwt.InvalidTokenError("Invalid signing header")
        key = signing_keys(metadata()["jwks"]).get_signing_key_from_jwt(id_token).key
        claims = jwt.decode(id_token, key, algorithms=["RS256"], issuer=ISSUER, audience=settings.client_id,
                            leeway=5, options={"require": ["iss", "aud", "sub", "exp", "iat", "nonce"]})
        subject, returned_nonce = claims["sub"], claims["nonce"]
        if (not isinstance(subject, str) or not 1 <= len(subject.strip()) <= 512
                or not isinstance(returned_nonce, str)
                or not hmac.compare_digest(returned_nonce.encode(), nonce.encode())):
            raise jwt.InvalidTokenError("Invalid subject or nonce")
        audience = claims["aud"]
        if (isinstance(audience, list) and len(audience) > 1
                or "azp" in claims) and claims.get("azp") != settings.client_id:
            raise jwt.InvalidTokenError("Invalid authorized party")
        email = claims.get("email") if claims.get("email_verified") is True else ""
        sid = claims.get("sid", "")
        return Identity(subject, email[:320] if isinstance(email, str) else "", sid[:512] if isinstance(sid, str) else "")
    except (jwt.PyJWTError, TypeError, ValueError) as exc:
        raise SignInError(FAILURE) from exc


def token_headers(settings):
    headers = {"Accept": "application/json"}
    if settings.auth_method == "client_secret_basic":
        credentials = f"{quote_plus(settings.client_id)}:{quote_plus(settings.secret)}".encode()
        headers["Authorization"] = "Basic " + base64.b64encode(credentials).decode()
    return headers


def token_request(settings, data):
    fields = {"client_id": settings.client_id, **data} if settings.auth_method == "none" else data
    try:
        return json_object(requests.post(metadata()["token"], data=fields,
                                        headers=token_headers(settings), allow_redirects=False, timeout=(4, 10)))
    except requests.RequestException as exc:
        raise SignInError(FAILURE) from exc


def bound_account(con, digest, now):
    if not digest:
        return None
    return con.execute(
        """SELECT a.* FROM browser_sessions b JOIN accounts a ON a.id=b.account_id
           WHERE b.token_hash=? AND b.issued>? AND b.last_seen>? AND a.active=1 AND b.account_version=a.session_version""",
        (digest, now - auth.SESSION_LIMIT, now - auth.IDLE_LIMIT),
    ).fetchone()


def begin(settings, browser, local_token, mode, *, now=None):
    authorization_endpoint = metadata()["authorize"]
    now = int(time.time() if now is None else now)
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    fingerprint = auth.token_digest(browser)
    local_hash = auth.session_hash(local_token)
    with db.connect() as con:
        db.lock_write(con, "siwc_transactions")
        local = bound_account(con, local_hash, now)
        if mode not in ("login", "link", "plan") or (mode != "login" and not local):
            raise SignInError("Entre no Regulatory Affairs Manager antes de vincular o ChatGPT.")
        if mode == "plan" and (not settings.plan_enabled or not find_link(con, settings, local["id"])):
            raise SignInError("Vincule sua identidade e aguarde a liberação do uso do plano.")
        con.execute("DELETE FROM siwc_transactions WHERE expires_at<=? OR browser_hash=?", (now, fingerprint))
        con.execute("DELETE FROM siwc_confirmations WHERE expires_at<=? OR browser_hash=?", (now, fingerprint))
        con.execute(
            """INSERT INTO siwc_transactions(state_hash,browser_hash,session_hash,account_id,client_id,mode,verifier,nonce,expires_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (auth.token_digest(state), fingerprint, local_hash if local else None, local["id"] if local else None,
             settings.client_id, mode, verifier, nonce, now + FLOW_SECONDS),
        )

    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    fields = {"client_id": settings.client_id, "redirect_uri": settings.callback, "response_type": "code",
              "scope": IDENTITY_SCOPE, "state": state, "code_challenge": challenge,
              "code_challenge_method": "S256", "nonce": nonce}
    if mode == "plan":
        fields["scope"] += " offline_access resource.invoke chatgpt.tokens.use.direct"
        fields["resource"] = RESOURCE
    return authorization_endpoint + "?" + urlencode(fields)


def consume(settings, browser, state, *, now=None):
    now = int(time.time() if now is None else now)
    if not browser_token(browser) or not browser_token(state):
        raise SignInError(FAILURE)
    with db.connect() as con:
        row = con.execute(
            """DELETE FROM siwc_transactions WHERE state_hash=? AND browser_hash=? AND client_id=? AND expires_at>?
               RETURNING *""",
            (auth.token_digest(state), auth.token_digest(browser), settings.client_id, now),
        ).fetchone()
    if not row:
        raise SignInError(FAILURE)
    return row


def exchange(settings, transaction, code):
    fields = {"grant_type": "authorization_code", "code": code, "redirect_uri": settings.callback,
              "code_verifier": transaction["verifier"]}
    if transaction["mode"] == "plan":
        fields["resource"] = RESOURCE
    return token_request(settings, fields)


def find_link(con, settings, account_id):
    return con.execute("SELECT * FROM siwc_links WHERE issuer=? AND client_id=? AND account_id=?",
                       (ISSUER, settings.client_id, account_id)).fetchone()


def link_info(user, settings):
    with db.connect() as con:
        row = find_link(con, settings, user.id)
        if not row:
            return None
        grant = con.execute("SELECT account_version FROM siwc_plan_grants WHERE link_id=?", (row["id"],)).fetchone()
    return {"email": row["verified_email"], "plan": bool(settings.plan_enabled and grant and
                                                       grant["account_version"] == user.session_version)}


def confirm_session(con, transaction, local_token, now):
    local_hash = auth.session_hash(local_token)
    if not local_hash or local_hash != transaction["session_hash"]:
        raise SignInError("Entre novamente na mesma conta do Regulatory Affairs Manager.")
    person = bound_account(con, local_hash, now)
    if not person or person["id"] != transaction["account_id"]:
        raise SignInError("A sessão do Regulatory Affairs Manager expirou ou mudou.")
    return person


def pending_link(settings, browser, local_token, transaction, identity, *, now=None):
    now = int(time.time() if now is None else now)
    confirmation = secrets.token_urlsafe(32)
    with db.connect() as con:
        db.lock_write(con, "siwc_links")
        person = confirm_session(con, transaction, local_token, now)
        con.execute(
            """INSERT INTO siwc_confirmations(confirmation_hash,browser_hash,session_hash,account_id,client_id,subject,
                                               verified_email,provider_sid,expires_at) VALUES (?,?,?,?,?,?,?,?,?)""",
            (auth.token_digest(confirmation), auth.token_digest(browser), transaction["session_hash"], person["id"],
             settings.client_id, identity.subject, identity.email, identity.sid, now + FLOW_SECONDS),
        )
    return confirmation, person["display_name"]


def issue_linked_session(con, account, link_id, sid, now):
    token = auth.issue_session(con, auth.to_user(account), now)
    con.execute("INSERT INTO siwc_sessions(token_hash,link_id,provider_sid) VALUES (?,?,?)",
                (auth.token_digest(token), link_id, sid))
    return token


def confirm_link(settings, browser, local_token, confirmation, *, now=None):
    now = int(time.time() if now is None else now)
    if not browser_token(browser) or not browser_token(confirmation):
        raise SignInError(FAILURE)
    with db.connect() as con:
        db.lock_write(con, "siwc_links")
        pending = con.execute(
            """DELETE FROM siwc_confirmations WHERE confirmation_hash=? AND browser_hash=? AND client_id=? AND expires_at>?
               RETURNING *""",
            (auth.token_digest(confirmation), auth.token_digest(browser), settings.client_id, now),
        ).fetchone()
        if not pending:
            raise SignInError(FAILURE)
        person = confirm_session(con, pending, local_token, now)
        existing = find_link(con, settings, person["id"])
        if existing and existing["subject"] != pending["subject"]:
            raise SignInError("Desvincule a conta ChatGPT atual antes de vincular outra.")
        other = con.execute("SELECT account_id FROM siwc_links WHERE issuer=? AND client_id=? AND subject=?",
                            (ISSUER, settings.client_id, pending["subject"])).fetchone()
        if other and other["account_id"] != person["id"]:
            raise SignInError("Esta identidade ChatGPT já está vinculada.")
        if existing:
            con.execute("UPDATE siwc_links SET verified_email=? WHERE id=?", (pending["verified_email"], existing["id"]))
            link_id = existing["id"]
        else:
            link_id = con.execute(
                """INSERT INTO siwc_links(issuer,client_id,subject,account_id,verified_email,linked_at)
                   VALUES (?,?,?,?,?,?) RETURNING id""",
                (ISSUER, settings.client_id, pending["subject"], person["id"], pending["verified_email"], db.timestamp()),
            ).fetchone()[0]
            auth.audit(con, person["id"], person["id"], "Identidade ChatGPT vinculada")
        token = issue_linked_session(con, person, link_id, pending["provider_sid"], now)
        con.execute("DELETE FROM browser_sessions WHERE token_hash=?", (pending["session_hash"],))
        return token


def login_linked(settings, transaction, identity, local_token=None, *, now=None):
    now = int(time.time() if now is None else now)
    with db.connect() as con:
        db.lock_write(con, "siwc_links")
        account = con.execute(
            """SELECT a.*,l.id AS link_id FROM accounts a JOIN siwc_links l ON a.id=l.account_id
               WHERE l.issuer=? AND l.client_id=? AND l.subject=? AND a.active=1""",
            (ISSUER, settings.client_id, identity.subject),
        ).fetchone()
        if not account:
            return None
        current = bound_account(con, auth.session_hash(local_token), now)
        if (transaction["account_id"] is not None or current) and (not current or current["id"] != account["id"]):
            raise SignInError(FAILURE)
        token = issue_linked_session(con, account, account["link_id"], identity.sid, now)
        if current:
            con.execute("DELETE FROM browser_sessions WHERE token_hash=?", (auth.session_hash(local_token),))
        auth.audit(con, account["id"], account["id"], "Acesso com ChatGPT")
        return token


def verified_tokens(tokens, *, old=None):
    access, refresh = tokens.get("access_token"), tokens.get("refresh_token")
    expires = tokens.get("expires_in")
    scope = tokens.get("scope", old["scope"] if old else "")
    if (not isinstance(scope, str) or not PLAN_SCOPE.issubset(scope.split())
            or not isinstance(access, str) or not 1 <= len(access) <= 16000
            or not isinstance(tokens.get("token_type"), str) or tokens["token_type"].lower() != "bearer"
            or type(expires) is not int or expires <= 0):
        raise SignInError("A OpenAI não concedeu o uso da assinatura nesta autorização.")
    if refresh is not None and (not isinstance(refresh, str) or not 1 <= len(refresh) <= 16000):
        raise SignInError(FAILURE)
    return {"access": access, "refresh": refresh or (old.get("refresh", "") if old else ""), "scope": scope}, expires


def encrypt_tokens(tokens):
    from regulatory.ai import vault
    return vault().encrypt(json.dumps(tokens, separators=(",", ":")).encode()).decode()


def decrypt_tokens(encrypted):
    from regulatory.ai import vault
    try:
        return json.loads(vault().decrypt(encrypted.encode()))
    except (InvalidToken, ValueError) as exc:
        raise SignInError("Autorize novamente o uso da assinatura.") from exc


def consent_plan(settings, local_token, transaction, identity, tokens, *, now=None):
    now = int(time.time() if now is None else now)
    if not settings.plan_enabled:
        raise SignInError("O uso de planos ainda não foi habilitado neste aplicativo.")
    credentials, expires = verified_tokens(tokens)
    with db.connect() as con:
        db.lock_write(con, "siwc_links")
        local = confirm_session(con, transaction, local_token, now)
        current = find_link(con, settings, local["id"])
        if not current or current["subject"] != identity.subject:
            raise SignInError("Autorize o plano com a mesma conta ChatGPT vinculada.")
        con.execute(
            """INSERT INTO siwc_plan_grants(link_id,account_version,encrypted_tokens,access_expires_at,created_at)
               VALUES (?,?,?,?,?) ON CONFLICT(link_id) DO UPDATE SET account_version=excluded.account_version,
               encrypted_tokens=excluded.encrypted_tokens,access_expires_at=excluded.access_expires_at,created_at=excluded.created_at""",
            (current["id"], local["session_version"], encrypt_tokens(credentials), now + expires, db.timestamp()),
        )
        auth.audit(con, local["id"], local["id"], "Uso do plano ChatGPT autorizado")


def access_token(user, settings, *, now=None):
    if not settings or not settings.plan_enabled:
        raise SignInError("O uso da assinatura ainda não está habilitado.")
    now = int(time.time() if now is None else now)
    with db.connect() as con:
        db.lock_write(con, "siwc_links")
        row = con.execute(
            """SELECT g.* FROM siwc_plan_grants g JOIN siwc_links l ON l.id=g.link_id JOIN accounts a ON a.id=l.account_id
               WHERE l.issuer=? AND l.client_id=? AND a.id=? AND a.active=1
               AND a.session_version=? AND g.account_version=a.session_version""",
            (ISSUER, settings.client_id, user.id, user.session_version),
        ).fetchone()
        if not row:
            raise SignInError("Autorize sua assinatura na página Conectar ChatGPT / IA.")
        credentials = decrypt_tokens(row["encrypted_tokens"])
        if row["access_expires_at"] > now + 30:
            return credentials["access"]
        if not credentials.get("refresh"):
            raise SignInError("A autorização do plano expirou. Autorize novamente.")
        refreshed = token_request(settings, {"grant_type": "refresh_token", "refresh_token": credentials["refresh"],
                                             "resource": RESOURCE})
        updated, expires = verified_tokens(refreshed, old=credentials)
        con.execute("UPDATE siwc_plan_grants SET encrypted_tokens=?,access_expires_at=? WHERE link_id=?",
                    (encrypt_tokens(updated), now + expires, row["link_id"]))
        return updated["access"]


def disconnect(settings, local_token, *, unlink, now=None):
    """Remove the grant locally and return its renewable token for remote revocation."""
    now = int(time.time() if now is None else now)
    with db.connect() as con:
        db.lock_write(con, "siwc_links")
        person = bound_account(con, auth.session_hash(local_token), now)
        if not person:
            raise SignInError("Entre novamente no Regulatory Affairs Manager.")
        row = find_link(con, settings, person["id"])
        if not row:
            raise SignInError("Nenhuma identidade ChatGPT está vinculada.")
        grant = con.execute("SELECT encrypted_tokens FROM siwc_plan_grants WHERE link_id=?", (row["id"],)).fetchone()
        renewable = ""
        if grant:
            try:
                renewable = decrypt_tokens(grant["encrypted_tokens"]).get("refresh", "")
            except ValueError:
                renewable = None
            con.execute("DELETE FROM siwc_plan_grants WHERE link_id=?", (row["id"],))
        if unlink:
            con.execute("DELETE FROM browser_sessions WHERE token_hash IN (SELECT token_hash FROM siwc_sessions WHERE link_id=?)",
                        (row["id"],))
            con.execute("DELETE FROM siwc_links WHERE id=?", (row["id"],))
        auth.audit(con, person["id"], person["id"], "Identidade ChatGPT desvinculada" if unlink else "Uso local do plano ChatGPT revogado")
        return renewable


def revoke_remotely(settings, renewable):
    if renewable == "":
        return True
    try:
        endpoint = metadata()["revoke"]
        if endpoint and renewable:
            fields = {"token": renewable, "token_type_hint": "refresh_token"}
            if settings.auth_method == "none":
                fields["client_id"] = settings.client_id
            result = requests.post(endpoint, data=fields, headers=token_headers(settings),
                                   allow_redirects=False, timeout=(4, 8))
            return result.status_code == 200
    except (requests.RequestException, SignInError):
        pass
    return False
