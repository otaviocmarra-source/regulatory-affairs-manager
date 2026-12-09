"""Private same-origin browser interface for the visual editor."""
import json
import logging
from pathlib import Path
from urllib.parse import urlencode

from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from regulatory import auth, db, form_config, page_config, session_routes, ui, visual_config

ASSETS = Path(__file__).with_name("visual")
HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
EDITOR_HEADERS = HEADERS | {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src data:; "
                               "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "Referrer-Policy": "same-origin",
}
MAX_PAYLOAD = 850_000


def error(message, status):
    return JSONResponse({"error": message}, status_code=status, headers=HEADERS)


async def administrator(request):
    cookie = request.cookies.get(auth.session_cookie_name())
    actor = await run_in_threadpool(auth.resolve_session, cookie)
    return actor if actor and actor.can_admin else None


async def editor(request):
    if not auth.enabled():
        return RedirectResponse("/?pagina=configuracoes", status_code=303, headers=HEADERS)
    if not await administrator(request):
        return RedirectResponse("/?" + urlencode({"pagina": request.query_params.get("pagina", "painel")}),
                                status_code=303, headers=HEADERS)
    return HTMLResponse((ASSETS / "editor.html").read_bytes(), headers=EDITOR_HEADERS)


async def asset(request):
    name = request.path_params["name"]
    if name not in {"editor.css", "editor.js"}:
        return error("Arquivo indisponível.", 404)
    return Response((ASSETS / name).read_bytes(), media_type="text/css" if name.endswith(".css") else "application/javascript",
                        headers=HEADERS)


def load(route, actor):
    with db.connect() as con:
        auth.validate_admin(con, actor)
        active = visual_config.state(con, route)
    names = page_config.published()
    title, description = visual_config.HEADINGS.get(route, (ui.NAV[route][0], ""))
    return {
        "active": active, "draft": page_config.private_draft(actor, f"visual:{route}"),
        "history": page_config.history(route)[:60],
        "labels": {"title": title, "subtitle": description, "menu": ui.NAV[route][0],
                   "sections": visual_config.SECTION_LABELS.get(route, {})},
        "pages": {key: names.get(key, {}).get("menu") or value[0] for key, value in ui.NAV.items()},
        "modules": {module: {"label": form_config.MODULES[module], "core": visual_config.core_labels(module),
                             "reorder": module in form_config.CORE_REORDERABLE}
                    for module in active["forms"]},
        "types": form_config.TYPES,
        "references": {key: {"label": reference[0], "displays": {field: detail[0] for field, detail in form_config.reference_displays(key).items()}}
                       for key, reference in form_config.REFERENCES.items()},
    }


async def configuration(request):
    actor = await administrator(request)
    if not actor:
        return error("Entre com uma conta administrativa para abrir o editor.", 403)
    route = request.query_params.get("pagina", "painel")
    if route not in ui.NAV:
        return error("Página indisponível.", 404)
    try:
        if request.method == "GET":
            result = await run_in_threadpool(load, route, actor)
        else:
            if not session_routes.is_same_origin(request):
                return error("Abra o editor diretamente no endereço do sistema.", 403)
            if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
                return error("A configuração enviada é inválida.", 415)
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_PAYLOAD:
                    return error("Reduza o tamanho das imagens ou a quantidade de elementos.", 413)
                body.extend(chunk)
            data = json.loads(body)
            if not isinstance(data, dict) or not isinstance(data.get("state"), dict):
                raise ValueError("Confira a configuração antes de salvar.")
            action = data.get("action")
            restore = data.get("version") if action == "restore" else None
            if action not in {"draft", "publish", "restore"} or (action == "restore" and type(restore) is not int):
                raise ValueError("Escolha uma ação disponível.")
            await run_in_threadpool(visual_config.save, route, actor, data["state"],
                                    draft=action == "draft", restore=restore)
            result = await run_in_threadpool(load, route, actor)
        return JSONResponse(result, headers=HEADERS)
    except (json.JSONDecodeError, UnicodeDecodeError, KeyError, TypeError, RecursionError):
        return error("A configuração enviada é inválida.", 400)
    except ValueError as exc:
        return error(str(exc), 409)
    except Exception:
        logging.getLogger(__name__).exception("Falha no editor visual da rota %s", route)
        return error("Não foi possível concluir a operação. Tente novamente.", 503)
