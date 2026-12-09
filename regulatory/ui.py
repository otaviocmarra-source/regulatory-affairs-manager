from contextvars import ContextVar
from datetime import date, timedelta
from html import escape
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import pandas as pd
import streamlit as st

from regulatory import auth, db, page_config, siwc
from regulatory.icons import icon, navigation_styles


GROUPS = (
    ("Visão geral", (
        ("painel", "Painel de controle", "space_dashboard"),
        ("produtos", "Produtos e fabricantes", "inventory_2"),
        ("processos", "Processos ANVISA", "account_balance"),
        ("projetos", "Projetos e atividades", "assignment"),
    )),
    ("Documentação", (
        ("dossies", "Dossiês e checklist", "checklist"),
        ("documentos", "Documentos", "folder_open"),
        ("comparacao", "Comparação documental", "compare_arrows"),
        ("revisao", "Revisão técnico-regulatória", "fact_check"),
        ("rotulagem", "Rotulagem e UDI", "qr_code_2"),
    )),
    ("Acompanhamento", (
        ("prazos", "Exigências e prazos", "event_available"),
        ("comunicacao", "Comunicação com Fabricantes", "mail"),
        ("cbpf", "Certificados CBPF", "verified"),
        ("legislacao", "Base de legislação", "menu_book"),
        ("status_report", "Status Report", "assignment"),
        ("relatorios", "Relatórios", "download"),
        ("ajuda", "Central de Ajuda e Treinamento", "school"),
    )),
)
NAV = {route: (label, icon_name) for _, entries in GROUPS for route, label, icon_name in entries}
NAV.update(conta=("Minha conta", "person"), acessos=("Gerenciar acessos", "admin_panel_settings"),
           ia=("Configurar IA", "smart_toy"), dados=("Administração de dados", "database"),
           configuracoes=("Configurações do Sistema", "admin_panel_settings"), chatgpt=("Conectar ChatGPT / IA", "smart_toy"), assistente=("Assistente Regulatório IA", "smart_toy"))
NAV["supervisor"] = ("Painel de Supervisor", "admin_panel_settings")
SCOPE = ContextVar("ram_product_scope", default=None)
PAGE_NAMES = ContextVar("ram_page_names", default={})
HEADING_OVERRIDE = ContextVar("ram_heading_override", default=None)
CURRENT_PAGE = ContextVar("ram_current_page", default="")
SUPERVISOR_MODE = ContextVar("ram_supervisor_mode", default=False)
SUPERVISOR_PREVIEW = ContextVar("ram_supervisor_preview", default=False)
SUPERVISOR_PAGE_DRAFT = ContextVar("ram_supervisor_page_draft", default=None)
EDIT_METADATA = ContextVar("ram_supervisor_metadata", default=None)


def set_scope(product_ids):
    SCOPE.set(None if product_ids is None else tuple(product_ids))


def restriction(column):
    identifiers = SCOPE.get()
    active = f"NOT EXISTS (SELECT 1 FROM removed_records rm WHERE rm.entity = 'products' AND rm.record_id = {column})"
    if identifiers is None:
        return active, ()
    if not identifiers:
        return "1 = 0", ()
    marks = ", ".join("?" for _ in identifiers)
    return f"{active} AND {column} IN ({marks})", identifiers


def scoped(query, column, *, condition="1 = 1", params=(), suffix=""):
    limit, ids = restriction(column)
    return db.rows(f"{query} WHERE {condition} AND {limit} {suffix}", (*params, *ids))

STYLE = Path(__file__).with_name("style.css").read_text(encoding="utf-8") + "\n" + navigation_styles(NAV)


def h(value):
    return escape(str(value), quote=True)


def render_html(markup):
    st.html(markup)


def navigate(route):
    for name in ("objeto", "elemento", "rotulo"):
        if name in st.query_params:
            del st.query_params[name]
    st.query_params["pagina"] = route


def page_link(route, **filters):
    return "?" + urlencode({"pagina": route, **({"editar": "1"} if SUPERVISOR_MODE.get() else {}), **filters})


