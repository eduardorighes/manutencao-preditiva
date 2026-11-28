"""uv run testar-seguranca — executa os testes de segurança com o sistema no ar.

Cada teste tem um resultado esperado; o JSON final fica em relatorio/resultados/seguranca.json.
"""

from __future__ import annotations

import json
import socket
import ssl
import tempfile
import threading
import time
import uuid
from pathlib import Path

import paho.mqtt.client as mqtt

from comum.mqtt import criar_cliente
from ferramentas.caminhos import CERTS, SECRETS, compose, salvar_json

HOST, PORTA = "localhost", 8883
CA = str(CERTS / "ca.crt")


def senha(nome: str) -> str:
    return (SECRETS / f"{nome}.txt").read_text(encoding="utf-8").strip()


def tentar_conectar(usuario: str | None, senha_: str | None, *, usar_tls: bool = True, ca: str = CA,
                    espera: float = 5.0) -> str:
    """Tenta conectar e devolve 'aceita' ou a descrição da recusa."""
    cliente = criar_cliente(f"teste-{uuid.uuid4().hex[:8]}", usuario, senha_ if usuario else None,
                            ca=ca, usar_tls=usar_tls)
    cliente.reconnect_delay_set(60, 60)
    resultado: dict[str, str] = {}
    pronto = threading.Event()

    def ao_conectar(_c, _u, _f, codigo, _p):
        resultado["r"] = "aceita" if not codigo.is_failure else f"recusada pelo broker: {codigo}"
        pronto.set()

    def ao_desconectar(_c, _u, _f, codigo, _p):
        resultado.setdefault("r", f"conexão encerrada sem CONNACK ({codigo})")
        pronto.set()

    cliente.on_connect, cliente.on_disconnect = ao_conectar, ao_desconectar
    try:
        cliente.connect(HOST, PORTA, keepalive=5)
    except (ssl.SSLError, OSError) as erro:
        return f"falha na conexão: {type(erro).__name__}: {erro}"
    cliente.loop_start()
    if not pronto.wait(espera):
        resultado.setdefault("r", "sem resposta do broker (timeout)")
    cliente.loop_stop()
    cliente.disconnect()
    return resultado["r"]


def teste_acl() -> dict:
    """f1 tenta publicar como f2. O monitor (assinante de fabrica/#) não deve receber nada."""
    recebidas: list[str] = []
    monitor = criar_cliente(f"monitor-{uuid.uuid4().hex[:6]}", "monitor", senha("mqtt_monitor"), ca=CA)
    pronto = threading.Event()
    monitor.on_connect = lambda c, *_: c.subscribe([("fabrica/+/motor/+/leitura", 1), ("fabrica/f1/teste/#", 1)])
    monitor.on_subscribe = lambda *_: pronto.set()
    monitor.on_message = lambda _c, _u, m: recebidas.append(m.topic)
    monitor.connect(HOST, PORTA)
    monitor.loop_start()
    pronto.wait(5)

    f1 = criar_cliente(f"invasor-{uuid.uuid4().hex[:6]}", "f1", senha("mqtt_f1"), ca=CA)
    f1.connect(HOST, PORTA)
    f1.loop_start()
    time.sleep(1)
    falsa = {"fabrica": "f2", "motor": "f2-m999", "unidade": 999, "ciclo": 1, "seq": 1, "ts": time.time(),
             "config": [0, 0, 100], "sensores": {f"s{i}": 1.0 for i in range(1, 22)}}
    f1.publish("fabrica/f2/motor/f2-m999/leitura", json.dumps(falsa), qos=1).wait_for_publish(5)
    f1.publish("fabrica/f1/teste/acl", "controle", qos=1).wait_for_publish(5)
    time.sleep(3)
    f1.loop_stop(); f1.disconnect(); monitor.loop_stop(); monitor.disconnect()
    return {
        "invasao_recebida": "fabrica/f2/motor/f2-m999/leitura" in recebidas,
        "controle_recebido": "fabrica/f1/teste/acl" in recebidas,
    }


def executar_no_container(servico: str, codigo: str) -> str:
    r = compose("exec", "-T", servico, "python", "-c", codigo, verificar=False)
    return (r.stdout + r.stderr).strip()


