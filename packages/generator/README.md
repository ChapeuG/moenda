# Moenda — gerador

Gera, a partir do **data contract** de uma tabela (ou do DDL, de uma query ou de qualquer schema com nome e tipo dos
campos: Avro, JSON Schema, planilha, parquet...):

- o `ingestion.yml` usado pelo orquestrador ([`packages/orchestrator`](../orchestrator/README.md));
- o projeto de transformação `<dataset>-transformation` (raw → staging Delta), em **PySpark** (padrão) ou **Scala** (`--language scala`).

```powershell
git clone https://github.com/ChapeuG/moenda.git
cd moenda
pip install -e "packages/generator[ui]"

moenda ui                                   # interface: contrato → campos → validação → geração
moenda generate --contract actor.odcs.yaml  # ou pela linha de comando
moenda plan actor.odcs.yaml                 # o que mudou desde o último commit, e a versão exigida
```

Passo a passo completo: **[docs/MANUAL.md](../../docs/MANUAL.md)**.

O que cada etapa sabe fazer está nas **[skills do agente](src/moenda/skills/README.md)** (`src/moenda/skills/`,
um `SKILL.md` por skill; `moenda skills` lista). Nomes de coluna com LLM usam o LiteLLM pela lib `openai`
(extra `[llm]`; `moenda llm` testa a conexão). Sem o extra, os nomes saem da heurística.
