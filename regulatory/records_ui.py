import json
from urllib.parse import urlencode, urlsplit

import streamlit as st

from regulatory import anvisa, anvisa_ui, assistant_ui, calendar_ui, db, form_config, forms_ui, knowledge, lifecycle_ui, portfolio_ui, record_drafts, ui
from regulatory.templates import CERT_STATUS, LABEL_STATUS, LAW_STATUS, PROCESS_STATUS, PRODUCT_STATUS, REQUIREMENT_STATUS


def field(field_id, label, kind="text", options=None):
    return field_id, label, kind, options


def open_prerequisite(page, label, **filters):
    query = urlencode({"pagina": page, **filters})
    st.html(f'<a class="ram-textlink" href="?{ui.h(query)}" target="_self">{ui.h(label)}{ui.icon("arrow_forward")}</a>')


def record_form(table, current, fields, prefix, required, prepare=None, *, suggestions=None, custom_suggestions=None):
    ident = current.get("id")
    account = forms_ui.ACTOR.get()
    subject = f'{table}:{ident or "new"}:{prefix}'
    baseline_key = f"ram_edit_baseline_{prefix}"
    revision_key = f"ram_form_revision_{prefix}"
    baseline = st.session_state.get(baseline_key)
    if ident is None:
        st.session_state.pop(baseline_key, None)
    elif not baseline or baseline["id"] != ident:
        st.session_state[baseline_key] = dict(current)
    original = st.session_state.get(baseline_key)
    expected = {key: original[key] for key in db.TABLES[table]} if original else None
    draft = st.session_state.get(f"{baseline_key}_draft_{ident}")
    if draft is None:
        draft = record_drafts.load(account, subject)
        st.session_state[f"{baseline_key}_draft_{ident}"] = draft
    if draft and draft.get("original") != expected:
        st.warning("O registro foi alterado depois deste rascunho. Confira os dados da versão atual.")
        draft = {}
    elif draft:
        st.caption("Rascunho privado recuperado. O cadastro só é atualizado ao confirmar.")
    shown = {**(original or current), **draft.get("values", {}), **(suggestions or {})}
    revision = st.session_state.get(revision_key, 0)
    layout, extra = None, None
    if table in form_config.MODULES:
        forms_ui.open_editor(table, {key: label for key, label, _, _ in fields}, prefix)
        layout, saved_extra = form_config.open_record(table, ident)
        fields = form_config.ordered_fields(fields, layout.order)
        extra = st.session_state.setdefault(f"{baseline_key}_{ident}_{revision}_{layout.revision}", saved_extra)

    def reset_editor():
        st.session_state.pop(baseline_key, None)
        st.session_state[revision_key] = revision + 1

    with st.form(f"{prefix}_{ident}_{revision}_{layout.revision if layout else 0}"):
        columns = st.columns(2)
        values = {}
        if layout:
            ui.bind_fields(table, ((key, layout.titles.get(key, title),
                                    f"ram_input_{prefix}_{ident}_{revision}_{layout.revision}_{key}")
                                   for key, title, *_ in fields))
        for index, (key, label, kind, options) in enumerate(fields):
            if layout:
                label = layout.titles.get(key, label)
            widget_key = f"ram_input_{prefix}_{ident}_{revision}_{layout.revision if layout else 0}_{key}"
            with columns[index % 2]:
                if kind == "date":
                    value = ui.date_input(label, shown, key, widget_key=widget_key)
                elif kind == "select":
                    value = ui.select_value(label, options, shown, key, widget_key=widget_key)
                elif kind in ("fk", "optional_fk"):
                    match = ui.record_picker(label, options[0], options[1], widget_key,
                                             selected=shown.get(key), placeholder="Opcional" if kind == "optional_fk" else None)
                    value = match["id"] if match else None
                else:
                    value = ui.text_input(label, shown, key, area=kind == "area",
                                          max_chars=2500 if kind == "area" else 500, widget_key=widget_key)
                values[key] = value
        custom = forms_ui.render(table, layout, extra, f"{prefix}_{ident}_{revision}_{layout.revision}",
                                 proposed=draft.get("custom", {}) | (custom_suggestions or {}), record_id=ident) if layout else None
        save, cancel = st.columns(2)
        saved = save.form_submit_button("Salvar alterações" if ident else "Salvar cadastro" if layout else "Salvar registro", type="primary")
        draft_requested = account is not None and save.form_submit_button("Salvar como rascunho", key=f"{prefix}_draft_{ident}_{revision}")
        cancelled = cancel.form_submit_button("Cancelar")
    if draft_requested:
        payload = {"original": expected, "values": values, "custom": record_drafts.fields(custom)}
        record_drafts.save(account, subject, payload)
        st.session_state[f"{baseline_key}_draft_{ident}"] = payload
        st.success("Rascunho privado salvo. Anexos novos precisam ser selecionados outra vez antes de confirmar.")
    if cancelled:
        reset_editor()
        ui.flash("Alterações descartadas.")
    if saved:
        def finalized():
            record_drafts.clear(account, subject)
            st.session_state.pop(f"{baseline_key}_draft_{ident}", None)
            reset_editor()

        names = {key: layout.titles.get(key, title) if layout else title for key, title, *_ in fields}
        missing = [names.get(key, key).rstrip(" *") for key in required if not values.get(key)]
        if missing:
            st.error("Preencha os campos pendentes: " + ", ".join(missing) + ".")
        else:
            ui.save_record(table, current, values, required, prepare=prepare, expected=expected, on_saved=finalized, custom=custom)


