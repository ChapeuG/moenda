<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/brand/moenda-logo-horizontal-dark.svg">
    <img src="docs/assets/brand/moenda-logo-horizontal-light.svg" alt="Moenda" width="340">
  </picture>
</p>

<h3 align="center">Um data contract entra; a pipeline, a qualidade e o catálogo saem prontos.</h3>

<p align="center">
  <a href="https://github.com/ChapeuG/moenda/actions/workflows/ci.yml"><img src="https://github.com/ChapeuG/moenda/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licen%C3%A7a-Apache%202.0-0B1F24" alt="Licença Apache 2.0"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-239984" alt="Python 3.10+">
  <a href="https://bitol-io.github.io/open-data-contract-standard"><img src="https://img.shields.io/badge/contrato-ODCS-4ED8B5" alt="ODCS"></a>
  <img src="https://img.shields.io/badge/status-beta-4B6358" alt="Status: beta">
</p>

<p align="center">
  <a href="#começo-rápido">Começo rápido</a> ·
  <a href="docs/MANUAL.md">Manual</a> ·
  <a href="docs/VISAO.md">Visão</a> ·
  <a href="docs/ROADMAP.md">Roadmap</a> ·
  <a href="CHANGELOG.md">Novidades</a> ·
  <a href="CONTRIBUTING.md">Contribuir</a>
</p>

---

