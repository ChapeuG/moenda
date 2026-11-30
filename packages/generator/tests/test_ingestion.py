"""Testes da tipagem oficial, do ingestion.yml (criptografia, origem, partição) e da transformação.

Executa:
    python -m pytest tests/test_ingestion.py -v
"""

from __future__ import annotations

import json

import pytest
import yaml

from moenda.agents.input_gen import input_gen_agent
from moenda.agents.naming import naming_agent
from moenda.agents.profiler import profiler_agent
from moenda.agents.transform_gen import transform_gen_agent
from moenda.parsers.ddl_parser import parse_ddl
from moenda.standards.tipagem import is_valid_spark_type, load_type_map

DDL_CLIENTE = """
CREATE TABLE public.cliente (
    id          uuid PRIMARY KEY,
    nu_cpf      INT NOT NULL,
    email       VARCHAR(255),
    ativo       bool,
    limite      numeric(12,2),
    nascimento  date,
    tags        text[],
    created_at  datetime NOT NULL,
    updated_at  timestamp NOT NULL
);
"""


def _state(ddl=DDL_CLIENTE, **extra):
    return {"ddl": ddl, "dataset": "vendas", "sample_path": "", "llm_model": "",
            "naming_dir": "", "dry_run": True, "transform_files": {}, **extra}


def _run(ddl=DDL_CLIENTE, **extra):
    state = _state(ddl, **extra)
    state.update(profiler_agent(state))
    state.update(naming_agent(state))
    return state


def _file(files: dict, suffix: str) -> str:
    return next(v for k, v in files.items() if k.endswith(suffix))


def _yml(state) -> dict:
    files = input_gen_agent(state)["input_files"]
    return yaml.safe_load(next(iter(files.values())))


# ── Tipagem ────────────────────────────────────────────────────────────

def test_official_type_table():
    types = {f["raw_field"]: f["data_type"] for f in parse_ddl(DDL_CLIENTE)["fields"]}
    assert types == {
        "id": "StringType",
        "nu_cpf": "IntegerType",
        "email": "StringType",
        "ativo": "BooleanType",
        "limite": "DecimalType(12,2)",
        "nascimento": "DateType",
        "tags": "ArrayType(StringType)",
        "created_at": "TimestampType",
        "updated_at": "TimestampType",
    }
    assert all(is_valid_spark_type(t) for t in types.values())


def test_tipagem_xlsx_with_official_headers_and_invalid_type(tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["Tipo Origem", "Tipo Final"])
    ws.append(["bigint", "LongType"])
    ws.append(["smallint", "ShortType"])
    ok = tmp_path / "ok.xlsx"
    wb.save(ok)
    assert load_type_map(ok) == {"bigint": "LongType", "smallint": "ShortType"}

    ws.append(["int", "IntegerTyp"])  # erro de digitação
    bad = tmp_path / "bad.xlsx"
    wb.save(bad)
    with pytest.raises(ValueError, match="IntegerTyp"):
        load_type_map(bad)


# ── Ingestão (ingestion.yml) ───────────────────────────────────────────

def test_ingestion_yml_from_ddl():
    files = input_gen_agent(_run())["input_files"]
    assert list(files) == ["ingestion-config/vendas/cliente.ingestion.yml"]
    cfg = yaml.safe_load(files["ingestion-config/vendas/cliente.ingestion.yml"])
    assert cfg["source"]["type"] == "postgres" and cfg["source"]["table"] == "public.cliente"
    assert cfg["load"] == {"mode": "incremental", "incrementalColumns": ["created_at", "updated_at"], "fetchSize": 150000,
                           "parallel": {"days": 1, "queries": 1, "column": "created_at"}}
    assert [c["name"] for c in cfg["columns"]][:3] == ["id", "nu_cpf", "email"]
    assert "encryption" not in cfg


def test_ingestion_encrypts_configured_columns():
    cfg = _yml(_run(encrypt_columns=["NU_CPF", "email"]))
    assert cfg["encryption"]["columns"] == ["nu_cpf", "email"]
    assert cfg["encryption"]["algorithm"] == "AES/ECB" and cfg["encryption"]["secretField"] == "AES_KEY"
    assert {c["name"] for c in cfg["columns"] if c.get("encrypt")} == {"nu_cpf", "email"}


