"""Supervisor ribbon and properties for elements selected on the current page."""
from copy import deepcopy
from pathlib import Path
import re
from urllib.parse import urlencode

import streamlit as st

from regulatory import anvisa_ui, assistant_local, db, form_config as forms, forms_ui, page_config as config, records_ui, ui


BOARD = st.components.v2.component(
    "ram_supervisor_board", html='<ol class="board" aria-label="Formulário editável"></ol>',
    js=Path(__file__).with_name("supervisor_board.js").read_text(encoding="utf-8"),
    css=""".board {display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:.55rem;margin:0;padding:.15rem;list-style:none}
      .tile {display:flex;min-width:0;gap:.3rem;align-items:center;padding:.35rem;border:1px solid #bad1dc;border-radius:.55rem;
        color:#18384d;background:#fff;cursor:grab}.tile.selected {outline:2px solid #08796d}.tile.inactive {opacity:.65}
      button{color:inherit;font:inherit;cursor:pointer}.actions{display:flex;gap:.2rem}.actions button{background:#eef5f8;border:1px solid #bad1dc;border-radius:.25rem}
      button:disabled{opacity:.3;cursor:default}.pick{display:grid;flex:1;min-width:0;gap:.2rem;padding:.4rem;text-align:left;
        background:none;border:0;overflow-wrap:anywhere}.pick:hover{text-decoration:underline}small{font-size:.74rem;color:#456578}
      @media(max-width:680px){.tile{grid-column:1/-1!important}}""",
)
PAGE_FIELDS = {"title": "Título da página", "subtitle": "Subtítulo da página", "menu": "Nome no menu"}
LAYOUT_FIELDS = {"color": ("Cor do título", config.COLORS), "density": ("Espaçamento", config.DENSITIES),
                 "alignment": ("Alinhamento", config.ALIGNMENTS), "width": ("Largura da apresentação", config.WIDTHS)}
INSERTIONS = {"text": "Campo de preenchimento", "section": "Seção ou título", "choice": "Atributo com opções", "group": "Quadro",
              "table": "Tabela", "reference": "Referência", "calculated": "Campo calculado"}


def open_page(actor, route):
    with db.connect() as con:
        active = config.current(con, route)
    saved = config.private_draft(actor, f"page:{route}")
    if saved:
        saved["values"] = config.page_values(saved["values"])
    return saved or {"revision": active.revision, "values": active.values}


def open_form(actor, module):
    active = forms.structure(module)
    saved = config.private_draft(actor, f"form:{module}")
    if saved:
        return {"rules": active.rules, "order": active.order} | saved
    return {"revision": active.revision, "items": active.items, "titles": active.titles, "rules": active.rules, "order": active.order}


def current_session(actor, route):
    key = f"ram_supervisor_{actor.id}_{route}"
    if key not in st.session_state:
        st.session_state[key] = {"target": ("page", "", ""), "scopes": {}, "view": "", "epoch": 0}
    return st.session_state[key]


def subject(route, area):
    return f"page:{route}" if area == "page" else f"form:{area}"


def workspace(state, actor, route, area):
    if area not in state["scopes"]:
        draft = open_page(actor, route) if area == "page" else open_form(actor, area)
        undo, redo = draft.pop("_undo", []), draft.pop("_redo", [])
        state["scopes"][area] = {"draft": draft, "undo": undo, "redo": redo}
    return state["scopes"][area]


def save_workspace(actor, route, area, scope):
    config.save_draft(actor, subject(route, area), scope["draft"] | {"_undo": scope["undo"], "_redo": scope["redo"]})


def apply_change(scope, new):
    if new == scope["draft"]:
        return False
    scope["undo"].append(scope["draft"])
    scope["undo"] = scope["undo"][-30:]
    scope["redo"].clear()
    scope["draft"] = new
    return True


def switch_target(state, area, element="", label="", view="properties"):
    state["target"] = (area, element, label)
    state["view"] = view
    state["epoch"] += 1


def pick_event(event, state, modules):
    if not isinstance(event, dict):
        return
    module, field, label = (event.get(key) for key in ("module", "field", "label"))
    if not all(isinstance(value, str) for value in (module, field, label)):
        return
    page_target = field in PAGE_FIELDS or re.fullmatch(r"section:[a-z][a-z0-9_]{0,52}", field)
    insertion = field == "add" or re.fullmatch(r"add:c_[0-9a-f]{8}", field)
    if (module == "page" and page_target) or (module in modules and (field in forms.BUILTINS[module]
                                            or insertion or re.fullmatch(r"c_[0-9a-f]{8}", field))):
        target = field.split(":", 1)[1] if field.startswith("add:") else field
        switch_target(state, module, target, label[:350], "add" if insertion else "properties")


