import os

# A aplicação só conhece o gateway e a própria chave virtual.
GATEWAY_URL = os.environ["GATEWAY_URL"]
GATEWAY_API_KEY = os.environ["GATEWAY_API_KEY"]

# Capacidades lógicas: o modelo físico por trás de cada uma é decidido no gateway.
CLASSIFICATION_CAPABILITY = "helpdesk-classify"
EXTRACTION_CAPABILITY = "helpdesk-extract"
SUGGESTION_CAPABILITY = "helpdesk-suggest"
REPORT_CAPABILITY = "helpdesk-topics"

MAX_OUTPUT_TOKENS = 2000

TICKETS_FILE = "/data/tickets.jsonl"
TICKETS_PER_CALL = 150
