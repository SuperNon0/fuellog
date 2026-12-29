"""FuelLog : le métier, sans rien du web.

Tout ce que partagent les écrans (app/routes.py), Claude (app/outils.py) et
« Mes données » (app/donnees.py) : lire et écrire les véhicules, les pleins, les
entretiens d'un compte (les stations et leurs prix : app/stations.py). Chaque fonction reçoit l'identifiant du
compte : les données d'une personne ne se mélangent jamais avec celles d'une autre.
"""
from __future__ import annotations

import math
import os
import time

from datetime import date

from flask import current_app

from panel.db import get_db
from panel.settings import get_setting, set_setting

CARBURANTS = ("E10", "SP95", "SP98", "Diesel", "E85")
CARBURANTS_PLEIN = ("SP95", "SP98", "Diesel", "E85")   # à la saisie, SP95 et E10 sont le même choix
# Factures acceptées : type du fichier → extension posée par FuelLog (jamais celle reçue).
EXTENSIONS = {"image/jpeg": ".jpg", "image/png": ".png", "application/pdf": ".pdf"}


KM_MAX = 3_000_000


class Refus(ValueError):
    """Une valeur refusée : le message est une phrase à montrer telle quelle (400 sur /api/)."""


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


# ------------------------------------------------------------------ valeurs reçues d'un formulaire
def nombre(v, nom: str, maxi: float, entier: bool = False):
    """Un nombre entre 0 et maxi, ou None si le champ est vide."""
    if v is None or v == "":
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        n = math.nan
    if isinstance(v, bool) or not 0 <= n <= maxi or (entier and n != int(n)):     # nan échoue aussi
        raise Refus(f"{nom} : un nombre{' entier' if entier else ''} entre 0 et {f'{maxi:,}'.replace(',', ' ')}.")
    return int(n) if entier or n == int(n) else n


def jour(v) -> str:
    try:
        return date.fromisoformat(str(v or "")[:10]).isoformat()
    except ValueError:
        raise Refus("Renseigne la date.") from None


def texte(v, nom: str, maxi: int = 200) -> str:
    v = str(v or "").strip()
    if len(v) > maxi:
        raise Refus(f"{nom} : {maxi} signes au plus.")
    return v


def numero_station(v) -> str | None:
    """Le numéro officiel d'une station, ou None."""
    v = str(v or "")
    return v if v.isascii() and v.isdigit() and len(v) <= 12 else None


def prix_complet(p: dict) -> None:
    """Total, litres, prix au litre : avec deux des trois, le troisième se calcule."""
    total, litres, prix = p["total"], p["litres"], p["prixL"]
    if total and litres and not prix:
        p["prixL"] = round(total / litres, 3)
    elif total and prix and not litres:
        p["litres"] = round(total / prix, 2)
    elif litres and prix and not total:
        p["total"] = round(litres * prix, 2)


def plein_valide(p: dict) -> dict:
    """Les valeurs d'un plein, vérifiées ; les mêmes règles pour ajouter et pour modifier."""
    propre = {
        "date": jour(p.get("date")), "type": texte(p.get("type"), "Carburant", 20),
        "kmDepart": nombre(p.get("kmDepart"), "Km de départ", KM_MAX, entier=True),
        "kmTotal": nombre(p.get("kmTotal"), "Km total", KM_MAX, entier=True),
        "estimPlein": nombre(p.get("estimPlein"), "Autonomie annoncée", 5000),
        "estimRestante": nombre(p.get("estimRestante"), "Autonomie restante", 5000),
        "total": nombre(p.get("total"), "Prix total", 5000) or 0, "litres": nombre(p.get("litres"), "Litres", 1000) or 0,
        "prixL": nombre(p.get("prixL"), "Prix au litre", 20) or 0, "station": texte(p.get("station"), "Station"),
        "station_id": numero_station(p.get("station_id")), "estPlein": 1 if p.get("estPlein", 1) else 0}
    prix_complet(propre)
    if not propre["type"]:
        raise Refus("Choisis un carburant.")
    if propre["kmTotal"] is not None and propre["kmTotal"] <= (propre["kmDepart"] or 0):
        raise Refus("Le km total doit dépasser le km de départ.")
    return propre