def chatgpt_sign_in_link():
    settings = siwc.client()
    if not settings:
        return ""
    return ('<a class="ram-siwc" href="/auth/openai" data-oai-siwc-button '
            f'data-oai-siwc-button-client="{h(settings.client_id)}">Continuar com ChatGPT</a>')


def page_name(route):
    return PAGE_NAMES.get().get(route, {}).get("menu") or NAV[route][0]


def navigation(actor=None):
    current = st.query_params.get("pagina", "painel")
    if current not in NAV:
        current = "painel"
    CURRENT_PAGE.set(current)
    SUPERVISOR_MODE.set(bool(actor and actor.can_admin and st.query_params.get("editar") == "1"))
    PAGE_NAMES.set(page_config.published())
    with st.sidebar:
        render_html(
            f'<div class="ram-brand"><div class="ram-brand-mark">{icon("health_and_safety")}</div>'
            '<div><b class="notranslate" translate="no">Regulatory Affairs<br>Manager</b><small>Dispositivos médicos · Brasil</small></div></div>'
        )
        for section, entries in GROUPS:
            render_html(f'<p class="ram-nav-label">{h(section)}</p>')
            for route, _, _ in entries:
                st.button(page_name(route), key=f"nav_{route}",
                          width="stretch", type="primary" if current == route else "tertiary",
                          on_click=navigate, args=(route,))
        storage = "Banco compartilhado" if db.database_url() else "Armazenamento local"
        render_html(f'<div class="ram-sidebar-footer"><span class="ram-dot"></span> &nbsp; {storage} · v1.0</div>')
    demo = db.rows("SELECT value FROM settings WHERE key = 'initialized'")[0]["value"].startswith("demo")
    tag = "Ambiente demonstrativo" if demo else ("Ambiente de produção" if auth.production_mode() else "Ambiente local")
    edit_link = ""
    if actor and actor.can_admin:
        params = {"pagina": current}
        edit_link = (f'<a class="ram-edit-page" href="/modo-supervisor?{h(urlencode(params))}">{icon("edit")}Modo Supervisor — Editar Sistema</a>'
                     f'<a class="ram-connect" href="{h(page_link("supervisor"))}">{icon("admin_panel_settings")}Painel de Supervisor</a>')
    render_html(
        f'<div class="ram-top"><span>{icon("grid_view")} Área regulatória <span class="ram-sep">/</span>'
        f'<b>{h(page_name(current))}</b></span><div class="ram-top-actions">'
        f'<span class="ram-env"><span class="ram-dot"></span>{h(tag)}</span>{chatgpt_sign_in_link()}'
        f'<a class="ram-connect" href="?pagina=chatgpt">{icon("smart_toy")}Conectar ChatGPT</a>{edit_link}</div></div>'
    )
    if current != "assistente":
        context = urlencode({"pagina": "assistente", "origem": current})
        render_html(f'<a class="ram-assistant-float" href="?{h(context)}" aria-label="Abrir Assistente Regulatório IA">'
                    f'{icon("smart_toy")}<span>Assistente IA</span></a>')
    return current


def edit_attributes(module, field, label):
    return (f'data-ram-edit="{h(module)}" data-ram-field="{h(field)}" data-ram-label="{h(label)}"')


def editable_text(module, field, label):
    if not SUPERVISOR_MODE.get() or SUPERVISOR_PREVIEW.get():
        return h(label)
    return edit_link(module, field, f'Editar {label}', h(label) + icon("edit"))


def edit_link(module, field, accessible, content):
    query = st.query_params.to_dict() | {"pagina": CURRENT_PAGE.get(), "editar": "1", "objeto": module,
                                         "elemento": field}
    return f'<a class="ram-edit-text" href="?{h(urlencode(query))}" aria-label="{h(accessible)}">{content}</a>'


def bind_fields(module, entries):
    if not SUPERVISOR_MODE.get() or SUPERVISOR_PREVIEW.get():
        return
    fields = list(entries)
    for field, label, _ in fields:
        remember_element(module, field, label)
    bindings = "".join(f'<i hidden class="ram-edit-binding" {edit_attributes(module, field, label)} '
                       f'data-ram-widget="{h(key)}"></i>' for field, label, key in fields)
    render_html(f'<span hidden aria-hidden="true">{bindings}</span>')


