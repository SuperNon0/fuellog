"""Config de FuelLog. Depuis .env.

La connexion est faite par la passerelle Authentik de super-nono.cc (voir
passerelle_auth.py et CLAUDE.md) : plus de Cloudflare ni de mot de passe ici.
"""
from __future__ import annotations

import os

from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(ROOT, ".env"))


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "") or os.urandom(32).hex()

    # Base de données (SQLite) : données métier, comptes et réglages (app_settings).
    DATABASE_PATH = os.getenv("DATABASE_PATH", os.path.join(ROOT, "data", "fuellog.db"))

    # Taille maximale d'un envoi (factures en photo ou PDF, sauvegarde .json).
    MAX_CONTENT_LENGTH = 64 * 1024 * 1024

    # Compte qui reprend les données d'avant la passerelle (compte n° 1).
    # Vide : le premier administrateur (groupe « authentik Admins ») qui ouvre le site.
    COMPTE_PRINCIPAL = os.getenv("FUELLOG_COMPTE_PRINCIPAL", "").strip().lower()
