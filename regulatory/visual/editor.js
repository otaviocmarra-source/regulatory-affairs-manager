"use strict";

const q = (selector, root = document) => root.querySelector(selector);
const copy = value => structuredClone(value);
const page = new URLSearchParams(location.search).get("pagina") || "painel";
const url = "/api/supervisor/layout?pagina=" + encodeURIComponent(page);
const navUrl = "/?pagina=" + encodeURIComponent(page);
const editorUrl = target => "/modo-supervisor?pagina=" + encodeURIComponent(target);
const sheet = q("#sheet");
const details = q("#properties");
const dialog = q("#dialog");
const baseStyle = {width: 100, height: 0, gap: 12, size: 0, font: "interface", align: "left",
  color: "default", background: "default", bold: false, border: false};
const containers = new Set(["section", "group", "row"]);
const layoutNames = {section: "Seção", group: "Quadro", row: "Linha", heading: "Título", text: "Texto",
  divider: "Divisória", image: "Imagem", button: "Botão", native: "Quadro do sistema"};
const tabNames = ["Página inicial", "Inserir", "Formatação", "Layout", "Dados e referências", "Publicação"];
const colors = {default: "Padrão", azul: "Azul-marinho", petroleo: "Azul-petróleo", grafite: "Grafite", branco: "Branco"};
const paths = {
  edit: "M12 20h9 M16 4a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4Z",
  remove: "M3 6h18 M9 6V3h6v3 M6 6l1 15h10l1-15 M10 10v7 M14 10v7",
  copy: "M8 8h12v12H8Z M16 8V4H4v12h4",
  move: "M12 2v20 M2 12h20 M9 5l3-3 3 3 M19 9l3 3-3 3 M5 9l-3 3 3 3 M9 19l3 3 3-3",
  plus: "M12 4v16 M4 12h16",
  gear: "M12 8a4 4 0 1 0 0 8 4 4 0 1 0 0-8 M12 2v4 M12 18v4 M2 12h4 M18 12h4 M5 5l3 3 M16 16l3 3 M5 19l3-3 M16 8l3-3",
  undo: "M8 4 3 9l5 5 M3 9h11a6 6 0 1 1 0 12h-3",
  redo: "m16 4 5 5-5 5 M21 9H10a6 6 0 1 0 0 12h3",
  resize: "M21 4v17H4 M21 11l-10 10 M21 16l-5 5",
  eye: "M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z M12 10a2 2 0 1 0 0 4 2 2 0 1 0 0-4",
};
let data, state, selected, inlineHost, dragId, clipboard;
let activeSurface = "page", tab = 0, preview = false, dirty = false, busy = false;
const undo = [], redo = [];

function el(name, attrs = {}, ...children) {
  const element = document.createElement(name);
  for (const [key, value] of Object.entries(attrs)) {
    if (key.startsWith("on")) element.addEventListener(key.slice(2), value);
    else if (key === "class") element.className = value;
    else if (value !== false && value != null) element.setAttribute(key, value === true ? "" : value);
  }
  element.append(...children.flat().filter(value => value != null));
  return element;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const path = document.createElementNS(svg.namespaceURI, "path");
  for (const [key, value] of Object.entries({viewBox: "0 0 24 24", fill: "none", stroke: "currentColor",
    "stroke-width": "1.6", "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true"})) {
    svg.setAttribute(key, value);
  }
  path.setAttribute("d", paths[name]);
  svg.append(path);
  return svg;
}

function button(label, fn, options = {}) {
  const {glyph, only, className = "", disabled = false} = options;
  return el("button", {type: "button", class: className, disabled, title: only ? label : undefined,
    "aria-label": only ? label : undefined, onclick: fn}, glyph ? icon(glyph) : null, only ? null : label);
}

function status(message, error = false) {
  q("#status").textContent = message;
  q("#status").classList.toggle("error", error);
}

function scope() {
  return activeSurface === "page" ? state : state.forms[activeSurface];
}

function lookup(id, items = scope().nodes, parent = null) {
  for (const [index, node] of items.entries()) {
    if (node.id === id) return {node, items, index, parent};
    const found = lookup(id, node.children || [], node);
    if (found) return found;
  }
  return null;
}

function at() { return selected ? lookup(selected) : null; }

function changed() {
  dirty = true;
  q("#publish-top").disabled = preview || busy;
  status("Alterações aguardando publicação");
}

function checkpoint(previous = copy(state)) {
  undo.push(previous);
  if (undo.length > 40) undo.shift();
  redo.length = 0;
  changed();
}

function mutate(operation) {
  checkpoint();
  operation();
  redraw();
}

function rewind(steps, next) {
  if (!steps.length) return;
  next.push(copy(state));
  state = steps.pop();
  changed();
  redraw();
}

function select(id) {
  selected = id;
  document.querySelectorAll(".tile.selected, .inline-selected").forEach(node => node.classList.remove("selected", "inline-selected"));
  if (id) q('[data-node="' + CSS.escape(id) + '"]')?.classList.add("selected");
  document.body.classList.add("inspecting");
  renderInspector();
  renderRibbon();
}

