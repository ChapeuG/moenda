# Manual — Moenda

## O que ele faz

Você descreve uma tabela (num **data contract** ou num **DDL**) e o framework gera tudo o que é preciso para ela chegar
ao Data Lake:

```
 data contract (.odcs.yaml)  ou  DDL (.sql)
                │
                ▼
          moenda generate
                │
     ┌──────────┴──────────────┐
     ▼                         ▼
 INGESTÃO                   TRANSFORMAÇÃO
 ingestion.yml              projeto PySpark ou Scala <dataset>-transformation
 (lido pelo orquestrador)   (raw → staging Delta + tabela Hive)
```

- **Ingestão:** sai um arquivo `ingestion.yml`, que o projeto
  orquestrador ([`packages/orchestrator`](../packages/orchestrator/README.md), no mesmo repositório) usa para ler a origem e gravar na raw.
- **Transformação:** sempre sai o projeto `<dataset>-transformation`, no padrão das skills de transformação. Você
  escolhe a linguagem: **PySpark** (padrão) ou **Scala** (sbt).

---

## 1. Instalar (uma vez só)

Precisa de **Python 3.10+**. No projeto PySpark, o framework valida os `.py` gerados sozinho (não precisa de Spark
nem de Java). No projeto Scala, para compilar precisa também do **sbt** (sem ele o projeto é gravado, mas não
compilado).

```powershell
git clone https://github.com/ChapeuG/moenda.git
cd moenda
pip install -e "packages/generator[ui]"
```

Pronto: o comando `moenda` passa a funcionar em qualquer pasta. Os extras são opcionais:

| Extra | Instala |
|---|---|
| `[ui]` | A interface (Streamlit) |
| `[llm]` | Nomes das colunas por LLM (seção 5) |
| `[amostra]` | Amostra de dados (`--sample`) e arquivos `.parquet` ou CSV de dados como entrada |
| `[all]` | Todos |

Sem extras (`pip install -e packages/generator`), o gerador faz tudo com a heurística de nomes. Se um comando
precisar de um extra que não está instalado, a mensagem diz qual instalar.

Para ver o fluxo inteiro funcionando antes de usar os seus contratos, rode o [exemplo da loja](../examples/README.md).

---

## 2. Jeito mais fácil: a interface (Data Contract Studio)

Abra o terminal numa **pasta de trabalho** e rode:

```powershell
moenda ui
```

O navegador abre em `http://localhost:8501` com uma linha do tempo de 4 etapas:

| Etapa | O que você faz |
|---|---|
| **1. Contrato** | Traz as colunas colando uma DDL, uma query ou um schema, abrindo um arquivo com os campos (Avro, JSON Schema, planilha, parquet...) ou um `.odcs.yaml` (veja a seção 4), e preenche dataset, o **projeto de transformação** (PySpark ou Scala), origem por ambiente (host, secret) e coluna de partição da raw. O destino na raw é sempre `<bucket>/<dataset>/<tabela>/`. Na tabela de colunas, marca a chave, a coluna incremental e o que criptografar. |
| **2. Campos** | Recebe os campos com o **nome na staging** e a descrição propostos para a transformação. Edite o que quiser direto na tabela. |
| **3. Validação** | Vê um checklist (✅ ok, ⚠️ aviso, ❌ erro) e a prévia do contrato, do `ingestion.yml` e da transformação. Com erro, o botão de gerar fica bloqueado. |
| **4. Geração** | Escolhe a pasta de saída (vazia = `C:\temp_tables`, ou `$DL_OUTPUT_DIR`) e, se quiser, o prefixo S3. Clica em **Gerar arquivos**. Baixa o contrato ou o `ingestion.yml`. |

O que é gravado na pasta de saída: `contracts/<dataset>/<tabela>.odcs.yaml`, `ingestion-config/...`,
`<dataset>-transformation/` e `naming/`. Para usar LLM na nomenclatura, informe o modelo na barra lateral
(veja a seção 5).

O passo a passo abaixo faz a mesma coisa pela linha de comando.

---

## 3. Passo a passo pela linha de comando

### Passo 1 — Escrever o contrato da tabela

O template do contrato fica em `contracts/`, na raiz do repositório:

```powershell
python packages\orchestrator\scripts\novo_contrato.py <dataset> <tabela> --domain <area>
```

