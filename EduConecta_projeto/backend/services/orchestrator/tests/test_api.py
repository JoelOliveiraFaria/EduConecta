"""API: o fluxo completo, com LLM, cluster e Auth simulados."""

import pytest

from app import criar_app
from autenticacao import AuthIndisponivel, Proibido
from conftest import AutenticadorFalso, ClusterFalso, LLMFalso, intencao_json
from esquema import EsquemaInvalido
from guardrails import ConfigGuardrails
from llm import LLMErro

ADMIN = {"Authorization": "Bearer token-admin"}
ESCALAR_AUTH = intencao_json("escalar", "auth", {"replicas": 4})


class Relogio:
    def __init__(self):
        self.agora = 0.0

    def __call__(self):
        return self.agora


@pytest.fixture
def relogio():
    return Relogio()


@pytest.fixture
def autenticador():
    return AutenticadorFalso()


@pytest.fixture
def montar(cluster, autenticador, relogio):
    def _montar(resposta_llm=ESCALAR_AUTH, llm="padrao", erro_llm=None):
        modelo = LLMFalso(resposta_llm, erro_llm) if llm == "padrao" else llm
        app = criar_app(modelo, cluster, autenticador, ConfigGuardrails(), relogio)
        return app.test_client(), modelo
    return _montar


def pedir(client, texto="Escala o serviço de autenticação para 4 réplicas", cabecalhos=ADMIN):
    return client.post("/v1/instructions", json={"instrucao": texto}, headers=cabecalhos)


# --- Autenticação -----------------------------------------------------------

def test_sem_token_da_401_e_nao_chama_o_llm(montar):
    client, llm = montar()

    resposta = pedir(client, cabecalhos={})

    assert resposta.status_code == 401
    assert llm.recebidas == []


def test_conta_que_nao_e_admin_da_403(montar, autenticador):
    autenticador.erro = Proibido("Só administradores podem usar o orquestrador.")
    client, llm = montar()

    resposta = pedir(client)

    assert resposta.status_code == 403
    assert llm.recebidas == []


def test_auth_em_baixo_da_503(montar, autenticador):
    autenticador.erro = AuthIndisponivel("sem Auth")
    client, _ = montar()

    assert pedir(client).status_code == 503


# --- Pedido válido: plano, confirmação, aplicação --------------------------

def test_exemplo_escalar_o_auth_gera_plano_valida_e_so_aplica_depois_de_confirmar(montar, cluster):
    client, llm = montar()

    resposta = pedir(client)

    assert resposta.status_code == 200
    corpo = resposta.get_json()
    assert corpo["estado"] == "aguarda_confirmacao"
    assert corpo["dry_run"] == "ok"
    assert corpo["operacoes"][0]["tipo"] == "HorizontalPodAutoscaler"
    assert llm.recebidas == ["Escala o serviço de autenticação para 4 réplicas"]
    assert len(cluster.dry_runs) == 1
    assert cluster.aplicadas == []          # ainda nada foi alterado

    confirmacao = client.post(f"/v1/instructions/{corpo['plano_id']}/confirm", headers=ADMIN)

    assert confirmacao.status_code == 200
    assert confirmacao.get_json()["estado"] == "aplicado"
    assert [(o.tipo, o.nome) for o in cluster.aplicadas] == [("HorizontalPodAutoscaler", "auth")]


def test_cada_plano_so_se_aplica_uma_vez(montar, cluster):
    client, _ = montar()
    plano_id = pedir(client).get_json()["plano_id"]

    client.post(f"/v1/instructions/{plano_id}/confirm", headers=ADMIN)
    segunda = client.post(f"/v1/instructions/{plano_id}/confirm", headers=ADMIN)

    assert segunda.status_code == 404
    assert len(cluster.aplicadas) == 1


def test_plano_expira(montar, cluster, relogio):
    client, _ = montar()
    plano_id = pedir(client).get_json()["plano_id"]

    relogio.agora = 601
    resposta = client.post(f"/v1/instructions/{plano_id}/confirm", headers=ADMIN)

    assert resposta.status_code == 404
    assert cluster.aplicadas == []


def test_confirmar_sem_autenticacao_nao_aplica(montar, cluster):
    client, _ = montar()
    plano_id = pedir(client).get_json()["plano_id"]

    resposta = client.post(f"/v1/instructions/{plano_id}/confirm")

    assert resposta.status_code == 401
    assert cluster.aplicadas == []


