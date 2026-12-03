# Validação da versão 1.8.0

Data: 28/11/2026. Ambiente usado: Windows, QGIS 3.44.12 LTR e Python 3.12 da instalação OSGeo4W. Esta é uma verificação de software com dados sintéticos e referências conhecidas, sem atribuição de certificação técnica ou cadastral.

## Alterações verificadas

- Validação de SRC de origem e destino, coordenadas finitas, topologia, ordem dos pontos, limites curvos e seleção inequívoca do imóvel.
- Área, perímetro, distâncias e azimutes identificados como medidas planas de quadrícula; latitude/longitude identificadas separadamente como SIRGAS 2000.
- Leitura rigorosa de ângulos/CSV, Bowditch com registro de observações, correções e lados finais; tolerâncias e referência configuráveis.
- Caderneta gravada em atributo persistente do GeoPackage e vinculada à geometria e ao SRC do ajuste. Mudanças tornam os resíduos históricos, sem reutilizá-los como precisão atual.
- Relatório técnico JSON com versão, método, WKT, identificação da geometria, dados, observações e pendências. Falha de serialização não trunca um arquivo existente.
- Correção dos atributos WordprocessingML do DOCX e identificação do imóvel, métodos e referências no Word/CSV.
- Correção do coeficiente magnético `h(8,7)` e da fórmula do raio geocêntrico no WMM2025.
- Curvas de nível com banda selecionável, NoData respeitado e referência altimétrica registrada.
- Independência das camadas auxiliares entre plantas e paginação do roteiro pela capacidade efetiva dos quadros.
- Interface com abas para dados e resultados, mantendo os comandos acessíveis em telas pequenas.
- Empacotamento com lista explícita de recursos, validação de fontes e checksum SHA256.

## Testes automatizados

Comando: `python run_tests.py`. O runner carrega o ambiente da instalação QGIS; `--no-qgis` permite executar separadamente as famílias independentes do GIS.

| Família | Casos | Evidência principal |
|---|---:|---|
| Caderneta | 11 | Decimais/DMS, entradas inválidas, CSV, tolerâncias, Bowditch, observações conservadas |
| Geometria estendida | 14 | Concavidade em ambos os sentidos, SRC customizado/geocêntrico, topologia, ordem, avisos cartográficos |
| Geometria original | 4 | Azimutes cardeais, campo de ordem, quadrado de área/perímetro conhecidos |
| Layout e curvas | 4 | Plantas independentes, SRC personalizado, banda 2 com NoData, 120 vértices sem perda de linhas |
| Word/CSV e WMM | 6 | XML Word, conteúdo das exportações, WKT personalizado, seis vetores NOAA, entradas magnéticas inválidas |
| Empacotamento | 4 | Recursos/importações, metadados, ZIP determinístico e checksum |
| Relatório técnico | 6 | Pendências, separação do fechamento de campo, snapshot, JSON estrito e gravação sem perda |
| Fluxos integrados | 8 | Seleção, persistência GeoPackage, metadados corrompidos, invalidação por edição/SRC, diálogo Qt, identidade dos vértices |

Resultado do conjunto: **57 testes aprovados**. Alterações posteriores em qualquer componente exigem repetir os testes pertinentes antes de redistribuir o pacote.

## Conferência visual das plantas

As páginas foram renderizadas com fontes carregadas no Qt e inspecionadas: planta A3 de seis vértices (uma folha), planta A4 de 120 vértices (quatro folhas) e planta A4 com resumo de fechamento (duas folhas). Foram corrigidos os recortes do carimbo A4, os glifos de ângulo, os cabeçalhos e a paginação. Os ângulos permanecem no roteiro completo e no memorial; o mapa usa códigos dos vértices para reduzir sobreposição de etiquetas.

O pacote foi extraído em pasta temporária e importado por um processo PyQGIS novo, verificando `classFactory`, criação da ação/menu e descarregamento. Essa conferência não altera o perfil de plugins do usuário.

## Referências independentes dos testes

- [NOAA — valores de teste do WMM2025](https://www.ncei.noaa.gov/sites/g/files/anmtlf171/files/2025-02/WMM2025testvalues.pdf): seis casos ao nível do elipsoide, nas épocas 2025,0 e 2027,5. Comparação dentro do arredondamento publicado: 0,0051° para declinação e 0,051 nT para intensidade horizontal.
- [USACE — EM 1110-1-1005, seção 3-10](https://www.publications.usace.army.mil/Portals/76/Publications/EngineerManuals/EM_1110-1-1005.pdf): sequência de compensação angular, distribuição do fechamento linear pelo comprimento dos lados e recálculo dos lados finais.
- [QGIS 3.44 — Geometry Handling](https://docs.qgis.org/3.44/en/docs/pyqgis_developer_cookbook/geometry.html): distinção entre cálculo plano em `QgsGeometry` e cálculo elipsoidal configurado em `QgsDistanceArea`.

## Limites desta validação

As amostras de planta usam identificação fictícia e coordenadas sintéticas. Os testes não abrangem todos os comprimentos de nomes, resoluções de impressão, fontes, geometrias e provedores remotos possíveis. Outras versões do QGIS precisam de sua própria execução de testes.

O DOCX passou por verificação estrutural e de conteúdo. A renderização pelo Microsoft Word via COM não ficou disponível nesta sessão do Windows (erro 0x80070520, sessão de logon indisponível). Não há LibreOffice no runtime empacotado; não foi usada a instalação pessoal de LibreOffice. A aparência final do Word continua pendente de conferência no editor de documentos.

O cálculo rural em SGL/Puissant, dados de método/precisão por vértice, planilha oficial SIGEF, conversão de altitudes e fluxos de desmembramento/anuência continuam no [plano de evolução](PESQUISA_E_ROADMAP.md). A aprovação de tolerâncias pelo operador não equivale a conformidade normativa.
