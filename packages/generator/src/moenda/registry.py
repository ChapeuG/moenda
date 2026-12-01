"""Registro de contratos: cada versão publicada de um contrato, com os artefatos gerados, num lugar só.

O registro é uma pasta local ou um prefixo S3:

    <registro>/
    ├── <dataset>/<chave>/
    │   ├── index.json                      # versões publicadas e a ativa
    │   └── <versão>/                       # imutável: publicar de novo a mesma versão com outro conteúdo é recusado
    │       ├── contract.odcs.yaml          # o contrato exatamente como foi publicado
    │       ├── <tabela>.ingestion.yml      # para o orquestrador
    │       ├── quality.yml                 # todas as regras de qualidade, inclusive as que o orquestrador não executa
    │       ├── sla.yml                     # slaProperties do contrato (quando houver)
    │       ├── transformation/             # projeto de transformação gerado
    │       └── manifest.json               # versão, hash, plan aplicado e hash de cada arquivo
    └── ingestion-config/<dataset>/<tabela>.ingestion.yml   # o yml da versão ativa: --config do orquestrador

A chave é o nome da tabela quando o contrato tem uma só (o caso do Studio) e o nome do contrato quando tem várias.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml

from moenda.parsers.contract_parser import load_contract

API_VERSION = "moenda/registry/v1"
INGESTION_DIR = "ingestion-config"


class RegistryError(ValueError):
    """Publicação recusada: nada foi gravado."""


# ---------------------------------------------------------------- armazenamento


class Storage:
    """Pasta local ou prefixo s3://bucket/prefixo."""

    def __init__(self, uri: str):
        self.uri = uri.rstrip("/")
        self.s3 = self.uri.startswith("s3://")
        if self.s3:
            self.bucket, _, prefix = self.uri[len("s3://"):].partition("/")
            if not self.bucket:
                raise RegistryError(f"registro S3 sem bucket: {uri}")
            self.prefix = prefix.strip("/")
        else:
            self.root = Path(self.uri)

    def _client(self):
        try:
            import boto3
        except ImportError:
            raise RegistryError("registro no S3 exige o boto3: pip install boto3") from None
        return boto3.client("s3")

    def _key(self, rel: str) -> str:
        return f"{self.prefix}/{rel}" if self.prefix else rel

    def where(self, rel: str) -> str:
        return f"{self.uri}/{rel}"

    def read(self, rel: str) -> str | None:
        if self.s3:
            client = self._client()
            try:
                return client.get_object(Bucket=self.bucket, Key=self._key(rel))["Body"].read().decode("utf-8")
            except client.exceptions.NoSuchKey:
                return None
        path = self.root / rel
        return path.read_text(encoding="utf-8") if path.is_file() else None

    def write(self, rel: str, text: str) -> None:
        if self.s3:
            self._client().put_object(Bucket=self.bucket, Key=self._key(rel), Body=text.encode("utf-8"))
            return
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


# ---------------------------------------------------------------- chaves e índice


