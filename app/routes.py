"""FuelLog : écrans et API métier.

- Identité : panel.comptes (le kit de la Passerelle, compte retrouvé par e-mail).
  `compte_requis` sur chaque page et chaque API.
- Base et calculs : app/metier.py, stations : app/stations.py, partagés avec Claude (app/outils.py).
- Une valeur refusée est un `Refus` : sa phrase part telle quelle, en 400.
- Pages : fuellog.html (tous les écrans, un par ancre) et parametres.html (page commune).
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import time
import uuid

import requests
from flask import (Blueprint, Response, abort, current_app, jsonify, render_template,
                   request, send_from_directory, url_for)

from panel.comptes import compte_courant, compte_requis
from panel.db import get_db, sauvegarder

from . import donnees, metier, noms_stations, rappels
from . import stations as prix
from .metier import CARBURANTS, EXTENSIONS, Refus, ensure_seed, one, rows, uploads_dir

bp = Blueprint("app", __name__, static_folder="static",
               static_url_path="/app-static", template_folder="templates")

# Les API sont réservées aux personnes connectées par la passerelle (compte actif).
api_login_required = compte_requis


def cid() -> int:
    return compte_courant()["id"]


def corps() -> dict:
    d = request.get_json(silent=True)
    return d if isinstance(d, dict) else {}


@bp.app_errorhandler(Refus)
def refus(e):
    return jsonify({"error": str(e)}), 400


# ─────────────────────────── pages ──────────────────────────────────────────
def contexte_page() -> dict:
    """Ce que les scripts des deux pages ont besoin de savoir."""
    return {"compte": cid(), "carburant": metier.carburant_du_compte(cid()), "carburants": CARBURANTS,
            "admin": compte_courant()["admin"]}


@bp.route("/")
@compte_requis
def dashboard():
    """L'écran part avec ses données : rien à attendre au démarrage. Les graphiques et la carte
    (deux gros scripts) ne sont chargés que par les écrans qui s'en servent."""
    moi = cid()
    vendor = {n: url_for("app.static", filename=f"vendor/{f}") for n, f in
              (("chart", "chart.umd.js"), ("leaflet", "leaflet.js"), ("leaflet_css", "leaflet.css"))}
    depart = {"vehicules": metier.vehicules(moi), "types": metier.types_entretien(moi),
              "favoris": prix.favoris(moi), "pleins": metier.pleins(moi), "rappels": rappels.liste(moi)}
    return render_template("fuellog.html", contexte={**contexte_page(), "vendor": vendor, "depart": depart})


@bp.route("/parametres")
@compte_requis
def parametres():
    ensure_seed(cid())
    return render_template("parametres.html", contexte=contexte_page())


@bp.route("/uploads/<path:filename>")
@compte_requis
def uploads(filename):
    # Seulement les factures des entretiens du compte.
    if not one("SELECT ef.id FROM entretien_fichiers ef JOIN entretiens e ON e.id = ef.entretien_id "
               "WHERE ef.filename = ? AND e.compte_id = ?", (filename, cid())):
        abort(404)
    dossier, nom = uploads_dir(), filename
    if request.args.get("mini") and (mini := _miniature(filename)):
        dossier, nom = os.path.split(mini)
    r = send_from_directory(dossier, nom)
    # Un nom ne resert jamais : le navigateur de la personne garde sa facture, personne d'autre.
    r.headers["Cache-Control"] = "private, max-age=31536000, immutable"
    return r


def _dossier_mini() -> str:
    return os.path.join(os.path.dirname(uploads_dir()), "cache", "mini")


