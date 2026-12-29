"""FuelLog : les stations et leurs prix.

Les prix viennent de l'API de l'État. Ses positions, elles, sont souvent fausses (une adresse, parfois
le centre de la ville) et elle ne donne pas les enseignes. La position et le nom viennent donc, dans l'ordre :

1. de la personne (« Je suis à cette station », table stations_places) ;
2. du fichier de data.gouv.fr qui rapproche chaque jour les stations de l'État et celles
   d'OpenStreetMap par leur numéro officiel (table stations_ref, reprise chaque semaine) ;
3. d'une recherche dans OpenStreetMap autour de la station (table stations_osm) ;
4. de l'État, faute de mieux.

Rien n'est demandé deux fois pour rien : les prix sont gardés dix minutes en mémoire.
"""
from __future__ import annotations

import bz2
import csv
import gzip
import io
import json
import math
import re
import threading
import time
import zipfile

from flask import current_app

from panel.db import get_db
from panel.settings import get_setting, set_setting

from .metier import rows
from .noms_stations import sans_accent

GOV_URL = ("https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/"
           "prix-des-carburants-en-france-flux-instantane-v2/records")
CHAMPS_GOUV = (("Diesel", "gazole"), ("E10", "e10"), ("SP95", "sp95"), ("SP98", "sp98"), ("E85", "e85"))
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter")
# « Stations-service » de data.gouv.fr (Osmose, © les contributeurs d'OpenStreetMap, licence ODbL).
REF_URL = "https://www.data.gouv.fr/api/1/datasets/r/fcab3bd4-6c6d-4b73-95d2-cfd5e04ee651"
GARDE_REF = 7 * 86400     # secondes : une fois par semaine
PAUSE_REF = 6 * 3600      # après un échec
SUR_PLACE = 0.2           # km : à cette distance d'une station, on y est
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
            "lat": s_lat, "lng": s_lng, "dist": dist, "precise": False, "prix": prix_de(s), "maj": maj_de(s), "source": "gouv"}


def stations_de(lieu: str, compte_id: int | None = None) -> list[dict]:
    """Stations d'un code postal ou d'une ville. Le texte est réduit à des lettres et des chiffres
    avant d'entrer dans la question posée à l'API."""
    lieu = re.sub(r"[^\w' -]", "", lieu or "", flags=re.UNICODE).strip()
    if re.fullmatch(r"\d{5}", lieu):
        where = f"cp='{lieu}'"
    else:
        where = 'search(ville,"' + lieu + '")'
    stations = [station_gouv(s) for s in demander_gouv(where)]
    _placer(stations, None, None, compte_id)
    noms_du_compte(stations, compte_id)
    return stations


def station_numero(numero: str, compte_id: int | None = None) -> dict | None:
    stations = [station_gouv(s) for s in demander_gouv(f"id={int(numero)}", 1)]
    _placer(stations, None, None, compte_id)
    return stations[0] if stations else None


def stations_proches(lat: float, lng: float, rayon: float, compte_id: int | None = None) -> list[dict]:
    """Les stations autour d'un point, la plus proche d'abord, avec les noms et les positions déjà connus."""
    # Position arrondie à 100 m : elle suffit, et une petite différence ne relance pas la recherche.
    centre = (round(lat, 3), round(lng, 3))
    trouvees = demander_gouv(f"within_distance(geom,GEOM'POINT({centre[1]} {centre[0]})',{rayon:g}km)", pres_de=centre)
    trouvees = trouvees + _mal_placees(trouvees, lat, lng, rayon)
    stations = [s for s in (station_gouv(s, lat, lng) for s in trouvees) if s["dist"] is not None]
    _placer(stations, lat, lng, compte_id)
    return sorted((s for s in stations if s["dist"] <= rayon), key=lambda s: s["dist"])


