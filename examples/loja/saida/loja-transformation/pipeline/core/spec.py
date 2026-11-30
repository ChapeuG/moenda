"""Descrição declarativa de uma tabela: colunas, recortes, consultas a tabelas de apoio e chaves.

Nada aqui toca no Spark em tempo de execução; os jobs leem estas classes para saber o que fazer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar

from pyspark.sql.types import DataType


@dataclass(frozen=True)
class ColumnSpec:
    """Uma coluna da origem e como ela chega na camada tratada.

    source:         nome na raw (como a ingestão gravou, em minúsculas).
    target:         nome na camada tratada (padrão de nomes).
    data_type:      tipo Spark final.
    comment:        comentário da coluna no catálogo.
    encrypted:      o valor já chega criptografado da ingestão e não é tocado.
    source_format:  formato de data/hora da origem, usado quando cast = "format".
    cast:           "default" (regra por tipo), "format" (usa source_format),
                    "centavos" (inteiro em centavos dividido por 100) ou None (mantém como veio).
    """

    source: str
    target: str
    data_type: DataType
    comment: str
    encrypted: bool = False
    source_format: str | None = None
    cast: str | None = "default"


@dataclass(frozen=True)
class SliceSpec:
    """Pedaço de uma coluna de texto de largura fixa que vira coluna própria (posições a partir de 1)."""

    parent: str
    target: str
    start: int
    length: int
    data_type: DataType
    comment: str
    cast: str | None = "default"


@dataclass(frozen=True)
class LookupSpec:
    """Consulta a uma tabela Delta pequena (de apoio) para trazer colunas extras.

    path:     caminho da tabela de apoio, relativo ao base path (ex: "apoio/moeda").
    on:       {coluna na tabela de apoio: coluna na tabela principal}.
    bring:    {coluna na tabela de apoio: nome que ela recebe na tabela principal}.
    fixed:    {coluna na tabela de apoio: valor literal} somado à condição do join.
    how:      tipo do join ("left" por padrão).
    enabled:  False desliga a consulta sem apagá-la.
    """

    path: str
    on: dict[str, str]
    bring: dict[str, str]
    fixed: dict[str, str] = field(default_factory=dict)
    how: str = "left"
    enabled: bool = True


class TableSpec:
    """Base das definições de tabela geradas em ``pipeline/tables/<tabela>/definition.py``."""

    name: ClassVar[str]
    database: ClassVar[str]
    comment: ClassVar[str] = ""
    columns: ClassVar[list[ColumnSpec]]
    slices: ClassVar[list[SliceSpec]] = []
    lookups: ClassVar[list[LookupSpec]] = []
    keys: ClassVar[list[str]]
    partitions: ClassVar[list[str]]
    #: coluna que decide qual linha fica quando a mesma chave aparece mais de uma vez (a maior vence)
    order_by: ClassVar[str]
    #: comentários das colunas que não estão em ``columns`` (partições e colunas de controle)
    other_comments: ClassVar[dict[str, str]] = {}
    #: bytes por linha, estimados pelo gerador, para calcular o tamanho dos arquivos na primeira carga
    row_bytes: ClassVar[int] = 256

    @classmethod
    def source_columns(cls) -> list[str]:
        return [c.source for c in cls.columns]

    @classmethod
    def renames(cls) -> dict[str, str]:
        return {c.source: c.target for c in cls.columns}

    @classmethod
    def comments(cls) -> dict[str, str]:
        found = {c.target: c.comment for c in cls.columns}
        found.update({s.target: s.comment for s in cls.slices})
        return {**found, **cls.other_comments}

    @classmethod
    def qualified_name(cls, database: str | None = None) -> str:
        return f"{database or cls.database}.{cls.name}"