Isso cria `contracts\<dataset>\<tabela>.odcs.yaml`. Abra o arquivo e troque tudo que está como `<...>`. Os comentários
explicam cada campo: `[OBRIGATÓRIO]` precisa ser preenchido, `[EXT]` é uma regra nossa.

O mínimo que o contrato precisa ter:

| O quê | Onde no contrato |
|---|---|
| Nome do dataset | `dataProduct` |
| Banco de origem e a secret com usuário/senha | `servers[]`: `type`, `environment`, `host`, `port`, `database` e `secretId` |
| Tabela e colunas | `schema[].name`, `physicalName`, `properties[]` |
| Chave da tabela | `primaryKey: true` na(s) coluna(s) |
| Coluna de data para a carga incremental | `partitioned: true` |
| Coluna de partição da raw | `rawPartitionColumn` (sem valor padrão) |

Para editar visualmente (opcional): `npx datacontract-editor contracts\<dataset>\<tabela>.odcs.yaml`.

### Passo 2 — Gerar

Abra o terminal numa **pasta de trabalho** (os projetos são criados na pasta atual; não use a pasta do framework) e
passe o **caminho completo** do contrato:

```powershell
cd C:\trabalho\minha-tabela
moenda generate --contract C:\caminho\do\moenda\contracts\<dataset>\<tabela>.odcs.yaml
```

> Erro `Path '...' does not exist`: o caminho relativo não existe na pasta onde o terminal está. Use o caminho completo.

Sai isto na pasta atual:

```
ingestion-config\sakila\actor.ingestion.yml     ← ingestão (para o orquestrador)
sakila-transformation\                          ← projeto da transformação, PySpark ou Scala (já com git init)
naming\actor.json                               ← nomes das colunas na staging, para você revisar
```

Para testar sem gravar nada, acrescente `--dry-run`.

### Passo 3 — Revisar os nomes das colunas

O framework traduz cada coluna para o **padrão de nomenclatura** (ex: `trade_name` → `nm_fantasia`). Confira em
`naming\actor.json`: se algum nome estiver errado, corrija no arquivo e rode o **Passo 2** de novo. O arquivo passa a
valer nas próximas execuções.

Para fixar o nome direto no contrato, use `stagingName` na coluna. Ele vale mais que o arquivo.

> Se aparecer `PREENCHER` no aviso do terminal, falta um campo obrigatório no contrato. Complete e gere de novo.

### Passo 4 — Publicar o ingestion.yml no S3

```powershell
moenda generate --contract C:\...\actor.odcs.yaml --publish-s3 s3://<bucket>/ingestion-config/
```

Ou envie depois: `aws s3 cp ingestion-config\sakila\actor.ingestion.yml s3://<bucket>/ingestion-config/sakila/`.

### Passo 5 — Rodar a ingestão

Quem roda é o orquestrador (projeto separado). Veja o README dele. Em resumo:

```
spark-submit ... jobs/main.py --config s3://<bucket>/ingestion-config/sakila/actor.ingestion.yml --env prd
```

Antes de ler os dados, o orquestrador confere se a tabela de origem ainda tem as colunas e os tipos do contrato.
Coluna removida ou com tipo diferente impede a carga daquela tabela; coluna nova só gera aviso. Nos dois casos, a
diferença fica gravada num `drift.json` (detalhes no README do orquestrador, seção "Drift de schema"). Para corrigir,
atualize o contrato, confira o impacto com `moenda plan` e gere de novo.

### Passo 6 — Subir a transformação

```powershell
cd sakila-transformation
git add . ; git commit -m "Transformação actor" ; git push
```

Estrutura gerada em **PySpark** (padrão):

```
sakila-transformation\
  main.py                                   ← ponto de entrada (--table_name escolhe o job)
  pyproject.toml                            ← delta-spark 3.3 + boto3 (Spark 3.5 vem do cluster)
  pipeline\tables\actor\definition.py       ← colunas (ColumnSpec), chave, partições
  pipeline\tables\actor\job.py              ← carga: leitura → conversão → dedup → Delta → catálogo
  pipeline\core\                            ← peças comuns (conversão, MERGE Delta, catálogo, falhas...)
```

Para rodar no cluster, instale o pacote `pipeline` com `pip install .` (bootstrap action do EMR, por exemplo) e:

