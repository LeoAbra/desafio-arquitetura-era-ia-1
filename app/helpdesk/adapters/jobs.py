"""Estado das tarefas assíncronas em memória do processo (ADR 0010).

Reiniciar a aplicação perde as tarefas em andamento (fora do escopo do desafio). Trocar por
um armazenamento externo é implementar a mesma porta (ports.JobStore) em outro adaptador.
"""
import threading
import uuid
from typing import Any

from ..ports import JobStore


class InMemoryJobStore(JobStore):
    def __init__(self):
        self._jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def create(self) -> str:
        job_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._jobs[job_id] = {"state": "pending", "progress": None, "reason": None, "result": None}
        return job_id

    def _set(self, job_id: str, **fields) -> None:
        with self._lock:
            self._jobs[job_id].update(fields)

    def running(self, job_id: str, progress: str) -> None:
        self._set(job_id, state="running", progress=progress)

    def done(self, job_id: str, result: Any) -> None:
        self._set(job_id, state="done", result=result)

    def failed(self, job_id: str, reason: str) -> None:
        self._set(job_id, state="failed", reason=reason)

    def get(self, job_id: str) -> dict | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return dict(job) if job else None
