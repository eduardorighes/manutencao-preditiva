# Imagem do serviço "dashboard". Contexto de build: a pasta src/ (para copiar o pacote comum/).
FROM ghcr.io/astral-sh/uv:0.13.10-python3.12-trixie-slim

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1
WORKDIR /app

# Só os arquivos do workspace (veja .dockerignore). O lock garante as mesmas versões do host.
COPY pyproject.toml uv.lock ./
COPY comum ./comum
COPY gateway/pyproject.toml ./gateway/
COPY ingestao/pyproject.toml ./ingestao/
COPY inferencia/pyproject.toml ./inferencia/
COPY treino/pyproject.toml ./treino/
COPY dashboard/pyproject.toml ./dashboard/
COPY ferramentas/pyproject.toml ./ferramentas/
COPY dashboard ./dashboard
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --package dashboard

# Usuário sem privilégios
RUN useradd --uid 1000 --create-home app && mkdir -p /tmp/app && chown app:app /tmp/app
USER app
ENV PATH=/app/.venv/bin:$PATH
CMD ["streamlit", "run", "dashboard/dashboard/app.py", "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true", "--browser.gatherUsageStats=false"]
