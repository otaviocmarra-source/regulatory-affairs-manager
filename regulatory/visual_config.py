"""Versioned visual composition of operational pages and forms."""
from copy import deepcopy
import json
import re
from urllib.parse import urlsplit

from regulatory import auth, db, form_config as forms, page_config as pages

# Native controls retain their routes, permissions, and database identifiers.
PANELS = {
    "painel": {"agenda": "Resumo de vencimentos", "metrics": "Indicadores regulatórios",
               "process_chart": "Processos por status", "deadline_list": "Agenda regulatória",
               "portfolio": "Portfólio regulatório"},
    "status_report": {"status_processes": "Processos", "status_requirements": "Exigências",
                      "status_projects": "Projetos", "status_activities": "Atividades"},
}
SECTION_LABELS = {
    "produtos": {"product_identification": "Identificação do dispositivo", "new_manufacturer": "Novo fabricante",
                 "new_holder": "Novo detentor", "anvisa_registration": "Informações do registro ANVISA",
                 "commercial_models": "Modelos e apresentações comerciais", "related_documents": "Documentações relacionadas"},
    "prazos": {"calendar_title": "Calendário regulatório",
               "calendar_description": "Consulte os prazos registrados em exigências, fichas ANVISA, CBPF e atividades."},
    "status_report": {"status_processes": "Processos", "status_requirements": "Exigências",
                      "status_projects": "Projetos", "status_activities": "Atividades"},
}
HEADINGS = {
    "painel": ("Painel regulatório", "Acompanhe a regularização dos dispositivos médicos no Brasil."),
    "produtos": ("Produtos e fabricantes", "Consulte os dispositivos, seus registros e o acompanhamento dos fabricantes."),
    "processos": ("Processos ANVISA", "Acompanhe petições, números de registro e expedientes por produto."),
    "projetos": ("Projetos e atividades", "Planeje entregas, registre pendências e acompanhe responsáveis e vencimentos por produto."),
    "prazos": ("Exigências e prazos", "Gerencie respostas e consulte a agenda de vencimentos regulatórios."),
    "cbpf": ("Certificados CBPF", "Controle a certificação de boas práticas por fabricante, estabelecimento e escopo."),
    "documentos": ("Documentos", "Armazene arquivos por produto e acompanhe o histórico de versões."),
    "dossies": ("Dossiês e checklist", "Estruture capítulos, vincule anexos e registre a revisão de cada item."),
    "comparacao": ("Comparação documental", "Compare fontes do mesmo produto e encaminhe potenciais divergências para revisão."),
    "revisao": ("Revisão técnico-regulatória", "Analise versões, rastreie as evidências e registre o parecer de resolução."),
    "rotulagem": ("Rotulagem e UDI", "Controle apresentações, identificadores e a versão exata da arte revisada."),
    "status_report": ("Status Report", "Acompanhe projetos, petições, exigências, atividades e prazos por produto."),
    "relatorios": ("Relatórios", "Exporte o portfólio, os controles regulatórios e as evidências de revisão."),
}
KINDS = {"section", "group", "row", "heading", "text", "divider", "image", "button", "native"}
CONTAINERS = {"section", "group", "row"}
FORM_TYPES = set(forms.TYPES) | set(forms.LAYOUTS)
WIDTHS = (33, 50, 100)
IDENT = re.compile(r"[a-z][a-z0-9_]{0,52}")
CRITERION = re.compile(r"c_[0-9a-f]{8}")
COLORS = {"default", "azul", "petroleo", "grafite", "branco"}
EMPTY_STYLE = {"width": 100, "height": 0, "gap": 12, "size": 0, "font": "interface",
               "align": "left", "color": "default", "background": "default", "bold": False, "border": False}


