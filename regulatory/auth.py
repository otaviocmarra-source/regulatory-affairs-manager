import hashlib
import hmac
import os
import re
import secrets
import time
from dataclasses import dataclass

from regulatory import db

ROLES = ("Administrador", "Editor", "Revisor", "Consulta")
EDIT = frozenset(("Administrador", "Editor"))
REVIEW = frozenset(("Administrador", "Revisor"))
IDLE_LIMIT = 30 * 60
SESSION_LIMIT = 8 * 60 * 60
MAX_FAILURES = 6
LOCK_WINDOW = 10 * 60
DUMMY_HASH = "0" * 32 + ":" + "0" * 64


@dataclass(frozen=True)
class User:
    id: int
    username: str
    name: str
    role: str
    session_version: int

    @property
    def can_edit(self):
        return self.role in EDIT

    @property
    def can_review(self):
        return self.role in REVIEW

    @property
    def can_admin(self):
        return self.role == "Administrador"


def to_user(record):
    return User(record["id"], record["username"], record["display_name"], record["role"], record["session_version"])


def production_mode():
    return os.environ.get("RAM_DEPLOYMENT", "").strip() == "online"


def enabled():
    return production_mode() or bool(db.database_url()) or os.environ.get("RAM_REQUIRE_AUTH") == "1"


def cloud_configured():
    if not production_mode():
        return True
    try:
        settings = psycopg_conninfo(db.database_url())
    except ValueError:
        return False
    return bool(settings.get("host")) and settings.get("sslmode") in ("require", "verify-ca", "verify-full")


def psycopg_conninfo(url):
    from psycopg import ProgrammingError
    from psycopg.conninfo import conninfo_to_dict

    try:
        return conninfo_to_dict(url)
    except ProgrammingError as exc:
        raise ValueError("Configuração de banco inválida.") from exc


def derive(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32).hex()


def hash_password(password):
    if len(password) < 14 or len(password) > 128:
        raise ValueError("A senha deve conter entre 14 e 128 caracteres.")
    salt = secrets.token_hex(16)
    return f"{salt}:{derive(password, salt)}"


def verify_password(password, encoded):
    if not password or len(password) > 128:
        return False
    salt, digest = encoded.split(":", 1)
    return hmac.compare_digest(derive(password, salt), digest)


def normalize_username(username):
    value = username.strip().casefold()
    if not re.fullmatch(r"[a-z0-9][a-z0-9._+@-]{2,99}", value):
        raise ValueError("Use de 3 a 100 caracteres no usuário. Letras sem acento, números, ponto, hífen, sublinhado ou e-mail.")
    return value


def audit(con, account_id, actor_id, action):
    con.execute(
        "INSERT INTO account_audit(account_id, actor_id, action, created_at) VALUES (?, ?, ?, ?)",
        (account_id, actor_id, action, db.timestamp()),
    )


def create_account(con, actor_id, username, display_name, password, role):
    if not display_name.strip() or len(display_name) > 140 or role not in ROLES:
        raise ValueError("Informe um nome e um perfil válidos.")
    result = con.execute(
        """INSERT INTO accounts(username, display_name, password_hash, role, created_at)
           VALUES (?, ?, ?, ?, ?) RETURNING id""",
        (normalize_username(username), display_name.strip(), hash_password(password), role, db.timestamp()),
    ).fetchone()
    audit(con, result[0], actor_id, "Conta criada")
    return result[0]


def needs_setup():
    return not db.rows("SELECT id FROM accounts LIMIT 1")


def bootstrap(token, username, display_name, password):
    code = os.environ.get("RAM_SETUP_TOKEN", "")
    if len(code) < 24 or len(token) > 256 or not hmac.compare_digest(token.encode(), code.encode()):
        raise ValueError("Código de configuração inválido ou indisponível.")
    with db.connect() as con:
        db.lock_write(con, "accounts")
        if con.execute("SELECT id FROM accounts LIMIT 1").fetchone():
            raise ValueError("A conta inicial já foi configurada.")
        create_account(con, None, username, display_name, password, "Administrador")


def authenticate(username, password):
    try:
        normalized = normalize_username(username)
    except ValueError:
        normalized = ""
    now = int(time.time())
    with db.connect() as con:
        db.lock_write(con, "login")
        account = con.execute("SELECT * FROM accounts WHERE username = ?", (normalized,)).fetchone()
        bucket = account["username"] if account else "#unknown"
        limit = con.execute("SELECT * FROM login_limits WHERE name = ?", (bucket,)).fetchone()
        reset = not limit or limit["valid_until"] <= now
        if not reset and limit["failures"] >= MAX_FAILURES:
            return None
        digest = account["password_hash"] if account else DUMMY_HASH
        password_ok = verify_password(password, digest)
        if account and account["active"] and password_ok:
            con.execute("DELETE FROM login_limits WHERE name = ?", (bucket,))
            return to_user(account)
        failures, until = (1, now + LOCK_WINDOW) if reset else (limit["failures"] + 1, limit["valid_until"])
        con.execute(
            """INSERT INTO login_limits(name, failures, valid_until) VALUES (?, ?, ?)
               ON CONFLICT(name) DO UPDATE SET failures = excluded.failures, valid_until = excluded.valid_until""",
            (bucket, failures, until),
        )
    return None


