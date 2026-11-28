"""A função de features gera o mesmo resultado no caminho do treino e no da inferência."""

import numpy as np

from comum import config
from comum.features import JanelaMotor, features_janela, montar_features, nomes_features


def test_treino_e_inferencia_geram_as_mesmas_features(frota_sintetica):
    X, meta = montar_features(frota_sintetica)
    for motor, grupo in frota_sintetica.groupby("motor"):
        janela = JanelaMotor()              # caminho da inferência: uma leitura por vez
        for _, linha in grupo.iterrows():
            janela.adicionar(int(linha["ciclo"]), linha.to_dict())
            if not janela.cheia:
                continue
            idx = meta.index[(meta["motor"] == motor) & (meta["ciclo"] == linha["ciclo"])]
            assert len(idx) == 1
            np.testing.assert_allclose(janela.features(), X.loc[idx[0]].to_numpy(), rtol=0, atol=1e-9)


def test_so_gera_features_com_janela_cheia(frota_sintetica):
    _, meta = montar_features(frota_sintetica)
    assert meta["ciclo"].min() == config.JANELA
    janela = JanelaMotor()
    for c in range(1, config.JANELA):
        janela.adicionar(c, {s: 1.0 for s in config.SENSORES_UTEIS})
    assert not janela.cheia


def test_estatisticas_da_janela():
    valores = np.column_stack([np.arange(30, dtype=float), np.full(30, 7.0)])   # rampa e constante
    f = features_janela(valores, ciclo=42)
    atual, media, desvio, incl = f[0:4]
    assert (atual, media, incl) == (29.0, 14.5, 1.0)
    assert np.isclose(desvio, np.std(np.arange(30)))
    assert list(f[4:8]) == [7.0, 7.0, 0.0, 0.0]
    assert f[-1] == 42


def test_nomes_batem_com_o_tamanho():
    assert len(nomes_features()) == 4 * len(config.SENSORES_UTEIS) + 1
