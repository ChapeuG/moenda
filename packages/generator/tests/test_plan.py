"""Testes do moenda plan: diferenças entre versões do contrato, versão exigida e o comando.

Executa:
    python -m pytest tests/test_plan.py -v
"""

from __future__ import annotations

import copy
import json
import subprocess

import pytest
import yaml
from click.testing import CliRunner

from moenda.cli import main
from moenda.plan import criar_plan, salto_de_versao

BASE = {
    "apiVersion": "v3.2.0",
    "kind": "DataContract",
    "id": "11111111-2222-3333-4444-555555555555",
    "name": "loja-cliente",
    "version": "1.0.0",
    "status": "active",
    "dataProduct": "loja",
    "servers": [{"server": "prd", "environment": "prd", "type": "postgres", "host": "db.exemplo", "port": 5432}],
    "schema": [{
        "name": "cliente",
        "physicalName": "public.cliente",
        "description": "Clientes",
        "customProperties": [{"property": "loadMode", "value": "incremental"},
                             {"property": "rawPartitionColumn", "value": "dt_ingestao"}],
        "properties": [
            {"name": "id", "physicalType": "INTEGER", "primaryKey": True, "required": True},
            {"name": "email", "physicalType": "VARCHAR(160)", "required": True,
             "quality": [{"metric": "nullValues", "mustBe": 0, "severity": "error"}]},
            {"name": "document", "physicalType": "VARCHAR(14)"},
            {"name": "created_at", "physicalType": "TIMESTAMP", "partitioned": True},
        ],
    }],
}


def _texto(contrato: dict) -> str:
    return yaml.safe_dump(contrato, sort_keys=False, allow_unicode=True)


def _novo(versao: str, mudar) -> dict:
    c = copy.deepcopy(BASE)
    c["version"] = versao
    mudar(c)
    return c


def _cols(c: dict) -> list[dict]:
    return c["schema"][0]["properties"]


def _plan(versao: str, mudar):
    return criar_plan(_texto(_novo(versao, mudar)), _texto(BASE))


def test_sem_mudanca_nao_bloqueia():
    p = criar_plan(_texto(BASE), _texto(BASE))
    assert p.mudancas == [] and not p.bloqueado and p.exigida == "nenhuma"


def test_coluna_nova_exige_minor():
    p = _plan("1.1.0", lambda c: _cols(c).append({"name": "phone", "physicalType": "VARCHAR(20)"}))
    assert [(m.area, m.alvo, m.tipo, m.nivel) for m in p.mudancas] == [("schema", "phone", "+", "minor")]
    assert p.exigida == "minor" and p.salto == "minor" and not p.bloqueado
    assert p.artefatos == ["ingestion.yml", "transformação"]


def test_coluna_nova_mostra_seguranca_e_qualidade():
    nova = {"name": "phone", "physicalType": "VARCHAR(20)", "classification": "restricted",
            "customProperties": [{"property": "encrypt", "value": True}],
            "quality": [{"metric": "nullValues", "mustBe": 0, "severity": "warning"}]}
    p = _plan("1.1.0", lambda c: _cols(c).append(nova))
    areas = {(m.area, m.detalhe) for m in p.mudancas}
    assert ("segurança", "criptografada") in areas
    assert ("segurança", "classificação restricted") in areas
    assert any(a == "qualidade" and "nullValues" in d for a, d in areas)


def test_coluna_nova_com_versao_patch_bloqueia():
    p = _plan("1.0.1", lambda c: _cols(c).append({"name": "phone", "physicalType": "VARCHAR(20)"}))
    assert p.bloqueado
    assert "MINOR (1.1.0)" in p.bloqueios[0]


