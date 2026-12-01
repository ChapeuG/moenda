"""moenda plan — o que uma mudança no contrato faria, sem fazer nada.

Compara o contrato novo com a versão anterior e responde:
- o que mudou (schema, qualidade, segurança, carga, origem, metadados);
- quais artefatos gerados são afetados (ingestion.yml, projeto de transformação);
- qual versão a mudança exige (MAJOR, MINOR ou PATCH) e se a versão do arquivo cumpre isso.

Regra de compatibilidade, do ponto de vista de quem consome a tabela:
- MAJOR: tabela ou coluna removida, tipo alterado, chave alterada, coluna deixa de ser obrigatória,
  dataset ou partição da raw alterados;
- MINOR: tabela ou coluna nova, mudança de qualidade, segurança, carga ou mapeamento da origem;
- PATCH: só descrição, dono, tags e servidores.

O plan não grava nada. O id dele é o hash do contrato anterior e do novo: se qualquer um dos dois mudar, é outro plan.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field

from moenda.parsers.contract_parser import custom_props, load_contract

NIVEIS = ("nenhuma", "patch", "minor", "major")
INGESTAO = "ingestion.yml"
TRANSFORMACAO = "transformação"

# Propriedades da tabela que mudam a carga (customProperties) → nível exigido
CARGA = {"loadMode": "minor", "incrementalColumns": "minor", "rawPartitionColumn": "major",
         "cryptographySecretArn": "minor"}
DESCRITIVOS = ("description", "businessName", "dataGranularityDescription", "tags")


@dataclass
class Mudanca:
    """Uma diferença entre o contrato anterior e o novo."""
    area: str           # schema, qualidade, segurança, carga, origem, metadados
    tabela: str         # "" quando é do contrato inteiro
    alvo: str           # coluna, regra ou propriedade
    tipo: str           # "+" incluído, "-" removido, "~" alterado
    detalhe: str
    nivel: str          # patch, minor ou major
    artefatos: list[str] = field(default_factory=list)


@dataclass
class Plan:
    id: str
    contrato: str
    versao_anterior: str | None
    versao_nova: str
    mudancas: list[Mudanca]
    exigida: str                     # nível mínimo de versão que as mudanças pedem
    salto: str                       # o que a versão do arquivo realmente subiu
    bloqueios: list[str]
    avisos: list[str]

    @property
    def bloqueado(self) -> bool:
        return bool(self.bloqueios)

    @property
    def artefatos(self) -> list[str]:
        vistos: list[str] = []
        for m in self.mudancas:
            vistos += [a for a in m.artefatos if a not in vistos]
        return vistos

    def to_dict(self) -> dict:
        d = asdict(self)
        d.update(bloqueado=self.bloqueado, artefatos=self.artefatos)
        return d


# ---------------------------------------------------------------- versões


def _semver(texto: str | None) -> tuple[int, int, int] | None:
    m = re.match(r"^\s*v?(\d+)\.(\d+)\.(\d+)", str(texto or ""))
    return tuple(int(x) for x in m.groups()) if m else None  # type: ignore[return-value]


def salto_de_versao(anterior: str | None, nova: str | None) -> str:
    """major, minor, patch, nenhuma, desceu ou inválida."""
    a, n = _semver(anterior), _semver(nova)
    if a is None or n is None:
        return "inválida"
    if n == a:
        return "nenhuma"
    if n < a:
        return "desceu"
    if n[0] > a[0]:
        return "major"
    return "minor" if n[1] > a[1] else "patch"


def _maior(*niveis: str) -> str:
    return max(niveis, key=NIVEIS.index, default="nenhuma")


# ---------------------------------------------------------------- comparação


def _tipo(prop: dict) -> str:
    return str(prop.get("physicalType") or prop.get("logicalType") or "").strip()


def _regras(itens: list | None) -> dict[str, dict]:
    """Regras de qualidade indexadas por uma chave estável (o conteúdo, sem a descrição)."""
    saida = {}
    for q in itens or []:
        if isinstance(q, dict):
            essencial = {k: v for k, v in q.items() if k not in ("description", "name")}
            saida[json.dumps(essencial, sort_keys=True, default=str)] = q
    return saida


def _descreve_regra(q: dict) -> str:
    metrica = q.get("metric") or q.get("rule") or q.get("type") or "regra"
    limites = [f"{k} {v}" for k, v in q.items() if k.startswith("mustBe")]
    texto = f"{metrica} {', '.join(limites)}".strip()
    return f"{texto} ({q['severity']})" if q.get("severity") else texto


def _verdade(valor) -> bool:
    return valor is True or str(valor).strip().lower() in ("true", "sim", "yes", "1")


def _comparar_qualidade(tabela: str, alvo: str, antes: list | None, depois: list | None) -> list[Mudanca]:
    a, d = _regras(antes), _regras(depois)
    saida = [Mudanca("qualidade", tabela, alvo, "+", _descreve_regra(d[k]), "minor", [INGESTAO])
             for k in d if k not in a]
    saida += [Mudanca("qualidade", tabela, alvo, "-", _descreve_regra(a[k]), "minor", [INGESTAO])
              for k in a if k not in d]
    return saida


def _comparar_coluna(tabela: str, antes: dict, depois: dict) -> list[Mudanca]:
    nome = depois["name"]
    ambos = [INGESTAO, TRANSFORMACAO]
    saida: list[Mudanca] = []

    if _tipo(antes) != _tipo(depois):
        saida.append(Mudanca("schema", tabela, nome, "~", f"tipo {_tipo(antes) or '?'} → {_tipo(depois) or '?'}",
                             "major", ambos))
    if bool(antes.get("primaryKey")) != bool(depois.get("primaryKey")):
        acao = "passa a ser chave" if depois.get("primaryKey") else "deixa de ser chave"
        saida.append(Mudanca("schema", tabela, nome, "~", acao, "major", ambos))
    if bool(antes.get("required")) != bool(depois.get("required")):
        if depois.get("required"):
            saida.append(Mudanca("schema", tabela, nome, "~", "passa a ser obrigatória", "minor", [INGESTAO]))
        else:
            saida.append(Mudanca("schema", tabela, nome, "~", "deixa de ser obrigatória (pode vir nula)", "major",
                                 [INGESTAO]))
    if (antes.get("physicalName") or nome) != (depois.get("physicalName") or nome):
        saida.append(Mudanca("origem", tabela, nome, "~",
                             f"coluna na origem {antes.get('physicalName') or nome} → {depois.get('physicalName') or nome}",
                             "minor", [INGESTAO]))

    cp_a, cp_d = custom_props(antes), custom_props(depois)
    if _verdade(cp_a.get("encrypt")) != _verdade(cp_d.get("encrypt")):
        acao = "passa a ser criptografada" if _verdade(cp_d.get("encrypt")) else "deixa de ser criptografada"
        saida.append(Mudanca("segurança", tabela, nome, "~", acao, "minor", [INGESTAO]))
    if (cp_a.get("stagingName") or "") != (cp_d.get("stagingName") or ""):
        saida.append(Mudanca("schema", tabela, nome, "~",
                             f"nome na staging {cp_a.get('stagingName') or '(padrão)'} → "
                             f"{cp_d.get('stagingName') or '(padrão)'}", "major", [TRANSFORMACAO]))
    if (antes.get("classification") or "") != (depois.get("classification") or ""):
        saida.append(Mudanca("segurança", tabela, nome, "~",
                             f"classificação {antes.get('classification') or '(nenhuma)'} → "
                             f"{depois.get('classification') or '(nenhuma)'}", "minor", []))
    if any(antes.get(k) != depois.get(k) for k in DESCRITIVOS):
        saida.append(Mudanca("metadados", tabela, nome, "~", "descrição", "patch", []))

    saida += _comparar_qualidade(tabela, nome, antes.get("quality"), depois.get("quality"))
    return saida


def _comparar_tabela(antes: dict, depois: dict) -> list[Mudanca]:
    nome = depois["name"]
    ambos = [INGESTAO, TRANSFORMACAO]
    saida: list[Mudanca] = []

    if (antes.get("physicalName") or nome) != (depois.get("physicalName") or nome):
        saida.append(Mudanca("origem", nome, "tabela", "~",
                             f"tabela na origem {antes.get('physicalName')} → {depois.get('physicalName')}",
                             "minor", [INGESTAO]))

    cols_a = {p["name"]: p for p in antes.get("properties") or []}
    cols_d = {p["name"]: p for p in depois.get("properties") or []}
    for col, prop in cols_d.items():
        if col not in cols_a:
            extra = " obrigatória" if prop.get("required") else ""
            saida.append(Mudanca("schema", nome, col, "+", f"{_tipo(prop) or 'sem tipo'}{extra}", "minor", ambos))
            if _verdade(custom_props(prop).get("encrypt")):
                saida.append(Mudanca("segurança", nome, col, "+", "criptografada", "minor", [INGESTAO]))
            if prop.get("classification"):
                saida.append(Mudanca("segurança", nome, col, "+", f"classificação {prop['classification']}",
                                     "minor", []))
            saida += _comparar_qualidade(nome, col, None, prop.get("quality"))
    for col, prop in cols_a.items():
        if col not in cols_d:
            saida.append(Mudanca("schema", nome, col, "-", f"{_tipo(prop) or 'sem tipo'} removida", "major", ambos))
    for col in [c for c in cols_d if c in cols_a]:
        saida += _comparar_coluna(nome, cols_a[col], cols_d[col])

    cp_a, cp_d = custom_props(antes), custom_props(depois)
    for chave, nivel in CARGA.items():
        if cp_a.get(chave) != cp_d.get(chave):
            artefatos = ambos if chave == "loadMode" else [INGESTAO]
            saida.append(Mudanca("carga", nome, chave, "~", f"{cp_a.get(chave)} → {cp_d.get(chave)}", nivel,
                                 artefatos))
    if any(antes.get(k) != depois.get(k) for k in DESCRITIVOS):
        saida.append(Mudanca("metadados", nome, "tabela", "~", "descrição", "patch", []))

    saida += _comparar_qualidade(nome, "tabela", antes.get("quality"), depois.get("quality"))
    return saida


def _sem_segredo(servidor: dict) -> dict:
    return {k: v for k, v in servidor.items() if k not in ("password", "user", "username")}


def _comparar_contrato(antes: dict, depois: dict) -> list[Mudanca]:
    saida: list[Mudanca] = []
    if (antes.get("dataProduct") or "") != (depois.get("dataProduct") or ""):
        saida.append(Mudanca("carga", "", "dataProduct", "~",
                             f"dataset {antes.get('dataProduct')} → {depois.get('dataProduct')} (muda o destino)",
                             "major", [INGESTAO, TRANSFORMACAO]))

    lang_a = custom_props(antes).get("transformationLanguage") or "pyspark"
    lang_d = custom_props(depois).get("transformationLanguage") or "pyspark"
    if lang_a != lang_d:
        saida.append(Mudanca("carga", "", "transformationLanguage", "~", f"{lang_a} → {lang_d}", "minor",
                             [TRANSFORMACAO]))

    serv_a = {s.get("server") or s.get("environment"): _sem_segredo(s) for s in antes.get("servers") or []}
    serv_d = {s.get("server") or s.get("environment"): _sem_segredo(s) for s in depois.get("servers") or []}
    for nome in sorted(serv_d.keys() - serv_a.keys(), key=str):
        saida.append(Mudanca("origem", "", f"servidor {nome}", "+", serv_d[nome].get("environment") or "", "patch",
                             [INGESTAO]))
    for nome in sorted(serv_a.keys() - serv_d.keys(), key=str):
        saida.append(Mudanca("origem", "", f"servidor {nome}", "-", serv_a[nome].get("environment") or "", "patch",
                             [INGESTAO]))
    for nome in sorted(serv_a.keys() & serv_d.keys(), key=str):
        if serv_a[nome] != serv_d[nome]:
            campos = sorted(k for k in serv_a[nome].keys() | serv_d[nome].keys()
                            if serv_a[nome].get(k) != serv_d[nome].get(k))
            saida.append(Mudanca("origem", "", f"servidor {nome}", "~", ", ".join(campos), "patch", [INGESTAO]))

    if any(antes.get(k) != depois.get(k) for k in ("description", "team", "tags", "domain", "name")):
        saida.append(Mudanca("metadados", "", "contrato", "~", "descrição, dono, tags ou domínio", "patch", []))

    tabs_a = {t["name"]: t for t in antes.get("schema") or []}
    tabs_d = {t["name"]: t for t in depois.get("schema") or []}
    for nome in [n for n in tabs_d if n not in tabs_a]:
        saida.append(Mudanca("schema", nome, "tabela", "+", f"{len(tabs_d[nome].get('properties') or [])} colunas",
                             "minor", [INGESTAO, TRANSFORMACAO]))
    for nome in [n for n in tabs_a if n not in tabs_d]:
        saida.append(Mudanca("schema", nome, "tabela", "-", "tabela removida", "major", [INGESTAO, TRANSFORMACAO]))
    for nome in [n for n in tabs_d if n in tabs_a]:
        saida += _comparar_tabela(tabs_a[nome], tabs_d[nome])
    return saida


# ---------------------------------------------------------------- plan


def plan_id(texto_anterior: str | None, texto_novo: str) -> str:
    h = hashlib.sha256()
    h.update((texto_anterior or "").encode("utf-8"))
    h.update(b"\0")
    h.update(texto_novo.encode("utf-8"))
    return h.hexdigest()[:12]


def criar_plan(texto_novo: str, texto_anterior: str | None = None) -> Plan:
    """Compara o contrato novo com o anterior (None = contrato novo). Erros de leitura viram ValueError."""
    novo = load_contract(texto_novo)
    nome = str(novo.get("name") or novo.get("id") or novo["schema"][0]["name"])
    versao_nova = str(novo.get("version") or "")
    avisos: list[str] = []
    bloqueios: list[str] = []

    if texto_anterior is None:
        mudancas = [Mudanca("schema", t["name"], "tabela", "+", f"{len(t.get('properties') or [])} colunas",
                            "minor", [INGESTAO, TRANSFORMACAO]) for t in novo["schema"]]
        if _semver(versao_nova) is None:
            bloqueios.append(f"versão '{versao_nova}' não segue MAJOR.MINOR.PATCH")
        return Plan(plan_id(None, texto_novo), nome, None, versao_nova, mudancas, "nenhuma", "contrato novo",
                    bloqueios, ["sem versão anterior: o contrato inteiro é novo"])

    try:
        anterior = load_contract(texto_anterior)
    except ValueError as e:
        raise ValueError(f"versão anterior ilegível: {e}") from None
    versao_anterior = str(anterior.get("version") or "")
    if anterior.get("id") and novo.get("id") and anterior["id"] != novo["id"]:
        avisos.append(f"o id mudou ({anterior['id']} → {novo['id']}): confira se é o mesmo contrato")

    mudancas = _comparar_contrato(anterior, novo)
    exigida = _maior(*(m.nivel for m in mudancas))
    salto = salto_de_versao(versao_anterior, versao_nova)

    if salto == "inválida":
        bloqueios.append(f"versão '{versao_anterior}' → '{versao_nova}': use MAJOR.MINOR.PATCH")
    elif salto == "desceu":
        bloqueios.append(f"a versão desceu ({versao_anterior} → {versao_nova})")
    elif mudancas and NIVEIS.index(salto) < NIVEIS.index(exigida):
        sugerida = _proxima(versao_anterior, exigida)
        bloqueios.append(f"a mudança exige versão {exigida.upper()} ({sugerida}); o arquivo diz {versao_nova}")
    elif not mudancas and salto != "nenhuma":
        avisos.append(f"a versão subiu ({versao_anterior} → {versao_nova}) sem mudança no contrato")

    return Plan(plan_id(texto_anterior, texto_novo), nome, versao_anterior, versao_nova, mudancas, exigida, salto,
                bloqueios, avisos)


def _proxima(versao: str, nivel: str) -> str:
    v = _semver(versao)
    if v is None:
        return "?"
    major, minor, patch = v
    if nivel == "major":
        return f"{major + 1}.0.0"
    if nivel == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


# ---------------------------------------------------------------- drift → proposta de contrato

DRIFT_API_VERSION = "moenda/drift/v1"

# Tipo do Spark lido na origem (simpleString) → logicalType do ODCS
def _logical_do_spark(tipo: str) -> str:
    t = tipo.strip().lower()
    if t in {"tinyint", "smallint", "int", "integer", "bigint", "byte", "short", "long"}:
        return "integer"
    m = re.fullmatch(r"decimal\((\d+),\s*(\d+)\)", t)
    if m:
        return "integer" if int(m.group(2)) == 0 else "number"
    if t in ("float", "double", "real", "decimal"):
        return "number"
    if t == "boolean":
        return "boolean"
    if t == "date":
        return "date"
    if t.startswith("timestamp"):
        return "timestamp"
    return "string"


def ler_drift(texto: str) -> dict:
    """Valida o drift.json gravado pelo orquestrador."""
    try:
        doc = json.loads(texto)
    except json.JSONDecodeError as e:
        raise ValueError(f"drift.json inválido: {e}") from None
    if not isinstance(doc, dict) or doc.get("apiVersion") != DRIFT_API_VERSION:
        raise ValueError(f"drift.json precisa ter apiVersion {DRIFT_API_VERSION}")
    if not doc.get("table"):
        raise ValueError("drift.json sem 'table'")
    return doc


def propor_do_drift(texto_contrato: str, drift: dict) -> tuple[str, list[str]]:
    """Contrato atualizado para bater com a origem observada → (YAML da proposta, avisos).

    Colunas novas entram com o tipo observado e uma descrição pedindo revisão; colunas removidas saem; tipos
    diferentes são atualizados. A versão sobe o que a mudança exige. Nada é gravado aqui.
    """
    import copy

    import yaml

    original = load_contract(texto_contrato)
    proposta = copy.deepcopy(original)
    avisos: list[str] = []

    contrato_drift = (drift.get("contract") or {}).get("id")
    if contrato_drift and original.get("id") and contrato_drift != original["id"]:
        avisos.append(f"o drift.json é do contrato {contrato_drift}, e este é {original['id']}: confira o arquivo")
    if (drift.get("contract") or {}).get("version") not in (None, "", original.get("version")):
        avisos.append(f"o drift foi detectado na versão {drift['contract']['version']}; "
                      f"este contrato está na {original.get('version')}")

    tabela = next((t for t in proposta["schema"] if t["name"].lower() == str(drift["table"]).lower()), None)
    if tabela is None:
        raise ValueError(f"o contrato não tem a tabela '{drift['table']}' do drift.json")

    def na_origem(prop: dict) -> str:
        return str(prop.get("physicalName") or prop["name"]).lower()

    quando = drift.get("detectedAt") or "?"
    removidas = {str(c["name"]).lower() for c in drift.get("removed") or []}
    if removidas:
        no_contrato = {na_origem(p) for p in tabela["properties"]}
        avisos += [f"a coluna removida {c} já não está no contrato" for c in sorted(removidas - no_contrato)]
        tabela["properties"] = [p for p in tabela["properties"] if na_origem(p) not in removidas]

    alteradas = {str(c["name"]).lower(): c for c in drift.get("typeChanged") or []}
    for prop in tabela["properties"]:
        mudanca = alteradas.get(na_origem(prop))
        if mudanca:
            prop.pop("physicalType", None)
            prop["logicalType"] = _logical_do_spark(str(mudanca["observedType"]))
            nota = (f"Tipo na origem mudou de {mudanca.get('expectedType')} para {mudanca['observedType']} "
                    f"(detectado em {quando}). Revise o tipo.")
            prop["description"] = f"{prop['description']} {nota}" if prop.get("description") else nota

    existentes = {na_origem(p) for p in tabela["properties"]} | {p["name"].lower() for p in tabela["properties"]}
    for col in drift.get("added") or []:
        nome = str(col["name"]).lower()
        if nome in existentes:
            continue
        tabela["properties"].append({
            "name": nome,
            "logicalType": _logical_do_spark(str(col.get("observedType", "string"))),
            "description": (f"Coluna nova na origem (tipo {col.get('observedType')}, detectada em {quando}). "
                            f"Revise o tipo, a descrição e a classificação."),
        })

    def dump(c: dict) -> str:
        return yaml.safe_dump(c, sort_keys=False, allow_unicode=True, width=120)

    if not tabela["properties"]:
        raise ValueError(f"a tabela {tabela['name']} ficaria sem colunas: a origem mudou demais para propor")

    # A versão sobe o que a mudança exige
    previa = criar_plan(dump(proposta), texto_contrato)
    if previa.exigida != "nenhuma":
        proposta["version"] = _proxima(str(original.get("version") or "0.0.0"), previa.exigida)
    return dump(proposta), avisos
