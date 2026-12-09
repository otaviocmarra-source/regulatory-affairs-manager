"""Revisões versionadas com referências conferidas e decisão do analista."""

import itertools
import json
import re
from dataclasses import asdict, dataclass, field

from regulatory import ai, db, ocr
from regulatory.comparison import FIELDS, LABELED, normalized_label, normalized_value
from regulatory.templates import CHAPTERS, RDC_751

MODES = (
    "Revisão completa de dossiê técnico", "Comparação entre documentos", "Comparação entre versões",
    "Revisão de documento individual", "Avaliação de cumprimento de exigência", "Revisão de evidências clínicas",
    "Revisão de rotulagem e IFU", "Verificação de especificações técnicas", "Pesquisa de informações nos documentos",
)
CATEGORIES = ("Crítico", "Moderado", "Leve", "Informação pendente", "Consistente", "Não avaliado")
NATURES = ("Inconsistência comprovada", "Suspeita de inconsistência", "Ausência de evidência",
           "Necessidade de esclarecimento", "Observação verificável", "Recomendação técnica", "Obrigação normativa")
STATES = ("A revisar", "Aceito", "Rejeitado", "Aguardando fabricante", "Em tratamento", "Resolvido")
EXTRA = {
    "Nome comercial": "nome comercial|trade name|brand name|제품명",
    "Modelo": "modelos|modelo|model|models|모델",
    "Concentração": "concentração|concentration|농도",
    "Finalidade pretendida": "finalidade pretendida|intended purpose",
    "Usuário pretendido": "usuário pretendido|intended user|사용자",
    "Advertências e precauções": "advertências|precauções|warnings|precautions|주의사항",
    "Eventos adversos": "eventos adversos|adverse events|이상사례",
    "Via ou técnica de aplicação": "via de aplicação|técnica de aplicação|route of administration|application technique",
    "Posologia e limites de uso": "posologia|limites de utilização|dosage|dose limits",
    "Duração do efeito clínico": "duração do efeito|duração do efeito clínico|duration of effect",
    "Especificações físico-químicas": "especificações físico-químicas|physicochemical specifications",
    "Módulo elástico G′": "módulo elástico|storage modulus|g′|g’|g prime",
    "Módulo viscoso G″": "módulo viscoso|loss modulus|g″|g’’|g double prime",
    "Tan δ": "tan δ|tan delta|loss tangent",
    "Viscosidade": "viscosidade|viscosity|점도",
    "Peso molecular": "peso molecular|molecular weight",
    "Fabricação": "processo de fabricação|manufacturing process",
    "Parâmetros de esterilização": "parâmetros de esterilização|sterilization parameters",
    "Acessórios e agulhas": "acessórios|agulhas|accessories|needles",
    "Embalagem": "embalagem|packaging",
    "Gerenciamento de riscos": "gerenciamento de riscos|risk management",
    "Evidência clínica": "evidência clínica|evidências clínicas|clinical evidence",
    "Referências bibliográficas": "referências bibliográficas|references|bibliographic references",
    "Data": "data|date|문서일자",
    "Código do documento": "código do documento|document code|문서 번호",
    "Revisão documental": "revisão|revisão documental|document revision|revision|개정",
    "Resultado de estudo": "resultado|resultados|result|results",
    "Metodologia": "metodologia|methodology",
    "Conclusão de estudo": "conclusão|conclusion|결론",
}
ALIASES = {normalized_label(alias): field.name for field in FIELDS for alias in field.aliases}
ALIASES.update({normalized_label(alias): label for label, names in EXTRA.items() for alias in names.split("|")})
ALIASES.update({"성분": "Composição", "사용 목적": "Indicação", "금기 사항": "Contraindicações",
                "보관 조건": "Armazenamento", "유효기간": "Validade", "멸균": "Esterilização",
                "대상 환자": "População-alvo"})
CRITICAL = {"Composição", "Concentração", "Indicação", "Finalidade pretendida", "População-alvo",
            "Contraindicações", "Esterilização", "Parâmetros de esterilização", "Validade"}

POINT_COLUMNS = {
    "id": "Apontamento", "classification": "Criticidade", "nature": "Natureza", "product": "Produto",
    "manufacturer": "Fabricante", "mode": "Modo", "summary": "Descrição", "documents": "Documentos, revisão e localização",
    "originals": "Trechos originais", "translations": "Traduções em português", "justification": "Justificativa técnica",
    "norm": "Fundamento normativo", "impact": "Possível impacto", "correction": "Sugestão de correção",
    "question": "Questionamento ao fabricante", "status": "Status", "reviewer": "Revisor",
    "justification_review": "Parecer de resolução", "created_at": "Data da análise",
}

