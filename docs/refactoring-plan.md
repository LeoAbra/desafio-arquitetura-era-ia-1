# Plano de refatoração: do `v1-coupled` ao `v2-decoupled`

Juízes do processo, ambos determinísticos:

- **Testes**: `python -m pytest tests/characterization -q` (17 testes, pela borda). Passar sem alteração na suíte é condição para aceitar qualquer passo.
- **Métrica**: `python metrics/coupling.py app/helpdesk <nome>` (régua do requisito 3). Cada passo é medido; o plano só avança quando a métrica confirma o que o passo prometia.

## 1. Ponto de partida (medição da `v1-coupled`)

| component | ca | ce | i | a | d | leitura |
|---|---|---|---|---|---|---|
| classification | 1 | 3 | 0.75 | 0.00 | 0.25 | importa `llm` e `config` concretos |
| config | 6 | 0 | 0.00 | 0.00 | 1.00 | **zona de dor**: mistura chaves, URLs e nomes físicos (voláteis) com parâmetros estáveis, e 6 módulos dependem dele |
| extraction | 1 | 3 | 0.75 | 0.00 | 0.25 | idem `classification` |
| llm | 4 | 1 | 0.20 | 0.00 | 0.80 | **zona de dor**: o detalhe mais volátil do sistema (SDK, provider, formato, credencial), concreto, e 4 features dependem dele |
| main | 0 | 5 | 1.00 | 0.00 | 0.00 | ponto de composição, instável por definição |
| report | 1 | 4 | 0.80 | 0.00 | 0.20 | importa `llm`, `config` e `tickets` concretos |
| schemas | 5 | 0 | 0.00 | 0.00 | 1.00 | zona de dor pela fórmula, mas são tipos de valor do contrato (ver seção 2) |
| suggestion | 1 | 3 | 0.75 | 0.00 | 0.25 | idem `classification` |
| tickets | 1 | 1 | 0.50 | 0.00 | 0.50 | na fronteira; lê arquivo concreto e importa `config` |

D médio: 0,47. Três componentes na zona de dor (`config`, `llm`, `schemas`).

## 2. Componentes-alvo e estratégia (plano original)

| Componente | Problema medido | Estratégia | Resultado esperado |
|---|---|---|---|
| `llm` | Ca=4, A=0, D=0,80 | **Inverter a dependência**: as features passam a depender de uma abstração (`ports.LLMGateway`, um `typing.Protocol` com `complete` e `stream`). O único código que fala com a rede vai para `adapters.gateway`, um cliente do AI Gateway (formato OpenAI) que conhece só nomes lógicos e a chave do gateway. `llm` deixa de existir. | `ports`: A=1, D≈0. `adapters.gateway`: Ca=1 (só `main`), fora da zona de dor. |
| `config` | Ca=6, D=1,00 | **Reduzir Ca e tirar o volátil**: nomes físicos e chaves saem da aplicação (vão para `gateway/`); sobram URL e chave do gateway, nomes lógicos e parâmetros do relatório. | Ca cai; esperamos tirar `config` da zona de dor só por sair o volátil. |
| features (`classification`, `suggestion`, `extraction`, `report`) | dependem de `llm` e `config` concretos | **Compor em vez de importar**: cada feature recebe a porta (`LLMGateway`) por parâmetro; `main` monta. | Ce das features passa a apontar só para `ports` e `schemas`. |
| `tickets` | D=0,50, importa `config` | **Inverter a dependência**: `report` depende de `ports.TicketSource`; a leitura do JSONL vira um adaptador (`adapters.tickets`) que recebe o caminho do arquivo. | `report` não conhece arquivo; `adapters.tickets` implementa a porta. |
| `schemas` | Ca=5, D=1,00 | **Nenhuma**: tipos de valor do contrato HTTP, fixo por enunciado. Declarar no ADR da métrica como estável por natureza. | Continua na zona pela fórmula; exceção declarada. |
| `main` | I=1 | Continua sendo o ponto de composição: único lugar que conhece `adapters.*` e `config`. | I=1, D=0. |

## 3. Critério de pronto (baseado na métrica e nos testes)

1. Nenhum componente na zona de dor (A < 0,5, I < 0,5 e D ≥ 0,5), exceto os declarados no ADR da métrica como estáveis por natureza. O componente que chama o gateway e os das features **não** podem ser exceção.
2. Exatamente um componente fala com o gateway (`adapters.gateway`), com Ca=1 (só `main`); nenhuma feature o importa.
3. Cada feature tem D ≤ 0,35 e não importa nenhum `adapters.*`.
4. D médio menor que o da v1 (0,47).
5. Suíte de caracterização 17/17 sem alteração (`git diff v1-coupled -- tests/characterization/` vazio).
6. `grep -rE "gpt-fake|claude-fake" app/` e `grep -rE "FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY|sk-fake-openai|sk-ant-fake" app/` vazios; `/admin/calls` mostra os mesmos modelos `large` da v1 para cada feature.

## 4. Piloto: componente `llm`

