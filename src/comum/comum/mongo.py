"""Conexão com o MongoDB (um usuário por serviço) e criação dos índices."""

from __future__ import annotations

import logging
import os
import time

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from comum import config
from comum.mqtt import ler_segredo

log = logging.getLogger(__name__)


def conectar(usuario: str, tentativas: int = 60) -> Database:
    """Conecta ao banco com o usuário do serviço; a senha vem de /run/secrets/mongo_<usuario>."""
    senha = ler_segredo(f"mongo_{usuario}")
    host = os.environ.get("MONGO_HOST", "mongodb")
    cliente: MongoClient = MongoClient(
        host=host,
        port=27017,
        username=usuario,
        password=senha,
        authSource=config.BANCO,
        serverSelectionTimeoutMS=3000,
        tz_aware=True,
    )
    for tentativa in range(1, tentativas + 1):
        try:
            cliente.admin.command("ping")
            return cliente[config.BANCO]
        except PyMongoError as erro:
            log.warning("MongoDB indisponível (%s); tentativa %d/%d", erro, tentativa, tentativas)
            time.sleep(2)
    raise RuntimeError("Não foi possível conectar ao MongoDB")


def criar_indices(db: Database) -> None:
    """Índices usados pelos serviços. Chamado pela ingestão (idempotente).

    `leituras` é uma coleção comum, e não uma time series collection, porque
    o MongoDB não aceita índice único em time series collections, e o índice
    único (motor, ciclo) é o que torna a gravação idempotente com QoS 1.
    """
    db.leituras.create_index([("motor", ASCENDING), ("ciclo", ASCENDING)], unique=True)
    db.leituras.create_index([("ts_ingestao", ASCENDING)])
    db.leituras.create_index([("fabrica", ASCENDING), ("seq", ASCENDING)])
    db.motores.create_index([("status", ASCENDING)])
    db.predicoes.create_index([("motor", ASCENDING), ("ciclo", ASCENDING)], unique=True)
    db.predicoes.create_index([("ts_predicao", DESCENDING)])
    db.alertas.create_index([("motor", ASCENDING)], unique=True)
    db.ordens_manutencao.create_index([("motor", ASCENDING)], unique=True)
    db.modelos.create_index([("versao", ASCENDING)], unique=True)
