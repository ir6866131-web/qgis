# Formatos e orientação da planta — VÉRTIA 1.12.0

A folha pode ser criada em **Retrato**, **Paisagem** ou **Automática**, com tamanho escolhido separadamente entre A4 e A0. As duas escolhas ficam em **Dados do levantamento**, antes de gerar a planta cadastral ou o mapa temático.

Este guia inclui as regras de composição e escolha automática atualizadas na 1.13.0. O redesenho está descrito em [Retrato 1.13.0](RETRATO_1_13.md); a grade em cruz e as preferências por imóvel continuam disponíveis.

## Como escolher

| Controle | Opções | Efeito |
|---|---|---|
| Formato da folha | Automática, A4, A3, A2, A1, A0 | Define o tamanho físico ISO |
| Orientação da folha | Automática, Retrato, Paisagem | Define a composição e a posição dos blocos |

A partir da 1.13.0, a orientação automática usa a caixa envolvente do imóvel no SRC de cálculo: escolhe **Retrato** quando a altura supera `1,05 × largura`; nos demais casos, incluindo formas quase quadradas, usa **Paisagem**. Essa regra mantém imóveis altos em retrato e largos em paisagem mesmo quando o novo quadro retrato oferece mais espaço. A geometria e o norte do levantamento não são girados para realizar essa escolha. Uma orientação escolhida explicitamente sempre prevalece.

O tamanho automático procura a menor folha entre A3 e A0 cujo mapa, incluindo a margem em torno do imóvel, tenha denominador de escala até 100.000. Na 1.13.0, usa as dimensões atuais da composição e considera o espaço ocupado pela identificação, que pode reduzir a altura útil do mapa. Ao atingir A0, usa essa folha mesmo que o imóvel exija denominador maior. Esse critério organiza o desenho; a escala necessária ao trabalho e ao órgão destinatário deve ser conferida pelo responsável técnico.

## Composição em retrato

- Mapa cadastral em toda a largura útil. Na base A3 de 297 × 420 mm, o quadro mede 277 mm de largura e de 213 a 225 mm de altura, conforme o espaço reservado à identificação.
- Diagrama dos nortes, situação e área em uma faixa abaixo do mapa, seguida de um carimbo inferior de 75 a 87 mm de altura na base A3.
- Identificação do imóvel, assinaturas, referência cartográfica e convenções organizadas nesse carimbo, sem redesenhar layouts já existentes.
- Roteiro perimétrico completo a partir da segunda folha, com as doze colunas e cabeçalhos repetidos.
- Todas as continuações e folhas de identificação complementar seguem o mesmo tamanho e orientação.
- Cadastros e títulos que ultrapassam o espaço disponível mantêm o texto integral em folhas complementares.
- No mapa temático, o quadro ocupa 277 × 222 mm na base A3; a legenda fica abaixo à esquerda e os metadados à direita, com altura medida pelo conteúdo. Fontes ou identificação muito extensas seguem em folha complementar.

A4 mantém o mínimo de leitura de 7 pontos nos textos técnicos da composição. As medidas da base A3 são redimensionadas para o formato ISO escolhido; não representam as dimensões físicas do quadro em A4. O roteiro pode exigir mais linhas e folhas em retrato. A3 ou maior oferece mais conforto para leitura das doze colunas.

## Grade em cruz — atualização 1.12.1

Plantas cadastrais e mapas temáticos têm cruzes com maior contraste e coordenadas anotadas: **E** (leste) na borda interna superior e **N** (norte) na esquerda. Os rótulos usam pelo menos 7 pontos no tamanho final de impressão. A borda inferior fica disponível para a escala gráfica.

Os intervalos são escolhidos por eixo para que a grade apareça também em imóveis estreitos ou alongados. Em mapas de pouca altura, o rótulo N é horizontal para caber na faixa. Intervalos menores que um metro usam casas decimais suficientes para distinguir as coordenadas. Os valores são do SRC projetado do mapa, preservando o sinal em coordenadas negativas e os eixos E/N em projeções personalizadas; não são convertidos em longitude/latitude.

Ao usar **Atualizar Planta** ou exportar um PDF pelo plugin, grades de versões anteriores recebem essa configuração uma vez. O enquadramento, a posição e a escala do mapa são preservados. Ajustes manuais na grade já atualizada são mantidos nas operações seguintes.

## Projetos e entregas

Novos serviços começam com orientação **Automática**. Cada imóvel guarda sua preferência própria; alternar imóveis não mistura as escolhas. Serviços antigos que não possuem esse campo são carregados em **Paisagem**.

A orientação resolvida é gravada no layout. **Atualizar Planta** preserva o formato, a composição, a escala do mapa e os deslocamentos manuais. Para trocar a orientação ou obter a nova composição, escolha as opções e crie uma nova planta. Os layouts já existentes mantêm seu desenho.

O desmembramento repassa a orientação à geração dos PDFs de cada parcela e grava a preferência solicitada nos metadados dos serviços, do GeoPackage e do relatório da entrega. Assim, o GeoPackage pode recuperar a escolha mesmo sem o projeto de origem. Entregas antigas sem o campo continuam em paisagem.

## Validação

Ambiente de referência: Windows, QGIS 3.44.12 e Python 3.12.13. As regressões de formatos estão em `tests/test_page_orientation.py` e `tests/test_orientation_persistence.py`; a nova composição é coberta por `tests/test_portrait_composition.py`. A suíte completa da 1.13.0 passou com 232 testes em 04/12/2026. O registro consolidado está em `tests/RESULTADOS.md`; os logs preservados ficam em `docs/validacao/`.

As amostras fictícias da revisão atual ficam em `output/vertia_1_13/`. O histórico da 1.12 utilizou `output/vertia_1_12/`, com PDFs A3/A4, imóveis altos e largos no automático, cadastro longo, fechamento de caderneta, roteiro de 120 vértices e mapas temáticos conferidos também por renderização Poppler. O script reproduzível está em `tests/visual/render_samples.py`; as prévias, os logs e os testes não entram no ZIP instalável.
