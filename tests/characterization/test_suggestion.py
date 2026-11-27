"""F2 na main: o contrato mudou de JSON síncrono para streaming (SSE), ADR 0003.

O texto entregue continua o mesmo fixado na v1-coupled (mesmo snapshot): só a forma de entrega mudou.
"""
import json

from .conftest import error_fields

ROUTE = "/tickets/reply-suggestion"


def read_sse(response) -> list[tuple[str, dict]]:
    events, name = [], "message"
    for line in response.iter_lines():
        if line.startswith("event:"):
            name = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            events.append((name, json.loads(line.split(":", 1)[1])))
            name = "message"
    return events


def test_exemplo_do_enunciado(client, snapshot):
    body = {"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}
    with client.stream("POST", ROUTE, json=body) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        events = read_sse(r)
    chunks = [data["chunk"] for name, data in events if name == "message"]
    assert len(chunks) > 1  # chega aos poucos, não num bloco só
    assert events[-1] == ("end", {"ticket_id": "TK-00042"})
    snapshot("suggestion_tk00042", {"ticket_id": "TK-00042", "suggestion": "".join(chunks)})


def test_erro_texto_vazio(client):
    r = client.post(ROUTE, json={"ticket_id": "TK-1", "text": ""})
    assert r.status_code == 422
    assert error_fields(r) == [("string_too_short", ("body", "text"))]
