"""Esquema: o que o LLM devolve fora do formato é rejeitado."""

import pytest

from esquema import EsquemaInvalido, cpu_em_milicores, memoria_em_bytes, validar_intencao


def _base(**alteracoes):
    dados = {"acao": "escalar", "servico": "auth", "namespace": None,
             "parametros": {"replicas": 4}, "esclarecimento": None}
    dados.update(alteracoes)
    return dados


def test_intencao_valida():
    intencao = validar_intencao(_base())

    assert intencao.acao == "escalar"
    assert intencao.servico == "auth"
    assert intencao.parametros == {"replicas": 4}


@pytest.mark.parametrize("dados", [
    "texto solto",
    [],
    {},
    {"acao": "escalar"},
    {**_base(), "extra": 1},
    _base(acao="fazer_magia"),
    _base(parametros={"replicas": "quatro"}),
    _base(parametros={"replicas": True}),
    _base(parametros={}),
    _base(parametros={"replicas": 2, "imagem": "x"}),
    _base(servico=3),
    _base(acao="definir_recursos", parametros={"cpu_limite": "muito"}),
    _base(acao="definir_networkpolicy", parametros={"direcao": "lado", "permitir": []}),
    _base(acao="consultar", parametros={"recurso": "secrets"}),
])
def test_saida_fora_do_esquema_e_rejeitada(dados):
    with pytest.raises(EsquemaInvalido):
        validar_intencao(dados)


def test_acao_proibida_passa_o_esquema_para_os_guardrails_a_recusarem():
    assert validar_intencao(_base(acao="apagar", parametros={})).acao == "apagar"


def test_quantidades():
    assert cpu_em_milicores("500m") == 500
    assert cpu_em_milicores("2") == 2000
    assert cpu_em_milicores("0.5") == 500
    assert memoria_em_bytes("256Mi") == 256 * 1024**2
    assert memoria_em_bytes("1Gi") == 1024**3
