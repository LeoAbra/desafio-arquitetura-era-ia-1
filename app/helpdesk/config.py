import os

# A aplicação só conhece o gateway e a própria chave virtual.
GATEWAY_URL = os.environ["GATEWAY_URL"]
GATEWAY_API_KEY = os.environ["GATEWAY_API_KEY"]

# Quanto a aplicação espera pelo gateway (a cadeia inteira de tentativas e fallbacks), por
# capacidade (ADR 0005). Síncronos e início do stream: abaixo dos 15 s exigidos e dos 30 s da
# borda. Relatório: por lote, para que uma tarefa sem saída chegue a `failed` em até 60 s.
GATEWAY_TIMEOUT = 14.0
GATEWAY_TIMEOUTS = {"helpdesk-topics": 55.0}

# Parâmetros operacionais, injetados nas features pelo ponto de composição (main).
MAX_OUTPUT_TOKENS = 2000
TICKETS_FILE = "/data/tickets.jsonl"
TICKETS_PER_CALL = 150
REPORT_PARALLEL_CALLS = 6
REPORT_RETRY_AFTER_SECONDS = 5