def test_encrypted_column_is_string_in_transformation():
    state = _run(encrypt_columns=["nu_cpf"])
    model = _file(transform_gen_agent(state)["transform_files"], "tables/cliente/definition.py")
    line = next(line for line in model.splitlines() if 'ColumnSpec("nu_cpf"' in line)
    # Já chega criptografado (base64): StringType, sem conversão
    assert ", StringType(), " in line
    assert "encrypted=True" in line
    assert "cast=None" in line


def test_encrypt_unknown_column_fails():
    with pytest.raises(ValueError, match="nao_existe"):
        _run(encrypt_columns=["nao_existe"])


def test_encrypt_flag_persists_in_naming_file(tmp_path):
    _run(encrypt_columns=["nu_cpf"], naming_dir=str(tmp_path), dry_run=False)
    saved = json.loads((tmp_path / "cliente.json").read_text(encoding="utf-8"))
    assert {f["raw_field"]: f["encrypt"] for f in saved["fields"]}["nu_cpf"] is True

    # Próxima execução sem --encrypt: o arquivo revisado mantém a criptografia
    assert _yml(_run(naming_dir=str(tmp_path)))["encryption"]["columns"] == ["nu_cpf"]


def test_table_without_date_column_is_full_load():
    ddl = "CREATE TABLE public.meta_final (cd_fornecedor INTEGER NOT NULL, data DATE NOT NULL);"
    load = _yml(_run(ddl))["load"]
    assert load["mode"] == "full" and load["incrementalColumns"] == []


# ── Banco de origem ────────────────────────────────────────────────────

def test_oracle_source():
    ddl = "CREATE TABLE ERP.MOVIMENTO (CD_MOVIMENTO NUMBER(18,0), DT_REFERENCIA DATE, created_at TIMESTAMP);"
    state = _run(ddl, source_db="oracle", merge_keys=["CD_MOVIMENTO"])
    types = {f["raw_field"]: f["data_type"] for f in state["schema"]["fields"]}
    assert types == {"CD_MOVIMENTO": "DecimalType(18,0)", "DT_REFERENCIA": "TimestampType",
                     "created_at": "TimestampType"}
    assert _yml(state)["source"]["type"] == "oracle"

    # A ingestão grava as colunas em minúsculo; a transformação lê em minúsculo
    model_t = _file(transform_gen_agent(state)["transform_files"], "tables/movimento/definition.py")
    assert 'ColumnSpec("cd_movimento", ' in model_t


def test_unknown_source_fails():
    with pytest.raises(ValueError, match="db2"):
        _run(source_db="db2")


# ── Coluna de partição (--partition-col) ───────────────────────────────

DDL_ESTOQUE = """
CREATE TABLE ERP.TB_ESTOQUE_MOVIMENTO (
    CD_MOVIMENTO      NUMBER(18,0) NOT NULL,
    DT_REFERENCIA     DATE,
    DH_REGISTRO       TIMESTAMP NOT NULL,
    VL_MOVIMENTO      NUMBER(15,2)
);
"""


def test_partition_col_drives_ingestion_and_transformation():
    state = _run(DDL_ESTOQUE, dataset="estoque", source_db="oracle", partition_col="dh_registro",
                 merge_keys=["CD_MOVIMENTO"])
    assert state["schema"]["partition_column"] == "DH_REGISTRO"

    load = _yml(state)["load"]
    assert load["incrementalColumns"] == ["DH_REGISTRO"]  # só a coluna informada no filtro
    assert load["parallel"]["column"] == "DH_REGISTRO"

    transform = transform_gen_agent(state)["transform_files"]
    proc_t = _file(transform, "tables/tb_estoque_movimento/job.py")
    staging = next(f["staging_field"] for f in state["schema"]["fields"] if f["raw_field"] == "DH_REGISTRO")
    partition = f"dt_ref_{staging.split('_', 1)[1]}"
    assert f'.withColumn("{partition}", date_format(col("{staging}"), "yyyyMMdd"))' in proc_t


def test_partition_col_overrides_created_at():
    assert _yml(_run(partition_col="nascimento"))["load"]["incrementalColumns"] == ["nascimento"]


