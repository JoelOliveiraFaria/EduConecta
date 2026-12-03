"""Esquema fixo da intenção: o que o LLM pode devolver.

O LLM só traduz a frase para este JSON; nunca executa nada. Tudo o que fugir
ao esquema (campo em falta ou a mais, tipo errado, ação desconhecida) é
rejeitado aqui, antes de os guardrails olharem para o pedido.

    {
      "acao": "escalar",
      "servico": "auth",          # ou null, nas ações sobre o namespace
      "namespace": null,           # null = o namespace do orquestrador
      "parametros": {"replicas": 4},
      "esclarecimento": null       # pergunta, só em "esclarecer"
    }
"""

import re
from dataclasses import dataclass, field

CAMPOS = {"acao", "servico", "namespace", "parametros", "esclarecimento"}

# Ações que o orquestrador sabe executar, com os parâmetros de cada uma.
ACOES = {
    "escalar": {"replicas"},
    "definir_recursos": {"cpu_pedido", "cpu_limite", "memoria_pedida", "memoria_limite"},
    "definir_limitrange": {
        "cpu_limite_padrao", "memoria_limite_padrao", "cpu_pedido_padrao",
        "memoria_pedida_padrao", "cpu_max", "memoria_max",
    },
    "definir_resourcequota": {"cpu_pedidos", "cpu_limites", "memoria_pedidos", "memoria_limites", "pods"},
    "definir_hpa": {"min_replicas", "max_replicas", "cpu_alvo_percentagem"},
    "definir_networkpolicy": {"direcao", "permitir"},
    "consultar": {"recurso"},
    "esclarecer": set(),
}

# Ações que o LLM pode pedir mas que nunca se executam: existem no esquema
# para os guardrails as recusarem com um motivo claro.
ACOES_PROIBIDAS = {
    "apagar", "alterar_imagem", "alterar_env", "alterar_security_context",
    "alterar_secret", "alterar_rbac", "alterar_no",
}

QUANTIDADES = {
    "cpu_pedido", "cpu_limite", "memoria_pedida", "memoria_limite",
    "cpu_limite_padrao", "memoria_limite_padrao", "cpu_pedido_padrao",
    "memoria_pedida_padrao", "cpu_max", "memoria_max",
    "cpu_pedidos", "cpu_limites", "memoria_pedidos", "memoria_limites",
}
INTEIROS = {"replicas", "min_replicas", "max_replicas", "cpu_alvo_percentagem", "pods"}
DIRECOES = {"ingress", "egress"}
RECURSOS_CONSULTA = {"pods", "deployments", "hpa", "networkpolicies", "limitranges", "resourcequotas", "events"}

_CPU = re.compile(r"^(\d+(\.\d+)?)(m)?$")
_MEMORIA = re.compile(r"^(\d+)(Ki|Mi|Gi|Ti)?$")
_UNIDADES = {None: 1, "Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4}


class EsquemaInvalido(ValueError):
    """A saída do LLM não cumpre o esquema."""


@dataclass(frozen=True)
class Intencao:
    acao: str
    servico: str | None = None
    namespace: str | None = None
    parametros: dict = field(default_factory=dict)
    esclarecimento: str | None = None


def cpu_em_milicores(texto):
    """'500m' -> 500, '2' -> 2000, '0.5' -> 500."""
    combinacao = _CPU.match(str(texto))
    if not combinacao:
        raise EsquemaInvalido(f"CPU inválido: {texto!r}.")
    valor = float(combinacao.group(1))
    return round(valor if combinacao.group(3) else valor * 1000)


def memoria_em_bytes(texto):
    """'256Mi' -> 268435456."""
    combinacao = _MEMORIA.match(str(texto))
    if not combinacao:
        raise EsquemaInvalido(f"Memória inválida: {texto!r}.")
    return int(combinacao.group(1)) * _UNIDADES[combinacao.group(2)]


def _quantidade_valida(nome, valor):
    if not isinstance(valor, str):
        raise EsquemaInvalido(f"{nome} tem de ser um texto (ex.: '500m', '256Mi').")
    if nome.startswith("cpu"):
        cpu_em_milicores(valor)
    else:
        memoria_em_bytes(valor)


def validar_intencao(dados):
    """Converte o JSON do LLM numa Intencao, ou levanta EsquemaInvalido."""
    if not isinstance(dados, dict):
        raise EsquemaInvalido("A resposta tem de ser um objeto JSON.")
    if set(dados) != CAMPOS:
        raise EsquemaInvalido(f"Campos esperados: {sorted(CAMPOS)}; recebidos: {sorted(dados)}.")

    acao = dados["acao"]
    if acao not in ACOES and acao not in ACOES_PROIBIDAS:
        raise EsquemaInvalido(f"Ação desconhecida: {acao!r}.")

    for nome in ("servico", "namespace", "esclarecimento"):
        if dados[nome] is not None and not isinstance(dados[nome], str):
            raise EsquemaInvalido(f"{nome} tem de ser texto ou null.")

    parametros = dados["parametros"]
    if not isinstance(parametros, dict):
        raise EsquemaInvalido("parametros tem de ser um objeto.")

    permitidos = ACOES.get(acao, set())
    extra = set(parametros) - permitidos
    if extra:
        raise EsquemaInvalido(f"Parâmetros não permitidos em {acao}: {sorted(extra)}.")

    for nome, valor in parametros.items():
        if nome in QUANTIDADES:
            _quantidade_valida(nome, valor)
        elif nome in INTEIROS:
            if isinstance(valor, bool) or not isinstance(valor, int):
                raise EsquemaInvalido(f"{nome} tem de ser um inteiro.")
        elif nome == "direcao" and valor not in DIRECOES:
            raise EsquemaInvalido("direcao tem de ser 'ingress' ou 'egress'.")
        elif nome == "permitir" and not (isinstance(valor, list) and all(isinstance(v, str) for v in valor)):
            raise EsquemaInvalido("permitir tem de ser uma lista de serviços.")
        elif nome == "recurso" and valor not in RECURSOS_CONSULTA:
            raise EsquemaInvalido(f"recurso desconhecido: {valor!r}.")

    obrigatorios = {
        "escalar": {"replicas"},
        "definir_hpa": {"min_replicas", "max_replicas"},
        "definir_networkpolicy": {"direcao", "permitir"},
        "consultar": {"recurso"},
    }.get(acao, set())
    if obrigatorios - set(parametros):
        raise EsquemaInvalido(f"Faltam parâmetros em {acao}: {sorted(obrigatorios - set(parametros))}.")
    if acao in {"definir_recursos", "definir_limitrange", "definir_resourcequota"} and not parametros:
        raise EsquemaInvalido(f"{acao} precisa de pelo menos um parâmetro.")

    return Intencao(acao, dados["servico"], dados["namespace"], dict(parametros), dados["esclarecimento"])
