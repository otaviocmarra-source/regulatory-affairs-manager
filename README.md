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