SCHEMA = {
    "type": "object",
    "properties": {
        "limitations": {"type": "array", "items": {"type": "string"}},
        "points": {"type": "array", "items": {
            "type": "object",
            "properties": {
                **{key: {"type": "string"} for key in (
                    "classification", "nature", "summary", "justification", "impact", "correction", "question", "norm")},
                "evidence": {"type": "array", "items": {
                    "type": "object",
                    "properties": {
                        "version_id": {"type": "integer"}, "location": {"type": "string"},
                        "excerpt": {"type": "string"}, "translation": {"type": "string"},
                    },
                    "required": ["version_id", "location", "excerpt", "translation"],
                }},
            },
            "required": ["classification", "nature", "summary", "justification", "impact", "correction",
                         "question", "norm", "evidence"],
        }},
    },
    "required": ["limitations", "points"],
}


@dataclass
class Point:
    classification: str
    nature: str
    summary: str
    justification: str
    impact: str
    correction: str
    question: str
    norm: str = ""
    evidence: list = field(default_factory=list)


def load_sources(product_id, version_ids, include_raw=False):
    selectable = {row["id"]: row for row in db.versions(product_id)}
    if not version_ids or len(version_ids) > 12 or not set(version_ids) <= selectable.keys():
        raise ValueError("Selecione de 1 a 12 versões do mesmo produto.")
    real = {row["version_id"] for row in db.rows("SELECT version_id FROM synthetic_versions")}
    sources = []
    if include_raw:
        if not set(version_ids).issubset(real):
            raise ai.AIError("Selecione somente versões cadastradas como arquivos fictícios.")
        placeholders = ", ".join("?" for _ in version_ids)
        total = db.rows(f"SELECT SUM(length(content)) AS total FROM versions WHERE id IN ({placeholders})", version_ids)[0]["total"]
        if total > ai.config().media_mb * 1024 * 1024:
            raise ai.AIError("A seleção ultrapassa o limite de arquivos do provedor. Reduza o recorte.")
    for ident in dict.fromkeys(version_ids):
        version = (db.version_detail(ident) if include_raw else
                   db.rows("SELECT locations FROM versions WHERE id = ?", (ident,))[0])
        locations = json.loads(version["locations"])
        sample = " ".join(row["text"][:500] for row in locations[:30])
        sources.append(selectable[ident] | {
            "locations": locations, "language": ocr.language(sample), "raw": bytes(version["content"]) if include_raw else b"",
            "synthetic": ident in real,
        })
    return sources


def evidence(source, location, excerpt):
    return {"version_id": source["id"], "location": location, "excerpt": excerpt,
            "translation": excerpt if source["language"] == "Português" else "",
            "language": source["language"]}


def fields_in(source):
    rows = {}
    for location in source["locations"]:
        for line in location["text"].splitlines():
            match = LABELED.match(line)
            if not match or not match["value"].strip():
                continue
            name = ALIASES.get(normalized_label(match["label"]))
            if name:
                value = normalized_value(match["value"])
                rows.setdefault(name, {}).setdefault(value, evidence(source, location["label"], line.strip()))
    return rows


def issue(name, evidences, internal=False):
    criticality = "Crítico" if name in CRITICAL else "Moderado"
    scope = "na mesma versão" if internal else "entre as versões selecionadas"
    return Point(criticality, "Suspeita de inconsistência", f"{name} apresenta valores textuais diferentes {scope}.",
                 "A leitura encontrou valores distintos sob o mesmo rótulo. Contexto, tradução, unidades e modelo precisam de conferência.",
                 "Pode exigir esclarecimento antes de consolidar a informação regulatória." if name in CRITICAL else
                 "Pode comprometer a rastreabilidade da informação se a diferença for aplicável.",
                 "Conferir os originais e ajustar a documentação após definir a informação aplicável.",
                 f"Qual informação de {name.lower()} se aplica ao modelo em análise? Envie a referência técnica de suporte.",
                 evidence=evidences)


