r"""Ponto de entrada dos jobs do dataset loja.

    spark-submit --packages io.delta:delta-spark_2.12:3.3.0 main.py \
        --table_name <tabela> --data_source s3://<raw>/... --output_uri s3://<bucket>/<area>/loja/<tabela> \
        [--database <db>] [--s3_base_path s3://<bucket>] [--sqs_arn <fila para avisar falhas>]

O pacote ``pipeline`` precisa estar instalado no cluster (``pip install .``).
"""

from __future__ import annotations

import sys

from pyspark.sql import SparkSession

from pipeline.core.args import read_args, require
from pipeline.core.cloud import notify
from pipeline.core.failures import guarded
from pipeline.tables.cliente import job as cliente_job
from pipeline.tables.pedido import job as pedido_job

JOBS = {
    cliente_job.TABLE.name: cliente_job.run,
    pedido_job.TABLE.name: pedido_job.run,
}


def main(argv: list[str]) -> None:
    params = read_args(argv)
    require(params)
    table = params["table_name"]
    if table not in JOBS:
        raise SystemExit(f"--table_name {table} não existe neste projeto. Opções: {', '.join(sorted(JOBS))}")

    spark = (SparkSession.builder.appName(f"loja-{table}")
             .config("spark.sql.session.timeZone", "UTC")  # o mesmo fuso da ingestão
             .enableHiveSupport().getOrCreate())

    failure = guarded(lambda: JOBS[table](spark, params))
    if failure is None:
        return
    print(f"[{failure.kind.code}] {failure.kind.hint}\n{failure.detail}", file=sys.stderr)
    if params.get("sqs_arn"):
        notify(params["sqs_arn"], failure.as_message({k: params.get(k, "") for k in ("table_name", "data_source",
                                                                                     "output_uri")}))
    raise failure.error


if __name__ == "__main__":
    main(sys.argv[1:])
