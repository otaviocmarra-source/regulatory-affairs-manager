"""Administrative editing from the current page."""
from urllib.parse import urlencode

import streamlit as st

from regulatory import anvisa_ui, assistant_local, db, form_config, forms_ui, page_config as config, records_ui, ui


PRESENTATION_FIELDS = {
    "title": "Título", "subtitle": "Subtítulo", "menu": "Nome no menu", "color": "Cor", "density": "Espaçamento",
    "alignment": "Alinhamento", "width": "Largura",
}


def appearance(route, actor):
    key = f"page_editor_{actor.id}_{route}"
    with db.connect() as con:
        current = config.current(con, route)
    draft = st.session_state.get(key)
    if draft is None:
        draft = config.private_draft(actor, f"page:{route}") or {"revision": current.revision, "values": current.values}
        st.session_state[key] = draft
    values = draft["values"]
    undo_key = f"{key}_undo_state"
    edits_state = st.session_state.setdefault(undo_key, {"history": [], "redo": [], "current": values.copy()})

    def step(source, target):
        edits_state[target].append(edits_state["current"])
        previous = edits_state[source].pop()
        values.update(previous)
        edits_state["current"] = previous
        for name, value in previous.items():
            st.session_state[f"{key}_{name}"] = value

    undo, redo = st.columns(2)
    undo.button("Desfazer apresentação", key=f"{key}_undo", disabled=not edits_state["history"],
                on_click=step, args=("history", "redo"))
    redo.button("Refazer apresentação", key=f"{key}_redo", disabled=not edits_state["redo"],
                on_click=step, args=("redo", "history"))
    if draft["revision"] != current.revision:
        st.warning("A versão publicada mudou. Reabra a página no editor antes de publicar.")
        if st.button("Reabrir apresentação publicada", key=f"{key}_reopen"):
            st.session_state.pop(key, None)
            st.session_state.pop(undo_key, None)
            config.save_draft(actor, f"page:{route}", None)
            st.rerun()
    with st.expander("Editar com IA · interpretação local"):
        command = st.text_area("Comando de apresentação", placeholder="Título: Controle de produtos\nSubtítulo: Acompanhe o portfólio", key=f"{key}_command")
        if st.button("Interpretar comando local", key=f"{key}_interpret"):
            edits = assistant_local.labeled(command, {name: PRESENTATION_FIELDS[name] for name in ("title", "subtitle", "menu")})
            if edits:
                values.update(edits)
                for name, value in edits.items():
                    st.session_state[f"{key}_{name}"] = value
                config.save_draft(actor, f"page:{route}", draft)
                st.success("Comando aplicado ao rascunho. Confira a prévia antes de publicar.")
            else:
                st.info("Digite uma linha com Título, Subtítulo ou Nome no menu, seguida do valor desejado.")
    with st.container(border=True):
        default_title = ui.NAV[route][0]
        for name, bound in (("title", 100), ("menu", 64), ("subtitle", 350)):
            editor = st.text_area if name == "subtitle" else st.text_input
            values[name] = editor(PRESENTATION_FIELDS[name], value=values[name], max_chars=bound,
                                  placeholder=default_title if name != "subtitle" else "Mantém o subtítulo original",
                                  key=f"{key}_{name}").strip()
        with st.expander("Formatação"):
            columns = st.columns(2)
            for index, (name, options) in enumerate((("color", config.COLORS), ("density", config.DENSITIES),
                                                     ("alignment", config.ALIGNMENTS), ("width", config.WIDTHS))):
                values[name] = columns[index % 2].selectbox(PRESENTATION_FIELDS[name], list(options),
                    index=list(options).index(values[name]), format_func=options.get, key=f"{key}_{name}")
        with st.expander("Visualizar prévia"):
            ui.preview_heading(default_title, "Subtítulo original da página", values)
            st.text(f'Nome no menu · {values["menu"] or default_title}')
    save, publish = st.columns(2)
    if save.button("Salvar rascunho da página", key=f"{key}_save"):
        config.save_draft(actor, f"page:{route}", draft)
        st.success("Rascunho privado salvo no banco.")
    if publish.button("Publicar alterações da página", key=f"{key}_publish", type="primary"):
        try:
            config.publish(route, draft["revision"], values, actor)
        except ValueError as error:
            st.error(str(error))
        else:
            st.session_state.pop(key, None)
            st.session_state.pop(undo_key, None)
            ui.flash("Apresentação publicada.")
    with st.expander("Restaurar versão anterior da página"):
        versions = config.history(route)
        ui.table(versions, {"revision": "Versão", "actor_name": "Responsável", "changed_at": "Publicação", "restored_from": "Restaurada de"})
        choice = st.selectbox("Versão da página", [0, *(item["revision"] for item in versions)],
                              format_func=lambda value: f"Versão {value}" if value else "Apresentação original", key=f"{key}_version")
        confirm = st.checkbox("Confirmar restauração da página", key=f"{key}_confirmed")
        if st.button("Restaurar apresentação", disabled=not confirm, key=f"{key}_restore"):
            try:
                config.publish(route, draft["revision"], {}, actor, restore=choice)
            except ValueError as error:
                st.error(str(error))
            else:
                st.session_state.pop(key, None)
                st.session_state.pop(undo_key, None)
                for name in config.DEFAULT:
                    st.session_state.pop(f"{key}_{name}", None)
                ui.flash("Apresentação restaurada como nova versão.")
    if values != edits_state["current"]:
        edits_state["history"].append(edits_state["current"])
        edits_state["history"] = edits_state["history"][-30:]
        edits_state["redo"].clear()
        edits_state["current"] = values.copy()
        st.rerun()


def render(route, actor):
    params = st.query_params.to_dict()
    params.pop("editar", None)
    st.subheader("Modo de Edição Administrativa")
    st.caption("As configurações são publicadas para os usuários autorizados. Dados, identificadores e vínculos dos registros são preservados.")
    st.link_button("Sair do modo de edição", "?" + urlencode(params))
    modules = config.FORM_ROUTES.get(route, ())
    if not modules:
        appearance(route, actor)
        return
    presentation, structure = ui.tab_group(["Apresentação da página", "Campos e organização do formulário"], key="page_editor_tab")
    if presentation.open:
        with presentation:
            appearance(route, actor)
    if structure.open:
        with structure:
            module = st.selectbox("Formulário desta página", modules, format_func=form_config.MODULES.get, key=f"page_editor_form_{route}")
            labels = {"products": anvisa_ui.PRODUCT_LABELS,
                  "manufacturers": {field[0]: field[1] for field in records_ui.MANUFACTURER_FIELDS}}.get(module, {})
            forms_ui.layout_editor(module, labels, f"page_{actor.id}_{route}_{module}", actor, inline=True)
