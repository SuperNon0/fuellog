"""Ce qui ne doit jamais casser : l'identité, le partage entre comptes, les anciennes bases,
l'export et l'import, les outils de Claude.

    python -m pytest tests -q

ANCIENNES_BASES=dossier1:dossier2 (facultatif) : des dossiers data/ faits par une vraie ancienne
version (fuellog.db et uploads/), ouverts en copie avec la version d'aujourd'hui.
"""
from __future__ import annotations

import base64
import io
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TABLES = ("vehicules", "types_entretien", "pleins", "entretiens", "favoris", "entretien_fichiers")
CLE = "cle-d-essai-de-la-passerelle"
NOE, LEA = "moi@exemple.fr", "lea@exemple.fr"
PNG = (ROOT / "app/static/icones/icone-192.png").read_bytes()
X = {"X-FuelLog": "1"}


def vieille_base(dossier: Path) -> None:
    """Une base d'avant la Passerelle : mêmes tables, pas de table « comptes », tout au compte n° 1."""
    dossier.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(dossier / "fuellog.db")
    db.executescript((ROOT / "app/schema.sql").read_text(encoding="utf-8"))
    db.execute("CREATE TABLE app_settings (cle TEXT PRIMARY KEY, valeur TEXT)")
    db.execute("INSERT INTO app_settings VALUES ('admin_password_hash', 'ancien')")
    db.execute("INSERT INTO vehicules (id, compte_id, nom) VALUES (1, 1, 'Clio'), (2, 1, 'Scooter')")
    db.execute("INSERT INTO types_entretien (compte_id, nom) VALUES (1, 'Vidange')")
    for i in range(12):
        db.execute("INSERT INTO pleins (id, compte_id, vehicule_id, date, type, kmDepart, kmTotal, total, litres, prixL, "
                   "estimPlein, estimRestante) VALUES (?, 1, 1, ?, 'SP95', ?, ?, 70, 40, 1.75, 650, 40)",
                   (1000 + i, f"2025-{i + 1:02d}-03", 1000 + 600 * i, None if i == 11 else 1600 + 600 * i))
    db.execute("INSERT INTO entretiens (id, compte_id, vehicule_id, date, km, categorie, cout) "
               "VALUES (5, 1, 1, '2025-02-01', 1500, 'Vidange', 129.9)")
    db.execute("INSERT INTO entretien_fichiers (entretien_id, filename, original_name, mimetype) "
               "VALUES (5, 'a1.png', 'facture.png', 'image/png')")
    db.execute("INSERT INTO favoris (id, compte_id, nom, prix_json) VALUES ('44000001', 1, 'U', '{\"SP95\": 1.8}')")
    db.commit()
    db.close()
    (dossier / "uploads").mkdir()
    (dossier / "uploads/a1.png").write_bytes(PNG)


class Site:
    def __init__(self, app, base: Path):
        self.app, self.base, self.c = app, base, app.test_client()

    def qui(self, email: str, admin: bool = False, cle: str = CLE) -> dict:
        return {**X, "X-Site": "1", "X-Passerelle-Cle": cle, "X-Authentik-Email": email, "X-Authentik-Username": email,
                "X-Authentik-Name": email.split("@")[0], "X-Authentik-Groups": "authentik Admins" if admin else ""}

    def sql(self, q: str, *p):
        db = sqlite3.connect(self.base)
        try:
            return db.execute(q, p).fetchall()
        finally:
            db.close()

    def compte(self, table: str, compte: int = 1) -> int:
        if table == "entretien_fichiers":
            return self.sql("SELECT COUNT(*) FROM entretien_fichiers f JOIN entretiens e ON e.id = f.entretien_id "
                            "WHERE e.compte_id = ?", compte)[0][0]
        return self.sql(f"SELECT COUNT(*) FROM {table} WHERE compte_id = ?", compte)[0][0]