@pytest.mark.parametrize("mudar, detalhe", [
    (lambda c: _cols(c).pop(2), "removida"),
    (lambda c: _cols(c)[2].update(physicalType="VARCHAR(20)"), "tipo VARCHAR(14) → VARCHAR(20)"),
    (lambda c: _cols(c)[0].update(primaryKey=False), "deixa de ser chave"),
    (lambda c: _cols(c)[1].update(required=False), "deixa de ser obrigatória"),
])
def test_quebra_de_compatibilidade_exige_major(mudar, detalhe):
    p = _plan("1.1.0", mudar)
    assert p.exigida == "major"
    assert any(detalhe in m.detalhe for m in p.mudancas)
    assert p.bloqueado and "MAJOR (2.0.0)" in p.bloqueios[0]
    assert not _plan("2.0.0", mudar).bloqueado


def test_versao_igual_com_mudanca_bloqueia():
    p = _plan("1.0.0", lambda c: c["schema"][0].update(description="Clientes da loja"))
    assert p.exigida == "patch" and p.bloqueado


def test_versao_que_desce_bloqueia():
    p = criar_plan(_texto(_novo("0.9.0", lambda c: None)), _texto(BASE))
    assert p.bloqueado and "desceu" in p.bloqueios[0]


def test_qualidade_seguranca_e_carga():
    def mudar(c):
        _cols(c)[1]["quality"] = []
        _cols(c)[2]["customProperties"] = [{"property": "encrypt", "value": True}]
        c["schema"][0]["customProperties"][0]["value"] = "full"

    p = _plan("1.1.0", mudar)
    pares = {(m.area, m.tipo) for m in p.mudancas}
    assert {("qualidade", "-"), ("segurança", "~"), ("carga", "~")} <= pares
    assert p.exigida == "minor" and not p.bloqueado


def test_servidor_e_patch_e_ignora_credencial():
    def mudar(c):
        c["servers"][0]["host"] = "db2.exemplo"
        c["servers"][0]["password"] = "nao-deveria-estar-aqui"

    p = _plan("1.0.1", mudar)
    assert [(m.area, m.detalhe, m.nivel) for m in p.mudancas] == [("origem", "host", "patch")]
    assert "nao-deveria" not in json.dumps(p.to_dict())


def test_contrato_novo():
    p = criar_plan(_texto(BASE), None)
    assert p.versao_anterior is None and not p.bloqueado and p.salto == "contrato novo"


def test_id_muda_quando_o_contrato_muda():
    a = criar_plan(_texto(BASE), _texto(BASE)).id
    b = _plan("1.0.1", lambda c: c["schema"][0].update(description="outra")).id
    assert a != b and len(a) == 12


def test_salto_de_versao():
    assert salto_de_versao("1.2.3", "2.0.0") == "major"
    assert salto_de_versao("1.2.3", "1.3.0") == "minor"
    assert salto_de_versao("1.2.3", "1.2.4") == "patch"
    assert salto_de_versao("1.2.3", "1.2.3") == "nenhuma"
    assert salto_de_versao("1.2.3", "1.2.2") == "desceu"
    assert salto_de_versao("1.2", "1.3.0") == "inválida"


# ---------------------------------------------------------------- comando


def test_cli_com_base_bloqueia_e_sai_com_1(tmp_path):
    (tmp_path / "antes.odcs.yaml").write_text(_texto(BASE), encoding="utf-8")
    novo = _novo("1.0.1", lambda c: _cols(c).pop(2))
    (tmp_path / "cliente.odcs.yaml").write_text(_texto(novo), encoding="utf-8")
    r = CliRunner().invoke(main, ["plan", str(tmp_path / "cliente.odcs.yaml"),
                                  "--base", str(tmp_path / "antes.odcs.yaml"), "--json"])
    assert r.exit_code == 1, r.output
    saida = json.loads(r.output)
    assert saida[0]["bloqueado"] and saida[0]["exigida"] == "major"


