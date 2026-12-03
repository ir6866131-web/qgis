# Desenho da planta automática 1.8.1

Revisão de 29/11/2026. A planta cadastral passa a usar fundo branco, verde discreto, tipografia Arial e separadores finos. A composição mantém mapa, orientação, situação, identificação, medidas, assinaturas, referência cartográfica, convenções e roteiro completo.

O nome do imóvel ocupa o título principal. As seções deixam de usar faixas escuras e molduras sobrepostas. As linhas de assinatura são vetoriais. A tabela usa cabeçalho claro, linhas horizontais finas e alternância muito sutil no fundo das linhas.

O mapa mostra códigos dos vértices e, em lados com espaço suficiente, a distância em uma linha. As direções e os ângulos continuam no roteiro e no memorial. Em polígonos densos, os códigos são espaçados e os valores completos ficam na tabela.

O formato A4 reserva mais espaço ao roteiro quando os dados de identificação são curtos e não há quadro de fechamento. Se o conteúdo exigir mais espaço, usa a composição espaçosa e acrescenta folhas de continuação sem perder alinhamentos.

## Conferência

As amostras de revisão são inteiramente fictícias. Renderização em QGIS 3.44.12: PDF a 300 dpi e PNG a 130 dpi, com fontes Arial carregadas.

| Amostra | Folhas | Alinhamentos conferidos |
|---|---:|---:|
| A3 simples | 1 | 6 de 6 |
| A4 simples | 1 | 6 de 6 |
| A4 densa | 4 | 120 de 120 |

As folhas foram inspecionadas para conferir legibilidade, espaçamento e ausência de recortes. O teste de atualização A4 verifica que atualizar a mesma geometria conserva posição e tamanho dos rótulos. As quantidades acima não são limites: campos mais extensos podem exigir mais folhas.

O conjunto de testes da versão passou com **58 casos aprovados** no QGIS 3.44.12. A importação do ZIP e o ciclo de registro/descarregamento do plugin foram verificados em processo PyQGIS separado, sem alterar o perfil QGIS do usuário.

Para obter o novo desenho, crie novamente a planta. Layouts já salvos no projeto preservam sua composição; o comando de atualização acompanha o modelo com que cada planta foi criada.
