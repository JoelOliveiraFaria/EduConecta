"""ENABLED_SERVICES: no Kubernetes o gateway só encaminha o Auth."""

import httpx
import pytest

from app import _servicos_ativos
from rotas import SERVICOS


def test_por_defeito_estao_todos_ativos(monkeypatch):
    monkeypatch.delenv("ENABLED_SERVICES", raising=False)
    assert _servicos_ativos() == SERVICOS


def test_lista_de_servicos_ativos(monkeypatch):
    monkeypatch.setenv("ENABLED_SERVICES", "auth, diario")
    assert _servicos_ativos() == ("auth", "diario")


@pytest.mark.parametrize("valor", ["auth,inexistente", ",", "foo"])
def test_servico_desconhecido_falha_no_arranque(monkeypatch, valor):
    monkeypatch.setenv("ENABLED_SERVICES", valor)
    with pytest.raises(RuntimeError):
        _servicos_ativos()


@pytest.fixture
def so_auth(app):
    app.config["SERVICOS_ATIVOS"] = ("auth",)


async def test_rotas_do_auth_continuam_a_funcionar(client, servicos, cabecalhos_auth, so_auth):
    assert (await client.post("/api/login", json={})).status_code == 200
    assert (await client.get("/api/me", headers=cabecalhos_auth)).status_code == 200
    assert (await client.get("/api/openapi/auth.yaml")).status_code == 200


@pytest.mark.parametrize("caminho", [
    "/api/alunos", "/api/turmas", "/api/me/alunos", "/api/conversas/x", "/api/openapi/escolar.yaml",
])
async def test_rotas_de_outros_servicos_dao_404_sem_chamar_nada(
    client, servicos, cabecalhos_auth, so_auth, caminho
):
    resposta = await client.get(caminho, headers=cabecalhos_auth)

    assert resposta.status_code == 404
    assert servicos.pedidos == []


async def test_ready_so_pergunta_ao_auth(client, servicos, so_auth):
    servicos.erros["diario"] = httpx.ConnectError("em baixo")

    resposta = await client.get("/api/ready")

    assert resposta.status_code == 200
    assert (await resposta.get_json())["services"] == {"auth": "ready"}


async def test_docs_so_listam_o_auth(client, servicos, so_auth):
    corpo = await (await client.get("/api/docs")).get_data(as_text=True)

    assert "/api/docs/auth" in corpo
    assert "/api/docs/escolar" not in corpo
    assert (await client.get("/api/docs/escolar")).status_code == 404