def session_cookie_name():
    return "__Host-ram_session" if production_mode() else "ram_session"


def session_hash(token):
    if isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return token_digest(token)
    return None


def resolve_session(token, *, now=None):
    digest = session_hash(token)
    if not digest:
        return None
    current = int(time.time() if now is None else now)
    with db.connect() as con:
        account = con.execute(
            """SELECT a.* FROM accounts a JOIN browser_sessions s ON a.id = s.account_id
               WHERE s.token_hash = ? AND s.issued > ? AND s.last_seen > ?
               AND a.active = 1 AND a.session_version = s.account_version""",
            (digest, current - SESSION_LIMIT, current - IDLE_LIMIT),
        ).fetchone()
        if not account:
            return None
        con.execute(
            "UPDATE browser_sessions SET last_seen = ? WHERE token_hash = ? AND last_seen < ?",
            (current, digest, current),
        )
        return to_user(account)


def begin_session(user, *, now=None):
    current = int(time.time() if now is None else now)
    with db.connect() as con:
        return issue_session(con, user, current)


def issue_session(con, user, current):
    token = secrets.token_urlsafe(32)
    con.execute(
        "DELETE FROM browser_sessions WHERE issued <= ? OR last_seen <= ?",
        (current - SESSION_LIMIT, current - IDLE_LIMIT),
    )
    con.execute(
        """INSERT INTO browser_sessions(token_hash, account_id, account_version, issued, last_seen)
           VALUES (?, ?, ?, ?, ?)""",
        (token_digest(token), user.id, user.session_version, current, current),
    )
    return token


def end_session(token):
    digest = session_hash(token)
    if digest:
        with db.connect() as con:
            con.execute("DELETE FROM browser_sessions WHERE token_hash = ?", (digest,))


def validate_admin(con, actor):
    check = con.execute("SELECT role, active, session_version FROM accounts WHERE id = ?", (actor.id,)).fetchone()
    if not check or not check["active"] or check["role"] != "Administrador" or check["session_version"] != actor.session_version:
        raise ValueError("Permissão de administração necessária.")


def add_account(actor, username, display_name, password, role):
    with db.connect() as con:
        db.lock_write(con, "accounts")
        validate_admin(con, actor)
        return create_account(con, actor.id, username, display_name, password, role)


def update_account(actor, target, role, active, products=None):
    if role not in ROLES or (actor.id == target and (role != "Administrador" or not active)):
        raise ValueError("Use outra conta de administração para alterar seu próprio acesso.")
    with db.connect() as con:
        db.lock_write(con, "accounts")
        validate_admin(con, actor)
        changed = con.execute(
            """UPDATE accounts SET role = ?, active = ?, session_version = session_version + 1
               WHERE id = ? AND (role != ? OR active != ?)""", (role, int(active), target, role, int(active)),
        ).rowcount
        if products is not None:
            previous = {row["product_id"] for row in con.execute(
                "SELECT product_id FROM product_grants WHERE account_id = ?", (target,)
            )}
            assigned = set(products)
            if previous != assigned:
                con.execute("DELETE FROM product_grants WHERE account_id = ?", (target,))
                con.executemany("INSERT INTO product_grants(account_id, product_id) VALUES (?, ?)",
                                ((target, ident) for ident in sorted(assigned)))
                if not changed:
                    con.execute("UPDATE accounts SET session_version = session_version + 1 WHERE id = ?", (target,))
                changed = True
        if changed:
            audit(con, target, actor.id, "Permissões atualizadas")


def change_password(user, previous, new_password):
    if previous == new_password:
        raise ValueError("Escolha uma senha diferente.")
    with db.connect() as con:
        db.lock_write(con, "accounts")
        record = con.execute(
            "SELECT * FROM accounts WHERE id = ? AND active = 1 AND session_version = ?", (user.id, user.session_version)
        ).fetchone()
        if not record or not verify_password(previous, record["password_hash"]):
            raise ValueError("Não foi possível validar sua senha atual.")
        con.execute(
            "UPDATE accounts SET password_hash = ?, session_version = session_version + 1 WHERE id = ?",
            (hash_password(new_password), user.id),
        )
        audit(con, user.id, user.id, "Senha alterada")


