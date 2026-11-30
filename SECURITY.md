# Política de segurança

## Versões com correção

| Versão | Recebe correções de segurança |
|---|---|
| 0.1.x | ✅ |

## Como avisar sobre uma falha

**Não abra uma issue pública.** Use o
[aviso privado de vulnerabilidade do GitHub](https://github.com/ChapeuG/moenda/security/advisories/new): ele chega só
aos mantenedores.

Conte o que for possível:

- o pacote afetado (gerador, orquestrador ou Studio) e a versão;
- como reproduzir, com um contrato ou uma DDL mínima e fictícia;
- o impacto que você enxerga (vazamento de credencial, execução de código, dado sensível sem criptografia...).

## O que esperar

- Confirmação de recebimento em até 3 dias úteis.
- Uma avaliação inicial em até 10 dias úteis.
- A correção publicada numa versão nova, com crédito a quem avisou (se a pessoa quiser).

## O que conta como falha

A Moenda lida com credenciais de banco de dados e com colunas sensíveis. Interessam em especial:

- senha ou segredo que aparece em log, no `ingestion.yml` ou no projeto gerado;
- coluna marcada para criptografia que chega à raw em texto aberto;
- contrato ou DDL que, ao ser lido, executa código ou comandos.
