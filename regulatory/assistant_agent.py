"""Structured proposals. Only an authenticated, explicit decision may mutate records."""
from copy import deepcopy
import json
import re
from urllib.parse import urlencode
from uuid import uuid4

from regulatory import anvisa, assistant_local, auth, db, form_config as forms, ui
from regulatory.templates import PROCESS_STATUS

OPERATIONS = {
    "criar_fabricante": ("Cadastrar fabricante", "manufacturers", {"name": "Razão social", "country": "País", "site": "Endereço"}),
    "criar_produto": ("Cadastrar produto", "products", {"name": "Nome", "risk_class": "Classe de risco III ou IV",
                                                       "manufacturer": "Nome ou código do fabricante"}),
    "criar_projeto": ("Cadastrar projeto", "projects", {"name": "Nome do projeto", "product": "Código interno do produto",
                                                      "objective": "Objetivo", "started": "Início", "due": "Prazo", "status": "Status"}),
    "criar_evento": ("Cadastrar evento no calendário", "calendar_events",
                    {"title": "Título do evento", "due": "Data DD/MM/AAAA", "product": "Código interno do produto (opcional para administradores)"}),
    "atualizar_processo": ("Alterar situação do processo", "processes", {"process": "Número do processo", "status": "Nova situação"}),
    "criar_campo": ("Criar critério", "settings", {"module": "Módulo", "title": "Título", "type": "Tipo do critério",
                                                    "target": "Cadastro de origem", "options": "Opções separadas por |", "formula": "Fórmula"}),
    "criar_quadro": ("Criar quadro", "settings", {"module": "Módulo", "title": "Título"}),
    "alterar_titulo": ("Alterar título de critério", "settings", {"module": "Módulo", "field": "Título atual", "title": "Novo título"}),
} | assistant_local.EXTRA
ADMIN_MODULES = {"settings", "manufacturers", "products", "certificates", "laws"}
QUERIES = {"consultar_produtos": "Consultar produtos", "consultar_prazos": "Consultar prazos",
           "consultar_formulario": "Consultar estrutura de um formulário"}


def choices():
    return {operation: {"finalidade": label, "campos": fields} for operation, (label, _, fields) in OPERATIONS.items()} | {
        "consultar_produtos": {"campos": {"manufacturer": "Fabricante opcional"}},
        "consultar_prazos": {"campos": {}},
        "consultar_formulario": {"campos": {"module": "Módulo"}},
    }


def module_name(value):
    normalized = anvisa.normalized(value)
    return next((key for key, label in forms.MODULES.items() if normalized in (anvisa.normalized(key), anvisa.normalized(label))), None)


