"""Interface das fichas e dos cadastros de referência da Anvisa."""
import json

import streamlit as st

from regulatory import anvisa, auth, db, documents, export, form_config, forms_ui, lifecycle, portfolio_ui, record_drafts, ui
from regulatory.templates import PRODUCT_STATUS


COLUMNS = {
    "code": "Código", "name": "Dispositivo", "technical_name": "Nome técnico", "risk_class": "Classe",
    "holder": "Detentor", "cnpj": "CNPJ", "afe": "AFE", "manufacturer": "Fabricante", "registration_number": "Registro",
    "registration_status": "Situação do registro", "process_number": "Processo ANVISA", "valid_from_label": "Início da vigência",
    "valid_until_label": "Vencimento", "official_url": "Consulta oficial", "updated_at_label": "Última atualização",
}
PRODUCT_LABELS = {
    "code": "Código interno (opcional)", "name": "Nome do dispositivo médico *", "risk_class": "Classe de risco *",
    "category": "Categoria interna (opcional)", "manufacturer_id": "Fabricante legal", "status": "Situação interna",
    "owner": "Responsável", "notes": "Observações", "holder_id": "Detentor de registro",
    "technical_name_id": "Nome técnico", "registration_status_id": "Situação do registro",
    "registration_number": "Número da notificação ou do registro", "process_number": "Número do processo",
    "valid_from": "Início da vigência", "valid_until": "Vencimento do registro",
    "official_url": "Link oficial da consulta", "models": "Modelos, códigos e apresentações",
    "ifu_dispatches": "Instruções de uso, expedientes e datas de inclusão",
}
HOLDER_LABELS = {
    "name": "Razão social do detentor", "cnpj": "CNPJ do detentor", "afe": "AFE do detentor",
    "address": "Endereço", "contact": "Contato", "technical_lead": "Responsável técnico",
}


def registry_rows():
    rows = ui.scoped(anvisa.REGISTRATIONS, "p.id", suffix="ORDER BY p.code")
    for row in rows:
        for key in ("valid_from", "valid_until"):
            row[f"{key}_label"] = ui.friendly_date(row[key])
        row["updated_at_label"] = ui.friendly_date(row["updated_at"])
    return rows


def options(kind):
    return db.rows("SELECT * FROM anvisa_options WHERE kind = ? ORDER BY label", (kind,))


def holders():
    return db.rows("SELECT * FROM anvisa_holders ORDER BY name")


def master_holders():
    ui.heading("Detentores de registro", "Cadastre uma vez e vincule o detentor às fichas dos dispositivos.")
    entries = holders()
    ui.table(entries, HOLDER_LABELS)
    current = ui.edit_picker(entries, lambda row: f'{row["name"]} · {row["cnpj"]}', "anvisa_master_holder")
    key = f'holder_snapshot_{current.get("id", "new")}'
    baseline_key = f"{key}_baseline"
    baseline = st.session_state.setdefault(baseline_key, current)
    with st.form(key):
        columns = st.columns(2)
        values = {}
        for index, (field, label) in enumerate(HOLDER_LABELS.items()):
            with columns[index % 2]:
                values[field] = ui.text_input(label, baseline, field)
        saved = st.form_submit_button("Salvar detentor", type="primary")
        reset = st.form_submit_button("Reabrir cadastro")
    if reset:
        st.session_state.pop(baseline_key, None)
        st.rerun()
    if saved:
        try:
            anvisa.save_holder(values, baseline)
        except ValueError as error:
            st.error(str(error))
        except db.INTEGRITY_ERRORS:
            st.error("Já existe um detentor com este CNPJ.")
        else:
            st.session_state.pop(baseline_key, None)
            ui.flash("Detentor salvo.")


def master_options():
    ui.heading("Atributos ANVISA", "Gerencie as opções de nome técnico e de situação do registro.")
    kind = st.selectbox("Atributo", list(anvisa.OPTION_LABELS), format_func=anvisa.OPTION_LABELS.get)
    entries = options(kind)
    current = ui.edit_picker(entries, lambda row: row["label"], f"anvisa_master_{kind}")
    key = f'anvisa_option_form_{kind}_{current.get("id")}'
    baseline_key = f'{key}_baseline'
    baseline = st.session_state.setdefault(baseline_key, current)
    with st.form(key):
        label = ui.text_input("Nome da opção", baseline, "label")
        saved = st.form_submit_button("Salvar opção", type="primary")
        reset = st.form_submit_button("Reabrir opção")
    if reset:
        st.session_state.pop(baseline_key, None)
        st.rerun()
    if saved:
        try:
            anvisa.save_option(kind, label, baseline)
        except ValueError as error:
            st.error(str(error))
        except db.INTEGRITY_ERRORS:
            st.error("Já existe uma opção com este nome.")
        else:
            st.session_state.pop(baseline_key, None)
            ui.flash("Opção salva.")


