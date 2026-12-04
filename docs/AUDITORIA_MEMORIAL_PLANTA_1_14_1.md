# Auditoria de cálculos e consistência documental — 1.14.1

Revisão de 04/12/2026, no QGIS 3.44.12/Windows com Python 3.12.13. O objetivo é conferir os valores calculados e verificar se memorial, roteiro e planta apresentam os mesmos dados.

## Referências matemáticas

Os novos testes usam figuras com resultados conhecidos, soluções racionais de Bowditch e verificações por métodos diferentes dos usados na produção. Incluem translação, rotação, escala, troca do início do anel, inversão do caminhamento, concavidade, coordenadas negativas/grandes e entradas inválidas.

| Referência | Área esperada | Perímetro esperado |
|---|---:|---:|
| Quadrado de lado 12 m | 144 m² | 48 m |
| Retângulo 30 × 40 m | 1.200 m² | 140 m |
| Triângulo retângulo 3–4–5 m | 6 m² | 12 m |
| Contorno em L, 6 × 6 m menos recorte 4 × 4 m | 20 m² | 24 m |
| Retângulo com Bowditch e resíduo E/N de 9/12 mm | 600277527/500075 m² | 140,02099881088784 m |

No último caso, a área esperada é 1.200,3749977503373 m². A geração das peças de referência obteve 1.200,3749977946281 m² e perímetro 140,02099881021837 m; as diferenças são inferiores a 0,000001 m² e 0,00000001 m. Essas tolerâncias tratam ponto flutuante, não precisão de campo.

A conferência geográfica também compara interfaces QGIS e GDAL/OSR, com ordem de eixos explícita. Ambas usam PROJ: essa comparação confere a integração e não representa um segundo motor geodésico independente. Há ainda uma referência analítica no meridiano central/equador.

## Comparação entre peças

O teste lê o TXT, o XML do DOCX efetivamente gravado e o CSV. Na planta, confere os rótulos, as feições e geometrias da camada do roteiro, as colunas/linhas da tabela nativa e o SVG realmente exportado. São conferidos cadastro, SRC, área/perímetro/hectares, códigos, N/E, distâncias, azimutes, rumos, ângulos, limites, confrontantes e coordenadas geográficas.

Há casos A3/A4, retrato/paisagem, vértice inicial no extremo norte, códigos do credenciado, caderneta com resíduos e 120 vértices com roteiro paginado. O PDF nativo usa texto convertido em contornos; a inspeção do texto renderizado usa SVG com texto nativo da mesma planta. PDFs representativos são renderizados com Poppler para conferir a apresentação. O DOCX é auditado pelo conteúdo do arquivo; sua aparência no Word/LibreOffice não é certificada por essa leitura.

As precisões de exibição são distintas e entram na comparação:

| Dado | Memorial | Planta | CSV |
|---|---|---|---|
| N/E e distâncias | 2 casas decimais | 2 casas decimais | 3 casas decimais |
| Área em m² e perímetro | 2 casas decimais | 2 casas decimais | Coordenadas/lados com 3 casas |
| Área em hectares | 4 casas decimais | 2 casas decimais | Não é resumo de área |
| Latitude/longitude | 8 casas em graus | DMS ao segundo inteiro | 8 casas em graus |

Uma diferença que decorre apenas dessas precisões é tratada como arredondamento. Por exemplo, DMS ao segundo tem resolução diferente de graus com oito casas. A área em m² e as coordenadas planas continuam disponíveis para a conferência mais detalhada.

## Divergências encontradas e correções

1. **Cadastro desatualizado na planta:** depois de alterar proprietário/matrícula, o memorial recebia o dado novo, enquanto o PDF podia aproveitar o carimbo antigo. Agora o layout registra vínculo com o cadastro e o conteúdo documental. Ao mudar dados que afetam título/carimbo, o plugin pede a criação de uma nova planta antes de exportar. A interrupção preserva a planta anterior.
2. **Confrontantes desatualizados:** mudanças em limites/confrontantes não alteram o SHA256 da geometria. A exportação cadastral agora recalcula e sincroniza a tabela antes do PDF. Também recompõe valores numéricos da planta e detecta mudanças de IDs/SRC que exigem recriação, preservando escala, extensão e deslocamentos compatíveis.
3. **Código de vértice cortado no roteiro A4 retrato:** o conteúdo existia na camada e no SVG, mas não cabia na célula impressa. A auditoria visual identificou o corte. A tabela agora mede a largura dos códigos e redistribui o espaço livre; códigos maiores recebem quebras apenas na apresentação. Fonte de pelo menos 7 pontos, hífens e IDs originais são preservados. A regressão verifica largura de cada linha, código de 40 caracteres, atualização e persistência XML. O PDF corrigido foi conferido por Poppler.

As regressões cobrem ainda atualização por edição da camada ou do provider, mudança de imóvel, SRC personalizado, novo vértice e dados de tabela/área modificados manualmente. As peças são exportadas pelo diálogo real.

## Reprodução e limites

```powershell
python run_tests.py --pattern test_calculation_audit.py
python run_tests.py --pattern test_document_consistency.py
python run_tests.py --pattern test_document_freshness_audit.py
python tests/visual/render_document_audit.py
python run_tests.py
```

As peças fictícias ficam em `output/auditoria_1_14_1/`: TXT, DOCX, CSV, JSON/HTML, PDF, SVG e PNG. O conjunto tem quatro casos e seis páginas de planta. A bateria completa passou com 338 testes em 342,766 segundos. O Bandit analisou os 19 módulos sem ocorrências. Resultados, análise do pacote e logs estão em `tests/RESULTADOS.md` e `docs/validacao/`.

O escopo comprovado é o cálculo planimétrico e o fluxo de emissão do plugin nos casos testados. A auditoria não atribui precisão observada ao levantamento nem equivale à certificação SIGEF.