def insert_control(module, element=""):
    if SUPERVISOR_MODE.get() and not SUPERVISOR_PREVIEW.get():
        field = f"add:{element}" if element else "add"
        render_html(edit_link(module, field, "Adicionar elemento",
                              "+ Adicionar " + ("nesta seção" if element else "ao formulário")))


def section(key, title, *, caption=False, divider=False):
    values = SUPERVISOR_PAGE_DRAFT.get() or PAGE_NAMES.get().get(CURRENT_PAGE.get(), {})
    label = values.get("sections", {}).get(key, title)
    remember_element("page", "section:" + key, label)
    if SUPERVISOR_MODE.get() and not SUPERVISOR_PREVIEW.get():
        tag = "p" if caption else "h3"
        render_html(f'<{tag} class="ram-edit-section">{editable_text("page", "section:" + key, label)}</{tag}>')
    elif caption:
        st.caption(label)
    else:
        st.subheader(label, divider=divider)


def preview_heading(title, subtitle, values, *, brand=False, editable=False):
    settings = page_config.validate(values)
    style = f'ram-presentation ram-color-{settings["color"]} ram-density-{settings["density"]} '
    style += f'ram-align-{settings["alignment"]} ram-width-{settings["width"]}'
    attrs = 'class="ram-title notranslate" translate="no"' if brand else 'class="ram-title"'
    title, subtitle = settings["title"] or title, settings["subtitle"] or subtitle
    title_markup = editable_text("page", "title", title) if editable else h(title)
    subtitle_markup = editable_text("page", "subtitle", subtitle) if editable else h(subtitle)
    render_html(f'<div class="{style}"><h1 {attrs}>{title_markup}</h1>'
                f'<p class="ram-subtitle">{subtitle_markup}</p></div>')


def heading(title, subtitle, *, brand=False):
    values = HEADING_OVERRIDE.get() if not brand else None
    if values is not None:
        HEADING_OVERRIDE.set(None)
    active = not brand and values is not None and SUPERVISOR_MODE.get()
    if active:
        remember_element("page", "title", title)
        remember_element("page", "subtitle", subtitle)
    draft = SUPERVISOR_PAGE_DRAFT.get() if active else None
    preview_heading(title, subtitle, draft or values or {}, brand=brand, editable=active)


def remember_element(module, field, label):
    if (metadata := EDIT_METADATA.get()) is not None:
        metadata[module, field] = label


def table(data, columns, empty="Nenhum registro encontrado."):
    if not data:
        st.info(empty)
        return
    frame = pd.DataFrame([{label: row.get(key, "") for key, label in columns.items()} for row in data])
    st.dataframe(frame, hide_index=True, width="stretch", height="auto")


def product_list():
    return scoped(
        "SELECT p.*, m.name AS manufacturer FROM products p JOIN manufacturers m ON m.id = p.manufacturer_id",
        "p.id", suffix="ORDER BY p.code",
    )


def record_picker(label, records, formatter, key, selected=None, placeholder=None):
    mapping = {record["id"]: record for record in records}
    ids = list(mapping)
    index = ids.index(selected) if selected in mapping else (None if placeholder else (0 if ids else None))
    record_id = st.selectbox(label, ids, index=index, key=key, format_func=lambda ident: formatter(mapping[ident]),
                             placeholder=placeholder or "Selecione uma opção")
    return mapping.get(record_id)


def product_picker(key, label="Produto"):
    records = product_list()
    if not records:
        st.info("Cadastre um fabricante e um produto para começar.")
        st.button("Abrir cadastros", key=f"{key}_go", on_click=navigate, args=("produtos",))
        return None
    mapping = {row["id"]: row for row in records}
    ids = list(mapping)
    choice = st.query_params.get("produto", "")
    index = next((i for i, ident in enumerate(ids) if str(ident) == choice), 0)
    if key in st.session_state and st.session_state[key] != ids[index]:
        st.session_state[key] = ids[index]

    def store_product():
        st.query_params["produto"] = str(st.session_state[key])

    ident = st.selectbox(
        label, ids, index=index, key=key, on_change=store_product,
        format_func=lambda value: f'{mapping[value]["code"]} · {mapping[value]["name"]}',
    )
    return mapping[ident]


