"""Tabela externa no catálogo (Hive/Glue) apontando para o manifesto da tabela Delta, para o Athena ler."""

from __future__ import annotations

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql.types import DecimalType, StructField, StructType

PARTITIONS_PER_STATEMENT = 100


def _sql_type(f: StructField) -> str:
    if isinstance(f.dataType, DecimalType):
        return f"decimal({f.dataType.precision},{f.dataType.scale})"
    simple = f.dataType.simpleString()
    return {"integer": "int", "long": "bigint", "short": "smallint", "byte": "tinyint"}.get(simple, simple)


def _quote(text: str) -> str:
    return text[:255].replace("\\", "\\\\").replace("'", "\\'")


def _column(f: StructField, comments: dict[str, str]) -> str:
    note = comments.get(f.name)
    return f"`{f.name}` {_sql_type(f)}" + (f" COMMENT '{_quote(note)}'" if note else "")


def ensure_table(spark: SparkSession, name: str, schema: StructType, partitions: list[str], path: str,
                 comment: str = "", comments: dict[str, str] | None = None) -> None:
    """Cria a tabela se ainda não existir e acrescenta as colunas novas se já existir."""
    comments = comments or {}
    data = [f for f in schema.fields if f.name not in partitions]
    if not spark.catalog.tableExists(name):
        parts = [f for f in schema.fields if f.name in partitions]
        spark.sql(
            f"CREATE EXTERNAL TABLE IF NOT EXISTS {name} ("
            + ", ".join(_column(f, comments) for f in data) + ")"
            + (f" COMMENT '{_quote(comment)}'" if comment else "")
            + " PARTITIONED BY (" + ", ".join(_column(f, comments) for f in parts) + ")"
            + " ROW FORMAT SERDE 'org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe'"
            + " STORED AS INPUTFORMAT 'org.apache.hadoop.hive.ql.io.SymlinkTextInputFormat'"
            + " OUTPUTFORMAT 'org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat'"
            + f" LOCATION '{path.rstrip('/')}/_symlink_format_manifest/'")
        return
    known = {c.name for c in spark.catalog.listColumns(name)}
    new = [f for f in data if f.name not in known]
    if new:
        spark.sql(f"ALTER TABLE {name} ADD COLUMNS (" + ", ".join(_column(f, comments) for f in new) + ")")


def add_partitions(spark: SparkSession, name: str, df: DataFrame, partitions: list[str]) -> int:
    """Registra no catálogo só as partições presentes nesta carga (sem ``MSCK REPAIR``). Devolve quantas."""
    values = [tuple(r) for r in df.select(*partitions).distinct().collect()]
    for i in range(0, len(values), PARTITIONS_PER_STATEMENT):
        chunk = values[i:i + PARTITIONS_PER_STATEMENT]
        specs = " ".join(
            "PARTITION (" + ", ".join(f"{p}='{v}'" for p, v in zip(partitions, row)) + ")" for row in chunk)
        spark.sql(f"ALTER TABLE {name} ADD IF NOT EXISTS {specs}")
    return len(values)
