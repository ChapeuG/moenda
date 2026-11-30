"""Data Contract Studio — interface do framework (moenda ui).

Etapas (menu lateral): 1. Contrato → 2. Campos e nomenclatura → 3. Validação → 4. Geração.
Nas etapas 1 e 2 o painel da direita mostra o contrato ao vivo e a saúde do contrato; cada pendência
tem um "Corrigir" que leva ao campo. A lógica fica em moenda.ui.service; aqui só a tela.
Os botões usam callbacks (on_click): eles rodam antes da tela ser desenhada, então a navegação
não precisa de st.rerun().
"""

from __future__ import annotations

import math
import uuid
from pathlib import Path

import pandas as pd
import streamlit as st

from moenda.llm import check_model, resolve_model_name
from moenda.skills import list_skills
from moenda.ui import service

ASSETS = Path(__file__).parent / "assets"

st.set_page_config(page_title="Data Contract Studio · Moenda", page_icon=str(ASSETS / "moenda-icone.png"),
                   layout="wide")
st.logo(str(ASSETS / "moenda-logo.svg"), icon_image=str(ASSETS / "moenda-simbolo.svg"), size="large")

STEPS = [
    ("Contrato", "Tabela, origem e destino", ":material/table_edit:"),
    ("Campos", "Nomenclatura da transformação", ":material/view_column:"),
    ("Validação", "Conferência antes de gerar", ":material/verified:"),
    ("Geração", "Contrato, ingestion.yml e transformação", ":material/deployed_code:"),
]
ROLE_COLORS = ["#8b5cf6", "#0ea5e9", "#ef4444", "#94a3b8"]  # na ordem de service.ROLES
ROLES_HELP = ("PK: chave do MERGE. incremental: coluna de data do filtro (só uma). "
              "LGPD: criptografar. obrigatória: não aceita nulo.")
NAMING_FILTERS = ["Todas", "Renomeadas", "Editadas por você", "Sensíveis"]
# Pendência → etapa onde se corrige (o resto fica no formulário da etapa 1)
TARGET_STEP = {"naming": 1}

st.markdown("""
<style>
[data-testid="stSidebar"] .stButton button > div { justify-content: flex-start; width: 100%; }
.st-key-health .stButton button, .st-key-checks .stButton button { padding: 0; min-height: 0; text-align: left; }
.st-key-health .stButton button > div, .st-key-checks .stButton button > div { justify-content: flex-start; }
[data-testid="stMetricValue"] { font-size: 1.6rem; }
</style>
""", unsafe_allow_html=True)


# ── Estado ─────────────────────────────────────────────────────────────

ss = st.session_state
ss.setdefault("step", 0)
ss.setdefault("max_step", 0)        # etapa mais adiantada já aberta (libera o menu lateral)
ss.setdefault("form", service.empty_form())
ss.setdefault("servers", service.empty_servers())
ss.setdefault("columns", [])
ss.setdefault("naming", None)       # NamingResult
ss.setdefault("naming_rows", [])
ss.setdefault("proposals", {})      # coluna na origem → nome sugerido (heurística/LLM/contrato)
ss.setdefault("selected", set())    # linhas marcadas na tabela de campos
ss.setdefault("validation", None)   # ValidationResult da tabela em edição
# Várias tabelas no mesmo contrato: a tabela em edição fica em form/columns/naming_rows (como antes);
# as outras ficam guardadas em tables (uma entrada por tabela, na ordem; active = posição da que está aberta)
ss.setdefault("tables", [])
ss.setdefault("active", 0)
ss.setdefault("validations", [])    # ValidationResult por tabela (mesma ordem de tables)
ss.setdefault("cross_checks", [])   # conferências entre as tabelas
ss.setdefault("result", None)       # list[GenerationResult], uma por tabela
ss.setdefault("flash", None)        # (nível, mensagem) mostrada uma vez
ss.setdefault("focus", None)        # pendência destacada pelo "Corrigir"
ss.setdefault("scroll", False)      # rola até o destaque uma vez
ss.setdefault("editor_version", 0)  # muda quando as tabelas editáveis precisam recarregar
# Base das tabelas editáveis: só muda ao trocar de etapa/importar (o editor guarda as edições sobre ela)
ss.setdefault("base", {"servers": ss.servers, "columns": ss.columns, "naming_rows": ss.naming_rows,
                      "quality": ss.form.get("quality") or []})
ss.setdefault("out_dir", "")  # vazio = service.default_output_dir()
ss.setdefault("llm_model", resolve_model_name(""))


def _records(df: pd.DataFrame) -> list[dict]:
    """DataFrame do editor → lista de dicts sem NaN."""
    return [{k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in r.items()}
            for r in df.to_dict("records")]


def _as_list(value) -> list:
    return [] if value is None or (isinstance(value, float) and math.isnan(value)) else list(value)


def _go(step: int, reload_widgets: bool = False):
    """Troca de etapa (chamada dentro de callbacks). reload_widgets: os dados mudaram por fora (importação)."""
    ss.step = step
    ss.max_step = max(ss.max_step, step)
    ss.focus = None
    ss.base = {"servers": ss.servers, "columns": ss.columns, "naming_rows": ss.naming_rows,
               "quality": ss.form.get("quality") or []}
    ss.editor_version += 1
    if reload_widgets:
        for k in [k for k in ss if str(k).startswith("in_")]:
            del ss[k]


def _flash(level: str, message: str):
    ss.flash = (level, message)


def current_contract(with_naming: bool = True) -> dict:
    naming = service.naming_map(ss.naming_rows) if with_naming and ss.naming_rows else None
    return service.build_contract(ss.form, ss.servers, ss.columns, naming)


# ── Várias tabelas ─────────────────────────────────────────────────────

def _entry(form: dict, columns: list[dict], naming_rows=None, proposals=None, naming=None) -> dict:
    return {"form": {**service.empty_table_form(), **form}, "columns": columns, "naming_rows": naming_rows or [],
            "proposals": proposals or {}, "naming": naming}


