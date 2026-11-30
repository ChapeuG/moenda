"""Skills do agente — o conhecimento que cada etapa aplica, em Markdown, fora do código.

Cada skill é uma pasta com um SKILL.md (frontmatter name/description + corpo) e, quando útil, references/
(documentos de apoio). O índice está em README.md, nesta pasta.

As seções "## ..." do corpo podem ser lidas pelo código: a skill nomenclatura guarda ali o prompt do LLM.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

SKILLS_DIR = Path(__file__).parent

# Onde cada skill é aplicada na Moenda
USED_BY: dict[str, str] = {
    "leitura-de-schema": "parsers/schema_reader.py",
    "nomenclatura": "agents/naming.py (prompt do LLM) e standards/nomenclatura.py",
    "ingestao": "agents/input_gen.py e ingestion_config.py",
    "documento-da-tabela": "templates/transformation/sdd_doc.md.j2",
    "projeto-gerado": "agents/transform_gen.py e templates/transformation/",
    "transformacao-de-colunas": "agents/transform_gen.py e static/core/casting",
    "tabelas-de-apoio": "static/core/frames (add_lookups)",
    "gravacao-e-catalogo": "static/core/delta e static/core/catalog",
    "falhas": "static/core/failures",
}

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    path: Path
    body: str
    sections: dict[str, str] = field(default_factory=dict)

    @property
    def used_by(self) -> str:
        return USED_BY.get(self.name, "")

    def section(self, title: str) -> str:
        try:
            return self.sections[title]
        except KeyError:
            raise KeyError(f"Skill {self.name}: seção '## {title}' não encontrada em {self.path}") from None

    def reference(self, filename: str) -> Path:
        return self.path.parent / "references" / filename


def _sections(body: str) -> dict[str, str]:
    """'## Título' → texto até o próximo '## ' fora de bloco de código (sem as linhas em branco das pontas)."""
    sections: dict[str, str] = {}
    title, lines, fenced = None, [], False
    for line in body.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        m = None if fenced else re.match(r"^## +(.+?)\s*$", line)
        if m:
            if title is not None:
                sections[title] = "\n".join(lines).strip("\n")
            title, lines = m.group(1).strip(), []
        elif title is not None:
            lines.append(line)
    if title is not None:
        sections[title] = "\n".join(lines).strip("\n")
    return sections


def _parse(path: Path) -> Skill:
    text = path.read_text(encoding="utf-8")
    m = _FRONTMATTER_RE.match(text)
    if not m:
        raise ValueError(f"{path}: SKILL.md sem frontmatter (--- name/description ---)")
    meta = yaml.safe_load(m.group(1)) or {}
    body = text[m.end():]
    return Skill(name=str(meta.get("name") or path.parent.name), description=str(meta.get("description", "")).strip(),
                 path=path, body=body, sections=_sections(body))


@lru_cache(maxsize=None)
def load_skill(name: str) -> Skill:
    path = SKILLS_DIR / name / "SKILL.md"
    if not path.exists():
        raise FileNotFoundError(f"Skill '{name}' não existe ({path})")
    return _parse(path)


def list_skills() -> list[Skill]:
    return [_parse(p) for p in sorted(SKILLS_DIR.glob("*/SKILL.md"))]
