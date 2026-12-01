"""CLI — interface de linha de comando do framework.

Uso:
    moenda generate --contract actor.odcs.yaml                      # ingestion.yml + transformação
    moenda generate --ddl schema.sql --sample data.csv --dataset vendas
    moenda plan contracts/vendas/cliente.odcs.yaml                  # o que a mudança faria (vs. git HEAD)
"""

from __future__ import annotations

import sys
from pathlib import Path

import click
from rich.console import Console
from rich.panel import Panel

from moenda.agents.transform_gen import resolve_language
from moenda.graph import run_pipeline
from moenda.llm import DEFAULT_MODEL_ENV, resolve_model_name
from moenda.parsers.schema_reader import read_schema
from moenda.parsers.contract_parser import check_relationships, custom_props, load_contract, resolve_table
from moenda.standards.sources import SOURCES
from moenda.state import FrameworkState


def _utf8_when_redirected() -> None:
    """Saída em UTF-8 quando vai para pipe ou arquivo.

    No Windows, a saída redirecionada usa a página de código do sistema (cp1252), que não tem os emojis e as setas
    do relatório, e o `rich` falha com UnicodeEncodeError. No terminal o Python já escreve em Unicode.
    """
    for stream in (sys.stdout, sys.stderr):
        encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "")
        if encoding != "utf8" and not stream.isatty() and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


_utf8_when_redirected()
console = Console()


@click.group()
def main():
    """moenda — gera o ingestion.yml e o projeto de transformação (PySpark ou Scala) a partir do data contract."""
    pass


def naming_options(f):
    """Opções compartilhadas de nomenclatura e tipagem."""
    f = click.option("--naming-dir", default="naming", show_default=True,
                     help="Pasta dos arquivos <tabela>.json de nomenclatura revisável")(f)
    f = click.option("--llm-model", default=None,
                     help=f"Modelo LangChain 'provedor:modelo' (ex: litellm:claude-sonnet-5-5, openai:gpt-4o-mini). "
                          f"Default: ${DEFAULT_MODEL_ENV} ou o LiteLLM do ~/.claude/settings.json (ANTHROPIC_MODEL). "
                          f"Vazio = heurística")(f)
    f = click.option("--source-db", envvar="DL_SOURCE_DB", default=None,
                     type=click.Choice(sorted(SOURCES), case_sensitive=False),
                     help="Banco de origem: define a tipagem e o conector do orquestrador. "
                          "Default: servers[].type do contrato, $DL_SOURCE_DB ou postgres")(f)
    f = click.option("--language", envvar="DL_LANGUAGE", default=None,
                     type=click.Choice(["pyspark", "scala"], case_sensitive=False),
                     help="Linguagem do projeto de transformação. "
                          "Default: transformationLanguage do contrato, $DL_LANGUAGE ou pyspark")(f)
    f = click.option("--github-org", envvar="DL_GITHUB_ORG", default="",
                     help="Organização GitHub do remote origin do projeto gerado. "
                          "Default: githubOrg do contrato ou $DL_GITHUB_ORG; vazio = projeto sem remote")(f)
    f = click.option("--merge-keys", default="",
                     help="Colunas da chave de merge do Delta na transformação, separadas por vírgula. "
                          "Ex: actor_id ou cd_fornecedor,nm_produto,data. Vazio = PK do DDL")(f)
    f = click.option("--partition-col", default="",
                     help="Coluna de data/timestamp da origem usada no filtro incremental, na leitura JDBC paralela "
                          "e na partição da transformação. Ex: DH_INCL_RGST. Vazio = inferida (created_at/updated_at)")(f)
    f = click.option("--encrypt", "encrypt", default="",
                     help="Colunas (nome do DDL) criptografadas na ingestão, separadas por vírgula. Ex: nu_cpf,nu_cnpj")(f)
    f = click.option("--table", "contract_table", default="",
                     help="Tabela do data contract (schema[].name). Obrigatória se o contrato tiver mais de uma")(f)
    f = click.option("--contract", "contract_path", required=False, type=click.Path(exists=True),
                     help="Data contract ODCS (.odcs.yaml). Substitui o --ddl e preenche dataset, banco, partição, "
                          "merge e criptografia (flags informadas prevalecem)")(f)
    f = click.option("--ddl", "--schema", "ddl", required=False, type=click.Path(exists=True, dir_okay=False),
                     help="DDL (.sql) ou qualquer arquivo com nome e tipo dos campos: query SELECT, Avro/JSON Schema/StructType (.json), lista de campos (.csv, .xlsx, .md) ou dados (.parquet, .csv)")(f)
    f = click.option("--tipagem", "tipagem_path", envvar="DL_TIPAGEM", required=False, type=click.Path(exists=True),
                     help="Planilha de tipos .xlsx (Tipo Origem → Tipo Final). Default: $DL_TIPAGEM; sem ela vale a tabela oficial embutida")(f)
    return f