```bash
spark-submit --packages io.delta:delta-spark_2.12:3.3.0 main.py --table_name actor --data_source s3://<raw>/sakila/actor/ --output_uri s3://<bucket>/<area>/sakila/actor
```

Em **Scala** (`--language scala`, ou `transformationLanguage: scala` nas `customProperties` do contrato):

```
sakila-transformation\
  build.sbt, project\                       ← Spark 3.5 + Delta 3.3, sbt-assembly
  src\main\scala\pipeline\
    Main.scala                              ← ponto de entrada (--table_name escolhe o job)
    tables\actor\ActorTable.scala, ActorJob.scala
    core\
```

Compile com `sbt compile` (o jar sai com `sbt assembly`).

O projeto sai com `.gitignore`, `git init` (com `origin` quando há `--github-org`) e o documento da tabela em
`docs_sdd\actor_sdd_doc.md`. Complete os itens marcados com ⚠️ **A confirmar**.

---

## 4. Outros jeitos de usar

**Sem contrato, só com o DDL** (o que o DDL não informa vai por opção):
```powershell
moenda generate --ddl C:\caminho\da\tabela.sql --dataset <dataset> --merge-keys <coluna1>,<coluna2>
```

**Sem DDL: query, schema ou arquivo com os campos.** O `--ddl` (ou `--schema`, é a mesma opção) aceita qualquer
arquivo que traga o nome e o tipo dos campos. O framework converte para DDL e segue igual. No Studio, cole o texto
ou use a aba "Abrir arquivo com os campos".

| Entrada | Exemplo | De onde vem o tipo |
|---|---|---|
| Query (`.sql`) | `SELECT CAST(id AS INT) AS id, valor::numeric(12,2) FROM vendas` | `CAST`, `::`, `CONVERT` |
| Avro (`.avsc`) | `{"type": "record", "fields": [...]}` | tipos e `logicalType` |
| JSON Schema / StructType do Spark (`.json`) | `{"properties": {...}}` / `df.schema.json()` | `type` e `format` |
| Lista de campos (`.csv`, `.xlsx`, `.md`, saída de `DESCRIBE`) | `Campo;Tipo;Descrição;PK` | coluna de tipo |
| Arquivo de dados (`.parquet`, `.csv`) | uma amostra da tabela | inferido |

```powershell
moenda generate --schema C:\caminho\vendas.avsc --dataset vendas
moenda contrato --schema C:\caminho\campos.xlsx --dataset vendas --source-db postgres
```
Coluna de query sem `CAST` vira texto, com um aviso no comentário; `SELECT *` é recusado. As regras completas estão
na skill [`leitura-de-schema`](src/moenda/skills/leitura-de-schema/SKILL.md).
No modo contrato, o yml sai com `PREENCHER` onde faltar informação (servidor, secret, destino). Por isso, para a
ingestão nova, prefira o contrato.

**Escolher a linguagem da transformação:** `--language pyspark` (padrão) ou `--language scala`. Também vale a
variável `$DL_LANGUAGE` ou a propriedade `transformationLanguage` do contrato (a flag prevalece).

**Várias tabelas relacionadas numa DDL só** (ex: `actor`, `movies` e a associativa `actor_movies`): crie um contrato
por tabela e gere tudo de uma vez a partir da pasta:
```powershell
moenda contrato --ddl C:\caminho\filmes.sql --dataset filmes --source-db mysql --raw-partition-column dt_ingestao --host <host> --database <db> --secret-id <arn>
moenda generate --contract contracts\filmes
```
O primeiro comando grava `contracts\filmes\actor.odcs.yaml`, `movies.odcs.yaml` e `actor_movies.odcs.yaml`. As chaves
estrangeiras da DDL (`REFERENCES` na coluna ou `FOREIGN KEY ... REFERENCES` da tabela, inclusive compostas) viram
`relationships` no contrato da tabela que tem a FK (`type: foreignKey`, `to: tabela.coluna`). Com a pasta, o
framework confere se cada FK aponta para uma coluna que existe no contrato da outra tabela (antes de gerar) e
documenta a relação na seção "Relações" do documento da tabela. Sai um `ingestion.yml` por tabela e um projeto de transformação com todas.
Um contrato com várias tabelas também funciona: `moenda generate --contract <arquivo> --all-tables`.

