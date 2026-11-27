from collections.abc import Iterator

from .ports import LLMGateway
from .schemas import TicketInput

CAPABILITY = "helpdesk-suggest"


def suggest(ticket: TicketInput, gateway: LLMGateway, max_tokens: int) -> Iterator[str]:
    """Trechos da sugestão na ordem em que o modelo gera: o atendente lê enquanto chega."""
    return gateway.stream(CAPABILITY, "suggest", ticket.text, max_tokens)