def _read_fields(path: str) -> str:
    """Arquivo de entrada (DDL, query, JSON, planilha, parquet...) → DDL."""
    try:
        return read_schema(Path(path))
    except (ValueError, UnicodeDecodeError) as e:  # inclui MissingExtra (falta um extra do pip)
        raise click.UsageError(f"{path}: {e}") from None


def _initial_state(ddl: str | None, sample_path: str | None, dataset: str | None, tipagem_path: str | None,
                   llm_model: str | None, naming_dir: str, dry_run: bool, encrypt: str = "",
                   source_db: str | None = None, partition_col: str = "", merge_keys: str = "",
                   github_org: str = "",
                   contract_path: str | None = None, contract_table: str = "",
                   contract_text: str = "", language: str | None = None) -> FrameworkState:
    if contract_path:
        contract_text = Path(contract_path).read_text(encoding="utf-8")
    if bool(ddl) == bool(contract_text):
        raise click.UsageError("Informe --ddl ou --contract (um dos dois)")

    encrypt_columns = [c.strip() for c in encrypt.split(",") if c.strip()]
    merge_key_list = [c.strip() for c in merge_keys.split(",") if c.strip()]

    # Data contract: preenche o que não veio por flag
    if contract_text:
        ct = resolve_table(load_contract(contract_text), contract_table)
        extra = custom_props(ct.contract)
        dataset = dataset or ct.dataset
        source_db = source_db or ct.source_db
        partition_col = partition_col or ct.partition_col
        merge_key_list = merge_key_list or ct.merge_keys
        encrypt_columns = list(dict.fromkeys(encrypt_columns + ct.encrypt_columns))
        if not github_org and extra.get("githubOrg"):
            github_org = extra["githubOrg"]
        language = language or extra.get("transformationLanguage")
        contract_table = ct.table["name"]

    if not dataset:
        raise click.UsageError("Informe --dataset (com --ddl ele é obrigatório; no contrato vem de dataProduct)")
    source_db = (source_db or "postgres").lower()
    try:
        language = resolve_language(language)
    except ValueError as e:
        raise click.UsageError(str(e)) from None

    return {
        "ddl": _read_fields(ddl) if ddl else "",
        "contract": contract_text,
        "contract_table": contract_table,
        "sample_path": sample_path or "",
        "dataset": dataset,
        "project_name": dataset,
        "tipagem_path": tipagem_path or "",
        "llm_model": resolve_model_name(llm_model),
        "naming_dir": naming_dir,
        "dry_run": dry_run,
        "output_dir": ".",
        "encrypt_columns": encrypt_columns,
        "source_db": source_db,
        "partition_col": partition_col,
        "merge_keys": merge_key_list,
        "github_org": github_org,
        "language": language,
        "schema": None,
        "profile": None,
        "naming_source": "",
        "naming_warnings": [],
        "input_files": {},
        "transform_files": {},
        "input_project_dir": "",
        "transform_project_dir": "",
        "compile_errors": [],
        "input_compiled": False,
        "transform_compiled": False,
        "skip_input": False,
        "status": "profiling",
        "error_message": "",
    }


@main.command()
@click.option("--sample", "sample_path", required=False, type=click.Path(exists=True), help="Amostra (.csv, .json, .parquet) — ajuda o LLM com exemplos de valores")
@click.option("--dataset", default=None, help="Nome do dataset (ex: vendas). Default: dataProduct do contrato (obrigatório com --ddl)")
@click.option("--output", "-o", required=False, type=click.Path(), help="Grava o bloco de campos neste arquivo")
@click.option("--dry-run", is_flag=True, help="Não grava o arquivo de nomenclatura")
@naming_options
def campos(sample_path: str | None, dataset: str | None, output: str | None, dry_run: bool,
           ddl: str | None, contract_path: str | None, contract_table: str,
           tipagem_path: str | None, llm_model: str | None, naming_dir: str, encrypt: str,
           source_db: str | None, partition_col: str,
           merge_keys: str, github_org: str, language: str | None):
    """Gera só o bloco de colunas (ColumnSpec, em PySpark ou Scala) a partir do DDL."""
    from moenda.agents.naming import naming_agent
    from moenda.agents.profiler import profiler_agent
    from moenda.agents.transform_gen import render_field_block

    state = _initial_state(ddl, sample_path, dataset, tipagem_path, llm_model, naming_dir, dry_run, encrypt,
                           source_db, partition_col, merge_keys,
                           github_org,
                           contract_path, contract_table, language=language)
    state = {**state, **profiler_agent(state)}
    state = {**state, **naming_agent(state)}

    block = render_field_block(state["schema"], state.get("profile"), state["language"])
    if output:
        Path(output).write_text(block + "\n", encoding="utf-8")
        console.print(f"[green]Bloco gravado em {output}[/green]")
    click.echo()
    click.echo(block)