**Várias tabelas no mesmo projeto de transformação:** gere a primeira normalmente e as próximas com `--append`
(use a mesma linguagem).

**Só o bloco de colunas para colar numa definição existente** (`ColumnSpec`, em PySpark ou Scala):
```powershell
moenda campos --ddl C:\caminho\da\tabela.sql -o fields.py
moenda campos --ddl C:\caminho\da\tabela.sql --language scala -o Columns.scala
```

**Ver o que uma mudança no contrato faz, antes de gerar** (`moenda plan`). Compara o contrato com a versão anterior
e mostra o que mudou, os artefatos afetados e a versão que a mudança exige. Não grava nada.
```powershell
moenda plan contracts\loja\cliente.odcs.yaml                                    # contra o último commit (HEAD)
moenda plan contracts\loja --git-ref main                                       # a pasta inteira contra a main
moenda plan novo\cliente.odcs.yaml --base antigo\cliente.odcs.yaml              # contra outro arquivo
moenda plan contracts\loja --json                                               # para o CI
```
```
Contrato   loja-cliente   1.0.0 → 1.1.0
Schema     + cliente.phone: VARCHAR(20)
           - cliente.city: VARCHAR(80) removida  quebra compatibilidade
Qualidade  + cliente.phone: nullValues mustBe 0 (warning)
Segurança  + cliente.phone: criptografada
Artefatos  ingestion.yml, transformação
Versão     a mudança exige MAJOR; a versão subiu: minor
Bloqueado: a mudança exige versão MAJOR (2.0.0); o arquivo diz 1.1.0
```

| A mudança | Exige |
|---|---|
| Tabela ou coluna removida, tipo alterado, chave alterada, coluna que deixa de ser obrigatória, dataset ou partição da raw alterados, nome na staging alterado | MAJOR |
| Tabela ou coluna nova, regra de qualidade, criptografia, classificação, modo de carga, mapeamento da origem, linguagem da transformação | MINOR |
| Só descrição, dono, tags, domínio ou servidores | PATCH |

O comando sai com código 1 quando a versão do arquivo não sobe o que a mudança exige (ou desce), e 0 nos outros casos;
use isso no CI. Sem `--base`, a versão anterior vem do Git (`HEAD`); um arquivo que não existia lá é um contrato novo.
Cada plan tem um id (o hash das duas versões): se qualquer uma mudar, o id muda.

**Publicar no registro** (`moenda publish`). O registro guarda cada versão publicada do contrato com os artefatos
gerados, numa pasta ou num prefixo S3 (um registro por ambiente). O `publish` mostra o plan contra a versão ativa no
registro e só grava com aprovação:
```powershell
moenda plan contracts\loja --registry s3://<bucket-registro>                         # o que vai mudar
moenda publish contracts\loja\cliente.odcs.yaml --registry s3://<bucket-registro> --plan-id <id do plan>
moenda publish contracts\loja --registry s3://<bucket-registro> --auto-approve       # CI, depois do PR aprovado
```
Sem `--plan-id` nem `--auto-approve`, o comando pergunta no terminal. O `--plan-id` só vale se o contrato e a versão
ativa não mudaram desde o plan; se algum plan estiver bloqueado, nada é gravado. Uma versão publicada não muda:
publicar de novo a mesma versão com outro conteúdo é recusado (suba a versão). O que fica no registro:

```
<registro>/loja/cliente/index.json              versões publicadas e a ativa
<registro>/loja/cliente/1.1.0/                  contrato, ingestion.yml, quality.yml, sla.yml, transformation/, manifest.json
<registro>/ingestion-config/loja/cliente.ingestion.yml   yml da versão ativa: é o --config do orquestrador
```
A variável `MOENDA_REGISTRY` dispensa o `--registry`; definida, o `moenda plan` também passa a comparar com o registro.

