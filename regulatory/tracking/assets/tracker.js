"use strict";

const q = (selector, owner = document) => owner.querySelector(selector);
const copy = value => structuredClone(value);
const $main = q("#main");
const $content = q("#page-content");
const $dialog = q("#dialog");
const pages = {
  dashboard: ["Dashboard", "dashboard"], national: ["Acompanhamento Nacional", "national"],
  international: ["Acompanhamento Internacional", "globe"], materials: ["Artes e Materiais de Marketing", "box"],
  calendar: ["Calendário Regulatório", "calendar"], indicators: ["Levantamento de Indicadores", "chart"],
  history: ["Histórico de Atualizações", "history"], settings: ["Configurações", "settings"],
};
const svgPaths = {
  dashboard: "M3 4h8v7H3Z M13 4h8v5h-8Z M3 13h8v7H3Z M13 11h8v9h-8Z",
  national: "M4 4h13l3 3v13H4Z M7 9h10 M7 13h10 M7 17h7",
  globe: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M2 12h20 M12 2a10 10 0 0 1 0 20 10 10 0 0 1 0-20Z",
  box: "M4 7l8-4 8 4v10l-8 4-8-4Z M4 7l8 4 8-4 M12 11v10",
  calendar: "M3 5h18v16H3Z M7 2v6 M17 2v6 M3 10h18 M7 15h3 M14 15h3",
  chart: "M3 3v17h18 M7 16v-5h3v5 M13 16V7h3v9 M19 16v-8h2",
  history: "M3 12a9 9 0 1 0 2.6-6.4L3 8 M3 3v5h5 M12 7v6l3 2",
  settings: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M12 2v4 M12 18v4 M2 12h4 M18 12h4 M5 5l3 3 M16 16l3 3 M5 19l3-3 M16 8l3-3",
  plus: "M12 4v16 M4 12h16", export: "M12 3v12 M7 10l5 5 5-5 M4 16v5h16v-5", arrow: "M5 12h14 M13 6l6 6-6 6",
  sort: "M8 5v14 M5 8l3-3 3 3 M16 19V5 M13 16l3 3 3-3",
  info: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M12 10v6 M12 7v1",
};
const months = ["Janeiro","Fevereiro","Março","Abril","Maio","Junho","Julho","Agosto","Setembro","Outubro","Novembro","Dezembro"];
const formatInt = new Intl.NumberFormat("pt-BR");
const filters = {year: "", month: "", product: "", manufacturer: "", country: "", category: "", start: "", end: ""};
const labels = {product: "Produto", manufacturer: "Fabricante", country: "País", category: "Categoria"};
const views = {national:"Protocolos, exigências, certificações e inspeções.",
  international:"Protocolos, notificações e registros por mercado.", materials:"Entregas, quantidades e materiais homologados.",
  calendar:"Prazos e compromissos reunidos em uma visão anual.", indicators:"Totais de janeiro a dezembro, calculados a partir das tabelas.",
  history:"Edições, protocolos, prazos e movimentações registradas.", settings:"Estruture as tabelas e controle a importação e os acessos."};

let state, page, nationalTab = "national", settingsTab = "import", config;
let file, preview, reportError, toastTimer, editTimer, filterTimer, lastOps = [], sort, search = "", showArchive = false;
let saving = false, refreshAfter = false, pending = new Map(), drafts = [], gridRange, gridInfo;
let annualSecond, historyData;
const columnWidths = new Map();

function el(tag, attrs = {}, ...children) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key.startsWith("on")) element.addEventListener(key.slice(2), value);
    else if (key === "class") element.className = value;
    else if (value !== false && value != null) element.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child !== null && child !== undefined && child !== false) element.append(child);
  }
  return element;
}

function icon(name, size = 19) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const path = document.createElementNS(svg.namespaceURI, "path");
  for (const [key, value] of Object.entries({viewBox: "0 0 24 24", width: size, height: size, fill: "none",
    stroke: "currentColor", "stroke-width": "1.65", "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true"})) {
    svg.setAttribute(key, value);
  }
  path.setAttribute("d", svgPaths[name]);
  svg.append(path);
  return svg;
}

function btn(label, action, {glyph, type = "", disabled = false, title} = {}) {
  return el("button", {class: "button " + type, type: "button", disabled, title, onclick: action}, glyph ? icon(glyph, 16) : null, label);
}

function empty(title, note) {
  return el("div", {class: "empty"}, icon("info", 21), el("strong", {}, title), note ? el("p", {}, note) : null);
}

function dateLabel(value) {
  if (!value) return "—";
  const parts = value.split("-");
  if (parts.length === 2 && parts[1] <= 12) return months[Number(parts[1]) - 1] + " de " + parts[0];
  if (parts.length === 3) return parts[2] + "/" + parts[1] + "/" + parts[0];
  return value;
}

function stamp(value) {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.valueOf()) ? value : d.toLocaleString("pt-BR", {timeZone: "America/Sao_Paulo", dateStyle: "short", timeStyle: "short"});
}

function notify(message, error = false) {
  const element = q("#notice");
  clearTimeout(toastTimer);
  element.hidden = false;
  element.classList.toggle("danger", error);
  element.textContent = message;
  toastTimer = setTimeout(() => { element.hidden = true; }, error ? 8500 : 4300);
}

function showDialog(title, ...items) {
  q("#dialog-title").textContent = title;
  q("#dialog-content").replaceChildren(...items.flat().filter(Boolean));
  if (!$dialog.open) $dialog.showModal();
}

async function api(action, options = {}, params = null) {
  const query = new URLSearchParams();
  for (const [key, val] of Object.entries(params || {})) if (val) query.set(key, val);
  const result = await fetch("/api/acompanhamento/" + action + (query.size ? "?" + query : ""), {
    credentials: "same-origin", ...options,
  });
  if (result.status === 401) { location.assign("/"); throw new Error("Sua sessão expirou."); }
  const response = await result.json();
  if (!result.ok) throw new Error(response.error || "Não foi possível concluir a operação.");
  return response;
}

