# 0006. Governança no gateway: chave virtual por consumidor, com orçamento e limite de requisições

- Status: aceita
- Data: 2026-11-27
- Nível: solução

## Contexto

Na v1 a aplicação usa as chaves dos providers diretamente e não há limite de gasto nem de volume (Dor 1: US$ 0,85 gastos num relatório que ninguém recebeu). A política corporativa (ADR 0007) exige que só o gateway tenha as credenciais e que o helpdesk tenha teto mensal. O requisito 5 pede pelo menos uma chave com orçamento e uma com limite de requisições, com a recusa acontecendo antes de chegar ao provider.

O LiteLLM não conhece o preço dos modelos simulados: sem preço declarado, calcula custo zero e nenhum orçamento estoura.

## Opções consideradas

1. Limites na aplicação (contador próprio).
2. Chaves virtuais do LiteLLM com `max_budget`/`budget_duration` e `rpm_limit`, com preço por token declarado por destino.
3. Limite só por chave mestra.

## Decisão

Opção 2. As chaves são declaradas em `gateway/keys.yaml` e criadas/atualizadas a cada subida por `gateway/entrypoint.py` (sem passo manual):

| Chave | Valor | Uso | Orçamento | Limite |
|---|---|---|---|---|
| `helpdesk-app` | `GATEWAY_APP_KEY` (`.env`) | a aplicação | US$ 50 a cada 30 dias (ADR 0007) | 600 req/min |
| `demo-budget` | `sk-demo-budget-0001` | roteiro de governança | US$ 0,0001 (uma classificação custa ~US$ 0,000145) | - |
| `demo-rpm` | `sk-demo-rpm-0001` | roteiro de governança | - | 2 req/min |

- A chave da aplicação só pode usar os quatro nomes lógicos (`models`).
- Os preços por token de cada destino estão em `gateway/config.yaml` (`input_cost_per_token`/`output_cost_per_token`), copiados de `provider-fake/README.md`. Com isso o gasto é real: uma chamada `classify` no `gpt-fake-large` (15 tokens de entrada, 11 de saída) custa US$ 0,000145.
- As chaves de demonstração existem para que o roteiro possa ser executado sem esgotar a chave da aplicação. O gasto da `demo-budget` volta a zero a cada subida do gateway (`spend: 0` no arquivo), e o roteiro do README também zera o gasto antes de rodar.

## Consequências

- Recusas acontecem no gateway, antes do provider: orçamento estourado → `429 budget_exceeded`; acima do limite → `429` "Rate limit exceeded". Para a aplicação, as duas viram `503` com motivo.
- O gasto acumulado fica no Postgres do gateway (ADR 0008) e sobrevive a restarts do gateway.
- Novo consumidor de IA = nova chave em `keys.yaml`, com o seu orçamento.

## Evidência

Roteiro de governança do README, executado:

- `demo-budget`: 1ª chamada `200` (gasto US$ 0,000145 > US$ 0,0001); 2ª e 3ª chamadas `429` com `Budget has been exceeded! ... Current cost: 0.000145, Max budget: 0.0001`, em ~10 ms. `/admin/calls` registrou só 1 chamada.
- `demo-rpm`: duas chamadas `200`, a 3ª e a 4ª `429` com `Rate limit exceeded ... Limit type: requests. Current limit: 2`. `/admin/calls` registrou só 2 chamadas.
