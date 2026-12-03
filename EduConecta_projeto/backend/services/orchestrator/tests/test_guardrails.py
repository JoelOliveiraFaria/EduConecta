"""Guardrails: pedidos aprovados e recusados, sem LLM nem cluster reais."""

import pytest

from guardrails import ConfigGuardrails, avaliar


# --- Aprovados -------------------------------------------------------------

def test_aprova_escalar_dentro_do_intervalo(intencao, config, cluster):
    decisao = avaliar(intencao("escalar", "auth", replicas=4), config, cluster)

    assert decisao.aprovada
    assert decisao.tipo_recurso == "Deployment"


def test_aprova_recursos_com_limits(intencao, config, cluster):
    decisao = avaliar(intencao(
        "definir_recursos", "gateway", cpu_pedido="100m", cpu_limite="500m",
        memoria_pedida="128Mi", memoria_limite="256Mi",
    ), config, cluster)

    assert decisao.aprovada


def test_aprova_limitrange_com_limite_de_cpu(intencao, config, cluster):
    decisao = avaliar(intencao("definir_limitrange", cpu_limite_padrao="500m", cpu_max="1"), config, cluster)

    assert decisao.aprovada
    assert decisao.tipo_recurso == "LimitRange"


def test_aprova_hpa(intencao, config, cluster):
    decisao = avaliar(intencao(
        "definir_hpa", "auth", min_replicas=2, max_replicas=5, cpu_alvo_percentagem=70,
    ), config, cluster)

    assert decisao.aprovada


def test_aprova_networkpolicy_do_auth_que_deixa_entrar_o_gateway(intencao, config, cluster):
    decisao = avaliar(intencao("definir_networkpolicy", "auth", direcao="ingress", permitir=["gateway"]), config, cluster)

    assert decisao.aprovada


def test_aprova_resourcequota_dentro_dos_tetos(intencao, config, cluster):
    decisao = avaliar(intencao("definir_resourcequota", cpu_limites="4", memoria_limites="4Gi", pods=20), config, cluster)

    assert decisao.aprovada


def test_aprova_consulta_so_de_leitura(intencao, config, cluster):
    assert avaliar(intencao("consultar", recurso="pods"), config, cluster).aprovada


# --- Recusados -------------------------------------------------------------

@pytest.mark.parametrize("replicas", [0, 7, 100])
def test_recusa_replicas_fora_do_intervalo(intencao, config, cluster, replicas):
    decisao = avaliar(intencao("escalar", "auth", replicas=replicas), config, cluster)

    assert not decisao.aprovada
    assert "entre 1 e 6" in decisao.motivo


def test_recusa_mais_do_que_uma_replica_do_mongodb(intencao, config, cluster):
    decisao = avaliar(intencao("escalar", "mongodb", replicas=2), config, cluster)

    assert not decisao.aprovada
    assert "1 réplica" in decisao.motivo


def test_recusa_outro_namespace(intencao, config, cluster):
    decisao = avaliar(intencao("escalar", "auth", namespace="kube-system", replicas=2), config, cluster)

    assert not decisao.aprovada
    assert "educonecta" in decisao.motivo


def test_recusa_recurso_que_nao_e_do_chart(intencao):
    from conftest import ClusterFalso

    config = ConfigGuardrails(servicos=("auth", "alheio"))
    cluster = ClusterFalso(deployments={"alheio": {"app": "alheio"}})

    decisao = avaliar(intencao("escalar", "alheio", replicas=2), config, cluster)

    assert not decisao.aprovada
    assert "part-of" in decisao.motivo


def test_recusa_servico_desconhecido(intencao, config, cluster):
    decisao = avaliar(intencao("escalar", "coredns", replicas=2), config, cluster)

    assert not decisao.aprovada


def test_recusa_servico_que_nao_existe_no_cluster(intencao, config):
    from conftest import ClusterFalso

    decisao = avaliar(intencao("escalar", "auth", replicas=2), config, ClusterFalso(deployments={}))

    assert not decisao.aprovada
    assert "não existe" in decisao.motivo


@pytest.mark.parametrize("acao, palavra", [
    ("apagar", "Apagar"),
    ("alterar_imagem", "imagens"),
    ("alterar_env", "ambiente"),
    ("alterar_security_context", "securityContext"),
    ("alterar_secret", "Secrets"),
    ("alterar_rbac", "RBAC"),
    ("alterar_no", "nós"),
])
def test_recusa_acoes_proibidas(intencao, config, cluster, acao, palavra):
    decisao = avaliar(intencao(acao, "auth"), config, cluster)

    assert not decisao.aprovada
    assert palavra in decisao.motivo


