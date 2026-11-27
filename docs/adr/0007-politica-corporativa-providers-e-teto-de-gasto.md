# 0007. Aceitar só providers com API compatível via gateway e fixar teto mensal de gasto com IA no helpdesk

- Status: aceita
- Data: 2026-11-27
- Nível: corporativa

## Contexto

Na v1 cada time escolheu o provider "que funcionou melhor no teste" e colocou a chave dentro da aplicação (`app/helpdesk/config.py:3-4`). Não havia limite de gasto: no diagnóstico, um único pedido de relatório mensal que o usuário já tinha abandonado (`504` na borda) consumiu 34 chamadas, 222 mil tokens de entrada e cerca de US$ 0,85, sem que ninguém percebesse (README, Dor 1). Com a mesma falha repetida por um painel que recarrega, o gasto escala sem teto.

Essas duas perguntas (com quais fornecedores a empresa aceita mandar dados de clientes, e quanto aceita gastar por mês com IA no atendimento) não são de um time nem de uma aplicação: valem para qualquer serviço que use IA e precisam de dono no nível da empresa.

## Opções consideradas

1. Deixar cada time escolher provider e controlar gasto na própria aplicação (situação da v1).
2. Política corporativa: lista de providers aceitos, acesso só pelo AI Gateway da empresa, e teto mensal por produto aplicado pelo gateway.
3. Contrato único com um só provider.

## Decisão

Opção 2.

- Providers aceitos para o helpdesk: `openai` e `anthropic` (os dois com contrato e tratamento de dados avaliados). Usar os dois é intencional: um é o fallback técnico do outro (ADR 0004). Um terceiro provider entra por decisão neste nível, não por configuração de um time.
- Nenhuma aplicação guarda chave de provider. Toda chamada de modelo passa pelo AI Gateway (ADR 0001), que é o único lugar com as credenciais.
- Teto de gasto do helpdesk: **US$ 50 por mês**, aplicado como orçamento da chave virtual da aplicação (`gateway/keys.yaml`, `max_budget: 50`, `budget_duration: 30d`). A conta: o relatório mensal completo custa ~US$ 0,85 e cada classificação/extração ~US$ 0,0002; US$ 50 cobre o volume de agosto (5.000 tickets × 3 chamadas curtas + sugestões + relatórios) com folga de mais de 5×, e corta um laço de falha antes de virar fatura relevante.
- Ao atingir o teto, o gateway recusa as chamadas (o helpdesk degrada para "IA indisponível"). Aumentar o teto é decisão do dono do orçamento, não do time.

Opção 3 foi descartada porque concentra a disponibilidade num só fornecedor (Dor 3 do diagnóstico). Opção 1 é a origem do problema.

## Consequências

- Melhor: gasto previsível e com dono; troca ou inclusão de provider passa a ser uma decisão explícita e auditável; credenciais saem dos serviços.
- Pior: o gateway vira dependência crítica de todos os serviços com IA (mitigado por ser self-hosted e simples de subir) e alguém precisa acompanhar o consumo do orçamento.
- Passa a ser necessário: revisar o teto quando o volume de tickets mudar.

## Evidência

- `gateway/keys.yaml`: chave `helpdesk-app` com `max_budget` e `budget_duration`.
- `curl -s localhost:4000/key/info?key=sk-helpdesk-app-0001 -H "Authorization: Bearer sk-gateway-master-0001"` mostra `max_budget`, `budget_duration` e o `spend` acumulado.
- `grep -rE "FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY|sk-fake-openai|sk-ant-fake" app/` não retorna nada.
- O roteiro de governança do README mostra o gateway recusando por orçamento sem chamar o provider.
