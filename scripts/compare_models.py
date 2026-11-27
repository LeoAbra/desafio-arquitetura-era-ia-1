"""Compara large x mini direto no provider-fake, para as quatro tarefas.

Evidência do ADR de fallback com modelo fraco. Uso (com o compose no ar):
    python scripts/compare_models.py [--provider-url http://localhost:8090]
"""
import argparse
import json
import pathlib
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
KEYS = {"openai": "sk-fake-openai-0001", "anthropic": "sk-ant-fake-0001"}
PAIRS = {"openai": ("gpt-fake-large", "gpt-fake-mini"), "anthropic": ("claude-fake-large", "claude-fake-mini")}


def call(base: str, provider: str, model: str, task: str, content: str) -> tuple[str, float]:
    prompt = f"TASK: {task}\n{content}"
    if provider == "openai":
        url = f"{base}/openai/v1/chat/completions"
        body = {"model": model, "messages": [{"role": "user", "content": prompt}]}
        headers = {"Authorization": f"Bearer {KEYS['openai']}"}
    else:
        url = f"{base}/anthropic/v1/messages"
        body = {"model": model, "max_tokens": 2000, "messages": [{"role": "user", "content": prompt}]}
        headers = {"x-api-key": KEYS["anthropic"], "anthropic-version": "2023-06-01"}
    request = urllib.request.Request(url, json.dumps(body).encode(), {**headers, "Content-Type": "application/json"})
    start = time.monotonic()
    data = json.load(urllib.request.urlopen(request, timeout=120))
    elapsed = time.monotonic() - start
    text = data["choices"][0]["message"]["content"] if provider == "openai" else data["content"][0]["text"]
    return text, elapsed


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider-url", default="http://localhost:8090")
    args = parser.parse_args()
    tickets = [json.loads(line) for line in (ROOT / "data" / "tickets.jsonl").open(encoding="utf-8")]
    sample = tickets[:200]

    def per_ticket(task: str) -> None:
        for provider, (large, mini) in PAIRS.items():
            same, total, t_large, t_mini, examples = 0, 0, 0.0, 0.0, []
            for ticket in sample[:40]:
                a, ta = call(args.provider_url, provider, large, task, ticket["text"])
                b, tb = call(args.provider_url, provider, mini, task, ticket["text"])
                total += 1
                same += a == b
                t_large += ta
                t_mini += tb
                if a != b and len(examples) < 2:
                    examples.append((ticket["id"], a[:120], b[:120]))
            print(f"{task:8} {provider:9} saídas idênticas large=mini: {same}/{total} "
                  f"| tempo médio large {t_large / total:.2f}s, mini {t_mini / total:.2f}s")
            for ident, a, b in examples:
                print(f"    {ident}\n      large: {a!r}\n      mini : {b!r}")

    for task in ("classify", "extract"):
        per_ticket(task)

    # suggest: tamanho do texto
    for provider, (large, mini) in PAIRS.items():
        text = sample[0]["text"]
        a, ta = call(args.provider_url, provider, large, "suggest", text)
        b, tb = call(args.provider_url, provider, mini, "suggest", text)
        print(f"suggest  {provider:9} large: {len(a)} caracteres em {ta:.1f}s | mini: {len(b)} caracteres em {tb:.1f}s")

    # topics: um lote de 150 tickets
    batch = "\n".join(f"[{t['id']}] {t['text']}" for t in tickets[:150])
    for provider, (large, mini) in PAIRS.items():
        a, ta = call(args.provider_url, provider, large, "topics", batch)
        b, tb = call(args.provider_url, provider, mini, "topics", batch)
        print(f"topics   {provider:9} large=mini: {a == b} | large {ta:.1f}s, mini {tb:.1f}s")


if __name__ == "__main__":
    main()
