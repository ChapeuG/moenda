"""Roda o projeto PySpark gerado em examples/loja/saida contra um Spark local com Delta e catálogo Hive.

    pip install "pyspark==3.5.*" "delta-spark==3.3.0" boto3
    python examples/loja/teste_transformacao.py

Carrega a tabela pedido duas vezes (primeira carga e MERGE) e confere linhas, colunas de controle e catálogo.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from delta import configure_spark_with_delta_pip
from pyspark.sql import SparkSession

PROJECT = Path(__file__).parent / "saida" / "loja-transformation"
sys.path.insert(0, str(PROJECT))

from pipeline.core.failures import guarded  # noqa: E402
from pipeline.tables.pedido import job  # noqa: E402


def _raw(folder: Path, rows: list[dict]) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "parte.json").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    return str(folder)


def main() -> None:
    work = Path(tempfile.mkdtemp())
    builder = (SparkSession.builder.master("local[2]").appName("teste-loja")
               .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
               .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
               .config("spark.sql.session.timeZone", "UTC")
               .config("spark.sql.warehouse.dir", str(work / "warehouse"))
               .config("javax.jdo.option.ConnectionURL", f"jdbc:derby:;databaseName={work / 'metastore'};create=true")
               .enableHiveSupport())
    spark = configure_spark_with_delta_pip(builder).getOrCreate()
    spark.sql("CREATE DATABASE IF NOT EXISTS loja")

    target = f"file://{work}/lake/vendas/loja/pedido"
    first = _raw(work / "raw1", [
        {"id": "1", "customer_id": "10", "status": "aberto", "total_amount": "10.50",
         "created_at": "2026-11-01 10:00:00", "@timestamp": "2026-11-02T00:00:00Z"},
        {"id": "1", "customer_id": "10", "status": "pago", "total_amount": "10.50",
         "created_at": "2026-11-01 10:00:00", "@timestamp": "2026-11-02T01:00:00Z"},
        {"id": "2", "customer_id": "11", "status": "aberto", "total_amount": "5",
         "created_at": "2026/11/05 08:30:00", "@timestamp": "2026-11-02T00:00:00Z"},
    ])
    assert guarded(lambda: job.run(spark, {"data_source": first, "output_uri": target})) is None

    df = spark.read.format("delta").load(target)
    rows = {r["id_pedido"]: r for r in df.collect()}
    assert set(rows) == {1, 2}, rows
    assert rows[1]["cd_status"] == "PAGO", rows[1]                # ficou a linha mais recente
    inserted = rows[1]["dh_inclusao"]

    second = _raw(work / "raw2", [
        {"id": "1", "customer_id": "10", "status": "cancelado", "total_amount": "10.50",
         "created_at": "2026-11-01 10:00:00", "@timestamp": "2026-11-03T00:00:00Z"},
        {"id": "3", "customer_id": "12", "status": "aberto", "total_amount": "7.25",
         "created_at": "2026-11-06T09:00:00", "@timestamp": "2026-11-03T00:00:00Z"},
    ])
    assert guarded(lambda: job.run(spark, {"data_source": second, "output_uri": target})) is None

    rows = {r["id_pedido"]: r for r in spark.read.format("delta").load(target).collect()}
    assert set(rows) == {1, 2, 3}, rows
    assert rows[1]["cd_status"] == "CANCELADO"
    assert rows[1]["dh_inclusao"] == inserted, "dh_inclusao mudou no MERGE"
    assert rows[1]["dh_alteracao"] >= inserted

    assert spark.catalog.tableExists("loja.pedido")
    parts = [r[0] for r in spark.sql("SHOW PARTITIONS loja.pedido").collect()]
    assert any("dt_ref_criacao=20261106" in p for p in parts), parts
    assert Path(f"{work}/lake/vendas/loja/pedido/_symlink_format_manifest").exists()

    failure = guarded(lambda: job.run(spark, {"data_source": str(work / "nao-existe"), "output_uri": target}))
    assert failure is not None and failure.kind.code == "NAO_ENCONTRADO", failure
    print("projeto gerado ok: primeira carga, MERGE, catálogo, partições e classificação de falha")


if __name__ == "__main__":
    main()
