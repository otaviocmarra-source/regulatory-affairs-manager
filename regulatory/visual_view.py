"""Render published presentation using the same native operational controls."""
import streamlit as st

from regulatory import ui, visual_config

PALETTE = {"default": "inherit", "azul": "#173957", "petroleo": "#086a62", "grafite": "#344254", "branco": "#ffffff"}
BACKGROUNDS = PALETTE | {"default": "transparent", "azul": "#eaf2fc", "petroleo": "#e4f5f1", "grafite": "#edf0f4"}
FONTS = {"interface": "inherit", "serif": "Georgia,serif", "mono": "monospace"}


def presentation(properties):
    style = visual_config.EMPTY_STYLE | properties
    return (f'text-align:{style["align"]};color:{PALETTE[style["color"]]};background:{BACKGROUNDS[style["background"]]};'
            f'min-height:{style["height"]}px;padding:{style["gap"]}px;'
            f'font-family:{FONTS[style["font"]]};font-weight:{"700" if style["bold"] else "inherit"};'
            f'font-size:{str(style["size"]) + "px" if style["size"] else "inherit"};'
            f'border:{"1px solid #d3dce5" if style["border"] else "0"}')


def sections(nodes, *, include_inactive=False):
    visible = [node for node in nodes if include_inactive or not (node["hidden"] or node["removed"])]
    row, used = [], 0
    for node in visible:
        width = node["style"].get("width", 100)
        if used + width > 100:
            yield row
            row, used = [], 0
        row.append(node)
        used += width
    if row:
        yield row


def content(node):
    title, value, url = (ui.h(node.get(key, "")) for key in ("title", "text", "url"))
    match node["kind"]:
        case "section" | "group" | "heading":
            return f'<h3>{title}</h3>'
        case "text":
            return f'<p class="ram-visual-text">{value or title}</p>'
        case "divider":
            return '<hr>'
        case "image":
            return f'<img class="ram-visual-image" src="{url}" alt="{title}">' if url else ""
        case "button":
            return f'<a href="{url}" class="ram-textlink" rel="noopener">{title}</a>' if url else ""
        case _:
            return ""


def dashboard_markup(nodes, callbacks):
    def render(items):
        output = []
        for row in sections(items):
            columns = []
            for node in row:
                style = node["style"]
                inner = (callbacks[node["id"]](node["title"]) if node["kind"] == "native"
                         else content(node) + render(node["children"]))
                properties = presentation(({"gap": 0} | style) if node["kind"] == "native" else style)
                columns.append(f'<div class="ram-visual-cell" style="flex:0 1 {style.get("width", 100)}%;{properties}">{inner}</div>')
            output.append('<div class="ram-visual-row">' + "".join(columns) + '</div>')
        return "".join(output)
    return render(nodes)


def live_widgets(nodes, widgets):
    for row in sections(nodes):
        widths = [entry["style"].get("width", 100) for entry in row]
        if sum(widths) < 100:
            widths.append(100 - sum(widths))
        columns = st.columns(widths) if len(widths) > 1 else (st.container(),)
        for target, node in zip(columns, row):
            with target:
                if node["kind"] == "native":
                    widgets[node["id"]](node)
                else:
                    tag = content(node)
                    if tag:
                        ui.render_html(f'<div class="ram-visual-box" style="{presentation(node["style"])}">{tag}</div>')
                    if node["children"]:
                        live_widgets(node["children"], widgets)


def page(route, action):
    nodes = ui.PAGE_NAMES.get().get(route, {}).get("visual", {}).get("nodes")
    if nodes is None or route in visual_config.PANELS:
        action()
        return

    def core(node):
        if node["title"] != "Ferramentas e dados do módulo":
            ui.render_html(f'<h2 class="ram-visual-box" style="{presentation(node["style"])}">{ui.h(node["title"])}</h2>')
        action()

    live_widgets(nodes, {"native_core": core})


def form_tree(items):
    """Convert the stored sequence into visual containers and field rows."""
    nodes, by_id = [], {}
    for item in items:
        if item.get("concealed"):
            continue
        node = item | {"children": []}
        node["style"] = visual_config.EMPTY_STYLE | item.get("canvas_style", {"width": item.get("width", 100)})
        node["hidden"], node["removed"] = False, False
        parent = by_id.get(item.get("canvas_parent"))
        (parent["children"] if parent else nodes).append(node)
        by_id[item["id"]] = node
    return nodes
