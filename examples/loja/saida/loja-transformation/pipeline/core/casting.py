"""Expressões de conversão de cada coluna, montadas para caber num único ``select``."""

from __future__ import annotations

from pyspark.sql import Column
from pyspark.sql import functions as F
from pyspark.sql.types import (BooleanType, DataType, DateType, DecimalType, NumericType, StringType,
                               TimestampType)

TRUE_VALUES = ("s", "S", "y", "Y", "1", "true", "TRUE", "True")
FALSE_VALUES = ("n", "N", "0", "false", "FALSE", "False")


def tidy_timestamp(c: Column) -> Column:
    """Deixa um texto de data e hora no formato que ``to_timestamp`` entende.

    Tira espaços das pontas, troca ``/`` por ``-`` e o espaço entre data e hora por ``T``.
    Textos curtos (só a data) passam sem mudança.
    """
    text = F.trim(c)
    iso = F.regexp_replace(F.regexp_replace(text, "/", "-"), r"^(\d{4}-\d{2}-\d{2}) +", "$1T")
    return F.when(F.length(text) >= 16, iso).otherwise(text)


def _by_type(c: Column, data_type: DataType) -> Column:
    if isinstance(data_type, StringType):
        return F.upper(F.trim(c))
    if isinstance(data_type, NumericType):
        return c.cast(data_type)
    if isinstance(data_type, DateType):
        return F.to_date(c)
    if isinstance(data_type, TimestampType):
        return F.to_timestamp(tidy_timestamp(c))
    if isinstance(data_type, BooleanType):
        return F.when(c.isin(*TRUE_VALUES), F.lit(True)).when(c.isin(*FALSE_VALUES), F.lit(False))
    return c.cast(data_type)


def cast_expr(name: str, data_type: DataType, cast: str | None, source_format: str | None = None) -> Column:
    """Expressão da coluna ``name`` já convertida conforme ``cast`` (ver ``ColumnSpec``)."""
    c = F.col(name)
    if cast is None:
        return c
    if cast == "centavos":
        return (c.cast(DecimalType(38, 0)) / F.lit(100)).cast(data_type)
    if cast == "format" and source_format:
        if isinstance(data_type, DateType):
            return F.to_date(c, source_format)
        if isinstance(data_type, TimestampType):
            return F.to_timestamp(tidy_timestamp(c), source_format)
    return _by_type(c, data_type)
