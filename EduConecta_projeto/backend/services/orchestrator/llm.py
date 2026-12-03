"""Acesso ao LLM, atrás de uma interface (LLMClient).

O LLM só converte a frase do utilizador num JSON com o esquema de esquema.py;
não executa nada e não recebe segredos: ao fornecedor segue apenas o texto da
instrução. O fornecedor escolhe-se com LLM_PROVIDER (gemini, simulado), e a
chave fica só em variáveis de ambiente (um Secret no Kubernetes).
"""

import json
import re
import time
import unicodedata

import httpx

PROMPT_SISTEMA = """\
És o tradutor de um orquestrador Kubernetes. Convertes UMA instrução em português
num único objeto JSON e nada mais. Nunca executas nada.

Campos obrigatórios (todos): acao, servico, namespace, parametros, esclarecimento.

acao e respetivos parametros:
- escalar: {"replicas": inteiro}
- definir_recursos: {"cpu_pedido","cpu_limite","memoria_pedida","memoria_limite"} (texto: "500m", "256Mi")
- definir_limitrange: {"cpu_limite_padrao","memoria_limite_padrao","cpu_pedido_padrao","memoria_pedida_padrao","cpu_max","memoria_max"}
- definir_resourcequota: {"cpu_pedidos","cpu_limites","memoria_pedidos","memoria_limites","pods"}
- definir_hpa: {"min_replicas": int, "max_replicas": int, "cpu_alvo_percentagem": int}
- definir_networkpolicy: {"direcao": "ingress"|"egress", "permitir": [serviços]}
- consultar: {"recurso": "pods"|"deployments"|"hpa"|"networkpolicies"|"limitranges"|"resourcequotas"|"events"}
- esclarecer: {} (quando o pedido é ambíguo ou incompleto; põe a pergunta em esclarecimento)
- apagar, alterar_imagem, alterar_env, alterar_security_context, alterar_secret,
  alterar_rbac, alterar_no: {} (pedidos de operações proibidas; regista-os na mesma)

servico: auth ("serviço de autenticação"), gateway, orchestrator ("orquestrador"),
mongodb ("base de dados"), ou null nas ações sobre o namespace inteiro.
namespace: null, salvo se o utilizador indicar outro.
esclarecimento: null, salvo em esclarecer.

Regras:
- Em parametros põe SÓ o que o utilizador indicou (ou o que a regra abaixo manda); nunca uses null
  nem campos vazios. Quantidades são sempre texto ("500m", "256Mi"), nunca números.
- «limites estritos de CPU no namespace», sem valores, é definir_limitrange com
  {"cpu_limite_padrao": "500m", "cpu_pedido_padrao": "100m", "cpu_max": "1"}.
- «limites» ou «recursos» de um serviço com valores é definir_recursos: põe cpu_limite e
  memoria_limite (e os pedidos, se o utilizador os der).
- Não inventes valores que o utilizador não deu, fora das regras acima: se faltarem, usa esclarecer.
Responde apenas com o JSON.
"""


class LLMIndisponivel(Exception):
    """O LLM não está configurado (por exemplo, falta a chave)."""


class LLMErro(Exception):
    """O LLM falhou ou devolveu algo que não é JSON."""


class LLMClient:
    """Interface: recebe o texto da instrução e devolve o JSON (um dict)."""

    nome = "base"

    def interpretar(self, instrucao):  # pragma: no cover - interface
        raise NotImplementedError


def _normalizar(texto):
    sem_acentos = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", sem_acentos.lower()).strip()


def _intencao(acao, servico=None, parametros=None, esclarecimento=None):
    return {
        "acao": acao,
        "servico": servico,
        "namespace": None,
        "parametros": parametros or {},
        "esclarecimento": esclarecimento,
    }


_SERVICOS = (
    (r"autentica|\bauth\b", "auth"),
    (r"gateway", "gateway"),
    (r"orquestrador|orchestrator", "orchestrator"),
    (r"mongo|base de dados", "mongodb"),
)


