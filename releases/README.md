# Instalador VÉRTIA

[Baixar VÉRTIA 1.14.1](https://github.com/ir6866131-web/qgis/raw/refs/heads/main/releases/pyqgis_agrimensura-1.14.1.zip)

A versão 1.14.1 corrige a sincronização dos dados documentais e a legibilidade dos códigos na tabela da planta. Veja a [auditoria](../docs/AUDITORIA_MEMORIAL_PLANTA_1_14_1.md).

A versão 1.14.0 acrescenta catálogo local de clientes, preenchimento cadastral pelos atributos da feição com conferência e origem, sugestão explícita de UTM e validação numérica com diagnóstico geométrico nos relatórios JSON/HTML. A janela separa dados cadastrais e dados do levantamento. Veja o [guia da versão](../docs/CADASTRO_E_VALIDACAO_1_14.md).

Mantém o retrato da 1.13.0, com mapa em largura completa, faixa de referências e carimbo compacto. A orientação automática acompanha a proporção do imóvel e o tamanho automático considera o espaço ocupado pela identificação. Layouts anteriores preservam seu desenho e escala ao usar **Atualizar Planta**.

Mantém a abertura nativa de documentação com `QDesktopServices`, introduzida na 1.12.3, e as correções dos 11 acessos a enums da 1.12.2. Na 1.14.0, o Bandit analisou os 19 módulos de execução sem ocorrências. No repositório de plugins do QGIS, o pacote atualizado deve ser enviado como **nova versão**, para executar as verificações sobre o código atual.

No QGIS, abra **Complementos > Gerenciar e Instalar Complementos > Instalar a partir de ZIP**, escolha o arquivo baixado e instale. O pacote mantém o identificador `pyqgis_agrimensura` para atualizar a instalação existente.

O arquivo `.zip.sha256` ao lado do instalador permite conferir sua integridade. A pasta `releases/` contém o pacote instalável, enquanto o código-fonte completo, os testes e a documentação estão disponíveis na raiz do repositório.

Ambiente de referência: Windows, QGIS 3.44.12 e Python 3.12.13. A versão 1.14.1 passou com 338 testes e análise Bandit dos 19 módulos sem ocorrências. A comparação de cálculos, Word, CSV e planta está em `tests/RESULTADOS.md`. A matriz completa de outras versões e sistemas ainda precisa de validação. As correções de enums não representam compatibilidade completa com QGIS 4; consulte o README principal para os limites conhecidos.

Para reproduzir o pacote, execute `python build_plugin.py` na raiz do projeto. Para executar os testes, use `python run_tests.py` com QGIS instalado.
