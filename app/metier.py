"""FuelLog : le métier, sans rien du web.

Tout ce que partagent les écrans (app/routes.py), Claude (app/outils.py) et
« Mes données » (app/donnees.py) : lire et écrire les véhicules, les pleins, les
entretiens et les stations d'un compte. Chaque fonction reçoit l'identifiant du
compte : les données d'une personne ne se mélangent jamais avec celles d'une autre.
"""
from __future__ import annotations

import json
import math
import os
import re
import time

from flask import current_app

from panel.db import get_db
from panel.settings import get_setting, set_setting

CARBURANTS = ("E10", "SP95", "SP98", "Diesel", "E85")
CARBURANTS_PLEIN = ("SP95", "SP98", "Diesel", "E85")   # à la saisie, SP95 et E10 sont le même choix
GOV_URL = ("https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/"
           "prix-des-carburants-en-france-flux-instantane-v2/records")
PRIX_GOUV = (("Diesel", "gazole_prix"), ("E10", "e10_prix"), ("SP95", "sp95_prix"),
             ("SP98", "sp98_prix"), ("E85", "e85_prix"))
# Factures acceptées : type du fichier → extension posée par FuelLog (jamais celle reçue).
EXTENSIONS = {"image/jpeg": ".jpg", "image/png": ".png", "application/pdf": ".pdf"}


# ------------------------------------------------------------------ base
def rows(sql, params=()):
    return [dict(r) for r in get_db().execute(sql, params).fetchall()]


def one(sql, params=()):
    r = get_db().execute(sql, params).fetchone()
    return dict(r) if r else None


def maintenant() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def nouvel_id(table: str) -> int:
    """Identifiant tiré de l'heure (millisecondes), décalé s'il est déjà pris."""
    assert table in ("pleins", "entretiens")
    n = int(time.time() * 1000)
    while one(f"SELECT 1 AS x FROM {table} WHERE id=?", (n,)):
        n += 1
    return n


def uploads_dir() -> str:
    d = os.path.join(os.path.dirname(current_app.config["DATABASE_PATH"]), "uploads")
    os.makedirs(d, exist_ok=True)
    return d


def ensure_seed(compte_id: int) -> None:
    """Amorce par compte : un véhicule par défaut et les types d'entretien."""
    db = get_db()
    if not one("SELECT 1 AS x FROM vehicules WHERE compte_id=?", (compte_id,)):
        vid = db.execute("INSERT INTO vehicules (compte_id,nom,marque,modele,immatriculation,annee,created_at) "
                         "VALUES (?,?,?,?,?,?,?)",
                         (compte_id, "Ma voiture", "", "", "", None, maintenant())).lastrowid
        db.execute("UPDATE pleins SET vehicule_id=? WHERE compte_id=? AND vehicule_id IS NULL", (vid, compte_id))
        db.execute("UPDATE entretiens SET vehicule_id=? WHERE compte_id=? AND vehicule_id IS NULL", (vid, compte_id))
    if not one("SELECT 1 AS x FROM types_entretien WHERE compte_id=?", (compte_id,)):
        for nom in ("Entretien", "Changement d'huile", "Pneus", "Freins", "Révision", "Contrôle technique"):
            db.execute("INSERT OR IGNORE INTO types_entretien (compte_id,nom) VALUES (?,?)", (compte_id, nom))
    db.commit()


# ------------------------------------------------------------------ réglage du compte
def carburant_du_compte(compte_id: int) -> str:
    """Carburant présélectionné à la saisie : réglage du compte, sinon l'ancien réglage du site."""
    v = get_setting(f"carburant:{compte_id}") or get_setting("app_carburant", "E10")
    return v if v in CARBURANTS else "E10"


def regler_carburant(compte_id: int, carburant: str) -> None:
    set_setting(f"carburant:{compte_id}", carburant)


# ------------------------------------------------------------------ véhicules, types
def vehicules(compte_id: int) -> list[dict]:
    ensure_seed(compte_id)
    return rows("SELECT * FROM vehicules WHERE compte_id=? ORDER BY id ASC", (compte_id,))


def types_entretien(compte_id: int) -> list[dict]:
    ensure_seed(compte_id)
    return rows("SELECT * FROM types_entretien WHERE compte_id=? ORDER BY nom ASC", (compte_id,))


# ------------------------------------------------------------------ pleins
def pleins(compte_id: int, vehicule_id=None) -> list[dict]:
    ensure_seed(compte_id)
    if vehicule_id:
        return rows("SELECT * FROM pleins WHERE compte_id=? AND vehicule_id=? ORDER BY date ASC, id ASC",
                    (compte_id, vehicule_id))
    return rows("SELECT * FROM pleins WHERE compte_id=? ORDER BY date ASC, id ASC", (compte_id,))


