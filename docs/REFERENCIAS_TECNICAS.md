# Referências técnicas para o plugin PyQGIS Agrimensura

> Documento de apoio técnico. **Não substitui** norma vigente, legislação municipal/estadual/federal, ART/RRT, nem exigências do cartório, prefeitura, INCRA/SIGEF ou outro órgão competente. Sempre confirme a versão atual da norma e o termo de referência do órgão receptor.

Pesquisa de fontes e decisões de implementação atualizada em 28/11/2026: [Pesquisa e plano de evolução](PESQUISA_E_ROADMAP.md). As edições e erratas da ABNT precisam de confirmação no catálogo/acervo autorizado; os critérios numéricos informados no plugin não recebem aprovação normativa automática.

## 1. Normas e marcos legais (verificar versão vigente)

| Tema | Referência | Observação prática |
|---|---|---|
| Levantamento topográfico | **ABNT NBR 13133:2021** - Execução de levantamento topográfico - Procedimento | Define procedimentos para levantamentos planimétricos, altimétricos e planialtimétricos; produtos, precisão, referências e documentação. |
| Rede cadastral municipal | **ABNT NBR 14166** - Rede de referência cadastral municipal - Procedimento | Referência para apoio cadastral municipal; verificar edição vigente. |
| Representação gráfica | **ABNT NBR 6492** / normas cartográficas aplicáveis | Não é norma topográfica, mas ajuda em padronização gráfica; confirmar norma exigida pelo órgão. |
| Georreferenciamento rural | **Lei 10.267/2001**, **Decreto 4.449/2002**, **Norma Técnica para Georreferenciamento de Imóveis Rurais (INCRA/NTGIR)** | Exigências específicas para certificação SIGEF: vértices, códigos, precisão, memorial, planta, ART/RRT, dados cadastrais. |
| Registros públicos | **Lei 6.015/1973** (Lei de Registros Públicos) | Requisitos para desmembramento, remembramento, averbação, matrícula e peças registrais variam conforme serviço registral e legislação municipal. |
| Responsabilidade técnica | **Lei 6.496/1977**, normas do CREA/CAU conforme profissional | ART/RRT obrigatória conforme ato técnico e conselho competente. |

## 2. Fórmulas e controles de campo/escritório

### 2.1 Azimute de quadrícula
Para um alinhamento do ponto A para B, com coordenadas planas (E, N):

- `ΔE = E_B - E_A`
- `ΔN = N_B - N_A`
- `Az = atan2(ΔE, ΔN)` (resultado em radianos; converter para graus)
- Se `Az < 0`, `Az = Az + 360°`

