"""Dados de demonstração e referências legislativas iniciais."""

import json
from datetime import timedelta
from io import BytesIO

from docx import Document
from openpyxl import Workbook
from reportlab.pdfgen import canvas

from regulatory import db
from regulatory.comparison import LocalComparison, Source
from regulatory.documents import extract
from regulatory.templates import ANVISA_LEGIS, add_default_chapters


def make_pdf(title, lines):
    out = BytesIO()
    pdf = canvas.Canvas(out)
    pdf.setTitle(title)
    text = pdf.beginText(50, 785)
    text.setFont("Helvetica-Bold", 15)
    text.textLine(title)
    text.setFont("Helvetica", 11)
    text.textLine("SIMULAÇÃO PARA TREINAMENTO")
    text.textLine("")
    for line in lines:
        text.textLine(line)
    pdf.drawText(text)
    pdf.save()
    return out.getvalue()


def example_content(title, entries, extension):
    if extension == "pdf":
        return make_pdf(title, [f"{key}: {value}" for key, value in entries])
    if extension == "docx":
        document = Document()
        document.add_heading("Informações do dispositivo", level=1)
        for key, value in entries:
            document.add_paragraph(f"{key}: {value}")
    else:
        document = Workbook()
        sheet = document.active
        sheet.title = "Especificações"
        sheet.append(["Campo", "Descrição"])
        for key, value in entries:
            sheet.append([key, value])
    out = BytesIO()
    document.save(out)
    return out.getvalue()


def add_documents(con):
    entries = {
        "Composição": "Polímero de referência A",
        "Indicação": "Preenchimento temporário em simulador",
        "População-alvo": "Adultos",
        "Contraindicações": "Hipersensibilidade ao polímero de referência",
        "Armazenamento": "15 °C a 25 °C",
        "Esterilização": "Radiação gama",
        "Validade": "24 meses",
        "Apresentação comercial": "1 unidade por caixa",
        "Viscosidade": "120 Pa·s",
    }
    versions = (
        (1, "CER", "Relatório de avaliação clínica", "1.0", "pdf", {}),
        (1, "IFU", "Instruções de uso", "1.0", "docx", {"Validade": "18 meses"}),
        (1, "IFU", "Instruções de uso", "2.0", "docx", {"Armazenamento": "2 °C a 8 °C"}),
        (1, "RMR", "Relatório de gerenciamento de riscos", "1.0", "pdf", {}),
        (1, "Especificação técnica", "Especificações do modelo", "1.0", "xlsx", {"Viscosidade": "150 Pa·s"}),
        (1, "Dossiê técnico", "Resumo do dossiê demonstrativo", "1.0", "docx", {}),
        (1, "Rotulagem", "Arte da embalagem", "1.0", "pdf", {"Validade": "18 meses"}),
        (2, "IFU", "Instruções de uso", "1.0", "docx", {"Indicação": "Demonstração de acesso em simulador"}),
        (4, "Dossiê técnico", "Índice preliminar do dossiê", "1.0", "pdf", {}),
    )
    saved = {}
    for product, kind, title, version, ext, overrides in versions:
        key = (product, kind, title)
        filename = f"{title.lower().replace(' ', '-')}-v{version}.{ext}"
        content = example_content(title, (entries | overrides).items(), ext)
        version_id = db.store_version(con, product, kind, title, version, filename,
                                      content, extract(filename, content), saved.get(key), synthetic=True)
        saved[key] = con.execute("SELECT document_id FROM versions WHERE id = ?", (version_id,)).fetchone()[0]
    sources = [
        Source(row["id"], tuple(json.loads(row["locations"])))
        for row in con.execute("SELECT id, locations FROM versions WHERE id IN (1, 3, 5)")
    ]
    db.insert_findings(con, 1, LocalComparison().compare(sources).findings)
    for position, version_id in ((3, 4), (4, 1), (5, 3), (5, 7)):
        con.execute(
            """INSERT INTO annexes(chapter_id, version_id)
               SELECT id, ? FROM chapters WHERE product_id = 1 AND position = ?""", (version_id, position)
        )