def _contract_targets(contract_path: str) -> list[tuple[str, str]]:
    """Contrato (todas as tabelas) ou pasta de contratos (*.odcs.yaml) → [(arquivo, tabela)], com as FKs cruzadas."""
    p = Path(contract_path)
    files = sorted(p.rglob("*.odcs.yaml")) if p.is_dir() else [p]
    if not files:
        raise click.UsageError(f"Nenhum *.odcs.yaml em {contract_path}")
    try:
        contracts = [(f, load_contract(f.read_text(encoding="utf-8"))) for f in files]
        check_relationships([c for _, c in contracts])
    except ValueError as e:
        raise click.UsageError(str(e)) from None
    return [(str(f), t["name"]) for f, c in contracts for t in c["schema"]]


@main.command()
@click.option("--ddl", "--schema", "ddl", required=True, type=click.Path(exists=True, dir_okay=False),
              help="DDL com um ou vários CREATE TABLE, ou outro arquivo com nome e tipo dos campos (veja generate --help)")
@click.option("--dataset", required=True, help="Nome do dataset (dataProduct do contrato)")
@click.option("--source-db", default="postgres", show_default=True,
              type=click.Choice(sorted(SOURCES), case_sensitive=False), help="Banco de origem")
@click.option("--raw-partition-column", default="", help="Coluna de partição da raw (ex: dt_ingestao)")
@click.option("--env", "environment", default="prd", show_default=True, help="Ambiente do servidor de origem")
@click.option("--host", default="", help="Host do banco de origem")
@click.option("--port", default=None, type=int, help="Porta do banco de origem")
@click.option("--database", default="", help="Database (ou serviceName no Oracle)")
@click.option("--secret-id", default="", help="ARN da secret com usuário/senha")
@click.option("--language", default="pyspark", show_default=True,
              type=click.Choice(["pyspark", "scala"], case_sensitive=False), help="Linguagem da transformação")
@click.option("--output-dir", "-o", default="contracts", show_default=True, type=click.Path(file_okay=False),
              help="Pasta dos contratos: grava <pasta>/<dataset>/<tabela>.odcs.yaml")
def contrato(ddl: str, dataset: str, source_db: str, raw_partition_column: str, environment: str, host: str,
             port: int | None, database: str, secret_id: str, language: str, output_dir: str):
    """Cria um data contract (ODCS) por tabela da DDL, com as chaves estrangeiras em relationships."""
    from moenda.ui import service

    form = {"dataset": dataset, "sourceType": source_db.lower(), "rawPartitionColumn": raw_partition_column,
            "transformationLanguage": language.lower()}
    servers = [{"environment": environment, "host": host, "port": port, "database": database, "secretId": secret_id}]
    try:
        contracts = service.contracts_from_ddl(_read_fields(ddl), form, servers)
    except ValueError as e:
        raise click.ClickException(str(e)) from None

    folder = Path(output_dir) / dataset.lower()
    folder.mkdir(parents=True, exist_ok=True)
    console.print(f"[green]{len(contracts)} contrato(s) em {folder.resolve()}[/green]")
    for contract in contracts:
        table = contract["schema"][0]
        path = folder / f"{table['name']}.odcs.yaml"
        path.write_text(service.dump_contract(contract), encoding="utf-8")
        refs = [f"{p['name']} → {r['to']}" for p in table["properties"] for r in p.get("relationships") or []]
        console.print(f"  {path.name}: {len(table['properties'])} colunas"
                      + (f"; relações: {', '.join(refs)}" if refs else ""))
    console.print(f"\nGere tudo com: moenda generate --contract {folder}")


@main.command()
@click.option("--sample", "sample_path", required=False, type=click.Path(exists=True), help="Caminho da amostra (.csv, .json, .parquet)")
@click.option("--dataset", default=None, help="Nome do dataset (ex: vendas). Default: dataProduct do contrato (obrigatório com --ddl)")
@click.option("--publish-s3", default="", help="Envia o ingestion.yml para este prefixo S3 (ex: s3://bucket/ingestion-config/). Exige boto3")
@click.option("--skip-input", is_flag=True, help="Pula a geração do ingestion.yml (só Transformation)")
@click.option("--append", is_flag=True, help="Acumula no projeto de transformação já existente em --output-dir")
@click.option("--all-tables", is_flag=True,
              help="Gera todas as tabelas do contrato (um ingestion.yml por tabela, um projeto de transformação). "
                   "Com --contract <pasta> é automático")
