"""Tudo o que fala com a AWS fora do Spark: segredos, aviso de falha e caminhos no S3."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import boto3


def _region(arn: str) -> str:
    return arn.split(":")[3]


def read_secret(secret_arn: str) -> str:
    """Texto do segredo no Secrets Manager."""
    client = boto3.client("secretsmanager", region_name=_region(secret_arn))
    return client.get_secret_value(SecretId=secret_arn)["SecretString"]


def notify(queue_arn: str, body: dict) -> None:
    """Publica ``body`` (JSON) na fila SQS do ARN, com o horário do envio."""
    _, _, _, region, account, queue = queue_arn.split(":")[:6]
    client = boto3.client("sqs", region_name=region)
    url = client.get_queue_url(QueueName=queue, QueueOwnerAWSAccountId=account)["QueueUrl"]
    message = {**body, "sent_at": datetime.now(timezone.utc).isoformat()}
    client.send_message(QueueUrl=url, MessageBody=json.dumps(message, ensure_ascii=False))


def base_path(output_uri: str) -> str:
    """Raiz do bucket a partir do destino da tabela: ``s3://b/a/b/c`` → ``s3://b``.

    O destino segue ``s3://<bucket>/<area>/<dataset>/<tabela>``; os três últimos níveis são descartados.
    """
    scheme, _, rest = output_uri.rstrip("/").partition("://")
    parts = rest.split("/")
    if not scheme or len(parts) < 4:
        raise ValueError(f"--output_uri deve ser s3://<bucket>/<area>/<dataset>/<tabela>: {output_uri}")
    return f"{scheme}://{'/'.join(parts[:-3])}"


def join_path(root: str, *parts: str) -> str:
    return "/".join([root.rstrip("/"), *(p.strip("/") for p in parts)])
