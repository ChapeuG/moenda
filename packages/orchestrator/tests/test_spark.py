"""Partes que precisam de Spark local: criptografia, qualidade e DDL do catálogo.

Pulados automaticamente se o pyspark não estiver instalado (pip install -e .[dev]).
"""

from __future__ import annotations

import base64
import os
import sys

import pytest
from configs import ACTOR, CLIENTE

pyspark = pytest.importorskip("pyspark")

from pyspark.sql import SparkSession  # noqa: E402
from pyspark.sql import functions as F  # noqa: E402

from ingestion.catalog import create_table_sql  # noqa: E402
from ingestion.config import QualityRule, parse_config  # noqa: E402
from ingestion.crypto import encrypt_columns  # noqa: E402
from ingestion.quality import QualityError, run_checks  # noqa: E402

KEY = base64.b64encode(b"0123456789abcdef").decode()  # AES-128 de teste
# Schema da origem igual ao contrato CLIENTE (o que a query sem linhas devolve)
CLIENTE_SCHEMA = [("CD_CLIENTE", "decimal(18,0)"), ("NU_CPF", "string"), ("NM_CLIENTE", "string"),
                  ("DH_INCL_RGST", "timestamp"), ("DH_ATLZ_RGST", "timestamp")]


@pytest.fixture(scope="module")
def spark():
    os.environ.setdefault("PYSPARK_PYTHON", "python")
    session = (SparkSession.builder.master("local[1]").appName("tests")
               .config("spark.sql.session.timeZone", "UTC")
               .config("spark.ui.enabled", "false")
               .getOrCreate())
    yield session
    session.stop()


def test_encrypt_roundtrip_matches_transformation(spark):
    df = spark.sql("SELECT * FROM VALUES ('12345678901', 'Ana'), (CAST(NULL AS STRING), 'Bia') AS t(nu_cpf, nome)")
    out = encrypt_columns(df, ["NU_CPF"], KEY)
    assert out.columns == ["nu_cpf", "nome"]

    rows = out.orderBy("nome").collect()
    assert rows[0].nu_cpf != "12345678901" and rows[1].nu_cpf is None
    assert rows[0].nome == "Ana"

    # Mesma descriptografia usada na transformação (Scala): aes_decrypt(unbase64(col), unbase64(chave), 'ECB')
    plain = out.select(F.expr(f"cast(aes_decrypt(unbase64(nu_cpf), unbase64('{KEY}'), 'ECB') as string)").alias("v"))
    assert plain.collect()[0].v == "12345678901"


def test_encrypt_missing_column_fails(spark):
    df = spark.sql("SELECT 'a' AS nome")
    with pytest.raises(ValueError, match="nu_cpf"):
        encrypt_columns(df, ["nu_cpf"], KEY)


def test_quality_error_and_warning(spark):
    df = spark.sql("SELECT * FROM VALUES (1, CAST(NULL AS STRING)), (1, 'x') AS t(id, nome)")
    # warning não interrompe
    run_checks(df, (QualityRule("notNull", severity="warning", columns=("nome",)),), "t")
    with pytest.raises(QualityError, match="unique"):
        run_checks(df, (QualityRule("unique", columns=("ID",)),
                        QualityRule("rowCount", bounds={"mustBeGreaterThan": 0})), "t")


def test_create_table_sql(spark):
    cfg = parse_config(ACTOR, "prd",
                       raw_bucket="s3://datalake-{env}-raw")
    schema = spark.createDataFrame([], "actor_id int, first_name string, last_update timestamp, `@version` string").schema
    sql = create_table_sql(cfg, schema)
    assert "CREATE EXTERNAL TABLE IF NOT EXISTS `raw_sakila`.`actor`" in sql
    assert "`actor_id` int" in sql and "`@version` string" in sql
    assert "PARTITIONED BY (`dt_ingestao` string)" in sql
    assert "LOCATION 's3://datalake-prd-raw/sakila/actor/'" in sql


@pytest.mark.skipif(sys.platform == "win32" and not os.environ.get("HADOOP_HOME"),
                    reason="escrita local do Spark no Windows exige winutils (HADOOP_HOME); roda no CI Linux")