def local_intent(command, source=""):
    text = command.splitlines()[0]
    cmd = anvisa.normalized(text)
    data = {}
    extracted, _ = anvisa.parse(command + "\n" + source)
    quoted = re.findall(r'["“](.+?)["”]', text)
    explicit_name = re.search(r"(?:denominado|denominada|chamado|chamada)\s+(.+?)(?=\s+(?:em|na ficha|no formulário|para o produto)\b|$)", text, re.I)
    title = quoted[0] if quoted else explicit_name[1].strip(" .") if explicit_name else ""
    if any(verb in cmd for verb in ("mostre", "consulte", "liste", "quais")):
        if "prazo" in cmd or "vencimento" in cmd:
            return {"operation": "consultar_prazos", "data": {}}
        if "formulario" in cmd or "estrutura" in cmd:
            data["module"] = next((key for key, label in forms.MODULES.items() if anvisa.normalized(label) in cmd), "")
            return {"operation": "consultar_formulario", "data": data}
        if "produto" in cmd:
            maker = re.search(r"fabricante\s+(.+)$", text, re.I)
            return {"operation": "consultar_produtos", "data": {"manufacturer": maker[1].strip(" .") if maker else ""}}
    if not any(cmd.startswith(verb) for verb in ("cadastre ", "crie ", "adicione ", "altere ", "atualize ", "registre ")):
        return {"message": "Posso consultar produtos ou prazos e preparar cadastros ou mudanças. Experimente “Cadastre um fabricante” ou “Crie um evento denominado Reunião em 21/12/2026”."}
    if any(word in cmd for word in ("quadro", "criterio", "campo", "atributo")):
        data.update(module=next((key for key, label in forms.MODULES.items() if anvisa.normalized(label) in cmd), ""),
                    title=quoted[-1] if quoted else title)
        if "altere " in cmd or "atualize " in cmd:
            return {"operation": "alterar_titulo", "data": data | {"field": quoted[0] if len(quoted) > 1 else ""}}
        kind = "reference" if "referencia" in cmd else "text"
        return {"operation": "criar_quadro" if "quadro" in cmd else "criar_campo", "data": data | {"type": kind}}
    if extra := assistant_local.registration(text, title):
        return extra
    if "evento" in cmd or "reuniao" in cmd:
        found = re.search(r"\b\d{2}/\d{2}/\d{4}\b", text)
        return {"operation": "criar_evento", "data": {"title": title, "due": found[0] if found else "", "product": ""}}
    if "projeto" in cmd:
        return {"operation": "criar_projeto", "data": {"name": title, "product": "", "objective": ""}}
    if "processo" in cmd and any(verb in cmd for verb in ("altere", "atualize")):
        found = re.search(r"\d{5}\.\d{6}/\d{4}-\d{2}", text)
        status = next((status for status in PROCESS_STATUS if anvisa.normalized(status) in cmd), "")
        return {"operation": "atualizar_processo", "data": {"process": found[0] if found else "", "status": status}}
    if "fabricante" in cmd and "produto" not in cmd:
        short = re.search(r"^\S+\s+(?:o\s+)?(?:fabricante\s+)?(.+?)(?:\s+como fabricante|\s+e cadastre|$)", text, re.I)
        return {"operation": "criar_fabricante", "data": {"name": extracted.get("manufacturer") or title or (short[1].strip(" .") if short else ""),
                                                        "country": extracted.get("country", ""), "site": extracted.get("site", "")}}
    if "produto" in cmd or "dispositivo" in cmd:
        return {"operation": "criar_produto", "data": {"name": extracted.get("name") or title,
                      "risk_class": anvisa.risk(extracted.get("risk_class", "")) or "", "manufacturer": extracted.get("manufacturer", "")}}
    return {"message": "Essa operação ainda não está disponível no assistente. Abra o módulo correspondente para registrá-la."}


def ownership(con, actor, conversation):
    owned = con.execute("""SELECT 1 FROM assistant_conversations c JOIN accounts a ON a.id = c.account_id
                           WHERE c.id = ? AND a.id = ? AND a.active = 1 AND a.session_version = ?""",
                        (conversation, actor.id, actor.session_version)).fetchone()
    if not owned:
        raise ValueError("Esta conversa não está disponível para sua conta.")


def start(actor):
    with db.connect() as con:
        return con.execute("""INSERT INTO assistant_conversations(account_id, title, created_at)
                              VALUES (?, 'Nova conversa', ?) RETURNING id""", (actor.id, db.timestamp())).fetchone()[0]


def conversation_messages(actor, ident):
    with db.connect() as con:
        ownership(con, actor, ident)
        messages = [dict(row) for row in con.execute("SELECT * FROM assistant_messages WHERE conversation_id = ? ORDER BY id", (ident,))]
        proposals = [dict(row) for row in con.execute("SELECT * FROM assistant_proposals WHERE conversation_id = ? ORDER BY id DESC", (ident,))]
        return messages, proposals


def user_scope(con, actor):
    return None if actor.can_admin else tuple(r["product_id"] for r in con.execute(
        "SELECT product_id FROM product_grants WHERE account_id = ?", (actor.id,)
    ))


def product_id(con, value, scope):
    row = con.execute("""SELECT p.id FROM products p WHERE code = ? AND NOT EXISTS (
                         SELECT 1 FROM removed_records r WHERE r.entity = 'products' AND r.record_id = p.id)""", (value,)).fetchone()
    if not row or scope is not None and row["id"] not in scope:
        raise ValueError("Informe o código de um produto ativo e autorizado.")
    return row["id"]


