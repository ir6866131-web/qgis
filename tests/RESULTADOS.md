# Validação atual — VÉRTIA 1.14.1

Em 04/12/2026, a bateria completa passou com **338 testes em 342,766 segundos**, sem falhas, erros ou testes ignorados. Ambiente: Windows, QGIS 3.44.12 e Python 3.12.13.

```powershell
python run_tests.py > docs/validacao/testes_1_14_1.log 2>&1
```

Foram acrescentados 29 métodos: 12 de referências matemáticas/Bowditch, 9 de consistência das peças e apresentação dos códigos, e 8 de atualidade documental pelo diálogo real. Esses métodos usam cenários internos, contados uma única vez. A família matemática abrange 109 cálculos válidos, 13 cadernetas válidas, rejeições de entradas inválidas e adulterações detectadas. A comparação documental confere 166 alinhamentos.

Os cálculos coincidiram com áreas, perímetros, direções e ângulos analíticos de quadrado, retângulo, triângulo 3–4–5 e contorno em L, sob mudanças de origem, escala, rotação e caminhamento. O Bowditch com resíduo 9/12 mm foi comparado a solução racional manual. Também foi conferida a integração geográfica por GDAL/OSR, que compartilha PROJ com QGIS; não se afirma independência desse motor geodésico.

Os testes comparam o conteúdo real de TXT, XML do DOCX e CSV com os rótulos, atributos/geometrias do roteiro, colunas/linhas da tabela QGIS e SVG exportado da planta. Cobrem A3/A4, retrato/paisagem, concavidade, credenciamento, caderneta e 120 vértices paginados. As casas decimais e o DMS próprios de cada saída são considerados na comparação.

A auditoria reproduziu e corrigiu três problemas: cadastro antigo no carimbo após edição; roteiro com confrontantes desatualizados no PDF; e corte de códigos de vértice em células estreitas no A4 retrato. A exportação agora verifica compatibilidade antes de escolher o destino e sincroniza os dados após confirmar a saída. Alteração de cadastro visível, SRC ou IDs incompatíveis exige recriação. Cancelar a escolha do arquivo preserva as auxiliares e a planta; a regressão existente também foi conferida na execução completa.

As peças fictícias em `output/auditoria_1_14_1/` têm quatro casos e seis páginas de planta, além de memoriais DOCX/TXT, CSV, JSON/HTML, SVG e PNG. Resultados de referência: retângulo 1200 m² / 140 m; L 20 m² / 24 m; Bowditch 1200,3749977503373 m² / 140,02099881088784 m. A geração foi concluída com zero divergências, e PDFs representativos foram renderizados por Poppler para inspeção visual, incluindo os códigos corrigidos. O Word foi auditado por seu conteúdo XML, não por renderização no aplicativo.

O Bandit 1.9.4 analisou os 19 módulos de execução com regras padrão: **zero ocorrências e zero erros**, sem supressões. Os relatórios da fonte e do ZIP extraído são `docs/validacao/bandit_1_14_1.json` e `bandit_pacote_1_14_1.json`; o carregamento do instalador e as regressões no pacote são registrados em `pacote_1_14_1.log`.

Critérios, casos e limites: [auditoria de memorial e planta](../docs/AUDITORIA_MEMORIAL_PLANTA_1_14_1.md). Esse resultado verifica o fluxo planimétrico nos casos e no ambiente descritos; não atribui precisão de campo nem certificação SIGEF.

## Histórico do cadastro e validação 1.14.0

Em 04/12/2026, a suíte completa passou com **309 testes em 373,773 segundos**, sem falhas, erros ou testes ignorados. Ambiente: Windows, QGIS 3.44.12 e Python 3.12.13.

```powershell
python run_tests.py > docs/validacao/testes_1_14_0.log 2>&1
```

São 77 métodos novos: catálogo de clientes (15), atributos cadastrais (12), detecção UTM (13), cálculo/diagnóstico/relatórios (26) e integração Qt (11). Variações de cenário não foram somadas como métodos adicionais. As 232 verificações anteriores permanecem na suíte.

