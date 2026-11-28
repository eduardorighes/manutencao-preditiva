"""Inferência contínua (somente na nuvem).

A cada leitura: atualiza a janela do motor, calcula as features (mesma função do
treino), prevê o RUL com o modelo em produção, limita entre 0 e 125 e suaviza com
média móvel exponencial. Se o RUL suavizado ficar abaixo do limite por N ciclos
seguidos, executa as ações preventivas: alerta, ordem de manutenção e comando MQTT.

O modelo é recarregado sozinho quando o treino promove uma versão nova, sempre
conferindo o SHA-256 antes de carregar.
"""

from __future__ import annotations

import json
import logging
import queue
import signal
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

import numpy as np
import paho.mqtt.client as mqtt
from pymongo import DESCENDING
from pymongo.errors import DuplicateKeyError

from comum import config, esquemas
from comum.features import JanelaMotor
from comum.mongo import conectar, criar_indices
from comum.mqtt import conectar_com_espera, criar_cliente, marcar_pronto
from inferencia.modelo import ModeloRecusado, carregar_modelo

logging.basicConfig(level=logging.INFO, format="%(asctime)s [inferencia] %(levelname)s %(message)s")
log = logging.getLogger("inferencia")

ESPERA_LACUNA_S = 10.0   # quanto esperar por uma leitura que faltou antes de seguir


@dataclass
class EstadoMotor:
    janela: JanelaMotor = field(default_factory=JanelaMotor)
    rul_suavizado: float | None = None
    abaixo_seguidos: int = 0
    alertado: bool = False
    pendentes: dict[int, tuple[dict, float]] = field(default_factory=dict)   # ciclo -> (leitura, chegada)