def _save_active():
    """Guarda a tabela em edição na lista de tabelas."""
    entry = _entry({k: ss.form.get(k) for k in service.TABLE_KEYS}, ss.columns, ss.naming_rows, ss.proposals,
                   ss.naming)
    if not ss.tables:
        ss.tables, ss.active = [entry], 0
    else:
        ss.tables[ss.active] = entry


def _load_table(i: int):
    """Abre a tabela i para edição (os campos comuns do formulário continuam os mesmos)."""
    t = ss.tables[i]
    ss.active = i
    ss.form.update(t["form"])
    ss.columns, ss.naming_rows, ss.proposals, ss.naming = t["columns"], t["naming_rows"], t["proposals"], t["naming"]
    ss.selected = set()
    ss.validation = ss.validations[i] if i < len(ss.validations) else None


def table_contract(t: dict) -> dict:
    naming = service.naming_map(t["naming_rows"]) if t["naming_rows"] else None
    return service.build_contract({**ss.form, **t["form"]}, ss.servers, t["columns"], naming)


def all_contracts() -> list[dict]:
    """Um data contract por tabela, com a tabela em edição atualizada."""
    _save_active()
    return [table_contract(t) for t in ss.tables]


def all_valid() -> bool:
    return (bool(ss.validations) and len(ss.validations) == len(ss.tables) and all(v.ok for v in ss.validations)
            and not any(c.level == "error" for c in ss.cross_checks))


def _set_tables(entries: list[dict], open_index: int = 0):
    ss.tables = entries
    ss.validations, ss.cross_checks, ss.validation = [], [], None
    _load_table(open_index)


# ── Ações (callbacks) ──────────────────────────────────────────────────

def cb_reset():
    for k in list(ss):
        del ss[k]


def cb_import_ddl():
    """Importa uma ou várias tabelas. Tabela com o mesmo nome de uma já importada é substituída."""
    try:
        parsed = service.tables_from_ddl(ss.get("ddl_text", ""), ss.form.get("sourceType", "postgres"))
    except ValueError as e:
        _flash("error", f"Não consegui ler os campos: {e}")
        return
    _save_active()
    tables = [t for t in ss.tables if t["columns"]]  # a tabela vazia (ainda sem colunas) dá lugar às importadas
    first = None
    for form, rows in parsed:
        name = form["table"].lower()
        i = next((i for i, t in enumerate(tables) if str(t["form"].get("table") or "").lower() == name), None)
        entry = _entry(form, rows)
        if i is None:
            tables.append(entry)
            i = len(tables) - 1
        else:
            entry["form"]["id"] = tables[i]["form"]["id"]  # mesma tabela: mantém o id do contrato
            tables[i] = entry
        first = i if first is None else first
    _set_tables(tables, first)
    names = ", ".join(f["table"] for f, _ in parsed)
    total = sum(len(r) for _, r in parsed)
    _flash("success", f"{len(parsed)} tabela(s) importada(s): {names} ({total} colunas)." if len(parsed) > 1
           else f"{total} colunas importadas.")
    _go(0, reload_widgets=True)


def cb_import_schema_file():
    """Um ou vários arquivos com os campos (DDL, query, JSON, planilha, parquet...) → DDL na caixa de texto."""
    uploads = ss.get("schema_upload") or []
    if not uploads:
        return
    ddls = []
    for up in uploads:
        try:
            ddls.append(service.schema_to_ddl(up.getvalue(), up.name))
        except (ValueError, UnicodeDecodeError) as e:
            _flash("error", f"Não consegui ler {up.name}: {e}")
            return
    ss.ddl_text = "\n\n".join(ddls)
    cb_import_ddl()


def cb_load_contract():
    up = ss.get("upload")
    if up is None:
        return
    text = up.getvalue().decode("utf-8")
    try:
        entries = []
        for name in service.table_names(text):
            form, servers, columns = service.form_from_contract(text, name)
            entries.append(_entry({k: form.get(k) for k in service.TABLE_KEYS}, columns))
    except ValueError as e:
        _flash("error", str(e))
        return
    ss.form, ss.servers = form, servers
    _set_tables(entries)
    _flash("success", "Contrato carregado." if len(entries) == 1 else f"Contrato carregado com {len(entries)} tabelas.")
    _go(0, reload_widgets=True)


def cb_select_table(i: int):
    _save_active()
    _load_table(i)
    if ss.step == 1 and ss.columns and not ss.naming_rows:
        try:
            _propose()
        except Exception as e:  # noqa: BLE001 — mostra o motivo na tela
            _flash("error", f"Não consegui montar o contrato: {e}")
    _go(ss.step, reload_widgets=True)


def cb_new_table():
    _save_active()
    ss.tables.append(_entry({"id": service.empty_form()["id"]}, []))
    _load_table(len(ss.tables) - 1)
    _go(0, reload_widgets=True)


def cb_remove_table():
    _save_active()
    if len(ss.tables) < 2:
        return
    removed = ss.tables.pop(ss.active)
    ss.validations, ss.cross_checks = [], []
    _load_table(max(0, ss.active - 1))
    _flash("info", f"Tabela {removed['form'].get('table') or '(sem nome)'} removida.")
    _go(0, reload_widgets=True)


def _propose():
    ss.naming = service.propose_naming(service.dump_contract(current_contract(with_naming=False)), ss.llm_model)
    ss.naming_rows = ss.naming.rows
    ss.proposals = {r["raw_field"]: r["staging_field"] for r in ss.naming.rows}
    ss.selected = set()


def cb_to_fields():
    try:
        _propose()
    except Exception as e:  # noqa: BLE001 — mostra o motivo na tela
        _flash("error", f"Não consegui montar o contrato: {e}")
        return
    _go(1)


def cb_resuggest():
    for c in ss.columns:
        c.pop("stagingName", None)
    ss.naming_rows = []
    try:
        _propose()
    except Exception as e:  # noqa: BLE001
        _flash("error", str(e))
    _go(1)


