"""Cadastro de referência ANVISA e leitura local de campos rotulados."""
from datetime import date, datetime
import json
import re
import unicodedata
from urllib.parse import urlsplit

from regulatory import db


LABELS = {
    "holder_name": ("Detentor", "Razão social do detentor", "Nome da Empresa Detentora da Notificação ou do Registro do Dispositivo Médico"),
    "cnpj": ("CNPJ", "CNPJ do detentor", "CNPJ do Detentor da Notificação ou do Registro do Dispositivo Médico"),
    "afe": ("AFE", "Autorização de Funcionamento da Empresa", "Autorização de Funcionamento da Empresa AFE"),
    "name": ("Nome do Dispositivo Médico", "Nome comercial"),
    "technical_name": ("Nome Técnico do Dispositivo Médico", "Nome Técnico"),
    "registration_number": ("Número da Notificação ou do Registro do Dispositivo Médico", "Número do Registro", "Número da Notificação"),
    "registration_status": ("Situação da Notificação ou do Registro do Dispositivo Médico", "Situação", "Situação do registro"),
    "process_number": ("Processo da Notificação ou do Registro do Dispositivo Médico", "Processo", "Número do processo"),
    "manufacturer": ("Fabricante Legal do Dispositivo Médico", "Fabricante Legal", "Razão social do fabricante"),
    "country": ("País", "País do fabricante"),
    "identifier": ("Código Único", "Código Único ANVISA", "CNPJ do fabricante"),
    "site": ("Endereço", "Endereço do fabricante", "Endereço da unidade fabril"),
    "risk_class": ("Classificação de Risco do Dispositivo Médico", "Classificação de Risco", "Classe de risco"),
    "valid_from": ("Data de Início da Vigência da Notificação ou do Registro do Dispositivo Médico", "Data de Início da Vigência", "Início da vigência"),
    "valid_until": ("Data de Vencimento da Notificação ou do Registro do Dispositivo Médico", "Data de Vencimento", "Vencimento do registro"),
    "models": ("Modelos e apresentações comerciais", "Modelos"),
    "official_url": ("Link oficial", "Link da consulta", "URL"),
}
OPTION_LABELS = {"technical_name": "Nome técnico", "registration_status": "Situação do registro"}
DETAIL_FIELDS = (
    "holder_id", "technical_name_id", "registration_status_id", "registration_number", "process_number",
    "valid_from", "valid_until", "official_url", "models", "ifu_dispatches",
)
HOLDER_FIELDS = ("name", "cnpj", "afe", "address", "contact", "technical_lead")


def normalized(text):
    unaccented = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9]+", unaccented))


ALIASES = {normalized(label): key for key, labels in LABELS.items() for label in labels}
EMPTY_VALUES = {"", "nao informado", "nao informada", "nao se aplica", "sem informacao", "nao disponivel"}


def parse(text, extra_labels=None):
    fields, ambiguous = {}, set()
    pending = None
    aliases = {label: [key] for label, key in ALIASES.items()}
    for key, label in (extra_labels or {}).items():
        aliases.setdefault(normalized(label), []).append(key)

    def add(key, value):
        value = value.strip(" \t*|")
        if normalized(value) in EMPTY_VALUES or normalized(value).startswith("nao informad"):
            return
        if key in fields and fields[key] != value:
            ambiguous.add(key)
        fields.setdefault(key, value)

    for line in text.splitlines():
        line = line.strip(" \t*|")
        if not line or re.fullmatch(r"[-:| \t]+", line):
            continue
        pieces = re.split(r"\s*(?:\||\t|:)\s*", line, maxsplit=1)
        keys = aliases.get(normalized(pieces[0]))
        if keys:
            pending = None
            if len(pieces) == 2 and pieces[1].strip("* \t"):
                for key in keys:
                    add(key, pieces[1])
            else:
                pending = keys
        elif pending:
            for key in pending:
                add(key, line)
            pending = None
    return {key: value for key, value in fields.items() if key not in ambiguous}, sorted(ambiguous)


def risk(value):
    match = re.match(r"^(?:classe\s+)?(III|IV)(?=$|[^a-z0-9])", value.strip(), re.I)
    return match[1].upper() if match else None


