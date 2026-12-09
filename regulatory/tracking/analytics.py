"""Derived metrics, events and reporting scopes."""
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta

from regulatory import db
from regulatory.tracking import model as m

MONTH_LABELS = ("Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez")
FILTERS = {"product": "Produto", "manufacturer": "Fabricante", "country": "País", "category": "Categoria"}
REPORTS = {
    "status": "Status Report completo", "monthly": "Levantamento mensal", "annual": "Levantamento anual",
    "manufacturer": "Relatório por fabricante", "country": "Relatório por país",
    "requirements": "Relatório de exigências", "cbpf": "Relatório de CBPF", "arts": "Relatório de artes homologadas",
    "dashboard": "Dashboard consolidado",
}


def activity_date(record):
    fields = record["fields"]
    return {"national": fields.get("protocol") or fields.get("source_date"), "international": fields.get("protocol"),
            "materials": fields.get("date"), "requirements": fields.get("receipt") or fields.get("fulfillment"),
            "events": fields.get("event_date")}[record["kind"]] or ""


def in_period(value, filters):
    if not value:
        return not (filters.get("year") or filters.get("month") or filters.get("start") or filters.get("end"))
    year, month = filters.get("year"), filters.get("month")
    if year and value[:4] != str(year):
        return False
    if month and value[5:7] != f"{month:02d}":
        return False
    if len(value) == 7:
        beginning = value + "-01"
        ending = value + f"-{monthrange(int(value[:4]), int(value[5:7]))[1]:02d}"
        return (not filters.get("start") or ending >= filters["start"]) and (not filters.get("end") or beginning <= filters["end"])
    return (not filters.get("start") or value >= filters["start"]) and (not filters.get("end") or value <= filters["end"])


def select(records, filters, *, time=True):
    return [record for record in records
            if all(not filters.get(name) or m.key(record["fields"].get(name, "")) == m.key(filters[name]) for name in FILTERS)
            and (not time or in_period(activity_date(record), filters))]


def record_phase(fields):
    phase = fields.get("requirement_phase")
    if phase:
        return phase
    status = m.key(fields.get("status", ""))
    if "indeferid" in status and (fields.get("receipt") or fields.get("fulfillment")):
        return "denied"
    if ("deferid" in status or status == "regularizado") and (fields.get("receipt") or fields.get("fulfillment")):
        return "granted"
    if "aguardando" in status and ("cumprimento" in status or "manifestacao" in status):
        return "waiting"
    if fields.get("fulfillment") or ("cumprimento" in status and "protocolado" in status):
        return "filed"
    if "exigencia" in status or "cumprimento" in status:
        return "working"
    if any(fields.get(name) for name in ("receipt", "regulatory_due", "internal_due")):
        return "received"
    return ""


def demands(records):
    explicit = {row["fields"].get("parent_id") for row in records if row["kind"] == m.REQUIREMENTS}
    separate = [row for row in records if row["kind"] == m.REQUIREMENTS]
    known = {(row["fields"].get("process"), row["fields"].get("dispatch")) for row in separate}
    embedded = []
    for row in records:
        data = row["fields"]
        pair = (data.get("process"), data.get("dispatch"))
        if (row["kind"] == m.NATIONAL and row["id"] not in explicit and not (all(pair) and pair in known)
                and record_phase(data)):
            embedded.append(row)
    return [row | {"phase": record_phase(row["fields"]) or "received"} for row in [*separate, *embedded]]


def delivery(record, config):
    return m.key(record["fields"].get("status", "")) in {m.key(name) for name in config["delivery_status"]}


def quantity(record):
    value = record["fields"].get("quantity")
    return value if type(value) is int else 0


def event_candidates(records, needed):
    closed = {row["id"] for row in needed if row["phase"] in m.CLOSED}
    for row in records:
        fields = row["fields"]
        for name, label in (("event_date", "Compromisso"), ("expiry", "Validade / renovação"),
                            ("internal_due", "Prazo interno"), ("regulatory_due", "Prazo regulatório")):
            if name in ("internal_due", "regulatory_due") and row["id"] in closed:
                continue
            when = fields.get(name, "")
            if not when or len(when) != 10:
                continue
            title = fields.get("subject") or fields.get("category") or fields.get("product") or label
            yield {"record_id": row["id"], "kind": row["kind"], "date": when, "label": label,
                   "title": title, "owner": fields.get("owner", ""), "product": fields.get("product", ""),
                   "basis": fields.get("due_basis", {}) if name == "regulatory_due" else {}}


