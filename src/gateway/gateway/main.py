"""Gateway de fábrica simulado.

Reproduz motores do C-MAPSS (train_FD001) como se fossem sensores reais e publica
uma leitura por ciclo via MQTT. NÃO executa nenhum modelo de IA: só coleta,
guarda em buffer local (SQLite) e envia. Também recebe comandos da nuvem.

Variáveis de ambiente:
  FABRICA               id da fábrica (ex.: f1); também é o usuário MQTT
  MOTORES               unidades do C-MAPSS desta fábrica (ex.: "31-53")
  CICLOS_POR_SEGUNDO    ritmo de cada motor; 0 = sem atraso (modo histórico)
  MOTORES_SIMULTANEOS   quantos motores operam ao mesmo tempo (0 = todos)
  ATRASO_INICIAL_S      espera antes de começar a simulação
  ARQUIVO_DADOS         caminho do train_FD001.txt
  ARQUIVO_BUFFER        caminho do banco SQLite do buffer
"""

from __future__ import annotations

import json
import logging
import os
import signal
import threading
import time

import paho.mqtt.client as mqtt

from comum import esquemas
from comum.dados import faixa_motores, id_motor, ler_linhas, por_motor
from comum.mqtt import conectar_com_espera, criar_cliente
from gateway.buffer import Buffer

logging.basicConfig(level=logging.INFO, format="%(asctime)s [gateway %(name)s] %(levelname)s %(message)s")
log = logging.getLogger(os.environ.get("FABRICA", "?"))


