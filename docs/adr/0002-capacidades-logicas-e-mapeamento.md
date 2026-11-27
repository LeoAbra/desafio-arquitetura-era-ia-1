# 0002. A aplicação pede capacidades lógicas; o gateway mapeia cada uma para modelos físicos

- Status: aceita
- Data: 2026-11-27
- Nível: solução

## Contexto

Na v1 cada feature conhece o nome físico do seu modelo (`config.py:10-13`) e chama o SDK do provider (`call_openai`/`call_anthropic`). Trocar `gpt-fake-large` por outro modelo exigiu editar código e reconstruir a imagem (Dor 4: depois do `restart` a chamada ainda ia para `gpt-fake-large`, só depois do rebuild foi para `gpt-fake-mini`).

As quatro tarefas têm perfis diferentes (medidos com `scripts/compare_models.py`): `classify` e `extract` são curtas (~11 tokens de saída, ~1,1 s no large), `suggest` é longa (~600 tokens, ~16 s) e `topics` consome ~6.000 tokens de entrada por lote (~10 s). O que pode trocar de modelo, e quando, é diferente para cada uma.

## Opções consideradas

1. Um nome lógico genérico para tudo (ex.: `default-llm`).
2. Um nome lógico por tamanho (`large`, `small`).
3. Um nome lógico por capacidade de negócio, um por feature.

## Decisão

Opção 3. Quatro capacidades lógicas, cada uma declarada como constante da própria feature (`CAPABILITY` em `app/helpdesk/<feature>.py`):

| Capacidade lógica | Feature | Primário | Fallback técnico | Modelo fraco |
|---|---|---|---|---|
| `helpdesk-classify` | F1 | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | `openai/gpt-fake-mini` |
| `helpdesk-suggest` | F2 | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | `anthropic/claude-fake-mini` |
| `helpdesk-topics` | F3 | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | `anthropic/claude-fake-mini` |
| `helpdesk-extract` | F4 | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | nenhum (ADR 0004) |

No gateway (`gateway/config.yaml`), cada capacidade é um grupo de modelos (`model_name`) com até dois grupos auxiliares (`<nome>-fallback`, `<nome>-weak`) ligados por `router_settings.fallbacks`. Os primários são os mesmos da v1: os dois `large` dão a mesma saída, então a suíte de caracterização continua valendo (a v2 passou sem alteração).

Por que uma por feature: a política de fallback com modelo fraco é decidida feature a feature (F4 nunca aceita mini, F1 aceita), os timeouts dependem do tamanho da saída de cada tarefa, e trocar o modelo de uma feature não pode mudar o das outras. As opções 1 e 2 obrigariam a aplicação a escolher o tamanho, que é exatamente o detalhe que queremos fora dela.

## Consequências

- Melhor: `grep -rE "gpt-fake|claude-fake" app/` vazio; trocar o modelo de uma capacidade é editar uma linha em `gateway/config.yaml` e `docker compose restart gateway`, sem tocar no `app`.
- Pior: o nome lógico vira contrato entre aplicação e gateway; renomear exige mudar os dois lados.
- O `app` também não vê os grupos `-fallback` e `-weak`: a chave virtual dele só tem permissão para os quatro nomes principais (`gateway/keys.yaml`, `models`).

## Evidência

Troca feita e medida (README, seção Troca de modelo): primário de `helpdesk-classify` alterado para `anthropic/claude-fake-mini`, `docker compose restart gateway`; a chamada seguinte da F1 aparece em `/admin/calls` como `anthropic claude-fake-mini classify 200`, e o `StartedAt` do container `app` é o mesmo de antes (`2026-11-27T15:26:07.600Z` nos dois).
