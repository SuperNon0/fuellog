"""Commandes de FuelLog.

    python manage.py sauvegarder        # copie la base dans data/sauvegardes/ (à faire avant une mise à jour)
    python manage.py comptes            # liste les comptes (e-mail, rôle, dernière visite)
"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)


def _app():
    from panel import create_app
    return create_app()


def sauvegarder(args: list[str]) -> None:
    from panel.db import sauvegarder as copie
    with _app().app_context():
        chemin = copie(args[0] if args else "manuelle")
    print(f"✓ Sauvegarde faite : {chemin}")


def comptes(args: list[str]) -> None:
    from panel.db import get_db
    with _app().app_context():
        for c in get_db().execute("SELECT id, email, nom, role, actif, vu_le FROM comptes ORDER BY id"):
            print(f"{c['id']:>3}  {c['email']:<35} {c['role']:<7} {'actif' if c['actif'] else 'suspendu':<9} vu le {c['vu_le']}")


_COMMANDS = {"sauvegarder": sauvegarder, "comptes": comptes}


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in _COMMANDS:
        print("Commandes : " + ", ".join(_COMMANDS))
        sys.exit(1)
    _COMMANDS[sys.argv[1]](sys.argv[2:])


if __name__ == "__main__":
    main()
