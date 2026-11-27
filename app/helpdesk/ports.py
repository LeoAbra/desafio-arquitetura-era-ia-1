"""Portas: o que as features precisam do mundo externo, sem saber quem entrega."""
from collections.abc import Iterator
from datetime import date
from typing import Any, Protocol


class LLMGateway(Protocol):
    """Pede uma capacidade lógica de modelo (ex.: helpdesk-classify) e devolve o texto gerado."""

    def complete(self, capability: str, task: str, content: str, max_tokens: int | None = None) -> str: ...

    def stream(self, capability: str, task: str, content: str, max_tokens: int | None = None) -> Iterator[str]: ...


class TicketSource(Protocol):
    """Entrega os tickets criados entre start e end (inclusive)."""

    def in_period(self, start: date, end: date) -> list[dict]: ...


class JobStore(Protocol):
    """Guarda o estado das tarefas assíncronas: pending -> running -> done | failed."""

    def create(self) -> str: ...

    def running(self, job_id: str, progress: str) -> None: ...

    def done(self, job_id: str, result: Any) -> None: ...

    def failed(self, job_id: str, reason: str) -> None: ...

    def get(self, job_id: str) -> dict | None: ...
