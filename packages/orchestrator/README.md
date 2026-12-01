# moenda-orchestrator

Motor de ingestão **PySpark** guiado por **data contract**. Um projeto só ingere qualquer tabela de qualquer origem
JDBC (Oracle, Postgres, MySQL, SQL Server) para a raw do Data Lake: basta o contrato da tabela.

Ele é isolado do gerador ([`packages/generator`](../generator/README.md)) e não depende de lib utils externa: secrets, criptografia, datas e
criação da tabela no Athena foram reescritos aqui.

```
contracts/<dataset>/<tabela>.odcs.yaml      (pessoas escrevem — padrão ODCS v3.2.0)
        │  moenda generate --contract ... --publish-s3 s3://<bucket>/ingestion-config/
        ▼
s3://<bucket>/ingestion-config/<dataset>/<tabela>.ingestion.yml   (gerado — formato ingestion/v1)
        │  spark-submit jobs/main.py --config s3://<bucket>/ingestion-config/ --env prd
        ▼
JDBC (conector do source.type) → qualidade → criptografia AES → JSON gzip na raw → tabela Glue/Athena
```

O mesmo `moenda generate --contract` também gera o projeto de **transformação** (raw → staging Delta), como hoje.

## 1. Escrever o contrato

```bash
python packages/orchestrator/scripts/novo_contrato.py <dataset> <tabela> --domain <area>
```

Isso copia [`contracts/template.odcs.yaml`](../../contracts/template.odcs.yaml) para
`contracts/<dataset>/<tabela>.odcs.yaml` com id e datas preenchidos. O template explica cada campo e marca o que é
obrigatório (`[OBRIGATÓRIO]`) e o que é extensão própria (`[EXT]`, sempre em `customProperties`).

### Editor visual

