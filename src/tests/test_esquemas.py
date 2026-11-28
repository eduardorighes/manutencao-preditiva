"""Validação das mensagens MQTT recebidas pela nuvem."""

import json

import pytest

from comum.esquemas import MensagemInvalida, validar_fim, validar_leitura


def leitura(**extra):
    base = {"fabrica": "f1", "motor": "f1-m031", "unidade": 31, "ciclo": 5, "seq": 9, "ts": 1.0,
            "config": [0.0, 0.0, 100.0], "sensores": {f"s{i}": float(i) for i in range(1, 22)}}
    base.update(extra)
    return json.dumps(base).encode()


def test_leitura_valida():
    d = validar_leitura("fabrica/f1/motor/f1-m031/leitura", leitura())
    assert d["ciclo"] == 5 and d["sensores"]["s21"] == 21.0


@pytest.mark.parametrize("topico,payload", [
    ("fabrica/f2/motor/f1-m031/leitura", leitura()),                   # motor de outra fábrica
    ("fabrica/f1/motor/f1-m031/leitura", leitura(ciclo=0)),            # ciclo inválido
    ("fabrica/f1/motor/f1-m031/leitura", leitura(sensores={"s1": 1})), # sensores faltando
    ("fabrica/f1/motor/f1-m031/leitura", b"nao e json"),
    ("fabrica/f1/motor/f1-m031/leitura", leitura(ts=float("nan"))),
])
def test_leituras_invalidas(topico, payload):
    with pytest.raises(MensagemInvalida):
        validar_leitura(topico, payload)


def test_fim():
    p = json.dumps({"fabrica": "f1", "motor": "f1-m031", "unidade": 31, "ciclo_final": 200,
                    "seq": 10, "ts": 2.0}).encode()
    assert validar_fim("fabrica/f1/motor/f1-m031/fim", p)["ciclo_final"] == 200
