"""Ce qui est arrivé en 0.10.0 : la saisie en une fois, la vraie consommation, les stations bien placées,
un seul nom par station, les rappels, les pneus, le dossier de vente."""
from __future__ import annotations

import bz2
import io
import json
import random
import shutil
import sqlite3
import subprocess
from datetime import date, timedelta

import pytest
from pypdf import PdfReader
from test_corrections import faux, site  # noqa: F401 : fixtures
from test_fuellog import LEA, NOE, ROOT, claude, ouvrir, vieille_base  # noqa: F401 : claude et ouvrir sont des fixtures

POMPE = {"date": "2026-01-02", "type": "SP95", "total": 60, "litres": 34, "vehicule_id": 1}


def _pompe(site, **p):
    r = site.c.post("/api/pleins/pompe", json={**POMPE, **p}, headers=site.noe)
    return r.status_code, r.get_json()


# ---------------------------------------------------------------- une seule saisie
def test_pompe_ferme_et_ouvre(site):
    code, r = _pompe(site, compteur=8290, autonomieRestante=45, station="Super U", station_id="30220001")
    assert code == 200 and r["ferme"] == 1011
    assert site.sql("SELECT kmTotal, estimRestante FROM pleins WHERE id=1011") == [(8290, 45)]
    assert site.sql("SELECT kmDepart, kmTotal, prixL, station_id FROM pleins WHERE id=?", r["id"]) == [(8290, None, 1.765, "30220001")]


def test_pompe_sans_compteur_comme_avant(site):
    _, r = _pompe(site)
    assert r["ferme"] is None and site.sql("SELECT kmDepart FROM pleins WHERE id=?", r["id"]) == [(7600,)]
    assert site.sql("SELECT kmTotal FROM pleins WHERE id=1011") == [(None,)]


def test_pompe_refus_ne_change_rien(site):
    code, r = _pompe(site, compteur=7600)
    assert code == 400 and "7600" in r["error"]
    assert site.compte("pleins") == 12 and site.sql("SELECT kmTotal FROM pleins WHERE id=1011") == [(None,)]
    code, r = _pompe(site, vehicule_id=2)
    assert code == 400 and "compteur" in r["error"]            # premier plein du scooter


def test_pompe_renvoyee_une_seule_fois(site):
    a, b = (_pompe(site, compteur=8290, cle="abc")[1] for _ in range(2))
    assert a["id"] == b["id"] and b["deja"] and site.compte("pleins") == 13


def test_pompe_plein_oublie_d_avant(site):
    """Un plein daté d'avant celui qui attend ne le ferme pas."""
    _, r = _pompe(site, date="2025-11-20", compteur=9000)
    assert r["ferme"] is None and site.sql("SELECT kmTotal FROM pleins WHERE id=1011") == [(None,)]


# ---------------------------------------------------------------- la vraie consommation
def _p(i, depart, fin, litres, complet=1, total=None, vehicule=1):
    return {"id": i, "vehicule_id": vehicule, "date": f"2026-01-{i:02d}", "kmDepart": depart, "kmTotal": fin, "litres": litres,
            "total": litres * 2 if total is None else total, "estPlein": complet, "prixL": 2, "estimPlein": None, "estimRestante": None}


def test_conso_de_plein_a_plein():
    from app.metier import statistiques, trajets
    liste = [_p(1, 1000, 1700, 45), _p(2, 1700, 1900, 15, complet=0), _p(3, 1900, 2000, 20), _p(4, 2000, None, 7)]
    t = trajets(liste)
    assert set(t) == {3, 4}
    assert t[3]["km"] == 900 and t[3]["litres"] == 35 and round(t[3]["conso"], 2) == 3.89      # l'ajout compte
    assert round(t[4]["conso"], 1) == 7.0                                                       # connu dès la saisie
    s = statistiques(liste)
    assert s["consommation_moyenne_l_100km"] == 4.2 and s["cout_moyen_eur_100km"] == 8.4        # 42 L pour 1 000 km
    assert statistiques(liste[2:], liste)["consommation_moyenne_l_100km"] == 4.2