def numeric_mask(value, pattern, template, label):
    if not value:
        return ""
    if not re.fullmatch(r"[0-9. /-]+", value):
        raise ValueError(f"Confira o formato de {label}.")
    compact = re.sub(r"[^0-9]", "", value)
    match = re.fullmatch(pattern, compact)
    if not match:
        raise ValueError(f"Confira o formato de {label}.")
    return template.format(*match.groups())


def cnpj_format(value):
    compact = re.sub(r"[. /-]", "", value.upper())
    match = re.fullmatch(r"([A-Z0-9]{2})([A-Z0-9]{3})([A-Z0-9]{3})([A-Z0-9]{4})([0-9]{2})", compact)
    if not match:
        raise ValueError("Informe o CNPJ do detentor com 14 caracteres, incluindo os dois dígitos verificadores.")
    return "{}.{}.{}/{}-{}".format(*match.groups())


def date_format(value):
    if not value:
        return ""
    for pattern in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(value, pattern).date()
        except ValueError:
            continue
        if date(1900, 1, 1) <= parsed <= date(2150, 12, 31):
            return parsed.isoformat()
    raise ValueError("Informe as datas no formato DD/MM/AAAA.")


def validate_details(details):
    values = {key: details.get(key) for key in DETAIL_FIELDS[:3]}
    values.update({key: str(details.get(key) or "").strip() for key in DETAIL_FIELDS[3:]})
    values["registration_number"] = numeric_mask(values["registration_number"], r"([0-9]{11})", "{}", "Registro ANVISA")
    values["process_number"] = numeric_mask(values["process_number"], r"([0-9]{5})([0-9]{6})([0-9]{4})([0-9]{2})",
                                           "{}.{}/{}-{}", "Processo ANVISA")
    for key in ("valid_from", "valid_until"):
        values[key] = date_format(values[key])
    start, end = values["valid_from"], values["valid_until"]
    if start and end and end < start:
        raise ValueError("O vencimento precisa ser posterior ou igual ao início da vigência.")
    if values["official_url"]:
        parts = urlsplit(values["official_url"])
        host = parts.hostname or ""
        if (parts.scheme != "https" or parts.username or parts.password
                or not (host == "anvisa.gov.br" or host.endswith(".anvisa.gov.br")
                        or host in {"gov.br", "www.gov.br"} and parts.path.startswith("/anvisa/"))):
            raise ValueError("Use um endereço HTTPS oficial da Anvisa.")
    return values


def save_option(kind, label, current=None):
    label = label.strip()
    if kind not in OPTION_LABELS or not normalized(label):
        raise ValueError("Informe o nome da opção.")
    with db.connect() as con:
        db.lock_write(con, "anvisa_catalog")
        if current:
            updated = con.execute(
                "UPDATE anvisa_options SET label = ?, normalized = ? WHERE id = ? AND kind = ? AND label = ?",
                (label, normalized(label), current["id"], kind, current["label"]),
            )
            if updated.rowcount != 1:
                raise ValueError("A opção foi alterada. Reabra o cadastro.")
        else:
            con.execute("INSERT INTO anvisa_options (kind, label, normalized) VALUES (?, ?, ?)", (kind, label, normalized(label)))


def holder_record(values):
    record = {field: values.get(field, "").strip() for field in HOLDER_FIELDS}
    if not record["name"]:
        raise ValueError("Informe a razão social do detentor.")
    record["cnpj"] = cnpj_format(record["cnpj"])
    record["afe"] = numeric_mask(record["afe"], r"([0-9])([0-9]{2})([0-9]{3})([0-9])", "{}.{}.{}-{}", "AFE")
    return record


def save_holder(values, current=None):
    with db.connect() as con:
        db.lock_write(con, "anvisa_catalog")
        record = holder_record(values)
        if not current:
            return insert_holder(con, record)
        assignments = ", ".join(f"{key} = ?" for key in HOLDER_FIELDS)
        condition = " AND ".join(f"{key} = ?" for key in HOLDER_FIELDS)
        updated = con.execute(f"UPDATE anvisa_holders SET {assignments} WHERE id = ? AND {condition}",
                              (*record.values(), current["id"], *(current[key] for key in HOLDER_FIELDS)))
        if updated.rowcount != 1:
            raise ValueError("O detentor foi alterado. Reabra o cadastro.")


