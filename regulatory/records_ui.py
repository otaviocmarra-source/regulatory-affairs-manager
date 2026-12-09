import json
from urllib.parse import urlencode, urlsplit

import streamlit as st

from regulatory import anvisa_ui, calendar_ui, db, knowledge, lifecycle_ui, ui
from regulatory.templates import CERT_STATUS, LABEL_STATUS, LAW_STATUS, PROCESS_STATUS, PRODUCT_STATUS, REQUIREMENT_STATUS


def field(field_id, label, kind="text", options=None):
    return field_id, label, kind, options


def open_prerequisite(page, label, **filters):
    query = urlencode({"pagina": page, **filters})
    st.html(f'<a class="ram-textlink" href="?{ui.h(query)}" target="_self">{ui.h(label)}{ui.icon("arrow_forward")}</a>')


def record_form(table, current, fields, prefix, required, prepare=None):
    ident = current.get("id")
    baseline_key = f"ram_edit_baseline_{prefix}"
    revision_key = f"ram_form_revision_{prefix}"
    baseline = st.session_state.get(baseline_key)
    if ident is None:
        st.session_state.pop(baseline_key, None)
    elif not baseline or baseline["id"] != ident:
        st.session_state[baseline_key] = dict(current)
    original = st.session_state.get(baseline_key)
    expected = {key: original[key] for key in db.TABLES[table]} if original else None
    shown = original or current
    revision = st.session_state.get(revision_key, 0)

    def reset_editor():
        st.session_state.pop(baseline_key, None)
        st.session_state[revision_key] = revision + 1

    with st.form(f"{prefix}_{ident}_{revision}"):
        columns = st.columns(2)
        values = {}
        for index, (key, label, kind, options) in enumerate(fields):
            with columns[index % 2]:
                if kind == "date":
                    value = ui.date_input(label, shown, key)
                elif kind == "select":
                    value = ui.select_value(label, options, shown, key)
                elif kind in ("fk", "optional_fk"):
                    match = ui.record_picker(label, options[0], options[1], f"{prefix}_{key}_{ident}_{revision}",
                                             selected=shown.get(key), placeholder="Opcional" if kind == "optional_fk" else None)
                    value = match["id"] if match else None
                else:
                    value = ui.text_input(label, shown, key, area=kind == "area",
                                          max_chars=2500 if kind == "area" else 500)
                values[key] = value
        save, cancel = st.columns(2)
        saved = save.form_submit_button("Salvar alterações" if ident else "Salvar registro", type="primary")
        cancelled = cancel.form_submit_button("Cancelar")
    if cancelled:
        reset_editor()
        ui.flash("Alterações descartadas.")
    if saved:
        ui.save_record(table, current, values, required, prepare=prepare, expected=expected, on_saved=reset_editor)


def panel(title, description, records, columns, formatter, prefix, can_edit, editor, *, hide_table=False):
    ui.heading(title, description)
    if not hide_table:
        ui.table(records, columns)
    if can_edit:
        with st.expander("Cadastrar ou editar", expanded=True):
            current = ui.edit_picker(records, formatter, f"{prefix}_edit")
            editor(current)


def manufacturers():
    if ui.SCOPE.get() is None:
        return db.rows("""SELECT m.* FROM manufacturers m WHERE NOT EXISTS (
            SELECT 1 FROM removed_records rm WHERE rm.entity = 'manufacturers' AND rm.record_id = m.id
        ) ORDER BY name, id""")
    return ui.scoped("SELECT DISTINCT m.* FROM manufacturers m JOIN products p ON p.manufacturer_id = m.id",
                     "p.id", suffix="ORDER BY m.name, m.id")


