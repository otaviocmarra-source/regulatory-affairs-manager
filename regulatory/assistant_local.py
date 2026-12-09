"""Interpret local commands and validate additional regulatory registrations."""
import re
from urllib.parse import urlsplit

from regulatory import anvisa, ui
from regulatory.templates import CERT_STATUS, LAW_STATUS, PROCESS_STATUS, REQUIREMENT_STATUS


EXTRA = {
    "criar_processo": ("Cadastrar processo", "processes", {
        "product": "Código interno do produto", "subject": "Assunto", "process": "Número do processo",
        "registration": "Número do registro", "expediente": "Expediente", "protocol": "Data de protocolo",
        "due": "Vencimento do registro", "status": "Status", "notes": "Observações",
    }),
    "criar_exigencia": ("Cadastrar exigência", "requirements", {
        "process": "Número do processo", "title": "Título", "received": "Recebida em", "due": "Prazo",
        "status": "Status", "owner": "Responsável", "notes": "Observações",
    }),
    "criar_certificado": ("Cadastrar certificação CBPF", "certificates", {
        "manufacturer": "Fabricante", "identifier": "Número ou referência", "scope": "Escopo",
        "issued": "Emissão", "due": "Vencimento", "status": "Status", "url": "Link oficial", "notes": "Observações",
    }),
    "criar_atividade": ("Cadastrar atividade ou pendência", "activities", {
        "product": "Código interno do produto", "project": "Projeto", "title": "Título",
        "process": "Número do processo", "due": "Prazo", "status": "Status", "owner": "Responsável", "notes": "Observações",
    }),
    "criar_norma": ("Cadastrar referência legal", "laws", {
        "identifier": "Número e ano", "title": "Assunto", "source": "Fonte oficial", "url": "Link oficial HTTPS",
        "published": "Publicação", "effective": "Início da vigência", "ended": "Fim da vigência",
        "status": "Vigência", "notes": "Observações",
    }),
}
ACTIVITY_STATUS = ["Pendente", "Em andamento", "Aguardando terceiros", "Concluída", "Cancelada"]
PROJECT_STATUS = ["Em planejamento", "Em andamento", "Suspenso", "Concluído", "Arquivado"]


def registration(command, title):
    target = re.match(r"^(?:cadastre|crie|adicione|registre) (?:uma? |o |a )?([a-z]+)", anvisa.normalized(command))
    if not target:
        return None
    operation = {
        "processo": "criar_processo", "exigencia": "criar_exigencia", "certificacao": "criar_certificado",
        "certificado": "criar_certificado", "cbpf": "criar_certificado", "atividade": "criar_atividade",
        "pendencia": "criar_atividade", "norma": "criar_norma", "referencia": "criar_norma",
    }.get(target[1])
    if not operation:
        return None
    fields = {}
    if title:
        key = {"criar_processo": "subject", "criar_certificado": "identifier"}.get(operation, "title")
        fields[key] = title
    if operation in {"criar_exigencia", "criar_atividade"}:
        process = re.search(r"\b\d{5}\.\d{6}/\d{4}-\d{2}\b", command)
        fields["process"] = process[0] if process else ""
    if operation in {"criar_exigencia", "criar_atividade", "criar_certificado"}:
        deadline = re.search(r"(?:at[eé]|vence em|vencimento em|prazo em) (\d{2}/\d{2}/\d{4})", command, re.I)
        fields["due"] = deadline[1] if deadline else ""
    return {"operation": operation, "data": fields}


def labeled(text, labels):
    aliases = {anvisa.normalized(label): key for key, label in labels.items()}
    aliases.update({anvisa.normalized(key): key for key in labels})
    result = {}
    for line in text.splitlines():
        key, separator, value = line.partition(":")
        if separator and (field := aliases.get(anvisa.normalized(key.strip()))):
            result[field] = value.strip()[:1000]
    return result


def checked_date(value, label):
    try:
        return anvisa.date_format(value)
    except ValueError as error:
        raise ValueError(f"Informe uma data válida para {label} no formato DD/MM/AAAA.") from error


def checked_status(value, choices):
    if not value:
        return choices[0]
    normalized = anvisa.normalized(value)
    match = next((item for item in choices if anvisa.normalized(item) == normalized), None)
    if match is None:
        raise ValueError("Selecione uma situação válida: " + ", ".join(choices) + ".")
    return match