function plainEditor(tag, value, name, update, attrs = {}) {
  const element = el(tag, attrs, value || "");
  if (preview) return element;
  element.contentEditable = "plaintext-only";
  element.setAttribute("aria-label", name);
  element.setAttribute("role", "textbox");
  element.spellcheck = true;
  let original;
  element.addEventListener("focus", () => {
    inlineHost = element;
    original = copy(state);
  });
  element.addEventListener("keydown", event => {
    if (event.key === "Escape" || (event.key === "Enter" && tag !== "p")) {
      event.preventDefault();
      element.blur();
    }
  });
  element.addEventListener("blur", () => {
    inlineHost = null;
    let trimmed = (element.innerText || "").trim();
    trimmed = trimmed.slice(0, Number(element.dataset.limit || 100));
    if (!trimmed && value) trimmed = value;
    if (trimmed !== value) {
      checkpoint(original);
      update(trimmed);
      element.textContent = trimmed;
      renderInspector();
      renderRibbon();
    } else {
      element.textContent = value || "";
    }
  });
  return element;
}

function styleNode(element, node) {
  const style = {...baseStyle, ...node.style};
  element.dataset.width = style.width;
  element.dataset.color = style.color;
  element.dataset.background = style.background;
  element.dataset.font = style.font;
  element.dataset.align = style.align;
  element.classList.toggle("strong", style.bold);
  element.classList.toggle("bordered", style.border);
  element.style.minHeight = style.height ? style.height + "px" : "";
  element.style.padding = style.gap + "px";
  if (style.size) element.style.setProperty("--text-size", style.size + "px");
}

function idFor() { return "c_" + crypto.randomUUID().slice(0, 8); }

function cloneNode(node) {
  const cloned = copy(node);
  cloned.id = idFor();
  cloned.title = (cloned.title.slice(0, 92) + " (cópia)");
  cloned.children = cloned.children.map(cloneNode);
  return cloned;
}

function newNode(kind) {
  const label = activeSurface === "page" || containers.has(kind) ? layoutNames[kind] : data.types[kind];
  const newId = idFor();
  const node = {id: newId, kind, title: (kind === "section" || kind === "group" ? "Nova " : "Novo ") +
    (kind === "group" ? "quadro" : label.toLocaleLowerCase("pt-BR")) + " " + newId.slice(-4),
    children: [], style: {...baseStyle, width: kind === "group" || ["text", "number", "choice", "reference"].includes(kind) ? 50 : 100},
    hidden: false, removed: false};
  if (activeSurface === "page") return {...node, text: "", url: ""};
  return {...node, active: true, required: false, locked: false, default: null,
    options: kind === "table" ? ["Coluna"] : ["multi", "choice"].includes(kind) ? ["Opção"] : [],
    formula: kind === "calculated" ? "0" : "", target: kind === "reference" ? "products" : "", display: "label", help: ""};
}

function insert(kind, into = null) {
  const node = newNode(kind);
  const focus = into ? lookup(into) : at();
  mutate(() => {
    if (focus && containers.has(focus.node.kind)) focus.node.children.push(node);
    else if (focus) focus.items.splice(focus.index + 1, 0, node);
    else scope().nodes.push(node);
    selected = node.id;
  });
  requestAnimationFrame(() => q('[data-node="' + node.id + '"] [contenteditable]')?.focus());
}

function containsNative(node) {
  return node.kind === "native" || node.children.some(containsNative);
}

function duplicate(cut = false) {
  const focus = at();
  if (!focus || containsNative(focus.node)) return;
  const node = cut ? focus.node : cloneNode(focus.node);
  mutate(() => {
    if (cut) {
      node.removed = true;
      selected = null;
      clipboard = {node, surface: activeSurface, move: true};
    } else {
      focus.items.splice(focus.index + 1, 0, node);
      selected = node.id;
    }
  });
}

function paste() {
  if (!clipboard || clipboard.surface !== activeSurface) return;
  const focus = at();
  const moving = clipboard.move && lookup(clipboard.node.id);
  if (moving && focus && (focus.node.id === moving.node.id || lookup(focus.node.id, moving.node.children))) {
    status("Selecione um quadro fora do elemento recortado.", true);
    return;
  }
  mutate(() => {
    const node = moving ? moving.node : cloneNode(clipboard.node);
    if (moving) {
      moving.items.splice(moving.index, 1);
      node.removed = false;
      clipboard = null;
    }
    const destination = focus && lookup(focus.node.id);
    if (destination && containers.has(destination.node.kind)) destination.node.children.push(node);
    else if (destination) destination.items.splice(destination.index + 1, 0, node);
    else scope().nodes.push(node);
    selected = node.id;
  });
}

function place(id, target, mode) {
  if (id === target) return;
  const source = lookup(id);
  if (!source || (target && lookup(target, source.node.children || []))) return;
  const destination = target ? lookup(target) : null;
  if (target && !destination) return;
  mutate(() => {
    const [node] = source.items.splice(source.index, 1);
    if (!target) scope().nodes.push(node);
    else {
      const targetEntry = lookup(target);
      if (mode === "inside") targetEntry.node.children.push(node);
      else targetEntry.items.splice(targetEntry.index + (mode === "after" ? 1 : 0), 0, node);
    }
    selected = node.id;
  });
}

