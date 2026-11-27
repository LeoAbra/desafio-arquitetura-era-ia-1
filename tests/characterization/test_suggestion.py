from .conftest import error_fields

ROUTE = "/tickets/reply-suggestion"


def test_exemplo_do_enunciado(client, snapshot):
    r = client.post(ROUTE, json={"ticket_id": "TK-00042",
                                 "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/json"
    body = r.json()
    assert set(body) == {"ticket_id", "suggestion"}
    assert body["ticket_id"] == "TK-00042"
    snapshot("suggestion_tk00042", body)


def test_erro_texto_vazio(client):
    r = client.post(ROUTE, json={"ticket_id": "TK-1", "text": ""})
    assert r.status_code == 422
    assert error_fields(r) == [("string_too_short", ("body", "text"))]
