"""Les outils de Claude sur FuelLog : lire et ajouter, jamais supprimer (décidé avec Noë, 24/12/2026).

Ils agissent pour la personne qui a branché Claude, sur ses seules données, avec le même code que
les écrans (app/metier.py). Chaque valeur reçue est vérifiée ; un refus est une phrase lisible.
Peu d'outils, descriptions courtes : elles sont relues par Claude à chaque conversation.
"""
from __future__ import annotations

import math
from datetime import date

from passerelle_kit import ErreurOutil, Kit

from panel.comptes import compte_courant

from . import metier, rappels
from . import stations as prix

VEHICULE = {"type": "integer", "description": "id du véhicule (voir_vehicules) ; inutile s'il n'y en a qu'un"}
JOUR = {"type": "string", "description": "AAAA-MM-JJ"}
NOMBRE = {"type": "number"}


# ------------------------------------------------------------------ vérifications
def _moi() -> int:
    c = compte_courant()
    if c is None:
        raise ErreurOutil("Personne n'est connecté : rebranche Claude sur FuelLog.")
    if not c["actif"]:
        raise ErreurOutil("Ce compte est suspendu sur FuelLog.")
    return c["id"]


def _jour(v, nom: str = "date", defaut: str | None = None, futur: bool = False) -> str | None:
    if v in (None, ""):
        return defaut
    try:
        j = date.fromisoformat(v)
        if j.isoformat() != v:
            raise ValueError
    except (TypeError, ValueError):
        raise ErreurOutil(f"{nom} : une date AAAA-MM-JJ, par exemple 2026-12-24.") from None
    if j > date.today() and not futur:
        raise ErreurOutil(f"{nom} : {v} est dans le futur.")
    return v


def _nombre(v, nom: str, maxi: float, entier: bool = False, requis: bool = False):
    if v is None:
        if requis:
            raise ErreurOutil(f"Il manque {nom}.")
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= maxi:
        raise ErreurOutil(f"{nom} : un nombre entre 0 et {maxi:g}.")
    if entier:
        if v != int(v):
            raise ErreurOutil(f"{nom} : un nombre entier.")
        return int(v)
    return v


def _texte(v, nom: str, maxi: int) -> str:
    if v is None:
        return ""
    if not isinstance(v, str) or len(v) > maxi:
        raise ErreurOutil(f"{nom} : un texte de {maxi} signes au plus.")
    return v.strip()


def _vehicule(moi: int, vehicule_id, requis: bool = False) -> dict | None:
    """Le véhicule demandé, s'il est bien à ce compte. Sans numéro : le seul, sinon à préciser."""
    liste = metier.vehicules(moi)
    noms = ", ".join(f"{v['id']} = {v['nom']}" for v in liste)
    if vehicule_id is None:
        if len(liste) == 1:
            return liste[0]
        if requis:
            raise ErreurOutil(f"Quel véhicule ? {noms}.")
        return None
    v = next((v for v in liste if v["id"] == vehicule_id and not isinstance(vehicule_id, bool)), None)
    if v is None:
        raise ErreurOutil(f"Véhicule inconnu. Les tiens : {noms}.")
    return v


def _carburant(v, defaut: str, a_la_saisie: bool = False) -> str:
    connus = {c.lower(): c for c in metier.CARBURANTS}
    c = defaut if v in (None, "") else connus.get(str(v).strip().lower())
    if c is None:
        raise ErreurOutil(f"Carburant inconnu. Choix : {', '.join(metier.CARBURANTS)}.")
    return "SP95" if a_la_saisie and c == "E10" else c     # un seul choix « SP95 / E10 » à la saisie


def _periode(liste: list[dict], depuis, jusqu_a) -> list[dict]:
    debut = _jour(depuis, "depuis", "", futur=True)
    fin = _jour(jusqu_a, "jusqu_a", "9999", futur=True)
    return [x for x in liste if debut <= x["date"][:10] <= fin]


def _limite(v) -> int:
    return max(1, min(_nombre(v, "limite", 500, entier=True) or 30, 500))


# ------------------------------------------------------------------ ce que Claude reçoit
def _plein(p: dict, trajets: dict) -> dict:
    conso, precision = trajets.get(p["id"], {}).get("conso"), metier.precision_odb(p)
    return {"id": p["id"], "vehicule_id": p["vehicule_id"], "date": p["date"], "carburant": p["type"],
            "complet": p["estPlein"] != 0, "en_attente": p["kmTotal"] is None, "station": p["station"],
            "total_eur": p["total"], "litres": p["litres"] or None, "prix_litre_eur": p["prixL"] or None,
            "km_depart": p["kmDepart"], "km_total": p["kmTotal"], "km_parcourus": metier.km_parcourus(p),
            "autonomie_annoncee": p["estimPlein"], "autonomie_restante": p["estimRestante"],
            "consommation_l_100km": round(conso, 1) if conso else None,
            "precision_odb_pourcent": round(precision * 100) if precision else None}