function send(action, body) {
  return api(action, {method:"POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify(body)});
}

function viewFromLocation() {
  const value = location.hash.slice(1).split("/")[0];
  return Object.hasOwn(pages, value) ? value : "dashboard";
}

function yearOptions() {
  const year = Number(state.meta.today.slice(0, 4));
  return Object.fromEntries([...new Set([...state.options.years, year + 1, year - 1, year - 2, Number(filters.year)]
    .filter(value => value > 0))].sort((a,b) => b-a).map(value => [value, String(value)]));
}

function selector(label, choices, value, update, {blank, id} = {}) {
  const options = Array.isArray(choices) ? choices.map(item => [item, item]) : Object.entries(choices);
  const node = el("select", {id, onchange: event => update(event.currentTarget.value)},
    blank !== undefined ? el("option", {value:"", selected: !value}, blank) : null,
    options.map(([choice, text]) => el("option", {value:choice, selected:String(choice) === String(value)}, text)));
  return el("label", {class:"control"}, el("span", {}, label), node);
}

function input(label, type, value, update, attrs = {}) {
  return el("label", {class:"control"}, el("span", {}, label),
    el("input", {type, value: value ?? "", onchange: event => update(event.currentTarget.value), ...attrs}));
}

function packFilters() { return {...filters}; }

function toggleLoading(loading) {
  $main.setAttribute("aria-busy", String(loading));
  q("#refresh").disabled = loading;
}

async function loadState({render = true} = {}) {
  if (pending.size || saving) { refreshAfter = true; return; }
  toggleLoading(true);
  try {
    state = await api("estado", {}, packFilters());
    document.body.dataset.palette = state.meta.configuration.palette;
    q("#account").replaceChildren(el("b", {}, state.meta.name), el("small", {}, state.meta.role));
    if (render) renderPage();
  } catch (error) {
    if (state) notify(error.message, true);
    else $content.replaceChildren(empty("O painel está indisponível", error.message), btn("Tentar novamente", () => loadState()));
  } finally {
    toggleLoading(false);
  }
}

function navigate(target) {
  if (target !== page) location.hash = target;
}

function filterChanged(key, value) {
  filters[key] = value;
  clearTimeout(filterTimer);
  filterTimer = setTimeout(() => loadState(), 120);
}

function filterBar({calendar = false, table = false} = {}) {
  const year = input("Ano", "number", filters.year, value => filterChanged("year", value),
    {min:1900, max:2199, placeholder: "Todos", list:"tracker-years"});
  const known = el("datalist", {id:"tracker-years"}, Object.values(yearOptions()).map(value => el("option", {value})));
  const controls = [year, known];
  if (!calendar) controls.push(selector("Mês", Object.fromEntries(months.map((label,i) => [i+1,label])),
    filters.month, value => filterChanged("month", value), {blank:"Todos"}));
  for (const [key, label] of Object.entries(labels)) {
    if (key === "country" && !["international","dashboard","indicators"].includes(page)) continue;
    controls.push(selector(label, state.options[key], filters[key], value => filterChanged(key, value), {blank:"Todos"}));
  }
  const dates = !calendar ? el("details", {class:"date-filter", open:!!(filters.start || filters.end)}, el("summary", {}, "Intervalo de datas"),
    el("div", {class:"extra-filters"}, input("De", "date", filters.start, value => filterChanged("start", value)),
      input("Até", "date", filters.end, value => filterChanged("end", value)))) : null;
  return el("div", {class:"filter-box" + (table ? " grid-filters" : "")},
    el("div", {class:"filter-row"}, controls, btn("Limpar filtros", () => {
      for (const key in filters) filters[key] = calendar && key === "year" ? state.meta.today.slice(0,4) : "";
      loadState();
    }, {type:"small ghost"})), dates);
}

function heading(title, detail, actions = []) {
  return el("header", {class:"page-heading"},
    el("div", {}, el("h1", {}, title), detail ? el("p", {}, detail) : null),
    actions.length ? el("div", {class:"heading-actions"}, actions) : null);
}

function fieldName(row) {
  return row?.fields.product || row?.fields.subject || row?.fields.material_type || row?.fields.category || "Registro";
}

function phaseFor(row) {
  return state.meta.phases[row.fields.requirement_phase] || row.fields.status || "Não informado";
}

function tableElement(columns, rows, {emptyLabel = "Nenhum registro encontrado.", className = ""} = {}) {
  if (!rows.length) return empty(emptyLabel);
  return el("div", {class:"table-wrap " + className},
    el("table", {class:"table"}, el("thead", {}, el("tr", {}, columns.map(item => el("th", {scope:"col"}, item)))),
      el("tbody", {}, rows.map(row => el("tr", {}, row.map(cell => el("td", {}, cell ?? "—")))))));
}

function rowDetail(record) {
  showDialog("Carregando registro", el("p", {}, "Consultando histórico…"));
  api("historico", {}, {id:record.id}).then(({record:current, events, queue}) => {
    const fields = current.fields;
    const columns = state.meta.columns[current.kind];
    const basics = columns.filter(item => fields[item.id] !== "" && fields[item.id] != null).map(item =>
      [item.label, displayValue(item, fields[item.id])]);
    const source = current.origin;
    const reference = current.kind === "requirements" && state.meta.can_edit ? referenceControl(current) : null;
    const timeline = events.length ? el("ol", {class:"timeline"}, events.map(event => {
      const before = event.before.fields || {}, after = event.after.fields;
      const changes = columns.filter(item => (before[item.id] ?? "") !== (after[item.id] ?? "")).slice(0, 22);
      const detail = event.detail;
      return el("li", {}, el("strong", {}, event.action), el("small", {}, stamp(event.changed_at) + " · " + event.actor_name),
        detail ? el("p", {}, [dateLabel(detail.date), detail.dispatch, detail.notes].filter(Boolean).join(" · "),
          detail.source ? el("a", {href:detail.source,target:"_blank",rel:"noopener"}," Fonte oficial") : null) : null,
        changes.map(item => el("div", {}, item.label + " · " + displayValue(item,before[item.id]) + " → " + displayValue(item,after[item.id]))));
    })) : empty("Sem movimentações registradas.");
    const sourceDetails = source ? el("details", {class:"section-details"},
      el("summary", {}, "Origem: " + source.sheet + ", linha " + source.row),
      source.warnings.map(warning => el("p", {class:"warning"}, warning)),
      tableElement(["Coluna original", "Valor"], source.cells.map(item => [item.column + " · " + item.label, item.value == null ? "—" : String(item.value)]))) : null;
    const queueRows = queue[current.id] || [];
    showDialog(fieldName(current), tableElement(["Campo", "Valor"], basics), reference,
      state.meta.can_edit && !current.archived ? btn("Registrar movimentação",() => movementDialog(current),{glyph:"plus"}) : null, sourceDetails,
      queueRows.length ? el("h3", {}, "Posições na fila") : null,
      queueRows.length ? tableElement(["Data", "Posição", "Variação"], queueRows.map(point =>
        [dateLabel(point.date), String(point.value), point.change == null ? "—" : String(point.change)])) : null,
      el("h3", {}, "Histórico de movimentações"), timeline);
  }).catch(error => showDialog("Registro indisponível", empty(error.message)));
}

function movementDialog(record) {
  const info = {type:state.meta.movements[0],date:"",dispatch:"",source:"",notes:""};
  const notes = el("textarea",{"aria-label":"Observação",rows:4,maxlength:3500,oninput:event => {info.notes=event.currentTarget.value;}});
  showDialog("Registrar movimentação",el("div",{class:"settings-columns"},
    selector("Tipo",state.meta.movements,info.type,value => {info.type=value;}),
    input("Data da movimentação","date",info.date,value => {info.date=value;}),
    input("Expediente","text","",value => {info.dispatch=value;},{maxlength:180}),
    input("Fonte oficial","url","",value => {info.source=value;},{maxlength:1200})),
    el("label",{class:"control"},el("span",{},"Observação"),notes),
    el("div",{class:"actions"},btn("Voltar",() => rowDetail(record)),btn("Registrar",async () => {
      const result = await perform([{action:"movement",id:record.id,revision:record.revision,detail:info}]);
      if (result?.[0]) rowDetail(result[0]);
    },{type:"primary"})));
}

function referenceControl(record) {
  const processes = state.rows.filter(row => row.kind === "national" && !row.archived &&
    (!record.fields.product || fold(record.fields.product) === fold(row.fields.product || "")));
  const options = Object.fromEntries(processes.map(row => [row.id, fieldName(row) + (row.fields.dispatch ? " · " + row.fields.dispatch : "")]));
  return selector("Processo nacional vinculado", options, record.fields.parent_id || "", value => {
    perform([{action:"edit", id:record.id, revision:record.revision, fields:{parent_id:value ? Number(value) : null}}]).then(() => {
      const current = state.rows.find(row => row.id === record.id);
      if (current) rowDetail(current);
    });
  }, {blank:"Sem vínculo"});
}

function showMembers(title, ids) {
  const set = new Set(ids);
  const rows = state.rows.filter(row => set.has(row.id));
  showDialog(title, tableElement(["Registro", "Área", "Fabricante", "Status"], rows.map(row => [
    btn(fieldName(row), () => rowDetail(row), {type:"link"}), state.meta.kinds[row.kind],
    row.fields.manufacturer || "—", phaseFor(row)
  ]), {emptyLabel:"Nenhum registro compõe este resultado."}));
}

function chart(title, points) {
  const maximum = Math.max(1, ...points.map(point => point.value));
  const entries = points.length ? points.slice(0,15).map(point => {
    const fill = el("div", {class:"bar-fill"});
    fill.style.width = 100 * point.value / maximum + "%";
    return el("button", {class:"bar-row", type:"button", onclick:() => showMembers(title + " · " + point.label, point.ids)},
      el("span", {class:"bar-name"}, point.label), el("span", {class:"bar-track", "aria-hidden":"true"}, fill),
      el("b", {}, formatInt.format(point.value)));
  }) : empty("Sem dados neste recorte.");
  return el("section", {class:"panel chart"}, el("h3", {}, title), entries);
}

function chartMonths(title, points) {
  const maximum = Math.max(1, ...points.flatMap(point => point.series ? point.series.map(item => item.value) : [point.value]));
  const series = !!points[0]?.series;
  const graph = el("div", {class:"month-graph", "aria-label":title});
  for (const point of points) {
    const values = point.series || [point];
    const bars = values.map((item, index) => {
      const bar = el("button", {class:"month-bar tone-" + index, title:point.label + " · " + item.label + " · " + item.value,
        "aria-label":point.label + " " + item.label + " " + item.value, type:"button",
        onclick:() => showMembers(title + " · " + point.label, item.ids)});
      bar.style.height = Math.max(2, item.value * 100 / maximum) + "%";
      return bar;
    });
    graph.append(el("div", {class:"month-slot"}, el("div", {class:"bars"}, bars), el("span", {}, point.label)));
  }
  return el("section", {class:"panel chart month-panel"}, el("h3", {}, title),
    series ? el("div", {class:"legend"}, el("span", {class:"received"},"Recebidas"), el("span", {class:"fulfilled"},"Cumpridas")) : null, graph);
}

function dashboard() {
  const data = state.indicators;
  const charts = data.charts;
  const pending = data.cards["Exigências e prazos"];
  const urgent = pending.find(card => card.label === "Prazos vencidos");
  const near = pending.find(card => card.label === "Prazos próximos");
  const hero = el("section", {class:"overview-banner"},
    el("div", {}, el("div", {class:"banner-date"}, icon("calendar",16), dateLabel(state.meta.today)),
      el("h2", {}, urgent.value === 1 ? "Um registro com prazo vencido" : urgent.value ? formatInt.format(urgent.value) + " registros com prazo vencido" : near.value === 1 ? "Um registro com prazo próximo" : near.value ?
        formatInt.format(near.value) + " registros com prazo próximo" : "Nenhum prazo requer atenção imediata"),
      el("p", {}, "Confira os compromissos e as exigências em andamento no calendário.")),
    btn("Abrir calendário", () => navigate("calendar"), {glyph:"arrow", type:"banner-link"}));
  const panels = Object.entries(data.cards).map(([group, points]) => el("section", {class:"metric-section"},
    el("h2", {}, group), el("div", {class:"metrics"}, points.map((point, index) =>
      el("button", {class:"metric shade-" + index % 4, type:"button", onclick:() => showMembers(point.label, point.ids)},
        el("span", {}, point.label), el("strong", {}, formatInt.format(point.value)), icon("arrow", 15))))));
  const dimensions = el("div", {class:"chart-grid"},
    chartMonths("Protocolos por mês", charts["Protocolos por mês"]),
    chartMonths("Exigências recebidas e cumpridas", data.receipts_vs_fulfilled),
    chart("Protocolos por categoria", charts["Protocolos por categoria"]),
    chart("Processos por fabricante", charts["Processos por fabricante"]),
    chart("Processos por status", charts["Processos por status"]),
    chart("Registros internacionais por país", charts["Registros internacionais por país"]),
    chart("Artes homologadas por fabricante", charts["Artes homologadas por fabricante"]),
    chartMonths("Evolução mensal das entregas", charts["Evolução mensal das entregas"]),
    chart("Comparativo anual de protocolos", charts["Comparativo anual de protocolos"]),
    queueGraph());
  const info = el("div", {class:"subtle-note"}, btn(data.undated.value + " registros sem data do indicador",
    () => showMembers(data.undated.label,data.undated.ids), {type:"link"}),
    btn(data.unverified_receipts.value + " exigências sem data de recebimento",
      () => showMembers(data.unverified_receipts.label,data.unverified_receipts.ids), {type:"link"}));
  return [heading("Painel regulatório", "Acompanhe protocolos, entregas e prazos em uma base integrada.",
    [btn("Exportar", () => exportDialog("dashboard"), {glyph:"export"}), state.meta.can_edit ?
      btn("Novo processo", () => { nationalTab = "national"; navigate("national"); setTimeout(addRow, 80); }, {glyph:"plus", type:"primary"}) : null]),
    filterBar(), hero, panels, info, dimensions];
}

function queueGraph() {
  const series = Object.entries(state.queue).filter(([,points]) => points.length);
  const section = el("section", {class:"panel chart"}, el("h3", {}, "Evolução da fila da ANVISA"));
  if (!series.length) {
    section.append(empty("Nenhuma posição registrada com data.", "Registre a posição e a data na tabela nacional."));
    return section;
  }
  const options = Object.fromEntries(series.map(([id]) => {
    const row = state.rows.find(item => item.id === Number(id));
    return [id, fieldName(row) + (row?.fields.dispatch ? " · " + row.fields.dispatch : "")];
  }));
  const body = el("div", {class:"queue-graph"});
  function draw(id) {
    const points = state.queue[id];
    body.replaceChildren(chartMonths("Posições", points.map(item => ({label: dateLabel(item.date).slice(0,5), value:item.value, ids:[Number(id)]}))));
  }
  section.append(selector("Processo", options, series[0][0], draw), body);
  draw(series[0][0]);
  return section;
}

const fold = value => String(value ?? "").toLocaleLowerCase("pt-BR").normalize("NFD").replace(/[\u0300-\u036f]/g, "").trim();

function displayValue(column, value) {
  if (value === null || value === undefined || value === "") return "—";
  if (column.type === "phase") return state.meta.phases[value] || value;
  if (column.type === "group") return state.meta.group_labels[value] || value;
  if (["period","date"].includes(column.type)) return dateLabel(value);
  return String(value);
}

function editValue(column, value) {
  if (value === undefined || value === null || value === "") return "";
  return String(value);
}

function gridKind() {
  return page === "national" ? nationalTab : page === "calendar" ? "events" : page;
}

function rowPeriod(row) {
  const fields = row.fields;
  if (row.kind === "requirements") return fields.receipt || fields.fulfillment || fields.regulatory_due || "";
  if (row.kind === "materials") return fields.date || "";
  if (row.kind === "events") return fields.event_date || "";
  return fields.protocol || fields.source_date || "";
}

function requiresAttention(row) {
  const fields = row.fields;
  const status = fold(fields.status);
  const related = state.rows.some(item => item.kind === "requirements" && !item.archived &&
    (item.fields.parent_id === row.id || (fields.process && fields.dispatch && fields.process === item.fields.process &&
      fields.dispatch === item.fields.dispatch)));
  return !related && (fields.requirement_phase || fields.receipt || fields.regulatory_due || fields.fulfillment ||
    status.includes("exigencia"));
}

function gridRows(kind) {
  const list = state.rows.filter(row => {
    const allowed = row.kind === kind || (kind === "requirements" && row.kind === "national" && requiresAttention(row));
    if (!allowed || row.archived !== showArchive) return false;
    const when = rowPeriod(row);
    if (Object.keys(labels).some(key => filters[key] && fold(filters[key]) !== fold(row.fields[key]))) return false;
    if (when && ((filters.year && when.slice(0,4) !== String(filters.year)) ||
        (filters.month && Number(when.slice(5,7)) !== Number(filters.month)) ||
        (filters.start && (when.length === 7 ? when + "-31" : when) < filters.start) ||
        (filters.end && (when.length === 7 ? when + "-01" : when) > filters.end))) return false;
    if (search && !Object.values(row.fields).some(value => fold(value).includes(fold(search)))) return false;
    return true;
  });
  if (sort) list.sort((left,right) => {
    const a = left.fields[sort.field] ?? "", b = right.fields[sort.field] ?? "";
    return String(a).localeCompare(String(b),"pt-BR",{numeric:true, sensitivity:"base"}) * sort.direction;
  });
  return [...drafts.filter(row => row.kind === kind && !showArchive), ...list];
}

function gridColumns(kind) {
  return state.meta.columns[kind].filter(column => !column.hidden);
}

function addRow() {
  if (!state?.meta.can_edit) return;
  const record = {id:"draft-" + crypto.randomUUID().slice(0,8), kind:gridKind(), fields:{}, revision:0, archived:false};
  if (filters.product) record.fields.product = filters.product;
  if (filters.manufacturer) record.fields.manufacturer = filters.manufacturer;
  if (filters.category) record.fields.category = filters.category;
  if (record.kind === "international" && filters.country) record.fields.country = filters.country;
  drafts.unshift(record);
  showArchive = false;
  renderPage();
  const field = q('td[data-row="' + record.id + '"][data-field="product"]');
  field?.focus();
  if (field) beginCell(field, record, gridColumns(record.kind).find(c => c.id === "product"));
  return record;
}

function optionsFor(column, row) {
  const config = state.meta.configuration;
  if (column.type === "status") return Object.keys(config.statuses);
  if (column.type === "category") return Object.keys(config.categories[row.kind] || {});
  if (column.type === "group") return Object.fromEntries(state.meta.groups[row.kind].map(id => [id, state.meta.group_labels[id]]));
  if (column.type === "material") return config.materials;
  if (column.type === "phase") return state.meta.phases;
  return null;
}

function setCell(view, row, column) {
  const value = row.fields[column.id];
  view.replaceChildren();
  const tone = column.id === "status" ? state.meta.configuration.statuses[value] : "";
  if (tone) view.append(el("span", {class:"pill color-" + tone}, displayValue(column,value)));
  else if (column.type === "url" && value && /^https:\/\//i.test(value)) {
    view.append(el("a", {href:value, target:"_blank", rel:"noopener", onclick:event => event.stopPropagation()}, "Abrir fonte"));
  } else view.textContent = displayValue(column,value);
}

function beginCell(cell, row, column) {
  if (!column || row.archived || !state.meta.can_edit || cell.classList.contains("editing")) return;
  cell.classList.add("editing");
  const original = editValue(column, row.fields[column.id]);
  const options = optionsFor(column, row);
  let editor;
  if (options && !Array.isArray(options)) {
    editor = el("select", {"aria-label":column.label}, el("option", {value:""}, "—"),
      Object.entries(options).map(([id,label]) => el("option", {value:id, selected:id === original}, label)));
  } else if (column.type === "long") editor = el("textarea", {"aria-label":column.label, maxlength:3500}, original);
  else editor = el("input", {"aria-label":column.label, value:original, maxlength:column.type === "url" ? 1200 : 300,
    placeholder:["date","period"].includes(column.type) ? "DD/MM/AAAA" : "", type:"text"});
  if (Array.isArray(options)) {
    const name = "cell-options-" + column.id;
    editor.setAttribute("list",name);
    cell.replaceChildren(editor, el("datalist", {id:name}, options.map(item => el("option", {value:item}))));
  } else cell.replaceChildren(editor);
  let cancelled = false;
  editor.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      cancelled = true; event.preventDefault(); editor.blur(); cell.focus();
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault(); editor.blur(); cell.focus();
    }
  });
  editor.addEventListener("blur", () => {
    cell.classList.remove("editing");
    const value = editor.value.trim();
    if (!cancelled && original !== value) queueChange(row, column.id, value);
    setCell(cell,row,column);
  }, {once:true});
  editor.focus();
  if (editor.select) editor.select();
}

