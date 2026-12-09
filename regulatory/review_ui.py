import json
import os
from functools import partial

import streamlit as st

from regulatory import ai, auth, db, review, siwc_controls, siwc_plan, ui
from regulatory.export import FORMATS


def filtered_points():
    return ui.scoped(review.POINT_QUERY, "ar.product_id", suffix="ORDER BY po.id DESC")


def download_results(points, title="Relatório técnico-regulatório"):
    if not points:
        return
    kind = st.selectbox("Formato do relatório", list(FORMATS), key="formato_revisao", bind="query-params")
    ext, mime, generator = FORMATS[kind]
    if st.button("Gerar relatório"):
        groups = {"Apontamentos": (review.POINT_COLUMNS, [review.report_row(row) for row in points])}
        data = generator(title, groups)
        ui.download(f"Baixar {kind}", data, f"relatorio-tecnico-regulatorio{ext}", mime)


def page(can_run, can_review, user):
    ui.heading("Revisão técnico-regulatória", "Analise versões, rastreie as evidências e registre o parecer de resolução.")
    run_tab, review_tab = ui.tab_group(["Nova análise", "Histórico e apontamentos"], key="review_tabs")
    if run_tab.open:
        with run_tab:
            if can_run:
                new_analysis(user)
            else:
                st.info("A execução de análises requer permissão de edição ou revisão.")
    if review_tab.open:
        with review_tab:
            history(can_review, user)


def new_analysis(user):
    product = ui.product_picker("review_product")
    if not product:
        return
    ident = product["id"]
    versions = {r["id"]: r for r in db.versions(ident)}
    records = db.rows("SELECT id, mode, created_at FROM analysis_runs WHERE product_id = ? ORDER BY id DESC", (ident,))
    if not versions:
        st.info("Adicione documentos para iniciar a revisão.")
        st.button("Abrir documentos", on_click=ui.navigate, args=("documentos",))
        return
    mode = st.selectbox("Objetivo da revisão", review.MODES)
    processes = db.rows("SELECT * FROM processes WHERE product_id = ? ORDER BY id DESC", (ident,))
    process = ui.record_picker("Processo vinculado", processes, lambda r: r["subject"], f"review_process_{ident}",
                               placeholder="Opcional")
    if records:
        prior = ui.record_picker("Reanalisar após uma análise anterior", records,
                                 lambda row: f'#{row["id"]} · {row["mode"]} · {ui.friendly_date(row["created_at"])}',
                                 f"review_prior_{ident}", placeholder="Opcional")
    else:
        prior = None
    selected = st.multiselect("Versões documentais", versions, format_func=lambda key: ui.version_label(versions[key]),
                              max_selections=12, key=f"review_selection_{ident}")
    instruction = ui.draft_text("Instruções adicionais", f"revisao_{ident}", max_chars=2200,
                               placeholder="Indique o modelo, os pontos prioritários ou o termo a pesquisar.").strip()
    engines = ["Revisão local"] + (["Google Gemini · dados fictícios"] if ai.allowed() else [])
    chatgpt = "Assinatura ChatGPT · dados fictícios"
    if siwc_controls.available(user):
        engines.append(chatgpt)
    simulation = "IA simulada · treinamento"
    if not auth.production_mode() and os.environ.get("RAM_TRAINING_SIMULATION") == "1":
        engines.append(simulation)
    engine = st.radio("Método de análise", engines, horizontal=True)
    consent = False
    gemini = engine.startswith("Google Gemini")
    external = gemini or engine == chatgpt
    plan_model = None
    if engine == simulation:
        st.info("Simulação com resultados locais e dados fictícios. Nenhuma chamada a um modelo externo é realizada.")
    if gemini:
        st.warning("O Google pode usar os dados da faixa gratuita para melhorar seus produtos. Selecione somente arquivos fictícios.")
        consent = st.checkbox("Autorizo transmitir esta seleção fictícia ao Google Gemini.")
    elif engine == chatgpt:
        plan_model = siwc_controls.model_picker(user, "review")
        consent = st.checkbox("Autorizo enviar apenas os trechos extraídos dos documentos fictícios selecionados ao ChatGPT.")
    analyst = user.name if user else st.text_input("Responsável pela análise", "Analista demonstrativo", max_chars=140).strip()
    if st.button("Executar revisão", type="primary"):
        try:
            if not analyst:
                raise ValueError("Informe o responsável.")
            if mode == review.MODES[3] and len(selected) != 1:
                raise ValueError("A revisão individual requer exatamente uma versão.")
            if mode in (review.MODES[1], review.MODES[2]) and len(selected) < 2:
                raise ValueError("Selecione pelo menos duas versões para comparar.")
            if mode == review.MODES[2] and len({versions[vid]["document_id"] for vid in selected}) != 1:
                raise ValueError("Selecione versões de um mesmo documento para comparar revisões.")
            if mode == review.MODES[8] and not instruction:
                raise ValueError("Informe o termo a pesquisar.")
            with st.spinner("Analisando os documentos selecionados…"):
                sources = review.load_sources(ident, selected, include_raw=gemini)
                requirements = [] if not process else db.rows(
                    "SELECT title, due, notes FROM requirements WHERE process_id = ? ORDER BY id", (process["id"],)
                )
                context = json.dumps(requirements, ensure_ascii=False) if requirements else ""
                if not external:
                    points, limitations = review.local_review(mode, instruction, sources, context)
                    engine_name = engine
                    if engine == simulation:
                        limitations.insert(0, "Simulação para treinamento. Os resultados vêm das regras locais.")
                else:
                    # Process notes may contain information outside the approved test uploads.
                    plan_runner = None
                    if engine == chatgpt:
                        if not plan_model:
                            raise ValueError("Consulte e selecione um modelo da assinatura para executar a revisão.")
                        plan_runner = partial(siwc_plan.run, user, plan_model, purpose="Revisão documental")
                    points, limitations, engine_name = review.ai_review(
                        mode, instruction, sources, "", consent, user.id if user else None, runner=plan_runner,
                    )
                if prior:
                    history_rows = db.rows(
                        "SELECT summary, status FROM analysis_points WHERE run_id = ? ORDER BY id", (prior["id"],)
                    )
                    seen = {row["summary"]: row["status"] for row in history_rows}
                    repeated = sum(point.summary in seen for point in points)
                    limitations.append(
                        f"Reanálise da execução #{prior['id']}. {repeated} apontamento(s) repetem a descrição anterior. "
                        "Consulte as evidências novas antes de encerrar os itens."
                    )
                created = review.save_run(ident, mode, instruction, sources, limitations, engine_name,
                                          user.id if user else None, analyst, points, prior["id"] if prior else None,
                                          process["id"] if process else None)
        except ValueError as error:
            st.error(str(error))
        else:
            ui.flash(f"Análise #{created} registrada com {len(points)} apontamento(s). Consulte Histórico e apontamentos.")


