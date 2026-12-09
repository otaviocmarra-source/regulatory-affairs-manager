import json
from pathlib import Path

import streamlit as st

from regulatory import auth, db, lifecycle, lifecycle_ui, ocr, ui
from regulatory.comparison import LocalComparison, Source
from regulatory.documents import COMPARABLE_KINDS, KINDS, MIME, extract
from regulatory.templates import CHAPTERS, CHECK_STATUS, RDC_751, add_default_chapters


def documents(can_edit, account_name):
    ui.heading("Documentos", "Armazene arquivos por produto e acompanhe o histórico de versões.")
    product = ui.product_picker("docs_product")
    if not product:
        return
    available = db.versions(product["id"])
    can_upload = can_edit and (not auth.production_mode() or lifecycle.company_uploads_authorized())
    if can_edit and not can_upload:
        st.info("O ambiente aguarda a autorização da empresa para receber documentos reais.")
    if can_upload:
        with st.expander("Carregar vários arquivos", expanded=False):
            with st.form(f'batch_{product["id"]}'):
                batch_kind = st.selectbox("Tipo para os arquivos deste lote", KINDS)
                batch_revision = st.text_input("Versão inicial", "1.0", max_chars=60).strip()
                uploads = st.file_uploader("Arquivos do lote", type=[ext.strip(".") for ext in MIME], accept_multiple_files=True)
                synthetic_batch = st.checkbox("Somente arquivos fictícios para testes")
                submit_batch = st.form_submit_button("Salvar lote", type="primary")
            if submit_batch:
                with st.spinner("Lendo e salvando arquivos…"):
                    save_batch(product["id"], batch_kind, batch_revision, uploads, synthetic_batch)
        with st.expander("Adicionar documento ou nova versão", expanded=not available):
            catalog = {r["document_id"]: r for r in available if r["latest"]}
            ident = st.selectbox("Documento", [None, *catalog], key=f'docs_catalog_{product["id"]}',
                                 format_func=lambda value: "Novo documento" if value is None else ui.version_label(catalog[value]))
            with st.form(f'doc_upload_{product["id"]}_{ident}'):
                if ident is None:
                    cols = st.columns(2)
                    kind = cols[0].selectbox("Tipo *", KINDS)
                    title = cols[1].text_input("Título *", max_chars=180).strip()
                else:
                    title, kind = catalog[ident]["title"], catalog[ident]["kind"]
                    st.text(f'{kind} · {title}')
                revision = st.text_input("Versão *", value="1.0" if ident is None else "", max_chars=60).strip()
                upload = st.file_uploader("Arquivo *", type=[ext.strip(".") for ext in MIME], accept_multiple_files=False)
                synthetic = st.checkbox("Arquivo fictício para testes")
                submit = st.form_submit_button("Salvar documento", type="primary")
            if submit:
                if not (title and revision and upload):
                    st.error("Informe o título, a versão e o arquivo.")
                else:
                    filename = Path(upload.name.replace("\\", "/")).name[:255]
                    try:
                        lifecycle.validate_upload(synthetic)
                        with st.spinner("Lendo e salvando documento…"):
                            content = upload.getvalue()
                            extraction = extract(filename, content)
                            with db.connect() as con:
                                db.lock_write(con, f'document:{product["id"]}')
                                db.store_version(con, product["id"], kind, title, revision, filename, content, extraction, ident, synthetic=synthetic)
                    except ValueError as exc:
                        st.error(str(exc))
                    except db.INTEGRITY_ERRORS:
                        st.error("Já existe um documento com esse título e tipo, ou a versão já está cadastrada.")
                    else:
                        ui.flash("Documento salvo. " + extraction.notice if extraction.notice else "Documento salvo.")
    types = sorted({r["kind"] for r in available})
    filter_type = st.selectbox("Filtrar por tipo", ["Todos", *types], key="tipo_documento", bind="query-params")
    visible = [r for r in available if filter_type == "Todos" or r["kind"] == filter_type]
    ui.table([r | {"uploaded": ui.friendly_date(r["uploaded_at"]), "state": "Mais recente" if r["latest"] else "Histórica"}
              for r in visible],
             {"kind": "Tipo", "title": "Documento", "version": "Versão", "state": "Histórico", "filename": "Arquivo",
              "uploaded": "Adicionado em"}, "Ainda não há documentos para este produto.")
    if not visible:
        return
    metadata = ui.record_picker("Abrir versão", visible, ui.version_label, f'doc_read_{product["id"]}_{filter_type}')
    data = db.version_detail(metadata["id"]) if metadata else None
    if not data:
        st.info("Essa versão não está mais disponível. Selecione outra versão.")
        return
    if can_edit:
        lifecycle_ui.removal("versions", available, "Excluir ou retirar versão de uso",
                             actor=account_name, formatter=ui.version_label)
    with st.expander("Texto extraído e arquivo original", expanded=True):
        if data["notice"]:
            st.caption(data["notice"])
        locations = json.loads(data["locations"])
        if locations:
            st.caption("Idioma detectado — " + ocr.language(" ".join(loc["text"][:500] for loc in locations[:30])))
            lookup = dict(enumerate(locations))
            selected = st.selectbox("Página, seção ou linha da planilha", lookup,
                                    format_func=lambda index: lookup[index]["label"], key=f'doc_text_{data["id"]}')
            st.text_area("Conteúdo extraído", lookup[selected]["text"], disabled=True, height=220,
                         key=f'doc_excerpt_{data["id"]}_{selected}')
        if st.checkbox("Preparar o arquivo original para download", key=f'dl_doc_{data["id"]}'):
            ui.download("Baixar arquivo original", bytes(data["content"]), data["filename"], data["mime"])
        st.caption(f'SHA-256 {data["sha256"]}')