def vehicule_du_compte(compte_id: int, vehicule_id) -> int | None:
    """Ce véhicule s'il est bien à ce compte, sinon le premier du compte."""
    v = one("SELECT id FROM vehicules WHERE compte_id=? ORDER BY id = ? DESC, id ASC LIMIT 1", (compte_id, vehicule_id))
    return v["id"] if v else None


def ajouter_plein(compte_id: int, p: dict) -> int:
    pid = nouvel_id("pleins")
    db = get_db()
    db.execute(
        "INSERT INTO pleins (id,compte_id,date,type,kmDepart,kmTotal,estimPlein,estimRestante,"
        "total,litres,prixL,station,vehicule_id,estPlein) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (pid, compte_id, p.get("date"), p.get("type"), p.get("kmDepart"), p.get("kmTotal"),
         p.get("estimPlein"), p.get("estimRestante"), p.get("total", 0), p.get("litres", 0),
         p.get("prixL", 0), p.get("station", ""), vehicule_du_compte(compte_id, p.get("vehicule_id")),
         1 if p.get("estPlein", 1) else 0))
    db.commit()
    return pid


def completer_plein(compte_id: int, plein_id, km_total, autonomie_restante) -> None:
    """Phase 2 : le kilométrage atteint et l'autonomie que la voiture affichait encore."""
    db = get_db()
    db.execute("UPDATE pleins SET kmTotal=?, estimRestante=? WHERE id=? AND compte_id=?",
               (km_total, autonomie_restante, plein_id, compte_id))
    db.commit()


# Les mêmes calculs que l'écran (app/static/js/app.js) : garder les deux d'accord.
def km_parcourus(p: dict):
    if p["kmTotal"] is None or p["kmDepart"] is None:
        return None
    return p["kmTotal"] - p["kmDepart"]


def consommation(p: dict):
    """Litres aux 100 km, seulement pour un vrai plein (un ajout fausserait le calcul)."""
    km = km_parcourus(p)
    return p["litres"] / km * 100 if p["estPlein"] != 0 and (p["litres"] or 0) > 0 and km and km > 0 else None


def cout_100(p: dict):
    km = km_parcourus(p)
    return p["total"] / km * 100 if p["estPlein"] != 0 and p["total"] and km and km > 0 else None


def precision_odb(p: dict):
    """Autonomie réelle (km parcourus et km restants) sur autonomie annoncée ; 1 = exact."""
    km = km_parcourus(p)
    if p["estimRestante"] is None or not p["estimPlein"] or not p["kmDepart"] or not km or km <= 0:
        return None
    return (km + p["estimRestante"]) / p["estimPlein"]


def statistiques(liste: list[dict]) -> dict:
    def moyenne(vals, chiffres):
        vals = [v for v in vals if v is not None]
        return round(sum(vals) / len(vals), chiffres) if vals else None

    depense = sum(p["total"] or 0 for p in liste)
    km = sum(k for k in (km_parcourus(p) for p in liste) if k is not None)
    mois = 0
    if liste:
        debut, fin = min(p["date"] for p in liste), max(p["date"] for p in liste)
        mois = (int(fin[:4]) - int(debut[:4])) * 12 + int(fin[5:7]) - int(debut[5:7]) + 1
    precisions = [v for v in map(precision_odb, liste) if v and 0 < v < 3]
    return {
        "pleins": sum(p["estPlein"] != 0 for p in liste), "ajouts": sum(p["estPlein"] == 0 for p in liste),
        "en_attente": sum(p["kmTotal"] is None for p in liste),
        "depense_totale_eur": round(depense, 2),
        "litres_total": round(sum(p["litres"] or 0 for p in liste), 2),
        "km_parcourus": km,
        "prix_moyen_eur_par_litre": moyenne([p["prixL"] for p in liste if (p["prixL"] or 0) > 0], 3),
        "consommation_moyenne_l_100km": moyenne(map(consommation, liste), 1),
        "cout_moyen_eur_100km": moyenne(map(cout_100, liste), 2),
        "depense_par_mois_eur": round(depense / mois, 2) if mois else None,
        "km_par_mois": round(km / mois) if mois and km else None,
        "precision_odb_pourcent": round(sum(precisions) / len(precisions) * 100) if precisions else None,
    }


