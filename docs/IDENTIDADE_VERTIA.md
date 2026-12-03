# VÉRTIA

## Topografia e território

Identidade desenvolvida em 29/11/2026. O nome parte da palavra vértice e acompanha a planta automática com uma assinatura curta e reconhecível. O nome do imóvel continua sendo o título principal da peça técnica.

O símbolo é uma poligonal irregular aberta com cinco vértices. O ponto cobre identifica a origem do traçado do símbolo, como referência visual ao início de um levantamento. A marca aparece no cabeçalho; no rodapé ficam a assinatura e a identificação das folhas. Os títulos recebem um pequeno traço verde no início do separador.

| Uso | Cor |
|---|---|
| Nome e títulos | Verde escuro `#344D42` |
| Poligonal e detalhes | Verde `#557563` |
| Marco de origem do símbolo | Cobre `#B38A63` |
| Texto | Grafite `#303A34` |
| Fundo | Branco `#FFFFFF` |

A tipografia principal é Arial. A marca usa caixa alta com espaçamento discreto. As cores e a espessura das linhas foram escolhidas para manter boa leitura em folhas A3 e A4, inclusive em impressão monocromática.

Arquivos vetoriais: `identity_mark.svg` contém o símbolo; `wordmark.svg` combina símbolo, nome e assinatura; `icon.svg` adapta a marca para a barra de ferramentas e o gerenciador de complementos.

Na planta, o símbolo é construído com vetores nativos do QGIS. Ele não depende de caminhos externos para imagens e permanece no projeto salvo. Os campos técnicos, a classificação dos vértices e os dados do responsável são independentes da marca gráfica.

O menu e a janela passam a se chamar VÉRTIA. O diretório, as classes e o identificador técnico `pyqgis_agrimensura` permanecem para preservar a compatibilidade das instalações e dos relatórios.

## Conferência da versão 1.8.2

Os 58 testes passaram no QGIS 3.44.12. A inspeção visual cobriu oito páginas: A3 simples (uma), A4 simples (uma), A4 com 120 vértices (quatro) e A4 com identificação extensa e fechamento (duas). Os alinhamentos aparecem uma vez, sem lacunas. A marca e os rodapés foram conferidos também nas continuações.

O pacote ZIP passou pela verificação de recursos/fontes e pelo ciclo de carregamento e descarregamento em processo PyQGIS separado. Os SVGs são vetores editáveis; a prévia das plantas usa dados inteiramente fictícios.