def focus(mode):
    if mode == MODES[5]:
        return {"Evidência clínica", "Indicação", "População-alvo", "Resultado de estudo", "Metodologia",
                "Conclusão de estudo", "Referências bibliográficas", "Duração do efeito clínico", "Eventos adversos"}
    if mode == MODES[6]:
        return {"Nome comercial", "Modelo", "Indicação", "Finalidade pretendida", "Usuário pretendido",
                "Contraindicações", "Advertências e precauções", "Armazenamento", "Validade", "Apresentação comercial", "Embalagem"}
    if mode == MODES[7]:
        return {"Composição", "Concentração", "Especificações físico-químicas", "Viscosidade", "Módulo elástico G′",
                "Módulo viscoso G″", "Tan δ", "Peso molecular", "Esterilização", "Parâmetros de esterilização"}
    return None


def local_review(mode, instruction, sources, requirements_context=""):
    limitations = ["Revisão local por texto extraído. Tabelas sem rótulos, gráficos e relações semânticas exigem conferência humana."]
    if any(source["language"] != "Português" for source in sources):
        limitations.append("A tradução de fontes em outros idiomas exige revisão humana ou um provedor autorizado.")
    limitations.extend(f'{source["filename"]}: {source["notice"]}' for source in sources if source["notice"])
    points = []
    if mode == MODES[8]:
        needle = instruction.strip().casefold()
        if not needle:
            raise ValueError("Informe o termo a pesquisar nas instruções.")
        for source in sources:
            for loc in source["locations"]:
                for line in loc["text"].splitlines():
                    if needle in line.casefold():
                        points.append(Point("Consistente", "Observação verificável", "Termo localizado no texto extraído.",
                                            "O trecho contém literalmente o termo consultado.", "", "", "",
                                            evidence=[evidence(source, loc["label"], line)]))
        if not points:
            points.append(Point("Não avaliado", "Ausência de evidência", "O termo não foi localizado.",
                                "A pesquisa abrangeu o texto extraído das versões selecionadas.", "", "", ""))
        return points[:120], limitations

    data = [fields_in(source) for source in sources]
    focused = focus(mode)
    names = set().union(*(entry.keys() for entry in data))
    if focused is not None:
        names = focused
    for name in sorted(names):
        per_source = [entry.get(name, {}) for entry in data]
        for values in per_source:
            if len(values) > 1:
                points.append(issue(name, list(values.values())[:6], internal=True))
        single = [entry for entry in per_source if len(entry) == 1]
        for left, right in itertools.combinations(single, 2):
            citations = [next(iter(left.values())), next(iter(right.values()))]
            if left.keys() != right.keys():
                points.append(issue(name, citations))
            elif name not in ("Revisão documental", "Data", "Código do documento"):
                points.append(Point(
                    "Consistente", "Observação verificável", f"{name} coincide nas duas fontes citadas.",
                    "Os valores textuais são iguais, após normalizar espaços. A verificação se limita ao campo e às fontes citadas.",
                    "", "", "", evidence=citations,
                ))
        if not any(per_source):
            points.append(Point("Não avaliado", "Ausência de evidência", f"Não foi localizado valor rotulado para {name.lower()}.",
                                "O campo pode estar em formato livre, imagem ou documento fora da seleção.", "",
                                "Conferir o conteúdo na fonte original.", ""))
    if mode == MODES[0]:
        kinds = {source["kind"] for source in sources}
        for expected in ("Dossiê técnico", "CER", "IFU", "RMR"):
            if expected not in kinds:
                points.append(Point(
                    "Informação pendente", "Ausência de evidência", f"Nenhum arquivo do tipo {expected} foi selecionado.",
                    "A seleção não contém esse tipo documental. Confirme a documentação aplicável e o escopo da revisão.",
                    "", "Inclua a versão aplicável ou registre a justificativa.", "",
                ))
    if mode == MODES[4]:
        limitations.append("O atendimento da exigência precisa ser avaliado em relação ao texto oficial e aos anexos aplicáveis.")
        if not requirements_context:
            points.append(Point("Informação pendente", "Ausência de evidência", "Nenhuma exigência de processo foi selecionada.",
                                "A revisão depende da identificação da exigência e dos documentos de resposta.", "",
                                "Selecione o processo e confira o texto da exigência.", ""))
    if instruction:
        limitations.append("As instruções orientam o analista. No modo local, são usadas como termo literal no modo Pesquisa.")
    if not points:
        points.append(Point("Não avaliado", "Ausência de evidência", "Evidência insuficiente no recorte selecionado.",
                            "A extração não identificou campos suficientes para comparar ou localizar conflitos internos.", "", "", ""))
    if len(points) > 160:
        limitations.append("A execução local foi limitada a 160 apontamentos. Divida o recorte para ampliar a revisão.")
        points = points[:160]
    return points, limitations


