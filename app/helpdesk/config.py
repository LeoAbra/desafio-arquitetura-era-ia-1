import os

# A aplicação só conhece o gateway e a própria chave virtual.
GATEWAY_URL = os.environ["GATEWAY_URL"]
GATEWAY_API_KEY = os.environ["GATEWAY_API_KEY"]

# Parâmetros operacionais, injetados nas features pelo ponto de composição (main).
# Os nomes lógicos de capacidade ficam em cada feature; o modelo físico, no gateway.
MAX_OUTPUT_TOKENS = 2000

TICKETS_FILE = "/data/tickets.jsonl"
TICKETS_PER_CALL = 150
