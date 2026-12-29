"""FuelLog : un seul nom par station dans l'historique des pleins.

Une station s'écrit facilement de plusieurs façons (« Total Nîmes », « Total, Nîmes », « Total Nimes »).
FuelLog propose de les regrouper ; rien ne change sans l'accord de la personne, avec une copie de la base avant.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

from panel.db import get_db, sauvegarder

from .metier import Refus, rows, texte

VIDES = {"station", "le", "la", "les", "du", "de", "des", "d", "l", "a", "au"}


def sans_accent(s) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", (s or "").lower()) if not unicodedata.combining(c))


def _mots(nom: str) -> frozenset:
    return frozenset(m for m in re.findall(r"[a-z0-9]+", sans_accent(nom)) if m not in VIDES)


def _pareil(a: frozenset, b: frozenset) -> bool:
    """Les mêmes mots, à une petite faute près (« Lecler », « Leclerc »)."""
    if not a or not b:
        return False
    return a == b or SequenceMatcher(None, " ".join(sorted(a)), " ".join(sorted(b))).ratio() >= .9


def liste(compte_id: int) -> dict:
    """Chaque nom avec ses visites et ses prix, et les regroupements proposés."""
    noms = rows("SELECT station AS nom, COUNT(*) AS visites, MAX(date) AS derniere, ROUND(SUM(total), 2) AS total, "
                "ROUND(AVG(CASE WHEN prixL > 0 THEN prixL END), 3) AS prix_moyen FROM pleins "
                "WHERE compte_id=? AND TRIM(COALESCE(station, '')) <> '' GROUP BY station "
                "ORDER BY visites DESC, derniere DESC", (compte_id,))
    groupes: list[dict] = []
    for n in noms:                                  # le nom le plus utilisé donne son nom au groupe
        mots = _mots(n["nom"])
        g = next((g for g in groupes if _pareil(mots, g["mots"])), None)
        if g:
            g["noms"].append(n["nom"])
        else:
            groupes.append({"mots": mots, "noms": [n["nom"]]})
    # « La Grande-Motte » se range avec « Total La Grande-Motte » s'il n'y a qu'un groupe possible.
    for g in sorted(groupes, key=lambda g: len(g["mots"])):
        plus_grands = [h for h in groupes if h is not g and h["noms"] and g["mots"] and g["mots"] < h["mots"]]
        if len(plus_grands) == 1:
            plus_grands[0]["noms"] += g["noms"]
            g["noms"] = []
    return {"noms": noms, "propositions": [g["noms"] for g in groupes if len(g["noms"]) > 1]}


def regrouper(compte_id: int, noms, vers) -> list[list]:
    """Donne le nom `vers` à tous les pleins de ces noms. Rend [[id du plein, ancien nom]…], pour « Annuler »."""
    vers = texte(vers, "Nom")
    noms = [n for n in noms if isinstance(n, str) and n != vers] if isinstance(noms, list) else []
    if not vers:
        raise Refus("Donne un nom à la station.")
    if not noms:
        return []
    trous = ",".join("?" * len(noms))
    avant = [[p["id"], p["station"]] for p in rows(
        f"SELECT id, station FROM pleins WHERE compte_id=? AND station IN ({trous})", (compte_id, *noms))]
    if avant:
        sauvegarder("avant-regroupement")
        db = get_db()
        db.execute(f"UPDATE pleins SET station=? WHERE compte_id=? AND station IN ({trous})", (vers, compte_id, *noms))
        db.commit()
    return avant


def remettre(compte_id: int, avant) -> None:
    db = get_db()
    for ligne in avant if isinstance(avant, list) else []:
        if isinstance(ligne, list) and len(ligne) == 2:
            db.execute("UPDATE pleins SET station=? WHERE id=? AND compte_id=?", (texte(ligne[1], "Nom"), ligne[0], compte_id))
    db.commit()