def registered_process(con, number, scope):
    if not number:
        raise ValueError("Informe o número do processo.")
    matches = [dict(row) for row in con.execute("""SELECT pr.* FROM processes pr WHERE pr.process_number = ?
                  AND NOT EXISTS (SELECT 1 FROM removed_records r WHERE (r.entity = 'products' AND r.record_id = pr.product_id)
                  OR (r.entity = 'processes' AND r.record_id = pr.id))""", (number,))
               if scope is None or row["product_id"] in scope]
    if len(matches) != 1:
        raise ValueError("Informe o número de um processo autorizado e identificado de forma inequívoca.")
    return matches[0]


def read_query(actor, operation, arguments):
    previous = ui.SCOPE.set(None if actor.can_admin else auth.product_grants(actor.id))
    try:
        if operation == "consultar_produtos":
            maker = arguments.get("manufacturer", "").casefold()
            return "\n".join(f'{row["code"]} · {row["name"]} · {row["manufacturer"]}' for row in
                             [entry for entry in ui.product_list() if maker in entry["manufacturer"].casefold()][:20]) or "Nenhum produto autorizado encontrado."
        if operation == "consultar_prazos":
            return "\n".join(f'{ui.friendly_date(row["due"])} · {row["kind"]} · {row["title"]}' for row in ui.upcoming()[:20]) or "Nenhum prazo encontrado."
        module = module_name(arguments.get("module", ""))
        if not module:
            return "Informe o módulo. Por exemplo, “Consulte a estrutura do formulário de Produtos”."
        layout = forms.structure(module)
        fields = [f'{item["title"]} · {forms.TYPES.get(item["kind"], forms.LAYOUTS.get(item["kind"]))}'
                  + (" · obrigatório" if item["required"] else "") for item in layout.items if item["active"]]
        return f"{forms.MODULES[module]} · versão {layout.revision}\n" + ("\n".join(fields) or "Sem critérios adicionais publicados.")
    finally:
        ui.SCOPE.reset(previous)


def ask(actor, conversation, command, source="", external=None):
    external_result, provider = external or (local_intent(command, source), "Leitura local")
    operation = external_result.get("operation")
    operation = operation if isinstance(operation, str) else None
    arguments = external_result.get("data")
    arguments = {key: value.strip()[:1000] for key, value in arguments.items() if isinstance(value, str)} if isinstance(arguments, dict) else {}
    message = external_result.get("message")
    message = message[:1500] if isinstance(message, str) else ""
    if operation in QUERIES:
        message = read_query(actor, operation, arguments)
    with db.connect() as con:
        db.lock_write(con, f"assistant_conversation:{conversation}")
        ownership(con, actor, conversation)
        proposal_id = None
        if operation in OPERATIONS:
            label, module, labels = OPERATIONS[operation]
            if not actor.can_edit or module in ADMIN_MODULES and not actor.can_admin:
                message = "Seu perfil não pode executar essa operação."
            else:
                supplied = assistant_local.labeled(command, labels) if external is None else {}
                data = {key: supplied.get(key, arguments.get(key, "")) for key in labels}
                target = module_name(data.get("module", "")) if module == "settings" else module
                layout = forms.load_from(con, target) if target in forms.MODULES else None
                if layout and module != "settings":
                    aliases = {item["id"]: item["title"] for item in layout.items if item["active"] and item["kind"] in
                               {"text", "long", "link", "number", "date", "boolean", "choice", "multi"}}
                    extracted, _ = anvisa.parse(command + "\n" + source, aliases)
                    data["custom"] = {key: extracted[key] for key in aliases if key in extracted}
                baseline = {"module": target, "revision": layout.revision if layout else None}
                if operation == "atualizar_processo" and data.get("process"):
                    try:
                        baseline["previous"] = registered_process(con, data["process"], user_scope(con, actor))
                    except ValueError:
                        pass
                proposal_id = con.execute("""INSERT INTO assistant_proposals
                    (conversation_id, account_id, operation, data_json, baseline_json, state, provider, created_at)
                    VALUES (?, ?, ?, ?, ?, 'Pendente', ?, ?) RETURNING id""",
                    (conversation, actor.id, operation, json.dumps(data, ensure_ascii=False), json.dumps(baseline, ensure_ascii=False),
                     provider, db.timestamp())).fetchone()[0]
                message = f"Preparei uma proposta para {label.lower()}. Confira os dados e confirme para gravar."
        outcome = "Proposta criada" if proposal_id else ("Consulta" if operation in QUERIES else "Resposta sem gravação")
        con.execute("UPDATE assistant_conversations SET title = ? WHERE id = ? AND title = 'Nova conversa'", (command.splitlines()[0][:75], conversation))
        con.executemany("INSERT INTO assistant_messages(conversation_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                        ((conversation, role, content, db.timestamp()) for role, content in
                         (("user", command[:10000]), ("assistant", message or "Informe os dados que deseja consultar ou cadastrar."))))
        event(con, actor, conversation, operation or "mensagem", outcome, provider, proposal_id)


