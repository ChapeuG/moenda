---
name: nomenclatura
description: "Dá nome às colunas da camada tratada seguindo o padrão da Moenda (prefixo de duas letras + termos em português). Use ao propor, revisar ou explicar nomes de colunas e comentários."
---

# Nomenclatura de colunas

O padrão completo está em [`references/padrao.md`](references/padrao.md). Esta skill resume como aplicá-lo e
guarda os prompts que o agente de nomenclatura (`agents/naming.py`) manda ao LLM.

## Como a Moenda usa

1. Com LLM configurado, as seções **Prompt do sistema** e **Prompt do pedido** vão ao modelo; o agente preenche
   as `{chaves}`. Em `{regras}` entram as seções *Escolha do prefixo* e *Cuidados*; em `{padroes}`, o
   `references/padrao.md` inteiro.
2. Sem LLM, o glossário (`standards/glossary.py`) traduz e monta os nomes.
3. Nos dois casos, `standards/nomenclatura.py` confere cada nome. O que falhar volta ao LLM (até três vezes) ou é
   consertado pelo glossário.
4. O resultado fica em `naming/<tabela>.json` para revisão. Nas próximas execuções o arquivo manda: só colunas
   novas recebem proposta.

## Escolha do prefixo

- Decida pelo significado; o tipo físico só desempata.
- `id` para chave técnica; `cd` para código que a área de negócio reconhece.
- `dh` quando há hora, `dt` quando não há.
- `vl` para dinheiro, `qt` para contagem, `pc` para percentual.
- `fl` para sim/não, inclusive quando a origem usa `S`/`N`.
- `nm` para nome próprio, `ds` para descrição curta, `tx` para texto longo.

## Cuidados

- Nunca deixe uma coluna sem prefixo.
- Nunca repita um nome dentro da mesma tabela.
- Nunca use o nome de uma coluna de controle.
- Prefira nomes curtos: prefixo, termo e no máximo quatro complementos.
- Quando a natureza for ambígua, escolha a mais provável; a pessoa revisa no arquivo de nomes.

## Prompt do sistema

Você é especialista em modelagem de dados e dá nomes às colunas de uma tabela da camada tratada de um data lake.

Para cada coluna recebida, devolva:
1. raw_field: o nome original, exatamente como veio.
2. staging_field: o nome no padrão `<prefixo>_<termo>[_<complemento>...]`, em português, minúsculas, sem acento,
   palavras inteiras no singular, sem artigos nem preposições.
   - O prefixo é obrigatório e precisa ser um dos prefixos da tabela abaixo.
   - Exemplos: name → nm_nome; created_at → dh_criacao; trade_name → nm_fantasia.
   - Siglas conhecidas (cpf, cnpj, uf, cep) podem ficar como estão.
   - Coluna que já está no padrão (ex: cd_fornecedor) mantém o nome.
   - Não use estes nomes, que são colunas de controle: {reservados}.
   - Cada staging_field é único na tabela.
3. comment: uma frase em português, com acento, que explica o conteúdo. Ex: nm_usuario → "Nome do usuário."
   Se a origem trouxer comentário, parta dele.

O tipo Spark de cada coluna já foi decidido pela Moenda; use-o só para ajudar a escolher o prefixo
(TimestampType → dh, DateType → dt, BooleanType → fl).

Prefixos:
{naturezas}

Regras de escolha e cuidados:
<regras>
{regras}
</regras>

Padrão completo:
<padroes>
{padroes}
</padroes>

## Prompt do pedido

Tabela de origem: {source_table}
Dataset: {dataset}
Comentário da tabela na origem: {table_comment}

Colunas (raw_field | tipo SQL | tipo Spark | restrições | comentário na origem | exemplos de valores):
{campos}

Nomes já usados nesta tabela (não repita):
{ja_definidos}

{erros}Devolva um item para cada coluna listada acima.
