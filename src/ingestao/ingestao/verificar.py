"""python -m ingestao.verificar <fabrica> — imprime em JSON o que a nuvem recebeu de uma fábrica.

Usado pelas ferramentas `simular-queda` e `testar-seguranca` (via `docker compose exec`).
"""

from __future__ import annotations

import json
import sys

from comum.mongo import conectar


def main() -> None:
    fabrica = sys.argv[1]
    db = conectar("ingestao")
    seqs = sorted(d["seq"] for d in db.leituras.find({"fabrica": fabrica}, {"seq": 1, "_id": 0}))
    offline = db.leituras.count_documents({"fabrica": fabrica, "offline": True})
    eventos = [{"status": e["status"], "ts": e["ts"].isoformat()}
               for e in db.eventos_gateway.find({"fabrica": fabrica}).sort("ts", 1)]
    gw = db.gateways.find_one({"_id": fabrica}) or {}
    alertas_atrasados = [{"motor": a["motor"], "ciclo": a["ciclo"], "rul_previsto": a["rul_previsto"]}
                         for a in db.alertas.find({"fabrica": fabrica, "atrasado": True})]
    lat = list(db.predicoes.aggregate([
        {"$match": {"fabrica": fabrica, "atrasado": True}},
        {"$group": {"_id": None, "n": {"$sum": 1}, "max_ms": {"$max": "$latencia_ms"}}}]))
    print(json.dumps({"fabrica": fabrica, "seqs_leituras": seqs, "leituras_offline": offline,
                      "status_atual": gw.get("status"), "eventos_status": eventos,
                      "predicoes_atrasadas": lat[0]["n"] if lat else 0,
                      "atraso_maximo_s": (lat[0]["max_ms"] / 1000) if lat else 0,
                      "alertas_atrasados": alertas_atrasados,
                      "leituras_motor_invasor": db.leituras.count_documents({"motor": {"$regex": "m999$"}})}))


if __name__ == "__main__":
    main()
