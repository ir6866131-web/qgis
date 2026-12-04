# Instalador VÉRTIA

[Baixar VÉRTIA 1.13.0](https://github.com/ir6866131-web/qgis/raw/refs/heads/main/releases/pyqgis_agrimensura-1.13.0.zip)

A versão 1.13.0 redesenha as plantas em retrato com mapa em largura completa, faixa de referências e carimbo compacto. A orientação automática acompanha a proporção do imóvel e o tamanho automático considera o espaço ocupado pela identificação. A nova composição se aplica às plantas criadas novamente; layouts anteriores preservam seu desenho e escala ao usar **Atualizar Planta**.

Mantém a abertura nativa de documentação com `QDesktopServices`, introduzida na 1.12.3, e as correções dos 11 acessos a enums da 1.12.2. Na 1.13.0, a análise Bandit dos 15 módulos de execução também terminou sem ocorrências. No repositório de plugins do QGIS, o pacote atualizado deve ser enviado como **nova versão**, para executar as verificações sobre o código atual.

No QGIS, abra **Complementos > Gerenciar e Instalar Complementos > Instalar a partir de ZIP**, escolha o arquivo baixado e instale. O pacote mantém o identificador `pyqgis_agrimensura` para atualizar a instalação existente.

O arquivo `.zip.sha256` ao lado do instalador permite conferir sua integridade. A pasta `releases/` contém o pacote instalável, enquanto o código-fonte completo, os testes e a documentação estão disponíveis na raiz do repositório.

Ambiente de referência: Windows, QGIS 3.44.12 e Python 3.12.13. A suíte completa passou com 232 testes; os resultados e a conferência visual estão em `tests/RESULTADOS.md`. A matriz completa de outras versões e sistemas ainda precisa de validação; consulte o README principal para os limites conhecidos.

Para reproduzir o pacote, execute `python build_plugin.py` na raiz do projeto. Para executar os testes, use `python run_tests.py` com QGIS instalado.
