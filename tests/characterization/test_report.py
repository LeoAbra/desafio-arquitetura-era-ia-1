from .conftest import error_fields

ROUTE = "/reports/topics"


def test_um_dia(client, snapshot):
    # Um dia (137 tickets, um lote) cabe nos 30 s da borda na v1; o mês inteiro não cabe.
    r = client.post(ROUTE, json={"start": "2026-08-01", "end": "2026-08-01"})
    assert r.status_code == 200
    body = r.json()
    assert body["total_tickets"] == 137
    snapshot("report_2026-08-01", body)


def test_periodo_sem_tickets(client):
    r = client.post(ROUTE, json={"start": "2026-09-01", "end": "2026-09-30"})
    assert r.status_code == 200
    assert r.json() == {"start": "2026-09-01", "end": "2026-09-30", "total_tickets": 0, "topics": []}


def test_erro_inicio_depois_do_fim(client):
    r = client.post(ROUTE, json={"start": "2026-08-31", "end": "2026-08-01"})
    assert r.status_code == 422
    assert r.json() == {"detail": "A data inicial é posterior à data final"}


def test_erro_data_invalida(client):
    r = client.post(ROUTE, json={"start": "2026-08-32", "end": "2026-08-31"})
    assert r.status_code == 422
    assert error_fields(r) == [("date_from_datetime_parsing", ("body", "start"))]