def _mal_placees(trouvees: list[dict], lat: float, lng: float, rayon: float) -> list[dict]:
    """Les stations qui sont vraiment par ici, mais que l'État place trop loin pour les avoir données."""
    if len(trouvees) >= 100:                        # réponse pleine : inutile d'aller plus loin que sa dernière station
        rayon = min(rayon, max((station_gouv(s, lat, lng)["dist"] or 0 for s in trouvees), default=rayon))
    d_lat, d_lng = rayon / 111, rayon / (111 * max(math.cos(math.radians(lat)), .1))
    la, deja = [], {str(s.get("id")) for s in trouvees}
    for r in rows("SELECT id, lat, lng FROM stations_ref WHERE lat BETWEEN ? AND ? AND lng BETWEEN ? AND ?",
                  (lat - d_lat, lat + d_lat, lng - d_lng, lng + d_lng)):
        d = distance_km(lat, lng, r["lat"], r["lng"])
        if r["id"] not in deja and d <= rayon:
            la.append((d, r["id"]))
    if not la:
        return []
    return demander_gouv(f"id IN ({','.join(i for _, i in sorted(la)[:40])})")


def station_ici(lat: float, lng: float, precision_m: float, compte_id: int) -> dict:
    """La station où se trouve la personne. sure : une seule possible, on peut remplir le plein sans demander."""
    rafraichir_ref()
    stations = stations_proches(lat, lng, 5, compte_id)
    chercher_noms(stations, lat, lng, compte_id)
    noms_du_compte(stations, compte_id)
    pres = [s for s in stations if s["m"] <= 1500][:4]
    seuil = SUR_PLACE * 1000 + min(max(precision_m, 0), 150)
    sure = bool(pres) and pres[0]["m"] <= seuil and pres[0]["precise"] and (len(pres) < 2 or pres[1]["m"] - pres[0]["m"] >= 60)
    return {"stations": pres, "sure": sure}


# ------------------------------------------------------------------ noms et positions
def _nom_complet(enseigne: str, ville: str) -> str:
    """« Super U » à Aigues-Mortes : « Super U Aigues-Mortes », sans répéter une ville déjà dans le nom."""
    ville = " ".join(m.capitalize() if m.isupper() else m for m in re.split(r"\s+", (ville or "").strip()))
    ville = re.sub(r"-([a-z])", lambda m: "-" + m[1].upper(), ville) if "-" in ville else ville
    deja = re.sub(r"[^a-z0-9]", "", sans_accent(ville)) in re.sub(r"[^a-z0-9]", "", sans_accent(enseigne))
    return enseigne if not ville or deja else f"{enseigne} {ville}"


def _placer(stations: list[dict], lat: float | None, lng: float | None, compte_id: int | None) -> None:
    """Les PRIX restent ceux de l'État ; le nom et la position viennent de la meilleure source connue."""
    ids = [s["id"] for s in stations]
    trous = ",".join("?" * len(ids))
    ref = {r["id"]: r for r in rows(f"SELECT * FROM stations_ref WHERE id IN ({trous})", ids)}
    osm = {r["id"]: r for r in rows(f"SELECT * FROM stations_osm WHERE id IN ({trous}) AND vu_le > datetime('now', ?)",
                                    (*ids, GARDE_NOMS))}
    places = {r["id"]: r for r in rows(f"SELECT * FROM stations_places WHERE compte_id=? AND id IN ({trous})", (compte_id, *ids))}
    for s in stations:
        r = ref.get(s["id"]) or osm.get(s["id"])
        s["cherchee"] = r is not None
        if r and r["nom"]:
            s["nom"] = _nom_complet(r["nom"], s["ville"])
        ou = places.get(s["id"]) or r
        if ou and ou["lat"] is not None:
            s.update(lat=ou["lat"], lng=ou["lng"], precise=True, source="moi" if s["id"] in places else "osm")
        if lat is not None:
            km = distance_km(lat, lng, s["lat"], s["lng"])
            s["dist"], s["m"] = round(km, 1), round(km * 1000)