def tab_group(labels, *, key, default=None):
    initial = f"initial_{key}"
    if initial not in st.session_state:
        selected = st.query_params.get(key)
        st.session_state[initial] = selected if selected in labels else default

    def remember_tab():
        st.query_params[key] = st.session_state[key]

    return st.tabs(labels, key=key, default=st.session_state[initial], on_change=remember_tab)


def draft_text(label, key, value="", *, multiline=True, **kwargs):
    saved = f"draft_{key}"
    widget = f"_{saved}"

    def store_draft():
        st.session_state[saved] = st.session_state[widget]

    editor = st.text_area if multiline else st.text_input
    return editor(label, value=st.session_state.get(saved, value), key=widget, on_change=store_draft, **kwargs)


def edit_picker(records, formatter, key, create="Novo cadastro", *, query_key=None):
    mapping = {record["id"]: record for record in records}
    options = [None, *mapping]
    selected = st.query_params.get(query_key) if query_key else None
    index = next((position for position, item in enumerate(options) if str(item) == selected), 0)
    ident = st.selectbox("Selecionar cadastro para edição", options, index=index, key=key,
                         format_func=lambda value: create if value is None else formatter(mapping[value]))
    return mapping.get(ident, {})


def text_input(label, current, field, *, area=False, max_chars=200, widget_key=None):
    control = st.text_area if area else st.text_input
    return control(label, value=str(current.get(field, "")), max_chars=max_chars, key=widget_key).strip()


def select_value(label, options, current, field, *, widget_key=None):
    value = current.get(field)
    return st.selectbox(label, options, index=options.index(value) if value in options else 0, key=widget_key)


def date_input(label, current, field, *, widget_key=None):
    value = current.get(field)
    selected = st.date_input(label, value=date.fromisoformat(value) if value else None,
                             min_value=date(1900, 1, 1), max_value=date(2150, 12, 31), format="DD/MM/YYYY", key=widget_key)
    return selected.isoformat() if selected else ""


def friendly_date(value):
    return date.fromisoformat(value[:10]).strftime("%d/%m/%Y") if value else "—"


def due_state(value):
    if not value:
        return "Sem data"
    days = (date.fromisoformat(value) - db.today()).days
    if days < 0:
        return "Vencido"
    if days == 0:
        return "Hoje"
    return f"Em {days} d"


def required(record, fields):
    if any(not record.get(field) for field in fields):
        raise ValueError("Preencha os campos obrigatórios marcados com *.")


def ordered_dates(record, start, end, message):
    if record.get(start) and record.get(end) and record[end] < record[start]:
        raise ValueError(message)


def valid_url(url):
    if not url:
        return
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("Informe um endereço HTTPS válido.")


def save_record(table_name, current, record, fields, message="Registro salvo.", prepare=None, *,
                expected=None, on_saved=None, custom=None):
    try:
        required(record, fields)
        if prepare:
            prepare(record)
        db.save(table_name, record, current.get("id"), expected=expected, custom=custom)
    except ValueError as exc:
        st.error(str(exc))
    except db.INTEGRITY_ERRORS:
        st.error("O registro viola uma regra de cadastro. Confira se o código, a versão ou a combinação de campos já existe.")
    else:
        if on_saved:
            on_saved()
        flash(message)


def flash(message):
    st.session_state["ram_flash"] = message
    st.rerun()


def version_label(row):
    return f'{row["kind"]} · {row["title"]} · v{row["version"]}'


