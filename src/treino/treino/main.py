"""Treino em lote (nuvem): rotula, treina, avalia e promove modelos.

Ciclo de vida:
  1. Espera até existirem MIN_MOTORES_INICIAL motores falhos (dados do gateway histórico).
  2. Rotulagem tardia: RUL = ciclo_da_falha − ciclo, limitado a 125.
  3. Treina o LightGBM com validação cruzada por motor (GroupKFold).
  4. Avalia no conjunto de validação fixo (test_FD001 + RUL_FD001).
  5. Promove para "producao" só se o RMSE for menor que o do modelo atual.
  6. Salva o arquivo no formato texto do LightGBM e registra versão, métricas, features e SHA-256.
  7. Repete quando ≥ K motores novos falharem (e uma última vez quando a frota toda falhar).
"""

from __future__ import annotations

import logging
import os
import signal
import threading
import time
from datetime import UTC, datetime

import pandas as pd
from pymongo import DESCENDING

from comum import config
from comum.features import montar_features, nomes_features, rotular
from comum.mongo import conectar, criar_indices
from treino.modelo import (
    PARAMETROS_LGBM, avaliar, conjunto_validacao, importancia_por_feature, importancia_por_sensor,
    limitar, novo_lightgbm, salvar_modelo, validacao_cruzada,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [treino] %(levelname)s %(message)s")
log = logging.getLogger("treino")

MIN_MOTORES_INICIAL = int(os.environ.get("MIN_MOTORES_INICIAL", "30"))
MIN_MOTORES_NOVOS = int(os.environ.get("MIN_MOTORES_NOVOS", "10"))
PASTA_MODELOS = os.environ.get("PASTA_MODELOS", "/modelos")
PASTA_DADOS = os.environ.get("PASTA_DADOS", "/dados")


class Treino:
    def __init__(self) -> None:
        self.db = conectar("treino")
        criar_indices(self.db)
        self.parar = threading.Event()
        self.X_val, self.y_val, self.y_val_bruto = conjunto_validacao(PASTA_DADOS)
        log.info("Conjunto de validação fixo carregado: %d motores do test_FD001", len(self.X_val))

    def _dados_rotulados(self, falhos: dict[str, int]) -> pd.DataFrame:
        cursor = self.db.leituras.find({"motor": {"$in": list(falhos)}},
                                       {"_id": 0, "motor": 1, "ciclo": 1, "sensores": 1})
        linhas = [{"motor": d["motor"], "ciclo": d["ciclo"], **d["sensores"]} for d in cursor]
        return pd.DataFrame(linhas)

    def treinar(self, falhos: dict[str, int]) -> None:
        inicio = time.perf_counter()
        df = self._dados_rotulados(falhos)
        X, meta = montar_features(df)
        y = rotular(meta, falhos)
        grupos = meta["motor"].to_numpy()
        cv = validacao_cruzada(novo_lightgbm, X, y, grupos, n_divisoes=min(5, len(falhos)))
        modelo = novo_lightgbm().fit(X, y)
        metricas = avaliar(self.y_val, limitar(modelo.predict(self.X_val)))
        metricas["rmse_sem_teto"] = avaliar(self.y_val_bruto, limitar(modelo.predict(self.X_val)))["rmse"]

        ultimo = self.db.modelos.find_one(sort=[("versao", DESCENDING)])
        versao = (ultimo["versao"] + 1) if ultimo else 1
        arquivo = f"{PASTA_MODELOS}/rul_v{versao}.txt"
        sha = salvar_modelo(modelo, arquivo)
        atual = self.db.modelos.find_one({"status": "producao"}, sort=[("versao", DESCENDING)])
        promover = atual is None or metricas["rmse"] < atual["metricas"]["rmse"]
        nomes = nomes_features()
        doc = {
            "versao": versao, "arquivo": arquivo, "sha256": sha, "algoritmo": "LightGBM",
            "formato": "texto LightGBM (booster.save_model)",
            "features": nomes, "sensores": config.SENSORES_UTEIS, "janela": config.JANELA,
            "teto_rul": config.TETO_RUL, "parametros": PARAMETROS_LGBM,
            "motores_no_treino": len(falhos), "motores": sorted(falhos), "linhas_treino": int(len(X)),
            "treinado_em": datetime.now(tz=UTC), "duracao_s": time.perf_counter() - inicio,
            "metricas": metricas, "validacao_cruzada": cv,
            "importancia_sensor": importancia_por_sensor(modelo, nomes),
            "importancia_feature": importancia_por_feature(modelo, nomes),
            "status": "producao" if promover else "rejeitado",
            "rmse_producao_anterior": atual["metricas"]["rmse"] if atual else None,
        }
        self.db.modelos.insert_one(doc)
        if promover and atual is not None:
            self.db.modelos.update_one({"_id": atual["_id"]}, {"$set": {"status": "arquivado"}})
        log.info("Modelo v%d: %d motores, RMSE validação=%.2f, score NASA=%.0f, CV RMSE=%.2f → %s (%.1f s)",
                 versao, len(falhos), metricas["rmse"], metricas["score_nasa"], cv["rmse_medio"],
                 "PROMOVIDO a produção" if promover else
                 f"rejeitado (produção v{atual['versao']} tem RMSE {atual['metricas']['rmse']:.2f})",
                 doc["duracao_s"])

    def executar(self) -> None:
        log.info("Aguardando %d motores falhos para o primeiro treino; depois, retreino a cada %d novos",
                 MIN_MOTORES_INICIAL, MIN_MOTORES_NOVOS)
        while not self.parar.is_set():
            try:
                falhos = {m["_id"]: m["ciclo_falha"] for m in
                          self.db.motores.find({"status": "falhou"}, {"ciclo_falha": 1})}
                operando = self.db.motores.count_documents({"status": "operando"})
                ultimo = self.db.modelos.find_one(sort=[("versao", DESCENDING)])
                usados = ultimo["motores_no_treino"] if ultimo else 0
                novos = len(falhos) - usados
                if ultimo is None:
                    disparar = len(falhos) >= MIN_MOTORES_INICIAL
                else:
                    disparar = novos >= MIN_MOTORES_NOVOS or (novos > 0 and operando == 0)
                if disparar:
                    log.info("Gatilho de treino: %d motores falhos (%d novos)", len(falhos), novos)
                    self.treinar(falhos)
            except Exception:
                log.exception("Falha no ciclo de treino")
            self.parar.wait(10)


def main() -> None:
    servico = Treino()
    signal.signal(signal.SIGTERM, lambda *_: servico.parar.set())
    signal.signal(signal.SIGINT, lambda *_: servico.parar.set())
    servico.executar()


if __name__ == "__main__":
    main()