def noms_du_compte(stations: list[dict], compte_id: int) -> None:
    """Le nom que la personne a donné : celui de son favori, sinon celui de son dernier plein à cette station."""
    noms = {r["station_id"]: r["station"] for r in rows(
        "SELECT station_id, station FROM pleins WHERE compte_id=? AND station_id IS NOT NULL AND station <> '' "
        "ORDER BY date, id", (compte_id,))}
    noms.update({r["id"]: r["nom"] for r in rows("SELECT id, nom FROM favoris WHERE compte_id=?", (compte_id,))})
    for s in stations:
        s["nom"] = noms.get(s["id"]) or s["nom"]


def chercher_noms(stations: list[dict], lat: float, lng: float, compte_id: int | None = None) -> None:
    """Demande à OpenStreetMap les stations encore inconnues, et garde le résultat pour toujours s'en servir."""
    a_chercher = [s for s in stations if not s["cherchee"]]
    if not a_chercher:
        return
    pois = _points_osm(round(lat, 3), round(lng, 3), max(s["dist"] for s in a_chercher) + 1)
    if not pois:                                   # panne : rien n'est gardé, on redemandera
        return
    db = get_db()
    trouves = _rapprocher(stations, pois)
    for s in a_chercher:
        p = trouves.get(s["id"])
        db.execute("INSERT OR REPLACE INTO stations_osm (id, nom, lat, lng) VALUES (?,?,?,?)",
                   (s["id"], (p and p["nom"]) or "", p and p["lat"], p and p["lng"]))
    db.commit()
    _placer(stations, lat, lng, compte_id)
    stations.sort(key=lambda s: s["dist"])


def placer(compte_id: int, numero: str, lat: float | None, lng: float | None) -> None:
    """Garde la position donnée par la personne ; sans position, la station revient à sa place d'origine."""
    db = get_db()
    if lat is None:
        db.execute("DELETE FROM stations_places WHERE compte_id=? AND id=?", (compte_id, numero))
    else:
        db.execute("INSERT OR REPLACE INTO stations_places (compte_id, id, lat, lng) VALUES (?,?,?,?)",
                   (compte_id, numero, lat, lng))
        db.execute("UPDATE favoris SET lat=?, lng=? WHERE compte_id=? AND id=?", (lat, lng, compte_id, numero))
    db.commit()


# ------------------------------------------------------------------ le fichier national (stations_ref)
_ref_en_cours = threading.Lock()


def rafraichir_ref() -> None:
    """Reprend le fichier national s'il a plus d'une semaine. Un échec n'empêche rien : les autres sources restent."""
    maintenant = time.time()
    if maintenant < float(get_setting("stations_ref_apres") or 0) or not _ref_en_cours.acquire(blocking=False):
        return
    try:
        import requests
        set_setting("stations_ref_apres", str(maintenant + PAUSE_REF))    # l'autre processus n'y va pas aussi
        r = requests.get(REF_URL, timeout=15)
        r.raise_for_status()
        lignes = lire_ref(r.content)
        if len(lignes) < 1000:
            raise ValueError(f"{len(lignes)} stations seulement")
        db = get_db()
        db.execute("DELETE FROM stations_ref")
        db.executemany("INSERT OR REPLACE INTO stations_ref (id, nom, lat, lng) VALUES (?,?,?,?)", lignes)
        db.commit()
        set_setting("stations_ref_apres", str(maintenant + GARDE_REF))
        current_app.logger.info("Fichier national des stations : %s lignes", len(lignes))
    except Exception as exc:  # noqa: BLE001 : service extérieur, en panne ou changé
        get_db().rollback()
        current_app.logger.warning("Fichier national des stations : %s", exc)
    finally:
        _ref_en_cours.release()