def first_product():
    st.info("Cadastre o primeiro produto e seu fabricante no mesmo formulário.")
    with st.form("first_product", clear_on_submit=False):
        st.subheader("Novo produto")
        left, right = st.columns(2)
        code = left.text_input("Código interno (opcional)", max_chars=100).strip()
        name = right.text_input("Nome comercial do dispositivo *", max_chars=240).strip()
        risk = left.selectbox("Classe de risco *", ("III", "IV"))
        category = right.text_input("Categoria (opcional)", max_chars=160).strip()
        st.subheader("Fabricante legal")
        left, right = st.columns(2)
        maker = left.text_input("Razão social do fabricante *", max_chars=240).strip()
        country = right.text_input("País *", max_chars=100).strip()
        identifier = left.text_input("CNPJ ou código único ANVISA", max_chars=60).strip()
        site = right.text_input("Endereço da unidade fabril", max_chars=500).strip()
        if st.form_submit_button("Cadastrar produto e fabricante", type="primary"):
            try:
                product = dict(code=code, name=name, risk_class=risk, category=category,
                               status="Em desenvolvimento", owner="", notes="")
                manufacturer = dict(name=maker, country=country, identifier=identifier, site=site, contact="", notes="")
                ui.required(product, ("name",))
                ui.required(manufacturer, ("name", "country"))
                db.save_product_with_manufacturer(product, manufacturer)
            except ValueError as exc:
                st.error(str(exc))
            except db.INTEGRITY_ERRORS:
                st.error("Confira se o código interno já está em uso. O fabricante e o produto não foram gravados.")
            else:
                ui.flash("Produto e fabricante cadastrados.")


def products(can_edit, admin, account_name):
    ui.heading("Produtos e fabricantes", "Mantenha o portfólio de classes III e IV e os dados dos estabelecimentos fabris.")
    makers = manufacturers()
    if admin:
        open_prerequisite("produtos", "+ Novo produto", product_tabs="Produtos")
        open_prerequisite("produtos", "Cadastro e Registros ANVISA", product_tabs="Registros ANVISA")
    labels = ["Produtos", "Fabricantes", "Registros ANVISA"]
    if admin:
        labels.extend(("Detentores de registro", "Atributos ANVISA"))
    products_tab, manufacturers_tab, registry_tab, *master_tabs = ui.tab_group(
        labels, key="product_tabs",
        default="Fabricantes" if admin and not makers else "Produtos",
    )
    with products_tab:
        products = ui.product_list()
        search = ui.draft_text("Buscar por produto, código ou fabricante", "busca_produtos", multiline=False, placeholder="Digite um termo")
        q = search.strip().casefold()
        filtered = [r for r in products if any(q in r[key].casefold() for key in ("name", "code", "manufacturer"))]
        ui.table(filtered, {"code": "Código", "name": "Produto", "risk_class": "Classe", "category": "Categoria",
                            "manufacturer": "Fabricante", "status": "Status", "owner": "Responsável"})
        if can_edit:
            if not makers:
                if admin:
                    first_product()
                else:
                    st.info("Solicite ao administrador acesso a um produto para editar seu cadastro.")
            else:
                with st.expander("Cadastrar ou editar produto", expanded=True):
                    if admin:
                        current = ui.edit_picker(products, lambda r: f'{r["code"]} · {r["name"]}', "product_edit")
                    elif not products:
                        return
                    else:
                        current = ui.record_picker("Produto a editar", products, lambda r: f'{r["code"]} · {r["name"]}', "product_edit")
                    valid_makers = makers if admin else [m for m in makers if m["id"] == current["manufacturer_id"]]
                    record_form("products", current, (
                        field("code", "Código interno (opcional)"), field("name", "Nome comercial do dispositivo *"),
                        field("risk_class", "Classe de risco *", "select", ["III", "IV"]),
                        field("category", "Categoria (opcional)"),
                        field("manufacturer_id", "Fabricante legal *", "fk", (valid_makers, lambda r: r["name"])),
                        field("status", "Situação interna", "select", PRODUCT_STATUS), field("owner", "Responsável"),
                        field("notes", "Observações", "area"),
                    ), "product", ("name", "manufacturer_id"),
                        lambda record: record.update(code=current["code"]) if current and not record["code"] else None)
        if admin:
            lifecycle_ui.removal("products", products, "Excluir produto", actor=account_name)
    with manufacturers_tab:
        ui.table(makers, {"name": "Razão social do fabricante", "country": "País", "identifier": "Identificador",
                         "site": "Unidade fabril", "contact": "Contato", "notes": "Observações"})
        if admin:
            with st.expander("Cadastrar ou editar fabricante", expanded=True):
                current = ui.edit_picker(makers, lambda r: r["name"], "manufacturer_edit")
                record_form("manufacturers", current, (
                    field("name", "Razão social do fabricante *"), field("country", "País *"),
                    field("identifier", "CNPJ ou identificador"), field("site", "Endereço da unidade fabril"),
                    field("contact", "Contato"), field("notes", "Observações", "area"),
                ), "manufacturer", ("name", "country"))
            lifecycle_ui.removal("manufacturers", makers, "Excluir fabricante", actor=account_name)
    if registry_tab.open:
        with registry_tab:
            anvisa_ui.page(ui.product_list(), makers, can_edit, admin, account_name)
    if admin:
        holder_tab, attributes_tab = master_tabs
        if holder_tab.open:
            with holder_tab:
                anvisa_ui.master_holders()
        if attributes_tab.open:
            with attributes_tab:
                anvisa_ui.master_options()