# ------------------------------------------------------------------ entretiens
def entretiens(compte_id: int, vehicule_id=None, ordre: str = "DESC") -> list[dict]:
    ordre = "ASC" if ordre == "ASC" else "DESC"
    q = "SELECT * FROM entretiens WHERE compte_id=?" + (" AND vehicule_id=?" if vehicule_id else "")
    liste = rows(f"{q} ORDER BY date {ordre}, id {ordre}",
                 (compte_id, vehicule_id) if vehicule_id else (compte_id,))
    for e in liste:
        e["fichiers"] = rows("SELECT id, filename, original_name, mimetype FROM entretien_fichiers "
                             "WHERE entretien_id=?", (e["id"],))
    return liste


def ajouter_entretien(compte_id: int, e: dict) -> int:
    eid = nouvel_id("entretiens")
    db = get_db()
    db.execute("INSERT INTO entretiens (id,compte_id,vehicule_id,date,km,categorie,commentaire,cout,created_at) "
               "VALUES (?,?,?,?,?,?,?,?,?)",
               (eid, compte_id, vehicule_du_compte(compte_id, e.get("vehicule_id")), e["date"], e.get("km"),
                e.get("categorie", ""), e.get("commentaire", ""), e.get("cout", 0), maintenant()))
    db.commit()
    return eid


# ------------------------------------------------------------------ stations et prix (API de l'État)
def prix_valide(v):
    try:
        v = float(v)
        return round(v * 1000) / 1000 if 0.5 < v < 5 else None
    except (TypeError, ValueError):
        return None


def prix_de(s: dict) -> dict:
    return {cle: v for cle, champ in PRIX_GOUV if (v := prix_valide(s.get(champ))) is not None}


def demander_gouv(where: str, limite: int = 100) -> list[dict]:
    import requests
    r = requests.get(GOV_URL, params={"limit": limite, "where": where},
                     headers={"Accept": "application/json"}, timeout=12)
    r.raise_for_status()
    return r.json().get("results") or []


def distance_km(lat1, lng1, lat2, lng2) -> float:
    d_lat, d_lng = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = (math.sin(d_lat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lng / 2) ** 2)
    return 6371.0 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def station_gouv(s: dict, lat, lng) -> dict:
    geo = s.get("geom") or {}
    s_lat = geo.get("lat") if geo else (int(s["latitude"]) / 100000 if s.get("latitude") else None)
    s_lng = geo.get("lon") if geo else (int(s["longitude"]) / 100000 if s.get("longitude") else None)
    dist = round(distance_km(lat, lng, s_lat, s_lng) * 10) / 10 if s_lat and s_lng and lat and lng else None
    enseignes = s.get("enseignes")
    nom = (enseignes[0] if isinstance(enseignes, list) and enseignes else enseignes) or s.get("brand") \
        or f"Station {s.get('ville', '')}".strip()
    adresse = ", ".join(x for x in [s.get("adresse"), s.get("cp"), s.get("ville")] if x)
    return {"id": str(s.get("id")), "nom": nom, "adresse": adresse, "ville": s.get("ville", ""),
            "lat": s_lat, "lng": s_lng, "dist": dist, "prix": prix_de(s), "maj": "N/A",
            "services": [], "source": "gouv"}


def stations_de(lieu: str) -> list[dict]:
    """Stations d'un code postal ou d'une ville. Le texte est réduit à des lettres et des chiffres
    avant d'entrer dans la question posée à l'API."""
    lieu = re.sub(r"[^\w' -]", "", lieu or "", flags=re.UNICODE).strip()
    if re.fullmatch(r"\d{5}", lieu):
        where = f"cp='{lieu}'"
    else:
        where = 'search(ville,"' + lieu + '")'
    return [station_gouv(s, None, None) for s in demander_gouv(where)]


def favoris(compte_id: int) -> list[dict]:
    liste = rows("SELECT * FROM favoris WHERE compte_id=?", (compte_id,))
    for f in liste:
        f["prix"] = json.loads(f.get("prix_json") or "{}")
    return liste


def rafraichir_favoris(compte_id: int) -> list[dict]:
    """Reprend les prix du jour des favoris ; l'API en panne, les derniers prix connus restent."""
    ids = [str(f["id"]) for f in favoris(compte_id) if str(f["id"]).isdigit()]
    if ids:
        try:
            db = get_db()
            for s in demander_gouv(f"id IN ({','.join(ids)})"):
                db.execute("UPDATE favoris SET prix_json=? WHERE id=? AND compte_id=?",
                           (json.dumps(prix_de(s)), str(s.get("id")), compte_id))
            db.commit()
        except Exception as exc:  # noqa: BLE001
            current_app.logger.warning("Prix des favoris : %s", exc)
    return favoris(compte_id)
