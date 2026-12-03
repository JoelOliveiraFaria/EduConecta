"""Guardrails: decidem, em código, se uma intenção pode avançar.

Nada aqui chama o LLM nem altera o cluster. Recebe uma Intencao já validada
pelo esquema e devolve uma Decisao: aprovada, ou recusada com o motivo. Os
valores ajustáveis (namespace, limites de réplicas, tetos de CPU e memória)
vêm do ambiente, que o chart preenche a partir dos values.
"""

from dataclasses import dataclass

from esquema import ACOES_PROIBIDAS, cpu_em_milicores, memoria_em_bytes

ETIQUETA = "app.kubernetes.io/part-of"
VALOR_ETIQUETA = "educonecta"

# Tipo de objeto Kubernetes que cada ação cria ou altera.
TIPO_POR_ACAO = {
    "escalar": "Deployment",
    "definir_recursos": "Deployment",
    "definir_hpa": "HorizontalPodAutoscaler",
    "definir_networkpolicy": "NetworkPolicy",
    "definir_limitrange": "LimitRange",
    "definir_resourcequota": "ResourceQuota",
}
ACOES_NO_NAMESPACE = {"definir_limitrange", "definir_resourcequota"}

MOTIVO_PROIBIDA = {
    "apagar": "Apagar recursos não é permitido.",
    "alterar_imagem": "Mudar imagens não é permitido.",
    "alterar_env": "Mudar variáveis de ambiente não é permitido.",
    "alterar_security_context": "Mudar o securityContext não é permitido.",
    "alterar_secret": "Os Secrets nunca podem ser alterados pelo orquestrador.",
    "alterar_rbac": "O RBAC nunca pode ser alterado pelo orquestrador.",
    "alterar_no": "Os nós do cluster nunca podem ser alterados pelo orquestrador.",
}


@dataclass(frozen=True)
class ConfigGuardrails:
    namespace: str = "educonecta"
    servicos: tuple = ("auth", "gateway", "orchestrator", "mongodb")
    tipos_permitidos: frozenset = frozenset(
        {"Deployment", "HorizontalPodAutoscaler", "NetworkPolicy", "LimitRange", "ResourceQuota"}
    )
    replicas_min: int = 1
    replicas_max: int = 6
    cpu_max_milicores: int = 2000          # por contentor ou por pod
    memoria_max_bytes: int = 2 * 1024**3
    quota_cpu_max_milicores: int = 16000   # total do namespace
    quota_memoria_max_bytes: int = 16 * 1024**3
    quota_pods_max: int = 50
    # Serviços com disco ReadWriteOnce: não podem ter mais do que uma réplica.
    servicos_uma_replica: tuple = ("mongodb",)

    @classmethod
    def de_ambiente(cls, ambiente):
        """Lê GUARDRAILS_* do ambiente; o que não vier fica com o valor por defeito."""
        def inteiro(nome, padrao):
            # int(float(...)): o Helm pode escrever 2147483648 como 2.147483648e+09.
            return int(float(ambiente.get(nome, padrao)))

        return cls(
            namespace=ambiente.get("GUARDRAILS_NAMESPACE", cls.namespace),
            replicas_min=inteiro("GUARDRAILS_REPLICAS_MIN", cls.replicas_min),
            replicas_max=inteiro("GUARDRAILS_REPLICAS_MAX", cls.replicas_max),
            cpu_max_milicores=inteiro("GUARDRAILS_CPU_MAX_MILICORES", cls.cpu_max_milicores),
            memoria_max_bytes=inteiro("GUARDRAILS_MEMORIA_MAX_BYTES", cls.memoria_max_bytes),
        )


@dataclass(frozen=True)
class Decisao:
    aprovada: bool
    motivo: str
    tipo_recurso: str | None = None
    precisa_clarificacao: bool = False


def _aprovar(intencao, motivo="Pedido dentro dos limites definidos."):
    return Decisao(True, motivo, TIPO_POR_ACAO.get(intencao.acao))


def _recusar(motivo, **extra):
    return Decisao(False, motivo, **extra)


def avaliar(intencao, config, cluster):
    """Decide se `intencao` pode avançar.

    `cluster` só precisa de `etiquetas(tipo, nome)`, que devolve as etiquetas do
    objeto, ou None se não existir. Assim, os testes passam um cluster falso.
    """
    acao = intencao.acao

    if acao == "esclarecer":
        pergunta = intencao.esclarecimento or "Não percebi o pedido. Podes reformulá-lo?"
        return _recusar(pergunta, precisa_clarificacao=True)

    if acao in ACOES_PROIBIDAS:
        return _recusar(MOTIVO_PROIBIDA[acao])

    if intencao.namespace not in (None, config.namespace):
        return _recusar(f"Só se pode atuar no namespace '{config.namespace}'.")

    if acao == "consultar":
        return _aprovar(intencao, "Consulta só de leitura.")

    tipo = TIPO_POR_ACAO[acao]
    if tipo not in config.tipos_permitidos:
        return _recusar(f"O tipo {tipo} não é permitido.")

    if acao not in ACOES_NO_NAMESPACE:
        servico = intencao.servico
        if servico is None:
            return _recusar("Qual é o serviço?", precisa_clarificacao=True)
        if servico not in config.servicos:
            return _recusar(f"O serviço '{servico}' não faz parte do EduConecta.")
        etiquetas = cluster.etiquetas("Deployment", servico)
        if etiquetas is None:
            return _recusar(f"O serviço '{servico}' não existe no namespace.")
        if etiquetas.get(ETIQUETA) != VALOR_ETIQUETA:
            return _recusar(f"O serviço '{servico}' não pertence ao chart ({ETIQUETA}).")

    verificar = {
        "escalar": _escalar,
        "definir_recursos": _recursos,
        "definir_hpa": _hpa,
        "definir_networkpolicy": _networkpolicy,
        "definir_limitrange": _limitrange,
        "definir_resourcequota": _resourcequota,
    }[acao]
    motivo = verificar(intencao, config)
    return _recusar(motivo) if motivo else _aprovar(intencao)


