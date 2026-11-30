---
name: falhas
description: "Como o job gerado classifica uma falha (acesso, rede, não encontrado, esquema, capacidade, código), decide se vale tentar de novo e avisa uma fila SQS. Use ao investigar um job que falhou ou ao mudar as regras de classificação."
---

# Falhas do job

`pipeline/core/failures.py` (e `Failures.scala`) olha a exceção e as causas dela e devolve um tipo, se vale tentar
de novo e o que olhar primeiro.

## Tipos

| Tipo | Tentar de novo | Exemplos de sinal |
|---|---|---|
| `ACESSO` | não | `AccessDenied`, `403`, `not authorized` |
| `CAPACIDADE` | sim | `OutOfMemory`, `no space left`, contêiner encerrado por memória |
| `REDE` | sim | tempo esgotado, conexão recusada, `SlowDown` do S3 |
| `NAO_ENCONTRADO` | não | caminho ou tabela que não existe |
| `ESQUEMA` | não | coluna que não resolve, tipo incompatível |
| `CODIGO` | não | `KeyError`, `TypeError`, `NullPointerException` |
| `DESCONHECIDO` | não | nada acima bateu |

As regras ficam numa lista (`RULES`): trechos procurados no nome da exceção e na mensagem, em minúsculas. A primeira
regra que bater vence; por isso as mais específicas vêm antes.

## O que o job faz com a falha

1. Escreve no stderr o tipo, a dica e o final do traceback.
2. Se recebeu `--sqs_arn`, publica na fila um JSON com `tipo`, `tentar_de_novo`, `o_que_olhar`, `erro` e o
   contexto (`table_name`, `data_source`, `output_uri`).
3. Relança a exceção original, para o orquestrador do cluster marcar o passo como falho.

## Cuidados

- Não engula a exceção: o job precisa terminar com erro.
- Ao incluir uma regra, prefira um trecho que só aparece naquele tipo de falha; trechos genéricos ("error")
  classificam tudo errado.
- `tentar_de_novo` é uma sugestão para quem opera (ou para um retry automático); não é garantia.
