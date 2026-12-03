# ---- Estágio 1: build — instala as dependências num prefixo isolado ----
FROM python:3.14-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

COPY requirements.txt .
RUN pip install --prefix=/install -r requirements.txt

# ---- Estágio 2: runtime — só as dependências instaladas e o código ----
FROM python:3.14-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# UID fixo (1000), igual ao runAsUser do chart Helm.
RUN useradd --uid 1000 --no-create-home --shell /usr/sbin/nologin appuser

WORKDIR /app

COPY --from=builder /install /usr/local

# O runtime não instala nada: o pip só ocupa espaço e alarga a superfície de ataque.
RUN pip uninstall -y pip

COPY --chown=appuser:appuser . .

USER appuser

EXPOSE 8080

# Um só worker: o limite de pedidos e a saúde dos serviços vivem em memória.
CMD ["hypercorn", "--bind", "0.0.0.0:8080", "--workers", "1", "--error-logfile", "-", "app:app"]
