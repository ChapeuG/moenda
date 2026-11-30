---
name: leitura-de-schema
description: "Transforma em DDL qualquer entrada que traga nome e tipo das colunas: query SELECT, Avro, JSON Schema, StructType do Spark, lista de campos (CSV, planilha, Markdown, saída de DESCRIBE) ou arquivo de dados (parquet, CSV). Use quando a estrutura da tabela não vem como CREATE TABLE."
---

# Leitura de schema

O resto do fluxo (nomenclatura, documento da tabela, transformação) parte de um `CREATE TABLE`. Esta skill diz como
chegar nele a partir de outros formatos, guardando nome, tipo, obrigatoriedade, chave primária e comentário de cada
coluna. Na Moenda ela é `parsers/schema_reader.py`, usada por `--ddl`/`--schema` e por "Importar colunas" no
Studio.

## Formatos

| Entrada | Reconhecida por | O tipo vem de |
| --- | --- | --- |
| DDL | `CREATE TABLE` | o próprio DDL |
| Query | começa com `SELECT`/`WITH`, ou `CREATE VIEW/TABLE ... AS SELECT` | `CAST(x AS t)`, `x::t`, `CONVERT(t, x)`, literais, `count(*)`, `current_date` |
| Avro (`.avsc`) | JSON com `"type": "record"` | `long`, `["null", "string"]`, `logicalType` |
| JSON Schema | JSON com `properties` | `type` + `format` (`date`, `date-time`); `required` vira NOT NULL |
| StructType do Spark | JSON com `"type": "struct"` (`df.schema.json()`) | `integer`, `decimal(10,2)`, `array` |
| Lista de campos | JSON `[{name, type}]`, CSV/TSV/`;`, Markdown, `.xlsx`, saída de `DESCRIBE` | a coluna de tipo |
| Arquivo de dados | `.parquet` (schema do arquivo), `.csv`/JSON com registros | os valores |

## Regras

1. Cabeçalhos de lista de campos são reconhecidos pelo sentido, sem acento e sem diferença de maiúsculas:
   `nome`/`campo`/`coluna`/`column`/`field`, `tipo`/`type`, `descrição`/`comentário`, `obrigatório`/`required`,
   `nulo`/`nullable`, `pk`/`chave`.
2. Tipos de outros formatos viram tipos SQL (`long` → `bigint`, `string` → `varchar`, `float64` → `double`,
   `struct`/`map` → `json`, `array<t>` → `t[]`); depois o mapa de tipos (`standards/tipagem.py`) leva ao Spark.
3. O nome da tabela vem do conteúdo (CREATE VIEW, FROM, `name` do Avro, `title` do JSON Schema) ou do nome do
   arquivo, guardando o schema de origem (`loja.cliente` → tabela `cliente`, origem `loja.cliente`).

## Cuidados

- Coluna de query sem `CAST`: vira `varchar` com o comentário "tipo não informado na origem (assumido texto)",
  para alguém revisar.
- `SELECT *` não é aceito: a lista de colunas precisa ser explícita.
- Amostra não prova NOT NULL: colunas tiradas de arquivo de dados ficam opcionais.
- Texto livre sem cabeçalho só é aceito se todos os tipos forem conhecidos.
- Nada é renomeado aqui; nomes são da skill **nomenclatura**.
