"""Gravação na tabela Delta: carga inicial ou atualização por chave (upsert)."""

from __future__ import annotations

from delta.tables import DeltaTable
from pyspark.sql import DataFrame, SparkSession

from pipeline.core.frames import INSERTED_AT

TARGET_FILE_BYTES = 128 * 1024 * 1024


def upsert(spark: SparkSession, df: DataFrame, path: str, keys: list[str], partitions: list[str],
           row_bytes: int = 256) -> str:
    """Grava ``df`` em ``path`` e devolve o que foi feito: ``"created"`` ou ``"merged"``.

    - Sem tabela Delta no caminho: grava tudo, particionado, com arquivos de ~128 MB.
    - Com tabela: MERGE pela chave, com comparação que trata nulo como valor (``<=>``).
      Linha que já existe tem todas as colunas atualizadas, menos ``dh_inclusao``.
    Depois gera o manifesto ``symlink_format_manifest``, que o Athena usa para ler a tabela.
    """
    spark.conf.set("spark.databricks.delta.schema.autoMerge.enabled", "true")
    if DeltaTable.isDeltaTable(spark, path):
        on = " AND ".join(f"novo.`{k}` <=> atual.`{k}`" for k in keys)
        changes = {f"`{c}`": f"novo.`{c}`" for c in df.columns if c != INSERTED_AT}
        (DeltaTable.forPath(spark, path).alias("atual")
            .merge(df.alias("novo"), on)
            .whenMatchedUpdate(set=changes)
            .whenNotMatchedInsertAll()
            .execute())
        action = "merged"
    else:
        (df.write.format("delta").mode("overwrite")
            .option("maxRecordsPerFile", max(TARGET_FILE_BYTES // max(row_bytes, 1), 1000))
            .partitionBy(*partitions)
            .save(path))
        action = "created"
    DeltaTable.forPath(spark, path).generate("symlink_format_manifest")
    return action
