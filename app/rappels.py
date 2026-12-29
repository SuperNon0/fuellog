"""FuelLog : les rappels d'un véhicule (à une date, à un kilométrage) et ses pneus."""
from __future__ import annotations

import calendar
from datetime import date, timedelta

from panel.db import get_db

from . import metier
from .metier import KM_MAX, Refus, jour, nombre, one, rows, texte

BIENTOT_JOURS, BIENTOT_KM = 30, 1000
JOURS_PAR_MOIS = 30.44
POSITIONS = ("Avant", "Arrière", "Les quatre")


# ------------------------------------------------------------------ dates et rythme
def dans_n_mois(d: date, n: int) -> date:
    """Le même jour n mois plus tard ; le 31 devient le dernier jour d'un mois plus court."""
    mois = d.month - 1 + n
    annee, mois = d.year + mois // 12, mois % 12 + 1
    return date(annee, mois, min(d.day, calendar.monthrange(annee, mois)[1]))


def km_par_mois(compte_id: int, vehicule_id) -> float | None:
    """Le rythme des 120 derniers jours de pleins, sinon celui de tout l'historique."""
    releves = [(date.fromisoformat(r["date"][:10]), r["km"]) for r in rows(
        "SELECT date, MAX(kmDepart) AS km FROM pleins WHERE compte_id=? AND vehicule_id IS ? AND kmDepart > 0 "
        "GROUP BY date ORDER BY date", (compte_id, vehicule_id))]
    if len(releves) < 2:
        return None
    fin_jour, fin_km = releves[-1]
    recents = [r for r in releves if (fin_jour - r[0]).days <= 120]
    debut_jour, debut_km = (recents if (fin_jour - recents[0][0]).days >= 30 else releves)[0]
    jours = (fin_jour - debut_jour).days
    return (fin_km - debut_km) / jours * JOURS_PAR_MOIS if jours >= 14 and fin_km > debut_km else None


# ------------------------------------------------------------------ rappels
def _etat(r: dict, km: int | None, rythme: float | None, auj: date) -> dict:
    """Où en est un rappel : passe, bientot ou ok, avec la date la plus proche des deux."""
    dates, etats = [], []
    if r["date_prevue"]:
        prevue = date.fromisoformat(r["date_prevue"])
        r["reste_jours"] = (prevue - auj).days
        dates.append(prevue)
        # Un rappel de tous les mois ne s'annonce pas un mois avant : il serait toujours « bientôt ».
        avance = 3 if (r["tous_les_mois"] or 99) <= 2 else BIENTOT_JOURS
        etats.append("passe" if prevue <= auj else "bientot" if r["reste_jours"] <= avance else "ok")
    if r["km_prevu"] is not None and km is not None:
        r["reste_km"] = r["km_prevu"] - km
        if rythme:
            dates.append(auj + timedelta(days=min(max(r["reste_km"], 0) / rythme * JOURS_PAR_MOIS, 36500)))
        etats.append("passe" if r["reste_km"] <= 0 else "bientot" if r["reste_km"] <= BIENTOT_KM else "ok")
    r["etat"] = next((e for e in ("passe", "bientot") if e in etats), "ok")
    r["vers"] = min(dates).isoformat() if dates else None
    return r


def liste(compte_id: int, vehicule_id=None) -> list[dict]:
    """Les rappels en cours, le plus proche d'abord."""
    q, auj, connus = "SELECT * FROM rappels WHERE compte_id=? AND actif=1", date.today(), {}
    sortie = []
    for r in rows(q + (" AND vehicule_id=?" if vehicule_id else ""), (compte_id, vehicule_id) if vehicule_id else (compte_id,)):
        v = r["vehicule_id"]
        if v not in connus:
            connus[v] = metier.dernier_km(compte_id, v), km_par_mois(compte_id, v)
        sortie.append(_etat(r, *connus[v], auj))
    return sorted(sortie, key=lambda r: (("passe", "bientot", "ok").index(r["etat"]), r["vers"] or "9999", r["nom"]))


