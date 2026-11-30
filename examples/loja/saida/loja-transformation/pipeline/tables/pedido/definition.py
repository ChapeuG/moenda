"""Definição da tabela pedido — gerada pela Moenda (detalhes em docs_sdd/pedido_sdd_doc.md)."""

from pyspark.sql.types import DecimalType, IntegerType, StringType, TimestampType

from pipeline.core.spec import ColumnSpec, TableSpec


class PedidoTable(TableSpec):
    name = "pedido"
    database = "loja"
    comment = "Pedidos feitos pelos clientes da loja"

    columns = [
        ColumnSpec("id", "id_pedido", IntegerType(), "Identificador do pedido", cast="default"),
        ColumnSpec("customer_id", "id_cliente", IntegerType(), "Cliente que fez o pedido", cast="default"),
        ColumnSpec("status", "cd_status", StringType(), "Situação do pedido (ABERTO, PAGO, CANCELADO)", cast="default"),
        ColumnSpec("total_amount", "vl_total", DecimalType(12, 2), "Valor total do pedido em reais", cast="default"),
        ColumnSpec("created_at", "dh_criacao", TimestampType(), "Data e hora do pedido", cast="default"),
        ColumnSpec("@timestamp", "dh_ingestao", TimestampType(), "Momento em que a linha foi lida da origem pela ingestão.", cast="default"),
    ]

    keys = ["id_pedido"]
    partitions = ["dt_ref_criacao", "dt_processamento"]
    order_by = "dh_ingestao"

    other_comments = {
        "dt_ref_criacao": "Dia de criacao (yyyyMMdd), partição de negócio.",
        "dt_processamento": "Dia da carga (yyyyMMdd).",
        "dh_inclusao": "Momento em que a linha entrou na camada tratada.",
        "dh_alteracao": "Momento da última alteração da linha na camada tratada.",
    }

    row_bytes = 120