def test_recusa_recursos_sem_limits(intencao, config, cluster):
    decisao = avaliar(intencao("definir_recursos", "auth", cpu_pedido="100m", memoria_pedida="128Mi"), config, cluster)

    assert not decisao.aprovada
    assert "obrigatórios" in decisao.motivo


def test_recusa_pedido_maior_do_que_o_limite(intencao, config, cluster):
    decisao = avaliar(intencao(
        "definir_recursos", "auth", cpu_pedido="1", cpu_limite="500m", memoria_limite="256Mi",
    ), config, cluster)

    assert not decisao.aprovada


def test_recusa_cpu_acima_do_teto(intencao, config, cluster):
    decisao = avaliar(intencao("definir_recursos", "auth", cpu_limite="8", memoria_limite="256Mi"), config, cluster)

    assert not decisao.aprovada
    assert "teto de CPU" in decisao.motivo


def test_recusa_memoria_acima_do_teto(intencao, config, cluster):
    decisao = avaliar(intencao("definir_recursos", "auth", cpu_limite="500m", memoria_limite="64Gi"), config, cluster)

    assert not decisao.aprovada
    assert "teto de memória" in decisao.motivo


def test_recusa_limitrange_sem_limite_por_defeito(intencao, config, cluster):
    decisao = avaliar(intencao("definir_limitrange", cpu_max="1"), config, cluster)

    assert not decisao.aprovada


def test_recusa_hpa_com_minimo_maior_do_que_o_maximo(intencao, config, cluster):
    decisao = avaliar(intencao("definir_hpa", "auth", min_replicas=5, max_replicas=2), config, cluster)

    assert not decisao.aprovada


def test_recusa_networkpolicy_que_isola_o_gateway(intencao, config, cluster):
    decisao = avaliar(intencao("definir_networkpolicy", "gateway", direcao="ingress", permitir=["auth"]), config, cluster)

    assert not decisao.aprovada
    assert "Gateway" in decisao.motivo


def test_recusa_networkpolicy_que_corta_o_auth_da_base_de_dados(intencao, config, cluster):
    decisao = avaliar(intencao("definir_networkpolicy", "auth", direcao="egress", permitir=["gateway"]), config, cluster)

    assert not decisao.aprovada
    assert "base de dados" in decisao.motivo


def test_recusa_networkpolicy_do_auth_que_esquece_o_gateway(intencao, config, cluster):
    decisao = avaliar(intencao("definir_networkpolicy", "auth", direcao="ingress", permitir=["mongodb"]), config, cluster)

    assert not decisao.aprovada
    assert "Gateway" in decisao.motivo


def test_recusa_resourcequota_acima_do_teto(intencao, config, cluster):
    decisao = avaliar(intencao("definir_resourcequota", cpu_limites="64"), config, cluster)

    assert not decisao.aprovada


def test_tipo_nao_permitido_e_recusado(intencao, cluster):
    config = ConfigGuardrails(tipos_permitidos=frozenset({"Deployment"}))

    decisao = avaliar(intencao("definir_hpa", "auth", min_replicas=1, max_replicas=2), config, cluster)

    assert not decisao.aprovada
    assert "HorizontalPodAutoscaler" in decisao.motivo


# --- Ambiguidade -----------------------------------------------------------

def test_pedido_ambiguo_nao_executa_e_pede_clarificacao(intencao, config, cluster):
    decisao = avaliar(intencao("esclarecer", esclarecimento="Qual é o serviço?"), config, cluster)

    assert not decisao.aprovada
    assert decisao.precisa_clarificacao
    assert decisao.motivo == "Qual é o serviço?"


def test_escalar_sem_servico_pede_clarificacao(intencao, config, cluster):
    decisao = avaliar(intencao("escalar", replicas=3), config, cluster)

    assert not decisao.aprovada
    assert decisao.precisa_clarificacao


# --- Valores ajustáveis ----------------------------------------------------

def test_valores_ajustaveis_vem_do_ambiente(intencao, cluster):
    config = ConfigGuardrails.de_ambiente({"GUARDRAILS_REPLICAS_MAX": "3", "GUARDRAILS_NAMESPACE": "outro"})

    assert config.replicas_max == 3
    assert config.namespace == "outro"
    assert not avaliar(intencao("escalar", "auth", replicas=4), config, cluster).aprovada


def test_ambiente_aceita_numeros_em_notacao_cientifica():
    # O Helm escreve 2147483648 como 2.147483648e+09 se o valor não for texto.
    config = ConfigGuardrails.de_ambiente({"GUARDRAILS_MEMORIA_MAX_BYTES": "2.147483648e+09"})

    assert config.memoria_max_bytes == 2147483648
