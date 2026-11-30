---
name: transformacao-de-colunas
description: "Define como cada coluna é convertida da raw (texto) para o tipo final: regra por tipo, formato de data, valores em centavos, colunas que passam sem mudança e recortes de colunas de largura fixa. Use ao decidir ou revisar o campo cast de uma coluna."
---

# Conversão de colunas

A raw chega com tudo em texto. Cada `ColumnSpec` diz como a coluna vira o tipo final, pelo campo `cast`
(`pipeline/core/casting.py`).

## Valores de cast

| cast | O que faz |
|---|---|
| `default` | Regra do tipo (tabela abaixo) |
| `format` | Data ou data e hora lida com o formato de `source_format` (ex: `dd/MM/yyyy`) |
| `centavos` | Inteiro em centavos dividido por 100 e convertido para o decimal da coluna |
| `None` | Mantém o valor como veio |

## Regra por tipo (`default`)

| Tipo | Conversão |
|---|---|
| Texto | `trim` + maiúsculas |
| Números e decimais | `cast` direto |
| Data | `to_date` |
| Data e hora | limpeza do texto (`/` vira `-`, espaço entre data e hora vira `T`) + `to_timestamp` |
| Sim/não | `S`, `Y`, `1`, `true` → verdadeiro; `N`, `0`, `false` → falso; o resto fica nulo |

## Como o gerador escolhe

`agents/transform_gen.py` decide o `cast` de cada coluna:

1. Coluna criptografada na ingestão: `None` (o texto cifrado não pode mudar).
2. Coluna que o perfil da amostra marcou como centavos: `centavos`.
3. Texto com prefixo `id` ou tipo `uuid` na origem: `None` (chaves mantêm maiúsculas e minúsculas).
4. Texto com prefixo `dt`, `dh` ou `hr`: `None` (data guardada como texto não passa por maiúsculas).
5. O resto: `default`.

O arquivo `naming/<tabela>.json` pode trocar o `cast` (campo `transformation`) e o formato (`source_format`) de
qualquer coluna; o que está lá vale sobre a escolha automática.

## Recortes (`SliceSpec`)

Uma coluna de texto de largura fixa pode virar várias: `SliceSpec(parent, target, start, length, tipo, comentário)`,
com posições a partir de 1. O recorte acontece antes do `select` de conversão e recebe o mesmo `cast`.

## Cuidados

- Não use `default` em coluna criptografada.
- Não aplique maiúsculas em identificadores, e-mails ou URLs: use `None`.
- Valor em centavos sem `centavos` fica 100 vezes maior; confira na amostra.