CORE_LABELS = {
    "processes": {"product_id": "Produto *", "subject": "Assunto *", "process_number": "Número do processo",
                  "expediente": "Expediente", "registration": "Número do registro", "protocol_date": "Data de protocolo",
                  "registration_expiry": "Vencimento do registro", "status": "Status", "owner": "Responsável", "notes": "Observações"},
    "requirements": {"process_id": "Processo *", "title": "Exigência *", "received": "Recebida em",
                     "due": "Prazo *", "status": "Status", "owner": "Responsável", "notes": "Resposta, protocolo ou observações"},
    "certificates": {"manufacturer_id": "Fabricante *", "identifier": "Número ou referência *",
                     "scope": "Escopo e estabelecimento *", "status": "Status", "issued": "Emissão",
                     "expiry": "Vencimento", "url": "Link oficial", "notes": "Observações"},
    "projects": {"product_id": "Produto *", "name": "Nome do projeto *", "status": "Status", "owner": "Responsável",
                 "started": "Início", "deadline": "Prazo", "objective": "Objetivo regulatório"},
    "activities": {"project_id": "Projeto *", "title": "Atividade ou pendência *", "status": "Status",
                   "due": "Prazo", "owner": "Responsável", "notes": "Observações", "process_id": "Processo vinculado"},
    "calendar_events": {"title": "Título do evento *", "due": "Data do evento *", "product_id": "Produto",
                        "owner": "Responsável", "notes": "Observações"},
    "labels": {"presentation": "Apresentação comercial *", "market": "Mercado *", "udi_di": "UDI-DI",
               "issuer": "Entidade emissora", "udi_pi": "Elementos UDI-PI", "version_id": "Versão da arte",
               "status": "Status", "reviewer": "Responsável pela revisão", "notes": "Observações ou parecer"},
}

def core_labels(module):
    if module == "products":
        from regulatory.anvisa_ui import PRODUCT_LABELS
        return PRODUCT_LABELS
    if module == "manufacturers":
        from regulatory.records_ui import MANUFACTURER_FIELDS
        return {item[0]: item[1] for item in MANUFACTURER_FIELDS}
    return CORE_LABELS.get(module, {})


def seed_layout(route):
    blocks = PANELS.get(route, {"core": "Ferramentas e dados do módulo"})
    return [{"id": f"native_{key}", "kind": "native", "title": title, "children": [],
             "style": {"width": 50 if key in {"process_chart", "deadline_list"} else 100}}
            for key, title in blocks.items()]


def form_tree(structure):
    items = []
    by_id = {}
    current_group = None
    for source in structure.items:
        item = deepcopy(source)
        parent = item.pop("canvas_parent", None)
        if "canvas_style" not in item:
            item["canvas_style"] = {"width": item.get("width", 100)}
        style = item.pop("canvas_style")
        item["style"] = style
        item["hidden"] = item.pop("canvas_hidden", False)
        item["removed"] = item.pop("canvas_removed", False)
        item["children"] = []
        if parent is not None:
            holder = by_id.get(parent)
        elif "canvas_parent" not in source and item["kind"] not in forms.LAYOUTS:
            holder = current_group
        else:
            holder = None
        if holder and holder["kind"] in forms.LAYOUTS:
            holder["children"].append(item)
        else:
            items.append(item)
        by_id[item["id"]] = item
        if item["kind"] in forms.LAYOUTS:
            current_group = item
    return items


def state(con, route):
    active = pages.current(con, route)
    layouts = {module: forms.load_from(con, module) for module in pages.FORM_ROUTES.get(route, ())}
    return {
        "revision": active.revision, "values": {k: v for k, v in active.values.items() if k != "visual"},
        "nodes": deepcopy(active.values.get("visual", {}).get("nodes", seed_layout(route))),
        "forms": {module: {"revision": layout.revision, "nodes": form_tree(layout), "titles": layout.titles,
                           "order": layout.order} for module, layout in layouts.items()},
    }


def safe_style(source):
    source = source if isinstance(source, dict) else {}
    style = EMPTY_STYLE | {key: source[key] for key in EMPTY_STYLE if key in source}
    if style["width"] not in WIDTHS:
        raise ValueError("Escolha uma largura de um terço, metade ou linha inteira.")
    for key, low, high in (("height", 0, 560), ("gap", 0, 40), ("size", 0, 48)):
        if type(style[key]) is not int or not low <= style[key] <= high or (key == "size" and 0 < style[key] < 12):
            raise ValueError("Confira o tamanho, a altura e o espaçamento.")
    if (style["align"] not in ("left", "center", "right") or style["color"] not in COLORS
            or style["background"] not in COLORS or style["font"] not in ("interface", "serif", "mono")
            or type(style["bold"]) is not bool or type(style["border"]) is not bool):
        raise ValueError("Escolha uma opção válida de formatação.")
    return style


def string(value, limit, *, required=False):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError("Confira o título e os limites de tamanho dos textos.")
    return value.strip()


def href(value):
    value = string(value, 1000)
    if not value:
        return ""
    parts = urlsplit(value)
    if not (parts.scheme == "https" and parts.hostname and not parts.username and not parts.password
              or re.fullmatch(r"/\?pagina=[a-z_]+", value)):
        raise ValueError("Use um endereço HTTPS ou um link interno para um módulo.")
    return value