@click.option("--dry-run", is_flag=True, help="Não escreve arquivos no disco, só mostra")
@click.option("--output-dir", default=".", show_default=True, type=click.Path(file_okay=False),
              help="Pasta onde os projetos são criados (default: pasta atual)")
@naming_options
@click.pass_context
def generate(ctx: click.Context, sample_path: str | None, dataset: str | None, publish_s3: str,
             skip_input: bool, append: bool, all_tables: bool, dry_run: bool, output_dir: str,
             ddl: str | None, contract_path: str | None, contract_table: str,
             tipagem_path: str | None, llm_model: str | None, naming_dir: str, encrypt: str,
             source_db: str | None, partition_col: str,
             merge_keys: str, github_org: str, language: str | None):
    """Gera o ingestion.yml e o projeto de transformação a partir do data contract ou do DDL."""
    if all_tables or (contract_path and Path(contract_path).is_dir()):
        if not contract_path:
            raise click.UsageError("--all-tables exige --contract")
        targets = _contract_targets(contract_path)
        for i, (path, table) in enumerate(targets):
            console.print(f"\n[bold cyan]── Tabela {i + 1}/{len(targets)}: {table} ({Path(path).name})[/bold cyan]")
            # A partir da segunda, acumula no mesmo projeto de transformação
            ctx.invoke(generate, **{**ctx.params, "all_tables": False, "contract_path": path,
                                    "contract_table": table, "append": append or i > 0})
        return

    # Estado inicial
    initial_state = _initial_state(ddl, sample_path, dataset, tipagem_path, llm_model, naming_dir, dry_run, encrypt,
                                   source_db, partition_col, merge_keys,
                                   github_org,
                                   contract_path, contract_table, language=language)
    dataset = initial_state["dataset"]
    initial_state["skip_input"] = skip_input
    output_path = Path(output_dir).resolve()
    initial_state["output_dir"] = str(output_path)

    # --append: carrega arquivos já existentes do projeto de transformação
    if append:
        base_dir = output_path
        transform_dir = base_dir / f"{dataset}-transformation"
        if transform_dir.exists():
            existing_files = {}
            pattern = "*.scala" if initial_state["language"] == "scala" else "*.py"
            for f in transform_dir.rglob(pattern):
                rel = f.relative_to(base_dir).as_posix()
                existing_files[rel] = f.read_text(encoding="utf-8")
            initial_state["transform_files"] = existing_files
            initial_state["transform_project_dir"] = f"{dataset}-transformation"
            console.print(f"[yellow]--append: {len(existing_files)} arquivos carregados de {transform_dir}[/yellow]")
        else:
            console.print(f"[yellow]--append: projeto {transform_dir} não encontrado, começando do zero[/yellow]")

    # Banner
    console.print(Panel.fit(
        f"[bold]moenda[/bold]\n"
        f"{'Data contract: ' + contract_path if contract_path else 'DDL: ' + str(ddl)}\n"
        f"Amostra: {sample_path or '(nenhuma)'}\n"
        f"Dataset: {dataset}\n"
        f"Transformação: {initial_state['language']}\n"
        f"Destino: {output_path}\n"
        f"Skip Input: {skip_input}\n"
        f"Tipagem: {tipagem_path or '(padrão)'}\n"
        f"LLM nomenclatura: {initial_state['llm_model'] or '(heurística)'}\n"
        f"Criptografia: {', '.join(initial_state['encrypt_columns']) or '(nenhuma)'}\n"
        f"Banco de origem: {initial_state['source_db']}\n"
        f"Coluna de partição: {initial_state['partition_col'] or '(inferida)'}\n"
        f"Chave de merge: {', '.join(initial_state['merge_keys']) or '(PK do DDL)'}",
        title="🚀 Iniciando",
        border_style="cyan",
    ))

    failed = False
    try:
        final_state = run_pipeline(initial_state)

        # Resultado
        console.print()
        skipped = final_state.get("validation_skipped", "")
        if skipped:
            console.print(Panel.fit(
                f"[bold green]✅ Projetos gerados[/bold green] [yellow](não compilados: {skipped})[/yellow]\n\n"
                f"Ingestão: {output_path / final_state.get('input_project_dir', '')}"
                " (ingestion.yml)\n"
                f"Transformação: {output_path / final_state.get('transform_project_dir', '')}",
                title="Gerado",
                border_style="green",
            ))
        elif final_state.get("input_compiled") and final_state.get("transform_compiled"):
            console.print(Panel.fit(
                f"[bold green]✅ Projetos gerados e compilados com sucesso![/bold green]\n\n"
                f"Ingestão: {final_state.get('input_project_dir', '')}\n"
                f"Transformação: {final_state.get('transform_project_dir', '')}",
                title="Sucesso",
                border_style="green",
            ))
        else:
            failed = True
            errors = "\n".join(f"  {e['file']}: {e['error'][:200]}" for e in final_state.get("compile_errors", []))
            console.print(Panel.fit(
                f"[bold red]❌ {final_state.get('error_message', 'Erro desconhecido')}[/bold red]\n\n{errors}",
                title="Erro",
                border_style="red",
            ))

        # Modo contrato: publica o ingestion.yml no S3 lido pelo orquestrador
        if publish_s3 and not dry_run:
            from moenda.publish import publish_to_s3
            for rel_path, content in final_state.get("input_files", {}).items():
                console.print(f"[green]☁️  {publish_to_s3(publish_s3, rel_path, content)}[/green]")

        # Lista arquivos gerados
        if final_state.get("naming_warnings"):
            console.print(f"\n[yellow]Revise a nomenclatura em {Path(naming_dir).resolve()}[/yellow]")
        console.print("\n[bold]Arquivos (não gravados — dry-run):[/bold]" if dry_run else "\n[bold]Arquivos gerados:[/bold]")
        all_files = {**final_state.get("input_files", {}), **final_state.get("transform_files", {})}
        for path in sorted(all_files):
            console.print(f"  📄 {path}")

    except Exception as e:
        console.print(f"\n[bold red]Erro:[/bold red] {e}")
        sys.exit(1)
    if failed:
        sys.exit(1)