PROCESS_LIST = """
SELECT pr.*, p.code AS product_code, p.name AS product FROM processes pr
JOIN products p ON p.id = pr.product_id
"""


def process_label(row):
    return f'{row["product_code"]} · {row["subject"]} · {row["process_number"] or row["id"]}'


def processes(can_edit):
    items = ui.scoped(PROCESS_LIST, "p.id", suffix="ORDER BY pr.id DESC")
    catalog = ui.product_list()

    def editor(current):
        if not catalog:
            st.info("Cadastre um produto para vincular o processo.")
            if ui.SCOPE.get() is None:
                open_prerequisite("produtos", "Cadastrar produto", product_tabs="Produtos")
            return
        record_form("processes", current, (
            field("product_id", "Produto *", "fk", (catalog, lambda r: f'{r["code"]} · {r["name"]}')),
            field("subject", "Assunto *"), field("process_number", "Número do processo"), field("expediente", "Expediente"),
            field("registration", "Número do registro"), field("protocol_date", "Data de protocolo", "date"),
            field("registration_expiry", "Vencimento do registro", "date"),
            field("status", "Status", "select", PROCESS_STATUS),
            field("owner", "Responsável"), field("notes", "Observações", "area"),
        ), "process", ("product_id", "subject"), lambda record: ui.ordered_dates(
            record, "protocol_date", "registration_expiry", "O vencimento precisa ser posterior ou igual à data de protocolo."
        ))

    for row in items:
        row["protocol_display"] = ui.friendly_date(row["protocol_date"])
        row["expiry_display"] = ui.friendly_date(row["registration_expiry"])
    panel("Processos ANVISA", "Acompanhe petições, números de registro e expedientes por produto.", items,
          {"product": "Produto", "subject": "Assunto", "process_number": "Processo", "expediente": "Expediente",
           "registration": "Registro", "protocol_display": "Protocolo", "expiry_display": "Vencimento",
           "status": "Status", "owner": "Responsável"}, process_label, "process", can_edit, editor)
    with st.expander("Registros ANVISA vinculados ao portfólio"):
        ui.table(anvisa_ui.registry_rows(), {key: anvisa_ui.COLUMNS[key] for key in (
            "name", "registration_number", "process_number", "registration_status", "valid_until_label"
        )})


def settings():
    ui.heading("Configurações do Sistema", "Administre os cadastros mestres, o acesso e os recursos habilitados.")
    st.subheader("Cadastros e atributos")
    open_prerequisite("produtos", "Nomes técnicos e situações de registro", product_tabs="Atributos ANVISA")
    open_prerequisite("produtos", "Detentores de registro", product_tabs="Detentores de registro")
    open_prerequisite("produtos", "Fabricantes", product_tabs="Fabricantes")
    st.subheader("Acesso, dados e integrações")
    open_prerequisite("acessos", "Usuários, permissões e histórico de contas")
    open_prerequisite("dados", "Administração e autorização de dados")
    open_prerequisite("ia", "Configurar provedor de inteligência artificial")


