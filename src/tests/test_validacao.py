"""A validação cruzada não mistura ciclos do mesmo motor entre treino e validação."""

import numpy as np

from comum.features import montar_features
from treino.modelo import divisoes_por_motor


def test_nenhum_motor_aparece_dos_dois_lados(frota_sintetica):
    _, meta = montar_features(frota_sintetica)
    grupos = meta["motor"].to_numpy()
    vistos_na_validacao = set()
    for idx_tr, idx_val in divisoes_por_motor(grupos, n_divisoes=4):
        treino, validacao = set(grupos[idx_tr]), set(grupos[idx_val])
        assert treino.isdisjoint(validacao)
        assert len(idx_tr) + len(idx_val) == len(grupos)
        vistos_na_validacao |= validacao
    assert vistos_na_validacao == set(np.unique(grupos))   # cada motor valida uma vez
