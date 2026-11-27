"""Portas: o que as features precisam do mundo externo, sem saber quem entrega."""
from datetime import date
from typing import Protocol


class LLMGateway(Protocol):
    """Pede uma capacidade lógica de modelo (ex.: helpdesk-classify) e devolve o texto gerado."""

    def complete(self, capability: str, task: str, content: str, max_tokens: int | None = None) -> str: ...


class TicketSource(Protocol):
    """Entrega os tickets criados entre start e end (inclusive)."""

    def in_period(self, start: date, end: date) -> list[dict]: ...
