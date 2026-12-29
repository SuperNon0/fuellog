"""FuelLog : les stations et leurs prix.

Les prix viennent de l'API de l'État, les vrais noms et les positions précises d'OpenStreetMap
(gratuit, sans clé). Rien n'est demandé deux fois pour rien : les prix sont gardés dix minutes en
mémoire, les noms trouvés restent dans la table stations_osm.
"""
from __future__ import annotations

import json
import math
import re
import threading
import time
import unicodedata

from flask import current_app

from panel.db import get_db

from .metier import rows

GOV_URL = ("https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/"
           "prix-des-carburants-en-france-flux-instantane-v2/records")
CHAMPS_GOUV = (("Diesel", "gazole"), ("E10", "e10"), ("SP95", "sp95"), ("SP98", "sp98"), ("E85", "e85"))
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter")
RAYON_MAX = 50            # km
GARDE_PRIX = 600          # secondes : les prix ne changent pas plus vite que ça
GARDE_NOMS = "-90 days"   # après, un nom d'OpenStreetMap est redemandé
PAUSE_OSM = 300           # secondes sans rien redemander à OpenStreetMap après une panne

CHAINES = ("intermarche", "carrefour", "leclerc", "totalenergies", "total", "esso", "avia", "auchan", "casino",
           "super u", "hyper u", "u express", "systeme u", "shell", "bp", "agip", "dyneff", "geant", "cora", "colruyt")

_garde: dict[tuple, tuple[float, list[dict]]] = {}
_verrou = threading.Lock()
_osm_en_panne = 0.0


# ------------------------------------------------------------------ prix (API de l'État)
def prix_valide(v):
    try:
        v = float(v)
        return round(v * 1000) / 1000 if 0.5 < v < 5 else None
    except (TypeError, ValueError):
        return None


def prix_de(s: dict) -> dict:
    return {cle: v for cle, champ in CHAMPS_GOUV if (v := prix_valide(s.get(f"{champ}_prix"))) is not None}


def maj_de(s: dict) -> dict:
    """La date de chaque prix, telle que la station l'a déclarée."""
    return {cle: str(s[f"{champ}_maj"]) for cle, champ in CHAMPS_GOUV if s.get(f"{champ}_maj")}


def demander_gouv(where: str, limite: int = 100, pres_de: tuple[float, float] | None = None) -> list[dict]:
    """Les stations qui répondent à `where`. pres_de=(lat, lng) : les plus proches d'abord, car l'API
    n'en donne jamais plus de cent."""
    import requests
    cle, t = (where, limite, pres_de), time.monotonic()
    with _verrou:
        if cle in _garde and t - _garde[cle][0] < GARDE_PRIX:
            return _garde[cle][1]
    question = {"limit": limite, "where": where}
    if pres_de:
        question["order_by"] = f"distance(geom, GEOM'POINT({pres_de[1]} {pres_de[0]})')"
    r = requests.get(GOV_URL, params=question, headers={"Accept": "application/json"}, timeout=12)
    if r.status_code == 400 and pres_de:       # tri refusé : la réponse sans tri vaut mieux que rien
        del question["order_by"]
        r = requests.get(GOV_URL, params=question, headers={"Accept": "application/json"}, timeout=12)
    r.raise_for_status()
    trouvees = r.json().get("results") or []
    with _verrou:
        for vieille in [c for c, (quand, _) in _garde.items() if t - quand >= GARDE_PRIX]:
            del _garde[vieille]
        if len(_garde) < 60:
            _garde[cle] = (t, trouvees)
    return trouvees


def distance_km(lat1, lng1, lat2, lng2) -> float:
    d_lat, d_lng = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = (math.sin(d_lat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lng / 2) ** 2)
    return 6371.0 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def station_gouv(s: dict, lat=None, lng=None) -> dict:
    geo = s.get("geom") or {}
    s_lat = geo.get("lat") if geo else (int(s["latitude"]) / 100000 if s.get("latitude") else None)
    s_lng = geo.get("lon") if geo else (int(s["longitude"]) / 100000 if s.get("longitude") else None)
    dist = round(distance_km(lat, lng, s_lat, s_lng), 1) if s_lat and s_lng and lat is not None else None
    enseignes = s.get("enseignes")
    nom = (enseignes[0] if isinstance(enseignes, list) and enseignes else enseignes) or s.get("brand") \
        or f"Station {s.get('ville', '')}".strip()
    adresse = ", ".join(x for x in [s.get("adresse"), s.get("cp"), s.get("ville")] if x)
    return {"id": str(s.get("id")), "nom": nom, "adresse": adresse, "ville": s.get("ville", ""),
            "lat": s_lat, "lng": s_lng, "dist": dist, "prix": prix_de(s), "maj": maj_de(s), "source": "gouv"}


def stations_de(lieu: str) -> list[dict]:
    """Stations d'un code postal ou d'une ville. Le texte est réduit à des lettres et des chiffres
    avant d'entrer dans la question posée à l'API."""
    lieu = re.sub(r"[^\w' -]", "", lieu or "", flags=re.UNICODE).strip()
    if re.fullmatch(r"\d{5}", lieu):
        where = f"cp='{lieu}'"
    else:
        where = 'search(ville,"' + lieu + '")'
    return [station_gouv(s) for s in demander_gouv(where)]


def station_numero(numero: str) -> dict | None:
    trouvees = demander_gouv(f"id={int(numero)}", 1)
    return station_gouv(trouvees[0]) if trouvees else None