Escolha: `llm` é o componente com o problema mais grave e mais concentrado (o único que conhece SDK, provider, modelo e credencial) e o que destrava o requisito do gateway. Escopo do piloto: só ele e o mínimo nos chamadores para compilar.

O que foi feito:

- `ports.py` com `LLMGateway(Protocol)` (`complete(capability, task, content, max_tokens)`).
- `adapters/gateway.py` com `GatewayClient(LLMGateway)`: cliente do SDK `openai` apontado para o LiteLLM (`GATEWAY_URL`), com a chave virtual da aplicação (`GATEWAY_API_KEY`).
- `llm.py` removido; as features recebem o `LLMGateway` por parâmetro e `main.py` monta o `GatewayClient`.
- `config.py` perdeu as chaves, as base URLs e os nomes físicos; ganhou a URL/chave do gateway e os nomes lógicos (`helpdesk-classify`, `helpdesk-suggest`, `helpdesk-topics`, `helpdesk-extract`).
- `gateway/config.yaml` mapeia cada nome lógico para o mesmo `large` da v1; `compose.yaml` tira o `env_file` do `app`.

Medição antes e depois do piloto (`metrics/results/pilot-llm.csv`):

| component | antes (v1) ca/ce/i/a/d | depois do piloto ca/ce/i/a/d |
|---|---|---|
| llm | 4 / 1 / 0.20 / 0.00 / **0.80** | removido |
| ports | não existia | 5 / 0 / 0.00 / 1.00 / 0.00 |
| adapters.gateway | não existia | 1 / 1 / 0.50 / 0.00 / 0.50 |
| config | 6 / 0 / 0.00 / 0.00 / **1.00** | 6 / 0 / 0.00 / 0.00 / **1.00** |
| classification, extraction, suggestion | 1 / 3 / 0.75 / 0.00 / 0.25 | 1 / 3 / 0.75 / 0.00 / 0.25 |
| report | 1 / 4 / 0.80 / 0.00 / 0.20 | 1 / 4 / 0.80 / 0.00 / 0.20 |
| main | 0 / 5 / 1.00 / 0.00 / 0.00 | 0 / 7 / 1.00 / 0.00 / 0.00 |

Testes: 17/17 passando sem alteração; `/admin/calls` mostra os mesmos modelos físicos da v1 por feature, agora chamados pelo gateway. `grep` de nomes físicos e chaves em `app/` vazio.

O que o piloto mostrou:

1. A inversão funcionou para `llm`: a parte volátil saiu da zona de dor e a abstração nova (`ports`) nasceu na Main Sequence (A=1, I=0).
2. **`config` não se mexeu** (Ca=6, D=1,00). A hipótese do plano original ("tirando o volátil, `config` sai da zona") estava errada: o problema medido não é o que `config` contém, é quantos componentes o importam. As features continuam buscando nele o nome da capacidade e os parâmetros.
3. As features continuam importando um módulo concreto (`config`) e `report` continua importando `tickets`, que lê arquivo.
4. Operação: depois de o `provider-fake` ser recriado (mudança no `.env`), o LiteLLM manteve conexões/DNS antigos e passou a responder `Connection error`. Resolvido no compose com `depends_on.provider-fake.restart: true`.

## 5. Revisões do plano

### Revisão 1 (depois do piloto): `config` deixa de ser lido pelas features

- **Antes**: tirar o volátil de `config` e esperar que ele saísse da zona.
- **Agora**: atacar o Ca. (a) O nome da capacidade passa a ser uma constante da própria feature: é parte do que a feature é ("classificar pede `helpdesk-classify`"), enquanto o modelo físico continua no gateway. (b) Parâmetros operacionais (tamanho de lote, `max_tokens`, caminho do arquivo, URL e chave do gateway) são injetados pelo ponto de composição. Só `main` importa `config`.
- **Consequência medida esperada**: `config` com Ca=1. Pela fórmula ele continua na zona (Ce=0, A=0), então a revisão também decide: depois que o volátil saiu para `gateway/`, `config` é um componente concreto que quase nunca muda (lê duas variáveis de ambiente e guarda constantes do contrato). Ele entra no ADR da métrica como estável por natureza, ao lado de `schemas`. Não é o componente que chama o gateway nem uma feature, então a exceção é permitida.
- **Critério de pronto ajustado**: item 1 passa a aceitar exatamente `schemas` e `config` como exceções declaradas.

### Revisão 2 (depois do piloto): retries em um lugar só

- O `GatewayClient` do piloto usa o SDK com os padrões (`max_retries=2`, 600 s). Quando o gateway ganhar retry (requisito 5), as tentativas se multiplicariam (3 do SDK × as do gateway), o que o `/admin/calls` mostraria na hora.
- **Agora**: o adaptador fixa `max_retries=0` e um timeout explícito por chamada; retry, backoff e fallback ficam só no gateway. Sem efeito na suíte (modo normal), então pode entrar antes da tag.

## 6. Handoff para o agente de IA

