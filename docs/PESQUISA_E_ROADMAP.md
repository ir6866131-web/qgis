# Pesquisa técnica e plano de evolução

Consulta realizada em **28/11/2026**. Este documento relaciona referências verificadas às decisões de desenvolvimento do PyQGIS Agrimensura. Não representa certificação do plugin nem reprodução integral de normas.

## 1. Decisão principal: declarar o método de cada resultado

O núcleo atual transforma a geometria para um SRC projetado em metros e calcula área, perímetro, distâncias e azimutes no plano desse SRC. Esse comportamento precisa estar explícito em tela, memorial, CSV e planta. A identificação de um vértice com código de credenciado não altera o método matemático.

O **MTGIR, 2ª edição, 2022**, diferencia os cálculos rurais: área no Sistema Geodésico Local (SGL), distância horizontal com redução prevista no manual e azimute pelo problema geodésico inverso segundo Puissant. Consulte os itens 1.4.6 e 3.8.1 a 3.8.5. Consequentemente, valores calculados na grade UTM não devem ser apresentados como equivalentes aos valores do SIGEF. [Manual oficial do INCRA](https://sigef.incra.gov.br/static/documentos/manual_geo_imoveis.pdf).

**Proposta de produto:** manter o fluxo atual como cálculo planimétrico no SRC projetado; implementar futuramente um modo rural específico, com coordenadas tridimensionais, origem SGL registrada, método documentado e casos de comparação independentes. Acrescentar um método elipsoidal genérico não resolve, sozinho, essa etapa.

## 2. Biblioteca de fontes verificadas

| Referência | O que foi verificado | Aplicação no plugin |
|---|---|---|
| [INCRA — MTGIR, 2ª edição, 2022](https://sigef.incra.gov.br/static/documentos/manual_geo_imoveis.pdf) | O item 1.4.4 distingue precisão posicional por limite: artificial ≤0,50 m, natural ≤3,00 m e inacessível ≤7,50 m. A resultante horizontal usa os desvios de latitude/longitude em metros. | Guardar método e incertezas por vértice; não confundir esses critérios com fechamento angular ou linear de caderneta. |
| [SIGEF — documentos e modelos oficiais](https://sigef.incra.gov.br/sobre/) | O portal disponibiliza MTGIR, Manual de Gestão da Certificação, planilha ODS e extensão OXT. | Vincular a preparação de dados ao modelo oficial versionado; conservar fluxo de submissão e validação no SIGEF. |
| [INCRA — Manual de Gestão da Certificação, 2ª edição](https://sigef.incra.gov.br/static/documentos/manual_gestao_certif_v2.pdf) | Documento oficial separado do manual de medição, voltado à gestão da certificação. | Tratar requerimentos, peças e situação cadastral como etapas próprias, com dados e documentos associados. |
| [IBGE — Resolução da Presidência nº 1/2015](https://geoftp.ibge.gov.br/metodos_e_outros_documentos_de_referencia/normas/rpr_01_2015_sirgas2000.pdf) | Oficializa o fim da transição para SIRGAS2000 e orienta transformações entre referenciais. | Registrar SRC de entrada/saída e operação de transformação; orientar o uso de SIRGAS2000 nos produtos brasileiros. |
| [IBGE — hgeoHNOR2020, publicação e download oficial](https://loja.ibge.gov.br/modelo-hgeohnor2020-para-convers-o-de-altitudes-geometricas-em-altitudes-normais-v-47-serie-relatorios-metodologicos.html) | Relatório sobre conversão entre altitude geométrica e normal, com avaliação do modelo e estimativas de incerteza; a ficha oferece o PDF gratuitamente. | Distinguir altitude elipsoidal, altitude normal e cota local; registrar modelo, datum vertical, fator e incerteza quando houver conversão. |
| [IBGE — serviço do modelo de conversão](https://www.ibge.gov.br/geociencias/modelos-digitais-de-superficie/modelos-digitais-de-superficie/10855-modelo-de-ondulacao-geoidal.html) | O serviço descreve a relação `Hᴺ = h − η` e a exigência de coordenadas SIRGAS2000. | Planejar importação auditável de fatores; não inferir datum vertical de um raster apenas por seu SRC horizontal. |
| [QGIS 3.44 — Geometry Handling](https://docs.qgis.org/3.44/en/docs/pyqgis_developer_cookbook/geometry.html) | `QgsGeometry.area()`/`length()` calculam no plano; `QgsDistanceArea` oferece cálculo elipsoidal configurável. | Tornar a escolha do método explícita e testá-la com referências independentes. |
| [QGIS — criação e gravação de camadas vetoriais](https://docs.qgis.org/3.40/en/docs/pyqgis_developer_cookbook/vector.html#creating-vector-layers) | O escritor vetorial oferece GeoPackage e retorna códigos de erro. APIs variam conforme versão. | Salvar produtos e atributos de forma persistente, verificando resultado da gravação e preservando a compatibilidade declarada. |
| [GDAL — gdal_contour](https://gdal.org/en/stable/programs/gdal_contour.html) | Parâmetros próprios de banda, intervalo, atributo de elevação, deslocamento e NoData. | Expor os parâmetros relevantes, documentar unidade vertical e evitar curvas sobre valores inválidos. |
| [NOAA/NCEI — World Magnetic Model](https://www.ncei.noaa.gov/products/world-magnetic-model) | O modelo WMM2025 cobre o ciclo 2025–2030 e possui limitações e documentação próprias. | Registrar data, posição, altitude assumida e versão; separar declinação magnética de convergência meridiana. |

As páginas institucionais do IBGE que retornaram bloqueio HTTP na leitura direta foram confirmadas pela ficha/indexação oficial; não houve validação numérica de seus serviços remotos nesta pesquisa. O PDF da resolução SIRGAS2000 foi acessado diretamente.

## 3. Livros, apostilas e artigos para aprofundamento

1. **Veiga, Luis Augusto Koenig; Zanetti, Maria Aparecida Zehnpfennig; Faggion, Pedro Luis. _Fundamentos de Topografia_. UFPR, 2012.** [Apostila completa no domínio da universidade](https://cartografica.ufpr.br/wp-content/uploads/2023/07/fundamentos-topografia-i-1.pdf). Os capítulos 7–12 cobrem orientação, poligonais, áreas, memorial e nivelamento; o capítulo 15 trata da representação do relevo. A obra permite distribuição, veda comercialização e pede crédito na reprodução parcial. Serve como base didática e fonte de exemplos verificáveis; suas referências normativas antigas precisam de atualização.

2. **Oliveira, Glauber Marcos de; Carvalho, Leonardo Franklin de; Nero, Marcelo Antonio. _Georreferenciamento de imóveis rurais com ARP: avaliação da aplicação da norma de execução nº 02 de 2018 e o manual técnico de 2022_. Revista Brasileira de Geomática, v.12, n.2, 2024.** [Artigo e PDF no periódico da UTFPR](https://periodicos.utfpr.edu.br/rbgeo/article/view/17954), [DOI](https://doi.org/10.3895/rbgeo.v12n2.17954). Referência para pensar ensaios de qualidade de dados obtidos por aerofotogrametria. Os resultados do estudo pertencem ao experimento e não constituem precisão presumida para qualquer ortomosaico.

3. **Boscatto, Flavio; Araújo, Adolfo Lino de. _A norma técnica NBR 17047 e o avanço normativo de levantamento cadastral territorial para registro público_. Anais do COBRAC.** [Registro e texto no portal da UFSC](https://ojs.sites.ufsc.br/index.php/cobrac/article/view/10631). O portal registra publicação em 14/04/2026 dentro da edição intitulada “ANAIS 2022”. Discussão sobre peças técnicas, precisão e controle cadastral; útil para especificar o fluxo urbano. O artigo não substitui a norma.

4. **Santos, Nayra Pereira dos; Santos, Nayza Pereira dos; Magna Júnior, João Paulo. _Integração do Modelo brasileiro para conversão de altitudes geométricas em altitudes normais HGEOHNOR2020 em ambiente de geoprocessamento_.** [Anais no portal do IFG](https://periodicos.ifg.edu.br/sicti/article/view/1182), publicado em 16/05/2024 na edição 2023. Apresenta uma iniciativa de integração do modelo a ambiente SIG; referência de pesquisa para desenhar um futuro módulo altimétrico com fatores e incertezas.

Guardar links, metadados e anotações próprias no projeto. Os textos completos não precisam ser redistribuídos com o plugin.

## 4. Normas técnicas: catálogo e confirmação de edição

Consultar o [catálogo oficial da ABNT](https://abntcatalogo.com.br/) para **NBR 13133** (levantamento topográfico), **NBR 14166** (rede de referência cadastral municipal), **NBR 17047** (levantamento cadastral territorial para registro público) e **NBR 15777** (convenções topográficas).

O catálogo foi acessado, mas as fichas individuais não ficaram disponíveis para leitura nesta consulta. Portanto, **a vigência e as erratas de cada ficha continuam pendentes de confirmação direta**, antes de codificar critérios numéricos atribuídos à ABNT. A pesquisa encontrou indicação de errata de 19/03/2025 para NBR 13133:2021; confirmar a versão corrigida no acervo licenciado. Não se extraiu nem redistribuiu o conteúdo integral dessas normas.

Na interface, tolerâncias devem trazer campo para referência, edição e especificação do serviço. Uma tolerância informada pelo operador não deve receber automaticamente o rótulo de conformidade com uma norma.

## 5. Inventário e prioridades de desenvolvimento

O inventário abaixo é uma avaliação do código e do README presentes nesta pasta em 28/11/2026. São propostas de engenharia; a presença na tabela não significa que um recurso futuro já esteja implementado.

| Prioridade | Base já existente | Lacuna / entrega proposta | Critério de conclusão |
|---|---|---|---|
| P0 — cálculo confiável | SRC projetado métrico, área/perímetro/azimutes, ordem documental | Validar geometria, coordenadas finitas, duplicatas, segmentos nulos e anéis internos; declarar método | Casos inválidos recusados com mensagem útil; casos convexos e côncavos conferidos |
| P0 — caderneta | CSV e ajuste angular/Bowditch | Tolerâncias configuráveis, preservação das observações, resíduos e correções | Caso dentro e fora do critério; fechamento compensado; relatório reproduzível |
| P0 — rastreabilidade | Fonte/data e informações cadastrais | Exportação estruturada da memória de cálculo, SRC, parâmetros e versão | Arquivo suficiente para recalcular o mesmo resultado e conferir suas entradas |
| P1 — cadastro técnico | Códigos de vértice, limites e confrontantes | Campos persistentes para método e precisão por vértice, validação de identificadores | Dados sobrevivem ao fechamento/reabertura; ausências não recebem valores inventados |
| P1 — planialtimetria | Curvas por raster | Unidade e datum vertical, metadados do MDE, NoData e curvas mestras | Cotas conferidas em raster sintético conhecido e metadados visíveis na saída |
| P1 — documentos | DOCX, CSV, layout e PDF | Consistência dos mesmos dados entre produtos, aviso de método, revisão e paginação | Mesmo roteiro e totais em todas as saídas; conferência visual em folhas pequenas e grandes |
| P1 — estabilidade | Compatibilidade declarada QGIS 3.16+ | Definir matriz real de versões, testes de importação, empacotamento reproduzível | ZIP instalável sem temporários; testes nas versões efetivamente suportadas |
| P2 — fluxo rural | Preparação parcial de dados | Modo geodésico específico e preparação do modelo oficial | Comparações independentes e validação do arquivo oficial; ausência de dados necessários bloqueia a etapa |
| P2 — cadastro urbano | Poligonal individual | Peças por parcela, desmembramento/remembramento, anuência e balanço de áreas | Parcela resultante identificável, topologia consistente e soma de áreas conferida |
| P2 — processamento | Operações na janela principal | Algoritmos Processing, cancelamento e execução em lote | Mesmos resultados pela janela e processamento; falha em uma feição não perde as demais |

## 6. Casos de referência antes de ampliar recursos

- Quadrado e retângulo com coordenadas conhecidas: área, perímetro, cardeais e mudança do vértice inicial.
- Polígono côncavo: ângulo interno reflexo, orientação horária/anti-horária e invariância da área.
- Auto-interseção, duplicata, coordenada infinita/NaN, anel interno e multiparte: erro explícito, sem emissão silenciosa.
- Caderneta com resíduos controlados: observações originais conservadas, correções identificáveis, teste separado da tolerância.
- Transformação conhecida entre SRCs, com fonte e operação registradas.
- Raster pequeno de cotas conhecidas, com buraco NoData: curvas, unidade e atributo de elevação conferidos.
- Poligonal de muitos lados: tabelas completas no PDF e memorial, sem sumiço de vértices ou linhas.
- Reabertura de projeto e exportação: vínculo entre geometria, cadastro e versão de cálculo preservado.

Um recurso está pronto quando produz resultado verificável com entradas conhecidas, conserva os dados de origem e explica o método utilizado. A expansão deve acompanhar essa condição em cada etapa.

## 7. Entregas desta rodada de desenvolvimento

As melhorias abaixo foram incorporadas ao código durante esta rodada. Elas atendem partes das prioridades anteriores; **P0 e P1 continuam com itens pendentes**.

- **Geometria e método:** validação de SRC projetado métrico, coordenadas finitas, topologia e geometrias não suportadas; identificação do cálculo plano no SRC selecionado e da diferença para os produtos rurais do SIGEF.
- **Caderneta:** leitura mais rigorosa de ângulos e CSV, validação de números e identificadores, preservação das observações e correções, avaliação por tolerâncias informadas pelo operador.
- **Rastreabilidade:** módulo de relatório técnico com snapshot de dados e identificação, método, referência cartográfica, controles, histórico de caderneta e pendências; exportação JSON sem truncar um arquivo anterior quando a serialização falha.
- **Curvas de nível:** seleção de banda, respeito a NoData e registro de referência altimétrica e parâmetros nos metadados da camada de saída. A referência vertical informada não executa conversão de altitudes.
- **Execução de testes:** runner com descoberta da instalação QGIS no Windows e ambiente OSGeo4W, além de opção para testes sem PyQGIS. O ambiente local utilizado foi QGIS 3.44.12; outras versões declaradas ainda exigem sua própria validação.
- **Distribuição:** `build_plugin.py` valida fontes com `compile()`, metadados, entrada `classFactory`, dependências locais e SVGs. A lista de inclusão produz ZIP com raiz `pyqgis_agrimensura/` e checksum SHA256; testes, temporários e ferramentas de desenvolvimento ficam fora do pacote.

O conjunto final passou por 57 testes, incluindo PyQGIS, GDAL, GeoPackage, Word/CSV, valores NOAA e empacotamento. As plantas de referência também passaram por conferência visual. O escopo, o ambiente e as limitações estão no [registro de validação da versão 1.8.0](VALIDACAO_1_8.md). Esses resultados não demonstram conformidade normativa, compatibilidade com todas as versões QGIS nem qualidade visual de toda planta possível.

Permanecem trabalhos próprios: cálculo rural em SGL e seus dados tridimensionais, precisão/método persistentes por vértice, modelos oficiais de submissão, conversão vertical, fluxos urbanos por parcela, matriz de compatibilidade e revisão visual sistemática dos documentos.

## 8. Persistência do serviço — versão 1.9.0, 29/11/2026

Identificação, limites, confrontantes e tipos de vértice agora ficam associados a cada imóvel no projeto QGIS. O recálculo e a reabertura da janela restauram esses registros; novos alinhamentos exigem revisão. O comando **Salvar serviço e projeto** preserva vetores temporários vinculados ao serviço em GeoPackage, mantendo os vínculos da planta e as curvas após reabrir o projeto.

O [guia de salvamento](SALVAR_SERVICO.md) documenta a transferência do serviço, as bases externas que permanecem referenciadas e os casos de recuperação. A validação inclui gravação, transferência para outra pasta e reabertura em um novo processo QGIS, com exportação da planta em PDF. Essa entrega resolve a conservação do preenchimento existente; o cadastro de método e precisão por vértice continua pendente.

## 9. Desmembramento geométrico — versão 1.10.0, 30/11/2026

O fluxo por parcelas passa a incluir cortes por linhas, áreas desejadas e partes iguais, com prévia, remanescente e balanço geométrico. Cada parte recebe um serviço; códigos compartilhados, confrontantes internos, encontros em T e a procedência da matriz são conservados. A entrega conjunta reúne Word, CSV, JSON, PDF, GeoPackage e balanço.

O [guia do desmembramento](DESMEMBRAMENTO.md) descreve os modos, a rastreabilidade e os limites da entrega. Requisitos urbanísticos e cadastrais, anuências, processamento de curvas e procedimentos oficiais continuam sendo trabalhos específicos; a divisão geométrica não resolve sozinha essas etapas.
