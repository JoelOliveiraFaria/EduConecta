# Orquestrador IA

Microsserviço que recebe instruções em linguagem natural e as aplica no cluster
Kubernetes (namespace `educonecta`). Passo 8 do plano; secção 2.3 do enunciado.

Fluxo: o LLM (Gemini, Groq ou simulado) só traduz a frase para um JSON com
esquema fixo; os guardrails (código deste serviço) decidem se é permitido; segue-se
um dry-run, a confirmação e a aplicação com o cliente `kubernetes`, com auditoria.

API prevista: `POST /v1/instructions`.

Por implementar.