def match_id(entries, value, key="label"):
    if not value:
        return None
    def canonical(text):
        cleaned = anvisa.normalized(text)
        return cleaned.replace(" ", "") if key in {"identifier", "cnpj"} else cleaned

    matches = [row["id"] for row in entries if canonical(row[key]) == canonical(value)]
    return matches[0] if len(matches) == 1 else None


def pasted_fields(layout, prefix="anvisa", *, manufacturer=False):
    renamed_labels = {key: title for key, title in layout.titles.items() if key in anvisa.LABELS}
    custom_labels = renamed_labels | forms_ui.aliases(layout)
    title = "Preencher fabricante a partir de uma fonte" if manufacturer else "Preencher a partir da consulta ANVISA"
    parsed_key, ambiguous_key, revision_key = (f"{prefix}_{suffix}" for suffix in ("parsed_fields", "ambiguous_fields", "import_revision"))
    with st.expander(title, expanded=bool(st.session_state.get(parsed_key)), key=f"{prefix}_assist_panel", on_change="rerun"):
        st.caption("Cole texto rotulado ou uma tabela de duas colunas. A leitura ocorre localmente, sem enviar o conteúdo ao ChatGPT.")
        with st.form(f"{prefix}_assist_form"):
            text = st.text_area("Texto da fonte" if manufacturer else "Texto copiado da consulta ANVISA",
                                max_chars=50000, key=f"{prefix}_pasted_text")
            upload, fictitious = None, False
            if not auth.production_mode() or lifecycle.company_uploads_authorized():
                upload = st.file_uploader("Captura de tela, PDF, Word ou planilha", type=[ext[1:] for ext in documents.MIME],
                                          key=f"{prefix}_source_upload")
                fictitious = st.checkbox("Arquivo fictício de teste", key=f"{prefix}_source_synthetic")
            submitted = st.form_submit_button("Interpretar informações")
        if submitted:
            try:
                if upload:
                    lifecycle.validate_upload(fictitious)
                    extraction = documents.extract(upload.name, upload.getvalue())
                    text = text + "\n" + "\n".join(location.text for location in extraction.locations)
                inline = ({"maker_name": "Razão social", "maker_address": "Endereço completo", "maker_contact": "Contato"}
                          if manufacturer else {})
                extracted, ambiguous = anvisa.parse(text[:100000], custom_labels | inline)
            except ValueError as error:
                st.error(str(error))
            else:
                st.session_state[parsed_key] = extracted
                st.session_state[ambiguous_key] = ambiguous
                st.session_state[revision_key] = st.session_state.get(revision_key, 0) + 1
                if not extracted:
                    st.warning("Nenhum campo identificado. Confira se a fonte contém os rótulos dos campos.")
        labels = {key: entries[0] for key, entries in anvisa.LABELS.items()} | custom_labels | {
            "maker_name": "Razão social", "maker_address": "Endereço completo", "maker_contact": "Contato",
        }
        if st.session_state.get(ambiguous_key):
            conflicts = [labels.get(key, key) for key in st.session_state[ambiguous_key]]
            st.warning("Há valores conflitantes. Confira " + ", ".join(conflicts) + ".")
        parsed = st.session_state.get(parsed_key, {})
        if parsed:
            ui.table([{"field": labels.get(key, key), "value": val} for key, val in parsed.items() if key in labels],
                     {"field": "Campo identificado", "value": "Valor da fonte"})
            if st.button("Limpar leitura", key=f"{prefix}_reset_parse"):
                st.session_state.pop(parsed_key, None)
                st.session_state.pop(ambiguous_key, None)
                st.session_state[revision_key] += 1
                st.rerun()
        return parsed


