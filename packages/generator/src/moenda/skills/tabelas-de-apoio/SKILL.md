---
name: tabelas-de-apoio
description: "Como trazer colunas de tabelas Delta pequenas (moeda, país, categoria...) para a tabela que está sendo carregada, com LookupSpec. Use ao adicionar ou revisar lookups na definição de uma tabela."
---

# Tabelas de apoio (lookups)

Uma tabela de apoio é pequena e muda pouco (lista de países, de moedas, de categorias). O job junta essas tabelas à
tabela principal com broadcast, o que evita redistribuir a tabela grande pelo cluster.

## Como declarar

Na definição da tabela (`tables/<tabela>/definition.py`):

```python
from pipeline.core.spec import LookupSpec

lookups = [
    LookupSpec(
        path="apoio/moeda",                  # relativo ao --s3_base_path
        on={"cd_moeda": "cd_moeda"},         # coluna na apoio: coluna na principal
        bring={"nm_moeda": "nm_moeda"},      # coluna na apoio: nome que ela recebe na principal
        fixed={"fl_ativo": "true"},          # filtro extra na apoio (opcional)
    ),
]
```

`how` muda o tipo do join (`left` por padrão); `enabled=False` desliga a consulta sem apagar a declaração.

## Como funciona (`frames.add_lookups`)

1. Lê da tabela de apoio só as colunas usadas (as de `bring`, `on` e `fixed`).
2. Dá a essas colunas um prefixo temporário (`lk1__`, `lk2__`...) para não colidir com a tabela principal.
3. Faz o join em broadcast e mantém as colunas da principal mais as de `bring`, já com o nome final.

## Cuidados

- Só use para tabelas que cabem na memória de cada executor (algumas dezenas de MB).
- Uma chave repetida na tabela de apoio duplica linhas da principal: garanta chave única na apoio.
- Os nomes de `bring` seguem o padrão de nomes (skill nomenclatura) e precisam de comentário em `other_comments`.
