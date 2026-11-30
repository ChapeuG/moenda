---
name: projeto-gerado
description: "Explica e revisa o projeto de transformação que a Moenda gera (<dataset>-transformation): pastas, ponto de entrada, argumentos do job e a ordem dos passos de cada carga. Use ao mexer no projeto gerado ou nos templates dele."
---

# Projeto de transformação gerado

## Pastas

PySpark:

```text
<dataset>-transformation/
├── main.py                     # --table_name escolhe o job
├── pyproject.toml
├── docs_sdd/<tabela>_sdd_doc.md
└── pipeline/
    ├── core/                   # peças comuns, iguais em todo projeto
    │   ├── spec.py             # ColumnSpec, SliceSpec, LookupSpec, TableSpec
    │   ├── args.py  cloud.py  casting.py  frames.py  delta.py  catalog.py  failures.py
    └── tables/<tabela>/
        ├── definition.py       # a tabela: colunas, chave, partições
        └── job.py              # a carga da tabela
```

Scala segue o mesmo desenho em `src/main/scala/pipeline/` (`core/*.scala`, `tables/<tabela>/<Tabela>Table.scala`
e `<Tabela>Job.scala`). As peças de `core/` saem de `templates/transformation/<linguagem>/static/core`; as de
`tables/` saem dos templates `.j2`.

## Argumentos do job

| Argumento | Obrigatório | Para que serve |
|---|---|---|
| `--table_name` | sim | Qual job rodar (nome da tabela) |
| `--data_source` | sim | Caminho da raw (JSON gzip gravado pelo orquestrador) |
| `--output_uri` | sim | Destino Delta: `s3://<bucket>/<area>/<dataset>/<tabela>` |
| `--database` | não | Banco no catálogo; sem ele vale o dataset |
| `--s3_base_path` | não | Raiz das tabelas de apoio; sem ele sai do `--output_uri` |
| `--sqs_arn` | não | Fila que recebe o aviso quando o job falha |

## Ordem de uma carga

1. Lê a raw com todas as colunas como texto (o tipo vem depois, de uma vez).
2. `frames.conform`: renomeia, recorta colunas de largura fixa e converte tudo num único `select`.
3. Monta as partições: `dt_ref_<termo>` (dia da data de negócio) e `dt_processamento` (dia da carga).
4. `frames.add_lookups`: junta as tabelas de apoio, se houver.
5. `frames.latest_per_key`: deixa uma linha por chave, a de `dh_ingestao` mais recente.
6. `frames.stamp`: preenche `dh_inclusao` e `dh_alteracao` com o mesmo instante, calculado uma vez no driver.
7. Guarda o resultado em cache (ele é lido pelo MERGE e pelo registro de partições) e libera no `finally`.
8. `delta.upsert`, `catalog.ensure_table` e `catalog.add_partitions`.

## Cuidados

- Não calcule o horário da carga por linha: um instante só, no driver, para todas as colunas de controle.
- Não troque o `select` único por vários `withColumn`: o plano fica maior e mais lento.
- Mudanças em `core/` valem para todo projeto novo; mude o template, não o projeto gerado.
- Mais de uma tabela no mesmo projeto: gere com `--append` (ou uma pasta de contratos) e o `main` registra todas.
