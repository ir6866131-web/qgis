# Bateria de testes do VÉRTIA

Execute os comandos na pasta raiz do projeto. A suíte usa `unittest`, dados
sintéticos reproduzíveis e diretórios temporários. Ela não instala o plugin no
perfil pessoal do QGIS e não depende de serviços de rede.

## Executar tudo

```powershell
python run_tests.py
```

No Windows, o runner localiza o QGIS e inicia o Python e o ambiente da instalação.
Para escolher explicitamente uma instalação:

```powershell
$env:QGIS_ROOT = "C:\Program Files\QGIS 3.44.12"
python run_tests.py
```

Em um terminal que já tenha PyQGIS configurado, também é possível executar:

```powershell
python -m unittest discover -s tests -v
```

Uma execução com falhas termina com código diferente de zero. Aguarde o resumo
final `Ran ... tests` e `OK`; mensagens individuais de sucesso não significam
que toda a suíte terminou.

## Executar famílias específicas

| Arquivo | O que confere |
|---|---|
| `test_geometry_logic.py` | Figuras conhecidas, azimutes e sequência de pontos |
| `test_geometry_extended.py` | Concavidade, SRC, entradas inválidas e normalização documental |
| `test_geometry_properties.py` | Propriedades geométricas, transformações e oráculos numéricos independentes |
| `test_fieldbook.py` | Leitura da caderneta, ajuste e tolerâncias |
| `test_fieldbook_properties.py` | Figuras analíticas, invariâncias, Bowditch e combinações de formatos CSV |
| `test_subdivision.py` | Cortes, áreas-alvo, topologia e vértices compartilhados |
| `test_subdivision_properties.py` | Partições determinísticas, conservação e integridade da matriz |
| `test_subdivision_delivery.py` | Prévia, entrega real em lote, filtros, falhas e cancelamento |
| `test_service_store.py` | Persistência GeoPackage, FIDs e reabertura em outro processo |
| `test_service_resilience.py` | Cancelamentos, tentativas após falha, metadados e salvamentos repetidos |
| `test_dialog_freshness.py` | Atualidade das peças e isolamento entre imóveis |
| `test_workflows.py` | Seleção, diálogo real, caderneta e recálculo após edições |
| `test_layout_outputs.py` | Folhas, paginação, escala, auxiliares e curvas sobre raster sintético |
| `test_identity_layout.py` | Integridade dos cadastros extensos, dimensões dos textos e folhas complementares |
| `test_page_orientation.py` | Retrato e paisagem ISO, escolha automática, paginação, escala e reabertura dos vínculos |
| `test_portrait_legend.py` | Legenda temática com nomes longos, classes do tema, reabertura e limite de espaço sem corte |
| `test_portrait_composition.py` | Mapa em largura completa, carimbo dinâmico, faixa de referências e integridade da nova composição em retrato |
| `test_coordinate_grid.py` | Cruzes, coordenadas E/N realmente renderizadas, sinais, SRC personalizado, reabertura e migração da grade |
| `test_orientation_persistence.py` | Preferência por imóvel, legado e recuperação em projetos e entregas GeoPackage |
| `test_north_diagram.py` | Nortes, rotação, anotações e restauração dos vínculos |
| `test_outputs.py` | Estrutura Word, CSV e vetores publicados do modelo magnético |
| `test_export_resilience.py` | Caracteres especiais, precisão de saída e falhas de gravação JSON |
| `test_quality_report.py` | Relatório, pendências e separação entre geometria e observações |
| `test_client_registry.py` | Catálogo de clientes, UUID, homônimos, corrupção e gravação atômica |
| `test_cadastral_import.py` | Atributos SIGEF disponíveis, aliases, nulos, códigos e conflitos |
| `test_crs_detection.py` | Fuso/hemisfério UTM, SRC nativo, antimeridiano e limites de uso |
| `test_calculation_validation.py` | Oráculos numéricos, dados corrompidos, diagnóstico geométrico e JSON/HTML |
| `test_calculation_audit.py` | Referências analíticas, Bowditch racional, invariâncias e rejeição de entradas inválidas |
| `test_document_consistency.py` | Mesmos dados em TXT/DOCX/CSV e tabela/SVG da planta, incluindo todas as páginas |
| `test_document_freshness_audit.py` | Emissão real após alterações e prevenção de cadastro ou roteiro desatualizados no PDF |
| `test_cadastral_workflow.py` | Abas reais, clientes por serviço, preenchimento revisado, UTM e relatório |
| `test_packaging.py` | Conteúdo, metadados e reprodutibilidade do ZIP |
| `test_release_resilience.py` | Preservação do pacote anterior quando um build falha |
| `test_plugin_lifecycle.py` | Entrada do plugin, ação Qt e desconexão após descarregar |

