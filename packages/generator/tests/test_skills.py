"""Skills do agente: pasta src/moenda/skills, um SKILL.md por skill."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from moenda.agents.naming import naming_prompt
from moenda.skills import SKILLS_DIR, USED_BY, list_skills, load_skill


def test_every_skill_has_frontmatter_usage_and_index():
    skills = list_skills()
    index = (SKILLS_DIR / "README.md").read_text(encoding="utf-8")
    assert {s.name for s in skills} == set(USED_BY)
    for s in skills:
        assert s.name == s.path.parent.name and s.description, s.name
        assert f"]({s.name}/SKILL.md)" in index, s.name


def _forbidden_terms() -> list[str]:
    """Termos que não podem aparecer no projeto, lidos de um arquivo fora do repositório (um por linha).

    O caminho vem de $MOENDA_TERMOS_PROIBIDOS ($DATAPACTO_TERMOS_PROIBIDOS, o nome antigo, ainda vale).
    Sem ele, o teste é pulado: a lista em si não pode ser versionada.
    """
    path = os.environ.get("MOENDA_TERMOS_PROIBIDOS") or os.environ.get("DATAPACTO_TERMOS_PROIBIDOS")
    if not path or not Path(path).exists():
        pytest.skip("defina MOENDA_TERMOS_PROIBIDOS com o arquivo de termos para rodar esta checagem")
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [ln.strip() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]


def test_no_forbidden_terms_in_package():
    terms = _forbidden_terms()
    pattern = re.compile("|".join(t[3:] if t.startswith("re:") else re.escape(t) for t in terms), re.IGNORECASE)
    package = SKILLS_DIR.parent
    for f in package.rglob("*"):
        if f.is_file() and f.suffix in (".md", ".py", ".j2", ".scala") and "__pycache__" not in f.parts:
            found = pattern.search(f.read_text(encoding="utf-8"))
            assert not found, f"{f.relative_to(package)}: termo proibido"


def test_naming_prompt_comes_from_nomenclatura_skill():
    skill = load_skill("nomenclatura")
    assert skill.reference("padrao.md").exists()
    assert set(naming_prompt().input_variables) == {"reservados", "naturezas", "regras", "padroes", "source_table",
                                                  "dataset", "table_comment", "campos", "ja_definidos", "erros"}
    assert skill.section("Prompt do sistema").startswith("Você é especialista")
    assert "`dh` quando há hora" in skill.section("Escolha do prefixo")
    assert "Nunca deixe uma coluna sem prefixo." in skill.section("Cuidados")


def test_skills_point_to_existing_core_modules():
    """Os módulos citados nas skills existem nos templates das duas linguagens."""
    static = SKILLS_DIR.parent / "templates" / "transformation"
    for module in ("args", "casting", "catalog", "cloud", "delta", "failures", "frames", "spec"):
        assert (static / "pyspark" / "static" / "core" / f"{module}.py").exists(), module
        assert (static / "scala" / "static" / "core" / f"{module.capitalize()}.scala").exists(), module
