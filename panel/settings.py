"""Réglages stockés en base (table app_settings)."""
from __future__ import annotations

from .db import get_db


def get_setting(cle: str, default: str | None = None) -> str | None:
    row = get_db().execute("SELECT valeur FROM app_settings WHERE cle = ?", (cle,)).fetchone()
    return row["valeur"] if row is not None else default


def set_setting(cle: str, valeur: str | None) -> None:
    db = get_db()
    db.execute(
        "INSERT INTO app_settings (cle, valeur) VALUES (?, ?) "
        "ON CONFLICT(cle) DO UPDATE SET valeur = excluded.valeur",
        (cle, valeur),
    )
    db.commit()