def cb_rename_selected(use_origin: bool):
    """Nas linhas marcadas: volta para a sugestão ou usa o nome da coluna na origem."""
    if not ss.selected:
        _flash("info", "Marque as linhas na coluna da esquerda da tabela.")
        return
    for r in ss.naming_rows:
        if r["raw_field"] in ss.selected:
            r["staging_field"] = r["raw_field"].lower() if use_origin else ss.proposals.get(r["raw_field"], r["staging_field"])
    _flash("success", f"{len(ss.selected)} nome(s) {'iguais aos da origem' if use_origin else 'de volta à sugestão'}.")
    ss.selected = set()
    _go(1)


def cb_naming_filter(name: str):
    # O filtro troca as linhas da tabela: guarda o que já foi editado antes de recarregar
    ss.naming_filter = name
    ss.base["naming_rows"] = ss.naming_rows
    ss.editor_version += 1


def _run_validation():
    contracts = all_contracts()
    ss.validations = [service.validate(c) for c in contracts]
    ss.cross_checks = service.cross_table_checks(contracts) if len(contracts) > 1 else []
    ss.validation = ss.validations[ss.active]


def cb_validate():
    _run_validation()
    _go(2)


def cb_nav(step: int):
    if step == 1 and not ss.naming_rows:
        cb_to_fields()
    elif step == 2:
        cb_validate()
    else:
        _go(step)


def cb_fix(target: str):
    """'Corrigir' de uma pendência: vai para a etapa do campo e destaca o campo."""
    _go(TARGET_STEP.get(target, 0))
    ss.focus, ss.scroll = target, True


def cb_generate():
    prefix = ss.get("publish_prefix", "") if ss.get("publish") else ""
    try:
        ss.result = service.generate_all(all_contracts(), ss.out_dir, ss.llm_model, prefix)
    except Exception as e:  # noqa: BLE001
        _flash("error", f"Falha na geração: {e}")


# ── Componentes ────────────────────────────────────────────────────────

def field_input(label: str, key: str, help: str | None = None, placeholder: str = ""):
    """Campo de texto ligado a ss.form[key] (recarrega do formulário quando a tela volta)."""
    wk = f"in_{key}"
    if wk not in ss:
        ss[wk] = str(ss.form.get(key) or "")
    st.text_input(label, help=help, placeholder=placeholder, key=wk)
    ss.form[key] = ss[wk]


def bound(widget, label: str, key: str, **kwargs):
    """Outros widgets ligados a ss.form[key]."""
    wk = f"in_{key}"
    if wk not in ss:
        ss[wk] = ss.form.get(key)
    widget(label, key=wk, **kwargs)
    ss.form[key] = ss[wk]


def _element_key(target: str) -> str:
    """Pendência → chave do elemento na tela (o Streamlit põe a classe st-key-<chave> no elemento)."""
    return f"sec_{target}" if target in ("columns", "servers", "naming", "quality") else f"in_{target}"


def highlight_focus(checks: list[service.Check]):
    """Contorna o campo da pendência escolhida enquanto ela não for resolvida."""
    if not ss.focus or not any(c.target == ss.focus and c.level != "ok" for c in checks):
        ss.focus = None
        return
    css = f".st-key-{_element_key(ss.focus)}"
    st.html(f"<style>{css} {{ outline: 2px solid #ef4444; outline-offset: 6px; border-radius: 8px; }}</style>")
    if ss.scroll:
        ss.scroll = False
        st.html(f"<script>setTimeout(() => document.querySelector('{css}')"
                "?.scrollIntoView({behavior: 'smooth', block: 'center'}), 400)</script>",
                unsafe_allow_javascript=True)


def checklist(checks: list[service.Check], key: str, detail: bool = True):
    """Lista de conferências; clicar numa pendência leva ao campo que a resolve."""
    icons = {"ok": ":material/check_circle:", "warning": ":material/warning:", "error": ":material/cancel:"}
    colors = {"ok": "green", "warning": "orange", "error": "red"}
    order = {"error": 0, "warning": 1, "ok": 2}
    with st.container(key=key, gap="small"):
        for i, c in sorted(enumerate(checks), key=lambda x: order[x[1].level]):
            if c.level != "ok" and c.target:
                st.button(f":{colors[c.level]}[{c.title}] →", key=f"fix_{key}_{i}",
                          type="tertiary", icon=icons[c.level], help=c.detail or None, on_click=cb_fix,
                          args=(c.target,))
            else:
                st.markdown(f":{colors[c.level]}[{icons[c.level]}] {c.title}")
            if detail and c.detail:
                st.caption(c.detail)


@st.dialog("Data contract", width="large")
def show_contract(text: str):
    st.code(text, language="yaml")


def preview_panel(contract_text: str, checks: list[service.Check]):
    with st.container(border=True):
        head = st.container(horizontal=True, vertical_alignment="center")
        head.markdown("**Preview ao vivo**", width="stretch")
        if head.button("Expandir", icon=":material/open_in_full:", type="tertiary"):
            show_contract(contract_text)
        st.code(contract_text, language="yaml", height=360)
    with st.container(border=True):
        errors = sum(c.level == "error" for c in checks)
        warnings = sum(c.level == "warning" for c in checks)
        summary = ", ".join(t for t in [f"{errors} pendência(s)" if errors else "",
                                         f"{warnings} aviso(s)" if warnings else ""] if t)
        st.markdown(f"**Saúde do contrato** · :gray[{summary}]" if summary else
                    "**Saúde do contrato** · :green[tudo certo]")
        checklist(checks, "health", detail=False)


def _table_errors(i: int) -> int:
    if ss.step == 2 and i < len(ss.validations):
        return sum(c.level == "error" for c in ss.validations[i].checks)
    return sum(c.level == "error" for c in service.health_checks(table_contract(ss.tables[i])))


