from . import config
from .ports import LLMGateway
from .schemas import ReplySuggestion, TicketInput


def suggest(ticket: TicketInput, gateway: LLMGateway) -> ReplySuggestion:
    text = gateway.complete(config.SUGGESTION_CAPABILITY, "suggest", ticket.text, config.MAX_OUTPUT_TOKENS)
    return ReplySuggestion(ticket_id=ticket.ticket_id, suggestion=text)