def valide(r: dict) -> dict:
    propre = {"nom": texte(r.get("nom"), "Nom", 160),
              "date_prevue": jour(r["date_prevue"]) if r.get("date_prevue") else None,
              "km_prevu": nombre(r.get("km_prevu"), "Kilométrage", KM_MAX, entier=True),
              "tous_les_mois": nombre(r.get("tous_les_mois"), "Tous les … mois", 240, entier=True) or None,
              "tous_les_km": nombre(r.get("tous_les_km"), "Tous les … km", 500_000, entier=True) or None}
    if not propre["nom"]:
        raise Refus("Donne un nom au rappel.")
    if propre["tous_les_mois"] and not propre["date_prevue"]:
        raise Refus("Renseigne la prochaine date.")
    if propre["tous_les_km"] and propre["km_prevu"] is None:
        raise Refus("Renseigne le prochain kilométrage.")
    if not propre["date_prevue"] and propre["km_prevu"] is None:
        raise Refus("Renseigne une date, un kilométrage, ou les deux.")
    return propre


CHAMPS = ("nom", "date_prevue", "km_prevu", "tous_les_mois", "tous_les_km")


def ajouter(compte_id: int, vehicule_id, recus: list[dict]) -> list[int]:
    propres = [valide(r) for r in recus]          # tout est vérifié avant la première écriture
    vid, db = metier.vehicule_du_compte(compte_id, vehicule_id), get_db()
    ids = [db.execute(f"INSERT INTO rappels (compte_id, vehicule_id, {', '.join(CHAMPS)}) VALUES (?,?,?,?,?,?,?)",
                      (compte_id, vid, *(r[c] for c in CHAMPS))).lastrowid for r in propres]
    db.commit()
    return ids


def modifier(compte_id: int, rid, recu: dict) -> int:
    n = get_db().execute(f"UPDATE rappels SET {', '.join(f'{c}=:{c}' for c in CHAMPS)} WHERE id=:id AND compte_id=:moi",
                         {**valide(recu), "id": rid, "moi": compte_id}).rowcount
    get_db().commit()
    return n


def supprimer(compte_id: int, rid) -> None:
    get_db().execute("DELETE FROM rappels WHERE id=? AND compte_id=?", (rid, compte_id))
    get_db().commit()


def fait(compte_id: int, rid, le=None, km=None) -> dict:
    """C'est fait : le rappel passe au suivant, ou s'arrête s'il ne revenait pas."""
    r = one("SELECT * FROM rappels WHERE id=? AND compte_id=? AND actif=1", (rid, compte_id))
    if r is None:
        raise Refus("Ce rappel n'existe plus : recharge la page.")
    le = date.fromisoformat(jour(le or date.today().isoformat()))
    km = nombre(km, "Kilométrage", KM_MAX, entier=True)
    if km is None:
        km = metier.dernier_km(compte_id, r["vehicule_id"])
    suivant_date, suivant_km = None, None
    if r["tous_les_mois"]:
        prevue = date.fromisoformat(r["date_prevue"])
        # Fait à peu près à temps : on garde le jour choisi (le 1er du mois reste le 1er). Fait bien avant ou
        # bien après, comme un contrôle technique avancé : le délai repart du jour où c'est fait.
        proche = r["tous_les_mois"] <= 3 or abs((le - prevue).days) <= 15
        depart, n = (prevue if proche else le), 1
        while (suivante := dans_n_mois(depart, n * r["tous_les_mois"])) <= le:
            n += 1
        suivant_date = suivante.isoformat()
    if r["tous_les_km"]:
        suivant_km = (km if km is not None else r["km_prevu"]) + r["tous_les_km"]
    actif = 1 if suivant_date or suivant_km else 0
    db = get_db()
    db.execute("UPDATE rappels SET fait_le=?, fait_km=?, actif=?, date_prevue=?, km_prevu=? WHERE id=?",
               (le.isoformat(), km, actif, suivant_date if actif else r["date_prevue"],
                suivant_km if actif else r["km_prevu"], r["id"]))
    db.commit()
    return {"nom": r["nom"], "actif": bool(actif), "date_prevue": suivant_date, "km_prevu": suivant_km,
            "avant": {c: r[c] for c in ("date_prevue", "km_prevu", "fait_le", "fait_km")}}