@pytest.fixture
def ouvrir(tmp_path, monkeypatch):
    """ouvrir(data, cle=…, dev=…) : le site sur ce dossier de données."""
    for v in ("PASSERELLE_CLE", "PASSERELLE_DEV_EMAIL", "PASSERELLE_DEV_ADMIN", "PASSERELLE_MCP_SECRET"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("PASSERELLE_SITE_JSON", str(tmp_path / "agent/site.json"))
    monkeypatch.setenv("PASSERELLE_URL_SITE", "https://fuellog.exemple.fr")

    def f(data: Path | None = None, cle: str = CLE, dev: str = "", principal: str = NOE) -> Site:
        from panel import create_app
        from panel.config import Config
        monkeypatch.setenv("PASSERELLE_CLE", cle)
        monkeypatch.setenv("PASSERELLE_DEV_EMAIL", dev)
        monkeypatch.setenv("PASSERELLE_DEV_ADMIN", "1" if dev else "")
        base = (data or tmp_path / "data") / "fuellog.db"
        conf = type("ConfEssai", (Config,), {"DATABASE_PATH": str(base), "COMPTE_PRINCIPAL": principal})
        return Site(create_app(conf), base)
    return f


# ---------------------------------------------------------------- le contrat commun
def test_contrat_et_adresses_communes(ouvrir):
    s = ouvrir(cle="", dev=NOE)
    r = s.c.get("/api/commun/contrat").get_json()
    menus = [(m["nom"], m["adresse"]) for m in r["menus"]]
    assert menus == [("Historique", "/#historique"), ("Statistiques", "/#stats"), ("Stations", "/#stations"),
                     ("Entretien", "/#entretien"), ("Estimation", "/#estimation"), ("Précision ODB", "/#precision")]
    assert sum(1 for m in r["menus"] if m.get("onglet")) == 4
    for a in ("/sante", "/statut", "/manifest.webmanifest", "/icone-192.png", "/icone-512.png", "/icone-maskable.png",
              "/apple-touch-icon.png", "/", "/parametres"):
        assert s.c.get(a).status_code == 200, a
    r = s.c.get("/")
    assert "X-Frame-Options" not in r.headers
    assert r.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"


def test_reglages_communs_passent_la_garde(ouvrir):
    s = ouvrir()
    r = s.c.put("/api/commun/reglages", json={}, headers={k: v for k, v in s.qui(NOE, True).items() if k != "X-FuelLog"})
    assert r.status_code != 403, r.get_json()
    assert s.c.post("/api/vehicules", json={"nom": "x"},
                    headers={k: v for k, v in s.qui(NOE).items() if k != "X-FuelLog"}).status_code == 403


# ---------------------------------------------------------------- identité
@pytest.mark.parametrize("chemin", ["/", "/parametres", "/api/pleins", "/api/donnees/backup", "/uploads/a1.png",
                                    "/api/commun/contrat", "/api/commun/donnees/export"])
def test_faux_entetes_refuses(ouvrir, chemin):
    s = ouvrir()
    assert s.c.get(chemin).status_code == 401
    assert s.c.get(chemin, headers=s.qui(NOE, True, cle="mauvaise-cle-mauvaise")).status_code == 401
    sans = s.qui(NOE, True)
    del sans["X-Passerelle-Cle"]
    assert s.c.get(chemin, headers=sans).status_code == 401


def test_mcp_sans_jeton_401(ouvrir):
    s = ouvrir()
    r = s.c.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401 and "WWW-Authenticate" in r.headers


def test_chacun_chez_soi(ouvrir, tmp_path):
    vieille_base(tmp_path / "data")
    s = ouvrir()
    noe, lea = s.qui(NOE, True), s.qui(LEA)
    assert s.c.get("/", headers=lea).status_code == 200          # arrivée la première, elle n'a pas le compte n° 1
    assert s.c.get("/", headers=noe).status_code == 200
    ids = dict(s.sql("SELECT email, id FROM comptes"))
    assert ids[NOE] == 1 and ids[LEA] != 1
    assert len(s.c.get("/api/pleins", headers=noe).get_json()) == 12
    assert s.c.get("/api/pleins", headers=lea).get_json() == []
    assert [v["id"] for v in s.c.get("/api/vehicules", headers=lea).get_json()] not in ([1], [2])
    assert s.c.get("/uploads/a1.png", headers=noe).status_code == 200
    assert s.c.get("/uploads/a1.png", headers=lea).status_code == 404
    # Rien des autres ne se modifie ni ne s'efface.
    s.c.delete("/api/pleins/1000", headers=lea)
    s.c.patch("/api/pleins/1011", json={"kmTotal": 99999, "estimRestante": 1}, headers=lea)
    s.c.delete("/api/entretiens/5", headers=lea)
    s.c.delete("/api/vehicules/1", headers=lea)
    s.c.delete("/api/pleins", headers=lea)
    assert s.compte("pleins") == 12 and s.compte("entretiens") == 1 and s.compte("vehicules") == 2
    assert s.sql("SELECT kmTotal FROM pleins WHERE id = 1011") == [(None,)]
    # Un plein ne se range pas dans le véhicule d'une autre personne.
    s.c.post("/api/pleins", headers=lea, json={"date": "2026-01-02", "type": "SP95", "kmDepart": 10, "total": 20,
                                               "litres": 10, "prixL": 2, "vehicule_id": 1})
    assert s.sql("SELECT COUNT(*) FROM pleins WHERE vehicule_id = 1 AND compte_id <> 1") == [(0,)]
    assert s.c.get("/api/commun/donnees/export", headers=lea).status_code == 403


# ---------------------------------------------------------------- anciennes bases
def _anciennes(tmp_path):
    vieille_base(tmp_path / "simple")
    return [tmp_path / "simple", *(Path(d) for d in os.environ.get("ANCIENNES_BASES", "").split(":") if d)]


def test_ancienne_base_rien_ne_se_perd(ouvrir, tmp_path):
    for i, source in enumerate(_anciennes(tmp_path)):
        data = tmp_path / f"copie{i}"
        shutil.copytree(source, data)
        db = sqlite3.connect(data / "fuellog.db")
        colonnes = {t: ", ".join(c[1] for c in db.execute(f"PRAGMA table_info({t})")) for t in TABLES}
        avant = {t: db.execute(f"SELECT {colonnes[t]} FROM {t} ORDER BY id").fetchall() for t in TABLES}
        neuve = not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'comptes'").fetchone()
        db.close()
        assert len(avant["pleins"]) > 10
        s = ouvrir(data)
        for a in ("/", "/parametres"):
            assert s.c.get(a, headers=s.qui(NOE, True)).status_code == 200
        apres = {t: s.sql(f"SELECT {colonnes[t]} FROM {t} ORDER BY id") for t in TABLES}
        assert apres == avant, source                    # une colonne de plus peut arriver, jamais une valeur changée
        for t in TABLES:
            assert s.compte(t) == len(avant[t]), (source, t)
        for (nom,) in s.sql("SELECT filename FROM entretien_fichiers"):
            assert s.c.get(f"/uploads/{nom}", headers=s.qui(NOE, True)).status_code == 200
        if neuve:
            assert list((data / "sauvegardes").glob("*avant-passerelle*")), source


# ---------------------------------------------------------------- export, import
def _contenu(s: Site, compte: int = 1) -> list:
    return [s.sql("SELECT date, type, kmDepart, kmTotal, total, litres, prixL, estPlein, station FROM pleins "
                  "WHERE compte_id = ? ORDER BY date, kmDepart", compte),
            s.sql("SELECT nom FROM vehicules WHERE compte_id = ? ORDER BY nom", compte),
            s.sql("SELECT date, km, categorie, cout FROM entretiens WHERE compte_id = ? ORDER BY date", compte),
            s.compte("favoris", compte), s.compte("entretien_fichiers", compte)]


def test_export_puis_import(ouvrir, tmp_path):
    vieille_base(tmp_path / "data")
    s = ouvrir()
    noe = s.qui(NOE, True)
    fichier = s.c.get("/api/commun/donnees/export", headers=noe).get_json()
    avant = _contenu(s)
    s.c.delete("/api/pleins/1000", headers=noe)
    assert _contenu(s) != avant
    r = s.c.post("/api/commun/donnees/import", json={"donnees": fichier}, headers=noe).get_json()
    assert "11 pleins" in r["apercu"] and "12 pleins" in r["apercu"]
    assert _contenu(s) != avant                                   # l'aperçu n'a rien écrit
    assert s.c.post("/api/commun/donnees/import", json={"donnees": fichier, "confirmer": True}, headers=noe).get_json()["ok"]
    assert _contenu(s) == avant
    assert list((tmp_path / "data/sauvegardes").glob("*avant-import*"))
    nom = s.sql("SELECT filename FROM entretien_fichiers")[0][0]
    assert s.c.get(f"/uploads/{nom}", headers=noe).data == PNG


def test_ancien_fichier_json(ouvrir, tmp_path):
    """Un « fuellog-backup-….json » d'avant le kit, par Mes données et par Exports (non-admin)."""
    vieille_base(tmp_path / "data")
    s = ouvrir()
    noe, lea = s.qui(NOE, True), s.qui(LEA)
    vieux = s.c.get("/api/donnees/backup", headers=noe).get_json()
    assert vieux["app"] == "fuellog" and "format" not in vieux
    avant = _contenu(s)
    r = s.c.post("/api/commun/donnees/import", json={"donnees": vieux, "confirmer": True}, headers=noe)
    assert r.status_code == 200 and _contenu(s) == avant
    r = s.c.post("/api/donnees/import", json={"donnees": vieux, "confirmer": True}, headers=lea)
    assert r.status_code == 200, r.get_json()
    lea_id = s.sql("SELECT id FROM comptes WHERE email = ?", LEA)[0][0]
    assert _contenu(s, lea_id) == avant and _contenu(s) == avant  # le compte de Noë n'a pas bougé
    # Le hub, sans personne, exporte le compte n° 1 : même contenu que pour Noë.
    for dossier in (d for d in os.environ.get("ANCIENNES_BASES", "").split(":") if d):
        f = json.loads(Path(dossier, "fuellog.db.json").read_text())
        r = s.c.post("/api/commun/donnees/import", json={"donnees": f, "confirmer": True}, headers=noe)
        assert r.status_code == 200 and s.compte("pleins") == len(f["pleins"])
        assert s.compte("entretien_fichiers") == len(f["entretien_fichiers"])


@pytest.mark.parametrize("nom", ["../../../evade.png", "/tmp/evade.png", "..\\evade.png", "x.py", "x.html"])
def test_facture_piegee(ouvrir, tmp_path, nom):
    vieille_base(tmp_path / "data")
    s = ouvrir()
    f = s.c.get("/api/donnees/backup", headers=s.qui(NOE, True)).get_json()
    f["entretien_fichiers"][0].update(filename=nom, data=base64.b64encode(b"piege").decode())
    s.c.post("/api/donnees/import", json={"donnees": f, "confirmer": True}, headers=s.qui(NOE, True))
    traces = [p for p in tmp_path.rglob("*") if p.is_file() and p.read_bytes() == b"piege"]
    assert all(p.parent == tmp_path / "data/uploads" and p.suffix == ".png" for p in traces)
    assert not Path("/tmp/evade.png").exists()


@pytest.mark.parametrize("abime", [{}, [], {"app": "autre", "pleins": []}, {"app": "fuellog", "pleins": [1]},
                                   {"app": "fuellog", "pleins": [{"date": "hier"}]},
                                   {"app": "fuellog", "pleins": [{"date": "2025-01-01", "total": "beaucoup"}]}])
def test_import_abime_ne_change_rien(ouvrir, tmp_path, abime):
    vieille_base(tmp_path / "data")
    s = ouvrir()
    s.c.get("/", headers=s.qui(NOE, True))
    avant = _contenu(s)
    r = s.c.post("/api/donnees/import", json={"donnees": abime, "confirmer": True}, headers=s.qui(NOE, True))
    assert r.status_code == 400 and r.get_json()["error"]
    assert _contenu(s) == avant


# ---------------------------------------------------------------- Claude
@pytest.fixture
def claude(ouvrir, tmp_path):
    vieille_base(tmp_path / "data")
    s = ouvrir()
    s.c.get("/", headers=s.qui(NOE, True))
    s.c.get("/", headers=s.qui(LEA))
    import passerelle_auth as pa

    def pour(email: str):
        def f(outil: str = "", **args):
            with s.app.test_request_context():
                base = "https://fuellog.exemple.fr"
                jeton = pa.sceller(base, "ra_", {"t": "at", "e": email, "n": "x", "a": email == NOE, "g": pa.generation(),
                                                 "exp": pa._maintenant() + 600})
            m = {"method": "tools/call", "params": {"name": outil, "arguments": args}} if outil else {"method": "tools/list"}
            r = s.c.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, **m}, headers={"Authorization": f"Bearer {jeton}"})
            assert r.status_code == 200, r.data
            r = r.get_json()["result"]
            if not outil:
                return r["tools"]
            texte = r["content"][0]["text"]
            return ("ERREUR " + texte) if r.get("isError") else json.loads(texte)
        return f
    return s, pour


