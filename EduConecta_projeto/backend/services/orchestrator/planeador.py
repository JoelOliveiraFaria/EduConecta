"""Planeador: transforma uma intenção aprovada nos objetos Kubernetes a aplicar.

Só gera dados (dicts); quem os valida no servidor (dry-run) e aplica é o
cliente do cluster. Todos os objetos criados levam as etiquetas do chart, para
os guardrails os reconhecerem como recursos do EduConecta.
"""

from dataclasses import dataclass, field

ETIQUETAS = {
    "app.kubernetes.io/part-of": "educonecta",
    "app.kubernetes.io/managed-by": "educonecta-orchestrator",
}


@dataclass(frozen=True)
class Operacao:
    tipo: str       # Deployment, HorizontalPodAutoscaler, NetworkPolicy, LimitRange, ResourceQuota
    nome: str
    corpo: dict     # patch (Deployment, HPA existente) ou objeto completo
    descricao: str


@dataclass(frozen=True)
class Plano:
    resumo: str
    operacoes: tuple = field(default_factory=tuple)


def _metadados(nome):
    return {"name": nome, "labels": dict(ETIQUETAS)}


def _quantidades(**valores):
    return {chave: valor for chave, valor in valores.items() if valor is not None}


def planear(intencao, cluster):
    """Devolve o Plano de uma intenção já aprovada pelos guardrails."""
    p, servico = intencao.parametros, intencao.servico
    construir = {
        "escalar": _escalar,
        "definir_recursos": _recursos,
        "definir_hpa": _hpa,
        "definir_networkpolicy": _networkpolicy,
        "definir_limitrange": _limitrange,
        "definir_resourcequota": _resourcequota,
    }[intencao.acao]
    return construir(p, servico, cluster)


def _escalar(p, servico, cluster):
    replicas = p["replicas"]
    hpa = cluster.hpa(servico)
    if hpa is not None:
        # Com um HPA ativo, alterar só as réplicas do Deployment não resiste: o HPA
        # volta a ajustá-las. Por isso escala-se pelos limites do HPA.
        maximo = max(hpa["max"], replicas)
        return Plano(
            f"Fixar o mínimo do HPA do '{servico}' em {replicas} réplicas (máximo {maximo}).",
            (Operacao("HorizontalPodAutoscaler", servico,
                      {"spec": {"minReplicas": replicas, "maxReplicas": maximo}},
                      f"minReplicas={replicas}, maxReplicas={maximo}"),),
        )
    return Plano(
        f"Escalar o '{servico}' para {replicas} réplicas.",
        (Operacao("Deployment", servico, {"spec": {"replicas": replicas}}, f"replicas={replicas}"),),
    )


def _recursos(p, servico, cluster):
    recursos = {
        "requests": _quantidades(cpu=p.get("cpu_pedido"), memory=p.get("memoria_pedida")),
        "limits": _quantidades(cpu=p["cpu_limite"], memory=p["memoria_limite"]),
    }
    corpo = {"spec": {"template": {"spec": {"containers": [{"name": servico, "resources": recursos}]}}}}
    return Plano(
        f"Definir os recursos do '{servico}' (limits: {p['cpu_limite']} de CPU, {p['memoria_limite']} de memória).",
        (Operacao("Deployment", servico, corpo, "resources"),),
    )


def _hpa(p, servico, cluster):
    corpo = {
        "apiVersion": "autoscaling/v2",
        "kind": "HorizontalPodAutoscaler",
        "metadata": _metadados(servico),
        "spec": {
            "scaleTargetRef": {"apiVersion": "apps/v1", "kind": "Deployment", "name": servico},
            "minReplicas": p["min_replicas"],
            "maxReplicas": p["max_replicas"],
            "metrics": [{
                "type": "Resource",
                "resource": {"name": "cpu", "target": {
                    "type": "Utilization", "averageUtilization": p.get("cpu_alvo_percentagem", 70)}},
            }],
        },
    }
    return Plano(
        f"HPA do '{servico}': de {p['min_replicas']} a {p['max_replicas']} réplicas.",
        (Operacao("HorizontalPodAutoscaler", servico, corpo, "HPA completo"),),
    )


def _networkpolicy(p, servico, cluster):
    nome = f"orquestrador-{servico}-{p['direcao']}"
    origens = [{"podSelector": {"matchLabels": {"app": s}}} for s in p["permitir"]]
    entrada = p["direcao"] == "ingress"
    corpo = {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": _metadados(nome),
        "spec": {
            "podSelector": {"matchLabels": {"app": servico}},
            "policyTypes": ["Ingress" if entrada else "Egress"],
            ("ingress" if entrada else "egress"): [{("from" if entrada else "to"): origens}],
        },
    }
    return Plano(
        f"NetworkPolicy: o '{servico}' só aceita tráfego de {', '.join(p['permitir'])}.",
        (Operacao("NetworkPolicy", nome, corpo, "NetworkPolicy"),),
    )


def _limitrange(p, servico, cluster):
    item = {"type": "Container"}
    padrao = _quantidades(cpu=p.get("cpu_limite_padrao"), memory=p.get("memoria_limite_padrao"))
    pedido = _quantidades(cpu=p.get("cpu_pedido_padrao"), memory=p.get("memoria_pedida_padrao"))
    maximo = _quantidades(cpu=p.get("cpu_max"), memory=p.get("memoria_max"))
    if padrao:
        item["default"] = padrao
    if pedido:
        item["defaultRequest"] = pedido
    if maximo:
        item["max"] = maximo
    corpo = {
        "apiVersion": "v1", "kind": "LimitRange",
        "metadata": _metadados("limites-namespace"), "spec": {"limits": [item]},
    }
    return Plano(
        "LimitRange do namespace: limites por defeito para cada contentor.",
        (Operacao("LimitRange", "limites-namespace", corpo, "LimitRange"),),
    )


def _resourcequota(p, servico, cluster):
    nomes = {"cpu_pedidos": "requests.cpu", "cpu_limites": "limits.cpu",
             "memoria_pedidos": "requests.memory", "memoria_limites": "limits.memory"}
    duro = {nomes[k]: v for k, v in p.items() if k in nomes}
    if "pods" in p:
        duro["pods"] = str(p["pods"])
    corpo = {
        "apiVersion": "v1", "kind": "ResourceQuota",
        "metadata": _metadados("quota-namespace"), "spec": {"hard": duro},
    }
    return Plano(
        "ResourceQuota do namespace.",
        (Operacao("ResourceQuota", "quota-namespace", corpo, "ResourceQuota"),),
    )
