# Salvar e reabrir um serviço — VÉRTIA 1.9.0

A identificação e o perímetro preenchidos no plugin pertencem a uma feição de uma camada do projeto QGIS. Cada imóvel tem seu próprio registro. Fechar e abrir a janela ou usar **Calcular** novamente recupera esse preenchimento no projeto atual. Para persistir o trabalho após encerrar o QGIS, grave o projeto em disco.

## Como salvar

1. Selecione o imóvel, calcule e complete a identificação, os tipos de vértice, limites e confrontantes.
2. Crie ou atualize as plantas e, quando necessário, gere as curvas de nível.
3. Conclua ou descarte as edições pendentes nas camadas do serviço. Saia do modo de edição das camadas temporárias.
4. Clique em **Salvar serviço e projeto** e escolha um arquivo `.qgz` ou `.qgs`.
5. Confira a mensagem de sucesso. No primeiro salvamento de vetores temporários, mantenha o projeto e a pasta de dados criada ao lado dele juntos.

Por exemplo, salvar `fazenda.qgz` cria `fazenda_vertia/` quando há vetores temporários a preservar. Essa pasta contém os GeoPackages usados pelo projeto. Não é necessário escolher um GeoPackage individual para cada camada.

O formulário é guardado no projeto durante o preenchimento; isso marca o projeto como alterado. Fechar somente a janela do plugin não grava o arquivo em disco. Depois que as camadas já estiverem persistentes, salvar normalmente o projeto no QGIS também grava o formulário. Se criar novas camadas temporárias, use **Salvar serviço e projeto** novamente.

## O que é preservado

- Identificação do imóvel, proprietário, responsável, matrícula/cadastro, fontes e data de referência.
- SRC de cálculo completo, código de credenciado, tipo inicial, sequência, formato da folha e opções dos pontos.
- Identificadores e tipos dos vértices, tipo de limite e confrontante por alinhamento.
- Camada temporária do imóvel e camada de pontos associada às opções do serviço.
- Vetores temporários usados pelas plantas, incluindo a tabela do roteiro, e curvas geradas pelo plugin.
- IDs das camadas, simbologia, propriedades e metadados necessários para manter os vínculos das plantas no projeto.

O GeoPackage inclui todas as feições da camada copiada, inclusive as ocultas por filtro, e o filtro é reaplicado. Um filtro incompatível com GeoPackage impede a troca da fonte; ajuste-o antes de repetir o salvamento. Os FIDs podem mudar na conversão, e os registros do serviço e vínculos da planta são remapeados para os novos IDs.

Bases permanentes externas, rasters de elevação, imagens e serviços remotos continuam nas suas fontes. O comando não cria um arquivo único que reúna todas as dependências do projeto. Tampouco gera cópias automáticas dos documentos Word, CSV, JSON ou PDF já exportados.

## Reabrir e transferir

Abra o `.qgz` ou `.qgs` no QGIS e abra **VÉRTIA: memorial e planta**. O último imóvel ativo é recuperado quando sua camada e feição estão disponíveis. Ao escolher outro imóvel na mesma camada, o formulário passa a usar o registro dele. Use **Calcular** para reconstruir os resultados com a geometria atual.

No primeiro salvamento, os dados temporários são escritos ao lado do projeto, com caminhos relativos. Para transferir esse serviço, copie o projeto e toda a pasta de dados, mantendo sua posição relativa. Copie também as bases externas necessárias ou ajuste os caminhos pelo QGIS. Serviços remotos continuam dependendo de conexão e acesso.

**Salvar com outro nome não duplica dados já persistidos.** Um projeto salvo posteriormente em outra pasta pode continuar referenciando os GeoPackages da localização anterior. Antes de transferi-lo, confira as fontes das camadas nas propriedades do QGIS e leve as pastas efetivamente utilizadas. Cada novo conjunto de vetores temporários recebe um novo GeoPackage; arquivos anteriores não são apagados automaticamente.

## Alteração da geometria e recuperação

Os atributos são restaurados pela correspondência dos vértices e dos extremos de cada alinhamento. Ao mover vértices sem alterar sua sequência, os atributos podem ser mantidos, com aviso para conferência. Quando há inserção, remoção ou reordenação, somente correspondências reconhecidas são reutilizadas; alinhamentos novos ou divididos precisam de preenchimento. Uma mudança do SRC de origem impede a reutilização automática desses atributos.

As cópias em GeoPackage são verificadas antes da troca das fontes temporárias. Uma falha nessa cópia mantém as fontes originais e não grava o projeto. Se os vetores forem preservados, mas o arquivo do projeto não puder ser gravado, a mensagem informa a falha: mantenha o QGIS aberto, corrija o destino e salve novamente. O formulário continua associado aos IDs remapeados para permitir essa tentativa.

Um estado de serviço com estrutura inválida tem seu conteúdo bruto conservado em uma entrada de recuperação do projeto; a janela pode iniciar um novo registro. Esse recurso não substitui cópias de segurança dos arquivos.

## Validação

Ambiente: QGIS 3.44.12, Python 3.12, Windows. Em 29/11/2026, `python run_tests.py` concluiu **73 testes com sucesso**, incluindo **15 de persistência**. Os testes em `tests/test_service_store.py` verificam reabertura da janela, recálculo, separação entre imóveis, alteração da geometria, mudança de código, rascunhos, troca de projeto, falhas de gravação, filtros e remapeamento de IDs.

O teste de integração salva projeto, planta, tabela e curvas, copia o projeto e sua pasta para outro local e os reabre em um novo processo QGIS. Confere os confrontantes restaurados, a validade das camadas e tabelas, as cotas e os metadados das curvas e a exportação PDF. Um segundo salvamento sem novas camadas temporárias não cria outra cópia dos dados.

Essa validação trata da conservação do serviço. Precisão e método por vértice, cálculo rural específico e preparação de modelos oficiais de submissão continuam sendo etapas próprias do plano de evolução.
