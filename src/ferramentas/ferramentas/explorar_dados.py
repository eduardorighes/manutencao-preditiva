"""uv run explorar-dados — análise exploratória rápida do FD001.

Mostra quais sensores são constantes (e por isso descartados), a correlação de cada
sensor com o RUL e estatísticas da duração dos motores. Salva em relatorio/resultados/.
"""

from __future__ import annotations

import numpy as np

from comum import config
from comum.dados import ler_linhas, ler_rul
from comum.features import dataframe_cmapss
from ferramentas.caminhos import DADOS, RESULTADOS, exigir_dados, salvar_json


def main() -> None:
    exigir_dados()
    treino = dataframe_cmapss(ler_linhas(DADOS / "train_FD001.txt"))
    teste = dataframe_cmapss(ler_linhas(DADOS / "test_FD001.txt"))
    rul_teste = ler_rul(DADOS / "RUL_FD001.txt")

    vida = treino.groupby("motor")["ciclo"].max()
    treino["rul"] = treino["motor"].map(vida) - treino["ciclo"]

    linhas = []
    for col in [f"config{i}" for i in (1, 2, 3)] + config.TODOS_SENSORES:
        serie = treino[col]
        unicos = int(serie.nunique())
        desvio = float(serie.std())
        constante = unicos <= 2 or desvio < 1e-6
        corr = float(np.corrcoef(serie, treino["rul"])[0, 1]) if desvio > 0 else float("nan")
        linhas.append({
            "variavel": col, "valores_distintos": unicos, "media": float(serie.mean()),
            "desvio": desvio, "min": float(serie.min()), "max": float(serie.max()),
            "corr_rul": corr, "constante": constante,
        })

    import pandas as pd
    tabela = pd.DataFrame(linhas)
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    tabela.to_csv(RESULTADOS / "eda_sensores.csv", index=False, float_format="%.6g")

    sensores_constantes = [l["variavel"] for l in linhas if l["constante"] and l["variavel"].startswith("s")]
    sensores_uteis = [s for s in config.TODOS_SENSORES if s not in sensores_constantes]
    resumo = {
        "motores_treino": int(treino["motor"].nunique()),
        "linhas_treino": int(len(treino)),
        "motores_teste": int(teste["motor"].nunique()),
        "linhas_teste": int(len(teste)),
        "vida_min": int(vida.min()), "vida_media": float(vida.mean()),
        "vida_mediana": float(vida.median()), "vida_max": int(vida.max()),
        "ciclos_teste_min": int(teste.groupby("motor")["ciclo"].max().min()),
        "rul_teste_min": min(rul_teste), "rul_teste_max": max(rul_teste),
        "rul_teste_medio": float(np.mean(rul_teste)),
        "sensores_constantes": sensores_constantes,
        "sensores_uteis": sensores_uteis,
        "confere_com_config": sensores_uteis == config.SENSORES_UTEIS,
    }
    salvar_json("eda_resumo.json", resumo)

    print(tabela.to_string(index=False, float_format=lambda v: f"{v:.4g}"))
    print()
    for chave, valor in resumo.items():
        print(f"{chave}: {valor}")
    if not resumo["confere_com_config"]:
        print("ATENÇÃO: a lista de sensores úteis difere de comum/config.py")


if __name__ == "__main__":
    main()