def _miniature(filename: str) -> str | None:
    """Petite image d'une facture en photo, faite une fois. None : on montre l'original."""
    from PIL import Image, ImageOps
    source, cible = os.path.join(uploads_dir(), filename), os.path.join(_dossier_mini(), filename + ".jpg")
    if os.path.isfile(cible):
        return cible
    try:
        os.makedirs(_dossier_mini(), exist_ok=True)
        with Image.open(source) as photo:
            photo.draft("RGB", (256, 256))
            photo = ImageOps.exif_transpose(photo).convert("RGB")
        photo.thumbnail((256, 256))
        provisoire = f"{cible}.{uuid.uuid4().hex[:8]}"
        photo.save(provisoire, "JPEG", quality=80)
        os.replace(provisoire, cible)
        return cible
    except Exception:  # noqa: BLE001 : photo abîmée ou format inconnu
        return None


def _effacer_fichier(filename: str) -> None:
    for chemin in (os.path.join(uploads_dir(), filename), os.path.join(_dossier_mini(), filename + ".jpg")):
        try:
            os.unlink(chemin)
        except OSError:
            pass


# ─────────────────────────── réglages ───────────────────────────────────────
@bp.route("/api/reglages", methods=["GET"])
@compte_requis
def reglages_lire():
    return jsonify({"carburant": metier.carburant_du_compte(cid())})


@bp.route("/api/reglages", methods=["PUT"])
@compte_requis
def reglages_enregistrer():
    carb = str(corps().get("carburant") or "")
    if carb not in CARBURANTS:
        return jsonify({"error": "Carburant inconnu."}), 400
    metier.regler_carburant(cid(), carb)
    return jsonify({"ok": True, "carburant": carb})


# ─────────────────────────── PLEINS ─────────────────────────────────────────
@bp.route("/api/pleins")
@api_login_required
def pleins_list():
    return jsonify(metier.pleins(cid(), request.args.get("vehicule")))


@bp.route("/api/pleins", methods=["POST"])
@api_login_required
def pleins_add():
    p = corps()
    return jsonify({"id": metier.ajouter_plein(cid(), {**metier.plein_valide(p), "vehicule_id": p.get("vehicule_id")})})


@bp.route("/api/pleins/pompe", methods=["POST"])
@api_login_required
def pleins_pompe():
    """Une seule saisie : ferme le plein d'avant et ouvre le nouveau (metier.plein_a_la_pompe)."""
    p = corps()
    return jsonify(metier.plein_a_la_pompe(cid(), {**metier.plein_valide(p), "vehicule_id": p.get("vehicule_id")},
                                           p.get("compteur"), p.get("autonomieRestante"), p.get("cle")))


@bp.route("/api/pleins/<pid>", methods=["PATCH"])
@api_login_required
def pleins_phase2(pid):
    p = corps()
    return jsonify({"ok": True, "suivants": metier.completer_plein(cid(), pid, p.get("kmTotal"), p.get("estimRestante"))})


@bp.route("/api/pleins/<pid>", methods=["PUT"])
@api_login_required
def pleins_update(pid):
    recu = corps()
    p = metier.plein_valide(recu)
    if "station_id" not in recu:       # le nom changé à la main n'est plus forcément celui de la même station
        p.pop("station_id")
    db = get_db()
    fait = db.execute(f"UPDATE pleins SET {', '.join(f'{c}=:{c}' for c in p)} WHERE id=:id AND compte_id=:moi",
                      {**p, "id": pid, "moi": cid()}).rowcount
    db.commit()
    return _fait(fait, "Ce plein n'existe plus : recharge la page.")


def _fait(lignes: int, absent: str):
    """Une modification qui n'a rien trouvé à modifier se dit : jamais « Enregistré » pour rien."""
    return jsonify({"ok": True}) if lignes else (jsonify({"error": absent}), 404)


@bp.route("/api/pleins/<pid>", methods=["DELETE"])
@api_login_required
def pleins_delete(pid):
    db = get_db()
    db.execute("DELETE FROM pleins WHERE id=? AND compte_id=?", (pid, cid()))
    db.commit()
    return jsonify({"ok": True})