def reset_password(actor, target, password):
    if actor.id == target:
        raise ValueError("Use a opção de alteração da própria senha.")
    with db.connect() as con:
        db.lock_write(con, "accounts")
        validate_admin(con, actor)
        record = con.execute("SELECT username FROM accounts WHERE id = ?", (target,)).fetchone()
        if not record:
            raise ValueError("Conta não encontrada.")
        con.execute(
            "UPDATE accounts SET password_hash = ?, session_version = session_version + 1 WHERE id = ?",
            (hash_password(password), target),
        )
        con.execute("DELETE FROM login_limits WHERE name = ?", (record["username"],))
        audit(con, target, actor.id, "Senha redefinida por administrador")


def product_grants(account_id):
    return [row["product_id"] for row in db.rows(
        "SELECT product_id FROM product_grants WHERE account_id = ? ORDER BY product_id", (account_id,)
    )]


INVITATION_WINDOW = 48 * 60 * 60


def token_digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_invitation(actor, username, role, product_ids):
    import json

    username = normalize_username(username)
    if role not in ROLES:
        raise ValueError("Selecione um perfil de acesso.")
    token = secrets.token_urlsafe(32)
    with db.connect() as con:
        db.lock_write(con, "accounts")
        validate_admin(con, actor)
        if con.execute("SELECT id FROM accounts WHERE username = ?", (username,)).fetchone():
            raise ValueError("Já existe uma conta com esse usuário.")
        con.execute(
            """UPDATE invitations SET revoked_at = ? WHERE username = ? AND accepted_at = '' AND revoked_at = ''""",
            (db.timestamp(), username),
        )
        con.execute(
            """INSERT INTO invitations(username, role, product_ids, code_hash, created_by, created_at, expires_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (username, role, json.dumps(sorted(set(product_ids))), token_digest(token), actor.id, db.timestamp(),
             int(time.time()) + INVITATION_WINDOW),
        )
        audit(con, actor.id, actor.id, "Convite de acesso criado")
    return token


def revoke_invitation(actor, invitation_id):
    with db.connect() as con:
        db.lock_write(con, "accounts")
        validate_admin(con, actor)
        result = con.execute(
            "UPDATE invitations SET revoked_at = ? WHERE id = ? AND accepted_at = '' AND revoked_at = ''",
            (db.timestamp(), invitation_id),
        )
        if result.rowcount:
            audit(con, actor.id, actor.id, "Convite de acesso revogado")


def accept_invitation(token, username, display_name, password):
    import json

    if not 30 <= len(token) <= 150:
        raise ValueError("Convite inválido, expirado ou já utilizado.")
    username = normalize_username(username)
    with db.connect() as con:
        db.lock_write(con, "accounts")
        row = con.execute(
            """SELECT * FROM invitations WHERE code_hash = ? AND username = ?
               AND expires_at > ? AND accepted_at = '' AND revoked_at = ''""",
            (token_digest(token), username, int(time.time())),
        ).fetchone()
        if not row:
            raise ValueError("Convite inválido, expirado ou já utilizado.")
        if con.execute("SELECT id FROM accounts WHERE username = ?", (username,)).fetchone():
            raise ValueError("Este usuário já tem uma conta cadastrada.")
        account = create_account(con, row["created_by"], username, display_name, password, row["role"])
        for product in json.loads(row["product_ids"]):
            con.execute(
                """INSERT INTO product_grants(account_id, product_id)
                   SELECT ?, id FROM products WHERE id = ? ON CONFLICT DO NOTHING""", (account, product),
            )
        con.execute("UPDATE invitations SET accepted_at = ? WHERE id = ?", (db.timestamp(), row["id"]))
        audit(con, account, row["created_by"], "Convite de acesso aceito")


def recover_administrator(token, username, password):
    recovery = os.environ.get("RAM_ADMIN_RECOVERY_TOKEN", "")
    if len(recovery) < 32 or not 30 <= len(token) <= 180 or not hmac.compare_digest(token.encode(), recovery.encode()):
        raise ValueError("Código de recuperação inválido ou indisponível.")
    username = normalize_username(username)
    digest = token_digest(recovery)
    with db.connect() as con:
        db.lock_write(con, "accounts")
        previous = con.execute("SELECT value FROM settings WHERE key = 'recovery_used'").fetchone()
        if previous and hmac.compare_digest(previous["value"], digest):
            raise ValueError("Este código já foi utilizado. Gere outro nas variáveis do serviço.")
        row = con.execute(
            "SELECT id FROM accounts WHERE username = ? AND role = 'Administrador' AND active = 1", (username,)
        ).fetchone()
        if not row:
            raise ValueError("A conta de administração não está disponível para recuperação.")
        con.execute(
            """UPDATE accounts SET password_hash = ?, session_version = session_version + 1 WHERE id = ?""",
            (hash_password(password), row["id"]),
        )
        con.execute(
            """INSERT INTO settings(key, value) VALUES ('recovery_used', ?)
               ON CONFLICT(key) DO UPDATE SET value = excluded.value""", (digest,),
        )
        con.execute("DELETE FROM login_limits WHERE name = ?", (username,))
        audit(con, row["id"], row["id"], "Senha recuperada por código do servidor")
