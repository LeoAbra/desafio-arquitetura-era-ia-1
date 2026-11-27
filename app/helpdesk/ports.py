"""Portas: o que as features precisam do mundo externo, sem saber quem entrega."""
from typing import Protocol


class LLMGateway(Protocol):
    """Pede uma capacidade lógica de modelo (ex.: helpdesk-classify) e devolve o texto gerado."""

    def complete(self, capability: str, task: str, content: str, max_tokens: int | None = None) -> str: ...
