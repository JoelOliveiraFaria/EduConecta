"""Ponto de entrada do serviço auth — cria a app e regista os controllers.

Não deve crescer com lógica de negócio: valida input e acede a dados fazem
parte de controllers/ e models/, respetivamente.
"""

import logging
import re
import secrets
import time

from quart import Quart, g, request

import db
from controllers.auth_controller import bp as auth_bp
from controllers.docs_controller import bp as docs_bp
from controllers.health_controller import bp as health_bp

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = Quart(__name__)
app.json.ensure_ascii = False
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024

app.register_blueprint(health_bp)
app.register_blueprint(docs_bp)
app.register_blueprint(auth_bp)

_ID_VALIDO = re.compile(r"[A-Za-z0-9._-]{1,64}")


@app.before_request
async def iniciar_pedido():
    """Aproveita o X-Request-Id enviado pelo gateway (se for válido) ou cria um."""
    g.inicio = time.perf_counter()
    recebido = request.headers.get("X-Request-Id", "")
    g.pedido_id = recebido if _ID_VALIDO.fullmatch(recebido) else secrets.token_hex(16)


@app.after_request
async def concluir_pedido(resposta):
    """Devolve o X-Request-Id e regista uma linha por pedido.

    Só se regista método, caminho, estado e duração: nunca o corpo, os cabeçalhos
    nem a query string, para não deixar palavras-passe ou tokens nos logs.
    """
    pedido_id = getattr(g, "pedido_id", "-")
    resposta.headers["X-Request-Id"] = pedido_id

    duracao = (time.perf_counter() - getattr(g, "inicio", time.perf_counter())) * 1000
    app.logger.info(
        "%s %s -> %s em %.0f ms (pedido %s)",
        request.method, request.path, resposta.status_code, duracao, pedido_id,
    )
    return resposta


@app.after_serving
async def fechar_ligacoes():
    """Encerramento limpo (SIGTERM do Kubernetes): o Hypercorn deixa acabar os
    pedidos em curso e só depois fechamos a ligação ao MongoDB."""
    await db.client.close()
