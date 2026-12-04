# Retrato — VÉRTIA 1.13.0

Revisão de 04/12/2026. A nova composição amplia o mapa e reúne os dados técnicos abaixo dele. As plantas continuam editáveis no Gerenciador de Layouts do QGIS, com a identidade verde e cobre, grade em cruz e coordenadas E/N.

## Composição

Na planta cadastral, o mapa ocupa a largura útil da folha. A faixa seguinte reúne diagrama dos nortes, situação e medidas; o carimbo inferior organiza identificação, assinaturas, referência cartográfica e convenções.

| Elemento | Medidas na base A3 de 297 × 420 mm |
|---|---|
| Mapa cadastral | 277 mm de largura e 213 a 225 mm de altura |
| Carimbo inferior cadastral | 75 a 87 mm de altura |
| Mapa temático | 277 × 222 mm |

O espaço destinado à identificação é medido pelo conteúdo. Um cadastro mais alto amplia o carimbo e reduz a altura do mapa cadastral dentro dos intervalos acima. Textos que excedem o espaço disponível mantêm sua íntegra em folhas complementares. O roteiro perimétrico começa na segunda folha, com todas as colunas, cabeçalhos repetidos e continuação conforme o número de alinhamentos.

No mapa temático, a legenda fica abaixo do mapa à esquerda e os metadados à direita. A altura desses textos é medida para acomodar identificação e fontes; conteúdos extensos podem usar complemento. A legenda é uma cópia nativa editável das camadas, classes visíveis e estilos do tema no momento da criação. Nomes longos recebem quebras de linha. Após mudar classes ou simbologia do tema, crie novamente o mapa temático; o mapa continua vinculado ao tema. Se a legenda inteira exceder o espaço disponível, a geração informa o problema e pede o ajuste das classes ou da folha antes de produzir uma prancha incompleta.

Os rótulos E/N reservam 10 mm junto aos cantos do mapa para evitar cruzamentos de texto. Essa reserva acompanha mudanças de escala e rotação, mantendo as cruzes e as coordenadas centrais. O diagrama dos nortes também mantém sua caixa dentro da folha.

As dimensões da tabela são referências de composição na base A3. O formato ISO escolhido aplica o redimensionamento correspondente. Em A4, os textos técnicos mantêm pelo menos 7 pontos; as folhas complementares preservam os dados que não cabem no quadro principal.

## Escolha e compatibilidade

Tamanho e orientação continuam separados. Na orientação **Automática**, o plugin consulta a caixa envolvente do imóvel no SRC de cálculo: altura maior que `1,05 × largura` resulta em **Retrato**; nos demais casos usa **Paisagem**. A escolha não gira a geometria. Uma orientação definida explicitamente pelo usuário prevalece.

Para o formato da folha, a opção **Automática** considera as dimensões atuais do mapa, a margem em torno do imóvel e o espaço ocupado pela identificação. Procura a menor folha entre A3 e A0 que admite denominador de escala até 100.000; A0 permanece como limite mesmo quando o imóvel exige denominador maior. Esse critério de composição não define a escala exigida pelo trabalho ou pelo órgão destinatário.

O redesenho se aplica às plantas criadas novamente. **Atualizar Planta** conserva a composição, as dimensões, o enquadramento e a escala dos layouts existentes, inclusive dos retratos anteriores. Serviços antigos sem preferência de orientação continuam sendo recuperados em paisagem. Os cálculos, a caderneta, os confrontantes e a conferência do desmembramento mantêm seus procedimentos.

As correções anteriores também permanecem: abertura das referências pela API nativa do Qt, descrita em [Segurança 1.12.3](SEGURANCA_1_12_3.md), e acessos aos enums descritos em [Compatibilidade dos enums 1.12.2](COMPATIBILIDADE_ENUMS_1_12_2.md). Os resultados registrados nesses documentos pertencem às respectivas versões.

## Conferência

A suíte completa passou com 232 testes em 04/12/2026, e a análise Bandit dos 15 módulos de execução não encontrou ocorrências. As 25 folhas fictícias de QA têm sua estrutura conferida e PDFs representativos inspecionados por renderização Poppler. As saídas locais ficam em `output/vertia_1_13/`; o script `tests/visual/render_samples.py` reproduz as amostras. Composição, legenda e grade têm regressões em `tests/test_portrait_composition.py`, `tests/test_portrait_legend.py` e `tests/test_coordinate_grid.py`. Resultados e logs estão em `tests/RESULTADOS.md` e `docs/validacao/`.

O ambiente de referência permanece Windows, QGIS 3.44.12 e Python 3.12.13. Outras versões e sistemas ainda precisam de execução própria. As correções de enums não constituem uma declaração de compatibilidade completa com QGIS 4. A leitura da folha final, das fontes e das exigências técnicas continua necessária antes de assinar ou protocolar as peças.
