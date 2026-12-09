import logging
from pathlib import Path

import psycopg
import streamlit as st

from regulatory import accounts_ui, ai, assistant_ui, auth, chatgpt_ui, communications_ui, db, documents_ui, forms_ui
from regulatory import lifecycle_ui, page_editor_ui, projects_ui, records_ui, review_ui, supervisor_ui, training_ui, ui, visual_view

st.set_page_config(page_title="Regulatory Affairs Manager", page_icon="⚕️",
                   layout="wide", initial_sidebar_state="auto")
interface_script = Path(__file__).with_name("interface.js").read_text(encoding="utf-8")
st.html(
    f'<style>{ui.STYLE}</style><script>{interface_script}</script>',
    unsafe_allow_javascript=True,
)


@st.cache_resource
def initialize():
    db.initialize()
    return True


if not auth.cloud_configured():
    st.error("O aplicativo aguarda a configuração do banco compartilhado com conexão criptografada.")
    st.stop()
try:
    initialize()
    if auth.production_mode() and db.rows("SELECT value FROM settings WHERE key = 'initialized'")[0]["value"].startswith("demo"):
        st.error("A produção precisa de um banco separado dos dados de demonstração.")
        st.stop()
except psycopg.Error as error:
    logging.getLogger(__name__).error("Falha ao iniciar o banco PostgreSQL. SQLSTATE %s", error.sqlstate)
    st.error("O banco compartilhado está temporariamente indisponível.")
    st.stop()

user = accounts_ui.sign_in() if auth.enabled() else None
if user and st.query_params.get("legado") != "1":
    st.html('<a href="/acompanhamento" target="_self">Abrir acompanhamento regulatório</a>'
            '<script>location.replace("/acompanhamento")</script>', unsafe_allow_javascript=True)
    st.stop()
forms_ui.ACTOR.set(user)
ui.set_scope(None if user is None or user.can_admin else auth.product_grants(user.id))
can_edit = user is None or user.can_edit
can_review = user is None or user.can_review
admin = user is None or user.can_admin
name = user.name if user else ""
route = ui.navigation(user)
if user:
    accounts_ui.sidebar(user)
else:
    with st.sidebar:
        st.button("Configurações do Sistema", key="nav_configuracoes", width="stretch", on_click=ui.navigate, args=("configuracoes",))
        st.button("Administração de dados", key="nav_dados", width="stretch", on_click=ui.navigate, args=("dados",))
        st.button("Configurar IA", key="nav_ia", width="stretch", on_click=ui.navigate, args=("ia",))
notice = st.session_state.pop("ram_flash", "")
if notice:
    st.success(notice)

if route in {"dados", "ia", "acessos", "configuracoes", "supervisor"} and not admin:
    ui.heading("Acesso restrito", "Esta área requer permissão de administração.")
    st.stop()

ui.SUPERVISOR_PREVIEW.set(False)
ui.SUPERVISOR_PAGE_DRAFT.set(None)
ui.EDIT_METADATA.set(None)
edit_tools = None
if ui.SUPERVISOR_MODE.get():
    ui.EDIT_METADATA.set({})
    page_editor_ui.prepare(route, user)
    edit_tools = st.container()
    st.divider()
ui.HEADING_OVERRIDE.set(ui.PAGE_NAMES.get().get(route, {}))

def render_page():
    if route == "painel":
        ui.dashboard(can_edit)
    elif route == "produtos":
        records_ui.products(can_edit, admin, name)
    elif route == "processos":
        records_ui.processes(can_edit)
    elif route == "projetos":
        projects_ui.page(can_edit)
    elif route == "prazos":
        records_ui.requirements(can_edit)
    elif route == "supervisor" and user:
        supervisor_ui.page(user)
    elif route == "configuracoes":
        records_ui.settings()
    elif route == "chatgpt":
        chatgpt_ui.page(user)
    elif route == "assistente":
        assistant_ui.page(user)
    elif route == "documentos":
        documents_ui.documents(can_edit, name)
    elif route == "dossies":
        documents_ui.dossiers(can_edit, can_review, name)
    elif route == "comparacao":
        documents_ui.comparison(can_edit or can_review, can_review, name)
    elif route == "revisao":
        review_ui.page(can_edit or can_review, can_review, user)
    elif route == "comunicacao":
        communications_ui.page(can_edit, can_review, user)
    elif route == "dados" and admin:
        lifecycle_ui.administration(user)
    elif route == "ia" and admin:
        ai.administration()
    elif route == "rotulagem":
        records_ui.labels(can_edit, can_review, name)
    elif route == "cbpf":
        records_ui.certificates(admin)
    elif route == "legislacao":
        records_ui.laws(admin)
    elif route == "conta" and user:
        accounts_ui.account(user)
    elif route == "acessos" and user:
        accounts_ui.administration(user)
    elif route == "ajuda":
        training_ui.page(user)
    elif route in {"relatorios", "status_report"}:
        from regulatory import reports_ui
        if route == "status_report":
            reports_ui.status_report()
        else:
            reports_ui.page()


visual_view.page(route, render_page)

if edit_tools is not None:
    with edit_tools:
        page_editor_ui.render(route, user)
