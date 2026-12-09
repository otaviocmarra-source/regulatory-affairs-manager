from calendar import Calendar
from collections import defaultdict
from datetime import date, timedelta
from urllib.parse import urlencode

import streamlit as st

from regulatory import db, ui


MONTHS = ("Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
          "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro")
COLORS = {"Exigência": "#962f3a", "CBPF": "#855013", "Registro": "#135791", "Atividade": "#17685f", "Evento": "#684079"}
COLUMNS = {"display": "Data", "kind": "Tipo", "title": "Compromisso", "product": "Produto ou fabricante",
           "manufacturer": "Fabricante", "owner": "Responsável"}


def selected_day():
    try:
        return date.fromisoformat(st.query_params.get("dia", ""))
    except ValueError:
        return db.today()


def month_markup(year, month, events):
    weekdays = "".join(f"<th scope='col'>{label}</th>" for label in ("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"))
    weeks = []
    for days in Calendar().monthdayscalendar(year, month):
        cells = []
        for day in days:
            if not day:
                cells.append("<td></td>")
                continue
            value = date(year, month, day)
            types = events.get(value.isoformat(), set())
            if types:
                color = COLORS[next(kind for kind in COLORS if kind in types)]
                query = urlencode({"pagina": "prazos", "deadline_tabs": "Calendário", "dia": value.isoformat()})
                label = f"{value.strftime('%d/%m/%Y')} · " + ", ".join(sorted(types))
                cells.append(f'<td><a href="?{query}" style="background:{color}" title="{ui.h(label)}" '
                             f'aria-label="{ui.h(label)}">{day}</a></td>')
            else:
                cells.append(f"<td>{day}</td>")
        weeks.append("<tr>" + "".join(cells) + "</tr>")
    return (f'<section class="ram-month"><h3>{MONTHS[month - 1]}</h3>'
            f'<table aria-label="{MONTHS[month - 1]} de {year}"><thead><tr>{weekdays}</tr></thead>'
            f'<tbody>{"".join(weeks)}</tbody></table></section>')


def page(can_edit=False):
    ui.section("calendar_title", "Calendário regulatório")
    ui.section("calendar_description", "Consulte os prazos registrados em exigências, fichas ANVISA, CBPF e atividades.", caption=True)
    today = selected_day()
    left, middle, right = st.columns(3)
    view = left.selectbox("Visualização", ("Anual", "Mensal", "Semanal", "Lista"))
    anchor = middle.date_input("Data de referência", value=today, min_value=date(1900, 1, 1),
                               max_value=date(2150, 12, 31), format="DD/MM/YYYY")
    events = ui.scheduled_deadlines()
    chosen_year = right.number_input("Ano", min_value=1900, max_value=2150, value=anchor.year, step=1) if view in ("Anual", "Lista") else anchor.year
    filters = st.columns(4)
    selected = {}
    for column, (field, label) in zip(filters, (("kind", "Tipo de evento"), ("product", "Produto"),
                                                ("manufacturer", "Fabricante"), ("owner", "Responsável"))):
        choices = sorted({event[field] for event in events if event[field]}, key=str.casefold)
        selected[field] = column.selectbox(label, choices, index=None, placeholder="Todos")
    rows = [event for event in events if event["due"].startswith(f"{chosen_year}-")
            and all(not value or event[field] == value for field, value in selected.items())]
    if view in ("Anual", "Mensal"):
        daily_types = defaultdict(set)
        for row in rows:
            daily_types[row["due"]].add(row["kind"])
        months = range(1, 13) if view == "Anual" else (anchor.month,)
        legend = " · ".join(f'<span style="color:{color};font-weight:700">{kind}</span>' for kind, color in COLORS.items())
        st.html(f'<p>{legend}</p><div class="ram-annual">{"".join(month_markup(chosen_year, month, daily_types) for month in months)}</div>')
        st.subheader(f"Compromissos em {anchor.strftime('%d/%m/%Y')}")
        rows = [row for row in rows if row["due"] == anchor.isoformat()]
    elif view == "Semanal":
        start = anchor - timedelta(days=anchor.weekday())
        end = start + timedelta(days=6)
        rows = [event for event in events if start.isoformat() <= event["due"] <= end.isoformat()
                and all(not value or event[field] == value for field, value in selected.items())]
    for row in rows:
        row["display"] = ui.friendly_date(row["due"])
    ui.table(rows, COLUMNS, "Nenhum compromisso para o período e os filtros selecionados.")
    if can_edit:
        edit_events(anchor)


def edit_events(anchor):
    from regulatory.records_ui import field, record_form

    admin = ui.SCOPE.get() is None
    products = ui.product_list()
    if not products and not admin:
        return
    records = ui.scoped("SELECT e.* FROM calendar_events e", "e.product_id", suffix="ORDER BY e.due, e.id")
    if admin:
        records += db.rows("SELECT * FROM calendar_events WHERE product_id IS NULL ORDER BY due, id")
    with st.expander("Cadastrar ou editar evento"):
        current = ui.edit_picker(records, lambda row: f'{row["due"]} · {row["title"]}', "calendar_event_edit")
        if not current:
            current = {"due": anchor.isoformat()}
        record_form("calendar_events", current, (
            field("title", "Título do evento *"), field("due", "Data do evento *", "date"),
            field("product_id", "Produto" if admin else "Produto *", "optional_fk" if admin else "fk", (products, lambda row: row["name"])),
            field("owner", "Responsável"), field("notes", "Observações", "area"),
        ), "calendar_event", ("title", "due") if admin else ("title", "due", "product_id"))