def event(con, actor, conversation, operation, outcome, provider, ident):
    con.execute("""INSERT INTO assistant_audit(account_id, conversation_id, proposal_id, operation, outcome, provider, recorded_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""", (actor.id, conversation, ident, operation, outcome, provider, db.timestamp()))


def apply_form(con, actor, operation, data, baseline):
    auth.validate_admin(con, actor)
    module = module_name(data.get("module", ""))
    if not module or not data.get("title"):
        raise ValueError("Informe o módulo e o título.")
    schema = forms.load_from(con, module)
    if baseline.get("module") != module or baseline.get("revision") != schema.revision:
        raise ValueError("Reabra a proposta para conferir a estrutura publicada do módulo selecionado.")
    items, titles = deepcopy(schema.items), schema.titles.copy()
    if operation == "alterar_titulo":
        matches = [item for item in items if item["active"] and item["title"].casefold() == data["field"].casefold()]
        if len(matches) != 1:
            raise ValueError("Informe o título atual de um critério personalizado ativo.")
        matches[0]["title"] = data["title"]
    else:
        types = forms.TYPES | forms.LAYOUTS
        raw_kind = data.get("type", "") or "text"
        kind = "group" if operation == "criar_quadro" else next((key for key, label in types.items()
            if anvisa.normalized(raw_kind) in {key, anvisa.normalized(label)}), "")
        if kind not in types:
            raise ValueError("Escolha um tipo de critério disponível.")
        raw_target = anvisa.normalized(data.get("target", ""))
        target = next((key for key, spec in forms.REFERENCES.items()
                       if raw_target in {anvisa.normalized(key), anvisa.normalized(spec[0])}), "")
        items.append({"id": f"c_{uuid4().hex[:8]}", "title": data["title"], "kind": kind, "active": True,
                      "width": 100 if kind == "table" else 50, "required": False,
                      "options": [value.strip() for value in data.get("options", "").split("|") if value.strip()],
                      "default": None, "formula": data.get("formula", ""), "target": target})
    forms.publish(module, items, titles, schema.revision, actor, connection=con)
    return "?pagina=configuracoes&settings_tabs=Formul%C3%A1rios+personalizados"


