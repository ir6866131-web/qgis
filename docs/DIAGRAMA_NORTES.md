# Diagrama dos nortes — VÉRTIA 1.9.2

O quadro de orientação mantém as direções calculadas e separa sua identificação visual por pequenas linhas de chamada. NQ usa grafite, NG usa verde e NM usa cinza com haste tracejada. As três setas partem de um ponto comum; os comprimentos diferentes servem somente à leitura do desenho.

Os símbolos são SVGs vetoriais embutidos em marcadores nativos do layout QGIS. Não dependem de arquivos de imagem externos. As siglas são textos nativos, permanecem horizontais e acompanham as extremidades das chamadas. Os valores de γ e D ficam alinhados abaixo do desenho ou ao lado, conforme a largura do quadro. O modelo magnético e a data de cálculo aparecem em uma linha própria.

## Direções e dados

- **NQ:** norte de quadrícula do SRC projetado, usado como referência angular do diagrama.
- **NG:** direção geográfica local obtida por um pequeno deslocamento de latitude, projetado no SRC do imóvel. O cálculo usa o centro geométrico da feição.
- **NM:** direção magnética estimada pelo WMM2025, somando a declinação à direção geográfica. A data usada é a de geração ou atualização da planta, e não o campo livre de data de referência do levantamento.
- **γ:** diferença NG/NQ mostrada pelo diagrama; **D:** declinação NM/NG. As direções não são afastadas artificialmente para separar os textos.

Quando a declinação não está disponível, a seta e a sigla NM ficam ocultas e o quadro informa a indisponibilidade. O desenho não substitui observações magnéticas de campo.

## Rotação, atualização e projeto salvo

Os marcadores têm vínculo nativo com o mapa principal, em modo de norte de quadrícula e com seus deslocamentos angulares calculados. O vínculo persiste no arquivo QGIS. Ao girar o conteúdo do mapa ou o próprio quadro, o plugin reposiciona as siglas usando a rotação efetiva dos marcadores, mantendo os textos horizontais.

A sincronização dos textos é reconectada na inicialização do plugin e na abertura de um projeto. A exportação PDF pelo plugin também atualiza o diagrama antes de renderizar. Sem o plugin ativo, as setas ainda acompanham o mapa pelo vínculo nativo, mas uma nova rotação pode deixar os textos de chamada na posição anterior; ative o plugin para sincronizá-los.

Desde a versão 1.10.1, o vínculo também reposiciona códigos de vértices e distâncias ao girar ou reenquadrar o mapa. As anotações usam a transformação nativa do QGIS e conservam os deslocamentos manuais dos textos. A sincronização é restaurada ao reabrir o projeto com o plugin ativo e antes de exportar por ele; confira a composição final após ajustes manuais.

**Atualizar planta** recalcula convergência e declinação para a geometria atual, conserva a rotação do mapa e atualiza os valores do quadro. Layouts anteriores continuam com seus elementos originais; crie uma nova planta para usar este diagrama.

## Verificação

Ambiente: QGIS 3.44.12 no Windows. Os testes específicos conferem rotação imediata do conteúdo e do quadro, origem comum, textos horizontais, SVGs embutidos, persistência em QGZ, restauração dos vínculos e recálculo dos ângulos após alteração da geometria. As amostras A3 e A4 usam dados inteiramente fictícios e são inspecionadas em imagem e PDF.

`python run_tests.py` concluiu **77 testes com sucesso**, incluindo os três testes de regressão do novo diagrama. PDFs A3 e A4 extensa/densa foram renderizados com Poppler para a inspeção final.
