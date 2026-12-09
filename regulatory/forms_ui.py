"""Form layout editor and widgets shared by the operational modules."""
from contextlib import nullcontext
from contextvars import ContextVar
from copy import deepcopy
from datetime import date
from pathlib import Path
import re
from urllib.parse import urlencode
from uuid import uuid4

import pandas as pd
import streamlit as st

from regulatory import anvisa, auth, db, form_config as config, lifecycle, page_config, ui

ACTOR = ContextVar("form_actor", default=None)
ORDER = st.components.v2.component(
    "ram_form_order",
    html='<ol aria-label="Ordem dos critérios"></ol>',
    css="""ol{display:grid;gap:.3rem;margin:0;padding:0;list-style:none}
        li{display:flex;gap:.35rem;align-items:center;border:1px solid #cedde5;border-radius:.5rem;padding:.3rem .5rem;cursor:grab}
        span{flex:1;overflow-wrap:anywhere}button{background:white;border:1px solid #bacbd7;color:#143a50;border-radius:4px}
        button:disabled{opacity:.35}""",
    js=Path(__file__).with_name("form_order.js").read_text(),
)


def target_label(labels, key):
    return labels.get(key, key)


def condition_picker(module, key, current=None):
    fields = [name for name in config.CONDITION_FIELDS if name in config.BUILTINS[module]]
    if not fields:
        return None
    existing = current or {}
    selected = st.selectbox("Campo que determina a obrigatoriedade", [None, *fields],
                            index=fields.index(existing["field"]) + 1 if existing.get("field") in fields else 0,
                            format_func=lambda name: config.CONDITION_FIELDS.get(name, "Sem condição"), key=f"{key}_condition_field")
    if selected is None:
        return None
    value = st.text_input("Valor que torna o campo obrigatório", existing.get("value", ""), max_chars=100, key=f"{key}_condition_value")
    return {"field": selected, "value": value.strip()}


def apply_local_edit(item, command):
    words = anvisa.normalized(command)
    quoted = re.findall(r'["“]([^"”]+)["”]', command)
    if "opcional" in words or "obrigatorio" in words:
        item["required"] = "opcional" not in words
        item.pop("required_if", None)
    elif words.startswith(("oculte", "remova", "inative", "mostre", "ative")):
        item["active"] = words.startswith(("mostre", "ative"))
    elif words.startswith("renomeie") and quoted:
        item["title"] = quoted[-1].strip()[:100]
    elif "nova opcao" in words and quoted and item["kind"] in {"choice", "multi", "table"}:
        option = quoted[-1].strip()[:100]
        if option.casefold() not in {value.casefold() for value in item["options"]}:
            item["options"].append(option)
    elif "referencia" in words and quoted and item["kind"] == "reference":
        target = next((key for key, value in config.REFERENCES.items() if anvisa.normalized(value[0]) == anvisa.normalized(quoted[-1])), None)
        if not target:
            raise ValueError("Use o nome de um cadastro de origem entre aspas.")
        item["target"] = target
    else:
        raise ValueError('Use um comando como “Torne opcional”, “Renomeie para "Novo título"” ou “Oculte este campo”.')


def new_item(kind, previous):
    number = len(previous) + 1
    names = {"text": "Novo critério", "section": "Nova seção", "group": "Novo quadro", "table": "Nova tabela",
             "reference": "Nova referência", "calculated": "Novo cálculo", "choice": "Novo atributo"}
    return {"id": f"c_{uuid4().hex[:8]}", "title": f"{names[kind]} {number}", "kind": kind, "active": True,
            "required": False, "width": 100 if kind == "table" else 50,
            "options": ["Coluna"] if kind == "table" else ["Opção"] if kind == "choice" else [],
            "target": "products" if kind == "reference" else "", "default": None,
            "formula": "0" if kind == "calculated" else "", "help": ""}


@st.dialog("Personalizar formulário", width="large")
def editor(module, labels, base_key, actor):
    layout_editor(module, labels, base_key, actor)


