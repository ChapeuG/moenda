"""Drift de schema: o que a origem tem de fato versus o que o contrato espera.

Antes de ler os dados, o orquestrador consulta o schema da tabela de origem (uma query sem linhas) e compara com
as colunas do ingestion.yml:

- coluna removida na origem → a carga não consegue ler o que o contrato promete;
- coluna nova na origem → não entra na raw até o contrato incluir;
- tipo diferente → o dado chega com outra natureza (ex: texto onde o contrato diz número).

Cada tipo de diferença tem uma severidade (error bloqueia a carga, warning só avisa, ignore não conta) e a
diferença vira um drift.json, que o `moenda plan` vai ler para propor a atualização do contrato.

Só a família do tipo é comparada (inteiro, número, texto, data...): o JDBC do Spark não traz o tamanho do
VARCHAR, então VARCHAR(14) → VARCHAR(20) não é detectado aqui.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

SEVERIDADES = ("error", "warning", "ignore")
PADRAO = {"removed": "error", "typeChanged": "error", "added": "warning"}
API_VERSION = "moenda/drift/v1"

# Tipo lógico do contrato → famílias aceitas na origem
COMPATIVEIS = {
    "integer": {"integer"},
    "number": {"number", "integer"},
    "string": {"string"},
    "boolean": {"boolean"},
    "date": {"date", "timestamp"},  # Oracle DATE chega como timestamp
    "timestamp": {"timestamp", "date"},
}

_INTEIROS = {"tinyint", "smallint", "int", "integer", "bigint", "byte", "short", "long"}


class SchemaDriftError(RuntimeError):
    """A origem diverge do contrato numa diferença com severidade error: a carga não começa."""


@dataclass(frozen=True)
class DriftPolicy:
    added: str = PADRAO["added"]
    removed: str = PADRAO["removed"]
    type_changed: str = PADRAO["typeChanged"]


def familia(tipo_spark: str) -> str:
    """Tipo do Spark (simpleString: int, decimal(10,0), varchar(20)...) → família; "" quando não dá para dizer."""
    t = tipo_spark.strip().lower()
    if t in _INTEIROS:
        return "integer"
    m = re.fullmatch(r"decimal\((\d+),\s*(\d+)\)", t)
    if m:
        return "integer" if int(m.group(2)) == 0 else "number"
    if t in ("float", "double", "real") or t == "decimal":
        return "number"
    if t.startswith(("string", "varchar", "char")):
        return "string"
    if t == "boolean":
        return "boolean"
    if t == "date":
        return "date"
    if t.startswith("timestamp"):
        return "timestamp"
    return ""


@dataclass
class Drift:
    dataset: str
    table: str
    source_table: str
    env: str
    contract_id: str
    contract_version: str
    added: list[dict] = field(default_factory=list)          # {name, observedType}
    removed: list[dict] = field(default_factory=list)        # {name, expectedType}
    type_changed: list[dict] = field(default_factory=list)   # {name, expectedType, observedType}
    blocking: list[str] = field(default_factory=list)        # tipos de diferença com severidade error
    detected_at: str = ""

    @property
    def vazio(self) -> bool:
        return not (self.added or self.removed or self.type_changed)

    def resumo(self) -> str:
        partes = []
        if self.removed:
            partes.append("removidas na origem: " + ", ".join(c["name"] for c in self.removed))
        if self.type_changed:
            partes.append("tipo diferente: " + ", ".join(
                f"{c['name']} ({c['expectedType']} → {c['observedType']})" for c in self.type_changed))
        if self.added:
            partes.append("novas na origem: " + ", ".join(c["name"] for c in self.added))
        return "; ".join(partes)

    def to_json(self) -> str:
        d = asdict(self)
        doc = {
            "apiVersion": API_VERSION,
            "contract": {"id": d.pop("contract_id"), "version": d.pop("contract_version")},
            "dataset": d.pop("dataset"),
            "table": d.pop("table"),
            "sourceTable": d.pop("source_table"),
            "env": d.pop("env"),
            "detectedAt": d.pop("detected_at"),
            "added": d.pop("added"),
            "removed": d.pop("removed"),
            "typeChanged": d.pop("type_changed"),
            "blocking": d.pop("blocking"),
        }
        return json.dumps(doc, ensure_ascii=False, indent=2) + "\n"


def comparar(config, observado: list[tuple[str, str]], politica: DriftPolicy | None = None,
             agora: datetime | None = None) -> Drift:
    """Colunas do contrato (config.columns) × colunas lidas na origem [(nome, tipo Spark)]."""
    politica = politica or DriftPolicy()
    origem = {nome.lower(): tipo for nome, tipo in observado if not nome.startswith("@")}
    esperado = {c.name.lower(): c for c in config.columns}

    drift = Drift(dataset=config.dataset, table=config.table, source_table=config.source_table, env=config.env,
                  contract_id=config.contract_id, contract_version=config.contract_version,
                  detected_at=(agora or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"))

    if politica.removed != "ignore":
        drift.removed = [{"name": c.name, "expectedType": c.physical_type or c.type}
                         for nome, c in esperado.items() if nome not in origem]
    if politica.added != "ignore":
        drift.added = [{"name": nome, "observedType": tipo} for nome, tipo in origem.items() if nome not in esperado]
    if politica.type_changed != "ignore":
        for nome, c in esperado.items():
            if nome not in origem:
                continue
            fam = familia(origem[nome])
            aceitas = COMPATIVEIS.get(c.type.lower())
            if fam and aceitas and fam not in aceitas:
                drift.type_changed.append({"name": c.name, "expectedType": c.physical_type or c.type,
                                           "observedType": origem[nome]})

    for chave, lista, severidade in (("removed", drift.removed, politica.removed),
                                     ("typeChanged", drift.type_changed, politica.type_changed),
                                     ("added", drift.added, politica.added)):
        if lista and severidade == "error":
            drift.blocking.append(chave)
    return drift
