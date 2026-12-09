ANVISA_LEGIS = (
    "https://anvisalegis.datalegis.net/action/ActionDatalegis.php?"
    "acao=abrirTextoAto&tipo=RDC&numeroAto={number:08d}&seqAto=000&valorAno={year}"
    "&orgao=RDC/DC/ANVISA/MS&cod_modulo=310&cod_menu=9434"
)
RDC_751 = ANVISA_LEGIS.format(number=751, year=2022)

# RDC 751/2022, Anexo II, colunas de registro para as classes III e IV.
CHAPTERS = (
    ("Informações administrativas e técnicas", (
        "Informações administrativas e técnicas (formulários disponíveis no Portal da Anvisa)",
        "Lista dos dispositivos (modelos, componentes e variantes)",
    )),
    ("Descrição do dispositivo médico", (
        "Descrição detalhada do dispositivo médico e fundamentos de funcionamento e ação",
        "Descrição da embalagem e formas de apresentação do dispositivo",
        "Finalidade, propósito, usuário pretendido e indicação de uso",
        "Ambiente ou contexto de uso pretendido",
        "Contraindicações de uso",
        "Histórico global de comercialização",
    )),
    ("Segurança e desempenho", (
        "Gerenciamento de risco",
        "Lista dos requisitos essenciais de segurança e desempenho",
        "Lista de normas técnicas",
        "Caracterização física e mecânica",
        "Caracterização do material ou química",
        "Sistemas elétricos: segurança, proteção mecânica e ambiental, e compatibilidade eletromagnética",
        "Descrição do software ou firmware",
        "Avaliação de biocompatibilidade",
        "Avaliação de pirogenicidade",
        "Segurança de materiais de origem biológica",
        "Validação da esterilização",
        "Toxicidade residual",
        "Limpeza e desinfecção de produtos reutilizáveis",
        "Usabilidade e fatores humanos",
        "Prazo de validade e validação de embalagem ou estudo de estabilidade",
    )),
    ("Evidência clínica", (
        "Resumo geral da evidência clínica",
        "Literatura clínica relevante",
    )),
    ("Rotulagem e instruções de uso", (
        "Rotulagem do produto e da embalagem",
        "Instruções de uso ou manual do usuário",
    )),
    ("Fabricação e desenvolvimento", (
        "Informações gerais de fabricação (endereços das unidades fabris)",
        "Processo de fabricação (fluxograma)",
        "Informações de projeto e desenvolvimento",
    )),
)

PRODUCT_STATUS = ["Em desenvolvimento", "Em regularização", "Registrado", "Suspenso", "Arquivado"]
PROCESS_STATUS = ["Em preparação", "Protocolado", "Em análise", "Em exigência", "Deferido", "Indeferido", "Arquivado"]
REQUIREMENT_STATUS = ["Aberta", "Em elaboração", "Respondida", "Encerrada"]
CERT_STATUS = ["Em preparação", "Protocolado", "Emitido", "Suspenso", "Cancelado"]
CHECK_STATUS = ["Pendente", "Em revisão", "Revisado", "Não aplicável"]
LABEL_STATUS = ["Em elaboração", "Em revisão", "Revisado", "Obsoleto"]
LAW_STATUS = ["A verificar", "Vigência futura", "Vigente", "Vigente com alterações", "Revogado", "Suspenso", "Alterador"]


def add_default_chapters(con, product_id):
    for index, (name, items) in enumerate(CHAPTERS, 1):
        chapter_id = con.execute(
            "INSERT INTO chapters(product_id, position, name) VALUES (?, ?, ?) RETURNING id", (product_id, index, name)
        ).fetchone()[0]
        reference = f"RDC 751/2022 · Anexo II · Capítulo {index}"
        con.executemany(
            "INSERT INTO checklist(chapter_id, title, reference) VALUES (?, ?, ?)",
            ((chapter_id, item, reference) for item in items),
        )