@pytest.mark.parametrize("milieu", [
    _p(2, 1700, 1900, 0, complet=0), _p(2, 1750, 1900, 15, complet=0), _p(2, None, 1900, 15, complet=0), _p(2, 1700, None, 15, complet=0)])
def test_conso_inconnue_plutot_que_fausse(milieu):
    from app.metier import trajets
    assert trajets([_p(1, 1000, 1700, 45), milieu, _p(3, 1900, 2000, 20)]) == {}


def test_conso_ne_melange_pas_les_vehicules():
    from app.metier import trajets
    t = trajets([_p(1, 1000, 1500, 30), _p(2, 90000, 90100, 5, vehicule=2), _p(3, 1500, None, 30)])
    assert set(t) == {3} and t[3]["conso"] == 6


# ---------------------------------------------------------------- stations bien placées
FICHIER = ("osm_id,ref:FR:prix-carburants,name,brand,lat,lon\n"
           "n1,30220001,Station,Super U,43.6000,4.2000\n"        # l'État la place à 43.56, 4.19
           ",30220002,,,43.57,4.19\n"                             # pas rapprochée : position de l'État
           "n3,30999999,Relais,,43.6010,4.2300\n") + "".join(f"n{i},{i},X,X,48,2\n" for i in range(1, 1001))


def _ref(site, faux, contenu=FICHIER.encode()):
    faux.fichier = contenu
    return site.c.get("/api/stations?lat=43.6001&lng=4.2001&noms=1", headers=site.noe).get_json()["stations"]


@pytest.mark.parametrize("contenu", [FICHIER.encode(), bz2.compress(FICHIER.encode()), FICHIER.replace(",", ";").encode()])
def test_position_du_fichier_national(site, faux, contenu):
    s = _ref(site, faux, contenu)[0]
    assert (s["id"], s["nom"], s["m"], s["precise"]) == ("30220001", "Super U Aigues-Mortes", 14, True)
    assert s["prix"]["E10"] == 1.7


def test_station_que_l_etat_place_ailleurs(site, faux):
    _ref(site, faux)
    assert any("30999999" in g["where"] for g in faux.gouv)      # demandée par son numéro


def test_fichier_national_change_de_forme(site, faux):
    s = _ref(site, faux, b"une,autre,forme\n1,2,3\n")
    assert len(s) == 2 and site.sql("SELECT COUNT(*) FROM stations_ref") == [(0,)]      # les autres sources servent
    n = len(faux.gouv)
    _ref(site, faux)
    assert site.sql("SELECT COUNT(*) FROM stations_ref") == [(0,)] and len(faux.gouv) == n   # pas redemandé tout de suite


def test_ici_trouve_la_station_et_son_prix(site, faux):
    _ref(site, faux)
    r = site.c.get("/api/stations/ici?lat=43.6002&lng=4.2002&precision=20", headers=site.noe).get_json()
    assert r["sure"] and r["stations"][0]["nom"] == "Super U Aigues-Mortes" and r["stations"][0]["prix"]["E10"] == 1.7
    r = site.c.get("/api/stations/ici?lat=43.6100&lng=4.2002&precision=20", headers=site.noe).get_json()
    assert not r["sure"] and r["stations"]                       # à 1 km : proposée, pas choisie
    assert not site.c.get("/api/stations/ici?lat=44.5&lng=4.2", headers=site.noe).get_json()["stations"]


def test_position_corrigee_a_la_main(site, faux):
    a = "/api/stations/30220002/position"
    assert site.c.put(a, json={"lat": 43.61, "lng": 4.21}, headers=site.noe).status_code == 200
    def lire(qui):
        return {s["id"]: s for s in site.c.get("/api/stations?lat=43.61&lng=4.21", headers=qui).get_json()["stations"]}["30220002"]
    assert lire(site.noe)["m"] == 0 and lire(site.noe)["source"] == "moi"
    assert lire(site.qui(LEA))["m"] > 1000                       # chacun ses corrections
    site.c.delete(a, headers=site.noe)
    assert lire(site.noe)["m"] > 1000
    assert site.c.put(a, json={"lat": "x"}, headers=site.noe).status_code == 400


