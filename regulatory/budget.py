"""Zero additional cost is a deployment invariant."""

BLOCKED = ("O processamento por IA externa está bloqueado pelo orçamento de R$ 0,00. "
           "Use o Assistente Regulatório em modo local.")


def inference_allowed():
    # The current providers do not expose a verifiable, hard no-overage guarantee to this server.
    return False


def require_inference():
    if not inference_allowed():
        raise ValueError(BLOCKED)
