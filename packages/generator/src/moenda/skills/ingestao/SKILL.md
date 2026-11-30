---
name: ingestao
description: "Gera e revisa o ingestion.yml (formato ingestion/v1) que o moenda-orchestrator lê: servidores por ambiente, modo de carga, colunas, criptografia e regras de qualidade, tudo tirado do data contract. Use ao mexer no lado da ingestão de uma tabela."
---

# Ingestão (ingestion.yml)

O orquestrador (`packages/orchestrator`) lê a origem e grava a raw seguindo um `ingestion.yml` por tabela. O
moenda escreve esse arquivo em `ingestion-config/<dataset>/<tabela>.ingestion.yml` (`agents/input_gen.py` e
`ingestion_config.py`). A raw que ele produz é o `--data_source` do projeto de transformação.

## Do contrato para o yml

1. **Origem:** cada item de `servers[]` vira um bloco por ambiente (host, porta, banco, `secretId`). Valores com
   `{env}` são trocados pelo orquestrador na execução (`--env dev|hml|prd`).
2. **Modo de carga:** `incremental` quando há coluna `partitioned: true` (com `incrementalColumns`); sem coluna
   de data, `full`.
3. **Destino:** não fica no yml. É sempre `<bucket da raw>/<dataset>/<tabela>/`, particionado pela coluna
   `rawPartitionColumn` do contrato.
4. **Criptografia:** colunas com `encrypt: true` são cifradas (AES + base64) antes de gravar; na transformação
   ficam com `cast=None`.
5. **Qualidade:** das regras ODCS, o orquestrador roda `nullValues = 0` (`notNull`), `duplicateValues = 0`
   (`unique`) e `rowCount` com limites. As demais ficam para o datacontract-cli.
6. **Sem contrato** (entrada por DDL ou schema): o que não dá para inferir sai como `PREENCHER`.

## Cuidados

- `rawPartitionColumn` não tem valor padrão: sem ele, o contrato está incompleto.
- `loadMode: incremental` exige coluna de data.
- Credencial nunca vai no yml: só o ARN do segredo (`secretId`).
- Coluna sensível (cpf, cnpj, e-mail...) sem criptografia precisa ser uma decisão explícita.
