"""Carga da tabela cliente: raw (JSON da ingestão) → camada tratada (Delta) → catálogo."""

from __future__ import annotations

from datetime import datetime, timezone

from pyspark import StorageLevel
from pyspark.sql import SparkSession
from pyspark.sql.functions import col, date_format, lit
from pyspark.sql.types import StringType, StructField, StructType

from pipeline.core import catalog, delta, frames
from pipeline.core.cloud import base_path
from pipeline.tables.cliente.definition import ClienteTable

TABLE = ClienteTable


def run(spark: SparkSession, params: dict[str, str]) -> None:
    source, target = params["data_source"], params["output_uri"]
    database = params.get("database") or TABLE.database
    root = params.get("s3_base_path") or base_path(target)

    # Um único instante para a carga toda, decidido no driver
    started = datetime.now(timezone.utc)
    run_day = started.strftime("%Y%m%d")

    raw = spark.read.schema(StructType([StructField(c, StringType()) for c in TABLE.source_columns()])).json(source)
    df = frames.conform(raw, TABLE)
    df = (df
          .withColumn("dt_ref_criacao", date_format(col("dh_criacao"), "yyyyMMdd"))
          .withColumn("dt_processamento", lit(run_day))
          )
    df = frames.add_lookups(df, TABLE.lookups, root)
    df = frames.latest_per_key(df, TABLE.keys, TABLE.order_by)
    df = frames.stamp(df, started).persist(StorageLevel.MEMORY_AND_DISK)

    try:
        action = delta.upsert(spark, df, target, TABLE.keys, TABLE.partitions, TABLE.row_bytes)
        name = TABLE.qualified_name(database)
        catalog.ensure_table(spark, name, df.schema, TABLE.partitions, target, TABLE.comment, TABLE.comments())
        added = catalog.add_partitions(spark, name, df, TABLE.partitions)
        print(f"{name}: tabela Delta {action}, {added} partição(ões) registrada(s)")
    finally:
        df.unpersist()