def save_batch(product_id, kind, revision, uploads, synthetic):
    if not revision or not uploads or len(uploads) > 12:
        st.error("Informe a versão e selecione de 1 a 12 arquivos por lote.")
        return
    if sum(upload.size for upload in uploads) > 75 * 1024 * 1024:
        st.error("O lote excede 75 MB.")
        return
    try:
        lifecycle.validate_upload(synthetic)
        prepared = []
        for upload in uploads:
            filename = Path(upload.name.replace(chr(92), "/")).name[:255]
            title = Path(filename).stem[:180].strip()
            if not title:
                raise ValueError("Todos os arquivos precisam ter um nome legível.")
            content = upload.getvalue()
            prepared.append((title, filename, content, extract(filename, content)))
        with db.connect() as con:
            db.lock_write(con, f"document:{product_id}")
            for title, filename, content, extraction in prepared:
                db.store_version(con, product_id, kind, title, revision, filename, content, extraction, synthetic=synthetic)
    except ValueError as exc:
        st.error(str(exc))
    except db.INTEGRITY_ERRORS:
        st.error("O lote contém título repetido. Use a opção de nova versão para documentos cadastrados.")
    else:
        ui.flash(f"{len(prepared)} arquivo(s) salvo(s).")


def dossiers(can_edit, can_review, account_name):
    ui.heading("Dossiês e checklist", "Estruture capítulos, vincule anexos e registre a revisão de cada item.")
    product = ui.product_picker("dossier_product")
    if not product:
        return
    product_id = product["id"]
    chapters = db.rows("SELECT * FROM chapters WHERE product_id = ? ORDER BY position", (product_id,))
    st.link_button("Consultar RDC 751/2022 · Anexo II", RDC_751)
    if not chapters:
        st.info(f"O modelo inclui {len(CHAPTERS)} capítulos para dispositivos de classes III e IV. Revise a aplicabilidade de cada item.")
        if can_edit and st.button("Criar dossiê com o modelo RDC 751/2022", type="primary", key=f"initialize_{product_id}"):
            with db.connect() as con:
                db.lock_write(con, f"dossier:{product_id}")
                if not con.execute("SELECT 1 FROM chapters WHERE product_id = ?", (product_id,)).fetchone():
                    add_default_chapters(con, product_id)
            ui.flash("Dossiê criado. Os itens iniciam como pendentes.")
        return
    items = db.rows(
        """SELECT ck.* FROM checklist ck JOIN chapters c ON c.id = ck.chapter_id
           WHERE c.product_id = ? ORDER BY c.position, ck.id""", (product_id,)
    )
    finished = sum(r["status"] in ("Revisado", "Não aplicável") for r in items)
    st.progress(finished / len(items) if items else 0,
                text=f"{finished} de {len(items)} itens com revisão ou justificativa de não aplicabilidade")
    chapter = ui.record_picker("Capítulo", chapters, lambda r: f'{r["position"]:02d} · {r["name"]}',
                               f"dossier_chapter_{product_id}")
    chapter_id = chapter["id"]
    if chapter["notes"]:
        st.text(chapter["notes"])
    checklist_tab, annex_tab, settings_tab = ui.tab_group(["Checklist", "Anexos", "Configuração"], key="dossier_tabs")
    current_items = [r for r in items if r["chapter_id"] == chapter_id]
    with checklist_tab:
        ui.table(current_items, {"title": "Item", "reference": "Referência", "status": "Status", "reviewer": "Revisor", "notes": "Parecer"})
        if can_review and current_items:
            current = ui.record_picker("Item para revisar", current_items, lambda r: r["title"], f"check_review_{chapter_id}")
            with st.form(f'check_review_form_{current["id"]}'):
                status = ui.select_value("Resultado da revisão", CHECK_STATUS, current, "status")
                name = st.text_input("Responsável pela revisão *", account_name or current["reviewer"],
                                     disabled=bool(account_name), max_chars=180).strip()
                notes = ui.text_input("Parecer ou justificativa *", current, "notes", area=True, max_chars=2500)
                if st.form_submit_button("Salvar revisão", type="primary"):
                    ui.save_record("checklist", current, dict(
                        chapter_id=chapter_id, title=current["title"], reference=current["reference"],
                        status=status, reviewer=name, reviewed_at=db.timestamp(), notes=notes,
                    ), ("reviewer", "notes"), "Revisão do checklist registrada.")
    with annex_tab:
        available = db.versions(product_id)
        annex_ids = {r["version_id"] for r in db.rows("SELECT version_id FROM annexes WHERE chapter_id = ?", (chapter_id,))}
        annexes = [r for r in available if r["id"] in annex_ids]
        ui.table(annexes, {"kind": "Tipo", "title": "Anexo", "version": "Versão", "filename": "Arquivo"},
                 "Nenhum anexo vinculado a este capítulo.")
        if can_edit:
            remaining = [r for r in available if r["id"] not in annex_ids]
            if remaining:
                selected = ui.record_picker("Versão para anexar", remaining, ui.version_label, f"annex_add_{chapter_id}")
                if st.button("Vincular versão", key=f"attach_btn_{chapter_id}"):
                    db.attach_annex(chapter_id, selected["id"])
                    ui.flash("Anexo vinculado ao capítulo.")
            if annexes:
                selected = ui.record_picker("Versão para desvincular", annexes, ui.version_label, f"annex_remove_{chapter_id}")
                with st.popover("Desvincular versão"):
                    st.caption("Confirme a remoção do vínculo entre a versão selecionada e este capítulo.")
                    if st.button("Confirmar desvinculação", key=f"detach_btn_{chapter_id}"):
                        db.detach_annex(chapter_id, selected["id"])
                        ui.flash("Vínculo removido.")
    with settings_tab:
        if not can_edit:
            st.caption("A configuração de capítulos e itens requer permissão de edição.")
            return
        with st.expander("Adicionar ou editar capítulo"):
            current = ui.edit_picker(chapters, lambda r: f'{r["position"]:02d} · {r["name"]}',
                                     f"chapter_edit_{product_id}", create="Novo capítulo")
            with st.form(f'chapter_form_{product_id}_{current.get("id", "new")}'):
                position = st.number_input("Ordem *", min_value=1, max_value=999,
                                           value=current.get("position", max((r["position"] for r in chapters), default=0) + 1))
                name = ui.text_input("Nome *", current, "name")
                notes = ui.text_input("Observações", current, "notes", area=True, max_chars=2500)
                if st.form_submit_button("Salvar capítulo", type="primary"):
                    ui.save_record("chapters", current, dict(product_id=product_id, position=position,
                                   name=name, notes=notes), ("name",), "Capítulo salvo.")
        with st.expander("Adicionar ou editar item de checklist"):
            item = ui.edit_picker(current_items, lambda r: r["title"], f"check_edit_{chapter_id}", create="Novo item")
            with st.form(f'check_edit_form_{chapter_id}_{item.get("id", "new")}'):
                title = ui.text_input("Item *", item, "title")
                reference = ui.text_input("Referência", item, "reference")
                if st.form_submit_button("Salvar item", type="primary"):
                    ui.save_record("checklist", item, dict(chapter_id=chapter_id, title=title, reference=reference,
                                   status="Pendente", reviewer="", reviewed_at="", notes=""), ("title",),
                                   "Item salvo como pendente de revisão.")


