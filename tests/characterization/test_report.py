"""F3 na main: o contrato mudou de síncrono para Asynchronous Request-Reply, ADR 0003.

O relatório obtido no fim é o mesmo fixado na v1-coupled (mesmo snapshot).
"""
import time

from .conftest import error_fields

ROUTE = "/reports/topics"


def request_and_wait(client, period: dict, deadline: float = 120) -> dict:
    r = client.post(ROUTE, json=period)
    assert r.status_code == 202
    assert r.headers["retry-after"].isdigit()
    status_url = r.headers["location"]
    assert status_url.startswith("/reports/topics/status/")
    limit = time.monotonic() + deadline
    while time.monotonic() < limit:
        s = client.get(status_url, follow_redirects=False)
        if s.status_code == 303:
            result = client.get(s.headers["location"])
            assert result.status_code == 200
            return result.json()
        assert s.status_code == 200
        assert s.json()["state"] in {"pending", "running"}
        time.sleep(1)
    raise AssertionError("relatório não ficou pronto")


def test_um_dia(client, snapshot):
    body = request_and_wait(client, {"start": "2026-08-01", "end": "2026-08-01"})
    assert body["total_tickets"] == 137
    snapshot("report_2026-08-01", body)


def test_periodo_sem_tickets(client):
    body = request_and_wait(client, {"start": "2026-09-01", "end": "2026-09-30"})
    assert body == {"start": "2026-09-01", "end": "2026-09-30", "total_tickets": 0, "topics": []}


def test_erro_inicio_depois_do_fim(client):
    r = client.post(ROUTE, json={"start": "2026-08-31", "end": "2026-08-01"})
    assert r.status_code == 422
    assert r.json() == {"detail": "A data inicial é posterior à data final"}


def test_erro_data_invalida(client):
    r = client.post(ROUTE, json={"start": "2026-08-32", "end": "2026-08-31"})
    assert r.status_code == 422
    assert error_fields(r) == [("date_from_datetime_parsing", ("body", "start"))]


def test_tarefa_inexistente(client):
    assert client.get("/reports/topics/status/naoexiste").status_code == 404
