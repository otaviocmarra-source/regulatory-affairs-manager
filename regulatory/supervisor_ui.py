"""Administrator hub and actionable configuration checks."""
from urllib.parse import urlencode

import streamlit as st

from regulatory import auth, budget, chatgpt_mcp, db, form_config, page_config, siwc, ui


def diagnostics():
    findings = []
    with db.connect() as con:
        for module, name in form_config.MODULES.items():
            layout = form_config.load_from(con, module)
            seen = set()
            for item in layout.items:
                if not item["active"]:
                    continue
                category = item["kind"]
                title = item["title"]
                norm = title.casefold()
                required = item["required"] or item.get("required_if")
                cause = ""
                if category not in {*form_config.TYPES, *form_config.LAYOUTS}:
                    cause = "Tipo de campo desconhecido. Restaure uma versão válida."
                elif category in {"choice", "multi", "table"} and not item["options"]:
                    cause = "Lista ou tabela vazia. Cadastre ao menos uma opção ou coluna."
                elif category == "reference" and item["target"] not in form_config.REFERENCES:
                    cause = "Origem da referência inválida. Selecione o cadastro de origem."
                elif category == "reference" and required and not form_config.linked_records(con, item["target"], None):
                    target = form_config.REFERENCES[item["target"]][0]
                    cause = f"Referência obrigatória sem registros em {target}. Cadastre um registro de origem ou altere a regra."
                elif item.get("locked") and required and form_config.blank(item["default"]):
                    cause = "Campo somente leitura sem valor padrão. Defina um padrão ou permita a edição."
                elif norm in seen and category not in form_config.LAYOUTS:
                    cause = "Título duplicado. Renomeie um dos campos."
                if category not in form_config.LAYOUTS:
                    seen.add(norm)
                if cause:
                    findings.append({"module": name, "field": title, "cause": cause})
            for obsolete in layout.titles.keys() - form_config.BUILTINS[module]:
                findings.append({"module": name, "field": obsolete, "cause": "Identificador sem campo de origem. Restaure uma versão compatível."})
        for table, source, label in (("manufacturers", "Produtos", "Fabricante legal"), ("processes", "Exigências", "Processo"),
                                     ("products", "Projetos e processos", "Produto"), ("projects", "Atividades", "Projeto")):
            if not con.execute(f"""SELECT 1 FROM {table} t WHERE NOT EXISTS
                                     (SELECT 1 FROM removed_records r WHERE r.entity=? AND r.record_id=t.id) LIMIT 1""", (table,)).fetchone():
                findings.append({"module": source, "field": label, "cause": "O cadastro de origem está vazio. Use o atalho do formulário ou salve um rascunho onde disponível."})
    return findings


def page(user):
    with db.connect() as con:
        auth.validate_admin(con, user)
    ui.heading("Painel de Supervisor", "Personalize páginas, revise bloqueios de cadastro e gerencie a administração da plataforma.")
    editor, issues, access, history = st.tabs(["Editor visual e formulários", "Diagnóstico do Sistema", "Acessos e integrações", "Histórico de alterações"])
    with editor:
        routes = tuple(route for route in ui.NAV if route != "supervisor")
        route = st.selectbox("Página para editar", routes, format_func=ui.page_name)
        st.link_button("Abrir editor na página", "?" + urlencode({"pagina": route, "editar": "1"}), type="primary")
        st.caption("O editor reúne títulos, menu, campos, atributos, quadros, tabelas, referências, opções e obrigatoriedade dos formulários disponíveis.")
        st.link_button("Atributos ANVISA e cadastros mestres", "?pagina=configuracoes&settings_tabs=Gest%C3%A3o+de+Atributos+e+Cadastros+Mestres")
        st.link_button("Editar com o Assistente Regulatório", "?pagina=assistente&origem=supervisor")
    with issues:
        ui.table(diagnostics(), {"module": "Módulo", "field": "Campo", "cause": "Causa e ação sugerida"},
                 "Nenhum bloqueio conhecido nas estruturas publicadas.")
        st.write("Permissão da sessão · Administrador confirmada no banco")
        st.write("Integração MCP · " + ("Disponível" if chatgpt_mcp.enabled() else "Aguardando configuração"))
        st.write("Sign in with ChatGPT · " + ("Cliente configurado" if siwc.client() else "Aguardando Client ID habilitado"))
        if not budget.inference_allowed():
            st.caption(budget.BLOCKED)
        st.link_button("Abrir cadastro inteligente ANVISA", "?pagina=produtos&product_tabs=Produtos")
    with access:
        for label, path in (("Usuários e permissões", "acessos"), ("Configuração de IA", "ia"), ("Conectar ChatGPT", "chatgpt"),
                            ("Configurações gerais", "configuracoes"), ("Administração de dados", "dados")):
            st.link_button(label, "?pagina=" + path)
    with history:
        pages = db.rows("SELECT route, revision, actor_name, changed_at, restored_from FROM page_versions ORDER BY changed_at DESC LIMIT 60")
        for entry in pages:
            entry["route"] = ui.page_name(entry["route"]) if entry["route"] in ui.NAV else entry["route"]
        ui.table(pages, {"route": "Página", "revision": "Versão", "actor_name": "Responsável", "changed_at": "Data", "restored_from": "Restaurada de"})
        forms = db.rows("SELECT module, revision, actor, changed_at, restored_from FROM form_versions ORDER BY changed_at DESC LIMIT 60")
        for entry in forms:
            entry["module"] = form_config.MODULES.get(entry["module"], entry["module"])
        ui.table(forms, {"module": "Formulário", "revision": "Versão", "actor": "Responsável", "changed_at": "Data", "restored_from": "Restaurada de"})