def source_label(route, area, field):
    if label := (ui.EDIT_METADATA.get() or {}).get((area, field)):
        return label
    if area == "page":
        return ui.page_name(route) if field in {"title", "menu"} else ""
    defaults = {"products": anvisa_ui.PRODUCT_LABELS,
                "manufacturers": {item[0]: item[1] for item in records_ui.MANUFACTURER_FIELDS}}
    names = st.session_state.get(f"ram_supervisor_labels_{area}", defaults.get(area, {}))
    return names.get(field, "")


def page_properties(draft, element, label, key):
    values = draft["values"]
    if element == "format":
        for name, (title, choices) in LAYOUT_FIELDS.items():
            values[name] = st.selectbox(title, list(choices), index=list(choices).index(values[name]),
                                        format_func=choices.get, key=f"{key}_{name}")
        return
    if element.startswith("section:"):
        ident = element.split(":", 1)[1]
        title = st.text_area("Texto da seção", value=values["sections"].get(ident, label), max_chars=350, key=f"{key}_section")
        values["sections"][ident] = title.strip()
        return
    name = element or "title"
    editor = st.text_area if name == "subtitle" else st.text_input
    values[name] = editor(PAGE_FIELDS[name], value=values[name] or label, max_chars={"menu": 64, "title": 100, "subtitle": 350}[name],
                          key=f"{key}_{name}").strip()


def editable_item(draft, element):
    return next((item for item in draft["items"] if item["id"] == element), None)


def form_properties(draft, module, element, label, key):
    if element in forms.BUILTINS[module]:
        title = st.text_input("Rótulo do campo", value=draft["titles"].get(element, label), max_chars=100, key=f"{key}_title")
        if title.strip() != draft["titles"].get(element, label):
            draft["titles"][element] = title.strip()
        if element in forms.BUILTIN_RULES.get(module, {}):
            rule = draft["rules"].get(element, {})
            required = st.checkbox("Obrigatório em todos os cadastros", rule.get("required", False), key=f"{key}_always")
            condition = forms_ui.condition_picker(module, key, rule.get("required_if")) if not required else None
            if required or condition:
                draft["rules"][element] = {"required": required, "required_if": condition}
            else:
                draft["rules"].pop(element, None)
        else:
            st.caption("O campo de origem mantém o tipo e as regras de integridade do cadastro.")
        return True
    item = editable_item(draft, element)
    if item is None:
        st.info("Selecione um campo ou quadro no formulário, ou insira um elemento.")
        return False
    item["title"] = st.text_input("Título do elemento", value=item["title"], max_chars=100, key=f"{key}_title").strip()
    item["help"] = st.text_area("Texto explicativo", value=item.get("help", ""), max_chars=350, key=f"{key}_text").strip()
    item["active"] = st.checkbox("Visível", value=item["active"], key=f"{key}_active")
    with st.expander("Formatação do elemento"):
        for setting, title, choices in (("color", "Cor do rótulo", forms.FIELD_COLORS), ("alignment", "Alinhamento do rótulo", forms.FIELD_ALIGNMENTS)):
            options = list(choices)
            item[setting] = st.selectbox(title, options, index=options.index(item.get(setting, options[0])),
                                         format_func=choices.get, key=f"{key}_{setting}")
    if item["kind"] in forms.LAYOUTS:
        types = list(forms.LAYOUTS)
        item["kind"] = st.selectbox("Tipo de agrupamento", types, index=types.index(item["kind"]),
                                    format_func=forms.LAYOUTS.get, key=f"{key}_group")
        return True
    types = list(forms.TYPES)
    first, second = st.columns(2)
    kind = item["kind"] = first.selectbox("Tipo de preenchimento", types, index=types.index(item["kind"]),
                                          format_func=forms.TYPES.get, key=f"{key}_type")
    item["width"] = second.selectbox("Largura do campo", forms.WIDTHS, index=forms.WIDTHS.index(item["width"]),
                                     format_func=lambda value: f"{value}%", key=f"{key}_width")
    old_form = draft["items"]
    if kind == "calculated":
        item["formula"] = st.text_input("Fórmula", value=item["formula"], max_chars=180, key=f"{key}_formula")
        codes = [f'{other["title"]} = {other["id"]}' for other in old_form if other["active"] and other["kind"] == "number"]
        if codes:
            st.caption("Campos numéricos · " + " · ".join(codes))
        item.update(required=False, locked=False, required_if=None)
    else:
        item["required"] = first.checkbox("Campo obrigatório", item["required"], key=f"{key}_required")
        item["locked"] = second.checkbox("Somente leitura", item.get("locked", False), key=f"{key}_locked")
        item["required_if"] = forms_ui.condition_picker(module, key, item.get("required_if")) if not item["required"] else None
    if kind in {"choice", "multi", "table"}:
        title = "Colunas da tabela" if kind == "table" else "Opções de seleção"
        raw = st.text_area(title, value="\n".join(item["options"]), help="Uma opção ou coluna por linha.", key=f"{key}_options_{kind}")
        item["options"] = [part.strip() for part in raw.splitlines() if part.strip()]
    if kind == "reference":
        origins = list(forms.REFERENCES)
        target = item["target"] if item["target"] in origins else origins[0]
        item["target"] = st.selectbox("Cadastro de origem", origins, index=origins.index(target),
                                      format_func=lambda value: forms.REFERENCES[value][0], key=f"{key}_target")
        displays = forms.reference_displays(item["target"])
        old_display = item.get("display", "label")
        item["display"] = st.selectbox("Informação exibida", list(displays), index=list(displays).index(old_display) if old_display in displays else 0,
                                       format_func=lambda value: displays[value][0], key=f"{key}_display_{item['target']}")
        st.caption("A origem só pode mudar se não houver vínculos salvos para o campo. A informação exibida acompanha o cadastro de origem.")
    if kind in {"attachment", "reference", "calculated", "table"}:
        item["default"] = None
    else:
        value = item["default"]
        display = "|".join(value) if isinstance(value, list) else ("Sim" if value else "Não") if isinstance(value, bool) else str(value) if value is not None else ""
        item["default"] = st.text_input("Valor padrão", value=display, max_chars=1000, key=f"{key}_default_{kind}") or None
    return True