def add_laws(con):
    references = (
        (751, 2022, "Classificação de risco, regularização, rotulagem e instruções de uso",
         "2022-09-21", "2023-03-01", "Vigente com alterações",
         "O Anexo II traz a estrutura do dossiê técnico. Confira o texto consolidado e as alterações aplicáveis."),
        (777, 2023, "Alterações na RDC 751/2022",
         "2023-03-01", "2023-03-01", "Alterador", "Altera o Anexo II quanto à evidência clínica."),
        (665, 2022, "Boas práticas de fabricação de produtos médicos e produtos para diagnóstico de uso in vitro",
         "2022-03-31", "2022-05-02", "Vigente", "Consulte o texto oficial para o enquadramento."),
        (687, 2022, "Critérios para concessão ou renovação de CBPF de dispositivos médicos",
         "2022-05-18", "2022-06-01", "Vigente", "Acompanhe a validade do certificado por estabelecimento e escopo."),
        (591, 2021, "Identificação única de dispositivos médicos (UDI)",
         "2021-12-29", "2022-01-10", "Vigente com alterações", "Confira os prazos por classe e obrigação no portal UDI da Anvisa."),
        (848, 2024, "Requisitos essenciais de segurança e desempenho aplicáveis aos dispositivos médicos",
         "2024-03-08", "", "Vigente", "O artigo 88 prevê entrada em vigor 180 dias após a publicação. Confira o texto oficial."),
    )
    for number, year, title, published, effective, status, notes in references:
        db.save_into(con, "laws", dict(
            identifier=f"RDC {number}/{year}", title=title, source="AnvisaLegis",
            url=ANVISA_LEGIS.format(number=number, year=year), published=published, effective=effective,
            ended="", verified="2026-12-09", status=status, notes=notes,
        ))