def lire_ref(octets: bytes) -> list[tuple]:
    """Les lignes (numéro, enseigne, lat, lng) du fichier, compressé ou non. Les colonnes sont retrouvées par leur nom."""
    if octets[:3] == b"BZh":
        octets = bz2.decompress(octets)
    elif octets[:2] == b"\x1f\x8b":
        octets = gzip.decompress(octets)
    elif octets[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(octets)) as z:
            octets = z.read(z.namelist()[0])
    texte = octets.decode("utf-8-sig", "replace")
    entete = texte.split("\n", 1)[0]
    lecteur = csv.DictReader(io.StringIO(texte), delimiter=max(",;\t|", key=entete.count))
    colonnes = {c.strip().lower(): c for c in lecteur.fieldnames or []}

    def colonne(*noms):
        return next((colonnes[n] for n in noms if n in colonnes), None)

    numero = next((v for k, v in colonnes.items() if "prix-carburants" in k), None) or colonne("ref", "id", "reference")
    c_lat, c_lng = colonne("lat", "latitude", "y"), colonne("lon", "lng", "long", "longitude", "x")
    noms = [c for c in (colonne("brand"), colonne("name"), colonne("operator")) if c]
    osm = colonne("osm_id", "id_osm", "osm")
    if not (numero and c_lat and c_lng):
        raise ValueError(f"colonnes inconnues : {', '.join(colonnes)[:200]}")
    lignes = []
    for r in lecteur:
        n = (r.get(numero) or "").strip()
        if not (n.isascii() and n.isdigit()) or (osm and not (r.get(osm) or "").strip()):
            continue                                # pas rapprochée d'OpenStreetMap : sa position est celle de l'État
        try:
            lat, lng = float(r[c_lat]), float(r[c_lng])
        except (TypeError, ValueError):
            continue
        if abs(lat) <= 90 and abs(lng) <= 180:
            lignes.append((str(int(n)), next((r[c].strip() for c in noms if (r.get(c) or "").strip()), ""), lat, lng))
    return lignes


# ------------------------------------------------------------------ recherche dans OpenStreetMap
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
                points.append({"lat": ou["lat"], "lng": ou["lon"], "numero": (t.get("ref:FR:prix-carburants") or "").lstrip("0"),
                               "nom": t.get("brand") or t.get("name") or t.get("operator")})
        if points:
            return points
    _osm_en_panne = time.monotonic() + PAUSE_OSM
    return []


def _rapprocher(stations: list[dict], pois: list[dict]) -> dict:
    """{numéro: point d'OpenStreetMap}. Le numéro officiel d'abord ; sinon la même enseigne à moins de 600 m ou
    le point le plus proche à moins de 300 m. Un point ne sert qu'une fois : deux stations voisines ne se confondent pas."""
    par_numero = {p["numero"]: p for p in pois if p.get("numero")}
    sortie = {s["id"]: par_numero[s["id"]] for s in stations if s["id"] in par_numero}
    libres = [p for p in pois if not p.get("numero")]
    prises = [(s["lat"], s["lng"]) for s in stations if s["id"] not in sortie and s["cherchee"] and s["precise"]]
    libres = [p for p in libres if not any(distance_km(a, b, p["lat"], p["lng"]) < .05 for a, b in prises)]
    couples = []
    for s in stations:
        if s["id"] in sortie or s["cherchee"]:
            continue
        nom = sans_accent(s["nom"])
        chaine = next((c for c in CHAINES if c in nom), None)
        for i, p in enumerate(libres):
            d = distance_km(s["lat"], s["lng"], p["lat"], p["lng"])
            meme = bool(chaine and chaine in sans_accent(p["nom"]))
            if d <= (0.6 if meme else 0.3):
                couples.append((d - (0.4 if meme else 0), s["id"], i))
    servis = set()
    for _, numero, i in sorted(couples):
        if numero not in sortie and i not in servis:
            sortie[numero] = libres[i]
            servis.add(i)
    return sortie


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
