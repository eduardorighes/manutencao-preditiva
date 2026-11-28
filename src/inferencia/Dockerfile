# Imagem do serviço "inferencia". Contexto de build: a pasta src/ (para copiar o pacote comum/).
FROM ghcr.io/astral-sh/uv:0.13.10-python3.12-trixie-slim

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
# Só os arquivos do workspace (veja .dockerignore). O lock garante as mesmas versões do host.
COPY pyproject.toml uv.lock ./
COPY comum ./comum
COPY gateway/pyproject.toml ./gateway/
COPY ingestao/pyproject.toml ./ingestao/
COPY inferencia/pyproject.toml ./inferencia/
COPY treino/pyproject.toml ./treino/
COPY dashboard/pyproject.toml ./dashboard/
COPY ferramentas/pyproject.toml ./ferramentas/
COPY inferencia ./inferencia
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --package inferencia

# Usuário sem privilégios
RUN useradd --uid 1000 --create-home app && mkdir -p /modelos && chown app:app /modelos
USER app
ENV PATH=/app/.venv/bin:$PATH
CMD ["inferencia"]
