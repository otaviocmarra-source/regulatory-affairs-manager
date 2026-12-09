import json

from regulatory import ai, db

LANGUAGES = ("Português", "Inglês", "Coreano")
TONES = ("Formal", "Cordial", "Técnico", "Objetivo", "Urgente", "Diplomático", "Follow-up")
PURPOSES = (
    ("Solicitação de documentos", "Request for documents", "문서 요청"),
    ("Esclarecimentos técnicos", "Request for technical clarification", "기술적 설명 요청"),
    ("Correções documentais", "Request for document corrections", "문서 수정 요청"),
    ("Cumprimento de exigência", "Regulatory information request", "규제 보완자료 요청"),
    ("Acompanhamento de pendências", "Follow-up on open items", "미결 사항 후속 확인"),
    ("Previsão de entrega", "Expected delivery date", "제출 예정일 확인"),
    ("Agendamento de reunião", "Meeting request", "회의 일정 조율"),
    ("Cobrança de retorno", "Response follow-up", "회신 요청"),
    ("Alinhamento regulatório", "Regulatory information alignment", "규제 정보 확인"),
    ("Resposta a questionamento", "Response to manufacturer inquiry", "제조사 문의에 대한 답변"),
    ("Solicitação de declaração técnica", "Request for a technical statement", "기술 확인서 요청"),
)
STATUS = ("Atendida", "Resposta incompleta", "Nova pendência", "Necessita esclarecimento", "Aguardando resposta")
OPENERS = (
    ("Prezada equipe", "Dear team", "담당자님께"),
    ("Olá, equipe", "Hello team", "안녕하세요, 담당자님"),
    ("Prezada equipe técnica", "Dear technical team", "기술 담당자님께"),
)
LANG_CONTENT = (
    ("Solicitamos a gentileza de verificar os itens abaixo referentes ao produto", "Prazo para retorno",
     "Agradecemos o apoio e ficamos à disposição para esclarecimentos.", "Atenciosamente"),
    ("Could you please review the following items for", "Requested response date",
     "Thank you for your assistance. Please let us know if you need any clarification.", "Kind regards"),
    ("다음 제품과 관련하여 아래 사항을 검토해 주시기 바랍니다", "회신 요청일",
     "협조에 감사드리며, 추가 설명이 필요하시면 알려주시기 바랍니다.", "감사합니다"),
)
SHORT = ("Agradecemos o retorno.", "Thank you for your response.", "회신에 감사드립니다.")
SCHEMA = {
    "type": "object", "properties": {
        "subject": {"type": "string"}, "message": {"type": "string"}, "portuguese": {"type": "string"},
    }, "required": ["subject", "message", "portuguese"],
}
RESPONSE_SCHEMA = {
    "type": "object", "properties": {
        "translation": {"type": "string"}, "analysis": {"type": "string"}, "reply": {"type": "string"},
        "followups": {"type": "array", "items": {"type": "object", "properties": {
            "point_id": {"type": "integer"}, "assessment": {"type": "string"},
            "excerpt": {"type": "string"}, "note": {"type": "string"},
        }, "required": ["point_id", "assessment", "excerpt", "note"]}},
    }, "required": ["translation", "analysis", "reply", "followups"],
}


def template(product, purpose, language, tone, content, due, compact=False):
    def localized(index):
        starter = OPENERS[1 if tone == "Cordial" else 2 if tone == "Técnico" else 0][index]
        opening, deadline, closing, signoff = LANG_CONTENT[index]
        if tone == "Diplomático":
            opening = ("Gostaríamos de alinhar os pontos abaixo sobre o produto", "We would appreciate your help reviewing the following points for",
                       "다음 제품의 관련 사항을 함께 확인해 주시면 감사하겠습니다")[index]
        if tone == "Follow-up":
            opening = ("Retomamos os seguintes pontos sobre o produto", "We are following up on the items below for",
                       "다음 제품에 관한 아래 사항을 다시 확인드립니다")[index]
        if tone == "Urgente":
            opening = ("Solicitamos atenção prioritária aos itens do produto", "Please give priority to the following items for",
                       "다음 제품의 아래 사항을 우선적으로 검토 부탁드립니다")[index]
        if tone == "Objetivo":
            opening = ("Pedimos a revisão dos itens do produto", "Please review the items for", "다음 제품 관련 항목을 검토해 주십시오")[index]
        subject = f"{purpose[index]} · {product}"
        chunks = [starter + ",", f"{opening} {product}.", content.strip()]
        if due:
            chunks.append(f"{deadline} — {due}.")
        chunks.extend([SHORT[index] if compact else closing, signoff + ","])
        return subject, "\n\n".join(chunks)

    subject, message = localized(LANGUAGES.index(language))
    _, portuguese = localized(0)
    return {"subject": subject, "message": message, "portuguese": portuguese}