function dropTarget(element, id, mode) {
  if (preview) return;
  element.addEventListener("dragover", event => {
    if (!dragId || dragId === id) return;
    event.stopPropagation();
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    element.classList.add("dropping");
  });
  element.addEventListener("dragleave", event => {
    if (!(event.relatedTarget instanceof Node) || !element.contains(event.relatedTarget)) element.classList.remove("dropping");
  });
  element.addEventListener("drop", event => {
    if (!dragId) return;
    event.stopPropagation();
    event.preventDefault();
    element.classList.remove("dropping");
    place(dragId, id, mode);
    dragId = null;
  });
}

function resize(handle, tile, node) {
  handle.addEventListener("pointerdown", event => {
    event.preventDefault();
    event.stopPropagation();
    handle.setPointerCapture(event.pointerId);
    const start = tile.getBoundingClientRect();
    const ownerWidth = tile.parentElement.getBoundingClientRect().width;
    const initial = {...baseStyle, ...node.style};
    const previous = copy(state);
    const startX = event.clientX;
    const startY = event.clientY;
    const move = current => {
      const width = Math.max(20, Math.min(100, 100 * (start.width + current.clientX - startX) / ownerWidth));
      const snapped = [33, 50, 100].reduce((best, choice) => Math.abs(choice - width) < Math.abs(best - width) ? choice : best);
      node.style = {...initial, width: Math.abs(current.clientX - startX) >= 12 ? snapped : initial.width,
        height: Math.abs(current.clientY - startY) >= 8 ? Math.max(0, Math.min(560, Math.round(start.height + current.clientY - startY))) : initial.height};
      styleNode(tile, node);
    };
    const finish = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", finish);
      handle.removeEventListener("pointercancel", finish);
      if (JSON.stringify(initial) !== JSON.stringify(node.style)) checkpoint(previous);
      redraw();
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", finish);
    handle.addEventListener("pointercancel", finish);
  });
}

function askRemove(node) {
  if (node.id === "native_core" || lookup("native_core", node.children)) return;
  const affected = [];
  const list = children => children.forEach(child => {
    if (child.kind === "reference" && child.target) affected.push(child.title);
    list(child.children);
  });
  list([node]);
  openDialog("Remover " + node.title, el("p", {}, "A remoção afeta a apresentação. Os registros e o histórico permanecem salvos."),
    affected.length ? el("p", {}, "Referências na seleção: " + affected.join(", ") + ". Você pode mover os campos antes de remover o quadro.") : null,
    el("div", {class: "dialog-actions"}, button("Cancelar", () => dialog.close()),
      button("Remover da página", () => {
        dialog.close();
        mutate(() => { node.removed = true; selected = null; });
      }, {className: "danger"})));
}

function inputExample(node) {
  const choices = node.options || [];
  const disabled = {disabled: true, tabindex: "-1", "aria-hidden": "true"};
  if (node.kind === "long") return el("textarea", disabled, String(node.default ?? ""));
  if (["choice", "multi", "boolean", "reference"].includes(node.kind)) {
    const options = node.kind === "boolean" ? ["Sim", "Não"] : choices;
    return el("select", disabled, el("option", {}, node.kind === "reference" ?
      data.references[node.target]?.label || "Cadastro vinculado" : "Selecionar"),
    options.map(choice => el("option", {}, choice)));
  }
  if (node.kind === "table") return el("div", {class: "table-example"},
    el("table", {}, el("thead", {}, el("tr", {}, choices.map(name => el("th", {}, name)))),
      el("tbody", {}, el("tr", {}, choices.map(() => el("td", {}, "—"))))));
  return el("input", {...disabled, type: ["number", "date", "file"].includes(node.kind) ? node.kind : node.kind === "attachment" ? "file" : "text",
    placeholder: node.kind === "calculated" ? "Resultado calculado" : node.kind === "link" ? "https://" : "Preencher…",
    value: node.kind === "attachment" ? undefined : String(node.default ?? "")});
}