def table_bar():
    """Tabelas do contrato: troca a tabela em edição; na etapa 1 adiciona ou remove tabelas."""
    _save_active()
    many = len(ss.tables) > 1
    if not many and (ss.step != 0 or not ss.columns):
        return
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key="tables_bar"):
        if many:
            st.markdown(f"**Tabelas** :gray[({len(ss.tables)})]", width="content")
            for i, t in enumerate(ss.tables):
                errors = _table_errors(i)
                st.button((t["form"].get("table") or "(sem nome)") + (f" · {errors}" if errors else ""),
                          key=f"tbl_{i}", type="primary" if i == ss.active else "secondary",
                          icon=":material/error:" if errors else ":material/table:",
                          help=f"{errors} pendência(s)" if errors else "Sem pendências",
                          on_click=cb_select_table, args=(i,))
        if ss.step == 0:
            st.button("Adicionar tabela", icon=":material/add:", type="tertiary", on_click=cb_new_table,
                      help="Outra tabela no mesmo dataset (mesma origem e servidores). Ou importe várias DDLs.")
            if many:
                st.button("Remover esta tabela", icon=":material/delete:", type="tertiary", on_click=cb_remove_table)


LLM_ICONS = {"ok": ":material/check_circle:", "warning": ":material/help:", "error": ":material/link_off:"}


@st.cache_data(ttl=60, show_spinner=False)
def llm_status(model: str) -> tuple[str, str]:
    """Situação do LLM na barra lateral (cache: o apiKeyHelper do settings.json pode demorar)."""
    return check_model(model)


# ── Etapa 1: Contrato ──────────────────────────────────────────────────

def step_contract():
    with st.expander("Preencher a partir de uma DDL, query, arquivo de schema ou contrato existente",
                     icon=":material/bolt:", expanded=not ss.columns):
        tab_ddl, tab_file, tab_contract = st.tabs(["Colar DDL, query ou schema", "Abrir arquivo com os campos",
                                                   "Abrir data contract (.odcs.yaml)"])
        with tab_ddl:
            st.text_area("DDL", key="ddl_text", height=160, label_visibility="collapsed",
                         placeholder="CREATE TABLE public.cliente (\n  id INTEGER PRIMARY KEY,\n  ...\n);\n\n"
                                     "CREATE TABLE public.pedido (...);   ← várias tabelas de uma vez\n\n"
                                     "ou SELECT CAST(id AS INT) AS id, nome::varchar FROM cliente\n"
                                     "ou JSON (Avro, JSON Schema, StructType) ou uma lista campo;tipo;descrição")
            st.button("Importar colunas", disabled=not ss.get("ddl_text", "").strip(), on_click=cb_import_ddl)
        with tab_file:
            st.file_uploader("Arquivos com os campos", key="schema_upload", label_visibility="collapsed",
                             accept_multiple_files=True, type=["sql", "txt", "json", "avsc", "jsonl", "csv", "tsv", "xlsx", "parquet", "md"])
            st.caption("Um ou vários arquivos (uma tabela por arquivo, ou várias num .sql): DDL ou query (.sql), "
                       "Avro/JSON Schema/StructType (.json, .avsc), lista de campos com nome e tipo (.csv, .xlsx, .md) "
                       "ou arquivo de dados (.parquet, .csv: tipos inferidos).")
            st.button("Importar colunas dos arquivos", disabled=not ss.get("schema_upload"),
                      on_click=cb_import_schema_file)
        with tab_contract:
            st.file_uploader("Data contract", type=["yaml", "yml"], key="upload", label_visibility="collapsed")
            st.button("Carregar contrato", disabled=ss.get("upload") is None, on_click=cb_load_contract)

    with st.container(border=True):
        st.markdown("##### :material/badge: Identificação")
        c1, c2, c3 = st.columns(3)
        with c1:
            field_input("Dataset *", "dataset", "Vira o dataProduct do contrato e o nome dos projetos.", "vendas")
        with c2:
            field_input("Tabela *", "table", "Nome da tabela na raw e na staging.", "cliente")
        with c3:
            field_input("Domínio", "domain", placeholder="vendas")
        c1, c2 = st.columns([2, 1])
        with c1:
            field_input("Descrição da tabela", "description", placeholder="Cadastro de clientes...")
        with c2:
            field_input("Dono do dado (usuário)", "owner")
        if ss.form.get("transformationLanguage") not in service.LANGUAGES:
            ss.form["transformationLanguage"] = "pyspark"
        bound(st.radio, "Projeto de transformação", "transformationLanguage", options=service.LANGUAGES,
              format_func=service.LANGUAGE_LABELS.get, horizontal=True,
              help="Linguagem do projeto <dataset>-transformation gerado.")

    with st.container(border=True):
        st.markdown("##### :material/database: Origem")
        c1, c2, c3 = st.columns(3)
        with c1:
            if ss.form.get("sourceType") not in service.SOURCE_TYPES:
                ss.form["sourceType"] = "postgres"
            bound(st.selectbox, "Banco de origem *", "sourceType", options=service.SOURCE_TYPES)
        oracle = ss.form["sourceType"] == "oracle"
        with c2:
            field_input("Tabela na origem", "physicalName", "schema.tabela. Vazio = nome da tabela.", "public.cliente")
        with c3:
            if not oracle:
                field_input("Schema", "schema", "Vazio = prefixo da tabela na origem (ou public/dbo).", "public")
        st.caption("Um servidor por ambiente. A secret guarda usuário e senha (nunca coloque senha aqui).")
        with st.container(key="sec_servers"):
            servers = st.data_editor(
                pd.DataFrame(ss.base["servers"], columns=service.SERVER_KEYS), num_rows="dynamic",
                use_container_width=True, key=f"servers_{ss.editor_version}",
                column_config={
                    "environment": st.column_config.SelectboxColumn("Ambiente", options=service.ENVIRONMENTS,
                                                                    required=True),
                    "host": st.column_config.TextColumn("Host"),
                    "port": st.column_config.NumberColumn("Porta", min_value=1, max_value=65535, step=1, format="%d"),
                    "database": st.column_config.TextColumn("Service name" if oracle else "Database"),
                    "secretId": st.column_config.TextColumn("Secret (ARN) *", width="large"),
                })
        ss.servers = _records(servers)

    with st.container(border=True):
        st.markdown("##### :material/view_column: Colunas")
        st.caption("Os papéis definem a chave do MERGE, a coluna de data incremental e as colunas criptografadas (LGPD).")
        base_cols = ss.base["columns"]
        keys = ["name", "physicalType", "logicalType", "roles", "description"]
        if any("stagingName" in c for c in base_cols):
            keys.append("stagingName")
        with st.container(key="sec_columns"):
            cols = st.data_editor(
                pd.DataFrame([{**c, "roles": service.roles_of(c)} for c in base_cols], columns=keys),
                num_rows="dynamic", use_container_width=True, key=f"columns_{ss.editor_version}",
                column_config={
                    "name": st.column_config.TextColumn("Coluna *", required=True),
                    "physicalType": st.column_config.TextColumn("Tipo na origem",
                                                                help="Ex: varchar(45), NUMBER(18,0), timestamp"),
                    "logicalType": st.column_config.SelectboxColumn("Tipo lógico", options=service.LOGICAL_TYPES,
                                                                    default="string"),
                    "roles": st.column_config.MultiselectColumn("Papéis", options=list(service.ROLES),
                                                                color=ROLE_COLORS, help=ROLES_HELP, width="medium"),
                    "description": st.column_config.TextColumn("Descrição", width="large"),
                    "stagingName": st.column_config.TextColumn("Nome na staging", help="Opcional: a etapa 2 propõe"),
                })
        ss.columns = [service.with_roles(c, _as_list(c.get("roles"))) for c in _records(cols)
                      if str(c.get("name") or "").strip()]
        names = [c["name"] for c in ss.columns]

    with st.container(border=True):
        st.markdown("##### :material/move_to_inbox: Carga e destino")
        c1, c2, c3 = st.columns(3)
        with c1:
            bound(st.radio, "Tipo de carga", "loadMode", options=["incremental", "full"], horizontal=True,
                  help="incremental: filtra o dia pela coluna incremental. full: tabela inteira.")
        with c2:
            if ss.form["loadMode"] == "incremental":
                partitioned = {c["name"] for c in ss.columns if c.get("partitioned")}
                options = [n for n in names if n not in partitioned]
                ss.form["incrementalColumns"] = [c for c in ss.form.get("incrementalColumns") or [] if c in options]
                bound(st.multiselect, "Colunas extras no filtro (OR)", "incrementalColumns", options=options,
                      help="Ex: data de atualização")
        with c3:
            ss.form["numQueriesParallel"] = int(ss.form.get("numQueriesParallel") or 1)
            bound(st.number_input, "Leitura paralela (queries)", "numQueriesParallel", min_value=1, max_value=64)
        c1, c2, c3 = st.columns([1, 1, 2])
        with c1:
            field_input("Coluna de partição da raw *", "rawPartitionColumn", placeholder="dt_ingestao")
        with c2:
            field_input("Database da raw", "rawDatabase", "Vazio = raw_<dataset>.")
        with c3:
            dataset, table = ss.form.get("dataset") or "<dataset>", ss.form.get("table") or "<tabela>"
            st.markdown(f"**Destino na raw**  \n`<bucket da raw>/{dataset}/{table}/`")
            st.caption("Sempre dataset/tabela. O bucket é informado na execução do orquestrador (--raw-bucket).")
        if any(c.get("encrypt") for c in ss.columns):
            field_input("Secret da chave de criptografia (ARN) *", "cryptographySecretArn")


    quality_rules(names)

    missing = [label for label, ok in [("dataset", ss.form.get("dataset")), ("tabela", ss.form.get("table")),
                                       ("colunas", ss.columns)] if not ok]
    st.button("Próximo: campos e nomenclatura", icon=":material/arrow_forward:", type="primary",
              disabled=bool(missing), on_click=cb_to_fields)
    if missing:
        st.caption(f"Falta preencher: {', '.join(missing)}.")


