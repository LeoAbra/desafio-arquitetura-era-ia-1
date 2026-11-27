# 0005. Concentrar retry e backoff no gateway, com timeout explícito por destino e um teto na aplicação

- Status: aceita
- Data: 2026-11-27
- Nível: software

## Contexto

Os SDKs usados na v1 (`openai 3.19.0`, `anthropic 1.8.0`) têm por padrão `timeout` de 600 s e 2 retries (medido no container). Contra os 30 s da borda, isso significa: com o provider travado, a requisição termina em `504` da borda enquanto a aplicação ainda espera até 600 s, e depois repete mais duas vezes (Dor 3). Retry configurado em mais de um lugar se multiplica: 3 tentativas no SDK × 3 no gateway = 9 chamadas por destino, visíveis no `/admin/calls`.

Requisitos: timeout explícito, retry limitado e com backoff para falhas transitórias, número máximo de tentativas por destino declarado, nenhuma feature síncrona pendurada (resposta em até 15 s com o provider travado) e nenhuma tarefa da F3 presa em `running` (chega a `failed` em até 60 s).

## Opções consideradas

1. Retry e timeout na aplicação (SDK ou código próprio).
2. Retry, backoff e timeout por destino no gateway; a aplicação sem retry, só com um teto de espera.
3. Retry nos dois lugares.

## Decisão

Opção 2.

No gateway (`gateway/config.yaml`):

- `num_retries: 2` com `retry_policy`: `InternalServerError`, `ServiceUnavailable` e `RateLimit` repetem até 2 vezes; `Timeout`, `BadRequest` e `Authentication` não repetem. **Máximo de 3 tentativas por destino** (primário, fallback técnico e modelo fraco).
- Backoff exponencial do LiteLLM: 0,5 s, 1 s... (+ até 0,75 s de jitter), ou o `Retry-After` do provider quando vier (o `error_429` do provider manda 2 s). Medido: tentativas em +0 s, +1,2 s, +2,9 s.
- Timeout não é repetido no mesmo destino: um destino travado vai direto para o fallback.
- Timeout por destino: F1/F4 4 s (large) e 3 s (mini); F2 `stream_timeout` 4 s até o início do stream (e `timeout` 60 s para a geração inteira); F3 25 s por lote (large) e 10 s (mini).
- `disable_cooldowns: true`: com um destino por grupo, o cooldown esconderia o destino e mudaria o número de tentativas de uma requisição para outra.

Na aplicação (`app/helpdesk/adapters/gateway.py`, valores em `config.py`):

- `max_retries=0` no cliente do SDK `openai` que fala com o gateway.
- Teto de espera pelo gateway: 14 s para F1, F2 (até cada trecho) e F4, abaixo dos 15 s exigidos e dos 30 s da borda; 55 s por lote da F3, para a tarefa chegar a `failed` em até 60 s mesmo que o provider trave. Estourado o teto, a aplicação responde `503` com motivo (F1, F4, F2 antes do primeiro trecho), envia `event: error` (F2 depois do primeiro trecho) ou marca a tarefa como `failed` (F3).

## Consequências

- O número de chamadas por destino é previsível e conferível no `/admin/calls` (no máximo 3).
- Pior caso da F1 com os dois `large` travados (`timeout`): 4 s + 4 s + até 3 s no mini, abaixo do teto de 14 s da aplicação.
- Com `error_500` no primário, a F1 leva ~6,7 s em vez de ~1,1 s (as tentativas + backoff antes do fallback). É o custo de não abandonar um destino por uma falha transitória.

## Evidência

`/admin/calls` pelo gateway:

- `openai` em `error_500`: `gpt-fake-large 500` às 15:11:23.208, 24.439 e 26.136 (3 tentativas com backoff crescente), depois `claude-fake-large 200` às 28.675.
- `openai` em `timeout`: uma única chamada `gpt-fake-large 504` (sem retry), e `claude-fake-large 200` 4,02 s depois; F1 `200` em 5,16 s pela borda.
- `openai` em `error_429`: 3 tentativas espaçadas por ~2,3 s (o `Retry-After: 2` do provider + jitter), depois o fallback.