def entretien_valide(e: dict) -> dict:
    return {"date": jour(e.get("date")), "km": nombre(e.get("km"), "Kilométrage", KM_MAX, entier=True),
            "categorie": texte(e.get("categorie"), "Catégorie", 100),
            "commentaire": texte(e.get("commentaire"), "Commentaire", 5000),
            "cout": nombre(e.get("cout"), "Coût", 1_000_000) or 0}


def vehicule_valide(v: dict) -> dict:
    propre = {"nom": texte(v.get("nom"), "Nom", 80), "marque": texte(v.get("marque"), "Marque", 80),
              "modele": texte(v.get("modele"), "Modèle", 80),
              "immatriculation": texte(v.get("immatriculation"), "Immatriculation", 20),
              "annee": nombre(v.get("annee"), "Année", 2100, entier=True)}
    if not propre["nom"]:
        raise Refus("Donne un nom au véhicule.")
    return propre


# ------------------------------------------------------------------ pleins
# Deux pleins le même jour : celui qui part du plus petit kilométrage d'abord, quel que soit l'ordre de saisie.
ORDRE_PLEINS = "ORDER BY date ASC, COALESCE(kmDepart, 0) ASC, id ASC"


def pleins(compte_id: int, vehicule_id=None) -> list[dict]:
    ensure_seed(compte_id)
    if vehicule_id:
        return rows(f"SELECT * FROM pleins WHERE compte_id=? AND vehicule_id=? {ORDRE_PLEINS}", (compte_id, vehicule_id))
    return rows(f"SELECT * FROM pleins WHERE compte_id=? {ORDRE_PLEINS}", (compte_id,))


def vehicule_du_compte(compte_id: int, vehicule_id) -> int | None:
    """Ce véhicule s'il est bien à ce compte, sinon le premier du compte."""
    v = one("SELECT id FROM vehicules WHERE compte_id=? ORDER BY id = ? DESC, id ASC LIMIT 1", (compte_id, vehicule_id))
    return v["id"] if v else None


def ajouter_plein(compte_id: int, p: dict, valider: bool = True) -> int:
    """valider=False : l'appelant a d'autres lignes à écrire dans la même opération."""
    pid = nouvel_id("pleins")
    db = get_db()
    db.execute(
        "INSERT INTO pleins (id,compte_id,date,type,kmDepart,kmTotal,estimPlein,estimRestante,"
        "total,litres,prixL,station,vehicule_id,estPlein,station_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (pid, compte_id, p.get("date"), p.get("type"), p.get("kmDepart"), p.get("kmTotal"),
         p.get("estimPlein"), p.get("estimRestante"), p.get("total", 0), p.get("litres", 0),
         p.get("prixL", 0), p.get("station", ""), vehicule_du_compte(compte_id, p.get("vehicule_id")),
         1 if p.get("estPlein", 1) else 0, p.get("station_id")))
    if valider:
        db.commit()
    return pid


def dernier_km(compte_id: int, vehicule_id) -> int | None:
    """Le plus grand kilométrage connu du véhicule."""
    r = one("SELECT MAX(MAX(COALESCE(kmDepart, 0), COALESCE(kmTotal, 0))) AS km FROM pleins "
            "WHERE compte_id=? AND vehicule_id IS ?", (compte_id, vehicule_id))
    return r["km"] or None


