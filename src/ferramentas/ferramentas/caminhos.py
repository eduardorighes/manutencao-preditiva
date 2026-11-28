"""Caminhos do repositório, iguais em Windows, Linux e macOS."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SRC = Path(__file__).resolve().parents[2]
RAIZ = SRC.parent
DADOS = SRC / "dados"
SECRETS = SRC / "secrets"
BROKER = SRC / "broker"
CERTS = BROKER / "certs"
RELATORIO = RAIZ / "relatorio"
FIGURAS = RELATORIO / "figuras"
RESULTADOS = RELATORIO / "resultados"

ARQUIVOS_FD001 = ("train_FD001.txt", "test_FD001.txt", "RUL_FD001.txt")


def dados_presentes() -> bool:
    return all((DADOS / nome).is_file() for nome in ARQUIVOS_FD001)


def exigir_dados() -> None:
    if not dados_presentes():
        sys.exit("Dados do C-MAPSS não encontrados em src/dados/. Rode antes: uv run baixar-dados")


def salvar_json(nome: str, conteudo: Any) -> Path:
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    caminho = RESULTADOS / nome
    caminho.write_text(json.dumps(conteudo, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return caminho


def docker(*args: str, verificar: bool = True, capturar: bool = True, entrada: str | None = None,
           timeout: float | None = None) -> subprocess.CompletedProcess[str]:
    """Executa um comando docker a partir da pasta src/ (onde está o docker-compose.yml)."""
    if shutil.which("docker") is None:
        sys.exit("Docker não encontrado no PATH. Instale o Docker (veja o README).")
    return subprocess.run(
        ["docker", *args], cwd=SRC, check=verificar, text=True, encoding="utf-8",
        capture_output=capturar, input=entrada, timeout=timeout,
    )


def compose(*args: str, **kwargs: Any) -> subprocess.CompletedProcess[str]:
    return docker("compose", *args, **kwargs)