def requirements(can_edit):
    processes = ui.scoped(PROCESS_LIST, "p.id", suffix="ORDER BY pr.id DESC")
    records = ui.scoped(
        """SELECT r.*, p.name AS product, pr.subject FROM requirements r JOIN processes pr ON pr.id = r.process_id
           JOIN products p ON p.id = pr.product_id""", "p.id", suffix="ORDER BY r.due, r.id"
    )
    ui.heading("Exigências e prazos", "Gerencie respostas e consulte a agenda de vencimentos regulatórios.")
    tasks, agenda, calendar = ui.tab_group(["Exigências", "Agenda regulatória", "Calendário"], key="deadline_tabs")
    with tasks:
        for row in records:
            row["due_display"] = ui.friendly_date(row["due"])
            row["time_left"] = ui.due_state(row["due"]) if row["status"] in ("Aberta", "Em elaboração") else "—"
        ui.table(records, {"title": "Exigência", "product": "Produto", "subject": "Assunto", "due_display": "Prazo",
                           "time_left": "Vencimento", "status": "Status", "owner": "Responsável"})
        if can_edit:
            with st.expander("Cadastrar ou editar exigência", expanded=not records):
                if not processes:
                    st.info("Cadastre um processo para vincular a exigência.")
                    open_prerequisite("processos", "Abrir cadastro de processos")
                else:
                    current = ui.edit_picker(records, lambda r: r["title"], "requirement_edit")
                    record_form("requirements", current, (
                        field("process_id", "Processo *", "fk", (processes, process_label)),
                        field("title", "Exigência *"), field("received", "Recebida em", "date"),
                        field("due", "Prazo *", "date"), field("status", "Status", "select", REQUIREMENT_STATUS),
                        field("owner", "Responsável"), field("notes", "Resposta, protocolo ou observações", "area"),
                    ), "requirement", ("process_id", "title", "due"), lambda r: ui.ordered_dates(
                        r, "received", "due", "O prazo precisa ser posterior ou igual à data de recebimento."
                    ))
    with agenda:
        items = ui.upcoming()
        for entry in items:
            entry["deadline"] = ui.friendly_date(entry["due"])
            entry["situation"] = ui.due_state(entry["due"])
        ui.table(items, {"kind": "Tipo", "title": "Compromisso", "product": "Produto ou fabricante", "deadline": "Data",
                         "situation": "Vencimento"}, "Nenhum vencimento pendente nos próximos 30 dias.")
    if calendar.open:
        with calendar:
            calendar_ui.page()


def certificates(can_edit):
    makers = manufacturers()
    records = db.rows(
        """SELECT c.*, m.name AS manufacturer FROM certificates c JOIN manufacturers m ON m.id = c.manufacturer_id
           ORDER BY c.expiry = '', c.expiry, c.id"""
    )
    maker_ids = {row["id"] for row in makers}
    records = [r for r in records if r["manufacturer_id"] in maker_ids]
    for row in records:
        row["expiry_display"] = ui.friendly_date(row["expiry"])
        row["control"] = ui.due_state(row["expiry"]) if row["status"] == "Emitido" and row["expiry"] else row["status"]

    def prepare(record):
        ui.valid_url(record["url"])
        ui.ordered_dates(record, "issued", "expiry", "O vencimento precisa ser posterior ou igual à emissão.")
        if record["status"] == "Emitido" and not record["expiry"]:
            raise ValueError("Informe o vencimento do certificado emitido.")

    def editor(current):
        if not makers:
            st.info("Cadastre um fabricante para vincular o certificado.")
            open_prerequisite("produtos", "Cadastrar fabricante", product_tabs="Fabricantes")
            return
        record_form("certificates", current, (
            field("manufacturer_id", "Fabricante *", "fk", (makers, lambda r: r["name"])),
            field("identifier", "Número ou referência *"), field("scope", "Escopo e estabelecimento *"),
            field("status", "Status", "select", CERT_STATUS), field("issued", "Emissão", "date"),
            field("expiry", "Vencimento", "date"), field("url", "Link oficial"), field("notes", "Observações", "area"),
        ), "certificate", ("manufacturer_id", "identifier", "scope"), prepare)

    panel("Certificados CBPF", "Controle a certificação de boas práticas por fabricante, estabelecimento e escopo.", records,
          {"identifier": "Certificado", "manufacturer": "Fabricante", "scope": "Escopo", "status": "Status",
           "expiry_display": "Vencimento", "control": "Prazo"}, lambda r: f'{r["identifier"]} · {r["manufacturer"]}',
          "certificate", can_edit, editor)
    st.link_button("Certificação de Boas Práticas na Anvisa",
                   "https://www.gov.br/anvisa/pt-br/setorregulado/certificados-de-boas-praticas")


