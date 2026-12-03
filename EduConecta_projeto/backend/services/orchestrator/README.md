# Orquestrador IA

Microsserviço que recebe instruções em linguagem natural e as aplica no cluster
Kubernetes (namespace `educonecta`). Passo 8 do plano; secção 2.3 do enunciado.

## Fluxo

1. `POST /v1/instructions` com `{"instrucao": "..."}` e o JWT de administrador do Auth.
2. O **LLM** (Gemini, ou simulado nos testes) só traduz a frase para um JSON de esquema fixo
   (`esquema.py`). Ao LLM segue apenas o texto da frase, nunca segredos.
3. O **esquema** rejeita tudo o que fugir do formato.
4. Os **guardrails** (`guardrails.py`) aprovam ou recusam, com motivo. Um pedido ambíguo
   não executa: pede clarificação.
5. O **planeador** (`planeador.py`) gera o manifesto, e o **dry-run no servidor** valida-o.
6. A resposta traz o plano (`aguarda_confirmacao`). Nada foi alterado.
7. `POST /v1/instructions/<plano_id>/confirm` aplica-o com o cliente `kubernetes`
   (`cluster.py`) e regista a auditoria (`auditoria.py`, sem segredos). Cada plano
   aplica-se uma só vez e expira ao fim de 10 minutos.

Um pedido recusado, ambíguo, fora do esquema ou com dry-run falhado não altera nada.

## Ações

Escalar réplicas (com um HPA ativo, fixa o mínimo do HPA, porque senão o HPA desfaz a alteração),
definir requests/limits, LimitRange e ResourceQuota do namespace, HPA, NetworkPolicy e consultas
só de leitura (pods, deployments, hpa, networkpolicies, limitranges, resourcequotas, events).

## Guardrails (ajustáveis por variáveis `GUARDRAILS_*`, preenchidas pelo chart)

Só o namespace `educonecta` e só recursos com a etiqueta `app.kubernetes.io/part-of=educonecta`;
tipos Deployment, HPA, NetworkPolicy, LimitRange e ResourceQuota (nunca Secrets, RBAC ou nós);
1 a 6 réplicas (o MongoDB, só 1); limits obrigatórios e tetos de CPU e memória; proibido apagar
recursos, mudar imagens, variáveis de ambiente ou `securityContext`; nenhuma NetworkPolicy isola o
Gateway nem corta o Auth da base de dados.

## Configuração

| Variável | Para quê |
|---|---|
| `LLM_PROVIDER` | `gemini` (por defeito) ou `simulado` |
| `GEMINI_API_KEY` | chave do Gemini, só num Secret. Sem ela o serviço arranca **degradado** (`/health/ready` diz `llm: degraded` e as instruções devolvem 503) |
| `GEMINI_MODEL` | por defeito `gemini-flash-lite-latest` |
| `AUTH_URL` | onde confirmar o JWT (`http://auth:8000`) |
| `GUARDRAILS_NAMESPACE`, `_REPLICAS_MIN`, `_REPLICAS_MAX`, `_CPU_MAX_MILICORES`, `_MEMORIA_MAX_BYTES` | limites |

## Limitações

- Corre com **1 réplica**: os planos à espera de confirmação vivem em memória.
- Alterações feitas pelo orquestrador podem ser revertidas por um `helm upgrade` (deriva entre Helm e IA).
- O RBAC não inclui `delete`, por isso mesmo que um guardrail falhasse não conseguiria apagar nada.

## Testes

    pip install -r requirements-dev.txt
    python -m pytest

Os testes usam um LLM, um cluster e um Auth simulados: não gastam quota nem tocam no cluster.
