"""Interface das fichas e dos cadastros de referência da Anvisa."""
import json

import streamlit as st

from regulatory import anvisa, db, export, ui


COLUMNS = {
    "code": "Código", "name": "Dispositivo", "technical_name": "Nome técnico", "risk_class": "Classe",
    "holder": "Detentor", "cnpj": "CNPJ", "afe": "AFE", "manufacturer": "Fabricante", "registration_number": "Registro",
    "registration_status": "Situação do registro", "process_number": "Processo ANVISA", "valid_from_label": "Início da vigência",
    "valid_until_label": "Vencimento", "official_url": "Consulta oficial",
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
    baseline = st.session_state.setdefault(key, current)
    with st.form(key):
        columns = st.columns(2)
        values = {}
        for index, (field, label) in enumerate(HOLDER_LABELS.items()):
            with columns[index % 2]:
                values[field] = ui.text_input(label, baseline, field)
        saved = st.form_submit_button("Salvar detentor", type="primary")
        reset = st.form_submit_button("Reabrir cadastro")
    if reset:
        st.session_state.pop(key, None)
        st.rerun()
    if saved:
        try:
            anvisa.save_holder(values, baseline)
        except ValueError as error:
            st.error(str(error))
        except db.INTEGRITY_ERRORS:
            st.error("Já existe um detentor com este CNPJ.")
        else:
            st.session_state.pop(key, None)
            ui.flash("Detentor salvo.")


def master_options():
    ui.heading("Atributos ANVISA", "Gerencie as opções de nome técnico e de situação do registro.")
    kind = st.selectbox("Atributo", list(anvisa.OPTION_LABELS), format_func=anvisa.OPTION_LABELS.get)
    entries = options(kind)
    current = ui.edit_picker(entries, lambda row: row["label"], f"anvisa_master_{kind}")
    key = f'anvisa_option_form_{kind}_{current.get("id")}'
    baseline = st.session_state.setdefault(key, current)
    with st.form(key):
        label = ui.text_input("Nome da opção", baseline, "label")
        saved = st.form_submit_button("Salvar opção", type="primary")
        reset = st.form_submit_button("Reabrir opção")
    if reset:
        st.session_state.pop(key, None)
        st.rerun()
    if saved:
        try:
            anvisa.save_option(kind, label, baseline)
        except ValueError as error:
            st.error(str(error))
        except db.INTEGRITY_ERRORS:
            st.error("Já existe uma opção com este nome.")
        else:
            st.session_state.pop(key, None)
            ui.flash("Opção salva.")


def match_id(entries, value, key="label"):
    if not value:
        return None
    def canonical(text):
        cleaned = anvisa.normalized(text)
        return cleaned.replace(" ", "") if key in {"identifier", "cnpj"} else cleaned

    matches = [row["id"] for row in entries if canonical(row[key]) == canonical(value)]
    return matches[0] if len(matches) == 1 else None


def pasted_fields():
    with st.expander("Colar dados da consulta ANVISA"):
        st.caption("Cole texto rotulado ou uma tabela de duas colunas. A leitura ocorre neste sistema.")
        text = st.text_area("Texto copiado da consulta ANVISA", max_chars=50000, key="anvisa_pasted_text")
        if st.button("Interpretar informações", key="anvisa_parse"):
            extracted, ambiguous = anvisa.parse(text)
            st.session_state["anvisa_parsed_fields"] = extracted
            st.session_state["anvisa_ambiguous_fields"] = ambiguous
            st.session_state["anvisa_import_revision"] = st.session_state.get("anvisa_import_revision", 0) + 1
            if not extracted:
                st.warning("Nenhum campo foi identificado. Inclua os rótulos usados pela consulta pública.")
        if st.session_state.get("anvisa_ambiguous_fields"):
            labels = [anvisa.LABELS[key][0] for key in st.session_state["anvisa_ambiguous_fields"]]
            st.warning("Há valores conflitantes. Preencha manualmente os campos " + ", ".join(labels) + ".")
        parsed = st.session_state.get("anvisa_parsed_fields", {})
        if parsed:
            ui.table([{"field": anvisa.LABELS[key][0], "value": val} for key, val in parsed.items()],
                     {"field": "Campo identificado", "value": "Valor da fonte"})
            if st.button("Limpar leitura", key="anvisa_reset_parse"):
                st.session_state.pop("anvisa_parsed_fields", None)
                st.session_state.pop("anvisa_ambiguous_fields", None)
                st.session_state["anvisa_import_revision"] += 1
                st.rerun()
        return parsed


def registration_form(existing, product, makers, admin, actor, parsed):
    mode = f'anvisa_form_{product["id"] if product else "new"}'
    revision = st.session_state.get("anvisa_import_revision", 0)
    key = f"{mode}_{revision}"
    baseline = st.session_state.setdefault(f"{mode}_baseline", existing)
    shown = {**baseline, **{k: v for k, v in parsed.items() if k not in ("valid_from", "valid_until")}}
    if baseline:
        tabular_keys = [k for k in anvisa.DETAIL_FIELDS[3:] if k in parsed]
        tabular_keys += [k for k in anvisa.OPTION_LABELS if k in parsed]
        if tabular_keys:
            ui.table([{"field": anvisa.LABELS[k][0], "previous": baseline.get(k) or "—", "proposed": parsed[k]}
                      for k in tabular_keys], {"field": "Campo", "previous": "Valor atual", "proposed": "Valor lido"})
    holder_list = holders() if admin else []
    holder_default = match_id(holder_list, parsed.get("cnpj"), "cnpj") or baseline.get("holder_id")
    holder_match = next((row for row in holder_list if row["id"] == holder_default), None)
    selected_holder = holder_default
    new_holder_fields = None
    new_maker_fields = None
    manufacturer_id = None
    if admin:
        create_holder = st.checkbox("Cadastrar novo detentor junto com a ficha", key=f"{key}_new_holder")
        if not create_holder:
            holder_match = ui.record_picker("Detentor cadastrado", holder_list, lambda row: f'{row["name"]} · {row["cnpj"]}',
                                            f"{key}_holder", selected=holder_default, placeholder="Selecione o detentor")
            selected_holder = holder_match["id"] if holder_match else None
        if holder_match and not create_holder:
            st.caption(f'CNPJ {holder_match["cnpj"]} · AFE {holder_match["afe"] or "não informada"}')
    else:
        create_holder = False
        if baseline.get("holder"):
            st.caption(f'{baseline["holder"]} · CNPJ {baseline["cnpj"]} · AFE {baseline["afe"] or "não informada"}')

    if not product:
        create_maker = not makers or st.checkbox("Cadastrar novo fabricante junto com o produto", key=f"{key}_new_maker")
        if not create_maker:
            manufacturer_id = match_id(makers, parsed.get("identifier"), "identifier") or match_id(makers, parsed.get("manufacturer"), "name")
            maker = ui.record_picker("Fabricante legal cadastrado *", makers, lambda row: f'{row["name"]} · {row["country"]}',
                                    f"{key}_manufacturer", selected=manufacturer_id, placeholder="Selecione o fabricante")
            manufacturer_id = maker["id"] if maker else None
    else:
        create_maker = False

    with st.form(key):
        left, right = st.columns(2)
        product_record = None
        if not product:
            code = left.text_input("Código interno (opcional)", max_chars=100).strip()
            name = right.text_input("Nome do dispositivo médico *", value=parsed.get("name", ""), max_chars=240).strip()
            classification = anvisa.risk(parsed.get("risk_class", ""))
            risk = left.selectbox("Classe de risco *", ["III", "IV"], index=["III", "IV"].index(classification) if classification else None)
            category = right.text_input("Categoria interna (opcional)", max_chars=160).strip()
            product_record = dict(code=code, name=name, risk_class=risk, category=category, manufacturer_id=manufacturer_id,
                                  status="Em desenvolvimento", owner="", notes="")
        if create_maker:
            st.subheader("Novo fabricante")
            left, right = st.columns(2)
            new_maker_fields = dict(
                name=left.text_input("Razão social do fabricante *", value=parsed.get("manufacturer", ""), max_chars=240).strip(),
                country=right.text_input("País do fabricante *", value=parsed.get("country", ""), max_chars=100).strip(),
                identifier=left.text_input("CNPJ ou código único ANVISA", value=parsed.get("identifier", ""), max_chars=60).strip(),
                site=right.text_input("Endereço da unidade fabril", value=parsed.get("site", ""), max_chars=500).strip(),
                contact="", notes="",
            )
        if create_holder:
            st.subheader("Novo detentor")
            left, right = st.columns(2)
            new_holder_fields = dict(
                name=left.text_input("Razão social do detentor *", value=parsed.get("holder_name", ""), max_chars=240).strip(),
                cnpj=right.text_input("CNPJ do detentor *", value=parsed.get("cnpj", ""), max_chars=32).strip(),
                afe=left.text_input("AFE do detentor", value=parsed.get("afe", ""), max_chars=32).strip(),
            )
        st.subheader("Ficha de registro")
        values = {"holder_id": selected_holder}
        new_technical_name = None
        left, right = st.columns(2)
        for column, (kind, label) in zip((left, right), anvisa.OPTION_LABELS.items()):
            entries = options(kind)
            unmatched = parsed.get(kind)
            selected = match_id(entries, unmatched)
            with column:
                row = ui.record_picker(label, entries, lambda option: option["label"], f"{key}_{kind}",
                                       selected=selected or (None if unmatched else baseline.get(f"{kind}_id")),
                                       placeholder="Não informado")
                if unmatched and selected is None:
                    st.caption(f'Na fonte consta “{unmatched}”. Use um atributo cadastrado após conferir o valor.')
                    if admin and kind == "technical_name" and not row and st.checkbox("Cadastrar o nome técnico identificado"):
                        new_technical_name = unmatched
                values[f"{kind}_id"] = row["id"] if row else None
        left, right = st.columns(2)
        values["registration_number"] = left.text_input("Número da notificação ou do registro", value=shown.get("registration_number", ""), max_chars=22)
        values["process_number"] = right.text_input("Número do processo", value=shown.get("process_number", ""),
                                                    placeholder="00000.000000/0000-00", max_chars=24)
        for column, field, label in ((left, "valid_from", "Início da vigência"), (right, "valid_until", "Vencimento do registro")):
            default = parsed.get(field) or (ui.friendly_date(baseline[field]) if baseline.get(field) else "")
            values[field] = column.text_input(label, value=default, placeholder="DD/MM/AAAA", max_chars=32)
        values["official_url"] = st.text_input("Link oficial da consulta", value=shown.get("official_url", ""), max_chars=1000)
        values["models"] = st.text_area("Modelos, códigos e apresentações", value=shown.get("models", ""), max_chars=10000)
        values["ifu_dispatches"] = st.text_area("Instruções de uso, expedientes e datas de inclusão",
                                               value=shown.get("ifu_dispatches", ""), max_chars=10000)
        saved = st.form_submit_button("Confirmar e salvar" if parsed else "Salvar ficha ANVISA", type="primary")
        reset = st.form_submit_button("Cancelar alterações")
    if reset:
        st.session_state.pop(f"{mode}_baseline", None)
        st.session_state.pop("anvisa_parsed_fields", None)
        st.session_state["anvisa_import_revision"] = revision + 1
        st.rerun()
    if saved:
        try:
            if product_record:
                ui.required(product_record, ("name", "risk_class"))
                if not new_maker_fields and not manufacturer_id:
                    raise ValueError("Selecione um fabricante legal.")
            if new_maker_fields:
                ui.required(new_maker_fields, ("name", "country"))
            if parsed.get("holder_name") and not selected_holder and not new_holder_fields:
                raise ValueError("Selecione o detentor identificado ou confirme a criação do cadastro correspondente.")
            if (parsed.get("technical_name") and not values["technical_name_id"] and not new_technical_name
                    or parsed.get("registration_status") and not values["registration_status_id"]):
                raise ValueError("Cadastre ou selecione os atributos identificados. Para salvar um rascunho sem esses atributos, limpe a leitura.")
            anvisa.save_registration(values, actor, product_id=product["id"] if product else None,
                                     revision=baseline.get("revision", 0), product=product_record, manufacturer=new_maker_fields,
                                     holder=new_holder_fields, new_technical_name=new_technical_name,
                                     source="Texto da consulta" if parsed else "Manual", scope=ui.SCOPE.get())
        except ValueError as error:
            st.error(str(error))
        except db.INTEGRITY_ERRORS:
            st.error("Confira se o código, o número ANVISA ou o CNPJ já estão cadastrados. Nenhuma alteração foi gravada.")
        else:
            st.session_state.pop(f"{mode}_baseline", None)
            st.session_state.pop("anvisa_parsed_fields", None)
            st.session_state.pop("anvisa_ambiguous_fields", None)
            st.session_state["anvisa_import_revision"] = revision + 1
            ui.flash("Ficha ANVISA salva.")


def page(products, makers, can_edit, admin, actor):
    ui.heading("Produtos e Registros ANVISA", "Consulte a ficha de regularização e prepare rascunhos com os dados disponíveis.")
    rows = registry_rows()
    ui.table(rows, COLUMNS, "Nenhuma ficha de registro preenchida. Você pode começar com um rascunho.")
    by_product = {row["product_id"]: row for row in rows}
    portfolio = [{**entry, **by_product.get(entry["id"], {})} for entry in products]
    st.download_button("Exportar produtos e registros", export.sheets({"Produtos e registros": (COLUMNS, portfolio)}),
                       "produtos-e-registros.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    if not products and not admin:
        return
    if admin:
        product = ui.edit_picker(products, lambda row: f'{row["code"]} · {row["name"]}', "anvisa_product_target",
                                 create="Novo produto com ficha ANVISA")
    else:
        product = ui.record_picker("Produto", products, lambda row: f'{row["code"]} · {row["name"]}', "anvisa_product_target")
    if can_edit:
        parsed = pasted_fields()
        entry = by_product.get(product["id"], {}) if product else {}
        registration_form(entry, product, makers, admin, actor, parsed)
    if product:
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
