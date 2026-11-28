"""Núcleo do treino: LightGBM, baselines, validação cruzada por motor e avaliação.

Usado pelo container `treino` (dados do MongoDB) e pela ferramenta `treinar-offline`
(dados lidos direto dos arquivos), para que os dois caminhos sejam idênticos.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from comum import config
from comum.dados import ler_linhas, ler_rul
from comum.features import dataframe_cmapss, montar_features
from comum.metricas import rmse, score_nasa

PARAMETROS_LGBM = dict(
    objective="regression",
    n_estimators=400,
    learning_rate=0.05,
    num_leaves=31,
    min_child_samples=20,
    subsample=0.8,
    subsample_freq=1,
    colsample_bytree=0.8,
    random_state=42,
    n_jobs=2,
    verbose=-1,
)


def novo_lightgbm() -> lgb.LGBMRegressor:
    return lgb.LGBMRegressor(**PARAMETROS_LGBM)


def novo_ridge():
    return make_pipeline(StandardScaler(), Ridge(alpha=1.0))


class Media:
    """Baseline: prevê sempre o RUL médio visto no treino."""

    def fit(self, X, y):
        self.valor = float(np.mean(y))
        return self

    def predict(self, X):
        return np.full(len(X), self.valor)


def limitar(previsto) -> np.ndarray:
    return np.clip(np.asarray(previsto, dtype=float), 0.0, config.TETO_RUL)


def avaliar(real, previsto) -> dict[str, float]:
    real = list(map(float, real))
    previsto = list(map(float, previsto))
    return {"rmse": rmse(real, previsto), "score_nasa": score_nasa(real, previsto), "n": len(real)}


def divisoes_por_motor(grupos, n_divisoes: int = 5):
    """GroupKFold: cada motor fica inteiro no treino OU na validação, nunca nos dois."""
    grupos = np.asarray(grupos)
    return GroupKFold(n_splits=n_divisoes).split(np.zeros(len(grupos)), groups=grupos)


def validacao_cruzada(fabrica, X: pd.DataFrame, y: np.ndarray, grupos, n_divisoes: int = 5) -> dict:
    """Validação cruzada separada por motor (veja divisoes_por_motor)."""
    rmses, scores = [], []
    for idx_tr, idx_val in divisoes_por_motor(grupos, n_divisoes):
        modelo = fabrica().fit(X.iloc[idx_tr], y[idx_tr])
        prev = limitar(modelo.predict(X.iloc[idx_val]))
        rmses.append(rmse(y[idx_val], prev))
        # score por linha (médio), pois as dobras têm tamanhos diferentes
        scores.append(score_nasa(y[idx_val], prev) / len(idx_val))
    return {"rmse_medio": float(np.mean(rmses)), "rmse_desvio": float(np.std(rmses)),
            "score_nasa_por_linha": float(np.mean(scores)), "dobras": n_divisoes}


def conjunto_validacao(pasta_dados: str | Path) -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    """Conjunto de validação fixo: último ciclo de cada motor do test_FD001.

    Devolve (X, rul_real_limitado, rul_real_sem_limite).
    """
    pasta = Path(pasta_dados)
    teste = dataframe_cmapss(ler_linhas(pasta / "test_FD001.txt"), prefixo="t")
    rul = np.array(ler_rul(pasta / "RUL_FD001.txt"), dtype=float)
    X, meta = montar_features(teste)
    ultimo = meta.groupby("motor")["ciclo"].idxmax()
    X_ult = X.loc[ultimo.values].reset_index(drop=True)
    motores = meta.loc[ultimo.values, "motor"].tolist()
    # motores "t001".."t100" na mesma ordem do RUL_FD001.txt
    ordem = [int(m[1:]) - 1 for m in motores]
    rul_ord = rul[ordem]
    return X_ult, np.minimum(rul_ord, config.TETO_RUL), rul_ord


def importancia_por_sensor(modelo: lgb.LGBMRegressor, nomes: list[str]) -> dict[str, float]:
    """Importância (ganho) somada por sensor e normalizada para somar 1."""
    ganho = modelo.booster_.feature_importance(importance_type="gain")
    soma: dict[str, float] = {}
    for nome, g in zip(nomes, ganho, strict=True):
        chave = nome.split("_")[0]
        soma[chave] = soma.get(chave, 0.0) + float(g)
    total = sum(soma.values()) or 1.0
    return dict(sorted(((k, v / total) for k, v in soma.items()), key=lambda kv: -kv[1]))


def importancia_por_feature(modelo: lgb.LGBMRegressor, nomes: list[str]) -> dict[str, float]:
    ganho = modelo.booster_.feature_importance(importance_type="gain")
    total = float(ganho.sum()) or 1.0
    return dict(sorted(((n, float(g) / total) for n, g in zip(nomes, ganho, strict=True)), key=lambda kv: -kv[1]))


def salvar_modelo(modelo: lgb.LGBMRegressor, arquivo: str | Path) -> str:
    """Salva no formato texto do LightGBM e devolve o SHA-256 do arquivo."""
    arquivo = Path(arquivo)
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    modelo.booster_.save_model(str(arquivo))
    return hashlib.sha256(arquivo.read_bytes()).hexdigest()