def panel(title, description, records, columns, formatter, prefix, can_edit, editor, *, hide_table=False):
    ui.heading(title, description)
    if not hide_table:
        ui.table(records, columns)
    if can_edit:
        with st.expander("Cadastrar ou editar", expanded=True):
            current = ui.edit_picker(records, formatter, f"{prefix}_edit", query_key="processo" if prefix == "process" else None)
            editor(current)


def manufacturers():
    if ui.SCOPE.get() is None:
        return db.rows("""SELECT m.* FROM manufacturers m WHERE NOT EXISTS (
            SELECT 1 FROM removed_records rm WHERE rm.entity = 'manufacturers' AND rm.record_id = m.id
        ) ORDER BY name, id""")
    return ui.scoped("SELECT DISTINCT m.* FROM manufacturers m JOIN products p ON p.manufacturer_id = m.id",
                     "p.id", suffix="ORDER BY m.name, m.id")


MANUFACTURER_FIELDS = (
    field("name", "Razão social do fabricante *"), field("country", "País *"),
    field("identifier", "CNPJ ou código único ANVISA"), field("site", "Endereço da unidade fabril"),
    field("contact", "Contato"), field("notes", "Observações", "area"),
)


def products(can_edit, admin, account_name):
    ui.heading("Produtos e fabricantes", "Consulte os dispositivos, seus registros e o acompanhamento dos fabricantes.")
    makers = manufacturers()
    products_tab, manufacturers_tab = ui.tab_group(["Produtos", "Fabricantes"], key="product_tabs", default="Produtos")
    if products_tab.open:
        with products_tab:
            products = ui.product_list()
            by_id = {entry["product_id"]: entry for entry in anvisa_ui.registry_rows()}
            search = ui.draft_text("Buscar por produto, código ou fabricante", "busca_produtos", multiline=False,
                                   placeholder="Digite um termo").strip().casefold()
            catalog = [{**row, **by_id.get(row["id"], {})} for row in products
                       if any(search in row[key].casefold() for key in ("name", "code", "manufacturer"))]
            anvisa_ui.page(products, makers, can_edit, admin, account_name, catalog=catalog)
            if admin:
                lifecycle_ui.removal("products", products, "Excluir produto", actor=account_name)
    if manufacturers_tab.open:
        with manufacturers_tab:
            ui.table(makers, {"name": "Razão social do fabricante", "country": "País", "identifier": "Identificador",
                             "site": "Unidade fabril", "contact": "Contato", "notes": "Observações"})
            current = ui.edit_picker(makers, lambda row: row["name"], "manufacturer_edit", query_key="fabricante") if admin else ui.record_picker(
                "Fabricante", makers, lambda row: row["name"], "manufacturer_view")
            if admin:
                layout = form_config.structure("manufacturers")
                parsed = anvisa_ui.pasted_fields(layout, "maker_assist", manufacturer=True)
                src_keys = {"name": "maker_name", "country": "country", "identifier": "identifier",
                            "site": "maker_address", "contact": "maker_contact"}
                guesses = {key: parsed[source] for key, source in src_keys.items() if source in parsed}
                if "name" not in guesses and parsed.get("manufacturer"):
                    guesses["name"] = parsed["manufacturer"]
                if "site" not in guesses and parsed.get("site"):
                    guesses["site"] = parsed["site"]
                record_form("manufacturers", current, MANUFACTURER_FIELDS,
                            f'manufacturer_{st.session_state.get("maker_assist_import_revision", 0)}',
                            ("name", "country"), suggestions=guesses, custom_suggestions=parsed)
                lifecycle_ui.removal("manufacturers", makers, "Excluir fabricante", actor=account_name)
            elif current:
                layout, values = form_config.open_record("manufacturers", current["id"])
                forms_ui.render("manufacturers", layout, values, f'maker_view_{current["id"]}',
                                read_only=True, record_id=current["id"])
            if current:
                manufacturer_details(current, admin)


