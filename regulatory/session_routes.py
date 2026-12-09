from urllib.parse import parse_qs, urlencode

from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse, Response

from regulatory import auth, ui

MAX_FORM_SIZE = 4096


def is_same_origin(request):
    scheme = "https" if auth.production_mode() else request.url.scheme
    origin = f"{scheme}://{request.url.netloc}"
    return request.headers.get("origin") == origin


def redirect(page="", error=False):
    query = {}
    if page in ui.NAV:
        query["pagina"] = page
    if error:
        query["acesso"] = "recusado"
    path = f"/?{urlencode(query)}" if query else "/"
    return RedirectResponse(path, status_code=303, headers={"Cache-Control": "no-store"})


def authenticate_browser(username, password, previous):
    user = auth.authenticate(username, password)
    if not user:
        return None
    token = auth.begin_session(user)
    auth.end_session(previous)
    return token


async def login(request):
    if not auth.enabled() or not auth.cloud_configured() or not is_same_origin(request):
        return Response(status_code=403)
    media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if media_type != "application/x-www-form-urlencoded":
        return Response(status_code=415)
    form = bytearray()
    async for chunk in request.stream():
        if len(form) + len(chunk) > MAX_FORM_SIZE:
            return Response(status_code=413)
        form.extend(chunk)
    try:
        parsed = parse_qs(form.decode("utf-8"), strict_parsing=True, max_num_fields=4)
    except ValueError:
        return Response(status_code=400)

    page = parsed.get("pagina", [""])[0]
    username = parsed.get("usuario", [""])[0]
    password = parsed.get("senha", [""])[0]
    cookie_name = auth.session_cookie_name()
    token = await run_in_threadpool(authenticate_browser, username, password, request.cookies.get(cookie_name))
    response = redirect(page, error=not token)
    if token and not page:
        response = RedirectResponse("/acompanhamento", status_code=303, headers={"Cache-Control": "no-store"})
    if token:
        response.set_cookie(
            cookie_name, token, path="/",
            max_age=auth.SESSION_LIMIT if parsed.get("manter") == ["1"] else None,
            secure=auth.production_mode() or request.url.scheme == "https",
            httponly=True, samesite="lax",
        )
    return response


async def logout(request):
    if not auth.enabled() or not auth.cloud_configured() or not is_same_origin(request):
        return Response(status_code=403)
    cookie_name = auth.session_cookie_name()
    await run_in_threadpool(auth.end_session, request.cookies.get(cookie_name))
    response = redirect()
    response.delete_cookie(
        cookie_name, path="/", secure=auth.production_mode() or request.url.scheme == "https",
        httponly=True, samesite="lax",
    )
    return response


async def form_attachment(request):
    from urllib.parse import quote

    from regulatory import form_config

    actor = await run_in_threadpool(auth.resolve_session, request.cookies.get(auth.session_cookie_name()))
    params = request.query_params
    try:
        ident = int(params.get("record", ""))
    except ValueError:
        return Response(status_code=404)
    if not 0 < ident < 2**31:
        return Response(status_code=404)
    attached = await run_in_threadpool(form_config.attachment, params.get("module"), ident, params.get("criterion"), actor)
    if not attached:
        return Response(status_code=404)
    filename, content = attached
    return Response(content, media_type="application/octet-stream", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe=""),
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })
