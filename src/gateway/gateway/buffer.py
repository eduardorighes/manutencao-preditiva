"""Buffer local do gateway em SQLite (store-and-forward).

Toda mensagem é gravada primeiro na tabela `saida`. Ela só é marcada como enviada
quando o broker confirma o recebimento (PUBACK do QoS 1). Se a rede cair, as
mensagens continuam se acumulando aqui e são reenviadas, em ordem, quando ela volta.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS saida (
    seq       INTEGER PRIMARY KEY AUTOINCREMENT,
    topico    TEXT NOT NULL,
    payload   TEXT NOT NULL,
    criado    REAL NOT NULL,
    offline   INTEGER NOT NULL DEFAULT 0,
    enviado   INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS saida_pendentes ON saida(enviado, seq);
CREATE TABLE IF NOT EXISTS motores (
    unidade              INTEGER PRIMARY KEY,
    ultimo_ciclo         INTEGER NOT NULL DEFAULT 0,
    terminado            INTEGER NOT NULL DEFAULT 0,
    manutencao_agendada  INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS comandos (
    recebido  REAL NOT NULL,
    topico    TEXT NOT NULL,
    payload   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS conexoes (
    ts      REAL NOT NULL,
    evento  TEXT NOT NULL
);
"""


class Buffer:
    def __init__(self, caminho: str | Path) -> None:
        Path(caminho).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(caminho), check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(ESQUEMA)
        self._trava = threading.Lock()

    # --- saída --------------------------------------------------------------
    def proximo_seq(self) -> int:
        with self._trava:
            linha = self._db.execute("SELECT seq FROM sqlite_sequence WHERE name='saida'").fetchone()
        return (linha[0] if linha else 0) + 1

    def guardar(self, mensagens: list[tuple[int, str, str, float, bool]]) -> None:
        """mensagens: (seq, topico, payload, criado, offline)."""
        with self._trava:
            self._db.execute("BEGIN")
            self._db.executemany(
                "INSERT INTO saida(seq, topico, payload, criado, offline) VALUES (?,?,?,?,?)",
                [(s, t, p, c, int(o)) for s, t, p, c, o in mensagens],
            )
            self._db.execute("COMMIT")

    def pendentes(self, depois_de: int, limite: int = 200) -> list[tuple[int, str, str]]:
        with self._trava:
            return self._db.execute(
                "SELECT seq, topico, payload FROM saida WHERE enviado=0 AND seq>? ORDER BY seq LIMIT ?",
                (depois_de, limite),
            ).fetchall()

    def marcar_enviados(self, seqs: list[int]) -> None:
        if not seqs:
            return
        with self._trava:
            self._db.execute("BEGIN")
            self._db.executemany("UPDATE saida SET enviado=1 WHERE seq=?", [(s,) for s in seqs])
            self._db.execute("COMMIT")

    def resumo(self) -> dict[str, int]:
        with self._trava:
            total, enviados, offline, max_seq = self._db.execute(
                "SELECT COUNT(*), COALESCE(SUM(enviado),0), COALESCE(SUM(offline),0), COALESCE(MAX(seq),0) FROM saida"
            ).fetchone()
            leituras = self._db.execute("SELECT COUNT(*) FROM saida WHERE topico LIKE '%/leitura'").fetchone()[0]
            comandos = self._db.execute("SELECT COUNT(*) FROM comandos").fetchone()[0]
            terminados = self._db.execute("SELECT COUNT(*) FROM motores WHERE terminado=1").fetchone()[0]
            agendados = self._db.execute("SELECT COUNT(*) FROM motores WHERE manutencao_agendada=1").fetchone()[0]
        return {"mensagens": total, "enviadas": enviados, "pendentes": total - enviados,
                "geradas_offline": offline, "max_seq": max_seq, "leituras": leituras,
                "comandos_recebidos": comandos, "motores_terminados": terminados,
                "motores_manutencao_agendada": agendados}

    def seqs_leituras_enviadas(self) -> list[int]:
        """Números de sequência das leituras já confirmadas pelo broker (PUBACK)."""
        with self._trava:
            return [r[0] for r in self._db.execute(
                "SELECT seq FROM saida WHERE topico LIKE '%/leitura' AND enviado=1 ORDER BY seq")]

    # --- estado dos motores ----------------------------------------------
    def estado_motores(self) -> dict[int, tuple[int, bool, bool]]:
        with self._trava:
            linhas = self._db.execute("SELECT unidade, ultimo_ciclo, terminado, manutencao_agendada FROM motores").fetchall()
        return {u: (c, bool(t), bool(m)) for u, c, t, m in linhas}

    def salvar_motor(self, unidade: int, ultimo_ciclo: int, terminado: bool, manutencao: bool) -> None:
        with self._trava:
            self._db.execute(
                "INSERT INTO motores(unidade, ultimo_ciclo, terminado, manutencao_agendada) VALUES (?,?,?,?) "
                "ON CONFLICT(unidade) DO UPDATE SET ultimo_ciclo=excluded.ultimo_ciclo, "
                "terminado=excluded.terminado, manutencao_agendada=excluded.manutencao_agendada",
                (unidade, ultimo_ciclo, int(terminado), int(manutencao)),
            )

    def registrar_comando(self, ts: float, topico: str, payload: str) -> None:
        with self._trava:
            self._db.execute("INSERT INTO comandos VALUES (?,?,?)", (ts, topico, payload))

    def registrar_conexao(self, ts: float, evento: str) -> None:
        with self._trava:
            self._db.execute("INSERT INTO conexoes VALUES (?,?)", (ts, evento))

    def conexoes(self) -> list[tuple[float, str]]:
        with self._trava:
            return self._db.execute("SELECT ts, evento FROM conexoes ORDER BY ts").fetchall()
