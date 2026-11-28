"""Leitura dos arquivos do C-MAPSS sem depender de pandas (o gateway também usa).

Formato (confirmado no readme.txt do dataset): 26 colunas separadas por espaço:
id do motor, ciclo, 3 configurações operacionais e 21 sensores.
"""

from __future__ import annotations

from pathlib import Path

COLUNAS: list[str] = (
    ["unidade", "ciclo", "config1", "config2", "config3"]
    + [f"s{i}" for i in range(1, 22)]
)


def ler_linhas(caminho: str | Path) -> list[dict[str, float]]:
    """Lê um arquivo train_/test_FD00x.txt e devolve uma lista de dicionários."""
    linhas: list[dict[str, float]] = []
    with open(caminho, encoding="ascii") as arq:
        for bruta in arq:
            partes = bruta.split()
            if not partes:
                continue
            if len(partes) != len(COLUNAS):
                raise ValueError(f"{caminho}: esperava {len(COLUNAS)} colunas, li {len(partes)}")
            valores = [float(p) for p in partes]
            linha = dict(zip(COLUNAS, valores, strict=True))
            linha["unidade"] = int(linha["unidade"])
            linha["ciclo"] = int(linha["ciclo"])
            linhas.append(linha)
    return linhas


def por_motor(linhas: list[dict[str, float]]) -> dict[int, list[dict[str, float]]]:
    """Agrupa as linhas por motor, em ordem de ciclo."""
    motores: dict[int, list[dict[str, float]]] = {}
    for linha in linhas:
        motores.setdefault(int(linha["unidade"]), []).append(linha)
    for seq in motores.values():
        seq.sort(key=lambda l: l["ciclo"])
    return motores


def ler_rul(caminho: str | Path) -> list[int]:
    """Lê o RUL_FD00x.txt: um valor por motor de teste, na ordem dos ids."""
    with open(caminho, encoding="ascii") as arq:
        return [int(l.strip()) for l in arq if l.strip()]


def faixa_motores(texto: str) -> list[int]:
    """Converte "1-30,45,50-52" em [1, ..., 30, 45, 50, 51, 52]."""
    ids: list[int] = []
    for parte in texto.split(","):
        parte = parte.strip()
        if not parte:
            continue
        if "-" in parte:
            ini, fim = parte.split("-", 1)
            ids.extend(range(int(ini), int(fim) + 1))
        else:
            ids.append(int(parte))
    return ids


def id_motor(fabrica: str, unidade: int) -> str:
    """Identificador global do motor, ex.: f2-m054."""
    return f"{fabrica}-m{unidade:03d}"
