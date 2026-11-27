from .conftest import body_for, error_fields

ROUTE = "/tickets/classification"


def test_exemplo_do_enunciado(client):
    r = client.post(ROUTE, json={"ticket_id": "TK-00042",
                                 "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"})
    assert r.status_code == 200
    assert r.json() == {"ticket_id": "TK-00042", "category": "delivery", "priority": "high"}


def test_cobranca_duplicada(client, tickets):
    r = client.post(ROUTE, json=body_for(tickets["TK-00144"]))
    assert r.status_code == 200
    assert r.json() == {"ticket_id": "TK-00144", "category": "payment", "priority": "high"}


def test_duvida_de_cadastro(client, tickets):
    r = client.post(ROUTE, json=body_for(tickets["TK-00012"]))
    assert r.status_code == 200
    assert r.json() == {"ticket_id": "TK-00012", "category": "other", "priority": "low"}


def test_produto_danificado(client, tickets):
    r = client.post(ROUTE, json=body_for(tickets["TK-00002"]))
    assert r.status_code == 200
    assert r.json() == {"ticket_id": "TK-00002", "category": "product_defect", "priority": "medium"}


def test_erro_sem_texto(client):
    r = client.post(ROUTE, json={"ticket_id": "TK-1"})
    assert r.status_code == 422
    assert error_fields(r) == [("missing", ("body", "text"))]


def test_erro_texto_vazio(client):
    r = client.post(ROUTE, json={"ticket_id": "TK-1", "text": ""})
    assert r.status_code == 422
    assert error_fields(r) == [("string_too_short", ("body", "text"))]
