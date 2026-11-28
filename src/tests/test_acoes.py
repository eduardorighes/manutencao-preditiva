"""A classificação das ações (a tempo, cedo demais, tarde) segue as faixas definidas."""

import pytest

from comum import config
from comum.metricas import A_TEMPO, CEDO_DEMAIS, TARDE, classificar_acao, rmse, score_nasa


@pytest.mark.parametrize(("alerta", "falha", "esperado"), [
    (None, 200, TARDE),                                       # nunca alertou
    (195, 200, TARDE),                                        # 5 ciclos de antecedência
    (200 - config.ANTECEDENCIA_MINIMA + 1, 200, TARDE),       # 9
    (200 - config.ANTECEDENCIA_MINIMA, 200, A_TEMPO),         # 10 (limite inferior)
    (170, 200, A_TEMPO),                                      # 30
    (200 - config.ANTECEDENCIA_MAXIMA, 200, A_TEMPO),         # 60 (limite superior)
    (200 - config.ANTECEDENCIA_MAXIMA - 1, 200, CEDO_DEMAIS), # 61
    (50, 200, CEDO_DEMAIS),
])
def test_faixas(alerta, falha, esperado):
    assert classificar_acao(alerta, falha) == esperado


def test_faixas_documentadas():
    assert (config.ANTECEDENCIA_MINIMA, config.ANTECEDENCIA_MAXIMA) == (10, 60)


def test_metricas():
    assert rmse([0, 0], [3, 4]) == pytest.approx((12.5) ** 0.5)
    # prever tarde (d > 0) custa mais que prever cedo pelo mesmo erro
    assert score_nasa([50], [60]) > score_nasa([50], [40])
    assert score_nasa([50], [50]) == 0
