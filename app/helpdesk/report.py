import json

from fastapi import HTTPException

from .ports import LLMGateway, TicketSource
from .schemas import PeriodInput, Topic, TopicsReport

CAPABILITY = "helpdesk-topics"


def topics(period: PeriodInput, gateway: LLMGateway, source: TicketSource,
           tickets_per_call: int, max_tokens: int) -> TopicsReport:
    if period.start > period.end:
        raise HTTPException(status_code=422, detail="A data inicial é posterior à data final")

    selected = source.in_period(period.start, period.end)

    # O mês inteiro não cabe numa chamada: processa em lotes, um depois do outro.
    totals: dict[str, dict] = {}
    for first in range(0, len(selected), tickets_per_call):
        batch = selected[first:first + tickets_per_call]
        content = "\n".join(f"[{t['id']}] {t['text']}" for t in batch)
        answer = json.loads(gateway.complete(CAPABILITY, "topics", content, max_tokens))
        for item in answer["topics"]:
            current = totals.setdefault(item["topic"], {"count": 0, "examples": []})
            current["count"] += item["count"]
            current["examples"] = (current["examples"] + item["examples"])[:3]

    items = [Topic(topic=name, **data) for name, data in totals.items()]
    items.sort(key=lambda t: (-t.count, t.topic))
    return TopicsReport(start=period.start, end=period.end, total_tickets=len(selected), topics=items)
