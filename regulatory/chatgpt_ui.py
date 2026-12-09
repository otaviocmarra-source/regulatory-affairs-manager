from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

from regulatory import assistant_ui, chatgpt_mcp, ui


def page(user):
    ui.heading("Conectar ChatGPT / IA", "Abra o assistente interno ou conecte o sistema ao ChatGPT.")
    st.link_button("Abrir Assistente Regulatório IA", "?pagina=assistente")
    if user:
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
    with st.expander("Usar a assinatura do ChatGPT dentro do site"):
        st.info("O login com ChatGPT e o uso da assinatura no site dependem de registro e elegibilidade na OpenAI.")
        st.link_button("Consultar requisitos oficiais", "https://developers.openai.com/siwc/request-client-id")
