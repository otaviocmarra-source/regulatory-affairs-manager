"""Ícones de interface em SVG, sem dependência de fonte."""
from urllib.parse import quote

SVG_PATHS = {
    "space_dashboard": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16m0-9h12"/>',
    "grid_view": '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    "inventory_2": '<rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v11a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8m-9 4h4"/>',
    "account_balance": '<path d="M3 9h18l-9-5-9 5Zm1 11h16M6 11v6m6-6v6m6-6v6"/>',
    "assignment": '<rect x="5" y="5" width="14" height="16" rx="2"/><rect x="9" y="3" width="6" height="4" rx="1"/><path d="M9 11h6m-6 4h6"/>',
    "checklist": '<path d="m3 6 2 2 4-4m3 3h8M3 13l2 2 4-4m3 3h8m-8 6h8"/>',
    "folder_open": '<path d="M3 19V5h7l2 3h8v3m-17 8 3-8h16l-3 8H3Z"/>',
    "compare_arrows": '<path d="M3 8h17m-4-4 4 4-4 4M21 16H4m4-4-4 4 4 4"/>',
    "fact_check": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9h4m-4 5h4m3-1 2 2 3-4"/>',
    "qr_code_2": '<path d="M3 3h7v7H3zm11 0h7v7h-7zM3 14h7v7H3zm11 0v7m3-7h4v3m-4 1v3h4"/>',
    "event_available": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18m-13 5 3 3 5-5"/>',
    "event_upcoming": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18m-10 3v3h3"/>',
    "calendar_month": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18m-14 4h2m3 0h2m3 0h1m-11 3h2m3 0h2"/>',
    "mail": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>',
    "verified": '<path d="m12 3 3 2 4 .5.5 4 2 2.5-2 3-.5 4-4 .4-3 1.6-3-1.6-4-.4-.5-4-2-3 2-2.5L5 5.5 9 5l3-2Z"/><path d="m8 12 3 3 5-5"/>',
    "menu_book": '<path d="M12 6c-3-2-6-2-9-1v14c3-1 6-1 9 1 3-2 6-2 9-1V5c-3-1-6-1-9 1Zm0 0v14"/>',
    "download": '<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>',
    "school": '<path d="m2 9 10-5 10 5-10 5L2 9Zm4 2v5c3 3 9 3 12 0v-5m4-2v7"/>',
    "person": '<circle cx="12" cy="8" r="4"/><path d="M4 21v-2a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v2"/>',
    "admin_panel_settings": '<path d="M12 2 4 5v6c0 5 3 8 8 11 5-3 8-6 8-11V5l-8-3Z"/><circle cx="12" cy="9" r="2"/><path d="M8 16c0-4 8-4 8 0"/>',
    "database": '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/>',
    "smart_toy": '<rect x="4" y="7" width="16" height="13" rx="3"/><path d="M12 3v4M1 12v4m22-4v4m-14-3v1m6-1v1m-5 3h4"/>',
    "logout": '<path d="M11 4H5a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h6m2-8h8m-4-4 4 4-4 4"/>',
    "health_and_safety": '<path d="M12 2 4 5v6c0 5 3 8 8 11 5-3 8-6 8-11V5l-8-3Z"/><path d="M12 7v9m-4-4h8"/>',
    "policy": '<path d="M12 2 4 5v6c0 5 3 8 8 11 5-3 8-6 8-11V5l-8-3Zm0 5v5m0 4h.01"/>',
    "arrow_forward": '<path d="M4 12h15m-6-6 6 6-6 6"/>',
    "menu": '<path d="M4 6h16M4 12h16M4 18h16"/>',
    "edit": '<path d="m4 16 12-12 4 4-12 12H4zm10-10 4 4M4 20l4-1"/>',
    "close": '<path d="m6 6 12 12M18 6 6 18"/>',
}


def icon(name):
    return f'<span class="ram-icon ram-icon-{name}" aria-hidden="true"></span>'


def svg_url(name):
    markup = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"'
        ' fill="none" stroke="black" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
        f'{SVG_PATHS[name]}</svg>'
    )
    return f'url("data:image/svg+xml,{quote(markup, safe="")}")'


def navigation_styles(nav):
    rules = [f'.ram-icon-{name} {{--ram-nav-icon:{svg_url(name)};}}' for name in SVG_PATHS]
    for route, (_, name) in nav.items():
        rules.append(f'.st-key-nav_{route} button {{--ram-nav-icon:{svg_url(name)};}}')
    rules.append(f'[data-testid="stExpandSidebarButton"] {{--ram-nav-icon:{svg_url("menu")};}}')
    rules.append(f'[data-testid="stSidebarCollapseButton"] button {{--ram-nav-icon:{svg_url("close")};}}')
    return "\n".join(rules)