def plein_a_la_pompe(compte_id: int, p: dict, compteur=None, autonomie_restante=None, cle: str | None = None) -> dict:
    """Une seule saisie à la pompe : le compteur ferme le plein d'avant et ouvre le nouveau, ensemble ou pas du tout.

    p : les valeurs de plein_valide, avec vehicule_id. cle : tirée par l'appareil, elle évite qu'une saisie
    renvoyée après une coupure de réseau compte deux fois."""
    db = get_db()
    cle = texte(cle, "Clé", 64)
    if cle and (deja := one("SELECT plein_id FROM envois WHERE compte_id=? AND cle=?", (compte_id, cle))):
        return {"id": deja["plein_id"], "ferme": None, "deja": True}
    vid = vehicule_du_compte(compte_id, p.get("vehicule_id"))
    km = nombre(compteur, "Compteur", KM_MAX, entier=True)
    reste = nombre(autonomie_restante, "Autonomie restante", 5000)
    attente = one("SELECT * FROM pleins WHERE compte_id=? AND vehicule_id IS ? AND kmTotal IS NULL AND date <= ? "
                  "ORDER BY date DESC, COALESCE(kmDepart, 0) DESC, id DESC LIMIT 1", (compte_id, vid, p["date"]))
    connu = dernier_km(compte_id, vid)
    if km is None:
        km_depart = connu
    else:
        if attente and km <= (attente["kmDepart"] or 0):
            raise Refus(f"Le compteur doit dépasser {attente['kmDepart']} km, celui du plein d'avant.")
        km_depart = km
    if km_depart is None:
        raise Refus("Renseigne le compteur : c'est le premier plein de ce véhicule.")
    try:
        if km is not None and attente:
            db.execute("UPDATE pleins SET kmTotal=?, estimRestante=? WHERE id=? AND compte_id=?",
                       (km, reste, attente["id"], compte_id))
        pid = ajouter_plein(compte_id, {**p, "vehicule_id": vid, "kmDepart": km_depart, "kmTotal": None,
                                        "estimRestante": None}, valider=False)
        if cle:
            db.execute("INSERT INTO envois (compte_id, cle, plein_id) VALUES (?,?,?)", (compte_id, cle, pid))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"id": pid, "ferme": attente["id"] if km is not None and attente else None, "deja": False}


def completer_plein(compte_id: int, plein_id, km_total, autonomie_restante) -> int:
    """Phase 2 : le kilométrage atteint et l'autonomie que la voiture affichait encore.

    Un plein saisi pendant que celui-ci attendait est parti du même kilométrage, faute de mieux : il
    repart maintenant du vrai, sinon les mêmes kilomètres compteraient deux fois. Rend leur nombre."""
    db = get_db()
    p = one("SELECT * FROM pleins WHERE id=? AND compte_id=?", (plein_id, compte_id))
    if p is None:
        raise Refus("Ce plein n'existe plus : recharge la page.")
    km = nombre(km_total, "Km total", KM_MAX, entier=True)
    if km is None or km <= (p["kmDepart"] or 0):
        raise Refus("Le km total doit dépasser le km de départ.")
    db.execute("UPDATE pleins SET kmTotal=?, estimRestante=? WHERE id=? AND compte_id=?",
               (km, nombre(autonomie_restante, "Autonomie restante", 5000), p["id"], compte_id))
    n = db.execute("UPDATE pleins SET kmDepart=? WHERE compte_id=? AND vehicule_id IS ? AND kmDepart=? AND id<>? "
                   "AND (date > ? OR (date = ? AND id > ?)) AND (kmTotal IS NULL OR kmTotal > ?)",
                   (km, compte_id, p["vehicule_id"], p["kmDepart"], p["id"], p["date"], p["date"], p["id"], km)).rowcount
    db.commit()
    return n


# Les mêmes calculs que l'écran (app/static/js/app.js) : garder les deux d'accord.
def km_parcourus(p: dict):
    if p["kmTotal"] is None or p["kmDepart"] is None:
        return None
    return p["kmTotal"] - p["kmDepart"]


ECART_KM = 5       # entre deux saisies : au-delà, il manque un plein et le calcul serait faux