function renderNode(node) {
  if (node.removed || (preview && (node.hidden || node.active === false))) return null;
  const isNative = node.kind === "native";
  const isContainer = containers.has(node.kind);
  const tile = el("article", {class: "tile" + (selected === node.id && !preview ? " selected" : "") +
    (node.hidden || node.active === false ? " muted" : ""), "data-node": node.id,
    "data-kind": node.kind, tabindex: preview ? undefined : "0", "aria-label": node.title});
  styleNode(tile, node);
  if (!preview) {
    tile.addEventListener("click", event => { if (event.target.closest(".tile") === tile) select(node.id); });
    tile.addEventListener("keydown", event => {
      if (event.target === tile && [" ", "Enter"].includes(event.key)) {
        event.preventDefault();
        select(node.id);
      }
    });
    const tools = el("div", {class: "context", "aria-label": "Ações de " + node.title});
    const pencil = button("Editar " + node.title, () => {
      select(node.id);
      q(".tile-label", tile)?.focus();
    }, {glyph: "edit", only: true});
    const grip = button("Mover " + node.title, () => { select(node.id); setTab(3); },
      {glyph: "move", only: true, className: "grip"});
    grip.draggable = true;
    grip.addEventListener("dragstart", event => {
      event.stopPropagation();
      dragId = node.id;
      event.dataTransfer.setData("text/plain", node.id);
      event.dataTransfer.effectAllowed = "move";
      sheet.classList.add("dragging");
    });
    grip.addEventListener("dragend", () => {
      dragId = null;
      sheet.classList.remove("dragging");
      sheet.querySelectorAll(".dropping").forEach(item => item.classList.remove("dropping"));
    });
    tools.append(pencil, grip);
    if (isContainer) tools.append(button("Adicionar ao quadro", event => {
      event.stopPropagation();
      select(node.id);
      setTab(1);
      q("#ribbon button")?.focus();
    }, {glyph: "plus", only: true}));
    if (!containsNative(node)) tools.append(button("Duplicar " + node.title, event => {
      event.stopPropagation(); select(node.id); duplicate();
    }, {glyph: "copy", only: true}));
    if (node.id !== "native_core" && !lookup("native_core", node.children)) {
      tools.append(button("Remover " + node.title, event => {
        event.stopPropagation(); askRemove(node);
      }, {glyph: "remove", only: true}));
    }
    tools.append(button("Propriedades de " + node.title, () => select(node.id), {glyph: "gear", only: true}));
    tile.append(tools);
    const handle = button("Redimensionar " + node.title, () => { select(node.id); setTab(3); },
      {glyph: "resize", only: true, className: "resize"});
    resize(handle, tile, node);
    tile.append(handle);
    dropTarget(tile, node.id, "before");
  }
  const showTitle = node.kind !== "divider" || !preview;
  if (showTitle) {
    const text = plainEditor(isContainer || isNative || node.kind === "heading" ? "h3" : "span",
      node.title, "Título de " + node.title, value => { node.title = value; }, {class: "tile-label"});
    tile.append(text);
    if (node.required && activeSurface !== "page") tile.append(el("span", {class: "required", "aria-label": "Obrigatório"}, " *"));
  }
  if (isNative) {
    tile.append(el("div", {class: "native-example"}, ...(node.id === "native_core"
      ? [el("a", {href: navUrl, target: "_blank", rel: "noopener"}, "Abrir ferramentas do módulo")]
      : [el("span", {}, nativeDescription(node.id))])));
  } else if (isContainer) {
    if (node.help) tile.append(el("p", {class: "hint"}, node.help));
    const grid = el("div", {class: "grid"}, node.children.map(renderNode));
    dropTarget(grid, node.id, "inside");
    tile.append(grid);
    if (!preview) {
      const target = el("div", {class: "inside-target"}, button("Adicionar aqui", () => {
        select(node.id); setTab(1); q("#ribbon button")?.focus();
      }, {glyph: "plus"}));
      dropTarget(target, node.id, "inside");
      tile.append(target);
    }
  } else if (activeSurface !== "page") {
    tile.append(inputExample(node));
    if (node.help) tile.append(el("small", {class: "hint"}, node.help));
  } else if (node.kind === "text") {
    tile.append(plainEditor("p", node.text, "Texto de " + node.title, value => { node.text = value; },
      {class: "editable-body", "data-limit": "1200", "data-placeholder": "Clique para escrever"}));
  } else if (node.kind === "divider") {
    tile.append(el("hr"));
  } else if (node.kind === "image") {
    if (node.url) tile.append(el("img", {src: node.url, alt: node.title, class: "image"}));
    else tile.append(el("p", {class: "hint"}, "Selecione uma imagem nas propriedades."));
  } else if (node.kind === "button") {
    tile.append(el("a", {class: "preview-link", href: preview ? node.url : undefined}, node.title));
  }
  return tile;
}

function nativeDescription(id) {
  return {native_agenda: "Resumo dos próximos prazos", native_metrics: "Produtos · Processos · Prazos · Divergências",
    native_process_chart: "Distribuição por situação", native_deadline_list: "Agenda de vencimentos",
    native_portfolio: "Tabela de dispositivos e responsáveis",
    native_status_processes: "Petições e registros", native_status_requirements: "Exigências por produto",
    native_status_projects: "Entregas e responsáveis", native_status_activities: "Atividades em acompanhamento"}[id] || "";
}

function coreFields() {
  const config = data.modules[activeSurface];
  const form = scope();
  const identifiers = [...new Set([...form.order, ...Object.keys(config.core)])];
  if (!identifiers.length) return null;
  const grid = el("div", {class: "origin-grid"});
  for (const [index, key] of identifiers.entries()) {
    const label = form.titles[key] || config.core[key];
    const title = plainEditor("span", label, "Nome do campo " + label, value => {
      form.titles[key] = value;
    });
    const row = el("div", {class: "origin-field"}, title, el("input", {disabled: true, "aria-hidden": "true", placeholder: "Campo do sistema"}));
    if (!preview && config.reorder) {
      const move = offset => mutate(() => {
        const order = identifiers.slice();
        [order[index], order[index + offset]] = [order[index + offset], order[index]];
        form.order = order;
      });
      row.append(el("div", {class: "order-actions"}, button("Subir " + label, () => move(-1), {disabled: index === 0}),
        button("Descer " + label, () => move(1), {disabled: index === identifiers.length - 1})));
    }
    grid.append(row);
  }
  return el("section", {class: "system-fields"}, el("h3", {}, "Campos do sistema"), grid);
}