def properties(state, scope, area, field, label, key, persist):
    candidate = deepcopy(scope["draft"])
    with st.container(border=True):
        can_apply = True
        if area == "page":
            page_properties(candidate, field, label, key)
        else:
            can_apply = form_properties(candidate, area, field, label, key)
        if can_apply and st.button("Aplicar ao rascunho", type="primary", key=f"{key}_apply"):
            if apply_change(scope, candidate):
                persist()
                state["epoch"] += 1
                ui.flash("Alteração aplicada ao rascunho privado.")


def insert(state, actor, route, module, kind):
    scope = workspace(state, actor, route, module)
    draft = deepcopy(scope["draft"])
    items = draft["items"]
    if len(items) >= forms.LIMIT:
        raise ValueError("O formulário atingiu o limite de elementos.")
    element = forms_ui.new_item(kind, items)
    before = state["target"][1]
    position = next((index + 1 for index, item in enumerate(items) if item["id"] == before), len(items))
    items.insert(position, element)
    apply_change(scope, draft)
    save_workspace(actor, route, module, scope)
    switch_target(state, module, element["id"], element["title"])


def organize(state, scope, module, key, persist):
    draft = scope["draft"]
    base = module in forms.CORE_REORDERABLE and st.radio("Elementos para movimentar", ("Campos adicionais", "Campos de origem"),
                                                           horizontal=True, key=f"{key}_ordering_set") == "Campos de origem"
    if base:
        labels = st.session_state.get(f"ram_supervisor_labels_{module}", {})
        fields = tuple(labels) or db.TABLES[module]
        order = list(dict.fromkeys([*draft["order"], *fields]))
        items = [{"id": field, "title": draft["titles"].get(field, labels.get(field, field)), "active": True,
                  "kind": "text", "width": 50} for field in order]
    else:
        items = draft["items"]
    if not items:
        st.info("Use Inserir para acrescentar o primeiro elemento ao formulário.")
        return
    rows = [{"id": item["id"], "title": item["title"], "active": item["active"],
             "units": 6 if item["kind"] in forms.LAYOUTS else {33: 2, 50: 3, 100: 6}[item["width"]],
             "detail": ("Campo de origem" if base else (forms.TYPES | forms.LAYOUTS)[item["kind"]]) + (" · Inativo" if not item["active"] else "")}
            for item in items]
    board_key = f"{key}_board"
    by_id = {item["id"]: item for item in items}

    def moved():
        event = st.session_state.get(board_key, {}).get("action")
        if not isinstance(event, dict):
            return
        selected = event.get("select")
        if isinstance(selected, str) and selected in by_id:
            switch_target(state, module, selected, by_id[selected]["title"])
        order = event.get("move")
        if isinstance(order, list) and len(order) == len(items) and all(isinstance(value, str) for value in order) and set(order) == set(by_id):
            changes = {"order": order} if base else {"items": [by_id[ident] for ident in order]}
            if apply_change(scope, draft | changes):
                persist()

    BOARD(key=board_key, data={"items": rows, "selected": state["target"][1]}, default={"action": None}, on_action_change=moved)


