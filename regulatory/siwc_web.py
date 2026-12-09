"""Browser endpoints for the site's OpenAI identity flow."""

from html import escape
import logging
import secrets
from urllib.parse import parse_qs, urlencode

from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, RedirectResponse, Response

from regulatory import auth, siwc


log = logging.getLogger(__name__)
HEADERS = {
    "Cache-Control": "no-store",
    "Pragma": "no-cache",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                              "base-uri 'none'; frame-ancestors 'none'",
}
STATUS = {
    "unavailable": "O login oficial com ChatGPT está aguardando um cliente OAuth habilitado para este site.",
    "failed": "A autenticação com ChatGPT não pôde ser confirmada. Inicie outra tentativa.",
    "denied": "A autorização do ChatGPT foi cancelada.",
    "unlinked": "Esta conta ChatGPT ainda não está vinculada. Entre no Regulatory Affairs Manager e faça o vínculo.",
    "linked": "A conta ChatGPT foi vinculada ao seu cadastro.",
    "plan_granted": "O uso do plano foi autorizado. Consulte os modelos disponíveis no Assistente Regulatório.",
    "plan_pending": "O uso da assinatura ainda depende de autorização da OpenAI e do consentimento da conta vinculada.",
    "unlinked_ok": "A identidade ChatGPT foi desvinculada e as sessões do site abertas com ela foram encerradas.",
    "plan_revoked": "O acesso ao plano foi removido deste aplicativo.",
    "revoke_pending": "O acesso local foi removido. Revogue também a autorização em Configurações do ChatGPT.",
}
SECURE_COOKIE = {"path": "/", "httponly": True, "samesite": "lax"}


def redirect(status=None, *, connections=False):
    parameters = {"pagina": "chatgpt"} if connections else {}
    if status:
        parameters["siwc"] = status
    return RedirectResponse("/?" + urlencode(parameters) if parameters else "/", status_code=303, headers=HEADERS)


def cookie(request):
    return request.cookies.get(auth.session_cookie_name())


def guarded():
    return siwc.client() if auth.cloud_configured() else None


def flow_cookie(request):
    return siwc.browser_token(request.cookies.get(siwc.session_cookie()))


def clear_flow(response, settings):
    response.delete_cookie(siwc.session_cookie(), secure=settings.origin.startswith("https://"), **SECURE_COOKIE)
    return response


def app_session(response, settings, token):
    response.set_cookie(auth.session_cookie_name(), token, max_age=auth.SESSION_LIMIT,
                        secure=settings.origin.startswith("https://"), **SECURE_COOKIE)
    return clear_flow(response, settings)


async def limited_form(request):
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/x-www-form-urlencoded":
        raise ValueError("Invalid form")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 2048:
            raise ValueError("Form too large")
        body.extend(chunk)
    return parse_qs(body.decode(), strict_parsing=True, max_num_fields=4)


def query_value(request, name, *, limit):
    values = request.query_params.getlist(name)
    if len(values) != 1 or not 1 <= len(values[0]) <= limit:
        raise siwc.SignInError(siwc.FAILURE)
    return values[0]


def provider_redirect(settings, previous_browser, session, mode):
    browser = previous_browser or secrets.token_urlsafe(32)
    url = siwc.begin(settings, browser, session, mode)
    response = RedirectResponse(url, status_code=303, headers=HEADERS)
    response.set_cookie(siwc.session_cookie(), browser, max_age=siwc.FLOW_SECONDS,
                        secure=settings.origin.startswith("https://"), **SECURE_COOKIE)
    return response


async def start(request):
    settings = guarded()
    if not settings:
        return redirect("unavailable", connections=True)
    session = cookie(request)
    user = await run_in_threadpool(auth.resolve_session, session)
    try:
        return await run_in_threadpool(provider_redirect, settings, flow_cookie(request), session, "link" if user else "login")
    except siwc.SignInError:
        return redirect("failed", connections=bool(user))


async def plan(request):
    settings = guarded()
    if not settings or not settings.plan_enabled:
        return redirect("plan_pending", connections=True)
    if request.headers.get("origin") != settings.origin:
        return Response(status_code=403, headers=HEADERS)
    try:
        params = await limited_form(request)
        if params.get("credits_off") != ["yes"]:
            return redirect("plan_pending", connections=True)
        return await run_in_threadpool(provider_redirect, settings, flow_cookie(request), cookie(request), "plan")
    except ValueError:
        return redirect("failed", connections=True)


