"""Related regulatory records shown alongside products and manufacturers."""
import streamlit as st

from regulatory import db, ui

PROFILE_FIELDS = {
    "city": "Cidade", "province": "Estado ou província", "postal_code": "Código postal", "website": "Website",
    "email": "E-mails", "phone": "Telefones",
}
SITE_FIELDS = {"name": "Identificação da unidade", "legal_name": "Razão social", "address": "Endereço fabril",
               "country": "País", "city": "Cidade", "identifier": "Código ANVISA", "activities": "Atividades na unidade"}


def model_records(product, can_edit):
    from regulatory.records_ui import field, record_form

    ident = product["id"]
    with st.expander("Modelos e apresentações cadastrados"):
        rows = db.rows("SELECT * FROM product_models WHERE product_id = ? ORDER BY name", (ident,))
        labels = {"name": "Modelo", "code": "Código", "presentation": "Apresentação comercial", "gtin": "GTIN", "udi": "UDI"}
        ui.table(rows, labels, "Nenhum modelo estruturado para este produto.")
        if can_edit:
            current = ui.edit_picker(rows, lambda row: row["name"], f"product_model_{ident}")
            record_form("product_models", current | {"product_id": ident}, (
                field("product_id", "Produto", "fk", ([product], lambda row: row["name"])),
                *(field(key, text + (" *" if key == "name" else "")) for key, text in labels.items()),
            ), f"product_model_form_{ident}", ("product_id", "name"))


def profile(maker, admin):
    ident = maker["id"]
    rows = db.rows("SELECT * FROM manufacturer_profiles WHERE manufacturer_id = ?", (ident,))
    current = rows[0] if rows else {}
    with st.expander("Endereço e meios de contato"):
        if not admin:
            ui.table(rows, PROFILE_FIELDS)
            return
        baseline_key = f"maker_profile_original_{ident}"
        expected = st.session_state.setdefault(baseline_key, current)
        with st.form(f"maker_profile_{ident}"):
            columns = st.columns(2)
            values = {}
            for index, (key, label) in enumerate(PROFILE_FIELDS.items()):
                with columns[index % 2]:
                    values[key] = ui.text_input(label, expected, key)
            saved = st.form_submit_button("Salvar endereço e contatos", type="primary")
            reset = st.form_submit_button("Reabrir informações")
        if reset:
            st.session_state.pop(baseline_key, None)
            st.rerun()
        if saved:
            try:
                ui.valid_url(values["website"])
                with db.connect() as con:
                    db.lock_write(con, f"manufacturer_profile:{ident}")
                    fresh = con.execute("SELECT * FROM manufacturer_profiles WHERE manufacturer_id = ?", (ident,)).fetchone()
                    if dict(fresh or {}) != expected:
                        raise ValueError("Essas informações foram alteradas. Reabra o formulário para consultar a versão atual.")
                    con.execute("""INSERT INTO manufacturer_profiles(manufacturer_id, city, province, postal_code, website, email, phone)
                                   VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(manufacturer_id) DO UPDATE SET
                                   city = excluded.city, province = excluded.province, postal_code = excluded.postal_code,
                                   website = excluded.website, email = excluded.email, phone = excluded.phone""",
                                (ident, *values.values()))
            except ValueError as error:
                st.error(str(error))
            else:
                st.session_state.pop(baseline_key, None)
                ui.flash("Endereço e contatos salvos.")


