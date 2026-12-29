"""Mes données : tout exporter, tout remettre (véhicules, types, pleins, entretiens, factures, favoris).

Le contenu est celui des sauvegardes de FuelLog depuis toujours ({"app": "fuellog", …}). Le kit le
range dans le format commun « fuellog-export/1 » ; un ancien fichier se lit donc toujours
(voir panel/passerelle.py). Un import ne touche que le compte de la personne.
"""
from __future__ import annotations

import base64
import binascii
import json
import math
import os
import re
import time
import uuid

from flask import current_app

from panel.comptes import COMPTE_PRINCIPAL_ID, compte_courant
from panel.db import get_db, sauvegarder

from .metier import EXTENSIONS, numero_station, one, rows, uploads_dir

LISTES = ("vehicules", "types_entretien", "pleins", "entretiens", "favoris", "entretien_fichiers")
AJOUTS = ("rappels", "pneus", "stations_places")      # depuis la 0.10.0 : absents d'une sauvegarde plus ancienne


def _compte_id() -> int:
    """La personne connectée ; appelé par le hub, sans personne : le compte principal."""
    c = compte_courant()
    return c["id"] if c else COMPTE_PRINCIPAL_ID


# ------------------------------------------------------------------ export
def exporter() -> dict:
    me = _compte_id()
    fichiers = []
    for f in rows("SELECT ef.* FROM entretien_fichiers ef JOIN entretiens e ON e.id=ef.entretien_id "
                  "WHERE e.compte_id=?", (me,)):
        try:
            with open(os.path.join(uploads_dir(), os.path.basename(f["filename"])), "rb") as fh:
                f["data"] = base64.b64encode(fh.read()).decode()
        except OSError:
            f["data"] = None
        fichiers.append(f)
    return {"app": "fuellog", "version": 2, "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            **{t: rows(f"SELECT * FROM {t} WHERE compte_id=?", (me,)) for t in LISTES[:-1]},
            **{t: rows(f"SELECT * FROM {t} WHERE compte_id=?", (me,)) for t in AJOUTS},
            "entretien_fichiers": fichiers}


# ------------------------------------------------------------------ import
def _nombre(v):
    """Un nombre, ou None : un fichier ne peut pas glisser du texte dans une colonne de chiffres."""
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"« {str(v)[:40]} » n'est pas un nombre.") from None
    if not math.isfinite(n):
        raise ValueError("Un nombre du fichier est illisible.")
    return int(n) if n.is_integer() else n


