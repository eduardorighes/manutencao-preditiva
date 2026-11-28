"""python -m dashboard.exportar — exporta as coleções em JSON (stdout), com o usuário só de leitura.

O MongoDB não expõe porta para fora da rede `nuvem`; por isso a ferramenta
`coletar-resultados` roda este módulo dentro do container do dashboard.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime

from comum.mongo import conectar

PROJECOES = {
    "motores": None,
    "modelos": None,
    "alertas": None,
    "ordens_manutencao": None,
    "predicoes": {"_id": 0, "motor": 1, "fabrica": 1, "ciclo": 1, "rul_bruto": 1, "rul_previsto": 1,
                  "modelo_versao": 1, "latencia_ms": 1, "atrasado": 1, "ts_predicao": 1},
    "leituras": {"_id": 0, "motor": 1, "fabrica": 1, "ciclo": 1, "ts_gateway": 1, "ts_ingestao": 1, "offline": 1},
    "estatisticas": None,
    "eventos_gateway": None,
    "eventos_modelo": None,
    "gateways": None,
    "rejeitadas": None,
}


def _padrao(valor):
    if isinstance(valor, datetime):
        return valor.isoformat()
    return str(valor)


def main() -> None:
    db = conectar("dashboard")
    saida = {nome: list(db[nome].find({}, proj) if proj else db[nome].find()) for nome, proj in PROJECOES.items()}
    json.dump(saida, sys.stdout, default=_padrao)


if __name__ == "__main__":
    main()