def test_cli_pasta_contra_pasta(tmp_path):
    (tmp_path / "antes").mkdir()
    (tmp_path / "depois").mkdir()
    (tmp_path / "antes" / "cliente.odcs.yaml").write_text(_texto(BASE), encoding="utf-8")
    (tmp_path / "depois" / "cliente.odcs.yaml").write_text(_texto(BASE), encoding="utf-8")
    pedido = _novo("1.0.0", lambda c: c.update(name="loja-pedido", id="99999999-2222-3333-4444-555555555555"))
    (tmp_path / "depois" / "pedido.odcs.yaml").write_text(_texto(pedido), encoding="utf-8")
    r = CliRunner().invoke(main, ["plan", str(tmp_path / "depois"), "--base", str(tmp_path / "antes"), "--json"])
    assert r.exit_code == 0, r.output
    saida = {p["contrato"]: p for p in json.loads(r.output)}
    assert saida["loja-cliente"]["mudancas"] == []
    assert saida["loja-pedido"]["salto"] == "contrato novo"


def test_cli_compara_com_o_git(tmp_path):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    try:
        git("init", "-q")
    except (FileNotFoundError, subprocess.CalledProcessError):
        pytest.skip("git indisponível")
    git("config", "user.email", "teste@exemplo.com")
    git("config", "user.name", "Teste")
    arquivo = tmp_path / "cliente.odcs.yaml"
    arquivo.write_text(_texto(BASE), encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "contrato")
    arquivo.write_text(_texto(_novo("1.1.0", lambda c: _cols(c).append({"name": "phone"}))), encoding="utf-8")

    r = CliRunner().invoke(main, ["plan", str(arquivo), "--json"])
    assert r.exit_code == 0, r.output
    p = json.loads(r.output)[0]
    assert p["anterior"] == "git HEAD" and p["versao_anterior"] == "1.0.0" and p["exigida"] == "minor"

    r = CliRunner().invoke(main, ["plan", str(arquivo), "--git-ref", "nao-existe"])
    assert r.exit_code == 2 and "inexistente" in r.output


def test_cli_base_e_git_ref_juntos_e_erro(tmp_path):
    arquivo = tmp_path / "cliente.odcs.yaml"
    arquivo.write_text(_texto(BASE), encoding="utf-8")
    r = CliRunner().invoke(main, ["plan", str(arquivo), "--base", str(arquivo), "--git-ref", "HEAD"])
    assert r.exit_code == 2


# ---------------------------------------------------------------- drift → proposta

from moenda.plan import ler_drift, propor_do_drift  # noqa: E402


def _drift(**kw) -> dict:
    """drift.json no formato que o orquestrador grava (ingestion/drift.py, moenda/drift/v1)."""
    doc = {"apiVersion": "moenda/drift/v1", "contract": {"id": BASE["id"], "version": "1.0.0"},
           "dataset": "loja", "table": "cliente", "sourceTable": "public.cliente", "env": "prd",
           "detectedAt": "2026-11-30T12:00:00Z", "added": [], "removed": [], "typeChanged": [], "blocking": []}
    doc.update(kw)
    return doc


def test_drift_coluna_nova_vira_minor_com_descricao_para_revisar():
    texto, avisos = propor_do_drift(_texto(BASE), _drift(added=[{"name": "PHONE", "observedType": "varchar(20)"},
                                                                {"name": "score", "observedType": "decimal(5,2)"}]))
    proposta = yaml.safe_load(texto)
    novas = {p["name"]: p for p in _cols(proposta)}
    assert novas["phone"]["logicalType"] == "string" and novas["score"]["logicalType"] == "number"
    assert "Revise" in novas["phone"]["description"]
    assert proposta["version"] == "1.1.0" and avisos == []
    p = criar_plan(texto, _texto(BASE))
    assert p.exigida == "minor" and not p.bloqueado