function renderSheet() {
  sheet.replaceChildren();
  sheet.classList.toggle("preview", preview);
  const values = state.values;
  if (activeSurface === "page") {
    const heading = el("header", {class: "canvas-heading", "data-color": values.color, "data-align": values.alignment},
      plainEditor("h1", values.title || data.labels.title, "Título da página", value => { values.title = value; }),
      plainEditor("p", values.subtitle || data.labels.subtitle, "Subtítulo da página", value => { values.subtitle = value; },
        {"data-limit": "350", "data-placeholder": "Clique para escrever o subtítulo"}));
    sheet.append(heading);
  } else {
    sheet.append(el("h1", {}, data.modules[activeSurface].label));
    const origin = coreFields();
    if (origin) sheet.append(origin);
  }
  const grid = el("div", {class: "grid main-grid"}, scope().nodes.map(renderNode));
  sheet.append(grid);
  if (!preview) {
    const drop = el("div", {class: "root-target"}, button("Adicionar elemento", () => {
      select(null); setTab(1); q("#ribbon button")?.focus();
    }, {glyph: "plus"}));
    dropTarget(drop, null, "inside");
    sheet.append(drop);
  }
  if (activeSurface === "page" && Object.keys(data.labels.sections).length && !preview) {
    const targets = el("details", {class: "system-sections"}, el("summary", {}, "Títulos dentro do módulo"));
    for (const [key, title] of Object.entries(data.labels.sections)) {
      targets.append(plainEditor("p", values.sections[key] || title, title,
        value => { values.sections[key] = value; }, {"data-limit": "350"}));
    }
    sheet.append(targets);
  }
}

function control(label, current, change, config = {}) {
  const {choices, multiline, type = "text", min, max, maxLength} = config;
  let field;
  if (choices) {
    field = el("select", {}, Object.entries(choices).map(([key, name]) =>
      el("option", {value: key, selected: String(current) === key}, name)));
  } else if (multiline) {
    field = el("textarea", {maxlength: maxLength}, current || "");
  } else {
    field = el("input", {type, value: type === "checkbox" ? "1" : current ?? "", checked: type === "checkbox" && current,
      min, max, maxlength: maxLength});
  }
  field.addEventListener("change", () => change(type === "checkbox" ? field.checked : type === "number" ? Number(field.value) : field.value));
  return el("label", {class: type === "checkbox" ? "check" : "property"}, el("span", {}, label), field);
}

function styleControls(node) {
  const current = {...baseStyle, ...node.style};
  const add = (key, label, options) => control(label, current[key], value => {
    mutate(() => { node.style = {...current, [key]: value}; });
  }, options);
  return [
    add("width", "Largura", {choices: {"33": "Uma de três colunas", "50": "Uma de duas colunas", "100": "Linha inteira"}, type: "number"}),
    add("height", "Altura mínima (px)", {type: "number", min: 0, max: 560}),
    add("gap", "Espaçamento interno (px)", {type: "number", min: 0, max: 40}),
    add("font", "Fonte", {choices: {interface: "Interface", serif: "Com serifa", mono: "Monoespaçada"}}),
    add("size", "Tamanho da fonte (0 ou 12 a 48 px)", {type: "number", min: 0, max: 48}),
    add("align", "Alinhamento", {choices: {left: "Esquerda", center: "Centro", right: "Direita"}}),
    add("color", "Cor do texto", {choices: colors}), add("background", "Fundo", {choices: colors}),
    add("bold", "Negrito", {type: "checkbox"}), add("border", "Exibir borda", {type: "checkbox"}),
  ];
}