def _date(v) -> str:
    d = str(v or "")[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
        raise ValueError(f"« {d} » n'est pas une date.")
    return d


def _texte(v) -> str:
    return "" if v is None else str(v)


def _prix_json(f: dict) -> str:
    try:
        prix = json.loads(f.get("prix_json") or "{}")
    except (TypeError, ValueError):
        prix = {}
    return json.dumps({_texte(k): _nombre(v) for k, v in prix.items()} if isinstance(prix, dict) else {})


def _extension(f: dict) -> str | None:
    """L'extension d'une facture du fichier, seulement si elle est connue."""
    ext = os.path.splitext(os.path.basename(_texte(f.get("filename")).replace("\\", "/")))[1].lower()
    ext = ".jpg" if ext == ".jpeg" else ext
    return ext if ext in EXTENSIONS.values() else EXTENSIONS.get(_texte(f.get("mimetype")))


def _verifier(b) -> dict:
    """Le contenu, avec toutes ses listes ; ValueError si ce n'est pas une sauvegarde de FuelLog."""
    if not isinstance(b, dict) or b.get("app") != "fuellog" or not isinstance(b.get("pleins"), list):
        raise ValueError("Ce fichier n'est pas une sauvegarde de FuelLog.")
    propre = {}
    for t in LISTES + AJOUTS:
        if t in AJOUTS and b.get(t) is None:
            propre[t] = None          # sauvegarde d'avant : ce que la personne a aujourd'hui reste
            continue
        liste = b.get(t) or []
        if not isinstance(liste, list) or not all(isinstance(x, dict) for x in liste):
            raise ValueError("Ce fichier de FuelLog est abîmé.")
        propre[t] = liste
    return propre


def importer(contenu, confirmer: bool) -> str:
    """Sans confirmer : une phrase qui dit ce qui va changer. Avec : remplace les données du compte."""
    b = _verifier(contenu)
    me = _compte_id()
    if not confirmer:
        n = one("SELECT COUNT(*) AS n FROM pleins WHERE compte_id=?", (me,))["n"]
        e = one("SELECT COUNT(*) AS n FROM entretiens WHERE compte_id=?", (me,))["n"]
        return (f"Remplacer tes {n} pleins et {e} entretiens par les {len(b['pleins'])} pleins et "
                f"{len(b['entretiens'])} entretiens du fichier ?")
    sauvegarder("avant-import")
    ecrits: list[str] = []
    db = get_db()
    try:
        _remplacer(db, me, b, ecrits)
        db.commit()
    except Exception as exc:
        db.rollback()
        for chemin in ecrits:          # factures posées par cet import raté, rien d'autre
            os.unlink(chemin)
        if not isinstance(exc, ValueError):
            current_app.logger.exception("import")
            exc = "le fichier contient des lignes illisibles."
        raise ValueError(f"Import impossible, rien n'a changé : {exc}") from None
    return (f"C'est fait : {len(b['vehicules'])} véhicule(s), {len(b['pleins'])} plein(s), "
            f"{len(b['entretiens'])} entretien(s).")


def _remplacer(db, me: int, b: dict, ecrits: list[str]) -> None:
    mes_fichiers = {r["filename"] for r in rows(
        "SELECT ef.filename FROM entretien_fichiers ef JOIN entretiens e ON e.id=ef.entretien_id "
        "WHERE e.compte_id=?", (me,))}
    db.execute("DELETE FROM entretien_fichiers WHERE entretien_id IN (SELECT id FROM entretiens WHERE compte_id=?)", (me,))
    for t in ("entretiens", "pleins", "favoris", "types_entretien", "vehicules"):
        db.execute(f"DELETE FROM {t} WHERE compte_id=?", (me,))

    # Les véhicules et les entretiens reçoivent un nouveau numéro : jamais celui d'une autre personne.
    v_neuf = {}
    for v in b["vehicules"]:
        v_neuf[v.get("id")] = db.execute(
            "INSERT INTO vehicules (compte_id,nom,marque,modele,immatriculation,annee,created_at) VALUES (?,?,?,?,?,?,?)",
            (me, _texte(v.get("nom")) or "Véhicule", _texte(v.get("marque")), _texte(v.get("modele")),
             _texte(v.get("immatriculation")), _nombre(v.get("annee")), v.get("created_at"))).lastrowid
    premier = next(iter(v_neuf.values()), None)

    for t in b["types_entretien"]:
        if t.get("nom"):
            db.execute("INSERT OR IGNORE INTO types_entretien (compte_id,nom) VALUES (?,?)", (me, _texte(t["nom"])))

    for p in b["pleins"]:
        db.execute("INSERT INTO pleins (compte_id,vehicule_id,date,type,kmDepart,kmTotal,estimPlein,estimRestante,"
                   "total,litres,prixL,station,estPlein,station_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (me, v_neuf.get(p.get("vehicule_id"), premier), _date(p.get("date")), _texte(p.get("type")),
                    _nombre(p.get("kmDepart")), _nombre(p.get("kmTotal")), _nombre(p.get("estimPlein")),
                    _nombre(p.get("estimRestante")), _nombre(p.get("total")) or 0, _nombre(p.get("litres")) or 0,
                    _nombre(p.get("prixL")) or 0, _texte(p.get("station")), 1 if p.get("estPlein", 1) else 0,
                    numero_station(p.get("station_id"))))

    e_neuf = {}
    for e in b["entretiens"]:
        e_neuf[e.get("id")] = db.execute(
            "INSERT INTO entretiens (compte_id,vehicule_id,date,km,categorie,commentaire,cout,created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (me, v_neuf.get(e.get("vehicule_id"), premier), _date(e.get("date")), _nombre(e.get("km")),
             _texte(e.get("categorie")), _texte(e.get("commentaire")), _nombre(e.get("cout")) or 0,
             e.get("created_at"))).lastrowid

    for f in b["entretien_fichiers"]:
        entretien, ext = e_neuf.get(f.get("entretien_id")), _extension(f)
        if not entretien or not ext:
            continue
        # Le nom écrit dans le fichier ne sert jamais de chemin : FuelLog en tire un neuf.
        nom = f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}{ext}"
        try:
            octets = base64.b64decode(f["data"], validate=True) if f.get("data") else None
        except (binascii.Error, TypeError, ValueError):
            octets = None
        if octets is not None:
            chemin = os.path.join(uploads_dir(), nom)
            ecrits.append(chemin)
            with open(chemin, "wb") as fh:
                fh.write(octets)
        elif f.get("filename") in mes_fichiers:
            nom = f["filename"]        # déjà ici, et déjà à cette personne
        db.execute("INSERT INTO entretien_fichiers (entretien_id,filename,original_name,mimetype) VALUES (?,?,?,?)",
                   (entretien, nom, _texte(f.get("original_name")),
                    next(m for m, x in EXTENSIONS.items() if x == ext)))

    for f in b["favoris"]:
        db.execute("INSERT OR REPLACE INTO favoris (id,compte_id,nom,adresse,lat,lng,ville,prix_json) "
                   "VALUES (?,?,?,?,?,?,?,?)",
                   (_texte(f.get("id")), me, _texte(f.get("nom")), _texte(f.get("adresse")), _nombre(f.get("lat")),
                    _nombre(f.get("lng")), _texte(f.get("ville")), _prix_json(f)))

    for t in ("rappels", "pneus"):
        if b[t] is None:                 # gardés : ils suivent leur véhicule, qui a changé de numéro
            for r in rows(f"SELECT id, vehicule_id FROM {t} WHERE compte_id=?", (me,)):
                db.execute(f"UPDATE {t} SET vehicule_id=? WHERE id=?", (v_neuf.get(r["vehicule_id"], premier), r["id"]))
        else:
            db.execute(f"DELETE FROM {t} WHERE compte_id=?", (me,))
    for r in b["rappels"] or []:
        db.execute("INSERT INTO rappels (compte_id,vehicule_id,nom,date_prevue,km_prevu,tous_les_mois,tous_les_km,fait_le,"
                   "fait_km,actif) VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (me, v_neuf.get(r.get("vehicule_id"), premier), _texte(r.get("nom")) or "Rappel",
                    _date(r["date_prevue"]) if r.get("date_prevue") else None, _nombre(r.get("km_prevu")),
                    _nombre(r.get("tous_les_mois")), _nombre(r.get("tous_les_km")),
                    _date(r["fait_le"]) if r.get("fait_le") else None, _nombre(r.get("fait_km")), 1 if r.get("actif", 1) else 0))
    for p in b["pneus"] or []:
        db.execute("INSERT INTO pneus (compte_id,vehicule_id,position,marque,pose_le,pose_km,cout,retire_le,retire_km) "
                   "VALUES (?,?,?,?,?,?,?,?,?)",
                   (me, v_neuf.get(p.get("vehicule_id"), premier), _texte(p.get("position")), _texte(p.get("marque")),
                    _date(p.get("pose_le")), _nombre(p.get("pose_km")) or 0, _nombre(p.get("cout")) or 0,
                    _date(p["retire_le"]) if p.get("retire_le") else None, _nombre(p.get("retire_km"))))
    for s in b["stations_places"] or []:
        if numero_station(s.get("id")) and _nombre(s.get("lat")) is not None and _nombre(s.get("lng")) is not None:
            db.execute("INSERT OR REPLACE INTO stations_places (compte_id,id,lat,lng) VALUES (?,?,?,?)",
                       (me, numero_station(s["id"]), _nombre(s["lat"]), _nombre(s["lng"])))
