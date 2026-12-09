import logging

import streamlit as st
from starlette.routing import Route

from regulatory import session_routes

def show_script_error(error):
    logging.getLogger(__name__).error("Falha ao executar o aplicativo", exc_info=error)
    st.error("Não foi possível concluir esta operação. Volte ao painel e tente novamente.")
    return True


app = st.App(
    "regulatory/dashboard_app.py",
    on_script_error=show_script_error,
    routes=[
        Route("/api/session/login", session_routes.login, methods=["POST"]),
        Route("/api/session/logout", session_routes.logout, methods=["POST"]),
    ],
)