def test_drift_removida_e_tipo_alterado_viram_major():
    texto, _ = propor_do_drift(_texto(BASE), _drift(
        removed=[{"name": "document", "expectedType": "VARCHAR(14)"}],
        typeChanged=[{"name": "id", "expectedType": "INTEGER", "observedType": "string"}]))
    proposta = yaml.safe_load(texto)
    nomes = [p["name"] for p in _cols(proposta)]
    assert "document" not in nomes
    id_col = _cols(proposta)[0]
    assert id_col["logicalType"] == "string" and "physicalType" not in id_col and "INTEGER" in id_col["description"]
    assert proposta["version"] == "2.0.0"
    assert criar_plan(texto, _texto(BASE)).exigida == "major"


def test_drift_usa_o_nome_na_origem():
    base = copy.deepcopy(BASE)
    _cols(base)[2]["physicalName"] = "NR_DOCUMENTO"
    texto, _ = propor_do_drift(_texto(base), _drift(removed=[{"name": "nr_documento", "expectedType": "VARCHAR"}]))
    assert "document" not in [p["name"] for p in _cols(yaml.safe_load(texto))]


def test_drift_avisos_e_erros():
    _, avisos = propor_do_drift(_texto(BASE), _drift(contract={"id": "outro", "version": "0.9.0"},
                                                      removed=[{"name": "nao_existe"}]))
    assert any("outro" in a for a in avisos) and any("0.9.0" in a for a in avisos)
    assert any("nao_existe" in a for a in avisos)
    with pytest.raises(ValueError, match="não tem a tabela"):
        propor_do_drift(_texto(BASE), _drift(table="pedido"))
    with pytest.raises(ValueError, match="sem colunas"):
        propor_do_drift(_texto(BASE), _drift(removed=[{"name": c["name"]} for c in _cols(BASE)]))
    with pytest.raises(ValueError, match="apiVersion"):
        ler_drift('{"apiVersion": "outra", "table": "cliente"}')


def test_cli_drift_grava_so_com_o(tmp_path):
    contrato = tmp_path / "cliente.odcs.yaml"
    contrato.write_text(_texto(BASE), encoding="utf-8")
    original = contrato.read_text(encoding="utf-8")
    drift = tmp_path / "cliente.drift.json"
    drift.write_text(json.dumps(_drift(added=[{"name": "phone", "observedType": "string"}])), encoding="utf-8")

    r = CliRunner().invoke(main, ["plan", str(contrato), "--drift", str(drift)])
    assert r.exit_code == 0, r.output
    assert "Nada foi gravado" in r.output and not list(tmp_path.glob("*proposta*"))

    saida = tmp_path / "cliente.proposta.odcs.yaml"
    r = CliRunner().invoke(main, ["plan", str(contrato), "--drift", str(drift), "-o", str(saida), "--json"])
    assert r.exit_code == 0, r.output
    doc = json.loads(r.output)[0]
    assert doc["exigida"] == "minor" and doc["proposta"] == str(saida)
    assert yaml.safe_load(saida.read_text(encoding="utf-8"))["version"] == "1.1.0"
    assert contrato.read_text(encoding="utf-8") == original  # o contrato nunca é alterado


@pytest.mark.parametrize("extra, mensagem", [
    (["-o", "{contrato}"], "próprio contrato"),
    (["--base", "{contrato}"], "não use --base"),
])
def test_cli_drift_recusa_combinacoes(tmp_path, extra, mensagem):
    contrato = tmp_path / "cliente.odcs.yaml"
    contrato.write_text(_texto(BASE), encoding="utf-8")
    drift = tmp_path / "d.json"
    drift.write_text(json.dumps(_drift()), encoding="utf-8")
    args = ["plan", str(contrato), "--drift", str(drift)] + [a.format(contrato=contrato) for a in extra]
    r = CliRunner().invoke(main, args)
    assert r.exit_code == 2 and mensagem in r.output


def test_cli_o_sem_drift_e_erro(tmp_path):
    contrato = tmp_path / "cliente.odcs.yaml"
    contrato.write_text(_texto(BASE), encoding="utf-8")
    r = CliRunner().invoke(main, ["plan", str(contrato), "-o", str(tmp_path / "x.yaml")])
    assert r.exit_code == 2 and "--drift" in r.output
