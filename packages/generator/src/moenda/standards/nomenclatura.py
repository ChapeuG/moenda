"""Regras do padrão de nomes da Moenda (skills/nomenclatura/references/padrao.md).

Usado de duas formas:
  - como contexto do prompt do agente de nomenclatura (texto integral do padrão);
  - como validação determinística dos nomes propostos (LLM, heurística ou arquivo).
"""

from __future__ import annotations

import re
from functools import lru_cache

from moenda.skills import load_skill

# Prefixos (natureza) aceitos no começo do nome — ver skills/nomenclatura/references/padrao.md
NATUREZAS: dict[str, str] = {
    "aa": "Ano",
    "cd": "Código",
    "dd": "Dia",
    "dh": "Data e hora",
    "ds": "Descrição",
    "dt": "Data",
    "fl": "Indicador",
    "hr": "Hora",
    "id": "Identificador",
    "mm": "Mês",
    "nm": "Nome",
    "nu": "Número",
    "pc": "Percentual",
    "qt": "Quantidade",
    "sg": "Sigla",
    "tx": "Texto",
    "vl": "Valor",
}

# Colunas de controle criadas pelo projeto de transformação — nenhuma coluna de negócio pode usá-las
RESERVED_STAGING: set[str] = {
    "dh_ingestao",
    "dh_inclusao",
    "dh_alteracao",
    "dt_processamento",
}
RESERVED_PREFIX = "dt_ref_"  # partição de negócio (dt_ref_<termo>)

_NUMERIC = {"IntegerType", "LongType", "DoubleType", "FloatType", "ShortType", "ByteType"}

# Tipos esperados por natureza (divergência gera aviso, não erro)
EXPECTED_TYPES: dict[str, set[str]] = {
    "dt": {"DateType", "StringType"},
    "dh": {"TimestampType", "StringType"},
    "fl": {"BooleanType", "StringType"},
    "vl": _NUMERIC | {"Decimal"},
    "pc": _NUMERIC | {"Decimal"},
    "qt": _NUMERIC | {"Decimal"},
}

# prefixo + termo + até 4 complementos
MAX_TERMS = 6

STAGING_RE = re.compile(r"^[a-z]{2}(_[a-z0-9]+)+$")


@lru_cache(maxsize=1)
def load_padroes_text() -> str:
    """Texto do padrão de nomes, sem linhas em branco repetidas (vai inteiro no prompt do LLM)."""
    text = load_skill("nomenclatura").reference("padrao.md").read_text(encoding="utf-8")
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def naturezas_table() -> str:
    return "\n".join(f"- {k}: {v}" for k, v in NATUREZAS.items())


def _type_matches(data_type: str, expected: set[str]) -> bool:
    return data_type in expected or ("Decimal" in expected and data_type.startswith("DecimalType"))


def validate_naming(fields: list[dict], names: dict[str, dict]) -> tuple[list[dict], list[str]]:
    """Valida os nomes propostos contra o padrão de nomenclatura.

    Args:
        fields: FieldDef do schema (precisa de raw_field e data_type).
        names: raw_field → {"staging_field": ..., "comment": ...}

    Returns:
        (errors, warnings). Cada erro é {"raw_field", "message"} — o campo precisa ser renomeado.
    """
    errors: list[dict] = []
    warnings: list[str] = []
    seen: dict[str, str] = {}

    for f in fields:
        raw = f["raw_field"]
        entry = names.get(raw)
        if not entry or not entry.get("staging_field"):
            errors.append({"raw_field": raw, "message": "campo sem nome padronizado"})
            continue

        staging = entry["staging_field"]
        nat = staging.split("_", 1)[0]

        if not STAGING_RE.match(staging):
            errors.append({"raw_field": raw, "message": f"'{staging}' fora do formato prefixo_termo[_complemento] (minúsculo, sem acento)"})
        elif nat not in NATUREZAS:
            errors.append({"raw_field": raw, "message": f"'{staging}' usa o prefixo '{nat}', que não existe no padrão"})

        if staging in RESERVED_STAGING or staging.startswith(RESERVED_PREFIX):
            errors.append({"raw_field": raw, "message": f"'{staging}' é nome de coluna de controle"})

        if staging in seen:
            errors.append({"raw_field": raw, "message": f"'{staging}' duplicado (também usado por '{seen[staging]}')"})
        else:
            seen[staging] = raw

        if not entry.get("comment", "").strip():
            errors.append({"raw_field": raw, "message": "comentário vazio"})

        if len(staging.split("_")) > MAX_TERMS:
            warnings.append(f"{raw}: '{staging}' tem mais de 4 complementos")

        expected = EXPECTED_TYPES.get(nat)
        if expected and not _type_matches(f["data_type"], expected):
            warnings.append(f"{raw}: prefixo '{nat}' com tipo {f['data_type']} — confira o prefixo")

    return errors, warnings
