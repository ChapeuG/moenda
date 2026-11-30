"""Leitura dos argumentos do job (``--nome valor``, em qualquer ordem)."""

from __future__ import annotations

REQUIRED = ("table_name", "data_source", "output_uri")


def read_args(argv: list[str]) -> dict[str, str]:
    """``["--a", "1", "--b", "2"]`` → ``{"a": "1", "b": "2"}``. Itens sem ``--`` na frente são ignorados."""
    pairs: dict[str, str] = {}
    it = iter(argv)
    for item in it:
        if item.startswith("--"):
            pairs[item[2:]] = next(it, "")
    return pairs


def require(params: dict[str, str], *names: str) -> None:
    missing = [n for n in (names or REQUIRED) if not params.get(n)]
    if missing:
        raise ValueError("Argumentos obrigatórios ausentes: " + ", ".join(f"--{n}" for n in missing))
