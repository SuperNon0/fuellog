"""FuelLog : écrans et API métier.

- Identité : panel.comptes (le kit de la Passerelle, compte retrouvé par e-mail).
  `compte_requis` sur chaque page et chaque API.
- Base et calculs : app/metier.py, partagé avec Claude (app/outils.py).
- Pages : fuellog.html (tous les écrans, un par ancre) et parametres.html (page commune).
"""

from __future__ import annotations

import io
import json
import os
import time
import uuid

from flask import (Blueprint, abort, jsonify, render_template,
                   request, send_from_directory)

from panel.comptes import compte_courant, compte_requis
from panel.db import get_db

from . import donnees, metier
from .metier import CARBURANTS, EXTENSIONS, ensure_seed, one, rows, uploads_dir

bp = Blueprint("app", __name__, static_folder="static",
               static_url_path="/app-static", template_folder="templates")

# Les API sont réservées aux personnes connectées par la passerelle (compte actif).
api_login_required = compte_requis


def cid() -> int:
    return compte_courant()["id"]


# ─────────────────────────── pages ──────────────────────────────────────────
def contexte_page() -> dict:
    """Ce que les scripts des deux pages ont besoin de savoir."""
    return {"carburant": metier.carburant_du_compte(cid()), "carburants": CARBURANTS,
            "admin": compte_courant()["admin"]}


@bp.route("/")
@compte_requis
def dashboard():
    ensure_seed(cid())
    return render_template("fuellog.html", contexte=contexte_page())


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
    return send_from_directory(uploads_dir(), filename)


# ─────────────────────────── réglages ───────────────────────────────────────
@bp.route("/api/reglages", methods=["GET"])
@compte_requis
def reglages_lire():
    return jsonify({"carburant": metier.carburant_du_compte(cid())})


@bp.route("/api/reglages", methods=["PUT"])
@compte_requis
def reglages_enregistrer():
    d = request.get_json(silent=True) or {}
    carb = str(d.get("carburant") or "")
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
    return jsonify({"id": metier.ajouter_plein(cid(), request.get_json(silent=True) or {})})


@bp.route("/api/pleins/<pid>", methods=["PATCH"])
@api_login_required
def pleins_phase2(pid):
    p = request.get_json(silent=True) or {}
    metier.completer_plein(cid(), pid, p.get("kmTotal"), p.get("estimRestante"))
    return jsonify({"ok": True})


@bp.route("/api/pleins/<pid>", methods=["PUT"])
@api_login_required
def pleins_update(pid):
    p = request.get_json(silent=True) or {}
    db = get_db()
    db.execute(
        "UPDATE pleins SET date=?,type=?,kmDepart=?,kmTotal=?,estimPlein=?,estimRestante=?,"
        "total=?,litres=?,prixL=?,station=?,estPlein=? WHERE id=? AND compte_id=?",
        (p.get("date"), p.get("type"), p.get("kmDepart"), p.get("kmTotal"), p.get("estimPlein"),
         p.get("estimRestante"), p.get("total", 0), p.get("litres", 0), p.get("prixL", 0),
         p.get("station", ""), 1 if p.get("estPlein", 1) else 0, pid, cid()))
    db.commit()
    return jsonify({"ok": True})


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
    v = request.get_json(silent=True) or {}
    if not (v.get("nom") or "").strip():
        return jsonify({"error": "nom requis"}), 400
    db = get_db()
    db.execute("INSERT INTO vehicules (compte_id,nom,marque,modele,immatriculation,annee,created_at) "
               "VALUES (?,?,?,?,?,?,?)",
               (cid(), v["nom"].strip(), v.get("marque", ""), v.get("modele", ""),
                v.get("immatriculation", ""), v.get("annee"), time.strftime("%Y-%m-%dT%H:%M:%S")))
    db.commit()
    return jsonify({"id": db.execute("SELECT last_insert_rowid()").fetchone()[0]})


@bp.route("/api/vehicules/<vid>", methods=["PUT"])
@api_login_required
def veh_update(vid):
    v = request.get_json(silent=True) or {}
    db = get_db()
    db.execute("UPDATE vehicules SET nom=?,marque=?,modele=?,immatriculation=?,annee=? WHERE id=? AND compte_id=?",
               (v.get("nom"), v.get("marque", ""), v.get("modele", ""), v.get("immatriculation", ""),
                v.get("annee"), vid, cid()))
    db.commit()
    return jsonify({"ok": True})


