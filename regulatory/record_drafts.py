"""Private registration drafts, isolated from operational records."""
import json

from regulatory import db, form_config


def check(con, actor):
    if actor is None or not actor.can_edit or not con.execute(
        "SELECT 1 FROM accounts WHERE id=? AND active=1 AND session_version=?", (actor.id, actor.session_version)
    ).fetchone():
        raise ValueError("Entre com uma conta autorizada a editar cadastros.")


def load(actor, subject):
    if actor is None or not actor.can_edit:
        return {}
    with db.connect() as con:
        check(con, actor)
        row = con.execute("SELECT payload FROM record_drafts WHERE account_id=? AND subject=?", (actor.id, subject)).fetchone()
    return json.loads(row["payload"]) if row else {}


def save(actor, subject, payload):
    with db.connect() as con:
        check(con, actor)
        con.execute("""INSERT INTO record_drafts(account_id,subject,payload,updated_at) VALUES (?,?,?,?)
                       ON CONFLICT(account_id,subject) DO UPDATE SET payload=excluded.payload,updated_at=excluded.updated_at""",
                    (actor.id, subject, json.dumps(payload, ensure_ascii=False), db.timestamp()))


def clear(actor, subject):
    if actor:
        with db.connect() as con:
            check(con, actor)
            con.execute("DELETE FROM record_drafts WHERE account_id=? AND subject=?", (actor.id, subject))


def fields(submission):
    return {key: value for key, value in submission.fields.items() if not isinstance(value, form_config.Upload)} if submission else {}
