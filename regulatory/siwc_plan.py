"""ChatGPT plan inference for hosted clients approved for plan sharing."""

import json
import re
import time

import requests

from regulatory import assistant_provider, budget, db, siwc


def catalog(user):
    budget.require_inference()
    settings = siwc.client()
    token = siwc.access_token(user, settings)
    try:
        with requests.get(siwc.RESOURCE + "/models", headers={"Authorization": "Bearer " + token},
                          timeout=(4, 12), allow_redirects=False) as response:
            payload = siwc.json_object(response)
    except requests.RequestException as exc:
        raise siwc.SignInError("Não foi possível consultar os modelos disponíveis para a sua assinatura.") from exc
    models = payload.get("models")
    if not isinstance(models, list):
        raise siwc.SignInError("A OpenAI não disponibilizou um catálogo para esta assinatura.")
    available = {
        item["slug"]: item["display_name"]
        for item in models if isinstance(item, dict) and item.get("visibility") == "list"
        and isinstance(item.get("slug"), str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,140}", item["slug"])
        and isinstance(item.get("display_name"), str) and 1 <= len(item["display_name"]) <= 200
    }
    if not available:
        raise siwc.SignInError("Nenhum modelo foi disponibilizado para esta assinatura.")
    return available


def reserve_call(user, model, purpose):
    day = db.today().isoformat()
    settings = assistant_provider.get()
    with db.connect() as con:
        db.lock_write(con, "ai_usage")
        account = con.execute("SELECT 1 FROM accounts WHERE id=? AND active=1 AND session_version=?",
                              (user.id, user.session_version)).fetchone()
        if not account:
            raise siwc.SignInError("A sessão do Regulatory Affairs Manager mudou.")
        daily = con.execute("SELECT COUNT(*) FROM ai_usage WHERE provider='chatgpt_plan' AND account_id=? AND day=?",
                            (user.id, day)).fetchone()[0]
        monthly = con.execute("SELECT COUNT(*) FROM ai_usage WHERE provider='chatgpt_plan' AND account_id=? AND day>=?",
                              (user.id, day[:7] + "-01")).fetchone()[0]
        if daily >= settings.daily or monthly >= settings.monthly:
            raise siwc.SignInError("A cota local de uso da assinatura foi atingida.")
        con.execute(
            "INSERT INTO ai_usage(provider,model,purpose,account_id,day,created_at) VALUES ('chatgpt_plan',?,?,?,?,?)",
            (model, purpose, user.id, day, db.timestamp()),
        )


def stream_text(response, *, deadline):
    if not response.headers.get("content-type", "").lower().startswith("text/event-stream"):
        raise siwc.SignInError("A OpenAI não retornou uma resposta em fluxo.")
    pieces, frame = [], []
    output_size = frame_size = 0
    for raw in response.iter_lines(chunk_size=1024):
        if time.monotonic() > deadline:
            raise siwc.SignInError("O ChatGPT ultrapassou o tempo de resposta.")
        if raw:
            if raw.startswith(b"data:"):
                chunk = raw.removeprefix(b"data:").lstrip()
                frame_size += len(chunk)
                if frame_size > 1_000_000:
                    raise siwc.SignInError("O ChatGPT excedeu o tamanho de resposta.")
                frame.append(chunk)
            continue
        if not frame:
            continue
        body = b"\n".join(frame)
        frame, frame_size = [], 0
        if body == b"[DONE]":
            break
        try:
            event = json.loads(body)
        except (ValueError, UnicodeDecodeError) as exc:
            raise siwc.SignInError("O ChatGPT retornou uma resposta em formato inesperado.") from exc
        if not isinstance(event, dict):
            raise siwc.SignInError("O ChatGPT retornou um evento inválido.")
        event_type = event.get("type")
        if event_type == "response.output_text.delta" and isinstance(event.get("delta"), str):
            delta = event["delta"]
            output_size += len(delta)
            if output_size > 64000:
                raise siwc.SignInError("O ChatGPT excedeu o tamanho de resposta.")
            pieces.append(delta)
        elif event_type == "response.completed":
            return "".join(pieces)
        elif event_type in {"response.failed", "response.incomplete", "error", "response.refusal.delta"}:
            raise siwc.SignInError("O ChatGPT não concluiu a chamada. Confira o status e os limites da sua assinatura.")
    raise siwc.SignInError("O ChatGPT encerrou a chamada sem concluir a resposta.")


def run(user, model, prompt, *, purpose, consent, synthetic, max_input=12000):
    budget.require_inference()
    if not consent or not synthetic:
        raise siwc.SignInError("Autorize expressamente o envio de dados fictícios antes da chamada.")
    if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,140}", model):
        raise siwc.SignInError("Escolha um modelo listado pela sua conta ChatGPT.")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > max_input:
        raise siwc.SignInError(f"Reduza a seleção fictícia para até {max_input} caracteres.")
    token = siwc.access_token(user, siwc.client())
    reserve_call(user, model, purpose)
    payload = {"model": model, "input": [{"role": "user", "content": prompt}],
               "store": False, "stream": True}
    try:
        with requests.post(siwc.RESOURCE + "/responses", headers={"Authorization": "Bearer " + token,
                                                                "Accept": "text/event-stream"},
                           json=payload, allow_redirects=False, timeout=(5, 30), stream=True) as response:
            if response.status_code in (402, 429):
                raise siwc.SignInError("O limite do plano foi atingido. O processamento externo foi interrompido. Use o modo local.")
            if response.status_code != 200:
                raise siwc.SignInError("A OpenAI recusou a chamada do plano. Confira a autorização e os limites no ChatGPT.")
            output = stream_text(response, deadline=time.monotonic() + 55)
    except requests.RequestException as exc:
        raise siwc.SignInError("O serviço do ChatGPT está temporariamente indisponível.") from exc
    try:
        result = json.loads(output)
        if not isinstance(result, dict):
            raise ValueError
    except ValueError as exc:
        raise siwc.SignInError("O ChatGPT não retornou um resultado estruturado para esta operação.") from exc
    return result, "ChatGPT · " + model


def interpret(user, model, text, operations, *, consent):
    if len(text) > 5000:
        raise siwc.SignInError("Reduza a mensagem fictícia para até 5.000 caracteres.")
    prompt = assistant_provider.operation_prompt(operations) + "\n\nMensagem fictícia fornecida:\n" + text
    return run(user, model, prompt, purpose="Assistente Regulatório IA", consent=consent, synthetic=consent)
