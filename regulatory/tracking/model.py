"""Central registry, stable fields and audit history."""
from datetime import date, timedelta
import json
import re
import unicodedata
from urllib.parse import urlsplit

from regulatory import auth, db

NATIONAL, INTERNATIONAL, MATERIALS, REQUIREMENTS, EVENTS = "national", "international", "materials", "requirements", "events"
KINDS = {NATIONAL: "Acompanhamento Nacional", INTERNATIONAL: "Acompanhamento Internacional",
         MATERIALS: "Artes e Materiais de Marketing", REQUIREMENTS: "Exigências", EVENTS: "Eventos do calendário"}
CATEGORY_GROUP = {
    "record": "Registros", "post": "Pós-registros", "cbpf_initial": "Certificação inicial de CBPF",
    "cbpf_renewal": "Renovação de CBPF", "inspection": "Acompanhamento de inspeção",
    "int_record": "Registros iniciais", "int_notification": "Notificações", "int_post": "Pós-registros internacionais",
    "int_renewal": "Renovações internacionais", "art": "Artes", "marketing": "Materiais de marketing",
    "ifu": "Instruções de uso", "other": "Outras atividades",
}
GROUPS = {
    NATIONAL: ("record", "post", "cbpf_initial", "cbpf_renewal", "inspection", "other"),
    INTERNATIONAL: ("int_record", "int_notification", "int_post", "int_renewal", "other"),
    MATERIALS: ("art", "marketing", "ifu", "other"),
    REQUIREMENTS: ("record", "post", "cbpf_initial", "cbpf_renewal", "inspection", "other"),
    EVENTS: ("record", "post", "cbpf_initial", "cbpf_renewal", "inspection", "int_renewal", "other"),
}
REQUIREMENT_PHASES = {
    "received": "Recebida", "working": "Em cumprimento", "filed": "Cumprimento protocolado",
    "waiting": "Aguardando manifestação da ANVISA", "granted": "Deferida", "denied": "Indeferida",
}
CLOSED = {"filed", "waiting", "granted", "denied"}
MOVEMENTS = ("Aditamento", "Publicação", "Observação", "Consulta oficial")
FIELDS = {
    "category": ("Categoria", "category"), "group": ("Grupo do indicador", "group"),
    "product": ("Produto", "text"), "manufacturer": ("Fabricante", "text"), "subject": ("Código do assunto / Tipo", "text"),
    "country": ("País", "text"), "protocol": ("Data de protocolo", "period"), "process": ("Número do processo", "text"),
    "dispatch": ("Número do expediente", "text"), "registration": ("Número do registro", "text"),
    "status": ("Status", "status"), "queue": ("Posição na fila", "text"), "updated": ("Data da atualização", "date"),
    "receipt": ("Recebimento da exigência", "date"), "regulatory_due": ("Prazo regulatório", "date"),
    "internal_due": ("Prazo interno", "date"), "fulfillment": ("Cumprimento protocolado em", "date"),
    "requirement_phase": ("Fase da exigência", "phase"), "owner": ("Responsável", "text"), "notes": ("Observações", "long"),
    "expiry": ("Validade", "date"), "event_date": ("Data do compromisso", "date"), "date": ("Data da entrega", "period"),
    "material_type": ("Tipo de material", "material"), "quantity": ("Quantidade", "number"),
    "source_date": ("Data informada na origem", "period"),
    "official_url": ("Fonte oficial", "url"), "checked_on": ("Data da consulta oficial", "date"),
}
DEMAND = ("receipt", "regulatory_due", "internal_due", "fulfillment", "requirement_phase")
COLUMNS = {
    NATIONAL: ("category", "product", "subject", "manufacturer", "protocol", "process", "dispatch", "status", "queue",
               "updated", "notes", *DEMAND, "owner", "expiry", "event_date", "source_date", "official_url", "checked_on", "group"),
    INTERNATIONAL: ("category", "product", "subject", "country", "manufacturer", "protocol", "status", "process",
                    "registration", "expiry", "owner", "notes", "group"),
    MATERIALS: ("product", "manufacturer", "material_type", "date", "quantity", "status", "owner", "notes", "category", "group"),
    REQUIREMENTS: ("category", "product", "subject", "manufacturer", "process", "dispatch", "status", "queue", "updated",
                   *DEMAND, "source_date", "owner", "notes", "official_url", "checked_on", "group"),
    EVENTS: ("category", "product", "subject", "manufacturer", "event_date", "internal_due", "regulatory_due", "owner", "status", "notes", "group"),
}
DEFAULT_CATEGORIES = {
    NATIONAL: {"Pós-registros protocolados": "post", "Registros protocolados": "record", "Certificação de CBPF": "cbpf_initial",
               "Renovação do Certificado de CBPF": "cbpf_renewal", "Acompanhamento de inspeção": "inspection"},
    INTERNATIONAL: {"Registros iniciais": "int_record", "Notificações": "int_notification", "Pós-registros": "int_post",
                    "Renovações": "int_renewal", "Outras atividades internacionais": "other"},
    MATERIALS: {"Artes homologadas": "art", "Instruções de uso": "ifu", "Materiais de marketing": "marketing", "Demais artes": "art"},
    REQUIREMENTS: {"Pós-registros em exigência": "post", "Registros em exigência": "record"},
    EVENTS: {"Protocolo planejado": "record", "Renovação": "cbpf_renewal", "Inspeção": "inspection", "Outro compromisso": "other"},
}
DEFAULT_STATUSES = {
    "Protocolado": "blue", "Em exigência": "amber", "Cumprimento de exigência em andamento": "amber",
    "Aguardando manifestação da ANVISA": "blue", "Deferido": "green", "Regularizado": "green", "Indeferido": "red",
    "Homologada": "green", "Concluído": "green", "Em andamento": "blue", "Planejado": "gray",
}
MATERIAL_TYPES = ("Cartucho", "Blister", "Rótulo", "Etiqueta de seringa", "Etiqueta de nacionalização",
                  "Etiqueta de rastreabilidade", "Instruções de uso", "Material de marketing", "Outra arte")