QUALITY_ICONS = {"notNull": ":material/block:", "unique": ":material/fingerprint:", "rowCount": ":material/functions:"}
QUALITY_HINTS = {"notNull": "A coluna não pode chegar vazia", "unique": "Uma linha por chave, sem repetição",
                 "rowCount": "A carga precisa trazer um mínimo de linhas"}


def _rules() -> list[dict]:
    rules = ss.form.get("quality")
    if rules is None:
        rules = ss.form["quality"] = service.default_quality()
    for r in rules:
        r.setdefault("uid", uuid.uuid4().hex[:8])
    return rules


def cb_add_rule(kind: str, columns: list[str] | None = None):
    _rules().append({"uid": uuid.uuid4().hex[:8], "rule": kind, "columns": list(columns or []),
                     "min": 1 if kind == "rowCount" else None,
                     "severity": "warning" if kind == "rowCount" else "error"})


def cb_remove_rule(uid: str):
    ss.form["quality"] = [r for r in _rules() if r["uid"] != uid]


def _rule_sentence(r: dict, pk: list[str]) -> str:
    """O que a regra faz, em uma frase (ou o que falta preencher, em laranja)."""
    then = "a carga é bloqueada" if r["severity"] == "error" else "só um aviso no log"
    cols = ", ".join(f"`{c}`" for c in r["columns"])
    if r["rule"] == "notNull":
        if not r["columns"]:
            return ":orange[:material/warning: Escolha ao menos uma coluna: sem coluna a regra é ignorada.]"
        return f"Se {cols} vier nulo, {then}."
    if r["rule"] == "unique":
        if not r["columns"] and not pk:
            return ":orange[:material/warning: Sem chave primária marcada: escolha as colunas.]"
        key = cols or ", ".join(f"`{c}`" for c in pk) + " (chave primária)"
        return f"Se {key} se repetir, {then}."
    n = int(r.get("min") or 0)
    return f"Se a carga trouxer menos de {n} linha{'s' if n != 1 else ''}, {then}."


