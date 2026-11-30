# Padrão de nomes da Moenda

Este é o padrão que a Moenda aplica quando dá nome às colunas da camada tratada (staging). Ele é curto de
propósito: cabe inteiro no prompt do LLM e cada regra tem uma checagem no código (`standards/nomenclatura.py`).

## 1. Formato

```text
<prefixo>_<termo>[_<complemento>...]
```

- **prefixo**: duas letras que dizem que tipo de informação a coluna guarda (tabela da seção 2). É obrigatório.
- **termo**: a coisa de que a coluna fala (`cliente`, `pedido`, `entrega`).
- **complementos**: até quatro palavras que diferenciam colunas parecidas (`dt_entrega_prevista`,
  `dt_entrega_realizada`).

Sempre em português, minúsculas, sem acento, palavras inteiras no singular, separadas por `_`. Artigos e
preposições saem (`data_de_nascimento` → `dt_nascimento`).

## 2. Prefixos

| Prefixo | Quando usar | Exemplo |
| --- | --- | --- |
| `id` | Chave técnica que identifica a linha (número sequencial, uuid) | `id_cliente` |
| `cd` | Código com significado de negócio, mesmo que numérico | `cd_status_pedido` |
| `nm` | Nome próprio de algo ou alguém | `nm_cliente` |
| `ds` | Descrição curta | `ds_motivo_cancelamento` |
| `tx` | Texto livre e longo | `tx_observacao` |
| `nu` | Número que não é quantidade nem valor (documento, telefone, sequência) | `nu_telefone` |
| `qt` | Contagem ou quantidade | `qt_item` |
| `vl` | Valor em dinheiro | `vl_total` |
| `pc` | Percentual ou taxa | `pc_desconto` |
| `fl` | Sim/não | `fl_ativo` |
| `dt` | Data sem hora | `dt_nascimento` |
| `dh` | Data com hora | `dh_pedido` |
| `hr` | Só a hora | `hr_abertura` |
| `aa` | Ano | `aa_referencia` |
| `mm` | Mês | `mm_referencia` |
| `dd` | Dia | `dd_vencimento` |
| `sg` | Sigla | `sg_uf` |

## 3. Como escolher o prefixo

1. Olhe primeiro para o significado, depois para o tipo físico. Um `INTEGER` que guarda um status é `cd`, não `nu`.
2. `id` é para chaves sem significado de negócio; se a pessoa reconhece o valor (`"ATIVO"`, `"SP"`), é `cd` ou `sg`.
3. Data e hora juntas são `dh`, mesmo que a hora venha zerada na origem.
4. Dinheiro é sempre `vl`. Percentual é `pc`, mesmo guardado como fração (0,15).
5. Nome próprio (`nm`), descrição curta (`ds`) e texto longo (`tx`) não se misturam.
6. Coluna que já chega no padrão (`nm_produto`) mantém o nome.

## 4. Colunas de controle

O projeto de transformação gerado cria estas colunas sozinho. Nenhuma coluna de negócio pode usar os mesmos nomes:

| Coluna | O que guarda |
| --- | --- |
| `dh_ingestao` | Momento em que a linha foi lida da origem pelo orquestrador |
| `dh_inclusao` | Momento em que a linha entrou na camada tratada (não muda depois) |
| `dh_alteracao` | Momento da última alteração da linha na camada tratada |
| `dt_processamento` | Dia da carga (`yyyyMMdd`), usado como partição |
| `dt_ref_<termo>` | Dia (`yyyyMMdd`) da data de negócio escolhida como partição |

## 5. Comentários

Toda coluna tem um comentário em português, com acento, que explica o conteúdo em uma frase:
`nm_cliente` → "Nome do cliente.". Se a origem já tem comentário, ele é o ponto de partida.

## 6. Tabelas

O nome da tabela na camada tratada é o nome da origem em minúsculas, sem prefixo. O banco (database) é o
dataset do contrato.