def manufacturer_details(maker, admin):
    ident = maker["id"]
    lines = ui.scoped(
        "SELECT p.id, p.code, p.name, p.risk_class, p.status FROM products p", "p.id",
        condition="p.manufacturer_id = ?", params=(ident,), suffix="ORDER BY p.name",
    )
    portfolio_ui.profile(maker, admin)
    units = portfolio_ui.sites(maker, lines, admin)
    portfolio_ui.cbpf_requests(maker, units, admin)
    with st.expander("Produtos e registros ANVISA vinculados"):
        registry = {row["product_id"]: row for row in anvisa_ui.registry_rows()}
        ui.table([line | registry.get(line["id"], {}) for line in lines],
                 {"name": "Produto", "registration_number": "Registro", "registration_status": "Situação do registro",
                  "valid_until_label": "Vencimento"}, "Nenhum produto vinculado.")
    with st.expander("Certificações de boas práticas"):
        ui.table(db.rows("SELECT * FROM certificates WHERE manufacturer_id = ? ORDER BY id DESC", (ident,)),
                 {"identifier": "Certificado", "status": "Situação da certificação", "scope": "Escopo", "expiry": "Vencimento"},
                 "Nenhuma certificação vinculada.")
        open_prerequisite("cbpf", "Abrir certificados CBPF")
    sources = (
        ("Projetos em andamento", "SELECT x.name, x.deadline, x.status FROM projects x JOIN products p ON x.product_id=p.id",
         "x.status NOT IN ('Concluído', 'Arquivado')", {"name": "Projeto", "deadline": "Prazo", "status": "Situação"}),
        ("Processos e expedientes", "SELECT x.subject, x.process_number, x.expediente, x.status FROM processes x JOIN products p ON x.product_id=p.id",
         "1 = 1", {"subject": "Processo", "process_number": "Número", "expediente": "Expediente", "status": "Situação"}),
        ("Exigências", "SELECT x.title, x.due, x.status FROM requirements x JOIN processes pr ON x.process_id=pr.id JOIN products p ON pr.product_id=p.id",
         "1 = 1", {"title": "Exigência", "due": "Prazo", "status": "Situação"}),
        ("Documentos recebidos", "SELECT x.title, x.kind FROM documents x JOIN products p ON x.product_id=p.id",
         "1 = 1", {"title": "Documento", "kind": "Tipo"}),
        ("Pendências", "SELECT x.title, x.due, x.status FROM activities x JOIN projects pr ON x.project_id=pr.id JOIN products p ON pr.product_id=p.id",
         "x.status NOT IN ('Concluída', 'Cancelada')", {"title": "Atividade", "due": "Prazo", "status": "Situação"}),
        ("Histórico de comunicações", "SELECT x.subject, x.direction, x.created_at FROM communications x JOIN products p ON x.product_id=p.id",
         "x.manufacturer_id = p.manufacturer_id", {"subject": "Assunto", "direction": "Direção", "created_at": "Data"}),
    )
    with st.expander("Acompanhamento do fabricante"):
        # The visibility condition avoids loading links when the collapsed panel has not been opened.
        show = st.checkbox("Carregar atividades e documentos vinculados", key=f"maker_follow_{ident}")
        if show:
            for title, query, condition, columns in sources:
                st.subheader(title)
                ui.table(ui.scoped(query, "p.id", condition=f"p.manufacturer_id = ? AND {condition}", params=(ident,)), columns)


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
    ui.heading("Configurações do Sistema", "Administre os cadastros mestres, os formulários e as permissões.")
    settings_tab, master_tab, custom_tab = ui.tab_group(
        ["Acesso e integrações", "Gestão de Atributos e Cadastros Mestres", "Formulários personalizados"], key="settings_tabs",
    )
    if settings_tab.open:
        with settings_tab:
            open_prerequisite("acessos", "Usuários, permissões e histórico de contas")
            open_prerequisite("dados", "Administração e autorização de dados")
            open_prerequisite("ia", "Configurar provedor de inteligência artificial")
            open_prerequisite("chatgpt", "Gerenciar conexão com o ChatGPT")
            with st.expander("Histórico de operações do assistente"):
                assistant_ui.audit()
    if master_tab.open:
        with master_tab:
            selected = st.selectbox("Cadastro mestre", ("Atributos ANVISA", "Detentores de registro", "Fabricantes"))
            if selected == "Atributos ANVISA":
                anvisa_ui.master_options()
            elif selected == "Detentores de registro":
                anvisa_ui.master_holders()
            else:
                open_prerequisite("produtos", "Abrir fabricantes", product_tabs="Fabricantes")
    if custom_tab.open:
        with custom_tab:
            module = st.selectbox("Formulário", form_config.MODULES, format_func=form_config.MODULES.get)
            forms_ui.open_editor(module, anvisa_ui.PRODUCT_LABELS if module == "products" else {}, "config_form")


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
            calendar_ui.page(can_edit)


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
        names = {"presentation": "Apresentação comercial *", "market": "Mercado *", "udi_di": "UDI-DI", "issuer": "Entidade emissora",
                 "udi_pi": "Elementos UDI-PI", "version_id": "Versão da arte", "status": "Status",
                 "reviewer": "Responsável pela revisão", "notes": "Observações ou parecer"}
        form_id = f'labels_form_{product["id"]}_{current.get("id", "new")}'
        layout, saved_extra = form_config.open_record("labels", current.get("id"))
        if can_edit:
            forms_ui.open_editor("labels", names, form_id)
        displayed = names | layout.titles
        form_id += f'_{layout.revision}'

        def field_key(field):
            return f'{form_id}_{field}'

        ui.bind_fields("labels", ((field, displayed[field], field_key(field)) for field in names))
        with st.form(form_id):
            cols = st.columns(2)
            with cols[0]:
                presentation = st.text_input(displayed["presentation"], current.get("presentation", ""), disabled=not can_edit, key=field_key("presentation")).strip()
                market = st.text_input(displayed["market"], current.get("market", "Brasil"), disabled=not can_edit, key=field_key("market")).strip()
                di = st.text_input(displayed["udi_di"], current.get("udi_di", ""), max_chars=150, disabled=not can_edit, key=field_key("udi_di")).strip()
            with cols[1]:
                issuer = st.text_input(displayed["issuer"], current.get("issuer", ""), disabled=not can_edit, key=field_key("issuer")).strip()
                pi = st.text_input(displayed["udi_pi"], current.get("udi_pi", ""), disabled=not can_edit, key=field_key("udi_pi")).strip()
                selected = st.selectbox(displayed["version_id"], ids, index=ids.index(current.get("version_id")) if
                                        current.get("version_id") in ids else 0,
                                        format_func=lambda value: versions.get(value, "Sem arte vinculada"), disabled=not can_edit, key=field_key("version_id"))
            options = LABEL_STATUS if can_review else [state for state in LABEL_STATUS if state != "Revisado"]
            status = ui.select_value(displayed["status"], options, current, "status", widget_key=field_key("status"))
            reviewer = st.text_input(displayed["reviewer"], account_name or current.get("reviewer", ""),
                                     disabled=bool(account_name) or not can_review, key=field_key("reviewer")).strip()
            notes = st.text_area(displayed["notes"], current.get("notes", ""), max_chars=3000, key=field_key("notes")).strip()
            custom = forms_ui.render("labels", layout, saved_extra, form_id + "_custom", read_only=not can_edit, record_id=current.get("id"))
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
                ("presentation", "market"), custom=custom if can_edit else None,
            )