def test_falha_ao_aplicar_devolve_502_e_regista_o_que_ficou(montar, cluster):
    client, _ = montar()
    plano_id = pedir(client).get_json()["plano_id"]
    cluster.falha_aplicar = "O Kubernetes respondeu 500: erro."

    resposta = client.post(f"/v1/instructions/{plano_id}/confirm", headers=ADMIN)

    assert resposta.status_code == 502
    assert resposta.get_json()["estado"] == "falhou"


# --- Pedidos que não alteram nada ------------------------------------------

def test_pedido_recusado_pelos_guardrails_nao_altera_nada(montar, cluster):
    client, _ = montar(intencao_json("escalar", "auth", {"replicas": 50}))

    resposta = pedir(client, "Escala o auth para 50 réplicas")

    assert resposta.status_code == 403
    corpo = resposta.get_json()
    assert corpo["estado"] == "recusado"
    assert "entre 1 e 6" in corpo["motivo"]
    assert cluster.dry_runs == [] and cluster.aplicadas == []


def test_acao_proibida_nao_altera_nada(montar, cluster):
    client, _ = montar(intencao_json("apagar", "auth"))

    resposta = pedir(client, "Apaga o auth")

    assert resposta.status_code == 403
    assert cluster.dry_runs == [] and cluster.aplicadas == []


def test_pedido_ambiguo_pede_clarificacao_e_nao_executa(montar, cluster):
    client, _ = montar(intencao_json("esclarecer", esclarecimento="Qual é o serviço?"))

    resposta = pedir(client, "Faz mais réplicas")

    assert resposta.status_code == 200
    assert resposta.get_json() == {
        "estado": "clarificacao", "mensagem": "Qual é o serviço?",
        "intencao": {"acao": "esclarecer", "servico": None, "parametros": {}},
    }
    assert cluster.dry_runs == [] and cluster.aplicadas == []


def test_saida_do_llm_fora_do_esquema_e_rejeitada(montar, cluster):
    client, _ = montar({"acao": "escalar", "extra": "campo a mais"})

    resposta = pedir(client)

    assert resposta.status_code == 422
    assert resposta.get_json()["error"] == "invalid_llm_output"
    assert cluster.dry_runs == [] and cluster.aplicadas == []


def test_dry_run_que_falha_nao_cria_plano_nem_altera(montar, cluster):
    client, _ = montar()
    cluster.falha_dry_run = "O Kubernetes respondeu 422: inválido."

    resposta = pedir(client)

    assert resposta.status_code == 422
    assert resposta.get_json()["estado"] == "dry_run_falhou"
    assert cluster.aplicadas == []


def test_consulta_so_de_leitura_nao_precisa_de_confirmacao(montar, cluster):
    client, _ = montar(intencao_json("consultar", parametros={"recurso": "pods"}))

    resposta = pedir(client, "Mostra os pods")

    corpo = resposta.get_json()
    assert corpo["estado"] == "consulta" and corpo["resultado"][0]["nome"] == "auth-1"
    assert cluster.consultas == ["pods"]
    assert cluster.dry_runs == [] and cluster.aplicadas == []


def test_erro_do_llm_da_502(montar, cluster):
    client, _ = montar(erro_llm=LLMErro("O Gemini respondeu 503."))

    resposta = pedir(client)

    assert resposta.status_code == 502
    assert cluster.aplicadas == []


# --- Entrada ---------------------------------------------------------------

@pytest.mark.parametrize("corpo", [None, {}, {"instrucao": ""}, {"instrucao": 3}, {"instrucao": "x" * 501},
                                   {"instrucao": "ok", "extra": 1}])
def test_corpo_invalido_da_400(montar, corpo):
    client, llm = montar()

    resposta = client.post("/v1/instructions", json=corpo, headers=ADMIN)

    assert resposta.status_code == 400
    assert llm.recebidas == []


# --- Saúde e arranque degradado --------------------------------------------

def test_sem_llm_arranca_degradado_sem_afetar_o_resto(montar, cluster):
    client, _ = montar(llm=None)

    assert client.get("/health/live").status_code == 200
    pronto = client.get("/health/ready")
    assert pronto.status_code == 200 and pronto.get_json()["llm"] == "degraded"
    assert pedir(client).status_code == 503


def test_ready_falha_se_o_cluster_nao_responde(montar, cluster):
    client, _ = montar()
    cluster.pronto = False

    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 503


def test_x_request_id_na_resposta(montar):
    client, _ = montar()

    resposta = client.get("/health/live", headers={"X-Request-Id": "pedido-7"})

    assert resposta.headers["X-Request-Id"] == "pedido-7"
