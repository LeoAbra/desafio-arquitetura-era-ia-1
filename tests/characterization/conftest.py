"""Suíte de caracterização (Feathers): fixa o comportamento observado da v1-coupled.

Roda contra o compose no ar, sempre pela borda (http://localhost:8000).
Para regravar os snapshots (só faz sentido contra a v1-coupled): UPDATE_SNAPSHOTS=1.
"""
import json
import os
import pathlib

import httpx
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SNAPSHOTS = pathlib.Path(__file__).parent / "snapshots"
BASE_URL = os.environ.get("HELPDESK_URL", "http://localhost:8000")
PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://localhost:8090")


@pytest.fixture(scope="session")
def tickets() -> dict[str, dict]:
    with (ROOT / "data" / "tickets.jsonl").open(encoding="utf-8") as file:
        return {t["id"]: t for t in map(json.loads, file)}


@pytest.fixture
def client():
    # Garante o provider em modo normal: a suíte fixa o caminho feliz e os erros de entrada.
    httpx.post(f"{PROVIDER_URL}/admin/reset", timeout=10).raise_for_status()
    with httpx.Client(base_url=BASE_URL, timeout=60) as c:
        yield c


@pytest.fixture
def snapshot():
    def check(name: str, actual) -> None:
        path = SNAPSHOTS / f"{name}.json"
        if os.environ.get("UPDATE_SNAPSHOTS") == "1":
            path.write_text(json.dumps(actual, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        expected = json.loads(path.read_text(encoding="utf-8"))
        assert actual == expected

    return check


def body_for(ticket: dict) -> dict:
    return {"ticket_id": ticket["id"], "text": ticket["text"]}


def error_fields(response) -> list[tuple]:
    """Campos de um 422 do FastAPI que fazem parte do contrato: tipo do erro e local."""
    return [(e["type"], tuple(e["loc"])) for e in response.json()["detail"]]
