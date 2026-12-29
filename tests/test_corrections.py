"""Les défauts corrigés en 0.9.3 : attente, écritures inutiles, valeurs impossibles, factures, stations."""
from __future__ import annotations

import io
import json
import re
import sqlite3
import threading

import pytest
import requests
from PIL import Image
from pypdf import PdfReader
from test_fuellog import LEA, NOE, PNG, claude, ouvrir, vieille_base  # noqa: F401 : claude et ouvrir sont des fixtures

PLEIN = {"date": "2026-01-02", "type": "SP95", "kmDepart": 7600, "total": 60, "litres": 34, "prixL": 1.76, "vehicule_id": 1}


@pytest.fixture
def site(ouvrir, tmp_path):  # noqa: F811
    vieille_base(tmp_path / "data")
    s = ouvrir()
    s.noe = s.qui(NOE, True)
    s.c.get("/", headers=s.noe)
    return s


def _photo(largeur, hauteur, sens=1) -> bytes:
    exif = Image.Exif()
    exif[0x0112] = sens                 # 6 = photo d'iPhone tenue droite, enregistrée couchée
    tampon = io.BytesIO()
    Image.new("RGB", (largeur, hauteur), "navy").save(tampon, "JPEG", exif=exif)
    return tampon.getvalue()


# ---------------------------------------------------------------- démarrage et base
def test_page_arrive_avec_ses_donnees(site):
    page = site.c.get("/", headers=site.noe).get_data(as_text=True)
    depart = json.loads(re.search(r'id="fl-contexte">(.*?)</script>', page, re.S)[1])["depart"]
    assert len(depart["pleins"]) == 12 and [v["nom"] for v in depart["vehicules"]] == ["Clio", "Scooter"]
    assert depart["pleins"] == site.c.get("/api/pleins", headers=site.noe).get_json()
    assert '<script src="/app-static/vendor' not in page       # graphiques et carte : chargés par les écrans qui s'en servent


def test_lire_n_ecrit_rien(site):
    """Une page ouverte pendant qu'une autre écrit ne doit pas attendre la base."""
    db = sqlite3.connect(site.base)
    db.execute("BEGIN IMMEDIATE")
    try:
        fini = []
        fil = threading.Thread(target=lambda: fini.append(site.c.get("/api/pleins", headers=site.noe).status_code))
        fil.start()
        fil.join(3)
        assert fini == [200]
    finally:
        db.rollback()
        db.close()
        fil.join()


def test_role_et_visite_restent_a_jour(site):
    site.sql("SELECT 1")
    db = sqlite3.connect(site.base)
    db.execute("UPDATE comptes SET vu_le = '2020-01-01 00:00:00' WHERE id = 1")
    db.commit()
    db.close()
    site.c.get("/api/pleins", headers=site.qui(NOE, False))
    assert site.sql("SELECT role, vu_le > '2026' FROM comptes WHERE id = 1") == [("membre", 1)]


def test_nouvelle_table_apres_une_copie(ouvrir, tmp_path):  # noqa: F811
    vieille_base(tmp_path / "data")
    db = sqlite3.connect(tmp_path / "data/fuellog.db")
    db.execute("DROP TABLE stations_osm")
    db.close()
    ouvrir()
    assert list((tmp_path / "data/sauvegardes").glob("*avant-nouvelle-table*"))


def test_effacer_garde_une_copie(site, tmp_path):
    site.c.delete("/api/pleins?vehicule=1", headers=site.noe)
    assert site.compte("pleins") == 0
    copie = next((tmp_path / "data/sauvegardes").glob("*avant-effacement*"))
    assert sqlite3.connect(copie).execute("SELECT COUNT(*) FROM pleins").fetchone() == (12,)


# ---------------------------------------------------------------- pleins
@pytest.mark.parametrize("faux", [{"date": None}, {"date": "2026-13-40"}, {"type": ""}, {"total": -4}, {"total": "beaucoup"},
                                  {"litres": 1e9}, {"kmDepart": 12.5}, {"kmTotal": 7600}, {"kmTotal": 5}, {"total": float("nan")}])
def test_plein_impossible_refuse(site, faux):
    avant = site.sql("SELECT * FROM pleins ORDER BY id")
    for r in (site.c.post("/api/pleins", json={**PLEIN, **faux}, headers=site.noe),
              site.c.put("/api/pleins/1000", json={**PLEIN, **faux}, headers=site.noe)):
        assert r.status_code == 400 and r.get_json()["error"], r.data
    assert site.sql("SELECT * FROM pleins ORDER BY id") == avant


def test_absent_ne_dit_pas_enregistre(site):
    assert site.c.put("/api/pleins/1", json=PLEIN, headers=site.noe).status_code == 404
    assert site.c.patch("/api/pleins/1", json={"kmTotal": 9999}, headers=site.noe).status_code == 400
    assert site.c.put("/api/vehicules/99", json={"nom": "x"}, headers=site.noe).status_code == 404
    assert site.c.put("/api/vehicules/1", json={"nom": " "}, headers=site.noe).status_code == 400
    assert site.c.get("/api/rien", headers=site.noe).get_json()["error"]