function queueChange(row, field, value) {
  row.fields[field] = value;
  const saved = pending.get(row.id);
  const operation = saved || {action:typeof row.id === "number" ? "edit" : "create",
    id:row.id, revision:row.revision, kind:row.kind, fields:{}};
  operation.fields[field] = value;
  pending.set(row.id, operation);
  clearTimeout(editTimer);
  editTimer = setTimeout(flush, 350);
  q("#saved-state") && (q("#saved-state").textContent = "Salvando…");
}

async function flush() {
  if (saving || !pending.size) return;
  const found = [...pending.values()].slice(0,100).filter(change => {
    const row = drafts.find(item => item.id === change.id);
    if (row) change.fields = {...row.fields};
    if (change.action === "create") return Object.keys(change.fields).some(field => change.fields[field] &&
      ["product","manufacturer","subject","process","dispatch","material_type","category","event_date","protocol"].includes(field));
    const existing = state.rows.find(item => item.id === change.id);
    if (existing) change.revision = existing.revision;
    return true;
  });
  if (!found.length) {
    pending.clear();
    if (q("#saved-state")) q("#saved-state").textContent = "Linha ainda sem identificação";
    if (refreshAfter) { refreshAfter = false; loadState(); }
    return;
  }
  for (const item of found) pending.delete(item.id);
  await perform(found, {fromGrid:true});
  if (pending.size) flush();
}

