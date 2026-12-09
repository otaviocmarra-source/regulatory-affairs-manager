"""Form layout editor and widgets shared by the operational modules."""
from contextvars import ContextVar
from copy import deepcopy
from datetime import date
from pathlib import Path
from urllib.parse import urlencode
from uuid import uuid4

import pandas as pd
import streamlit as st

from regulatory import auth, db, form_config as config, lifecycle, ui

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


def new_item(kind, previous):
    number = len(previous) + 1
    names = {"text": "Novo critério", "section": "Nova seção", "group": "Novo quadro", "table": "Nova tabela"}
    return {"id": f"c_{uuid4().hex[:8]}", "title": f"{names[kind]} {number}", "kind": kind, "active": True,
            "required": False, "width": 100 if kind == "table" else 50, "options": ["Coluna"] if kind == "table" else [],
            "target": "", "default": None, "formula": ""}


@st.dialog("Personalizar formulário", width="large")
def editor(module, labels, base_key, actor):
    key = f"ram_structure_{base_key}"
    schema = config.structure(module)
    draft = st.session_state.get(key)
    if draft is None:
        draft = {"revision": schema.revision, "items": deepcopy(schema.items), "titles": schema.titles.copy(), "focus": None}
        st.session_state[key] = draft
    items = draft["items"]
    st.subheader(config.MODULES[module])
    st.caption(f'Versão publicada {schema.revision}. As mudanças ficam no rascunho até salvar a configuração.')

    def add(kind):
        item = new_item(kind, items)
        items.append(item)
        draft["focus"] = item["id"]

    actions = st.columns(4)
    for col, (kind, label) in zip(actions, (("text", "+ Novo critério"), ("section", "+ Adicionar seção"),
                                          ("group", "+ Adicionar quadro"), ("table", "+ Adicionar tabela"))):
        col.button(label, key=f"{key}_add_{kind}", width="stretch", on_click=add, args=(kind,), disabled=len(items) >= config.LIMIT)

    contents, standard, revisions = st.tabs(["Campos e organização", "Títulos dos campos de origem", "Histórico e restauração"])
    with contents:
        if items:
            by_id = {item["id"]: item for item in items}
            selected = st.selectbox("Critério ou seção", list(by_id), index=list(by_id).index(draft["focus"]) if draft["focus"] in by_id else 0,
                                    format_func=lambda ident: by_id[ident]["title"] + (" · Inativo" if not by_id[ident]["active"] else ""),
                                    key=f'{key}_selector_{len(items)}')
            draft["focus"] = selected
            item = by_id[selected]
            field_key = f"{key}_{selected}"
            item["title"] = st.text_input("Título", item["title"], max_chars=100, key=f"{field_key}_title").strip()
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
                if kind in {"choice", "multi", "table"}:
                    label = "Colunas (uma por linha)" if kind == "table" else "Opções de seleção (uma por linha)"
                    raw = st.text_area(label, "\n".join(item["options"]), key=f"{field_key}_options")
                    item["options"] = [part.strip() for part in raw.splitlines() if part.strip()]
                if kind == "reference":
                    targets = list(config.REFERENCES)
                    item["target"] = st.selectbox("Cadastro de origem", targets,
                                                  index=targets.index(item["target"]) if item["target"] in targets else 0,
                                                  format_func=lambda value: config.REFERENCES[value][0], key=f"{field_key}_target")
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

                ORDER(key=order_key, data={"rows": items}, default={"order": []}, on_order_change=apply_order)
        else:
            st.info("Adicione um critério ou uma seção para personalizar este formulário.")
        with st.expander("Prévia da estrutura"):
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
                config.publish(module, [], {}, draft["revision"], actor, restore=version)
            except ValueError as error:
                st.error(str(error))
            else:
                st.session_state.pop(key, None)
                ui.flash("Configuração anterior restaurada como nova versão.")
    save, cancel = st.columns(2)
    if save.button("Salvar configuração do formulário", type="primary", key=f"{key}_save"):
        try:
            config.publish(module, deepcopy(items), draft["titles"], draft["revision"], actor)
        except ValueError as error:
            st.error(str(error))
        else:
            st.session_state.pop(key, None)
            ui.flash("Configuração do formulário salva.")
    if cancel.button("Fechar editor e descartar rascunho", key=f"{key}_close"):
        st.session_state.pop(key, None)
        st.rerun()


def open_editor(module, labels, key):
    if module not in config.MODULES:
        return
    actor = ACTOR.get()
    if actor and not actor.can_admin or actor is None and auth.enabled():
        return
    _, action = st.columns([3, 2])
    if action.button("+ Adicionar novo critério", key=f"ram_configure_{key}", width="stretch"):
        editor(module, labels, key, actor)


def render(module, layout, previous, prefix, read_only=False, proposed=None, record_id=None):
    proposed = proposed or {}
    active = [item for item in layout.items if item["active"]]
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
        if kind == "reference" and item["target"] not in links:
            links[item["target"]] = config.references(item["target"], ui.SCOPE.get())
    pending = []

    def draw():
        if not pending:
            return
        sizes = [item["width"] for item in pending]
        if sum(sizes) < 100:
            sizes.append(100 - sum(sizes))
        for column, item in zip(st.columns(sizes) if len(sizes) > 1 else (st.container(),), pending):
            ident = item["id"]
            value = previous.fields.get(ident, item["default"])
            if ident in proposed:
                try:
                    value = config.clean_value(item, proposed[ident])
                except ValueError:
                    column.caption("Confira o valor extraído para " + item["title"] + ".")
            with column:
                new = widget(item, value, f"{prefix}_{ident}", read_only, links, numbers, module, record_id)
            results[ident] = new
            if item["kind"] == "number":
                numbers[ident] = new
        pending.clear()

    for item in active:
        if item["kind"] in config.LAYOUTS:
            draw()
            st.subheader(item["title"], divider="gray" if item["kind"] == "group" else False)
        else:
            if sum(entry["width"] for entry in pending) + item["width"] > 100:
                draw()
            pending.append(item)
    draw()
    return config.Submission(layout.revision, previous.revision, results, ui.SCOPE.get())


def widget(item, value, key, read_only, links, numbers, module, record_id):
    kind = item["kind"]
    label = item["title"] + (" *" if item["required"] else "")
    kwargs = {"key": key, "disabled": read_only}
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
        mapping = {row["id"]: row["label"] for row in links[item["target"]]}
        if value and value not in mapping:
            mapping[value] = "Vínculo não acessível"
        identifiers = list(mapping)
        return st.selectbox(label, identifiers, index=identifiers.index(value) if value in mapping else None,
                            format_func=mapping.get, placeholder="Selecione um cadastro", **kwargs)
    if kind == "calculated":
        total = config.calculate(item, numbers)
        st.text_input(label, value=f"{total:g}" if total is not None else "", disabled=True, key=key)
        return None
    if kind == "table":
        frame = pd.DataFrame(value or [], columns=item["options"], dtype=str)
        st.caption(label)
        edited = st.data_editor(frame, hide_index=True, num_rows="dynamic", width="stretch", **kwargs)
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
            if item["active"] and item["kind"] not in {*config.LAYOUTS, "calculated", "reference", "attachment", "table"}}