def apply_record(con, actor, operation, module, data, baseline):
    scope = user_scope(con, actor)
    custom = data.get("custom", {})
    layout = forms.load_from(con, module) if module in forms.MODULES else None
    if layout and layout.revision != baseline.get("revision"):
        raise ValueError("A estrutura do formulário foi modificada. Gere uma nova proposta.")
    if operation == "criar_fabricante":
        duplicate = con.execute("""SELECT 1 FROM manufacturers WHERE lower(name) = lower(?) AND lower(country) = lower(?)""",
                                (data["name"], data["country"])).fetchone()
        if duplicate:
            raise ValueError("Já existe um fabricante com o mesmo nome e país.")
        record = dict(name=data["name"], country=data["country"], identifier="", site=data["site"], contact="", notes="")
        ui.required(record, ("name", "country"))
        route = {"pagina": "produtos", "product_tabs": "Fabricantes"}
    elif operation == "criar_produto":
        lookup = [row for row in con.execute("""SELECT * FROM manufacturers m WHERE NOT EXISTS (
                         SELECT 1 FROM removed_records r WHERE r.entity = 'manufacturers' AND r.record_id = m.id)""")
                  if data["manufacturer"].casefold() in (row["name"].casefold(), row["identifier"].casefold())
                  and data["manufacturer"]]
        risk = anvisa.risk(data["risk_class"])
        if len(lookup) != 1 or not risk or not data["name"]:
            raise ValueError("Informe o nome, classe III ou IV e um fabricante já cadastrado.")
        record = dict(code="", name=data["name"], risk_class=risk, category="", manufacturer_id=lookup[0]["id"],
                      status="Em desenvolvimento", owner=actor.name, notes="")
        if con.execute("SELECT 1 FROM products WHERE lower(name) = lower(?) AND manufacturer_id = ?",
                       (record["name"], record["manufacturer_id"])).fetchone():
            raise ValueError("O produto já está cadastrado para este fabricante.")
        route = {"pagina": "produtos", "product_tabs": "Produtos"}
    elif operation == "criar_projeto":
        record = dict(product_id=product_id(con, data["product"], scope), name=data["name"], objective=data["objective"],
                      status=assistant_local.checked_status(data.get("status", ""), assistant_local.PROJECT_STATUS), owner=actor.name,
                      started=assistant_local.checked_date(data.get("started", ""), "início"),
                      deadline=assistant_local.checked_date(data.get("due", ""), "prazo"))
        ui.required(record, ("name",))
        ui.ordered_dates(record, "started", "deadline", "O prazo não pode anteceder a data de início.")
        route = {"pagina": "projetos", "produto": record["product_id"]}
    elif operation == "criar_evento":
        ident = product_id(con, data["product"], scope) if data["product"] or scope is not None else None
        record = dict(product_id=ident, title=data["title"], due=assistant_local.checked_date(data["due"], "prazo"), owner=actor.name, notes="")
        ui.required(record, ("title", "due"))
        route = {"pagina": "prazos", "deadline_tabs": "Calendário", "dia": record["due"]}
    elif operation in assistant_local.EXTRA:
        record, route = assistant_local.build(con, actor, operation, data, lambda code: product_id(con, code, scope),
                                             lambda number: registered_process(con, number, scope))
    else:
        previous = baseline.get("previous")
        if not previous or previous["process_number"] != data["process"] or data["status"] not in PROCESS_STATUS:
            raise ValueError("Identifique o processo na solicitação original e informe uma situação cadastrada.")
        current = registered_process(con, data["process"], scope)
        expected = {key: previous[key] for key in db.TABLES["processes"]}
        update = expected | {"status": data["status"]}
        ident = db.save_into(con, module, update, current["id"], expected=expected)
        return "?" + urlencode({"pagina": "processos", "processo": ident})
    ident = db.save_into(con, module, record)
    if layout:
        forms.save_values(con, module, ident, forms.Submission(layout.revision, 0, custom, scope))
    if module == "products":
        route["produto"] = ident
    if module == "manufacturers":
        route["fabricante"] = ident
    return "?" + urlencode(route)


def decide(actor, proposal_id, accept, edits=None):
    with db.connect() as con:
        db.lock_write(con, f"assistant_proposal:{proposal_id}")
        row = con.execute("SELECT * FROM assistant_proposals WHERE id = ? AND account_id = ?", (proposal_id, actor.id)).fetchone()
        if not row or row["state"] != "Pendente":
            raise ValueError("A proposta já foi decidida ou não está disponível.")
        conversation = row["conversation_id"]
        ownership(con, actor, conversation)
        operation = row["operation"]
        url = ""
        if accept:
            if not actor.can_edit:
                raise ValueError("Seu perfil não pode confirmar alterações.")
            _, module, labels = OPERATIONS[operation]
            if module in ADMIN_MODULES:
                auth.validate_admin(con, actor)
            initial = json.loads(row["data_json"])
            data = initial | {key: value for key, value in (edits or {}).items() if key in labels or key == "custom"}
            baseline = json.loads(row["baseline_json"])
            url = apply_form(con, actor, operation, data, baseline) if module == "settings" else apply_record(
                con, actor, operation, module, data, baseline)
            state, outcome = "Aplicada", "Gravada no banco"
        else:
            state, outcome = "Cancelada", "Cancelada pela pessoa responsável"
        con.execute("UPDATE assistant_proposals SET state = ?, outcome = ?, record_url = ?, decided_at = ? WHERE id = ?",
                    (state, outcome, url, db.timestamp(), proposal_id))
        event(con, actor, conversation, operation, outcome, row["provider"], proposal_id)
        return url