def test_partition_col_validation():
    with pytest.raises(ValueError, match="não existe"):
        _run(partition_col="DH_INEXISTENTE")
    with pytest.raises(ValueError, match="precisa ser data/timestamp"):
        _run(partition_col="email")


# ── Chave de merge (--merge-keys) ──────────────────────────────────────

DDL_META = """
CREATE TABLE public.meta_final (
    cd_fornecedor    INTEGER NOT NULL,
    nm_produto       VARCHAR(100) NOT NULL,
    data             DATE NOT NULL,
    predito_final    DOUBLE PRECISION
);
"""


def _merge_conditions(state) -> list[str]:
    import re
    model = _file(transform_gen_agent(state)["transform_files"], "tables/meta_final/definition.py")
    line = next(line for line in model.splitlines() if line.strip().startswith("keys = "))
    return re.findall(r'"([^"]+)"', line)


def test_merge_keys_override_heuristic():
    state = _run(DDL_META, merge_keys=["CD_FORNECEDOR", "nm_produto", "data"])
    assert state["schema"]["merge_keys"] == ["cd_fornecedor", "nm_produto", "data"]

    by_raw = {f["raw_field"]: f["staging_field"] for f in state["schema"]["fields"]}
    expected = [by_raw[k] for k in ("cd_fornecedor", "nm_produto", "data")]
    assert _merge_conditions(state) == expected


def test_merge_keys_without_option_uses_single_column_fallback(capsys):
    assert len(_merge_conditions(_run(DDL_META))) == 1
    assert "informe --merge-keys" in capsys.readouterr().out


def test_merge_keys_validation():
    with pytest.raises(ValueError, match="nao_existe"):
        _run(DDL_META, merge_keys=["cd_fornecedor", "nao_existe"])


def test_merge_keys_persist_in_naming_file(tmp_path):
    _run(DDL_META, merge_keys=["cd_fornecedor", "data"], naming_dir=str(tmp_path), dry_run=False)
    saved = json.loads((tmp_path / "meta_final.json").read_text(encoding="utf-8"))
    assert saved["merge_keys"] == ["cd_fornecedor", "data"]

    # Próxima execução sem --merge-keys: vale o arquivo
    assert len(_merge_conditions(_run(DDL_META, naming_dir=str(tmp_path)))) == 2


# ── Arquivos de repositório e gravação ─────────────────────────────────

def test_repo_files_of_transformation():
    """O projeto sai só com o .gitignore da linguagem: nada de pipeline de CI nem de catálogo de serviços."""
    transform = transform_gen_agent(_run(github_org="acme"))["transform_files"]
    assert "__pycache__/" in _file(transform, ".gitignore")
    assert not any(p.endswith((".yml", ".yaml")) for p in transform)


def test_validator_writes_yml_and_project_with_git(tmp_path):
    import subprocess
    from moenda.agents import validator

    state = _run()
    state.update(input_gen_agent(state))
    state.update(transform_gen_agent(state))
    state.update({"output_dir": str(tmp_path), "dry_run": False})
    result = validator.validator_agent(state)

    assert result["validation_skipped"] == ""
    assert result["transform_compiled"] and result["compile_errors"] == []
    assert (tmp_path / "ingestion-config" / "vendas" / "cliente.ingestion.yml").exists()
    assert not (tmp_path / "ingestion-config" / ".git").exists()  # o yml não vira repositório
    project = tmp_path / "vendas-transformation"
    assert (project / "pyproject.toml").exists() and (project / "main.py").exists()
    remote = subprocess.run(["git", "remote"], cwd=project, capture_output=True, text=True)
    assert remote.stdout.strip() == ""  # sem --github-org, sem origin
    branch = subprocess.run(["git", "symbolic-ref", "--short", "HEAD"], cwd=project, capture_output=True, text=True)
    assert branch.stdout.strip() == "main"


def test_dry_run_writes_nothing(tmp_path):
    from moenda.agents import validator

    state = _run()
    state.update(input_gen_agent(state))
    state.update({"output_dir": str(tmp_path), "dry_run": True})
    assert validator.validator_agent(state)["validation_skipped"] == "dry-run"
    assert list(tmp_path.iterdir()) == []