def nodes_for(route, raw_nodes, *, module=None):
    seen = set()
    kinds = FORM_TYPES if module else KINDS
    native = {item["id"] for item in seed_layout(route)}

    def visit(nodes, level=0):
        if not isinstance(nodes, list) or len(nodes) > forms.LIMIT or level > 5:
            raise ValueError("Reduza a quantidade de elementos ou de níveis do quadro.")
        result = []
        for node in nodes:
            if not isinstance(node, dict):
                raise ValueError("A estrutura contém um elemento inválido.")
            ident, kind = node.get("id", ""), node.get("kind", "")
            pattern = CRITERION if module else IDENT
            if (not isinstance(ident, str) or not pattern.fullmatch(ident) or ident in seen
                    or kind not in kinds or len(seen) >= forms.LIMIT):
                raise ValueError("A estrutura contém um elemento desconhecido ou repetido.")
            seen.add(ident)
            built_in = kind == "native"
            if built_in != (ident in native):
                raise ValueError("A identidade de um quadro operacional não pode mudar.")
            controls = {"hidden": bool(node.get("hidden")), "removed": bool(node.get("removed"))}
            if ident == "native_core" and any(controls.values()):
                raise ValueError("O quadro com as ferramentas do módulo deve permanecer disponível.")
            # A protected operational panel also cannot be hidden via its parent.
            children = node.get("children", [])
            if children and kind not in (forms.LAYOUTS if module else CONTAINERS):
                raise ValueError("Arraste elementos para uma seção, linha ou quadro.")
            cleaned_children = visit(children, level + 1) if children else []
            item = {"id": ident, "kind": kind, "title": string(node.get("title", ""), 100, required=True),
                    "style": safe_style(node.get("style")), **controls, "children": cleaned_children}
            if module:
                item |= criterion(node, item)
            else:
                item["text"] = string(node.get("text", ""), 1200)
                item["url"] = href(node.get("url", "")) if kind == "button" else ""
                # Images are scoped to a configuration and never sent to an external host.
                if kind == "image":
                    image = node.get("url", "")
                    if not isinstance(image, str) or len(image) > 95_000 or (
                            image and not re.fullmatch(r"data:image/(?:png|webp|jpeg);base64,[A-Za-z0-9+/=]+", image)):
                        raise ValueError("Selecione uma imagem PNG, JPEG ou WebP com até 69 KB.")
                    item["url"] = image
            result.append(item)
        return result

    result = visit(raw_nodes)
    if not module and "native_core" in native:
        def accessible(nodes):
            return any(not (n["hidden"] or n["removed"]) and
                       (n["id"] == "native_core" or accessible(n["children"])) for n in nodes)
        if not accessible(result):
            raise ValueError("Mantenha as ferramentas do módulo visíveis para continuar.")
    return result


def criterion(node, item):
    kind = item["kind"]
    options = node.get("options", [])
    if not isinstance(options, list) or len(options) > 80:
        raise ValueError("Cadastre até 80 opções.")
    default = node.get("default")
    if not (default is None or isinstance(default, (str, bool, int, float, list))):
        raise ValueError("Confira o valor padrão.")
    target = string(node.get("target", ""), 64)
    display = string(node.get("display", "label"), 64)
    required_if = node.get("required_if")
    if required_if is not None and (not isinstance(required_if, dict) or
                                   not all(isinstance(required_if.get(key), str) for key in ("field", "value"))):
        raise ValueError("Confira a condição do campo.")
    return {"active": bool(node.get("active", True)), "required": bool(node.get("required")),
            "required_if": required_if, "locked": bool(node.get("locked")), "default": default,
            "options": [string(option, 140, required=True) for option in options],
            "target": target if kind == "reference" else "", "display": display if kind == "reference" else "label",
            "help": string(node.get("help", ""), 350), "formula": string(node.get("formula", ""), 300)}


def flatten(nodes, parent="", concealed=False):
    for node in nodes:
        hidden = concealed or node["hidden"] or node["removed"]
        item = {key: value for key, value in node.items() if key not in {"children", "style", "hidden", "removed"}}
        style = node["style"]
        item |= {"width": style["width"], "canvas_parent": parent, "canvas_style": style,
                 "canvas_removed": node["removed"], "canvas_hidden": node["hidden"], "concealed": hidden}
        yield item
        yield from flatten(node["children"], node["id"], hidden or not node["active"])


