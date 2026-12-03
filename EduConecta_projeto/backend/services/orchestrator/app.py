"""API REST do orquestrador (Flask).

    POST /v1/instructions                {"instrucao": "..."}   -> plano (ou recusa, ou consulta)
    POST /v1/instructions/<id>/confirm                           -> aplica o plano
    GET  /health/live, /health/ready

O LLM só traduz a frase; o esquema e os guardrails decidem; o dry-run valida no
servidor; e nada é aplicado sem a confirmação explícita do utilizador.
"""

import logging
import re
import secrets
import time
from dataclasses import asdict

from flask import Flask, g, jsonify, request

import auditoria
from autenticacao import AuthIndisponivel, NaoAutenticado, Proibido
from cluster import ErroCluster
from esquema import EsquemaInvalido, validar_intencao
from guardrails import avaliar
from llm import LLMErro
from planeador import planear

MAX_INSTRUCAO = 500
VALIDADE_PLANO = 600  # segundos
_ID_VALIDO = re.compile(r"[A-Za-z0-9._-]{1,64}")


def _erro(codigo, mensagem, http, **extra):
    return jsonify({"error": codigo, "message": mensagem, **extra}), http


def criar_app(llm, cluster, autenticador, config, relogio=time.monotonic):
    """`llm` pode ser None (arranque degradado, sem chave): o resto continua a funcionar."""
    app = Flask(__name__)
    app.json.ensure_ascii = False
    app.config["MAX_CONTENT_LENGTH"] = 8 * 1024
    planos = {}  # id -> dict; só vive nesta réplica, por isso o orquestrador corre com 1 réplica

    @app.before_request
    def iniciar():
        g.inicio = time.perf_counter()
        recebido = request.headers.get("X-Request-Id", "")
        g.pedido_id = recebido if _ID_VALIDO.fullmatch(recebido) else secrets.token_hex(16)

    @app.after_request
    def concluir(resposta):
        resposta.headers["X-Request-Id"] = g.pedido_id
        ms = (time.perf_counter() - g.inicio) * 1000
        app.logger.info("%s %s -> %s em %.0f ms (pedido %s)",
                        request.method, request.path, resposta.status_code, ms, g.pedido_id)
        return resposta

    @app.get("/health/live")
    def live():
        return jsonify({"status": "ok", "service": "orchestrator"})

    @app.get("/health/ready")
    def ready():
        """Pronto se chegar à API do Kubernetes. Sem LLM fica 'degraded', mas continua pronto."""
        if not cluster.disponivel():
            return jsonify({"status": "not_ready", "service": "orchestrator", "cluster": "unavailable"}), 503
        return jsonify({
            "status": "ready", "service": "orchestrator", "cluster": "ok",
            "llm": llm.nome if llm else "degraded",
        })

    def autenticar():
        try:
            return autenticador.verificar(request.headers.get("Authorization", "")), None
        except NaoAutenticado as erro:
            return None, _erro("authentication_required", str(erro), 401)
        except Proibido as erro:
            return None, _erro("forbidden", str(erro), 403)
        except AuthIndisponivel as erro:
            return None, _erro("auth_unavailable", str(erro), 503)

    def limpar_expirados():
        agora = relogio()
        for chave in [c for c, p in planos.items() if p["expira"] < agora]:
            del planos[chave]

    @app.post("/v1/instructions")
    def instrucao():
        utilizador, falha = autenticar()
        if falha:
            return falha

        dados = request.get_json(silent=True)
        texto = dados.get("instrucao") if isinstance(dados, dict) and set(dados) == {"instrucao"} else None
        if not isinstance(texto, str) or not 1 <= len(texto.strip()) <= MAX_INSTRUCAO:
            return _erro("invalid_request", f"Envia {{\"instrucao\": \"...\"}} com 1 a {MAX_INSTRUCAO} caracteres.", 400)

        if llm is None:
            return _erro("llm_unavailable", "O LLM não está configurado (falta a chave). "
                         "As consultas à saúde continuam a funcionar.", 503)

        quem, pedido = utilizador.id, g.pedido_id
        try:
            bruto = llm.interpretar(texto.strip())
        except LLMErro as erro:
            auditoria.registar("llm_erro", quem, pedido, erro=str(erro))
            return _erro("llm_error", str(erro), 502)

        try:
            intencao = validar_intencao(bruto)
        except EsquemaInvalido as erro:
            auditoria.registar("esquema_invalido", quem, pedido, motivo=str(erro))
            return _erro("invalid_llm_output", "O LLM devolveu algo fora do esquema; o pedido foi rejeitado.", 422,
                         estado="rejeitado")

        resumo_intencao = {"acao": intencao.acao, "servico": intencao.servico, "parametros": intencao.parametros}
        try:
            decisao = avaliar(intencao, config, cluster)
        except ErroCluster as erro:
            return _erro("cluster_error", str(erro), 502)

        if not decisao.aprovada:
            auditoria.registar("recusado", quem, pedido, intencao=resumo_intencao, motivo=decisao.motivo)
            if decisao.precisa_clarificacao:
                return jsonify({"estado": "clarificacao", "mensagem": decisao.motivo, "intencao": resumo_intencao})
            return jsonify({"estado": "recusado", "motivo": decisao.motivo, "intencao": resumo_intencao}), 403

        try:
            if intencao.acao == "consultar":
                resultado = cluster.consultar(intencao.parametros["recurso"])
                auditoria.registar("consulta", quem, pedido, intencao=resumo_intencao)
                return jsonify({"estado": "consulta", "recurso": intencao.parametros["recurso"],
                                "resultado": resultado, "intencao": resumo_intencao})

            plano = planear(intencao, cluster)
            for operacao in plano.operacoes:
                cluster.dry_run(operacao)
        except ErroCluster as erro:
            auditoria.registar("dry_run_falhou", quem, pedido, intencao=resumo_intencao, erro=str(erro))
            return jsonify({"estado": "dry_run_falhou", "motivo": str(erro), "intencao": resumo_intencao}), 422

        limpar_expirados()
        plano_id = secrets.token_urlsafe(12)
        planos[plano_id] = {"utilizador": quem, "plano": plano, "expira": relogio() + VALIDADE_PLANO,
                            "intencao": resumo_intencao}
        auditoria.registar("plano_criado", quem, pedido, plano=plano_id, intencao=resumo_intencao)
        return jsonify({
            "estado": "aguarda_confirmacao",
            "plano_id": plano_id,
            "resumo": plano.resumo,
            "operacoes": [asdict(o) for o in plano.operacoes],
            "dry_run": "ok",
            "valido_segundos": VALIDADE_PLANO,
            "intencao": resumo_intencao,
        })

    @app.post("/v1/instructions/<plano_id>/confirm")
    def confirmar(plano_id):
        utilizador, falha = autenticar()
        if falha:
            return falha
        limpar_expirados()
        guardado = planos.get(plano_id)
        if guardado is None or guardado["utilizador"] != utilizador.id:
            return _erro("plan_not_found", "O plano não existe, expirou ou é de outro utilizador.", 404)

        quem, pedido = utilizador.id, g.pedido_id
        aplicadas = []
        try:
            for operacao in guardado["plano"].operacoes:
                cluster.aplicar(operacao)
                aplicadas.append(f"{operacao.tipo}/{operacao.nome}")
        except ErroCluster as erro:
            auditoria.registar("aplicacao_falhou", quem, pedido, plano=plano_id, aplicadas=aplicadas, erro=str(erro))
            return jsonify({"estado": "falhou", "motivo": str(erro), "aplicadas": aplicadas}), 502
        finally:
            planos.pop(plano_id, None)  # cada plano só se aplica uma vez

        auditoria.registar("aplicado", quem, pedido, plano=plano_id, aplicadas=aplicadas,
                           intencao=guardado["intencao"])
        return jsonify({"estado": "aplicado", "aplicadas": aplicadas, "resumo": guardado["plano"].resumo})

    return app