def preview(draft, area, key):
    if area == "page":
        return
    items = deepcopy(draft["items"])
    try:
        forms.specification(area, items, draft["titles"], draft["rules"])
    except ValueError as error:
        st.info(str(error))
    else:
        with st.container(border=True):
            st.subheader(f"Prévia · {forms.MODULES[area]}")
            forms_ui.render(area, forms.Structure(draft["revision"], items, draft["titles"], draft["rules"]),
                            forms.Values(0, {}, {}), f"{key}_sample", read_only=True)


def publish(state, actor, route, area, scope, restore=None):
    draft = scope["draft"]
    try:
        if area == "page":
            config.publish(route, draft["revision"], draft["values"], actor, restore=restore)
        else:
            config.save_form(area, actor, draft, restore=restore)
    except ValueError as error:
        st.error(str(error))
    else:
        state["scopes"].pop(area, None)
        state["view"] = ""
        ui.flash("Versão anterior restaurada." if restore is not None else "Alterações publicadas para os usuários autorizados.")


def local_command(state, scope, area, field, key, persist):
    task = st.text_input("Comando local para o elemento", key=f"{key}_command",
                         placeholder='Renomeie para "Novo título" ou torne este campo opcional')
    if st.button("Aplicar comando ao rascunho", key=f"{key}_apply_command"):
        draft = deepcopy(scope["draft"])
        try:
            if area == "page":
                changes = assistant_local.labeled(task, {"title": "Título", "subtitle": "Subtítulo", "menu": "Nome no menu"})
                if not changes:
                    raise ValueError('Use um rótulo como “Título: Texto da página”.')
                draft["values"].update(changes)
                config.validate(draft["values"])
            else:
                item = editable_item(draft, field)
                if item is None:
                    raise ValueError("Selecione um campo personalizado antes de usar o comando.")
                forms_ui.apply_local_edit(item, task)
        except ValueError as error:
            st.error(str(error))
        else:
            if apply_change(scope, draft):
                persist()
            state["epoch"] += 1
            st.rerun()


def prepare(route, actor):
    modules = config.FORM_ROUTES.get(route, ())
    state = current_session(actor, route)
    requested = tuple(st.query_params.get(param, "") for param in ("objeto", "elemento"))
    if requested != state.get("query"):
        state["query"] = requested
        module, selection = requested
        pick_event({"module": module, "field": selection, "label": source_label(route, module, selection)}, state, modules)
    ui.SUPERVISOR_PREVIEW.set(state["view"] in {"preview", "records"})
    if state["view"] != "records":
        ui.SUPERVISOR_PAGE_DRAFT.set(workspace(state, actor, route, "page")["draft"]["values"])


