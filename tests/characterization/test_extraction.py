from .conftest import body_for, error_fields

ROUTE = "/tickets/extraction"


def test_exemplo_do_enunciado(client):
    r = client.post(ROUTE, json={"ticket_id": "TK-00042",
                                 "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"})
    assert r.status_code == 200
    assert r.json() == {"ticket_id": "TK-00042", "order_number": "#481516", "product": None}


def test_ignora_nota_fiscal(client, tickets):
    # O texto cita a nota fiscal 530720 antes do pedido #605065: o pedido é o que vale.
    r = client.post(ROUTE, json=body_for(tickets["TK-00002"]))
    assert r.status_code == 200
    assert r.json() == {"ticket_id": "TK-00002", "order_number": "#605065", "product": None}


def test_produto_sem_pedido(client, tickets):
    r = client.post(ROUTE, json=body_for(tickets["TK-00007"]))
    assert r.status_code == 200
    assert r.json() == {"ticket_id": "TK-00007", "order_number": None, "product": "notebook 14 polegadas"}


def test_sem_pedido_nem_produto(client, tickets):
    r = client.post(ROUTE, json=body_for(tickets["TK-00012"]))
    assert r.status_code == 200
    assert r.json() == {"ticket_id": "TK-00012", "order_number": None, "product": None}


def test_erro_sem_ticket_id(client):
    r = client.post(ROUTE, json={"text": "Meu pedido #481516 não chegou"})
    assert r.status_code == 422
    assert error_fields(r) == [("missing", ("body", "ticket_id"))]