@bp.route("/api/vehicules/<vid>", methods=["DELETE"])
@api_login_required
def veh_delete(vid):
    db = get_db()
    n = db.execute("SELECT COUNT(*) FROM vehicules WHERE compte_id=?", (cid(),)).fetchone()[0]
    if n <= 1:
        return jsonify({"error": "Impossible de supprimer le dernier véhicule."}), 400
    autre = one("SELECT id FROM vehicules WHERE compte_id=? AND id!=? ORDER BY id ASC LIMIT 1", (cid(), vid))
    if autre:
        db.execute("UPDATE pleins SET vehicule_id=? WHERE compte_id=? AND vehicule_id=?", (autre["id"], cid(), vid))
        db.execute("UPDATE entretiens SET vehicule_id=? WHERE compte_id=? AND vehicule_id=?", (autre["id"], cid(), vid))
    db.execute("DELETE FROM vehicules WHERE id=? AND compte_id=?", (vid, cid()))
    db.commit()
    return jsonify({"ok": True, "reassignedTo": autre["id"] if autre else None})


# ─────────────────────────── TYPES D'ENTRETIEN ──────────────────────────────
@bp.route("/api/types")
@api_login_required
def types_list():
    return jsonify(metier.types_entretien(cid()))


@bp.route("/api/types", methods=["POST"])
@api_login_required
def types_add():
    nom = ((request.get_json(silent=True) or {}).get("nom") or "").strip()
    if not nom:
        return jsonify({"error": "nom requis"}), 400
    db = get_db()
    try:
        db.execute("INSERT INTO types_entretien (compte_id,nom) VALUES (?,?)", (cid(), nom))
        db.commit()
        return jsonify({"id": db.execute("SELECT last_insert_rowid()").fetchone()[0]})
    except Exception:
        return jsonify({"error": "Ce type existe déjà."}), 409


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
    e = request.get_json(silent=True) or {}
    if not e.get("date"):
        return jsonify({"error": "date requise"}), 400
    return jsonify({"id": metier.ajouter_entretien(cid(), e)})


@bp.route("/api/entretiens/<eid>", methods=["PUT"])
@api_login_required
def ent_update(eid):
    e = request.get_json(silent=True) or {}
    db = get_db()
    db.execute("UPDATE entretiens SET date=?,km=?,categorie=?,commentaire=?,cout=? WHERE id=? AND compte_id=?",
               (e.get("date"), e.get("km"), e.get("categorie", ""), e.get("commentaire", ""),
                e.get("cout", 0), eid, cid()))
    db.commit()
    return jsonify({"ok": True})


@bp.route("/api/entretiens/<eid>", methods=["DELETE"])
@api_login_required
def ent_delete(eid):
    db = get_db()
    if one("SELECT id FROM entretiens WHERE id=? AND compte_id=?", (eid, cid())):
        for f in rows("SELECT filename FROM entretien_fichiers WHERE entretien_id=?", (eid,)):
            try:
                os.unlink(os.path.join(uploads_dir(), f["filename"]))
            except OSError:
                pass
        db.execute("DELETE FROM entretien_fichiers WHERE entretien_id=?", (eid,))
        db.execute("DELETE FROM entretiens WHERE id=? AND compte_id=?", (eid, cid()))
        db.commit()
    return jsonify({"ok": True})


@bp.route("/api/entretiens/<eid>/fichiers", methods=["POST"])
@api_login_required
def ent_upload(eid):
    if not one("SELECT id FROM entretiens WHERE id=? AND compte_id=?", (eid, cid())):
        return jsonify({"error": "entretien introuvable"}), 404
    db = get_db()
    count = 0
    for f in request.files.getlist("fichiers"):
        if f.mimetype not in EXTENSIONS:
            continue
        safe = f"{int(time.time()*1000)}-{uuid.uuid4().hex[:8]}{EXTENSIONS[f.mimetype]}"
        f.save(os.path.join(uploads_dir(), safe))
        db.execute("INSERT INTO entretien_fichiers (entretien_id,filename,original_name,mimetype) VALUES (?,?,?,?)",
                   (eid, safe, f.filename, f.mimetype))
        count += 1
    db.commit()
    return jsonify({"ok": True, "count": count})


@bp.route("/api/entretiens/fichiers/<fid>", methods=["DELETE"])
@api_login_required
def ent_file_delete(fid):
    # Vérifier l'appartenance via l'entretien du compte
    f = one("SELECT ef.filename FROM entretien_fichiers ef JOIN entretiens e ON e.id=ef.entretien_id "
            "WHERE ef.id=? AND e.compte_id=?", (fid, cid()))
    if f:
        try:
            os.unlink(os.path.join(uploads_dir(), f["filename"]))
        except OSError:
            pass
        get_db().execute("DELETE FROM entretien_fichiers WHERE id=?", (fid,))
        get_db().commit()
    return jsonify({"ok": True})


