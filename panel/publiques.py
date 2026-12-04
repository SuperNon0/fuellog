"""Chemins ouverts sans connexion : santé, manifeste et icônes de l'appli.

La passerelle laisse toujours passer le manifeste et les icônes (un téléphone les
lit sans cookie) ; /sante est à déclarer dans le hub. Aucune lecture d'identité ici.
"""
from __future__ import annotations

import os

from flask import Blueprint, Response, jsonify, send_from_directory

from .config import ROOT

bp = Blueprint("publiques", __name__)
ICONES = os.path.join(ROOT, "app", "static", "icones")
FICHIERS_ICONES = {"icone-192.png", "icone-512.png", "icone-maskable-512.png", "icone.svg"}


def _image(nom: str):
    resp = send_from_directory(ICONES, nom)
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@bp.get("/sante")
def sante():
    return Response("ok", mimetype="text/plain", headers={"Cache-Control": "no-store"})


@bp.get("/manifest.webmanifest")
def manifeste():
    resp = jsonify({
        "name": "FuelLog", "short_name": "FuelLog",
        "description": "Suivi carburant et entretien",
        "lang": "fr", "start_url": "/", "scope": "/", "display": "standalone",
        "background_color": "#0b0f17", "theme_color": "#0b0f17",
        "icons": [
            {"src": "/icones/icone-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/icones/icone-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/icones/icone-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    })
    resp.mimetype = "application/manifest+json"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@bp.get("/icones/<nom>")
def icone(nom):
    if nom not in FICHIERS_ICONES:
        return Response("Introuvable", status=404, mimetype="text/plain")
    return _image(nom)


@bp.get("/apple-touch-icon.png")
@bp.get("/apple-touch-icon-precomposed.png")
def apple_touch_icon():
    return _image("apple-touch-icon.png")


@bp.get("/favicon.ico")
def favicon():
    return _image("icone-192.png")
