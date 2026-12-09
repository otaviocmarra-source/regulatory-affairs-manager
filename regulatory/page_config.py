"""Shared page presentation and private administrative drafts."""
from copy import deepcopy
from dataclasses import dataclass
import json
import re

from regulatory import auth, db, form_config

FORM_ROUTES = {
    "produtos": ("products", "manufacturers"), "processos": ("processes",),
    "projetos": ("projects", "activities"), "prazos": ("requirements", "calendar_events"),
    "rotulagem": ("labels",), "cbpf": ("certificates",),
}
COLORS = {"azul": "Azul-marinho", "petroleo": "Azul-petróleo", "grafite": "Grafite"}
DENSITIES = {"regular": "Padrão", "compacta": "Compacta", "ampla": "Ampla"}
ALIGNMENTS = {"left": "Esquerda", "center": "Centralizado"}
WIDTHS = {"normal": "Largura normal", "narrow": "Largura reduzida"}
DEFAULT = {"title": "", "subtitle": "", "menu": "", "color": "azul", "density": "regular",
           "alignment": "left", "width": "normal"}


def page_values(content=None):
    return DEFAULT | {"sections": {}} | (content or {})


@dataclass(frozen=True)
class Version:
    revision: int
    values: dict


def current(con, route, revision=None):
    query, args = "SELECT revision, content FROM page_versions WHERE route=?", (route,)
    if revision is not None:
        query, args = query + " AND revision=?", (*args, revision)
    row = con.execute(query + " ORDER BY revision DESC LIMIT 1", args).fetchone()
    return Version(row["revision"], page_values(json.loads(row["content"]))) if row else Version(0, page_values())


def published():
    return {row["route"]: page_values(json.loads(row["content"])) for row in db.rows("""SELECT p.route, p.content FROM page_versions p
             WHERE p.revision=(SELECT MAX(v.revision) FROM page_versions v WHERE v.route=p.route)""")}


def history(route):
    return db.rows("SELECT revision, changed_at, actor_name, restored_from FROM page_versions WHERE route=? ORDER BY revision DESC", (route,))


def validate(values):
    result = {key: str(values.get(key, default)).strip() for key, default in DEFAULT.items()}
    if any(len(result[key]) > bound for key, bound in (("title", 100), ("menu", 64), ("subtitle", 350))):
        raise ValueError("Reduza o título, o nome no menu ou o subtítulo para os tamanhos indicados.")
    for key, options in (("color", COLORS), ("density", DENSITIES), ("alignment", ALIGNMENTS), ("width", WIDTHS)):
        if result[key] not in options:
            raise ValueError("Selecione opções válidas de formatação.")
    sections = values.get("sections", {})
    if not isinstance(sections, dict) or len(sections) > 40 or any(
        not re.fullmatch(r"[a-z][a-z0-9_]{0,52}", key) or not isinstance(text, str) or len(text) > 350
        for key, text in sections.items()
    ):
        raise ValueError("Confira os textos de seção. Use até 350 caracteres por texto.")
    return result | {"sections": {key: text.strip() for key, text in sections.items() if text.strip()}}


def publish(route, initial, values, actor, restore=None):
    with db.connect() as con:
        db.lock_write(con, f"page_version:{route}")
        auth.validate_admin(con, actor)
        previous = current(con, route)
        if previous.revision != initial:
            raise ValueError("A página mudou desde a abertura do editor. Reabra a versão publicada.")
        if restore is not None:
            chosen = current(con, route, restore)
            if chosen.revision != restore:
                raise ValueError("Versão indisponível.")
            values = chosen.values
        result = validate(values)
        if "visual" in previous.values:
            result["visual"] = previous.values["visual"]
        if result == previous.values:
            raise ValueError("A apresentação permanece igual à versão publicada.")
        revision = previous.revision + 1
        con.execute("""INSERT INTO page_versions(route, revision, content, actor_id, actor_name, changed_at, restored_from)
                       VALUES (?,?,?,?,?,?,?)""",
                    (route, revision, json.dumps(result, ensure_ascii=False), actor.id, actor.name, db.timestamp(), restore))
        con.execute("DELETE FROM editor_drafts WHERE account_id=? AND subject=?", (actor.id, f"page:{route}"))
        return revision


def private_draft(actor, subject):
    if actor is None:
        return None
    with db.connect() as con:
        auth.validate_admin(con, actor)
        row = con.execute("SELECT payload FROM editor_drafts WHERE account_id=? AND subject=?", (actor.id, subject)).fetchone()
    return json.loads(row["payload"]) if row else None


def save_draft(actor, subject, payload):
    if actor is None:
        raise ValueError("Entre com uma conta administrativa para gravar um rascunho.")
    with db.connect() as con:
        auth.validate_admin(con, actor)
        con.execute("""INSERT INTO editor_drafts(account_id,subject,payload,updated_at) VALUES (?,?,?,?)
                       ON CONFLICT(account_id,subject) DO UPDATE SET payload=excluded.payload,updated_at=excluded.updated_at""",
                    (actor.id, subject, json.dumps(payload, ensure_ascii=False), db.timestamp()))


def save_form(module, actor, draft=None, restore=None):
    with db.connect() as con:
        if not isinstance(con, db.PostgresConnection):
            db.lock_write(con, f"form_schema:{module}")
        revision = form_config.publish(module, deepcopy(draft["items"]), draft["titles"].copy(), draft["revision"],
                                       actor, restore=restore, connection=con, rules=draft.get("rules"), order=draft.get("order"))
        con.execute("DELETE FROM editor_drafts WHERE account_id=? AND subject=?", (actor.id, f"form:{module}"))
    return revision
