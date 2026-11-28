"""O pacote e a imagem do gateway não dependem de bibliotecas de IA."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1]
PROIBIDAS = {"lightgbm", "scikit-learn", "sklearn", "onnxruntime", "onnx", "torch", "tensorflow", "xgboost"}


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv não encontrado")
def test_dependencias_resolvidas_do_gateway_nao_incluem_ia():
    # mesma resolução usada no Dockerfile (uv sync --frozen --no-dev --package gateway)
    saida = subprocess.run(
        ["uv", "export", "--frozen", "--no-dev", "--package", "gateway", "--no-hashes", "--no-header"],
        cwd=SRC, check=True, capture_output=True, text=True).stdout
    pacotes = {re.split(r"[=<>; @]", l.strip())[0].lower() for l in saida.splitlines()
               if l.strip() and not l.startswith(("#", " "))}
    assert "paho-mqtt" in pacotes
    assert not (pacotes & PROIBIDAS), pacotes & PROIBIDAS


def test_codigo_do_gateway_nao_importa_ia():
    for arquivo in (SRC / "gateway" / "gateway").glob("*.py"):
        texto = arquivo.read_text(encoding="utf-8")
        for lib in ("lightgbm", "sklearn", "onnx", "numpy", "pandas"):
            assert not re.search(rf"^\s*(import|from)\s+{lib}\b", texto, re.M), f"{arquivo.name} importa {lib}"


def test_dockerfile_do_gateway_instala_so_o_pacote_gateway():
    texto = (SRC / "gateway" / "Dockerfile").read_text(encoding="utf-8")
    assert "--package gateway" in texto
    assert "lightgbm" not in texto.lower() and "libgomp" not in texto
