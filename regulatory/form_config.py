"""Persisted form structure, validation and custom values."""
import ast
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import date
import json
import math
import operator
from pathlib import PurePath
from urllib.parse import urlsplit
from uuid import uuid4

from regulatory import auth, db, lifecycle

MODULES = {
    "products": "Produtos", "manufacturers": "Fabricantes", "processes": "Processos ANVISA",
    "requirements": "Exigências", "certificates": "Certificações CBPF", "projects": "Projetos",
    "activities": "Atividades", "calendar_events": "Calendário regulatório", "labels": "Rotulagem e UDI",
}
TYPES = {
    "text": "Texto", "long": "Texto longo", "number": "Número", "date": "Data", "choice": "Lista de opções",
    "multi": "Seleção múltipla", "boolean": "Sim ou não", "link": "Link", "attachment": "Anexo",
    "reference": "Informação vinculada a outro cadastro", "calculated": "Campo calculado", "table": "Tabela",
}
LAYOUTS = {"section": "Seção", "group": "Quadro"}
CONDITION_FIELDS = {"status": "Situação ou status", "risk_class": "Classe de risco", "market": "Mercado"}
BUILTIN_RULES = {"products": {"registration_number": "Número do registro ANVISA"}}
WIDTHS = (33, 50, 100)
FIELD_COLORS = {"padrao": "Padrão", "petroleo": "Azul-petróleo", "grafite": "Grafite"}
FIELD_ALIGNMENTS = {"left": "Esquerda", "center": "Centralizado"}
LIMIT = 60
ATTACHMENT_MAX = 5 * 1024 * 1024
ATTACHMENT_TYPES = {"pdf", "docx", "xlsx", "png", "jpg", "jpeg", "txt"}
REFERENCES = {
    "products": ("Produtos", "p.name", "products p", "p.id", "p.id"),
    "manufacturers": ("Fabricantes", "m.name", "manufacturers m", "m.id", None),
    "processes": ("Processos ANVISA", "pr.subject", "processes pr", "pr.id", "pr.product_id"),
    "projects": ("Projetos", "t.name", "projects t", "t.id", "t.product_id"),
    "anvisa_holders": ("Detentores de registro", "h.name", "anvisa_holders h", "h.id", None),
}
REFERENCE_DISPLAYS = {
    "products": {"code": ("Código interno", "p.code")},
    "manufacturers": {"identifier": ("Identificação do fabricante", "m.identifier"), "country": ("País", "m.country")},
    "processes": {"process_number": ("Número do processo", "pr.process_number"), "registration": ("Registro", "pr.registration")},
    "anvisa_holders": {"cnpj": ("CNPJ do detentor", "h.cnpj"), "afe": ("AFE do detentor", "h.afe")},
}
BUILTINS = {module: set(db.TABLES.get(module, ())) for module in MODULES}
BUILTINS["calendar_events"] = {"product_id", "title", "due", "owner", "notes"}
BUILTINS["products"].update({
    "holder_id", "technical_name_id", "registration_status_id", "registration_number", "process_number",
    "valid_from", "valid_until", "official_url", "models", "ifu_dispatches",
})
CORE_REORDERABLE = {"manufacturers", "processes", "requirements", "certificates", "projects", "activities", "calendar_events"}
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


@dataclass(frozen=True)
class Structure:
    revision: int
    items: list
    titles: dict
    rules: dict = field(default_factory=dict)
    order: list = field(default_factory=list)


@dataclass(frozen=True)
class Values:
    revision: int
    fields: dict
    origins: dict


@dataclass(frozen=True)
class Submission:
    schema_revision: int
    record_revision: int
    fields: dict
    scope: tuple | None


@dataclass(frozen=True)
class Upload:
    filename: str
    content: bytes


def history(module):
    if module not in MODULES:
        raise ValueError("Formulário indisponível.")
    return db.rows("""SELECT revision, actor, changed_at, restored_from FROM form_versions
                      WHERE module = ? ORDER BY revision DESC""", (module,))