def ai_review(mode, instruction, sources, requirements_context, consent, actor_id, *, runner=None):
    legal = {f"RDC751-ANEXO2-C{n}": {
        "reference": f"RDC 751/2022 · Anexo II · Capítulo {n}",
        "scope": title, "items": list(items), "url": RDC_751,
    } for n, (title, items) in enumerate(CHAPTERS, 1)}
    payload = [{"id": source["id"], "tipo": source["kind"], "idioma": source["language"],
                "versão": source["version"], "locais": source["locations"]} for source in sources]
    prompt = (
        "Faça a revisão técnico-regulatória objetiva solicitada. Use apenas trechos reais e literais nos campos de evidência, "
        "com o ID inteiro e o local exatamente como fornecidos. Se um elemento visual não tiver trecho verificável por extração, "
        "relate como limitação. Item consistente exige verificação em fontes citadas, sempre restrita ao campo. "
        "Sinalize ausência e ambiguidades. Analise conflitos dentro do mesmo documento, dados não equivalentes, tabelas, "
        "notas e imagens; não confunda modelos ou divergência histórica com erro atual. "
        "Traga no máximo 35 apontamentos priorizados. Use 'norm' vazio ou um ID do contexto oficial, sem referência externa. "
        "Fundamentos oficiais devem aplicar o texto ao caso em caráter de revisão. Traduza cada citação para português. "
        f"Categorias: {', '.join(CATEGORIES)}. Naturezas: {', '.join(NATURES)}. "
        f"{json.dumps({'objetivo': mode, 'orientação': instruction, 'exigências': requirements_context, 'fontes': payload, 'contexto oficial': legal}, ensure_ascii=False)}"
    )
    inline = [
        {"name": f'Arquivo visual da versão {source["id"]}', "mime": source["mime"], "data": source["raw"]}
        for source in sources if runner is None and source["mime"] in ("application/pdf", "image/png", "image/jpeg", "image/webp")
    ]
    synthetic = bool(sources) and all(r["synthetic"] for r in sources)
    if runner is None:
        result, name = ai.run(prompt, inline, consent=consent, synthetic=synthetic,
                              purpose="Revisão documental", actor_id=actor_id, schema=SCHEMA)
    else:
        format_prompt = "Retorne somente um objeto JSON conforme este esquema. " + json.dumps(SCHEMA, ensure_ascii=False)
        result, name = runner(format_prompt + "\n" + prompt, consent=consent, synthetic=synthetic)
    mapping = {source["id"]: source for source in sources}
    points, ignored = [], 0
    raw_limits, raw_points = result.get("limitations", []), result.get("points", [])
    if not isinstance(raw_limits, list) or not isinstance(raw_points, list):
        raise ValueError("O modelo não retornou apontamentos em formato verificável.")
    limitations = [value[:700] for value in raw_limits[:20] if isinstance(value, str)]
    for raw in raw_points[:50]:
        if not isinstance(raw, dict) or raw.get("classification") not in CATEGORIES or raw.get("nature") not in NATURES:
            ignored += 1
            continue
        citations = []
        submitted = raw.get("evidence", [])
        if not isinstance(submitted, list):
            ignored += 1
            continue
        for quoted in submitted:
            if not isinstance(quoted, dict):
                continue
            version_id = quoted.get("version_id")
            source = mapping.get(version_id) if type(version_id) is int else None
            excerpt = quoted.get("excerpt", "")
            if not source or not isinstance(excerpt, str) or not 2 < len(excerpt) <= 2500:
                continue
            if any(row["label"] == quoted.get("location") and excerpt in row["text"] for row in source["locations"]):
                citation = evidence(source, quoted["location"], excerpt)
                translation = quoted.get("translation")
                if isinstance(translation, str) and source["language"] != "Português":
                    citation["translation"] = translation[:3000]
                citations.append(citation)
        if (len(citations) != len(submitted) or
                (not citations and raw["classification"] not in ("Não avaliado", "Informação pendente"))):
            ignored += 1
            continue
        norm_id = raw.get("norm")
        norm = legal.get(norm_id, {}) if isinstance(norm_id, str) else {}
        if raw["nature"] == "Obrigação normativa" and not norm:
            ignored += 1
            continue
        base = f'{norm["reference"]} · {norm["url"]}' if norm else ""
        words = {key: str(raw.get(key, ""))[:3000] for key in
                 ("summary", "justification", "impact", "correction", "question")}
        if not words["summary"].strip() or not words["justification"].strip():
            ignored += 1
            continue
        nature = "Suspeita de inconsistência" if raw["nature"] == "Inconsistência comprovada" else raw["nature"]
        points.append(Point(raw["classification"], nature, **words, norm=base, evidence=citations))
    if ignored:
        limitations.append(f"{ignored} proposta(s) da IA foram descartadas por falta de rastreabilidade suficiente.")
    limitations.append("Traduções, leitura visual e justificativas do modelo são propostas para revisão humana.")
    return points, limitations, name


