import os
import time

import streamlit as st

from regulatory import auth, db, ui


def sign_in():
    user = auth.resolve_session(st.session_state.get("ram_auth"))
    if user:
        st.session_state["ram_auth"]["last"] = time.time()
        return user
    st.session_state.pop("ram_auth", None)
    _, center, _ = st.columns([1, 1.5, 1])
    with center:
        ui.heading("Regulatory Affairs Manager", "Acesso à área regulatória de dispositivos médicos.")
        notice = st.session_state.pop("ram_auth_notice", "")
        if notice:
            st.success(notice)
        if auth.needs_setup():
            if not os.environ.get("RAM_SETUP_TOKEN"):
                st.info("A conta inicial será criada pelo administrador da implantação.")
                st.stop()
            with st.form("create_owner", clear_on_submit=True):
                st.subheader("Criar o primeiro administrador")
                token = st.text_input("Código de configuração", type="password", max_chars=256)
                username = st.text_input("Usuário ou e-mail", max_chars=100)
                name = st.text_input("Nome completo", max_chars=140)
                password = st.text_input("Senha", type="password", max_chars=128)
                confirm = st.text_input("Repita a senha", type="password", max_chars=128)
                if st.form_submit_button("Criar conta", type="primary"):
                    try:
                        if password != confirm:
                            raise ValueError("As senhas precisam ser iguais.")
                        auth.bootstrap(token, username, name, password)
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        st.session_state["ram_auth_notice"] = "Conta criada. Entre com seu usuário e senha."
                        st.rerun()
        else:
            with st.form("sign_in", clear_on_submit=True):
                username = st.text_input("Usuário ou e-mail", max_chars=100)
                password = st.text_input("Senha", type="password", max_chars=128)
                if st.form_submit_button("Entrar", type="primary", width="stretch"):
                    account = auth.authenticate(username, password)
                    if not account:
                        st.error("Acesso indisponível. Confira as credenciais ou aguarde antes de tentar novamente.")
                    else:
                        st.session_state["ram_auth"] = auth.begin_session(account)
                        st.rerun()
    st.stop()


def sign_out():
    st.session_state.clear()
    st.rerun()


def sidebar(user):
    with st.sidebar:
        ui.render_html(f'<div class="ram-sidebar-footer"><b>{ui.h(user.name)}</b><br>{ui.h(user.role)}</div>')
        st.button("Minha conta", icon=":material/person:", width="stretch", on_click=ui.navigate, args=("conta",))
        if user.can_admin:
            st.button("Administração de dados", icon=":material/database:", width="stretch", on_click=ui.navigate, args=("dados",))
            st.button("Configurar IA", icon=":material/smart_toy:", width="stretch", on_click=ui.navigate, args=("ia",))
            st.button("Gerenciar acessos", icon=":material/admin_panel_settings:", width="stretch",
                      on_click=ui.navigate, args=("acessos",))
        if st.button("Sair", icon=":material/logout:", width="stretch"):
            sign_out()


def account(user):
    ui.heading("Minha conta", f"{user.name} · {user.role}")
    with st.form("own_password", clear_on_submit=True):
        current = st.text_input("Senha atual", type="password", max_chars=128)
        new = st.text_input("Nova senha", type="password", max_chars=128)
        confirm = st.text_input("Repita a nova senha", type="password", max_chars=128)
        if st.form_submit_button("Alterar senha", type="primary"):
            try:
                if new != confirm:
                    raise ValueError("As senhas precisam ser iguais.")
                auth.change_password(user, current, new)
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.session_state.clear()
                st.session_state["ram_auth_notice"] = "Senha alterada. Entre novamente."
                st.rerun()


def administration(user):
    if not user.can_admin:
        st.error("A administração de contas requer o perfil Administrador.")
        return
    ui.heading("Gerenciar acessos", "Cadastre contas individuais, atribua perfis e autorize o acesso por produto.")
    accounts = db.rows("SELECT id, username, display_name, role, active FROM accounts ORDER BY username")
    ui.table(accounts, {"username": "Usuário", "display_name": "Nome", "role": "Perfil", "active": "Conta ativa"})
    create, edit, audit = st.tabs(["Criar conta", "Permissões e credenciais", "Histórico de contas"], key="accounts_tabs", on_change="rerun")
    with create:
        with st.form("create_account", clear_on_submit=True):
            username = st.text_input("Usuário ou e-mail *", max_chars=100)
            name = st.text_input("Nome *", max_chars=140)
            password = st.text_input("Senha inicial *", type="password", max_chars=128)
            role = st.selectbox("Perfil", list(reversed(auth.ROLES)))
            if st.form_submit_button("Criar conta", type="primary"):
                try:
                    auth.add_account(user, username, name, password, role)
                except ValueError as exc:
                    st.error(str(exc))
                except db.INTEGRITY_ERRORS:
                    st.error("Esse usuário já está cadastrado.")
                else:
                    ui.flash("Conta criada.")
    with edit:
        selected = ui.record_picker("Usuário", accounts, lambda row: row["username"], "perm_user")
        targets = {row["id"]: f'{row["code"]} · {row["name"]}' for row in ui.product_list()}
        grants = auth.product_grants(selected["id"])
        with st.form(f'perm_form_{selected["id"]}'):
            role = ui.select_value("Perfil", list(auth.ROLES), selected, "role")
            active = st.checkbox("Conta ativa", value=bool(selected["active"]))
            assigned = st.multiselect("Produtos autorizados para perfis sem administração", targets,
                                      default=[ident for ident in grants if ident in targets],
                                      format_func=lambda ident: targets[ident])
            if st.form_submit_button("Salvar acesso", type="primary"):
                try:
                    auth.update_account(user, selected["id"], role, active, assigned)
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    ui.flash("Acesso atualizado.")
        if selected["id"] != user.id:
            with st.form(f'reset_form_{selected["id"]}', clear_on_submit=True):
                password = st.text_input("Nova senha inicial", type="password", max_chars=128)
                if st.form_submit_button("Redefinir senha"):
                    try:
                        auth.reset_password(user, selected["id"], password)
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        ui.flash("Senha redefinida. As sessões anteriores foram encerradas.")
    with audit:
        history = db.rows(
            """SELECT a.action, a.created_at, u.username AS account, actor.username AS actor FROM account_audit a
               LEFT JOIN accounts u ON u.id = a.account_id LEFT JOIN accounts actor ON actor.id = a.actor_id
               ORDER BY a.id DESC LIMIT 200"""
        )
        ui.table(history, {"created_at": "Data", "account": "Conta", "actor": "Responsável", "action": "Ação"})