def entry(label, records, *, weight=None):
    return {"label": label, "value": sum(weight(row) for row in records) if weight else len(records),
            "ids": list(dict.fromkeys(row["id"] for row in records))}


def buckets(rows, getter, weight=None, labels=None):
    groups = defaultdict(list)
    for row in rows:
        groups[getter(row) or "Não informado"].append(row)
    if labels:
        return [entry(name, groups.get(name, []), weight=weight) for name in labels]
    return sorted((entry(name, subset, weight=weight) for name, subset in groups.items()),
                  key=lambda point: (-point["value"], point["label"].casefold()))


def unit_month(value):
    return MONTH_LABELS[int(value[5:7]) - 1] if value else "Sem data"


def summary(records, filters, config, *, today=None):
    today = today or db.today()
    dimensions = select(records, filters, time=False)
    period = select(records, filters)
    national = [row for row in period if row["kind"] == m.NATIONAL]
    international = [row for row in period if row["kind"] == m.INTERNATIONAL]
    materials = [row for row in period if row["kind"] == m.MATERIALS]
    completed = [row for row in materials if delivery(row, config)]
    arts = [row for row in completed if row["fields"].get("group") in {"art", "ifu"}]
    needed = demands(dimensions)
    current = [row for row in needed if row["phase"] in {"received", "working"}]
    receipts = [row for row in needed if row["fields"].get("receipt") and in_period(row["fields"]["receipt"], filters)]
    compliance = [row for row in needed if row["fields"].get("fulfillment") and in_period(row["fields"]["fulfillment"], filters)]
    events = sorted(event_candidates(dimensions, needed), key=lambda item: (item["date"], item["record_id"], item["label"]))
    due = [event for event in events if event["label"] in ("Prazo regulatório", "Prazo interno")]
    horizon = (today + timedelta(days=config["warning_days"])).isoformat()
    today_iso = today.isoformat()
    near_ids = {event["record_id"] for event in due if today_iso <= event["date"] <= horizon}
    overdue_ids = {event["record_id"] for event in due if event["date"] < today_iso}

    def grouped(rows, groups, label, protocol=False):
        filtered = [row for row in rows if row["fields"].get("group") in groups and
                    (not protocol or row["fields"].get("protocol"))]
        return entry(label, filtered)

    protocols = [row for row in national + international if row["fields"].get("protocol")]
    cards = {
        "Protocolos e atividades nacionais": [
            grouped(national, {"record"}, "Registros protocolados", protocol=True),
            grouped(national, {"post"}, "Pós-registros protocolados", protocol=True),
            grouped(national, {"cbpf_initial"}, "Certificações iniciais de CBPF", protocol=True),
            grouped(national, {"cbpf_renewal"}, "Renovações de CBPF", protocol=True),
            grouped(national, {"inspection"}, "Acompanhamento de inspeções"),
            grouped(current, {"record"}, "Registros em exigência"),
            grouped(current, {"post"}, "Pós-registros em exigência"),
        ],
        "Internacional": [
            grouped(international, {"int_record", "int_notification"}, "Registros e notificações", protocol=True),
            grouped(international, {"int_post"}, "Pós-registros", protocol=True),
            grouped(international, {"int_renewal"}, "Renovações de registros", protocol=True),
        ],
        "Entregas": [
            entry("Artes homologadas", arts, weight=quantity),
            entry("Materiais de marketing", [row for row in completed if row["fields"].get("group") == "marketing"], weight=quantity),
            entry("Instruções de uso", [row for row in completed if row["fields"].get("group") == "ifu" or
                                       m.key(row["fields"].get("material_type", "")).startswith(("ifu", "instrucao", "instrucoes"))], weight=quantity),
            entry("Demais atividades", [row for row in completed if row["fields"].get("group") == "other"], weight=quantity),
        ],
        "Exigências e prazos": [
            entry("Exigências recebidas no período", receipts),
            entry("Em cumprimento", current),
            entry("Cumprimentos protocolados no período", compliance),
            entry("Aguardando manifestação da ANVISA", [row for row in needed if row["phase"] == "waiting"]),
            entry("Deferidas", [row for row in needed if row["phase"] == "granted"]),
            entry("Indeferidas", [row for row in needed if row["phase"] == "denied"]),
            entry("Prazos próximos", [row for row in dimensions if row["id"] in near_ids]),
            entry("Prazos vencidos", [row for row in dimensions if row["id"] in overdue_ids]),
        ],
    }
    rates = []
    for month in MONTH_LABELS:
        rates.append({"label": month, "series": [
            entry("Recebidas", [row for row in receipts if unit_month(row["fields"]["receipt"]) == month]),
            entry("Cumpridas", [row for row in compliance if unit_month(row["fields"]["fulfillment"]) == month])
        ]})
    charts = {
        "Protocolos por mês": buckets(protocols, lambda row: unit_month(row["fields"]["protocol"]), labels=MONTH_LABELS),
        "Protocolos por categoria": buckets(protocols, lambda row: m.CATEGORY_GROUP.get(row["fields"].get("group"))),
        "Processos por fabricante": buckets(national + international, lambda row: row["fields"].get("manufacturer")),
        "Processos por status": buckets([row for row in dimensions if row["kind"] in (m.NATIONAL, m.INTERNATIONAL)],
                                        lambda row: row["fields"].get("status")),
        "Registros internacionais por país": buckets(
            [row for row in international if row["fields"].get("group") in {"int_record", "int_notification"}],
            lambda row: row["fields"].get("country")),
        "Artes homologadas por fabricante": buckets(arts, lambda row: row["fields"].get("manufacturer"), weight=quantity),
        "Evolução mensal das entregas": buckets(completed, lambda row: unit_month(row["fields"].get("date", "")),
                                               weight=quantity, labels=MONTH_LABELS),
        "Comparativo anual de protocolos": sorted(buckets(
            [row for row in dimensions if row["kind"] in (m.NATIONAL, m.INTERNATIONAL) and row["fields"].get("protocol")],
            lambda row: row["fields"]["protocol"][:4]), key=lambda item: item["label"]),
    }
    selected_events = [event for event in events if in_period(event["date"], filters)]
    undated = [row for row in dimensions if not activity_date(row)]
    return {"cards": cards, "charts": charts, "receipts_vs_fulfilled": rates, "events": selected_events,
            "undated": entry("Registros sem data do indicador", undated),
            "unverified_receipts": entry("Exigências sem data de recebimento", [row for row in needed if not row["fields"].get("receipt")]),
            "period_count": len(period)}