def layout_editor(module, labels, base_key, actor, *, inline=False):
    key = f"ram_structure_{base_key}"
    schema = config.structure(module)
    draft = st.session_state.get(key)
    if draft is None:
        draft = page_config.private_draft(actor, f"form:{module}") if inline else None
        if draft is None:
            draft = {"revision": schema.revision, "items": deepcopy(schema.items), "titles": schema.titles.copy(),
                     "rules": deepcopy(schema.rules), "focus": None}
        draft.setdefault("rules", deepcopy(schema.rules))
        st.session_state[key] = draft
    def snapshot():
        return deepcopy({name: draft[name] for name in ("items", "titles", "rules", "focus")})

    def changed(first, second):
        return any(first[name] != second[name] for name in ("items", "titles", "rules"))

    baseline = snapshot()
    tracker = st.session_state.setdefault(f"{key}_changes", {"before": [], "after": [], "last": baseline, "epoch": 0})
    tracker["last"].setdefault("rules", {})
    if changed(baseline, tracker["last"]):
        tracker["before"].append(tracker["last"])
        tracker["before"] = tracker["before"][-30:]
        tracker["after"].clear()
        tracker["last"] = baseline
    if inline:
        def jump(source, destination):
            tracker[destination].append(tracker["last"])
            restored = tracker[source].pop()
            draft.update(deepcopy(restored))
            tracker["last"] = restored
            tracker["epoch"] += 1

        undo, redo, discard = st.columns([1, 1, 2])
        undo.button("Desfazer", key=f"{key}_undo", disabled=not tracker["before"], on_click=jump, args=("before", "after"))
        redo.button("Refazer", key=f"{key}_redo", disabled=not tracker["after"], on_click=jump, args=("after", "before"))
        if discard.button("Reabrir versão publicada", key=f"{key}_fresh"):
            st.session_state.pop(key, None)
            st.session_state.pop(f"{key}_changes", None)
            page_config.save_draft(actor, f"form:{module}", None)
            st.rerun()
    key = f'{key}_v{tracker["epoch"]}'
    items = draft["items"]
    st.subheader(config.MODULES[module])
    st.caption(f'Versão publicada {schema.revision}. As mudanças ficam no rascunho até salvar a configuração.')

    def add(kind):
        item = new_item(kind, items)
        position = next((index for index, entry in enumerate(items) if inline and entry["id"] == draft["focus"]), len(items) - 1)
        items.insert(position + 1, item)
        draft["focus"] = item["id"]

    actions = st.columns(4)
    for col, (kind, label) in zip(actions, (("text", "+ Novo critério"), ("section", "+ Adicionar seção"),
                                          ("group", "+ Adicionar quadro"), ("table", "+ Adicionar tabela"))):
        col.button(label, key=f"{key}_add_{kind}", width="stretch", on_click=add, args=(kind,), disabled=len(items) >= config.LIMIT)
    if inline:
        with st.popover("+ Adicionar ao formulário ou à seção selecionada"):
            for kind, label in (("text", "Campo de preenchimento"), ("section", "Título ou seção"), ("choice", "Atributo com opções"),
                                ("group", "Quadro"), ("table", "Tabela"), ("reference", "Referência"), ("calculated", "Campo calculado")):
                st.button(label, on_click=add, args=(kind,), key=f"{key}_add_menu_{kind}", disabled=len(items) >= config.LIMIT)

    contents, standard, revisions = st.tabs(["Campos e organização", "Títulos dos campos de origem", "Histórico e restauração"])
    with contents:
        if items:
            by_id = {item["id"]: item for item in items}
            selector = f'{key}_selector_{len(items)}'
            selected = st.selectbox("Critério ou seção", list(by_id), index=list(by_id).index(draft["focus"]) if draft["focus"] in by_id else 0,
                                    format_func=lambda ident: by_id[ident]["title"] + (" · Inativo" if not by_id[ident]["active"] else ""),
                                    key=selector)
            draft["focus"] = selected
            item = by_id[selected]
            field_key = f"{key}_{selected}"
            if inline:
                with st.expander("Editar com IA · regras locais"):
                    command = st.text_input("Comando para o campo selecionado", key=f"{field_key}_command")
                    if st.button("Aplicar comando ao rascunho", key=f"{field_key}_apply_command"):
                        try:
                            apply_local_edit(item, command)
                        except ValueError as error:
                            st.error(str(error))
                        else:
                            tracker["epoch"] += 1
                            st.rerun()
            item["title"] = st.text_input("Título", item["title"], max_chars=100, key=f"{field_key}_title").strip()
            if inline:
                item["help"] = st.text_area("Texto explicativo", item.get("help", ""), max_chars=350, key=f"{field_key}_help").strip()
                if item["kind"] == "table" and st.button("+ Adicionar coluna", key=f"{field_key}_column", disabled=len(item["options"]) >= 12):
                    label = next(f"Coluna {i}" for i in range(1, 14) if f"Coluna {i}" not in item["options"])
                    item["options"].append(label)
                    st.session_state.pop(f"{field_key}_options", None)
                    st.rerun()
            item["active"] = st.checkbox("Ativo", item["active"], key=f"{field_key}_active")
            index = items.index(item)
            position = st.number_input("Posição no formulário", 1, len(items), index + 1, key=f"{field_key}_position_{index}")
            if position != items.index(item) + 1:
                items.remove(item)
                items.insert(position - 1, item)
            if item["kind"] not in config.LAYOUTS:
                column, width = st.columns(2)
                options = list(config.TYPES)
                kind = column.selectbox("Tipo de preenchimento", options, index=options.index(item["kind"]), format_func=config.TYPES.get,
                                        key=f"{field_key}_kind")
                item["kind"] = kind
                item["width"] = width.selectbox("Largura", config.WIDTHS, index=config.WIDTHS.index(item["width"]),
                                                format_func=lambda value: f"{value}%", key=f"{field_key}_width")
                item["required"] = kind != "calculated" and st.checkbox("Campo obrigatório", item["required"], key=f"{field_key}_required")
                if inline and kind != "calculated":
                    item["locked"] = st.checkbox("Somente leitura", item.get("locked", False), key=f"{field_key}_locked")
                    if not item["required"]:
                        item["required_if"] = condition_picker(module, field_key, item.get("required_if"))
                    else:
                        item.pop("required_if", None)
                if kind in {"choice", "multi", "table"}:
                    label = "Colunas (uma por linha)" if kind == "table" else "Opções de seleção (uma por linha)"
                    raw = st.text_area(label, "\n".join(item["options"]), key=f"{field_key}_options")
                    item["options"] = [part.strip() for part in raw.splitlines() if part.strip()]
                if kind == "reference":
                    targets = list(config.REFERENCES)
                    saved = db.rows("SELECT COUNT(*) AS total FROM form_values WHERE module=?", (module,))[0]["total"]
                    if saved:
                        st.caption(f'{saved} cadastro(s) têm valores personalizados neste módulo. A publicação impede trocar a origem de referências já usadas.')
                    item["target"] = st.selectbox("Cadastro de origem", targets,
                                                  index=targets.index(item["target"]) if item["target"] in targets else 0,
                                                  format_func=lambda value: config.REFERENCES[value][0], key=f"{field_key}_target")
                    if item.get("display", "label") not in config.reference_displays(item["target"]):
                        item.pop("display", None)
                if kind == "calculated":
                    item["formula"] = st.text_input("Fórmula", item["formula"], max_chars=180, key=f"{field_key}_formula")
                    codes = [f'{other["title"]} = {other["id"]}' for other in items if other["kind"] == "number" and other["active"]]
                    st.caption("Combine constantes e códigos de critérios numéricos com +, -, * e /. " + " · ".join(codes))
                if kind not in {"attachment", "reference", "calculated", "table"}:
                    previous = item["default"]
                    if isinstance(previous, list):
                        previous = "|".join(previous)
                    elif isinstance(previous, bool):
                        previous = "Sim" if previous else "Não"
                    elif previous is None:
                        previous = ""
                    label = "Valor padrão (separe múltiplas opções por |)" if kind == "multi" else "Valor padrão"
                    item["default"] = st.text_input(label, str(previous), max_chars=1000, key=f"{field_key}_default_{kind}") or None
                else:
                    item["default"] = None
            with st.expander("Reorganizar por arraste ou setas", key=f"{key}_order_panel", on_change="rerun"):
                st.caption("Segure um critério e mova-o para a posição desejada. As setas também alteram a ordem.")
                order_key = f"{key}_ordenar"

                def apply_order():
                    order = st.session_state.get(order_key, {}).get("order", [])
                    if len(order) == len(items) and set(order) == set(by_id):
                        items[:] = [by_id[ident] for ident in order]
                        if inline:
                            st.session_state.pop(selector, None)

                ORDER(key=order_key, data={"rows": items}, default={"order": []}, on_order_change=apply_order)
        else:
            st.info("Adicione um critério ou uma seção para personalizar este formulário.")
        with st.expander("Prévia da estrutura"):
            if inline:
                try:
                    config.specification(module, deepcopy(items), draft["titles"].copy(), draft["rules"])
                except ValueError as error:
                    st.info(str(error))
                else:
                    render(module, config.Structure(draft["revision"], items, draft["titles"]), config.Values(0, {}, {}),
                           f"{key}_sample", read_only=True)
                    for entry in items:
                        if entry["active"]:
                            def choose(ident):
                                draft["focus"] = ident
                                st.session_state[selector] = ident

                            st.button(f'Editar {entry["title"]}', on_click=choose, args=(entry["id"],),
                                      key=f'{key}_pick_{entry["id"]}')
            ui.table([{"title": item["title"], "kind": config.TYPES.get(item["kind"], config.LAYOUTS.get(item["kind"])),
                       "required": "Sim" if item["required"] else "Não", "width": f'{item["width"]}%'}
                      for item in items if item["active"]],
                     {"title": "Título", "kind": "Tipo", "required": "Obrigatório", "width": "Largura"},
                     "O formulário ainda usa a estrutura de origem.")
    with standard:
        label_keys = list(labels) or sorted(config.BUILTINS[module])
        field = st.selectbox("Campo de origem", label_keys, format_func=lambda value: target_label(labels, value), key=f"{key}_builtin")
        if field:
            current = draft["titles"].get(field, target_label(labels, field))
            renamed = st.text_input("Título no formulário", current, max_chars=100, key=f"{key}_builtin_{field}").strip()
            if renamed == target_label(labels, field):
                draft["titles"].pop(field, None)
            else:
                draft["titles"][field] = renamed
        st.caption("Os controles de sistema mantêm seus tipos e regras de validação.")
        if inline and module in config.BUILTIN_RULES:
            for field, label in config.BUILTIN_RULES[module].items():
                st.markdown(f"**{label}**")
                rule_key = f"{key}_rule_{field}"
                rule = draft["rules"].get(field, {})
                mandatory = st.checkbox("Obrigatório em todos os cadastros", rule.get("required", False), key=f"{rule_key}_required")
                conditional = condition_picker(module, rule_key, rule.get("required_if")) if not mandatory else None
                if mandatory or conditional:
                    draft["rules"][field] = {"required": mandatory, "required_if": conditional}
                else:
                    draft["rules"].pop(field, None)
    with revisions:
        versions = config.history(module)
        ui.table(versions, {"revision": "Versão", "actor": "Responsável", "changed_at": "Data e hora", "restored_from": "Restaurada de"},
                 "Nenhuma configuração foi publicada.")
        version = st.selectbox("Restaurar a versão", [0, *(item["revision"] for item in versions)],
                               format_func=lambda value: f"Versão {value}" if value else "Estrutura de origem",
                               key=f"{key}_restore_select")
        confirm = st.checkbox("Confirmar restauração", key=f"{key}_restore_approved")
        if st.button("Restaurar configuração anterior", key=f"{key}_restore", disabled=not confirm):
            try:
                if inline:
                    page_config.save_form(module, actor, draft, restore=version)
                else:
                    config.publish(module, [], {}, draft["revision"], actor, restore=version)
            except ValueError as error:
                st.error(str(error))
            else:
                st.session_state.pop(f"ram_structure_{base_key}", None)
                st.session_state.pop(f"ram_structure_{base_key}_changes", None)
                ui.flash("Configuração anterior restaurada como nova versão.")
    save, cancel = st.columns(2)
    if save.button("Publicar alterações do formulário" if inline else "Salvar configuração do formulário", type="primary", key=f"{key}_save"):
        try:
            if inline:
                page_config.save_form(module, actor, draft)
            else:
                config.publish(module, deepcopy(items), draft["titles"], draft["revision"], actor)
        except ValueError as error:
            st.error(str(error))
        else:
            st.session_state.pop(f"ram_structure_{base_key}", None)
            st.session_state.pop(f"ram_structure_{base_key}_changes", None)
            ui.flash("Configuração do formulário salva.")
    if cancel.button("Salvar rascunho do formulário" if inline else "Fechar editor e descartar rascunho", key=f"{key}_close"):
        if inline:
            page_config.save_draft(actor, f"form:{module}", draft)
            st.success("Rascunho privado salvo no banco.")
        else:
            st.session_state.pop(f"ram_structure_{base_key}", None)
            st.session_state.pop(f"ram_structure_{base_key}_changes", None)
            st.rerun()
    if inline and changed(draft, tracker["last"]):
        st.rerun()