**Quando a origem mudou** (o orquestrador gravou um `drift.json`), o plan monta a proposta de contrato a partir dele:
```powershell
moenda plan contracts\loja\cliente.odcs.yaml --drift s3://<raw>/_moenda/drift/loja/cliente/<data>.drift.json
moenda plan contracts\loja\cliente.odcs.yaml --drift cliente.drift.json -o cliente.proposta.odcs.yaml
```
Colunas novas entram com o tipo lido na origem e uma descrição pedindo revisão; colunas removidas saem; tipos
diferentes são atualizados; a versão sobe o que a mudança exige. Sem `-o`, nada é gravado. Com `-o`, a proposta vai
para outro arquivo (nunca para o próprio contrato): revise tipo, descrição e classificação das colunas novas,
substitua o contrato e gere de novo.

---

## 5. Nomes das colunas com LLM (opcional)

Sem LLM, os nomes saem de um glossário (heurística). Com LLM ficam melhores. O framework sempre confere o resultado
contra o padrão de nomenclatura e, se o LLM falhar, volta para a heurística sozinho.

Instale o extra antes: `pip install -e "packages/generator[llm]"`.

- **LiteLLM:** a chamada é feita pela lib oficial `openai` (`OpenAI(base_url=..., api_key=...)`), já que o LiteLLM
  fala a API da OpenAI. A URL e a chave são lidas de `C:\Users\<usuario>\.claude\settings.json`, no bloco
  `env` (`ANTHROPIC_BASE_URL` + `ANTHROPIC_AUTH_TOKEN`/`ANTHROPIC_API_KEY`, ou `LITELLM_BASE_URL` + `LITELLM_API_KEY`)
  ou no `apiKeyHelper`.
  ```powershell
  moenda generate --contract actor.odcs.yaml --llm-model litellm:<modelo>
  ```
  Se o `settings.json` tiver `ANTHROPIC_MODEL`, o LLM liga sem precisar do `--llm-model`.

  Para testar a conexão de verdade (URL, chave e modelo) sem gerar nada:
  ```powershell
  moenda llm --llm-model litellm:<modelo>
  ```
- **Outros provedores:** `--llm-model openai:gpt-4o-mini`, `anthropic:...`, `bedrock:...` (com a chave do provedor).

O prompt enviado ao LLM está na skill [`nomenclatura`](src/moenda/skills/nomenclatura/SKILL.md). Para mudar as
instruções, edite esse arquivo (veja a seção 9).

No fim da execução, a nomenclatura mostra a fonte usada: `contrato`, `arquivo`, `llm` ou `heuristica`.
Na interface, a barra lateral mostra embaixo do campo do modelo se o LLM está configurado (URL do LiteLLM, pacote,
variável com a chave) ou se vai cair no glossário. A conferência não chama o LLM e nunca mostra a chave.

---

## 6. Todas as opções do `generate`

Com `--contract`, quase tudo vem do contrato. As opções servem para **sobrescrever** o que o contrato diz.

| Opção | Para que serve | Default |
|---|---|---|
| `--contract` | Data contract ODCS (`.odcs.yaml`) | — |
| `--table` | Qual tabela do contrato (se tiver mais de uma) | a única |
| `--ddl` / `--schema` | DDL `CREATE TABLE`, query ou arquivo com os campos (no lugar do contrato; veja a seção 4) | — |
| `--publish-s3` | Envia o yml para este prefixo S3 | não envia |
| `--dataset` | Nome do dataset | `dataProduct` do contrato (obrigatório com `--ddl`) |
| `--source-db` | `postgres`, `oracle`, `mysql`, `sqlserver` | `servers[].type` do contrato |
| `--partition-col` | Coluna de data da carga incremental | `partitioned: true` / `created_at` |
| `--merge-keys` | Chave do MERGE na transformação | `primaryKey` / PK do DDL |
| `--encrypt` | Colunas criptografadas na ingestão (LGPD) | `encrypt: true` no contrato |
| `--llm-model` | Modelo para os nomes das colunas | heurística |
| `--sample` | Amostra (`.csv`, `.json`, `.parquet`): ajuda a detectar centavos e dados sensíveis | — |
| `--tipagem` | Planilha Tipo Origem → Tipo Final | tabela oficial embutida |
| `--naming-dir` | Pasta dos arquivos de nomenclatura | `naming` |
| `--output-dir` | Onde criar os projetos | pasta atual |
| `--append` | Acrescenta a tabela num projeto de transformação existente | — |
| `--skip-input` | Gera só a transformação | — |
| `--dry-run` | Mostra o que seria gerado, sem gravar | — |
| `--github-org` | Organização GitHub do remote `origin` do projeto gerado | sem remote |

