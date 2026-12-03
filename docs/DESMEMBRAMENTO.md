# Desmembramento — VÉRTIA 1.10.0

O módulo divide uma matriz poligonal em parcelas, confere o balanço geométrico e prepara serviços e peças de cada parte. O cálculo é planimétrico, no SRC projetado métrico escolhido para o serviço.

## Preparar a matriz

1. Carregue uma camada de polígonos e selecione exatamente o imóvel de origem.
2. Confira o SRC, a identificação, o proprietário e o responsável. Preencha os limites e confrontantes conhecidos da matriz.
3. Conclua ou descarte as edições pendentes na camada de origem.
4. Na aba **Desmembramento**, clique em **Desmembrar imóvel / conferir prévia**.

O fluxo trabalha com uma matriz simples, válida, sem furos e com segmentos retos. Uma área multiparte ou com limites curvos precisa de tratamento prévio. A camada e a feição originais permanecem no projeto.

## Dividir por áreas

Informe o nome e a área de cada parcela a destacar, em m² ou hectares. Use **Adicionar parcela** e **Remover** para montar a lista. **Preencher partes iguais** substitui a lista por áreas iguais para a quantidade escolhida.

O **azimute das divisas** define a direção das linhas paralelas de divisão: 0° é norte-sul e 90° é leste-oeste, com ângulos contados do norte no sentido horário. Escolha o lado inicial olhando nessa direção. Por exemplo, em 0° o lado esquerdo começa a oeste; em 90° começa a norte; em 270° começa a sul.

As áreas são destacadas sucessivamente na ordem da lista. Quando há sobra, ela forma o remanescente, com nome editável. Quando a soma coincide com a matriz dentro da tolerância numérica, a última área usa o restante e não é criada uma parte adicional. Se uma orientação produzir uma parcela desconectada, a ferramenta pede outra direção ou outro corte.

## Dividir por linhas

Escolha **Desenhar cortes na prévia** e clique em **Desenhar corte com dois pontos**. Clique no começo e no fim, atravessando o imóvel e alcançando seus limites. Desenhe novamente para acrescentar outro corte. O botão direito cancela o corte em andamento; **Limpar cortes desenhados** remove os cortes da prévia.

Também é possível escolher uma camada de linhas carregada no projeto. Com seleção, são usadas somente as linhas selecionadas; sem seleção, todas as linhas. Elas são transformadas para o SRC de cálculo. Linhas curvas, fechadas, autointersectantes, repetidas, tangentes ou que não dividem nenhuma parte são recusadas. Os segmentos não são prolongados automaticamente.

Nesse modo, confira os nomes na tabela e marque no máximo uma parte como **Remanescente**, se esse for o papel dela. A geometria, por si só, não permite inferir qual parte deve receber essa identificação.

## Conferir e criar

**Calcular e conferir prévia** mostra o desenho com cores distintas e uma tabela de áreas, hectares, perímetros e participação na matriz. Mudanças nos parâmetros exigem uma nova prévia.

O balanço confere simultaneamente soma das áreas, união das parcelas, cobertura da matriz, áreas externas e sobreposições. Uma soma correta sozinha não aprova o conjunto. A tolerância é numérica, calculada pela escala da geometria; ela não representa precisão observada em campo nem um critério normativo. O limite é de 100 partes por operação.

Depois da conferência, **Criar parcelas conferidas** adiciona uma nova camada. Cada parte recebe um serviço próprio com identificação, perímetro e metadados de origem. O primeiro serviço é selecionado para conferência. A matrícula herdada é indicada como origem, sem criar um número de registro para a parcela.

## Vértices e confrontantes

Os vértices originais mantêm seus códigos e tipos. Pontos novos são classificados como **V — virtual**, com números posteriores aos já usados. Um ponto comum a duas ou mais partes usa o mesmo código e tipo em todas elas. Encontros em T são inseridos nos anéis vizinhos, permitindo identificar o confrontante de cada trecho da divisa.

