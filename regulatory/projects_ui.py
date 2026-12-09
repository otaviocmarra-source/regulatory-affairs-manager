import streamlit as st

from regulatory import db, ui
from regulatory.records_ui import field, record_form

PROJECT_STATUS = ["Em planejamento", "Em andamento", "Suspenso", "Concluído", "Arquivado"]
ACTIVITY_STATUS = ["Pendente", "Em andamento", "Aguardando terceiros", "Concluída", "Cancelada"]


def page(can_edit):
    ui.heading("Projetos e atividades", "Planeje entregas, registre pendências e acompanhe responsáveis e vencimentos por produto.")
    product = ui.product_picker("projects_product")
    if not product:
        return
    projects = db.rows("SELECT * FROM projects WHERE product_id = ? ORDER BY id DESC", (product["id"],))
    projects_tab, activities_tab = st.tabs(["Projetos regulatórios", "Atividades e pendências"], key="project_tabs", on_change="rerun")
    with projects_tab:
        ui.table(projects, {"name": "Projeto", "status": "Status", "owner": "Responsável", "started": "Início",
                            "deadline": "Prazo", "objective": "Objetivo"}, "Nenhum projeto deste produto.")
        if can_edit:
            with st.expander("Cadastrar ou editar projeto", expanded=not projects):
                current = ui.edit_picker(projects, lambda row: row["name"], f'project_edit_{product["id"]}')
                record_form("projects", current | {"product_id": product["id"]}, (
                    field("product_id", "Produto *", "fk", ([product], lambda row: row["name"])),
                    field("name", "Nome do projeto *"), field("status", "Status", "select", PROJECT_STATUS),
                    field("owner", "Responsável"), field("started", "Início", "date"), field("deadline", "Prazo", "date"),
                    field("objective", "Objetivo regulatório", "area"),
                ), f'project_{product["id"]}', ("name", "product_id"), lambda r: ui.ordered_dates(
                    r, "started", "deadline", "O prazo não pode anteceder a data de início."
                ))
    with activities_tab:
        if not projects:
            st.info("Cadastre um projeto para organizar atividades e pendências.")
            return
        project = ui.record_picker("Projeto", projects, lambda row: row["name"], f'activity_project_{product["id"]}')
        activities = db.rows("SELECT * FROM activities WHERE project_id = ? ORDER BY due = '', due, id", (project["id"],))
        for task in activities:
            task["timing"] = ui.due_state(task["due"]) if task["status"] in ACTIVITY_STATUS[:3] else "—"
        ui.table(activities, {"title": "Atividade", "status": "Status", "due": "Prazo", "timing": "Vencimento",
                              "owner": "Responsável", "notes": "Notas"}, "Nenhuma atividade neste projeto.")
        if can_edit:
            with st.expander("Cadastrar ou editar atividade", expanded=not activities):
                current = ui.edit_picker(activities, lambda row: row["title"], f'activity_edit_{project["id"]}')
                processes = db.rows("SELECT * FROM processes WHERE product_id = ? ORDER BY id DESC", (product["id"],))
                record_form("activities", current | {"project_id": project["id"]}, (
                    field("project_id", "Projeto *", "fk", ([project], lambda row: row["name"])),
                    field("title", "Atividade ou pendência *"), field("status", "Status", "select", ACTIVITY_STATUS),
                    field("due", "Prazo", "date"), field("owner", "Responsável"), field("notes", "Observações", "area"),
                    field("process_id", "Processo vinculado", "optional_fk", (processes, lambda row: row["subject"])),
                ), f'activity_{project["id"]}', ("project_id", "title"))
