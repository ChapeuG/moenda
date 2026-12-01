# Novidades

Todas as mudanças que importam para quem usa a Moenda ficam aqui. O formato segue o
[Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e as versões seguem o
[versionamento semântico](https://semver.org/lang/pt-BR/).

## [Não lançado]

### Adicionado

- `moenda plan`: compara o contrato com a versão anterior (Git, arquivo ou pasta) e mostra as mudanças de schema,
  qualidade, segurança, carga e origem, os artefatos afetados e a versão exigida (MAJOR, MINOR ou PATCH). Sai com
  código 1 quando a versão do arquivo não cumpre o exigido; `--json` para o CI.
- Data Contract Studio com a marca da Moenda: ícone, logo e a paleta Esmeralda.
- Drift de schema no orquestrador: antes de cada carga, compara as colunas e os tipos da origem com o contrato.
  Coluna removida ou com tipo diferente bloqueia a tabela; coluna nova só avisa (severidades ajustáveis em
  `schemaDrift`). A diferença é gravada num `drift.json` (`--drift-dir`).
- Registro de contratos: `moenda publish` grava cada versão com os artefatos gerados (contrato, `ingestion.yml`,
  transformação, `quality.yml`, `sla.yml`, `manifest.json`), numa pasta ou no S3, só com plan aprovado (`--plan-id`
  ou `--auto-approve`). Versões publicadas são imutáveis; o yml da versão ativa fica em `ingestion-config/`, para o
  orquestrador. `moenda plan --registry` compara com a versão ativa.
- `moenda plan --drift`: transforma o `drift.json` numa proposta de contrato (colunas novas para revisar, removidas
  e tipos atualizados, versão no nível exigido) e mostra o impacto. Grava a proposta só com `-o`, em outro arquivo.

Próximo marco: regras da empresa (rulebook) e `moenda validate` para o CI. Veja o [roadmap](docs/ROADMAP.md).

## [0.1.0] - 2026-11-29

Primeira versão pública.

### Gerador (`moenda`)

- Contrato ODCS a partir de uma DDL, de outro schema ou de um arquivo de dados.
- Nomenclatura das colunas padronizada por heurística ou por LLM (extra `[llm]`).
- Geração do `ingestion.yml` e do projeto de transformação em PySpark (padrão) ou Scala.
- *Data Contract Studio* (`moenda ui`): contrato → campos → validação → geração.

### Orquestrador (`moenda-ingest`)

- Ingestão JDBC de Postgres, Oracle, MySQL e SQL Server para a raw no S3, com tabela no Glue/Athena.
- Regras de qualidade `notNull`, `unique` e `rowCount` e criptografia de colunas sensíveis.

### Projeto

- Exemplo da loja que roda de ponta a ponta com Docker.
- CI com testes dos dois pacotes, do exemplo e da transformação em PySpark e Scala.
- Licença Apache 2.0.

[Não lançado]: https://github.com/ChapeuG/moenda/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/ChapeuG/moenda/releases/tag/v0.1.0
