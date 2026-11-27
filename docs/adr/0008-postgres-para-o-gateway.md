# 0008. Adicionar um Postgres (serviço `db`) como armazenamento do gateway

- Status: aceita
- Data: 2026-11-27
- Nível: software

## Contexto

O requisito 5 exige que a aplicação use uma chave do próprio gateway (virtual key) e que exista pelo menos uma chave com orçamento e uma com limite de requisições, criadas sem passo manual. No LiteLLM Proxy, chaves virtuais, gasto acumulado (`spend`) e orçamentos só existem com um banco configurado (`database_url`); sem banco, só a master key funciona e não há orçamento por chave. O gasto também precisa sobreviver a um `docker compose restart gateway` (a troca de modelo do requisito 5 reinicia o gateway): se o gasto zerasse a cada restart, o orçamento seria inócuo.

## Opções consideradas

1. Sem banco: só a master key, sem chaves virtuais nem orçamento (não cumpre o requisito 5).
2. Postgres no compose (serviço `db`, imagem pública `postgres:16-alpine`), usado só pelo gateway.
3. Banco gerenciado externo (não cumpre a restrição de subir tudo localmente sem serviço externo).

## Decisão

Opção 2. O serviço `db` existe exclusivamente para o gateway guardar chaves virtuais, gastos e orçamentos (requisito 5: credenciais fora da aplicação e governança mínima). A aplicação não fala com ele.

As chaves são criadas sem passo manual por `gateway/entrypoint.py`: ele sobe o LiteLLM, espera o banco conectar (`/health/readiness`), cria ou atualiza cada chave declarada em `gateway/keys.yaml` pela API de administração e só então marca o gateway como saudável. O `app` depende do `gateway` saudável, então nunca sobe antes de a sua chave existir. Não foi preciso um serviço extra de provisionamento.

## Consequências

- Melhor: chaves, orçamentos e limites são configuração versionada (`gateway/keys.yaml`) aplicada a cada subida; o gasto persiste entre restarts do gateway.
- Pior: mais um container para operar; a primeira subida espera as migrações do LiteLLM no banco (~20 s).
- O volume do banco não é declarado: `docker compose down` apaga gastos e chaves, e a próxima subida recria as chaves. Para o escopo do desafio é aceitável; em produção seria um volume persistente com backup.

## Evidência

- `docker compose ps` mostra `db` saudável e o `gateway` dependendo dele.
- `docker compose logs gateway | grep "\[gateway\]"` mostra as chaves criadas/atualizadas na subida.
- `curl -s "localhost:4000/key/info?key=sk-helpdesk-app-0001" -H "Authorization: Bearer sk-gateway-master-0001"` devolve a chave com `spend`, `max_budget` e `rpm_limit`.
