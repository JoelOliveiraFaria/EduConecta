"""Autenticação da CLI: o JWT é o do Auth, e só administradores podem usar o orquestrador.

Em vez de repetir aqui o segredo de assinatura, pergunta-se ao Auth (GET /me) quem é
o dono do token: o Auth valida a assinatura, a validade e o estado da conta.
"""

from dataclasses import dataclass

import httpx


class NaoAutenticado(Exception):
    """Falta o token, ou o Auth não o aceita."""


class Proibido(Exception):
    """O token é válido, mas a conta não é de administrador."""


class AuthIndisponivel(Exception):
    """Não foi possível falar com o Auth."""


@dataclass(frozen=True)
class Utilizador:
    id: str
    perfil: str


class AutenticadorAuth:
    def __init__(self, url, cliente=None):
        self._url = url.rstrip("/")
        self._cliente = cliente or httpx.Client(timeout=5.0)

    def verificar(self, cabecalho):
        if not cabecalho or not cabecalho.startswith("Bearer ") or len(cabecalho) <= 7:
            raise NaoAutenticado("Envia o token no cabeçalho Authorization: Bearer.")
        try:
            resposta = self._cliente.get(f"{self._url}/me", headers={"Authorization": cabecalho})
        except httpx.HTTPError:
            raise AuthIndisponivel("Não foi possível confirmar o token no Auth.") from None
        if resposta.status_code in (401, 403):
            raise NaoAutenticado("O Auth não aceitou o token.")
        if resposta.status_code != 200:
            raise AuthIndisponivel("O Auth respondeu com um erro.")
        dados = resposta.json()
        if dados.get("perfil") != "admin" or dados.get("estado") != "ativo":
            raise Proibido("Só administradores podem usar o orquestrador.")
        return Utilizador(str(dados.get("id")), dados["perfil"])
