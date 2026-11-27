"""Único componente que fala com o AI Gateway (API compatível com OpenAI).

Conhece só a URL do gateway, a chave virtual da aplicação e nomes lógicos de capacidade.
Provider, modelo físico, credenciais, retry, backoff e fallback ficam no gateway (ADR 0005):
aqui não há retry (max_retries=0), só um timeout explícito por capacidade, que limita o
tempo total que a aplicação espera pela cadeia de tentativas do gateway.
"""
from collections.abc import Iterator

import openai
from openai import OpenAI

from ..ports import LLMGateway


class GatewayError(Exception):
    """O gateway não entregou uma resposta (tentativas e fallbacks esgotados, timeout, recusa)."""

    def __init__(self, capability: str, message: str):
        super().__init__(message)
        self.capability = capability


class GatewayClient(LLMGateway):
    def __init__(self, base_url: str, api_key: str, timeouts: dict[str, float], default_timeout: float):
        self._client = OpenAI(base_url=base_url, api_key=api_key, max_retries=0, timeout=default_timeout)
        self._timeouts = timeouts
        self._default_timeout = default_timeout

    def _request(self, capability: str, task: str, content: str, max_tokens: int | None, stream: bool):
        extra = {"max_tokens": max_tokens} if max_tokens else {}
        return self._client.chat.completions.create(
            model=capability,
            messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
            stream=stream,
            timeout=self._timeouts.get(capability, self._default_timeout),
            **extra,
        )

    def complete(self, capability: str, task: str, content: str, max_tokens: int | None = None) -> str:
        try:
            response = self._request(capability, task, content, max_tokens, stream=False)
        except openai.APIError as error:
            raise GatewayError(capability, describe(error)) from error
        return response.choices[0].message.content

    def stream(self, capability: str, task: str, content: str, max_tokens: int | None = None) -> Iterator[str]:
        try:
            for chunk in self._request(capability, task, content, max_tokens, stream=True):
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        except openai.APIError as error:
            raise GatewayError(capability, describe(error)) from error


def describe(error: openai.APIError) -> str:
    if isinstance(error, openai.APITimeoutError):
        return "tempo limite esgotado esperando o gateway"
    if isinstance(error, openai.APIConnectionError):
        return "gateway inacessível"
    status = getattr(error, "status_code", None)
    if status:
        return f"gateway respondeu {status} (tentativas e fallbacks esgotados ou chamada recusada)"
    return "a geração foi interrompida no meio"
