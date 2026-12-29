"""Accès SQLite pour FuelLog.

Connexion par requête, schéma des réglages (app_settings) et des comptes, et
sauvegarde automatique de la base avant toute migration. Les tables métier
(véhicules, pleins, entretiens…) sont créées par app/schema.sql.

Aucune migration ne supprime ni ne réécrit de données : on ne fait qu'ajouter
des tables. Les anciennes lignes de app_settings (Cloudflare, mot de passe)
restent en place, simplement plus lues.
"""
from __future__ import annotations

import logging
import os
import sqlite3
import time
from pathlib import Path

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS app_settings (
    cle     TEXT PRIMARY KEY,
    valeur  TEXT
);
"""

# Un compte par personne, retrouvé par son e-mail Authentik (en minuscules).
SCHEMA_COMPTES = """
CREATE TABLE IF NOT EXISTS comptes (
    id       INTEGER PRIMARY KEY,
    email    TEXT NOT NULL UNIQUE,
    nom      TEXT NOT NULL DEFAULT '',
    role     TEXT NOT NULL DEFAULT 'membre',
    actif    INTEGER NOT NULL DEFAULT 1,
    cree_le  TEXT NOT NULL DEFAULT (datetime('now')),
    vu_le    TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

log = logging.getLogger(__name__)


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        path = current_app.config["DATABASE_PATH"]
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(path, timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(exc: BaseException | None = None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def sauvegarder(raison: str = "manuelle") -> str | None:
    """Copie complète et cohérente de la base (API de sauvegarde SQLite).

    Rangée dans data/sauvegardes/ à côté de la base. Renvoie le chemin, ou None
    s'il n'y a encore aucune base à sauvegarder.
    """
    source = current_app.config["DATABASE_PATH"]
    if not os.path.isfile(source) or os.path.getsize(source) == 0:
        return None
    dossier = Path(source).parent / "sauvegardes"
    dossier.mkdir(parents=True, exist_ok=True)
    cible = dossier / f"fuellog-{raison}-{time.strftime('%Y%m%d-%H%M%S')}.db"
    try:
        cible.touch(exist_ok=False)
    except FileExistsError:            # deux copies dans la même seconde (gunicorn a deux processus)
        cible = cible.with_name(f"{cible.stem}-{os.getpid()}.db")
    src = sqlite3.connect(source, timeout=30)
    dst = sqlite3.connect(str(cible))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    log.info("Sauvegarde de la base : %s", cible)
    return str(cible)


def table_existe(db: sqlite3.Connection, nom: str) -> bool:
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nom,)).fetchone() is not None


def init_db() -> None:
    """Crée les tables manquantes. Avant d'ajouter la table des comptes à une base
    existante, fait une sauvegarde complète (data/sauvegardes/)."""
    db = get_db()
    if not table_existe(db, "comptes") and table_existe(db, "pleins"):
        sauvegarder("avant-passerelle")
    db.executescript(SCHEMA)
    db.executescript(SCHEMA_COMPTES)
    db.commit()