async function perform(operations, {fromGrid = false} = {}) {
  if (saving) return null;
  saving = true;
  try {
    const result = await send("registros", {operations});
    lastOps = result.rows.map(row => ({id:row.id,revision:row.revision}));
    for (const [index,record] of result.rows.entries()) {
      const change = operations[index];
      const oldId = change?.id;
      drafts = drafts.filter(row => row.id !== oldId);
      state.rows = [record, ...state.rows.filter(row => row.id !== record.id)];
      if (pending.has(oldId) && oldId !== record.id) {
        const still = pending.get(oldId);
        pending.delete(oldId);
        pending.set(record.id,{...still,id:record.id,action:"edit",revision:record.revision});
      }
    }
    notify("Alterações salvas.");
    return result.rows;
  } catch (error) {
    notify(error.message, true);
    return null;
  } finally {
    saving = false;
    if (!pending.size && (!fromGrid || !q(".data-grid .editing"))) {
      refreshAfter = false;
      await loadState();
    } else refreshAfter = true;
  }
}

function undoLast() {
  if (!lastOps.length) return;
  perform(lastOps.map(operation => ({...operation, action:"undo"}))).then(result => {
    if (result) {
      lastOps = [];
      notify("Alteração revertida e registrada no histórico.");
      renderPage();
    }
  });
}

function archiveRow(row) {
  const action = row.archived ? "restore" : "archive";
  showDialog(row.archived ? "Restaurar linha" : "Arquivar linha",
    el("p", {}, fieldName(row)), el("p", {}, "O histórico e os dados de origem permanecem disponíveis."),
    el("div", {class:"actions"}, btn("Cancelar", () => $dialog.close()),
      btn(row.archived ? "Restaurar" : "Arquivar", () => {
        $dialog.close();
        perform([{action,id:row.id,revision:row.revision}]);
      }, {type:"primary"})));
}

function markGrid() {
  const grid = q(".data-grid");
  if (!grid || !gridRange) return;
  const {r0,c0,r1,c1} = gridRange;
  grid.querySelectorAll("td[data-r]").forEach(cell => {
    const r = Number(cell.dataset.r), c = Number(cell.dataset.c);
    const selected = r >= Math.min(r0,r1) && r <= Math.max(r0,r1) && c >= Math.min(c0,c1) && c <= Math.max(c0,c1);
    cell.classList.toggle("selected-cell",selected);
    cell.setAttribute("aria-selected", String(selected));
  });
}

function moveFocus(r,c,extend = false) {
  const target = q('td[data-r="' + r + '"][data-c="' + c + '"]');
  if (!target) return;
  if (extend && gridRange) { gridRange.r1 = r; gridRange.c1 = c; }
  else gridRange = {r0:r,r1:r,c0:c,c1:c};
  markGrid();
  target.focus();
}

function gridCopy(event) {
  if (!gridRange || event.target.closest("input,textarea,select")) return;
  const {r0,c0,r1,c1} = gridRange;
  const {rows,cols} = gridInfo;
  const block = [];
  for (let r = Math.min(r0,r1); r <= Math.max(r0,r1); r++) {
    const line = [];
    for (let c = Math.min(c0,c1); c <= Math.max(c0,c1); c++) {
      const value = rows[r]?.fields[cols[c]?.id] ?? "";
      line.push(String(value).replace(/[\t\r\n]+/g," "));
    }
    block.push(line.join("\t"));
  }
  event.clipboardData.setData("text/plain", block.join("\n"));
  event.preventDefault();
}

function clipboardBlock(text) {
  const lines = text.replace(/\r\n/g,"\n").replace(/\n$/,"").split("\n");
  if (lines.length > 100 || text.length > 250000) throw new Error("Cole até 100 linhas de cada vez.");
  return lines.map(line => line.split("\t"));
}

