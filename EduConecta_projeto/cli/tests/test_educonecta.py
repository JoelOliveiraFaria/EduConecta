"""CLI: o que mostra e quando chama o /confirm."""

import pytest

import educonecta
from educonecta import ErroCLI, executar, iniciar_sessao

PLANO = {
    "estado": "aguarda_confirmacao", "plano_id": "p1", "resumo": "Fixar o mínimo do HPA do 'auth' em 4 réplicas.",
    "operacoes": [{"tipo": "HorizontalPodAutoscaler", "nome": "auth", "descricao": "minReplicas=4"}],
}


class Servidor:
    """Servidor de mentira: devolve respostas por ordem e regista os pedidos."""

    def __init__(self, *respostas):
        self.respostas = list(respostas)
        self.pedidos = []

    def __call__(self, metodo, url, corpo=None, token=None):
        self.pedidos.append((metodo, url, corpo, token))
        return self.respostas.pop(0)


def correr(servidor, confirmar=lambda: True):
    saida = []
    codigo = executar("Escala o auth para 4 réplicas", "http://api", "tok", confirmar, saida.append, servidor)
    return codigo, "\n".join(saida)


def test_plano_confirmado_aplica():
    servidor = Servidor((200, PLANO), (200, {"estado": "aplicado", "aplicadas": ["HorizontalPodAutoscaler/auth"]}))

    codigo, texto = correr(servidor)

    assert codigo == 0
    assert "Plano: Fixar o mínimo do HPA" in texto and "Aplicado: HorizontalPodAutoscaler/auth" in texto
    assert [p[1] for p in servidor.pedidos] == ["http://api/v1/instructions", "http://api/v1/instructions/p1/confirm"]
    assert all(p[3] == "tok" for p in servidor.pedidos)


def test_plano_recusado_pelo_utilizador_nao_chama_o_confirm():
    servidor = Servidor((200, PLANO))

    codigo, texto = correr(servidor, confirmar=lambda: False)

    assert codigo == 0
    assert "Nada foi alterado" in texto
    assert len(servidor.pedidos) == 1


def test_pedido_recusado_pelos_guardrails():
    servidor = Servidor((403, {"estado": "recusado", "motivo": "O número de réplicas tem de estar entre 1 e 6."}))

    codigo, texto = correr(servidor)

    assert codigo == 1
    assert "Recusado: O número de réplicas tem de estar entre 1 e 6." in texto
    assert "Nada foi alterado" in texto
    assert len(servidor.pedidos) == 1


def test_clarificacao():
    servidor = Servidor((200, {"estado": "clarificacao", "mensagem": "Qual é o serviço?"}))

    codigo, texto = correr(servidor)

    assert codigo == 0 and "Qual é o serviço?" in texto


def test_consulta():
    servidor = Servidor((200, {"estado": "consulta", "recurso": "pods", "resultado": [{"nome": "auth-1", "fase": "Running"}]}))

    codigo, texto = correr(servidor)

    assert codigo == 0 and "nome=auth-1  fase=Running" in texto


def test_erro_do_servidor_mostra_a_mensagem():
    servidor = Servidor((401, {"error": "authentication_required", "message": "O Auth não aceitou o token."}))

    codigo, texto = correr(servidor)

    assert codigo == 1 and "O Auth não aceitou o token." in texto


def test_falha_ao_aplicar():
    servidor = Servidor((200, PLANO), (502, {"estado": "falhou", "motivo": "O Kubernetes respondeu 500: erro."}))

    codigo, texto = correr(servidor)

    assert codigo == 1 and "Falhou: O Kubernetes respondeu 500" in texto


def test_login_devolve_o_token():
    servidor = Servidor((200, {"access_token": "abc"}))

    assert iniciar_sessao("http://gw", "a@b.pt", "x", servidor) == "abc"
    assert servidor.pedidos[0][1] == "http://gw/api/login"


def test_login_recusado():
    servidor = Servidor((401, {"message": "Email ou palavra-passe incorretos."}))

    with pytest.raises(ErroCLI, match="incorretos"):
        iniciar_sessao("http://gw", "a@b.pt", "errada", servidor)


def test_sem_ligacao_ao_servico(monkeypatch):
    import urllib.error

    def falhar(*args, **kwargs):
        raise urllib.error.URLError("recusada")

    monkeypatch.setattr(educonecta.urllib.request, "urlopen", falhar)

    with pytest.raises(ErroCLI, match="Não consegui falar"):
        educonecta.chamar("GET", "http://localhost:1")


def test_ligacao_fechada_pelo_servidor_nao_mostra_traceback(monkeypatch):
    import http.client

    def fechar(*args, **kwargs):
        raise http.client.RemoteDisconnected("Remote end closed connection without response")

    monkeypatch.setattr(educonecta.urllib.request, "urlopen", fechar)

    with pytest.raises(ErroCLI, match="port-forward"):
        educonecta.chamar("POST", "http://localhost:8091/v1/instructions", {"instrucao": "x"})