def test_km_jamais_comptes_deux_fois(site):
    """Deux pleins saisis pendant que le premier attend : ils repartent du kilométrage atteint."""
    ids = [site.c.post("/api/pleins", json={**PLEIN, "date": d}, headers=site.noe).get_json()["id"]
           for d in ("2026-01-02", "2026-01-09")]
    r = site.c.patch("/api/pleins/1011", json={"kmTotal": 8200, "estimRestante": 30}, headers=site.noe).get_json()
    assert r["suivants"] == 2
    assert site.c.patch(f"/api/pleins/{ids[0]}", json={"kmTotal": 8900, "estimRestante": 30}, headers=site.noe).get_json()["suivants"] == 1
    assert site.sql("SELECT kmDepart, kmTotal FROM pleins WHERE id IN (?, ?, 1011) ORDER BY date", *ids) == \
        [(7600, 8200), (8200, 8900), (8900, None)]


def test_meme_jour_dans_l_ordre_du_compteur(site):
    for km in (9000, 8000):
        site.c.post("/api/pleins", json={**PLEIN, "kmDepart": km}, headers=site.noe)
    assert [p["kmDepart"] for p in site.c.get("/api/pleins", headers=site.noe).get_json()][-2:] == [8000, 9000]


def test_csv_ne_calcule_pas_la_conso_d_un_ajout(site):
    site.c.put("/api/pleins/1000", json={**PLEIN, "date": "2025-01-03", "kmDepart": 1000, "kmTotal": 1600, "estPlein": 0},
               headers=site.noe)
    lignes = site.c.get("/api/donnees/csv/pleins?vehicule=1", headers=site.noe).get_data(as_text=True).split("\r\n")
    conso = [ligne.split(";")[11] for ligne in lignes[1:5]]
    assert conso == ["", "", "6,67", "6,67"]                   # il faut deux pleins complets pour mesurer


# ---------------------------------------------------------------- factures
def test_miniature_et_garde(site, tmp_path):
    r = site.c.post("/api/entretiens/5/fichiers", headers=site.noe, content_type="multipart/form-data",
                    data={"fichiers": [(io.BytesIO(_photo(3000, 2000, 6)), "a.jpg", "image/jpeg"),
                                       (io.BytesIO(b"x"), "notes.txt", "text/plain")]}).get_json()
    assert r["count"] == 1 and r["refuses"] == ["notes.txt"]
    nom = site.sql("SELECT filename FROM entretien_fichiers ORDER BY id DESC")[0][0]
    entiere, mini = (site.c.get(f"/uploads/{nom}{q}", headers=site.noe) for q in ("", "?mini=1"))
    assert len(mini.data) * 5 < len(entiere.data)
    assert Image.open(io.BytesIO(mini.data)).size == (171, 256)            # remise droite
    assert mini.headers["Cache-Control"] == "private, max-age=31536000, immutable"
    assert site.c.get(f"/uploads/{nom}?mini=1", headers=site.qui(LEA)).status_code == 404
    site.c.delete("/api/entretiens/5", headers=site.noe)
    assert not list((tmp_path / "data").rglob(f"{nom}*"))


def test_facture_illisible_montre_l_original(site, tmp_path):
    (tmp_path / "data/uploads/a1.png").write_bytes(b"pas une image")
    assert site.c.get("/uploads/a1.png?mini=1", headers=site.noe).data == b"pas une image"
    r = site.c.get("/api/entretiens/export/pdf?vehicule=1", headers=site.noe)
    assert "n'a pas pu être ajoutée" in PdfReader(io.BytesIO(r.data)).pages[1].extract_text()


def test_pdf_accents_et_photo_entiere(site):
    texte = "Remplacé l’embrayage, 2 bougies… œillet à 12 €"
    site.c.put("/api/entretiens/5", headers=site.noe,
               json={"date": "2025-02-01", "km": 1500, "categorie": "Révision", "cout": 1129.9, "commentaire": texte})
    site.c.post("/api/entretiens/5/fichiers", headers=site.noe, content_type="multipart/form-data",
                data={"fichiers": (io.BytesIO(_photo(1000, 4000)), "haute.jpg", "image/jpeg")})
    pages = PdfReader(io.BytesIO(site.c.get("/api/entretiens/export/pdf?vehicule=1", headers=site.noe).data)).pages
    assert len(pages) == 3                       # le récapitulatif et une page par photo
    recap = " ".join(pages[0].extract_text().split())
    assert texte in recap and "Révision" in recap and "1 129,90 €" in recap


def test_envoi_trop_gros(site):
    site.app.config["MAX_CONTENT_LENGTH"] = 1000
    r = site.c.post("/api/entretiens/5/fichiers", headers=site.noe, content_type="multipart/form-data",
                    data={"fichiers": (io.BytesIO(PNG), "f.png", "image/png")})
    assert r.status_code == 413 and "64 Mo" in r.get_json()["error"]