def test_outils_claude(claude):
    s, pour = claude
    noe, lea = pour(NOE), pour(LEA)
    noms = {o["name"] for o in noe()}
    assert noms == {"site", "voir_vehicules", "voir_pleins", "statistiques", "voir_entretiens", "prix_stations",
                    "ajouter_plein", "completer_plein", "ajouter_entretien", "voir_rappels", "ajouter_rappel", "rappel_fait"}
    assert len(noe("voir_vehicules")["vehicules"]) == 2
    assert noe("voir_pleins")["nombre"] == 12 and lea("voir_pleins")["nombre"] == 0
    assert noe("statistiques", vehicule_id=1)["vehicule"] == "Clio"
    assert noe("voir_entretiens")["nombre"] == 1
    # completer le plus ancien en attente, puis en ajouter un
    assert "ERREUR" in noe("completer_plein", vehicule_id=1, km_total=5, autonomie_restante=30)
    assert noe("completer_plein", vehicule_id=1, km_total=8300, autonomie_restante=30)["plein"]["km_parcourus"] == 700
    assert "ERREUR" in noe("completer_plein", plein_id=1000, km_total=9000, autonomie_restante=30)   # déjà complet
    p = noe("ajouter_plein", vehicule_id=1, total=60, litres=34, prix_litre=1.76)["plein"]
    assert p["km_depart"] == 8300 and p["en_attente"]
    assert noe("ajouter_entretien", vehicule_id=1, categorie="vidange", cout=90)["id"]
    assert s.compte("pleins") == 13 and s.compte("entretiens") == 2


