"""Cliente MQTT (paho-mqtt 2.x) com TLS e usuário/senha, igual para todos os serviços."""

from __future__ import annotations

import logging
import os
import ssl
import time
from pathlib import Path

import paho.mqtt.client as mqtt

log = logging.getLogger(__name__)


def ler_segredo(nome: str) -> str:
    """Lê um segredo entregue pelo Docker Compose em /run/secrets/<nome>.

    Fora do Docker, use SECRETS_DIR para apontar para src/secrets/ (arquivos <nome>.txt).
    """
    pasta = os.environ.get("SECRETS_DIR")
    caminho = Path(pasta) / f"{nome}.txt" if pasta else Path("/run/secrets") / nome
    return caminho.read_text(encoding="utf-8").strip()


def criar_cliente(
    client_id: str,
    usuario: str | None = None,
    senha: str | None = None,
    *,
    sessao_limpa: bool = True,
    manual_ack: bool = False,
    ca: str | None = None,
    usar_tls: bool | None = None,
) -> mqtt.Client:
    """Cria um cliente MQTT 3.1.1 já configurado (TLS opcional, credenciais opcionais)."""
    cliente = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=client_id,
        clean_session=sessao_limpa,
        protocol=mqtt.MQTTv311,
        manual_ack=manual_ack,
    )
    if usuario:
        if senha is None:
            senha = ler_segredo(os.environ.get("MQTT_SEGREDO", "mqtt_senha"))
        cliente.username_pw_set(usuario, senha)
    if usar_tls is None:
        usar_tls = os.environ.get("MQTT_TLS", "1") == "1"
    if usar_tls:
        cliente.tls_set(ca_certs=ca or os.environ.get("MQTT_CA", "/certs/ca.crt"),
                        tls_version=ssl.PROTOCOL_TLS_CLIENT)
    cliente.reconnect_delay_set(min_delay=1, max_delay=5)
    cliente.max_inflight_messages_set(100)
    return cliente


def endereco_broker() -> tuple[str, int]:
    return os.environ.get("MQTT_HOST", "broker"), int(os.environ.get("MQTT_PORT", "8883"))


def conectar_com_espera(cliente: mqtt.Client, keepalive: int = 10, tentativas: int = 60) -> None:
    """Conecta ao broker, tentando de novo enquanto ele ainda está subindo."""
    host, porta = endereco_broker()
    for tentativa in range(1, tentativas + 1):
        try:
            cliente.connect(host, porta, keepalive=keepalive)
            return
        except OSError as erro:
            log.warning("Broker %s:%s indisponível (%s); tentativa %d/%d", host, porta, erro, tentativa, tentativas)
            time.sleep(2)
    raise RuntimeError(f"Não foi possível conectar ao broker {host}:{porta}")


ARQUIVO_PRONTO = "/tmp/pronto"


def marcar_pronto() -> None:
    """Sinaliza ao healthcheck do Compose que o serviço já assinou seus tópicos."""
    Path(ARQUIVO_PRONTO).touch()
