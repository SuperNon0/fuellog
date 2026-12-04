"""FuelLog : fabrique Flask.

Assemble la config, la base SQLite (réglages, comptes, tables métier), les
chemins publics (santé, manifeste, icônes), le design « Encre » (design-encre/,
servi tel quel sur /static/encre/) et les écrans FuelLog (app/).

La connexion est faite par la passerelle Authentik : voir passerelle_auth.py et
panel/comptes.py. Il n'y a ni page de connexion ni mot de passe dans FuelLog.
"""
from __future__ import annotations

import hashlib
import os

from flask import Flask, render_template, request
from jinja2 import ChoiceLoader, FileSystemLoader

from .config import ROOT, Config

DESIGN = os.path.join(ROOT, "design-encre")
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
    for racine in (DESIGN, APP_STATIC):
        for dossier, sous, fichiers in sorted(os.walk(racine)):
            sous.sort()
            for nom in sorted(fichiers):
                if nom.endswith(EXTENSIONS):
                    chemin = os.path.join(dossier, nom)
                    h.update(os.path.relpath(chemin, ROOT).encode())
                    with open(chemin, "rb") as f:
                        h.update(f.read())
    return h.hexdigest()[:10]


def _run_overlay_schema(db_module) -> None:
    with open(os.path.join(ROOT, "app", "schema.sql"), encoding="utf-8") as f:
        db_module.get_db().executescript(f.read())
        db_module.get_db().commit()


def create_app(config_object: type = Config) -> Flask:
    # Le design « Encre » est servi tel quel depuis design-encre/ sur /static/encre/.
    app = Flask(__name__, static_folder=DESIGN, static_url_path="/static/encre")
    app.config.from_object(config_object)
    app.config["VERSION"] = empreinte_fichiers()

    # Gabarits : app/templates, plus design-encre/ pour coller le sprite d'icônes (icones.svg).
    app.jinja_loader = ChoiceLoader([FileSystemLoader(os.path.join(ROOT, "app", "templates")),
                                     FileSystemLoader(DESIGN)])

    from . import db as db_module
    app.teardown_appcontext(db_module.close_db)
    with app.app_context():
        db_module.init_db()            # sauvegarde avant migration + réglages + comptes
        _run_overlay_schema(db_module)  # tables métier (app/schema.sql), CREATE IF NOT EXISTS

    from .publiques import bp as publiques_bp
    app.register_blueprint(publiques_bp)

    from app import register
    register(app)

    @app.context_processor
    def globaux():
        from .comptes import compte_courant
        return {"version": app.config["VERSION"], "compte": compte_courant()}

    # ?v=<empreinte> ajouté à toutes les adresses statiques (url_for).
    @app.url_defaults
    def _version_statique(endpoint, values):
        if endpoint in ("static", "app.static") and "v" not in values:
            values["v"] = app.config["VERSION"]

    @app.before_request
    def garde_api():
        """Les appels qui modifient des données viennent des pages de FuelLog elles-mêmes
        (en-tête X-FuelLog), pas d'un formulaire posé sur un autre site."""
        if request.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
            if request.headers.get("X-FuelLog") != "1":
                from flask import jsonify
                return jsonify({"error": "Requête refusée."}), 403
        return None

    @app.after_request
    def entetes(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        if request.path.startswith(("/static/", "/app-static/")):
            # Avec la bonne empreinte, le fichier ne change jamais : cache long. Sinon, toujours revérifier.
            if request.args.get("v") == app.config["VERSION"]:
                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            else:
                resp.headers["Cache-Control"] = "no-cache"
        elif request.path.startswith("/api/") or request.path == "/":
            resp.headers["Cache-Control"] = "no-store"
        return resp

    def _erreur(code: int, titre: str, texte: str):
        return render_template("erreur.html", code=code, titre=titre, texte=texte), code

    app.register_error_handler(401, lambda e: _erreur(401, "Connexion requise",
                               "Ouvre FuelLog par son adresse, https://fuellog.super-nono.cc : la passerelle te connecte."))
    app.register_error_handler(403, lambda e: _erreur(403, "Accès refusé",
                               "Ton compte n'a pas accès à cette page de FuelLog."))
    app.register_error_handler(404, lambda e: _erreur(404, "Page introuvable", "Cette adresse n'existe pas."))
    return app