def pas_fait(compte_id: int, rid, avant: dict) -> int:
    """« Annuler » juste après « C'est fait » : le rappel revient où il en était."""
    km = nombre(avant.get("km_prevu"), "Kilométrage", KM_MAX, entier=True)
    le = jour(avant["date_prevue"]) if avant.get("date_prevue") else None
    n = get_db().execute("UPDATE rappels SET actif=1, date_prevue=?, km_prevu=?, fait_le=?, fait_km=? WHERE id=? AND compte_id=?",
                         (le, km, jour(avant["fait_le"]) if avant.get("fait_le") else None,
                          nombre(avant.get("fait_km"), "Kilométrage", KM_MAX, entier=True), rid, compte_id)).rowcount
    get_db().commit()
    return n


# ------------------------------------------------------------------ pneus
def pneus(compte_id: int, vehicule_id=None) -> list[dict]:
    """Les pneus, ceux montés d'abord, avec leurs kilomètres."""
    q = "SELECT * FROM pneus WHERE compte_id=?" + (" AND vehicule_id=?" if vehicule_id else "")
    sortie = rows(q + " ORDER BY retire_km IS NOT NULL, pose_le DESC, id DESC",
                  (compte_id, vehicule_id) if vehicule_id else (compte_id,))
    connus: dict = {}
    for p in sortie:
        if p["vehicule_id"] not in connus:
            connus[p["vehicule_id"]] = metier.dernier_km(compte_id, p["vehicule_id"])
        fin = p["retire_km"] if p["retire_km"] is not None else connus[p["vehicule_id"]]
        p["km"] = max(fin - p["pose_km"], 0) if fin is not None else None
    return sortie


def pneus_valides(p: dict) -> dict:
    propre = {"position": texte(p.get("position"), "Position", 20), "marque": texte(p.get("marque"), "Marque", 80),
              "pose_le": jour(p.get("pose_le")), "pose_km": nombre(p.get("pose_km"), "Kilométrage", KM_MAX, entier=True),
              "cout": nombre(p.get("cout"), "Prix", 100_000) or 0,
              "retire_le": jour(p["retire_le"]) if p.get("retire_le") else None,
              "retire_km": nombre(p.get("retire_km"), "Kilométrage à la dépose", KM_MAX, entier=True)}
    if propre["position"] not in POSITIONS:
        raise Refus("Choisis la place des pneus.")
    if propre["pose_km"] is None:
        raise Refus("Renseigne le kilométrage à la pose.")
    if (propre["retire_le"] is None) != (propre["retire_km"] is None):
        raise Refus("Pour des pneus retirés, renseigne la date et le kilométrage.")
    if propre["retire_km"] is not None and propre["retire_km"] < propre["pose_km"]:
        raise Refus("Le kilométrage à la dépose ne peut pas être plus petit qu'à la pose.")
    return propre


def ajouter_pneus(compte_id: int, vehicule_id, recu: dict) -> int:
    p = pneus_valides(recu)
    db = get_db()
    pid = db.execute(f"INSERT INTO pneus (compte_id, vehicule_id, {', '.join(p)}) VALUES (?,?,{','.join('?' * len(p))})",
                     (compte_id, metier.vehicule_du_compte(compte_id, vehicule_id), *p.values())).lastrowid
    db.commit()
    return pid


def modifier_pneus(compte_id: int, pid, recu: dict) -> int:
    p = pneus_valides(recu)
    n = get_db().execute(f"UPDATE pneus SET {', '.join(f'{c}=:{c}' for c in p)} WHERE id=:id AND compte_id=:moi",
                         {**p, "id": pid, "moi": compte_id}).rowcount
    get_db().commit()
    return n


def supprimer_pneus(compte_id: int, pid) -> None:
    get_db().execute("DELETE FROM pneus WHERE id=? AND compte_id=?", (pid, compte_id))
    get_db().commit()