function gridPaste(event) {
  if (!state.meta.can_edit || showArchive || !gridRange || event.target.closest("input,textarea,select")) return;
  const text = event.clipboardData.getData("text/plain");
  if (!text) return;
  event.preventDefault();
  try {
    const {r0,c0,r1,c1} = gridRange;
    const {rows,cols,kind} = gridInfo;
    const start = Math.min(r0,r1), column = Math.min(c0,c1);
    const block = clipboardBlock(text);
    const operations = [];
    for (const [index,values] of block.entries()) {
      const row = rows[start + index];
      const fields = {};
      for (const [number,value] of values.entries()) {
        const col = cols[column + number];
        if (col) fields[col.id] = value.trim();
      }
      if (row && typeof row.id === "number") operations.push({action:"edit",id:row.id,revision:row.revision,fields});
      else if (Object.values(fields).some(Boolean)) operations.push({action:"create",kind,fields,id:row?.id});
    }
    if (operations.length) perform(operations);
  } catch (error) { notify(error.message,true); }
}

function columnHeader(col, grid, index, kind) {
  const sortButton = btn(col.label, () => {
    sort = {field:col.id,direction:sort?.field === col.id ? -sort.direction : 1};
    renderPage();
  }, {type:"sort", glyph:"sort"});
  const th = el("th", {scope:"col", "aria-sort":sort?.field === col.id ? sort.direction === 1 ? "ascending" : "descending" : undefined},
    sortButton);
  const resize = el("span", {class:"column-grip", title:"Arraste para redimensionar", "aria-hidden":"true"});
  resize.addEventListener("pointerdown", event => {
    event.preventDefault();
    resize.setPointerCapture(event.pointerId);
    const initial = th.getBoundingClientRect().width, start = event.clientX;
    const change = next => {
      const width = Math.max(85,Math.min(650,initial + next.clientX - start));
      columnWidths.set(kind + ":" + col.id,width);
      grid.querySelectorAll("col")[index + 1].style.width = width + "px";
    };
    const stop = () => { resize.removeEventListener("pointermove",change); resize.removeEventListener("pointerup",stop); };
    resize.addEventListener("pointermove",change);
    resize.addEventListener("pointerup",stop);
  });
  th.append(resize);
  return th;
}

function cellGrid(kind) {
  const rows = gridRows(kind), cols = gridColumns(kind);
  gridInfo = {rows,cols,kind};
  const grid = el("table", {class:"table data-grid", role:"grid", "aria-label":state.meta.kinds[kind],
    oncopy:gridCopy, onpaste:gridPaste});
  const widths = cols.map(col => {
    const width = columnWidths.get(kind + ":" + col.id) || (["notes","subject","product"].includes(col.id) ? 225 : 151);
    const target = el("col");
    target.style.width = width + "px";
    return target;
  });
  grid.append(el("colgroup", {}, el("col",{class:"fixed-col"}), widths, el("col",{class:"actions-col"})));
  grid.append(el("thead",{},el("tr",{},el("th",{scope:"col"},"Linha"),
    cols.map((col,index) => columnHeader(col,grid,index,kind)),el("th",{scope:"col"},"Ações"))));
  const tbody = el("tbody");
  for (const [r,row] of rows.entries()) {
    const tr = el("tr", {class:row.archived ? "archived" : ""});
    tr.append(el("th",{scope:"row"}, typeof row.id === "number" ? btn("Abrir " + row.id,() => rowDetail(row),{type:"link row-id"}) : "Nova"));
    for (const [c,col] of cols.entries()) {
      const td = el("td",{tabindex:"0", "data-r":r, "data-c":c, "data-row":row.id,"data-field":col.id,
        "aria-label":col.label, ondblclick:() => beginCell(td,row,col), onpointerdown:event => {
          if (event.target.closest("input,textarea,select") || event.button !== 0) return;
          if (event.shiftKey && gridRange) { gridRange.r1 = r; gridRange.c1 = c; }
          else gridRange = {r0:r,r1:r,c0:c,c1:c};
          markGrid();
        }, onpointerenter:event => {
          if (event.buttons === 1 && gridRange) {
            gridRange.r1 = r;
            gridRange.c1 = c;
            markGrid();
          }
        }, onkeydown:event => {
          if (event.target !== td) return;
          if (event.key === "Enter" || event.key === "F2") { event.preventDefault(); beginCell(td,row,col); }
          const moves = {ArrowUp:[-1,0],ArrowDown:[1,0],ArrowLeft:[0,-1],ArrowRight:[0,1]};
          if (moves[event.key]) {
            event.preventDefault();
            moveFocus(r+moves[event.key][0],c+moves[event.key][1],event.shiftKey);
          }
        }});
      setCell(td,row,col);
      tr.append(td);
    }
    tr.append(el("td",{}, typeof row.id === "number" && state.meta.can_edit
      ? btn(row.archived ? "Restaurar" : "Arquivar",() => archiveRow(row),{type:"small"})
      : typeof row.id !== "number" ? btn("Descartar",() => { drafts = drafts.filter(item => item.id !== row.id); renderPage(); },{type:"small"}) : null));
    tbody.append(tr);
  }
  grid.append(tbody);
  return rows.length ? el("div",{class:"table-wrap editable-wrap"},grid) : empty("Nenhum registro nesta visualização.",
    state.meta.can_edit ? "Clique em Nova linha para começar." : "");
}

function switchTab(label, selected, action) {
  const control = btn(label,action,{type:"tab"});
  control.setAttribute("aria-pressed",String(selected));
  return control;
}

function nationalOptions() {
  return el("div",{class:"tabs", "aria-label":"Visões nacionais"},
    switchTab("Processos nacionais",nationalTab === "national",() => { nationalTab = "national"; search = ""; sort = null; renderPage(); }),
    switchTab("Exigências",nationalTab === "requirements",() => { nationalTab = "requirements"; search = ""; sort = null; renderPage(); }));
}

function sourceModal() {
  const results = state.rows.filter(row => !row.archived && (row.kind === "national" || row.kind === "requirements"));
  showDialog("Consultar na ANVISA",
    el("p",{},"Abra a fonte pública e use o número do processo ou expediente mostrado no registro."),
    el("a",{href:"https://consultas.anvisa.gov.br/#/documentos/",target:"_blank",rel:"noopener",class:"button primary"},"Abrir Consultas da ANVISA"),
    el("p",{},"Depois da conferência, atualize Status, Posição na fila, Fonte oficial e Data da consulta na tabela."),
    tableElement(["Processo","Expediente"], results.filter(row => row.fields.process || row.fields.dispatch).slice(0,12).map(row =>
      [row.fields.process || "—",row.fields.dispatch || "—"])));
}

function gridPage({withHeader = true} = {}) {
  const kind = gridKind();
  const rows = gridRows(kind);
  const searchBox = el("input",{type:"search",value:search,placeholder:"Pesquisar na tabela", "aria-label":"Pesquisar na tabela"});
  let debounce;
  searchBox.addEventListener("input",() => {
    clearTimeout(debounce);
    debounce = setTimeout(() => { search = searchBox.value; updateGrid(); },150);
  });
  const actions = [
    state.meta.can_edit ? btn("Nova linha",addRow,{glyph:"plus",type:"primary"}) : null,
    state.meta.can_edit ? btn("Desfazer alteração",undoLast,{disabled:!lastOps.length,type:"small"}) : null,
  ];
  const display = el("div",{id:"grid-display"},cellGrid(kind));
  const count = el("span",{class:"count"},formatInt.format(rows.length) + " linhas");
  function updateGrid() {
    count.textContent = formatInt.format(gridRows(kind).length) + " linhas";
    display.replaceChildren(cellGrid(kind));
  }
  const controls = el("div",{class:"table-tools"},searchBox,count,
    el("span",{id:"saved-state",class:"save-hint"}, pending.size ? "Salvando…" : ""),
    el("label",{class:"checkbox"}, el("input",{type:"checkbox",checked:showArchive,onchange:event => {
      showArchive = event.currentTarget.checked; updateGrid();
    }}),"Arquivados"),
    actions);
  return [
    withHeader ? heading(pages[page][0],views[page],[page === "national" ? btn("Consultar ANVISA",sourceModal) : null,
      btn("Exportar",() => exportDialog("status"),{glyph:"export"})]) : null,
    withHeader ? filterBar({table:true}) : null,
    page === "national" ? nationalOptions() : null,
    el("section",{class:"panel table-panel"},controls,display),
    state.meta.can_edit ? el("p",{class:"caption"},"Dê dois cliques ou pressione Enter para editar. Use Shift e as setas para selecionar várias células.") : null,
  ];
}