def comparison(can_run, can_review, account_name):
    ui.heading("Comparação documental", "Compare fontes do mesmo produto e encaminhe potenciais divergências para revisão.")
    product = ui.product_picker("comparison_product")
    if not product:
        return
    product_id = product["id"]
    compare_tab, review_tab = ui.tab_group(["Nova comparação", "Divergências registradas"], key="comparison_tabs")
    with compare_tab:
        st.caption("A comparação local busca campos rotulados nos textos extraídos. Use as versões da mesma variante. "
                   "Campos ausentes, ambíguos, digitalizados ou em texto livre precisam de conferência manual.")
        available = {r["id"]: r for r in db.versions(product_id) if r["kind"] in COMPARABLE_KINDS}
        if not can_run:
            st.info("A execução de comparações requer permissão de edição ou revisão.")
        elif len(available) < 2:
            st.info("Adicione pelo menos dois documentos elegíveis deste produto.")
        else:
            defaults = [key for key, row in available.items() if row["latest"]][:10]
            selected = st.multiselect("Versões a comparar", available, default=defaults, max_selections=10,
                                      format_func=lambda key: ui.version_label(available[key]), key=f"compare_{product_id}")
            if st.button("Executar comparação local", type="primary"):
                if len(selected) < 2:
                    st.error("Selecione pelo menos duas versões.")
                else:
                    sources = [
                        Source(ident, tuple(json.loads(db.version_detail(ident)["locations"]))) for ident in selected
                    ]
                    result = LocalComparison().compare(sources)
                    saved = db.save_findings(product_id, result.findings)
                    st.session_state[f"coverage_{product_id}"] = {
                        "selection": selected, "total": len(result.findings), "new": saved,
                        "ambiguity": result.ambiguous, "coverage": result.covered,
                    }
                    st.rerun()
            summary = st.session_state.get(f"coverage_{product_id}")
            if summary and selected == summary["selection"]:
                st.info(f'{summary["total"]} diferenças de texto encontradas · {summary["new"]} novos achados registrados. '
                        "A consulta aos originais e a decisão regulatória são manuais.")
                if summary["ambiguity"]:
                    st.warning("Campos com mais de um valor em uma fonte: " + ", ".join(summary["ambiguity"]))
                ui.table([{"field": field, "coverage": f"{count} de {len(selected)}"}
                          for field, count in summary["coverage"]],
                         {"field": "Campo", "coverage": "Versões com valor reconhecido"})
    with review_tab:
        findings = db.rows(db.FINDINGS_QUERY + " WHERE f.product_id = ? ORDER BY f.id DESC", (product_id,))
        status_filter = st.selectbox("Filtrar situação", ["Todas", "A revisar", "Confirmada", "Descartada", "Tratada"],
                                     key="situacao_comparacao", bind="query-params")
        visible = [r for r in findings if status_filter == "Todas" or r["status"] == status_filter]
        ui.table(visible, {"field": "Campo", "severity": "Criticidade inicial", "status": "Status", "kind_a": "Fonte A",
                           "kind_b": "Fonte B", "reviewer": "Revisor"}, "Nenhuma divergência registrada para este filtro.")
        if not visible:
            return
        item = ui.record_picker("Abrir divergência", visible,
                                lambda r: f'#{r["id"]} · {r["field"]} · {r["kind_a"]} × {r["kind_b"]}',
                                f"finding_{product_id}_{status_filter}")
        left, right = st.columns(2)
        for col, side in ((left, "a"), (right, "b")):
            with col:
                with st.container(border=True):
                    st.text(f'{item[f"kind_{side}"]} · {item[f"title_{side}"]} · v{item[f"revision_{side}"]}')
                    st.caption(f'{item[f"file_{side}"]} · {item[f"location_{side}"]}')
                    st.text(item[f"excerpt_{side}"])
        st.caption(f'Criticidade inicial por campo: {item["severity"]}')
        st.write(item["suggestion"])
        if item["review_notes"]:
            st.text(f'Parecer de {item["reviewer"]} em {ui.friendly_date(item["reviewed_at"])}')
            st.text(item["review_notes"])
        if can_review:
            with st.form(f'finding_review_{item["id"]}'):
                selected_status = ui.select_value("Resultado da revisão", ["A revisar", "Confirmada", "Descartada", "Tratada"], item, "status")
                reviewer = st.text_input("Revisor *", account_name or item["reviewer"], disabled=bool(account_name), max_chars=180)
                notes = ui.text_input("Parecer *", item, "review_notes", area=True, max_chars=3000)
                if st.form_submit_button("Registrar parecer", type="primary"):
                    try:
                        db.review_finding(item["id"], selected_status, reviewer, notes)
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        ui.flash("Parecer de revisão registrado.")