def test_run_table_end_to_end(spark, tmp_path, monkeypatch):
    """Pipeline completo com a leitura JDBC e as secrets simuladas: qualidade → criptografia → JSON gzip → partição."""
    import yaml

    from ingestion import pipeline

    data = yaml.safe_load(CLIENTE)
    cfg = parse_config(yaml.safe_dump(data), "prd", raw_bucket=(tmp_path / "raw").as_uri())

    source = spark.sql(
        "SELECT * FROM VALUES (1, '12345678901', 'Ana', TIMESTAMP'2026-10-05 10:00:00', TIMESTAMP'2026-10-05 11:00:00') "
        "AS t(CD_CLIENTE, NU_CPF, NM_CLIENTE, DH_INCL_RGST, DH_ATLZ_RGST)")
    queries, tables = [], []

    def fake_read(spark_, config, jdbc, day, params):
        queries.append(day)
        assert jdbc["password"] == "p" and jdbc["driver"] == "oracle.jdbc.OracleDriver"
        return source.select(*[F.col(c).alias(c.lower()) for c in source.columns])

    monkeypatch.setattr(pipeline, "read_source", fake_read)
    monkeypatch.setattr(pipeline, "source_schema", lambda *a: CLIENTE_SCHEMA)
    monkeypatch.setattr(pipeline, "get_secret", lambda _id: {"username": "u", "password": "p"})
    monkeypatch.setattr(pipeline, "get_secret_field", lambda _arn, _field: KEY)
    monkeypatch.setattr(pipeline.catalog, "ensure_table", lambda s, c, schema, parts: tables.append((schema, parts)))

    params = pipeline.RunParams(env="prd", start_date="2026-10-04", end_date="2026-10-05")
    result = pipeline.run_table(spark, cfg, params)

    assert result.ok, result.error
    assert sorted(queries) == ["2026-10-04", "2026-10-05"]
    assert sorted(result.partitions) == ["20261005", "20261006"]  # reprocessamento: D grava em D+1
    files = list((tmp_path / "raw" / "varejo" / "cliente" / "dt_ingestao=20261006").glob("*.json.gz"))
    assert files, "JSON gzip não foi gravado"

    written = spark.read.json(str(tmp_path / "raw" / "varejo" / "cliente" / "dt_ingestao=20261006"))
    row = written.collect()[0]
    assert row.nu_cpf != "12345678901" and row.nm_cliente == "Ana"
    assert {"@timestamp", "@version"}.isdisjoint(written.columns)  # vêm da query JDBC real, não do fake
    assert tables and sorted(tables[0][1]) == ["20261005", "20261006"]


@pytest.mark.skipif(sys.platform == "win32" and not os.environ.get("HADOOP_HOME"),
                    reason="escrita local do Spark no Windows exige winutils (HADOOP_HOME); roda no CI Linux")
def test_run_table_skip_catalog(spark, tmp_path, monkeypatch):
    """--skip-catalog: grava na raw local e não toca no Glue/Athena."""
    import yaml

    from ingestion import pipeline

    cfg = parse_config(yaml.safe_dump(yaml.safe_load(CLIENTE)), "prd", raw_bucket=(tmp_path / "raw").as_uri())
    source = spark.sql("SELECT 1 AS cd_cliente, '12345678901' AS nu_cpf, 'Ana' AS nm_cliente, "
                       "TIMESTAMP'2026-10-05 10:00:00' AS dh_incl_rgst, TIMESTAMP'2026-10-05 11:00:00' AS dh_atlz_rgst")
    monkeypatch.setattr(pipeline, "read_source", lambda *a: source)
    monkeypatch.setattr(pipeline, "source_schema", lambda *a: CLIENTE_SCHEMA)
    monkeypatch.setattr(pipeline, "get_secret", lambda _id: {"username": "u", "password": "p"})
    monkeypatch.setattr(pipeline, "get_secret_field", lambda _arn, _field: KEY)
    monkeypatch.setattr(pipeline.catalog, "ensure_table", lambda *a: pytest.fail("não deveria registrar no catálogo"))

    params = pipeline.RunParams(env="prd", start_date="2026-10-05", catalog=False)
    result = pipeline.run_table(spark, cfg, params)
    assert result.ok, result.error
    assert list((tmp_path / "raw" / "varejo" / "cliente").glob("dt_ingestao=*/*.json.gz"))