@bp.route("/api/entretiens/export/pdf")
@api_login_required
def ent_export_pdf():
    veh = request.args.get("vehicule")
    vehicule = one("SELECT * FROM vehicules WHERE id=? AND compte_id=?", (veh, cid())) if veh else None
    ents = metier.entretiens(cid(), veh, "ASC")
    pdf_bytes = _build_carnet_pdf(ents, vehicule)
    from flask import Response
    return Response(pdf_bytes, mimetype="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="carnet-entretien.pdf"'})


def _build_carnet_pdf(entretiens, vehicule):
    """Assemble le carnet : récap + pièces jointes (images + PDF fusionnés)."""
    from fpdf import FPDF
    from pypdf import PdfReader, PdfWriter

    def clean(s):
        return str(s or "").encode("latin-1", "replace").decode("latin-1")

    # 1) Récapitulatif via fpdf2
    rec = FPDF(format="A4", unit="pt")
    rec.set_auto_page_break(True, margin=50)
    rec.add_page()
    rec.set_font("Helvetica", "B", 22)
    rec.cell(0, 26, "Carnet d'entretien", ln=1)
    rec.set_font("Helvetica", "", 10)
    if vehicule:
        ligne = " · ".join(x for x in [vehicule["nom"], (vehicule["marque"] or "") + " " + (vehicule["modele"] or ""),
                                       vehicule["immatriculation"], str(vehicule["annee"] or "")] if x and x.strip())
        rec.set_font("Helvetica", "B", 12)
        rec.cell(0, 16, clean(ligne), ln=1)
        rec.set_font("Helvetica", "", 10)
    total = sum((e.get("cout") or 0) for e in entretiens)
    rec.cell(0, 14, clean(f"{len(entretiens)} intervention(s) · Total {total:.2f} EUR"), ln=1)
    rec.ln(8)
    rec.set_font("Helvetica", "B", 9)
    rec.cell(70, 16, "Date", border="B")
    rec.cell(55, 16, "Km", border="B")
    rec.cell(110, 16, "Categorie", border="B")
    rec.cell(55, 16, "Cout", border="B")
    rec.cell(0, 16, "Commentaire", border="B", ln=1)
    rec.set_font("Helvetica", "", 9)
    for e in entretiens:
        dt = "/".join(reversed((e["date"] or "").split("-")))
        rec.cell(70, 14, clean(dt))
        rec.cell(55, 14, clean(str(e.get("km") or "-")))
        rec.cell(110, 14, clean(e.get("categorie") or "-"))
        rec.cell(55, 14, clean(f"{(e.get('cout') or 0):.2f}"))
        rec.multi_cell(0, 14, clean(e.get("commentaire") or ""), ln=1)
    recap_bytes = bytes(rec.output())

    writer = PdfWriter()
    for pg in PdfReader(io.BytesIO(recap_bytes)).pages:
        writer.add_page(pg)

    # 2) Pièces jointes, dans l'ordre
    for e in entretiens:
        for f in e.get("fichiers", []):
            path = os.path.join(uploads_dir(), f["filename"])
            if not os.path.isfile(path):
                continue
            legende = f"{'/'.join(reversed((e['date'] or '').split('-')))} - {clean(e.get('categorie') or 'Entretien')}"
            if f["mimetype"] == "application/pdf":
                try:
                    for pg in PdfReader(path).pages:
                        writer.add_page(pg)
                except Exception:
                    pass
            else:
                try:
                    img = FPDF(format="A4", unit="pt")
                    img.add_page()
                    img.set_font("Helvetica", "B", 9)
                    img.cell(0, 14, clean(legende), ln=1)
                    img.image(path, x=50, y=40, w=495)
                    for pg in PdfReader(io.BytesIO(bytes(img.output()))).pages:
                        writer.add_page(pg)
                except Exception:
                    pass

    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


# ─────────────────────────── FAVORIS ────────────────────────────────────────
@bp.route("/api/favoris")
@api_login_required
def fav_list():
    return jsonify(metier.favoris(cid()))


@bp.route("/api/favoris/refresh-prix")
@api_login_required
def fav_refresh():
    return jsonify(metier.rafraichir_favoris(cid()))


@bp.route("/api/favoris", methods=["POST"])
@api_login_required
def fav_add():
    f = request.get_json(silent=True) or {}
    db = get_db()
    db.execute("INSERT OR REPLACE INTO favoris (id,compte_id,nom,adresse,lat,lng,ville,prix_json) "
               "VALUES (?,?,?,?,?,?,?,?)",
               (str(f.get("id")), cid(), f.get("nom"), f.get("adresse", ""), f.get("lat"), f.get("lng"),
                f.get("ville", ""), json.dumps(f.get("prix") or {})))
    db.commit()
    return jsonify({"ok": True})


@bp.route("/api/favoris/<fid>", methods=["PATCH"])
@api_login_required
def fav_rename(fid):
    nom = (request.get_json(silent=True) or {}).get("nom")
    get_db().execute("UPDATE favoris SET nom=? WHERE id=? AND compte_id=?", (nom, fid, cid()))
    get_db().commit()
    return jsonify({"ok": True})


@bp.route("/api/favoris/<fid>", methods=["DELETE"])
@api_login_required
def fav_delete(fid):
    get_db().execute("DELETE FROM favoris WHERE id=? AND compte_id=?", (fid, cid()))
    get_db().commit()
    return jsonify({"ok": True})


# ─────────────────────────── STATIONS (proxy API gouv) ──────────────────────
def _osm_fuel_pois(lat, lng, rayon_km):
    """Stations-service depuis OpenStreetMap (Overpass) : vrais noms + positions.
    Gratuit, sans clé. Best-effort : renvoie [] en cas d'indisponibilité."""
    import requests
    r = min(int(rayon_km * 1000), 50000)
    query = (f'[out:json][timeout:12];'
             f'(node["amenity"="fuel"](around:{r},{lat},{lng});'
             f'way["amenity"="fuel"](around:{r},{lat},{lng}););'
             f'out center tags;')
    for host in ("https://overpass-api.de/api/interpreter",
                 "https://overpass.kumi.systems/api/interpreter"):
        try:
            resp = requests.post(host, data={"data": query},
                                 headers={"User-Agent": "FuelLog/1.0 (suivi carburant perso)"},
                                 timeout=12)
            if resp.status_code != 200:
                continue
            pois = []
            for el in (resp.json().get("elements") or []):
                if el.get("type") == "node":
                    plat, plng = el.get("lat"), el.get("lon")
                else:
                    c = el.get("center") or {}
                    plat, plng = c.get("lat"), c.get("lon")
                if plat is None or plng is None:
                    continue
                t = el.get("tags") or {}
                nom = t.get("name") or t.get("brand") or t.get("operator")
                pois.append({"lat": plat, "lng": plng, "nom": nom})
            if pois:
                return pois
        except Exception:
            continue
    return []


_CHAINES = ("intermarche", "carrefour", "leclerc", "totalenergies", "total", "esso", "avia",
            "auchan", "casino", "super u", "hyper u", "u express", "systeme u", "shell", "bp",
            "agip", "dyneff", "geant", "cora", "colruyt")


def _norm(s):
    """minuscule + sans accents, pour comparer les enseignes."""
    import unicodedata
    s = unicodedata.normalize("NFKD", (s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _enrich_with_osm(stations, lat, lng, rayon):
    """Recale chaque station gouv sur le point OpenStreetMap correspondant :
    vrai nom + position précise. Les PRIX restent ceux de l'API gouv.
    - même enseigne (Intermarché ↔ Intermarché…) : tolérance élargie (600 m) ;
    - sinon : le point OSM le plus proche à moins de 220 m."""
    try:
        pois = _osm_fuel_pois(lat, lng, rayon)
        if not pois:
            return stations
        for s in stations:
            if not s.get("lat") or not s.get("lng"):
                continue
            gov = (s["lat"], s["lng"])
            nom_norm = _norm(s.get("nom"))
            chaine = next((c for c in _CHAINES if c in nom_norm), None)
            best, best_d = None, 999.0
            for poi in pois:
                d = metier.distance_km(gov[0], gov[1], poi["lat"], poi["lng"])
                pn = _norm(poi.get("nom"))
                meme_enseigne = bool(chaine and pn and chaine in pn)
                limite = 0.6 if meme_enseigne else 0.30
                # une correspondance d'enseigne prime sur une simple proximité
                score = d - (0.4 if meme_enseigne else 0)
                if d <= limite and score < best_d:
                    best_d, best = score, poi
            if best:
                if best.get("nom"):
                    s["nom"] = best["nom"]
                s["lat"], s["lng"] = best["lat"], best["lng"]
                s["dist"] = round(metier.distance_km(lat, lng, best["lat"], best["lng"]) * 10) / 10
                s["source"] = "osm"
    except Exception:
        pass
    return stations


@bp.route("/api/stations")
@api_login_required
def stations():
    lat = request.args.get("lat", type=float)
    lng = request.args.get("lng", type=float)
    rayon = request.args.get("rayon", default=40, type=float)
    if lat is None or lng is None:
        return jsonify({"error": "lat et lng requis"}), 400
    try:
        trouvees = metier.demander_gouv(f"within_distance(geom,GEOM'POINT({lng} {lat})',{rayon}km)")
        stations = [metier.station_gouv(s, lat, lng) for s in trouvees]
        stations = [s for s in stations if s["lat"] and s["lng"] and (s["dist"] or 0) <= rayon]
        stations = _enrich_with_osm(stations, lat, lng, rayon)  # noms + positions OSM (gratuit)
        stations.sort(key=lambda s: s["dist"])
        return jsonify({"stations": stations})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@bp.route("/api/stations/by-id/<sid>")
@api_login_required
def station_by_id(sid):
    if not sid.isdigit():
        return jsonify({"station": None})
    try:
        res = metier.demander_gouv(f"id={sid}", 1)
        return jsonify({"station": metier.station_gouv(res[0], None, None) if res else None})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


# ─────────────────────────── DONNÉES (CSV / backup / import) ─────────────────
def _csv(headers, data_rows):
    def esc(v):
        s = "" if v is None else str(v)
        s = s.replace('"', '""')
        return f'"{s}"' if any(c in s for c in ';"\n') else s
    lines = [";".join(headers)] + [";".join(esc(c) for c in r) for r in data_rows]
    return "﻿" + "\r\n".join(lines)


def _csv_response(name, csv):
    from flask import Response
    return Response(csv, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@bp.route("/api/donnees/csv/pleins")
@api_login_required
def csv_pleins():
    veh = request.args.get("vehicule")
    q = "SELECT * FROM pleins WHERE compte_id=?" + (" AND vehicule_id=?" if veh else "") + " ORDER BY date ASC, id ASC"
    pl = rows(q, (cid(), veh) if veh else (cid(),))
    headers = ["Date", "Type entrée", "Carburant", "Km départ", "Km total", "Km parcourus",
               "ODB annoncé (km)", "ODB restant (km)", "Total (€)", "Litres", "Prix/L (€)", "Conso (L/100km)", "Station"]
    out = []
    for p in pl:
        km = (p["kmTotal"] - p["kmDepart"]) if (p["kmTotal"] is not None and p["kmDepart"] is not None) else None
        conso = f"{p['litres']/km*100:.2f}".replace(".", ",") if (p["litres"] and km and km > 0) else ""
        nb = lambda v: "" if v is None else str(v).replace(".", ",")
        out.append([p["date"], "Ajout" if p["estPlein"] == 0 else "Plein", p["type"], p["kmDepart"], p["kmTotal"],
                    km, p["estimPlein"], p["estimRestante"], nb(p["total"]), nb(p["litres"]), nb(p["prixL"]),
                    conso, p["station"]])
    return _csv_response("pleins.csv", _csv(headers, out))


@bp.route("/api/donnees/csv/entretiens")
@api_login_required
def csv_entretiens():
    veh = request.args.get("vehicule")
    q = "SELECT * FROM entretiens WHERE compte_id=?" + (" AND vehicule_id=?" if veh else "") + " ORDER BY date ASC, id ASC"
    ents = rows(q, (cid(), veh) if veh else (cid(),))
    headers = ["Date", "Kilométrage", "Catégorie", "Coût (€)", "Commentaire"]
    out = [[e["date"], e["km"], e["categorie"], str(e["cout"] or 0).replace(".", ","), e["commentaire"]] for e in ents]
    return _csv_response("entretiens.csv", _csv(headers, out))


@bp.route("/api/donnees/backup")
@api_login_required
def backup():
    """L'export de chacun (Paramètres → Exports). Les admins ont aussi celui du kit, dans Mes données."""
    from flask import Response
    return Response(json.dumps(donnees.exporter()), mimetype="application/json; charset=utf-8",
                    headers={"Content-Disposition":
                             f'attachment; filename="fuellog-backup-{time.strftime("%Y-%m-%d")}.json"'})


@bp.route("/api/donnees/import", methods=["POST"])
@api_login_required
def data_import():
    """La restauration de chacun, dans son compte : {"donnees": …, "confirmer": false} donne l'aperçu."""
    corps = request.get_json(silent=True) or {}
    contenu = corps.get("donnees")
    if isinstance(contenu, dict) and contenu.get("format") == "fuellog-export/1":
        contenu = contenu.get("donnees")      # un export fait par « Mes données »
    try:
        return jsonify({"ok": True, "message": donnees.importer(contenu, corps.get("confirmer") is True)})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
