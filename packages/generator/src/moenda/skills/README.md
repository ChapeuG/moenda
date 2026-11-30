# Skills do agente

O conhecimento que cada etapa da Moenda aplica, em Markdown, fora do código. Cada skill é uma pasta com um
`SKILL.md` (frontmatter `name`/`description` + texto) e, quando precisa, `references/` com documentos de apoio.

Para listar: `moenda skills`. No Studio, a barra lateral mostra as skills em "Skills do agente".

## Do schema ao job

1. **leitura-de-schema**: transforma query, Avro, JSON Schema, planilha ou parquet em DDL.
2. **nomenclatura**: dá nome e comentário às colunas.
3. **ingestao**: escreve o `ingestion.yml` que o orquestrador lê.
4. **documento-da-tabela**: a especificação de cada tabela, com o que falta confirmar.
5. **projeto-gerado**: pastas, argumentos e ordem dos passos do projeto de transformação.
6. **transformacao-de-colunas**, **tabelas-de-apoio**, **gravacao-e-catalogo**: os passos da carga.
7. **falhas**: o que o job faz quando dá errado.

## Índice

| Skill | Quando usar | Onde a Moenda aplica |
|---|---|---|
| [leitura-de-schema](leitura-de-schema/SKILL.md) | Colunas vindas de query, Avro, JSON Schema, StructType, lista ou arquivo de dados | `parsers/schema_reader.py` |
| [nomenclatura](nomenclatura/SKILL.md) | Propor ou revisar nomes e comentários de colunas | `agents/naming.py` (**prompt do LLM**), `standards/nomenclatura.py` |
| [ingestao](ingestao/SKILL.md) | Gerar ou revisar o `ingestion.yml` | `agents/input_gen.py`, `ingestion_config.py` |
| [documento-da-tabela](documento-da-tabela/SKILL.md) | Revisar ou completar `docs_sdd/<tabela>_sdd_doc.md` | `templates/transformation/sdd_doc.md.j2` |
| [projeto-gerado](projeto-gerado/SKILL.md) | Entender ou mudar o projeto de transformação | `agents/transform_gen.py`, `templates/transformation/` |
| [transformacao-de-colunas](transformacao-de-colunas/SKILL.md) | Decidir o `cast` de uma coluna | `agents/transform_gen.py`, `core/casting` |
| [tabelas-de-apoio](tabelas-de-apoio/SKILL.md) | Trazer colunas de tabelas pequenas | `core/frames` (`add_lookups`) |
| [gravacao-e-catalogo](gravacao-e-catalogo/SKILL.md) | MERGE Delta, manifesto, tabela externa e partições | `core/delta`, `core/catalog` |
| [falhas](falhas/SKILL.md) | Classificar e avisar falhas do job | `core/failures` |

`core/...` é `templates/transformation/<pyspark|scala>/static/core/` na Moenda e `pipeline/core/` no projeto
gerado.