# ---------------------------------------------------------------- stations
class Faux:
    """L'API de l'État et OpenStreetMap, sans réseau."""
    def __init__(self, monkeypatch):
        from app import stations
        monkeypatch.setattr(stations, "_garde", {})
        monkeypatch.setattr(stations, "_osm_en_panne", 0.0)
        self.gouv, self.osm, self.panne_osm, self.tri_refuse, self.fichier = [], [], False, False, None
        monkeypatch.setattr(requests, "get", self.get)
        monkeypatch.setattr(requests, "post", self.post)

    @staticmethod
    def _rep(code, corps):
        r = requests.Response()
        r.status_code, r._content = code, json.dumps(corps).encode()
        return r

    def get(self, url, params=None, **_):
        if "data.gouv.fr" in url:
            r = self._rep(200 if self.fichier else 503, {})
            r._content = self.fichier or b""
            return r
        self.gouv.append(params)
        if self.tri_refuse and "order_by" in params:
            return self._rep(400, {"error_code": "ODSQLError"})
        return self._rep(200, {"results": [
            {"id": 30220001 + i, "geom": {"lat": 43.56 + i / 100, "lon": 4.19}, "ville": "Aigues-Mortes", "adresse": f"{i} rue",
             "cp": "30220", "e10_prix": 1.7 + i / 100, "e10_maj": "2026-12-27T08:00:00+00:00"} for i in (1, 0)
            if not params["where"].startswith("id IN") or str(30220001 + i) in params["where"]]})

    def post(self, url, data=None, **_):
        self.osm.append(data["data"])
        if self.panne_osm:
            raise requests.ConnectionError("panne")
        return self._rep(200, {"elements": [{"type": "node", "lat": 43.5601, "lon": 4.1901, "tags": {"name": "Super U"}}]})


@pytest.fixture
def faux(monkeypatch):
    return Faux(monkeypatch)


def test_stations_prix_puis_noms(site, faux):
    a = "/api/stations?lat=43.5601&lng=4.1902"
    r = site.c.get(a, headers=site.noe).get_json()
    assert r["noms_a_chercher"] and not faux.osm and [s["prix"]["E10"] for s in r["stations"]] == [1.7, 1.71]
    assert r["stations"][0]["maj"]["E10"].startswith("2026-12-27")
    assert faux.gouv[0]["order_by"] == "distance(geom, GEOM'POINT(4.19 43.56)')"
    r = site.c.get(a + "&noms=1", headers=site.noe).get_json()
    assert [s["nom"] for s in r["stations"]] == ["Super U Aigues-Mortes", "Station Aigues-Mortes"] and not r["noms_a_chercher"]
    r = site.c.get(a, headers=site.noe).get_json()             # retenu, même celle qu'OpenStreetMap ne connaît pas
    assert r["stations"][0]["nom"] == "Super U Aigues-Mortes" and not r["noms_a_chercher"]
    assert len(faux.gouv) == 1 and len(faux.osm) == 1


def test_stations_pannes(site, faux, monkeypatch):
    faux.tri_refuse = faux.panne_osm = True
    a = "/api/stations?lat=43.56&lng=4.19&noms=1"
    r = site.c.get(a, headers=site.noe)
    assert r.status_code == 200 and len(r.get_json()["stations"]) == 2 and r.get_json()["noms_a_chercher"]
    site.c.get(a, headers=site.noe)
    assert len(faux.osm) == 2                                  # les deux serveurs une fois, puis une pause
    assert site.sql("SELECT COUNT(*) FROM stations_osm") == [(0,)]

    def coupe(*_, **__):
        raise requests.ConnectionError("HTTPSConnectionPool(host='data.economie.gouv.fr')")
    monkeypatch.setattr(requests, "get", coupe)
    r = site.c.get("/api/stations?lat=48&lng=2", headers=site.noe)
    assert r.status_code == 502 and "HTTPS" not in r.get_json()["error"]


@pytest.mark.parametrize("q", ["lat=nan&lng=4", "lat=95&lng=4", "lat=43", "lat=43&lng=4&rayon=nan"])
def test_position_illisible(site, faux, q):
    assert site.c.get("/api/stations?" + q, headers=site.noe).status_code == 400
    assert not faux.gouv


def test_favoris_prix_du_jour(site, faux):
    assert site.c.post("/api/favoris", json={"nom": "sans numéro"}, headers=site.noe).status_code == 400
    site.c.post("/api/favoris", json={"id": "30220001", "nom": "Mon U", "prix": {"E10": 1.9}}, headers=site.noe)
    f = {f["id"]: f for f in site.c.get("/api/favoris/refresh-prix", headers=site.noe).get_json()}
    assert f["30220001"]["prix"] == {"E10": 1.7} and f["30220001"]["nom"] == "Mon U"
    assert f["44000001"]["prix"] == {"SP95": 1.8}              # absente de la réponse : son dernier prix reste


def test_claude_complete_et_corrige_le_suivant(claude):  # noqa: F811
    s, pour = claude
    noe = pour(NOE)
    noe("ajouter_plein", vehicule_id=1, total=60, litres=34)
    r = noe("completer_plein", plein_id=1011, km_total=8300, autonomie_restante=30)
    assert "8300" in r["message"] and s.sql("SELECT kmDepart FROM pleins WHERE kmTotal IS NULL") == [(8300,)]