Agente: Claude Code (Claude Opus 5.5). O piloto e as revisões foram conduzidos na sessão principal; a escala (seção 5 aplicada às quatro features, a `tickets` e ao adaptador) foi entregue a um subagente separado, sem acesso à conversa, só ao repositório e ao brief.

### O que foi entregue ao agente

Um brief fechado, com o objetivo, o que já estava feito e o critério de aceite:

1. Ler `docs/refactoring-plan.md` (seções 2 a 5) e todo `app/helpdesk/`.
2. Revisão 1: nenhuma feature importa `config`; a capacidade lógica vira constante `CAPABILITY` da feature; `MAX_OUTPUT_TOKENS`, `TICKETS_PER_CALL`, caminho do arquivo, URL e chave do gateway são injetados por `main.py`, o único que importa `config`.
3. Inverter `tickets`: `ports.TicketSource(Protocol)` e `adapters/tickets.py` com `JsonlTicketSource(TicketSource)`; apagar `tickets.py`.
4. Revisão 2: `GatewayClient` com `max_retries=0` e timeout explícito.
5. Restrições: só `app/`; comportamento HTTP idêntico (rotas, status, corpos, mensagens de erro); nenhum nome físico ou chave; nada de imports só para mexer na métrica.
6. Verificação obrigatória no fim: rebuild do `app`, `pytest tests/characterization -q` (17 passed) e `python metrics/coupling.py app/helpdesk agent-scale`, com as saídas no relatório. Sem commit.

### Como testes e métrica decidiram

O relatório do agente foi tratado como hipótese, não como prova. Na sessão principal:

- **Revisão do diff**: as features só importam `ports` e `schemas`; `main` é o único que conhece `config` e `adapters.*`; a lógica do relatório e as mensagens de erro ficaram iguais. As decisões que o agente tomou sozinho (parâmetros de função em vez de classes; nome `source` do parâmetro) foram aceitas por serem as mais simples que cumprem o critério.
- **Testes** (rodados de novo, com rebuild de todo o compose): `17 passed`. `git diff v1-coupled -- tests/characterization/` vazio.
- **Métrica** (rodada de novo, `metrics/results/v2-decoupled.csv`), comparada item a item com a seção 3:

| Critério | Resultado | Aceito? |
|---|---|---|
| 1. Zona de dor só com exceções declaradas | só `config` e `schemas` (as duas previstas na Revisão 1) | sim |
| 2. Um componente chama o gateway, Ca=1 | `adapters.gateway`: Ca=1 (só `main`) | sim |
| 3. Features com D ≤ 0,35, sem `adapters.*` | as quatro com I=0,67, A=0, D=0,33 | sim |
| 4. D médio < 0,47 | 0,43 | sim |
| 5. Suíte sem alteração | 17/17, diff vazio | sim |
| 6. Greps e `/admin/calls` | greps vazios; mesmos `large` da v1 por feature | sim |

Nada foi rejeitado nesta rodada. O ponto de rejeição combinado era objetivo: qualquer teste falhando, qualquer feature importando `config`/`adapters`, ou um componente novo na zona de dor sem ser `config`/`schemas`.

## 7. Resultado na `v2-decoupled`

| component | ca | ce | i | a | d |
|---|---|---|---|---|---|
| adapters.gateway | 1 | 1 | 0.50 | 0.00 | 0.50 |
| adapters.tickets | 1 | 1 | 0.50 | 0.00 | 0.50 |
| classification | 1 | 2 | 0.67 | 0.00 | 0.33 |
| config | 1 | 0 | 0.00 | 0.00 | 1.00 (exceção declarada) |
| extraction | 1 | 2 | 0.67 | 0.00 | 0.33 |
| main | 0 | 8 | 1.00 | 0.00 | 0.00 |
| ports | 6 | 0 | 0.00 | 1.00 | 0.00 |
| report | 1 | 2 | 0.67 | 0.00 | 0.33 |
| schemas | 5 | 0 | 0.00 | 0.00 | 1.00 (exceção declarada) |
| suggestion | 1 | 2 | 0.67 | 0.00 | 0.33 |

O que saiu de onde: `llm` (zona de dor) virou uma abstração estável (`ports`, na Main Sequence) e um detalhe instável com um único dependente (`adapters.gateway`); `config` perdeu 5 dependentes e todo o conteúdo volátil; as features deixaram de depender de concretos.

## 8. Depois da tag: a `main`

A mudança de modo de execução (F2 streaming, F3 assíncrono) e a resiliência/governança no gateway entraram depois da `v2-decoupled`, com o mesmo método: testes (caracterização atualizada para o contrato novo, com os mesmos snapshots de conteúdo, e `tests/acceptance` para os cenários de falha) e métrica (`metrics/results/main.csv`).

A estrutura nova seguiu o padrão validado no piloto: o estado das tarefas da F3 ficou atrás de uma porta (`ports.JobStore`, implementada por `adapters.jobs`) e a feature `report` continua dependendo só de `ports` e `schemas`. Resultado medido: mesmas exceções (`config`, `schemas`), `adapters.gateway` com Ca=1, features com D=0,33. Leitura completa no README (seção Métrica) e no ADR 0009.