def laws(can_edit):
    ui.heading("Base de legislação", "Consulte as fontes oficiais e registre mudanças de vigência.")
    query = st.text_input("Buscar normas", placeholder="Número, assunto ou situação de vigência", key="laws_search").strip().casefold()
    records = db.rows("SELECT * FROM laws ORDER BY id")
    for row in records:
        base = " ".join((row["identifier"], row["title"], row["status"])).casefold()
        if query not in base:
            continue
        with st.expander(f'{row["identifier"]} · {row["title"]}', expanded=row["identifier"] == "RDC 751/2022"):
            left, right = st.columns(2)
            left.text(f'Situação registrada — {row["status"]}')
            left.text(f'Publicação — {ui.friendly_date(row["published"])}')
            left.text(f'Início da vigência — {ui.friendly_date(row["effective"])}')
            right.text(f'Última verificação — {ui.friendly_date(row["verified"])}')
            right.text(f'Fim da vigência — {ui.friendly_date(row["ended"])}')
            st.text(row["notes"])
            st.link_button(f'Abrir na fonte oficial · {row["source"]}', row["url"])
            if can_edit and st.button("Verificar vigência na fonte", key=f'law_check_{row["id"]}'):
                try:
                    knowledge.verify_law(row)
                except ValueError as exc:
                    st.info(str(exc))
                else:
                    ui.flash("Situação registrada a partir do AnvisaLegis.")
            history = db.rows("SELECT * FROM law_history WHERE law_id = ? ORDER BY id DESC", (row["id"],))
            if history:
                entries = [json.loads(item["snapshot"]) | {"date": ui.friendly_date(item["captured_at"])} for item in history]
                st.caption("Histórico de atualizações")
                ui.table(entries, {"date": "Data da alteração", "status": "Situação anterior", "effective": "Início da vigência",
                                   "ended": "Fim da vigência", "verified": "Verificação anterior", "notes": "Observações"})
    if not any(query in " ".join((r["identifier"], r["title"], r["status"])).casefold() for r in records):
        st.info("Nenhuma norma corresponde à busca.")
    if can_edit:
        with st.expander("Cadastrar norma ou atualizar vigência"):
            current = ui.edit_picker(records, lambda r: r["identifier"], "law_edit")

            def prepare(record):
                ui.valid_url(record["url"])
                host = urlsplit(record["url"]).hostname
                if not (host == "anvisalegis.datalegis.net" or host == "gov.br" or host.endswith(".gov.br")):
                    raise ValueError("Use uma fonte oficial do governo brasileiro ou do AnvisaLegis.")
                ui.ordered_dates(record, "effective", "ended", "O fim da vigência precisa ocorrer após seu início.")

            record_form("laws", current, (
                field("identifier", "Número e ano *"), field("title", "Assunto *"), field("source", "Fonte oficial *"),
                field("url", "Link oficial HTTPS *"), field("published", "Publicação", "date"),
                field("effective", "Início da vigência", "date"), field("ended", "Fim da vigência", "date"),
                field("verified", "Última verificação", "date"), field("status", "Vigência", "select", LAW_STATUS),
                field("notes", "Observações", "area"),
            ), "law", ("identifier", "title", "source", "url"), prepare)
    st.link_button("Consultar prazos de UDI na Anvisa", "https://www.gov.br/anvisa/pt-br/assuntos/produtosparasaude/udi")
    knowledge.library(can_edit)


