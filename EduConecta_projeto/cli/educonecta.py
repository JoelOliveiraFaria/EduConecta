#!/usr/bin/env python3
"""CLI do orquestrador: escreve uma frase, vê o plano, confirma, e o cluster muda.

    python educonecta.py "Escala o serviço de autenticação para 4 réplicas"

Faz login no Auth (pelo Gateway), envia a frase ao orquestrador (POST /v1/instructions),
mostra o plano e só aplica depois de confirmares. Só usa a biblioteca standard.

Variáveis de ambiente (todas opcionais):
    EDUCONECTA_GATEWAY   URL do Gateway          (por defeito http://localhost:8080)
    EDUCONECTA_API       URL do orquestrador     (por defeito http://localhost:8091)
    EDUCONECTA_EMAIL / EDUCONECTA_PASSWORD   credenciais de administrador (senão pergunta)
"""

import argparse
import getpass
import http.client
import json
import os
import sys
import urllib.error
import urllib.request

GATEWAY = "http://localhost:8080"
API = "http://localhost:8091"


class ErroCLI(Exception):
    """Algo correu mal; a mensagem é para mostrar ao utilizador."""


def chamar(metodo, url, corpo=None, token=None):
    """Faz um pedido JSON e devolve (estado HTTP, corpo já descodificado)."""
    cabecalhos = {"Content-Type": "application/json; charset=utf-8"}
    if token:
        cabecalhos["Authorization"] = f"Bearer {token}"
    dados = json.dumps(corpo).encode("utf-8") if corpo is not None else None
    pedido = urllib.request.Request(url, data=dados, method=metodo, headers=cabecalhos)
    try:
        with urllib.request.urlopen(pedido, timeout=60) as resposta:
            return resposta.status, json.loads(resposta.read() or b"{}")
    except urllib.error.HTTPError as erro:
        try:
            return erro.code, json.loads(erro.read() or b"{}")
        except ValueError:
            return erro.code, {}
    except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException):
        # Inclui a ligação que o servidor fecha sem responder, por exemplo um port-forward
        # preso a um pod que entretanto foi substituído.
        raise ErroCLI(f"Não consegui falar com {url}. O serviço está a correr? "
                      "Se usas kubectl port-forward, volta a lançá-lo.") from None


def iniciar_sessao(gateway, email, palavra_passe, enviar=chamar):
    estado, corpo = enviar("POST", f"{gateway}/api/login", {"email": email, "password": palavra_passe})
    if estado != 200 or "access_token" not in corpo:
        raise ErroCLI(corpo.get("message") or f"Login recusado (HTTP {estado}).")
    return corpo["access_token"]


def mostrar_consulta(corpo, escrever):
    escrever(f"{corpo['recurso']}:")
    for linha in corpo["resultado"]:
        escrever("  " + "  ".join(f"{k}={v}" for k, v in linha.items()))


def executar(instrucao, api, token, confirmar, escrever=print, enviar=chamar):
    """Devolve o código de saída: 0 correu bem (ou foi cancelado), 1 recusado ou erro."""
    estado, corpo = enviar("POST", f"{api}/v1/instructions", {"instrucao": instrucao}, token)
    fase = corpo.get("estado")

    if fase == "consulta":
        mostrar_consulta(corpo, escrever)
        return 0
    if fase == "clarificacao":
        escrever(f"Preciso de mais informação: {corpo['mensagem']}")
        return 0
    if fase == "recusado":
        escrever(f"Recusado: {corpo['motivo']}")
        escrever("Nada foi alterado no cluster.")
        return 1
    if fase == "dry_run_falhou":
        escrever(f"O Kubernetes não aceitou o pedido: {corpo['motivo']}")
        escrever("Nada foi alterado no cluster.")
        return 1
    if fase != "aguarda_confirmacao":
        escrever(f"Erro: {corpo.get('message') or corpo.get('error') or f'HTTP {estado}'}")
        return 1

    escrever(f"Plano: {corpo['resumo']}")
    for operacao in corpo["operacoes"]:
        escrever(f"  - {operacao['tipo']}/{operacao['nome']}: {operacao['descricao']}")
    escrever("Validado no servidor (dry-run). Ainda nada foi alterado.")
    if not confirmar():
        escrever("Cancelado. Nada foi alterado no cluster.")
        return 0

    estado, resultado = enviar("POST", f"{api}/v1/instructions/{corpo['plano_id']}/confirm", None, token)
    if resultado.get("estado") == "aplicado":
        escrever("Aplicado: " + ", ".join(resultado["aplicadas"]))
        return 0
    escrever(f"Falhou: {resultado.get('motivo') or resultado.get('message') or f'HTTP {estado}'}")
    return 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="educonecta", description=__doc__.split("\n\n")[0])
    parser.add_argument("instrucao", nargs="+", help="a frase, em português")
    parser.add_argument("--yes", "-y", action="store_true", help="aplicar sem perguntar")
    parser.add_argument("--gateway", default=os.environ.get("EDUCONECTA_GATEWAY", GATEWAY))
    parser.add_argument("--api", default=os.environ.get("EDUCONECTA_API", API))
    args = parser.parse_args(argv)

    try:
        email = os.environ.get("EDUCONECTA_EMAIL") or input("Email de administrador: ")
        palavra_passe = os.environ.get("EDUCONECTA_PASSWORD") or getpass.getpass("Palavra-passe: ")
        token = iniciar_sessao(args.gateway, email, palavra_passe)
        confirmar = (lambda: True) if args.yes else (lambda: input("Aplicar? [s/N] ").strip().lower() in {"s", "sim"})
        return executar(" ".join(args.instrucao), args.api, token, confirmar)
    except ErroCLI as erro:
        print(f"Erro: {erro}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelado.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
