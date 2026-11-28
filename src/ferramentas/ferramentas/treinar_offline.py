"""uv run treinar-offline — treina e avalia fora do Docker (baselines + LightGBM).

1. Validação cruzada por motor (GroupKFold) no train_FD001 inteiro (100 motores).
2. Avaliação no conjunto fixo (último ciclo de cada motor do test_FD001 × RUL_FD001).
3. Curva de aprendizado de referência: LightGBM com 30, 40, ..., 100 motores.
Resultados em relatorio/resultados/treino_offline.json.
"""

from __future__ import annotations

import time

import numpy as np

from comum import config
from comum.dados import ler_linhas
from comum.features import dataframe_cmapss, montar_features, rotular
from ferramentas.caminhos import DADOS, exigir_dados, salvar_json
from treino.modelo import (
    PARAMETROS_LGBM, Media, avaliar, conjunto_validacao, importancia_por_feature,
    importancia_por_sensor, limitar, novo_lightgbm, novo_ridge, validacao_cruzada,
)


def main() -> None:
    exigir_dados()
    inicio = time.perf_counter()
    treino = dataframe_cmapss(ler_linhas(DADOS / "train_FD001.txt"))
    X, meta = montar_features(treino)
    ciclo_falha = treino.groupby("motor")["ciclo"].max().to_dict()
    y = rotular(meta, ciclo_falha)
    grupos = meta["motor"].to_numpy()
    X_val, y_val, y_val_bruto = conjunto_validacao(DADOS)
    print(f"Features: {X.shape[1]} colunas, {len(X)} linhas de treino; validação: {len(X_val)} motores")

    modelos = {"media": Media, "ridge": novo_ridge, "lightgbm": novo_lightgbm}
    resultados: dict[str, dict] = {}
    finais = {}
    for nome, fabrica in modelos.items():
        t0 = time.perf_counter()
        cv = validacao_cruzada(fabrica, X, y, grupos)
        modelo = fabrica().fit(X, y)
        prev = limitar(modelo.predict(X_val))
        resultados[nome] = {
            "validacao_cruzada": cv,
            "teste": avaliar(y_val, prev),
            "teste_rul_sem_teto": avaliar(y_val_bruto, prev),
            "segundos": time.perf_counter() - t0,
        }
        finais[nome] = modelo
        print(f"{nome:9s} CV RMSE={cv['rmse_medio']:.2f}±{cv['rmse_desvio']:.2f} | "
              f"teste RMSE={resultados[nome]['teste']['rmse']:.2f} score={resultados[nome]['teste']['score_nasa']:.0f}")

    # curva de aprendizado de referência (motores 1..n, mesma ordem da simulação)
    curva = []
    unidades = sorted(treino["motor"].unique())
    for n in range(30, 101, 10):
        escolhidos = set(unidades[:n])
        mascara = meta["motor"].isin(escolhidos).to_numpy()
        modelo = novo_lightgbm().fit(X[mascara], y[mascara])
        metr = avaliar(y_val, limitar(modelo.predict(X_val)))
        curva.append({"motores": n, **metr})
        print(f"curva: {n:3d} motores → RMSE={metr['rmse']:.2f} score={metr['score_nasa']:.0f}")

    nomes = list(X.columns)
    lgbm = finais["lightgbm"]
    salvar_json("treino_offline.json", {
        "conjunto": "FD001",
        "teto_rul": config.TETO_RUL,
        "janela": config.JANELA,
        "sensores": config.SENSORES_UTEIS,
        "n_features": len(nomes),
        "linhas_treino": int(len(X)),
        "motores_treino": int(len(unidades)),
        "motores_validacao": int(len(X_val)),
        "parametros_lightgbm": PARAMETROS_LGBM,
        "modelos": resultados,
        "curva_aprendizado": curva,
        "importancia_sensor": importancia_por_sensor(lgbm, nomes),
        "importancia_feature_top10": dict(list(importancia_por_feature(lgbm, nomes).items())[:10]),
        "segundos_total": time.perf_counter() - inicio,
    })
    print(f"Concluído em {time.perf_counter() - inicio:.1f} s. Resultados em relatorio/resultados/treino_offline.json")


if __name__ == "__main__":
    main()
