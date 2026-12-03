# Refino visual da planta — VÉRTIA 1.9.1

Revisão de 29/11/2026. A composição ganha uma hierarquia mais clara, com poucos recursos gráficos e todos os elementos desenhados nativamente no QGIS.

## Composição

- Cabeçalho com tipo de documento, nome do imóvel em destaque e município em linha própria.
- Separadores finos e pequenos detalhes em cobre, coerentes com a marca VÉRTIA.
- Limite do imóvel mais definido, preenchimento verde muito claro e vértices brancos com contorno verde. A convenção usa o mesmo símbolo do mapa.
- Identificação com rótulos e valores alinhados. O texto é medido na largura física disponível; dados extensos podem usar a composição em largura completa, preservando o corpo mínimo de leitura.
- Quadro de medidas com fundo suave, área em m², equivalência em hectares e perímetro em linhas separadas.
- Rodapé com assinatura, separador e número da folha; as continuações usam a mesma identidade.

O mapa continua priorizando os códigos de vértice e as distâncias. Azimutes, rumos, ângulos, coordenadas, limites e confrontantes permanecem no roteiro completo. Os rótulos dos códigos usam sua largura real; há margem de separação entre os códigos, os marcadores e as anotações de distância.

O mapa de situação continua a usar somente as bases efetivamente disponíveis no projeto. Nenhuma imagem, relevo ou referência de contexto é inventada para fins visuais.

## Atualização e compatibilidade

Crie novamente a planta para aplicar a nova composição. As plantas existentes mantêm seu desenho. A atualização conserva os deslocamentos manuais dos rótulos e reconhece tanto o quadro antigo de área combinada quanto os novos campos separados de m² e hectares.

Nos imóveis muito verticais, os quadros superiores iniciam abaixo do cabeçalho e usam diagrama e situação mais compactos. Nos muito horizontais, o mapa preserva uma altura mínima e os dados continuam organizados abaixo dele. A tabela acrescenta folhas conforme sua altura real; nenhum alinhamento é omitido para caber no desenho.

## Conferência visual

Renderização em QGIS 3.44.12 no Windows, com Arial carregada, PDFs a 300 dpi e prévias a 130 dpi. Todos os dados das amostras são fictícios.

| Amostra | Folhas | Alinhamentos no roteiro |
|---|---:|---:|
| A3, imóvel de seis vértices | 1 | 6/6 |
| A4, imóvel de seis vértices | 1 | 6/6 |
| A4, identificação extensa e fechamento | 2 | 6/6 |
| A4, imóvel de 120 vértices | 4 | 120/120 |
| A3, faixa muito horizontal | 1 | 6/6 |
| A3, faixa muito vertical | 1 | 6/6 |

As folhas foram conferidas quanto a legibilidade, recortes, sobreposição, assinaturas, convenções e continuação das linhas da tabela. O teste de atualização das medidas A4 verifica que uma mudança da geometria atualiza m², hectares e perímetro sem recombinar os campos. A conferência dessas amostras não garante a composição de qualquer texto ou geometria possível; confira a folha final antes da impressão.

`python run_tests.py` concluiu **74 testes com sucesso**. Além das imagens geradas diretamente pelo QGIS, os PDFs A3 e A4 extensa/densa foram renderizados com Poppler para conferir a saída final e as folhas de continuação.