def link_page(confirmation, local_name, identity):
    email = escape(identity.email) if identity.email else "E-mail verificado não disponibilizado pela OpenAI"
    return HTMLResponse(
        '<!doctype html><html lang="pt-BR"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Vincular ChatGPT ao Regulatory Affairs Manager</title>'
        '<style>body{font:16px system-ui;background:#f3f6fa;color:#132237;margin:0}'
        'main{max-width:35rem;margin:8vh auto;padding:2rem;background:white;border-radius:1rem}'
        'button,a{font:inherit}button{background:#17283f;color:white;border:0;border-radius:.5rem;'
        'padding:.65rem 1rem;margin-right:1rem;cursor:pointer}</style>'
        '<main><h1>Vincular o ChatGPT</h1>'
        f'<p>Cadastro no Regulatory Affairs Manager <strong>{escape(local_name)}</strong></p>'
        f'<p>Conta ChatGPT <strong>{email}</strong></p>'
        '<p>Depois do vínculo, você poderá entrar neste mesmo cadastro usando o ChatGPT.</p>'
        '<form action="/auth/openai/link" method="post">'
        f'<input name="confirmation" type="hidden" value="{escape(confirmation, quote=True)}">'
        '<button type="submit">Confirmar vínculo</button>'
        '<a href="/?pagina=chatgpt">Cancelar</a></form></main></html>',
        headers={**HEADERS, "Referrer-Policy": "strict-origin"},
    )


async def callback(request):
    settings = guarded()
    if not settings:
        return redirect("unavailable", connections=True)
    browser, local = flow_cookie(request), cookie(request)
    transaction = None
    try:
        state = query_value(request, "state", limit=64)
        transaction = await run_in_threadpool(siwc.consume, settings, browser, state)
        if "error" in request.query_params:
            return clear_flow(redirect("denied", connections=transaction["mode"] != "login"), settings)
        if ("iss" in request.query_params
                and query_value(request, "iss", limit=200) != siwc.ISSUER):
            raise siwc.SignInError(siwc.FAILURE)
        if ("client_id" in request.query_params
                and query_value(request, "client_id", limit=160) != settings.client_id):
            raise siwc.SignInError(siwc.FAILURE)
        mode = transaction["mode"]
        if mode == "plan" and not settings.plan_enabled:
            return clear_flow(redirect("plan_pending", connections=True), settings)
        code = query_value(request, "code", limit=4096)
        tokens = await run_in_threadpool(siwc.exchange, settings, transaction, code)
        identity = await run_in_threadpool(siwc.verify_identity, tokens.get("id_token"), transaction["nonce"], settings)
        if mode == "link":
            confirmation, local_name = await run_in_threadpool(
                siwc.pending_link, settings, browser, local, transaction, identity,
            )
            return link_page(confirmation, local_name, identity)
        if mode == "plan":
            await run_in_threadpool(siwc.consent_plan, settings, local, transaction, identity, tokens)
            return clear_flow(redirect("plan_granted", connections=True), settings)
        token = await run_in_threadpool(siwc.login_linked, settings, transaction, identity, local)
        if not token:
            return clear_flow(redirect("unlinked"), settings)
        return app_session(redirect(), settings, token)
    except ValueError:
        log.info("A operação Sign in with ChatGPT não foi concluída.")
        return clear_flow(redirect("failed", connections=bool(transaction and transaction["mode"] != "login")), settings)


async def link(request):
    settings = guarded()
    if not settings:
        return redirect("unavailable", connections=True)
    if request.headers.get("origin") != settings.origin:
        return Response(status_code=403, headers=HEADERS)
    try:
        params = await limited_form(request)
        values = params.get("confirmation", [])
        if len(values) != 1:
            raise siwc.SignInError(siwc.FAILURE)
        token = await run_in_threadpool(siwc.confirm_link, settings, flow_cookie(request), cookie(request), values[0])
        return app_session(redirect("linked", connections=True), settings, token)
    except ValueError:
        return clear_flow(redirect("failed", connections=True), settings)


async def disconnect(request):
    settings = guarded()
    if not settings:
        return redirect("unavailable", connections=True)
    if request.headers.get("origin") != settings.origin:
        return Response(status_code=403, headers=HEADERS)
    try:
        params = await limited_form(request)
        action = params.get("action")
        if action not in (["plan"], ["identity"]):
            raise siwc.SignInError(siwc.FAILURE)
        unlink = action == ["identity"]
        renewable = await run_in_threadpool(siwc.disconnect, settings, cookie(request), unlink=unlink)
        revoked = await run_in_threadpool(siwc.revoke_remotely, settings, renewable)
        status = ("unlinked_ok" if unlink else "plan_revoked") if revoked else "revoke_pending"
        return redirect(status, connections=True)
    except ValueError:
        return redirect("failed", connections=True)