def annual(records, filters, config):
    groups = defaultdict(lambda: [0] * 12)
    selected = select(records, filters)
    for row in selected:
        fields = row["fields"]
        when = activity_date(row)
        if not when or row["kind"] == m.EVENTS:
            continue
        if row["kind"] == m.MATERIALS and not delivery(row, config):
            continue
        if row["kind"] == m.REQUIREMENTS and not fields.get("receipt"):
            continue
        month = int(when[5:7])
        group = fields.get("group")
        label = m.CATEGORY_GROUP.get(group, fields.get("category") or "Sem categoria")
        if row["kind"] == m.MATERIALS and group == "art":
            label = "Artes homologadas" if m.key(fields.get("status", "")) == "homologada" else "Artes entregues"
        groups[(row["kind"], label)][month - 1] += quantity(row) if row["kind"] == m.MATERIALS else 1
    return [{"kind": kind, "label": category, "months": months, "total": sum(months)}
            for (kind, category), months in sorted(groups.items())]


def queue_series(events, ids):
    positions = defaultdict(list)
    for event in reversed(events):
        rid = event["record_id"]
        if rid not in ids:
            continue
        data, old = event["after"]["fields"], event["before"].get("fields", {})
        new = str(data.get("queue", ""))
        when = data.get("updated", "")
        if not new.isascii() or not new.isdigit() or not when or (new == old.get("queue") and when == old.get("updated")):
            continue
        value = int(new)
        before = positions[rid][-1]["value"] if positions[rid] else None
        positions[rid].append({"value": value, "date": when, "change": value - before if before is not None else None,
                               "timeline": event["changed_at"]})
    return dict(positions)