def open_editor(module, labels, key):
    if module not in config.MODULES:
        return
    actor = ACTOR.get()
    if ui.SUPERVISOR_MODE.get():
        if labels:
            st.session_state[f"ram_supervisor_labels_{module}"] = labels
        ui.insert_control(module)
        return
    if actor and not actor.can_admin or actor is None and auth.enabled():
        return
    _, action = st.columns([3, 2])
    if action.button("+ Adicionar novo critério", key=f"ram_configure_{key}", width="stretch"):
        editor(module, labels, key, actor)


def render(module, layout, previous, prefix, read_only=False, proposed=None, record_id=None):
    proposed = proposed or {}
    active = [item for item in layout.items if item["active"]]
    ui.bind_fields(module, ((item["id"], item["title"], f'{prefix}_{item["id"]}') for item in active
                            if item["kind"] not in config.LAYOUTS))
    results = {}
    numbers = {}
    for item in active:
        if item["kind"] == "number":
            try:
                numbers[item["id"]] = config.clean_value(item, previous.fields.get(item["id"], item["default"]))
            except ValueError:
                numbers[item["id"]] = None
    links = {}
    for item in active:
        kind, ident = item["kind"], item["id"]
        if kind in config.LAYOUTS:
            continue
        if kind == "reference":
            link = (item["target"], item.get("display", "label"))
            if link not in links:
                links[link] = config.references(link[0], ui.SCOPE.get(), link[1])
    pending = []

    def presentation(item):
        color, align = item.get("color", "padrao"), item.get("alignment", "left")
        if (color, align) == ("padrao", "left"):
            return nullcontext()
        return st.container(key=f'ram_form_style_{color}_{align}_{prefix}_{item["id"]}')

    def draw_widget(item, column):
        ident = item["id"]
        value = previous.fields.get(ident, item["default"])
        if ident in proposed:
            try:
                value = config.clean_value(item, proposed[ident])
            except ValueError:
                column.caption("Confira o valor extraído para " + item["title"] + ".")
        with column, presentation(item):
            new = widget(item, value, f"{prefix}_{ident}", read_only or item.get("locked", False), links, numbers, module, record_id)
        results[ident] = new
        if item["kind"] == "number":
            numbers[ident] = new

    def columns(widths):
        if sum(widths) < 100:
            widths = [*widths, 100 - sum(widths)]
        return st.columns(widths) if len(widths) > 1 else (st.container(),)

    def draw():
        if pending:
            for column, item in zip(columns([item["width"] for item in pending]), pending):
                draw_widget(item, column)
            pending.clear()

    if any("canvas_parent" in item for item in active):
        from regulatory import visual_view

        def branch(nodes):
            for row in visual_view.sections(nodes):
                for column, item in zip(columns([item["style"]["width"] for item in row]), row):
                    with column:
                        extra = ui.h(item.get("help", ""))
                        title = ui.h(item["title"])
                        style = visual_view.presentation(item["style"])
                        if item["kind"] in config.LAYOUTS:
                            with st.container(border=item["kind"] == "group" or item["style"]["border"]):
                                ui.render_html(f'<header class="ram-visual-box" style="{style}"><h3>{title}</h3><p>{extra}</p></header>')
                                branch(item["children"])
                        else:
                            key = f'ram_visual_field_{prefix}_{item["id"]}'
                            field = st.container(key=key, border=item["style"]["border"])
                            if any(item["style"].get(prop) != default for prop, default in
                                   (("color", "default"), ("background", "default"), ("font", "interface"),
                                    ("align", "left"), ("bold", False), ("height", 0), ("size", 0))):
                                selector = ".st-key-" + re.sub(r"[^a-zA-Z0-9_-]", "-", key)
                                ui.render_html(f'<style>{selector}{{{style};border-radius:.6rem}}'
                                               f'{selector} [data-testid="stWidgetLabel"] p'
                                               '{font-family:inherit;font-size:inherit;color:inherit;font-weight:inherit}</style>')
                            draw_widget(item, field)
        branch(visual_view.form_tree(active))
        return config.Submission(layout.revision, previous.revision, results, ui.SCOPE.get())

    for item in active:
        if item["kind"] in config.LAYOUTS:
            draw()
            with presentation(item):
                if ui.SUPERVISOR_MODE.get() and not ui.SUPERVISOR_PREVIEW.get():
                    ui.render_html(f'<h3>{ui.editable_text(module, item["id"], item["title"])}</h3>')
                    ui.insert_control(module, item["id"])
                else:
                    st.subheader(item["title"], divider="gray" if item["kind"] == "group" else False)
                if item.get("help"):
                    st.text(item["help"])
        else:
            if sum(entry["width"] for entry in pending) + item["width"] > 100:
                draw()
            pending.append(item)
    draw()
    return config.Submission(layout.revision, previous.revision, results, ui.SCOPE.get())


