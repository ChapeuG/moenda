# cliente — especificação da tabela

Gerado pela Moenda. Os itens marcados com ⚠️ **A confirmar** dependem de quem conhece o dado.

## Resumo

- **Tabela:** `loja.cliente`
- **Descrição:** Clientes cadastrados na loja
- **Origem:** `public.cliente` (postgres), lida pelo orquestrador com
  `ingestion-config/loja/cliente.ingestion.yml` e gravada na raw em JSON gzip.
- **Chave:** `id_cliente` (definida por: --merge-keys)
- **Partições:** `dt_ref_criacao`, `dt_processamento`

## Colunas

| Na raw | Na camada tratada | Tipo | Conversão | Formato | Comentário |
|---|---|---|---|---|---|
| `id` | `id_cliente` | IntegerType | default | - | Identificador do cliente |
| `name` | `nm_nome` | StringType | default | - | Nome completo do cliente |
| `email` | `ds_email` | StringType | default | - | E-mail de contato do cliente |
| `document` | `nu_documento` | StringType | nenhuma | - | CPF do cliente (chega criptografada da ingestão) |
| `city` | `ds_cidade` | StringType | default | - | Cidade do cliente |
| `created_at` | `dh_criacao` | TimestampType | default | - | Data e hora do cadastro |
| `@timestamp` | `dh_ingestao` | TimestampType | default | - | Momento em que a linha foi lida da origem pela ingestão. |
| — | `dh_inclusao` | TimestampType | — | - | Momento em que a linha entrou na camada tratada. |
| — | `dh_alteracao` | TimestampType | — | - | Momento da última alteração da linha na camada tratada. |
| — | `dt_ref_criacao` | StringType | — | yyyyMMdd | Dia de criacao (yyyyMMdd), partição de negócio. |
| — | `dt_processamento` | StringType | — | yyyyMMdd | Dia da carga (yyyyMMdd). |

Conversões: `default` aplica a regra do tipo (texto: `trim` + maiúsculas; números: `cast`; data e hora: limpeza do
texto + `to_date`/`to_timestamp`; sim/não: `S`/`N`/`true`/`false` → booleano). `format` usa o formato da coluna.
`centavos` divide o inteiro da origem por 100. `nenhuma` mantém o valor como veio.

## Regras

- Chegam criptografadas e não são convertidas: `nu_documento`.
- Quando a mesma chave aparece mais de uma vez na carga, fica a linha com `dh_ingestao` mais recente.

⚠️ **A confirmar:** valores aceitos por coluna, regras condicionais e colunas calculadas.

## Relações

Nenhuma relação declarada no contrato.

⚠️ **A confirmar:** a tabela precisa buscar colunas em tabelas de apoio (`lookups` na definição da tabela)?

## Gravação

1. Primeira carga: grava a tabela Delta inteira, particionada, com arquivos de ~128 MB (196 bytes por linha, estimado).
2. Cargas seguintes: MERGE pela chave, com `<=>` (nulo conta como valor); `dh_inclusao` não muda.
3. Gera o manifesto `symlink_format_manifest`, cria ou atualiza a tabela externa `loja.cliente` no
   catálogo e registra só as partições desta carga.
