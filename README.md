# Regulatory Affairs Manager

Sistema em português para organizar processos regulatórios de dispositivos médicos classes III e IV no Brasil. A demonstração usa fabricantes, produtos e documentos fictícios.

## Usar no navegador

O ambiente de demonstração no Codex usa SQLite e fica disponível enquanto a prévia estiver ativa. A implantação compartilhada começa vazia e usa Render, PostgreSQL no Neon e contas individuais. O administrador registra a autorização da empresa antes do upload de documentos reais. Cada usuário recebe um perfil e acesso aos produtos atribuídos pelo administrador. A sessão é preservada ao atualizar a página. Selecione **Manter conectado** em um navegador de confiança para reabrir o aplicativo durante a validade da sessão. A sessão expira após 30 minutos de inatividade ou 8 horas de duração.

| Perfil | Acesso |
| --- | --- |
| Administrador | Produtos, configurações, contas, revisão, CBPF, legislação e IA |
| Editor | Cadastros, documentos, dossiês e comunicações dos produtos atribuídos |
| Revisor | Análises, decisões documentais, revisões de rotulagem e respostas de fabricantes |
| Consulta | Consulta e exportação do escopo autorizado |

Comece em **Produtos e fabricantes**. Em **Documentos**, use o lote para arquivos novos ou abra o cadastro de um documento para adicionar versões. **Dossiês e checklist** fornece os seis capítulos do Anexo II da RDC 751/2022. Os resultados da revisão técnica ficam em **Histórico e apontamentos**. Use **Comunicação com Fabricantes** para consolidar solicitações, guardar rascunhos e registrar respostas. Abra **Central de Ajuda e Treinamento** para assistir aos vídeos no próprio aplicativo. A confirmação do atendimento e a decisão final ficam com o analista.

## Duplo clique no Windows

Extraia o pacote para uma pasta gravável e abra **Iniciar no Windows.bat**. O Python 3.12 precisa estar instalado. Na primeira abertura, o aplicativo usa a internet para preparar as dependências em uma pasta própria e abre o navegador. Mantenha a janela do aplicativo aberta durante o uso. O arquivo **Iniciar base vazia no Windows.bat** cria uma segunda base, com as referências legislativas e sem os cadastros fictícios. Os dois arquivos SQLite ficam em `dados`.

## Revisão local e Gemini

- A leitura local aceita PDF, Word DOCX, Excel XLSX/XLS e imagens PNG, JPEG, WebP e TIFF. Tesseract com pacotes `por`, `eng` e `kor` é parte da imagem de hospedagem. Em instalações locais, o OCR depende do Tesseract disponível no sistema. O leitor preserva páginas, seções e endereços de células, com avisos sobre o que ficou ilegível. Para Word binário, salve o documento como DOCX.
- A comparação local identifica rótulos explícitos e diferenças textuais. Texto corrido, sinônimos, equivalência clínica, conteúdo gráfico e traduções completas requerem verificação humana ou revisão assistida. A análise de uma imagem por OCR gera transcrição sujeita a conferência.
- O Gemini é opcional na demonstração e fica desativado na instalação. A versão compartilhada usa o motor local para documentos reais. A administração seleciona um modelo da faixa gratuita, cadastra uma chave de um projeto sem faturamento e controla limites por dia, mês, caracteres e tamanho de mídia. A criptografia de credenciais usa `RAM_AI_MASTER_KEY` no servidor. A arquitetura usa uma interface de provedor para adicionar outros modelos.
- O Google pode usar entradas e respostas da faixa gratuita para aprimoramento, incluindo revisão humana. A integração limita o provedor externo a testes fictícios autorizados individualmente. Documentos reais, dados pessoais e informações confidenciais devem ficar no processamento local. Modelos, cotas e preços podem mudar. Nenhuma assinatura paga faz parte da instalação.
- O Gemini recebe trechos extraídos de Word e Excel e pode receber PDF ou imagem compatível para revisão visual. Citações documentais são aceitas somente quando o trecho e a localização existem na extração. Observações de gráficos sem citação verificável requerem conferência. Divida documentos longos quando a seleção atingir o limite configurado. O sistema não emite declarações automáticas de conformidade.
- O módulo de comunicação gera rascunhos e registros. O usuário escolhe o canal e faz o envio. O modelo local traduz a estrutura fixa da mensagem. A tradução livre e a interpretação assistida de respostas dependem do provedor habilitado e autorizado.