def registration_form(existing, product, makers, admin, actor, parsed, layout, saved_custom):
    mode = f'anvisa_form_{product["id"] if product else "new"}'
    revision = st.session_state.get("anvisa_import_revision", 0)
    key = f"{mode}_{revision}"
    baseline = st.session_state.setdefault(f"{mode}_baseline", existing)
    base_product = st.session_state.setdefault(f"{mode}_product", product or {})
    account = forms_ui.ACTOR.get()
    subject = f'anvisa:{product["id"] if product else "new"}'
    draft = st.session_state.get(f"{mode}_saved_draft")
    if draft is None:
        draft = record_drafts.load(account, subject)
        st.session_state[f"{mode}_saved_draft"] = draft
    if draft and draft.get("revision", 0) != baseline.get("revision", 0):
        st.warning("A ficha foi atualizada depois deste rascunho. Confira a versão atual antes de editar.")
        draft = {}
    fresh_import = bool(parsed)
    draft_values = {} if fresh_import else draft.get("registration", {})
    draft_product = {} if fresh_import else draft.get("product", {})
    if draft and not fresh_import:
        st.caption("Rascunho privado recuperado. Os dados só entram no portfólio depois da confirmação.")
    product_expected = {col: base_product[col] for col in db.TABLES["products"]} if product else None
    extra = st.session_state.setdefault(f"{mode}_extra_{layout.revision}_{revision}", saved_custom)
    def title(field):
        return layout.titles.get(field, PRODUCT_LABELS[field])

    def widget_key(field):
        return f"ram_product_{key}_{layout.revision}_{field}"
    standard_bindings = {field: widget_key(field) for field in PRODUCT_LABELS}
    standard_bindings.update(holder_id=f"{key}_holder", manufacturer_id=f"{key}_manufacturer",
                             technical_name_id=f"{key}_technical_name", registration_status_id=f"{key}_registration_status")
    ui.bind_fields("products", ((field, title(field), widget) for field, widget in standard_bindings.items()))
    shown = {**baseline, **draft_values, **{k: v for k, v in parsed.items() if k not in ("valid_from", "valid_until")}}
    product_values = base_product | draft_product
    draft_maker, draft_holder = draft.get("manufacturer") or {}, draft.get("holder") or {}
    if baseline:
        tabular_keys = [k for k in anvisa.DETAIL_FIELDS[3:] if k in parsed]
        tabular_keys += [k for k in anvisa.OPTION_LABELS if k in parsed]
        if tabular_keys:
            ui.table([{"field": anvisa.LABELS[k][0], "previous": baseline.get(k) or "—", "proposed": parsed[k]}
                      for k in tabular_keys], {"field": "Campo", "previous": "Valor atual", "proposed": "Valor lido"})
    holder_list = holders() if admin else []
    holder_default = (match_id(holder_list, parsed.get("cnpj"), "cnpj") or match_id(holder_list, parsed.get("holder_name"), "name")
                      or shown.get("holder_id"))
    holder_match = next((row for row in holder_list if row["id"] == holder_default), None)
    selected_holder = holder_default
    new_holder_fields = None
    new_maker_fields = None
    manufacturer_id = None
    if admin:
        create_holder = st.checkbox("Cadastrar novo detentor junto com a ficha", value=bool(draft_holder), key=f"{key}_new_holder")
        if parsed.get("holder_name") and not holder_default and not create_holder:
            st.info("Detentor do texto ainda sem vínculo. Você pode cadastrá-lo nesta ficha quando tiver os dados.")
        if not create_holder:
            holder_match = ui.record_picker(title("holder_id"), holder_list, lambda row: f'{row["name"]} · {row["cnpj"]}',
                                            f"{key}_holder", selected=holder_default, placeholder="Selecione o detentor")
            selected_holder = holder_match["id"] if holder_match else None
        if holder_match and not create_holder:
            st.caption(f'CNPJ {holder_match["cnpj"]} · AFE {holder_match["afe"] or "não informada"}')
    else:
        create_holder = False
        if baseline.get("holder"):
            st.caption(f'{baseline["holder"]} · CNPJ {baseline["cnpj"]} · AFE {baseline["afe"] or "não informada"}')

    if not product:
        manufacturer_id = (match_id(makers, parsed.get("identifier"), "identifier") or match_id(makers, parsed.get("manufacturer"), "name")
                           or product_values.get("manufacturer_id"))
        suggestion = bool(draft_maker or parsed.get("manufacturer") and not manufacturer_id)
        create_maker = not makers or st.checkbox("Cadastrar novo fabricante junto com o produto", value=suggestion, key=f"{key}_new_maker")
        if not create_maker:
            maker = ui.record_picker(title("manufacturer_id"), makers, lambda row: f'{row["name"]} · {row["country"]}',
                                    f"{key}_manufacturer", selected=manufacturer_id, placeholder="Selecione o fabricante")
            manufacturer_id = maker["id"] if maker else None
    else:
        create_maker = False
        manufacturer_id = base_product["manufacturer_id"]
        if admin:
            maker = ui.record_picker(title("manufacturer_id"), makers, lambda row: f'{row["name"]} · {row["country"]}',
                                    f"{key}_manufacturer", selected=manufacturer_id, placeholder="Selecione o fabricante")
            manufacturer_id = maker["id"] if maker else None
        else:
            st.caption("Fabricante legal — " + str(base_product["manufacturer"]))
    maker_layout, maker_custom = form_config.open_record("manufacturers", None) if create_maker else (None, None)

    with st.form(f"{key}_{layout.revision}"):
        ui.section("product_identification", "Identificação do dispositivo")
        left, right = st.columns(2)
        code = left.text_input(title("code"), value=product_values.get("code", ""), max_chars=100, key=widget_key("code")).strip()
        name = right.text_input(title("name"), value=parsed.get("name", product_values.get("name", "")), max_chars=240, key=widget_key("name")).strip()
        classification = anvisa.risk(parsed.get("risk_class", "")) or product_values.get("risk_class")
        risks = ["III", "IV"]
        risk = left.selectbox(title("risk_class"), risks, index=risks.index(classification) if classification in risks else None, key=widget_key("risk_class"))
        category = right.text_input(title("category"), value=product_values.get("category", ""), max_chars=160, key=widget_key("category")).strip()
        status = left.selectbox(title("status"), PRODUCT_STATUS,
                                index=PRODUCT_STATUS.index(product_values.get("status", PRODUCT_STATUS[0])), key=widget_key("status"))
        owner = right.text_input(title("owner"), value=product_values.get("owner", ""), max_chars=240, key=widget_key("owner")).strip()
        notes = st.text_area(title("notes"), value=product_values.get("notes", ""), max_chars=3500, key=widget_key("notes")).strip()
        product_record = dict(code=code or product_values.get("code", ""), name=name, risk_class=risk, category=category,
                              manufacturer_id=manufacturer_id, status=status, owner=owner, notes=notes)
        maker_submission = None
        if create_maker:
            ui.section("new_manufacturer", "Novo fabricante")
            left, right = st.columns(2)
            new_maker_fields = dict(
                name=left.text_input("Razão social do fabricante *", value=parsed.get("manufacturer", draft_maker.get("name", "")), max_chars=240).strip(),
                country=right.text_input("País do fabricante *", value=parsed.get("country", draft_maker.get("country", "")), max_chars=100).strip(),
                identifier=left.text_input("CNPJ ou código único ANVISA", value=parsed.get("identifier", draft_maker.get("identifier", "")), max_chars=60).strip(),
                site=right.text_input("Endereço da unidade fabril", value=parsed.get("site", draft_maker.get("site", "")), max_chars=500).strip(),
                contact="", notes="",
            )
            maker_submission = forms_ui.render("manufacturers", maker_layout, maker_custom, f"{key}_inline_maker", proposed=draft.get("manufacturer_custom", {}))
        if create_holder:
            ui.section("new_holder", "Novo detentor")
            left, right = st.columns(2)
            new_holder_fields = dict(
                name=left.text_input("Razão social do detentor *", value=parsed.get("holder_name", draft_holder.get("name", "")), max_chars=240).strip(),
                cnpj=right.text_input("CNPJ do detentor *", value=parsed.get("cnpj", draft_holder.get("cnpj", "")), max_chars=32).strip(),
                afe=left.text_input("AFE do detentor", value=parsed.get("afe", draft_holder.get("afe", "")), max_chars=32).strip(),
            )
        ui.section("anvisa_registration", "Informações do registro ANVISA")
        values = {"holder_id": selected_holder}
        new_attributes = {}
        left, right = st.columns(2)
        for column, (kind, label) in zip((left, right), anvisa.OPTION_LABELS.items()):
            entries = options(kind)
            unmatched = parsed.get(kind)
            selected = match_id(entries, unmatched)
            with column:
                row = ui.record_picker(layout.titles.get(f"{kind}_id", label), entries, lambda option: option["label"], f"{key}_{kind}",
                                       selected=selected or (None if unmatched else shown.get(f"{kind}_id")),
                                       placeholder="Não informado")
                if unmatched and selected is None:
                    st.caption(f'Na fonte consta “{unmatched}”. O vínculo pode ser preenchido mais tarde.')
                    if admin and not row and st.checkbox(f"Cadastrar opção de {label.lower()}", key=f"{key}_new_option_{kind}"):
                        replacement = st.text_input(f"Nova opção de {label.lower()}", value=unmatched,
                                                    max_chars=160, key=f"{key}_option_name_{kind}")
                        new_attributes[kind] = replacement
                values[f"{kind}_id"] = row["id"] if row else None
        left, right = st.columns(2)
        values["registration_number"] = left.text_input(title("registration_number"), value=shown.get("registration_number", ""), max_chars=22, key=widget_key("registration_number"))
        values["process_number"] = right.text_input(title("process_number"), value=shown.get("process_number", ""),
                                                    placeholder="00000.000000/0000-00", max_chars=24, key=widget_key("process_number"))
        for column, field, label in ((left, "valid_from", "Início da vigência"), (right, "valid_until", "Vencimento do registro")):
            default = parsed.get(field) or draft_values.get(field) or (ui.friendly_date(baseline[field]) if baseline.get(field) else "")
            values[field] = column.text_input(layout.titles.get(field, label), value=default, placeholder="DD/MM/AAAA", max_chars=32, key=widget_key(field))
        values["official_url"] = st.text_input(title("official_url"), value=shown.get("official_url", ""), max_chars=1000, key=widget_key("official_url"))
        ui.section("commercial_models", "Modelos e apresentações comerciais")
        values["models"] = st.text_area(title("models"), value=shown.get("models", ""), max_chars=10000, key=widget_key("models"))
        ui.section("related_documents", "Documentações relacionadas")
        values["ifu_dispatches"] = st.text_area(title("ifu_dispatches"),
                                               value=shown.get("ifu_dispatches", ""), max_chars=10000, key=widget_key("ifu_dispatches"))
        extra_submission = forms_ui.render("products", layout, extra, f"{key}_{layout.revision}",
                                           proposed=parsed or draft.get("custom", {}), record_id=product["id"] if product else None)
        saved = st.form_submit_button("Confirmar e salvar cadastro" if parsed else "Salvar cadastro", type="primary")
        draft_requested = account is not None and st.form_submit_button("Salvar como rascunho")
        reset = st.form_submit_button("Cancelar alterações")
    if draft_requested:
        payload = {"revision": baseline.get("revision", 0), "product": product_record, "registration": values,
                   "manufacturer": new_maker_fields, "holder": new_holder_fields, "custom": record_drafts.fields(extra_submission),
                   "manufacturer_custom": record_drafts.fields(maker_submission)}
        record_drafts.save(account, subject, payload)
        st.session_state[f"{mode}_saved_draft"] = payload
        st.success("Rascunho privado salvo. Anexos novos precisam ser selecionados novamente antes de confirmar.")
    if reset:
        st.session_state.pop(f"{mode}_product", None)
        st.session_state.pop(f"{mode}_baseline", None)
        st.session_state.pop("anvisa_parsed_fields", None)
        st.session_state["anvisa_import_revision"] = revision + 1
        st.rerun()
    if saved:
        try:
            missing = [title(field).rstrip(" *") for field in ("name", "risk_class") if not product_record[field]]
            if not new_maker_fields and not manufacturer_id:
                missing.append("Fabricante legal")
            if new_maker_fields:
                missing.extend(label for field, label in (("name", "Razão social do fabricante"), ("country", "País do fabricante"))
                               if not new_maker_fields[field])
            if new_holder_fields:
                missing.extend(label for field, label in (("name", "Razão social do detentor"), ("cnpj", "CNPJ do detentor"))
                               if not new_holder_fields[field])
            if missing:
                raise ValueError("Preencha os campos pendentes: " + ", ".join(missing) + ". Você pode salvar como rascunho.")
            anvisa.save_registration(values, actor, product_id=product["id"] if product else None,
                                     revision=baseline.get("revision", 0), product=product_record, manufacturer=new_maker_fields,
                                     holder=new_holder_fields, new_technical_name=new_attributes.get("technical_name"),
                                     new_registration_status=new_attributes.get("registration_status"),
                                     source="Texto da consulta" if parsed else "Manual", scope=ui.SCOPE.get(),
                                     product_expected=product_expected, custom=extra_submission,
                                     manufacturer_custom=maker_submission)
        except ValueError as error:
            st.error(str(error))
        except db.INTEGRITY_ERRORS:
            st.error("Confira se o código, o número ANVISA ou o CNPJ já estão cadastrados. Nenhuma alteração foi gravada.")
        else:
            record_drafts.clear(account, subject)
            st.session_state.pop(f"{mode}_saved_draft", None)
            st.session_state.pop(f"{mode}_baseline", None)
            st.session_state.pop(f"{mode}_product", None)
            st.session_state.pop("anvisa_parsed_fields", None)
            st.session_state.pop("anvisa_ambiguous_fields", None)
            st.session_state["anvisa_import_revision"] = revision + 1
            ui.flash("Cadastro do produto salvo.")


