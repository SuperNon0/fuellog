"""Comptes FuelLog derrière la passerelle Authentik.

- Qui est connecté : passerelle_auth.utilisateur() (en-têtes X-Authentik-* crus
  seulement avec la bonne X-Passerelle-Cle). Rien d'autre ne lit l'identité.
- Chaque personne a son compte local, retrouvé par e-mail (en minuscules) et
  créé à la première visite (modèle : exemple_comptes.py du kit).
- Rôle tiré des groupes Authentik : « authentik Admins » → admin, sinon membre.
  Il est recalculé à chaque visite. actif = 0 suspend quelqu'un dans FuelLog seulement.
- Les données (véhicules, pleins…) sont rangées par compte_id. Avant la passerelle,
  FuelLog n'avait qu'un compte, le n° 1 : il revient à FUELLOG_COMPTE_PRINCIPAL
  (e-mail) ou, à défaut, au premier administrateur qui ouvre le site.
"""
from __future__ import annotations

import functools

from flask import abort, current_app, g, jsonify, request

import passerelle_auth as pa

from .db import get_db

ROLES = ("membre", "admin")


def _nouvel_id(db, email: str, admin: bool) -> int:
    """Le n° 1 (données d'avant la passerelle) est réservé au compte principal."""
    un_libre = db.execute("SELECT 1 FROM comptes WHERE id = 1").fetchone() is None
    principal = current_app.config.get("COMPTE_PRINCIPAL", "")
    if un_libre and ((principal and email == principal) or (not principal and admin)):
        return 1
    plus_grand = db.execute("SELECT COALESCE(MAX(id), 1) FROM comptes").fetchone()[0]
    return max(plus_grand, 1) + 1


def compte_courant() -> dict | None:
    """Le compte de la personne connectée (créé à la première visite), ou None."""
    if "_compte" in g:
        return g._compte
    u = pa.utilisateur()
    if u is None:
        g._compte = None
        return None
    email = u.email.strip().lower()
    role = "admin" if u.admin else "membre"
    db = get_db()
    ligne = db.execute("SELECT id FROM comptes WHERE email = ?", (email,)).fetchone()
    if ligne is None:
        db.execute("INSERT INTO comptes (id, email, nom, role) VALUES (?, ?, ?, ?)",
                   (_nouvel_id(db, email, u.admin), email, u.nom, role))
    else:
        db.execute("UPDATE comptes SET nom = COALESCE(NULLIF(?, ''), nom), role = ?, vu_le = datetime('now') WHERE email = ?",
                   (u.nom, role, email))
    db.commit()
    c = dict(db.execute("SELECT * FROM comptes WHERE email = ?", (email,)).fetchone())
    c["admin"] = c["role"] == "admin"
    c["prenom"] = u.prenom
    g._compte = c
    return c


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


def admin_requis(vue):
    @functools.wraps(vue)
    @compte_requis
    def emballe(*a, **kw):
        if not compte_courant()["admin"]:
            return _refus(403, "Réservé aux administrateurs.")
        return vue(*a, **kw)
    return emballe
