"""Drift de schema: comparação da origem com o contrato, relatório, configuração e gravação (sem Spark)."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
import yaml
from configs import ACTOR, CLIENTE

from ingestion import storage
from ingestion.config import ConfigError, parse_config
from ingestion.connectors import get_connector
from ingestion.drift import DriftPolicy, comparar, familia
from ingestion.main import build_parser, drift_dir

AGORA = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)

# Como o Spark JDBC devolve a tabela ERP.TB_CLIENTE do Oracle (colunas em maiúsculas)
CLIENTE_OK = [("CD_CLIENTE", "decimal(18,0)"), ("NU_CPF", "string"), ("NM_CLIENTE", "string"),
              ("DH_INCL_RGST", "timestamp"), ("DH_ATLZ_RGST", "timestamp")]


def _cfg(text: str = CLIENTE, edit=None):
    data = yaml.safe_load(text)
    if edit:
        edit(data)
    return parse_config(yaml.safe_dump(data), "prd")


@pytest.mark.parametrize("tipo, esperado", [
    ("int", "integer"), ("bigint", "integer"), ("decimal(18,0)", "integer"), ("decimal(12,2)", "number"),
    ("double", "number"), ("string", "string"), ("varchar(20)", "string"), ("boolean", "boolean"),
    ("date", "date"), ("timestamp", "timestamp"), ("timestamp_ntz", "timestamp"), ("binary", ""),
])
def test_familia(tipo, esperado):
    assert familia(tipo) == esperado


def test_sem_drift():
    drift = comparar(_cfg(), CLIENTE_OK, agora=AGORA)
    assert drift.vazio and drift.blocking == []


def test_colunas_auxiliares_da_query_sao_ignoradas():
    drift = comparar(_cfg(), CLIENTE_OK + [("@timestamp", "timestamp"), ("@version", "string")])
    assert drift.vazio


def test_coluna_removida_bloqueia():
    origem = [c for c in CLIENTE_OK if c[0] != "NM_CLIENTE"]
    drift = comparar(_cfg(), origem)
    assert drift.removed == [{"name": "NM_CLIENTE", "expectedType": "VARCHAR2(200)"}]
    assert drift.blocking == ["removed"]


def test_coluna_nova_so_avisa():
    drift = comparar(_cfg(), CLIENTE_OK + [("DS_TELEFONE", "string")])
    assert drift.added == [{"name": "ds_telefone", "observedType": "string"}]
    assert drift.blocking == []
    assert "novas na origem: ds_telefone" in drift.resumo()


def test_tipo_diferente_bloqueia_e_tipos_compativeis_passam():
    origem = [("CD_CLIENTE", "string")] + CLIENTE_OK[1:]
    drift = comparar(_cfg(), origem)
    assert drift.type_changed == [{"name": "CD_CLIENTE", "expectedType": "NUMBER(18,0)", "observedType": "string"}]
    assert drift.blocking == ["typeChanged"]
    # DATE do Oracle chega como timestamp, e número inteiro cabe em "number": não é drift
    compativeis = [("CD_CLIENTE", "bigint")] + CLIENTE_OK[1:3] + [("DH_INCL_RGST", "date"),
                                                                    ("DH_ATLZ_RGST", "timestamp")]
    assert comparar(_cfg(), compativeis).vazio


def test_politica_muda_a_severidade():
    origem = [c for c in CLIENTE_OK if c[0] != "NM_CLIENTE"] + [("DS_TELEFONE", "string")]
    drift = comparar(_cfg(), origem, DriftPolicy(added="error", removed="warning", type_changed="error"))
    assert drift.blocking == ["added"]
    drift = comparar(_cfg(), origem, DriftPolicy(added="ignore", removed="ignore"))
    assert drift.vazio


def test_relatorio_json():
    drift = comparar(_cfg(), [c for c in CLIENTE_OK if c[0] != "NU_CPF"], agora=AGORA)
    doc = json.loads(drift.to_json())
    assert doc["apiVersion"] == "moenda/drift/v1"
    assert doc["contract"]["version"] and doc["dataset"] == "varejo" and doc["table"] == "cliente"
    assert doc["sourceTable"] == "ERP.TB_CLIENTE" and doc["env"] == "prd"
    assert doc["detectedAt"] == "2026-11-30T12:00:00Z"
    assert doc["removed"][0]["name"] == "NU_CPF" and doc["blocking"] == ["removed"]


def test_config_schema_drift():
    assert _cfg().drift == DriftPolicy()
    cfg = _cfg(edit=lambda d: d.update(schemaDrift={"added": "error", "typeChanged": "warning"}))
    assert cfg.drift == DriftPolicy(added="error", removed="error", type_changed="warning")
    with pytest.raises(ConfigError, match="schemaDrift.removed"):
        _cfg(edit=lambda d: d.update(schemaDrift={"removed": "talvez"}))
    with pytest.raises(ConfigError, match="chave desconhecida"):
        _cfg(edit=lambda d: d.update(schemaDrift={"renamed": "error"}))


def test_query_de_schema_nao_le_linhas():
    q = get_connector("postgres").build_schema_query(_cfg(ACTOR))
    assert q == "(SELECT * FROM public.actor t WHERE 1 = 0) tab"


def test_gravacao_local_e_file_uri(tmp_path):
    destino = storage.join(str(tmp_path), "varejo", "cliente", "x.drift.json")
    storage.write_text(destino, "{}")
    assert (tmp_path / "varejo" / "cliente" / "x.drift.json").read_text(encoding="utf-8") == "{}"
    storage.write_text((tmp_path / "uri" / "y.json").as_uri(), "[]")
    assert (tmp_path / "uri" / "y.json").read_text(encoding="utf-8") == "[]"


def test_pasta_do_drift_padrao():
    args = build_parser().parse_args(["--config", "x", "--env", "prd", "--raw-bucket", "s3://lake-{env}-raw/"])
    args.drift_dir = ""
    assert drift_dir(args) == "s3://lake-prd-raw/_moenda/drift"
    args.drift_dir = "s3://relatorios-{env}/drift"
    assert drift_dir(args) == "s3://relatorios-prd/drift"