Convenção: `0°` = Norte da quadrícula, crescente no sentido horário; `90°` = Leste; `180°` = Sul; `270°` = Oeste. As distâncias, áreas e perímetros deste fluxo são planos no SRC projetado. Não equivalem automaticamente aos cálculos de SGL/Puissant especificados no [MTGIR do INCRA](https://sigef.incra.gov.br/static/documentos/manual_geo_imoveis.pdf).

### 2.2 Rumo
Rumo é o ângulo agudo (0° a 90°) medido a partir do eixo Norte/Sul para Leste/Oeste, por quadrante:

| Quadrante | Intervalo de azimute | Rumo |
|---|---:|---|
| NE | 0° < Az < 90° | `R = Az`, NE |
| SE | 90° < Az < 180° | `R = 180° - Az`, SE |
| SW | 180° < Az < 270° | `R = Az - 180°`, SW |
| NW | 270° < Az < 360° | `R = 360° - Az`, NW |

Casos cardeais: N, E, S, W.

### 2.3 Distância horizontal
- `D = sqrt(ΔE² + ΔN²)`

### 2.4 Projeções
- `ΔE = D * sen(Az)`
- `ΔN = D * cos(Az)`

### 2.5 Erro de fechamento angular (poligonal fechada)
Para `n` vértices/ângulos internos:

- Soma teórica (polígono): `Σα_teórica = (n - 2) * 180°`
- Erro angular: `e_α = Σα_observada - Σα_teórica`
- Correção uniforme por ângulo: `c_α = -e_α / n` (quando aplicável)

Tolerância angular depende de norma, instrumento, método e especificação do serviço. **Não usar tolerância fixa sem fundamentação técnica.** Registrar a tolerância adotada e sua referência.

### 2.6 Erro de fechamento linear
- `e_E = ΣΔE`
- `e_N = ΣΔN`
- `e_linear = sqrt(e_E² + e_N²)`
- Precisão relativa: `p = 1 : (P / e_linear)`, onde `P` é o perímetro.

### 2.7 Compensação linear (Bowditch)
Distribuição proporcional ao comprimento dos lados:

- `c_Ei = -e_E * (Di / P)`
- `c_Ni = -e_N * (Di / P)`

Usar quando o método for adequado à poligonal e aos erros observados. Registrar método, resíduos e critério de aceitação.

Na versão 1.8.0, a importação oferece tolerância angular total em segundos e precisão relativa mínima 1:N. Quando um critério é definido e excedido, a criação da poligonal é bloqueada. É necessário informar a referência do critério preenchido. O JSON preserva ângulos e distâncias observados, parâmetros, correções e lados finais. Uma figura fechada por construção não comprova precisão do levantamento nem precisão posicional dos vértices.

## 3. Planta planialtimétrica: checklist mínimo

A composição exata depende da NBR 13133, do termo de referência e do órgão receptor. Checklist prático:

### 3.1 Identificação e carimbo
- [ ] Título: “Planta Planialtimétrica” / “Planta Topográfica” / conforme objeto.
- [ ] Imóvel/área, proprietário/requerente, matrícula/cadastro (quando houver).
- [ ] Município/UF, localidade/endereço/referência.
- [ ] Responsável técnico, formação, registro profissional (CREA/CAU), ART/RRT.
- [ ] Data do levantamento, data da planta, revisão/versão.
- [ ] Escala gráfica e numérica; formato da folha (A4/A3/A2/A1/A0).
- [ ] Sistema de referência: datum/referencial, SRC/EPSG, projeção, fuso/meridiano central, unidades.
- [ ] Origem dos dados: levantamento de campo, base cartográfica, MDE, fontes e datas.
- [ ] Observações/limitações e convenções.

### 3.2 Elementos cartográficos
- [ ] Norte (seta/indicação de orientação).
- [ ] Escala gráfica (barra) legível na impressão.
- [ ] Legenda completa de símbolos, linhas, hachuras e camadas.
- [ ] Grade/coordenadas com anotação legível.
- [ ] Moldura, carimbo e área útil organizada.

### 3.3 Conteúdo planimétrico
- [ ] Limite do imóvel/poligonal principal com destaque.
- [ ] Vértices identificados; coordenadas e/ou tabela de vértices.
- [ ] Alinhamentos com azimute/rumo e distância (na planta ou roteiro).
- [ ] Confrontantes, tipo de limite (cerca, muro, rio, estrada etc.), quando aplicável.
- [ ] Benfeitorias, acessos, cercas, edificações, corpos d’água, servidões, APP, conforme escopo.
- [ ] Amarrações/referências quando exigidas.

### 3.4 Conteúdo altimétrico / planialtimétrico
- [ ] Curvas de nível com equidistância declarada e unidade.
- [ ] Curvas mestras destacadas e cotas legíveis.
- [ ] Pontos cotados relevantes (quando aplicável).
- [ ] Fonte do MDE/levantamento altimétrico, data e limitações.
- [ ] Indicação de datum vertical/referência altimétrica, quando aplicável.

### 3.5 Qualidade e consistência
- [ ] Geometria válida (sem auto-interseção, sem vértices duplicados indevidos).
- [ ] SRC projetado em metros para cálculos métricos.
- [ ] Fechamento angular/linear conferido e dentro da tolerância adotada.
- [ ] Textos legíveis na escala de impressão.
- [ ] Conferência final por responsável técnico.

## 4. Memorial descritivo: conteúdo recomendado

- Identificação do imóvel, proprietário, matrícula/transcrição, cadastro, município/UF.
- Responsável técnico, formação, conselho, ART/RRT.
- Sistema de referência geodésico/cartográfico (datum, SRC, fuso).
- Origem e data dos dados/levantamento.
- Área e perímetro com unidades claras.
- Descrição perímetro-vértice a perímetro-vértice: vértice, coordenadas, confrontante, tipo de limite, azimute/rumo, distância, até o vértice seguinte, fechando no início.
- Controle de fechamento/ajuste quando houver caderneta/poligonal.
- Observações sobre limitações, precisão, certificação e finalidade.
- Local, data e assinatura do responsável técnico.

## 5. Anuência, desmembramento e peças registrais

Requisitos variam por município, cartório e situação jurídica. Checklist geral:

### 5.1 Desmembramento / remembramento / unificação
- [ ] Consulta prévia à prefeitura/planejamento urbano.
- [ ] Verificar lei municipal de parcelamento, uso e ocupação, lote mínimo, testada mínima, área mínima.
- [ ] Matrícula atualizada e cadeia dominial.
- [ ] Planta e memorial descritivo das áreas resultantes e remanescente.
- [ ] ART/RRT do responsável técnico.
- [ ] Anuência dos confrontantes quando exigida.
- [ ] Anuência/manifestação de órgãos (quando aplicável): ambiental, patrimônio, concessionárias, INCRA, SPU, etc.
- [ ] Certidões negativas e documentos fiscais conforme exigência local.
- [ ] Protocolo no cartório de registro de imóveis após aprovação municipal.

### 5.2 Anuência de confrontante
- [ ] Identificar confrontante conforme matrícula/cadastro.
- [ ] Indicar alinhamento comum, extensão e tipo de divisa.
- [ ] Coletar assinatura e documentação do confrontante/representante.
- [ ] Quando houver discordância, registrar e tratar tecnicamente/juridicamente antes do protocolo.

## 6. Boas práticas no QGIS (organização)

- **Projeto**: salvar `.qgz` com nome claro; usar pastas separadas `dados/`, `saida/`, `layout/`, `referencia/`.
- **SRC**: trabalhar em SRC projetado local adequado (UTM/SIRGAS) para cálculo métrico; declarar datum.
- **Camadas**: nomear por função (`limite_imovel`, `vertices`, `curvas_nivel`, `hidrografia`, `edificacao`).
- **Simbologia**: limite principal destacado; camadas temáticas com hierarquia visual; legenda coerente.
- **Etiquetas**: evitar sobreposição; usar regras de prioridade; em planta densa, mover detalhe fino para tabela/roteiro.
- **Layouts**: usar modelo de composição; bloquear elementos fixos; escala gráfica vinculada ao mapa; grade em unidades do mapa.
- **Temas de mapa**: salvar tema para plantas temáticas e reprodutibilidade.
- **Validação**: usar `Verificar validade`, `Corrigir geometrias`, `Vértices duplicados`, `Simplificar` com cautela.
- **Exportação**: PDF 300 dpi; conferir paginação, fontes, legenda, escala e recortes antes de protocolar.
- **Rastreabilidade**: registrar fonte, data, operador, versão e parâmetros de processamento.

## 7. Lacunas atuais do plugin (para evolução)

- Não há fluxo específico para **anuência/desmembramento** (documentos, checklist, peças por área resultante).
- Memorial não separa claramente **planimétrico/planialtimétrico** nem campo para **datum vertical**.
- Há tolerâncias angular/linear configuráveis e referência do critério; faltam perfis normativos versionados, sustentados por consulta ao texto autorizado e validação independente.
- Layout precisa de checklist visual mais explícito para planta planialtimétrica (curvas mestras, pontos cotados, fonte MDE).
- Falta biblioteca de **modelos de prancha** e **padrões de camada/legenda**.
- O modo **rural geodésico SGL/Puissant** e o preenchimento validado da planilha oficial SIGEF ainda precisam ser implementados com os dados tridimensionais necessários.
- Os dados de **método e precisão posicional por vértice** ainda precisam de fluxo próprio; não devem ser derivados de tolerância de fechamento.
