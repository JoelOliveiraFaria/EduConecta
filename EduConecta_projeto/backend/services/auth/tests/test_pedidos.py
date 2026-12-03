"""X-Request-Id, logs sem segredos e encerramento limpo."""

import logging
from unittest.mock import AsyncMock

import pytest

import db
import models.utilizador as modelo_utilizador
from app import fechar_ligacoes


async def test_resposta_traz_um_x_request_id(client):
    resposta = await client.get("/health/live")

    assert len(resposta.headers["X-Request-Id"]) == 32


async def test_aproveita_o_x_request_id_do_gateway(client):
    resposta = await client.get("/health/live", headers={"X-Request-Id": "pedido-123"})

    assert resposta.headers["X-Request-Id"] == "pedido-123"


@pytest.mark.parametrize("invalido", ["tem espaços <e> símbolos", "x" * 65])
async def test_x_request_id_invalido_e_substituido(client, invalido):
    resposta = await client.get("/health/live", headers={"X-Request-Id": invalido})

    assert resposta.headers["X-Request-Id"] != invalido
    assert len(resposta.headers["X-Request-Id"]) == 32


async def test_log_de_um_pedido_nao_tem_segredos(client, monkeypatch, caplog):
    monkeypatch.setattr(modelo_utilizador, "obter_por_email", AsyncMock(return_value=None))
    palavra_passe = "palavra-passe-secreta-123"

    with caplog.at_level(logging.INFO):
        resposta = await client.post(
            "/login?token=segredo-na-query",
            json={"email": "ana@example.com", "password": palavra_passe},
            headers={"Authorization": "Bearer token-muito-secreto", "X-Request-Id": "pedido-9"},
        )

    assert resposta.status_code == 401
    texto = caplog.text
    assert "POST /login -> 401" in texto
    assert "pedido-9" in texto
    for segredo in (palavra_passe, "ana@example.com", "token-muito-secreto", "segredo-na-query"):
        assert segredo not in texto


async def test_encerramento_fecha_a_ligacao_ao_mongodb(monkeypatch):
    fechar = AsyncMock()
    monkeypatch.setattr(db.client, "close", fechar)

    await fechar_ligacoes()

    fechar.assert_awaited_once()