def scheduled_deadlines():
    requirements = scoped(
        """SELECT r.title, r.due, p.name AS product, 'Exigência' AS kind, m.name AS manufacturer, r.owner
           FROM requirements r JOIN processes pr ON pr.id = r.process_id
           JOIN products p ON p.id = pr.product_id JOIN manufacturers m ON m.id = p.manufacturer_id""",
        "p.id", condition="r.status IN ('Aberta', 'Em elaboração') AND r.due != ''"
    )
    maker_filter, maker_ids = restriction("pm.id")
    allowed_makers = "1 = 1" if SCOPE.get() is None else (
        f"EXISTS(SELECT 1 FROM products pm WHERE pm.manufacturer_id = m.id AND {maker_filter})"
    )
    certificates = db.rows(
        """SELECT 'Vencimento de CBPF' AS title, c.expiry AS due, m.name AS product, 'CBPF' AS kind,
                  m.name AS manufacturer, '' AS owner
           FROM certificates c JOIN manufacturers m ON m.id = c.manufacturer_id
           WHERE c.status = 'Emitido' AND c.expiry != ''""" + f" AND {allowed_makers}", maker_ids,
    )
    registrations = scoped(
        """SELECT 'Vencimento de registro' AS title, MAX(pr.registration_expiry) AS due, p.name AS product, 'Registro' AS kind,
                  m.name AS manufacturer, MAX(pr.owner) AS owner
           FROM processes pr JOIN products p ON p.id = pr.product_id JOIN manufacturers m ON m.id = p.manufacturer_id""", "p.id",
        condition="""pr.status = 'Deferido' AND pr.registration != '' AND pr.registration_expiry != ''
                     AND NOT EXISTS (SELECT 1 FROM anvisa_registrations ar WHERE ar.product_id = p.id
                                     AND ar.registration_number = pr.registration AND ar.valid_until != '')""",
        suffix="GROUP BY p.id, pr.registration, m.name",
    )
    registry_dates = scoped(
        """SELECT 'Vencimento informado na ficha ANVISA' AS title, ar.valid_until AS due, p.name AS product,
                  'Registro' AS kind, m.name AS manufacturer, p.owner
           FROM anvisa_registrations ar JOIN products p ON p.id = ar.product_id JOIN manufacturers m ON m.id = p.manufacturer_id""",
        "p.id", condition="ar.valid_until != ''",
    )
    activities = scoped(
        """SELECT a.title, a.due, p.name AS product, 'Atividade' AS kind, m.name AS manufacturer, a.owner
           FROM activities a JOIN projects pr ON pr.id = a.project_id
           JOIN products p ON p.id = pr.product_id JOIN manufacturers m ON m.id = p.manufacturer_id""", "pr.product_id",
        condition="a.due != '' AND a.status IN ('Pendente', 'Em andamento', 'Aguardando terceiros')",
    )
    event_query = """SELECT e.title, e.due, p.name AS product, 'Evento' AS kind, m.name AS manufacturer, e.owner
                     FROM calendar_events e JOIN products p ON p.id = e.product_id JOIN manufacturers m ON m.id = p.manufacturer_id"""
    events = scoped(event_query, "p.id")
    if SCOPE.get() is None:
        events += db.rows("""SELECT title, due, 'Geral' AS product, 'Evento' AS kind, '' AS manufacturer, owner
                             FROM calendar_events WHERE product_id IS NULL""")
    return sorted(requirements + certificates + registrations + registry_dates + activities + events,
                  key=lambda row: (row["due"], row["kind"], row["title"]))


def upcoming():
    cutoff = (db.today() + timedelta(days=30)).isoformat()
    return [row for row in scheduled_deadlines() if row["due"] <= cutoff]


def metric(label, value, note, glyph, color):
    return (
        f'<div class="ram-metric"><div class="ram-metric-head"><span>{h(label)}</span>'
        f'<span class="ram-metric-icon {color}">{icon(glyph)}</span></div>'
        f'<strong>{value}</strong><small>{h(note)}</small></div>'
    )


def link(route, text, css="ram-textlink"):
    return f'<a class="{css}" href="?pagina={route}" target="_self">{h(text)}{icon("arrow_forward")}</a>'


