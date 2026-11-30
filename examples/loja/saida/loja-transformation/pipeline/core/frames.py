"""Passos sobre DataFrame usados pelos jobs, na ordem em que aparecem."""

from __future__ import annotations

from datetime import datetime

from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F

from pipeline.core.casting import cast_expr
from pipeline.core.cloud import join_path
from pipeline.core.spec import LookupSpec, TableSpec

INSERTED_AT = "dh_inclusao"
UPDATED_AT = "dh_alteracao"


def conform(df: DataFrame, table: type[TableSpec]) -> DataFrame:
    """Renomeia, recorta e converte todas as colunas num único ``select``."""
    renamed = df.select([F.col(f"`{c}`").alias(table.renames().get(c, c)) for c in df.columns])
    for s in table.slices:
        renamed = renamed.withColumn(s.target, F.substring(F.col(s.parent), s.start, s.length))
    casts = {c.target: cast_expr(c.target, c.data_type, c.cast, c.source_format) for c in table.columns}
    casts.update({s.target: cast_expr(s.target, s.data_type, s.cast) for s in table.slices})
    return renamed.select([casts.get(c, F.col(c)).alias(c) for c in renamed.columns])


def add_lookups(df: DataFrame, lookups: list[LookupSpec], root: str) -> DataFrame:
    """Junta cada tabela de apoio ativa (pequena, por isso em broadcast) à tabela principal."""
    for n, lk in enumerate((lk for lk in lookups if lk.enabled), start=1):
        side = f"lk{n}"
        wanted = list(dict.fromkeys([*lk.bring, *lk.on, *lk.fixed]))
        other = df.sparkSession.read.format("delta").load(join_path(root, lk.path)).select(*wanted)
        other = other.select([F.col(c).alias(f"{side}__{c}") for c in wanted])
        cond = [F.col(f"{side}__{k}") == F.col(v) for k, v in lk.on.items()]
        cond += [F.col(f"{side}__{k}") == F.lit(v) for k, v in lk.fixed.items()]
        joined = df.join(F.broadcast(other), _all(cond), lk.how)
        kept = [F.col(f"{side}__{k}").alias(v) for k, v in lk.bring.items()]
        df = joined.select(*[F.col(c) for c in df.columns], *kept)
    return df


def _all(conditions: list):
    out = conditions[0]
    for c in conditions[1:]:
        out = out & c
    return out


def latest_per_key(df: DataFrame, keys: list[str], order_by: str) -> DataFrame:
    """Uma linha por chave: a de maior ``order_by``. ``row_number`` garante o resultado; ``dropDuplicates`` não."""
    rank = F.row_number().over(Window.partitionBy(*keys).orderBy(F.col(order_by).desc_nulls_last()))
    return df.withColumn("__pos", rank).where("__pos = 1").drop("__pos")


def stamp(df: DataFrame, at: datetime) -> DataFrame:
    """Colunas de controle da camada tratada. Na atualização, ``dh_inclusao`` não é sobrescrita (ver delta.py)."""
    when = F.lit(at).cast("timestamp")
    return df.withColumn(INSERTED_AT, when).withColumn(UPDATED_AT, when)