def _fora_do_intervalo(replicas, config, servico):
    if servico in config.servicos_uma_replica and replicas != 1:
        return f"O serviço '{servico}' guarda dados num disco e só pode ter 1 réplica."
    if not config.replicas_min <= replicas <= config.replicas_max:
        return f"O número de réplicas tem de estar entre {config.replicas_min} e {config.replicas_max}."
    return None


def _escalar(intencao, config):
    return _fora_do_intervalo(intencao.parametros["replicas"], config, intencao.servico)


def _acima_do_teto(parametros, config):
    for nome, valor in parametros.items():
        if nome.startswith("cpu") and cpu_em_milicores(valor) > config.cpu_max_milicores:
            return f"{nome}={valor} ultrapassa o teto de CPU ({config.cpu_max_milicores}m)."
        if nome.startswith("memoria") and memoria_em_bytes(valor) > config.memoria_max_bytes:
            return f"{nome}={valor} ultrapassa o teto de memória ({config.memoria_max_bytes // 1024**2}Mi)."
    return None


def _recursos(intencao, config):
    p = intencao.parametros
    if "cpu_limite" not in p or "memoria_limite" not in p:
        return "Os limits de CPU e de memória são obrigatórios."
    if "cpu_pedido" in p and cpu_em_milicores(p["cpu_pedido"]) > cpu_em_milicores(p["cpu_limite"]):
        return "O pedido de CPU não pode ser maior do que o limite."
    if "memoria_pedida" in p and memoria_em_bytes(p["memoria_pedida"]) > memoria_em_bytes(p["memoria_limite"]):
        return "O pedido de memória não pode ser maior do que o limite."
    return _acima_do_teto(p, config)


def _hpa(intencao, config):
    p = intencao.parametros
    if p["min_replicas"] > p["max_replicas"]:
        return "O mínimo de réplicas não pode ser maior do que o máximo."
    for valor in (p["min_replicas"], p["max_replicas"]):
        motivo = _fora_do_intervalo(valor, config, intencao.servico)
        if motivo:
            return motivo
    alvo = p.get("cpu_alvo_percentagem", 70)
    if not 10 <= alvo <= 95:
        return "O alvo de CPU do HPA tem de estar entre 10% e 95%."
    return None


def _networkpolicy(intencao, config):
    servico, p = intencao.servico, intencao.parametros
    if servico == "gateway":
        return "Nenhuma NetworkPolicy pode isolar o Gateway, que é a única entrada do cluster."
    desconhecidos = [s for s in p["permitir"] if s not in config.servicos]
    if desconhecidos:
        return f"Serviços desconhecidos na política: {desconhecidos}."
    if servico in ("auth", "mongodb") and p["direcao"] == "egress":
        return "Uma política de saída cortaria o Auth da base de dados."
    if servico == "auth" and "gateway" not in p["permitir"]:
        return "A política tem de permitir o Gateway, senão o Auth fica inacessível."
    if servico == "mongodb" and "auth" not in p["permitir"]:
        return "A política tem de permitir o Auth, senão o Auth perde a base de dados."
    return None


def _limitrange(intencao, config):
    p = intencao.parametros
    if "cpu_limite_padrao" not in p and "memoria_limite_padrao" not in p:
        return "O LimitRange tem de definir pelo menos um limite por defeito (CPU ou memória)."
    return _acima_do_teto(p, config)


def _resourcequota(intencao, config):
    p = intencao.parametros
    for nome in ("cpu_pedidos", "cpu_limites"):
        if nome in p and cpu_em_milicores(p[nome]) > config.quota_cpu_max_milicores:
            return f"{nome}={p[nome]} ultrapassa o teto da quota de CPU."
    for nome in ("memoria_pedidos", "memoria_limites"):
        if nome in p and memoria_em_bytes(p[nome]) > config.quota_memoria_max_bytes:
            return f"{nome}={p[nome]} ultrapassa o teto da quota de memória."
    if p.get("pods", 0) > config.quota_pods_max:
        return f"A quota de pods ultrapassa o teto ({config.quota_pods_max})."
    return None
