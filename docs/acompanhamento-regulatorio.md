# Acompanhamento regulatório

O endereço principal leva à área de acompanhamento após a autenticação. O administrador
pode usar **Configurações → Usuários → Gerenciar contas, convites e perfis** para acessar
a administração de contas existente. Os módulos anteriores ficam disponíveis com
`?legado=1`. A migração adiciona tabelas de acompanhamento e conserva os cadastros,
as contas e os arquivos anteriores.

## Importação e conciliação

1. Acesse **Configurações → Importação** e selecione a planilha no ambiente autorizado.
2. Clique em **Gerar prévia**. Confira os registros, os valores originais de cada linha
   e a conciliação entre as abas de dados e o Dashboard.
3. Clique em **Aprovar importação** e confirme a gravação. O mesmo arquivo é bloqueado
   em uma segunda importação. As coincidências entre processos e expedientes aparecem
   na prévia e permanecem disponíveis na base.
4. Revise as datas nas linhas de exigências. Quando a planilha informa uma data na
   coluna de protocolo de uma linha de exigência, o sistema a preserva em
   **Data informada na origem**. Preencha **Prazo regulatório** ou **Prazo interno**
   após conferir o significado.

O Dashboard separa protocolos históricos de situações atuais. Os relatórios mostram
datas conforme a precisão da origem. Se a planilha informar apenas mês e ano, o
sistema mantém essa precisão. Indicadores de homologação somam quantidades.

## Operação

Dê dois cliques ou pressione Enter sobre uma célula. Para selecionar um intervalo,
use Shift com as setas ou arraste sobre as células. Copie e cole dados tabulados pelo
teclado. A coluna **Linha** abre a origem e o histórico do registro. A opção
**Registrar movimentação** acrescenta um aditamento, publicação, observação ou consulta.

Regras de prazo são configuradas por grupo. Use a contagem em dias corridos ou de
segunda a sexta, e registre a referência normativa que fundamenta a regra.
A consulta pública da ANVISA usa o portal oficial, com registro manual de status,
posição, data de consulta e fonte.

O perfil Administrador pode conceder acesso por produto aos demais usuários. Contas
que já tinham permissões individuais no cadastro anterior mantêm acesso aos produtos
correspondentes. Os registros e configurações são armazenados no banco compartilhado
em produção.
