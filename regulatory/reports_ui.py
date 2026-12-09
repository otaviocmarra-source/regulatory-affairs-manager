import os
from pathlib import Path

import streamlit as st

from regulatory import db, form_config, review, ui
from regulatory.export import FORMATS

REPORTS = {
    "Produtos": ("SELECT p.*, m.name AS manufacturer FROM products p JOIN manufacturers m ON m.id = p.manufacturer_id",
                 "p.id", {"code": "Código", "name": "Produto", "risk_class": "Classe", "category": "Categoria",
                          "manufacturer": "Fabricante", "status": "Status", "owner": "Responsável"}),
    "Processos": ("SELECT pr.*, p.name AS product FROM processes pr JOIN products p ON p.id = pr.product_id", "p.id",
                  {"product": "Produto", "subject": "Assunto", "process_number": "Processo", "registration": "Registro",
                   "expediente": "Expediente", "protocol_date": "Protocolo", "registration_expiry": "Vencimento",
                   "status": "Status", "owner": "Responsável"}),
    "Exigências": ("SELECT r.*, p.name AS product FROM requirements r JOIN processes pr ON pr.id = r.process_id "
                    "JOIN products p ON p.id = pr.product_id", "p.id",
                    {"product": "Produto", "title": "Exigência", "received": "Recebida", "due": "Prazo", "status": "Status",
                     "owner": "Responsável", "notes": "Resposta e observações"}),
    "Checklist do dossiê": ("SELECT ck.*, c.name AS chapter, p.name AS product FROM checklist ck JOIN chapters c ON c.id = ck.chapter_id "
                            "JOIN products p ON p.id = c.product_id", "p.id",
                            {"product": "Produto", "chapter": "Capítulo", "title": "Item", "reference": "Referência",
                             "status": "Status", "reviewer": "Revisor", "reviewed_at": "Data", "notes": "Justificativa"}),
    "Comparação documental": (db.FINDINGS_QUERY, "p.id", {
        "id": "ID", "product_name": "Produto", "field": "Campo", "severity": "Criticidade", "status": "Situação",
        "title_a": "Fonte A", "revision_a": "Versão A", "file_a": "Arquivo A", "location_a": "Local A", "excerpt_a": "Trecho A",
        "title_b": "Fonte B", "revision_b": "Versão B", "file_b": "Arquivo B", "location_b": "Local B", "excerpt_b": "Trecho B",
        "suggestion": "Sugestão", "reviewer": "Revisor", "review_notes": "Parecer",
    }),
    "Revisão técnica": (review.POINT_QUERY, "p.id", review.POINT_COLUMNS),
    "Rotulagem e UDI": ("SELECT l.*, p.name AS product, v.version FROM labels l JOIN products p ON p.id = l.product_id "
                        "LEFT JOIN versions v ON v.id = l.version_id", "p.id",
                        {"product": "Produto", "presentation": "Apresentação", "market": "Mercado", "udi_di": "UDI-DI",
                         "udi_pi": "UDI-PI", "version": "Versão da arte", "status": "Status", "reviewer": "Revisor"}),
    "Legislação": ("SELECT * FROM laws", "1",
                   {"identifier": "Norma", "title": "Assunto", "url": "Fonte oficial", "status": "Vigência", "published": "Publicação",
                    "effective": "Início de vigência", "ended": "Fim de vigência", "verified": "Verificação", "notes": "Observações"}),
    "Comunicações": ("SELECT c.*, p.name AS product, m.name AS manufacturer FROM communications c JOIN products p ON p.id = c.product_id "
                     "JOIN manufacturers m ON m.id = c.manufacturer_id", "p.id",
                     {"product": "Produto", "manufacturer": "Fabricante", "direction": "Tipo", "subject": "Assunto",
                      "purpose": "Finalidade", "occurred": "Data", "message": "Texto", "portuguese": "Versão em português"}),
    "CBPF": ("SELECT DISTINCT c.*, m.name AS manufacturer FROM certificates c JOIN manufacturers m ON m.id = c.manufacturer_id "
             "LEFT JOIN products p ON p.manufacturer_id = m.id", "p.id", {
                 "manufacturer": "Fabricante", "identifier": "Certificado", "scope": "Escopo", "issued": "Emissão",
                 "expiry": "Vencimento", "status": "Status", "url": "Fonte", "notes": "Observações",
             }),
}
REPORT_MODULES = {"Produtos": "products", "Processos": "processes", "Exigências": "requirements",
                  "Rotulagem e UDI": "labels", "CBPF": "certificates", "Projetos": "projects", "Atividades": "activities"}


def published_columns(name, columns):
    module = REPORT_MODULES.get(name)
    if not module:
        return columns
    titles = form_config.structure(module).titles
    result, seen = {}, set()
    for field, title in columns.items():
        label = titles.get(field, title).removesuffix(" *")
        if label.casefold() in seen:
            base = f"{label} · {title}"
            label, number = base, 2
            while label.casefold() in seen:
                label = f"{base} ({number})"
                number += 1
        result[field] = label
        seen.add(label.casefold())
    return result