def _bind(key: str, value):
    """Valor inicial do widget de uma regra (as chaves mudam com a tabela/importação via editor_version)."""
    if key not in ss:
        ss[key] = value
    return key


def quality_rules(names: list[str]):
    """Regras de qualidade da tabela, uma por bloco: rodam no orquestrador antes de gravar na raw."""
    rules = _rules()
    pk = [c["name"] for c in ss.columns if c.get("primaryKey")]
    v = ss.editor_version
    with st.container(border=True, key="sec_quality"):
        head = st.container(horizontal=True, vertical_alignment="center")
        head.markdown("##### :material/rule: Regras de qualidade", width="content")
        blocking = sum(r["severity"] == "error" for r in rules)
        if rules:
            head.badge(f"{len(rules)} regra{'s' if len(rules) > 1 else ''}", color="blue")
        if blocking:
            head.badge(f"{blocking} bloqueia{'m' if blocking > 1 else ''} a carga", icon=":material/lock:",
                       color="red")
        st.caption("Conferidas a cada carga, antes de gravar na raw.")

        if not rules:
            st.info("Nenhuma regra: a carga é gravada sem conferência. Adicione uma abaixo.", icon=":material/info:")
        for r in rules:
            uid = r["uid"]
            with st.container(border=True, key=f"rule_{uid}", gap="small"):
                row = st.container(horizontal=True, vertical_alignment="center", gap="small")
                row.markdown(f"{QUALITY_ICONS[r['rule']]} **{service.QUALITY_RULES[r['rule']]}**  \n"
                             f":gray[:small[{QUALITY_HINTS[r['rule']]}]]", width="stretch")
                block = _bind(f"q{v}_{uid}_block", r["severity"] == "error")
                row.toggle("Bloquear a carga", key=block, width="content",
                           help="Ligado: nada é gravado se a regra falhar. Desligado: só registra um aviso no log.")
                r["severity"] = "error" if ss[block] else "warning"
                row.button("", icon=":material/delete:", key=f"del_{uid}", type="tertiary", help="Remover regra",
                           on_click=cb_remove_rule, args=(uid,))
                if r["rule"] == "rowCount":
                    low = _bind(f"q{v}_{uid}_min", int(r.get("min") or 1))
                    st.number_input("Mínimo de linhas", min_value=0, step=1, key=low, width=220)
                    r["min"] = ss[low]
                else:
                    cols = _bind(f"q{v}_{uid}_cols", [c for c in r["columns"] if c in names])
                    ss[cols] = [c for c in ss[cols] if c in names]
                    placeholder = ("Vazio = chave primária" + (f" ({', '.join(pk)})" if pk else "")
                                   if r["rule"] == "unique" else "Escolha as colunas")
                    st.multiselect("Colunas", options=names, key=cols, placeholder=placeholder,
                                   label_visibility="collapsed")
                    r["columns"] = ss[cols]
                st.caption(_rule_sentence(r, pk))

        add = st.container(horizontal=True, gap="small", vertical_alignment="center")
        add.markdown(":gray[Adicionar regra]", width="content")
        for kind, label in service.QUALITY_RULES.items():
            add.button(label, icon=":material/add:", key=f"add_{kind}", on_click=cb_add_rule, args=(kind,))
        covered = {c for r in rules if r["rule"] == "notNull" for c in r["columns"]}
        required = [c["name"] for c in ss.columns if c.get("required") and not c.get("primaryKey")
                    and c["name"] not in covered]
        if required:
            add.button(f"Obrigatórias não podem vir nulo ({len(required)})", icon=":material/auto_fix_high:",
                       type="tertiary", key="add_required", on_click=cb_add_rule, args=("notNull", required),
                       help="Cria uma regra com as colunas marcadas como obrigatórias: " + ", ".join(required))


# ── Etapa 2: Campos e nomenclatura ─────────────────────────────────────

_NAMING_KEYS = ["staging_field", "comment"]


def _naming_filter(rows: list[dict], name: str) -> list[dict]:
    if name == "Renomeadas":
        return [r for r in rows if r["staging_field"] != r["raw_field"].lower()]
    if name == "Editadas por você":
        return [r for r in rows if r["staging_field"] != ss.proposals.get(r["raw_field"], r["staging_field"])]
    if name == "Sensíveis":
        return [r for r in rows if r.get("encrypt")]
    return rows


