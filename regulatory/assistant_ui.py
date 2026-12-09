import json

import streamlit as st

from regulatory import ai, assistant_agent as agent, assistant_provider as provider
from regulatory import auth, budget, db, documents, form_config as forms, forms_ui, lifecycle, ui
from regulatory import siwc_controls, siwc_plan


def connection(user):
    st.subheader("Provedores do assistente no site")
    st.caption("O modo local prepara e executa operações autorizadas sem enviar dados a um provedor.")
    if not budget.inference_allowed():
        st.info(budget.BLOCKED)
        return
    if not user.can_admin:
        return
    settings = provider.get()
    st.markdown("**OpenAI API** — " + ("Credencial cadastrada" if settings.secret else "Aguardando configuração"))
    with st.form("assistant_openai_config", clear_on_submit=True):
        model = st.selectbox("Modelo OpenAI", provider.MODELS, index=provider.MODELS.index(settings.model))
        key = st.text_input("Chave da OpenAI API", type="password", max_chars=250)
        left, right = st.columns(2)
        daily = left.number_input("Chamadas por dia", min_value=1, max_value=30, value=settings.daily)
        monthly = right.number_input("Chamadas por mês", min_value=1, max_value=300, value=settings.monthly)
        consent = st.checkbox("Autorizo cadastrar a credencial para chamadas com conteúdo fictício e custos do meu projeto")
        remove = st.checkbox("Desconectar e apagar a credencial armazenada")
        saved = st.form_submit_button("Salvar conexão OpenAI", type="primary")
    if saved:
        try:
            if not consent and not remove:
                raise ValueError("Confirme a autorização antes de salvar esta conexão.")
            provider.save(user, model, int(daily), int(monthly), key.strip(), remove)
        except ValueError as error:
            st.error(str(error))
        else:
            ui.flash("Conexão OpenAI atualizada.")
    if settings.secret and st.button("Testar conexão OpenAI", key="assistant_openai_test"):
        try:
            with st.spinner("Consultando o catálogo de modelos da OpenAI…"):
                available = provider.test_connection(user)
        except ValueError as error:
            st.error(str(error))
        else:
            st.success(f"Credencial validada para {available}. Nenhuma geração foi solicitada.")
    st.link_button("Criar ou gerenciar chave oficial da OpenAI", "https://platform.openai.com/api-keys")
    st.link_button("Consultar preços da OpenAI API", "https://openai.com/api/pricing/")
    if not auth.production_mode():
        st.link_button("Configurar Gemini para demonstração", "?pagina=ia")


def preview(proposal, user):
    ident = proposal["id"]
    label, module, labels = agent.OPERATIONS[proposal["operation"]]
    data = json.loads(proposal["data_json"])
    baseline = json.loads(proposal["baseline_json"])
    title = f'{label} · {proposal["state"]}'
    with st.expander(title, expanded=proposal["state"] != "Cancelada"):
        st.caption(f'Interpretação: {proposal["provider"]} · Proposta {ident}')
        st.text("Módulo afetado — " + forms.MODULES.get(baseline.get("module"), "Configurações do Sistema"))
        if previous := baseline.get("previous"):
            st.text("Situação atual — " + previous["status"])
        if proposal["state"] != "Pendente":
            st.text(proposal["outcome"])
            if proposal["record_url"]:
                st.link_button("Abrir módulo atualizado", proposal["record_url"])
            return
        edit = st.checkbox("Editar proposta", key=f"assistant_edit_{ident}")
        with st.form(f"assistant_decision_{ident}"):
            if edit:
                entries = {}
                for key, name in labels.items():
                    value = data.get(key, "")
                    if key == "module":
                        modules = list(forms.MODULES)
                        current = agent.module_name(value)
                        chosen = st.selectbox(name, modules, index=modules.index(current) if current in modules else None,
                                              format_func=forms.MODULES.get)
                        entries[key] = chosen or ""
                    elif key == "type":
                        allowed = list(forms.TYPES)
                        entries[key] = st.selectbox(name, allowed, index=allowed.index(value) if value in allowed else 0,
                                                    format_func=forms.TYPES.get)
                    else:
                        entries[key] = st.text_input(name, value=value, max_chars=500, key=f"assistant_data_{ident}_{key}").strip()
            else:
                st.dataframe([{"Campo": name, "Valor proposto": data.get(key) or "A preencher"} for key, name in labels.items()],
                             hide_index=True, width="stretch")
                entries = {}
            if module in forms.MODULES and proposal["operation"] != "atualizar_processo":
                layout = forms.structure(module)
                custom = forms_ui.render(module, layout, forms.Values(0, {}, {}), f"assistant_custom_{ident}_{int(edit)}",
                                         read_only=not edit, proposed=data.get("custom", {}))
                if edit:
                    entries["custom"] = custom.fields
            left, right = st.columns(2)
            confirmed = left.form_submit_button("Confirmar", type="primary")
            cancelled = right.form_submit_button("Cancelar")
        if confirmed or cancelled:
            try:
                agent.decide(user, ident, confirmed, entries)
            except ValueError as error:
                st.error(str(error))
            except db.INTEGRITY_ERRORS:
                st.error("O banco recusou a operação. Confira duplicidades e vínculos antes de confirmar.")
            else:
                ui.flash("Alteração confirmada e gravada." if confirmed else "Proposta cancelada.")