def sites(maker, products, admin):
    maker_id = maker["id"]
    rows = db.rows("SELECT * FROM manufacturing_sites WHERE manufacturer_id = ? ORDER BY name", (maker_id,))
    with st.expander("Unidades fabris"):
        ui.table(rows, SITE_FIELDS, "Nenhuma unidade fabril cadastrada.")
        choice = ui.edit_picker(rows, lambda row: row["name"], f"fab_site_{maker_id}") if admin else ui.record_picker(
            "Unidade fabril", rows, lambda row: row["name"], f"fab_site_read_{maker_id}",
        )
        ident = choice["id"] if choice else None
        available = {row["id"]: row["name"] for row in products}
        assigned = [row["product_id"] for row in db.rows("SELECT product_id FROM site_products WHERE site_id = ?", (ident,))
                    if row["product_id"] in available] if ident else []
        if not admin:
            st.text("Produtos vinculados — " + (", ".join(available[key] for key in assigned) or "nenhum"))
            return rows
        baseline_key = f"fab_site_original_{maker_id}_{ident}"
        expected = st.session_state.setdefault(baseline_key, (choice, assigned))
        with st.form(f"fab_site_form_{maker_id}_{ident}"):
            columns = st.columns(2)
            values = {"manufacturer_id": maker_id}
            for number, (key, label) in enumerate(SITE_FIELDS.items()):
                with columns[number % 2]:
                    values[key] = ui.text_input(label, expected[0], key)
            selected = st.multiselect("Produtos desta unidade", list(available), default=[i for i in expected[1] if i in available],
                                      format_func=available.get)
            saved = st.form_submit_button("Salvar unidade fabril", type="primary")
            reset = st.form_submit_button("Reabrir unidade")
        if reset:
            st.session_state.pop(baseline_key, None)
            st.rerun()
        if saved:
            try:
                ui.required(values, ("name",))
                with db.connect() as con:
                    db.lock_write(con, f"manufacturing_site:{maker_id}")
                    previous = {key: expected[0][key] for key in db.TABLES["manufacturing_sites"]} if ident else None
                    if ident is not None:
                        actual = {row["product_id"] for row in con.execute("SELECT product_id FROM site_products WHERE site_id = ?", (ident,))}
                        if actual != set(expected[1]):
                            raise ValueError("Os vínculos mudaram. Reabra o cadastro da unidade.")
                    site = db.save_into(con, "manufacturing_sites", values, ident, expected=previous)
                    for product_id in selected:
                        if not con.execute("SELECT 1 FROM products WHERE id = ? AND manufacturer_id = ?", (product_id, maker_id)).fetchone():
                            raise ValueError("Um produto selecionado deixou de pertencer ao fabricante.")
                    con.execute("DELETE FROM site_products WHERE site_id = ?", (site,))
                    con.executemany("INSERT INTO site_products (site_id, product_id) VALUES (?, ?)",
                                    ((site, product_id) for product_id in selected))
            except ValueError as error:
                st.error(str(error))
            else:
                st.session_state.pop(baseline_key, None)
                ui.flash("Unidade fabril salva.")
    return rows


def cbpf_requests(maker, units, admin):
    from regulatory.records_ui import field, record_form
    maker_id = maker["id"]
    rows = db.rows("""SELECT r.*, s.name AS site_name FROM cbpf_requests r
                      LEFT JOIN manufacturing_sites s ON s.id = r.site_id WHERE r.manufacturer_id = ? ORDER BY r.id DESC""", (maker_id,))
    with st.expander("Solicitações e renovações CBPF"):
        ui.table(rows, {"subject": "Assunto", "site_name": "Unidade fabril", "request_type": "Tipo de solicitação",
                        "process_number": "Processo", "expediente": "Expediente", "protocol_date": "Protocolo",
                        "request_status": "Situação da solicitação", "queue_position": "Posição na fila", "updated_at": "Última atualização"},
                 "Nenhuma solicitação de CBPF registrada.")
        if admin:
            current = ui.edit_picker(rows, lambda row: row["subject"], f"cbpf_request_{maker_id}")
            record_form("cbpf_requests", current | {"manufacturer_id": maker_id}, (
                field("manufacturer_id", "Fabricante", "fk", ([maker], lambda row: row["name"])),
                field("site_id", "Unidade fabril", "optional_fk", (units, lambda row: row["name"])),
                field("process_number", "Número do processo"), field("expediente", "Expediente"),
                field("subject", "Código e descrição do assunto *"), field("request_type", "Tipo de solicitação"),
                field("protocol_date", "Data de protocolo", "date"), field("request_status", "Situação da solicitação"),
                field("queue_position", "Posição na fila de análise"), field("updated_at", "Última atualização", "date"),
                field("official_url", "Link oficial"), field("notes", "Observações", "area"),
            ), f"cbpf_request_form_{maker_id}", ("manufacturer_id", "subject"), lambda values: ui.valid_url(values["official_url"]))