def _sha(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _slug(texto: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", str(texto).lower()).strip("-") or "contrato"


def contract_key(contract: dict) -> tuple[str, str]:
    """(dataset, chave) do contrato no registro."""
    dataset = _slug(contract.get("dataProduct") or "sem-dataset")
    tabelas = contract.get("schema") or []
    chave = tabelas[0]["name"] if len(tabelas) == 1 else (contract.get("name") or contract.get("id"))
    return dataset, _slug(chave)


def _semver_key(versao: str) -> tuple:
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)", versao or "")
    return tuple(int(x) for x in m.groups()) if m else (-1, -1, -1)


@dataclass
class Index:
    dataset: str
    key: str
    contract_id: str = ""
    active: str | None = None
    versions: list[dict] = field(default_factory=list)  # {version, publishedAt, sha256, planId}

    @classmethod
    def load(cls, storage: Storage, dataset: str, key: str) -> "Index":
        texto = storage.read(f"{dataset}/{key}/index.json")
        if not texto:
            return cls(dataset, key)
        doc = json.loads(texto)
        return cls(dataset, key, doc.get("contractId", ""), doc.get("active"), doc.get("versions") or [])

    def to_json(self) -> str:
        doc = {"apiVersion": API_VERSION, "dataset": self.dataset, "key": self.key, "contractId": self.contract_id,
               "active": self.active, "versions": self.versions}
        return json.dumps(doc, ensure_ascii=False, indent=2) + "\n"


def active_contract(storage: Storage, contract: dict) -> tuple[str | None, Index]:
    """Texto da versão ativa do mesmo contrato no registro (None se nunca foi publicado) e o índice."""
    dataset, key = contract_key(contract)
    index = Index.load(storage, dataset, key)
    if not index.active:
        return None, index
    return storage.read(f"{dataset}/{key}/{index.active}/contract.odcs.yaml"), index


# ---------------------------------------------------------------- bundle


def _quality(contract: dict) -> list[dict]:
    """Todas as regras de qualidade do contrato, normalizadas, dizendo quem executa cada uma."""
    from moenda.ingestion_config import _quality as regras_do_orquestrador

    saida = []
    for tabela in contract.get("schema") or []:
        itens = [(p.get("physicalName") or p["name"], q) for p in tabela.get("properties") or []
                 for q in p.get("quality") or []]
        itens += [(None, q) for q in tabela.get("quality") or []]
        for coluna, regra in itens:
            teste = ({"properties": [{"name": coluna, "quality": [regra]}]} if coluna else {"quality": [regra]})
            executa = "moenda-orchestrator" if regras_do_orquestrador(teste) else "datacontract-cli"
            saida.append({"table": tabela["name"], "column": coluna, **regra, "executedBy": executa})
    return saida


def build_artifacts(contract_text: str, naming_dir: str = "naming", llm_model: str = "") -> dict[str, str]:
    """Arquivos gerados para o contrato, em memória: {caminho no bundle: conteúdo}.

    Usa as mesmas etapas do `moenda generate` (sem gravar nada); os nomes revisados vêm de naming_dir.
    """
    from moenda.agents.input_gen import input_gen_agent
    from moenda.agents.naming import naming_agent
    from moenda.agents.profiler import profiler_agent
    from moenda.agents.transform_gen import transform_gen_agent
    from moenda.cli import _initial_state

    contract = load_contract(contract_text)
    arquivos: dict[str, str] = {}
    transformacao: dict[str, str] = {}
    for i, tabela in enumerate(contract["schema"]):
        state = _initial_state(None, None, None, None, llm_model or "", naming_dir, True,
                               contract_text=contract_text, contract_table=tabela["name"])
        state["output_dir"] = ""
        if i > 0 and transformacao:
            state["transform_files"] = dict(transformacao)
            state["transform_project_dir"] = f"{state['dataset']}-transformation"
        with contextlib.redirect_stdout(io.StringIO()):
            for etapa in (profiler_agent, naming_agent, input_gen_agent, transform_gen_agent):
                state.update(etapa(state))
        for rel, conteudo in (state.get("input_files") or {}).items():
            arquivos[Path(rel).name] = conteudo
        transformacao.update(state.get("transform_files") or {})

    for rel, conteudo in transformacao.items():
        arquivos[f"transformation/{rel}"] = conteudo
    arquivos["quality.yml"] = yaml.safe_dump({"apiVersion": API_VERSION, "rules": _quality(contract)},
                                             sort_keys=False, allow_unicode=True, width=120)
    if contract.get("slaProperties"):
        arquivos["sla.yml"] = yaml.safe_dump({"apiVersion": API_VERSION, "slaProperties": contract["slaProperties"]},
                                             sort_keys=False, allow_unicode=True, width=120)
    return arquivos


# ---------------------------------------------------------------- publicação


@dataclass
class Published:
    dataset: str
    key: str
    version: str
    files: list[str]
    location: str
    already: bool = False  # a mesma versão, com o mesmo conteúdo, já estava publicada


def publish(storage: Storage, contract_text: str, plan, artifacts: dict[str, str],
            published_by: str = "", now: datetime | None = None) -> Published:
    """Grava a versão no registro, atualiza o índice e o yml ativo. Recusa sobrescrever uma versão publicada."""
    contract = load_contract(contract_text)
    dataset, key = contract_key(contract)
    versao = str(contract.get("version") or "")
    if _semver_key(versao) == (-1, -1, -1):
        raise RegistryError(f"versão '{versao}' não segue MAJOR.MINOR.PATCH")
    index = Index.load(storage, dataset, key)
    if index.contract_id and contract.get("id") and index.contract_id != contract["id"]:
        raise RegistryError(f"{dataset}/{key} já é do contrato {index.contract_id}; este é {contract['id']}")

    base = f"{dataset}/{key}/{versao}"
    sha = _sha(contract_text)
    existente = next((v for v in index.versions if v["version"] == versao), None)
    if existente:
        if existente["sha256"] == sha:
            return Published(dataset, key, versao, [], storage.where(base), already=True)
        raise RegistryError(f"a versão {versao} já está publicada com outro conteúdo: suba a versão do contrato")

    quando = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    arquivos = {"contract.odcs.yaml": contract_text, **artifacts}
    for rel, conteudo in arquivos.items():
        storage.write(f"{base}/{rel}", conteudo)
    manifest = {
        "apiVersion": API_VERSION,
        "contract": {"id": contract.get("id"), "name": contract.get("name"), "version": versao,
                     "status": contract.get("status")},
        "dataset": dataset,
        "key": key,
        "publishedAt": quando,
        "publishedBy": published_by or None,
        "sha256": sha,
        "plan": {"id": plan.id, "previousVersion": plan.versao_anterior, "required": plan.exigida,
                 "bump": plan.salto},
        "files": [{"path": rel, "sha256": _sha(c)} for rel, c in sorted(arquivos.items())],
    }
    storage.write(f"{base}/manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    # Só depois do bundle completo: índice e yml ativo (quem lê o registro nunca vê uma versão pela metade)
    index.contract_id = index.contract_id or str(contract.get("id") or "")
    index.versions.append({"version": versao, "publishedAt": quando, "sha256": sha, "planId": plan.id})
    index.versions.sort(key=lambda v: _semver_key(v["version"]))
    ativa_antes = index.active
    index.active = index.versions[-1]["version"]
    storage.write(f"{dataset}/{key}/index.json", index.to_json())
    if index.active == versao and index.active != ativa_antes:
        for rel, conteudo in artifacts.items():
            if rel.endswith(".ingestion.yml"):
                storage.write(f"{INGESTION_DIR}/{dataset}/{rel}", conteudo)
    return Published(dataset, key, versao, sorted(arquivos) + ["manifest.json"], storage.where(base))
