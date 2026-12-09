"""Preview and approval of the three-tab regulatory workbook."""
from collections import Counter, defaultdict
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
import json
import re
from pathlib import PurePath
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.datetime import from_excel
from openpyxl.utils.exceptions import InvalidFileException

from regulatory import auth, db
from regulatory.tracking import model as m

LIMIT = 10 * 1024 * 1024
MONTHS = dict(zip(("janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho",
                   "agosto", "setembro", "outubro", "novembro", "dezembro"), range(1, 13)))
NAT_HEADERS = {
    "categoria": "category", "produto": "product", "codigo do assunto/tipo": "subject", "fabricante": "manufacturer",
    "data de protocolo": "protocol", "numero do processo": "process", "numero do expediente": "dispatch",
    "status": "status", "posicao na fila": "queue", "data da atualizacao": "updated", "observacoes": "notes",
}
INT_HEADERS = {"categoria": "category", "produto": "product", "assunto": "subject", "pais": "country",
               "fabricante": "manufacturer", "data de protocolo": "protocol"}
DATE_PATTERN = r"(\d{1,2}/\d{1,2}/\d{4})"


def sheet_keys(book):
    return {m.key(sheet.title): sheet for sheet in book}


def original(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if value is None or isinstance(value, (int, float, bool)):
        return value
    return str(value)


def text(value):
    val = original(value)
    return "" if val is None else str(val).strip()


def classified_date(value, epoch, year, *, day=False):
    if value is None or value in {"", "_", "-"}:
        return ""
    if isinstance(value, (date, datetime)):
        return original(value)
    if isinstance(value, (float, int)) and not isinstance(value, bool) and 30_000 <= value <= 100_000:
        converted = from_excel(value, epoch)
        if isinstance(converted, datetime):
            return converted.date().isoformat()
    raw = text(value)
    if month := MONTHS.get(m.key(raw)):
        return f"{year}-{month:02d}" if year and not day else ""
    try:
        return m.period(raw, partial=not day)
    except ValueError:
        return ""


def stated_date(sentence, prefix):
    found = re.search(prefix + r"\s+" + DATE_PATTERN, sentence, flags=re.I)
    if found:
        try:
            return m.period(found.group(1))
        except ValueError:
            return ""
    return ""


def requirement_phase(status):
    normal = m.key(status)
    if "indeferid" in normal:
        return "denied"
    if "deferid" in normal:
        return "granted"
    if "aguardando" in normal and ("cumprimento" in normal or "manifestacao" in normal):
        return "waiting"
    if "em exigencia" in normal or "em andamento" in normal or normal == "exigencia":
        return "working"
    if "cumprimento" in normal and "protocolado" in normal:
        return "filed"
    return ""


def national_group(category):
    category = m.key(category)
    if "inspecao" in category:
        return "inspection"
    if "cbpf" in category:
        return "cbpf_renewal" if "renovacao" in category else "cbpf_initial"
    if "pos-registro" in category or "pos registro" in category:
        return "post"
    if "registro" in category:
        return "record"
    return "other"


def international_group(category, subject):
    combined = m.key(category + " " + subject)
    if "renovacao" in combined or "renovacoes" in combined:
        return "int_renewal"
    if "pos-registro" in combined or "pos registro" in combined:
        return "int_post"
    if "notifica" in combined:
        return "int_notification"
    if "registro" in combined:
        return "int_record"
    return "other"


def row_fields(sheet_kind, row, epoch, year):
    fields = {field: text(value) for field, value in row.items() if value is not None}
    category, subject = fields.get("category", ""), fields.get("subject", "")
    normal = m.key(category)
    converted = classified_date(row.get("protocol"), epoch, year)
    warnings = []
    if row.get("protocol") and not converted:
        warnings.append("Data não reconhecida, preservada na origem.")
    if sheet_kind == m.INTERNATIONAL:
        group = international_group(category, subject)
        fields["group"] = group
        fields["protocol"] = converted
        return m.INTERNATIONAL, fields, warnings
    if "artes homologadas" in normal or "marketing" in normal:
        quantity = row.get("status")
        amount = original(quantity)
        if not (type(amount) is int and amount >= 0):
            amount = ""
            if quantity is not None:
                warnings.append("A quantidade não é numérica. Confira a célula de Status na origem.")
        fields = {name: value for name, value in fields.items() if name in m.COLUMNS[m.MATERIALS]}
        fields.update(group="marketing" if "marketing" in normal else "art",
                      material_type=subject, date=converted, quantity=amount, status="Homologada" if "homologadas" in normal else "")
        return m.MATERIALS, fields, warnings

    fields["group"] = national_group(category)
    fields["protocol"] = converted
    fields["updated"] = classified_date(row.get("updated"), epoch, year, day=True)
    status = fields.get("status", "")
    notes = fields.get("notes", "")
    phase = requirement_phase(status)
    receipt = stated_date(notes, r"exig[eê]ncia\s+recebida\s+em")
    fulfillment = stated_date(status + " " + notes, r"cumprimento\s+de\s+exig[eê]ncia\s+protocolado\s+em")
    if "em exigencia" in normal:
        fields.pop("protocol", None)
        fields["source_date"] = converted
        warnings += (["A data da coluna de protocolo nesta linha de exigência foi preservada como data da origem. Confirme seu significado."] if converted else [])
        fields["requirement_phase"] = phase or "received"
        kind = m.REQUIREMENTS
    else:
        kind = m.NATIONAL
        if fields["group"] == "inspection":
            fields["source_date"] = fields.pop("protocol")
        # A decision on a petition alone is not evidence that it ever received a requirement.
        if phase in {"working", "waiting", "filed"} or receipt or fulfillment:
            fields["requirement_phase"] = phase or "received"
    if receipt:
        fields["receipt"] = receipt
    if fulfillment:
        fields["fulfillment"] = fulfillment
    due = stated_date(notes, r"(?:prazo(?:\s+regulat[oó]rio)?|data limite)\s*(?:at[eé]|em|:)?")
    if due:
        fields["regulatory_due"] = due
    return kind, fields, warnings


def map_sheet(sheet, expected, sheet_kind, epoch, year):
    iterator = iter(sheet.values)
    header = None
    for row_number, row in enumerate(iterator, 1):
        names = {index: m.key(text(name)) for index, name in enumerate(row) if name is not None}
        if set(expected).issubset(names.values()):
            header = {index: expected[value] for index, value in names.items() if value in expected}
            names = {index: text(row[index]) for index in names}
            break
        if row_number >= 20:
            break
    if not header or len(set(header.values())) != len(expected) or len(header) != len(expected):
        raise ValueError(f"A aba {sheet.title} precisa conter as colunas originais com cabeçalhos únicos.")
    for index, row in enumerate(iterator, row_number + 1):
        if not any(value is not None and text(value) for value in row):
            continue
        raw = {field: row[pos] for pos, field in header.items()}
        original_cells = [{"column": get_column_letter(pos + 1), "label": names.get(pos, get_column_letter(pos + 1)),
                           "value": original(value)}
                          for pos, value in enumerate(row) if value is not None]
        kind, fields, warnings = row_fields(sheet_kind, raw, epoch, year)
        yield {"kind": kind, "fields": fields,
               "origin": {"sheet": sheet.title, "row": index, "cells": original_cells, "warnings": warnings}}


def dashboard_context(sheet):
    year, area = None, "Indicadores principais"
    figures = []
    for index, row in enumerate(sheet.values, 1):
        for pos, value in enumerate(row):
            if not isinstance(value, str):
                continue
            label = value.strip()
            normal = m.key(label)
            if normal.startswith("dashboard"):
                year_match = re.search(r"\b(20\d{2})\b", label)
                if year_match:
                    year = int(year_match.group(1))
            if normal.startswith("status das exigencias") or normal.startswith("itens por categoria") or normal == "indicadores internacionais":
                area = label
            number = row[pos + 1] if pos + 1 < len(row) else None
            if label and type(number) in (int, float):
                figures.append({"area": area, "label": label, "point": f"{get_column_letter(pos + 2)}{index}", "declared": number})
    return year, figures


def observed(records, item):
    label, area = m.key(item["label"]), m.key(item["area"])
    fields = [(row["kind"], row["fields"]) for row in records]
    if "status das exigencias" in area:
        return None, "A planilha não identifica o histórico completo de cada exigência. O estado atual e o evento histórico são apurados separadamente no sistema."
    if "arte" in label and "homologad" in label:
        return sum(data["quantity"] for kind, data in fields if kind == m.MATERIALS and
                   data.get("status") == "Homologada" and type(data.get("quantity")) is int), "Soma das quantidades."
    if "marketing" in label:
        return sum(kind == m.MATERIALS and data.get("group") == "marketing" for kind, data in fields), "Linhas de materiais de marketing identificadas."
    if "internacion" in area or "internacion" in label:
        groups = {"int_renewal"} if "renovac" in label else {"int_post"} if label.startswith("pos") else {"int_record", "int_notification"}
        return sum(kind == m.INTERNATIONAL and data.get("group") in groups for kind, data in fields), "Linhas da aba internacional."
    if "cbpf" in label or "inspecao" in label:
        group = national_group(label)
        return sum(kind == m.NATIONAL and data.get("group") == group for kind, data in fields), "Linhas da categoria nacional."
    if "registro" in label:
        group = national_group(label)
        kind = m.REQUIREMENTS if "em exigencia" in label or "em fase de cumprimento" in label else m.NATIONAL
        return sum(record_kind == kind and data.get("group") == group for record_kind, data in fields), "Linhas da categoria de origem. As situações atuais também incluem o status informado nas linhas de protocolo."
    return None, "Critério não identificado com segurança."


def fingerprints(records):
    seen = defaultdict(list)
    for row in records:
        data = row["fields"]
        coord = {"sheet": row["origin"]["sheet"], "row": row["origin"]["row"]}
        process, dispatch = m.key(data.get("process", "")), m.key(data.get("dispatch", ""))
        if process and dispatch:
            seen[("processo e expediente coincidentes", process, dispatch)].append(coord)
        signature = tuple(m.key(str(data.get(name, "") or "")) for name in ("product", "manufacturer", "subject", "country",
                                                                                 "protocol", "date", "material_type", "source_date"))
        if any(signature) and not (process or dispatch):
            seen[("campos principais coincidentes", row["kind"], *signature)].append(coord)
    return [{"reason": group[0], "rows": coords} for group, coords in seen.items() if len(coords) > 1]


def analyze(content, name):
    if not isinstance(content, bytes) or not 0 < len(content) <= LIMIT:
        raise ValueError("Selecione um arquivo XLSX de até 10 MB.")
    only_name = PurePath(name.replace("\\", "/")).name[:160]
    if not only_name.casefold().endswith(".xlsx"):
        raise ValueError("Selecione um arquivo .xlsx.")
    try:
        with ZipFile(BytesIO(content)) as archive:
            parts = archive.infolist()
            if len(parts) > 1000 or sum(part.file_size for part in parts) > 40 * 1024 * 1024:
                raise ValueError("O arquivo descompactado ultrapassa os limites de importação.")
            if any(part.flag_bits & 1 for part in parts):
                raise ValueError("Abra uma cópia do XLSX sem senha de arquivo.")
            workbook = load_workbook(BytesIO(content), data_only=True, read_only=True, keep_links=False)
    except (BadZipFile, InvalidFileException, KeyError, OSError) as exc:
        raise ValueError("O arquivo XLSX não pôde ser interpretado.") from exc
    try:
        sheets = sheet_keys(workbook)
        needed = ("dashboard", "dados nacionais", "dados internacional")
        if not all(name in sheets for name in needed):
            raise ValueError("São necessárias as abas Dashboard, Dados Nacionais e Dados Internacional.")
        for tab in needed:
            sheet = sheets[tab]
            if (sheet.max_row or 0) > 8000 or (sheet.max_column or 0) > 100:
                raise ValueError("Cada aba deve ter até 8.000 linhas e 100 colunas.")
        year, figures = dashboard_context(sheets["dashboard"])
        records = list(map_sheet(sheets["dados nacionais"], NAT_HEADERS, m.NATIONAL, workbook.epoch, year))
        national_rows = len(records)
        records.extend(map_sheet(sheets["dados internacional"], INT_HEADERS, m.INTERNATIONAL, workbook.epoch, year))
    finally:
        workbook.close()
    if not records:
        raise ValueError("A planilha não contém linhas de dados para importar.")
    for item in figures:
        total, basis = observed(records, item)
        item.update(observed=total, difference=total - item["declared"] if total is not None else None, basis=basis)
    kinds = Counter(row["kind"] for row in records)
    quantities = sum(row["fields"].get("quantity", 0) for row in records if row["kind"] == m.MATERIALS and
                     row["fields"].get("status") == "Homologada" and type(row["fields"].get("quantity")) is int)
    summary = {"year": year, "national_rows": national_rows, "international_rows": kinds[m.INTERNATIONAL],
               "requirements_rows": kinds[m.REQUIREMENTS], "material_rows": kinds[m.MATERIALS], "art_units": quantities,
               "unknown_countries": sum(row["kind"] == m.INTERNATIONAL and not row["fields"].get("country") for row in records),
               "duplicate_groups": fingerprints(records), "reconciliation": figures}
    return {"digest": sha256(content).hexdigest(), "filename": only_name, "records": records, "summary": summary}


def preview(actor, content, filename):
    if not actor.can_admin:
        raise PermissionError("A importação exige permissão de administração.")
    report = analyze(content, filename)
    with db.connect() as con:
        auth.validate_admin(con, actor)
        prior = con.execute("SELECT id FROM tracking_imports WHERE digest=?", (report["digest"],)).fetchone()
        scope = m.access(con, actor)
        existing = m.entries(con, scope, archive=True)
    key_pairs = {(m.key(row["fields"].get("process", "")), m.key(row["fields"].get("dispatch", ""))) for row in existing}
    matches = []
    for row in report["records"]:
        fields = row["fields"]
        pair = (m.key(fields.get("process", "")), m.key(fields.get("dispatch", "")))
        if all(pair) and pair in key_pairs:
            matches.append({"sheet": row["origin"]["sheet"], "row": row["origin"]["row"]})
    report["summary"]["matches_existing"] = matches
    return report | {"already_imported": bool(prior)}


def commit(actor, raw, filename, approval):
    if not actor.can_admin:
        raise PermissionError("A importação exige permissão de administração.")
    if not approval:
        raise ValueError("Abra a prévia e confirme a importação.")
    report = preview(actor, raw, filename)
    if report["digest"] != approval:
        raise ValueError("O arquivo mudou desde a prévia. Revise novamente antes de importar.")
    summary = report["summary"]
    with db.connect() as con:
        db.lock_write(con, "tracking_write")
        auth.validate_admin(con, actor)
        if con.execute("SELECT id FROM tracking_imports WHERE digest=?", (approval,)).fetchone():
            raise m.Conflict("Este arquivo já foi importado. Nenhuma linha adicional foi gravada.")
        _, config = m.configuration(con)
        batch = con.execute("INSERT INTO tracking_imports(digest,filename,created_at,actor_id,summary) VALUES (?,?,?,?,?) RETURNING id",
                            (approval, report["filename"], db.timestamp(), actor.id, m.json_text(summary))).fetchone()[0]
        for entry in report["records"]:
            kind = entry["kind"]
            fields = m.valid_fields(kind, entry["fields"], config)
            m.insert(con, actor, kind, fields, "Importação", origin=entry["origin"], import_id=batch)
    return {"import_id": batch, "summary": summary, "rows": len(report["records"])}


def latest_reports(con):
    return [{**dict(row), "summary": json.loads(row["summary"])}
            for row in con.execute("SELECT id,filename,created_at,summary FROM tracking_imports ORDER BY id DESC LIMIT 20")]