def _anterior_do_git(arquivo: Path, ref: str, explicito: bool) -> tuple[str | None, str]:
    """Texto do contrato na revisão `ref` do Git → (texto ou None se não existia, origem)."""
    import subprocess

    pasta = arquivo.resolve().parent

    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(pasta), *args], capture_output=True, text=True, encoding="utf-8")

    try:
        dentro = git("rev-parse", "--is-inside-work-tree").returncode == 0
    except FileNotFoundError:
        dentro = False
    if not dentro:
        if explicito:
            raise click.UsageError(f"{arquivo} não está num repositório Git; use --base")
        return None, "sem Git: tratado como contrato novo (use --base para comparar com um arquivo)"
    if git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode != 0:
        raise click.UsageError(f"Revisão Git inexistente: {ref}")
    r = git("show", f"{ref}:./{arquivo.name}")
    if r.returncode != 0:
        return None, f"não existe em {ref}: contrato novo"
    return r.stdout, f"git {ref}"


def _pares_do_plan(contrato: Path, base: str | None, git_ref: str | None,
                   registro: str | None = None) -> list[tuple[Path, str | None, str]]:
    """[(arquivo novo, texto anterior ou None, de onde veio o anterior)] para um arquivo ou uma pasta."""
    if contrato.is_dir():
        arquivos = sorted(contrato.rglob("*.odcs.yaml"))
        if not arquivos:
            raise click.UsageError(f"Nenhum *.odcs.yaml em {contrato}")
    else:
        arquivos = [contrato]

    pares = []
    for arquivo in arquivos:
        if registro:
            from moenda.parsers.contract_parser import load_contract
            from moenda.registry import RegistryError, Storage, active_contract

            try:
                texto, index = active_contract(Storage(registro), load_contract(arquivo.read_text(encoding="utf-8")))
            except (ValueError, RegistryError) as e:
                raise click.ClickException(f"{arquivo}: {e}") from None
            origem = f"registro, versão ativa {index.active}" if texto else "não está no registro: contrato novo"
            pares.append((arquivo, texto, origem))
        elif base:
            b = Path(base)
            if contrato.is_dir():
                if not b.is_dir():
                    raise click.UsageError("Com uma pasta de contratos, --base também precisa ser uma pasta")
                b = b / arquivo.relative_to(contrato)
            elif b.is_dir():
                b = b / arquivo.name
            if b.is_file():
                pares.append((arquivo, b.read_text(encoding="utf-8"), str(b)))
            else:
                pares.append((arquivo, None, f"{b} não existe: contrato novo"))
        else:
            texto, origem = _anterior_do_git(arquivo, git_ref or "HEAD", explicito=git_ref is not None)
            pares.append((arquivo, texto, origem))
    return pares


_SIMBOLO = {"+": "[green]+[/green]", "-": "[red]-[/red]", "~": "[yellow]~[/yellow]"}
_AREAS = ("schema", "qualidade", "segurança", "carga", "origem", "metadados")


