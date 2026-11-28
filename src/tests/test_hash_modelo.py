"""A inferência recusa um modelo com hash diferente do registrado."""

import numpy as np
import pytest

from inferencia.modelo import ModeloRecusado, carregar_modelo
from treino.modelo import novo_lightgbm, salvar_modelo


@pytest.fixture
def modelo_registrado(tmp_path):
    rng = np.random.default_rng(1)
    X, y = rng.normal(size=(200, 3)), rng.normal(size=200)
    modelo = novo_lightgbm().set_params(n_estimators=10).fit(X, y)
    arquivo = tmp_path / "rul_v1.txt"
    sha = salvar_modelo(modelo, arquivo)
    return {"versao": 1, "arquivo": str(arquivo), "sha256": sha, "features": modelo.booster_.feature_name()}


def test_modelo_integro_carrega(modelo_registrado):
    booster = carregar_modelo(modelo_registrado)
    assert booster.predict(np.zeros((1, 3))).shape == (1,)


def test_um_byte_alterado_e_recusado(modelo_registrado, tmp_path):
    caminho = tmp_path / "rul_v1.txt"
    dados = bytearray(caminho.read_bytes())
    dados[len(dados) // 2] ^= 0x01
    caminho.write_bytes(bytes(dados))
    with pytest.raises(ModeloRecusado, match="hash"):
        carregar_modelo(modelo_registrado)


def test_hash_registrado_diferente_e_recusado(modelo_registrado):
    with pytest.raises(ModeloRecusado):
        carregar_modelo({**modelo_registrado, "sha256": "0" * 64})


def test_modelo_salvo_em_formato_texto(modelo_registrado, tmp_path):
    assert (tmp_path / "rul_v1.txt").read_text().startswith("tree")