def insert_holder(con, record):
    return con.execute(
        """INSERT INTO anvisa_holders (name, cnpj, afe, address, contact, technical_lead)
           VALUES (?, ?, ?, ?, ?, ?) RETURNING id""", tuple(record[key] for key in HOLDER_FIELDS)
    ).fetchone()[0]


def save_registration(values, actor, *, product_id=None, revision=0, product=None, manufacturer=None,
                      holder=None, new_technical_name=None, new_registration_status=None, source="Manual", scope=None,
                      product_expected=None, custom=None, manufacturer_custom=None):
    details = validate_details(values)
    with db.connect() as con:
        db.lock_write(con, "anvisa_catalog")
        from regulatory import form_config
        if isinstance(con, db.PostgresConnection):
            db.lock_write(con, "form_schema:products")
        rule = form_config.load_from(con, "products").rules.get("registration_number", {})
        if rule and not details["registration_number"]:
            original = product or (con.execute("SELECT status, risk_class FROM products WHERE id=?", (product_id,)).fetchone() if product_id else None)
            if rule.get("required") or form_config.matches_condition(rule.get("required_if"), dict(original or {})):
                raise ValueError("Informe o número do registro ANVISA para esta situação ou salve a ficha como rascunho.")
        if product_id is None:
            if isinstance(con, db.PostgresConnection):
                db.lock_write(con, "manufacturer_registry")
        if product_id is None and manufacturer:
            identifier = normalized(manufacturer["identifier"]).replace(" ", "")
            active = con.execute(
                """SELECT * FROM manufacturers m WHERE NOT EXISTS (
                   SELECT 1 FROM removed_records r WHERE r.entity = 'manufacturers' AND r.record_id = m.id)"""
            )
            for row in active:
                same_identifier = identifier and identifier == normalized(row["identifier"]).replace(" ", "")
                same_company = normalized(manufacturer["name"]) == normalized(row["name"]) and normalized(manufacturer["country"]) == normalized(row["country"])
                if same_identifier or same_company:
                    raise ValueError("O fabricante já está cadastrado. Selecione o cadastro existente.")
        if holder:
            if scope is not None:
                raise ValueError("A criação de detentores requer acesso administrativo.")
            record = holder_record(holder)
            if con.execute("SELECT 1 FROM anvisa_holders WHERE cnpj = ?", (record["cnpj"],)).fetchone():
                raise ValueError("O CNPJ já está cadastrado. Selecione o detentor existente.")
            details["holder_id"] = insert_holder(con, record)
        for kind, pending in (("technical_name", new_technical_name), ("registration_status", new_registration_status)):
            if not pending:
                continue
            if scope is not None or details[f"{kind}_id"]:
                raise ValueError("Escolha o cadastro existente ou confirme a criação do atributo.")
            label = pending.strip()
            key = normalized(label)
            if not key:
                raise ValueError("Informe o nome do atributo.")
            con.execute("""INSERT INTO anvisa_options (kind, label, normalized) VALUES (?, ?, ?)
                           ON CONFLICT (kind, normalized) DO NOTHING""", (kind, label, key))
            details[f"{kind}_id"] = con.execute(
                "SELECT id FROM anvisa_options WHERE kind = ? AND normalized = ?", (kind, key)
            ).fetchone()[0]
        for kind in OPTION_LABELS:
            option = details[f"{kind}_id"]
            if option and not con.execute("SELECT 1 FROM anvisa_options WHERE id = ? AND kind = ?", (option, kind)).fetchone():
                raise ValueError("Selecione uma opção atualizada da lista de atributos.")
        if product_id is None:
            if scope is not None or not product:
                raise ValueError("A criação de produtos requer acesso administrativo.")
            if manufacturer:
                maker_id = db.save_into(con, "manufacturers", manufacturer)
                if manufacturer_custom is not None:
                    from regulatory import form_config
                    form_config.save_values(con, "manufacturers", maker_id, manufacturer_custom)
                product = {**product, "manufacturer_id": maker_id}
            if not con.execute(
                """SELECT 1 FROM manufacturers m WHERE m.id = ? AND NOT EXISTS (
                   SELECT 1 FROM removed_records r WHERE r.entity = 'manufacturers' AND r.record_id = m.id)""",
                (product["manufacturer_id"],),
            ).fetchone():
                raise ValueError("Selecione um fabricante ativo.")
            if not details["registration_number"]:
                active_names = con.execute(
                    """SELECT p.name FROM products p WHERE p.manufacturer_id = ? AND NOT EXISTS (
                       SELECT 1 FROM removed_records r WHERE r.entity = 'products' AND r.record_id = p.id)""",
                    (product["manufacturer_id"],),
                )
                if any(normalized(row["name"]) == normalized(product["name"]) for row in active_names):
                    raise ValueError("Já existe um produto com este nome e fabricante. Abra o cadastro existente para incluir a ficha.")
            product_id = db.save_into(con, "products", product)
        else:
            if scope is not None and product_id not in scope:
                raise ValueError("Você não possui acesso a este produto.")
            if isinstance(con, db.PostgresConnection):
                db.lock_write(con, f"remove:products:{product_id}")
            if not con.execute(
                """SELECT 1 FROM products p WHERE p.id = ? AND NOT EXISTS (
                   SELECT 1 FROM removed_records r WHERE r.entity = 'products' AND r.record_id = p.id)""", (product_id,)
            ).fetchone():
                raise ValueError("O produto não está mais disponível.")
            if product:
                current = con.execute("SELECT manufacturer_id FROM products WHERE id = ?", (product_id,)).fetchone()
                if scope is not None and product["manufacturer_id"] != current["manufacturer_id"]:
                    raise ValueError("A troca de fabricante requer acesso administrativo.")
                if product_expected and product != product_expected:
                    db.save_into(con, "products", product, product_id, expected=product_expected)
        before = con.execute("SELECT * FROM anvisa_registrations WHERE product_id = ?", (product_id,)).fetchone()
        if (before["revision"] if before else 0) != revision:
            raise ValueError("Outra pessoa alterou a ficha. Reabra o registro e revise os valores atuais.")
        changes = {key: {"anterior": before[key] if before else None, "novo": value}
                   for key, value in details.items() if before is None or before[key] != value}
        if changes:
            placeholders = ", ".join("?" for _ in range(len(DETAIL_FIELDS) + 2))
            update = ", ".join(f"{key} = excluded.{key}" for key in (*DETAIL_FIELDS, "revision"))
            con.execute(
                f"""INSERT INTO anvisa_registrations (product_id, {', '.join(DETAIL_FIELDS)}, revision)
                    VALUES ({placeholders}) ON CONFLICT(product_id) DO UPDATE SET {update}""",
                (product_id, *details.values(), revision + 1),
            )
            audit_changes = changes.copy()
            for field, table, label in (("holder_id", "anvisa_holders", "name"),
                                        ("technical_name_id", "anvisa_options", "label"),
                                        ("registration_status_id", "anvisa_options", "label")):
                if field in audit_changes:
                    audit_changes[field.removesuffix("_id")] = {
                        key: con.execute(f"SELECT {label} FROM {table} WHERE id = ?", (value,)).fetchone()[0] if value else None
                        for key, value in audit_changes.pop(field).items()
                    }
            con.execute(
                "INSERT INTO anvisa_registration_events (product_id, actor, recorded_at, source, changes) VALUES (?, ?, ?, ?, ?)",
                (product_id, actor, db.timestamp(), source, json.dumps(audit_changes, ensure_ascii=False)),
            )
            con.execute("DELETE FROM demo_records WHERE entity = 'products' AND record_id = ?", (product_id,))
            con.execute("""DELETE FROM demo_records WHERE entity = 'manufacturers'
                           AND record_id = (SELECT manufacturer_id FROM products WHERE id = ?)""", (product_id,))
        if custom is not None:
            from regulatory import form_config
            form_config.save_values(con, "products", product_id, custom)
        return product_id


REGISTRATIONS = """
SELECT r.*, p.code, p.name, p.risk_class, m.name AS manufacturer, h.name AS holder, h.cnpj, h.afe,
       t.label AS technical_name, s.label AS registration_status,
       (SELECT MAX(e.recorded_at) FROM anvisa_registration_events e WHERE e.product_id = p.id) AS updated_at
FROM anvisa_registrations r JOIN products p ON p.id = r.product_id
JOIN manufacturers m ON m.id = p.manufacturer_id
LEFT JOIN anvisa_holders h ON h.id = r.holder_id
LEFT JOIN anvisa_options t ON t.id = r.technical_name_id
LEFT JOIN anvisa_options s ON s.id = r.registration_status_id
"""