def render(route, actor):
    modules = config.FORM_ROUTES.get(route, ())
    state = current_session(actor, route)
    area, field, label = state["target"]
    scope = workspace(state, actor, route, area)
    view = state["view"]
    key = f'ram_mode_{actor.id}_{route}_{state["epoch"]}'

    def persist():
        save_workspace(actor, route, area, scope)

    with st.container(key="ram_supervisor_bar"):
        st.markdown("**Modo Supervisor**")
        tools = st.columns(5)
        with tools[0].popover("Editar"):
            for field_name, title in PAGE_FIELDS.items():
                fallback = ui.page_name(route) if field_name == "menu" else ""
                st.button(title, key=f"{key}_edit_{field_name}", on_click=switch_target, args=(state, "page", field_name, fallback))
            for module in modules:
                st.button(forms.MODULES[module], key=f"{key}_form_{module}", on_click=switch_target, args=(state, module, "", "", "organize"))
        with tools[1].popover("Inserir", disabled=not modules):
            module = st.selectbox("Inserir no formulário", modules, index=modules.index(area) if area in modules else 0,
                                  format_func=forms.MODULES.get, key=f"{key}_module") if modules else None
            for kind, description in INSERTIONS.items():
                if st.button(description, key=f"{key}_new_{kind}", disabled=module is None):
                    try:
                        insert(state, actor, route, module, kind)
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        st.rerun()
        tools[2].button("Formatação", key=f"{key}_format", on_click=switch_target, args=(state, "page", "format"))
        tools[3].button("Movimentar", key=f"{key}_move", disabled=not modules, on_click=switch_target,
                        args=(state, area if area in modules else modules[0] if modules else "page", field, label, "organize"))
        tools[4].button("Referências", key=f"{key}_references", disabled=not modules, on_click=switch_target,
                        args=(state, area if area in modules else modules[0] if modules else "page", "", "", "references"))
        actions = st.columns(5)
        for col, direction, other, title in ((actions[0], "undo", "redo", "Desfazer"), (actions[1], "redo", "undo", "Refazer")):
            if col.button(title, key=f"{key}_{direction}", disabled=not scope[direction]):
                scope[other].append(scope["draft"])
                scope["draft"] = scope[direction].pop()
                persist()
                state["epoch"] += 1
                st.rerun()
        actions[2].button("Prévia" if view != "preview" else "Fechar prévia", key=f"{key}_preview", on_click=switch_target,
                          args=(state, area, field, label, "" if view == "preview" else "preview"))
        if actions[3].button("Salvar rascunho", key=f"{key}_save"):
            persist()
            st.success("Rascunho privado salvo no banco.")
        if actions[4].button("Publicar", key=f"{key}_publish", type="primary"):
            publish(state, actor, route, area, scope)
        final = st.columns(4)
        with final[0].popover("Versões"):
            history = config.history(route) if area == "page" else forms.history(area)
            rows = {row["revision"]: row for row in history}
            chosen = st.selectbox("Restaurar versão", [0, *rows], format_func=lambda value: "Versão original" if not value
                                  else f'Versão {value} · {rows[value]["changed_at"][:10]}', key=f"{key}_restore_version")
            confirmed = st.checkbox("Confirmar restauração", key=f"{key}_restore_confirmed")
            if st.button("Restaurar", disabled=not confirmed, key=f"{key}_restore"):
                publish(state, actor, route, area, scope, restore=chosen)
            if st.button("Reabrir versão publicada", key=f"{key}_reset"):
                config.save_draft(actor, subject(route, area), None)
                state["scopes"].pop(area, None)
                state["epoch"] += 1
                st.rerun()
        final[1].button("Editar com IA local", key=f"{key}_assist", on_click=switch_target, args=(state, area, field, label, "command"))
        final[2].button("Editar cadastros", key=f"{key}_record", on_click=switch_target, args=(state, area, field, label, "records"))
        params = st.query_params.to_dict()
        for name in ("editar", "objeto", "elemento", "rotulo"):
            params.pop(name, None)
        final[3].link_button("Sair do modo", "?" + urlencode(params))
        st.caption(f'Publicação selecionada · {"Apresentação da página" if area == "page" else forms.MODULES[area]} · Versão {scope["draft"]["revision"]}')
        if view == "properties":
            properties(state, scope, area, field, source_label(route, area, field) or label, key, persist)
        elif view == "command":
            local_command(state, scope, area, field, key, persist)
        elif view == "organize" and area in modules:
            organize(state, scope, area, key, persist)
        elif view == "references" and area in modules:
            choices = {item["id"]: item["title"] for item in scope["draft"]["items"] if item["kind"] == "reference"}
            selected = st.selectbox("Campo de referência", list(choices), format_func=choices.get, key=f"{key}_link")
            if selected:
                properties(state, scope, area, selected, choices[selected], key, persist)
            else:
                st.info("Use Inserir → Referência para criar um vínculo nesse formulário.")
        elif view == "add" and area in modules:
            for kind, title in INSERTIONS.items():
                if st.button(title, key=f"{key}_inline_new_{kind}"):
                    try:
                        insert(state, actor, route, area, kind)
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        st.rerun()
        elif view == "preview":
            preview(scope["draft"], area, key)
        else:
            st.caption("Selecione um lápis na página. Para mexer nos dados cadastrados, use os controles normais do registro.")