def page(user):
    ui.heading("Assistente Regulatório IA", "Consulte informações e confirme propostas antes de gravar alterações.")
    if user is None:
        st.info("Entre com uma conta individual para usar o assistente.")
        return
    context = st.query_params.get("origem")
    if context in ui.NAV:
        st.caption("Página de origem — " + ui.NAV[context][0])
    existing = db.rows("SELECT id, title FROM assistant_conversations WHERE account_id = ? ORDER BY id DESC", (user.id,))
    with st.container():
        left, right = st.columns([3, 1])
        if right.button("Nova conversa", key="assistant_new"):
            ident = agent.start(user)
            st.query_params["conversa"] = str(ident)
            st.session_state.pop("assistant_current_conversation", None)
            st.rerun()
        preferred = st.query_params.get("conversa", "")
        selected = next((row["id"] for row in existing if str(row["id"]) == preferred), None)

        def remember():
            st.query_params["conversa"] = str(st.session_state["assistant_current_conversation"])

        options = {row["id"]: f'{row["title"]} · {row["id"]}' for row in existing}
        current = left.selectbox("Conversas", options, index=list(options).index(selected) if selected else (0 if options else None),
                                 key="assistant_current_conversation", format_func=options.get, on_change=remember)
    providers = ["Modo local"]
    if siwc_controls.available(user):
        providers.insert(0, "Assinatura ChatGPT")
    if budget.inference_allowed() and provider.get().secret:
        providers.append("OpenAI API")
    selection = st.selectbox("Provedor", providers) if len(providers) > 1 else providers[0]
    model = None
    if selection == "OpenAI API":
        st.caption("Modelo configurado — " + provider.get().model)
        consent = st.checkbox("A entrada de texto é fictícia e autorizo esta chamada à OpenAI, que pode gerar custo no meu projeto.")
    elif selection == "Assinatura ChatGPT":
        model = siwc_controls.model_picker(user, "assistant")
        consent = st.checkbox("O texto é fictício e autorizo o envio ao ChatGPT com meu plano.")
    else:
        consent = False
        st.info("Modo local · R$ 0,00 em IA · Sem envio a provedores externos")
        with st.expander("Exemplos de comandos locais"):
            st.text('Cadastre uma exigência chamada "Resposta técnica"\nNúmero do processo: 25351.123456/2026-01\nPrazo: 31/12/2026')
            st.text('Crie um campo de referência chamado "Fabricante secundário"\nMódulo: Produtos\nCadastro de origem: Fabricantes')
            st.caption("Você pode copiar um exemplo ou informar o comando e completar os dados na proposta antes de confirmar.")
    if current:
        messages, proposals = agent.conversation_messages(user, current)
        for message in messages:
            with st.chat_message(message["role"]):
                st.text(message["content"])
        for proposal in proposals:
            preview(proposal, user)
    files_allowed = not auth.production_mode() or lifecycle.company_uploads_authorized()
    if files_allowed:
        synthetic = st.checkbox("Os anexos são arquivos fictícios de teste", key="assistant_files_synthetic")
    prompt = st.chat_input("Digite um comando ou cole o texto de uma consulta", max_chars=10000, accept_file="multiple" if files_allowed else False,
                           file_type=[ext[1:] for ext in documents.MIME] if files_allowed else None, max_upload_size=8)
    if prompt:
        command = (prompt.text if files_allowed else prompt).strip()
        files = prompt.files if files_allowed else []
        if not command:
            st.info("Descreva a operação desejada junto com o anexo.")
            return
        try:
            if len(files) > 4:
                raise ValueError("Selecione até quatro arquivos por mensagem.")
            extracted = []
            for file in files:
                lifecycle.validate_upload(synthetic)
                result = documents.extract(file.name, file.getvalue())
                extracted.extend(location.text for location in result.locations)
            if selection != "Modo local" and (not consent or files):
                raise ValueError("Confirme a autorização para texto fictício. Use o modo local para anexos.")
            if selection == "Assinatura ChatGPT" and not model:
                raise ValueError("Consulte e selecione um modelo da sua assinatura primeiro.")
            external = None
            if selection == "OpenAI API":
                external = provider.interpret(user, command, agent.choices())
            elif selection == "Assinatura ChatGPT":
                external = siwc_plan.interpret(user, model, command, agent.choices(), consent=consent)
            if current is None:
                current = agent.start(user)
                st.query_params["conversa"] = str(current)
                st.session_state.pop("assistant_current_conversation", None)
            agent.ask(user, current, command, "\n".join(extracted)[:50000], external)
        except ValueError as error:
            st.error(str(error))
        else:
            st.rerun()


def audit():
    records = db.rows("""SELECT a.username, e.conversation_id, e.proposal_id, e.operation, e.outcome, e.provider, e.recorded_at
                         FROM assistant_audit e JOIN accounts a ON a.id = e.account_id ORDER BY e.id DESC LIMIT 60""")
    ui.table(records, {"username": "Usuário", "recorded_at": "Data", "operation": "Operação", "proposal_id": "Proposta",
                       "provider": "Provedor", "outcome": "Resultado"}, "Nenhuma operação do assistente registrada.")
