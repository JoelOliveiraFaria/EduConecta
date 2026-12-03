# CLI do orquestrador

Cliente de linha de comandos que envia instruções em linguagem natural ao orquestrador
(`POST /v1/instructions`), mostra o plano e pede confirmação antes de aplicar. Autentica-se
com o JWT de administrador emitido pelo Auth (login pelo Gateway). Só usa a biblioteca standard.

    # Num terminal: os dois port-forwards
    kubectl port-forward svc/gateway 8080:8080 -n educonecta
    kubectl port-forward svc/orchestrator 8091:8080 -n educonecta

    # Noutro:
    python educonecta.py "Escala o serviço de autenticação para 4 réplicas"
    python educonecta.py "Garante limites estritos de CPU no namespace"
    python educonecta.py "Mostra os pods"

Pergunta o email e a palavra-passe de um administrador (ou lê `EDUCONECTA_EMAIL` e
`EDUCONECTA_PASSWORD`). `--yes` aplica sem perguntar. `EDUCONECTA_GATEWAY` e `EDUCONECTA_API`
mudam os endereços (por defeito `http://localhost:8080` e `http://localhost:8091`).

Testes: `pip install -r requirements-dev.txt && python -m pytest`.
