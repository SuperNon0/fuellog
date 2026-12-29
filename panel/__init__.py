"""FuelLog : fabrique Flask.

Assemble la config, la base SQLite (réglages, comptes, tables métier), le kit de la
Passerelle (panel/passerelle.py : connexion, barre, Paramètres, Claude, santé, icônes) et
les écrans FuelLog (app/). Il n'y a ni page de connexion ni mot de passe dans FuelLog.
"""
from __future__ import annotations

import hashlib
import os
import re

from flask import Flask, jsonify, render_template, request

from .config import ROOT, Config

APP_STATIC = os.path.join(ROOT, "app", "static")
EXTENSIONS = (".css", ".js", ".woff2", ".png", ".svg", ".webmanifest", ".json")


def empreinte_fichiers() -> str:
    """Empreinte du contenu des fichiers statiques, calculée au démarrage.

    Sert au « ?v= » de chaque CSS/JS : elle change dès qu'un fichier change, sans
    dépendre de git (pas toujours de .git là où le site tourne)."""
    v = os.environ.get("FUELLOG_VERSION", "").strip()
    if v:
        return v
    h = hashlib.sha1()
    for dossier, sous, fichiers in os.walk(APP_STATIC):
        sous.sort()
        for nom in sorted(fichiers):
            if nom.endswith(EXTENSIONS):
                chemin = os.path.join(dossier, nom)
                h.update(os.path.relpath(chemin, ROOT).encode())
                with open(chemin, "rb") as f:
                    h.update(f.read())
    return h.hexdigest()[:10]


# Colonnes ajoutées à des tables d'avant : (table, colonne, type).
COLONNES = (("pleins", "station_id", "TEXT"),)


def _run_overlay_schema(db_module) -> None:
    """Ajoute les tables et les colonnes manquantes, avec une copie de la base juste avant s'il y a déjà des données."""
    with open(os.path.join(ROOT, "app", "schema.sql"), encoding="utf-8") as f:
        schema = f.read()
    db = db_module.get_db()
    manque = [t for t in re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", schema) if not db_module.table_existe(db, t)]
    def colonnes_absentes():
        return [(t, c, type_) for t, c, type_ in COLONNES if db_module.table_existe(db, t)
                and c not in {r["name"] for r in db.execute(f"PRAGMA table_info({t})")}]

    if (manque or colonnes_absentes()) and db_module.table_existe(db, "pleins"):
        db_module.sauvegarder("avant-nouvelle-table")
    db.executescript(schema)
    for t, c, type_ in colonnes_absentes():
        try:
            db.execute(f"ALTER TABLE {t} ADD COLUMN {c} {type_}")
        except db_module.sqlite3.OperationalError as exc:      # l'autre processus de gunicorn vient de l'ajouter
            if "duplicate column" not in str(exc):
                raise
    db.commit()


def create_app(config_object: type = Config) -> Flask:
    app = Flask(__name__, static_folder=None)      # le style commun vient du hub (/commun/v1/)
    app.config.from_object(config_object)
    app.config["VERSION"] = empreinte_fichiers()

    from . import db as db_module
    app.teardown_appcontext(db_module.close_db)
    with app.app_context():
        db_module.init_db()            # sauvegarde avant migration + réglages + comptes
        _run_overlay_schema(db_module)  # tables métier (app/schema.sql), CREATE IF NOT EXISTS

    from .passerelle import creer
    creer(app)

    from app import register
    register(app)

    # ?v=<empreinte> ajouté à toutes les adresses statiques (url_for).
    @app.url_defaults
    def _version_statique(endpoint, values):
        if endpoint == "app.static" and "v" not in values:
            values["v"] = app.config["VERSION"]

    @app.before_request
    def garde_api():
        """Les appels qui modifient des données viennent des pages de FuelLog elles-mêmes
        (en-tête X-FuelLog), pas d'un formulaire posé sur un autre site. Les adresses du kit
        (réglages communs, Claude) ont leur propre contrôle : X-Site, jeton du hub ou de Claude."""
        chemin = request.path
        du_kit = chemin == "/api/mcp" or chemin.startswith(("/api/commun/", "/api/mcp/oauth/"))
        if chemin.startswith("/api/") and not du_kit and request.method not in ("GET", "HEAD", "OPTIONS"):
            if request.headers.get("X-FuelLog") != "1":
                return jsonify({"error": "Requête refusée."}), 403
        return None

    @app.after_request
    def entetes(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        # Sans cette ligne, OpenStreetMap refuse d'envoyer la carte des stations.
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if request.path.startswith("/app-static/"):
            # Avec la bonne empreinte, le fichier ne change jamais : cache long. Sinon, toujours revérifier.
            if request.args.get("v") == app.config["VERSION"]:
                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            else:
                resp.headers["Cache-Control"] = "no-cache"
        elif request.path.startswith("/api/") or request.path in ("/", "/parametres"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    def _erreur(code: int, titre: str, texte: str):
        if request.path.startswith("/api/"):
            return jsonify({"error": texte}), code
        return render_template("erreur.html", code=code, titre=titre, texte=texte), code

    app.register_error_handler(401, lambda e: _erreur(401, "Connexion requise",
                               "Ouvre FuelLog par son adresse, https://fuellog.super-nono.cc : la passerelle te connecte."))
    app.register_error_handler(403, lambda e: _erreur(403, "Accès refusé",
                               "Ton compte n'a pas accès à cette page de FuelLog."))
    app.register_error_handler(404, lambda e: _erreur(404, "Page introuvable", "Cette adresse n'existe pas."))
    app.register_error_handler(413, lambda e: _erreur(413, "Envoi trop gros",
                               "C'est trop gros : 64 Mo au plus en un envoi. Envoie tes fichiers en plusieurs fois."))
    return app
