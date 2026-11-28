"""Parâmetros do projeto que precisam ser iguais em todos os serviços.

Os valores podem ser trocados por variáveis de ambiente (útil no Docker Compose),
mas os padrões abaixo são os usados no relatório.
"""

from __future__ import annotations

import os


def _int(nome: str, padrao: int) -> int:
    return int(os.environ.get(nome, padrao))


def _float(nome: str, padrao: float) -> float:
    return float(os.environ.get(nome, padrao))


# --- Modelo -----------------------------------------------------------------
TETO_RUL = _int("TETO_RUL", 125)          # rótulo limitado a 125 ciclos
JANELA = _int("JANELA", 30)               # janela dos últimos 30 ciclos

# Sensores que variam no FD001. Os outros 7 (s1, s5, s6, s10, s16, s18, s19)
# são constantes ou quase constantes e foram descartados na análise exploratória
# (veja `uv run explorar-dados` e relatorio/resultados/eda_sensores.csv).
SENSORES_UTEIS: list[str] = [
    "s2", "s3", "s4", "s7", "s8", "s9", "s11",
    "s12", "s13", "s14", "s15", "s17", "s20", "s21",
]
TODOS_SENSORES: list[str] = [f"s{i}" for i in range(1, 22)]

# --- Inferência e ações preventivas ----------------------------------------
LIMITE_ALERTA = _float("LIMITE_ALERTA", 30.0)      # RUL previsto abaixo disso → alerta
CICLOS_CONSECUTIVOS = _int("CICLOS_CONSECUTIVOS", 2)
ALFA_SUAVIZACAO = _float("ALFA_SUAVIZACAO", 0.3)   # média móvel exponencial
LIMITE_ATRASO_S = _float("LIMITE_ATRASO_S", 5.0)   # leitura com mais de 5 s → alerta atrasado

# --- Classificação das ações preventivas -----------------------------------
# Antecedência = ciclo_da_falha − ciclo_do_primeiro_alerta.
#   tarde:       sem alerta, ou antecedência < ANTECEDENCIA_MINIMA (não dá tempo de agir)
#   a tempo:     ANTECEDENCIA_MINIMA ≤ antecedência ≤ ANTECEDENCIA_MAXIMA
#   cedo demais: antecedência > ANTECEDENCIA_MAXIMA (vida útil desperdiçada)
ANTECEDENCIA_MINIMA = _int("ANTECEDENCIA_MINIMA", 10)
ANTECEDENCIA_MAXIMA = _int("ANTECEDENCIA_MAXIMA", 60)

# --- Semáforo do dashboard -------------------------------------------------
SEMAFORO_VERDE = 60.0     # RUL > 60 → verde; 30–60 → amarelo; < 30 → vermelho
SEMAFORO_AMARELO = LIMITE_ALERTA

# --- Infraestrutura --------------------------------------------------------
BANCO = os.environ.get("MONGO_BANCO", "manutencao")