def _mostrar_plan(arquivo: Path, p, origem: str) -> None:
    from rich.markup import escape

    anterior = p.versao_anterior or "—"
    console.print(f"\n[bold]{escape(str(arquivo))}[/bold]  [dim]plan {p.id} · anterior: {escape(origem)}[/dim]")
    console.print(f"  Contrato   {escape(p.contrato)}   {escape(anterior)} → {escape(p.versao_nova)}")
    if not p.mudancas:
        console.print("  [green]Nenhuma mudança.[/green]")
    for area in _AREAS:
        linhas = [m for m in p.mudancas if m.area == area]
        for i, m in enumerate(linhas):
            rotulo = area.capitalize() if i == 0 else ""
            onde = ".".join(x for x in (m.tabela, m.alvo) if x and x != "tabela") or m.tabela or m.alvo
            nivel = "  [red]quebra compatibilidade[/red]" if m.nivel == "major" else ""
            console.print(f"  {rotulo:<10} {_SIMBOLO[m.tipo]} {escape(onde)}: {escape(m.detalhe)}{nivel}")
    if p.artefatos:
        console.print(f"  Artefatos  {', '.join(p.artefatos)}")
    if p.mudancas:
        console.print(f"  Versão     a mudança exige {p.exigida.upper()}; a versão subiu: {p.salto}")
    for aviso in p.avisos:
        console.print(f"  [yellow]Aviso:[/yellow] {escape(aviso)}")
    for bloqueio in p.bloqueios:
        console.print(f"  [bold red]Bloqueado:[/bold red] {escape(bloqueio)}")


def _ler_uri(uri: str) -> str:
    if uri.startswith("s3://"):
        try:
            import boto3
        except ImportError:
            raise click.ClickException("Ler do S3 exige o boto3: pip install boto3") from None
        bucket, _, key = uri[len("s3://"):].partition("/")
        return boto3.client("s3").get_object(Bucket=bucket, Key=key)["Body"].read().decode("utf-8")
    caminho = Path(uri)
    if not caminho.is_file():
        raise click.UsageError(f"drift.json não encontrado: {uri}")
    return caminho.read_text(encoding="utf-8")


def _plan_do_drift(contrato: Path, drift_uri: str, saida: Path | None, como_json: bool) -> None:
    """Proposta de contrato a partir do drift.json → plan contra o contrato atual; grava só com -o."""
    import json

    from moenda.plan import criar_plan, ler_drift, propor_do_drift

    if contrato.is_dir():
        raise click.UsageError("Com --drift, CONTRATO precisa ser o arquivo do contrato da tabela")
    texto = contrato.read_text(encoding="utf-8")
    try:
        proposta, avisos = propor_do_drift(texto, ler_drift(_ler_uri(drift_uri)))
        p = criar_plan(proposta, texto)
    except ValueError as e:
        raise click.ClickException(f"{contrato}: {e}") from None
    p.avisos[:0] = avisos

    if saida:
        if saida.resolve() == contrato.resolve():
            raise click.UsageError("-o não pode ser o próprio contrato: grave a proposta à parte e revise")
        saida.parent.mkdir(parents=True, exist_ok=True)
        saida.write_text(proposta, encoding="utf-8")

    if como_json:
        click.echo(json.dumps([{"arquivo": str(contrato), "anterior": "contrato atual", "drift": drift_uri,
                                "proposta": str(saida) if saida else None, **p.to_dict()}],
                              ensure_ascii=False, indent=2))
        return
    _mostrar_plan(contrato, p, f"este contrato; a versão nova é a proposta do {Path(drift_uri).name}")
    if saida:
        console.print(f"\nProposta gravada em {saida}. Revise (tipos e descrições das colunas novas), substitua o "
                      f"contrato e gere de novo.")
    else:
        console.print("\nNada foi gravado. Use -o <arquivo> para gravar a proposta e revisá-la.")


@main.command()
@click.argument("contrato", type=click.Path(exists=True, path_type=Path))
@click.option("--base", default=None, type=click.Path(exists=True),
              help="Versão anterior: um arquivo .odcs.yaml (ou uma pasta, se CONTRATO for uma pasta)")
@click.option("--git-ref", default=None,
              help="Versão anterior no Git (ex: main, HEAD~1, v1.2.0). Default sem --base: HEAD")
@click.option("--json", "como_json", is_flag=True, help="Saída em JSON, para o CI")
@click.option("--registry", "registro", default=None, envvar="MOENDA_REGISTRY",
              help="Compara com a versão ativa no registro (pasta ou s3://). Default: $MOENDA_REGISTRY, se definido")
