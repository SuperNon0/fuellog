"""Ce que FuelLog déclare au kit de la Passerelle (passerelle_kit.py, copié tel quel).

Le kit apporte ce que tous les sites de Noë ont en commun : la connexion, la barre, la page
Paramètres, Mes données, Claude (MCP), /sante, /statut, les icônes. FuelLog y ajoute ici ses
pages, ses sections de Paramètres (dessinées par app/static/js/settings.js), ses données
(app/donnees.py) et ses outils Claude (app/outils.py).
"""
from __future__ import annotations

import os
from pathlib import Path

from flask import Flask, current_app, request

from passerelle_kit import Kit

from .config import ROOT


def le_kit() -> Kit:
    """Le kit de l'appli en cours."""
    return current_app.extensions["passerelle"]


def creer(app: Flask) -> Kit:
    kit = Kit(app, id="fuellog", nom="FuelLog", identite="plusieurs",
              donnees=Path(app.config["DATABASE_PATH"]).resolve().parent / "kit",
              nouveautes=os.path.join(ROOT, "nouveautes.json"),
              icones=os.path.join(ROOT, "app", "static", "icones"))
    app.extensions["passerelle"] = kit

    _menus(kit)
    _sections(kit)

    from app import donnees, outils
    kit.donnees(donnees.exporter, donnees.importer)
    _brancher_ancien_import(app)
    outils.declarer(kit)

    # Pages ouvertes par l'outil Claude « site » (verifier). Pas les stations : elles appellent
    # des services extérieurs.
    kit.parcours += ["/api/reglages", "/api/vehicules", "/api/pleins", "/api/types", "/api/entretiens",
                     "/api/rappels", "/api/pneus", "/api/stations/noms",
                     "/api/favoris", "/api/donnees/csv/pleins", "/api/donnees/csv/entretiens"]
    return kit


def _menus(kit: Kit) -> None:
    """Les écrans de FuelLog, tous dans la même page (une ancre chacun). Le hub dessine la barre."""
    kit.menu("Historique", "/#historique", icone="clock", onglet=True)
    kit.menu("Statistiques", "/#stats", icone="chart", onglet=True)
    kit.menu("Stations", "/#stations", icone="compass", onglet=True)
    kit.menu("Entretien", "/#entretien", icone="wrench", onglet=True)
    kit.menu("Estimation", "/#estimation", icone="zap")
    kit.menu("Précision ODB", "/#precision", icone="signal")


def _sections(kit: Kit) -> None:
    """Propres à chaque compte : jamais en `Reglage`, qui vaut pour tout le site."""
    kit.section("saisie", "Saisie d'un plein", icone="edit", sous="Carburant proposé", libre=True, admin=False,
                intro="Le carburant déjà choisi quand tu ouvres « Nouveau plein ». Propre à ton compte.")
    kit.section("vehicules", "Mes véhicules", icone="key", sous="Ajouter, renommer, supprimer", libre=True,
                admin=False, intro="Chaque plein et chaque entretien est rattaché à un véhicule.")
    kit.section("types", "Types d'entretien", icone="wrench", sous="La liste proposée à la saisie", libre=True,
                admin=False, intro="Ils apparaissent dans la liste quand tu ajoutes un entretien.")
    kit.section("exports", "Exports", icone="download", sous="Pleins et entretiens", libre=True, admin=False,
                intro="Le tableur (CSV) s'ouvre dans Excel, Sheets ou Numbers. Le carnet d'entretien en PDF "
                      "se fait depuis la page Entretien.")


def _brancher_ancien_import(app: Flask) -> None:
    """« Mes données » lit aussi une sauvegarde faite avant le kit ({"app": "fuellog", …}) : elle est
    rangée dans le format commun juste avant que le kit la lise. Rien d'autre ne change."""

    @app.before_request
    def _ancien_export():
        if request.path != "/api/commun/donnees/import" or request.method != "POST":
            return None
        corps = request.get_json(silent=True)
        d = corps.get("donnees") if isinstance(corps, dict) else None
        if isinstance(d, dict) and "format" not in d and d.get("app") == "fuellog":
            corps = dict(corps, donnees={"format": "fuellog-export/1", "site": "fuellog", "donnees": d})
            request._cached_json = (corps, corps)   # lu ensuite par le kit (get_json)
        return None
