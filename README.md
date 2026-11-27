# Helpdesk com IA: da integração acoplada à arquitetura atrás de um AI Gateway

Entrega do desafio "Da integração frágil à arquitetura resiliente" (MBA FullCycle). O enunciado está no [repositório base](https://github.com/devfullcycle/desafio-arquitetura-era-ia-1).

> Estado nesta tag (`v1-coupled`): `app/` é exatamente a do repositório base. Este commit acrescenta o diagnóstico e a suíte de caracterização.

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

```
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/health
```

Testes de caracterização (Python 3.12 no host, com o compose no ar):

```
python -m pip install -r tests/requirements.txt
python -m pytest tests/characterization -q
```

A suíte fala só com a borda (`localhost:8000`) e usa `localhost:8090/admin/reset` para garantir o provider em modo normal. Ela fixa o corpo das respostas das 4 features (valores exatos; a sugestão e o relatório de um dia por snapshot em `tests/characterization/snapshots/`) e pelo menos um erro de entrada por feature.