@click.option("--drift", "drift_uri", default=None,
              help="drift.json do orquestrador (arquivo ou s3://): propõe o contrato atualizado para bater com a origem")
@click.option("--output", "-o", "saida", default=None, type=click.Path(dir_okay=False, path_type=Path),
              help="Com --drift: grava a proposta neste arquivo (o contrato original nunca é alterado)")
def plan(contrato: Path, base: str | None, git_ref: str | None, como_json: bool, registro: str | None,
         drift_uri: str | None, saida: Path | None):
    """Mostra o que uma mudança no contrato faria, sem gravar nada.

    Compara CONTRATO (arquivo ou pasta de *.odcs.yaml) com a versão anterior e mostra o que mudou, os artefatos
    afetados e a versão que a mudança exige. Sai com código 1 quando a versão do arquivo não cumpre o exigido.

    Com --drift, compara CONTRATO com uma proposta montada a partir do drift.json gravado pelo orquestrador
    (colunas novas, removidas e com tipo diferente na origem). Use -o para gravar a proposta e revisá-la.
    """
    import json

    from moenda.plan import criar_plan

    if base and git_ref:
        raise click.UsageError("Use --base ou --git-ref, não os dois")
    if base or git_ref:
        registro = None  # --base e --git-ref escolhem a versão anterior; o registro do ambiente fica de lado
    if saida and not drift_uri:
        raise click.UsageError("-o só vale com --drift")
    if drift_uri:
        if base or git_ref:
            raise click.UsageError("--drift compara o contrato com a proposta: não use --base nem --git-ref junto")
        _plan_do_drift(contrato, drift_uri, saida, como_json)
        return
    resultados = []
    for arquivo, anterior, origem in _pares_do_plan(contrato, base, git_ref, registro):
        try:
            p = criar_plan(arquivo.read_text(encoding="utf-8"), anterior)
        except ValueError as e:
            raise click.ClickException(f"{arquivo}: {e}") from None
        resultados.append((arquivo, p, origem))

    if como_json:
        click.echo(json.dumps([{"arquivo": str(a), "anterior": o, **p.to_dict()} for a, p, o in resultados],
                              ensure_ascii=False, indent=2))
    else:
        for arquivo, p, origem in resultados:
            _mostrar_plan(arquivo, p, origem)
        bloqueados = sum(p.bloqueado for _, p, _ in resultados)
        console.print(f"\n{len(resultados)} contrato(s), {bloqueados} bloqueado(s). O plan não alterou nada.")
    if any(p.bloqueado for _, p, _ in resultados):
        sys.exit(1)


def _autor() -> str:
    import os
    import subprocess

    if os.environ.get("MOENDA_PUBLISHED_BY"):
        return os.environ["MOENDA_PUBLISHED_BY"]
    try:
        r = subprocess.run(["git", "config", "user.name"], capture_output=True, text=True, encoding="utf-8")
        return r.stdout.strip()
    except FileNotFoundError:
        return ""


@main.command()
@click.argument("contrato", type=click.Path(exists=True, path_type=Path))
@click.option("--registry", "registro", required=True, envvar="MOENDA_REGISTRY",
              help="Registro: pasta ou s3://bucket/prefixo (um por ambiente). Default: $MOENDA_REGISTRY")
