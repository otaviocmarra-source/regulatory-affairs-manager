from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

from regulatory import assistant_ui, budget, chatgpt_mcp, siwc, siwc_web, ui


def identity(user):
    st.subheader("Entrar com sua conta ChatGPT")
    if message := siwc_web.STATUS.get(st.query_params.get("siwc", "")):
        st.info(message)
    settings = siwc.client()
    if not settings:
        st.info("O login oficial aguarda um cliente OAuth habilitado pela OpenAI para o site.")
        if user.can_admin:
            st.link_button("Solicitar acesso à OpenAI", siwc.TRIAL_URL)
            st.link_button("Abrir OAuth apps", siwc.OAUTH_APPS_URL)
        return
    linked = siwc.link_info(user, settings)
    if not linked:
        st.caption("Autentique-se na OpenAI e confirme o vínculo com o cadastro que você está usando agora.")
        ui.render_html(ui.chatgpt_sign_in_link())
        return
    st.text("Identidade vinculada" + (f' · {linked["email"]}' if linked["email"] else ""))
    if not budget.inference_allowed():
        st.caption(budget.BLOCKED)
    elif not settings.plan_enabled:
        st.caption("A identidade foi vinculada. O uso da assinatura no site ainda precisa de habilitação separada da OpenAI.")
    elif linked["plan"]:
        st.success("O uso do plano foi autorizado. Confira os modelos e limites no Assistente Regulatório.")
        ui.render_html('<form class="ram-siwc-form" action="/auth/openai/disconnect" method="post">'
                       '<button type="submit" name="action" value="plan">Remover acesso à assinatura</button></form>')
    else:
        st.link_button("Gerenciar plano e créditos no ChatGPT", siwc.PLAN_SETTINGS_URL)
        ui.render_html('<form class="ram-siwc-form" action="/auth/openai/plan" method="post">'
                       '<label><input type="checkbox" name="credits_off" value="yes" required> '
                       'Confirmei nas configurações do ChatGPT que este aplicativo não pode usar créditos adicionais.</label>'
                       '<button type="submit">Autorizar uso da assinatura</button></form>')
    ui.render_html('<form class="ram-siwc-form" action="/auth/openai/disconnect" method="post">'
                   '<button type="submit" name="action" value="identity">Desvincular conta ChatGPT</button></form>')


def page(user):
    ui.heading("Conectar ChatGPT / IA", "Abra o assistente interno ou conecte o sistema ao ChatGPT.")
    st.link_button("Abrir Assistente Regulatório IA", "?pagina=assistente")
    if user:
        identity(user)
        with st.expander("Orçamento e provedores de IA"):
            assistant_ui.connection(user)
    st.subheader("Conector do Regulatory Affairs Manager no ChatGPT")
    if not user or not chatgpt_mcp.enabled():
        st.info("A conexão requer uma conta individual e um endereço habilitado para o conector.")
        return

    grants = chatgpt_mcp.current_grants(user)
    state = "Conectado" if grants else "Aguardando autorização no ChatGPT"
    st.markdown(f"**Status** — {state}")
    st.text(f"Conta no Regulatory Affairs Manager — {user.name}")
    st.text("Permissão — Consulta de produtos e prazos no seu escopo")
    st.caption("Limite de 60 consultas por hora. O modelo é selecionado no ChatGPT. A conexão não usa uma chave de API do site.")

    with st.expander("Instalar o conector no ChatGPT", expanded=not grants):
        st.code(chatgpt_mcp.resource(), language=None)
        st.markdown(
            "1. Abra **Plugins do ChatGPT** e selecione **+ → Add custom MCP server**.\n"
            "2. Informe o nome **Regulatory Affairs Manager**, escolha conexão pública e cole o endereço acima.\n"
            "3. Use OAuth com registro dinâmico quando a interface solicitar autenticação.\n"
            "4. Após criar e selecionar o conector, faça uma consulta e autorize o acesso na tela do sistema."
        )
        st.link_button("Abrir Plugins do ChatGPT", "https://chatgpt.com/plugins")
    if grants:
        with st.expander("Gerenciar conexões"):
            for grant in grants:
                ident = grant["id"]
                expires = datetime.fromtimestamp(grant["expires_at"], ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y")
                if st.button(f"Desconectar acesso {ident} · Válido até {expires}", key=f"chatgpt_revoke_{ident}"):
                    chatgpt_mcp.revoke(user, ident)
                    ui.flash("Conexão revogada.")