def dashboard(can_edit=True):
    products = product_list()
    description = "Acompanhe a regularização dos dispositivos médicos no Brasil."
    if can_edit:
        top, actions = st.columns([3.1, 1.07], vertical_alignment="center")
        with top:
            heading("Painel regulatório", description)
        with actions, st.container(key="dashboard_action"):
            label, route = (
                ("Adicionar documento", "documentos") if products else ("Abrir cadastros", "produtos")
            )
            st.button(label, type="primary", on_click=navigate, args=(route,))
    else:
        heading("Painel regulatório", description)
    counts = {
        row["status"]: row["total"] for row in scoped(
            "SELECT status, COUNT(*) AS total FROM processes", "product_id", suffix="GROUP BY status")
    }
    active = sum(counts.get(status, 0) for status in ("Em preparação", "Protocolado", "Em análise", "Em exigência"))
    pending = scoped("SELECT COUNT(*) AS total FROM findings", "product_id",
                     condition="status IN ('A revisar', 'Confirmada')")[0]["total"]
    pending += scoped(
        "SELECT COUNT(*) AS total FROM analysis_points po JOIN analysis_runs ar ON ar.id = po.run_id",
        "ar.product_id", condition="po.status IN ('A revisar', 'Aceito', 'Aguardando fabricante')",
    )[0]["total"]
    agenda = upcoming()
    cls_iii = sum(1 for row in products if row["risk_class"] == "III")
    cls_iv = len(products) - cls_iii
    review = counts.get("Em análise", 0)
    demands = counts.get("Em exigência", 0)
    dates_count = len(agenda)
    agenda_title = (
        "Nenhum prazo a acompanhar" if not dates_count else
        "1 prazo requer acompanhamento" if dates_count == 1 else f"{dates_count} prazos requerem acompanhamento"
    )
    month = (
        "janeiro", "fevereiro", "março", "abril", "maio", "junho",
        "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
    )[db.today().month - 1]
    hero = (
        f'<section class="ram-hero"><div><div class="ram-hero-label">{icon("calendar_month")} '
        f'{db.today().day} de {month} de {db.today().year}</div>'
        f'<h2>{h(agenda_title)}</h2><p>Vencimentos pendentes e compromissos dos próximos 30 dias.</p></div>'
        f'{link("prazos", "Acompanhar prazos", "ram-hero-link")}</section>'
    )
    cards = (
        metric("Produtos cadastrados", len(products), f"{cls_iii} classe III · {cls_iv} classe IV", "inventory_2", "teal"),
        metric("Processos ativos", active, f"{review} em análise · {demands} em exigência", "account_balance", "blue"),
        metric("Prazos a acompanhar", dates_count, "Exigências, registros, CBPF e atividades", "event_upcoming", "amber"),
        metric("Divergências abertas", pending, "A revisar ou em tratamento", "policy", "red"),
    )
    indicators = '<section class="ram-metrics">' + "".join(cards) + "</section>"
    chart_items = (
        ("Em preparação", "#9cb2c5"), ("Protocolado", "#6d97c4"), ("Em análise", "#459caa"),
        ("Em exigência", "#e2a64f"), ("Deferido", "#29a38d"),
        ("Indeferido", "#db8484"), ("Arquivado", "#8f99a4"),
    )
    maximum = max(1, max(counts.values(), default=0))
    bars = "".join(
        f'<div class="ram-bar-row"><span>{h(name)}</span><div class="ram-bar-track">'
        f'<div class="ram-bar-fill" style="width:{counts.get(name, 0) * 100 / maximum:.2f}%;background:{color}"></div>'
        f'</div><b>{counts.get(name, 0)}</b></div>'
        for index, (name, color) in enumerate(chart_items) if index < 5 or counts.get(name)
    )
    if not counts:
        bars = '<p class="ram-empty">Nenhum processo cadastrado.</p>'
    agenda_rows = []
    for entry in agenda[:4]:
        state = due_state(entry["due"])
        tone = "red" if state in ("Vencido", "Hoje") else "amber" if entry["kind"] == "Exigência" else "green"
        agenda_rows.append(
            f'<div class="ram-agenda-row"><div class="ram-agenda-title"><b>{h(entry["title"])}</b>'
            f'<small>{h(entry["kind"])} · {h(entry["product"])}</small></div>'
            f'<time class="ram-date">{friendly_date(entry["due"])}</time><span class="ram-tag {tone}">{state}</span></div>'
        )
    agenda_markup = "".join(agenda_rows) or '<p class="ram-empty">Nenhum vencimento pendente nos próximos 30 dias.</p>'
    def process_chart(title):
        return ('<div class="ram-panel"><div class="ram-panel-head">'
                f'<div><h3>{h(title)}</h3><p class="ram-panel-sub">Distribuição dos processos cadastrados</p></div>'
                f'{link("processos", "Ver processos")}</div><div class="ram-chart">{bars}</div></div>')

    def deadline_list(title):
        return ('<div class="ram-panel"><div class="ram-panel-head">'
                f'<div><h3>{h(title)}</h3><p class="ram-panel-sub">Vencidos e próximos 30 dias</p></div>'
                f'{link("prazos", "Ver agenda")}</div>{agenda_markup}</div>')

    def portfolio_panel(title):
        if not products:
            detail = ("Cadastre um fabricante e um produto para começar." if can_edit
                      else "Os produtos liberados para o seu perfil aparecerão aqui.")
            return f'<section class="ram-panel"><h3>{h(title)}</h3><p class="ram-empty">{h(detail)}</p></section>'
        portfolio = "".join(
            f'<tr><td>{h(row["name"])}</td><td>{h(row["code"])}</td><td>Classe {h(row["risk_class"])}</td>'
            f'<td><span class="ram-tag {"green" if row["status"] == "Registrado" else ""}">{h(row["status"])}</span></td>'
            f'<td>{h(row["owner"] or "—")}</td></tr>'
            for row in products[:4]
        )
        return ('<section class="ram-panel"><div class="ram-panel-head">'
                f'<div><h3>{h(title)}</h3><p class="ram-panel-sub">Dispositivos e responsáveis</p></div>'
                f'{link("produtos", "Ver produtos")}</div><table class="ram-table">'
                '<thead><tr><th>Produto</th><th>Código</th><th>Risco</th><th>Status</th><th>Responsável</th></tr></thead>'
                f'<tbody>{portfolio}</tbody></table></section>')

    visual = PAGE_NAMES.get().get("painel", {}).get("visual", {})
    if "nodes" in visual:
        from regulatory.visual_view import dashboard_markup
        render_html(dashboard_markup(visual["nodes"], {
            "native_agenda": lambda title: hero if title == "Resumo de vencimentos" else
                hero.replace(f"<h2>{h(agenda_title)}</h2>", f"<h2>{h(title)}</h2><p>{h(agenda_title)}</p>"),
            "native_metrics": lambda title: indicators if title == "Indicadores regulatórios" else
                f"<h3>{h(title)}</h3>{indicators}",
            "native_process_chart": process_chart, "native_deadline_list": deadline_list, "native_portfolio": portfolio_panel,
        }))
    else:
        render_html(hero)
        render_html(indicators)
        render_html('<section class="ram-overview">' + process_chart("Processos por status") +
                    deadline_list("Agenda regulatória") + '</section>')
        render_html(portfolio_panel("Portfólio regulatório"))


def download(label, data, filename, mime):
    from regulatory import auth

    if not auth.enabled():
        st.download_button(label, data, filename, mime, on_click="ignore")
        return
    # Sensitive bytes travel in the authenticated Streamlit session.
    # The iframe makes a browser-local Blob without a retrievable /media URL.
    import base64
    from streamlit.components.v1 import html as component

    encoded = base64.b64encode(data).decode("ascii")
    component(
        f'<button id="download" style="font:600 14px system-ui;color:#156b61;background:#edf8f5;'
        f'border:1px solid #bfdfd7;border-radius:8px;padding:9px 15px;cursor:pointer">{h(label)}</button>'
        f'<i id="file" data-filename="{h(filename)}" data-mime="{h(mime)}" '
        f'data-content="{encoded}" hidden></i>'
        '<script>document.getElementById("download").onclick=()=>{'
        'const info=document.getElementById("file").dataset;'
        'const raw=atob(info.content), bytes=Uint8Array.from(raw,c=>c.charCodeAt(0));'
        'const url=URL.createObjectURL(new Blob([bytes],{type:info.mime}));'
        'const link=document.createElement("a");link.href=url;link.download=info.filename;'
        'document.body.appendChild(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);};</script>',
        height=46,
    )
