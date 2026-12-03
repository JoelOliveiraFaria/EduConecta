"""LLMClient: simulado (sem quota), Gemini (com HTTP simulado) e escolha do fornecedor."""

import json

import httpx
import pytest

from esquema import validar_intencao
from llm import LLMErro, LLMGemini, LLMIndisponivel, LLMSimulado, criar_llm

CHAVE = "chave-falsa-so-para-testes"


def test_simulado_escala_o_servico_de_autenticacao():
    dados = LLMSimulado().interpretar("Escala o serviço de autenticação para 4 réplicas")

    intencao = validar_intencao(dados)
    assert (intencao.acao, intencao.servico, intencao.parametros) == ("escalar", "auth", {"replicas": 4})


def test_simulado_limites_estritos_de_cpu_no_namespace():
    dados = LLMSimulado().interpretar("Garante limites estritos de CPU no namespace")

    intencao = validar_intencao(dados)
    assert intencao.acao == "definir_limitrange"
    assert "cpu_limite_padrao" in intencao.parametros


def test_simulado_pedido_ambiguo_pede_clarificacao():
    assert LLMSimulado().interpretar("Faz o sistema mais rápido")["acao"] == "esclarecer"
    assert LLMSimulado().interpretar("Escala para 3 réplicas")["acao"] == "esclarecer"


def test_simulado_reconhece_pedidos_proibidos():
    assert LLMSimulado().interpretar("Apaga o deployment do auth")["acao"] == "apagar"
    assert LLMSimulado().interpretar("Muda a imagem do gateway")["acao"] == "alterar_imagem"


def _gemini(resposta, estado=200):
    pedidos = []

    def tratar(pedido):
        pedidos.append(pedido)
        return httpx.Response(estado, json=resposta)

    cliente = httpx.Client(transport=httpx.MockTransport(tratar))
    return LLMGemini(CHAVE, cliente=cliente, espera=0), pedidos


def _resposta_gemini(objeto):
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(objeto)}]}}]}


def test_gemini_devolve_o_json_e_so_envia_o_texto_da_instrucao():
    esperado = {"acao": "esclarecer", "servico": None, "namespace": None, "parametros": {}, "esclarecimento": "?"}
    llm, pedidos = _gemini(_resposta_gemini(esperado))

    assert llm.interpretar("Escala o auth para 3 réplicas") == esperado

    pedido = pedidos[0]
    corpo = json.loads(pedido.content)
    assert corpo["contents"][0]["parts"][0]["text"] == "Escala o auth para 3 réplicas"
    assert pedido.headers["x-goog-api-key"] == CHAVE
    assert CHAVE not in pedido.content.decode()
    assert CHAVE not in str(pedido.url)


def test_gemini_com_erro_http_nao_vaza_a_chave():
    llm, _ = _gemini({"error": "boom"}, estado=403)

    with pytest.raises(LLMErro) as erro:
        llm.interpretar("qualquer coisa")

    assert "403" in str(erro.value)
    assert CHAVE not in str(erro.value)


def test_gemini_com_resposta_que_nao_e_json():
    llm, _ = _gemini({"candidates": [{"content": {"parts": [{"text": "isto não é JSON"}]}}]})

    with pytest.raises(LLMErro):
        llm.interpretar("qualquer coisa")


def test_gemini_sem_chave_fica_indisponivel():
    with pytest.raises(LLMIndisponivel):
        LLMGemini("")


def test_criar_llm_escolhe_por_variavel_de_ambiente():
    assert isinstance(criar_llm({"LLM_PROVIDER": "simulado"}), LLMSimulado)
    assert isinstance(criar_llm({"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": CHAVE}), LLMGemini)


def test_criar_llm_sem_chave_ou_com_fornecedor_desconhecido():
    with pytest.raises(LLMIndisponivel):
        criar_llm({"LLM_PROVIDER": "gemini"})
    with pytest.raises(LLMIndisponivel):
        criar_llm({"LLM_PROVIDER": "outro"})


def test_gemini_repete_em_erros_temporarios():
    esperado = {"acao": "esclarecer", "servico": None, "namespace": None, "parametros": {}, "esclarecimento": "?"}
    estados = iter([503, 503, 200])
    pedidos = []

    def tratar(pedido):
        pedidos.append(pedido)
        estado = next(estados)
        return httpx.Response(estado, json=_resposta_gemini(esperado) if estado == 200 else {"error": "ocupado"})

    llm = LLMGemini(CHAVE, cliente=httpx.Client(transport=httpx.MockTransport(tratar)), espera=0)

    assert llm.interpretar("qualquer coisa") == esperado
    assert len(pedidos) == 3


def test_gemini_desiste_depois_das_tentativas():
    llm, pedidos = _gemini({"error": "ocupado"}, estado=503)

    with pytest.raises(LLMErro) as erro:
        llm.interpretar("qualquer coisa")

    assert "503" in str(erro.value)
    assert len(pedidos) == 3


def test_gemini_nao_repete_em_erros_permanentes():
    llm, pedidos = _gemini({"error": "chave inválida"}, estado=403)

    with pytest.raises(LLMErro):
        llm.interpretar("qualquer coisa")

    assert len(pedidos) == 1


def test_prompt_define_o_exemplo_dos_limites_de_cpu_e_proibe_null():
    from llm import PROMPT_SISTEMA

    assert "definir_limitrange" in PROMPT_SISTEMA and "cpu_limite_padrao" in PROMPT_SISTEMA
    assert "nunca uses null" in PROMPT_SISTEMA


def test_modelo_por_defeito_e_o_lite():
    from llm import MODELO_PADRAO

    assert MODELO_PADRAO == "gemini-flash-lite-latest"