def stations_proches(lat: float, lng: float, rayon: float) -> list[dict]:
    """Les stations autour d'un point, la plus proche d'abord, avec les noms déjà connus."""
    # Position arrondie à 100 m : elle suffit, et une petite différence ne relance pas la recherche.
    centre = (round(lat, 3), round(lng, 3))
    trouvees = demander_gouv(f"within_distance(geom,GEOM'POINT({centre[1]} {centre[0]})',{rayon:g}km)", pres_de=centre)
    stations = [s for s in (station_gouv(s, lat, lng) for s in trouvees) if s["dist"] is not None and s["dist"] <= rayon]
    _poser_noms(stations, lat, lng)
    stations.sort(key=lambda s: s["dist"])
    return stations


# ------------------------------------------------------------------ noms et positions (OpenStreetMap)
def _poser_noms(stations: list[dict], lat: float, lng: float) -> None:
    """Les PRIX restent ceux de l'État ; le nom et la position viennent de stations_osm."""
    connues = {r["id"]: r for r in rows("SELECT * FROM stations_osm WHERE vu_le > datetime('now', ?)", (GARDE_NOMS,))}
    for s in stations:
        r = connues.get(s["id"])
        s["cherchee"] = r is not None
        if r and r["lat"] is not None:
            s.update(nom=r["nom"] or s["nom"], lat=r["lat"], lng=r["lng"], source="osm",
                     dist=round(distance_km(lat, lng, r["lat"], r["lng"]), 1))


def chercher_noms(stations: list[dict], lat: float, lng: float) -> None:
    """Demande à OpenStreetMap les stations pas encore cherchées, et garde le résultat pour toujours s'en servir."""
    a_chercher = [s for s in stations if not s["cherchee"]]
    if not a_chercher:
        return
    pois = _points_osm(round(lat, 3), round(lng, 3), max(s["dist"] for s in a_chercher) + 1)
    if not pois:                                   # panne : rien n'est gardé, on redemandera
        return
    db = get_db()
    for s in a_chercher:
        p = _correspondance(s, pois)
        db.execute("INSERT OR REPLACE INTO stations_osm (id, nom, lat, lng) VALUES (?,?,?,?)",
                   (s["id"], (p and p["nom"]) or "", p and p["lat"], p and p["lng"]))
    db.commit()
    _poser_noms(stations, lat, lng)
    stations.sort(key=lambda s: s["dist"])


def _points_osm(lat: float, lng: float, rayon_km: float) -> list[dict]:
    """Stations-service d'OpenStreetMap (Overpass). Renvoie [] en cas d'indisponibilité."""
    global _osm_en_panne
    import requests
    if time.monotonic() < _osm_en_panne:
        return []
    r = min(int(rayon_km * 1000), RAYON_MAX * 1000)
    question = (f'[out:json][timeout:12];(node["amenity"="fuel"](around:{r},{lat},{lng});'
                f'way["amenity"="fuel"](around:{r},{lat},{lng}););out center tags;')
    for adresse in OVERPASS:
        try:
            rep = requests.post(adresse, data={"data": question}, timeout=12,
                                headers={"User-Agent": "FuelLog/1.0 (suivi carburant perso)"})
            elements = rep.json().get("elements") or [] if rep.status_code == 200 else []
        except (requests.RequestException, ValueError):
            continue
        points = []
        for el in elements:
            ou, t = el if el.get("type") == "node" else el.get("center") or {}, el.get("tags") or {}
            if ou.get("lat") is not None and ou.get("lon") is not None:
                points.append({"lat": ou["lat"], "lng": ou["lon"],
                               "nom": t.get("name") or t.get("brand") or t.get("operator")})
        if points:
            return points
    _osm_en_panne = time.monotonic() + PAUSE_OSM
    return []


def _norm(s) -> str:
    """Minuscules sans accents, pour comparer les enseignes."""
    return "".join(c for c in unicodedata.normalize("NFKD", (s or "").lower()) if not unicodedata.combining(c))


def _correspondance(s: dict, pois: list[dict]) -> dict | None:
    """Le point d'OpenStreetMap de cette station : même enseigne à moins de 600 m, sinon le plus proche à moins de 300 m."""
    nom = _norm(s["nom"])
    chaine = next((c for c in CHAINES if c in nom), None)
    meilleur, meilleur_score = None, math.inf
    for p in pois:
        d = distance_km(s["lat"], s["lng"], p["lat"], p["lng"])
        meme = bool(chaine and chaine in _norm(p["nom"]))
        if d <= (0.6 if meme else 0.3) and d - (0.4 if meme else 0) < meilleur_score:
            meilleur, meilleur_score = p, d - (0.4 if meme else 0)
    return meilleur


# ------------------------------------------------------------------ favoris
def favoris(compte_id: int) -> list[dict]:
    liste = rows("SELECT * FROM favoris WHERE compte_id=?", (compte_id,))
    for f in liste:
        f["prix"] = json.loads(f.pop("prix_json") or "{}")
    return liste


def rafraichir_favoris(compte_id: int) -> list[dict]:
    """Reprend les prix du jour des favoris ; l'API en panne, les derniers prix connus restent."""
    liste = favoris(compte_id)
    ids = sorted(f["id"] for f in liste if f["id"].isdigit())
    if not ids:
        return liste
    try:
        neufs = {str(s.get("id")): s for s in demander_gouv(f"id IN ({','.join(ids)})")}
    except Exception as exc:  # noqa: BLE001 : service extérieur, en panne ou injoignable
        current_app.logger.warning("Prix des favoris : %s", exc)
        return liste
    db = get_db()
    for f in liste:
        s = neufs.get(f["id"])
        if s is None:
            continue
        f["maj"], prix = maj_de(s), prix_de(s)
        if prix != f["prix"]:                      # rien de neuf : rien à écrire
            f["prix"] = prix
            db.execute("UPDATE favoris SET prix_json=? WHERE id=? AND compte_id=?", (json.dumps(prix), f["id"], compte_id))
    db.commit()
    return liste