let calendarTable = false;
let detailKind = "national";
let accounts;
let importing = false;

function calendar() {
  if (calendarTable) {
    return [heading("Calendário Regulatório","Cadastre e acompanhe os seus compromissos e prazos.",
      [btn("Ver calendário",() => { calendarTable = false; renderPage(); },{glyph:"calendar"})]),
      filterBar({calendar:true}),gridPage({withHeader:false})];
  }
  const year = Number(filters.year || state.meta.today.slice(0,4));
  const events = state.indicators.events.filter(event => event.date.slice(0,4) === String(year));
  const groups = new Map();
  for (const event of events) {
    if (!groups.has(event.date)) groups.set(event.date,[]);
    groups.get(event.date).push(event);
  }
  const yearGrid = el("div",{class:"annual-calendar"});
  function showEvents(key) {
    const entries = groups.get(key) || [];
    showDialog("Compromissos de " + dateLabel(key), tableElement(["Compromisso","Produto","Tipo","Responsável"],
      entries.map(item => [btn(item.title,() => rowDetail({id:item.record_id}),{type:"link"}),item.product || "—",item.label,item.owner || "—"]),
      {emptyLabel:"Nenhum compromisso nesta data."}));
  }
  for (let index = 0; index < 12; index++) {
    const first = new Date(Date.UTC(year,index,1)).getUTCDay();
    const last = new Date(Date.UTC(year,index+1,0)).getUTCDate();
    const pad = (first + 6) % 7;
    const monthKey = year + "-" + String(index+1).padStart(2,"0");
    const dates = [];
    for (let day = 0; day < pad; day++) dates.push(el("span",{class:"blank","aria-hidden":"true"},""));
    for (let day = 1; day <= last; day++) {
      const date = monthKey + "-" + String(day).padStart(2,"0");
      const length = groups.get(date)?.length ?? 0;
      const cell = el("button",{type:"button",class:"day" + (length ? " has-events" : "") + (date === state.meta.today ? " today" : ""),
        "aria-label":dateLabel(date) + (length ? ", " + length + (length === 1 ? " compromisso" : " compromissos") : ""),onclick:() => showEvents(date)},
        el("span",{},String(day)),length ? el("small",{},String(length)) : null);
      dates.push(cell);
    }
    const count = events.filter(event => event.date.startsWith(monthKey)).length;
    yearGrid.append(el("section",{class:"panel month-card"},
      el("header",{},el("h3",{},months[index]),el("span",{},count + (count === 1 ? " compromisso" : " compromissos"))),
      el("div",{class:"day-grid"},["S","T","Q","Q","S","S","D"].map(day => el("b",{class:"weekday"},day)),dates)));
  }
  return [heading("Calendário Regulatório",views.calendar,
    [btn("Tabela de compromissos",() => {calendarTable = true; renderPage();}),
      state.meta.can_edit ? btn("Novo compromisso",() => {calendarTable = true; renderPage(); addRow();},{type:"primary",glyph:"plus"}) : null]),
    filterBar({calendar:true}),yearGrid];
}

function annualTable(rows) {
  const headings = ["Área","Categoria",...months.map(name => name.slice(0,3)),"Total"];
  return tableElement(headings, rows.map(row => [state.meta.kinds[row.kind],row.label,...row.months.map(value => formatInt.format(value)),formatInt.format(row.total)]),
    {emptyLabel:"Nenhum dado datado está disponível neste recorte.",className:"annual-table"});
}

function indicators() {
  const firstYear = filters.year || "Todos os anos";
  const content = el("div",{class:"comparison"});
  async function compare(year) {
    annualSecond = year;
    if (!year) { content.replaceChildren(); return; }
    content.replaceChildren(el("p",{},"Carregando comparação…"));
    try {
      const other = await api("estado",{}, {...packFilters(),year,month:"",start:"",end:""});
      if (annualSecond !== year || page !== "indicators") return;
      content.replaceChildren(el("h3",{},"Levantamento de " + year),annualTable(other.annual));
    } catch (error) { content.replaceChildren(empty(error.message)); }
  }
  if (annualSecond) compare(annualSecond);
  return [heading("Levantamento de Indicadores",views.indicators,[btn("Exportar",() => exportDialog("annual"),{glyph:"export"})]),
    filterBar(), el("section",{class:"panel indicator-table"},el("header",{class:"panel-head"},
      el("h2",{},"Consolidado · " + firstYear),
      selector("Comparar com outro ano",yearOptions(),annualSecond,compare,{blank:"Selecionar ano"})),annualTable(state.annual),content)];
}

function historyPage() {
  const section = el("section",{class:"panel"});
  if (!historyData) {
    section.append(el("p", {class:"loading"},"Carregando movimentações…"));
    api("historico").then(result => {
      historyData = result.events;
      if (page === "history") renderPage();
    }).catch(error => section.replaceChildren(empty(error.message)));
  } else {
    section.append(tableElement(["Data","Ação","Área","Registro","Responsável"], historyData.map(row => [
      stamp(row.changed_at),row.action,state.meta.kinds[row.after.kind],
      btn(fieldName(row.after),() => rowDetail(row.after),{type:"link"}),row.actor_name
    ]),{emptyLabel:"Nenhuma movimentação está disponível."}));
  }
  return [heading("Histórico de Atualizações",views.history), section];
}

function exportDialog(defaultReport) {
  let report = defaultReport || "status", format = "Excel";
  const exportFilters = packFilters();
  if (report === "annual" && !exportFilters.year) exportFilters.year = state.meta.today.slice(0,4);
  const controls = el("div",{class:"settings-columns"},
    selector("Relatório",state.meta.reports,report,value => {report = value;}),
    selector("Formato",["Excel","PDF"],format,value => {format = value;}),
    input("Ano","number",exportFilters.year,value => {exportFilters.year = value;},{min:1900,max:2199}),
    selector("Mês",Object.fromEntries(months.map((m,i) => [i+1,m])),exportFilters.month,
      value => {exportFilters.month = value;},{blank:"Todos"}),
    selector("Fabricante",state.options.manufacturer,exportFilters.manufacturer,value => {exportFilters.manufacturer = value;},{blank:"Todos"}),
    selector("País",state.options.country,exportFilters.country,value => {exportFilters.country = value;},{blank:"Todos"}));
  showDialog("Exportar relatório",controls,el("div",{class:"actions"},btn("Gerar arquivo",async () => {
    const params = new URLSearchParams({relatorio:report,formato:format});
    for (const [key,value] of Object.entries(exportFilters)) if (value) params.set(key,value);
    try {
      const response = await fetch("/api/acompanhamento/exportar?" + params,{credentials:"same-origin"});
      if (!response.ok) throw new Error((await response.json()).error || "Não foi possível gerar o relatório.");
      const blobUrl = URL.createObjectURL(await response.blob());
      const link = el("a",{href:blobUrl,download:"regulatorio-" + report + (format === "Excel" ? ".xlsx" : ".pdf")});
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(blobUrl),3000);
      $dialog.close();
      notify("Relatório gerado.");
    } catch (error) { notify(error.message,true); }
  },{type:"primary",glyph:"export"})));
}

function reconciliation(summary) {
  if (!summary.reconciliation.length) return empty("Não foram encontrados indicadores numéricos na aba Dashboard.");
  return tableElement(["Quadro","Indicador","Célula","Planilha","Linhas de origem","Diferença","Critério"],
    summary.reconciliation.map(item => [
      item.area,item.label,item.point,String(item.declared),item.observed == null ? "Sem base suficiente" : String(item.observed),
      item.difference == null ? "—" : el("span",{class:item.difference ? "delta" : "match"},String(item.difference)),
      item.basis
    ]));
}

function showReconciliation(summary) {
  showDialog("Conciliação dos indicadores da planilha",reconciliation(summary));
}

async function sendWorkbook(approve) {
  if (importing || !file) return;
  importing = true;
  renderPage();
  try {
    const headers = {"Content-Type":"application/octet-stream","X-Workbook-Name":encodeURIComponent(file.name)};
    if (approve) headers["X-Workbook-Approval"] = preview.approval;
    const answer = await api(approve ? "aprovar-importacao" : "prever-importacao",{
      method:"POST",headers,body:file});
    if (approve) {
      preview = null;
      file = null;
      reportError = null;
      notify(formatInt.format(answer.rows) + " linhas importadas na base.");
      await loadState({render:false});
    } else {
      preview = answer;
      reportError = null;
      notify("Prévia pronta. Revise antes de confirmar.");
    }
  } catch (error) { reportError = error.message; notify(error.message,true); }
  finally { importing = false; renderPage(); }
}

