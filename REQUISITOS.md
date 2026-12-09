# Matriz de requisitos do Regulatory Affairs Manager

| Requisito | Situação no código |
|---|---|
| Orçamento de R$ 0,00 | Inferência externa e ativação de provedores por chave bloqueadas no servidor. Modo local com leitura, propostas e trilha de auditoria. |
| Sign in with ChatGPT | OAuth oficial para identidade e vínculo com conta existente. Aguardando Client ID habilitado. |
| ChatGPT Plus no site hospedado | Aguardando aprovação específica e controle de franquia sem cobrança que possa ser verificado pelo servidor. |
| Plugin MCP `@regulatory` | Consultas de produtos, prazos e estrutura dos formulários, conforme permissões. Gravações são propostas no assistente interno e dependem de aprovação. |
| Assistente local | Propostas para produtos, fabricantes, processos, exigências, projetos, atividades, eventos, certificações, referências legais e personalização de campos. |
| Painel de Supervisor | Área administrativa com acesso ao editor na página, cadastros mestres, diagnóstico de configuração, acessos e histórico. |
| Modo Supervisor — Editar Sistema | Edição direta pelo lápis em títulos, seções mapeadas, rótulos e campos personalizados. A barra oferece edição, formatação, inserção, movimentação, referências, desfazer, refazer, prévia, rascunho, publicação e restauração. Formulários preservam identificadores e rejeitam mudanças incompatíveis. |
| Movimentação e vínculos no editor | Reordena campos adicionais e campos de origem dos formulários compartilhados. As fichas com grupos técnicos fixos preservam esses grupos. Referências exibem dados atuais das origens e protegem vínculos já gravados. |
| Regras de preenchimento | Campos adicionais com visibilidade, valor padrão, somente leitura, obrigatoriedade e condição. Obrigatoriedade do número ANVISA configurável por situação ou classe; identificadores e vínculos essenciais continuam protegidos. |
| Cadastro inteligente ANVISA | Extração local por rótulos, correspondência de fabricante e detentor, edição, inclusão de atributos e rascunho privado. |
| Calendário regulatório, prazos, projetos e gestão documental | Módulos existentes preservados. |
| Revisão documental e comunicação com fabricantes | Revisão rastreável e rascunhos locais existentes. Provedores de inferência pagos ou com franquia de cobrança incerta ficam bloqueados. |
| Status Report | Visão de processos, exigências, projetos e atividades por produto, com exportação. A coleta de situação e filas na fonte requer validação própria. |
| Radar Regulatório, Jornal ANVISA e monitoramento DOU/GEMAT | Requisitos mantidos. Validação da coleta automática e da publicação periódica em aberto. |
| Segurança, auditoria e treinamento | Acesso por perfis, auditoria, documentos históricos e Central de Ajuda preservados. |
| Hospedagem e persistência | Serviço Render e banco Neon existentes. Testes de escrita com informações fictícias ficam fora da base de produção. |

**Evidências de interface.** Capturas feitas com dados fictícios em base isolada do ambiente
principal. [Editor visual](docs/evidencias/editor-estrutura.png) e [Painel de Supervisor](docs/evidencias/painel-supervisor.png).

**Validação do Modo Supervisor.** [Edição pelo lápis](docs/evidencias/edicao-direta.png) e
[arraste do formulário](docs/evidencias/movimentacao.png) no Chromium, com base fictícia
isolada. A validação da interface publicada depende da implantação no Render.
