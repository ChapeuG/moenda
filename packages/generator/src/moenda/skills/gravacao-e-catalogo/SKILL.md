---
name: gravacao-e-catalogo
description: "Como o projeto gerado grava a tabela Delta (carga inicial e MERGE por chave), escolhe a linha que fica em chaves repetidas, gera o manifesto do Athena e mantém a tabela externa e as partições no catálogo. Use ao revisar delta.py, catalog.py ou problemas de duplicidade e de leitura no Athena."
---

# Gravação e catálogo

## Linha que fica

`frames.latest_per_key` deixa uma linha por chave: a de maior `order_by` (`dh_ingestao`, o momento em que a
ingestão leu a linha). Usa `row_number` sobre uma janela por chave. `dropDuplicates` depois de `orderBy` não serve:
ele não garante qual linha sobra.

## Delta (`pipeline/core/delta.py`)

- **Sem tabela no destino:** grava tudo com `overwrite`, particionado. `maxRecordsPerFile` sai de
  128 MB ÷ `row_bytes` (estimado pelo gerador a partir dos tipos), para não criar milhares de arquivos pequenos.
- **Com tabela:** `MERGE` pela chave, comparando com `<=>` para que chaves com nulo também casem.
  Linha encontrada: todas as colunas são atualizadas, menos `dh_inclusao`, que guarda quando a linha entrou.
  Linha nova: inserida inteira.
- Colunas novas na origem entram sozinhas (`schema.autoMerge`).
- No fim, `generate("symlink_format_manifest")`: é o manifesto que o Athena lê.

## Catálogo (`pipeline/core/catalog.py`)

- `ensure_table`: cria a tabela externa (Hive/Glue) apontando para `_symlink_format_manifest/`, com comentário da
  tabela e de cada coluna (até 255 caracteres). Se a tabela já existe, só acrescenta as colunas que faltam.
- `add_partitions`: registra as partições presentes na carga, em blocos de 100 por comando
  (`ALTER TABLE ... ADD IF NOT EXISTS`). Não usa `MSCK REPAIR`, que varre a tabela inteira.

## Cuidados

- Chave de merge errada sobrescreve linhas diferentes: confira a chave no documento da tabela.
- Não troque o MERGE por `updateAll`: isso apagaria `dh_inclusao`.
- Tabela lida pelo Athena sem dados novos: confira se o manifesto foi gerado e se a partição foi registrada.
