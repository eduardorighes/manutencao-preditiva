"""O cálculo do RUL (rotulagem tardia) e do teto está correto."""

import numpy as np
import pandas as pd
import pytest

from comum.features import rotular


def test_rul_e_ciclo_da_falha_menos_ciclo_com_teto():
    meta = pd.DataFrame({"motor": ["a"] * 4 + ["b"] * 2, "ciclo": [1, 100, 199, 200, 10, 50]})
    y = rotular(meta, {"a": 200, "b": 50}, teto=125)
    np.testing.assert_array_equal(y, [125, 100, 1, 0, 40, 0])


def test_motor_sem_falha_conhecida_nao_e_rotulado():
    meta = pd.DataFrame({"motor": ["a", "x"], "ciclo": [1, 1]})
    with pytest.raises(ValueError):
        rotular(meta, {"a": 10})
