"""Planeador: o que se gera para cada ação."""

from conftest import ClusterFalso
from planeador import ETIQUETAS, planear


def test_escalar_sem_hpa_altera_as_replicas_do_deployment(intencao):
    plano = planear(intencao("escalar", "gateway", replicas=3), ClusterFalso(hpas={}))

    (operacao,) = plano.operacoes
    assert (operacao.tipo, operacao.nome) == ("Deployment", "gateway")
    assert operacao.corpo == {"spec": {"replicas": 3}}


def test_escalar_com_hpa_fixa_o_minimo_do_hpa(intencao):
    plano = planear(intencao("escalar", "auth", replicas=4), ClusterFalso())

    (operacao,) = plano.operacoes
    assert (operacao.tipo, operacao.nome) == ("HorizontalPodAutoscaler", "auth")
    assert operacao.corpo == {"spec": {"minReplicas": 4, "maxReplicas": 6}}


def test_escalar_acima_do_maximo_do_hpa_sobe_o_maximo(intencao):
    cluster = ClusterFalso(hpas={"auth": {"min": 2, "max": 3}})

    (operacao,) = planear(intencao("escalar", "auth", replicas=5), cluster).operacoes

    assert operacao.corpo["spec"] == {"minReplicas": 5, "maxReplicas": 5}


def test_recursos_geram_um_patch_do_contentor(intencao):
    plano = planear(intencao("definir_recursos", "auth", cpu_pedido="100m", cpu_limite="500m",
                             memoria_pedida="128Mi", memoria_limite="256Mi"), ClusterFalso())

    contentor = plano.operacoes[0].corpo["spec"]["template"]["spec"]["containers"][0]
    assert contentor["name"] == "auth"
    assert contentor["resources"] == {
        "requests": {"cpu": "100m", "memory": "128Mi"},
        "limits": {"cpu": "500m", "memory": "256Mi"},
    }


def test_hpa_completo(intencao):
    (operacao,) = planear(intencao("definir_hpa", "gateway", min_replicas=1, max_replicas=3,
                                   cpu_alvo_percentagem=60), ClusterFalso()).operacoes

    spec = operacao.corpo["spec"]
    assert spec["scaleTargetRef"]["name"] == "gateway"
    assert (spec["minReplicas"], spec["maxReplicas"]) == (1, 3)
    assert spec["metrics"][0]["resource"]["target"]["averageUtilization"] == 60
    assert operacao.corpo["metadata"]["labels"] == ETIQUETAS


def test_networkpolicy_de_entrada(intencao):
    (operacao,) = planear(intencao("definir_networkpolicy", "auth", direcao="ingress",
                                   permitir=["gateway"]), ClusterFalso()).operacoes

    spec = operacao.corpo["spec"]
    assert operacao.nome == "orquestrador-auth-ingress"
    assert spec["podSelector"] == {"matchLabels": {"app": "auth"}}
    assert spec["policyTypes"] == ["Ingress"]
    assert spec["ingress"] == [{"from": [{"podSelector": {"matchLabels": {"app": "gateway"}}}]}]


def test_limitrange_de_cpu(intencao):
    (operacao,) = planear(intencao("definir_limitrange", cpu_limite_padrao="500m",
                                   cpu_pedido_padrao="100m", cpu_max="1"), ClusterFalso()).operacoes

    item = operacao.corpo["spec"]["limits"][0]
    assert item == {"type": "Container", "default": {"cpu": "500m"},
                    "defaultRequest": {"cpu": "100m"}, "max": {"cpu": "1"}}
    assert operacao.corpo["metadata"]["labels"] == ETIQUETAS


def test_resourcequota(intencao):
    (operacao,) = planear(intencao("definir_resourcequota", cpu_limites="4", memoria_limites="4Gi",
                                   pods=20), ClusterFalso()).operacoes

    assert operacao.corpo["spec"]["hard"] == {"limits.cpu": "4", "limits.memory": "4Gi", "pods": "20"}
