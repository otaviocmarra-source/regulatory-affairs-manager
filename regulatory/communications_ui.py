import json

import streamlit as st

from regulatory import ai, communications as comm, db, review, ui


def point_text(row):
    details = review.report_row(row)
    return "\n".join(part for part in (
        f'#{row["id"]} · {row["summary"]}', details["documents"], row["question"], row["correction"]
    ) if part)


def page(can_edit, can_review, user):
    ui.heading("Comunicação com Fabricantes", "Prepare rascunhos, registre respostas e acompanhe pendências documentais.")
    product = ui.product_picker("comm_product")
    if not product:
        return
    product_id = product["id"]
    key = f"comm_{product_id}"
    processes = db.rows("SELECT * FROM processes WHERE product_id = ? ORDER BY id DESC", (product_id,))
    points = db.rows(review.POINT_QUERY + " WHERE ar.product_id = ? ORDER BY po.id DESC", (product_id,))
    mapping = {row["id"]: row for row in points}
    items = db.rows(
        """SELECT c.*, pr.subject AS process FROM communications c LEFT JOIN processes pr ON pr.id = c.process_id
           WHERE c.product_id = ? ORDER BY c.occurred DESC, c.id DESC""", (product_id,)
    )
    draft, received, history = ui.tab_group(["Elaborar e-mail", "Registrar resposta", "Histórico e pendências"], key="communication_tabs")
    if can_edit or can_review:
        with draft:
            planner(product, processes, mapping, key, user)
        with received:
            register_incoming(product, processes, mapping, key, user)
    with history:
        history_page(items, points, key, can_review, user)


def planner(product, processes, mapping, key, user):
    process = ui.record_picker("Processo vinculado", processes, lambda row: row["subject"], f"{key}_process",
                               placeholder="Opcional")
    row = st.columns(3)
    purpose = row[0].selectbox("Motivo do e-mail", comm.PURPOSES, format_func=lambda entry: entry[0])
    language = row[1].selectbox("Idioma", comm.LANGUAGES, key=f"{key}_draft_language")
    tone = row[2].selectbox("Tom", comm.TONES)
    chosen = st.multiselect("Apontamentos para consolidar", mapping,
                            format_func=lambda ident: f'#{ident} · {mapping[ident]["summary"]}', key=f"{key}_points")
    requested = st.date_input("Prazo desejado para retorno", value=None, format="DD/MM/YYYY")
    due = requested.isoformat() if requested else ""
    template_key = f"{key}_plan_{'-'.join(map(str, chosen))}"
    content = ui.draft_text(
        "Solicitações e referências", template_key,
        value="\n\n".join(point_text(mapping[ident]) for ident in chosen),
        height=195, max_chars=24_000,
        help="Edite, exclua ou reorganize os apontamentos. Inclua informações adicionais e contexto da mensagem.",
    )
    compact = st.checkbox("Versão mais curta")
    use_ai = ai.allowed() and st.checkbox("Usar Gemini para traduzir ou refinar a mensagem")
    consent = use_ai and st.checkbox("Autorizo enviar o conteúdo acima e o nome do produto fictício ao Gemini.",
                                     key=f"{key}_draft_consent")
    if use_ai:
        st.caption("Inclua apenas dados fictícios. Na faixa gratuita, o Google pode usar as informações enviadas.")
    if language != "Português" and not use_ai:
        st.caption("O modelo local traduz a abertura, o prazo e o encerramento. Edite as solicitações no idioma desejado.")
    if st.button("Gerar rascunho", type="primary", icon=":material/draft:", key=f"{key}_generate"):
        if not content.strip():
            st.error("Informe as solicitações ou selecione apontamentos para incluir.")
        else:
            try:
                args = (product["name"], purpose, language, tone, content, ui.friendly_date(due) if due else "")
                if use_ai:
                    with st.spinner("Preparando o rascunho…"):
                        draft = comm.assist(*args, consent, consent, user.id if user else None, compact)
                else:
                    draft = comm.template(*args, compact)
                st.session_state[f"{key}_preview"] = draft
                st.session_state[f"{key}_preview_revision"] = st.session_state.get(f"{key}_preview_revision", 0) + 1
            except ai.AIError as exc:
                st.error(str(exc))
    preview = st.session_state.get(f"{key}_preview")
    if not preview:
        return
    rev = st.session_state[f"{key}_preview_revision"]
    subject = ui.draft_text("Assunto", f"{key}_subject_{rev}", preview["subject"], multiline=False, max_chars=500)
    target = ui.draft_text("Rascunho para o fabricante", f"{key}_out_{rev}", preview["message"], height=240, max_chars=24_000)
    pt = ui.draft_text("Versão em português para conferência", f"{key}_pt_{rev}", preview["portuguese"],
                       height=180, max_chars=24_000)
    ui.download("Baixar rascunho", f"{subject}\n\n{target}".encode(), "email-fabricante.txt", "text/plain")
    if st.button("Registrar rascunho no histórico", key=f"{key}_save_draft"):
        try:
            comm.save(product, process["id"] if process else None, "Rascunho", purpose[0], subject, language, tone,
                      target, pt, chosen, due, db.today().isoformat(), user.id if user else None)
        except ValueError as exc:
            st.error(str(exc))
        else:
            st.session_state.pop(f"{key}_preview", None)
            ui.flash("Rascunho registrado e disponível no histórico.")