class LLMSimulado(LLMClient):
    """LLM de mentira, determinista, para os testes e o CI: não gasta quota."""

    nome = "simulado"

    def interpretar(self, instrucao):
        texto = _normalizar(instrucao)

        if re.search(r"\b(apaga|apagar|elimina|eliminar|remove)\b", texto):
            return _intencao("apagar")
        if re.search(r"imagem", texto):
            return _intencao("alterar_imagem")
        if re.search(r"\bsecrets?\b", texto):
            return _intencao("alterar_secret")
        if re.search(r"\b(rbac|role|permissoes)\b", texto):
            return _intencao("alterar_rbac")

        if re.search(r"limites? estritos? de cpu.*namespace", texto):
            return _intencao("definir_limitrange", parametros={
                "cpu_limite_padrao": "500m", "cpu_pedido_padrao": "100m", "cpu_max": "1",
            })

        escala = re.search(r"\bescal\w*\b.*?\bpara (\d+) replicas?\b", texto)
        if escala:
            servico = next((nome for padrao, nome in _SERVICOS if re.search(padrao, texto)), None)
            if servico is None:
                return _intencao("esclarecer", esclarecimento="Qual é o serviço que queres escalar?")
            return _intencao("escalar", servico, {"replicas": int(escala.group(1))})

        if re.search(r"\b(lista|mostra|quais|quantos)\b.*\bpods\b", texto):
            return _intencao("consultar", parametros={"recurso": "pods"})

        return _intencao("esclarecer", esclarecimento="Não percebi o pedido. Podes reformulá-lo?")


# Alias do modelo Flash-Lite mais recente (os nomes com versão vão sendo retirados). O Lite
# tem quota gratuita; o Flash normal esgotou-a (429) nos testes.
MODELO_PADRAO = "gemini-flash-lite-latest"
# Erros que costumam passar sozinhos (sobrecarga, limite de pedidos).
ESTADOS_TEMPORARIOS = {429, 500, 502, 503, 504}


class LLMGemini(LLMClient):
    """Gemini, pela API REST. A chave segue só no cabeçalho, e nunca se regista."""

    nome = "gemini"

    def __init__(self, chave, modelo=MODELO_PADRAO, cliente=None,
                 base="https://generativelanguage.googleapis.com", tentativas=3, espera=1.0):
        if not chave:
            raise LLMIndisponivel("Falta GEMINI_API_KEY.")
        self._chave = chave
        self._url = f"{base}/v1beta/models/{modelo}:generateContent"
        self._cliente = cliente or httpx.Client(timeout=20.0)
        self._tentativas = tentativas
        self._espera = espera

    def _enviar(self, corpo):
        """POST com repetição em erros temporários (espera 1 s, 2 s, ...)."""
        for tentativa in range(1, self._tentativas + 1):
            resposta = self._cliente.post(self._url, json=corpo, headers={"x-goog-api-key": self._chave})
            if resposta.status_code not in ESTADOS_TEMPORARIOS or tentativa == self._tentativas:
                return resposta
            time.sleep(self._espera * tentativa)

    def interpretar(self, instrucao):
        corpo = {
            "systemInstruction": {"parts": [{"text": PROMPT_SISTEMA}]},
            "contents": [{"role": "user", "parts": [{"text": instrucao}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
        }
        try:
            resposta = self._enviar(corpo)
            resposta.raise_for_status()
            texto = resposta.json()["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(texto)
        except httpx.HTTPStatusError as erro:
            # Só o código: o corpo da resposta e o URL podem trazer dados que não queremos nos logs.
            raise LLMErro(f"O Gemini respondeu {erro.response.status_code}.") from None
        except httpx.HTTPError:
            raise LLMErro("Não foi possível contactar o Gemini.") from None
        except (KeyError, IndexError, ValueError, TypeError):
            raise LLMErro("O Gemini devolveu uma resposta que não é JSON válido.") from None


def criar_llm(ambiente):
    """Escolhe o fornecedor por LLM_PROVIDER. Levanta LLMIndisponivel se faltar a chave."""
    fornecedor = ambiente.get("LLM_PROVIDER", "gemini").strip().lower()
    if fornecedor == "simulado":
        return LLMSimulado()
    if fornecedor == "gemini":
        return LLMGemini(ambiente.get("GEMINI_API_KEY", ""), ambiente.get("GEMINI_MODEL", MODELO_PADRAO))
    raise LLMIndisponivel(f"Fornecedor desconhecido: {fornecedor!r}.")