@bp.route("/api/pleins", methods=["DELETE"])
@api_login_required
def pleins_delete_all():
    sauvegarder("avant-effacement")
    db = get_db()
    veh = request.args.get("vehicule")
    if veh:
        db.execute("DELETE FROM pleins WHERE compte_id=? AND vehicule_id=?", (cid(), veh))
    else:
        db.execute("DELETE FROM pleins WHERE compte_id=?", (cid(),))
    db.commit()
    return jsonify({"ok": True})


# ─────────────────────────── VEHICULES ──────────────────────────────────────
@bp.route("/api/vehicules")
@api_login_required
def veh_list():
    return jsonify(metier.vehicules(cid()))


@bp.route("/api/vehicules", methods=["POST"])
@api_login_required
def veh_add():
    v = metier.vehicule_valide(corps())
    db = get_db()
    vid = db.execute("INSERT INTO vehicules (compte_id,nom,marque,modele,immatriculation,annee,created_at) "
                     "VALUES (:moi,:nom,:marque,:modele,:immatriculation,:annee,:le)",
                     {**v, "moi": cid(), "le": metier.maintenant()}).lastrowid
    db.commit()
    return jsonify({"id": vid})


@bp.route("/api/vehicules/<vid>", methods=["PUT"])
@api_login_required
def veh_update(vid):
    v = metier.vehicule_valide(corps())
    db = get_db()
    fait = db.execute("UPDATE vehicules SET nom=:nom, marque=:marque, modele=:modele, immatriculation=:immatriculation, "
                      "annee=:annee WHERE id=:id AND compte_id=:moi", {**v, "id": vid, "moi": cid()}).rowcount
    db.commit()
    return _fait(fait, "Ce véhicule n'existe plus : recharge la page.")


@bp.route("/api/vehicules/<vid>", methods=["DELETE"])
@api_login_required
def veh_delete(vid):
    if not one("SELECT id FROM vehicules WHERE id=? AND compte_id=?", (vid, cid())):
        return jsonify({"error": "Ce véhicule n'existe plus : recharge la page."}), 404
    autre = one("SELECT id FROM vehicules WHERE compte_id=? AND id!=? ORDER BY id ASC LIMIT 1", (cid(), vid))
    if autre is None:
        return jsonify({"error": "Impossible de supprimer le dernier véhicule."}), 400
    sauvegarder("avant-effacement")
    db = get_db()
    db.execute("UPDATE pleins SET vehicule_id=? WHERE compte_id=? AND vehicule_id=?", (autre["id"], cid(), vid))
    db.execute("UPDATE entretiens SET vehicule_id=? WHERE compte_id=? AND vehicule_id=?", (autre["id"], cid(), vid))
    for table in ("rappels", "pneus"):
        db.execute(f"UPDATE {table} SET vehicule_id=? WHERE compte_id=? AND vehicule_id=?", (autre["id"], cid(), vid))
    db.execute("DELETE FROM vehicules WHERE id=? AND compte_id=?", (vid, cid()))
    db.commit()
    return jsonify({"ok": True, "reassignedTo": autre["id"]})


# ─────────────────────────── TYPES D'ENTRETIEN ──────────────────────────────
@bp.route("/api/types")
@api_login_required
def types_list():
    return jsonify(metier.types_entretien(cid()))


@bp.route("/api/types", methods=["POST"])
@api_login_required
def types_add():
    nom = metier.texte(corps().get("nom"), "Type", 100)
    if not nom:
        raise Refus("Écris le nom du type.")
    db = get_db()
    try:
        tid = db.execute("INSERT INTO types_entretien (compte_id,nom) VALUES (?,?)", (cid(), nom)).lastrowid
        db.commit()
    except sqlite3.IntegrityError:
        return jsonify({"error": "Ce type existe déjà."}), 409
    return jsonify({"id": tid})


@bp.route("/api/types/<tid>", methods=["DELETE"])
@api_login_required
def types_delete(tid):
    db = get_db()
    db.execute("DELETE FROM types_entretien WHERE id=? AND compte_id=?", (tid, cid()))
    db.commit()
    return jsonify({"ok": True})