def test_deux_stations_voisines_ne_se_confondent_pas():
    from app.stations import _rapprocher
    base = {"cherchee": False, "precise": False, "nom": "Station Ville"}
    s = [{"id": "1", "lat": 43.0, "lng": 4.0, **base}, {"id": "2", "lat": 43.001, "lng": 4.0, **base}]
    r = _rapprocher(s, [{"lat": 43.0005, "lng": 4.0, "nom": "Total", "numero": "2"}, {"lat": 43.0011, "lng": 4.0, "nom": "Esso", "numero": ""}])
    assert r["2"]["nom"] == "Total" and r["1"]["nom"] == "Esso"


def test_nom_donne_par_la_personne(site, faux):
    _pompe(site, compteur=8290, station="Mon petit U", station_id="30220001")
    _ref(site, faux)
    r = site.c.get("/api/stations/ici?lat=43.6&lng=4.2", headers=site.noe).get_json()
    assert r["stations"][0]["nom"] == "Mon petit U"


# ---------------------------------------------------------------- un seul nom par station
def test_regrouper_les_noms(site):
    noms = ["Total Nîmes", "Total Nîmes", "Total, Nîmes", "Total nimes", "Super U", "Super U Aigues-Mortes", "Super U Le Grau",
            "La Grande motte", "Total La Grande-Motte", "Lecler", "Leclerc"]
    for n in noms:
        site.c.post("/api/pleins", json={**POMPE, "station": n}, headers=site.noe)
    r = site.c.get("/api/stations/noms", headers=site.noe).get_json()
    props = {p[0]: set(p[1:]) for p in r["propositions"]}
    assert props.pop("Total Nîmes") == {"Total, Nîmes", "Total nimes"}
    assert {"Total La Grande-Motte", "La Grande motte"} in [{k} | v for k, v in props.items()]
    assert {"Lecler", "Leclerc"} in [{k} | v for k, v in props.items()] and len(props) == 2      # « Super U » : on ne sait pas lequel
    avant = site.c.post("/api/stations/noms", json={"noms": ["Total, Nîmes", "Total nimes"], "vers": "Total Nîmes"},
                        headers=site.noe).get_json()["avant"]
    assert len(avant) == 2 and site.sql("SELECT COUNT(*) FROM pleins WHERE station='Total Nîmes'") == [(4,)]
    assert list((site.base.parent / "sauvegardes").glob("*avant-regroupement*"))
    site.c.post("/api/stations/noms", json={"remettre": avant}, headers=site.noe)
    assert site.sql("SELECT COUNT(*) FROM pleins WHERE station='Total Nîmes'") == [(2,)]


# ---------------------------------------------------------------- rappels
def _rappel(site, **r):
    rep = site.c.post("/api/rappels", json={"vehicule_id": 1, **r}, headers=site.noe)
    return rep.get_json()["ids"][0] if rep.status_code == 200 else rep.get_json()["error"]


def _liste(site):
    return {r["nom"]: r for r in site.c.get("/api/rappels", headers=site.noe).get_json()}


def test_rappel_tous_les_premiers_du_mois(site):
    auj = date.today()
    rid = _rappel(site, nom="Pression", date_prevue=auj.replace(day=1).isoformat(), tous_les_mois=1)
    assert _liste(site)["Pression"]["etat"] == "passe"
    r = site.c.post(f"/api/rappels/{rid}/fait", json={}, headers=site.noe).get_json()
    suivant = date.fromisoformat(r["date_prevue"])
    assert suivant.day == 1 and suivant > auj and (suivant - auj).days <= 31
    site.c.delete(f"/api/rappels/{rid}/fait", json=r["avant"], headers=site.noe)
    assert _liste(site)["Pression"]["date_prevue"] == auj.replace(day=1).isoformat()


def test_rappel_au_kilometrage(site):
    rid = _rappel(site, nom="Vidange", km_prevu=8400, tous_les_km=20000)
    assert _liste(site)["Vidange"]["etat"] == "bientot" and _liste(site)["Vidange"]["reste_km"] == 800
    r = site.c.post(f"/api/rappels/{rid}/fait", json={"km": 8300}, headers=site.noe).get_json()
    assert r["km_prevu"] == 28300 and _liste(site)["Vidange"]["etat"] == "ok"
    # 600 km par mois dans la base d'essai : la date estimée est loin, mais elle existe
    assert date.fromisoformat(_liste(site)["Vidange"]["vers"]) > date.today() + timedelta(days=700)