def history(can_review, user):
    runs = ui.scoped("SELECT ar.*, p.name AS product FROM analysis_runs ar JOIN products p ON p.id = ar.product_id",
                     "ar.product_id", suffix="ORDER BY ar.id DESC")
    if not runs:
        st.info("Nenhuma análise foi registrada para os produtos acessíveis.")
        return
    with st.expander("Execuções anteriores"):
        run = ui.record_picker("Análise", runs, lambda r: f'#{r["id"]} · {r["product"]} · {r["mode"]}', "analysis_history")
        st.caption(f'Responsável: {run["analyst"] or "—"} · {run["engine"]} · {ui.friendly_date(run["created_at"])}')
        if run["prior_id"]:
            st.caption(f'Reanálise da execução #{run["prior_id"]}')
        if run["instruction"]:
            st.text(run["instruction"])
        sources = json.loads(run["sources"])
        ui.table(sources, {"title": "Documento", "version": "Versão", "language": "Idioma detectado", "filename": "Arquivo",
                           "sha256": "SHA-256"})
        for item in json.loads(run["limitations"]):
            st.text(item)
    all_points = filtered_points()
    filters = st.columns(3)
    products = filters[0].multiselect("Produto", sorted({row["product"] for row in all_points}))
    makers = filters[1].multiselect("Fabricante", sorted({row["manufacturer"] for row in all_points}))
    qualities = filters[2].multiselect("Criticidade", review.CATEGORIES, key="criticidade", bind="query-params")
    bottom = st.columns(2)
    states = bottom[0].multiselect("Situação", review.STATES, key="situacao_revisao", bind="query-params")
    values = {source["document_id"]: source["title"] for row in all_points for source in json.loads(row["sources"])}
    docs = bottom[1].multiselect("Documento de origem", values, format_func=lambda ident: f"{values[ident]} · DOC-{ident:04d}")
    visible = []
    for row in all_points:
        used = {citation["version_id"] for citation in json.loads(row["evidence"])}
        evidence_ids = {source["document_id"] for source in json.loads(row["sources"]) if source["id"] in used}
        if ((products and row["product"] not in products) or (makers and row["manufacturer"] not in makers) or
                (qualities and row["classification"] not in qualities) or (states and row["status"] not in states) or
                (docs and not evidence_ids.intersection(docs))):
            continue
        visible.append(row)
    ui.table(visible, {"id": "ID", "classification": "Criticidade", "product": "Produto", "summary": "Descrição",
                       "status": "Status"}, "Nenhum apontamento corresponde aos filtros.")
    if not visible:
        return
    point = ui.record_picker("Abrir apontamento", visible, lambda r: f'#{r["id"]} · {r["summary"]}', "point_read")
    show_point(point, can_review, user)
    with st.expander("Exportar resultados filtrados"):
        download_results(visible)


def show_point(point, can_review, user):
    formatted = review.report_row(point)
    with st.container(border=True):
        st.subheader(f'Apontamento #{point["id"]} · {point["classification"]}')
        st.text(point["summary"])
        st.caption(f'{point["nature"]} · {point["manufacturer"]} · {point["status"]}')
        for key in ("documents", "originals", "translations", "justification", "norm", "impact", "correction", "question"):
            if formatted[key]:
                st.markdown(f'**{review.POINT_COLUMNS[key]}**')
                st.text(formatted[key])
        if point["norm"] and "https://" in point["norm"]:
            st.link_button("Abrir fundamento oficial", point["norm"].split(" · ")[-1])
    events = db.rows("SELECT * FROM analysis_events WHERE point_id = ? ORDER BY id DESC", (point["id"],))
    if events:
        with st.expander("Decisões e justificativas anteriores"):
            ui.table(events, {"created_at": "Data", "author": "Responsável", "action": "Decisão", "notes": "Justificativa"})
    if can_review:
        with st.form(f'point_review_{point["id"]}'):
            status = ui.select_value("Decisão", list(review.STATES), point, "status")
            classification = ui.select_value("Criticidade revisada", list(review.CATEGORIES), point, "classification")
            nature = ui.select_value("Natureza da conclusão", list(review.NATURES), point, "nature")
            name = st.text_input("Responsável *", user.name if user else point["reviewer"], disabled=bool(user), max_chars=140)
            notes = st.text_area("Justificativa técnica *", point["justification_review"], max_chars=3000)
            if st.form_submit_button("Registrar decisão", type="primary"):
                try:
                    review.review_point(point["id"], status, user.id if user else None, name, notes, classification=classification, nature=nature)
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    ui.flash("Decisão registrada no histórico.")
