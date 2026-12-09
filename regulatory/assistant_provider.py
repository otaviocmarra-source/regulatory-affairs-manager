"""Optional OpenAI API connection for explicitly authorized, fictitious inputs."""
from dataclasses import asdict, dataclass
import json

import requests

from regulatory import ai, auth, budget, db

MODELS = ("gpt-5-mini", "gpt-4.1-mini", "gpt-4.1-nano")


@dataclass(frozen=True)
class Settings:
    model: str = MODELS[0]
    daily: int = 6
    monthly: int = 30
    secret: str = ""


def get():
    rows = db.rows("SELECT value FROM settings WHERE key = 'assistant_openai'")
    return Settings(**json.loads(rows[0]["value"])) if rows else Settings()


def save(actor, model, daily, monthly, secret, remove=False):
    if not remove:
        budget.require_inference()
    with db.connect() as con:
        db.lock_write(con, "assistant_openai")
        auth.validate_admin(con, actor)
        previous = con.execute("SELECT value FROM settings WHERE key = 'assistant_openai'").fetchone()
        encrypted = Settings(**json.loads(previous["value"])).secret if previous else ""
        if remove:
            encrypted = ""
        elif secret:
            encrypted = ai.vault().encrypt(secret.encode()).decode()
        if model not in MODELS or not 1 <= daily <= 30 or not 1 <= monthly <= 300:
            raise ValueError("Confira o modelo e os limites de chamadas.")
        entry = Settings(model, daily, monthly, encrypted)
        con.execute("""INSERT INTO settings (key, value) VALUES ('assistant_openai', ?)
                       ON CONFLICT(key) DO UPDATE SET value = excluded.value""", (json.dumps(asdict(entry)),))


def key_for(settings):
    if not settings.secret:
        raise ai.AIError("A administração precisa cadastrar uma credencial da OpenAI.")
    from cryptography.fernet import InvalidToken
    try:
        return ai.vault().decrypt(settings.secret.encode()).decode()
    except InvalidToken as exc:
        raise ai.AIError("A credencial precisa ser cadastrada novamente.") from exc


def http(method, path, settings, payload=None):
    budget.require_inference()
    try:
        result = requests.request(method, "https://api.openai.com/v1/" + path,
                                  headers={"Authorization": "Bearer " + key_for(settings)}, json=payload,
                                  allow_redirects=False, timeout=(8, 55))
    except requests.RequestException as exc:
        raise ai.AIError("A API da OpenAI está temporariamente indisponível.") from exc
    if result.status_code != 200:
        raise ai.AIError(f"A API respondeu com HTTP {result.status_code}. Confira a credencial, o modelo e a cota do projeto.")
    return result.json()


def test_connection(actor):
    budget.require_inference()
    with db.connect() as con:
        auth.validate_admin(con, actor)
    settings = get()
    reply = http("GET", "models/" + settings.model, settings)
    if reply.get("id") != settings.model:
        raise ai.AIError("A API não confirmou o modelo selecionado.")
    return settings.model


def operation_prompt(operations):
    return (
        "Responda somente com um objeto JSON com as chaves operation, data e message. Use apenas uma operação da lista "
        + json.dumps(operations, ensure_ascii=False)
        + ". data deve conter somente os campos da operação escolhida. Não invente identificadores, datas, "
          "informações legais ou campos. Quando faltar informação, use message para perguntar. "
          "Você não executa operações. Somente o sistema propõe as ações para aprovação."
    )


def interpret(actor, text, operations):
    """Only a user-entered, explicitly authorized fictitious prompt is sent."""
    budget.require_inference()
    if len(text) > 5000:
        raise ai.AIError("Reduza o texto fictício para no máximo 5.000 caracteres.")
    settings = get()
    key_for(settings)
    day = db.today().isoformat()
    with db.connect() as con:
        db.lock_write(con, "ai_usage")
        scope = ("openai",)
        daily = con.execute("SELECT COUNT(*) FROM ai_usage WHERE provider = ? AND day = ?", (*scope, day)).fetchone()[0]
        month = con.execute("SELECT COUNT(*) FROM ai_usage WHERE provider = ? AND day >= ?", (*scope, day[:7] + "-01")).fetchone()[0]
        if daily >= settings.daily or month >= settings.monthly:
            raise ai.AIError("A cota do assistente foi atingida.")
        con.execute("""INSERT INTO ai_usage(provider, model, purpose, account_id, day, created_at)
                       VALUES ('openai', ?, 'Assistente Regulatório IA', ?, ?, ?)""",
                    (settings.model, actor.id, day, db.timestamp()))
    reply = http("POST", "responses", settings, {"model": settings.model, "instructions": operation_prompt(operations), "input": text,
                                                "store": False, "max_output_tokens": 1000,
                                                "text": {"format": {"type": "json_object"}}})
    parts = [part.get("text", "") for item in reply.get("output", []) for part in item.get("content", [])
             if part.get("type") == "output_text"]
    try:
        parsed = json.loads("".join(parts))
        if not isinstance(parsed, dict):
            raise ValueError
    except (ValueError, TypeError) as exc:
        raise ai.AIError("A API não retornou uma proposta estruturada.") from exc
    return parsed, "OpenAI API · " + settings.model