def clean(route, payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("values"), dict) or not isinstance(payload.get("forms"), dict):
        raise ValueError("A configuração enviada é inválida.")
    nodes = nodes_for(route, payload.get("nodes"))
    values = pages.validate(payload["values"])
    result = {"revision": payload.get("revision"), "nodes": nodes, "values": values, "forms": {}}
    expected = pages.FORM_ROUTES.get(route, ())
    if set(payload["forms"]) != set(expected):
        raise ValueError("Confira os formulários vinculados à página.")
    for module in expected:
        source = payload["forms"][module]
        if not isinstance(source, dict) or not isinstance(source.get("titles"), dict) or not isinstance(source.get("order"), list):
            raise ValueError("A estrutura do formulário é inválida.")
        titles = {key: string(value, 100, required=True) for key, value in source["titles"].items()}
        order = source["order"]
        if (set(titles) - forms.BUILTINS[module] or not all(isinstance(key, str) for key in order)
                or set(order) - forms.BUILTINS[module] or len(order) != len(set(order))):
            raise ValueError("Confira os identificadores dos campos de origem.")
        tree = nodes_for(route, source.get("nodes"), module=module)
        items = list(flatten(tree))
        forms.specification(module, items, titles)
        result["forms"][module] = {"revision": source.get("revision"), "titles": titles, "order": order, "nodes": tree}
    return result


def save(route, actor, payload, *, draft=False, restore=None):
    desired = clean(route, payload) if restore is None else None
    with db.connect() as con:
        db.lock_write(con, f"page_version:{route}")
        auth.validate_admin(con, actor)
        active = state(con, route)
        if payload.get("revision") != active["revision"]:
            raise ValueError("Outra publicação modificou esta página. Reabra a versão atual antes de publicar.")
        if draft:
            for module, form in active["forms"].items():
                if desired["forms"][module]["revision"] != form["revision"]:
                    raise ValueError("Um formulário mudou. Reabra a versão atual antes de salvar.")
            con.execute("""INSERT INTO editor_drafts(account_id,subject,payload,updated_at) VALUES (?,?,?,?)
                           ON CONFLICT(account_id,subject) DO UPDATE SET payload=excluded.payload,updated_at=excluded.updated_at""",
                        (actor.id, f"visual:{route}", json.dumps(desired, ensure_ascii=False), db.timestamp()))
            return
        chosen = pages.current(con, route, restore) if restore is not None else None
        if chosen and (restore < 1 or chosen.revision != restore):
            raise ValueError("Versão indisponível.")
        revisions = {}
        for module, form in active["forms"].items():
            current = forms.load_from(con, module)
            if chosen:
                target = chosen.values.get("visual", {}).get("forms", {}).get(module)
                if target is None or target == current.revision:
                    revisions[module] = current.revision
                    continue
                entries = forms.load_from(con, module, target)
                items, titles, order = entries.items, entries.titles, entries.order
                if (items, titles, entries.rules, order) == (current.items, current.titles, current.rules, current.order):
                    revisions[module] = current.revision
                    continue
            else:
                source = desired["forms"][module]
                if source["revision"] != current.revision:
                    raise ValueError("Um formulário mudou. Reabra a versão atual para publicar.")
                if source == active["forms"][module] or (
                        source["nodes"] == nodes_for(route, active["forms"][module]["nodes"], module=module)
                        and source["titles"] == current.titles and source["order"] == current.order):
                    revisions[module] = current.revision
                    continue
                items, titles, order = list(flatten(source["nodes"])), source["titles"], source["order"]
            revisions[module] = forms.publish(module, items, titles, current.revision, actor, connection=con,
                                              order=order, restore=target if chosen else None)
        if chosen:
            values = chosen.values | {"visual": {"nodes": chosen.values.get("visual", {}).get("nodes", seed_layout(route)),
                                                "forms": revisions}}
        else:
            values = desired["values"] | {"visual": {"nodes": desired["nodes"], "forms": revisions}}
        revision = active["revision"] + 1
        con.execute("""INSERT INTO page_versions(route,revision,content,actor_id,actor_name,changed_at,restored_from)
                       VALUES (?,?,?,?,?,?,?)""",
                    (route, revision, json.dumps(values, ensure_ascii=False), actor.id, actor.name, db.timestamp(), restore))
        con.execute("DELETE FROM editor_drafts WHERE account_id=? AND subject=?", (actor.id, f"visual:{route}"))
        return state(con, route)