function importSettings() {
  const upload = el("input",{type:"file",id:"workbook-file",class:"visually-hidden",
    accept:".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet","aria-label":"Selecionar planilha"});
  upload.addEventListener("change",() => {
    file = upload.files[0];
    preview = null;
    reportError = null;
    renderPage();
  });
  const content = [
    el("section",{class:"panel settings-panel"},
      el("h2",{},"Importar planilha"),el("p",{},"Selecione um XLSX com as abas Dashboard, Dados Nacionais e Dados Internacional."),
      el("div",{class:"actions"},el("label",{for:"workbook-file",class:"button upload-label"},upload,file ? "Trocar arquivo" : "Selecionar XLSX"),file ? el("span",{class:"file-name"},file.name) : null,
        btn(importing ? "Processando…" : "Gerar prévia",() => sendWorkbook(false),{type:"primary",disabled:!file || importing})),
      reportError ? el("p",{class:"warning"},reportError) : null)];
  if (preview) {
    const overview = preview.summary;
    const entries = preview.records;
    const previewColumns = ["Aba","Linha","Produto","Fabricante","Categoria","Data","Quantidade","Status","País","Origem"];
    const previewRows = entries.map(row => [row.origin.sheet,String(row.origin.row),row.fields.product || "—",row.fields.manufacturer || "—",
      row.fields.category || "—",dateLabel(rowPeriod(row) || row.fields.source_date),String(row.fields.quantity ?? "—"),
      row.fields.status || "—",row.fields.country || "—",btn("Ver linha",() => {
        showDialog(row.origin.sheet + " · Linha " + row.origin.row,
          row.origin.warnings.map(warning => el("p",{class:"warning"},warning)),
          tableElement(["Coluna", "Campo de origem", "Valor"],
            row.origin.cells.map(item => [item.column,item.label,String(item.value ?? "")])));
      },{type:"link"})]);
    const groups = overview.duplicate_groups;
    content.push(el("section",{class:"panel settings-panel"},el("header",{class:"panel-head"},
      el("div",{},el("h2",{},"Prévia antes da importação"),el("p",{},"Os dados só serão gravados após a confirmação do administrador.")),
      btn("Conciliação",() => showReconciliation(overview))),
      el("div",{class:"import-totals"},[["Linhas nacionais",overview.national_rows],["Linhas internacionais",overview.international_rows],
        ["Linhas de artes e materiais",overview.material_rows],["Artes homologadas · unidades",overview.art_units],
        ["Possíveis grupos duplicados",groups.length],["Internacionais sem país",overview.unknown_countries]].map(([label,value]) =>
        el("div",{},el("small",{},label),el("strong",{},String(value))))),
      preview.already_imported ? el("p",{class:"warning"},"Este arquivo já foi importado.") : null,
      overview.matches_existing.length ? el("p",{class:"warning"},overview.matches_existing.length + " linhas coincidem com processo e expediente já gravados. Confira antes de aprovar.") : null,
      groups.length ? el("details",{class:"section-details"},el("summary",{},"Possíveis duplicidades preservadas"),
        tableElement(["Motivo","Linhas da planilha"],groups.map(group => [group.reason,group.rows.map(row => row.sheet + " " + row.row).join(" · ")]))) : null,
      tableElement(previewColumns,previewRows,{className:"preview-table"}),
      el("div",{class:"actions"},btn("Aprovar importação",() => {
        showDialog("Confirmar gravação na base",el("p",{},entries.length + " linhas serão registradas, incluindo possíveis duplicidades assinaladas na prévia."),
          el("div",{class:"actions"},btn("Cancelar",() => $dialog.close()),btn("Confirmar importação na base",() => {
            $dialog.close(); sendWorkbook(true);
          },{type:"primary"})));
      },{type:"primary",disabled:preview.already_imported || importing}))));
  }
  content.push(el("section",{class:"panel settings-panel"},el("h2",{},"Importações anteriores"),
    tableElement(["Arquivo","Importado em","Linhas nacionais","Internacionais","Conciliação"],
      state.import_reports.map(report => [report.filename,stamp(report.created_at),String(report.summary.national_rows),
        String(report.summary.international_rows),btn("Ver conciliação",() => showReconciliation(report.summary),{type:"link"})]))));
  return content;
}

function columnSpec(kind) {
  if (!config.columns[kind]) config.columns[kind] = {labels:{},extra:{},order:[],hidden:[]};
  return config.columns[kind];
}

function configuredColumns(kind) {
  const active = state.meta.columns[kind];
  const spec = columnSpec(kind);
  const indexed = new Map(active.map(col => [col.id,col]));
  for (const [id,props] of Object.entries(spec.extra)) indexed.set(id,{id,...props});
  return [...new Set([...spec.order,...indexed.keys()])].filter(id => indexed.has(id)).map(id => {
    const col = indexed.get(id);
    return {...col,label:spec.labels[id] || (spec.extra[id] || {}).label || col.label,hidden:spec.hidden.includes(id)};
  });
}

async function saveConfig() {
  try {
    await send("configuracao",{version:state.meta.configuration_version,config});
    config = null;
    await loadState();
    notify("Configuração publicada.");
  } catch (error) { notify(error.message,true); }
}

function columnsSettings() {
  const columns = configuredColumns(detailKind);
  const spec = columnSpec(detailKind);
  const types = {text:"Texto",long:"Texto longo",date:"Data",number:"Número inteiro"};
  function move(index, offset) {
    const order = columns.map(item => item.id);
    [order[index],order[index + offset]] = [order[index + offset],order[index]];
    spec.order = order;
    renderPage();
  }
  function add() {
    let label = "", dtype = "text";
    showDialog("Adicionar coluna",input("Título","text","",value => {label = value;},{maxlength:64}),
      selector("Tipo",types,dtype,value => {dtype = value;}),el("div",{class:"actions"},btn("Adicionar",() => {
        if (!label.trim()) { notify("Dê um título à coluna.",true); return; }
        const id = "x_" + crypto.randomUUID().slice(0,8);
        spec.extra[id] = {label:label.trim(),type:dtype};
        spec.order = [...columns.map(col => col.id),id];
        $dialog.close();
        renderPage();
      },{type:"primary"})));
  }
  const rows = columns.map((col,index) => [
    input("Nome de " + col.label,"text",col.label,value => {spec.labels[col.id] = value;},{maxlength:64}),
    types[col.type] || "Coluna do sistema",
    el("input",{type:"checkbox","aria-label":"Ocultar " + col.label,checked:col.hidden,disabled:col.id === "product",onchange:event => {
      spec.hidden = event.currentTarget.checked ? [...spec.hidden,col.id] : spec.hidden.filter(id => id !== col.id);
    }}),
    el("div",{class:"actions"},
      btn("Subir",() => move(index,-1),{type:"small",disabled:!index,title:"Mover " + col.label + " para cima"}),
      btn("Descer",() => move(index,1),{type:"small",disabled:index === columns.length - 1,title:"Mover " + col.label + " para baixo"}))
  ]);
  return el("section",{class:"panel settings-panel"},el("header",{class:"panel-head"},el("h2",{},"Colunas das tabelas"),
    btn("Adicionar coluna",add,{glyph:"plus"})),
    selector("Tabela",state.meta.kinds,detailKind,value => {detailKind=value;renderPage();}),
    tableElement(["Título","Tipo","Ocultar","Ordem"],rows),
    el("div",{class:"actions"},btn("Salvar configuração",saveConfig,{type:"primary"})));
}

function listing(label, items, update) {
  return el("label",{class:"control"},el("span",{},label),
    el("textarea",{rows:5,onchange:event => update(event.currentTarget.value.split("\n").map(value => value.trim()).filter(Boolean))},
      items.join("\n")));
}

