import logging

import streamlit as st
from starlette.routing import Route

from regulatory import chatgpt_mcp, session_routes, siwc_web, visual_routes
from regulatory.tracking import routes as tracking_routes

def show_script_error(error):
    logging.getLogger(__name__).error("Falha ao executar o aplicativo", exc_info=error)
    st.error("Não foi possível concluir esta operação. Volte ao painel e tente novamente.")
    return True


app = st.App(
    "regulatory/dashboard_app.py",
    on_script_error=show_script_error,
    routes=[
        *tracking_routes.ROUTES,
        Route("/modo-supervisor", visual_routes.editor),
        Route("/modo-supervisor/assets/{name}", visual_routes.asset),
        Route("/api/supervisor/layout", visual_routes.configuration, methods=["GET", "POST"]),
        Route("/api/session/login", session_routes.login, methods=["POST"]),
        Route("/api/form-attachment", session_routes.form_attachment),
        Route("/api/session/logout", session_routes.logout, methods=["POST"]),
        Route("/auth/openai", siwc_web.start),
        Route("/auth/openai/callback", siwc_web.callback),
        Route("/auth/openai/link", siwc_web.link, methods=["POST"]),
        Route("/auth/openai/plan", siwc_web.plan, methods=["POST"]),
        Route("/auth/openai/disconnect", siwc_web.disconnect, methods=["POST"]),
        Route("/mcp", chatgpt_mcp.mcp, methods=["GET", "POST", "DELETE"]),
        Route("/.well-known/oauth-protected-resource", chatgpt_mcp.resource_metadata),
        Route("/.well-known/oauth-protected-resource/mcp", chatgpt_mcp.resource_metadata),
        Route("/.well-known/oauth-authorization-server", chatgpt_mcp.auth_metadata),
        Route("/oauth/register", chatgpt_mcp.register, methods=["POST"]),
        Route("/oauth/authorize", chatgpt_mcp.authorize, methods=["GET", "POST"]),
        Route("/oauth/token", chatgpt_mcp.token_endpoint, methods=["POST"]),
    ],
)