function settings(node) {
  const edit = (key, label, options, convert = value => value) =>
    control(label, node[key], value => mutate(() => { node[key] = convert(value); }), options);
  const elements = [edit("title", "Título", {maxLength: 100})];
  if (node.id !== "native_core" && !lookup("native_core", node.children)) {
    elements.push(edit("hidden", "Ocultar na apresentação", {type: "checkbox"}));
  }
  if (activeSurface === "page") {
    if (node.kind === "text") elements.push(edit("text", "Texto", {multiline: true, maxLength: 1200}));
    if (node.kind === "button") elements.push(edit("url", "Endereço do botão", {maxLength: 1000}));
    if (node.kind === "image") {
      const input = el("input", {type: "file", accept: "image/png,image/jpeg,image/webp"});
      input.addEventListener("change", () => {
        const file = input.files[0];
        if (!file) return;
        if (file.size > 69_000 || !["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
          status("Selecione uma imagem PNG, JPEG ou WebP de até 69 KB.", true);
          return;
        }
        const reader = new FileReader();
        reader.onload = () => mutate(() => { node.url = reader.result; });
        reader.readAsDataURL(file);
      });
      elements.push(el("label", {class: "property"}, el("span", {}, "Imagem até 69 KB"), input));
    }
    return elements;
  }
  elements.push(edit("help", "Texto de ajuda", {multiline: true, maxLength: 350}));
  if (containers.has(node.kind)) return elements;
  elements.push(control("Tipo de preenchimento", node.kind, value => mutate(() => {
    node.kind = value;
    node.default = null;
    if (value === "reference" && !node.target) node.target = "products";
    if (value === "calculated" && !node.formula) node.formula = "0";
    if (["table", "multi", "choice"].includes(value) && !node.options.length) node.options = [value === "table" ? "Coluna" : "Opção"];
  }), {choices: data.types}),
  edit("active", "Campo ativo", {type: "checkbox"}),
  edit("required", "Obrigatório", {type: "checkbox"}),
  edit("locked", "Somente leitura", {type: "checkbox"}));
  if (["table", "multi", "choice"].includes(node.kind)) {
    elements.push(control(node.kind === "table" ? "Colunas, uma por linha" : "Opções, uma por linha", node.options.join("\n"),
      value => mutate(() => { node.options = value.split("\n").map(item => item.trim()).filter(Boolean); }), {multiline: true}));
  }
  if (node.kind === "reference") {
    const refs = Object.fromEntries(Object.entries(data.references).map(([key, meta]) => [key, meta.label]));
    elements.push(control("Cadastro de origem", node.target, value => mutate(() => {
      node.target = value; node.display = "label";
    }), {choices: refs}), edit("display", "Atributo exibido", {choices: data.references[node.target]?.displays}),
    el("p", {class: "hint"}, "O campo acompanha os valores do cadastro de origem. Se já houver vínculos, trocar de origem pode exigir um novo campo. O sistema valida os vínculos ao publicar."));
  } else if (node.kind === "calculated") {
    elements.push(edit("formula", "Fórmula", {maxLength: 300}),
      el("p", {class: "hint"}, "Use os identificadores dos campos numéricos e as operações +, −, × e ÷. Exemplo: c_1234abcd * 2."),
      el("code", {}, "Identificador: " + node.id));
  } else if (!["attachment", "table"].includes(node.kind)) {
    elements.push(control("Valor padrão", Array.isArray(node.default) ? node.default.join(" | ") : node.default,
      value => mutate(() => { node.default = value || null; }), {maxLength: 1000}));
  }
  if (node.kind === "number") elements.push(el("small", {class: "hint"}, "Identificador para fórmulas: " + node.id));
  return elements;
}

function renderInspector() {
  if (!state) return;
  details.replaceChildren();
  if (preview) {
    details.append(el("p", {class: "hint"}, "Prévia da estrutura. Os campos aparecem como exemplos, sem acesso aos registros."));
    return;
  }
  const target = at();
  if (!target) {
    if (activeSurface === "page") {
      const prefs = state.values;
      const pageSetting = (key, label, options) => control(label, prefs[key], value => mutate(() => { prefs[key] = value; }), options);
      details.append(el("div", {class: "eyebrow"}, "Apresentação da página"),
        pageSetting("menu", "Nome no menu", {maxLength: 64}),
        pageSetting("color", "Cor do título", {choices: {azul: "Azul-marinho", petroleo: "Azul-petróleo", grafite: "Grafite"}}),
        pageSetting("alignment", "Alinhamento do título", {choices: {left: "Esquerda", center: "Centro"}}),
        pageSetting("density", "Espaçamento do cabeçalho", {choices: {regular: "Padrão", compacta: "Compacto", ampla: "Amplo"}}),
        pageSetting("width", "Largura do cabeçalho", {choices: {normal: "Normal", narrow: "Reduzida"}}));
    }
    details.append(el("p", {class: "hint"}, "Clique em um elemento da página para ajustar suas propriedades."));
    return;
  }
  const {node} = target;
  const general = el("details", {open: tab !== 2 && tab !== 3}, el("summary", {}, "Elemento e dados"), settings(node));
  const visual = el("details", {open: tab === 2 || tab === 3}, el("summary", {}, "Aparência e dimensões"), styleControls(node));
  details.append(el("div", {class: "eyebrow"}, containers.has(node.kind) ? layoutNames[node.kind] :
    activeSurface === "page" ? layoutNames[node.kind] : data.types[node.kind]), general, visual);
}

function localCommand(node) {
  const input = el("input", {type: "text", "aria-label": "Comando de edição", maxlength: "240",
    placeholder: 'Renomeie para "Nova situação"'});
  const feedback = el("p", {role: "status", class: "hint"});
  const apply = () => {
    const command = input.value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
    const value = input.value.match(/["“]([^"”]+)["”]/)?.[1].trim();
    let edit;
    if (command.startsWith("renomeie") && value) edit = () => { node.title = value.slice(0, 100); };
    if (command.startsWith("torne opcional") || command.startsWith("torne obrigatorio")) edit = () => {
      node.required = command.startsWith("torne obrigatorio");
      node.required_if = null;
    };
    if (command.startsWith("nova opcao") && value && ["choice", "multi", "table"].includes(node.kind)) edit = () => {
      if (!node.options.some(option => option.toLowerCase() === value.toLowerCase())) node.options.push(value.slice(0, 140));
    };
    if (!edit) {
      feedback.textContent = 'Use “Torne opcional”, “Torne obrigatório”, “Renomeie para "novo nome"” ou “Nova opção "nome"”.';
      return;
    }
    dialog.close();
    mutate(edit);
  };
  input.addEventListener("keydown", event => { if (event.key === "Enter") { event.preventDefault(); apply(); } });
  openDialog("Comando local de edição", el("p", {}, "O comando atualiza o elemento selecionado no rascunho."),
    input, feedback, el("div", {class: "dialog-actions"}, button("Aplicar ao rascunho", apply, {className: "primary"})));
}

function requestMove() {
  const source = at();
  if (!source) return;
  const choices = [el("option", {value: ""}, "Final da página ou formulário")];
  const enumerate = (items, path = "") => {
    for (const node of items) {
      if (node.id === source.node.id || node.removed) continue;
      const label = path + node.title;
      if (containers.has(node.kind)) {
        choices.push(el("option", {value: "inside:" + node.id}, "Dentro de " + label));
        enumerate(node.children, label + " / ");
      }
      choices.push(el("option", {value: "before:" + node.id}, "Antes de " + label));
    }
  };
  enumerate(scope().nodes);
  const target = el("select", {"aria-label": "Destino"}, choices);
  openDialog("Mover " + source.node.title, target,
    el("div", {class: "dialog-actions"}, button("Mover", () => {
      dialog.close();
      const [mode, id] = target.value.split(":");
      place(source.node.id, id || null, mode);
    }, {className: "primary"})));
}

function requestRestore() {
  const removed = [];
  const collect = items => {
    for (const node of items) {
      if (node.removed) removed.push(node);
      else collect(node.children || []);
    }
  };
  collect(scope().nodes);
  const versions = el("div", {class: "version-list"}, data.history.map(version =>
    el("div", {class: "version"}, el("span", {}, "Versão " + version.revision + " · " + version.actor_name + " · " +
      version.changed_at), button("Restaurar versão " + version.revision, () => {
      openDialog("Restaurar versão " + version.revision, el("p", {},
        "A restauração publica uma nova versão com a configuração anterior. Os registros e a trilha de alterações permanecem."),
      el("div", {class: "dialog-actions"}, button("Restaurar e publicar", () => send("restore", version.revision), {className: "primary"})));
    }))));
  openDialog("Histórico e elementos removidos", el("h3", {}, "Elementos removidos nesta área"),
    removed.length ? el("ul", {}, removed.map(node => el("li", {},
      button("Recuperar " + node.title, () => {
        dialog.close();
        mutate(() => { node.removed = false; selected = node.id; });
      })))) : el("p", {}, "Nenhum elemento removido nesta área."),
    el("h3", {}, "Versões publicadas"), data.history.length ? versions : el("p", {}, "Ainda não há versões publicadas."));
}

function renderRibbon() {
  document.querySelectorAll("#tabs button").forEach((item, index) => item.setAttribute("aria-pressed", index === tab));
  const target = at();
  const node = target?.node;
  const fixed = !node || containsNative(node);
  const ribbon = q("#ribbon");
  let actions = [];
  if (tab === 0) actions = [
    button("Selecionar página", () => select(null)),
    button("Recortar", () => duplicate(true), {disabled: fixed}),
    button("Copiar", () => { clipboard = {node: copy(node), surface: activeSurface}; renderRibbon(); }, {disabled: fixed, glyph: "copy"}),
    button("Colar", paste, {disabled: clipboard?.surface !== activeSurface}),
    button("Duplicar", () => duplicate(), {disabled: fixed}),
    button("Excluir da página", () => askRemove(node), {disabled: !node || node.id === "native_core" || !!lookup("native_core", node.children), glyph: "remove"}),
    button("Desfazer", () => rewind(undo, redo), {disabled: !undo.length, glyph: "undo"}),
    button("Refazer", () => rewind(redo, undo), {disabled: !redo.length, glyph: "redo"}),
  ];
  if (tab === 1) {
    const kinds = activeSurface === "page"
      ? {heading: "Título", text: "Texto", group: "Quadro", section: "Seção", row: "Linha / Colunas", divider: "Divisória", image: "Imagem", button: "Botão"}
      : {text: "Campo", group: "Quadro", section: "Seção", table: "Tabela", choice: "Atributo", reference: "Referência", calculated: "Campo calculado"};
    actions = Object.entries(kinds).map(([kind, label]) => button(label, () => insert(kind), {glyph: "plus"}));
    if (activeSurface === "page" && Object.keys(state.forms).length) {
      actions.push(button("Campo de cadastro", () => { changeSurface(Object.keys(state.forms)[0]); insert("text"); }, {glyph: "plus"}));
    }
  }
  if (tab === 2) actions = [button("Propriedades de formatação", () => select(selected), {glyph: "gear"})];
  if (tab === 3) actions = [
    button("Mover para…", requestMove, {disabled: !node, glyph: "move"}),
    ...[100, 50, 33].map((width, index) => button(["Uma coluna", "Duas colunas", "Três colunas"][index],
      () => mutate(() => { node.style = {...node.style, width}; }), {disabled: !node})),
    button("Redimensionar", () => select(selected), {disabled: !node, glyph: "resize"}),
  ];
  if (tab === 4) actions = [
    button("Propriedades de dados", () => select(selected), {glyph: "gear"}),
    button("Comando local de edição", () => localCommand(node),
      {disabled: !node || activeSurface === "page" || containers.has(node.kind)}),
    ...Object.entries(data.modules).map(([key, meta]) => button(meta.label, () => changeSurface(key))),
  ];
  if (tab === 5) actions = [
    button(preview ? "Voltar à edição" : "Visualizar prévia", togglePreview, {glyph: "eye"}),
    button("Salvar rascunho", () => send("draft"), {disabled: preview || busy}),
    button("Publicar alterações", confirmPublish, {disabled: preview || busy, className: "primary"}),
    button("Restaurar versão", requestRestore, {disabled: preview || busy}),
    button("Sair do modo de edição", () => leave(navUrl)),
  ];
  ribbon.replaceChildren(...actions);
}

function setTab(index) {
  if (preview && index !== 5) return;
  tab = index;
  renderRibbon();
  renderInspector();
}

function changeSurface(surface) {
  activeSurface = surface;
  selected = null;
  redraw();
}

function redraw() {
  if (!state) return;
  if (selected && !lookup(selected)) selected = null;
  document.body.classList.toggle("previewing", preview);
  q("#publish-top").disabled = preview || busy;
  q("#surfaces").replaceChildren(...Object.entries({page: "Página", ...Object.fromEntries(Object.entries(data.modules).map(([key, meta]) =>
    [key, meta.label]))}).map(([key, label]) => {
      const toggle = button(label, () => changeSurface(key));
      toggle.setAttribute("aria-pressed", key === activeSurface);
      return toggle;
    }));
  renderSheet();
  renderInspector();
  renderRibbon();
}

function togglePreview() {
  preview = !preview;
  tab = 5;
  redraw();
  status(preview ? "Prévia da estrutura" : dirty ? "Alterações aguardando publicação" : "Modo de edição");
}

function openDialog(title, ...content) {
  q("#dialog-title").textContent = title;
  q("#dialog-content").replaceChildren(...content.filter(Boolean));
  if (!dialog.open) dialog.showModal();
}

function confirmPublish() {
  if (busy) return;
  openDialog("Publicar alterações", el("p", {}, "Usuários autorizados verão a nova estrutura. O sistema verifica os vínculos e os dados salvos antes de aplicar a mudança."),
    el("div", {class: "dialog-actions"}, button("Cancelar", () => dialog.close()),
      button("Confirmar publicação", () => send("publish"), {className: "primary"})));
}

async function send(action, version) {
  if (busy) return;
  if (inlineHost) inlineHost.blur();
  dialog.close();
  busy = true;
  renderRibbon();
  q("#publish-top").disabled = true;
  status("Validando e salvando…");
  try {
    const response = await fetch(url, {method: "POST", credentials: "same-origin", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({action, version, state})});
    const answer = await response.json();
    if (!response.ok) throw new Error(answer.error);
    data = answer;
    if (action !== "draft") {
      state = copy(data.active);
      undo.length = 0;
      redo.length = 0;
    }
    dirty = false;
    status(action === "draft" ? "Rascunho privado salvo" : "Versão " + state.revision + " publicada");
  } catch (error) {
    status(error.message || "Falha ao salvar. Tente novamente.", true);
  } finally {
    busy = false;
    redraw();
  }
}

function leave(destination) {
  if (!dirty || confirm("Há alterações sem salvar. Deseja sair mesmo assim?")) {
    dirty = false;
    location.assign(destination);
  }
}

async function boot() {
  q("#return").href = q("#exit").href = navUrl;
  for (const name of ["return", "exit"]) q("#" + name).addEventListener("click", event => {
    event.preventDefault();
    leave(navUrl);
  });
  q("#close-inspector").addEventListener("click", () => document.body.classList.remove("inspecting"));
  q("#close-dialog").addEventListener("click", () => dialog.close());
  q("#publish-top").addEventListener("click", confirmPublish);
  q("#publish-top").disabled = true;
  try {
    const response = await fetch(url, {credentials: "same-origin"});
    data = await response.json();
    if (!response.ok) throw new Error(data.error);
    state = copy(data.draft && data.draft.revision === data.active.revision &&
      Object.entries(data.active.forms).every(([module, layout]) => data.draft.forms[module]?.revision === layout.revision)
      ? data.draft : data.active);
    q("#page").replaceChildren(...Object.entries(data.pages).map(([key, name]) =>
      el("option", {value: key, selected: key === page}, name)));
    q("#page").addEventListener("change", event => {
      const target = event.target.value;
      event.target.value = page;
      leave(editorUrl(target));
    });
    q("#tabs").replaceChildren(...tabNames.map((name, index) => button(name, () => setTab(index))));
    status(data.draft && state.revision === data.draft.revision ? "Rascunho privado recuperado" :
      state.revision ? "Versão publicada " + state.revision : "Estrutura original");
    redraw();
  } catch (error) {
    status(error.message || "Não foi possível abrir o editor.", true);
  }
}

window.addEventListener("beforeunload", event => {
  if (dirty) { event.preventDefault(); event.returnValue = ""; }
});
document.addEventListener("keydown", event => {
  if (preview || !state || !(event.ctrlKey || event.metaKey) || event.target.closest("input, textarea, select, [contenteditable]")) return;
  const key = event.key.toLowerCase();
  if (key === "z" || key === "y") {
    event.preventDefault();
    if (event.shiftKey || key === "y") rewind(redo, undo);
    else rewind(undo, redo);
  }
});
boot();
