"""Same-origin web interface and authenticated registry endpoints."""
from functools import lru_cache
from hashlib import sha256
import hmac
import json
import logging
from pathlib import Path
import time
from urllib.parse import unquote

from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from regulatory import auth, db, export, session_routes
from regulatory.tracking import analytics as a, model as m, workbook

ASSETS = Path(__file__).with_name("assets")
HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
WEB_HEADERS = HEADERS | {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
                               "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


@lru_cache(maxsize=1)
def initialise():
    db.initialize(demo=False)


def render_shell():
    return HTMLResponse((ASSETS / "index.html").read_bytes(), headers=WEB_HEADERS)


async def actor_for(request):
    if not auth.enabled() or not auth.cloud_configured():
        return None
    return await run_in_threadpool(auth.resolve_session, request.cookies.get(auth.session_cookie_name()))


async def workspace(request):
    actor = await actor_for(request)
    if not actor:
        return RedirectResponse("/", status_code=303, headers=HEADERS)
    await run_in_threadpool(initialise)
    return render_shell()


async def asset(request):
    name = request.path_params["name"]
    if name not in {"tracker.css", "tracker.js"}:
        return Response(status_code=404, headers=HEADERS)
    return Response((ASSETS / name).read_bytes(), media_type="text/css" if name.endswith(".css") else "application/javascript",
                    headers=HEADERS)


def filter_values(values):
    filters = {name: m.plain(values.get(name, ""), 150) for name in a.FILTERS}
    for prop, low, high in (("year", 1900, 2199), ("month", 1, 12)):
        raw = values.get(prop)
        if raw:
            try:
                filters[prop] = int(raw)
            except (ValueError, TypeError) as exc:
                raise ValueError("Selecione um ano e um mês válidos.") from exc
            if not low <= filters[prop] <= high:
                raise ValueError("Selecione um ano e um mês válidos.")
    for prop in ("start", "end"):
        if values.get(prop):
            filters[prop] = m.period(values[prop])
    if filters.get("start") and filters.get("end") and filters["start"] > filters["end"]:
        raise ValueError("A data inicial precisa ser anterior à final.")
    return filters


def row_public(row):
    return {key: val for key, val in row.items() if key != "origin"} | {
        "source": {"sheet": row["origin"]["sheet"], "row": row["origin"]["row"],
                   "warnings": row["origin"].get("warnings", [])} if row["origin"] else None
    }


def state(actor, filters):
    with db.connect() as con:
        m.validate_actor(con, actor)
        scope = m.access(con, actor)
        version, config = m.configuration(con)
        all_rows = m.configured_groups(m.entries(con, scope, archive=True), config)
        active = [row for row in all_rows if not row["archived"]]
        meta = {
            "today": db.today().isoformat(), "role": actor.role, "name": actor.name, "can_edit": actor.can_edit,
            "can_admin": actor.can_admin, "configuration_version": version, "configuration": config,
            "kinds": m.KINDS, "groups": m.GROUPS, "group_labels": m.CATEGORY_GROUP, "phases": m.REQUIREMENT_PHASES,
            "columns": {kind: m.configured_columns(config, kind) for kind in m.KINDS},
            "reports": a.REPORTS, "palettes": m.PALETTES, "colors": m.COLORS, "movements": m.MOVEMENTS,
        }
        options = {prop: sorted({row["fields"][prop] for row in all_rows if row["fields"].get(prop)}, key=str.casefold)
                   for prop in a.FILTERS}
        options["years"] = sorted({int(value[:4]) for row in active
                                   for value in (a.activity_date(row), row["fields"].get("receipt"), row["fields"].get("expiry"),
                                                 row["fields"].get("event_date"), row["fields"].get("regulatory_due"))
                                   if value and value[:4].isdigit()} | {db.today().year}, reverse=True)
        series_ids = {row["id"] for row in a.select(active, filters, time=False) if row["kind"] == m.NATIONAL}
        tracked = m.history(con, scope, limit=2000) if series_ids else []
        return {
            "meta": meta, "options": options, "rows": [row_public(row) for row in all_rows],
            "indicators": a.summary(active, filters, config),
            "annual": a.annual(active, filters, config), "queue": a.queue_series(tracked, series_ids),
            "import_reports": workbook.latest_reports(con) if actor.can_admin else [],
        }


def history_page(actor, ident, limit):
    with db.connect() as con:
        m.validate_actor(con, actor)
        scope = m.access(con, actor)
        row = m.registry_record(con, ident) if ident else None
        if ident and (not row or not m.allowed(scope, row["fields"])):
            raise PermissionError("Registro indisponível para seu perfil.")
        events = m.history(con, scope, ident, limit=limit)
        return {"record": row, "events": events, "queue": a.queue_series(events, {ident} if ident else set())}


def settings_page(actor):
    with db.connect() as con:
        auth.validate_admin(con, actor)
        return {"accounts": m.permissions(con)}


def groups_for_export(actor, report, filters):
    if report not in a.REPORTS:
        raise ValueError("Selecione um relatório disponível.")
    with db.connect() as con:
        m.validate_actor(con, actor)
        _, config = m.configuration(con)
        all_records = m.configured_groups(m.entries(con, m.access(con, actor)), config)
    if report == "monthly" and not filters.get("month"):
        raise ValueError("Selecione o mês do levantamento.")
    if report in ("monthly", "annual", "dashboard"):
        consolidated = a.annual(all_records, filters, config)
        descriptors = {"kind": "Área", "label": "Categoria"} | {str(index): month for index, month in enumerate(a.MONTH_LABELS)} | {"total": "Total"}
        rows = [{**row, "kind": m.KINDS[row["kind"]], **{str(index): value for index, value in enumerate(row["months"])}}
                for row in consolidated]
        if report != "dashboard":
            return {"Levantamento": (descriptors, rows)}
        overview = a.summary(all_records, filters, config)["cards"]
        headline = [{"group": category, "label": row["label"], "value": row["value"]} for category, values in overview.items() for row in values]
        return {"Indicadores": ({"group": "Área", "label": "Indicador", "value": "Valor"}, headline),
                "Levantamento": (descriptors, rows)}
    active = a.select(all_records, filters, time=report not in ("requirements", "status"))
    if report == "requirements":
        active = a.demands(active)
    elif report == "cbpf":
        active = [row for row in active if row["fields"].get("group") in {"cbpf_initial", "cbpf_renewal", "inspection"}]
    elif report == "arts":
        active = [row for row in active if row["kind"] == m.MATERIALS and row["fields"].get("group") in {"art", "ifu"} and a.delivery(row, config)]
    elif report == "country":
        active = [row for row in active if row["kind"] == m.INTERNATIONAL]
    if report == "status":
        active = [row for row in active if a.in_period(a.activity_date(row), filters) or row["kind"] == m.REQUIREMENTS]
    valid_kinds = (m.NATIONAL, m.INTERNATIONAL, m.MATERIALS, m.REQUIREMENTS, m.EVENTS)
    groups = {}
    for kind in valid_kinds:
        submission = [row["fields"] for row in active if row["kind"] == kind]
        if submission:
            columns = {column["id"]: column["label"] for column in m.configured_columns(config, kind) if not column["hidden"]}
            if "requirement_phase" in columns:
                submission = [row | {"requirement_phase": m.REQUIREMENT_PHASES.get(row.get("requirement_phase"), "")} for row in submission]
            groups[m.KINDS[kind]] = (columns, submission)
    return groups or {"Relatório": ({"situation": "Resultado"}, [{"situation": "Nenhum registro encontrado para os filtros informados."}])}


async def payload(request, max_bytes, media):
    if request.headers.get("content-type", "").split(";")[0].strip() != media:
        raise ValueError("Formato do envio inválido.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > max_bytes:
            raise ValueError("O envio ultrapassa o tamanho permitido.")
        body.extend(chunk)
    return bytes(body)


def confirmation(session, digest, until):
    message = f"tracking workbook:{until}:{digest}".encode()
    return hmac.new(session.encode(), message, sha256).hexdigest()


async def handle(request, actor):
    action = request.path_params["action"]
    method = request.method
    params = request.query_params
    if method == "GET":
        if action == "estado":
            return await run_in_threadpool(state, actor, filter_values(params))
        if action == "historico":
            ident = int(params["id"]) if params.get("id") else None
            return await run_in_threadpool(history_page, actor, ident, 250)
        if action == "acessos":
            if not actor.can_admin:
                raise PermissionError("As permissões exigem acesso de administração.")
            return await run_in_threadpool(settings_page, actor)
        if action == "exportar":
            report, name = params.get("relatorio", "status"), params.get("formato", "Excel")
            format_settings = export.FORMATS.get(name)
            if not format_settings or name not in ("Excel", "PDF"):
                raise ValueError("Selecione Excel ou PDF.")
            groups = await run_in_threadpool(groups_for_export, actor, report, filter_values(params))
            suffix, mime, generator = format_settings
            data = await run_in_threadpool(generator, a.REPORTS[report], groups)
            return Response(data, media_type=mime, headers=HEADERS | {
                "Content-Disposition": f'attachment; filename="regulatorio-{report}{suffix}"'
            })
    if method == "POST":
        if not session_routes.is_same_origin(request):
            raise PermissionError("Abra o sistema no endereço oficial antes de enviar alterações.")
        if action in ("prever-importacao", "aprovar-importacao"):
            if not actor.can_admin:
                raise PermissionError("A importação exige permissão de administração.")
            raw = await payload(request, workbook.LIMIT, "application/octet-stream")
            name = unquote(request.headers.get("X-Workbook-Name", ""))
            session = request.cookies[auth.session_cookie_name()]
            if action == "prever-importacao":
                info = await run_in_threadpool(workbook.preview, actor, raw, name)
                until = int(time.time()) + 1800
                info["approval"] = f'{until}.{info["digest"]}.{confirmation(session, info["digest"], until)}'
                return info
            token = request.headers.get("X-Workbook-Approval", "")
            if len(token) > 150 or token.count(".") != 2:
                raise ValueError("Gere uma prévia e confirme a importação antes de gravá-la.")
            deadline, digest, proof = token.split(".")
            if not deadline.isdigit() or int(deadline) < time.time() or sha256(raw).hexdigest() != digest or not (
                    hmac.compare_digest(confirmation(session, digest, int(deadline)), proof)):
                raise ValueError("A prévia expirou ou o arquivo mudou. Revise a nova prévia para aprovar.")
            return await run_in_threadpool(workbook.commit, actor, raw, name, digest)
        data = json.loads(await payload(request, 420_000, "application/json"))
        if not isinstance(data, dict):
            raise ValueError("O conteúdo enviado é inválido.")
        if action == "registros":
            changes = await run_in_threadpool(m.mutate, actor, data.get("operations"))
            return {"rows": [row_public(row) for row in changes]}
        if action == "configuracao":
            if not actor.can_admin:
                raise PermissionError("A configuração exige permissão de administração.")
            version, config = await run_in_threadpool(m.save_config, actor, data["version"], data["config"])
            return {"version": version, "config": config}
        if action == "acessos":
            if not actor.can_admin:
                raise PermissionError("As permissões exigem acesso de administração.")
            await run_in_threadpool(m.grant, actor, data["account_id"], data["products"])
            return {"saved": True}
    return Response(status_code=404, headers=HEADERS)


async def api(request):
    actor = await actor_for(request)
    if not actor:
        return JSONResponse({"error": "Entre com sua conta para continuar."}, status_code=401, headers=HEADERS)
    try:
        await run_in_threadpool(initialise)
        result = await handle(request, actor)
        return result if isinstance(result, Response) else JSONResponse(result, headers=HEADERS)
    except PermissionError as error:
        return JSONResponse({"error": str(error)}, status_code=403, headers=HEADERS)
    except m.Conflict as error:
        return JSONResponse({"error": str(error)}, status_code=409, headers=HEADERS)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, UnicodeDecodeError, RecursionError) as error:
        message = str(error) if type(error) is ValueError else "O conteúdo enviado é inválido."
        return JSONResponse({"error": message}, status_code=400, headers=HEADERS)
    except Exception:
        logging.getLogger(__name__).exception("Falha no acompanhamento regulatório: %s", request.path_params["action"])
        return JSONResponse({"error": "A operação está temporariamente indisponível. Tente novamente."}, status_code=503, headers=HEADERS)


ROUTES = [
    Route("/acompanhamento", workspace),
    Route("/acompanhamento/assets/{name}", asset),
    Route("/api/acompanhamento/{action}", api, methods=["GET", "POST"]),
]
