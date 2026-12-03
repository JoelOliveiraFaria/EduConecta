"""AutenticadorAuth: o Auth decide quem é o dono do token."""

import httpx
import pytest

from autenticacao import AuthIndisponivel, AutenticadorAuth, NaoAutenticado, Proibido


def _autenticador(estado=200, json=None, erro=None):
    pedidos = []

    def tratar(pedido):
        pedidos.append(pedido)
        if erro:
            raise erro
        return httpx.Response(estado, json=json or {})

    cliente = httpx.Client(transport=httpx.MockTransport(tratar))
    return AutenticadorAuth("http://auth:8000", cliente), pedidos


def test_admin_ativo_e_aceite_e_o_token_segue_para_o_auth():
    autenticador, pedidos = _autenticador(json={"id": "u1", "perfil": "admin", "estado": "ativo"})

    utilizador = autenticador.verificar("Bearer abc")

    assert (utilizador.id, utilizador.perfil) == ("u1", "admin")
    assert str(pedidos[0].url) == "http://auth:8000/me"
    assert pedidos[0].headers["authorization"] == "Bearer abc"


@pytest.mark.parametrize("cabecalho", ["", None, "Basic abc", "Bearer ", "abc"])
def test_cabecalho_invalido_nem_chega_ao_auth(cabecalho):
    autenticador, pedidos = _autenticador()

    with pytest.raises(NaoAutenticado):
        autenticador.verificar(cabecalho)

    assert pedidos == []


def test_token_recusado_pelo_auth():
    autenticador, _ = _autenticador(estado=401)

    with pytest.raises(NaoAutenticado):
        autenticador.verificar("Bearer abc")


@pytest.mark.parametrize("dados", [
    {"id": "u2", "perfil": "docente", "estado": "ativo"},
    {"id": "u3", "perfil": "admin", "estado": "inativo"},
])
def test_so_administradores_ativos(dados):
    autenticador, _ = _autenticador(json=dados)

    with pytest.raises(Proibido):
        autenticador.verificar("Bearer abc")


def test_auth_em_baixo():
    autenticador, _ = _autenticador(erro=httpx.ConnectError("em baixo"))

    with pytest.raises(AuthIndisponivel):
        autenticador.verificar("Bearer abc")
