# 0001. Colocar um AI Gateway self-hosted (LiteLLM Proxy) entre a aplicação e os providers

- Status: aceita
- Data: 2026-11-27
- Nível: solução

## Contexto

Na v1 a aplicação depende dos detalhes mais voláteis da IA: o SDK e o formato de cada provider, o nome físico do modelo e a credencial (`app/helpdesk/llm.py`, `app/helpdesk/config.py`). A métrica mostra isso: `llm` com Ca=4, A=0, D=0,80 e `config` com Ca=6, D=1,00, os dois na zona de dor. O diagnóstico mostrou os efeitos: trocar um modelo exige rebuild (Dor 4), um provider fora do ar derruba metade do helpdesk sem fallback (Dor 3), e não existe ponto único para limitar custo.

A borda (`edge/`) é o proxy da empresa e não pode ser alterada; ela não entende nada de LLM.

## Opções consideradas

1. Biblioteca dentro da aplicação (ex.: SDK do LiteLLM ou uma camada própria) com roteamento, retry e fallback.
2. AI Gateway self-hosted como serviço próprio no compose (LiteLLM Proxy), entre `app` e `provider-fake`.
3. Outro gateway self-hosted (ex.: Portkey OSS, Kong AI Gateway).
4. Gateway SaaS (vetado pelo enunciado: o avaliador precisa subir tudo localmente).

## Decisão

Opção 2, com a imagem `ghcr.io/berriai/litellm:v1.102.1` (versão testada pelo provider-fake).

Posição na cadeia: `cliente → edge (nginx :8000) → app (:8080) → gateway (:4000) → provider-fake (:8090)`. O gateway fica atrás da aplicação, não na frente: a borda continua encaminhando tudo para `app`, e só a aplicação fala com o gateway, por uma API única no formato OpenAI (`/v1/chat/completions`), com nomes lógicos e a chave virtual dela.

Motivos:

- Inversão de dependência aplicada à IA: a aplicação pede uma capacidade; o modelo físico, o provider, a credencial, o custo, os limites e a resiliência saem de cada serviço e vão para um lugar só (ADRs 0002, 0004, 0005, 0006).
- A opção 1 resolveria o código, mas deixaria credenciais e configuração dentro da aplicação: trocar modelo continuaria sendo deploy do `app`.
- LiteLLM já entrega o que o requisito 5 pede (nomes lógicos, chaves virtuais com orçamento e RPM, retry com backoff, fallback entre grupos de modelos, preço por token configurável) e foi o visto no curso; as outras opções exigiriam mais peças para o mesmo efeito.

## Consequências

- Melhor: `app/` não tem nome de modelo físico nem chave de provider; trocar modelo é configuração do gateway + `docker compose restart gateway`; toda chamada fica registrada e contabilizada num ponto.
- Pior: mais um salto de rede (~30-50 ms medidos por chamada) e mais um serviço crítico; o gateway precisa de banco para chaves virtuais (ADR 0008).
- Limitações encontradas e como foram tratadas:
  - O LiteLLM não conhece o preço dos modelos simulados; os preços do `provider-fake/README.md` estão declarados por destino em `gateway/config.yaml` (sem isso o custo seria zero e o orçamento nunca estouraria).
  - Depois de o `provider-fake` ser recriado, o LiteLLM manteve conexões/DNS antigos e respondia `Connection error`. Resolvido no compose com `depends_on.provider-fake.restart: true`.
  - As chaves virtuais não podem ser declaradas no `config.yaml` do LiteLLM; são criadas pela API de administração em `gateway/entrypoint.py`, na subida, sem passo manual.

## Evidência

- `grep -rE "gpt-fake|claude-fake" app/` e `grep -rE "FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY|sk-fake-openai|sk-ant-fake" app/` não retornam nada.
- `docker compose exec app env` mostra só `GATEWAY_URL` e `GATEWAY_API_KEY` (nenhuma chave de provider); `docker compose config` mostra o serviço `app` sem `env_file`.
- `/admin/calls` registra cada chamada das features com o modelo físico que o gateway escolheu.
