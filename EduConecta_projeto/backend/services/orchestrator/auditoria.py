"""Auditoria: uma linha JSON por decisão, em stdout.

Regista quem pediu (só o id), o que se entendeu (ação, serviço, parâmetros) e o
resultado. Não guarda o texto livre da instrução nem cabeçalhos, por isso não
fica nenhum segredo que alguém tenha escrito ou enviado por engano.
"""

import json
import logging
from datetime import datetime, timezone

logger = logging.getLogger("auditoria")


def registar(evento, utilizador=None, pedido_id=None, **campos):
    linha = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "evento": evento,
        "utilizador": utilizador,
        "pedido": pedido_id,
        **campos,
    }
    logger.info(json.dumps(linha, ensure_ascii=False, default=str))
    return linha