O contrato é ODCS padrão, então abre no [Data Contract Editor](https://editor.datacontract.com), que tem
modo visual, formulário guiado e YAML, com validação e preview. Como o contrato tem host e nome de banco,
prefira rodar o editor **localmente** (open source, MIT):

```bash
npx datacontract-editor contracts/<dataset>/<tabela>.odcs.yaml
```

Alternativas: `docker run -p 4173:4173 datacontract/editor` ou `datacontract edit contracts/<dataset>/<tabela>.odcs.yaml`.

### Validar

```bash
pip install datacontract-cli
datacontract lint contracts/<dataset>/<tabela>.odcs.yaml
```

O CI roda o lint em todo PR que mexe em `contracts/`.

### Regras do contrato que viram comportamento

| No contrato | Efeito |
|---|---|
| `servers[]` (`environment`, `type`, `host`, `port`, `database`/`serviceName`) | Um servidor por ambiente; `type` escolhe o conector |
| `servers[].customProperties.secretId` | Secret com `username`/`password` (e opcional `host`, `port`, `dbname`, `url`). Id ou ARN do Secrets Manager; sem AWS, `env:NOME` (JSON na variável de ambiente) ou `file:caminho.json` |
| `schema[].physicalName` | Tabela lida na origem |
| `properties[]` | Colunas selecionadas (só as do contrato: o contrato é a fonte da verdade) |
| `partitioned: true` | Filtro incremental do dia e coluna da leitura paralela |
| `customProperties.incrementalColumns` | Colunas extras no filtro (`OR`), ex: data de atualização |
| `customProperties.loadMode` | `incremental` ou `full` |
| `properties[].customProperties.encrypt: true` | AES/ECB + base64 antes de gravar (chave em `cryptographySecretArn`) |
| `quality` (`nullValues`, `duplicateValues`, `rowCount`) | Checagens antes de gravar: `error` bloqueia, `warning` registra |
| `customProperties.rawPartitionColumn` | **Obrigatório.** Coluna de partição da raw (`<coluna>=yyyyMMdd`) e do Athena |
| `customProperties.rawDatabase` | Database no Glue/Athena (default `raw_<dataset>`) |
| — | Destino na raw: sempre `<--raw-bucket>/<dataset>/<tabela>/` |
| `primaryKey`, `stagingName`, `description` | Usados pelo framework na transformação (merge Delta, nomenclatura, comments) |
| `properties[].relationships` (`foreignKey`, `to: tabela.coluna`) | Relação entre tabelas: validada e documentada pelo framework; a ingestão lê cada tabela separadamente |

Senha e chave **nunca** entram no contrato: só o ARN da secret.

## 2. Gerar o ingestion.yml

No gerador (`moenda`, em [`packages/generator`](../generator/README.md)):

```bash
moenda generate --contract contracts/<dataset>/<tabela>.odcs.yaml --publish-s3 s3://<bucket>/ingestion-config/
```

Sem `--publish-s3` o arquivo fica em `ingestion-config/<dataset>/<tabela>.ingestion.yml`, para enviar depois com
`aws s3 cp`.

O yml é gerado, **não edite à mão**: altere o contrato e gere de novo. Se algo obrigatório faltar no contrato, o
campo sai como `PREENCHER` e o orquestrador recusa a execução no ambiente que usa esse campo.

## 3. Executar

O pacote `ingestion` é instalado no cluster com `pip` (bootstrap action do EMR, por exemplo), sem gerar zip:

```bash
pip install "git+https://github.com/ChapeuG/moenda@<versão>#subdirectory=packages/orchestrator"
aws s3 cp jobs/main.py s3://<bucket-artefatos>/moenda-orchestrator/
```

Step do EMR:

```bash
spark-submit \
  --packages org.postgresql:postgresql:42.7.4,com.oracle.database.jdbc:ojdbc8:21.9.0.0 \
  s3://<bucket-artefatos>/moenda-orchestrator/main.py \
  --config s3://<bucket>/ingestion-config/<dataset>/<tabela>.ingestion.yml \
  --env prd \
  --raw-bucket s3://datalake-{env}-raw
```

| Parâmetro | Default | Função |
|---|---|---|
| `--config` | — | Um `ingestion.yml` ou um prefixo (roda todos os `*.ingestion.yml` abaixo dele) |
| `--env` | — | Escolhe o servidor do contrato e resolve `{env}` |
| `--raw-bucket` | `$DL_RAW_BUCKET` | Bucket da raw; o destino é `<bucket>/<dataset>/<tabela>/` (`{env}` vira o ambiente) |
| `--start-date` / `--end-date` | D-1 | Reprocessamento (`yyyy-MM-dd`) |
| `--ingestion-type` | `normal` | `historical` filtra só pela coluna `partitioned` |
| `--tables` | todas | Filtra por `tabela` ou `dataset.tabela` |
| `--validate-only` | — | Só valida os yml, sem abrir o Spark |
| `--skip-catalog` | — | Grava na raw sem criar a tabela no Glue/Athena (execução local, com `--raw-bucket file:///...`) |
| `--drift-dir` | `$DL_DRIFT_DIR` ou `<raw-bucket>/_moenda/drift` | Onde gravar o `drift.json` quando a origem diverge do contrato |

Para rodar sem AWS (demonstração, testes), combine `--raw-bucket file:///<pasta>`, `--skip-catalog` e secrets
`env:` ou `file:`. O [exemplo da loja](../../examples/README.md) faz isso com Docker.

Todos os yml são validados **antes** de qualquer carga. Uma tabela com erro não interrompe as outras, e o job sai
com código 1 se alguma falhar.

### Drift de schema: a origem mudou

Antes de ler os dados de cada tabela, o orquestrador consulta as colunas da origem (uma query sem linhas,
`SELECT * ... WHERE 1 = 0`) e compara com as colunas do contrato:

| Diferença | Severidade padrão | O que acontece |
|---|---|---|
| Coluna do contrato que sumiu da origem | `error` | A tabela não é carregada |
| Tipo de outra família (texto onde o contrato diz número, por exemplo) | `error` | A tabela não é carregada |
| Coluna nova na origem | `warning` | A carga segue só com as colunas do contrato e registra o aviso |

Em qualquer diferença, o orquestrador grava `<drift-dir>/<dataset>/<tabela>/<data e hora>.drift.json` com as
colunas novas, removidas e com tipo diferente, o contrato e a versão. O erro cita o contrato e o relatório.
Para mudar a severidade de uma tabela, acrescente ao `ingestion.yml` (valores `error`, `warning` ou `ignore`):

```yaml
schemaDrift:
  added: warning
  removed: error
  typeChanged: error
```

Só a família do tipo é comparada (inteiro, número, texto, data, booleano): o JDBC do Spark não informa o tamanho do
`VARCHAR`, então um `VARCHAR(14)` que virou `VARCHAR(20)` não é detectado. `DATE` e `TIMESTAMP` são compatíveis (o
`DATE` do Oracle chega como timestamp), e um número sem casas decimais vale como inteiro.

Para atualizar o contrato a partir do relatório, use o gerador: `moenda plan <contrato> --drift <drift.json> -o
<proposta>` mostra o impacto e grava a proposta para revisão (veja o [manual](../../docs/MANUAL.md)).

### Regras de data

| Execução | Dia lido | Partição gravada |
|---|---|---|
| Sem datas (diária) | D-1 | hoje |
| Reprocessamento `normal` | D | D+1 |
| `historical` | D | D |
| `loadMode: full` | tabela inteira | como a diária |

### Drivers JDBC (`--packages`)

| `source.type` | Maven |
|---|---|
| postgres | `org.postgresql:postgresql:42.7.4` |
| oracle | `com.oracle.database.jdbc:ojdbc8:21.9.0.0` |
| mysql | `com.mysql:mysql-connector-j:8.4.0` |
| sqlserver | `com.microsoft.sqlserver:mssql-jdbc:12.6.1.jre8` |

Banco novo: crie a subclasse de `Connector` em
[`src/ingestion/connectors/__init__.py`](src/ingestion/connectors/__init__.py) (driver, URL, literal de data,
aspas do alias) e registre em `CONNECTORS`.

## Estrutura

Os contratos (`template.odcs.yaml` e os contratos por dataset) ficam em `contracts/`, na raiz do repositório.

```
jobs/main.py                entrypoint do spark-submit
src/ingestion/
  config.py                 leitura e validação do ingestion.yml
  connectors/               um conector JDBC por banco
  pipeline.py               leitura → qualidade → criptografia → escrita → catálogo
  dates.py                  janelas e partições
  crypto.py                 AES/ECB + base64 (compatível com a transformação)
  quality.py                notNull, unique, rowCount
  catalog.py                tabela externa JSON no Glue/Athena
  secrets.py, storage.py    Secrets Manager e leitura do S3
scripts/                    novo_contrato.py
```

## Testes

```bash
cd packages/orchestrator
pip install -e .[dev]
python -m pytest
```

Os testes de Spark (criptografia, qualidade, DDL do catálogo) usam Spark local e são pulados se o `pyspark` não
estiver instalado.
