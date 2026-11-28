"""Métricas de avaliação e classificação das ações preventivas (sem dependências pesadas)."""

from __future__ import annotations

import math
from collections.abc import Iterable

from comum import config


def rmse(real: Iterable[float], previsto: Iterable[float]) -> float:
    pares = list(zip(real, previsto, strict=True))
    if not pares:
        return float("nan")
    return math.sqrt(sum((p - r) ** 2 for r, p in pares) / len(pares))


def score_nasa(real: Iterable[float], previsto: Iterable[float]) -> float:
    """Score do desafio PHM08 (Saxena et al., 2008). Quanto menor, melhor.

    d = previsto − real. Prever tarde (d > 0, o motor falha antes do previsto)
    é punido mais do que prever cedo: exp(d/10) − 1 contra exp(−d/13) − 1.
    """
    total = 0.0
    for r, p in zip(real, previsto, strict=True):
        d = p - r
        total += math.exp(-d / 13.0) - 1.0 if d < 0 else math.exp(d / 10.0) - 1.0
    return total


A_TEMPO = "a tempo"
CEDO_DEMAIS = "cedo demais"
TARDE = "tarde"


def classificar_acao(
    ciclo_alerta: int | None,
    ciclo_falha: int,
    minima: int = config.ANTECEDENCIA_MINIMA,
    maxima: int = config.ANTECEDENCIA_MAXIMA,
) -> str:
    """Classifica a ação preventiva de um motor.

    antecedência = ciclo_falha − ciclo_alerta
      sem alerta ou antecedência < minima  → "tarde"
      minima ≤ antecedência ≤ maxima       → "a tempo"
      antecedência > maxima                → "cedo demais"
    """
    if ciclo_alerta is None:
        return TARDE
    antecedencia = ciclo_falha - ciclo_alerta
    if antecedencia < minima:
        return TARDE
    if antecedencia > maxima:
        return CEDO_DEMAIS
    return A_TEMPO