def test_run_table_drift_blocks_before_reading(spark, tmp_path, monkeypatch):
    """Coluna do contrato removida na origem: a carga não lê nada, falha citando o contrato e grava o drift.json."""
    import json

    import yaml

    from ingestion import pipeline

    cfg = parse_config(yaml.safe_dump(yaml.safe_load(CLIENTE)), "prd", raw_bucket=(tmp_path / "raw").as_uri())
    origem = [c for c in CLIENTE_SCHEMA if c[0] != "NU_CPF"] + [("DS_TELEFONE", "string")]
    monkeypatch.setattr(pipeline, "source_schema", lambda *a: origem)
    monkeypatch.setattr(pipeline, "read_source", lambda *a: pytest.fail("não deveria ler a origem"))
    monkeypatch.setattr(pipeline, "get_secret", lambda _id: {"username": "u", "password": "p"})
    monkeypatch.setattr(pipeline, "get_secret_field", lambda _arn, _field: KEY)

    drift_dir = tmp_path / "drift"
    params = pipeline.RunParams(env="prd", start_date="2026-10-05", catalog=False, drift_dir=str(drift_dir))
    result = pipeline.run_table(spark, cfg, params)

    assert not result.ok and "SchemaDriftError" in result.error
    assert "NU_CPF" in result.error and cfg.contract_id in result.error and "moenda plan" in result.error
    relatorios = list((drift_dir / "varejo" / "cliente").glob("*.drift.json"))
    assert len(relatorios) == 1
    doc = json.loads(relatorios[0].read_text(encoding="utf-8"))
    assert doc["removed"][0]["name"] == "NU_CPF" and doc["added"][0]["name"] == "ds_telefone"
    assert doc["blocking"] == ["removed"]


@pytest.mark.skipif(sys.platform == "win32" and not os.environ.get("HADOOP_HOME"),
                    reason="escrita local do Spark no Windows exige winutils (HADOOP_HOME); roda no CI Linux")
def test_run_table_drift_warning_keeps_loading(spark, tmp_path, monkeypatch):
    """Coluna nova na origem: avisa, grava o drift.json e carga segue só com as colunas do contrato."""
    import yaml

    from ingestion import pipeline

    cfg = parse_config(yaml.safe_dump(yaml.safe_load(CLIENTE)), "prd", raw_bucket=(tmp_path / "raw").as_uri())
    source = spark.sql("SELECT 1 AS cd_cliente, '12345678901' AS nu_cpf, 'Ana' AS nm_cliente, "
                       "TIMESTAMP'2026-10-05 10:00:00' AS dh_incl_rgst, TIMESTAMP'2026-10-05 11:00:00' AS dh_atlz_rgst")
    monkeypatch.setattr(pipeline, "source_schema", lambda *a: CLIENTE_SCHEMA + [("DS_TELEFONE", "string")])
    monkeypatch.setattr(pipeline, "read_source", lambda *a: source)
    monkeypatch.setattr(pipeline, "get_secret", lambda _id: {"username": "u", "password": "p"})
    monkeypatch.setattr(pipeline, "get_secret_field", lambda _arn, _field: KEY)

    params = pipeline.RunParams(env="prd", start_date="2026-10-05", catalog=False, drift_dir=str(tmp_path / "drift"))
    result = pipeline.run_table(spark, cfg, params)

    assert result.ok, result.error
    assert result.drift is not None and result.drift.added[0]["name"] == "ds_telefone"
    assert list((tmp_path / "drift" / "varejo" / "cliente").glob("*.drift.json"))
    assert list((tmp_path / "raw" / "varejo" / "cliente").glob("dt_ingestao=*/*.json.gz"))
