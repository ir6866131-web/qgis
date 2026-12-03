# Segurança da abertura de referências — VÉRTIA 1.12.3

A aba de segurança da versão 1.12.2 no repositório QGIS indicou três ocorrências na análise Bandit. A abertura da referência técnica usava `os.startfile` no Windows e, como alternativa, `subprocess.Popen` com `xdg-open`.

A versão 1.12.3 usa `QDesktopServices.openUrl` com `QUrl.fromLocalFile` para encaminhar o arquivo ao aplicativo padrão do sistema. A URL é criada a partir do caminho absoluto da referência distribuída com o plugin. Ao receber uma recusa do sistema, a interface apresenta um aviso ao usuário.

Essa API do Qt trata caminhos locais, espaços e caracteres acentuados e dispensa a escolha de um comando diferente para cada sistema operacional.

## Reprodução com Bandit

A análise local foi executada com **Bandit 1.9.4**, regras padrão, sobre exatamente os 15 módulos de execução distribuídos no ZIP:

| Pacote analisado | Módulos | Ocorrências |
|---|---:|---:|
| 1.12.2, antes da correção | 15 | 4 |
| 1.12.3, após a correção | 15 | 0 |

O scanner local encontrou `B404` (importação de subprocessos), `B606` (`os.startfile`), `B607` (executável sem caminho completo) e `B603` (chamada de subprocesso). A captura do site mostra três ocorrências; os números acima são os resultados da execução local com a versão e as opções registradas.

Os relatórios JSON completos estão em `docs/validacao/bandit_1_12_2_baseline.json` e `docs/validacao/bandit_1_12_3.json`. A mesma análise também deve ser conferida sobre os módulos extraídos do ZIP final.

Para reproduzir em um ambiente Python com Bandit instalado, execute na raiz do projeto:

```python
import subprocess
import sys
from build_plugin import RUNTIME_MODULES

subprocess.run([sys.executable, "-m", "bandit", "-f", "json", *RUNTIME_MODULES], check=True)
```

O conjunto de módulos é explícito para corresponder ao pacote instalado. As ferramentas de desenvolvimento, os estudos independentes e os testes ficam fora desse ZIP.

## Verificação do fluxo

Foram exercitadas a abertura da referência, a escolha de fechar o diálogo e a recusa do aplicativo padrão. A verificação incluiu um caminho com espaços e acentos. O registro está em `docs/validacao/documentacao_1_12_3.log`.

O ambiente funcional de referência continua sendo Windows com QGIS 3.44.12. A documentação usa a API portátil do Qt; a matriz completa de outros sistemas permanece indicada como validação pendente no README.

No repositório QGIS, envie o ZIP 1.12.3 como nova versão. A avaliação do servidor será refeita sobre esse arquivo. Referência: [ferramentas oficiais de verificação de segurança](https://plugins.qgis.org/docs/security-scanning/tools).