def load_from(con, module, revision=None):
    if module not in MODULES:
        raise ValueError("Formulário indisponível.")
    query = "SELECT revision, structure FROM form_versions WHERE module = ?"
    params = (module,)
    if revision is not None:
        query += " AND revision = ?"
        params = (module, revision)
    row = con.execute(query + " ORDER BY revision DESC LIMIT 1", params).fetchone()
    if not row:
        return Structure(0, [], {})
    data = json.loads(row["structure"])
    return Structure(row["revision"], data["items"], data["titles"], data.get("rules", {}), data.get("order", []))


def structure(module, revision=None):
    with db.connect() as con:
        return load_from(con, module, revision)


def stored(con, module, record_id):
    if record_id is None:
        return Values(0, {}, {})
    row = con.execute("SELECT revision, values_json, origins FROM form_values WHERE module = ? AND record_id = ?",
                      (module, record_id)).fetchone()
    return Values(row["revision"], json.loads(row["values_json"]), json.loads(row["origins"])) if row else Values(0, {}, {})


def open_record(module, record_id):
    with db.connect() as con:
        layout, saved = load_from(con, module), stored(con, module, record_id)
        return layout, Values(saved.revision, project_tables(con, module, layout, saved), saved.origins)


def project_tables(con, module, layout, saved):
    values = saved.fields.copy()
    versions = None
    for item in layout.items:
        ident = item["id"]
        revision = saved.origins.get(ident)
        if not item["active"] or item["kind"] != "table" or blank(values.get(ident)) or revision in {None, layout.revision}:
            continue
        if versions is None:
            versions = version_items(con, module)
        previous = versions.get(revision, {}).get(ident)
        if previous and previous["kind"] == "table":
            values[ident] = table_transition(previous, item, values[ident])
    return values


def blank(value):
    return value is None or value == "" or value == []


