"""Ingestão (nuvem): assina os tópicos das fábricas, valida e grava no MongoDB.

- Gravação idempotente: índice único (motor, ciclo). Uma mensagem repetida pelo
  QoS 1 gera DuplicateKey e é descartada sem erro.
- Confirmação manual (manual_ack): o PUBACK só é enviado ao broker depois que a
  leitura foi gravada. Se a ingestão cair antes, o broker entrega de novo.
- Sessão persistente (clean_session=False): se a ingestão reiniciar, o broker
  guarda as mensagens que chegarem nesse intervalo.
- Ao receber `.../fim`, marca o motor como "falhou" (rotulagem tardia).
"""

from __future__ import annotations

import logging
import queue
import signal
import threading
import time
from datetime import UTC, datetime

import paho.mqtt.client as mqtt
from pymongo import UpdateOne
from pymongo.errors import BulkWriteError

from comum import esquemas
from comum.mongo import conectar, criar_indices
from comum.mqtt import conectar_com_espera, criar_cliente, marcar_pronto

logging.basicConfig(level=logging.INFO, format="%(asctime)s [ingestao] %(levelname)s %(message)s")
log = logging.getLogger("ingestao")

TAMANHO_LOTE = 500


def _data(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, tz=UTC)


class Ingestao:
    def __init__(self) -> None:
        self.db = conectar("ingestao")
        criar_indices(self.db)
        self.fila: queue.Queue[mqtt.MQTTMessage] = queue.Queue()
        self.parar = threading.Event()
        self.cliente = criar_cliente(client_id="ingestao", usuario="ingestao",
                                     sessao_limpa=False, manual_ack=True)
        self.cliente.on_connect = self._ao_conectar
        self.cliente.on_subscribe = lambda *_: marcar_pronto()
        self.cliente.on_message = lambda _c, _u, msg: self.fila.put(msg)

    def _ao_conectar(self, cliente, _u, _f, codigo, _p) -> None:
        if codigo.is_failure:
            log.error("Conexão recusada pelo broker: %s", codigo)
            return
        log.info("Conectado ao broker; assinando tópicos das fábricas")
        cliente.subscribe([(esquemas.ASSINATURA_LEITURAS, 1), (esquemas.ASSINATURA_FIM, 1),
                           (esquemas.ASSINATURA_STATUS, 1)])

    def _processar(self, lote: list[mqtt.MQTTMessage]) -> None:
        agora = datetime.now(tz=UTC)
        leituras, fins, rejeitadas = [], [], []
        status: list[tuple[str, str]] = []
        for msg in lote:
            try:
                if msg.topic.startswith("gateway/"):
                    fabrica = esquemas.validar_fabrica(msg.topic.split("/")[1])
                    status.append((fabrica, msg.payload.decode("utf-8", "replace")))
                elif msg.topic.endswith("/leitura"):
                    leituras.append(esquemas.validar_leitura(msg.topic, msg.payload))
                elif msg.topic.endswith("/fim"):
                    fins.append(esquemas.validar_fim(msg.topic, msg.payload))
            except esquemas.MensagemInvalida as erro:
                rejeitadas.append({"ts": agora, "topico": msg.topic, "motivo": str(erro)})
                log.warning("Mensagem recusada em %s: %s", msg.topic, erro)

        gravadas = duplicadas = 0
        if leituras:
            docs = [{
                "motor": l["motor"], "fabrica": l["fabrica"], "unidade": l["unidade"],
                "ciclo": l["ciclo"], "seq": l["seq"], "config": l["config"], "sensores": l["sensores"],
                "offline": l["offline"], "ts_gateway": _data(l["ts"]), "ts_ingestao": agora,
            } for l in leituras]
            try:
                gravadas = len(self.db.leituras.insert_many(docs, ordered=False).inserted_ids)
            except BulkWriteError as erro:
                outros = [e for e in erro.details["writeErrors"] if e["code"] != 11000]
                if outros:
                    raise
                duplicadas = len(erro.details["writeErrors"])
                gravadas = erro.details["nInserted"]
            # estado dos motores
            ultimos: dict[str, dict] = {}
            for l in leituras:
                if l["motor"] not in ultimos or l["ciclo"] > ultimos[l["motor"]]["ciclo"]:
                    ultimos[l["motor"]] = l
            ops = []
            for motor, l in ultimos.items():
                atualizacao = {
                    "$setOnInsert": {"fabrica": l["fabrica"], "unidade": l["unidade"],
                                     "status": "operando", "inicio": agora},
                    "$max": {"ciclo_atual": l["ciclo"], "ultima_leitura": agora},
                }
                if l["manutencao_agendada"]:
                    atualizacao["$set"] = {"manutencao_agendada_gateway": True}
                ops.append(UpdateOne({"_id": motor}, atualizacao, upsert=True))
            self.db.motores.bulk_write(ops, ordered=False)

        for f in fins:
            self.db.motores.update_one(
                {"_id": f["motor"]},
                {"$set": {"status": "falhou", "ciclo_falha": f["ciclo_final"], "ts_falha": agora,
                          "ts_falha_gateway": _data(f["ts"])},
                 "$setOnInsert": {"fabrica": f["fabrica"], "unidade": f["unidade"], "inicio": agora}},
                upsert=True,
            )
            log.info("Motor %s falhou no ciclo %d (rótulos disponíveis para o treino)", f["motor"], f["ciclo_final"])

        for fabrica, texto in status:
            self.db.gateways.update_one({"_id": fabrica}, {"$set": {"status": texto, "ts": agora}}, upsert=True)
            self.db.eventos_gateway.insert_one({"fabrica": fabrica, "status": texto, "ts": agora})
            log.info("Gateway %s está %s", fabrica, texto)

        if rejeitadas:
            self.db.rejeitadas.insert_many(rejeitadas)
        self.db.estatisticas.update_one({"_id": "ingestao"}, {"$inc": {
            "recebidas": len(lote), "gravadas": gravadas, "duplicadas": duplicadas,
            "rejeitadas": len(rejeitadas), "fins": len(fins)}}, upsert=True)

    def _trabalhar(self) -> None:
        while not self.parar.is_set():
            try:
                lote = [self.fila.get(timeout=0.5)]
            except queue.Empty:
                continue
            while len(lote) < TAMANHO_LOTE:
                try:
                    lote.append(self.fila.get_nowait())
                except queue.Empty:
                    break
            for tentativa in range(1, 6):
                try:
                    self._processar(lote)
                    break
                except Exception:
                    log.exception("Falha ao gravar lote (tentativa %d/5)", tentativa)
                    time.sleep(2)
            else:
                log.error("Lote descartado sem confirmação; o broker vai reenviar após reconexão")
                continue
            # só confirma ao broker depois de gravar (a ordem dos PUBACK é preservada)
            for msg in lote:
                if msg.qos > 0:
                    self.cliente.ack(msg.mid, msg.qos)

    def executar(self) -> None:
        trabalhador = threading.Thread(target=self._trabalhar, name="gravacao", daemon=True)
        trabalhador.start()
        conectar_com_espera(self.cliente)
        self.cliente.loop_start()
        log.info("Ingestão em execução")
        while not self.parar.is_set():
            self.parar.wait(1)
        self.cliente.disconnect()
        self.cliente.loop_stop()


def main() -> None:
    servico = Ingestao()
    signal.signal(signal.SIGTERM, lambda *_: servico.parar.set())
    signal.signal(signal.SIGINT, lambda *_: servico.parar.set())
    servico.executar()


if __name__ == "__main__":
    main()