Exemplo de família com QGIS:

```powershell
python run_tests.py --pattern test_service_resilience.py
```

As famílias de caderneta, relatórios, exportação e empacotamento usam apenas a
biblioteca padrão do Python. Para executá-las sem configurar o QGIS, escolha o
arquivo explicitamente:

```powershell
python run_tests.py --no-qgis --pattern test_fieldbook_properties.py
python run_tests.py --no-qgis --pattern test_export_resilience.py
python run_tests.py --no-qgis --pattern test_release_resilience.py
```

`--no-qgis` desativa a preparação do ambiente, não filtra automaticamente as
famílias dependentes do QGIS.

## Evidências e limites

Para reproduzir as amostras visuais A3/A4, inclusive cadastro extenso:

```powershell
python tests/visual/render_samples.py --output output/vertia_1_13/retrato --orientation Retrato
python tests/visual/render_samples.py --output output/vertia_1_13/paisagem --orientation Paisagem
python tests/visual/render_samples.py --output output/vertia_1_13/automatico --orientation Automática --only a3_faixa_vertical --only a3_faixa_horizontal
python tests/visual/render_samples.py --output output/vertia_1_13/tematico_retrato --orientation Retrato --thematic --only a4_6v --only a4_longo_fechamento
```

Os logs de validação preservados ficam em `docs/validacao/`.

Para conferir as abas e um relatório fictício da revisão 1.14.0:

```powershell
python tests/visual/render_dialog.py
```

As saídas ficam em `output/vertia_1_14/interface/`. A suíte desta revisão
passou com 309 testes; veja `RESULTADOS.md` para o registro completo.

A família da nova composição também pode ser executada separadamente:

```powershell
python run_tests.py --pattern test_portrait_composition.py
```

As amostras em `output/vertia_1_13/` são fictícias. A versão 1.13.0 passou com
232 testes em 04/12/2026. Consulte `RESULTADOS.md` para os comandos, a
conferência visual e os registros de segurança e compatibilidade.

Os testes verificam resultados analíticos, invariâncias, integridade dos dados e
falhas simuladas. Variações dentro de `subTest` são cenários do mesmo método;
o contador do `unittest` não os apresenta como testes adicionais.

As tolerâncias numéricas das asserções verificam cálculos computacionais. Elas
não atribuem precisão de campo nem aprovação normativa ao levantamento.
A validação deste ambiente usa Windows e QGIS 3.44.12; outras instalações precisam
de execução própria. A leitura estrutural do DOCX não verifica sua aparência no
Word ou no LibreOffice. A suíte do plugin fica em `tests/`; os estudos da pasta
`incendios_sete_cidades/` possuem testes separados.

O registro da execução ampliada e seus comandos estão em
[`RESULTADOS.md`](RESULTADOS.md).

A auditoria entre memorial e planta é reproduzida com
`python tests/visual/render_document_audit.py`. As peças fictícias ficam em
`output/auditoria_1_14_1/`; critérios e limites estão em
[`AUDITORIA_MEMORIAL_PLANTA_1_14_1.md`](../docs/AUDITORIA_MEMORIAL_PLANTA_1_14_1.md).
