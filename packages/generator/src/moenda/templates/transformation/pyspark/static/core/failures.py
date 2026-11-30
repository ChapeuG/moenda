"""Classifica a falha de um job para quem opera saber se vale tentar de novo e o que olhar primeiro."""

from __future__ import annotations

import traceback
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Kind:
    code: str
    retry: bool      # tentar de novo pode resolver sem mudar nada
    hint: str        # o que olhar primeiro


ACCESS = Kind("ACESSO", False, "Permissão negada: confira a role do job, a política do bucket e o segredo.")
NETWORK = Kind("REDE", True, "Falha de conexão ou tempo esgotado: tente de novo; se repetir, veja rede e endpoint.")
MISSING = Kind("NAO_ENCONTRADO", False, "Caminho, tabela ou coluna não existe: confira os argumentos e o catálogo.")
SCHEMA = Kind("ESQUEMA", False, "Coluna ou tipo diferente do esperado: compare a origem com a definição da tabela.")
CAPACITY = Kind("CAPACIDADE", True, "Memória ou disco insuficiente: aumente o cluster ou reduza o volume da carga.")
CODE = Kind("CODIGO", False, "Erro no código do job: veja o traceback.")
UNKNOWN = Kind("DESCONHECIDO", False, "Falha sem classificação: veja o traceback completo.")

# (trecho procurado no nome da exceção ou na mensagem, em minúsculas) → tipo. A primeira regra que bater vence.
RULES: list[tuple[tuple[str, ...], Kind]] = [
    (("accessdenied", "access denied", "forbidden", "403", "not authorized", "unauthorized"), ACCESS),
    (("outofmemory", "out of memory", "no space left", "container killed", "exceeding memory"), CAPACITY),
    (("timeout", "timed out", "connection refused", "connection reset", "unknownhost", "throttl", "slowdown"),
     NETWORK),
    (("filenotfound", "path does not exist", "nosuchkey", "table or view not found", "nosuchtable",
      "table_or_view_not_found"), MISSING),
    (("analysisexception", "cannot resolve", "unresolved_column", "datatype mismatch", "schema mismatch",
      "cannot cast"), SCHEMA),
    (("keyerror", "typeerror", "attributeerror", "nameerror", "valueerror", "indexerror"), CODE),
]


@dataclass(frozen=True)
class Failure:
    kind: Kind
    error: BaseException
    detail: str

    def as_message(self, context: dict[str, str]) -> dict:
        return {"tipo": self.kind.code, "tentar_de_novo": self.kind.retry, "o_que_olhar": self.kind.hint,
                "erro": f"{type(self.error).__name__}: {self.error}", "contexto": context}


def _chain(error: BaseException):
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        yield error
        error = error.__cause__ or error.__context__


def classify(error: BaseException) -> Failure:
    """Percorre a exceção e as causas dela e aplica a primeira regra que bater."""
    texts = [f"{type(e).__name__} {e}".lower() for e in _chain(error)]
    for needles, kind in RULES:
        if any(n in t for t in texts for n in needles):
            return Failure(kind, error, "".join(traceback.format_exception(error))[-4000:])
    return Failure(UNKNOWN, error, "".join(traceback.format_exception(error))[-4000:])


def guarded(work: Callable[[], None]) -> Failure | None:
    """Roda ``work`` e devolve a falha classificada (ou None se deu certo)."""
    try:
        work()
    except Exception as error:  # noqa: BLE001 — o job decide o que fazer com a falha
        return classify(error)
    return None