def main() -> None:
    testes: list[dict] = []

    def registrar(nome: str, esperado: str, obtido: str, passou: bool) -> None:
        testes.append({"teste": nome, "esperado": esperado, "obtido": obtido, "passou": passou})
        print(f"{'✓' if passou else '✗'} {nome}\n    esperado: {esperado}\n    obtido:   {obtido}")

    r = tentar_conectar("f1", senha("mqtt_f1"))
    registrar("Gateway f1 com senha correta (controle)", "conexão aceita", r, r == "aceita")

    r = tentar_conectar("f1", "senha-errada")
    registrar("Gateway com senha errada", "conexão recusada", r, r != "aceita")

    r = tentar_conectar(None, None)
    registrar("Cliente anônimo (sem usuário)", "conexão recusada", r, r != "aceita")

    r = tentar_conectar("f1", senha("mqtt_f1"), usar_tls=False)
    registrar("Cliente sem TLS na porta 8883", "conexão recusada (o broker só fala TLS)", r, r != "aceita")

    with tempfile.TemporaryDirectory() as pasta:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
        import datetime as dt
        chave = ec.generate_private_key(ec.SECP256R1())
        nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CA falsa")])
        agora = dt.datetime.now(dt.UTC)
        falsa = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome).public_key(chave.public_key())
                 .serial_number(1).not_valid_before(agora).not_valid_after(agora + dt.timedelta(days=1))
                 .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
                 .sign(chave, hashes.SHA256()))
        caminho = Path(pasta) / "falsa.crt"
        caminho.write_bytes(falsa.public_bytes(serialization.Encoding.PEM))
        r = tentar_conectar("f1", senha("mqtt_f1"), ca=str(caminho))
    registrar("Cliente que não confia na CA do projeto (simula broker falso)",
              "handshake TLS falha", r, r != "aceita")

    acl = teste_acl()
    registrar("ACL: gateway f1 publica em fabrica/f2/...", "mensagem descartada pelo broker",
              f"recebida pelo assinante: {acl['invasao_recebida']}", not acl["invasao_recebida"])
    registrar("ACL: gateway f1 publica nos próprios tópicos (controle)", "mensagem entregue",
              f"recebida pelo assinante: {acl['controle_recebido']}", acl["controle_recebido"])
    nuvem = json.loads(compose("exec", "-T", "ingestao", "python", "-m", "ingestao.verificar", "f2").stdout)
    registrar("ACL: leitura falsa não chegou ao MongoDB", "0 leituras do motor f2-m999",
              f"{nuvem['leituras_motor_invasor']} leituras", nuvem["leituras_motor_invasor"] == 0)

    r = executar_no_container("gateway-1", "import socket\ntry:\n  print(socket.gethostbyname('mongodb'))\n"
                              "except OSError as e:\n  print('nao resolve:', e)")
    registrar("Rede: gateway tenta alcançar o MongoDB", "nome 'mongodb' não resolve na rede borda", r,
              r.startswith("nao resolve"))

    s = socket.socket()
    s.settimeout(2)
    try:
        s.connect(("localhost", 27017))
        r = "porta 27017 aberta no host"
    except OSError as e:
        r = f"porta fechada ({e.__class__.__name__})"
    finally:
        s.close()
    registrar("Rede: MongoDB acessível a partir do host", "porta 27017 fechada", r, r.startswith("porta fechada"))

    r = executar_no_container("dashboard", "from comum.mongo import conectar\nfrom pymongo.errors import OperationFailure\n"
                              "db = conectar('dashboard')\ntry:\n  db.alertas.insert_one({'teste': 1})\n  print('gravou')\n"
                              "except OperationFailure as e:\n  print('negado:', e.details.get('codeName'))")
    registrar("MongoDB: dashboard tenta gravar", "operação negada (usuário só de leitura)", r.splitlines()[-1],
              "negado" in r)

    r = executar_no_container("dashboard", "from comum.mongo import conectar\ndb = conectar('dashboard')\n"
                              "print('leu', db.modelos.count_documents({}), 'modelos')")
    registrar("MongoDB: dashboard lê (controle)", "leitura permitida", r.splitlines()[-1], r.splitlines()[-1].startswith("leu"))

    r = compose("exec", "-T", "inferencia", "python", "-m", "inferencia.verificar_hash", verificar=False).stdout.strip()
    try:
        h = json.loads(r.splitlines()[-1])
        registrar("Modelo: arquivo original com hash conferido (controle)", "carregado",
                  str(h.get("original_carregado")), h.get("original_carregado") is True)
        registrar("Modelo: um byte alterado no arquivo", "inferência recusa o arquivo",
                  h.get("mensagem", str(h)), h.get("adulterado_recusado") is True)
    except (json.JSONDecodeError, IndexError):
        registrar("Modelo: um byte alterado no arquivo", "inferência recusa o arquivo", r or "sem saída", False)

    passou = sum(t["passou"] for t in testes)
    caminho = salvar_json("seguranca.json", {"testes": testes, "passaram": passou, "total": len(testes)})
    print(f"\n{passou}/{len(testes)} testes passaram. Resultado em {caminho}")


if __name__ == "__main__":
    main()
