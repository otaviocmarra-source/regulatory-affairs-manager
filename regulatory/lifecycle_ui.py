import streamlit as st

from regulatory import db, lifecycle, ui


def removal(entity, records, description, *, actor="", formatter=None):
    if not records:
        return
    with st.expander(description):
        current = ui.record_picker("Registro para exclusão", records, formatter or (lambda row: row["name"]),
                                   f"remove_picker_{entity}")
        with st.form(f'remove_{entity}_{current["id"]}'):
            who = st.text_input("Responsável *", actor, disabled=bool(actor), max_chars=140)
            reason = st.text_area("Motivo da exclusão *", max_chars=1000)
            confirmed = st.checkbox("Confirmo a exclusão deste registro")
            if st.form_submit_button("Excluir registro", type="primary"):
                try:
                    if not confirmed:
                        raise ValueError("Confirme a exclusão.")
                    message = lifecycle.remove(entity, current["id"], who, reason)
                except ValueError as exc:
                    st.error(str(exc))
                except db.INTEGRITY_ERRORS:
                    st.error("O registro recebeu um novo vínculo durante a operação. Tente novamente.")
                else:
                    ui.flash(message)


def administration(user):
    ui.heading("Administração de dados", "Identifique o ambiente, controle o recebimento de arquivos reais e consulte exclusões.")
    sample_count = db.rows("SELECT COUNT(*) AS total FROM demo_records")[0]["total"]
    mode = db.rows("SELECT value FROM settings WHERE key = 'initialized'")[0]["value"]
    if mode == "demo":
        with st.expander("Limpar apenas os exemplos instalados"):
            st.caption(f"{sample_count} registros de exemplo identificados.")
            st.text("O sistema protege registros editados e bloqueia a limpeza se um registro posterior depender dos exemplos.")
            with st.form("purge_examples"):
                phrase = st.text_input("Para confirmar, digite EXCLUIR EXEMPLOS", max_chars=30)
                if st.form_submit_button("Excluir exemplos", type="primary"):
                    try:
                        if phrase != "EXCLUIR EXEMPLOS":
                            raise ValueError("Digite a frase de confirmação exibida.")
                        removed = lifecycle.purge_demo()
                    except ValueError as exc:
                        st.error(str(exc))
                    except db.INTEGRITY_ERRORS:
                        st.error("Há registros com vínculos aos exemplos. A operação foi revertida e todos os dados foram mantidos.")
                    else:
                        ui.flash(f"{removed} registros de demonstração excluídos. Estrutura e referências mantidas.")
    if mode == "local" and user:
        enabled = lifecycle.company_uploads_authorized()
        with st.form("company_uploads"):
            st.caption("A habilitação pressupõe autorização da sua empresa e vale para os usuários desta instalação.")
            deploy = st.checkbox("Esta instalação está autorizada pela empresa a receber documentos reais", enabled)
            if st.form_submit_button("Salvar autorização", type="primary"):
                lifecycle.authorize_company_uploads(deploy, user)
                ui.flash("Autorização do ambiente atualizada.")
    records = db.rows("SELECT * FROM removed_records ORDER BY removed_at DESC LIMIT 200")
    if records:
        ui.table(records, {"entity": "Tipo", "record_id": "ID", "actor": "Responsável", "reason": "Motivo", "removed_at": "Data"})
        hidden = []
        for entity in ("products", "manufacturers", "versions"):
            names = "filename" if entity == "versions" else "name"
            hidden.extend(db.rows(
                f"""SELECT rm.*, original.{names} AS name FROM removed_records rm
                    JOIN {entity} original ON original.id = rm.record_id WHERE rm.entity = ?""", (entity,)
            ))
        if hidden:
            with st.expander("Restaurar registro retirado de uso"):
                mapping = {(row["entity"], row["record_id"]): row for row in hidden}
                key = st.selectbox("Registro arquivado", list(mapping),
                                   format_func=lambda ident: f'{lifecycle.ARCHIVABLE[ident[0]]} · {mapping[ident]["name"]}')
                if st.button("Restaurar registro"):
                    try:
                        lifecycle.restore(*key)
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        ui.flash("Registro restaurado.")