def clean_value(item, value):
    kind = item["kind"]
    if blank(value):
        return None
    if kind in {"text", "long", "link"}:
        if not isinstance(value, (str, int, float)) or isinstance(value, bool):
            raise ValueError("Use um valor de texto.")
        value = str(value).strip()
        if len(value) > (6000 if kind == "long" else 1000):
            raise ValueError("O texto ultrapassa o tamanho permitido.")
        if kind == "link":
            parts = urlsplit(value)
            if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
                raise ValueError("Informe um endereço HTTPS válido.")
        return value or None
    if kind == "number":
        if isinstance(value, bool):
            raise ValueError("Informe um número.")
        try:
            value = float(str(value).replace(",", "."))
        except (ValueError, OverflowError) as exc:
            raise ValueError("Informe um número.") from exc
        if not math.isfinite(value) or abs(value) > 10**15:
            raise ValueError("O número está fora do intervalo permitido.")
        return value
    if kind == "date":
        try:
            value = str(value).strip()
            if "/" in value:
                day, month, year = map(int, value.split("/"))
                day = date(year, month, day)
            else:
                day = date.fromisoformat(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("Informe uma data válida no formato DD/MM/AAAA.") from exc
        if not 1900 <= day.year <= 2150:
            raise ValueError("Informe uma data entre 1900 e 2150.")
        return day.isoformat()
    if kind in {"choice", "multi"}:
        options = {option.casefold(): option for option in item["options"]}
        if kind == "multi" and isinstance(value, str):
            value = [part.strip() for part in value.split("|")] if value.casefold() not in options else [value]
        selected = value if kind == "multi" else [value]
        if not isinstance(selected, list) or not all(isinstance(part, str) and part.casefold() in options for part in selected):
            raise ValueError("Selecione apenas opções cadastradas.")
        unique = list(dict.fromkeys(options[part.casefold()] for part in selected))
        return unique if kind == "multi" else unique[0]
    if kind == "boolean":
        if isinstance(value, bool):
            return value
        options = {"sim": True, "não": False, "nao": False}
        if isinstance(value, str) and value.casefold() in options:
            return options[value.casefold()]
        raise ValueError("Informe Sim ou Não.")
    if kind == "reference":
        if type(value) is not int or value < 1:
            raise ValueError("Selecione um cadastro válido.")
        return value
    if kind == "attachment":
        if type(value) is int and value > 0:
            return value
        if isinstance(value, Upload):
            suffix = PurePath(value.filename).suffix.lower().lstrip(".")
            if suffix not in ATTACHMENT_TYPES or not 0 < len(value.content) <= ATTACHMENT_MAX:
                raise ValueError("Selecione um tipo de arquivo aceito com até 5 MB.")
            return value
        raise ValueError("Selecione um anexo válido.")
    if kind == "table":
        if not isinstance(value, list) or len(value) > 100 or any(
                not isinstance(row, list) or len(row) != len(item["options"])
                or any(not isinstance(cell, str) or len(cell) > 500 for cell in row) for row in value):
            raise ValueError("Confira as colunas e o tamanho da tabela.")
        return [row for row in value if any(cell.strip() for cell in row)] or None
    return None


def formula_tree(item, names):
    try:
        tree = ast.parse(item["formula"], mode="eval").body
    except (ValueError, SyntaxError) as exc:
        raise ValueError(f'Confira a fórmula de {item["title"]}.') from exc
    nodes = list(ast.walk(tree))
    permitted = (ast.BinOp, ast.Name, ast.Load, ast.Constant, ast.UnaryOp, ast.USub, ast.UAdd, *OPS)
    if (len(nodes) > 40 or any(not isinstance(node, permitted) for node in nodes)
        or any(type(node.value) not in {int, float} or not math.isfinite(node.value) or abs(node.value) > 10**15
               for node in nodes if isinstance(node, ast.Constant))
        or any(node.id not in names for node in nodes if isinstance(node, ast.Name))):
        raise ValueError(f'Use apenas números, códigos de critérios numéricos e as operações +, -, * e / em {item["title"]}.')
    return tree


def calculate(item, numbers):
    tree = formula_tree(item, numbers)

    def arithmetic(node):
        if isinstance(node, ast.Name):
            return numbers[node.id]
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.UnaryOp):
            value = arithmetic(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        return OPS[type(node.op)](arithmetic(node.left), arithmetic(node.right))

    try:
        return clean_value({"kind": "number"}, arithmetic(tree))
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        return None


def matches_condition(rule, data):
    return bool(rule and str(data.get(rule["field"], "")).strip().casefold() == rule["value"].casefold())


def validate_condition(module, rule):
    if rule and (not isinstance(rule, dict) or rule.get("field") not in CONDITION_FIELDS.keys() & BUILTINS[module]
                 or not isinstance(rule.get("value"), str) or not 1 <= len(rule["value"].strip()) <= 100):
        raise ValueError("Escolha um campo de condição e informe o valor que torna o preenchimento obrigatório.")


def specification(module, items, titles, rules=None):
    if not isinstance(items, list) or len(items) > LIMIT or set(titles) - BUILTINS[module]:
        raise ValueError("A configuração do formulário é inválida.")
    known_ids, active_names = set(), set()
    numbers = {item["id"] for item in items if item["kind"] == "number" and item["active"]}
    for item in items:
        title, kind = item["title"], item["kind"]
        if not title.strip() or len(title) > 100 or item["id"] in known_ids:
            raise ValueError("Use títulos entre 1 e 100 caracteres e mantenha os critérios distintos.")
        if not isinstance(item.get("help", ""), str) or len(item.get("help", "")) > 350:
            raise ValueError("Use textos explicativos de até 350 caracteres.")
        if item.get("color", "padrao") not in FIELD_COLORS or item.get("alignment", "left") not in FIELD_ALIGNMENTS:
            raise ValueError("Escolha uma cor e um alinhamento disponíveis.")
        known_ids.add(item["id"])
        if item["active"] and kind not in LAYOUTS:
            if title.casefold() in active_names:
                raise ValueError("Use títulos distintos para os critérios ativos.")
            active_names.add(title.casefold())
        if kind in LAYOUTS:
            continue
        validate_condition(module, item.get("required_if"))
        if kind not in TYPES or item["width"] not in WIDTHS:
            raise ValueError(f'Confira o tipo e a largura de {title}.')
        if kind in {"choice", "multi", "table"}:
            options = item["options"]
            if not 1 <= len(options) <= (12 if kind == "table" else 80) or len(set(option.casefold() for option in options)) != len(options):
                raise ValueError(f'Informe opções distintas para {title}.')
        if kind == "reference" and (item["target"] not in REFERENCES or item.get("display", "label") not in reference_displays(item["target"])):
            raise ValueError(f'Selecione o cadastro de origem de {title}.')
        if kind == "calculated" and item["active"]:
            formula_tree(item, numbers)
        item["default"] = clean_value(item, item["default"])
        if item.get("locked") and (item["required"] or item.get("required_if")) and blank(item["default"]):
            raise ValueError(f'{title} precisa de valor padrão para ser obrigatório e somente leitura.')
    if any(not title.strip() or len(title) > 100 for title in titles.values()):
        raise ValueError("Confira os títulos dos campos de origem.")
    for key, rule in (rules or {}).items():
        if key not in BUILTIN_RULES.get(module, {}):
            raise ValueError("O campo de origem tem regras operacionais fixas.")
        validate_condition(module, rule.get("required_if"))


def publish(module, items, titles, expected_revision, actor, *, restore=None, connection=None, rules=None, order=None):
    with (db.connect() if connection is None else nullcontext(connection)) as con:
        if connection is None or isinstance(con, db.PostgresConnection):
            db.lock_write(con, f"form_schema:{module}")
        if actor is None:
            if auth.enabled():
                raise ValueError("Permissão de administração necessária.")
        else:
            auth.validate_admin(con, actor)
        previous = load_from(con, module)
        if previous.revision != expected_revision:
            raise ValueError("Outra pessoa publicou uma configuração. Reabra o editor para conferir a versão atual.")
        rules = previous.rules if rules is None else rules
        order = previous.order if order is None else order
        if restore is not None:
            chosen = load_from(con, module, restore)
            if restore and not chosen.revision:
                raise ValueError("Versão indisponível.")
            items, titles, rules, order = chosen.items, chosen.titles, chosen.rules, chosen.order
        specification(module, items, titles, rules)
        if not isinstance(order, list) or (order and (module not in CORE_REORDERABLE or
                not all(isinstance(key, str) and key in BUILTINS[module] for key in order) or len(set(order)) != len(order))):
            raise ValueError("A ordem dos campos de origem é inválida para este formulário.")
        versions = version_items(con, module)
        if restore is None:
            for item in items:
                if item["kind"] != "table":
                    item.pop("column_ids", None)
                    continue
                prior = next((entries[item["id"]] for entries in reversed(list(versions.values()))
                              if item["id"] in entries and entries[item["id"]]["kind"] == "table"), None)
                item["column_ids"] = next_columns(prior, item)
        new_items = {item["id"]: item for item in items}
        # Field types are traced back through revisions so a temporarily inactive or restored criterion
        # cannot turn an old attachment or record ID into an unrelated value.
        incompatible = {}
        for entry in con.execute("SELECT origins, values_json FROM form_values WHERE module = ?", (module,)):
            values = json.loads(entry["values_json"])
            origins = json.loads(entry["origins"])
            for ident, item in new_items.items():
                value = values.get(ident)
                if not item["active"] or blank(value) or item["kind"] in LAYOUTS:
                    continue
                revision = origins.get(ident)
                original = versions.get(revision, {}).get(ident)
                try:
                    transition(original, item, value)
                except ValueError:
                    incompatible[item["title"]] = incompatible.get(item["title"], 0) + 1
        if incompatible:
            detail = ", ".join(f"{title} ({count})" for title, count in incompatible.items())
            raise ValueError("A configuração é incompatível com valores salvos nos critérios: " + detail + ".")
        if previous.items == items and previous.titles == titles and previous.rules == rules and previous.order == order:
            raise ValueError("A estrutura permanece igual à versão publicada.")
        con.execute("""INSERT INTO form_versions(module, revision, structure, actor, changed_at, restored_from)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (module, previous.revision + 1, json.dumps({"items": items, "titles": titles, "rules": rules, "order": order}, ensure_ascii=False),
                     actor.name if actor else "Administração local", db.timestamp(), restore))
        return previous.revision + 1


def ordered_fields(fields, order):
    positions = {key: index for index, key in enumerate(order)}
    return sorted(fields, key=lambda field: positions.get(field[0], len(positions)))


def version_items(con, module):
    return {row["revision"]: {item["id"]: item for item in json.loads(row["structure"])["items"]}
            for row in con.execute("SELECT revision, structure FROM form_versions WHERE module=? ORDER BY revision", (module,))}


def transition(old, item, value):
    if old and old["kind"] != item["kind"] and ({old["kind"], item["kind"]} & {"reference", "attachment", "calculated"}):
        raise ValueError("O tipo não pode ser convertido.")
    if old and item["kind"] == "reference" and old["target"] != item["target"]:
        raise ValueError("A origem do vínculo não pode ser alterada com valores existentes.")
    if old and old["kind"] == item["kind"] == "table":
        value = table_transition(old, item, value)
    return clean_value(item, value)


def column_ids(item):
    return item.get("column_ids") or [f'{item["id"]}:{index}' for index in range(len(item["options"]))]


def next_columns(previous, item):
    if previous is None:
        return [uuid4().hex for _ in item["options"]]
    source = {name.casefold(): ident for name, ident in zip(previous["options"], column_ids(previous))}
    ordered = [source.get(name.casefold()) for name in item["options"]]
    # A replacement name at the same unclaimed position is a rename. Existing names retain their data when moved.
    if len(source) == len(ordered):
        claimed = set(ordered) - {None}
        ordered = [existing if selected is None and existing not in claimed else selected
                   for selected, existing in zip(ordered, column_ids(previous))]
    return [ident or uuid4().hex for ident in ordered]


def table_transition(old, item, rows):
    source = {ident: index for index, ident in enumerate(column_ids(old))}
    order = [source.get(ident) for ident in column_ids(item)]
    removed = set(source.values()) - set(order)
    if any(any(row[index].strip() for index in removed) for row in rows):
        raise ValueError("Remova apenas colunas sem dados ou inative a tabela para preservar seu histórico.")
    return [[row[index] if index is not None else "" for index in order] for row in rows]


def reference_displays(target):
    return {"label": ("Nome ou assunto", REFERENCES[target][1])} | REFERENCE_DISPLAYS.get(target, {})


def linked_records(con, target, scope, display="label"):
    _, name, source, identity, product = REFERENCES[target]
    where, parameters = "1 = 1", ()
    if scope is not None:
        if not scope:
            return []
        parameters = tuple(scope)
        marks = ", ".join("?" for _ in scope)
        if target == "manufacturers":
            where = f"EXISTS (SELECT 1 FROM products p WHERE p.manufacturer_id = m.id AND p.id IN ({marks}))"
        elif target == "anvisa_holders":
            where = f"EXISTS (SELECT 1 FROM anvisa_registrations r WHERE r.holder_id = h.id AND r.product_id IN ({marks}))"
        else:
            where = f"{product} IN ({marks})"
    active = f"NOT EXISTS (SELECT 1 FROM removed_records WHERE entity = '{target}' AND record_id = {identity})"
    if product and target != "products":
        active += f" AND NOT EXISTS (SELECT 1 FROM removed_records WHERE entity = 'products' AND record_id = {product})"
    _, column = reference_displays(target).get(display, reference_displays(target)["label"])
    presentation = name if column == name else f"COALESCE(NULLIF({column}, ''), {name})"
    return [dict(row) for row in con.execute(
        f"SELECT {identity} AS id, {presentation} AS label FROM {source} WHERE {where} AND {active} ORDER BY label, id", parameters
    )]


def references(target, scope, display="label"):
    with db.connect() as con:
        return linked_records(con, target, scope, display)


def save_values(con, module, record_id, submission):
    if submission is None:
        return
    if isinstance(con, db.PostgresConnection):
        db.lock_write(con, f"form_schema:{module}")
    schema = load_from(con, module)
    prior = stored(con, module, record_id)
    if schema.revision != submission.schema_revision or prior.revision != submission.record_revision:
        raise ValueError("A configuração ou os valores foram atualizados. Reabra o cadastro antes de salvar.")
    values = project_tables(con, module, schema, prior)
    origins = prior.origins.copy()
    core = {}
    if any(item.get("required_if") for item in schema.items):
        row = con.execute(f"SELECT * FROM {module} WHERE id=?", (record_id,)).fetchone()
        core = dict(row) if row else {}
    for item in schema.items:
        ident, kind = item["id"], item["kind"]
        if not item["active"] or item.get("concealed") or kind in LAYOUTS or kind == "calculated":
            continue
        existing = values.get(ident)
        try:
            candidate = values.get(ident, item["default"]) if item.get("locked") else submission.fields.get(ident)
            value = clean_value(item, candidate)
            if (item["required"] or matches_condition(item.get("required_if"), core)) and blank(value):
                raise ValueError("Preencha este critério obrigatório.")
            if kind == "reference" and not blank(value) and value != existing:
                if value not in {row["id"] for row in linked_records(con, item["target"], submission.scope)}:
                    raise ValueError("O cadastro vinculado não está disponível para sua conta.")
            if kind == "attachment":
                if isinstance(value, Upload):
                    if auth.production_mode():
                        lifecycle.validate_upload(False)
                    filename = PurePath(value.filename.replace("\\", "/")).name[:180]
                    value = con.execute("""INSERT INTO form_attachments(module, record_id, criterion, filename, content, saved_at)
                                           VALUES (?, ?, ?, ?, ?, ?) RETURNING id""",
                                        (module, record_id, ident, filename, value.content, db.timestamp())).fetchone()[0]
                elif value is not None and value != existing:
                    raise ValueError("O anexo selecionado não está disponível.")
            values[ident] = value
            origins[ident] = schema.revision
        except ValueError as error:
            raise ValueError(f'{item["title"]} — {error}') from error
    if values != prior.fields:
        con.execute("""INSERT INTO form_values(module, record_id, revision, values_json, origins)
                       VALUES (?, ?, ?, ?, ?) ON CONFLICT(module, record_id) DO UPDATE SET
                       revision = excluded.revision, values_json = excluded.values_json, origins = excluded.origins""",
                    (module, record_id, prior.revision + 1, json.dumps(values, ensure_ascii=False), json.dumps(origins)))


def attachment(module, record_id, criterion, actor):
    if module not in MODULES or not record_id or (actor is None and auth.enabled()):
        return None
    links = {
        "products": ("products r", "r.id", "p.id = r.id"),
        "manufacturers": ("manufacturers r", "r.id", "p.manufacturer_id = r.id"),
        "processes": ("processes r", "r.id", "p.id = r.product_id"),
        "requirements": ("requirements r JOIN processes pr ON pr.id = r.process_id", "r.id", "p.id = pr.product_id"),
        "certificates": ("certificates r", "r.id", "p.manufacturer_id = r.manufacturer_id"),
        "projects": ("projects r", "r.id", "p.id = r.product_id"),
        "activities": ("activities r JOIN projects pr ON pr.id = r.project_id", "r.id", "p.id = pr.product_id"),
        "calendar_events": ("calendar_events r", "r.id", "p.id = r.product_id"),
        "labels": ("labels r", "r.id", "p.id = r.product_id"),
    }
    source, identity, match = links[module]
    filter_query = ""
    args = [record_id, module]
    if actor is not None and not actor.can_admin:
        filter_query = f"""AND EXISTS (SELECT 1 FROM products p JOIN product_grants g ON g.product_id = p.id
                           WHERE {match} AND g.account_id = ? AND NOT EXISTS (
                               SELECT 1 FROM removed_records WHERE entity = 'products' AND record_id = p.id))"""
        args.append(actor.id)
    with db.connect() as con:
        approved = con.execute(f"""SELECT 1 FROM {source} WHERE {identity} = ? AND NOT EXISTS (
                                  SELECT 1 FROM removed_records WHERE entity = ? AND record_id = {identity})
                                  {filter_query}""", args).fetchone()
        if not approved:
            return None
        layout = load_from(con, module)
        if not any(item["id"] == criterion and item["kind"] == "attachment" and item["active"] for item in layout.items):
            return None
        file_id = stored(con, module, record_id).fields.get(criterion)
        row = con.execute("""SELECT filename, content FROM form_attachments
                             WHERE id = ? AND module = ? AND record_id = ? AND criterion = ?""",
                          (file_id, module, record_id, criterion)).fetchone()
        return (row["filename"], bytes(row["content"])) if row else None