O catálogo é exercitado com homônimos, UUID, atualização, arquivo corrompido, versões desconhecidas e falhas de gravação. O preenchimento cobre aliases do SIGEF disponíveis, origem, valores nulos, conflitos, campos manuais preservados, troca e reabertura de imóveis. A UTM é testada com SRCs nativos/customizados, hemisférios, 60 fusos, antimeridiano, exceções de Noruega/Svalbard e limites de latitude, mantendo as entradas intactas.

A conferência matemática usa oráculos de retângulos, concavidades, sentidos e dados propositalmente adulterados, incluindo DMS, rumos, vínculo WKT/WKB, valores não finitos e capacidade numérica. Os diagnósticos geométricos verificam topologia e tipos não suportados sobre cópias. O relatório continua distinguindo controle matemático, precisão de campo e critérios de caderneta; os critérios e tolerâncias computacionais ficam explícitos.

Após o ajuste dos rótulos legíveis de status, as três famílias afetadas foram repetidas no código final: **43 testes aprovados** (26 cálculos/diagnóstico/relatórios, 6 relatórios anteriores e 11 de interface). Os logs são `validacao_calculos_final_1_14_0.log`, `relatorio_final_1_14_0.log` e `cadastro_interface_final_1_14_0.log`, em `docs/validacao/`. Esses métodos já pertencem ao total de 309.

O Bandit 1.9.4 analisou os **19 módulos de execução**, com regras padrão: **zero ocorrências e zero erros**, sem supressões. A tradução de status evita a ambiguidade que fazia o scanner interpretar a chave de resultado como senha. O relatório da fonte está em `docs/validacao/bandit_1_14_0.json`; a varredura do ZIP extraído e seu carregamento isolado ficam em `bandit_pacote_1_14_0.json` e `pacote_1_14_0.log`.

As três abas foram renderizadas com Qt real e dados fictícios, incluindo cliente em catálogo temporário, sugestão UTM, resumo de cálculos e relatórios JSON/HTML. O comando reproduzível é `python tests/visual/render_dialog.py`, com saídas em `output/vertia_1_14/interface/` e log em `docs/validacao/interface_visual_1_14_0.log`. Os testes e essa renderização usam catálogo isolado.

Veja o [guia de cadastro e validação](../docs/CADASTRO_E_VALIDACAO_1_14.md). A matriz de outras versões e sistemas continua pendente de execução própria.

## Histórico da composição em retrato 1.13.0

Em 04/12/2026, a suíte completa passou com **232 testes em 249,093 segundos**, sem falhas, erros ou testes ignorados. Ambiente: Windows, QGIS 3.44.12 e Python 3.12.13.

```powershell
python run_tests.py > docs/validacao/testes_1_13_0.log 2>&1
```

Os 12 testes novos cobrem composição em retrato (6), legenda temática (3) e cantos da grade (3). Há cenários A4/A3 com imóveis altos, largos e quadrados, escolha automática, texto integral, fontes de pelo menos 7 pontos, medidas, atualização sem mudar escala, suplemento separado do roteiro, SVG com E/N, giro e zoom. A legenda conserva somente camadas/classes do tema, quebra nomes extensos, permanece editável e sobrevive à reabertura QGZ com estilos; conteúdo que excede a área interrompe a geração sem deixar layout parcial.

As amostras fictícias em `output/vertia_1_13/` incluem sete plantas cadastrais em retrato, duas em paisagem e quatro temáticas: **25 folhas** com estrutura PDF, dimensões ISO e arquivos PNG conferidos. PDFs representativos foram renderizados com Poppler e inspecionados, incluindo roteiro de 120 vértices, cadastro complementar e fontes extensas. A exportação PDF do Qt arredonda a dimensão ao ponto tipográfico (até aproximadamente 0,18 mm); o layout nativo mantém o tamanho ISO. O registro está em `docs/validacao/retrato_qa_1_13_0.log` e nos logs de renderização.

Um retrato A4 criado pelo ZIP real 1.12.3 foi reaberto em processo separado pela 1.13.0 e atualizado pelo diálogo do plugin. Seus 120 itens e duas folhas conservaram escala, enquadramento, dimensões, SVGs dos nortes e preferências manuais da grade. O registro está em `docs/validacao/legado_retrato_1_13_0.log`.

