import os
import time

import streamlit as st

from regulatory import auth, db, siwc_web, ui


def sign_in():
    user = auth.resolve_session(st.context.cookies.get(auth.session_cookie_name()))
    if user:
        return user
    _, center, _ = st.columns([1, 1.5, 1])
    with center:
        ui.heading("Regulatory Affairs Manager", "Acesso à área regulatória de dispositivos médicos.", brand=True)
        notice = st.session_state.pop("ram_auth_notice", "")
        if notice:
            st.success(notice)
        if message := siwc_web.STATUS.get(st.query_params.get("siwc", "")):
            st.info(message)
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
            option = st.radio("Acesso", ["Entrar", "Usar convite", "Recuperar senha"], horizontal=True, label_visibility="collapsed")
            if option == "Usar convite":
                invitation_form()
                st.stop()
            if option == "Recuperar senha":
                recovery_form()
                st.stop()
            if st.query_params.get("acesso") == "recusado":
                st.error("Acesso indisponível. Confira as credenciais ou aguarde antes de tentar novamente.")
            page = ui.h(st.query_params.get("pagina", ""))
            ui.render_html(
                '<form class="ram-sign-in" method="post" action="/api/session/login">'
                f'<input type="hidden" name="pagina" value="{page}">'
                '<label for="ram-login-user">Usuário ou e-mail</label>'
                '<input id="ram-login-user" name="usuario" type="text" autocomplete="username" maxlength="100" required>'
                '<label for="ram-login-password">Senha</label>'
                '<input id="ram-login-password" name="senha" type="password" '
                'autocomplete="current-password" maxlength="128" required>'
                '<label class="ram-remember"><input name="manter" type="checkbox" value="1"> Manter conectado</label>'
                '<button type="submit">Entrar</button></form>'
            )
            sign_in_link = ui.chatgpt_sign_in_link()
            if sign_in_link:
                ui.render_html(sign_in_link)
    st.stop()


def sidebar(user):
    with st.sidebar:
        ui.render_html(f'<div class="ram-sidebar-footer ram-sidebar-user"><b>{ui.h(user.name)}</b>'
                       f'<br>{ui.h(user.role)}</div>')
        st.button(ui.page_name("conta"), key="nav_conta", width="stretch", on_click=ui.navigate, args=("conta",))
        if user.can_admin:
            st.button(ui.page_name("configuracoes"), key="nav_configuracoes", width="stretch",
                      on_click=ui.navigate, args=("configuracoes",))
            st.button(ui.page_name("dados"), key="nav_dados", width="stretch", on_click=ui.navigate, args=("dados",))
            st.button(ui.page_name("ia"), key="nav_ia", width="stretch", on_click=ui.navigate, args=("ia",))
            st.button(ui.page_name("acessos"), key="nav_acessos", width="stretch",
                      on_click=ui.navigate, args=("acessos",))
        ui.render_html('<form class="ram-sign-out" method="post" action="/api/session/logout">'
                       f'<button type="submit">{ui.icon("logout")} Sair</button></form>')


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
    create, edit, invite, audit = ui.tab_group(
        ["Criar conta", "Permissões e credenciais", "Convidar colaboradores", "Histórico de contas"],
        key="accounts_tabs",
    )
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
    with invite:
        invite_page(user)
    with audit:
        history = db.rows(
            """SELECT a.action, a.created_at, u.username AS account, actor.username AS actor FROM account_audit a
               LEFT JOIN accounts u ON u.id = a.account_id LEFT JOIN accounts actor ON actor.id = a.actor_id
               ORDER BY a.id DESC LIMIT 200"""
        )
        ui.table(history, {"created_at": "Data", "account": "Conta", "actor": "Responsável", "action": "Ação"})



def invitation_form():
    with st.form("join_invitation", clear_on_submit=True):
        st.subheader("Criar conta com convite")
        code = st.text_input("Código do convite", type="password", max_chars=150).strip()
        username = st.text_input("Usuário ou e-mail", max_chars=100)
        name = st.text_input("Nome completo", max_chars=140)
        password = st.text_input("Senha", type="password", max_chars=128)
        confirm = st.text_input("Repita a senha", type="password", max_chars=128)
        if st.form_submit_button("Aceitar convite", type="primary"):
            try:
                if password != confirm:
                    raise ValueError("As senhas precisam ser iguais.")
                auth.accept_invitation(code, username, name, password)
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.session_state["ram_auth_notice"] = "Convite aceito. Selecione Entrar para acessar sua conta."
                st.rerun()


def recovery_form():
    st.info("Colaboradores podem solicitar uma redefinição ao administrador da organização.")
    if not os.environ.get("RAM_ADMIN_RECOVERY_TOKEN"):
        return
    with st.form("recover_owner", clear_on_submit=True):
        st.subheader("Recuperar conta de administrador")
        code = st.text_input("Código de recuperação do servidor", type="password", max_chars=180).strip()
        username = st.text_input("Usuário de administrador", max_chars=100)
        password = st.text_input("Nova senha", type="password", max_chars=128)
        confirm = st.text_input("Repita a nova senha", type="password", max_chars=128)
        if st.form_submit_button("Recuperar conta", type="primary"):
            try:
                if password != confirm:
                    raise ValueError("As senhas precisam ser iguais.")
                auth.recover_administrator(code, username, password)
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.session_state["ram_auth_notice"] = "Senha redefinida. Selecione Entrar para acessar sua conta."
                st.rerun()


def invite_page(user):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    products = {row["id"]: f'{row["code"]} · {row["name"]}' for row in ui.product_list()}
    st.caption("O código pode ser usado uma vez e expira em 48 horas. Compartilhe-o por um canal privado com o colaborador.")
    with st.form("issue_invitation", clear_on_submit=True):
        username = st.text_input("Usuário ou e-mail do colaborador *", max_chars=100)
        role = st.selectbox("Perfil do convite", list(reversed(auth.ROLES)))
        scope = st.multiselect("Produtos incluídos no convite", products, format_func=lambda ident: products[ident])
        if st.form_submit_button("Gerar convite", type="primary"):
            try:
                code = auth.create_invitation(user, username, role, scope)
                st.session_state["new_invitation"] = code
            except ValueError as exc:
                st.error(str(exc))
    if code := st.session_state.pop("new_invitation", ""):
        st.success("Convite gerado. Envie o código e o endereço do aplicativo ao colaborador.")
        st.code(code, language=None)
    invited = db.rows("SELECT id, username, role, expires_at, accepted_at, revoked_at FROM invitations ORDER BY id DESC")
    now = int(time.time())
    for item in invited:
        item["expiry"] = datetime.fromtimestamp(item["expires_at"], ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M")
        item["state"] = (
            "Aceito" if item["accepted_at"] else "Revogado" if item["revoked_at"] else
            "Expirado" if item["expires_at"] <= now else "Pendente"
        )
    ui.table(invited, {"username": "Usuário", "role": "Perfil", "expiry": "Validade", "state": "Situação"})
    pending = [item for item in invited if item["state"] == "Pendente"]
    if pending:
        selected = ui.record_picker("Convite para revogar", pending, lambda row: row["username"], "invite_to_revoke")
        if st.button("Revogar convite"):
            auth.revoke_invitation(user, selected["id"])
            ui.flash("Convite revogado.")
