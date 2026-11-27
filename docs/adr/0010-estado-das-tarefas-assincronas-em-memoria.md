# 0010. Guardar o estado das tarefas da F3 em memória do `app`, sem fila nem worker

- Status: aceita
- Data: 2026-11-27
- Nível: software

## Contexto

A F3 passou a ser assíncrona (ADR 0003): alguém precisa guardar o estado de cada tarefa (`pending`, `running`, `done`, `failed`, progresso e resultado) e executar os lotes fora da requisição. O enunciado coloca fora do escopo sobreviver a um reinício do `app` com tarefas em andamento e deduplicar pedidos repetidos. Cada serviço novo no compose precisa de ADR e de operação.

## Opções consideradas

1. Fila + worker + armazenamento (ex.: Redis e um serviço worker) no compose.
2. Execução em threads do próprio `app`, com o estado num dicionário em memória atrás de uma porta (`ports.JobStore`).
3. `BackgroundTasks` do FastAPI com variáveis globais.

## Decisão

Opção 2. `adapters/jobs.py` (`InMemoryJobStore`) implementa `ports.JobStore`; `main.py` executa `report.run` num `ThreadPoolExecutor` (2 relatórios simultâneos), e cada relatório processa até 6 lotes em paralelo pelo gateway (`REPORT_PARALLEL_CALLS`). `report.run` garante o estado final: qualquer exceção vira `failed` com o motivo; nada fica em `running`.

Motivos: nenhum requisito pede durabilidade ou escala horizontal; uma fila e um worker seriam duas peças a mais para operar e justificar, sem efeito observável nos critérios. A porta deixa a troca por um armazenamento externo restrita a um adaptador novo, se a durabilidade virar requisito.

## Consequências

- Reiniciar o `app` perde as tarefas em andamento e os resultados prontos (fora do escopo, documentado).
- Com um processo `uvicorn`, o estado é consistente; com várias réplicas do `app`, o status poderia cair numa réplica que não conhece a tarefa. Seria o gatilho para a opção 1.
- O paralelismo de 6 lotes reduz o relatório do mês de ~330 s (sequencial, v1) para ~60 s. O resultado continua igual ao sequencial, porque as respostas são combinadas na ordem dos lotes.

## Evidência

- `docker compose config --services` lista só `provider-fake`, `edge`, `db`, `gateway` e `app`: não há fila nem worker.
- Relatório do mês: `202` em 0,02 s, 34 chamadas `topics` entre 15:15:12 e 15:16:01 em `/admin/calls`, `303` e `total_tickets: 5000`.
- Providers inteiros em `error_500`: o status passa a `{"state": "failed", "reason": "GatewayError: gateway respondeu 500 ..."}` em 14,5 s.