# ─────────────────────────── ENTRETIENS ─────────────────────────────────────
@bp.route("/api/entretiens")
@api_login_required
def ent_list():
    return jsonify(metier.entretiens(cid(), request.args.get("vehicule")))


@bp.route("/api/entretiens", methods=["POST"])
@api_login_required
def ent_add():
    e = corps()
    return jsonify({"id": metier.ajouter_entretien(cid(), {**metier.entretien_valide(e),
                                                           "vehicule_id": e.get("vehicule_id")})})


@bp.route("/api/entretiens/<eid>", methods=["PUT"])
@api_login_required
def ent_update(eid):
    e = metier.entretien_valide(corps())
    db = get_db()
    fait = db.execute("UPDATE entretiens SET date=:date, km=:km, categorie=:categorie, commentaire=:commentaire, cout=:cout "
                      "WHERE id=:id AND compte_id=:moi", {**e, "id": eid, "moi": cid()}).rowcount
    db.commit()
    return _fait(fait, "Cet entretien n'existe plus : recharge la page.")


@bp.route("/api/entretiens/<eid>", methods=["DELETE"])
@api_login_required
def ent_delete(eid):
    db = get_db()
    if one("SELECT id FROM entretiens WHERE id=? AND compte_id=?", (eid, cid())):
        fichiers = rows("SELECT filename FROM entretien_fichiers WHERE entretien_id=?", (eid,))
        db.execute("DELETE FROM entretien_fichiers WHERE entretien_id=?", (eid,))
        db.execute("DELETE FROM entretiens WHERE id=? AND compte_id=?", (eid, cid()))
        db.commit()
        for f in fichiers:                 # après la base : un échec laisse un fichier de trop, jamais une facture perdue
            _effacer_fichier(f["filename"])
    return jsonify({"ok": True})


@bp.route("/api/entretiens/<eid>/fichiers", methods=["POST"])
@api_login_required
def ent_upload(eid):
    if not one("SELECT id FROM entretiens WHERE id=? AND compte_id=?", (eid, cid())):
        return jsonify({"error": "entretien introuvable"}), 404
    db = get_db()
    count, refuses = 0, []
    for f in request.files.getlist("fichiers"):
        if f.mimetype not in EXTENSIONS:
            refuses.append(f.filename or "sans nom")
            continue
        safe = f"{int(time.time()*1000)}-{uuid.uuid4().hex[:8]}{EXTENSIONS[f.mimetype]}"
        f.save(os.path.join(uploads_dir(), safe))
        db.execute("INSERT INTO entretien_fichiers (entretien_id,filename,original_name,mimetype) VALUES (?,?,?,?)",
                   (eid, safe, f.filename, f.mimetype))
        count += 1
    db.commit()
    return jsonify({"ok": True, "count": count, "refuses": refuses})


@bp.route("/api/entretiens/fichiers/<fid>", methods=["DELETE"])
@api_login_required
def ent_file_delete(fid):
    # Vérifier l'appartenance via l'entretien du compte
    f = one("SELECT ef.filename FROM entretien_fichiers ef JOIN entretiens e ON e.id=ef.entretien_id "
            "WHERE ef.id=? AND e.compte_id=?", (fid, cid()))
    if f:
        get_db().execute("DELETE FROM entretien_fichiers WHERE id=?", (fid,))
        get_db().commit()
        _effacer_fichier(f["filename"])
    return jsonify({"ok": True})