def assist(product, purpose, language, tone, content, due, consent, synthetic, actor, compact=False):
    arguments = dict(produto=product, finalidade=purpose[0], idioma=language, tom=tone, solicitacoes=content,
                     retorno=due, conciso=compact)
    prompt = (
        "Redija um e-mail dirigido ao fabricante com tom corporativo cordial. Entregue o assunto e a mensagem no idioma "
        "selecionado, e a versão integral em português do Brasil no campo portuguese. Preserve os termos, dados e referências "
        "técnicas e as solicitações. Inclua o prazo se informado. Elimine suposições e não diga que a mensagem foi enviada. "
        f"Dados da solicitação: {json.dumps(arguments, ensure_ascii=False)}"
    )
    result, _ = ai.run(prompt, [], consent=consent, synthetic=synthetic, purpose="Rascunho para fabricante", actor_id=actor, schema=SCHEMA)
    fields = {key: result.get(key) for key in SCHEMA["required"]}
    if not all(isinstance(item, str) and item.strip() for item in fields.values()):
        raise ai.AIError("A IA retornou um rascunho incompleto.")
    return {key: value[:24_000] for key, value in fields.items()}


def understand(message, drafts, items, consent, synthetic, actor):
    content = json.dumps(dict(resposta=message, solicitacoes=drafts, apontamentos=items), ensure_ascii=False)
    prompt = (
        "Interprete a resposta do fabricante. Traduza para português e resuma atendidas, incompletas e novas pendências. "
        "Elabore um rascunho de retorno. Para cada proposta, use apenas o ID apresentado e transcreva literalmente um "
        "trecho da resposta. A decisão final é humana. As situações permitidas são "
        f"{', '.join(STATUS)}. Dados: {content}"
    )
    result, _ = ai.run(prompt, [], consent=consent, synthetic=synthetic, purpose="Resposta de fabricante", actor_id=actor,
                       schema=RESPONSE_SCHEMA)
    ids = {item["id"] for item in items}
    result["followups"] = [
        item for item in result.get("followups", []) if isinstance(item, dict) and item.get("point_id") in ids
        and item.get("assessment") in STATUS and isinstance(item.get("excerpt"), str)
        and len(item["excerpt"].strip()) > 2 and item["excerpt"] in message
    ]
    return result


def save(product, process_id, direction, purpose, subject, language, tone, message, portuguese, points, due, occurred, actor):
    if not subject.strip() or not message.strip() or not occurred:
        raise ValueError("Informe o assunto, o conteúdo e a data.")
    with db.connect() as con:
        db.lock_write(con, f'communication:{product["id"]}')
        if process_id and not con.execute(
            "SELECT id FROM processes WHERE id = ? AND product_id = ?", (process_id, product["id"])
        ).fetchone():
            raise ValueError("Selecione um processo desse produto.")
        return con.execute(
            """INSERT INTO communications(manufacturer_id, product_id, process_id, direction, purpose, subject,
               language, tone, message, portuguese, related_points, due, occurred, author_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
            (product["manufacturer_id"], product["id"], process_id, direction, purpose, subject.strip(), language,
             tone, message.strip(), portuguese.strip(), json.dumps(list(points)), due, occurred, actor, db.timestamp()),
        ).fetchone()[0]


def approve_response(comm, point_id, assessment, actor, name, notes):
    if assessment not in STATUS or not name.strip() or not notes.strip():
        raise ValueError("Registre o responsável e a justificativa.")
    with db.connect() as con:
        db.lock_write(con, f"point:{point_id}")
        point = con.execute(
            """SELECT po.status FROM analysis_points po JOIN analysis_runs ar ON ar.id = po.run_id
               WHERE po.id = ? AND ar.product_id = ?""", (point_id, comm["product_id"])
        ).fetchone()
        if not point:
            raise ValueError("Selecione um apontamento relacionado ao produto.")
        current = con.execute("SELECT direction FROM communications WHERE id = ?", (comm["id"],)).fetchone()
        if not current or current["direction"] != "Recebida":
            raise ValueError("Selecione uma resposta recebida.")
        new_status = "Em tratamento" if assessment == "Atendida" else "Aguardando fabricante"
        message = f"Comunicação #{comm['id']} · {assessment} · {notes.strip()}"
        con.execute(
            """INSERT INTO communication_reviews(communication_id, point_id, assessment, notes, author, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""", (comm["id"], point_id, assessment, notes.strip(), name, db.timestamp()),
        )
        con.execute(
            """INSERT INTO analysis_events(point_id, action, author_id, author, notes, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""", (point_id, new_status, actor, name, message, db.timestamp()),
        )
        con.execute(
            """UPDATE analysis_points SET status = ?, reviewer = ?, justification_review = ?, reviewed_at = ? WHERE id = ?""",
            (new_status, name, message, db.timestamp(), point_id),
        )