def step_fields():
    n = ss.naming
    labels = {"llm": "LLM", "heuristica": "glossário (heurística)", "contrato": "data contract", "arquivo": "arquivo"}
    source = " + ".join(labels.get(s, s) for s in (n.source if n else "").split("+") if s)
    rows = ss.naming_rows

    m = st.columns(4)
    m[0].metric("Colunas", len(rows), border=True)
    m[1].metric("Renomeadas", len(_naming_filter(rows, "Renomeadas")), border=True)
    m[2].metric("Editadas por você", len(_naming_filter(rows, "Editadas por você")), border=True)
    m[3].metric("LGPD", len(_naming_filter(rows, "Sensíveis")), border=True)

    st.caption(f"Nomes sugeridos por **{source or '—'}**. A coluna Sugestão guarda o que foi proposto; "
               "o que você alterar em Nome na staging fica gravado no contrato (stagingName).")
    for w in (n.warnings if n else []):
        st.warning(w)

    flt = ss.get("naming_filter", "Todas")
    filters = st.container(horizontal=True, gap="small")
    for name in NAMING_FILTERS:
        filters.button(name, key=f"flt_{name}", type="primary" if name == flt else "secondary",
                       on_click=cb_naming_filter, args=(name,))
    roles = {c["name"]: service.roles_of(c) for c in ss.columns}
    view = [{"sel": r["raw_field"] in ss.selected, "raw_field": r["raw_field"], "data_type": r["data_type"],
             "roles": roles.get(r["raw_field"], []), "suggestion": ss.proposals.get(r["raw_field"], ""),
             "staging_field": r["staging_field"], "comment": r["comment"]}
            for r in _naming_filter(ss.base["naming_rows"], flt)]
    with st.container(key="sec_naming"):
        edited = st.data_editor(
            pd.DataFrame(view, columns=["sel", "raw_field", "data_type", "roles", "suggestion", "staging_field",
                                        "comment"]),
            use_container_width=True, hide_index=True, key=f"naming_{ss.editor_version}_{flt}",
            disabled=["raw_field", "data_type", "roles", "suggestion"],
            column_config={
                "sel": st.column_config.CheckboxColumn("", width=40, help="Marque para as ações abaixo"),
                "raw_field": st.column_config.TextColumn("Coluna na origem"),
                "data_type": st.column_config.TextColumn("Tipo Spark"),
                "roles": st.column_config.MultiselectColumn("Papéis", options=list(service.ROLES),
                                                            color=ROLE_COLORS, help=ROLES_HELP),
                "suggestion": st.column_config.TextColumn("Sugestão", help="Nome proposto pela LLM/glossário"),
                "staging_field": st.column_config.TextColumn("Nome na staging", required=True),
                "comment": st.column_config.TextColumn("Descrição", width="large"),
            })
    changes = {r["raw_field"]: r for r in _records(edited)}
    ss.selected = {raw for raw, r in changes.items() if r.get("sel")} | (ss.selected - set(changes))
    ss.naming_rows = [{**r, **{k: changes[r["raw_field"]][k] for k in _NAMING_KEYS}} if r["raw_field"] in changes
                      else r for r in rows]

    actions = st.container(horizontal=True)
    label = f" ({len(ss.selected)})" if ss.selected else ""
    actions.button(f"Voltar à sugestão{label}", icon=":material/undo:", on_click=cb_rename_selected, args=(False,),
                   help="Desfaz as suas edições nas linhas marcadas")
    actions.button(f"Usar nome da origem{label}", icon=":material/block:", on_click=cb_rename_selected, args=(True,),
                   help="Rejeita a sugestão nas linhas marcadas: o nome na staging fica igual ao da origem")
    actions.button("Sugerir de novo", icon=":material/refresh:", on_click=cb_resuggest,
                   help="Descarta todas as edições e propõe os nomes outra vez")

    st.divider()
    nav = st.container(horizontal=True)
    nav.button("Voltar", icon=":material/arrow_back:", on_click=cb_nav, args=(0,))
    nav.button("Próximo: validar", icon=":material/arrow_forward:", type="primary", on_click=cb_validate)


# ── Etapa 3: Validação ─────────────────────────────────────────────────

def step_validation():
    if ss.validation is None or len(ss.validations) != len(ss.tables):
        _run_validation()
    v = ss.validation
    every = [c for x in ss.validations for c in x.checks] + ss.cross_checks
    errors = sum(c.level == "error" for c in every)
    warnings = sum(c.level == "warning" for c in every)
    many = len(ss.tables) > 1
    where = f" em {len(ss.tables)} tabelas" if many else ""
    if errors:
        st.error(f"{errors} problema(s){where} impedem a geração. Use Corrigir para ir até o campo"
                 + (" (troque de tabela na barra acima)." if many else "."))
    elif warnings:
        st.warning(f"Tudo certo para gerar{where}, com {warnings} aviso(s).")
    else:
        st.success(f"Tudo certo para gerar{where}.")
    if ss.cross_checks:
        with st.container(border=True):
            st.markdown("**Entre as tabelas**")
            checklist(ss.cross_checks, "cross")

    left, right = st.columns([1, 1.4], gap="large")
    with left, st.container(border=True):
        st.markdown(f"**Checklist** · :gray[{ss.form.get('table')}]" if many else "**Checklist**")
        checklist(v.checks, "checks")
    with right, st.container(border=True):
        st.markdown("**Pré-visualização**")
        tabs = st.tabs(["Data contract", "ingestion.yml", "Transformação"])
        with tabs[0]:
            st.code(service.dump_contract(current_contract()), language="yaml", height=420)
        ingestion = {k: c for k, c in v.files.items() if k.endswith(".ingestion.yml")}
        with tabs[1]:
            if ingestion:
                st.code(next(iter(ingestion.values())), language="yaml", height=420)
            else:
                st.caption("Disponível depois de corrigir os erros.")
        with tabs[2]:
            transform = sorted(k for k in v.files if k not in ingestion)
            if transform:
                model = next((k for k in transform if k.endswith(("Model.scala", "_model.py")) and "/processor/" in k),
                             None)
                st.caption(f"{len(transform)} arquivos")
                st.code("\n".join(transform), language="text")
                if model:
                    st.code(v.files[model], language="scala" if model.endswith(".scala") else "python")
            else:
                st.caption("Disponível depois de corrigir os erros.")

    st.divider()
    nav = st.container(horizontal=True)
    nav.button("Contrato", icon=":material/arrow_back:", on_click=cb_nav, args=(0,))
    nav.button("Campos", icon=":material/arrow_back:", on_click=cb_nav, args=(1,))
    nav.button("Validar de novo", icon=":material/refresh:", on_click=cb_validate)
    nav.button("Próximo: gerar", icon=":material/arrow_forward:", type="primary", disabled=not all_valid(),
               on_click=cb_nav, args=(3,))


# ── Etapa 4: Geração ───────────────────────────────────────────────────

