---
name: documento-da-tabela
description: "Descreve o documento de especificação que a Moenda gera para cada tabela (docs_sdd/<tabela>_sdd_doc.md): o que entra em cada parte e o que fica marcado para alguém confirmar. Use ao revisar ou completar esse documento."
---

# Documento da tabela

Para cada tabela a Moenda escreve `docs_sdd/<tabela>_sdd_doc.md` a partir do contrato (ou do DDL) e da
nomenclatura revisada. O modelo está em `templates/transformation/sdd_doc.md.j2`.

## Partes

1. **Resumo**: nome no catálogo, descrição, origem (tabela e banco), chave e partições.
2. **Colunas**: nome na raw, nome na camada tratada, tipo, conversão, formato e comentário de cada coluna,
   incluindo as colunas de controle e as partições.
3. **Regras**: colunas criptografadas, colunas em centavos e o critério da linha que fica em chaves repetidas.
4. **Relações**: chaves estrangeiras declaradas no contrato.
5. **Gravação**: carga inicial, MERGE, manifesto e catálogo.

## O que fica para confirmar

O gerador marca com ⚠️ **A confirmar** o que ele decidiu sozinho ou não tem como saber:

- chave escolhida pela primeira coluna obrigatória (sem PK e sem `--merge-keys`);
- partição de negócio escolhida pelo nome da coluna (sem `--partition-col` nem `rawPartitionColumn`);
- tabela sem coluna de data (só a partição do dia da carga);
- valores aceitos, regras condicionais, colunas calculadas e tabelas de apoio.

## Cuidados

- O documento é gerado: corrija a origem (contrato, `naming/<tabela>.json` ou argumentos) e gere de novo.
- Não invente regras que ninguém declarou: deixe a marca ⚠️ até alguém confirmar.
