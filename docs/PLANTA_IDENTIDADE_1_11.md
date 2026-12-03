# Identidade da planta — VÉRTIA 1.11.0

Revisão de 02/12/2026. A composição aproxima a planta da identidade VÉRTIA: verde e cobre em detalhes contidos, mapa em destaque e dados técnicos organizados em um carimbo compacto. Os elementos continuam editáveis no Gerenciador de Layouts do QGIS.

## Direção visual

O verde escuro organiza os títulos, as linhas principais e o limite do imóvel. A marca aparece em branco sobre um bloco verde, acompanhado de filete cobre. O cobre também marca a separação vertical junto ao título, com fundo da folha predominantemente branco e texto em grafite. A cor complementa a hierarquia de tamanhos, pesos e posições; a leitura dos dados não depende somente dela.

O nome do imóvel recebe destaque em um título maior, acompanhado do tipo de documento e do município. A data de emissão fica no rodapé, reduzindo a repetição de informações. A assinatura VÉRTIA funciona como identificação da peça. O mapa conserva o espaço principal da folha, com limite definido, preenchimento discreto e vértices reconhecíveis.

## Carimbo e hierarquia técnica

A revisão reúne identificação, medidas, referência cartográfica e assinaturas em uma organização mais compacta. Um fundo suave unifica o carimbo e uma faixa verde identifica o cadastro do imóvel. Rótulos menores e valores destacados facilitam encontrar imóvel, proprietário, área, perímetro e responsável técnico. A tabela usa cabeçalho verde com texto branco, distinguindo os nomes das colunas dos valores.

Nomes extensos são medidos na largura disponível e palavras longas podem ser quebradas. Quando o cadastro não cabe no carimbo, a planta acrescenta uma folha complementar com os dados integrais. Um título que excede o espaço recebe abreviação visível; sua íntegra também é conservada no complemento. O roteiro continua usando folhas de continuação quando necessário.

As linhas de assinatura identificam os papéis das partes e o registro profissional CREA; os nomes permanecem no cadastro. Essa separação evita repetir textos extensos junto às linhas de assinatura e conserva a associação entre identificação e responsabilidade.

O mapa prioriza o contorno, os códigos dos vértices e as distâncias. Azimutes, rumos, ângulos, coordenadas, limites e confrontantes permanecem disponíveis no roteiro e nas demais peças. Escala, grade, situação e diagrama dos nortes continuam sendo elementos de referência da planta. O quadro dos nortes preserva a geometria anterior das setas e seus vínculos cartográficos.

A barra de escala gráfica acompanha o mapa. O texto da escala no carimbo é sincronizado pelo comando **Atualizar Planta**; uma mudança manual de zoom exige nova atualização e conferência antes da exportação.

## Aplicação e compatibilidade

Crie novamente a planta para receber a composição 1.11.0. Projetos e layouts anteriores mantêm seu desenho; atualizar a geometria de uma planta existente conserva seus elementos e os deslocamentos manuais compatíveis dos rótulos. A nova identidade não exige migrar os serviços já salvos.

O diretório e o identificador técnico `pyqgis_agrimensura` permanecem. O pacote da versão é `dist/pyqgis_agrimensura-1.11.0.zip`.

A revisão visual não altera o método planimétrico, o ajuste da caderneta, o cadastro de confrontantes nem os critérios de conferência do desmembramento. As medidas continuam expressas no SRC projetado escolhido. As referências e os limites técnicos permanecem documentados em [REFERENCIAS_TECNICAS.md](REFERENCIAS_TECNICAS.md), [PESQUISA_E_ROADMAP.md](PESQUISA_E_ROADMAP.md) e [DESMEMBRAMENTO.md](DESMEMBRAMENTO.md).

## Conferência da versão

Em 02/12/2026, a suíte completa concluiu **193 testes aprovados**, sem falhas ou testes ignorados, em 155,722 segundos. Ambiente: Windows, QGIS 3.44.12 e Python 3.12.13 da instalação QGIS. Comando: `python run_tests.py`. O log preservado está em `docs/validacao/testes_1_11_0.log`.

Quatro novos testes verificam preservação dos campos cadastrais, títulos e palavras muito extensos, dimensões físicas dos textos em A4 e separação entre as folhas do roteiro e da identificação complementar. Os testes existentes também conferem atualização das medidas, escala, rotação, persistência e isolamento entre imóveis.

Foram gerados seis PDFs e onze páginas de prévia PNG, sempre com dados fictícios:

| Amostra | Folhas |
|---|---:|
| A3, seis vértices | 1 |
| A4, seis vértices | 1 |
| A4, identificação extensa e fechamento Bowditch | 3 |
| A4, 120 vértices | 4 |
| A3, faixa vertical | 1 |
| A3, faixa horizontal | 1 |

As prévias foram conferidas quanto a títulos, carimbo, marca, nortes, assinaturas, recortes, tabelas e rodapés. A identificação extensa permanece íntegra na terceira folha de sua amostra, com chamada na primeira. A última linha do roteiro denso fecha V-120 em V-01. A presença da marca nas quatro páginas do caso denso foi verificada também nos arquivos PNG finais.

O PDF A4 principal, a folha complementar e a última página do roteiro denso foram rasterizados com Poppler para conferência da saída exportada. As amostras e o manifesto local ficam em `output/vertia_1_11/`; `preview.png` é a prévia principal obtida do próprio PDF. O utilitário para reproduzir as seis amostras está em `tests/visual/render_samples.py`.

O empacotamento valida 35 arquivos de distribuição. A compatibilidade com outras versões do QGIS e a composição de qualquer cadastro possível não foram demonstradas por estas amostras; confira a peça final antes de imprimir ou assinar.