def labels(can_edit, can_review, account_name):
    ui.heading("Rotulagem e UDI", "Controle apresentações, identificadores e a versão exata da arte revisada.")
    product = ui.product_picker("labels_product")
    if not product:
        return
    records = db.rows(
        """SELECT l.*, v.version, d.title FROM labels l LEFT JOIN versions v ON v.id = l.version_id
           LEFT JOIN documents d ON d.id = v.document_id WHERE l.product_id = ? ORDER BY l.id""", (product["id"],)
    )
    ui.table(records, {"presentation": "Apresentação", "market": "Mercado", "udi_di": "UDI-DI", "udi_pi": "UDI-PI",
                       "issuer": "Emissor", "title": "Arte", "version": "Versão", "status": "Status",
                       "reviewer": "Revisor", "review_date": "Data de revisão"})
    if not (can_edit or can_review):
        return
    with st.expander("Gerenciar rotulagem", expanded=not records and can_edit):
        if can_edit:
            current = ui.edit_picker(records, lambda r: f'{r["presentation"]} · {r["market"]}', f'labels_edit_{product["id"]}')
        else:
            if not records:
                st.info("Não há apresentações para revisar neste produto.")
                return
            current = ui.record_picker("Apresentação para revisar", records, lambda r: r["presentation"], "labels_review")
        if not can_review and current.get("status") == "Revisado":
            st.info("A apresentação já foi revisada. Um revisor deve reabrir o registro para alterações.")
            return
        available = [r for r in db.versions(product["id"]) if r["kind"] == "Rotulagem"]
        versions = {v["id"]: ui.version_label(v) for v in available}
        ids = [None, *versions]
        with st.form(f'labels_form_{product["id"]}_{current.get("id", "new")}'):
            cols = st.columns(2)
            with cols[0]:
                presentation = st.text_input("Apresentação comercial *", current.get("presentation", ""), disabled=not can_edit).strip()
                market = st.text_input("Mercado *", current.get("market", "Brasil"), disabled=not can_edit).strip()
                di = st.text_input("UDI-DI", current.get("udi_di", ""), max_chars=150, disabled=not can_edit).strip()
            with cols[1]:
                issuer = st.text_input("Entidade emissora", current.get("issuer", ""), disabled=not can_edit).strip()
                pi = st.text_input("Elementos UDI-PI", current.get("udi_pi", ""), disabled=not can_edit).strip()
                selected = st.selectbox("Versão da arte", ids, index=ids.index(current.get("version_id")) if
                                        current.get("version_id") in ids else 0,
                                        format_func=lambda value: versions.get(value, "Sem arte vinculada"), disabled=not can_edit)
            options = LABEL_STATUS if can_review else [state for state in LABEL_STATUS if state != "Revisado"]
            status = ui.select_value("Status", options, current, "status")
            reviewer = st.text_input("Responsável pela revisão", account_name or current.get("reviewer", ""),
                                     disabled=bool(account_name) or not can_review).strip()
            notes = st.text_area("Observações ou parecer", current.get("notes", ""), max_chars=3000).strip()
            submitted = st.form_submit_button("Salvar rotulagem", type="primary")
        if submitted:
            if status == "Revisado" and (not reviewer or not selected):
                st.error("Informe o revisor e vincule a versão da arte para concluir a revisão.")
                return
            ui.save_record(
                "labels", current, dict(product_id=product["id"], presentation=presentation, market=market,
                issuer=issuer, udi_di=di, udi_pi=pi, version_id=selected, status=status,
                reviewer=reviewer if status == "Revisado" else "",
                review_date=db.today().isoformat() if status == "Revisado" else "", notes=notes),
                ("presentation", "market"),
            )
