# 0003. Modo de execução de cada feature: F1 e F4 síncronos, F2 streaming, F3 assíncrono

- Status: aceita
- Data: 2026-11-27
- Nível: solução

## Contexto

Na v1 as quatro features respondem de forma síncrona. A borda (`edge/nginx.conf`) encerra com `504` qualquer requisição que passe 30 s sem receber um byte, e desistir não cancela o trabalho na aplicação. Números medidos na v1 (README, Diagnóstico):

| Feature | Saída | Tempo medido (large) |
|---|---|---|
| F1 classificação | ~11 tokens, valores fixos | 1,1 s |
| F2 sugestão | ~600 tokens, texto livre | 16,0 s, primeiro byte em 15,98 s |
| F3 relatório do mês | 34 lotes × ~10 s | 331 s, `504` em 30 s |
| F4 extração | ~11 tokens | 1,1 s |

As perguntas da árvore de decisão, feature por feature: alguém está esperando agora? Cabe no orçamento de latência? O resultado é consumível aos poucos?

## Opções consideradas

Para cada feature: síncrono (com timeout), streaming (SSE) ou assíncrono (Asynchronous Request-Reply: `202` + `Location` + `Retry-After`, consulta de status e `303` para o resultado).

## Decisão

### F1 Classificar ticket: síncrono

- Alguém está esperando agora? Sim: o cliente aguarda a confirmação na tela ao abrir o ticket.
- Cabe no orçamento de latência? Sim: 1,1 s medidos contra 3 s exigidos.
- É consumível aos poucos? Não: a saída é um par de valores fixos (`category`, `priority`); meio resultado não serve.
- Implementação: `POST /tickets/classification` → `200` com o JSON. Timeout explícito: a aplicação espera o gateway no máximo 14 s (`config.GATEWAY_TIMEOUT`), e o gateway corta cada destino em 4 s (ADR 0005). Sem resposta: `503` com motivo, nunca o `504` da borda.

### F2 Sugerir resposta: streaming (SSE)

- Alguém está esperando agora? Sim: o atendente olha a tela.
- Cabe no orçamento de latência? Não como resposta inteira (16 s parados), mas o primeiro trecho sai em ~0,8 s.
- É consumível aos poucos? Sim: o atendente começa a ler e editar assim que o texto aparece.
- Implementação: `POST /tickets/reply-suggestion` → `200 text/event-stream`, um evento `data: {"chunk": ...}` por trecho gerado, `event: end` no fim, `event: error` se a geração cair depois do `200` (formato de Contratos sugeridos). A aplicação espera o primeiro trecho antes de mandar o `200`: se nenhum destino conseguir gerar nada (todos os fallbacks esgotados), ainda responde `503` explícito. O header `X-Accel-Buffering: no` desliga o buffer da borda (nginx) para essa resposta, sem alterar `edge/`.
- Assíncrono foi descartado: o atendente está presente e quer ler enquanto gera; um polling atrasaria o primeiro trecho e criaria estado sem ganho. Streaming mantém a conexão aberta por ~16 s, mas sempre com bytes fluindo, abaixo dos 30 s de silêncio da borda.

### F3 Relatório de temas: assíncrono (Asynchronous Request-Reply)

- Alguém está esperando agora? Não: quem pede é um painel interno, sem ninguém olhando.
- Cabe no orçamento de latência? Não: o mês são 34 lotes; mesmo com 6 lotes em paralelo leva ~60 s, acima dos 30 s da borda.
- É consumível aos poucos? Não: o relatório só faz sentido somado (as contagens de cada tema vêm de todos os lotes).
- O painel roda no navegador e não expõe callback: webhook está fora; o cliente consulta.
- Implementação: `POST /reports/topics` → `202 Accepted` com `Location: /reports/topics/status/{id}` e `Retry-After: 5` (em ~20 ms). `GET` no status → `200 {"state": "pending" | "running", "progress": "1800/5000"}` ou `200 {"state": "failed", "reason": ...}`; quando termina, `303 See Other` para `/reports/topics/{id}`, que devolve o relatório. A validação de período (`422`) continua síncrona. Uma tarefa que não consegue terminar chega a `failed`: cada lote espera o gateway no máximo 55 s e um lote com erro encerra a tarefa (medido: providers inteiros em `error_500` → `failed` em 14,5 s). O estado mora em memória (ADR 0010).
- Streaming foi descartado: manteria uma conexão aberta por 60 s sem ninguém lendo.

### F4 Extrair dados do pedido: síncrono

- Alguém está esperando agora? É uma automação de troca e devolução que espera a resposta para seguir.
- Cabe no orçamento de latência? Sim: 1,1 s.
- É consumível aos poucos? Não: dois campos que só valem juntos e corretos.
- Implementação: igual à F1 (timeout explícito, `503` com motivo). Sem fallback com modelo fraco (ADR 0004): o erro explícito é a resposta segura para a automação.

## Consequências

- O contrato da F2 e da F3 mudou depois da tag `v2-decoupled`; a suíte de caracterização na `main` foi atualizada para o contrato novo, com os mesmos snapshots de conteúdo da v1 (o texto da sugestão e o relatório de um dia são idênticos).
- O assíncrono custa estado (tarefas em memória, perdidas se o `app` reiniciar) e um endpoint a mais para o cliente consultar.
- O streaming exige que nada na cadeia acumule a resposta; o header `X-Accel-Buffering: no` cuida da borda.

## Evidência

Pela borda, provider em modo normal (`tests/acceptance`):

- F1: `200` em 1,13 s.
- F2: `200 text/event-stream`, primeiro trecho em 0,82 s, total 16,8 s, último evento `event: end`. Com `claude-fake-large` em `midstream_error`: parte do texto e depois `event: error` com `{"ticket_id": "TK-00042", "message": "A geração foi interrompida"}`.
- F3: `202` em 0,02 s; `303` depois de ~60 s; `total_tickets: 5000`; 34 chamadas `topics` em `/admin/calls`, todas `200`.
- F4: `200` em 1,1 s; sem `large` disponível, `503` em 9 s.

Medição do primeiro trecho da F2: a partir da rede do Docker (contêiner com `--network host` chamando `localhost:8000`) o primeiro trecho chega em 0,82 s. Num host Windows com Docker Desktop, o encaminhamento de porta do Docker Desktop segura o início do stream por ~1 s a mais (medido com socket cru: pela VM 0,815 s, pelo Windows 1,89 s, com o mesmo nginx e a mesma resposta). O atraso está fora da cadeia da solução; o README traz o comando de medição pela VM.
