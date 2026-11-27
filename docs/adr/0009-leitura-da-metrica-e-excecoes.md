# 0009. Ler a métrica de acoplamento com a régua fixa e declarar `schemas` e `config` como estáveis por natureza

- Status: aceita
- Data: 2026-11-27
- Nível: software

## Contexto

A refatoração usa a Main Sequence como critério de pronto (`docs/refactoring-plan.md`). O script `metrics/coupling.py` aplica a régua do requisito 3 sem variações: componente = módulo `.py` de `app/helpdesk/` (menos `__init__.py`); dependência = import que resolve para outro componente; I = Ce/(Ce+Ca); A = classes que herdam de `typing.Protocol`/`abc.ABC` ÷ classes; D = |A+I-1|. A medição da `v1-coupled` confere com a conta à mão (ex.: `llm`: Ca=4 (classification, extraction, report, suggestion), Ce=1 (config) → I=0,20, A=0, D=0,80).

A fórmula coloca na zona de dor (A < 0,5, I < 0,5, D ≥ 0,5) todo componente concreto do qual outros dependem e que não depende de ninguém, mesmo quando ele quase nunca muda.

## Opções consideradas

1. Zerar a zona de dor a qualquer custo (ex.: transformar `schemas` em Protocols, criar imports artificiais, fundir `config` em `main`).
2. Declarar exceções só onde o componente é concreto, estável de fato e não é nem o que chama o gateway nem uma feature.
3. Ignorar a métrica onde ela incomoda.

## Decisão

Opção 2. Na `main` ficam na zona de dor, e são declarados estáveis por natureza:

- **`schemas`** (Ca=5, Ce=0, I=0, A=0, D=1,00): os tipos de valor (pydantic) do contrato HTTP das quatro features. O enunciado fixa entradas e resultados ("as quatro features são fixas no que recebem e no resultado que produzem"); esses tipos mudam só se o contrato mudar. Abstraí-los não teria o que inverter: são dados, não comportamento.
- **`config`** (Ca=1, Ce=0, I=0, A=0, D=1,00): depois da refatoração guarda só a URL e a chave do gateway (lidas do ambiente), os tetos de espera e os parâmetros do relatório. Tudo que era volátil (nomes físicos de modelo, chaves e URLs de provider) saiu para `gateway/`. Só o ponto de composição (`main`) o importa.

Não são exceção, e estão fora da zona: o componente que chama o gateway (`adapters.gateway`: I=0,50, D=0,50) e as features (`classification`, `extraction`, `suggestion`, `report`: I=0,67, D=0,33).

A métrica foi usada para apontar onde olhar, não como alvo: nenhum import foi criado para mover um ponto. O piloto mostrou isso na prática. A primeira hipótese do plano ("tirando o volátil, `config` sai da zona") foi refutada pela medição (Ca continuou 6); a correção foi estrutural (as features pararam de ler um módulo global), não cosmética.

## Consequências

Leitura dos três gráficos (`metrics/results/*.svg`):

| Componente | v1-coupled (I, A, D) | v2-decoupled | main | O que mudou |
|---|---|---|---|---|
| `llm` | 0,20 / 0 / **0,80** | removido | removido | virou `ports.LLMGateway` (abstração) + `adapters.gateway` (detalhe) |
| `ports` | - | 0 / 1 / 0 | 0 / 1 / 0 | abstração estável na Main Sequence; Ca cresce (6 → 7) e D continua 0 |
| `adapters.gateway` | - | 0,50 / 0 / 0,50 | 0,50 / 0 / 0,50 | único componente que fala com o gateway; só `main` o importa |
| `config` | 0 / 0 / 1,00 (Ca=6) | 0 / 0 / 1,00 (Ca=1) | idem | perdeu o volátil e 5 dependentes; exceção declarada |
| `tickets` | 0,50 / 0 / 0,50 | `adapters.tickets` 0,50 / 0 / 0,50 | idem | implementa `ports.TicketSource` |
| features | 0,75-0,80 / 0 / 0,20-0,25 | 0,67 / 0 / 0,33 | idem | dependem só de `ports` e `schemas` (antes de `llm` e `config` concretos) |
| `adapters.jobs` | - | - | 0,50 / 0 / 0,50 | estado da F3, atrás de `ports.JobStore` (ADR 0010) |
| `main` | 1 / 0 / 0 | 1 / 0 / 0 | 1 / 0 / 0 | ponto de composição |

As features ficaram com D um pouco maior (0,25 → 0,33), porque o Ce delas caiu de 3 para 2. O número piorou e a estrutura melhorou: hoje elas dependem só de abstrações e tipos de valor, antes dependiam de dois concretos voláteis. É o tipo de leitura que a régua sozinha não faz.

## Evidência

- `python metrics/coupling.py <checkout>/app/helpdesk <nome>`; rodar o script da `main` sobre `git worktree add ../v1 v1-coupled` reproduz `metrics/results/v1-coupled.csv` byte a byte.
- `metrics/results/main.csv`: só `config` e `schemas` com A < 0,5, I < 0,5 e D ≥ 0,5.
- `grep -rn "adapters" app/helpdesk/{classification,extraction,suggestion,report}.py` não retorna nada.