def test_rappel_unique_et_delai_long(site):
    demain = (date.today() + timedelta(days=1)).isoformat()
    rid = _rappel(site, nom="Carte grise", date_prevue=demain)
    assert site.c.post(f"/api/rappels/{rid}/fait", json={}, headers=site.noe).get_json()["actif"] is False and not _liste(site)
    rid = _rappel(site, nom="CT", date_prevue=(date.today() + timedelta(days=60)).isoformat(), tous_les_mois=24)
    r = site.c.post(f"/api/rappels/{rid}/fait", json={}, headers=site.noe).get_json()       # deux mois en avance
    assert (date.fromisoformat(r["date_prevue"]) - date.today()).days in (730, 731)


def test_dans_n_mois():
    from app.rappels import dans_n_mois
    assert dans_n_mois(date(2026, 1, 31), 1) == date(2026, 2, 28) and dans_n_mois(date(2026, 12, 1), 1) == date(2027, 1, 1)


@pytest.mark.parametrize("r", [{}, {"nom": "x"}, {"nom": "x", "tous_les_mois": 1}, {"nom": "x", "tous_les_km": 5}, {"nom": "x", "km_prevu": -1}])
def test_rappel_refuse(site, r):
    assert isinstance(_rappel(site, **r), str) and not _liste(site)


def test_chacun_ses_rappels_et_ses_pneus(site):
    rid = _rappel(site, nom="A", km_prevu=9000)
    lea = site.qui(LEA)
    assert site.c.get("/api/rappels", headers=lea).get_json() == []
    assert site.c.post(f"/api/rappels/{rid}/fait", json={}, headers=lea).status_code == 400
    assert site.c.put(f"/api/rappels/{rid}", json={"nom": "B", "km_prevu": 1}, headers=lea).status_code == 404
    site.c.delete(f"/api/rappels/{rid}", headers=lea)
    assert "A" in _liste(site)


# ---------------------------------------------------------------- pneus, dossier, données
PNEUS = {"vehicule_id": 1, "position": "Avant", "marque": "Michelin", "pose_le": "2025-06-01", "pose_km": 4000, "cout": 160}


def test_pneus(site):
    pid = site.c.post("/api/pneus", json=PNEUS, headers=site.noe).get_json()["id"]
    assert site.c.get("/api/pneus?vehicule=1", headers=site.noe).get_json()[0]["km"] == 3600
    assert site.c.put(f"/api/pneus/{pid}", json={**PNEUS, "retire_km": 7000}, headers=site.noe).status_code == 400
    site.c.put(f"/api/pneus/{pid}", json={**PNEUS, "retire_km": 7000, "retire_le": "2025-12-01"}, headers=site.noe)
    assert site.c.get("/api/pneus?vehicule=1", headers=site.noe).get_json()[0]["km"] == 3000


def test_dossier_de_vente(site):
    site.c.post("/api/pneus", json=PNEUS, headers=site.noe)
    def pdf(factures):
        r = site.c.get(f"/api/dossier-vente/pdf?vehicule=1&factures={factures}", headers=site.noe)
        return PdfReader(io.BytesIO(r.data)).pages
    texte = " ".join(p.extract_text() for p in pdf(0)).replace("\xa0", " ")
    assert "7 600 km" in texte and "6,7 L" in texte and "Michelin" in texte and "Vidange" in texte
    assert "1,75" not in texte and "840" not in texte            # jamais les dépenses de carburant
    assert len(pdf(1)) == len(pdf(0)) + 1
    assert site.c.get("/api/dossier-vente/pdf?vehicule=1", headers=site.qui(LEA)).status_code == 400