# ── Projeto de transformação ────────────────────────

def test_transformation_follows_skills_structure():
    state = _run(merge_keys=["id"])
    files = transform_gen_agent(state)["transform_files"]
    base = "vendas-transformation/pipeline/"
    for rel in ("__init__.py", "core/__init__.py", "core/spec.py", "core/args.py", "core/cloud.py",
                "core/casting.py", "core/frames.py", "core/delta.py", "core/catalog.py", "core/failures.py",
                "tables/__init__.py", "tables/cliente/__init__.py", "tables/cliente/definition.py",
                "tables/cliente/job.py"):
        assert base + rel in files, rel
    assert "vendas-transformation/docs_sdd/cliente_sdd_doc.md" in files
    assert "vendas-transformation/pyproject.toml" in files
    assert not any(k.endswith((".scala", ".sbt")) for k in files)

    # Todo .py gerado é Python válido
    for path, content in files.items():
        if path.endswith(".py"):
            compile(content, path, "exec")

    main = files["vendas-transformation/main.py"]
    assert "from pipeline.tables.cliente import job as cliente_job" in main
    assert "cliente_job.TABLE.name: cliente_job.run," in main

    job = files[base + "tables/cliente/job.py"]
    order = ["frames.conform", "lit(run_day)", "frames.add_lookups", "frames.latest_per_key", "frames.stamp",
             "persist(StorageLevel.MEMORY_AND_DISK)", "delta.upsert", "catalog.ensure_table", "catalog.add_partitions",
             "unpersist()"]
    positions = [job.index(step) for step in order]
    assert positions == sorted(positions)
    assert '.withColumn("dt_processamento", lit(run_day))' in job

    model = files[base + "tables/cliente/definition.py"]
    by_raw = {f["raw_field"]: f for f in state["schema"]["fields"]}
    created = by_raw["created_at"]["staging_field"]
    assert "class ClienteTable(TableSpec):" in model
    assert f'ColumnSpec("created_at", "{created}", TimestampType()' in model
    assert 'DecimalType(12, 2)' in model
    assert 'ColumnSpec("@timestamp", "dh_ingestao", TimestampType()' in model

    sdd = files["vendas-transformation/docs_sdd/cliente_sdd_doc.md"]
    for section in ("## Resumo", "## Colunas", "## Regras", "## Relações", "## Gravação"):
        assert section in sdd


def test_transformation_requires_merge_key():
    ddl = "CREATE TABLE public.log (mensagem VARCHAR(100), dh_evento TIMESTAMP);"
    with pytest.raises(ValueError, match="--merge-keys"):
        transform_gen_agent(_run(ddl))


def test_naming_file_overrides_transformation(tmp_path):
    _run(DDL_META, merge_keys=["cd_fornecedor"], naming_dir=str(tmp_path), dry_run=False)
    path = tmp_path / "meta_final.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    by_raw = {f["raw_field"]: f for f in data["fields"]}
    assert by_raw["nm_produto"]["transformation"] == "default"

    by_raw["nm_produto"]["transformation"] = None
    by_raw["data"]["transformation"] = "format"
    by_raw["data"]["source_format"] = "yyyyMMdd"
    path.write_text(json.dumps(data), encoding="utf-8")

    model = _file(transform_gen_agent(_run(DDL_META, naming_dir=str(tmp_path)))["transform_files"],
                  "tables/meta_final/definition.py")
    produto = next(line for line in model.splitlines() if 'ColumnSpec("nm_produto"' in line)
    data_line = next(line for line in model.splitlines() if 'ColumnSpec("data"' in line)
    assert "cast=None" in produto
    assert 'source_format="yyyyMMdd", cast="format"' in data_line


def test_spark_types_become_pyspark_constructors():
    from moenda.agents.transform_gen import _package, _py_type
    assert _py_type("StringType") == "StringType()"
    assert _py_type("DecimalType(18,0)") == "DecimalType(18, 0)"
    assert _py_type("MapType(StringType,ArrayType(IntegerType))") == "MapType(StringType(), ArrayType(IntegerType()))"
    assert _package("class") == "class_" and _package("2024_vendas") == "t_2024_vendas"


