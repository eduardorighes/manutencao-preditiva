"""Dados sintéticos com o mesmo formato do C-MAPSS, para os testes não dependerem do download."""

import numpy as np
import pandas as pd
import pytest

from comum import config


@pytest.fixture
def frota_sintetica() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    linhas = []
    for m in range(1, 9):
        vida = int(rng.integers(60, 120))
        for ciclo in range(1, vida + 1):
            desgaste = ciclo / vida
            linhas.append({"motor": f"u{m:03d}", "ciclo": ciclo,
                           **{s: 100 + 5 * desgaste * (i + 1) + rng.normal(0, 0.5)
                              for i, s in enumerate(config.SENSORES_UTEIS)}})
    return pd.DataFrame(linhas)