PALETTES = {"azul": "Azul-marinho", "petroleo": "Azul-petróleo", "grafite": "Grafite"}
COLORS = ("blue", "teal", "amber", "green", "red", "gray")


class Conflict(Exception):
    pass


def key(value):
    return " ".join("".join(ch for ch in unicodedata.normalize("NFKD", value.casefold())
                             if not unicodedata.combining(ch) and (ch.isalnum() or ch.isspace() or ch in "-/")).split())


def json_text(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def plain(value, limit=250):
    if value is None:
        return ""
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        raise ValueError("Informe um valor de texto válido.")
    value = str(value).strip()
    if len(value) > limit or any(ord(char) < 32 and char not in "\r\n\t" for char in value):
        raise ValueError(f"O valor deve ter até {limit} caracteres.")
    return value


def period(value, partial=False):
    text = plain(value, 12)
    if not text:
        return ""
    try:
        if "/" in text:
            parts = text.split("/")
            if partial and len(parts) == 2:
                month, year = map(int, parts)
                return date(year, month, 1).isoformat()[:7]
            day, month, year = map(int, parts)
            return date(year, month, day).isoformat()
        if partial and re.fullmatch(r"[0-9]{4}-[0-9]{2}", text):
            return date.fromisoformat(text + "-01").isoformat()[:7]
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise ValueError("Informe a data como DD/MM/AAAA" + (" ou MM/AAAA." if partial else ".")) from exc


def official_url(value):
    url = plain(value, 1200)
    if url:
        parts = urlsplit(url)
        domain = (parts.hostname or "").rstrip(".").lower()
        if parts.scheme != "https" or parts.username or parts.password or not (
                domain == "gov.br" or domain.endswith(".gov.br") or domain == "anvisa.gov.br"):
            raise ValueError("O endereço da fonte deve usar HTTPS em um domínio oficial gov.br.")
    return url


def default_config():
    return {"palette": "azul", "categories": DEFAULT_CATEGORIES, "statuses": DEFAULT_STATUSES,
            "materials": list(MATERIAL_TYPES), "columns": {}, "rules": {}, "warning_days": 15,
            "delivery_status": ["Homologada", "Homologado", "Concluído", "Entregue"]}


def configuration(con):
    row = con.execute("SELECT id,payload FROM tracking_configuration ORDER BY id DESC LIMIT 1").fetchone()
    return (row["id"], default_config() | json.loads(row["payload"])) if row else (0, default_config())


def configured_columns(config, kind):
    custom = config["columns"].get(kind, {})
    order = custom.get("order", [])
    hidden = set(custom.get("hidden", []))
    definitions = {field: {"id": field, "label": FIELDS[field][0], "type": FIELDS[field][1]} for field in COLUMNS[kind]}
    for field, props in custom.get("extra", {}).items():
        definitions[field] = {"id": field, "label": props["label"], "type": props["type"]}
    for field, title in custom.get("labels", {}).items():
        if field in definitions:
            definitions[field]["label"] = title
    return [definitions[field] | {"hidden": field in hidden} for field in dict.fromkeys([*order, *definitions])
            if field in definitions]


def sanitise_config(values):
    if not isinstance(values, dict):
        raise ValueError("Configuração inválida.")
    layout = default_config()
    for kind, entries in values.get("categories", {}).items():
        if kind not in KINDS or not isinstance(entries, dict) or len(entries) > 100:
            raise ValueError("Revise as categorias.")
        if any(group not in GROUPS[kind] for group in entries.values()):
            raise ValueError("Selecione um grupo válido para cada categoria.")
        layout["categories"] = dict(layout["categories"]) | {kind: {plain(name, 120): group for name, group in entries.items() if name.strip()}}
    statuses = values.get("statuses", DEFAULT_STATUSES)
    if not isinstance(statuses, dict) or len(statuses) > 100 or any(color not in COLORS for color in statuses.values()):
        raise ValueError("Revise as cores e os status.")
    layout["statuses"] = {plain(name, 100): color for name, color in statuses.items() if name.strip()}
    palette = values.get("palette", "azul")
    if palette not in PALETTES:
        raise ValueError("Revise a cor principal.")
    layout["palette"] = palette
    for prop, bound in (("materials", 80), ("delivery_status", 40)):
        entries = values.get(prop, layout[prop])
        if not isinstance(entries, list) or len(entries) > bound:
            raise ValueError("Revise os tipos cadastrados.")
        layout[prop] = list(dict.fromkeys(plain(item, 100) for item in entries if plain(item, 100)))
    for kind, spec in values.get("columns", {}).items():
        if kind not in KINDS or not isinstance(spec, dict):
            raise ValueError("Revise a estrutura das colunas.")
        extras = spec.get("extra", {})
        if not isinstance(extras, dict) or len(extras) > 40:
            raise ValueError("São permitidas até 40 colunas adicionais por tabela.")
        columns = {}
        for ident, definition in extras.items():
            if not re.fullmatch(r"x_[a-f0-9]{8}", ident) or definition.get("type") not in {"text", "long", "date", "number"}:
                raise ValueError("Revise o identificador e o tipo da coluna adicional.")
            title = plain(definition.get("label"), 64)
            if not title:
                raise ValueError("Dê um nome à coluna adicional.")
            columns[ident] = {"label": title, "type": definition["type"]}
        valid = set(COLUMNS[kind]) | set(columns)
        labels = {name: plain(title, 64) for name, title in spec.get("labels", {}).items() if name in valid and title}
        order, hidden = spec.get("order", []), spec.get("hidden", [])
        if (not isinstance(order, list) or not isinstance(hidden, list) or set(order) - valid or set(hidden) - valid):
            raise ValueError("Revise a ordem e a visibilidade das colunas.")
        if "product" in hidden:
            raise ValueError("Mantenha a coluna Produto visível para identificar o registro.")
        layout["columns"][kind] = {"labels": labels, "extra": columns, "order": list(dict.fromkeys(order)),
                                   "hidden": list(dict.fromkeys(hidden))}
    warn = values.get("warning_days", 15)
    if type(warn) is not int or not 0 <= warn <= 90:
        raise ValueError("Informe entre 0 e 90 dias para o aviso de prazo próximo.")
    layout["warning_days"] = warn
    for group, rule in values.get("rules", {}).items():
        if group not in GROUPS[REQUIREMENTS] or type(rule.get("days")) is not int or not 1 <= rule["days"] <= 3650:
            raise ValueError("Revise a quantidade de dias das regras de prazo.")
        if rule.get("calendar") not in {"corridos", "segunda-sexta"}:
            raise ValueError("Revise a forma de contagem dos prazos.")
        name = plain(rule.get("reference"), 200)
        if not name:
            raise ValueError("Informe a referência da regra de prazo.")
        layout["rules"][group] = {"days": rule["days"], "calendar": rule["calendar"], "reference": name}
    return layout


def validate_actor(con, actor, *, edit=False):
    row = con.execute("SELECT role,active,session_version FROM accounts WHERE id=?", (actor.id,)).fetchone()
    if not row or not row["active"] or row["role"] != actor.role or row["session_version"] != actor.session_version:
        raise PermissionError("Entre novamente para continuar.")
    if edit and not actor.can_edit:
        raise PermissionError("Seu perfil não permite alterar registros.")


def save_config(actor, expected, values):
    cleaned = sanitise_config(values)
    with db.connect() as con:
        db.lock_write(con, "tracking_write")
        auth.validate_admin(con, actor)
        version, prior = configuration(con)
        if version != expected:
            raise Conflict("As configurações mudaram. Atualize a página antes de salvar.")
        for kind, settings in prior["columns"].items():
            updates = cleaned["columns"].get(kind, {}).get("extra", {})
            for ident, definition in settings.get("extra", {}).items():
                if ident not in updates or updates[ident]["type"] != definition["type"]:
                    raise ValueError("Uma coluna existente pode ser ocultada ou renomeada. Seu identificador e tipo preservam os valores salvos.")
        result = con.execute("INSERT INTO tracking_configuration(payload,changed_at,actor_id,actor_name) VALUES (?,?,?,?) RETURNING id",
                             (json_text(cleaned), db.timestamp(), actor.id, actor.name)).fetchone()
        return result[0], cleaned


def access(con, actor):
    if actor.can_admin:
        return None
    values = {row[0] for row in con.execute("SELECT product_key FROM tracking_access WHERE account_id=?", (actor.id,))}
    if "*" in values:
        return None
    previous = con.execute("""SELECT p.name FROM products p JOIN product_grants g ON p.id=g.product_id
                              WHERE g.account_id=? AND NOT EXISTS (SELECT 1 FROM removed_records r
                              WHERE r.entity='products' AND r.record_id=p.id)""", (actor.id,))
    return values | {key(row[0]) for row in previous}


def allowed(scope, fields):
    return scope is None or key(fields.get("product", "")) in scope


def permissions(con):
    accounts = [dict(row) for row in con.execute("SELECT id,display_name,role,active FROM accounts ORDER BY display_name", ())]
    extra = {}
    for row in con.execute("SELECT account_id,product_key FROM tracking_access"):
        extra.setdefault(row["account_id"], []).append(row["product_key"])
    return [row | {"products": extra.get(row["id"], [])} for row in accounts]


def grant(actor, account_id, values):
    if not isinstance(values, list) or len(values) > 500:
        raise ValueError("Revise a lista de produtos.")
    choices = {("*" if item == "*" else key(plain(item))) for item in values}
    choices.discard("")
    with db.connect() as con:
        db.lock_write(con, "tracking_write")
        auth.validate_admin(con, actor)
        row = con.execute("SELECT id FROM accounts WHERE id=?", (account_id,)).fetchone()
        if not row:
            raise ValueError("Conta não encontrada.")
        con.execute("DELETE FROM tracking_access WHERE account_id=?", (account_id,))
        con.executemany("INSERT INTO tracking_access(account_id,product_key) VALUES (?,?)", [(account_id, value) for value in sorted(choices)])
        auth.audit(con, account_id, actor.id, "Permissões do acompanhamento regulatório atualizadas")


def unpack(row):
    return {"id": row["id"], "kind": row["kind"], "fields": json.loads(row["payload"]), "revision": row["revision"],
            "archived": bool(row["archived"]), "updated_at": row["updated_at"],
            "origin": json.loads(row["provenance"]) if row["provenance"] else None}


def entries(con, scope, *, archive=False):
    query = "SELECT id,kind,payload,revision,archived,updated_at,provenance FROM tracking_records"
    if not archive:
        query += " WHERE archived=0"
    return [item for row in con.execute(query + " ORDER BY id DESC")
            if allowed(scope, (item := unpack(row))["fields"])]


def dates_for_rule(start, rule):
    received = date.fromisoformat(start)
    if rule["calendar"] == "corridos":
        return (received + timedelta(days=rule["days"])).isoformat()
    remaining = rule["days"]
    while remaining:
        received += timedelta(days=1)
        if received.weekday() < 5:
            remaining -= 1
    return received.isoformat()


def valid_fields(kind, fields, config):
    if kind not in KINDS or not isinstance(fields, dict):
        raise ValueError("Escolha uma tabela válida.")
    specs = {column["id"]: column["type"] for column in configured_columns(config, kind)}
    clean = {}
    for name, value in fields.items():
        if name in {"parent_id", "due_basis"}:
            continue
        if name not in specs:
            raise ValueError("A coluna mudou. Atualize a página e tente novamente.")
        dtype = specs[name]
        if dtype in ("date", "period"):
            clean[name] = period(value, partial=dtype == "period")
        elif dtype == "number":
            raw = plain(value, 12)
            if raw and (not raw.isascii() or not raw.isdigit() or int(raw) > 100_000_000):
                raise ValueError("Informe um número inteiro entre 0 e 100 milhões.")
            clean[name] = int(raw) if raw else ""
        elif dtype == "url":
            clean[name] = official_url(value)
        else:
            clean[name] = plain(value, 3500 if dtype == "long" else 300)
    category = clean.get("category")
    category_group = config["categories"][kind].get(category)
    if category_group and not clean.get("group"):
        clean["group"] = category_group
    group = clean.get("group", "")
    if group and group not in GROUPS[kind]:
        raise ValueError("Grupo do indicador inválido.")
    if clean.get("requirement_phase") and clean["requirement_phase"] not in REQUIREMENT_PHASES:
        raise ValueError("Fase da exigência inválida.")
    return clean


def phase_from_status(status, *, known_requirement=False):
    normal = key(status)
    if "indeferid" in normal:
        return "denied" if known_requirement else ""
    if "deferid" in normal or normal == "regularizado":
        return "granted" if known_requirement else ""
    if "aguardando" in normal and ("cumprimento" in normal or "manifestacao" in normal):
        return "waiting"
    if "cumprimento" in normal and "protocolado" in normal:
        return "filed"
    if "exigencia" in normal or (known_requirement and "cumprimento" in normal):
        return "working"
    return ""


def configured_groups(records, config):
    result = []
    for record in records:
        data = record["fields"]
        group = config["categories"][record["kind"]].get(data.get("category"), data.get("group"))
        derived = data.copy()
        if group:
            derived["group"] = group
        if rule := config["rules"].get(group):
            if data.get("receipt") and (not data.get("regulatory_due") or data.get("due_basis")):
                derived["regulatory_due"] = dates_for_rule(data["receipt"], rule)
                derived["due_basis"] = rule
        elif data.get("due_basis"):
            derived.pop("regulatory_due", None)
            derived.pop("due_basis", None)
        result.append(record | {"fields": derived})
    return result


def audit(con, actor, record, before, action, detail=None):
    con.execute("""INSERT INTO tracking_history(record_id,revision,action,changed_at,actor_id,actor_name,before_data,after_data,detail)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (record["id"], record["revision"], action, db.timestamp(), actor.id, actor.name,
                 json_text(before) if before else None, json_text(record), json_text(detail) if detail else None))


def insert(con, actor, kind, fields, action="Inclusão", *, origin=None, import_id=None):
    stamp = db.timestamp()
    row = con.execute("""INSERT INTO tracking_records(kind,payload,provenance,import_id,updated_at) VALUES (?,?,?,?,?)
                      RETURNING id,kind,payload,provenance,revision,archived,updated_at""",
                      (kind, json_text(fields), json_text(origin) if origin else None, import_id, stamp)).fetchone()
    record = unpack(row)
    audit(con, actor, record, None, action)
    return record


def registry_record(con, ident):
    row = con.execute("SELECT id,kind,payload,provenance,revision,archived,updated_at FROM tracking_records WHERE id=?",
                      (ident,)).fetchone()
    return unpack(row) if row else None


def apply_fields(con, kind, fields, config, scope, previous, patch):
    clean = valid_fields(kind, fields, config)
    prior = previous["fields"] if previous else {}
    parent_id = fields.get("parent_id")
    if parent_id and kind == REQUIREMENTS:
        if type(parent_id) is not int or not (parent := registry_record(con, parent_id)) or parent["kind"] != NATIONAL or (
                parent["archived"] or not allowed(scope, parent["fields"])):
            raise ValueError("Selecione um processo nacional ativo ao qual você tem acesso.")
        if clean.get("product") and key(clean["product"]) != key(parent["fields"].get("product", "")):
            raise ValueError("O produto da exigência precisa corresponder ao processo vinculado.")
        clean["parent_id"] = parent_id
        for name in ("product", "manufacturer", "process", "group"):
            if not clean.get(name) and parent["fields"].get(name):
                clean[name] = parent["fields"][name]
    if clean.get("queue") and clean["queue"] != prior.get("queue") and not patch.get("updated"):
        clean["updated"] = db.today().isoformat()
    if "status" in patch and "requirement_phase" not in patch and kind in {NATIONAL, REQUIREMENTS}:
        evidence = kind == REQUIREMENTS or any(clean.get(name) for name in ("requirement_phase", "receipt", "fulfillment"))
        if phase := phase_from_status(clean.get("status", ""), known_requirement=evidence):
            clean["requirement_phase"] = phase
    if clean.get("fulfillment") and ("fulfillment" in patch or not clean.get("requirement_phase")) and clean.get("requirement_phase") not in CLOSED:
        clean["requirement_phase"] = "filed"
    if clean.get("receipt") and clean.get("group") in config["rules"]:
        explicit_due = "regulatory_due" in patch and bool(patch["regulatory_due"])
        derived = prior.get("due_basis") and "regulatory_due" not in patch
        if not explicit_due and (not clean.get("regulatory_due") or derived):
            rule = config["rules"][clean["group"]]
            clean["regulatory_due"] = dates_for_rule(clean["receipt"], rule)
            clean["due_basis"] = rule
    return clean


def mutate(actor, operations):
    if not isinstance(operations, list) or not 1 <= len(operations) <= 100:
        raise ValueError("Envie de 1 a 100 linhas de cada vez.")
    result = []
    with db.connect() as con:
        db.lock_write(con, "tracking_write")
        validate_actor(con, actor, edit=True)
        scope = access(con, actor)
        _, config = configuration(con)
        for operation in operations:
            action, ident = operation.get("action", "edit"), operation.get("id")
            if action not in {"create", "edit", "archive", "restore", "undo", "movement"}:
                raise ValueError("Operação desconhecida.")
            previous = registry_record(con, ident) if type(ident) is int else None
            if action == "create":
                kind, patch = operation.get("kind"), operation.get("fields", {})
                fields = apply_fields(con, kind, patch, config, scope, None, patch)
                if not any(fields.get(name) for name in ("product", "manufacturer", "subject", "process", "dispatch", "material_type", "category", "event_date", "protocol")):
                    raise ValueError("Preencha pelo menos uma informação que identifique a linha.")
                if not allowed(scope, fields):
                    raise PermissionError("Seu perfil não tem permissão para cadastrar este produto.")
                result.append(insert(con, actor, kind, fields))
                continue
            if not previous or not allowed(scope, previous["fields"]):
                raise PermissionError("Registro indisponível para seu perfil.")
            if operation.get("revision") != previous["revision"]:
                raise Conflict("Uma linha mudou durante sua edição. Recarregue antes de tentar novamente.")
            if previous["archived"] and action not in {"restore", "undo"}:
                raise ValueError("Restaure a linha antes de editá-la.")
            kind, fields = previous["kind"], previous["fields"].copy()
            archived = previous["archived"]
            detail = None
            label = {"edit": "Edição", "archive": "Arquivamento", "restore": "Restauração", "undo": "Reversão",
                     "movement": "Movimentação"}[action]
            if action == "movement":
                extra = operation.get("detail", {})
                if not isinstance(extra, dict) or extra.get("type") not in MOVEMENTS:
                    raise ValueError("Selecione um tipo de movimentação disponível.")
                detail = {"date": period(extra.get("date")), "notes": plain(extra.get("notes"), 3500),
                          "dispatch": plain(extra.get("dispatch"), 180), "source": official_url(extra.get("source"))}
                if not any(detail.values()):
                    raise ValueError("Informe uma data, um expediente ou uma observação.")
                label = extra["type"]
            elif action == "edit":
                patch = operation.get("fields", {})
                if not isinstance(patch, dict):
                    raise ValueError("Os dados da linha são inválidos.")
                if "category" in patch and "group" not in patch:
                    patch = patch | {"group": config["categories"][kind].get(patch["category"], fields.get("group", ""))}
                fields = apply_fields(con, kind, fields | patch, config, scope, previous, patch)
            elif action in {"archive", "restore"}:
                archived = action == "archive"
            else:
                revision = con.execute(
                    "SELECT before_data,actor_id,action FROM tracking_history WHERE record_id=? AND revision=?",
                    (ident, previous["revision"])).fetchone()
                if not revision or (not actor.can_admin and revision["actor_id"] != actor.id) or revision["action"] in {"Importação", *MOVEMENTS}:
                    raise PermissionError("Esta alteração não pode ser desfeita por seu perfil.")
                if revision["before_data"]:
                    prior = json.loads(revision["before_data"])
                    fields, archived = prior["fields"], prior["archived"]
                else:
                    archived = True
            if not allowed(scope, fields):
                raise PermissionError("Seu perfil não tem permissão para mover a linha para este produto.")
            if fields == previous["fields"] and archived == previous["archived"] and detail is None:
                result.append(previous)
                continue
            updated = con.execute("""UPDATE tracking_records SET payload=?,archived=?,revision=revision+1,updated_at=? WHERE id=?
                                      RETURNING id,kind,payload,provenance,revision,archived,updated_at""",
                                  (json_text(fields), int(archived), db.timestamp(), ident)).fetchone()
            record = unpack(updated)
            audit(con, actor, record, previous, label, detail)
            result.append(record)
    return result


def history(con, scope, ident=None, limit=250):
    filters = " WHERE record_id=?" if ident else ""
    parameters = (ident,) if ident else ()
    requested = limit if scope is None or ident else limit * 5
    rows = con.execute("SELECT record_id,revision,action,changed_at,actor_name,before_data,after_data,detail FROM tracking_history"
                       + filters + " ORDER BY id DESC LIMIT ?", (*parameters, requested))
    result = []
    for row in rows:
        after = json.loads(row["after_data"])
        before = json.loads(row["before_data"]) if row["before_data"] else {}
        if not allowed(scope, after["fields"]) or (before and not allowed(scope, before["fields"])):
            continue
        result.append({name: row[name] for name in ("record_id", "revision", "action", "changed_at", "actor_name")} |
                      {"before": before, "after": after, "detail": json.loads(row["detail"]) if row["detail"] else None})
        if len(result) >= limit:
            break
    return result
