"""Ponto de composição: monta os adaptadores, injeta nas features e expõe as rotas HTTP.

Modo de execução de cada feature (ADR 0003):
- F1 classificação e F4 extração: síncronos, com timeout explícito.
- F2 sugestão: streaming (SSE).
- F3 relatório: assíncrono (Asynchronous Request-Reply: 202 + Location + Retry-After).
"""
import json
from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse

from . import classification, config, extraction, report, suggestion
from .adapters.gateway import GatewayClient, GatewayError
from .adapters.jobs import InMemoryJobStore
from .adapters.tickets import JsonlTicketSource
from .schemas import Classification, OrderData, PeriodInput, TicketInput, TopicsReport

app = FastAPI(title="Helpdesk")
gateway = GatewayClient(config.GATEWAY_URL, config.GATEWAY_API_KEY,
                        timeouts=config.GATEWAY_TIMEOUTS, default_timeout=config.GATEWAY_TIMEOUT)
ticket_source = JsonlTicketSource(config.TICKETS_FILE)
jobs = InMemoryJobStore()
report_runner = ThreadPoolExecutor(max_workers=2, thread_name_prefix="report")

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    # A borda (nginx) acumula a resposta por padrão; este header desliga o buffer para esta resposta.
    "X-Accel-Buffering": "no",
}


@app.exception_handler(GatewayError)
def gateway_unavailable(_request: Request, error: GatewayError) -> JSONResponse:
    # Erro explícito, rápido e com motivo, em vez de um 500 genérico ou de esperar a borda desistir.
    return JSONResponse(status_code=503, content={
        "detail": f"IA indisponível para '{error.capability}': {error}"})


@app.get("/health")
def health():
    return {"status": "ok"}


# ---------- F1: síncrono ----------

@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return classification.classify(ticket, gateway)


# ---------- F2: streaming (SSE) ----------

def sse(data: dict, event: str | None = None) -> str:
    prefix = f"event: {event}\n" if event else ""
    return f"{prefix}data: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput):
    chunks = suggestion.suggest(ticket, gateway, config.MAX_OUTPUT_TOKENS)
    # Espera o primeiro trecho antes de responder: se nada foi gerado (todos os destinos falharam),
    # ainda dá para devolver um 503 explícito; depois do 200, erro só como evento no stream.
    try:
        first = next(chunks)
    except StopIteration:
        first = ""

    def events():
        try:
            if first:
                yield sse({"chunk": first})
            for chunk in chunks:
                yield sse({"chunk": chunk})
        except GatewayError:
            yield sse({"ticket_id": ticket.ticket_id, "message": "A geração foi interrompida"}, event="error")
            return
        yield sse({"ticket_id": ticket.ticket_id}, event="end")

    return StreamingResponse(events(), media_type="text/event-stream", headers=SSE_HEADERS)


# ---------- F4: síncrono ----------

@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return extraction.extract(ticket, gateway)


# ---------- F3: assíncrono ----------

@app.post("/reports/topics", status_code=202)
def request_topics_report(period: PeriodInput) -> JSONResponse:
    report.check_period(period)
    job_id = jobs.create()
    report_runner.submit(report.run, job_id, period, jobs, gateway, ticket_source,
                         config.TICKETS_PER_CALL, config.MAX_OUTPUT_TOKENS, config.REPORT_PARALLEL_CALLS)
    return JSONResponse(status_code=202, content={"job_id": job_id, "state": "pending"}, headers={
        "Location": f"/reports/topics/status/{job_id}",
        "Retry-After": str(config.REPORT_RETRY_AFTER_SECONDS),
    })


@app.get("/reports/topics/status/{job_id}")
def topics_report_status(job_id: str):
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Tarefa não encontrada")
    if job["state"] == "done":
        return RedirectResponse(url=f"/reports/topics/{job_id}", status_code=303)
    body = {"state": job["state"]}
    if job["progress"] is not None:
        body["progress"] = job["progress"]
    if job["state"] == "failed":
        body["reason"] = job["reason"]
        return JSONResponse(body)
    return JSONResponse(body, headers={"Retry-After": str(config.REPORT_RETRY_AFTER_SECONDS)})


@app.get("/reports/topics/{job_id}")
def topics_report_result(job_id: str) -> TopicsReport:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Relatório não encontrado")
    if job["state"] != "done":
        raise HTTPException(status_code=409, detail=f"Relatório ainda não disponível (estado: {job['state']})")
    return job["result"]