Trechos externos herdam tipo de limite e confrontante somente quando pertencem a um alinhamento reconhecido da matriz. Divisas internas recebem o tipo **Divisa interna** e o nome da parcela vizinha; isso não presume a existência de cerca ou marco físico. Confira dados ausentes ou ambíguos antes de emitir os documentos.

Código do credenciado, sequência e tipos compartilhados ficam preservados nos serviços das parcelas. A edição de limites permite completar confrontantes sem renumerar os vértices. A revisão de um cadastro compartilhado exige o tratamento do conjunto, em vez da renumeração isolada de uma parte.

## Entrega das peças

Selecione a camada de parcelas e use **Exportar peças de todas as parcelas**. O plugin confere novamente todas as partes, inclusive as ocultas por filtro, e gera uma pasta nova com:

- Um memorial Word, um roteiro CSV, um relatório técnico JSON e uma planta PDF para cada parte.
- `balanco_areas.csv` e `relatorio_desmembramento.json` para o conjunto.
- `parcelas.gpkg`, com as tabelas `parcelas` e `matriz`.

O GeoPackage de entrega inclui o cadastro atualizado e a operação nos atributos JSON. Ele permite recuperar os serviços e conferir o conjunto em outro projeto. As plantas também ficam no Gerenciador de Layouts do projeto atual.

O progresso permite cancelar entre parcelas. A pasta final só é publicada após concluir todos os arquivos; uma falha ou cancelamento remove os layouts e arquivos temporários dessa tentativa. Entregas e layouts anteriores são preservados.

## Salvar e retomar

Use **Salvar serviço e projeto** para gravar o QGZ e preservar as camadas temporárias em GeoPackage. Mantenha o projeto e sua pasta de dados juntos. O estado do QGZ conserva o preenchimento mais recente dos formulários; o GeoPackage da entrega conjunta recebe o cadastro atualizado no momento da exportação.

Ao abrir somente o GeoPackage de entrega, selecione uma parcela e abra o plugin. Os dados de identificação, códigos e confrontantes são recuperados dos atributos. A operação completa também é recuperável para a entrega conjunta.

Se uma geometria ou o SRC for alterado depois do desmembramento, o registro passa a histórico e a entrega conjunta é interrompida até refazer a conferência do conjunto. A contagem das parcelas e a coerência dos códigos compartilhados também são verificadas.

## Alcance da entrega

As peças são destinadas à conferência técnica do desmembramento geométrico. Requisitos urbanísticos, cadastrais, dimensões mínimas, acessos, anuências e procedimentos de aprovação dependem do serviço e do órgão competente. A precisão dos novos pontos não é deduzida das áreas calculadas. As medições continuam sendo planas no SRC escolhido, com as mesmas distinções em relação ao cálculo rural específico do SIGEF já documentadas no plugin.

## Validação da versão

Em 30/11/2026, **117 testes passaram** no QGIS 3.44.12, Python 3.12, Windows. O conjunto inclui cortes por linhas e áreas, lados e azimutes, terreno irregular, encontros em T, catálogo compartilhado, identificação e confrontantes, prévia Qt, ação principal, cancelamento, falhas parciais, filtros, GeoPackage independente e reabertura do QGZ em outro processo.

A demonstração fictícia divide uma matriz de 192.250 m² em Gleba A de 50.000 m², Gleba B de 60.000 m² e remanescente de 82.250 m². Os PDFs das três partes foram renderizados com Poppler e conferidos visualmente, incluindo o encaixe da escala em parcelas estreitas. A diferença numérica da soma foi de aproximadamente 0,000000023 m², dentro da tolerância numérica de 0,00019225 m².

Os testes conferiram a geração e a estrutura dos memoriais Word, além dos dados de cada parte. A revisão visual dos DOCX ficou pendente nesta sessão: o LibreOffice não está instalado e a automação do Word não estava disponível no ambiente de execução.