def _station(s: dict, carburant: str) -> dict:
    return {"id": s["id"], "nom": s["nom"], "adresse": s["adresse"], "prix_eur": s["prix"].get(carburant),
            "autres_prix": {k: v for k, v in s["prix"].items() if k != carburant}}


# ------------------------------------------------------------------ outils
def declarer(kit: Kit) -> None:
    @kit.outil("voir_vehicules", "Les véhicules (id, nom, kilométrage connu).", genre="lire",
               titre="Voir tes véhicules")
    def voir_vehicules():
        moi = _moi()
        sortie = []
        for v in metier.vehicules(moi):
            kms = [k for p in metier.pleins(moi, v["id"]) for k in (p["kmDepart"], p["kmTotal"]) if k]
            sortie.append({**{k: v[k] for k in ("id", "nom", "marque", "modele", "immatriculation", "annee")},
                           "dernier_km": max(kms, default=None)})
        return {"vehicules": sortie}

    @kit.outil("voir_pleins", "Les pleins, du plus récent au plus ancien. en_attente : phase 2 à compléter.",
               {"vehicule_id": VEHICULE, "depuis": JOUR, "jusqu_a": JOUR, "en_attente": {"type": "boolean"},
                "limite": {"type": "integer"}}, genre="lire", titre="Voir tes pleins")
    def voir_pleins(vehicule_id=None, depuis=None, jusqu_a=None, en_attente=False, limite=None):
        moi = _moi()
        v = _vehicule(moi, vehicule_id)
        tous = metier.pleins(moi, v and v["id"])
        faits, liste = metier.trajets(tous), _periode(tous, depuis, jusqu_a)
        if en_attente is True:
            liste = [p for p in liste if p["kmTotal"] is None]
        return {"nombre": len(liste), "pleins": [_plein(p, faits) for p in liste[::-1][:_limite(limite)]]}

    @kit.outil("statistiques", "Dépense, litres, km, consommation et précision ODB, sur une période.",
               {"vehicule_id": VEHICULE, "depuis": JOUR, "jusqu_a": JOUR}, genre="lire",
               titre="Voir tes statistiques")
    def statistiques(vehicule_id=None, depuis=None, jusqu_a=None):
        moi = _moi()
        v = _vehicule(moi, vehicule_id)
        tous = metier.pleins(moi, v and v["id"])
        return {"vehicule": v["nom"] if v else "tous", **metier.statistiques(_periode(tous, depuis, jusqu_a), tous)}

    @kit.outil("voir_entretiens", "Le carnet d'entretien, du plus récent au plus ancien.",
               {"vehicule_id": VEHICULE, "depuis": JOUR, "jusqu_a": JOUR, "limite": {"type": "integer"}},
               genre="lire", titre="Voir ton carnet d'entretien")
    def voir_entretiens(vehicule_id=None, depuis=None, jusqu_a=None, limite=None):
        moi = _moi()
        v = _vehicule(moi, vehicule_id)
        liste = _periode(metier.entretiens(moi, v and v["id"]), depuis, jusqu_a)
        return {"nombre": len(liste), "cout_total_eur": round(sum(e["cout"] or 0 for e in liste), 2),
                "entretiens": [{**{k: e[k] for k in ("id", "vehicule_id", "date", "km", "categorie", "commentaire")},
                                "cout_eur": e["cout"], "factures": len(e["fichiers"])}
                               for e in liste[:_limite(limite)]]}

    @kit.outil("prix_stations", "Prix du carburant : stations favorites, ou celles d'un lieu.",
               {"lieu": {"type": "string", "description": "ville ou code postal ; vide = favoris"},
                "carburant": {"type": "string", "enum": list(metier.CARBURANTS)}}, genre="lire",
               titre="Voir les prix des stations")
    def prix_stations(lieu=None, carburant=None):
        moi = _moi()
        carb = _carburant(carburant, metier.carburant_du_compte(moi))
        lieu = _texte(lieu, "lieu", 80)
        if lieu:
            if not any(c.isalnum() for c in lieu):
                raise ErreurOutil("lieu : une ville ou un code postal.")
            try:
                stations = prix.stations_de(lieu, moi)
            except Exception:  # noqa: BLE001 : service extérieur, en panne ou injoignable
                raise ErreurOutil("Le service des prix ne répond pas : réessaie plus tard.") from None
        else:
            stations = prix.rafraichir_favoris(moi)
        stations.sort(key=lambda s: s["prix"].get(carb) or 99)
        return {"carburant": carb, "stations": [_station(s, carb) for s in stations[:20]]}

    @kit.outil("ajouter_plein",
               "Note un passage à la pompe en une fois. Noë peut envoyer des photos (ticket ou borne, tableau de bord en "
               "plusieurs photos) : lis-les, demande ce qui manque ou se lit mal, puis un seul appel. compteur ferme aussi "
               "le plein d'avant. Deux des trois (total, litres, prix_litre) suffisent.",
               {"compteur": {"type": "integer", "description": "km au compteur en arrivant (total, pas le trajet)"},
                "autonomie_restante": {"type": "number", "description": "km affichés avant le plein"},
                "autonomie_annoncee": {"type": "number", "description": "km affichés après le plein"},
                "total": {"type": "number", "description": "payé, en euros"}, "litres": NOMBRE, "prix_litre": NOMBRE,
                "station": {"type": "string", "description": "enseigne et ville"}, "date": JOUR, "vehicule_id": VEHICULE,
                "carburant": {"type": "string", "enum": list(metier.CARBURANTS)},
                "complet": {"type": "boolean", "description": "false = simple ajout"}},
               titre="Ajouter un plein")
    def ajouter_plein(compteur=None, autonomie_restante=None, autonomie_annoncee=None, total=None, litres=None,
                      prix_litre=None, station=None, date=None, vehicule_id=None, carburant=None, complet=True):  # noqa: A002
        moi = _moi()
        v = _vehicule(moi, vehicule_id, requis=True)
        if not isinstance(complet, bool):
            raise ErreurOutil("complet : true ou false.")
        if prix_litre is not None and prix.prix_valide(_nombre(prix_litre, "prix_litre", 5)) is None:
            raise ErreurOutil("prix_litre : un prix entre 0,5 et 5 €.")
        p = {"date": _jour(date, defaut=_aujourdhui()), "vehicule_id": v["id"],
             "type": _carburant(carburant, metier.carburant_du_compte(moi), a_la_saisie=True),
             "total": _nombre(total, "total", 5000) or 0, "litres": _nombre(litres, "litres", 1000) or 0,
             "prixL": prix.prix_valide(prix_litre) or 0, "station": _texte(station, "station", 200),
             "estimPlein": _nombre(autonomie_annoncee, "autonomie_annoncee", 5000) or None, "estPlein": complet}
        metier.prix_complet(p)
        if not p["total"]:
            raise ErreurOutil("Il manque le total payé (ou les litres et le prix au litre).")
        if p["litres"] and p["prixL"] and abs(p["litres"] * p["prixL"] - p["total"]) > max(1, p["total"] * .03):
            raise ErreurOutil(f"{p['litres']} L à {p['prixL']} € font {p['litres'] * p['prixL']:.2f} €, pas {p['total']} € : "
                              "relis la photo ou demande à la personne.")
        try:
            r = metier.plein_a_la_pompe(moi, p, _nombre(compteur, "compteur", metier.KM_MAX, entier=True),
                                        _nombre(autonomie_restante, "autonomie_restante", 5000))
        except metier.Refus as exc:
            raise ErreurOutil(str(exc)) from None
        tous = metier.pleins(moi, v["id"])
        faits, par_id = metier.trajets(tous), {p["id"]: p for p in tous}
        attente = [p["id"] for p in tous if p["kmTotal"] is None and p["id"] != r["id"]]
        return {"message": f"Plein ajouté pour {v['nom']}.", "plein": _plein(par_id[r["id"]], faits),
                **({"plein_d_avant_ferme": _plein(par_id[r["ferme"]], faits)} if r["ferme"] else {}),
                **({"a_completer": attente, "conseil": "Des pleins d'avant attendent leur phase 2 (completer_plein)."}
                   if attente else {})}

    @kit.outil("completer_plein", "Complète la phase 2 d'un plein en attente (le plus ancien si plein_id est vide).",
               {"km_total": {"type": "integer", "description": "compteur au plein suivant"},
                "autonomie_restante": {"type": "number", "description": "km encore affichés en arrivant à la station"},
                "plein_id": {"type": "integer"}, "vehicule_id": VEHICULE},
               requis=["km_total", "autonomie_restante"], titre="Compléter un plein")
    def completer_plein(km_total=None, autonomie_restante=None, plein_id=None, vehicule_id=None):
        moi = _moi()
        if plein_id is not None:
            p = _lire_plein(moi, plein_id)
        else:
            v = _vehicule(moi, vehicule_id, requis=True)
            p = next((p for p in metier.pleins(moi, v["id"]) if p["kmTotal"] is None), None)
        if p is None:
            raise ErreurOutil("Aucun plein en attente trouvé.")
        if p["kmTotal"] is not None:
            raise ErreurOutil("Ce plein est déjà complet : il se modifie dans FuelLog.")
        km = _nombre(km_total, "km_total", metier.KM_MAX, entier=True, requis=True)
        reste = _nombre(autonomie_restante, "autonomie_restante", 5000, requis=True)
        if km <= (p["kmDepart"] or 0):
            raise ErreurOutil(f"km_total doit dépasser le kilométrage de départ ({p['kmDepart']}).")
        suivants = metier.completer_plein(moi, p["id"], km, reste)
        return {"message": "Phase 2 complétée." + (f" Le plein suivant repart de {km} km." if suivants else ""),
                "plein": _plein(_lire_plein(moi, p["id"]), metier.trajets(metier.pleins(moi, p["vehicule_id"])))}

    @kit.outil("ajouter_entretien", "Ajoute une intervention au carnet d'entretien.",
               {"categorie": {"type": "string", "description": "un des types d'entretien du compte"}, "date": JOUR,
                "vehicule_id": VEHICULE, "km": {"type": "integer"}, "cout": NOMBRE,
                "commentaire": {"type": "string"}}, requis=["categorie"], titre="Ajouter un entretien")
    def ajouter_entretien(categorie=None, date=None, vehicule_id=None, km=None, cout=None, commentaire=None):  # noqa: A002
        moi = _moi()
        v = _vehicule(moi, vehicule_id, requis=True)
        types = {t["nom"].lower(): t["nom"] for t in metier.types_entretien(moi)}
        nom = types.get(_texte(categorie, "categorie", 100).lower())
        if nom is None:
            raise ErreurOutil(f"Type d'entretien inconnu. Choix : {', '.join(types.values())}.")
        eid = metier.ajouter_entretien(moi, {
            "vehicule_id": v["id"], "date": _jour(date, defaut=_aujourdhui()), "categorie": nom,
            "km": _nombre(km, "km", metier.KM_MAX, entier=True), "cout": _nombre(cout, "cout", 100_000) or 0,
            "commentaire": _texte(commentaire, "commentaire", 2000)})
        return {"message": f"Entretien « {nom} » ajouté pour {v['nom']}.", "id": eid}


    @kit.outil("voir_rappels", "Ce qui est à faire sur la voiture (date ou km), et les kilomètres de ses pneus.",
               {"vehicule_id": VEHICULE}, genre="lire", titre="Voir tes rappels")
    def voir_rappels(vehicule_id=None):
        moi = _moi()
        v = _vehicule(moi, vehicule_id)
        return {"rappels": [{k: r.get(k) for k in ("id", "vehicule_id", "nom", "etat", "date_prevue", "km_prevu", "vers",
                                                   "reste_km", "tous_les_mois", "tous_les_km", "fait_le")}
                            for r in rappels.liste(moi, v and v["id"])],
                "pneus": [{k: p[k] for k in ("position", "marque", "pose_le", "km", "retire_le")}
                          for p in rappels.pneus(moi, v and v["id"])]}

    @kit.outil("ajouter_rappel", "Ajoute un rappel : à une date, à un kilométrage, ou les deux ; il peut revenir.",
               {"nom": {"type": "string"}, "date_prevue": JOUR, "km_prevu": {"type": "integer"},
                "tous_les_mois": {"type": "integer", "description": "revient tous les n mois"},
                "tous_les_km": {"type": "integer"}, "vehicule_id": VEHICULE}, requis=["nom"], titre="Ajouter un rappel")
    def ajouter_rappel(nom=None, date_prevue=None, km_prevu=None, tous_les_mois=None, tous_les_km=None, vehicule_id=None):
        moi = _moi()
        v = _vehicule(moi, vehicule_id, requis=True)
        try:
            rid, = rappels.ajouter(moi, v["id"], [{
                "nom": nom, "date_prevue": _jour(date_prevue, "date_prevue", futur=True), "km_prevu": km_prevu,
                "tous_les_mois": tous_les_mois, "tous_les_km": tous_les_km}])
        except metier.Refus as exc:
            raise ErreurOutil(str(exc)) from None
        return {"message": f"Rappel « {nom} » ajouté pour {v['nom']}.", "id": rid}

    @kit.outil("rappel_fait", "Note qu'un rappel est fait ; il passe au suivant s'il revient.",
               {"id": {"type": "integer"}, "le": JOUR, "km": {"type": "integer"}}, requis=["id"], titre="Noter un rappel fait")
    def rappel_fait(id=None, le=None, km=None):  # noqa: A002
        try:
            r = rappels.fait(_moi(), id, _jour(le, "le"), _nombre(km, "km", metier.KM_MAX, entier=True))
        except metier.Refus as exc:
            raise ErreurOutil(str(exc)) from None
        return {"message": f"« {r['nom']} » est fait.", "prochaine_date": r["date_prevue"], "prochain_km": r["km_prevu"]}


def _aujourdhui() -> str:
    return date.today().isoformat()


def _lire_plein(moi: int, plein_id) -> dict | None:
    return metier.one("SELECT * FROM pleins WHERE id=? AND compte_id=?", (plein_id, moi))