Você descreve a tabela uma vez, num data contract no padrão aberto [ODCS](https://bitol-io.github.io/open-data-contract-standard).
A Moenda valida o contrato contra as regras de modelagem da empresa, gera a ingestão e a transformação e
(em construção) publica o mesmo contrato nas ferramentas de monitoria e de catálogo.

```
contracts/<dataset>/<tabela>.odcs.yaml
        │  moenda generate  (ou a interface: moenda ui)
        ▼
ingestion.yml ──▶ orquestrador (JDBC → raw no S3 + Glue/Athena)
transformação ──▶ projeto PySpark ou Scala (raw → staging Delta)
```

## Por que a Moenda

| Hoje | Com a Moenda |
|---|---|
| Cada pipeline nova é copiada de outra, com ajustes à mão | A pipeline sai do contrato, igual para todas as tabelas |
| O padrão de nomes e tipos vive num PDF que ninguém confere | O contrato é validado contra as regras, antes de virar código |
| Dado quebrado aparece no dashboard do consumidor | As regras de qualidade do contrato rodam a cada carga |
| Nome, dono e SLA digitados em cinco ferramentas | Um contrato só, publicado onde a empresa já trabalha |

## Destaques

- **Data Contract Studio**: interface para sair de uma DDL ou de um arquivo e chegar a um contrato ODCS revisado.
- **Nomenclatura padronizada**: nomes de coluna propostos e conferidos por heurística ou por LLM (opcional).
- **Pipeline gerada**: `ingestion.yml` para o orquestrador e projeto de transformação em PySpark ou Scala.
- **Plan antes de mudar**: `moenda plan` mostra o que uma versão nova do contrato muda, os artefatos afetados e
  se a versão subiu o suficiente; no CI, bloqueia a mudança que quebra quem consome.
- **Qualidade e privacidade na carga**: regras `notNull`, `unique` e `rowCount` e criptografia de colunas sensíveis.
- **Padrão aberto**: o contrato continua ODCS puro, compatível com o [`datacontract-cli`](https://github.com/datacontract/datacontract-cli).

## Começo rápido

Do DDL à raw, com o [exemplo da loja](examples/README.md) (precisa de Python 3.10+ e Docker):

```bash
git clone https://github.com/ChapeuG/moenda.git && cd moenda

pip install -e packages/generator
moenda generate --contract examples/loja/contracts/loja --output-dir examples/loja/saida \
    --naming-dir examples/loja/saida/naming
docker compose -f examples/loja/demo/docker-compose.yml run --rm ingestao
```

O `generate` cria o `ingestion.yml` de cada tabela e o projeto PySpark de transformação. O `docker compose` sobe um
Postgres com dados e roda o orquestrador num Spark local: as duas tabelas chegam em `examples/loja/demo/raw/`, com
o CPF criptografado e as regras de qualidade do contrato aplicadas.

Para os seus contratos, use a interface ou a linha de comando:

```bash
pip install -e "packages/generator[ui]"
moenda ui                                                     # contrato → campos → validação → geração
moenda generate --contract contracts/<dataset>/<tabela>.odcs.yaml
moenda plan contracts/<dataset>                               # o que mudou desde o último commit
moenda publish contracts/<dataset> --registry <pasta ou s3://>  # grava a versão aprovada no registro
```

### Extras da instalação

A instalação básica gera tudo sem LLM. O resto é opcional:

| Extra | Para quê |
|---|---|
| `[llm]` | Nomes das colunas sugeridos por LLM (LiteLLM, OpenAI ou outro provedor do LangChain) |
| `[amostra]` | Amostra de dados (`--sample`) e arquivos de dados como entrada (`.parquet`, CSV de dados) |
| `[ui]` | A interface *Data Contract Studio* |
| `[all]` | Todos os anteriores |

## Funciona com a sua stack?

A Moenda tem duas partes, e só a segunda depende da arquitetura:

| Parte | Serve para | Exige |
|---|---|---|
| **Contrato e validação** | Escrever o contrato ODCS a partir de uma DDL ou de outro schema, padronizar os nomes das colunas e conferir nomenclatura e tipagem | Nada além do Python. O comando `moenda validate`, para rodar no CI de quem usa, é o próximo marco do [roadmap](docs/ROADMAP.md). |
| **Pipeline (runtime de referência)** | Gerar e rodar a ingestão e a transformação | Origem JDBC (Postgres, Oracle, MySQL, SQL Server), raw em JSON no S3, staging em Delta, Spark (EMR) e Glue |

Quem tem outra arquitetura aproveita a primeira parte e ignora a segunda.

## Para onde vamos

| Marco | Entrega | Situação |
|---|---|---|
| M0 | Pronto para abrir: licença, exemplo que roda de ponta a ponta, nome e dependências | ✅ Feito |
| M1 | Regras da empresa (rulebook) e `moenda validate` no CI | Em andamento: drift de schema pronto |
| M2 | `moenda plan` (o impacto de cada mudança antes de aplicar), registro e versões | Em andamento: plan e registro prontos; falta a promoção entre ambientes |
| M3 | Eventos de carga, SLA e drift de schema virando proposta de contrato | Em andamento: drift virando proposta pronto |
| M4 | Página de catálogo e saúde das tabelas | Planejado |
| M5 | Publicadores AWS (CloudWatch, Glue) | Planejado |
| M6 | Outras ferramentas e comunidade | Planejado |

O detalhe de cada marco está no [roadmap](docs/ROADMAP.md); o porquê, na [visão](docs/VISAO.md).

## O que tem neste repositório

| Pasta | O que é |
|---|---|
| [`packages/generator`](packages/generator/README.md) | **Gerador** (`moenda`): CLI e interface *Data Contract Studio*. Contrato → `ingestion.yml` + projeto de transformação. |
| [`packages/orchestrator`](packages/orchestrator/README.md) | **Orquestrador** (PySpark): lê o `ingestion.yml`, conecta na origem, roda as regras de qualidade, criptografa colunas sensíveis e grava na raw. |
| [`contracts/`](contracts/template.odcs.yaml) | Template do data contract, com cada campo explicado. |
| [`examples/`](examples/README.md) | Exemplo completo: DDL, contratos, arquivos gerados e a demonstração com Docker. |
| [`docs/`](docs/MANUAL.md) | [Manual](docs/MANUAL.md), [visão](docs/VISAO.md) e [roadmap](docs/ROADMAP.md). |

Os dois pacotes são instalados separadamente: o orquestrador roda no cluster Spark (EMR) e não precisa das
dependências do gerador.

## Comunidade

- **Achou um defeito ou tem uma ideia?** Abra uma [issue](https://github.com/ChapeuG/moenda/issues/new/choose).
- **Quer contribuir?** Comece pelo [guia de contribuição](CONTRIBUTING.md) e pelo [código de conduta](CODE_OF_CONDUCT.md).
- **Encontrou uma falha de segurança?** Não abra issue pública: siga a [política de segurança](SECURITY.md).

## Licença

[Apache 2.0](LICENSE), a mesma do ODCS.