class Inferencia:
    def __init__(self) -> None:
        self.db = conectar("inferencia")
        criar_indices(self.db)
        self.parar = threading.Event()
        self.fila: queue.Queue[mqtt.MQTTMessage] = queue.Queue()
        self.motores: dict[str, EstadoMotor] = {}
        self.booster = None
        self.versao: int | None = None
        self._recusados: set[tuple[int, str]] = set()
        self.cliente = criar_cliente(client_id="inferencia", usuario="inferencia", sessao_limpa=False)
        self.cliente.on_connect = self._ao_conectar
        self.cliente.on_subscribe = lambda *_: marcar_pronto()
        self.cliente.on_message = lambda _c, _u, msg: self.fila.put(msg)

    # --- modelo -------------------------------------------------------------
    def _verificar_modelo(self) -> None:
        doc = self.db.modelos.find_one({"status": "producao"}, sort=[("versao", DESCENDING)])
        if doc is None or doc["versao"] == self.versao or (doc["versao"], doc["sha256"]) in self._recusados:
            return
        try:
            booster = carregar_modelo(doc)
        except ModeloRecusado as erro:
            self._recusados.add((doc["versao"], doc["sha256"]))
            log.error("%s. Mantendo a versão atual (v%s).", erro, self.versao)
            self.db.eventos_modelo.insert_one({"ts": datetime.now(tz=UTC), "versao": doc["versao"],
                                               "evento": "recusado", "motivo": str(erro)})
            return
        self.booster, anterior, self.versao = booster, self.versao, doc["versao"]
        log.info("Modelo v%d carregado (hash conferido; antes: v%s)", self.versao, anterior)
        self.db.eventos_modelo.insert_one({"ts": datetime.now(tz=UTC), "versao": self.versao,
                                           "evento": "carregado", "anterior": anterior})

    def _vigiar_modelo(self) -> None:
        while not self.parar.is_set():
            try:
                self._verificar_modelo()
            except Exception:
                log.exception("Falha ao verificar modelo")
            self.parar.wait(5)

    # --- estado inicial -------------------------------------------------------
    def _restaurar(self) -> None:
        """Se a inferência reiniciar, recarrega as janelas a partir da coleção `leituras`."""
        alertados = {a["motor"] for a in self.db.alertas.find({}, {"motor": 1})}
        for m in self.db.motores.find({"status": "operando"}, {"_id": 1}):
            estado = EstadoMotor(alertado=m["_id"] in alertados)
            ultimas = list(self.db.leituras.find({"motor": m["_id"]}).sort("ciclo", DESCENDING).limit(config.JANELA))
            for l in reversed(ultimas):
                estado.janela.adicionar(l["ciclo"], l["sensores"])
            p = self.db.predicoes.find_one({"motor": m["_id"]}, sort=[("ciclo", DESCENDING)])
            if p:
                estado.rul_suavizado = p["rul_previsto"]
            self.motores[m["_id"]] = estado
        if self.motores:
            log.info("Estado restaurado para %d motores em operação", len(self.motores))

    # --- MQTT -----------------------------------------------------------------
    def _ao_conectar(self, cliente, _u, _f, codigo, _p) -> None:
        if codigo.is_failure:
            log.error("Conexão recusada pelo broker: %s", codigo)
            return
        log.info("Conectado ao broker")
        cliente.subscribe(esquemas.ASSINATURA_LEITURAS, qos=1)

    # --- processamento ----------------------------------------------------------
    def _receber(self, msg: mqtt.MQTTMessage) -> None:
        try:
            leitura = esquemas.validar_leitura(msg.topic, msg.payload)
        except esquemas.MensagemInvalida as erro:
            log.warning("Leitura ignorada (%s): %s", msg.topic, erro)
            return
        estado = self.motores.setdefault(leitura["motor"], EstadoMotor())
        ciclo = leitura["ciclo"]
        if ciclo <= estado.janela.ultimo_ciclo:
            return                                # duplicata (QoS 1) ou já processada
        estado.pendentes[ciclo] = (leitura, time.monotonic())
        self._drenar(leitura["motor"], estado)

    def _drenar(self, motor: str, estado: EstadoMotor) -> None:
        """Processa as leituras pendentes em ordem de ciclo."""
        while estado.pendentes:
            proximo = estado.janela.ultimo_ciclo + 1
            if proximo in estado.pendentes:
                leitura, _ = estado.pendentes.pop(proximo)
            else:
                menor = min(estado.pendentes)
                if time.monotonic() - estado.pendentes[menor][1] < ESPERA_LACUNA_S:
                    return                        # aguarda a leitura que falta
                log.warning("%s: ciclos %d..%d não chegaram; seguindo", motor, proximo, menor - 1)
                leitura, _ = estado.pendentes.pop(menor)
            self._processar(motor, estado, leitura)

    def _processar(self, motor: str, estado: EstadoMotor, leitura: dict) -> None:
        estado.janela.adicionar(leitura["ciclo"], leitura["sensores"])
        if self.booster is None or not estado.janela.cheia:
            return
        x = estado.janela.features().reshape(1, -1)
        bruto = float(self.booster.predict(x)[0])
        limitado = float(np.clip(bruto, 0.0, config.TETO_RUL))
        a = config.ALFA_SUAVIZACAO
        estado.rul_suavizado = limitado if estado.rul_suavizado is None else a * limitado + (1 - a) * estado.rul_suavizado
        agora = datetime.now(tz=UTC)
        ts_gateway = datetime.fromtimestamp(leitura["ts"], tz=UTC)
        latencia_ms = (agora - ts_gateway).total_seconds() * 1000.0
        atrasado = leitura["offline"] or latencia_ms > config.LIMITE_ATRASO_S * 1000
        try:
            self.db.predicoes.insert_one({
                "motor": motor, "fabrica": leitura["fabrica"], "ciclo": leitura["ciclo"],
                "rul_bruto": bruto, "rul_previsto": estado.rul_suavizado, "modelo_versao": self.versao,
                "ts_gateway": ts_gateway, "ts_predicao": agora, "latencia_ms": latencia_ms,
                "atrasado": atrasado,
            })
        except DuplicateKeyError:
            return
        # --- ações preventivas -------------------------------------------------
        if estado.rul_suavizado < config.LIMITE_ALERTA:
            estado.abaixo_seguidos += 1
        else:
            estado.abaixo_seguidos = 0
        if estado.abaixo_seguidos >= config.CICLOS_CONSECUTIVOS and not estado.alertado:
            estado.alertado = True
            self._acao_preventiva(motor, leitura, estado.rul_suavizado, agora, atrasado, latencia_ms)

    def _acao_preventiva(self, motor: str, leitura: dict, rul: float, agora: datetime,
                         atrasado: bool, latencia_ms: float) -> None:
        fabrica = leitura["fabrica"]
        prioridade = "alta" if rul < config.LIMITE_ALERTA / 2 else "media"
        atraso_txt = " (ATRASADO: gerado a partir de leitura do buffer)" if atrasado else ""
        try:
            self.db.alertas.insert_one({
                "ts": agora, "motor": motor, "fabrica": fabrica, "ciclo": leitura["ciclo"],
                "rul_previsto": rul, "severidade": prioridade, "atrasado": atrasado,
                "latencia_ms": latencia_ms, "modelo_versao": self.versao,
                "mensagem": f"RUL previsto {rul:.1f} ciclos (< {config.LIMITE_ALERTA:.0f}): agendar manutenção",
            })
        except DuplicateKeyError:
            return
        ordem = {
            "ts": agora, "motor": motor, "fabrica": fabrica, "ciclo": leitura["ciclo"],
            "rul_previsto": rul, "prioridade": prioridade, "status": "agendada", "atrasado": atrasado,
        }
        ordem_id = str(self.db.ordens_manutencao.insert_one(ordem).inserted_id)
        comando = {"motor": motor, "acao": "agendar_manutencao", "rul_previsto": round(rul, 1),
                   "prioridade": prioridade, "ordem_id": ordem_id, "ts": agora.timestamp()}
        self.cliente.publish(esquemas.topico_comando(fabrica, motor), json.dumps(comando), qos=1)
        log.warning("ALERTA %s: RUL previsto %.1f no ciclo %d; ordem de manutenção %s (prioridade %s)%s",
                    motor, rul, leitura["ciclo"], ordem_id, prioridade, atraso_txt)

    def _trabalhar(self) -> None:
        ultimo_varrimento = time.monotonic()
        while not self.parar.is_set():
            try:
                self._receber(self.fila.get(timeout=1))
            except queue.Empty:
                pass
            except Exception:
                log.exception("Falha ao processar leitura")
            if time.monotonic() - ultimo_varrimento > 2:   # libera lacunas que expiraram
                ultimo_varrimento = time.monotonic()
                for motor, estado in self.motores.items():
                    if estado.pendentes:
                        self._drenar(motor, estado)

    def executar(self) -> None:
        self._restaurar()
        self._verificar_modelo()
        if self.booster is None:
            log.info("Nenhum modelo em produção ainda; aguardando o primeiro treino")
        threading.Thread(target=self._vigiar_modelo, name="modelo", daemon=True).start()
        threading.Thread(target=self._trabalhar, name="predicao", daemon=True).start()
        conectar_com_espera(self.cliente)
        self.cliente.loop_start()
        while not self.parar.is_set():
            self.parar.wait(1)
        self.cliente.disconnect()
        self.cliente.loop_stop()


def main() -> None:
    servico = Inferencia()
    signal.signal(signal.SIGTERM, lambda *_: servico.parar.set())
    signal.signal(signal.SIGINT, lambda *_: servico.parar.set())
    servico.executar()


if __name__ == "__main__":
    main()
