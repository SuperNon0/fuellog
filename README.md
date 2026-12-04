# FuelLog

Application web de **suivi de carburant et d'entretien** pour un ou plusieurs
véhicules, publiée sur **https://fuellog.super-nono.cc** derrière la passerelle
Authentik de super-nono.cc. Design **Encre 1.3**. Règles pour travailler dessus :
[`CLAUDE.md`](CLAUDE.md).

---

## Fonctionnalités

- **Pleins en deux phases** : saisie rapide (phase 1), puis complément au plein
  suivant (km réels + estimation ODB) → calculs précis.
- **Plein complet vs ajout partiel** : un ajout est enregistré comme un plein
  mais exclu des moyennes par plein (conso, coût, fréquence).
- **Précision ODB** : compare l'autonomie annoncée par la voiture au réel, plus
  l'« autonomie réelle » (km parcourus + restant ODB au moment du plein).
- **Statistiques & graphiques** : dépense, litres, conso, prix/L, km, projection
  annuelle, filtrables par année.
- **Stations** (API prix carburants gouv.) : proches, favoris, prix, itinéraire.
- **Entretien** : date, km, catégorie, coût, commentaire, **photos/PDF de factures**
  et export d'un **carnet PDF** (récap + factures assemblées).
- **Multi-véhicules** : chaque plein / entretien rattaché à un véhicule.
- **Sauvegarde / restauration complète** en un fichier `.json` (véhicules, pleins,
  entretiens, favoris, **factures incluses**) — sert aussi à **migrer** d'une
  installation à une autre.
- **Export CSV** (pleins, entretiens).
- **Un compte par personne** : chacun a ses véhicules et ses pleins ; la connexion
  passe par Authentik (passerelle super-nono.cc).
- **Réglages** : apparence (5 couleurs, thème auto/clair/sombre), mon compte,
  ajout à l'écran d'accueil, carburant proposé, véhicules, types d'entretien, données.
- **Appli sur l'écran d'accueil** : `/manifest.webmanifest`, icônes dans `/icones/`.

---

---

## Installation (en une commande)

### Sur un hôte **Proxmox** (recommandé)
Colle ceci **dans le shell de l'hôte Proxmox** : ça crée un conteneur LXC Debian 12,
installe FuelLog et le démarre.

```bash
bash -c "$(wget -qLO - https://raw.githubusercontent.com/SuperNon0/fuellog/main/proxmox/fuellog-lxc.sh)"
```

### Sur une VM / un conteneur **Debian ou Ubuntu** déjà en place (en root)

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/SuperNon0/fuellog/main/install.sh)
```

L'installeur crée un utilisateur `fuellog`, un venv Python, le fichier `.env` et un
**service systemd** (redémarrage automatique), puis démarre tout.

## Brancher sur la passerelle

1. **Hub** : Sites → ajouter `fuellog` → `http://<ip>:8000`. Chemin ouvert sans
   connexion : `/sante` (le manifeste et les icônes sont ouverts d'office).
   Accès : « Réservé à certains groupes » si tu veux limiter qui entre.
2. **`.env`** : colle `PASSERELLE_CLE=` (une seule ligne) depuis le hub, puis
   `systemctl restart fuellog`.
3. **Pare-feu Proxmox** du conteneur : port 8000 ouvert seulement depuis l'IP de la passerelle.
4. Depuis le LXC de la passerelle :
   `./verifier-site.sh fuellog <ip>:8000 --sans-mcp --chemins "/sante" --page-privee /api/vehicules`

## Architecture

```
fuellog/
├── passerelle_auth.py   identité Authentik (copié tel quel du kit)
├── design-encre/        design Encre 1.3 (copié tel quel du hub)
├── panel/               fondation : app Flask, base, comptes, pages publiques
├── app/                 métier : routes /api/*, fuellog.html, JS et CSS du site
├── deploy/              fuellog.service
└── install.sh · proxmox/fuellog-lxc.sh · run.py · wsgi.py · manage.py
```

## Configuration (`.env`)

Voir [`.env.example`](.env.example).

| Variable | Effet |
|---|---|
| `PASSERELLE_CLE` | clé de la passerelle (obligatoire en production, une seule ligne) |
| `PASSERELLE_URL_SITE` | `https://fuellog.super-nono.cc` |
| `SERVICE_JETONS` | jetons des robots (`nom:jeton,…`) : vide, FuelLog n'a pas de chemin machine |
| `FUELLOG_COMPTE_PRINCIPAL` | e-mail qui reprend les données d'avant la passerelle (compte n° 1) |
| `DATABASE_PATH` | chemin de la base SQLite |
| `SECRET_KEY` | facultatif |

## Opérations

- **Sauvegarde de la base** : `sudo -u fuellog .venv/bin/python manage.py sauvegarder`
  (dans `data/sauvegardes/`). Une sauvegarde est aussi faite toute seule avant
  chaque migration de la base.
- **Comptes** : `sudo -u fuellog .venv/bin/python manage.py comptes`.
- **Mise à jour** : Réglages → Mise à jour (administrateurs), ou :
  ```bash
  cd /opt/fuellog && sudo -u fuellog git pull && \
    sudo -u fuellog .venv/bin/pip install -q -r requirements.txt && \
    sudo systemctl restart fuellog
  ```
- **Santé** : `curl http://<ip>:8000/sante` répond `ok`.
- **Logs** : `journalctl -u fuellog -f`

## Développement local

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
PASSERELLE_DEV_EMAIL=toi@exemple.fr PASSERELLE_DEV_ADMIN=1 python run.py   # http://127.0.0.1:8000
```
