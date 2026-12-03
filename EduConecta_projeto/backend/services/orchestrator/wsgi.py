"""Arranque do serviço: monta as dependências a partir do ambiente."""

import logging
import os

from app import criar_app
from autenticacao import AutenticadorAuth
from cluster import ClusterKubernetes
from guardrails import ConfigGuardrails
from llm import LLMIndisponivel, criar_llm

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("orquestrador")


def construir(ambiente):
    config = ConfigGuardrails.de_ambiente(ambiente)
    try:
        llm = criar_llm(ambiente)
    except LLMIndisponivel as erro:
        # Sem chave o serviço arranca em estado degradado: só as instruções param.
        logger.warning("LLM indisponível, arranque degradado: %s", erro)
        llm = None
    cluster = ClusterKubernetes(config.namespace)
    autenticador = AutenticadorAuth(ambiente.get("AUTH_URL", "http://auth:8000"))
    return criar_app(llm, cluster, autenticador, config)


app = construir(os.environ)