@bp.route("/api/entretiens/export/pdf")
@api_login_required
def ent_export_pdf():
    veh = request.args.get("vehicule")
    vehicule = one("SELECT * FROM vehicules WHERE id=? AND compte_id=?", (veh, cid())) if veh else None
    from .carnet_pdf import carnet
    return Response(carnet(metier.entretiens(cid(), veh, "ASC"), vehicule, uploads_dir()), mimetype="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="carnet-entretien.pdf"'})


@bp.route("/api/dossier-vente/pdf")
@api_login_required
def dossier_vente_pdf():
    """Le dossier à montrer à un acheteur : kilométrage, consommation, entretiens. Jamais les dépenses de carburant."""
    v = one("SELECT * FROM vehicules WHERE id=? AND compte_id=?", (request.args.get("vehicule"), cid()))
    if v is None:
        raise Refus("Choisis un véhicule.")
    from .carnet_pdf import dossier_vente
    return Response(dossier_vente(v, metier.pleins(cid(), v["id"]), metier.entretiens(cid(), v["id"], "ASC"),
                                  rappels.pneus(cid(), v["id"]), uploads_dir(), request.args.get("factures") == "1"),
                    mimetype="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="dossier-de-vente.pdf"'})


# ─────────────────────────── RAPPELS ET PNEUS (app/rappels.py) ──────────────
@bp.route("/api/rappels")
@api_login_required
def rappels_liste():
    return jsonify(rappels.liste(cid()))


@bp.route("/api/rappels", methods=["POST"])
@api_login_required
def rappels_ajouter():
    r = corps()
    recus = r.get("rappels") if isinstance(r.get("rappels"), list) else [r]
    return jsonify({"ids": rappels.ajouter(cid(), r.get("vehicule_id"), [x for x in recus if isinstance(x, dict)])})


@bp.route("/api/rappels/<int:rid>", methods=["PUT"])
@api_login_required
def rappels_modifier(rid):
    return _fait(rappels.modifier(cid(), rid, corps()), "Ce rappel n'existe plus : recharge la page.")


@bp.route("/api/rappels/<int:rid>", methods=["DELETE"])
@api_login_required
def rappels_supprimer(rid):
    rappels.supprimer(cid(), rid)
    return jsonify({"ok": True})


@bp.route("/api/rappels/<int:rid>/fait", methods=["POST"])
@api_login_required
def rappels_fait(rid):
    r = corps()
    return jsonify(rappels.fait(cid(), rid, r.get("le"), r.get("km")))


@bp.route("/api/rappels/<int:rid>/fait", methods=["DELETE"])
@api_login_required
def rappels_pas_fait(rid):
    return _fait(rappels.pas_fait(cid(), rid, corps()), "Ce rappel n'existe plus : recharge la page.")


@bp.route("/api/pneus")
@api_login_required
def pneus_liste():
    return jsonify(rappels.pneus(cid(), request.args.get("vehicule")))


@bp.route("/api/pneus", methods=["POST"])
@api_login_required
def pneus_ajouter():
    p = corps()
    return jsonify({"id": rappels.ajouter_pneus(cid(), p.get("vehicule_id"), p)})


@bp.route("/api/pneus/<int:pid>", methods=["PUT"])
@api_login_required
def pneus_modifier(pid):
    return _fait(rappels.modifier_pneus(cid(), pid, corps()), "Ces pneus n'existent plus : recharge la page.")


@bp.route("/api/pneus/<int:pid>", methods=["DELETE"])
@api_login_required
def pneus_supprimer(pid):
    rappels.supprimer_pneus(cid(), pid)
    return jsonify({"ok": True})


# ─────────────────────────── FAVORIS ────────────────────────────────────────
@bp.route("/api/favoris")
@api_login_required
def fav_list():
    return jsonify(prix.favoris(cid()))


@bp.route("/api/favoris/refresh-prix")
@api_login_required
def fav_refresh():
    return jsonify(prix.rafraichir_favoris(cid()))


@bp.route("/api/favoris", methods=["POST"])
@api_login_required
def fav_add():
    f = corps()
    numero, nom = metier.texte(f.get("id"), "Numéro", 40), metier.texte(f.get("nom"), "Nom")
    if not numero or not nom:
        raise Refus("Cette station n'a pas de numéro ou pas de nom.")
    tarifs = f.get("prix") if isinstance(f.get("prix"), dict) else {}
    db = get_db()
    db.execute("INSERT OR REPLACE INTO favoris (id,compte_id,nom,adresse,lat,lng,ville,prix_json) "
               "VALUES (?,?,?,?,?,?,?,?)",
               (numero, cid(), nom, metier.texte(f.get("adresse"), "Adresse", 300), f.get("lat"), f.get("lng"),
                metier.texte(f.get("ville"), "Ville"), json.dumps(tarifs)))
    db.commit()
    return jsonify({"ok": True})


@bp.route("/api/favoris/<fid>", methods=["PATCH"])
@api_login_required
def fav_rename(fid):
    nom = metier.texte(corps().get("nom"), "Nom")
    if not nom:
        raise Refus("Donne un nom à la station.")
    fait = get_db().execute("UPDATE favoris SET nom=? WHERE id=? AND compte_id=?", (nom, fid, cid())).rowcount
    get_db().commit()
    return _fait(fait, "Cette station n'est plus dans tes favoris.")


@bp.route("/api/favoris/<fid>", methods=["DELETE"])
@api_login_required
def fav_delete(fid):
    get_db().execute("DELETE FROM favoris WHERE id=? AND compte_id=?", (fid, cid()))
    get_db().commit()
    return jsonify({"ok": True})


# ─────────────────────────── STATIONS (app/stations.py) ─────────────────────
PRIX_EN_PANNE = "Le service des prix ne répond pas. Réessaie dans un moment."


@bp.route("/api/stations")
@api_login_required
def stations():
    """Répond tout de suite avec les prix. noms_a_chercher : il reste des stations sans leur vrai nom ;
    la page redemande alors la même chose avec noms=1, plus lent (data.gouv.fr, OpenStreetMap)."""
    lat, lng = _position(request.args)
    rayon = request.args.get("rayon", default=40, type=float)
    if not math.isfinite(rayon):
        raise Refus("Rayon illisible.")
    rayon = min(max(rayon, 1), prix.RAYON_MAX)
    try:
        if request.args.get("noms"):
            prix.rafraichir_ref()
        liste = prix.stations_proches(lat, lng, rayon, cid())
        if request.args.get("noms"):
            prix.chercher_noms(liste, lat, lng, cid())
        prix.noms_du_compte(liste, cid())
    except requests.RequestException as exc:
        current_app.logger.warning("Stations : %s", exc)
        return jsonify({"error": PRIX_EN_PANNE}), 502
    manque = [s.pop("cherchee") for s in liste].count(False)
    return jsonify({"stations": liste, "noms_a_chercher": bool(manque)})


def _position(recu) -> tuple[float, float]:
    try:
        lat, lng = float(recu.get("lat")), float(recu.get("lng"))
    except (TypeError, ValueError):
        lat = lng = math.nan
    if not (abs(lat) <= 90 and abs(lng) <= 180):       # nan échoue aussi
        raise Refus("Position illisible : cherche une ville.")
    return lat, lng


@bp.route("/api/stations/ici")
@api_login_required
def station_ici():
    """La station où l'on se trouve, avec ses prix, pour remplir un plein tout seul."""
    lat, lng = _position(request.args)
    precision = request.args.get("precision", default=0, type=float)
    try:
        return jsonify(prix.station_ici(lat, lng, precision if math.isfinite(precision) else 0, cid()))
    except requests.RequestException as exc:
        current_app.logger.warning("Station ici : %s", exc)
        return jsonify({"error": PRIX_EN_PANNE}), 502


@bp.route("/api/stations/<sid>/position", methods=["PUT", "DELETE"])
@api_login_required
def station_position(sid):
    if metier.numero_station(sid) is None:
        raise Refus("Cette station n'a pas de numéro.")
    prix.placer(cid(), sid, *(_position(corps()) if request.method == "PUT" else (None, None)))
    return jsonify({"ok": True})


@bp.route("/api/stations/noms")
@api_login_required
def noms_liste():
    return jsonify(noms_stations.liste(cid()))


@bp.route("/api/stations/noms", methods=["POST"])
@api_login_required
def noms_regrouper():
    r = corps()
    if "remettre" in r:
        noms_stations.remettre(cid(), r["remettre"])
        return jsonify({"ok": True})
    return jsonify({"avant": noms_stations.regrouper(cid(), r.get("noms"), r.get("vers"))})


@bp.route("/api/stations/by-id/<sid>")
@api_login_required
def station_by_id(sid):
    if not (sid.isascii() and sid.isdigit()):
        return jsonify({"station": None})
    try:
        return jsonify({"station": prix.station_numero(sid, cid())})
    except requests.RequestException as exc:
        current_app.logger.warning("Station %s : %s", sid, exc)
        return jsonify({"error": PRIX_EN_PANNE}), 502


# ─────────────────────────── DONNÉES (CSV / backup / import) ─────────────────
def _csv(headers, data_rows):
    def esc(v):
        s = "" if v is None else str(v)
        s = s.replace('"', '""')
        return f'"{s}"' if any(c in s for c in ';"\r\n') else s
    lines = [";".join(headers)] + [";".join(esc(c) for c in r) for r in data_rows]
    return "﻿" + "\r\n".join(lines)


def _csv_response(name, csv):
    return Response(csv, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@bp.route("/api/donnees/csv/pleins")
@api_login_required
def csv_pleins():
    veh = request.args.get("vehicule")
    headers = ["Date", "Type entrée", "Carburant", "Km départ", "Km total", "Km parcourus",
               "ODB annoncé (km)", "ODB restant (km)", "Total (€)", "Litres", "Prix/L (€)", "Conso (L/100km)", "Station"]
    out = []

    def nb(v):
        return "" if v is None else str(v).replace(".", ",")

    liste = metier.pleins(cid(), veh)
    faits = metier.trajets(liste)
    for p in liste:
        km, conso = metier.km_parcourus(p), faits.get(p["id"], {}).get("conso")
        out.append([p["date"], "Ajout" if p["estPlein"] == 0 else "Plein", p["type"], p["kmDepart"], p["kmTotal"],
                    km, p["estimPlein"], p["estimRestante"], nb(p["total"]), nb(p["litres"]), nb(p["prixL"]),
                    nb(conso and f"{conso:.2f}"), p["station"]])
    return _csv_response("pleins.csv", _csv(headers, out))


@bp.route("/api/donnees/csv/entretiens")
@api_login_required
def csv_entretiens():
    veh = request.args.get("vehicule")
    ents = metier.entretiens(cid(), veh, "ASC")
    headers = ["Date", "Kilométrage", "Catégorie", "Coût (€)", "Commentaire"]
    out = [[e["date"], e["km"], e["categorie"], str(e["cout"] or 0).replace(".", ","), e["commentaire"]] for e in ents]
    return _csv_response("entretiens.csv", _csv(headers, out))


@bp.route("/api/donnees/backup")
@api_login_required
def backup():
    """L'export de chacun (Paramètres → Exports). Les admins ont aussi celui du kit, dans Mes données."""
    return Response(json.dumps(donnees.exporter()), mimetype="application/json; charset=utf-8",
                    headers={"Content-Disposition":
                             f'attachment; filename="fuellog-backup-{time.strftime("%Y-%m-%d")}.json"'})


@bp.route("/api/donnees/import", methods=["POST"])
@api_login_required
def data_import():
    """La restauration de chacun, dans son compte : {"donnees": …, "confirmer": false} donne l'aperçu."""
    recu = corps()
    contenu = recu.get("donnees")
    if isinstance(contenu, dict) and contenu.get("format") == "fuellog-export/1":
        contenu = contenu.get("donnees")      # un export fait par « Mes données »
    try:
        return jsonify({"ok": True, "message": donnees.importer(contenu, recu.get("confirmer") is True)})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