O Bandit 1.9.4 analisou os 15 módulos de execução com as regras padrão: **zero ocorrências e zero erros**. Relatório: `docs/validacao/bandit_1_13_0.json`. O instalador e sua varredura isolada são registrados em `docs/validacao/pacote_1_13_0.log` e `docs/validacao/bandit_pacote_1_13_0.json`.

Veja o [guia da composição em retrato](../docs/RETRATO_1_13.md). A validação efetiva continua restrita ao ambiente acima.

## Histórico da segurança 1.12.3

Em 02/12/2026, a suíte completa passou com **220 testes em 239,624 segundos**, sem falhas, erros ou testes ignorados. Ambiente: Windows, QGIS 3.44.12 e Python 3.12.13.

```powershell
python run_tests.py > docs/validacao/testes_1_12_3.log 2>&1
```

O Bandit 1.9.4 analisou os 15 módulos de execução com as regras padrão: quatro ocorrências no ZIP anterior 1.12.2 e **zero** no código corrigido. A varredura recursiva dos arquivos extraídos do ZIP final 1.12.3 também encontrou **zero ocorrências e zero erros**, nos mesmos 15 módulos. Os relatórios estão em `docs/validacao/bandit_1_12_2_baseline.json`, `bandit_1_12_3.json` e `bandit_pacote_1_12_3.json`.

A abertura da documentação foi conferida com o diálogo Qt real: abrir uma referência local com espaços e acentos, fechar sem abrir e tratar a recusa do aplicativo padrão. O registro está em `docs/validacao/documentacao_1_12_3.log`. Veja o [registro de segurança](../docs/SEGURANCA_1_12_3.md).

## Histórico dos enums 1.12.2

Em 02/12/2026, a suíte completa passou com **220 testes em 204,351 segundos**, sem falhas, erros ou testes ignorados. Ambiente: Windows, QGIS 3.44.12 e Python 3.12.13.

```powershell
python run_tests.py > docs/validacao/testes_1_12_2.log 2>&1
```

As referências dos 11 avisos de enum do relatório Qt6 da versão 1.12.1 foram substituídas pelos tipos explícitos em `service_store.py`, `subdivision_delivery.py` e `layout_generator.py`. Os testes existentes exercitam a gravação dos serviços, a entrega de parcelas, a legenda temática e o diagrama dos nortes. Uma auditoria AST dos padrões reportados confirma 11 ocorrências no ZIP anterior e zero no código corrigido. O verificador oficial completo será executado pelo site sobre a nova versão enviada. Veja o [registro da correção](../docs/COMPATIBILIDADE_ENUMS_1_12_2.md).

## Histórico da grade 1.12.1

Em 02/12/2026, a suíte completa passou com **220 testes em 217,800 segundos**, sem falhas, erros ou testes ignorados. Ambiente: Windows, QGIS 3.44.12 e Python 3.12.13.

```powershell
python run_tests.py > docs/validacao/testes_1_12_1.log 2>&1
```

Os oito testes novos em `test_coordinate_grid.py` conferem cruzes visíveis e rótulos E/N em A4/A3, retrato e paisagem, plantas cadastrais e temáticas, valores positivos e negativos, SRC projetado personalizado, intervalos submétricos e imóveis em faixa. A exportação SVG com texto nativo comprova os números e sufixos efetivamente renderizados. A reabertura e a rotação preservam a configuração; a migração da grade legada preserva escala, extensão e posição e respeita edições posteriores.

Os PDFs fictícios em `output/vertia_1_12_1/` foram conferidos em PNG e por renderização Poppler. O pacote foi extraído em pasta isolada, conferido contra os 36 arquivos da fonte e testado no QGIS: `classFactory`, `initGui`, grade em cruz, migração durante exportação PDF e `unload`. O registro está em `docs/validacao/pacote_1_12_1.log`.

## Histórico dos formatos 1.12.0

Em 02/12/2026, a bateria completa então disponível passou com **209 testes em 210,633 segundos**. Após acrescentar três verificações de orientação (ISO grandes, reabertura e escolha automática do tamanho), a família final de orientação foi executada integralmente: **11 testes em 40,518 segundos**, todos aprovados. São **212 métodos distintos validados**, sem falhas, erros ou testes ignorados. Oito testes de orientação aparecem nas duas execuções e foram contados uma única vez nesse total.

