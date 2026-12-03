# Instalador VÉRTIA

[Baixar VÉRTIA 1.12.2](https://github.com/ir6866131-web/qgis/raw/refs/heads/main/releases/pyqgis_agrimensura-1.12.2.zip)

A versão 1.12.2 corrige os 11 acessos a enums indicados na verificação Qt6 da versão 1.12.1. No repositório de plugins do QGIS, envie este ZIP como **nova versão**, para executar novamente as verificações sobre o código corrigido.

No QGIS, abra **Complementos > Gerenciar e Instalar Complementos > Instalar a partir de ZIP**, escolha o arquivo baixado e instale. O pacote mantém o identificador `pyqgis_agrimensura` para atualizar a instalação existente.

O arquivo `.zip.sha256` ao lado do instalador permite conferir sua integridade. A pasta `releases/` contém o pacote instalável, enquanto o código-fonte completo, os testes e a documentação estão disponíveis na raiz do repositório.

Ambiente validado: Windows, QGIS 3.44.12 e Python 3.12.13. A versão tem 220 testes aprovados. A matriz completa de outras versões e sistemas ainda precisa de validação; consulte o README principal para os limites conhecidos.

Para reproduzir o pacote, execute `python build_plugin.py` na raiz do projeto. Para executar os testes, use `python run_tests.py` com QGIS instalado.
