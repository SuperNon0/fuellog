"""Comptes FuelLog derrière la Passerelle.

- Qui est connecté : le kit (`kit.utilisateur()`, `kit.est_admin()`), qui vérifie la clé du site.
  Rien d'autre ne lit l'identité. Par Claude, c'est la personne qui a branché Claude.
- Chaque personne a son compte local, retrouvé par e-mail (en minuscules) et créé à la
  première visite. Admin : le groupe d'Authentik, recalculé à chaque visite. actif = 0
  suspend quelqu'un dans FuelLog seulement.
- Les données (véhicules, pleins…) sont rangées par compte_id. Avant la Passerelle, FuelLog
  n'avait qu'un compte, le n° 1 : il revient toujours à FUELLOG_COMPTE_PRINCIPAL (e-mail) ou,
  si ce réglage est vide, au premier administrateur qui ouvre le site.
"""
from __future__ import annotations

import functools
import logging

from flask import abort, current_app, g, jsonify, request

from .db import get_db, sauvegarder
from .passerelle import le_kit

COMPTE_PRINCIPAL_ID = 1
VU_LE_MINUTES = 10      # la dernière visite s'écrit au plus toutes les dix minutes
log = logging.getLogger(__name__)


def _id_libre(db) -> int:
    """Le n° 1 est réservé au compte principal."""
    return db.execute("SELECT MAX(COALESCE(MAX(id), 1), 1) + 1 FROM comptes").fetchone()[0]


def _rendre_compte_principal(db, email: str) -> None:
    """FUELLOG_COMPTE_PRINCIPAL a été changé après coup : cette personne reprend le compte n° 1.

    Rien n'est supprimé. Ce qu'elle a saisi sous son numéro d'avant la suit ; si quelqu'un
    d'autre tenait le n° 1, il repart avec un numéro neuf. Copie de la base juste avant."""
    sauvegarder("avant-compte-principal")
    avant = db.execute("SELECT id FROM comptes WHERE email = ?", (email,)).fetchone()["id"]
    db.execute("UPDATE comptes SET id = ? WHERE id = ?", (_id_libre(db), COMPTE_PRINCIPAL_ID))
    db.execute("UPDATE comptes SET id = ? WHERE email = ?", (COMPTE_PRINCIPAL_ID, email))
    # Le véhicule créé d'office à la première visite reste de côté s'il n'a jamais servi.
    db.execute("UPDATE vehicules SET compte_id = ? WHERE compte_id = ? AND (id IN (SELECT vehicule_id FROM pleins) "
               "OR id IN (SELECT vehicule_id FROM entretiens))", (COMPTE_PRINCIPAL_ID, avant))
    for table in ("pleins", "entretiens"):
        db.execute(f"UPDATE {table} SET compte_id = ? WHERE compte_id = ?", (COMPTE_PRINCIPAL_ID, avant))
    for table in ("favoris", "types_entretien"):
        db.execute(f"UPDATE OR IGNORE {table} SET compte_id = ? WHERE compte_id = ?", (COMPTE_PRINCIPAL_ID, avant))
    log.warning("Le compte n° 1 est rendu au compte principal (il avait le n° %s).", avant)


def _compte_de(email: str, nom: str, admin: bool) -> dict:
    """La ligne de cette personne, créée ou mise à jour. En une seule transaction : deux pages
    ouvertes en même temps ne créent pas deux comptes. Rien n'est écrit quand rien n'a changé :
    une simple lecture ne bloque pas la base."""
    db = get_db()
    principal = current_app.config.get("COMPTE_PRINCIPAL", "")
    role = "admin" if admin else "membre"
    c = db.execute("SELECT *, vu_le > datetime('now', ?) AS recent FROM comptes WHERE email = ?",
                   (f"-{VU_LE_MINUTES} minutes", email)).fetchone()
    if c and c["recent"] and c["role"] == role and nom in ("", c["nom"]) \
            and (email != principal or c["id"] == COMPTE_PRINCIPAL_ID):
        return {k: c[k] for k in c.keys() if k != "recent"}
    db.execute("BEGIN IMMEDIATE")
    try:
        ligne = db.execute("SELECT id FROM comptes WHERE email = ?", (email,)).fetchone()
        if ligne is None:
            un_pris = db.execute("SELECT 1 FROM comptes WHERE id = ?", (COMPTE_PRINCIPAL_ID,)).fetchone()
            un_pour_moi = email == principal if principal else admin and not un_pris
            db.execute("INSERT INTO comptes (id, email, nom, role) VALUES (?, ?, ?, ?)",
                       (COMPTE_PRINCIPAL_ID if un_pour_moi and not un_pris else _id_libre(db), email, nom, role))
        else:
            db.execute("UPDATE comptes SET nom = COALESCE(NULLIF(?, ''), nom), role = ?, vu_le = datetime('now') "
                       "WHERE email = ?", (nom, role, email))
        c = dict(db.execute("SELECT * FROM comptes WHERE email = ?", (email,)).fetchone())
        if email == principal and c["id"] != COMPTE_PRINCIPAL_ID:
            _rendre_compte_principal(db, email)
            c["id"] = COMPTE_PRINCIPAL_ID
        db.commit()
    except Exception:
        db.rollback()
        raise
    return c


def compte_courant() -> dict | None:
    """Le compte de la personne connectée (créé à la première visite), ou None."""
    if "_compte" not in g:
        kit = le_kit()
        u = kit.utilisateur()
        g._compte = None
        if u is not None:
            admin = kit.est_admin()
            g._compte = {**_compte_de(u.email.strip().lower(), u.nom, admin), "admin": admin}
    return g._compte


def _refus(code: int, texte: str):
    if request.path.startswith("/api/"):
        return jsonify({"error": texte}), code
    abort(code)


def compte_requis(vue):
    """Pages et API : une personne passée par la passerelle, avec un compte actif."""
    @functools.wraps(vue)
    def emballe(*a, **kw):
        c = compte_courant()
        if c is None:
            return _refus(401, "Connexion requise.")
        if not c["actif"]:
            return _refus(403, "Ton compte est suspendu sur FuelLog.")
        return vue(*a, **kw)
    return emballe