def populate(con, demo):
    add_laws(con)
    if not demo:
        return

    def relative(days):
        return (db.today() + timedelta(days=days)).isoformat()

    con.executemany(
        "INSERT INTO manufacturers(name, country, identifier, site, contact) VALUES (?, ?, ?, ?, ?)",
        (
            ("Atlas Biomateriais", "Brasil", "SIM-FAB-001", "São Paulo, SP", "atlas@example.com"),
            ("Northlake Medical", "Alemanha", "SIM-FAB-002", "Munique", "northlake@example.com"),
            ("Orbe Tecnologia Médica", "Brasil", "SIM-FAB-003", "Curitiba, PR", "orbe@example.com"),
        ),
    )
    con.executemany(
        """INSERT INTO products(code, name, risk_class, category, manufacturer_id, status, owner)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            ("RAM-001", "DermaGel Plus", "III", "Implantável", 1, "Em regularização", "Marina Silva"),
            ("RAM-002", "VascuFlex Pro", "IV", "Cateter", 2, "Em regularização", "Rafael Costa"),
            ("RAM-003", "OrthoFix Titanium", "III", "Implante ortopédico", 1, "Registrado", "Marina Silva"),
            ("RAM-004", "CardioValve Neo", "IV", "Válvula cardíaca", 2, "Em desenvolvimento", "Lívia Santos"),
            ("RAM-005", "NeuroGuide S", "III", "Dispositivo de suporte", 3, "Registrado", "Rafael Costa"),
            ("RAM-006", "OsteoMatrix", "III", "Implantável", 3, "Em desenvolvimento", "Lívia Santos"),
        ),
    )
    for product in range(1, 7):
        add_default_chapters(con, product)
    con.execute(
        """UPDATE checklist SET status = 'Revisado', reviewer = 'Marina Silva', reviewed_at = ?, notes = 'Revisão simulada.'
           WHERE id IN (1, 2, 3, 4, 5, 6, 9, 10, 24, 25, 27, 28)""",
        (db.timestamp(),),
    )
    con.executemany(
        """INSERT INTO processes(product_id, subject, process_number, registration, expediente, protocol_date,
                                 registration_expiry, status, owner) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            (1, "Registro inicial", "SIM-PROC-001", "", "SIM-EXP-001", relative(-46), "", "Em exigência", "Marina Silva"),
            (2, "Registro inicial", "SIM-PROC-002", "", "SIM-EXP-002", relative(-25), "", "Em análise", "Rafael Costa"),
            (3, "Registro inicial", "SIM-PROC-003", "SIM-REG-003", "SIM-EXP-003", relative(-140), relative(3150), "Deferido", "Marina Silva"),
            (4, "Registro inicial", "", "", "", "", "", "Em preparação", "Lívia Santos"),
            (5, "Registro inicial", "SIM-PROC-005", "SIM-REG-005", "SIM-EXP-005", relative(-190), relative(3270), "Deferido", "Rafael Costa"),
            (5, "Alteração de rotulagem", "SIM-PROC-006", "SIM-REG-005", "SIM-EXP-006", relative(-5), "", "Protocolado", "Rafael Costa"),
            (6, "Registro inicial", "", "", "", "", "", "Em preparação", "Lívia Santos"),
            (2, "Aditamento de documentação", "SIM-PROC-008", "", "SIM-EXP-008", relative(-12), "", "Em análise", "Rafael Costa"),
        ),
    )
    con.executemany(
        "INSERT INTO requirements(process_id, title, received, due, status, owner) VALUES (?, ?, ?, ?, ?, ?)",
        (
            (1, "Complementar avaliação clínica", relative(-25), relative(5), "Em elaboração", "Marina Silva"),
            (2, "Enviar comprovação de esterilização", relative(-15), relative(12), "Aberta", "Rafael Costa"),
            (1, "Revisar versões de rotulagem", relative(-9), relative(22), "Aberta", "Marina Silva"),
            (3, "Confirmar apresentação comercial", relative(-68), relative(-32), "Respondida", "Marina Silva"),
        ),
    )
    con.executemany(
        "INSERT INTO certificates(manufacturer_id, identifier, scope, issued, expiry, status) VALUES (?, ?, ?, ?, ?, ?)",
        (
            (1, "SIM-CBPF-001", "Unidade de São Paulo · dispositivos implantáveis", relative(-640), relative(18), "Emitido"),
            (2, "SIM-CBPF-002", "Unidade de Munique · dispositivos estéreis", relative(-410), relative(305), "Emitido"),
            (3, "SIM-CBPF-003", "Unidade de Curitiba · dispositivos médicos", "", "", "Protocolado"),
        ),
    )
    add_documents(con)
    con.execute(
        """INSERT INTO projects(product_id, name, objective, status, owner, started, deadline)
           VALUES (1, 'Registro inicial · demonstração', 'Organizar os documentos para a petição simulada.',
                   'Em andamento', 'Marina Silva', ?, ?) RETURNING id""", (relative(-20), relative(60)),
    )
    con.execute(
        """INSERT INTO activities(project_id, process_id, title, status, owner, due)
           VALUES (1, 1, 'Conferir anexos do dossiê', 'Pendente', 'Marina Silva', ?)""", (relative(9),),
    )
    con.execute(
        """INSERT INTO labels(product_id, presentation, issuer, udi_di, udi_pi, version_id, status)
           VALUES (1, 'Caixa com uma unidade', 'Emissor fictício', 'SIM-UDI-001', 'Lote e validade', 7, 'Em revisão')"""
    )
    for entity in ("manufacturers", "products", "processes", "requirements", "certificates", "chapters",
                   "checklist", "documents", "versions", "findings", "labels", "projects", "activities"):
        con.execute(f"INSERT INTO demo_records(entity, record_id) SELECT ?, id FROM {entity}", (entity,))
