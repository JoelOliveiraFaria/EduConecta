# CLI do orquestrador

Cliente de linha de comandos que envia instruções em linguagem natural ao
orquestrador (`POST /v1/instructions`), mostra o plano e pede confirmação antes
de aplicar. Autentica-se com o JWT de administrador emitido pelo serviço Auth.

Exemplo previsto:

    educonecta "Escala o serviço de autenticação para 4 réplicas"

Por implementar (passo 8 do plano).