Fontes do Gemini: [Faixa gratuita e valores](https://ai.google.dev/gemini-api/docs/pricing) e [Termos de tratamento de dados](https://ai.google.dev/gemini-api/terms).

## Publicação e atualizações

`render.yaml` descreve um serviço gratuito em Docker. O Render precisa receber uma conexão de produção do Neon em `RAM_DATABASE_URL`, com TLS. O credenciamento inicial usa o código `RAM_SETUP_TOKEN` das variáveis do serviço Render. Abra o endereço do aplicativo, informe esse código e escolha sua senha. Na página **Gerenciar acessos**, crie um convite individual para cada colaborador e escolha os produtos e o perfil. Convites expiram em 48 horas.

Para recuperar a senha de um colaborador, um administrador usa **Gerenciar acessos → Permissões e credenciais** e redefine a senha. Se o administrador perder acesso, use **Recuperar senha** na tela pública, informando o usuário e o código `RAM_ADMIN_RECOVERY_TOKEN` disponível nas variáveis do serviço Render. O código é de uso único. Para uso futuro, o responsável pela conta Render pode gerar um novo valor nas variáveis do serviço. A base persiste independentemente do ciclo do serviço web. O GitHub Actions verifica SQLite, PostgreSQL, autenticação, OCR quando disponível e exportações. A branch `main` é a origem da publicação. O arquivo `render.yaml` oferece configuração de publicação condicionada às verificações para um serviço integrado ao GitHub. Um serviço criado a partir de uma URL Git pública precisa de um disparo do Render após a verificação.

O plano gratuito do Render pode suspender o serviço após inatividade e demorar na primeira abertura. O Neon tem cotas de armazenamento e computação. Os documentos ficam no banco e contam para a cota. Antes de migrar para um ambiente com documentos reais, avalie região, políticas de retenção, backup e requisitos organizacionais.

## Verificação local

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python iniciar_local.py
```

Defina `RAM_TEST_POSTGRES_URL` para incluir o teste de concorrência em uma base PostgreSQL separada de testes.

## Vídeos de treinamento

Os tutoriais foram gravados nas telas de teste e narrados localmente com Piper em português do Brasil. Incluem legendas WebVTT. A demonstração de IA indica quando a análise está em modo simulado. Os arquivos de vídeo enviados por administradores são armazenados no banco persistente.

## Formulários personalizados

Administradores podem abrir **+ Adicionar novo critério** na ficha ou em
**Configurações do Sistema → Formulários personalizados**. Crie critérios, quadros,
seções ou tabelas, altere títulos e organize a ordem por arraste, setas ou posição.
Use **Salvar configuração do formulário** para publicar a estrutura para todo o módulo.
Use **Salvar cadastro** para gravar os valores de um registro. Os históricos ficam
no banco do aplicativo e a restauração cria uma nova versão. A publicação verifica
a compatibilidade dos valores existentes antes de alterar tipos ou opções.

Produtos e fabricantes têm estruturas independentes. Os campos de origem mantêm os
tipos exigidos pelos relacionamentos do sistema. Critérios vinculados guardam a
referência do cadastro e exibem seu nome atual. Os campos calculados aceitam
operações aritméticas sobre os códigos dos critérios numéricos. O preenchimento
assistido usa leitura local de texto rotulado, com revisão antes de salvar.
Anexos ficam sob as permissões do aplicativo e as regras de autorização de arquivos.

## Conectar ChatGPT

### Entrar com ChatGPT e vincular um cadastro

A OpenAI habilita clientes selecionados no programa [Sign in with ChatGPT](https://developers.openai.com/siwc/request-client-id).
Em [OAuth apps](https://platform.openai.com/oauth-apps), registre o aplicativo, use
`https://regulatory-affairs-manager.onrender.com/auth/openai/callback` como URL de
redirecionamento e envie o aplicativo para aprovação. Se a opção não estiver disponível
para a organização, solicite acesso pelo [formulário oficial](https://openai.com/form/sign-in-with-chatgpt-interest/).

Configure `RAM_SIWC_CLIENT_ID` com o ID atribuído pela OpenAI no ambiente do Render.
`RAM_SIWC_CLIENT_AUTH` aceita `none` (o padrão) ou `client_secret_basic`, conforme o
registro do cliente. Use `RAM_SIWC_CLIENT_SECRET` no ambiente do servidor quando o
método exigir segredo. A origem de produção é a do Render acima. Para testar com uma
origem diferente, configure `RAM_SIWC_ORIGIN` e registre a URL de retorno correspondente.

Para o primeiro vínculo, entre no cadastro existente do aplicativo e clique em
**Continuar com ChatGPT** na barra superior. A autenticação ocorre na OpenAI. Depois,
confirme o vínculo ao cadastro exibido. Nos acessos seguintes, o mesmo botão fica
disponível na tela de login. Perfis, permissões e acesso a produtos continuam associados
ao cadastro existente. A área **Conectar ChatGPT** permite desvincular a conta.

### Uso da assinatura no Assistente Regulatório

Peça autorização específica à OpenAI para usar o plano ChatGPT em um aplicativo
hospedado. A inferência permanece bloqueada pelo orçamento de R$ 0,00 até que as condições da
OpenAI permitam comprovar a ausência de excedentes cobrados. A variável
`RAM_SIWC_PLAN_ENABLED` sozinha não ativa a inferência. Quando elegível, a autorização
do usuário ocorre separadamente em **Conectar ChatGPT** e pode ser revogada nessa tela. O armazenamento criptografado usa a proteção
`RAM_AI_MASTER_KEY` do servidor. Mantenha estável essa chave entre as atualizações.
Este fluxo exige [créditos pós-limite desativados](https://chatgpt.com/settings/usage),
consentimento por consulta e dados fictícios. O modelo propõe ações ao mesmo fluxo de
revisão, confirmação e permissões que já protege as alterações no banco.

### Conector MCP e demais opções

O conector remoto MCP utiliza o fluxo oficial OAuth com PKCE. Em produção, o
endereço é `https://regulatory-affairs-manager.onrender.com/mcp`. Para um teste
local autenticado, defina `RAM_MCP_ORIGIN` com a origem sem barra final, por
exemplo `http://127.0.0.1:3051`.

Na barra superior do site, clique em **Conectar ChatGPT** e siga o procedimento de
instalação em [Plugins do ChatGPT](https://chatgpt.com/plugins). A criação de plugins
personalizados depende do plano, da conta e das políticas do workspace. O site mostra
as conexões autorizadas e permite revogá-las. Cada chamada verifica o escopo vigente
da conta e registra a operação com data, usuário e conexão, sem guardar os argumentos.
O limite inicial é de 60 consultas por hora, por conta.

As ferramentas publicadas consultam produtos e prazos. Administradores também podem
consultar a estrutura dos formulários. Essas ferramentas são somente de leitura.

O **Assistente Regulatório IA** no site tem histórico por conta. O modo local
interpreta pedidos comuns e cria propostas para cadastrar produtos, fabricantes,
projetos e eventos, atualizar a situação de um processo e editar critérios ou
quadros. Uma proposta só altera o banco após confirmação na interface. Consultas
respeitam as concessões de produto e o histórico de operações está em
**Configurações do Sistema → Acesso e integrações**.

A conexão opcional da OpenAI API é cadastrada por um administrador. A chave é
criptografada com a proteção de credenciais já configurada no servidor. O teste
da conexão consulta o catálogo de modelos sem gerar conteúdo. A geração no chat
só é oferecida após configurar a chave, com confirmação explícita por chamada,
limites por dia e mês e entrada fictícia. Anexos são processados apenas localmente
e continuam sujeitos à autorização de arquivos do ambiente.

## Orçamento e Painel de Supervisor

A aplicação executa a interpretação de comandos e a revisão local sem transmitir arquivos
para provedores de inferência. O servidor bloqueia OpenAI API, Gemini e inferência com
assinatura enquanto não houver uma garantia de uso da franquia sem cobranças adicionais. O OAuth
oficial de identidade continua independente. Para pedir habilitação no Render, use o
[formulário de interesse da OpenAI](https://openai.com/form/sign-in-with-chatgpt-interest/).

Administradores podem abrir **Modo Supervisor — Editar Sistema** no cabeçalho.
Clique no título, no lápis junto do campo ou em **+ Adicionar ao formulário**.
A barra oferece **Movimentar**, **Referências**, **Prévia**, **Desfazer** e **Versões**.
**Aplicar ao rascunho** grava a alteração privada, e **Publicar** muda a apresentação
ou o formulário exibido a usuários autorizados. Use **Editar cadastros** para alterar
valores dos registros pelo fluxo de validação normal. Restaurações criam novas versões. As regras de integridade dos registros
continuam aplicadas. Use **Salvar como rascunho** no cadastro para guardar os campos parciais.
Novos anexos precisam ser selecionados novamente antes de confirmar.

Consulte a [matriz permanente de requisitos](REQUISITOS.md) para acompanhar cobertura e
integrações pendentes.
