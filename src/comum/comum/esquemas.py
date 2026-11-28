"""Tópicos MQTT e validação das mensagens trocadas entre borda e nuvem."""

from __future__ import annotations

import json
import math
import re
from typing import Any

from comum import config

# --- Tópicos ----------------------------------------------------------------
def topico_leitura(fabrica: str, motor: str) -> str:
    return f"fabrica/{fabrica}/motor/{motor}/leitura"


def topico_fim(fabrica: str, motor: str) -> str:
    return f"fabrica/{fabrica}/motor/{motor}/fim"


def topico_comando(fabrica: str, motor: str) -> str:
    return f"fabrica/{fabrica}/motor/{motor}/comando"


def topico_status(fabrica: str) -> str:
    return f"gateway/{fabrica}/status"


ASSINATURA_LEITURAS = "fabrica/+/motor/+/leitura"
ASSINATURA_FIM = "fabrica/+/motor/+/fim"
ASSINATURA_STATUS = "gateway/+/status"

_RE_TOPICO = re.compile(r"^fabrica/(?P<fabrica>[a-z0-9]+)/motor/(?P<motor>[a-z0-9-]+)/(?P<tipo>leitura|fim|comando)$")
_RE_FABRICA = re.compile(r"^f[0-9]+$")
_RE_MOTOR = re.compile(r"^(?P<fabrica>f[0-9]+)-m[0-9]{3}$")


class MensagemInvalida(ValueError):
    """Mensagem recusada pela validação."""


def analisar_topico(topico: str) -> tuple[str, str, str]:
    """Devolve (fabrica, motor, tipo) ou levanta MensagemInvalida."""
    m = _RE_TOPICO.match(topico)
    if not m:
        raise MensagemInvalida(f"tópico desconhecido: {topico}")
    return m["fabrica"], m["motor"], m["tipo"]


def _decodificar(payload: bytes) -> dict[str, Any]:
    try:
        dados = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as erro:
        raise MensagemInvalida(f"JSON inválido: {erro}") from erro
    if not isinstance(dados, dict):
        raise MensagemInvalida("a mensagem deve ser um objeto JSON")
    return dados


def _numero(dados: dict[str, Any], chave: str) -> float:
    valor = dados.get(chave)
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor):
        raise MensagemInvalida(f"campo '{chave}' ausente ou não numérico")
    return float(valor)


def _inteiro_positivo(dados: dict[str, Any], chave: str) -> int:
    valor = dados.get(chave)
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 1:
        raise MensagemInvalida(f"campo '{chave}' deve ser inteiro ≥ 1")
    return valor


def _conferir_origem(topico: str, dados: dict[str, Any], tipo_esperado: str) -> tuple[str, str]:
    fabrica, motor, tipo = analisar_topico(topico)
    if tipo != tipo_esperado:
        raise MensagemInvalida(f"esperava tópico de {tipo_esperado}, recebi {tipo}")
    m = _RE_MOTOR.match(motor)
    if not m or m["fabrica"] != fabrica:
        raise MensagemInvalida(f"motor '{motor}' não pertence à fábrica '{fabrica}'")
    if dados.get("fabrica") != fabrica or dados.get("motor") != motor:
        raise MensagemInvalida("fábrica/motor do conteúdo não conferem com o tópico")
    return fabrica, motor


def validar_leitura(topico: str, payload: bytes) -> dict[str, Any]:
    """Valida uma leitura e devolve um dicionário normalizado."""
    dados = _decodificar(payload)
    fabrica, motor = _conferir_origem(topico, dados, "leitura")
    sensores = dados.get("sensores")
    if not isinstance(sensores, dict):
        raise MensagemInvalida("campo 'sensores' ausente")
    faltando = [s for s in config.TODOS_SENSORES if s not in sensores]
    if faltando:
        raise MensagemInvalida(f"sensores ausentes: {faltando}")
    cfg = dados.get("config")
    if not isinstance(cfg, list) or len(cfg) != 3:
        raise MensagemInvalida("campo 'config' deve ter 3 valores")
    return {
        "fabrica": fabrica,
        "motor": motor,
        "unidade": _inteiro_positivo(dados, "unidade"),
        "ciclo": _inteiro_positivo(dados, "ciclo"),
        "seq": _inteiro_positivo(dados, "seq"),
        "ts": _numero(dados, "ts"),
        "config": [_numero({"v": v}, "v") for v in cfg],
        "sensores": {s: _numero(sensores, s) for s in config.TODOS_SENSORES},
        "offline": bool(dados.get("offline", False)),
        "manutencao_agendada": bool(dados.get("manutencao_agendada", False)),
    }


def validar_fim(topico: str, payload: bytes) -> dict[str, Any]:
    dados = _decodificar(payload)
    fabrica, motor = _conferir_origem(topico, dados, "fim")
    return {
        "fabrica": fabrica,
        "motor": motor,
        "unidade": _inteiro_positivo(dados, "unidade"),
        "ciclo_final": _inteiro_positivo(dados, "ciclo_final"),
        "seq": _inteiro_positivo(dados, "seq"),
        "ts": _numero(dados, "ts"),
    }


def validar_fabrica(fabrica: str) -> str:
    if not _RE_FABRICA.match(fabrica):
        raise MensagemInvalida(f"fábrica inválida: {fabrica}")
    return fabrica