Ambiente: Windows, QGIS 3.44.12 e Python 3.12.13. Comandos executados:

```powershell
python run_tests.py > docs/validacao/testes_1_12_0.log 2>&1
python run_tests.py --pattern test_page_orientation.py > docs/validacao/orientacao_1_12_0.log 2>&1
```

Os novos conjuntos têm 11 testes de orientação e 8 de persistência. Cobrem A4 a A0 em retrato, escolha automática em imóveis altos/largos, tamanho automático com margem do mapa, continuação do roteiro e cadastro complementar, escala após atualização, projetos antigos, reabertura e callbacks dos nortes, preferências por imóvel e entrega real com PDF e GeoPackage.

A conferência visual utilizou PDFs fictícios em `output/vertia_1_12/`, com cadastro longo/extenso, roteiro de 120 vértices, formato automático e mapa temático. Páginas representativas foram renderizadas com Poppler e inspecionadas. Veja o [guia da versão](../docs/FORMATOS_DA_PLANTA_1_12.md).

## Histórico da composição 1.11.0

Em 02/12/2026, a suíte completa passou com **193 testes**, em **155,722 segundos**, sem falhas, erros ou testes ignorados. Ambiente: Windows, QGIS 3.44.12, Python 3.12.13.

Foram acrescentados quatro testes de integridade da nova composição da planta. O comando permanece `python run_tests.py`; o log preservado desta execução está em `docs/validacao/testes_1_11_0.log`.

A conferência das amostras A3/A4, dos cadastros extensos e das páginas de continuação está no [registro da versão 1.11.0](../docs/PLANTA_IDENTIDADE_1_11.md).

## Histórico da bateria ampliada 1.10.1

Execução de 02/12/2026, em Windows, QGIS 3.44.12 e Python 3.12.13 da instalação QGIS.

## Resultado conjunto

- Testes anteriores: 130.
- Testes adicionados: 59, em 7 arquivos novos.
- Total: **189 testes aprovados**, distribuídos em 20 famílias.
- Falhas, erros e testes ignorados: **0**.
- Tempo registrado pelo unittest: **134.573 segundos**.

```text
Ran 189 tests in 134.573s

OK
```

Comando executado na raiz do projeto, em PowerShell:

```powershell
New-Item -ItemType Directory -Force tmp | Out-Null
python run_tests.py > tmp/bateria_testes_20261202.log 2>&1
```

O processo terminou com código 0. O log completo desta execução está em
[`docs/validacao/bateria_1_10_1.log`](../docs/validacao/bateria_1_10_1.log).
O log foi preservado durante a limpeza dos temporários e não está incluído no pacote instalável.

## Novos conjuntos

| Arquivo | Métodos de teste |
|---|---:|
| `test_fieldbook_properties.py` | 21 |
| `test_geometry_properties.py` | 7 |
| `test_subdivision_properties.py` | 7 |
| `test_service_resilience.py` | 7 |
| `test_export_resilience.py` | 8 |
| `test_release_resilience.py` | 6 |
| `test_plugin_lifecycle.py` | 3 |
| **Total novo** | **59** |

As variações em subTest não foram somadas como testes adicionais. Os novos
casos incluem figuras analíticas, transformações geométricas, cadernetas,
conservação de áreas, ausência de sobreposição, cancelamentos, tentativas após
falha, caracteres especiais e preservação dos arquivos de entrega.

## Verificações complementares

- `python build_plugin.py --check`: 34 arquivos do pacote validados.
- Os 15 módulos Python de runtime continuam idênticos aos do ZIP 1.10.1.
- As famílias independentes do QGIS também passaram em execução isolada com
  `--no-qgis` (caderneta, resiliência de exportação e resiliência do build).
- Não foram alterados cálculos, telas ou funcionalidades do plugin nesta rodada.

Os avisos de APIs obsoletas do QGIS registrados no log não foram suprimidos.
O resultado se refere ao ambiente e aos dados sintéticos descritos. Não mede
cobertura de código, não verifica outras versões do QGIS e não substitui a
conferência visual do DOCX no editor nem a validação de levantamentos reais.

O catálogo completo e os comandos por família estão em [`README.md`](README.md).
