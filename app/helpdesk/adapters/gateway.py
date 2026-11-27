"""Único componente que fala com o AI Gateway (API compatível com OpenAI).

Conhece só a URL do gateway, a chave virtual da aplicação e nomes lógicos de capacidade.
Provider, modelo físico e credenciais dos providers ficam na configuração do gateway.
"""
from openai import OpenAI

from ..ports import LLMGateway


class GatewayClient(LLMGateway):
    def __init__(self, base_url: str, api_key: str, timeout: float = 120.0):
        # Sem retry no SDK: retry, backoff e fallback ficam só no gateway.
        self._client = OpenAI(base_url=base_url, api_key=api_key, max_retries=0, timeout=timeout)

    def complete(self, capability: str, task: str, content: str, max_tokens: int | None = None) -> str:
        extra = {"max_tokens": max_tokens} if max_tokens else {}
        response = self._client.chat.completions.create(
            model=capability,
            messages=[{"role": "user", "content": f"TASK: {task}\n{content}"}],
            **extra,
        )
        return response.choices[0].message.content