@click.option("--plan-id", default=None, help="Aprova este plan (saída do moenda plan --registry)")
@click.option("--auto-approve", is_flag=True, help="Aprova sem perguntar (CI, depois da revisão do PR)")
@click.option("--naming-dir", default="naming", show_default=True, help="Pasta da nomenclatura revisada")
@click.option("--llm-model", default="", help="Modelo para nomes ainda não revisados. Vazio = heurística")
def publish(contrato: Path, registro: str, plan_id: str | None, auto_approve: bool, naming_dir: str,
            llm_model: str):
    """Publica o contrato no registro, com os artefatos gerados, depois de mostrar e aprovar o plan.

    O plan compara CONTRATO (arquivo ou pasta) com a versão ativa no registro. Nada é gravado se algum plan estiver
    bloqueado, se o --plan-id não bater com o plan atual ou sem aprovação. Uma versão publicada não muda: publicar
    de novo a mesma versão com outro conteúdo é recusado.
    """
    from moenda.plan import criar_plan
    from moenda.registry import RegistryError, Storage, build_artifacts
    from moenda.registry import publish as publicar

    if plan_id and contrato.is_dir():
        raise click.UsageError("--plan-id aprova um contrato só; para uma pasta, use --auto-approve")
    planos = []
    for arquivo, anterior, origem in _pares_do_plan(contrato, None, None, registro):
        texto = arquivo.read_text(encoding="utf-8")
        try:
            planos.append((arquivo, texto, criar_plan(texto, anterior), origem))
        except ValueError as e:
            raise click.ClickException(f"{arquivo}: {e}") from None

    pendentes = [(a, t, p, o) for a, t, p, o in planos
                 if p.mudancas or p.versao_anterior is None or p.versao_nova != p.versao_anterior]
    for arquivo, _, p, origem in planos:
        _mostrar_plan(arquivo, p, origem)
    if any(p.bloqueado for _, _, p, _ in planos):
        console.print("\n[bold red]Nada publicado:[/bold red] há plan bloqueado.")
        sys.exit(1)
    if not pendentes:
        console.print("\nNada a publicar: o registro já tem estas versões.")
        return

    if plan_id:
        if plan_id != pendentes[0][2].id:
            raise click.ClickException(f"o plan {plan_id} não é o atual ({pendentes[0][2].id}): o contrato ou a versão "
                                       "ativa mudou depois da aprovação. Rode o plan de novo e revise.")
    elif not auto_approve:
        if not sys.stdin.isatty():
            raise click.UsageError("Sem terminal para confirmar: aprove com --plan-id <id> ou --auto-approve")
        if not click.confirm(f"\nPublicar {len(pendentes)} contrato(s) em {registro}?", default=False):
            console.print("Nada publicado.")
            return

    storage = Storage(registro)
    autor = _autor()
    for arquivo, texto, p, _ in pendentes:
        try:
            artefatos = build_artifacts(texto, naming_dir=naming_dir, llm_model=llm_model)
            r = publicar(storage, texto, p, artefatos, published_by=autor)
        except (ValueError, RegistryError) as e:
            raise click.ClickException(f"{arquivo}: {e}") from None
        if r.already:
            console.print(f"[dim]{r.dataset}/{r.key} {r.version} já estava publicada com o mesmo conteúdo[/dim]")
        else:
            console.print(f"[green]Publicado[/green] {r.dataset}/{r.key} {r.version}: {r.location} "
                          f"({len(r.files)} arquivos)")


@main.command()
@click.option("--llm-model", default=None, envvar=DEFAULT_MODEL_ENV,
              help="Modelo a testar (ex: litellm:<modelo>). Default: $DL_LLM_MODEL ou ANTHROPIC_MODEL do settings.json")
def llm(llm_model: str | None):
    """Testa o LLM de verdade: confere a configuração e faz uma chamada curta (LiteLLM pela lib openai)."""
    from moenda.llm import check_model, ping

    model = resolve_model_name(llm_model)
    level, message = check_model(model)
    console.print(f"Modelo: {model or '(nenhum)'}\nConfiguração: {message}")
    if level in ("off", "error"):
        sys.exit(1)
    try:
        console.print(f"[green]Resposta do LLM:[/green] {ping(model)}")
    except Exception as e:  # rede, chave recusada, modelo inexistente no proxy...
        console.print(f"[bold red]Falhou:[/bold red] {type(e).__name__}: {e}")
        sys.exit(1)


@main.command()
def skills():
    """Lista as skills do agente (pasta src/moenda/skills): o que cada etapa sabe fazer."""
    from moenda.skills import SKILLS_DIR, list_skills

    console.print(f"[cyan]Skills em {SKILLS_DIR}[/cyan]\n")
    for skill in list_skills():
        console.print(f"[bold]{skill.name}[/bold]  → {skill.used_by}\n  {skill.description}\n  {skill.path}\n")


@main.command()
@click.option("--port", default=8501, show_default=True, help="Porta da interface")
def ui(port: int):
    """Abre a interface (Data Contract Studio) no navegador: contrato → campos → validação → geração."""
    import subprocess

    try:
        import streamlit  # noqa: F401
    except ImportError:
        raise click.ClickException('A interface precisa do Streamlit: pip install -e ".[ui]"') from None
    app = Path(__file__).parent / "ui" / "app.py"
    console.print(f"[cyan]Abrindo a interface em http://localhost:{port} (Ctrl+C para sair)[/cyan]")
    sys.exit(subprocess.call([sys.executable, "-m", "streamlit", "run", str(app), "--server.port", str(port),
                              "--browser.gatherUsageStats", "false",
                              # tema do Studio: paleta Esmeralda da marca
                              "--theme.base", "dark", "--theme.primaryColor", "#239984",
                              "--theme.backgroundColor", "#0B1F24", "--theme.secondaryBackgroundColor", "#13303A",
                              "--theme.textColor", "#E1FFF7", "--theme.baseRadius", "medium",
                              "--theme.showSidebarBorder", "true"]))


if __name__ == "__main__":
    main()
