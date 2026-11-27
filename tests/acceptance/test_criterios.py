"""Critérios de aceite da main, medidos pela borda (localhost:8000) e conferidos no /admin/calls.

Cada teste provoca o cenário no provider-fake (/admin/failures) e confere o comportamento
declarado no README (tabelas de capacidades e de fallback) e nos ADRs 0003 e 0004.
Leva ~4 min (o relatório do mês inteiro leva ~1 min).
"""
import json
import os
import time

import httpx
import pytest

BASE_URL = os.environ.get("HELPDESK_URL", "http://localhost:8000")
PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://localhost:8090")
GATEWAY_URL = os.environ.get("GATEWAY_URL", "http://localhost:4000")
MASTER_KEY = os.environ.get("LITELLM_MASTER_KEY", "sk-gateway-master-0001")
TICKET = {"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}
MAX_ATTEMPTS_PER_DESTINATION = 3  # declarado no README (1 tentativa + 2 retries)


# ---------- utilidades ----------

def provider(path: str, body: dict | None = None):
    if body is None:
        return httpx.get(f"{PROVIDER_URL}{path}", timeout=10).json()
    return httpx.post(f"{PROVIDER_URL}{path}", json=body, timeout=10).json()


def fail(provider_name: str, mode: str, model: str | None = None) -> None:
    body = {"provider": provider_name, "mode": mode}
    if model:
        body["model"] = model
    provider("/admin/failures", body)


def calls(task: str | None = None) -> list[dict]:
    """Chamadas recebidas pelo provider, da mais antiga para a mais recente."""
    items = list(reversed(provider("/admin/calls?last=500")))
    return [c for c in items if task is None or c["task"] == task]


@pytest.fixture(autouse=True)
def normal_provider():
    provider("/admin/reset", {})
    yield
    provider("/admin/reset", {})


@pytest.fixture
def client():
    with httpx.Client(base_url=BASE_URL, timeout=60) as c:
        yield c


def stream_suggestion(client) -> dict:
    start = time.monotonic()
    first, events, name = None, [], "message"
    with client.stream("POST", "/tickets/reply-suggestion", json=TICKET) as r:
        status, content_type = r.status_code, r.headers.get("content-type", "")
        for line in r.iter_lines():
            if line.startswith("event:"):
                name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data = json.loads(line.split(":", 1)[1])
                if name == "message" and first is None:
                    first = time.monotonic() - start
                events.append((name, data))
                name = "message"
    return {"status": status, "content_type": content_type, "first": first,
            "total": time.monotonic() - start, "events": events,
            "text": "".join(d["chunk"] for n, d in events if n == "message")}


def wait_report(client, period: dict, deadline: float) -> tuple[str, dict, float]:
    start = time.monotonic()
    r = client.post("/reports/topics", json=period)
    accepted = time.monotonic() - start
    assert r.status_code == 202, r.text
    assert r.headers["location"].startswith("/reports/topics/status/")
    assert r.headers["retry-after"].isdigit()
    status_url = r.headers["location"]
    while time.monotonic() - start < deadline:
        s = client.get(status_url, follow_redirects=False)
        if s.status_code == 303:
            return "done", client.get(s.headers["location"]).json(), accepted
        assert s.status_code == 200
        body = s.json()
        if body["state"] == "failed":
            return "failed", body, time.monotonic() - start
        assert body["state"] in {"pending", "running"}
        time.sleep(1)
    raise AssertionError(f"tarefa não terminou em {deadline} s")


def attempts(task: str) -> list[tuple[str, str, int]]:
    return [(c["provider"], c["model"], c["status"]) for c in calls(task)]


# ---------- fluxos no modo normal ----------

def test_f1_sincrono_em_ate_3s(client):
    start = time.monotonic()
    r = client.post("/tickets/classification", json=TICKET)
    assert r.status_code == 200
    assert time.monotonic() - start <= 3
    assert r.json() == {"ticket_id": "TK-00042", "category": "delivery", "priority": "high"}


def test_f2_streaming_primeiro_trecho_rapido(client):
    s = stream_suggestion(client)
    assert s["status"] == 200
    assert s["content_type"].startswith("text/event-stream")
    assert s["first"] <= 1.5, f"primeiro trecho em {s['first']:.2f}s"
    assert s["first"] < s["total"] / 2
    assert s["events"][-1] == ("end", {"ticket_id": "TK-00042"})


def test_f3_assincrono_mes_inteiro(client):
    state, body, accepted = wait_report(client, {"start": "2026-08-01", "end": "2026-08-31"}, deadline=180)
    assert accepted <= 1, f"202 em {accepted:.2f}s"
    assert state == "done"
    assert body["total_tickets"] == 5000
    topics_calls = calls("topics")
    assert len(topics_calls) == 34 and all(c["status"] == 200 for c in topics_calls)


# ---------- resiliência ----------

@pytest.mark.parametrize("feature", ["classification", "extraction"])
def test_primario_openai_em_500_vai_para_anthropic(client, feature):
    fail("openai", "error_500")
    r = client.post(f"/tickets/{feature}", json=TICKET)
    assert r.status_code == 200
    task = {"classification": "classify", "extraction": "extract"}[feature]
    seen = attempts(task)
    assert seen[:-1] == [("openai", "gpt-fake-large", 500)] * MAX_ATTEMPTS_PER_DESTINATION
    assert seen[-1] == ("anthropic", "claude-fake-large", 200)


def test_primario_anthropic_em_500_f2_vai_para_openai(client):
    fail("anthropic", "error_500")
    s = stream_suggestion(client)
    assert s["status"] == 200 and s["events"][-1][0] == "end"
    seen = attempts("suggest")
    assert seen[:-1] == [("anthropic", "claude-fake-large", 500)] * MAX_ATTEMPTS_PER_DESTINATION
    assert seen[-1] == ("openai", "gpt-fake-large", 200)


def test_primario_anthropic_em_500_f3_vai_para_openai(client):
    fail("anthropic", "error_500")
    state, body, _ = wait_report(client, {"start": "2026-08-01", "end": "2026-08-01"}, deadline=60)
    assert state == "done" and body["total_tickets"] == 137
    seen = attempts("topics")
    assert seen[:-1] == [("anthropic", "claude-fake-large", 500)] * MAX_ATTEMPTS_PER_DESTINATION
    assert seen[-1] == ("openai", "gpt-fake-large", 200)


def test_f1_com_primario_em_timeout_responde_em_ate_15s(client):
    fail("openai", "timeout")
    start = time.monotonic()
    r = client.post("/tickets/classification", json=TICKET)
    assert time.monotonic() - start <= 15
    assert r.status_code == 200
    assert attempts("classify")[-1] == ("anthropic", "claude-fake-large", 200)


def test_f2_erro_no_meio_do_stream(client):
    fail("anthropic", "midstream_error", "claude-fake-large")
    s = stream_suggestion(client)
    assert s["status"] == 200
    assert s["text"]  # parte do texto chegou antes do erro
    assert s["events"][-1] == ("error", {"ticket_id": "TK-00042", "message": "A geração foi interrompida"})


def test_f3_com_os_dois_providers_fora_falha_em_ate_60s(client):
    fail("openai", "error_500")
    fail("anthropic", "error_500")
    state, body, elapsed = wait_report(client, {"start": "2026-08-01", "end": "2026-08-31"}, deadline=60)
    assert state == "failed"
    assert body["reason"]
    assert elapsed <= 60


# ---------- tabela de fallback: os dois large em error_500 ----------

@pytest.fixture
def no_large_model():
    fail("openai", "error_500", "gpt-fake-large")
    fail("anthropic", "error_500", "claude-fake-large")


def test_sem_large_f1_responde_com_mini(client, no_large_model):
    r = client.post("/tickets/classification", json=TICKET)
    assert r.status_code == 200
    assert r.json() == {"ticket_id": "TK-00042", "category": "delivery", "priority": "high"}
    assert attempts("classify")[-1] == ("openai", "gpt-fake-mini", 200)


def test_sem_large_f2_responde_com_mini(client, no_large_model):
    s = stream_suggestion(client)
    assert s["status"] == 200 and s["events"][-1][0] == "end"
    assert attempts("suggest")[-1] == ("anthropic", "claude-fake-mini", 200)


def test_sem_large_f3_responde_com_mini(client, no_large_model):
    state, body, _ = wait_report(client, {"start": "2026-08-01", "end": "2026-08-01"}, deadline=60)
    assert state == "done" and body["total_tickets"] == 137
    assert attempts("topics")[-1] == ("anthropic", "claude-fake-mini", 200)


def test_sem_large_f4_falha_explicitamente(client, no_large_model):
    r = client.post("/tickets/extraction", json=TICKET)
    assert r.status_code == 503
    assert "helpdesk-extract" in r.json()["detail"]
    assert all(model.endswith("large") for _, model, _ in attempts("extract"))  # nunca tenta um mini


# ---------- governança ----------

def gateway_call(key: str) -> httpx.Response:
    return httpx.post(f"{GATEWAY_URL}/v1/chat/completions", timeout=30, headers={"Authorization": f"Bearer {key}"},
                      json={"model": "helpdesk-classify",
                            "messages": [{"role": "user", "content": "TASK: classify\nMeu pedido não chegou"}]})


def test_orcamento_recusa_antes_do_provider():
    httpx.post(f"{GATEWAY_URL}/key/update", timeout=10, headers={"Authorization": f"Bearer {MASTER_KEY}"},
               json={"key": "sk-demo-budget-0001", "spend": 0}).raise_for_status()
    assert gateway_call("sk-demo-budget-0001").status_code == 200  # gasta mais que o orçamento
    time.sleep(1)
    before = len(calls())
    refused = gateway_call("sk-demo-budget-0001")
    assert refused.status_code in (400, 429) and "budget" in refused.text.lower()
    assert len(calls()) == before


def test_limite_de_requisicoes_recusa_antes_do_provider():
    statuses = []
    for _ in range(4):
        before = len(calls())
        r = gateway_call("sk-demo-rpm-0001")
        statuses.append(r.status_code)
        if r.status_code == 429:
            assert "rate limit" in r.text.lower()
            assert len(calls()) == before
    assert 429 in statuses
