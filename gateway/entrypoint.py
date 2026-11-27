"""Sobe o LiteLLM Proxy e provisiona as chaves virtuais declaradas em keys.yaml.

As chaves precisam existir sem passo manual: este processo espera o proxy ficar pronto
(banco conectado), cria ou atualiza cada chave pela API de administração (master key)
e só então marca o container como pronto (/tmp/gateway-ready, lido pelo healthcheck).
Idempotente: num restart, as chaves já existentes são atualizadas para o que está no arquivo.
"""
import json
import os
import pathlib
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

import yaml

HERE = pathlib.Path(__file__).resolve().parent
BASE = "http://127.0.0.1:4000"
MASTER = os.environ["LITELLM_MASTER_KEY"]
READY = pathlib.Path("/tmp/gateway-ready")


def api(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"{BASE}{path}", data=data, method=method, headers={
        "Authorization": f"Bearer {MASTER}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def resolve(value):
    if isinstance(value, str) and value.startswith("os.environ/"):
        return os.environ[value.removeprefix("os.environ/")]
    return value


def wait_ready(proxy: subprocess.Popen, seconds: int = 180) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if proxy.poll() is not None:
            sys.exit(f"[gateway] o LiteLLM terminou durante a subida (código {proxy.returncode})")
        try:
            status, body = api("GET", "/health/readiness")
            if status == 200 and body.get("db") == "connected":
                return
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            pass
        time.sleep(1)
    sys.exit("[gateway] o LiteLLM não ficou pronto a tempo")


def provision() -> None:
    spec = yaml.safe_load((HERE / "keys.yaml").read_text(encoding="utf-8"))
    for item in spec["keys"]:
        body = {k: resolve(v) for k, v in item.items()}
        status, _ = api("GET", f"/key/info?key={body['key']}")
        if status == 200:
            status, answer = api("POST", "/key/update", body)
            action = "atualizada"
        else:
            status, answer = api("POST", "/key/generate", body)
            action = "criada"
        if status != 200:
            sys.exit(f"[gateway] falha ao provisionar {item.get('key_alias')}: {status} {answer}")
        print(f"[gateway] chave {item.get('key_alias')} {action}", flush=True)


def main() -> None:
    READY.unlink(missing_ok=True)
    proxy = subprocess.Popen(["litellm", "--config", str(HERE / "config.yaml"), "--port", "4000"])
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda s, _f: proxy.send_signal(s))
    wait_ready(proxy)
    provision()
    READY.touch()
    sys.exit(proxy.wait())


if __name__ == "__main__":
    main()
