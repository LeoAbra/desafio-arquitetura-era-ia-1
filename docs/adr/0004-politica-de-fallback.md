# 0004. Política de fallback: técnico para todas as capacidades, modelo fraco só onde uma resposta pior ainda serve

- Status: aceita
- Data: 2026-11-27
- Nível: solução

## Contexto

Na v1, com a `openai` em `error_500`, F1 e F4 respondem `500` depois de 3 tentativas no mesmo modelo, sem tentar o outro provider, que estava saudável (Dor 3). Os dois `large` são equivalentes (mesma saída), então o outro provider é um substituto perfeito.

Quando não há nenhum `large`, a pergunta é de produto: uma resposta pior é melhor que nenhuma, para quem consome a feature? Evidência medida no provider simulado (`python scripts/compare_models.py`, 40 tickets por tarefa, chamadas diretas ao provider):

| Tarefa | Large × mini | Tempo large / mini |
|---|---|---|
| `classify` | 40/40 saídas idênticas, nos dois providers | 1,1 s / 0,4 s |
| `topics` (lote de 150) | saída idêntica, nos dois providers | 9,8 s / 2,7 s |
| `suggest` | o mini gera 1.066 caracteres contra 2.402 (44% do texto), com a mesma abertura e os mesmos passos | 15,8 s / 2,1 s |
| `extract` | 9/40 diferentes: o mini pega o primeiro número de 6 dígitos (TK-00002: nota fiscal `#530720` no lugar do pedido `#605065`) e nunca identifica o produto (TK-00007: `null` no lugar de `notebook 14 polegadas`) | 1,1 s / 0,4 s |

## Opções consideradas

1. Só fallback técnico (outro provider), sem modelo fraco em nenhuma feature.
2. Fallback técnico em todas e modelo fraco em todas.
3. Fallback técnico em todas e modelo fraco decidido feature a feature pela evidência.

Onde mora: no gateway (`router_settings.fallbacks`) ou na aplicação.

## Decisão

Opção 3, no gateway. Cadeia por capacidade em `gateway/config.yaml`: primário → `<nome>-fallback` (o `large` do outro provider) → `<nome>-weak` (só onde decidido). Cada destino tem até 3 tentativas (ADR 0005).

### F1 Classificar ticket: aceita modelo fraco (`openai/gpt-fake-mini`)

O mini devolveu a mesma classificação em 40/40 tickets. O cliente está esperando a confirmação de abertura do ticket; falhar aqui travaria a abertura por um problema que não muda o resultado. Resposta: `200` com a classificação.

### F2 Sugerir resposta: aceita modelo fraco (`anthropic/claude-fake-mini`)

O mini gera um texto mais curto (44%), mas correto na abertura e nos passos para a categoria. Quem consome é um atendente humano que revisa e edita antes de enviar: um rascunho menor é melhor que tela vazia, e o erro é corrigido por quem lê. Resposta: `200` em streaming, texto menor.

### F3 Relatório de temas: aceita modelo fraco (`anthropic/claude-fake-mini`)

O mini produziu exatamente o mesmo agrupamento por tema no lote de 150 tickets. O relatório é interno e agregado. Resposta: a tarefa termina em `done` e o relatório tem o mesmo conteúdo.

### F4 Extrair dados do pedido: NÃO aceita modelo fraco, falha explicitamente

O mini errou 22% das extrações (9/40) de forma silenciosa: devolve um `order_number` no formato válido (`#530720`), que passa pela validação, só que é a nota fiscal. Quem consome é uma automação de troca sem revisão humana: um campo errado gera uma troca errada, que custa frete, estoque e cliente. Uma falha explícita deixa o ticket para tratamento posterior; um dado errado vira prejuízo. Resposta: `503` com `{"detail": "IA indisponível para 'helpdesk-extract': ..."}`.

## Consequências

- Com o provider primário fora, as quatro features continuam respondendo com o `large` do outro provider (mesma saída), ao custo de mais latência (~5 a 7 s com `error_500`, pelas tentativas no primário).
- Sem nenhum `large`, F1, F2 e F3 degradam (mais barato e mais rápido, com a qualidade medida acima) e F4 para de forma visível.
- O modelo fraco de F2 e F3 está no mesmo provider do primário: se esse provider inteiro cair e o `large` do outro também, não há mini disponível. Aceito, porque o cenário exigido ("os dois `large` fora") é coberto, e um terceiro destino aumentaria a espera da F1 além do limite de 15 s.

## Evidência

Tabela de fallback do README verificada por `tests/acceptance` e `/admin/calls`:

- `openai` em `error_500`, F1: `openai gpt-fake-large 500` ×3, depois `anthropic claude-fake-large 200`; resposta `200` em 6,7 s.
- `gpt-fake-large` e `claude-fake-large` em `error_500`:
  - F1 `200` em 10,5 s. `/admin/calls`: 3× `gpt-fake-large 500`, 3× `claude-fake-large 500`, `gpt-fake-mini 200`.
  - F2 `200` stream completo. Último destino `claude-fake-mini 200`.
  - F3 `done`. Último destino `claude-fake-mini 200`.
  - F4 `503` em 9 s. Só chamadas a `large`, nenhuma a mini.
