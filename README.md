# FuelLog

Application web de **suivi de carburant et d'entretien** pour un ou plusieurs
véhicules, publiée sur **https://fuellog.super-nono.cc**. C'est un site du panel de la
Passerelle : connexion, barre, Paramètres, style et mises à jour viennent du hub. Règles
pour travailler dessus : [`CLAUDE.md`](CLAUDE.md).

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
- **Paramètres** : la page commune à tous les sites, avec quatre sections à FuelLog
  (saisie d'un plein, mes véhicules, types d'entretien, exports).
- **Claude** : il lit les véhicules, pleins, statistiques, entretiens et prix des stations ; il
  ajoute un plein ou un entretien et complète un plein. Il ne peut rien supprimer.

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

## Passer une installation existante au panel

En root, dans le conteneur de FuelLog, une seule fois (marche depuis l'ancienne version comme
depuis celle du 4/12) :

```bash
export BRANCHE=panel-passerelle          # main une fois la pull request fusionnée
curl -fsSLO https://raw.githubusercontent.com/SuperNon0/fuellog/$BRANCHE/deploy/passer-au-panel.sh
bash passer-au-panel.sh ton.email@exemple.fr
```

Le script vérifie tout d'abord, garde la base, les factures, le `.env` et l'unité systemd dans
`/root/fuellog-avant-panel-<date>/`, puis passe à la nouvelle version. Au moindre problème, il
remet tout comme avant et le vérifie. Si la console se ferme, il continue : le résultat est dans
`journal.txt`, dans ce même dossier. Il affiche à la fin la commande pour revenir en arrière à la main.

## Brancher sur la Passerelle

1. **Hub** → Sites → FuelLog → Modifier : l'IP, le port 8000, le logo, le type « Avec un
   agent » et qui peut l'ouvrir.
2. **Hub** → Sites → FuelLog → « Brancher l'agent » : dossier `/opt/fuellog` ; coller la
   commande dans le conteneur.
3. **Pare-feu Proxmox** du conteneur : port 8000 ouvert seulement depuis l'IP de la Passerelle.

## Architecture

```
fuellog/
├── passerelle_kit.py · passerelle_auth.py   le kit de la Passerelle (copié tel quel)
├── passerelle.json      ce que l'agent doit savoir (service, santé, sauvegarde)
├── nouveautes.json      la version et ce qui a changé
├── panel/               fondation : app Flask, base, comptes, déclaration au kit
├── app/                 métier : routes, calculs, données, outils Claude, écrans
├── tests/               python -m pytest tests -q
├── deploy/              fuellog.service, passer-au-panel.sh
└── install.sh · proxmox/fuellog-lxc.sh · run.py · wsgi.py · manage.py
```

## Configuration (`.env`)

Voir [`.env.example`](.env.example).

| Variable | Effet |
|---|---|
| `PASSERELLE_CLE` | clé de la passerelle (obligatoire en production, une seule ligne) |
| `PASSERELLE_URL_SITE` | `https://fuellog.super-nono.cc` |
| `FUELLOG_COMPTE_PRINCIPAL` | e-mail qui reprend les données d'avant la passerelle (compte n° 1) |
| `DATABASE_PATH` | chemin de la base SQLite |
| `SECRET_KEY` | facultatif |

## Opérations

- **Sauvegarde de la base** : `sudo -u fuellog .venv/bin/python manage.py sauvegarder`
  (dans `data/sauvegardes/`). Une sauvegarde est aussi faite toute seule avant
  chaque migration de la base.
- **Comptes** : `sudo -u fuellog .venv/bin/python manage.py comptes`.
- **Mise à jour** : Paramètres → Mise à jour, ou depuis le hub. L'agent sauvegarde avant et
  revient tout seul en arrière si le site ne redémarre pas.
- **Santé** : `curl http://<ip>:8000/sante` répond `ok`.
- **Logs** : `journalctl -u fuellog -f`

## Développement local

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
PASSERELLE_DEV_EMAIL=toi@exemple.fr PASSERELLE_DEV_ADMIN=1 python run.py   # http://127.0.0.1:8000
```

Sur ton PC, le style et la barre viennent du hub (`/commun/v1/`) : sans accès au hub ni copie
faite par l'agent, les pages s'affichent sans leur habillage.

Tests : `pip install pytest` puis `python -m pytest tests -q`.
