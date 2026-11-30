# pedido — especificação da tabela

Gerado pela Moenda. Os itens marcados com ⚠️ **A confirmar** dependem de quem conhece o dado.

## Resumo

- **Tabela:** `loja.pedido`
- **Descrição:** Pedidos feitos pelos clientes da loja
- **Origem:** `public.pedido` (postgres), lida pelo orquestrador com
  `ingestion-config/loja/pedido.ingestion.yml` e gravada na raw em JSON gzip.
- **Chave:** `id_pedido` (definida por: --merge-keys)
- **Partições:** `dt_ref_criacao`, `dt_processamento`

## Colunas

| Na raw | Na camada tratada | Tipo | Conversão | Formato | Comentário |
|---|---|---|---|---|---|
| `id` | `id_pedido` | IntegerType | default | - | Identificador do pedido |
| `customer_id` | `id_cliente` | IntegerType | default | - | Cliente que fez o pedido |
| `status` | `cd_status` | StringType | default | - | Situação do pedido (ABERTO, PAGO, CANCELADO) |
| `total_amount` | `vl_total` | DecimalType(12,2) | default | - | Valor total do pedido em reais |
| `created_at` | `dh_criacao` | TimestampType | default | - | Data e hora do pedido |
| `@timestamp` | `dh_ingestao` | TimestampType | default | - | Momento em que a linha foi lida da origem pela ingestão. |
| — | `dh_inclusao` | TimestampType | — | - | Momento em que a linha entrou na camada tratada. |
| — | `dh_alteracao` | TimestampType | — | - | Momento da última alteração da linha na camada tratada. |
| — | `dt_ref_criacao` | StringType | — | yyyyMMdd | Dia de criacao (yyyyMMdd), partição de negócio. |
| — | `dt_processamento` | StringType | — | yyyyMMdd | Dia da carga (yyyyMMdd). |

Conversões: `default` aplica a regra do tipo (texto: `trim` + maiúsculas; números: `cast`; data e hora: limpeza do
texto + `to_date`/`to_timestamp`; sim/não: `S`/`N`/`true`/`false` → booleano). `format` usa o formato da coluna.
`centavos` divide o inteiro da origem por 100. `nenhuma` mantém o valor como veio.

## Regras

- Quando a mesma chave aparece mais de uma vez na carga, fica a linha com `dh_ingestao` mais recente.

⚠️ **A confirmar:** valores aceitos por coluna, regras condicionais e colunas calculadas.

## Relações

| Coluna | Aponta para |
|---|---|
| `id_cliente` (raw: `customer_id`) | `cliente.id` |

A carga lê só esta tabela; as relações ficam registradas para quem consulta a camada tratada.

⚠️ **A confirmar:** a tabela precisa buscar colunas em tabelas de apoio (`lookups` na definição da tabela)?

## Gravação

1. Primeira carga: grava a tabela Delta inteira, particionada, com arquivos de ~128 MB (120 bytes por linha, estimado).
2. Cargas seguintes: MERGE pela chave, com `<=>` (nulo conta como valor); `dh_inclusao` não muda.
3. Gera o manifesto `symlink_format_manifest`, cria ou atualiza a tabela externa `loja.pedido` no
   catálogo e registra só as partições desta carga.
