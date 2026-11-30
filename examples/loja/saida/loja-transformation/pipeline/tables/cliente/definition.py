"""Definição da tabela cliente — gerada pela Moenda (detalhes em docs_sdd/cliente_sdd_doc.md)."""

from pyspark.sql.types import IntegerType, StringType, TimestampType

from pipeline.core.spec import ColumnSpec, TableSpec


class ClienteTable(TableSpec):
    name = "cliente"
    database = "loja"
    comment = "Clientes cadastrados na loja"

    columns = [
        ColumnSpec("id", "id_cliente", IntegerType(), "Identificador do cliente", cast="default"),
        ColumnSpec("name", "nm_nome", StringType(), "Nome completo do cliente", cast="default"),
        ColumnSpec("email", "ds_email", StringType(), "E-mail de contato do cliente", cast="default"),
        ColumnSpec("document", "nu_documento", StringType(), "CPF do cliente", encrypted=True, cast=None),
        ColumnSpec("city", "ds_cidade", StringType(), "Cidade do cliente", cast="default"),
        ColumnSpec("created_at", "dh_criacao", TimestampType(), "Data e hora do cadastro", cast="default"),
        ColumnSpec("@timestamp", "dh_ingestao", TimestampType(), "Momento em que a linha foi lida da origem pela ingestão.", cast="default"),
    ]

    keys = ["id_cliente"]
    partitions = ["dt_ref_criacao", "dt_processamento"]
    order_by = "dh_ingestao"

    other_comments = {
        "dt_ref_criacao": "Dia de criacao (yyyyMMdd), partição de negócio.",
        "dt_processamento": "Dia da carga (yyyyMMdd).",
        "dh_inclusao": "Momento em que a linha entrou na camada tratada.",
        "dh_alteracao": "Momento da última alteração da linha na camada tratada.",
    }

    row_bytes = 196