def manufacturer(con, value):
    matches = con.execute("""SELECT m.* FROM manufacturers m WHERE (lower(m.name) = lower(?) OR lower(m.identifier) = lower(?))
                            AND NOT EXISTS (SELECT 1 FROM removed_records r WHERE r.entity='manufacturers' AND r.record_id=m.id)""",
                          (value, value)).fetchall() if value else []
    if len(matches) != 1:
        raise ValueError("Informe o nome ou a identificação de um fabricante ativo e inequívoco.")
    return matches[0]["id"]


def build(con, actor, operation, data, scoped_product, scoped_process):
    def field(key):
        return data.get(key, "")

    owner = field("owner") or actor.name
    notes = field("notes")
    due = checked_date(field("due"), "prazo ou vencimento")
    if operation == "criar_processo":
        record = dict(product_id=scoped_product(field("product")), subject=field("subject"), process_number=field("process"),
                      registration=field("registration"), expediente=field("expediente"),
                      protocol_date=checked_date(field("protocol"), "protocolo"), registration_expiry=due,
                      status=checked_status(field("status"), PROCESS_STATUS), owner=owner, notes=notes)
        ui.required(record, ("subject",))
        ui.ordered_dates(record, "protocol_date", "registration_expiry", "O vencimento precisa ser posterior ou igual ao protocolo.")
        if field("process") and con.execute("SELECT 1 FROM processes WHERE process_number = ?", (field("process"),)).fetchone():
            raise ValueError("Já existe um processo com esse número.")
        return record, {"pagina": "processos", "produto": record["product_id"]}
    if operation == "criar_exigencia":
        process = scoped_process(field("process"))
        record = dict(process_id=process["id"], title=field("title"), received=checked_date(field("received"), "recebimento"),
                      due=due, status=checked_status(field("status"), REQUIREMENT_STATUS), owner=owner, notes=notes)
        ui.required(record, ("title", "due"))
        ui.ordered_dates(record, "received", "due", "O prazo precisa ser posterior ou igual ao recebimento.")
        return record, {"pagina": "prazos", "deadline_tabs": "Exigências"}
    if operation == "criar_certificado":
        ui.valid_url(field("url"))
        record = dict(manufacturer_id=manufacturer(con, field("manufacturer")), identifier=field("identifier"), scope=field("scope"),
                      issued=checked_date(field("issued"), "emissão"), expiry=due, status=checked_status(field("status"), CERT_STATUS),
                      url=field("url"), notes=notes)
        ui.required(record, ("identifier", "scope", "expiry") if record["status"] == "Emitido" else ("identifier", "scope"))
        ui.ordered_dates(record, "issued", "expiry", "O vencimento precisa ser posterior ou igual à emissão.")
        return record, {"pagina": "cbpf"}
    if operation == "criar_atividade":
        product = scoped_product(field("product"))
        projects = con.execute("""SELECT id FROM projects p WHERE product_id=? AND lower(name)=lower(?) AND NOT EXISTS (
                                  SELECT 1 FROM removed_records r WHERE r.entity='projects' AND r.record_id=p.id)""",
                               (product, field("project"))).fetchall()
        if len(projects) != 1:
            raise ValueError("Informe o nome de um projeto ativo e inequívoco desse produto.")
        process = scoped_process(field("process")) if field("process") else None
        if process and process["product_id"] != product:
            raise ValueError("O processo vinculado precisa pertencer ao mesmo produto.")
        record = dict(project_id=projects[0]["id"], process_id=process["id"] if process else None, title=field("title"),
                      status=checked_status(field("status"), ACTIVITY_STATUS), owner=owner, due=due, notes=notes)
        ui.required(record, ("title",))
        return record, {"pagina": "projetos", "produto": product, "project_tabs": "Atividades e pendências"}
    record = dict(identifier=field("identifier"), title=field("title"), source=field("source"), url=field("url"),
                  published=checked_date(field("published"), "publicação"), effective=checked_date(field("effective"), "início da vigência"),
                  ended=checked_date(field("ended"), "fim da vigência"), verified="",
                  status=checked_status(field("status"), LAW_STATUS), notes=notes)
    ui.required(record, ("identifier", "title", "source", "url"))
    ui.valid_url(record["url"])
    link = urlsplit(record["url"])
    if link.scheme != "https" or not (link.hostname in {"gov.br", "anvisalegis.datalegis.net"} or (link.hostname or "").endswith(".gov.br")):
        raise ValueError("Informe um endereço HTTPS oficial do governo brasileiro ou do AnvisaLegis.")
    ui.ordered_dates(record, "effective", "ended", "O fim da vigência precisa ocorrer após seu início.")
    return record, {"pagina": "legislacao"}