def register_incoming(product, processes, mapping, key, user):
    process = ui.record_picker("Processo vinculado", processes, lambda row: row["subject"], f"{key}_incoming_process",
                               placeholder="Opcional")
    with st.form(f"{key}_incoming"):
        selected = st.multiselect("Apontamentos relacionados", mapping,
                                  format_func=lambda ident: f'#{ident} · {mapping[ident]["summary"]}')
        cols = st.columns(2)
        subject = cols[0].text_input("Assunto *", max_chars=500)
        date = cols[1].date_input("Data da resposta *", db.today(), format="DD/MM/YYYY")
        language = st.selectbox("Idioma original", comm.LANGUAGES, key=f"{key}_incoming_lang")
        message = st.text_area("Cole aqui o e-mail recebido *", max_chars=24_000, height=200)
        pt = st.text_area("Tradução ou notas em português", max_chars=24_000)
        if st.form_submit_button("Registrar resposta", type="primary"):
            try:
                comm.save(product, process["id"] if process else None, "Recebida", "Resposta de fabricante", subject,
                          language, "", message, pt, selected, "", date.isoformat() if date else "", user.id if user else None)
            except ValueError as exc:
                st.error(str(exc))
            else:
                ui.flash("Resposta registrada. Consulte Histórico e pendências para avaliá-la.")


def history_page(items, points, key, can_review, user):
    query = st.text_input("Buscar assunto ou processo", key=f"{key}_history_search").strip().casefold()
    visible = [row for row in items if query in f'{row["subject"]} {row["process"] or ""}'.casefold()]
    ui.table(visible, {"occurred": "Data", "direction": "Tipo", "subject": "Assunto", "process": "Processo",
                       "purpose": "Finalidade", "language": "Idioma"}, "Nenhuma comunicação registrada.")
    if not visible:
        return
    selected = ui.record_picker("Abrir comunicação", visible, lambda row: f'#{row["id"]} · {row["subject"]}', f"{key}_record")
    st.text(selected["message"])
    if selected["portuguese"]:
        st.caption("Versão em português")
        st.text(selected["portuguese"])
    if not can_review or selected["direction"] != "Recebida":
        return
    assignments = json.loads(selected["related_points"])
    items_by_id = {row["id"]: row for row in points}
    possible = [items_by_id[ident] for ident in assignments if ident in items_by_id] or points
    summary_key = f'comm_summary_{selected["id"]}'
    if ai.allowed():
        consent = st.checkbox("Confirmo que a resposta, o histórico selecionado e os apontamentos são fictícios e autorizo o Gemini.",
                              key=f'{summary_key}_consent')
        if st.button("Analisar resposta com Gemini", key=f'{summary_key}_button'):
            try:
                drafts = [r["message"] for r in items if r["direction"] == "Rascunho"
                          and set(json.loads(r["related_points"])).intersection(assignments)][:5]
                candidates = [{"id": row["id"], "description": row["summary"]} for row in possible[:30]]
                st.session_state[summary_key] = comm.understand(selected["message"], drafts, candidates,
                                                              consent, consent, user.id if user else None)
            except ai.AIError as exc:
                st.error(str(exc))
        if summary := st.session_state.get(summary_key):
            for label, key_name in (("Tradução", "translation"), ("Avaliação preliminar", "analysis"), ("Rascunho de resposta", "reply")):
                st.markdown(f"**{label}**")
                st.text(str(summary.get(key_name, "")))
            ui.table(summary["followups"], {"point_id": "Apontamento", "assessment": "Proposta", "excerpt": "Citação",
                                             "note": "Comentário"}, "Sem propostas rastreáveis.")
    evaluations = db.rows("SELECT * FROM communication_reviews WHERE communication_id = ? ORDER BY id DESC", (selected["id"],))
    if evaluations:
        ui.table(evaluations, {"point_id": "Apontamento", "assessment": "Avaliação", "notes": "Parecer", "author": "Responsável"})
    if not possible:
        st.info("Registre um apontamento na revisão documental para acompanhar uma pendência desta resposta.")
        return
    with st.form(f'comm_assignment_{selected["id"]}'):
        point = ui.record_picker("Apontamento a atualizar", possible, lambda row: f'#{row["id"]} · {row["summary"]}',
                                 f'{key}_update_{selected["id"]}')
        assessment = st.selectbox("Resultado da conferência", comm.STATUS)
        reviewer = st.text_input("Responsável *", user.name if user else "", disabled=bool(user), max_chars=140)
        notes = st.text_area("Justificativa *", max_chars=2500, help="A aprovação atualiza a pendência e preserva as decisões anteriores.")
        if st.form_submit_button("Aprovar atualização da pendência", type="primary"):
            try:
                comm.approve_response(selected, point["id"], assessment, user.id if user else None, reviewer, notes)
            except ValueError as exc:
                st.error(str(exc))
            else:
                ui.flash("Pendência atualizada. A aprovação final pode ser registrada na revisão documental.")
