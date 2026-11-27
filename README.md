# Helpdesk com IA: da integração acoplada à arquitetura atrás de um AI Gateway

Entrega do desafio "Da integração frágil à arquitetura resiliente" (MBA FullCycle). O enunciado está no [repositório base](https://github.com/devfullcycle/desafio-arquitetura-era-ia-1).

Marcos no git: tag `v1-coupled` (a aplicação recebida + suíte de caracterização), tag `v2-decoupled` (refatorada, atrás do gateway, mesmo comportamento) e branch `main` (versão final, com o modo de execução de cada feature decidido).

## Visão geral

A aplicação do helpdesk (FastAPI) não conhece mais provider, modelo físico nem credencial. Ela pede uma **capacidade lógica** (`helpdesk-classify`, `helpdesk-suggest`, `helpdesk-topics`, `helpdesk-extract`) a um **AI Gateway self-hosted (LiteLLM Proxy)**, usando a própria chave virtual. O gateway decide o modelo físico, guarda as chaves dos providers, aplica orçamento e limite de requisições, e concentra timeout, retry com backoff e fallback. A cadeia é `cliente → edge (:8000) → app → gateway → provider-fake`. Dentro do `app`, as features dependem só de portas (`ports.py`). O único componente que chama o gateway é **`app/helpdesk/adapters/gateway.py`** (`adapters.gateway`), montado pelo ponto de composição (`main.py`). Cada feature roda no modo que o contrato dela pede: F1 e F4 síncronas com timeout explícito, F2 em streaming (SSE) e F3 assíncrona (`202` + consulta de status + `303`).

Quando um provider cai, cada capacidade tenta o primário até 3 vezes (backoff exponencial; timeout não é repetido) e passa para o modelo `large` equivalente do outro provider, que dá a mesma saída. As quatro features continuam respondendo, só mais devagar. Se nenhum `large` estiver disponível: F1, F2 e F3 respondem com um modelo `mini` (a evidência mostra que a saída serve para quem consome), e F4 falha explicitamente com `503`, porque um número de pedido errado vira uma troca errada numa automação sem revisão humana. Nenhuma requisição termina em `504` da borda: as síncronas respondem em até 14 s, o stream da F2 sempre tem bytes fluindo ou termina com `event: error`, e a tarefa da F3 chega a `failed` com motivo.

## Diagnóstico da v1

Ambiente: `cp .env.example .env && docker compose up -d --build --wait`. Todas as chamadas foram feitas pela borda (`localhost:8000`) e conferidas em `GET localhost:8090/admin/calls`. Para evitar problemas de acentuação no shell, os corpos com texto vão de um arquivo (`t42.json` = `{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}`).

Linha de base no modo normal:

| Feature | Status | Tempo pela borda | `/admin/calls` |
|---|---|---|---|
| F1 classificação | 200 | 1,1 s | 1 chamada `openai/gpt-fake-large`, `classify`, 1.076 ms |
| F2 sugestão | 200 | 16,0 s (primeiro byte em 15,98 s) | 1 chamada `anthropic/claude-fake-large`, `suggest`, 606 tokens de saída, 15.951 ms |
| F3 relatório (1 dia, 137 tickets) | 200 | 9,8 s | 1 chamada `topics`, 6.132 tokens de entrada |
| F4 extração | 200 | 1,1 s | 1 chamada `openai/gpt-fake-large`, `extract` |

### Dor 1: o relatório do mês não chega

```
curl -s -X POST localhost:8090/admin/reset
curl -s -w "\n[%{http_code} %{time_total}s]\n" -X POST localhost:8000/reports/topics \
  -H "Content-Type: application/json" -d '{"start":"2026-08-01","end":"2026-08-31"}'
curl -s "localhost:8090/admin/calls?last=100"     # repetir nos minutos seguintes
```

Observado:

- A borda devolve `504 Gateway Time-out` em 30,05 s.
- Até o `504`, `/admin/calls` tinha 4 chamadas `topics`. Sessenta segundos depois, 10. A aplicação continuou sozinha até completar **34 chamadas** sequenciais a `claude-fake-large` (uma por lote de 150 tickets), **331 s** de geração, **222.114 tokens de entrada e 12.162 de saída**, cerca de **US$ 0,85** pela tabela de preços do provider, para um relatório que ninguém mais ia receber.

Causa no código:

- `app/helpdesk/main.py:30-32`: a rota `POST /reports/topics` é síncrona; o relatório inteiro roda dentro da requisição HTTP.
- `app/helpdesk/report.py:15-18`: os 34 lotes são processados um depois do outro (`for first in range(0, len(selected), config.TICKETS_PER_CALL)`), cerca de 9,8 s cada. 34 × 9,8 s ≫ 30 s.
- `edge/nginx.conf` (`proxy_read_timeout 30s`): a borda desiste após 30 s sem nenhum byte. A aplicação não fica sabendo: o `504` é da borda, não cancela o trabalho (desistir não é cancelar).

### Dor 2: a sugestão deixa o atendente esperando sem ver nada

```
curl -s -o /dev/null -w "[%{http_code} ttfb=%{time_starttransfer}s total=%{time_total}s]\n" \
  -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" --data-binary @t42.json
```

Observado: `200`, `ttfb=15.98s total=15.98s`. Nenhum byte chega antes do texto inteiro estar pronto. `/admin/calls` registra `stream: false`, 606 tokens de saída gerados a 40 tokens/s (o provider começaria a mandar texto em 0,8 s se a chamada fosse em streaming).

Causa no código:

- `app/helpdesk/llm.py:20-26`: `call_anthropic` usa `messages.create` sem `stream`, então espera a geração completa.
- `app/helpdesk/suggestion.py:6` e `app/helpdesk/main.py:20-22`: a rota monta um JSON só no fim (`ReplySuggestion`).
- Um texto um pouco maior (ou o modo `slow`) passaria dos 30 s da borda e viraria `504`.

### Dor 3: com um provider fora do ar ou travado, parte do helpdesk para

```
curl -s -X POST localhost:8090/admin/reset
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" -d '{"provider":"openai","mode":"error_500"}'
curl -s -w "\n[%{http_code} %{time_total}s]\n" -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" --data-binary @t42.json
curl -s -w "\n[%{http_code} %{time_total}s]\n" -X POST localhost:8000/tickets/extraction -H "Content-Type: application/json" --data-binary @t42.json

curl -s -X POST localhost:8090/admin/reset
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" -d '{"provider":"openai","mode":"timeout"}'
curl -s -o /dev/null -w "[F1 %{http_code} %{time_total}s]\n" -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" --data-binary @t42.json
curl -s -o /dev/null -w "[F2 %{http_code} %{time_total}s]\n" -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" --data-binary @t42.json
```

Observado:

- `openai` em `error_500`: F1 e F4 respondem `500 Internal Server Error` (texto puro, sem motivo) em 1,3 s. `/admin/calls` mostra **3 chamadas** a `gpt-fake-large` para cada requisição (a original e 2 retries automáticos do SDK, com backoff de ~0,4 s e ~0,8 s). Nenhuma tentativa vai para o outro provider, que estava saudável.
- `openai` em `timeout`: F1 termina com `504` da borda em 30,08 s. `/admin/calls` mostra a chamada `classify` ainda pendurada (`duration_ms: null`). Pelo padrão do SDK, ela fica aberta até 600 s e ainda seria repetida 2 vezes.
- Enquanto isso, F2 (no `anthropic`) responde `200` normalmente: metade do helpdesk (F1 e F4) cai junto com um provider.

Padrões dos SDKs medidos no container (`docker compose exec app python -c ...`): `openai 3.19.0` e `anthropic 1.8.0` usam `Timeout(connect=5.0, read=600, write=600, pool=600)` e `DEFAULT_MAX_RETRIES = 2`. São 600 s de paciência por tentativa contra 30 s da borda: o timeout mais curto da cadeia não é o da aplicação.

Causa no código:

- `app/helpdesk/llm.py:8-9`: um cliente por provider, criado com os padrões (sem `timeout`, sem `max_retries`), sem nenhum destino alternativo.
- `app/helpdesk/classification.py:11` e `app/helpdesk/extraction.py:12`: as features chamam `llm.call_openai` diretamente; o provider está fixo no código de cada feature.
- `app/helpdesk/main.py`: nenhum tratamento de erro; a exceção do SDK vira `500` genérico.

### Dor 4: trocar o modelo de uma feature exige mudar código e reconstruir

```
# alteração temporária, desfeita antes da tag v1-coupled
sed -i 's/^CLASSIFICATION_MODEL = "gpt-fake-large"/CLASSIFICATION_MODEL = "gpt-fake-mini"/' app/helpdesk/config.py
docker compose restart app
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" --data-binary @t42.json
docker compose up -d --build --no-deps --wait app
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" --data-binary @t42.json
git checkout app/helpdesk/config.py && docker compose up -d --build --no-deps --wait app
```

Observado em `/admin/calls`: depois do `restart`, a chamada ainda vai para `openai/gpt-fake-large` (1.077 ms). Só depois do rebuild da imagem ela vai para `openai/gpt-fake-mini` (375 ms). Trocar de provider seria pior: exigiria trocar `call_openai` por `call_anthropic` dentro da feature, porque cada provider tem um formato de API e um cliente.

Causa no código:

- `app/helpdesk/config.py:10-13`: o nome físico do modelo de cada feature é uma constante Python.
- `app/helpdesk/config.py:3-4` e `compose.yaml` (`env_file: .env` no serviço `app`): as chaves dos providers vivem na aplicação.
- `app/Dockerfile:6`: o código (e com ele a configuração) é copiado para a imagem; mudar um nome de modelo é um deploy.

### Qualidade dos modelos `mini` (insumo para a política de fallback)

`python scripts/compare_models.py` chama cada tarefa nos dois tamanhos, direto no provider:

| Tarefa | Large × mini | Tempo large / mini |
|---|---|---|
| `classify` | 40/40 saídas idênticas, nos dois providers | 1,1 s / 0,4 s |
| `topics` (lote de 150) | saída idêntica, nos dois providers | 9,8 s / 2,7 s |
| `suggest` | mini gera 1.066 caracteres contra 2.402 do large (44%) | 15,8 s / 2,1 s |
| `extract` | **9/40 divergem**: o mini pega o primeiro número de 6 dígitos (ex.: TK-00002 devolve a nota fiscal `#530720` no lugar do pedido `#605065`) e nunca identifica o produto (TK-00007: `null` no lugar de `notebook 14 polegadas`) | 1,1 s / 0,4 s |

## Como rodar

Pré-requisitos: Docker com Compose v2 e, para os testes e a métrica, Python 3.12 no host.

Subida (a primeira leva alguns minutos para baixar a imagem do LiteLLM; o gateway espera o banco e cria as chaves virtuais sozinho):

```
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/health
```

Serviços: `provider-fake` (:8090), `edge` (:8000, entrada oficial), `app`, `gateway` (LiteLLM, :4000) e `db` (Postgres do gateway, ADR 0008).

Testes de caracterização (com o compose no ar):

```
python -m pip install -r tests/requirements.txt
python -m pytest tests/characterization -q
```

A suíte fala só com a borda e usa `localhost:8090/admin/reset` para garantir o provider em modo normal. Ela fixa o corpo das respostas das 4 features (valores exatos; a sugestão e o relatório de um dia por snapshot em `tests/characterization/snapshots/`) e pelo menos um erro de entrada por feature. Nas tags `v1-coupled` e `v2-decoupled` ela é idêntica (`git diff v1-coupled v2-decoupled -- tests/characterization/` vazio). Na `main`, os testes da F2 e da F3 foram atualizados para o contrato novo (SSE e assíncrono) e continuam comparando com **os mesmos snapshots**: o conteúdo é o mesmo da v1, só mudou a forma de entrega.

Testes de aceite da `main` (cenários de falha provocados no provider, conferidos no `/admin/calls`; ~4 min):

```
python -m pytest tests/acceptance -q
```

> Medição de tempo da F2 em host Windows: o encaminhamento de porta do Docker Desktop no Windows segura o início de um stream por ~1 s (medido com socket cru: 0,815 s chamando `localhost:8000` de dentro da VM do Docker, 1,89 s do Windows, mesma resposta). Para medir pela borda sem esse artefato do host, rode a suíte num contêiner na rede do host:
>
> ```
> docker run --rm --network host -v "${PWD}:/w" -w /w python:3.12-slim sh -c "pip install -q -r tests/requirements.txt && python -m pytest -q -p no:cacheprovider tests/acceptance"
> ```

Métrica de acoplamento (só biblioteca padrão):

```
python metrics/coupling.py app/helpdesk main
git worktree add ../v1 v1-coupled && python metrics/coupling.py ../v1/app/helpdesk v1-coupled
git worktree add ../v2 v2-decoupled && python metrics/coupling.py ../v2/app/helpdesk v2-decoupled
```

Cada execução grava `metrics/results/<nome>.csv` (cabeçalho `component,ca,ce,i,a,d`) e `metrics/results/<nome>.svg` (gráfico A × I com a Main Sequence e a zona de dor).

Comparação large × mini (evidência do ADR 0004): `python scripts/compare_models.py`.

## Métrica

Régua do requisito 3, aplicada por `metrics/coupling.py` nas três versões. Resultados em `metrics/results/` (`v1-coupled`, `v2-decoupled`, `main`; também `pilot-llm.csv`, a medição do piloto).

| component | v1-coupled ca/ce · I · A · D | v2-decoupled | main |
|---|---|---|---|
| llm | 4/1 · 0,20 · 0 · **0,80** | - | - |
| config | 6/0 · 0 · 0 · **1,00** | 1/0 · 0 · 0 · **1,00** (exceção) | 1/0 · 0 · 0 · **1,00** (exceção) |
| schemas | 5/0 · 0 · 0 · **1,00** | 5/0 · 0 · 0 · **1,00** (exceção) | 5/0 · 0 · 0 · **1,00** (exceção) |
| tickets → adapters.tickets | 1/1 · 0,50 · 0 · 0,50 | 1/1 · 0,50 · 0 · 0,50 | 1/1 · 0,50 · 0 · 0,50 |
| ports | - | 6/0 · 0 · 1 · 0 | 7/0 · 0 · 1 · 0 |
| adapters.gateway | - | 1/1 · 0,50 · 0 · 0,50 | 1/1 · 0,50 · 0 · 0,50 |
| adapters.jobs | - | - | 1/1 · 0,50 · 0 · 0,50 |
| classification, extraction, suggestion | 1/3 · 0,75 · 0 · 0,25 | 1/2 · 0,67 · 0 · 0,33 | 1/2 · 0,67 · 0 · 0,33 |
| report | 1/4 · 0,80 · 0 · 0,20 | 1/2 · 0,67 · 0 · 0,33 | 1/2 · 0,67 · 0 · 0,33 |
| main | 0/5 · 1 · 0 · 0 | 0/8 · 1 · 0 · 0 | 0/9 · 1 · 0 · 0 |

Leitura dos três gráficos:

- **v1-coupled**: três pontos na zona de dor. `llm` é o pior de verdade: concreto, conhece SDK, provider, modelo e chave, e quatro features dependem dele. `config` concentra tudo que é volátil (chaves, URLs, nomes físicos) e seis módulos o importam. `schemas` está lá só pela fórmula.
- **v2-decoupled**: `llm` sai do gráfico e se divide em `ports` (abstração, A=1, I=0, em cima da Main Sequence) e `adapters.gateway` (detalhe, I=0,50, um único dependente). As features passam a depender só de `ports` e `schemas`. `config` perde o conteúdo volátil (foi para `gateway/`) e cinco dependentes (Ca 6 → 1), mas continua no ponto (0, 0) pela fórmula. O piloto mostrou que só tirar o volátil não bastava (`docs/refactoring-plan.md`, Revisão 1).
- **main**: mesma forma da v2, mais `adapters.jobs` (estado da F3 atrás de `ports.JobStore`). Fora `config` e `schemas`, nenhum componente na zona de dor; `adapters.gateway` e as quatro features estão fora dela.

Exceções declaradas (ADR 0009): `schemas` (tipos de valor do contrato HTTP, fixo pelo enunciado) e `config` (só lê URL/chave do gateway e guarda constantes; só `main` o importa). Nenhuma delas é o componente que chama o gateway nem uma feature.

Componente que chama o gateway: `adapters.gateway` (`app/helpdesk/adapters/gateway.py`). Nenhuma feature o importa; só `main.py`, o ponto de composição.

## Tabela de capacidades

Configuração em `gateway/config.yaml`. Tentativas por destino: 1 + até 2 retries com backoff exponencial (0,5 s, 1 s + jitter, ou o `Retry-After` do provider) para `500`/`503`/`429`; **timeout não é repetido** (vai direto ao próximo destino).

| Capacidade lógica | Feature | Modelo primário | Fallback técnico | Política com modelo fraco | Máx. tentativas por destino (primário / fallback técnico / fraco) | Timeout por destino |
|---|---|---|---|---|---|---|
| `helpdesk-classify` | F1 | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | aceita: `openai/gpt-fake-mini` | 3 / 3 / 3 | 4 s / 4 s / 3 s |
| `helpdesk-suggest` | F2 | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | aceita: `anthropic/claude-fake-mini` | 3 / 3 / 3 | início do stream 4 s / 4 s / 3 s |
| `helpdesk-topics` | F3 | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | aceita: `anthropic/claude-fake-mini` | 3 / 3 / 3 | 25 s / 25 s / 10 s por lote |
| `helpdesk-extract` | F4 | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | **não aceita**: falha explícita | 3 / 3 / - | 4 s / 4 s / - |

A aplicação não repete chamadas (`max_retries=0`) e espera o gateway no máximo 14 s por requisição (F1, F4, F2 até cada trecho) ou 55 s por lote (F3) (ADR 0005).

## Tabela de fallback

O que acontece quando **não há modelo `large` disponível** (ex.: `gpt-fake-large` e `claude-fake-large` em `error_500`):

| Feature | Resposta | Status | Medido |
|---|---|---|---|
| F1 classificação | classificação feita pelo `openai/gpt-fake-mini` (idêntica à do large em 40/40 tickets) | `200` | 10,5 s; `/admin/calls`: 3× `gpt-fake-large 500`, 3× `claude-fake-large 500`, `gpt-fake-mini 200` |
| F2 sugestão | stream completo gerado pelo `anthropic/claude-fake-mini` (texto mais curto, ~44% do tamanho) | `200 text/event-stream`, termina com `event: end` | primeiro trecho em ~11 s; último destino `claude-fake-mini 200` |
| F3 relatório | tarefa termina em `done` com o relatório do `anthropic/claude-fake-mini` (agrupamento idêntico) | `202` → status `200` → `303` → `200` | último destino `claude-fake-mini 200` |
| F4 extração | erro explícito, sem dado de modelo fraco: `{"detail": "IA indisponível para 'helpdesk-extract': gateway respondeu 500 ..."}` | `503` | 9 s; só chamadas a `large` em `/admin/calls` |

Com só o provider primário fora (`error_500`), as quatro features respondem normalmente pelo `large` do outro provider (mesma saída): 3 tentativas no primário e o sucesso no fallback técnico. Se o gateway não conseguir nenhum destino, F1/F4 respondem `503` com motivo, F2 responde `503` (nada gerado) ou `event: error` (falha depois de começar), e a F3 vai a `failed` com motivo.

## Fluxos

Para os exemplos com acentos, use um arquivo: `t42.json` com `{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}`.

### F1 Classificar ticket: síncrono

```
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" --data-binary @t42.json
```

`200 {"ticket_id": "TK-00042", "category": "delivery", "priority": "high"}` em ~1,1 s. Sem IA disponível: `503 {"detail": "..."}` em até 14 s.

### F2 Sugerir resposta: streaming (SSE)

```
curl -N -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" --data-binary @t42.json
```

`200 Content-Type: text/event-stream`. Um evento por trecho, `event: end` no fim:

```
data: {"chunk": "Olá!"}
data: {"chunk": " Sin"}
...
event: end
data: {"ticket_id": "TK-00042"}
```

Se a geração cair no meio (ex.: `midstream_error`), o stream termina com `event: error` e `data: {"ticket_id": "TK-00042", "message": "A geração foi interrompida"}`. Se nenhum destino gerar nada, a resposta é `503` com motivo (antes do stream começar).

### F3 Relatório de temas: assíncrono (Asynchronous Request-Reply)

```
curl -si -X POST localhost:8000/reports/topics -H "Content-Type: application/json" -d '{"start": "2026-08-01", "end": "2026-08-31"}'
```

`202 Accepted` em ~20 ms, com `Location: /reports/topics/status/<id>` e `Retry-After: 5`. Campo adicional no corpo: `{"job_id": "<id>", "state": "pending"}`. Consulte o status até ele redirecionar:

```
curl -si localhost:8000/reports/topics/status/<id>
curl -sL localhost:8000/reports/topics/status/<id>
```

- Enquanto roda: `200 {"state": "running", "progress": "1800/5000"}` (`progress` conta tickets processados).
- Se falhar: `200 {"state": "failed", "progress": "...", "reason": "..."}`.
- Quando termina: `303 See Other` com `Location: /reports/topics/<id>`; `GET` nele devolve `200` com o relatório (`total_tickets: 5000`). O mês inteiro leva ~60 s (34 lotes, 6 em paralelo).
- `GET /reports/topics/<id>` antes de terminar: `409`; id desconhecido: `404`. Período inválido (`start > end`): `422` na hora, sem criar tarefa.

### F4 Extrair dados do pedido: síncrono

```
curl -s -X POST localhost:8000/tickets/extraction -H "Content-Type: application/json" --data-binary @t42.json
```

`200 {"ticket_id": "TK-00042", "order_number": "#481516", "product": null}` em ~1,1 s. Sem modelo `large`: `503` com motivo (nunca um dado de modelo fraco).

## Troca de modelo

Arquivo: `gateway/config.yaml`. O que alterar: o `model` da capacidade (e, se mudar de provider, as âncoras de `api_base`/`api_key` e de preço). Exemplo: a F1 passa a usar o `claude-fake-mini`. Troque a linha do primário de `helpdesk-classify`:

```
    litellm_params: {model: openai/gpt-fake-large, <<: [*openai, *price-gpt-large], timeout: 4}
```

por:

```
    litellm_params: {model: anthropic/claude-fake-mini, <<: [*anthropic, *price-claude-mini], timeout: 4}
```

Reinicie só o gateway e espere ele ficar saudável (as chaves continuam no banco):

```
docker compose restart gateway
docker compose up -d --wait gateway
```

Conferência:

```
curl -s -X POST localhost:8090/admin/reset
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" --data-binary @t42.json
curl -s "localhost:8090/admin/calls?last=1"
docker inspect -f '{{.State.StartedAt}}' $(docker compose ps -q app)
```

Medido: a chamada aparece como `anthropic claude-fake-mini classify 200`, e o `StartedAt` do `app` é o mesmo de antes da troca (o `app` não foi reconstruído nem reiniciado). Para voltar, desfaça a edição e repita o restart.

## Roteiro de governança

Chaves de demonstração criadas na subida (`gateway/keys.yaml`): `sk-demo-budget-0001` (orçamento de US$ 0,0001) e `sk-demo-rpm-0001` (2 requisições por minuto). As chamadas vão direto ao gateway (`localhost:4000`), como faria qualquer consumidor.

Recusa por orçamento:

```
curl -s -X POST localhost:4000/key/update -H "Authorization: Bearer sk-gateway-master-0001" -H "Content-Type: application/json" -d '{"key": "sk-demo-budget-0001", "spend": 0}'
curl -s -X POST localhost:8090/admin/reset
curl -s -w " [%{http_code}]\n" localhost:4000/v1/chat/completions -H "Authorization: Bearer sk-demo-budget-0001" -H "Content-Type: application/json" -d '{"model": "helpdesk-classify", "messages": [{"role": "user", "content": "TASK: classify\nMeu pedido nao chegou"}]}'
curl -s -w " [%{http_code}]\n" localhost:4000/v1/chat/completions -H "Authorization: Bearer sk-demo-budget-0001" -H "Content-Type: application/json" -d '{"model": "helpdesk-classify", "messages": [{"role": "user", "content": "TASK: classify\nMeu pedido nao chegou"}]}'
curl -s "localhost:8090/admin/calls?last=10"
```

Esperado: a 1ª chamada `200` (custa ~US$ 0,00014, mais que o orçamento); a 2ª `429` com `Budget has been exceeded! ... Max budget: 0.0001`, em ~10 ms. `/admin/calls` mostra **uma** chamada só.

Recusa por limite de requisições:

```
curl -s -X POST localhost:8090/admin/reset
for i in 1 2 3; do curl -s -w " [%{http_code}]\n" localhost:4000/v1/chat/completions -H "Authorization: Bearer sk-demo-rpm-0001" -H "Content-Type: application/json" -d '{"model": "helpdesk-classify", "messages": [{"role": "user", "content": "TASK: classify\nMeu pedido nao chegou"}]}'; done
curl -s "localhost:8090/admin/calls?last=10"
```

Esperado: duas `200` e a 3ª `429` com `Rate limit exceeded ... Limit type: requests. Current limit: 2`. `/admin/calls` mostra **duas** chamadas. (Se repetir o roteiro dentro do mesmo minuto, a recusa vem antes; espere um minuto para ver as duas `200` de novo.)

A chave da aplicação (`GATEWAY_APP_KEY`) tem o teto corporativo de US$ 50 a cada 30 dias e 600 req/min (ADR 0007). Para ver: `curl -s "localhost:4000/key/info?key=sk-helpdesk-app-0001" -H "Authorization: Bearer sk-gateway-master-0001"`.

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-ai-gateway-litellm-na-frente-dos-providers.md) | solução | LiteLLM Proxy self-hosted entre `app` e providers; só a aplicação fala com ele, a borda continua igual |
| [0002](docs/adr/0002-capacidades-logicas-e-mapeamento.md) | solução | Uma capacidade lógica por feature; o mapeamento para modelos físicos mora em `gateway/config.yaml` |
| [0003](docs/adr/0003-modo-de-execucao-por-feature.md) | solução | F1 e F4 síncronos com timeout, F2 streaming (SSE), F3 assíncrono (202 + status + 303), pela árvore de decisão |
| [0004](docs/adr/0004-politica-de-fallback.md) | solução | Fallback técnico para o `large` do outro provider em todas; modelo fraco só em F1, F2 e F3; F4 falha explicitamente |
| [0005](docs/adr/0005-timeouts-e-retries-no-gateway.md) | software | Retry (3 tentativas por destino, backoff) e timeout por destino no gateway; app sem retry e com teto de espera |
| [0006](docs/adr/0006-governanca-chaves-orcamentos-limites.md) | solução | Chaves virtuais com orçamento e RPM, preços por token declarados, recusa antes do provider |
| [0007](docs/adr/0007-politica-corporativa-providers-e-teto-de-gasto.md) | corporativa | Providers aceitos (openai, anthropic), acesso só pelo gateway, teto de US$ 50/mês para o helpdesk |
| [0008](docs/adr/0008-postgres-para-o-gateway.md) | software | Serviço `db` (Postgres) para chaves, gastos e orçamentos do gateway; chaves criadas na subida sem passo manual |
| [0009](docs/adr/0009-leitura-da-metrica-e-excecoes.md) | software | Leitura da Main Sequence nas três versões; `schemas` e `config` declarados estáveis por natureza |
| [0010](docs/adr/0010-estado-das-tarefas-assincronas-em-memoria.md) | software | Estado das tarefas da F3 em memória do `app`, atrás de `ports.JobStore`, sem fila nem worker |

Plano de refatoração, piloto, revisões e handoff para o agente de IA: [docs/refactoring-plan.md](docs/refactoring-plan.md).

## Estrutura

```
app/helpdesk/            main.py (composição e rotas), ports.py, schemas.py, config.py,
                         classification.py, suggestion.py, report.py, extraction.py (features),
                         adapters/gateway.py (único cliente do gateway), adapters/tickets.py, adapters/jobs.py
gateway/                 config.yaml (capacidades, fallback, retry, timeouts, preços),
                         keys.yaml (chaves virtuais, orçamentos, limites), entrypoint.py (sobe o LiteLLM e cria as chaves)
tests/characterization/  suíte de caracterização (+ snapshots)
tests/acceptance/        critérios de aceite da main (cenários de falha)
metrics/                 coupling.py e results/ (v1-coupled, v2-decoupled, main, pilot-llm)
scripts/compare_models.py  evidência large × mini
docs/                    refactoring-plan.md e adr/
```
