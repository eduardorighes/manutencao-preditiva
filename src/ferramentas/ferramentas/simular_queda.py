"""uv run simular-queda --fabrica f2 --segundos 30 — teste de resiliência.

1. Desconecta o container do gateway da rede `borda` (docker network disconnect).
2. Durante a queda, acompanha o buffer local (SQLite) do gateway e o status na nuvem (LWT).
3. Reconecta (docker network connect) e espera o buffer esvaziar.
4. Confere que TODAS as leituras confirmadas pelo broker estão no MongoDB (nenhuma perdida)
   e conta as predições e alertas marcados como atrasados.
Resultado em relatorio/resultados/resiliencia_<fábrica>.json (ex.: resiliencia_f2.json).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime

from ferramentas.caminhos import compose, docker, salvar_json

REDE = "manutencao-preditiva_borda"


def servico_da_fabrica(fabrica: str) -> str:
    return "gateway-historico" if fabrica == "f0" else f"gateway-{fabrica[1:]}"


def status_gateway(servico: str, seqs: bool = False) -> dict:
    args = ["exec", "-T", servico, "python", "-m", "gateway.status"] + (["--seqs"] if seqs else [])
    return json.loads(compose(*args).stdout)


def status_nuvem(fabrica: str) -> dict:
    return json.loads(compose("exec", "-T", "ingestao", "python", "-m", "ingestao.verificar", fabrica).stdout)


def main() -> None:
    parser = argparse.ArgumentParser(description="Desconecta um gateway da rede e verifica que nada se perdeu")
    parser.add_argument("--fabrica", default="f2")
    parser.add_argument("--segundos", type=int, default=30)
    args = parser.parse_args()
    servico = servico_da_fabrica(args.fabrica)
    ids = compose("ps", "-q", servico).stdout.strip()
    if not ids:
        sys.exit(f"O serviço {servico} não está em execução. Rode `docker compose up -d` antes.")
    container = ids.splitlines()[0]

    antes = status_gateway(servico)
    nuvem_antes = status_nuvem(args.fabrica)
    print(f"[{datetime.now():%H:%M:%S}] {servico}: {antes['leituras']} leituras geradas, "
          f"{antes['pendentes']} pendentes. Desconectando da rede por {args.segundos} s...")
    inicio = time.time()
    docker("network", "disconnect", REDE, container)
    pico_pendentes, viu_offline = 0, False
    amostras = []
    try:
        while time.time() - inicio < args.segundos:
            time.sleep(5)
            s = status_gateway(servico)
            n = status_nuvem(args.fabrica)
            pico_pendentes = max(pico_pendentes, s["pendentes"])
            viu_offline = viu_offline or n["status_atual"] == "offline"
            amostras.append({"t": round(time.time() - inicio, 1), "pendentes_no_buffer": s["pendentes"],
                             "status_na_nuvem": n["status_atual"]})
            print(f"  t={time.time() - inicio:4.0f} s  buffer local: {s['pendentes']:4d} pendentes  "
                  f"status na nuvem: {n['status_atual']}")
    finally:
        docker("network", "connect", REDE, container)
    reconectado = time.time()
    print(f"[{datetime.now():%H:%M:%S}] Rede restabelecida. Aguardando o buffer esvaziar...")
    esvaziou_em = None
    while time.time() - reconectado < 180:
        s = status_gateway(servico)
        if s["pendentes"] == 0:
            esvaziou_em = time.time() - reconectado
            break
        time.sleep(1)
    time.sleep(5)  # dá tempo da ingestão gravar e da inferência processar as últimas mensagens

    gw = status_gateway(servico, seqs=True)
    nuvem = status_nuvem(args.fabrica)
    enviadas = set(gw["seqs_leituras_enviadas"])
    na_nuvem = set(nuvem["seqs_leituras"])
    perdidas = sorted(enviadas - na_nuvem)
    eventos_janela = [e for e in nuvem["eventos_status"]
                      if datetime.fromisoformat(e["ts"]).timestamp() >= inicio - 1]
    resultado = {
        "fabrica": args.fabrica,
        "segundos_desconectado": args.segundos,
        "executado_em": datetime.now(tz=UTC).isoformat(),
        "leituras_geradas_offline_total": gw["geradas_offline"],
        "pico_pendentes_no_buffer": pico_pendentes,
        "buffer_esvaziou_em_s": esvaziou_em,
        "lwt_offline_visto_na_nuvem": viu_offline,
        "eventos_status_na_janela": eventos_janela,
        "leituras_confirmadas_pelo_broker": len(enviadas),
        "leituras_no_mongodb": len(na_nuvem),
        "leituras_perdidas": len(perdidas),
        "exemplos_perdidas": perdidas[:10],
        "leituras_offline_no_mongodb_antes": nuvem_antes["leituras_offline"],
        "leituras_offline_no_mongodb_depois": nuvem["leituras_offline"],
        "predicoes_atrasadas_total": nuvem["predicoes_atrasadas"],
        "atraso_maximo_s": nuvem["atraso_maximo_s"],
        "alertas_atrasados": nuvem["alertas_atrasados"],
        "amostras": amostras,
        "passou": len(perdidas) == 0 and esvaziou_em is not None,
    }
    caminho = salvar_json(f"resiliencia_{args.fabrica}.json", resultado)
    print(f"\nPico do buffer: {pico_pendentes} mensagens | esvaziou em {esvaziou_em and round(esvaziou_em, 1)} s | "
          f"LWT 'offline' visto na nuvem: {viu_offline}")
    print(f"Leituras confirmadas: {len(enviadas)} | no MongoDB: {len(na_nuvem)} | perdidas: {len(perdidas)}")
    print(f"Predições atrasadas: {nuvem['predicoes_atrasadas']} | alertas atrasados: {len(nuvem['alertas_atrasados'])}")
    print(("PASSOU" if resultado["passou"] else "FALHOU") + f" — resultado em {caminho}")
    if not resultado["passou"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
