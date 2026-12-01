"""Registro de contratos: publicação com plan aprovado, versões imutáveis, índice e yml ativo.

Executa:
    python -m pytest tests/test_registry.py -v
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from moenda.cli import main
from moenda.plan import criar_plan
from moenda.registry import RegistryError, Storage, active_contract, build_artifacts, contract_key, publish

EXEMPLO = Path(__file__).resolve().parents[3] / "examples" / "loja"
CLIENTE = (EXEMPLO / "contracts" / "loja" / "cliente.odcs.yaml").read_text(encoding="utf-8")
NAMING = str(EXEMPLO / "saida" / "naming")


def _versao(texto: str, versao: str, coluna: str | None = None) -> str:
    c = yaml.safe_load(texto)
    c["version"] = versao
    if coluna:
        c["schema"][0]["properties"].append({"name": coluna, "logicalType": "string", "description": coluna})
    return yaml.safe_dump(c, sort_keys=False, allow_unicode=True)


def _publicar(storage: Storage, texto: str):
    anterior, _ = active_contract(storage, yaml.safe_load(texto))
    return publish(storage, texto, criar_plan(texto, anterior), build_artifacts(texto, naming_dir=NAMING))


def test_artefatos_iguais_ao_generate():
    artefatos = build_artifacts(CLIENTE, naming_dir=NAMING)
    gerado = (EXEMPLO / "saida" / "ingestion-config" / "loja" / "cliente.ingestion.yml").read_text(encoding="utf-8")
    assert artefatos["cliente.ingestion.yml"] == gerado
    assert any(k.startswith("transformation/loja-transformation/") for k in artefatos)
    regras = yaml.safe_load(artefatos["quality.yml"])["rules"]
    assert {r["executedBy"] for r in regras} == {"moenda-orchestrator"}
    assert {"email", None} <= {r["column"] for r in regras}


def test_regra_que_o_orquestrador_nao_executa_fica_registrada():
    c = yaml.safe_load(CLIENTE)
    c["schema"][0]["properties"][1]["quality"] = [{"metric": "invalidValues", "mustBe": 0,
                                                   "arguments": {"validValues": ["x"]}}]
    c["slaProperties"] = [{"property": "frequency", "value": 1, "unit": "d"}]
    artefatos = build_artifacts(yaml.safe_dump(c, sort_keys=False), naming_dir=NAMING)
    regras = yaml.safe_load(artefatos["quality.yml"])["rules"]
    assert any(r["metric"] == "invalidValues" and r["executedBy"] == "datacontract-cli" for r in regras)
    assert yaml.safe_load(artefatos["sla.yml"])["slaProperties"][0]["property"] == "frequency"


def test_publica_versoes_e_atualiza_indice_e_yml_ativo(tmp_path):
    storage = Storage(str(tmp_path))
    r1 = _publicar(storage, CLIENTE)
    assert (r1.dataset, r1.key, r1.version) == ("loja", "cliente", "1.0.0") and not r1.already
    assert (tmp_path / "loja" / "cliente" / "1.0.0" / "contract.odcs.yaml").read_text(encoding="utf-8") == CLIENTE

    v2 = _versao(CLIENTE, "1.1.0", "phone")
    _publicar(storage, v2)
    index = json.loads((tmp_path / "loja" / "cliente" / "index.json").read_text(encoding="utf-8"))
    assert index["active"] == "1.1.0" and [v["version"] for v in index["versions"]] == ["1.0.0", "1.1.0"]
    ativo = (tmp_path / "ingestion-config" / "loja" / "cliente.ingestion.yml").read_text(encoding="utf-8")
    assert "phone" in ativo

    manifest = json.loads((tmp_path / "loja" / "cliente" / "1.1.0" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["plan"]["previousVersion"] == "1.0.0" and manifest["plan"]["required"] == "minor"
    assert {f["path"] for f in manifest["files"]} >= {"contract.odcs.yaml", "cliente.ingestion.yml", "quality.yml"}

    texto, _ = active_contract(storage, yaml.safe_load(v2))
    assert texto == v2


def test_versao_publicada_e_imutavel(tmp_path):
    storage = Storage(str(tmp_path))
    _publicar(storage, CLIENTE)
    assert _publicar(storage, CLIENTE).already  # mesmo conteúdo: nada muda
    alterado = _versao(CLIENTE, "1.0.0", "phone")
    with pytest.raises(RegistryError, match="já está publicada com outro conteúdo"):
        publish(storage, alterado, criar_plan(alterado, CLIENTE), build_artifacts(alterado, naming_dir=NAMING))


def test_outro_contrato_na_mesma_chave_e_recusado(tmp_path):
    storage = Storage(str(tmp_path))
    _publicar(storage, CLIENTE)
    outro = yaml.safe_load(_versao(CLIENTE, "2.0.0"))
    outro["id"] = "00000000-0000-0000-0000-000000000000"
    texto = yaml.safe_dump(outro, sort_keys=False)
    with pytest.raises(RegistryError, match="já é do contrato"):
        publish(storage, texto, criar_plan(texto, CLIENTE), {})


def test_chave_do_contrato():
    c = yaml.safe_load(CLIENTE)
    assert contract_key(c) == ("loja", "cliente")
    c["schema"].append({"name": "outra", "properties": [{"name": "x"}]})
    assert contract_key(c) == ("loja", "loja-cliente")


# ---------------------------------------------------------------- comandos


def _cli(*args):
    return CliRunner().invoke(main, [*args])


def test_cli_publish_exige_aprovacao_e_respeita_plan_id(tmp_path):
    reg = str(tmp_path / "reg")
    contrato = tmp_path / "cliente.odcs.yaml"
    contrato.write_text(CLIENTE, encoding="utf-8")

    r = _cli("publish", str(contrato), "--registry", reg, "--naming-dir", NAMING)
    assert r.exit_code == 2 and "--plan-id" in r.output and not (tmp_path / "reg").exists()

    plan = json.loads(_cli("plan", str(contrato), "--registry", reg, "--json").output)[0]
    assert plan["anterior"] == "não está no registro: contrato novo"

    r = _cli("publish", str(contrato), "--registry", reg, "--naming-dir", NAMING, "--plan-id", "000000000000")
    assert r.exit_code == 1 and "não é o atual" in r.output and not (tmp_path / "reg").exists()

    r = _cli("publish", str(contrato), "--registry", reg, "--naming-dir", NAMING, "--plan-id", plan["id"])
    assert r.exit_code == 0, r.output
    assert (tmp_path / "reg" / "loja" / "cliente" / "1.0.0" / "manifest.json").exists()

    r = _cli("publish", str(contrato), "--registry", reg, "--naming-dir", NAMING, "--auto-approve")
    assert r.exit_code == 0 and "Nada a publicar" in r.output


def test_cli_publish_bloqueado_nao_grava(tmp_path):
    reg = tmp_path / "reg"
    contrato = tmp_path / "cliente.odcs.yaml"
    contrato.write_text(CLIENTE, encoding="utf-8")
    assert _cli("publish", str(contrato), "--registry", str(reg), "--naming-dir", NAMING,
                "--auto-approve").exit_code == 0

    sem_subir = yaml.safe_load(_versao(CLIENTE, "1.0.0"))
    sem_subir["schema"][0]["properties"].pop()  # remove coluna sem subir a MAJOR
    contrato.write_text(yaml.safe_dump(sem_subir, sort_keys=False), encoding="utf-8")
    r = _cli("publish", str(contrato), "--registry", str(reg), "--naming-dir", NAMING, "--auto-approve")
    assert r.exit_code == 1 and "Nada publicado" in r.output
    index = json.loads((reg / "loja" / "cliente" / "index.json").read_text(encoding="utf-8"))
    assert [v["version"] for v in index["versions"]] == ["1.0.0"]


def test_cli_plan_registry_compara_com_a_versao_ativa(tmp_path):
    reg = str(tmp_path / "reg")
    contrato = tmp_path / "cliente.odcs.yaml"
    contrato.write_text(CLIENTE, encoding="utf-8")
    _cli("publish", str(contrato), "--registry", reg, "--naming-dir", NAMING, "--auto-approve")
    contrato.write_text(_versao(CLIENTE, "1.1.0", "phone"), encoding="utf-8")
    p = json.loads(_cli("plan", str(contrato), "--registry", reg, "--json").output)[0]
    assert p["versao_anterior"] == "1.0.0" and p["exigida"] == "minor"
    assert p["anterior"] == "registro, versão ativa 1.0.0"