def test_append_registers_every_table_in_main():
    first = transform_gen_agent(_run(merge_keys=["id"]))["transform_files"]
    state = _run(DDL_META, merge_keys=["cd_fornecedor"])
    state["transform_files"] = first
    files = transform_gen_agent(state)["transform_files"]
    main = files["vendas-transformation/main.py"]
    assert "cliente_job.TABLE.name: cliente_job.run," in main
    assert "meta_final_job.TABLE.name: meta_final_job.run," in main
    compile(main, "main.py", "exec")


def test_validator_reports_python_syntax_errors(tmp_path):
    from moenda.agents import validator

    state = _run(merge_keys=["id"])
    files = transform_gen_agent(state)["transform_files"]
    files["vendas-transformation/main.py"] += "\ndef quebrado(:\n"
    state.update({"transform_files": files, "output_dir": str(tmp_path), "dry_run": False})
    result = validator.validator_agent(state)
    assert not result["transform_compiled"]
    assert result["compile_errors"][0]["file"] == "vendas-transformation/main.py"
    assert result["compile_errors"][0]["agent_origin"] == "transform_gen"


# ── Linguagem da transformação (pyspark | scala) ───────────────────────

def test_scala_transformation_follows_skills_structure():
    state = _run(merge_keys=["id"], language="scala")
    files = transform_gen_agent(state)["transform_files"]
    base = "vendas-transformation/src/main/scala/pipeline/"
    for rel in ("Main.scala", "core/Spec.scala", "core/Args.scala", "core/Cloud.scala", "core/Casting.scala",
                "core/Frames.scala", "core/Delta.scala", "core/Catalog.scala", "core/Failures.scala",
                "tables/cliente/ClienteTable.scala", "tables/cliente/ClienteJob.scala"):
        assert base + rel in files, rel
    assert "vendas-transformation/build.sbt" in files and "vendas-transformation/project/plugins.sbt" in files
    assert not any(k.endswith(".py") for k in files)
    assert "target/" in files["vendas-transformation/.gitignore"]

    assert "ClienteJob.Table.name -> (p => s => ClienteJob.run(p)(s))" in files[base + "Main.scala"]
    job = files[base + "tables/cliente/ClienteJob.scala"]
    assert '.withColumn("dt_processamento", lit(runDay))' in job
    model = files[base + "tables/cliente/ClienteTable.scala"]
    assert 'override val keys: Seq[String] = Seq("id_cliente")' in model
    assert 'ColumnSpec("@timestamp", "dh_ingestao", TimestampType, ' in model
    assert "DecimalType(12,2)" in model


def test_scala_encrypted_field_and_field_block():
    from moenda.agents.transform_gen import render_field_block
    state = _run(encrypt_columns=["nu_cpf"], language="scala")
    model = _file(transform_gen_agent(state)["transform_files"], "ClienteTable.scala")
    line = next(line for line in model.splitlines() if 'ColumnSpec("nu_cpf"' in line)
    assert ", StringType, " in line and "encrypted = true" in line and "cast = None" in line

    block = render_field_block(state["schema"], language="scala")
    assert block.startswith("override val columns: Seq[ColumnSpec] = Seq(") and 'ColumnSpec("nu_cpf"' in block
    assert render_field_block(state["schema"]).startswith("columns = [")  # padrão: pyspark


def test_default_language_is_pyspark_and_invalid_fails():
    files = transform_gen_agent(_run(merge_keys=["id"]))["transform_files"]
    assert "vendas-transformation/main.py" in files
    with pytest.raises(ValueError, match="java"):
        transform_gen_agent(_run(merge_keys=["id"], language="java"))


def test_validator_scala_without_sbt_writes_without_compiling(tmp_path, monkeypatch):
    from moenda.agents import validator

    monkeypatch.setattr(validator.shutil, "which", lambda name: None)
    state = _run(merge_keys=["id"], language="scala")
    state.update(transform_gen_agent(state))
    state.update({"output_dir": str(tmp_path), "dry_run": False})
    result = validator.validator_agent(state)
    assert result["validation_skipped"] == "sbt não encontrado no PATH"
    assert (tmp_path / "vendas-transformation" / "build.sbt").exists()