function indicatorSettings() {
  const kind = detailKind;
  const categories = config.categories[kind] || {};
  const groups = Object.fromEntries(state.meta.groups[kind].map(group => [group,state.meta.group_labels[group]]));
  const colorOptions = {blue:"Azul",teal:"Verde-petróleo",amber:"Âmbar",green:"Verde",red:"Vermelho",gray:"Cinza"};
  function addNamed(title, callback) {
    let value = "";
    showDialog(title,input("Nome","text","",inputValue => {value = inputValue;},{maxlength:100}),
      el("div",{class:"actions"},btn("Adicionar",() => {
        if (!value.trim()) {notify("Informe um nome.",true); return;}
        callback(value.trim());
        $dialog.close();
        renderPage();
      },{type:"primary"})));
  }
  function deadlineEditor() {
    return el("div",{class:"settings-columns"},Object.entries(state.meta.group_labels).filter(([group]) =>
      state.meta.groups.requirements.includes(group)).map(([group,label]) => {
      const current = config.rules[group];
      const rule = current || {days:0,calendar:"corridos",reference:""};
      return el("fieldset",{},el("legend",{},label),
        input("Dias após o recebimento","number",rule.days || "",value => {
          if (value === "") delete config.rules[group];
          else { rule.days = Number(value); config.rules[group] = rule; }
        },{min:1,max:3650}),
        selector("Contagem",{corridos:"Dias corridos","segunda-sexta":"Segunda a sexta, sem calendário de feriados"},rule.calendar,value => {rule.calendar = value;}),
        input("Referência da regra","text",rule.reference,value => {rule.reference = value;},{maxlength:200}));
    }));
  }
  const categoryTable = tableElement(["Categoria","Grupo usado no indicador"],Object.entries(categories).map(([name,value]) =>
    [name,selector("Grupo de " + name,groups,value,next => {categories[name] = next;})]));
  const statusTable = tableElement(["Status","Cor"],Object.entries(config.statuses).map(([name,value]) =>
    [name,selector("Cor de " + name,colorOptions,value,next => {config.statuses[name] = next;})]));
  return [
    el("section",{class:"panel settings-panel"},el("header",{class:"panel-head"},el("h2",{},"Categorias e indicadores"),
      btn("Adicionar categoria",() => addNamed("Nova categoria",name => {
        config.categories[kind] = {...categories,[name]:"other"};
      }),{glyph:"plus"})),
    selector("Tabela",state.meta.kinds,kind,value => {detailKind=value;renderPage();}),categoryTable,
    listing("Tipos de material, um por linha",config.materials,items => {config.materials=items;}),
    listing("Status que contam como entrega, um por linha",config.delivery_status,items => {config.delivery_status=items;})),
    el("section",{class:"panel settings-panel"},el("header",{class:"panel-head"},el("h2",{},"Status e cores"),
      btn("Adicionar status",() => addNamed("Novo status",name => {config.statuses[name]="gray";}),{glyph:"plus"})),
    selector("Cor principal",state.meta.palettes,config.palette,value => {config.palette=value;}),statusTable),
    el("section",{class:"panel settings-panel"},el("h2",{},"Regras de prazo"),el("p",{},"A regra calcula o prazo a partir do recebimento. Prazos informados diretamente têm prioridade."),
      input("Considerar próximo nos próximos dias","number",config.warning_days,value => {config.warning_days=Number(value);},{min:0,max:90}),
      deadlineEditor(),el("div",{class:"actions"},btn("Salvar configuração",saveConfig,{type:"primary"}))),
  ];
}

function accessSettings() {
  const section = el("section",{class:"panel settings-panel"},
    el("h2",{},"Usuários e permissões"),
    el("p",{},"Compartilhe o acompanhamento por produto. As permissões existentes de produtos também são respeitadas."),
    el("a",{href:"/?legado=1&pagina=acessos",class:"button"},"Gerenciar contas, convites e perfis"));
  if (!accounts) {
    section.append(el("p",{class:"loading"},"Carregando contas…"));
    api("acessos").then(result => {accounts=result.accounts;if (page==="settings" && settingsTab==="access") renderPage();})
      .catch(error => section.append(empty(error.message)));
    return section;
  }
  function edit(account) {
    let values = account.products.join("\n");
    const area = el("textarea",{rows:7,"aria-label":"Produtos autorizados",oninput:event => {values=event.currentTarget.value;}},values);
    showDialog("Acesso de " + account.display_name,el("p",{},"Informe um produto por linha. Use * para liberar todos os produtos, inclusive futuras inclusões."),
      area,el("div",{class:"actions"},btn("Salvar permissões",async () => {
        try {
          await send("acessos",{account_id:account.id,products:values.split("\n").map(item => item.trim()).filter(Boolean)});
          accounts = null;
          $dialog.close();
          renderPage();
          notify("Permissões atualizadas.");
        } catch (error) { notify(error.message,true); }
      },{type:"primary"})));
  }
  section.append(tableElement(["Usuário","Perfil","Situação","Acesso adicional"],accounts.map(account =>
    [account.display_name,account.role,account.active ? "Ativo" : "Inativo",account.role === "Administrador" ? "Todos os produtos" :
      btn(account.products.length ? "Editar " + account.products.length + " permissões" : "Configurar acesso",() => edit(account),{type:"link"})])));
  return section;
}

function settingsPage() {
  if (!state.meta.can_admin) return [heading("Configurações",null),empty("Acesso reservado a administradores.")];
  if (!config) config = copy(state.meta.configuration);
  const alternatives = {import:"Importação",columns:"Colunas",indicators:"Categorias e prazos",access:"Usuários"};
  const selected = {import:importSettings,columns:columnsSettings,indicators:indicatorSettings,access:accessSettings};
  return [heading("Configurações",views.settings),
    el("div",{class:"tabs"},Object.entries(alternatives).map(([tab,name]) =>
      switchTab(name,tab===settingsTab,() => {settingsTab=tab;renderPage();}))),
    selected[settingsTab]()];
}

function renderPage() {
  if (!state) return;
  const menu = q("#navigation");
  menu.replaceChildren(...Object.entries(pages).filter(([id]) => id !== "settings" || state.meta.can_admin)
    .map(([id,[label,glyph]]) => el("a",{href:"#"+id,"aria-current":page===id ? "page" : undefined},icon(glyph,19),el("span",{},label))));
  q("#breadcrumb").textContent = pages[page][0];
  const rendered = {dashboard,national:gridPage,international:gridPage,materials:gridPage,calendar,
    indicators,history:historyPage,settings:settingsPage}[page]();
  const preservedX = q(".editable-wrap")?.scrollLeft || 0;
  $content.replaceChildren(...[rendered].flat(Infinity).filter(Boolean));
  const wrap = q(".editable-wrap");
  if (wrap) wrap.scrollLeft = preservedX;
}

function go() {
  const changed = page !== viewFromLocation();
  page = viewFromLocation();
  if (changed) {
    search = "";
    sort = null;
    showArchive = false;
    gridRange = null;
    setMenu(false);
    if (page === "calendar") {
      calendarTable = false;
      filters.year = filters.year || state?.meta.today.slice(0,4) || "";
      filters.month = filters.start = filters.end = "";
    }
    if (page === "history") historyData = null;
    if (state) { renderPage(); loadState(); }
  }
}

function setMenu(open) {
  document.body.classList.toggle("menu-open", open);
  q("#menu").setAttribute("aria-expanded", String(open));
}
addEventListener("hashchange",go);
q("#menu").addEventListener("click",() => setMenu(!document.body.classList.contains("menu-open")));
q("#menu-dismiss").addEventListener("click",() => {
  setMenu(false);
  q("#menu").focus();
});
q("#navigation").addEventListener("click",event => {
  if (event.target.closest("a")) setMenu(false);
});
addEventListener("keydown",event => {
  if (event.key === "Escape" && document.body.classList.contains("menu-open")) {
    setMenu(false);
    q("#menu").focus();
  }
});
q("#close-dialog").addEventListener("click",() => $dialog.close());
q("#refresh").addEventListener("click",() => {
  if (page === "history") historyData = null;
  loadState();
});
addEventListener("beforeunload",event => {
  if (pending.size || saving || drafts.some(row => Object.values(row.fields).some(Boolean))) {
    event.preventDefault();
    event.returnValue = "";
  }
});

go();
loadState();