def trajets(liste: list[dict]) -> dict:
    """La vraie consommation, de plein à plein : {id du plein: {km, litres, total, conso, cout}}.

    Entre deux pleins complets, ce qu'on a remis (les ajouts compris, et le plein qui remplit) est
    exactement ce que la voiture a bu. Le résultat est rangé sur le plein qui ferme le trajet. Pas de
    résultat s'il manque des litres, un kilométrage ou un plein. `liste` : dans l'ordre d'ORDRE_PLEINS."""
    sortie, en_cours = {}, {}
    for p in liste:
        t, litres = en_cours.get(p["vehicule_id"]), p["litres"] or 0
        if t:
            suite = p["kmDepart"] is not None and t["fin"] is not None and abs(p["kmDepart"] - t["fin"]) <= ECART_KM
            t["ok"] = t["ok"] and suite and litres > 0
            t["litres"] += litres
            t["total"] += p["total"] or 0
        if p["estPlein"] != 0:
            km = p["kmDepart"] - t["debut"] if t and t["ok"] else 0
            if km > 0:
                sortie[p["id"]] = {"km": km, "litres": t["litres"], "total": t["total"], "conso": t["litres"] / km * 100,
                                   "cout": t["total"] / km * 100 if t["total"] else None}
            en_cours[p["vehicule_id"]] = {"debut": p["kmDepart"], "ok": p["kmDepart"] is not None, "litres": 0, "total": 0,
                                          "fin": p["kmTotal"]}
        elif t:
            t["fin"] = p["kmTotal"]
    return sortie


def precision_odb(p: dict):
    """Autonomie réelle (km parcourus et km restants) sur autonomie annoncée ; 1 = exact."""
    km = km_parcourus(p)
    if p["estimRestante"] is None or not p["estimPlein"] or not p["kmDepart"] or not km or km <= 0:
        return None
    return (km + p["estimRestante"]) / p["estimPlein"]


def statistiques(liste: list[dict], tous: list[dict] | None = None) -> dict:
    """tous : tous les pleins, quand `liste` n'est qu'une période (un trajet peut commencer avant elle)."""
    def moyenne(vals, chiffres):
        vals = [v for v in vals if v is not None]
        return round(sum(vals) / len(vals), chiffres) if vals else None

    depense = sum(p["total"] or 0 for p in liste)
    km = sum(k for k in (km_parcourus(p) for p in liste) if k is not None)
    mois = 0
    if liste:
        debut, fin = min(p["date"] for p in liste), max(p["date"] for p in liste)
        mois = (int(fin[:4]) - int(debut[:4])) * 12 + int(fin[5:7]) - int(debut[5:7]) + 1
    faits = trajets(liste if tous is None else tous)
    faits = [faits[p["id"]] for p in liste if p["id"] in faits]
    km_mesures = sum(t["km"] for t in faits)
    precisions = [v for v in map(precision_odb, liste) if v and 0 < v < 3]
    return {
        "pleins": sum(p["estPlein"] != 0 for p in liste), "ajouts": sum(p["estPlein"] == 0 for p in liste),
        "en_attente": sum(p["kmTotal"] is None for p in liste),
        "depense_totale_eur": round(depense, 2),
        "litres_total": round(sum(p["litres"] or 0 for p in liste), 2),
        "km_parcourus": km,
        "prix_moyen_eur_par_litre": moyenne([p["prixL"] for p in liste if (p["prixL"] or 0) > 0], 3),
        "consommation_moyenne_l_100km": round(sum(t["litres"] for t in faits) / km_mesures * 100, 1) if faits else None,
        "cout_moyen_eur_100km": round(sum(t["total"] for t in faits) / km_mesures * 100, 2) if faits else None,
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
    fichiers: dict[int, list[dict]] = {}
    for f in rows("SELECT f.id, f.filename, f.original_name, f.mimetype, f.entretien_id FROM entretien_fichiers f "
                  "JOIN entretiens e ON e.id = f.entretien_id WHERE e.compte_id=? ORDER BY f.id", (compte_id,)):
        fichiers.setdefault(f.pop("entretien_id"), []).append(f)
    for e in liste:
        e["fichiers"] = fichiers.get(e["id"], [])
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
