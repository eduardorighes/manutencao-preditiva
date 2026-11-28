"""python -m inferencia.verificar_hash — testa a recusa de um modelo adulterado.

Copia o arquivo do modelo em produção para /tmp, altera um byte e tenta carregá-lo
com o MESMO código da inferência (carregar_modelo). O arquivo real não é tocado.
Imprime um JSON com o resultado. Usado por `uv run testar-seguranca`.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from comum.mongo import conectar
from inferencia.modelo import ModeloRecusado, carregar_modelo


def main() -> None:
    db = conectar("inferencia")
    doc = db.modelos.find_one({"status": "producao"}, sort=[("versao", -1)])
    if doc is None:
        print(json.dumps({"erro": "nenhum modelo em produção"}))
        return
    resultado: dict = {"versao": doc["versao"]}
    try:
        carregar_modelo(doc)
        resultado["original_carregado"] = True
    except ModeloRecusado as erro:
        resultado["original_carregado"] = False
        resultado["erro_original"] = str(erro)

    copia = Path("/tmp/modelo_adulterado.txt")
    shutil.copyfile(doc["arquivo"], copia)
    dados = bytearray(copia.read_bytes())
    posicao = len(dados) // 2
    dados[posicao] = ord("7") if dados[posicao] != ord("7") else ord("3")   # troca um dígito de um peso
    copia.write_bytes(bytes(dados))
    try:
        carregar_modelo({**doc, "arquivo": str(copia)})
        resultado["adulterado_recusado"] = False
    except ModeloRecusado as erro:
        resultado["adulterado_recusado"] = True
        resultado["mensagem"] = str(erro)
    print(json.dumps(resultado))


if __name__ == "__main__":
    main()