def step_generation():
    _save_active()
    dataset = ss.form["dataset"]
    tables = [t["form"].get("table") or "<tabela>" for t in ss.tables]
    if ss.result is None:
        with st.container(border=True):
            st.markdown("##### :material/folder_open: Onde gravar")
            st.text_input("Pasta de saída", key="out_dir", placeholder=service.default_output_dir(),
                          help=f"Vazio = {service.default_output_dir()}. Use uma pasta de trabalho, não a pasta do framework.")
            st.checkbox("Enviar o ingestion.yml para o S3", key="publish")
            if ss.get("publish"):
                st.text_input("Prefixo S3", key="publish_prefix", placeholder="s3://bucket/ingestion-config/")
            each = "{" + ",".join(tables) + "}" if len(tables) > 1 else tables[0]
            st.markdown(
                "Serão gravados na pasta"
                + (f" ({len(tables)} tabelas: {', '.join(tables)})" if len(tables) > 1 else "") + ":\n"
                f"- `contracts/{dataset}/{each}.odcs.yaml` — o data contract de cada tabela\n"
                f"- `ingestion-config/{dataset}/{each}.ingestion.yml` — para o orquestrador\n"
                f"- `{dataset}-transformation/` — um projeto "
                f"{service.LANGUAGE_LABELS[ss.form.get('transformationLanguage') or 'pyspark']} com todas as tabelas "
                "(com git init)\n"
                "- `naming/` — nomenclatura revisada")
        bad_prefix = bool(ss.get("publish")) and not str(ss.get("publish_prefix", "")).startswith("s3://")
        nav = st.container(horizontal=True)
        nav.button("Voltar", icon=":material/arrow_back:", on_click=cb_nav, args=(2,))
        nav.button("Gerar arquivos", icon=":material/rocket_launch:", type="primary", disabled=bad_prefix,
                   on_click=cb_generate)
        return

    results = ss.result
    out = results[0].output_dir
    files = sorted({f for r in results for f in r.files})
    contracts = [r.contract_path.relative_to(out).as_posix() for r in results]
    st.success(f"Pronto! {len(files) + len(contracts)} arquivos gravados em `{out}`"
               + (f" ({len(results)} tabelas)." if len(results) > 1 else "."))
    for r in results:
        for uri in r.published:
            st.info(f"Enviado para {uri}")
    for r in results:
        table = r.contract_path.stem.removesuffix(".odcs")
        ingestion = next((f for f in r.files if f.endswith(f"/{table}.ingestion.yml")), None)
        c1, c2 = st.columns(2)
        with c1:
            st.download_button(f"{table} · data contract", r.contract_path.read_bytes(), r.contract_path.name,
                               icon=":material/download:", use_container_width=True, key=f"dl_c_{table}")
        with c2:
            if ingestion:
                st.download_button(f"{table} · ingestion.yml", (out / ingestion).read_bytes(),
                                   ingestion.split("/")[-1], icon=":material/download:", use_container_width=True,
                                   key=f"dl_i_{table}")
    st.markdown("**Próximos passos:** envie os `ingestion.yml` ao S3 lido pelo orquestrador (se ainda não enviou) e "
                f"suba o projeto `{dataset}-transformation`.")
    with st.expander("Arquivos gerados"):
        st.code("\n".join([*contracts, *files]), language="text")
    with st.expander("Log da geração"):
        st.code("\n".join(r.log for r in results) or "(vazio)", language="text")
    st.button("Criar outro contrato", type="primary", on_click=cb_reset)


# ── Tela ───────────────────────────────────────────────────────────────

top = st.container(horizontal=True, vertical_alignment="center")
if ss.flash:
    level, message = ss.flash
    getattr(st, level)(message)
    ss.flash = None
bar = st.container()  # tabelas do contrato: preenchida depois da etapa, com o estado já atualizado

STEP_VIEWS = [step_contract, step_fields, step_validation, step_generation]
if ss.step <= 1:
    main, side = st.columns([2.2, 1], gap="large")
    with main:
        STEP_VIEWS[ss.step]()
    contract = current_contract(with_naming=ss.step == 1)
    checks = service.health_checks(contract)
    with side:
        preview_panel(service.dump_contract(contract), checks)
else:
    STEP_VIEWS[ss.step]()
    checks = service.health_checks(current_contract())
    if ss.validation is not None and ss.step == 2:
        checks = ss.validation.checks
if ss.step <= 2:
    with bar:
        table_bar()
highlight_focus(checks)

# Barra do topo: dataset / tabela e o status do contrato
pending = sum(c.level == "error" for c in checks)
dataset, table = ss.form.get("dataset") or "dataset", ss.form.get("table") or "tabela"
top.markdown(f"#### :material/contract: :gray[{dataset} /] {table}", width="content")
if ss.result is not None:
    top.badge("gerado", icon=":material/check:", color="green")
elif pending:
    top.badge(f"{pending} pendência(s)", icon=":material/error:", color="red")
elif ss.validation is not None and ss.validation.ok:
    top.badge("válido", icon=":material/verified:", color="green")
else:
    top.badge("rascunho", icon=":material/edit_note:", color="orange")

with st.sidebar:
    st.title("Data Contract Studio")
    st.caption("Crie o data contract das tabelas e gere o ingestion.yml e o projeto de transformação.")
    can_generate = all_valid()
    for i, (title, sub, icon) in enumerate(STEPS):
        done = i < ss.step
        label = f"{i + 1}. {title}" + (f"  ·  {pending}" if i == 2 and pending else "")
        st.button(label, key=f"nav_{i}", help=sub, icon=":material/check_circle:" if done else icon,
                  type="primary" if i == ss.step else "tertiary", use_container_width=True,
                  disabled=i > ss.max_step + 1 or (i == 3 and not can_generate) or (i == 1 and not ss.columns),
                  on_click=cb_nav, args=(i,))
    st.divider()
    st.text_input("Modelo de LLM para a nomenclatura", key="llm_model",
                  help="Ex: litellm:claude-sonnet-5-5. Vazio = heurística por glossário.")
    level, message = llm_status(ss.llm_model)
    {"ok": st.success, "warning": st.warning, "error": st.error}.get(level, st.caption)(
        message, **({"icon": LLM_ICONS[level]} if level in LLM_ICONS else {}))
    with st.expander("Skills do agente", icon=":material/psychology:"):
        st.caption("O que cada etapa sabe fazer, em `src/moenda/skills/` (um SKILL.md por skill).")
        for skill in list_skills():
            st.markdown(f"**{skill.name}**  \n:small[{skill.used_by}]", help=skill.description)
    st.button("Começar um novo contrato", icon=":material/restart_alt:", use_container_width=True, on_click=cb_reset)