Regras que o framework aplica sozinho:
- **Criptografia:** as colunas marcadas são criptografadas (AES/ECB + base64) **antes** de gravar na raw. Na
  transformação, elas ficam sem transformação.
- **Sem coluna de data:** a carga vira full.
- **Sem chave:** se não houver PK, `--merge-keys` nem coluna NOT NULL, a geração para com erro.
- **Dado sensível sem criptografia:** o terminal avisa (cpf, cnpj, email...).

---

## 7. Problemas comuns

| Problema | O que fazer |
|---|---|
| `Path '...' does not exist` | O caminho é relativo à pasta do terminal. Use o caminho completo do arquivo |
| `moenda` não é reconhecido | Rode `pip install -e "packages/generator[ui]"` de novo na pasta do framework |
| `moenda ui` diz que falta o Streamlit | `pip install -e "packages/generator[ui]"` |
| `UnicodeEncodeError` no terminal | Rode `$env:PYTHONUTF8 = "1"` no PowerShell antes do comando |
| `Transformação falhou` | PySpark: um `.py` gerado tem erro de sintaxe; Scala: o `sbt compile` falhou. Veja o arquivo e a linha no log |
| `sbt não encontrado` | Só no projeto Scala: ele foi gravado, mas não compilado. Instale o sbt para compilar |
| Aviso de `PREENCHER` | Falta um campo obrigatório no contrato. Complete e gere de novo |
| `O contrato tem N tabelas; informe --table` | Use `--table <nome>` |
| Nome de coluna ruim | Corrija em `naming\<tabela>.json` (ou `stagingName` no contrato) e gere de novo |
| `LLM indisponível` | A heurística assumiu. Confira a chave do LiteLLM no `settings.json` e teste com `moenda llm` |
| `Formato não reconhecido` | O arquivo do `--schema` precisa trazer nome e tipo dos campos. Formatos na seção 4 |

---

## 8. Para quem mexe no código

```powershell
python -m pytest tests -q
```

| Pasta/arquivo | O que tem |
|---|---|
| `src/moenda/cli.py` | Comandos `generate`, `contrato`, `campos`, `llm`, `skills` e `ui` |
| `src/moenda/skills/` | Skills do agente: um `SKILL.md` por etapa (seção 9) |
| `src/moenda/ui/` | Interface: `app.py` (tela) e `service.py` (lógica testável) |
| `src/moenda/graph.py` | Fluxo: profiler → nomenclatura → ingestão → transformação → validação (sem laço de correção) |
| `src/moenda/parsers/` | Leitura do contrato (`contract_parser.py`), do DDL, dos outros formatos de schema (`schema_reader.py`) e da amostra |
| `src/moenda/agents/` | Uma etapa por arquivo (`input_gen.py` gera o ingestion.yml) |
| `src/moenda/ingestion_config.py` | Formato do `ingestion.yml` |
| `src/moenda/llm.py` | Modelos de LLM (o LiteLLM pela lib `openai`) |
| `src/moenda/standards/` | Padrão de nomenclatura, glossário, tipagem e bancos de origem |
| `src/moenda/templates/` | Templates dos projetos gerados |

---

## 9. Skills do agente

As regras que o framework segue vêm das skills em **[`src/moenda/skills/`](src/moenda/skills/README.md)**:
um `SKILL.md` por skill (quando usar + regras) e, quando precisa, `references/` com documentos de apoio. São 9:
`leitura-de-schema`, `nomenclatura`, `ingestao`, `documento-da-tabela`, `projeto-gerado`,
`transformacao-de-colunas`, `tabelas-de-apoio`, `gravacao-e-catalogo` e `falhas`. O índice, com onde cada uma é
aplicada, está no [README da pasta](src/moenda/skills/README.md).

- A **nomenclatura** é lida em tempo de execução: o prompt do LLM está no `SKILL.md` dela (seções
  `Prompt do sistema` e `Prompt do pedido`), e as seções *Escolha do prefixo* e *Cuidados* entram no prompt, junto com
  o padrão completo (`references/padrao.md`). Editar esses arquivos muda o que o LLM recebe, sem mexer no código.

```powershell
moenda skills
```

No Studio, a barra lateral mostra as skills em "Skills do agente".