def save_run(product_id, mode, instruction, sources, limitations, engine, user, analyst, points, prior, process):
    visible_sources = [
        {key: source[key] for key in ("id", "document_id", "version", "filename", "kind", "title", "language", "sha256")}
        for source in sources
    ]
    with db.connect() as con:
        db.lock_write(con, f"analysis:{product_id}")
        if process is not None and not con.execute(
            "SELECT 1 FROM processes WHERE id = ? AND product_id = ?", (process, product_id)
        ).fetchone():
            raise ValueError("Selecione um processo vinculado ao produto da análise.")
        if prior is not None and not con.execute(
            "SELECT 1 FROM analysis_runs WHERE id = ? AND product_id = ?", (prior, product_id)
        ).fetchone():
            raise ValueError("Selecione uma análise anterior do mesmo produto.")
        row = con.execute(
            """INSERT INTO analysis_runs(product_id, mode, instruction, sources, limitations, engine, author_id,
               analyst, prior_id, process_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
            (product_id, mode, instruction, json.dumps(visible_sources, ensure_ascii=False),
             json.dumps(limitations, ensure_ascii=False), engine, user, analyst, prior, process, db.timestamp()),
        ).fetchone()
        run_id = row[0]
        for point in points:
            con.execute(
                """INSERT INTO analysis_points(run_id, classification, nature, summary, justification, impact,
                   correction, question, norm, evidence) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (run_id, point.classification, point.nature, point.summary, point.justification,
                 point.impact, point.correction, point.question, point.norm, json.dumps(point.evidence, ensure_ascii=False)),
            )
    return run_id


POINT_QUERY = """
SELECT po.*, ar.product_id, ar.mode, ar.engine, ar.sources, ar.created_at, p.name AS product, m.name AS manufacturer,
       p.manufacturer_id
FROM analysis_points po JOIN analysis_runs ar ON ar.id = po.run_id
JOIN products p ON p.id = ar.product_id JOIN manufacturers m ON m.id = p.manufacturer_id
"""


def report_row(point):
    sources = {item["id"]: item for item in json.loads(point["sources"])}
    pieces = json.loads(point["evidence"])
    return dict(point) | {
        "documents": "\n".join(
            f'{sources[item["version_id"]]["title"]} · DOC-{sources[item["version_id"]]["document_id"]:04d} · '
            f'v{sources[item["version_id"]]["version"]} · {item["location"]}'
            for item in pieces
        ),
        "originals": "\n".join(item["excerpt"] for item in pieces),
        "translations": "\n".join(item["translation"] or "Tradução pendente" for item in pieces),
    }


def review_point(point_id, status, actor_id, name, notes, *, classification=None, nature=None):
    if status not in STATES or not name.strip() or not notes.strip():
        raise ValueError("Informe a situação, o responsável e a justificativa.")
    if classification is not None and classification not in CATEGORIES:
        raise ValueError("A classificação é inválida.")
    if nature is not None and nature not in NATURES:
        raise ValueError("A natureza da conclusão é inválida.")
    with db.connect() as con:
        db.lock_write(con, f"point:{point_id}")
        current = con.execute("SELECT classification, nature, norm FROM analysis_points WHERE id = ?", (point_id,)).fetchone()
        if not current:
            raise ValueError("Apontamento indisponível.")
        category = classification or current["classification"]
        nature = nature or current["nature"]
        if nature == "Obrigação normativa" and not current["norm"]:
            raise ValueError("Uma obrigação normativa precisa de fundamento oficial vinculado à análise.")
        con.execute(
            """UPDATE analysis_points SET status = ?, reviewer = ?, justification_review = ?,
               reviewed_at = ?, classification = ?, nature = ? WHERE id = ?""",
            (status, name.strip(), notes.strip(), db.timestamp(), category, nature, point_id),
        )
        con.execute(
            "INSERT INTO analysis_events(point_id, action, author_id, author, notes, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (point_id, f"{status} · {category} · {nature}", actor_id, name.strip(), notes.strip(), db.timestamp()),
        )
