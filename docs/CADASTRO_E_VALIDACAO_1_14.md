# Cadastro e validação — VÉRTIA 1.14.0

Revisão de 04/12/2026. A janela usa os dados da feição selecionada, o projeto, o perfil e os recursos cartográficos do QGIS.

## Cadastro e levantamento

**Dados cadastrais** reúne imóvel, proprietário/cliente, CPF/CNPJ, contatos, matrícula, município, cartório e SNCR. **Dados do levantamento** reúne pontos, caderneta, SRC, responsável técnico, ART/RRT, fontes, data, formato da folha e identificação dos vértices. O seletor da camada e o botão **Calcular e conferir resultados** ficam acessíveis em todas as abas. Resultados/documentos e desmembramento mantêm suas abas próprias.

Os campos continuam associados à camada e à feição no projeto. Use **Salvar serviço e projeto** para conservar o serviço em disco. A troca de imóvel recupera o cadastro correspondente.

## Clientes

Preencha os dados da pessoa e use **Salvar novo cliente**. O catálogo guarda nome, documento, telefone, e-mail e endereço em `vertia/clientes.json`, dentro da pasta do perfil QGIS. Ele permanece disponível ao abrir outros projetos com o mesmo perfil. Matrícula, identificação do imóvel e opções de cálculo pertencem ao serviço.

Selecione um cadastro e use **Carregar cliente**. A prévia permite conferir os valores e escolher quais campos aplicar. Um cadastro carregado integralmente pode ser alterado por **Atualizar cliente**; **Novo cliente** prepara o formulário para uma pessoa diferente. Nomes iguais recebem identificadores próprios. A gravação usa substituição atômica; um catálogo corrompido é informado e preservado.

Para localizar ou copiar o catálogo, abra a pasta do perfil pelo menu de perfis do QGIS e procure `vertia/clientes.json`.

## Preenchimento pelos atributos da camada

Um novo serviço preenche campos vazios a partir de atributos reconhecidos da feição. Dados recuperados de um serviço salvo têm prioridade. O botão **Conferir e preencher pelos atributos da camada** mostra valor atual, proposta e atributo de origem; campos já preenchidos começam desmarcados. O usuário pode selecionar substituições nessa prévia.

O reconhecimento aceita nomes explícitos, acentos, variações de caixa e alguns prefixos SIGEF/SNCI. Valores conflitantes para um mesmo campo ficam pendentes de conferência. A origem e o valor importados acompanham o serviço; a edição manual do valor retira essa indicação de origem.

| Atributo reconhecido | Campo do VÉRTIA |
|---|---|
| `nome_area`, `denominacao`, `nome_imovel` | Imóvel |
| `registro_m`, `matricula`, `numero_matricula` | Matrícula |
| `codigo_imo`, `cod_imov` com 13 dígitos | Código INCRA/SNCR |
| `rt` com quatro caracteres alfanuméricos | Código do credenciado |
| `art`, `art_rrt`, `numero_art` | ART/RRT |
| `proprietario`, `detentor`, `titular` | Proprietário, quando o atributo existe |
| `cpf_cnpj`, `cpf_detentor`, `cpf_proprietario` | Documento, quando disponível |

Um código numérico de município requer sua identificação própria; ele não preenche o nome do município. Código de parcela ou certificação não é matrícula/SNCR, e data de aprovação não é data do levantamento. Atributos pessoais podem estar ausentes nas camadas públicas.

Os significados foram conferidos no [manual SIGEF/INCRA](https://sigef.incra.gov.br/documentos/manual/) e no [esquema da base pública INCRA/SIGEF publicado pelo IBAMA](https://pamgia.ibama.gov.br/server/rest/services/01_Publicacoes_Bases/lim_imovel_sigef_publico_a/FeatureServer/10?f=pjson). O preenchimento utiliza os atributos já carregados na camada do QGIS.

## Fuso UTM pela localização

A sugestão transforma uma cópia da geometria para longitude/latitude pelo QGIS, determina fuso e hemisfério e consulta os SRCs disponíveis. Os registros SIRGAS 2000 compatíveis com a localização têm preferência; a alternativa WGS 84 é identificada quando necessária. O cálculo trata antimeridiano e as exceções UTM de Noruega/Svalbard e informa imóveis que atravessam fuso ou equador.

O botão **Usar UTM detectado** aplica a sugestão ao SRC de cálculo. O seletor nativo permanece disponível para uma escolha técnica diferente. A camada e suas coordenadas originais são preservadas. A detecção exige SRC de origem válido e localização entre 80°S e 84°N. A área de uso dos registros EPSG é uma referência aproximada que também precisa de conferência no local do trabalho.

## Diagnóstico e relatório

**Conferir geometria do imóvel** apresenta topologia inválida, cruzamentos, partes múltiplas, furos, curvas, coordenadas não finitas, vértices repetidos, segmentos nulos e problemas de SRC. Problemas incompatíveis com o cálculo impedem o processamento. Bicos e segmentos muito pequenos recebem avisos com seus critérios heurísticos; a geometria permanece intacta.

Após calcular, o resumo mostra conferências consistentes, divergências e controles sem dados. **Conferir / exportar relatório técnico** detalha observado, esperado, diferença, unidade, tolerância e critério. Há exportação em JSON para rastreabilidade e HTML legível, que pode ser aberto e impresso no navegador.

A validação recompõe área por Gauss em origem local, perímetro, lados, conectividade, coordenadas, azimutes, rumos, ângulos internos, suas representações DMS e fechamento matemático. Também confere os vínculos registrados com a geometria quando estão disponíveis. Os controles usam tolerâncias computacionais explícitas; resíduos e critérios de caderneta continuam separados. Precisão de campo e certificação SIGEF dependem de seus procedimentos próprios.

## Validação da versão

O ambiente de referência é Windows com QGIS 3.44.12 e Python 3.12.13. A suíte completa passou com 309 testes em 04/12/2026. Após o ajuste final dos rótulos do relatório, as 43 verificações afetadas foram repetidas e aprovadas. O Bandit analisou os 19 módulos de execução sem ocorrências. Os resultados, a análise do instalador e os logs estão em `tests/RESULTADOS.md` e `docs/validacao/`.

As prévias fictícias das abas e relatórios ficam em `output/vertia_1_14/interface/`. Para reproduzi-las, execute `python tests/visual/render_dialog.py`. Outras versões e sistemas precisam de execução própria; esta revisão mantém a faixa QGIS 3 declarada nos metadados.
