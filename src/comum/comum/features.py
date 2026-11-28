"""Cálculo de features: UMA função usada pelo treino e pela inferência.

Para cada sensor útil, na janela dos últimos `JANELA` ciclos:
valor atual, média, desvio-padrão e inclinação (tendência linear).
Também entra o número do ciclo atual.

`features_janela` é o núcleo. O treino chama `montar_features` (que aplica
`features_janela` em cada ciclo de cada motor) e a inferência chama
`JanelaMotor.features()` (que aplica `features_janela` na janela ao vivo).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence

import numpy as np

from comum import config

ESTATISTICAS = ("atual", "media", "desvio", "inclinacao")


def nomes_features(sensores: Sequence[str] = config.SENSORES_UTEIS) -> list[str]:
    nomes = [f"{s}_{e}" for s in sensores for e in ESTATISTICAS]
    return nomes + ["ciclo"]


def features_janela(valores: np.ndarray, ciclo: int) -> np.ndarray:
    """Calcula as features de uma janela.

    valores: matriz (n_ciclos, n_sensores), da leitura mais antiga para a mais nova.
    ciclo:   número do ciclo da última leitura da janela.
    """
    valores = np.asarray(valores, dtype=np.float64)
    n = valores.shape[0]
    atual = valores[-1]
    media = valores.mean(axis=0)
    desvio = valores.std(axis=0)
    # inclinação por mínimos quadrados: cov(x, v) / var(x), com x = 0..n-1
    x = np.arange(n, dtype=np.float64) - (n - 1) / 2.0
    denom = float((x * x).sum())
    inclinacao = (x @ (valores - media)) / denom if denom > 0 else np.zeros_like(media)
    # intercala (atual, media, desvio, inclinacao) por sensor, como em nomes_features
    por_sensor = np.stack([atual, media, desvio, inclinacao], axis=1).reshape(-1)
    return np.concatenate([por_sensor, [float(ciclo)]])


def montar_features(df, sensores: Sequence[str] = config.SENSORES_UTEIS, janela: int = config.JANELA):
    """Caminho do TREINO: gera uma linha de features por ciclo de cada motor.

    df: DataFrame com as colunas "motor", "ciclo" e os sensores.
    Só gera linhas a partir do ciclo em que a janela está completa (`janela` leituras),
    igual à inferência, que só prevê com a janela cheia.

    Devolve (X, meta): X com as features e meta com "motor" e "ciclo" (mesmo índice).
    """
    import pandas as pd

    nomes = nomes_features(sensores)
    linhas: list[np.ndarray] = []
    meta: list[tuple[str, int]] = []
    for motor, grupo in df.sort_values(["motor", "ciclo"]).groupby("motor", sort=False):
        valores = grupo[list(sensores)].to_numpy(dtype=np.float64)
        ciclos = grupo["ciclo"].to_numpy()
        for fim in range(janela, len(grupo) + 1):
            linhas.append(features_janela(valores[fim - janela:fim], int(ciclos[fim - 1])))
            meta.append((motor, int(ciclos[fim - 1])))
    X = pd.DataFrame(np.vstack(linhas) if linhas else np.empty((0, len(nomes))), columns=nomes)
    m = pd.DataFrame(meta, columns=["motor", "ciclo"])
    return X, m


def rotular(meta, ciclo_falha: Mapping[str, int], teto: int = config.TETO_RUL) -> np.ndarray:
    """Rotulagem tardia: RUL = ciclo_da_falha − ciclo, limitado ao teto."""
    falha = meta["motor"].map(ciclo_falha).to_numpy(dtype=np.float64)
    rul = falha - meta["ciclo"].to_numpy(dtype=np.float64)
    if np.isnan(rul).any():
        raise ValueError("Há leituras de motores sem ciclo de falha conhecido")
    return np.minimum(rul, teto)


def dataframe_cmapss(linhas: list[dict], prefixo: str = "u"):
    """Converte linhas de comum.dados.ler_linhas num DataFrame com a coluna "motor"."""
    import pandas as pd

    df = pd.DataFrame(linhas)
    df["motor"] = df["unidade"].map(lambda u: f"{prefixo}{int(u):03d}")
    return df


class JanelaMotor:
    """Caminho da INFERÊNCIA: janela deslizante dos últimos ciclos de um motor."""

    def __init__(self, sensores: Sequence[str] = config.SENSORES_UTEIS, janela: int = config.JANELA):
        self.sensores = list(sensores)
        self.tamanho = janela
        self.valores: deque[list[float]] = deque(maxlen=janela)
        self.ultimo_ciclo = 0

    def adicionar(self, ciclo: int, sensores: Mapping[str, float]) -> None:
        self.valores.append([float(sensores[s]) for s in self.sensores])
        self.ultimo_ciclo = int(ciclo)

    @property
    def cheia(self) -> bool:
        return len(self.valores) >= self.tamanho

    def features(self) -> np.ndarray:
        if not self.cheia:
            raise ValueError("Janela ainda não tem ciclos suficientes")
        return features_janela(np.array(self.valores), self.ultimo_ciclo)