class Gateway:
    def __init__(self) -> None:
        self.fabrica = esquemas.validar_fabrica(os.environ["FABRICA"])
        self.unidades = faixa_motores(os.environ["MOTORES"])
        self.cps = float(os.environ.get("CICLOS_POR_SEGUNDO", "10"))
        simult = int(os.environ.get("MOTORES_SIMULTANEOS", "0"))
        self.simultaneos = simult if simult > 0 else len(self.unidades)
        self.atraso_inicial = float(os.environ.get("ATRASO_INICIAL_S", "0"))
        self.buffer = Buffer(os.environ.get("ARQUIVO_BUFFER", "/buffer/gateway.db"))
        todos = por_motor(ler_linhas(os.environ.get("ARQUIVO_DADOS", "/dados/train_FD001.txt")))
        self.sequencias = {u: todos[u] for u in self.unidades}

        self.conectado = threading.Event()
        self.parar = threading.Event()
        self._trava = threading.Lock()
        self._em_voo: dict[int, int] = {}        # mid -> seq
        self._confirmados: list[int] = []        # seqs com PUBACK, a marcar no SQLite
        self._ultimo_publicado = 0
        self.manutencao: set[int] = {u for u, (_, _, m) in self.buffer.estado_motores().items() if m}

        self.cliente = criar_cliente(client_id=f"gateway-{self.fabrica}", usuario=self.fabrica)
        self.cliente.will_set(esquemas.topico_status(self.fabrica), "offline", qos=1, retain=True)
        self.cliente.on_connect = self._ao_conectar
        self.cliente.on_disconnect = self._ao_desconectar
        self.cliente.on_publish = self._ao_publicar
        self.cliente.on_message = self._ao_receber

    # --- callbacks MQTT (rodam na thread de rede do paho) ----------------
    def _ao_conectar(self, cliente, _userdata, _flags, codigo, _props) -> None:
        if codigo.is_failure:
            log.error("Conexão recusada pelo broker: %s", codigo)
            return
        log.info("Conectado ao broker")
        cliente.subscribe(f"fabrica/{self.fabrica}/motor/+/comando", qos=1)
        cliente.publish(esquemas.topico_status(self.fabrica), "online", qos=1, retain=True)
        with self._trava:
            # reenvia tudo que não teve confirmação (duplicatas são descartadas na nuvem)
            pendentes = sorted(self._em_voo.values())
            self._em_voo.clear()
            if pendentes:
                self._ultimo_publicado = min(self._ultimo_publicado, pendentes[0] - 1)
        self.buffer.registrar_conexao(time.time(), "conectado")
        self.conectado.set()

    def _ao_desconectar(self, _cliente, _userdata, _flags, codigo, _props) -> None:
        if self.conectado.is_set():
            log.warning("Conexão perdida (%s); leituras ficam no buffer local", codigo)
            self.buffer.registrar_conexao(time.time(), "desconectado")
        self.conectado.clear()

    def _ao_publicar(self, _cliente, _userdata, mid, _codigo, _props) -> None:
        with self._trava:
            seq = self._em_voo.pop(mid, None)
            if seq is not None:
                self._confirmados.append(seq)

    def _ao_receber(self, _cliente, _userdata, msg: mqtt.MQTTMessage) -> None:
        try:
            _, motor, tipo = esquemas.analisar_topico(msg.topic)
            if tipo != "comando":
                return
            dados = json.loads(msg.payload)
            unidade = int(motor.split("-m")[1])
        except (ValueError, KeyError, IndexError, json.JSONDecodeError) as erro:
            log.warning("Comando inválido em %s: %s", msg.topic, erro)
            return
        self.buffer.registrar_comando(time.time(), msg.topic, msg.payload.decode())
        if unidade not in self.manutencao:
            self.manutencao.add(unidade)
            log.info("COMANDO recebido para %s: %s (RUL previsto %.1f, prioridade %s). "
                     "Motor marcado como 'manutenção agendada'.", motor, dados.get("acao"),
                     float(dados.get("rul_previsto", float("nan"))), dados.get("prioridade"))

    # --- envio (store-and-forward) ---------------------------------------
    def _enviar(self) -> None:
        while not self.parar.is_set():
            with self._trava:
                confirmados, self._confirmados = self._confirmados, []
            self.buffer.marcar_enviados(confirmados)
            if not self.conectado.is_set():
                time.sleep(0.2)
                continue
            with self._trava:
                em_voo = len(self._em_voo)
                inicio = self._ultimo_publicado
            if em_voo > 500:            # espera confirmações antes de publicar mais
                time.sleep(0.02)
                continue
            lote = self.buffer.pendentes(inicio, limite=200)
            if not lote:
                time.sleep(0.05)
                continue
            for seq, topico, payload in lote:
                if not self.conectado.is_set():
                    break
                info = self.cliente.publish(topico, payload, qos=1)
                with self._trava:
                    self._em_voo[info.mid] = seq
                    self._ultimo_publicado = seq

    # --- simulação dos motores -------------------------------------------
    def _simular(self) -> None:
        estado = self.buffer.estado_motores()
        fila = [u for u in self.unidades if not estado.get(u, (0, False, False))[1]]
        posicao = {u: estado.get(u, (0, False, False))[0] for u in self.unidades}
        ativos: list[int] = []
        seq = self.buffer.proximo_seq()
        if self.atraso_inicial > 0 and seq == 1:
            log.info("Aguardando %.0f s antes de iniciar a simulação", self.atraso_inicial)
            self.parar.wait(self.atraso_inicial)
        log.info("Simulando %d motores (%d simultâneos, %s ciclos/s por motor)",
                 len(fila), self.simultaneos, self.cps or "sem atraso")
        intervalo = 1.0 / self.cps if self.cps > 0 else 0.0
        proximo = time.monotonic()
        while (fila or ativos) and not self.parar.is_set():
            while fila and len(ativos) < self.simultaneos:
                ativos.append(fila.pop(0))
            mensagens = []
            agora = time.time()
            offline = not self.conectado.is_set()
            for u in list(ativos):
                seqm = self.sequencias[u]
                motor = id_motor(self.fabrica, u)
                linha = seqm[posicao[u]]
                posicao[u] += 1
                payload = {
                    "fabrica": self.fabrica, "motor": motor, "unidade": u,
                    "ciclo": int(linha["ciclo"]), "seq": seq, "ts": agora,
                    "config": [linha["config1"], linha["config2"], linha["config3"]],
                    "sensores": {f"s{i}": linha[f"s{i}"] for i in range(1, 22)},
                    "offline": offline, "manutencao_agendada": u in self.manutencao,
                }
                mensagens.append((seq, esquemas.topico_leitura(self.fabrica, motor), json.dumps(payload), agora, offline))
                seq += 1
                terminou = posicao[u] >= len(seqm)
                if terminou:
                    # fim da sequência = falha do motor (o rótulo passa a ser conhecido na nuvem)
                    fim = {"fabrica": self.fabrica, "motor": motor, "unidade": u,
                           "ciclo_final": int(linha["ciclo"]), "seq": seq, "ts": agora}
                    mensagens.append((seq, esquemas.topico_fim(self.fabrica, motor), json.dumps(fim), agora, offline))
                    seq += 1
                    ativos.remove(u)
                    log.info("Motor %s FALHOU no ciclo %d", motor, int(linha["ciclo"]))
                self.buffer.salvar_motor(u, posicao[u], terminou, u in self.manutencao)
            self.buffer.guardar(mensagens)
            if intervalo:
                proximo += intervalo
                espera = proximo - time.monotonic()
                if espera > 0:
                    self.parar.wait(espera)
                else:
                    proximo = time.monotonic()
        log.info("Todos os motores desta fábrica terminaram")

    def executar(self) -> None:
        conectar_com_espera(self.cliente, keepalive=5)
        self.cliente.loop_start()
        envio = threading.Thread(target=self._enviar, name="envio", daemon=True)
        envio.start()
        self._simular()
        # continua no ar: esvazia o buffer e segue recebendo comandos
        while not self.parar.is_set():
            self.parar.wait(5)
            r = self.buffer.resumo()
            if r["pendentes"]:
                log.info("Aguardando envio de %d mensagens pendentes", r["pendentes"])
        self.cliente.publish(esquemas.topico_status(self.fabrica), "offline", qos=1, retain=True).wait_for_publish(3)
        self.cliente.disconnect()
        self.cliente.loop_stop()


def main() -> None:
    gw = Gateway()
    signal.signal(signal.SIGTERM, lambda *_: gw.parar.set())
    signal.signal(signal.SIGINT, lambda *_: gw.parar.set())
    gw.executar()


if __name__ == "__main__":
    main()
