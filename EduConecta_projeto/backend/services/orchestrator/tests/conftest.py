import pytest

from autenticacao import AuthIndisponivel, NaoAutenticado, Proibido, Utilizador
from cluster import ErroCluster
from esquema import Intencao
from guardrails import ConfigGuardrails

PART_OF = {"app.kubernetes.io/part-of": "educonecta"}


class ClusterFalso:
    """Cluster de mentira: regista o que lhe pedem, para provar o que NÃO foi alterado."""

    def __init__(self, deployments=None, hpas=None):
        self._deployments = deployments if deployments is not None else {
            nome: dict(PART_OF) for nome in ("auth", "gateway", "orchestrator", "mongodb")}
        self._hpas = hpas if hpas is not None else {"auth": {"min": 2, "max": 6}}
        self.dry_runs = []
        self.aplicadas = []
        self.consultas = []
        self.falha_dry_run = None
        self.falha_aplicar = None
        self.pronto = True

    def disponivel(self):
        return self.pronto

    def etiquetas(self, tipo, nome):
        return self._deployments.get(nome) if tipo == "Deployment" else None

    def hpa(self, nome):
        return self._hpas.get(nome)

    def consultar(self, recurso):
        self.consultas.append(recurso)
        return [{"nome": "auth-1", "fase": "Running"}]

    def dry_run(self, operacao):
        if self.falha_dry_run:
            raise ErroCluster(self.falha_dry_run)
        self.dry_runs.append(operacao)

    def aplicar(self, operacao):
        if self.falha_aplicar:
            raise ErroCluster(self.falha_aplicar)
        self.aplicadas.append(operacao)


class AutenticadorFalso:
    def __init__(self):
        self.erro = None

    def verificar(self, cabecalho):
        if self.erro:
            raise self.erro
        if cabecalho != "Bearer token-admin":
            raise NaoAutenticado("token inválido")
        return Utilizador("admin-1", "admin")


class LLMFalso:
    nome = "falso"

    def __init__(self, resposta=None, erro=None):
        self.resposta, self.erro, self.recebidas = resposta, erro, []

    def interpretar(self, instrucao):
        self.recebidas.append(instrucao)
        if self.erro:
            raise self.erro
        return self.resposta


def intencao_json(acao, servico=None, parametros=None, esclarecimento=None, namespace=None):
    return {"acao": acao, "servico": servico, "namespace": namespace,
            "parametros": parametros or {}, "esclarecimento": esclarecimento}


@pytest.fixture
def config():
    return ConfigGuardrails()


@pytest.fixture
def cluster():
    return ClusterFalso()


@pytest.fixture
def intencao():
    def criar(acao, servico=None, namespace=None, esclarecimento=None, **parametros):
        return Intencao(acao, servico, namespace, parametros, esclarecimento)
    return criar
