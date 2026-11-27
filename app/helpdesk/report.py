import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed

from fastapi import HTTPException

from .ports import JobStore, LLMGateway, TicketSource
from .schemas import PeriodInput, Topic, TopicsReport

CAPABILITY = "helpdesk-topics"


def check_period(period: PeriodInput) -> None:
    if period.start > period.end:
        raise HTTPException(status_code=422, detail="A data inicial é posterior à data final")


def run(job_id: str, period: PeriodInput, store: JobStore, gateway: LLMGateway, source: TicketSource,
        tickets_per_call: int, max_tokens: int, parallel_calls: int) -> None:
    """Executa o relatório como tarefa: atualiza o progresso e termina em done ou failed, nunca preso."""
    try:
        result = topics(period, gateway, source, tickets_per_call, max_tokens, parallel_calls,
                        on_progress=lambda progress: store.running(job_id, progress))
    except Exception as error:  # qualquer falha vira estado visível ao cliente, com o motivo
        store.failed(job_id, f"{type(error).__name__}: {error}")
        return
    store.done(job_id, result)


def topics(period: PeriodInput, gateway: LLMGateway, source: TicketSource, tickets_per_call: int,
           max_tokens: int, parallel_calls: int = 1,
           on_progress: Callable[[str], None] | None = None) -> TopicsReport:
    check_period(period)
    selected = source.in_period(period.start, period.end)
    total = len(selected)
    batches = [selected[first:first + tickets_per_call] for first in range(0, total, tickets_per_call)]
    if on_progress:
        on_progress(f"0/{total}")

    def analyse(batch: list[dict]) -> dict:
        content = "\n".join(f"[{t['id']}] {t['text']}" for t in batch)
        return json.loads(gateway.complete(CAPABILITY, "topics", content, max_tokens))

    # O mês inteiro não cabe numa chamada: processa em lotes, alguns em paralelo. As respostas são
    # combinadas na ordem dos lotes, então o resultado é o mesmo do processamento sequencial.
    answers: list[dict] = [{}] * len(batches)
    processed = 0
    pool = ThreadPoolExecutor(max_workers=max(1, parallel_calls))
    try:
        futures = {pool.submit(analyse, batch): index for index, batch in enumerate(batches)}
        for future in as_completed(futures):
            index = futures[future]
            answers[index] = future.result()  # um lote que falhou encerra o relatório
            processed += len(batches[index])
            if on_progress:
                on_progress(f"{processed}/{total}")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)  # se um lote falhou, não gasta com os outros

    totals: dict[str, dict] = {}
    for answer in answers:
        for item in answer["topics"]:
            current = totals.setdefault(item["topic"], {"count": 0, "examples": []})
            current["count"] += item["count"]
            current["examples"] = (current["examples"] + item["examples"])[:3]

    items = [Topic(topic=name, **data) for name, data in totals.items()]
    items.sort(key=lambda t: (-t.count, t.topic))
    return TopicsReport(start=period.start, end=period.end, total_tickets=total, topics=items)