def widget(item, value, key, read_only, links, numbers, module, record_id):
    kind = item["kind"]
    label = item["title"] + (" *" if item["required"] else "")
    hint = item.get("help", "")
    if rule := item.get("required_if"):
        hint = (hint + " " if hint else "") + f'Obrigatório quando {config.CONDITION_FIELDS[rule["field"]]} for {rule["value"]}.'
    kwargs = {"key": key, "disabled": read_only, "help": hint or None}
    try:
        value = config.clean_value(item, value)
    except ValueError:
        value = None
    if kind in {"text", "long", "link"}:
        editor = st.text_area if kind == "long" else st.text_input
        return editor(label, value=value or "", max_chars=6000 if kind == "long" else 1000, **kwargs)
    if kind == "number":
        return st.number_input(label, value=value, step=1.0, **kwargs)
    if kind == "date":
        chosen = st.date_input(label, value=date.fromisoformat(value) if value else None, min_value=date(1900, 1, 1),
                               max_value=date(2150, 12, 31), format="DD/MM/YYYY", **kwargs)
        return chosen.isoformat() if chosen else None
    if kind in {"choice", "boolean"}:
        options = item["options"] if kind == "choice" else [True, False]
        return st.selectbox(label, options, index=options.index(value) if value in options else None, placeholder="Selecione",
                            format_func=(lambda flag: "Sim" if flag else "Não") if kind == "boolean" else str, **kwargs)
    if kind == "multi":
        return st.multiselect(label, item["options"], default=value or [], **kwargs)
    if kind == "reference":
        mapping = {row["id"]: row["label"] for row in links[item["target"], item.get("display", "label")]}
        if value and value not in mapping:
            mapping[value] = "Vínculo não acessível"
        identifiers = list(mapping)
        if not identifiers and not read_only:
            st.caption(f'Nenhum cadastro disponível em {config.REFERENCES[item["target"]][0]}. Cadastre a origem ou salve como rascunho.')
        return st.selectbox(label, identifiers, index=identifiers.index(value) if value in mapping else None,
                            format_func=mapping.get, placeholder="Selecione um cadastro", **kwargs)
    if kind == "calculated":
        total = config.calculate(item, numbers)
        st.text_input(label, value=f"{total:g}" if total is not None else "", disabled=True, key=key)
        return None
    if kind == "table":
        frame = pd.DataFrame(value or [], columns=item["options"], dtype=str)
        if ui.SUPERVISOR_MODE.get() and not ui.SUPERVISOR_PREVIEW.get():
            ui.render_html(ui.editable_text(module, item["id"], label))
        else:
            st.caption(label)
        if item.get("help"):
            st.text(item["help"])
        edited = st.data_editor(frame, hide_index=True, num_rows="dynamic", width="stretch", key=key, disabled=read_only)
        return edited.fillna("").astype(str).values.tolist()
    if value and record_id:
        query = urlencode({"module": module, "record": record_id, "criterion": item["id"]})
        st.markdown(f"[Baixar anexo atual](/api/form-attachment?{query})")
    if read_only or auth.production_mode() and not lifecycle.company_uploads_authorized():
        if not read_only:
            st.caption(f"{label} — aguardando a autorização da empresa para anexos.")
        return value
    upload = st.file_uploader(label, type=sorted(config.ATTACHMENT_TYPES), **kwargs)
    return config.Upload(upload.name, upload.getvalue()) if upload else value


def aliases(layout):
    return {item["id"]: item["title"] for item in layout.items
            if item["active"] and not item.get("concealed") and item["kind"] not in {*config.LAYOUTS, "calculated", "reference", "attachment", "table"}}