def report_groups(selections, product_id):
    groups = {}
    for name in selections:
        query, product_col, columns = REPORTS[name]
        if name == "Legislação" or (name == "CBPF" and not product_id and ui.SCOPE.get() is None):
            rows = db.rows(query)
        else:
            condition = f"{product_col} = ?" if product_id else "1 = 1"
            rows = ui.scoped(query, product_col, condition=condition, params=(product_id,) if product_id else ())
        if name == "Revisão técnica":
            rows = [review.report_row(row) for row in rows]
        groups[name] = (published_columns(name, columns), rows)
    return groups


def page():
    ui.heading("Relatórios", "Exporte o portfólio, os controles regulatórios e as evidências de revisão.")
    products = {row["id"]: row["name"] for row in ui.product_list()}
    chosen = st.selectbox("Recorte por produto", [None, *products],
                          format_func=lambda ident: products.get(ident, "Todos os produtos acessíveis"))
    selections = st.multiselect("Incluir no relatório", REPORTS, default=["Produtos", "Processos", "Exigências"],
                                key="secoes_relatorio", bind="query-params")
    format = st.selectbox("Formato", list(FORMATS), key="formato_relatorio", bind="query-params")
    if st.button("Gerar relatório regulatório", type="primary"):
        if not selections:
            st.error("Selecione ao menos uma seção.")
        else:
            ext, mime, generator = FORMATS[format]
            with st.spinner("Preparando o relatório…"):
                data = generator("Relatório regulatório", report_groups(selections, chosen))
            ui.download(f"Baixar relatório em {format}", data, f"relatorio-regulatorio{ext}", mime)
    installer = os.environ.get("RAM_INSTALLER")
    if installer and Path(installer).is_file():
        st.divider()
        st.subheader("Pacote para Windows")
        st.caption("Inclui o código e o arquivo de duplo clique. Requer Python já instalado no computador.")
        st.download_button("Baixar pacote de instalação", Path(installer).read_bytes(),
                           "Regulatory-Affairs-Manager-Windows.zip", "application/zip", on_click="ignore")


def status_report():
    ui.heading("Status Report", "Acompanhe projetos, petições, exigências, atividades e prazos por produto.")
    products = {row["id"]: f'{row["code"]} · {row["name"]}' for row in ui.product_list()}
    chosen = st.selectbox("Produto", [None, *products], format_func=lambda ident: products.get(ident, "Todos os produtos acessíveis"))
    condition = "p.id = ?" if chosen else "1 = 1"
    parameters = (chosen,) if chosen else ()
    groups = report_groups(["Processos", "Exigências"], chosen)
    for name, query, columns in (
        ("Projetos", "SELECT t.*, p.name AS product FROM projects t JOIN products p ON p.id=t.product_id",
         {"product": "Produto", "name": "Projeto", "status": "Situação", "started": "Início", "deadline": "Prazo", "owner": "Responsável"}),
        ("Atividades", "SELECT a.*, t.name AS project FROM activities a JOIN projects t ON t.id=a.project_id JOIN products p ON p.id=t.product_id",
         {"project": "Projeto", "title": "Atividade", "status": "Situação", "due": "Prazo", "owner": "Responsável"}),
    ):
        groups[name] = (published_columns(name, columns), ui.scoped(query, "p.id", condition=condition, params=parameters))
    keys = {"Processos": "status_processes", "Exigências": "status_requirements",
            "Projetos": "status_projects", "Atividades": "status_activities"}
    visual = ui.PAGE_NAMES.get().get("status_report", {}).get("visual", {})
    if "nodes" in visual:
        from regulatory import visual_view

        def panel(node, columns, rows):
            title = ui.h(node["title"])
            style = visual_view.presentation(node["style"])
            ui.render_html(f'<h3 class="ram-visual-box" style="{style}">{title}</h3>')
            ui.table(rows, columns, "Nenhum registro neste recorte.")

        visual_view.live_widgets(visual["nodes"], {
            "native_" + keys[name]: lambda node, cols=columns, entries=rows: panel(node, cols, entries)
            for name, (columns, rows) in groups.items()
        })
    else:
        for name, (columns, rows) in groups.items():
            ui.section(keys[name], name)
            ui.table(rows, columns, "Nenhum registro neste recorte.")
    st.link_button("Abrir calendário regulatório", "?pagina=prazos&deadline_tabs=Calend%C3%A1rio")
    ext, mime, generator = FORMATS[st.radio("Exportar Status Report", list(FORMATS), horizontal=True)]
    if st.button("Gerar Status Report", type="primary"):
        ui.download("Baixar Status Report", generator("Status Report", groups), "status-report" + ext, mime)