@pytest.mark.parametrize("args", [{"total": -3}, {"total": 0}, {"total": True}, {"total": "50"}, {"total": 60, "date": "hier"},
                                  {"total": 60, "date": "2999-01-01"}, {"total": 60, "carburant": "eau"},
                                  {"total": 60, "vehicule_id": 999}, {"total": 60, "compteur": 8300.5}, {"total": 60, "compteur": 7600},
                                  {"total": 60, "litres": 30, "prix_litre": 1.5}, {}])
def test_claude_valeurs_refusees(claude, args):
    s, pour = claude
    assert "ERREUR" in pour(NOE)("ajouter_plein", **{"vehicule_id": 1, **args})
    assert s.compte("pleins") == 12


def test_claude_pas_chez_les_autres(claude):
    s, pour = claude
    lea = pour(LEA)
    assert "ERREUR" in lea("voir_pleins", vehicule_id=1)
    assert "ERREUR" in lea("ajouter_plein", vehicule_id=1, total=20, compteur=5)
    assert "ERREUR" in lea("completer_plein", plein_id=1011, km_total=99999, autonomie_restante=5)
    assert s.compte("pleins") == 12


def test_claude_verifier(claude):
    v = claude[1](NOE)("site", action="verifier")
    rates = [p["page"] for p in v["pages"] if not p["ok"]]
    assert rates in ([], ["/sw.js"]), v          # /sw.js vient de la copie faite par l'agent, absente ici


# ---------------------------------------------------------------- écrans : icônes et anciennes fonctions
def test_facture_envoyee_et_pdf(ouvrir, tmp_path):
    vieille_base(tmp_path / "data")
    s = ouvrir()
    noe = s.qui(NOE, True)
    r = s.c.post("/api/entretiens/5/fichiers", headers=noe, data={"fichiers": (io.BytesIO(PNG), "../../f.png", "image/png")},
                 content_type="multipart/form-data")
    assert r.status_code == 200 and s.compte("entretien_fichiers") == 2
    r = s.c.get("/api/entretiens/export/pdf?vehicule=1", headers=noe)
    assert r.status_code == 200 and r.data[:4] == b"%PDF"
    assert "Vidange" in s.c.get("/api/donnees/csv/entretiens?vehicule=1", headers=noe).get_data(as_text=True)