def test_export_puis_import(site):
    _rappel(site, nom="Vidange", km_prevu=8400, tous_les_km=20000)
    site.c.post("/api/pneus", json=PNEUS, headers=site.noe)
    site.c.put("/api/stations/30220002/position", json={"lat": 43.61, "lng": 4.21}, headers=site.noe)
    _pompe(site, compteur=8290, station="U", station_id="30220001")
    sauvegarde = site.c.get("/api/donnees/backup", headers=site.noe).get_json()
    def importer(d):
        return site.c.post("/api/donnees/import", json={"donnees": d, "confirmer": True}, headers=site.noe).status_code
    vieux = {k: v for k, v in sauvegarde.items() if k not in ("rappels", "pneus", "stations_places")}
    for contenu in (sauvegarde, vieux):                          # une sauvegarde d'avant n'efface pas les rappels
        assert importer(contenu) == 200
        assert _liste(site)["Vidange"]["km_prevu"] == 8400 and site.compte("pneus") == 1
        clio = site.sql("SELECT id FROM vehicules WHERE nom='Clio'")[0][0]
        assert site.sql("SELECT vehicule_id FROM rappels UNION ALL SELECT vehicule_id FROM pneus") == [(clio,), (clio,)]
        assert site.sql("SELECT station_id FROM pleins WHERE station='U'") == [("30220001",)]
        assert site.compte("stations_places") == 1


def test_vehicule_supprime_garde_ses_rappels(site):
    _rappel(site, nom="A", km_prevu=9000)
    site.c.delete("/api/vehicules/1", headers=site.noe)
    assert _liste(site)["A"]["vehicule_id"] == 2


def test_colonne_ajoutee_avec_copie(ouvrir, tmp_path):  # noqa: F811
    vieille_base(tmp_path / "data")
    s = ouvrir()
    assert s.sql("SELECT station_id FROM pleins LIMIT 1") == [(None,)]
    copie = next((s.base.parent / "sauvegardes").glob("*avant-nouvelle-table*"), None)
    assert copie and "station_id" not in [c[1] for c in sqlite3.connect(copie).execute("PRAGMA table_info(pleins)")]


# ---------------------------------------------------------------- Claude
def test_claude_plein_en_une_fois(claude):  # noqa: F811
    s, pour = claude
    noe = pour(NOE)
    r = noe("ajouter_plein", vehicule_id=1, compteur=8290, autonomie_restante=40, total=81.65, litres=44.62, station="Leclerc")
    assert r["plein"]["prix_litre_eur"] == 1.83 and r["plein"]["consommation_l_100km"] == 6.5
    assert r["plein_d_avant_ferme"]["km_parcourus"] == 690
    assert noe("ajouter_rappel", nom="Vidange", km_prevu=9000, tous_les_km=20000, vehicule_id=1)["id"]
    rappel = noe("voir_rappels", vehicule_id=1)["rappels"][0]
    assert rappel["etat"] == "bientot" and noe("rappel_fait", id=rappel["id"], km=8290)["prochain_km"] == 28290
    assert "ERREUR" in pour(LEA)("rappel_fait", id=rappel["id"])


# ---------------------------------------------------------------- mêmes calculs à l'écran et sur le serveur
@pytest.mark.skipif(shutil.which("node") is None, reason="node absent")
def test_trajets_identiques_en_js():
    from app.metier import trajets
    hasard, listes = random.Random(7), []
    for _ in range(200):
        km, liste = 1000, []
        for i in range(1, 12):
            fin = km + hasard.randrange(50, 900)
            depart = km if hasard.random() > .1 else hasard.choice([None, km + 40])
            liste.append(_p(i, depart, fin if i < 11 else None, hasard.choice([0, 12.5, 40, 44.31]), hasard.choice([0, 1, 1])))
            km = fin
        listes.append(liste)
    code = (ROOT / "app/static/js/calculs.js").read_text() + (
        ";let faits={};console.log(JSON.stringify(JSON.parse(require('fs').readFileSync(0)).map(trajets)))")
    js = json.loads(subprocess.run(["node", "-e", code], input=json.dumps(listes), capture_output=True, text=True, check=True).stdout)
    for liste, ecran in zip(listes, js):
        serveur = trajets(liste)
        assert set(serveur) == {int(k) for k in ecran}
        for k, t in serveur.items():
            assert ecran[str(k)] == pytest.approx(t)