def page(products, makers, can_edit, admin, actor, *, catalog=None):
    rows = registry_rows()
    ui.table(catalog if catalog is not None else rows, COLUMNS, "Nenhum produto encontrado. Comece com um novo cadastro.")
    by_product = {row["product_id"]: row for row in rows}
    portfolio = [{**entry, **by_product.get(entry["id"], {})} for entry in products]
    st.download_button("Exportar produtos e registros", export.sheets({"Produtos e registros": (COLUMNS, portfolio)}),
                       "produtos-e-registros.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    if not products and not admin:
        return
    if admin:
        product = ui.edit_picker(products, lambda row: f'{row["code"]} · {row["name"]}', "anvisa_product_target",
                                 create="Novo produto com ficha ANVISA", query_key="produto")
    else:
        product = ui.record_picker("Produto", products, lambda row: f'{row["code"]} · {row["name"]}', "anvisa_product_target")
    layout, extra = form_config.open_record("products", product["id"] if product else None)
    if can_edit:
        forms_ui.open_editor("products", PRODUCT_LABELS, "produto_integrado")
        parsed = pasted_fields(layout)
        entry = by_product.get(product["id"], {}) if product else {}
        registration_form(entry, product, makers, admin, actor, parsed, layout, extra)
    elif product:
        forms_ui.render("products", layout, extra, f'prod_read_{product["id"]}', read_only=True, record_id=product["id"])
    if product:
        portfolio_ui.model_records(product, can_edit)
        related_product(product["id"])
        if (entry := by_product.get(product["id"], {})) and entry["official_url"]:
            st.link_button("Consultar na Anvisa", entry["official_url"])
        st.link_button("Documentos do produto", f'?pagina=documentos&produto={product["id"]}')
        history = db.rows(
            "SELECT * FROM anvisa_registration_events WHERE product_id = ? ORDER BY id DESC", (product["id"],),
        )
        with st.expander("Histórico da ficha"):
            ui.table(history, {"recorded_at": "Data e hora", "actor": "Responsável", "source": "Origem"},
                     "Nenhum evento registrado para esta ficha.")
            if history:
                item = ui.record_picker("Alteração a consultar", history,
                                        lambda entry: f'{entry["recorded_at"]} · Evento {entry["id"]}', "anvisa_history")
                changes = json.loads(item["changes"])
                ui.table([{"field": "Detentor de registro" if k == "holder" else anvisa.LABELS.get(k, (k,))[0], **val}
                          for k, val in changes.items()],
                         {"field": "Campo", "anterior": "Valor anterior", "novo": "Novo valor"})


def related_product(ident):
    with st.expander("Acompanhamento regulatório"):
        ui.table(db.rows("SELECT subject, process_number, expediente, registration, status FROM processes WHERE product_id = ? ORDER BY id DESC", (ident,)),
                 {"subject": "Processo ou petição", "process_number": "Número", "expediente": "Expediente", "status": "Situação"},
                 "Nenhum processo ou petição para o produto.")
        ui.table(db.rows("SELECT r.title, r.due, r.status FROM requirements r JOIN processes p ON p.id = r.process_id WHERE p.product_id = ?", (ident,)),
                 {"title": "Exigência", "due": "Prazo", "status": "Situação"}, "Nenhuma exigência para o produto.")
        ui.table(db.rows("SELECT name, deadline, status FROM projects WHERE product_id = ?", (ident,)),
                 {"name": "Projeto", "deadline": "Prazo", "status": "Situação"}, "Nenhum projeto para o produto.")
    with st.expander("Documentos e versões vinculados"):
        ui.table(db.versions(ident), {"kind": "Tipo", "title": "Documento", "revision": "Revisão", "version": "Versão",
                                    "uploaded_at": "Inclusão"}, "Nenhum documento para o produto.")
