"""Carregamento seguro do modelo: o SHA-256 do arquivo precisa bater com o registrado."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import lightgbm as lgb


class ModeloRecusado(RuntimeError):
    """O arquivo do modelo não confere com o registro no MongoDB."""


def sha256_arquivo(caminho: str | Path) -> str:
    return hashlib.sha256(Path(caminho).read_bytes()).hexdigest()


def carregar_modelo(doc: dict[str, Any]) -> lgb.Booster:
    """Confere o hash e carrega o modelo no formato texto do LightGBM.

    O arquivo é lido uma única vez: o hash é calculado sobre os mesmos bytes
    que são entregues ao LightGBM (evita trocar o arquivo entre a conferência e a carga).
    """
    caminho = Path(doc["arquivo"])
    if not caminho.is_file():
        raise ModeloRecusado(f"arquivo do modelo v{doc.get('versao')} não encontrado: {caminho}")
    conteudo = caminho.read_bytes()
    calculado = hashlib.sha256(conteudo).hexdigest()
    if calculado != doc["sha256"]:
        raise ModeloRecusado(
            f"hash do modelo v{doc.get('versao')} não confere "
            f"(registrado {doc['sha256'][:12]}…, arquivo {calculado[:12]}…): arquivo recusado"
        )
    booster = lgb.Booster(model_str=conteudo.decode("utf-8"))
    esperadas = list(doc.get("features", []))
    if esperadas and booster.feature_name() != esperadas:
        raise ModeloRecusado("lista de features do modelo difere da registrada")
    return booster
