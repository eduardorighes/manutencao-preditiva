"""python -m gateway.status — imprime em JSON o estado do buffer local do gateway.

Usado pela ferramenta `simular-queda` (via `docker compose exec`).
"""

from __future__ import annotations

import json
import os
import sys

from gateway.buffer import Buffer


def main() -> None:
    buffer = Buffer(os.environ.get("ARQUIVO_BUFFER", "/buffer/gateway.db"))
    resumo = buffer.resumo()
    if "--seqs" in sys.argv:
        resumo["seqs_leituras_enviadas"] = buffer.seqs_leituras_enviadas()
    resumo["conexoes"] = buffer.conexoes()
    print(json.dumps(resumo))


if __name__ == "__main__":
    main()
