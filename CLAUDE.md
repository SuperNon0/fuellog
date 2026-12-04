# CLAUDE.md : FuelLog

FuelLog suit les pleins de carburant, la consommation, les stations et le carnet
d'entretien. Flask + SQLite, servi par gunicorn dans un LXC Proxmox, publié sur
https://fuellog.super-nono.cc derrière la passerelle Authentik de Noë.
Tous les textes de l'interface et les réponses sont en **français simple**.

## Repères

- `panel/` : la fondation (création de l'app, base, comptes, pages publiques).
  - `panel/comptes.py` : compte local par e-mail, créé à la première visite ;
    décorateurs `@compte_requis` (pages et API) et `@admin_requis`.
  - `panel/publiques.py` : `/sante`, `/manifest.webmanifest`, `/icones/*`,
    `/apple-touch-icon.png` (sans connexion).
  - `panel/db.py` : `sauvegarder()` copie la base dans `data/sauvegardes/`.
    Une sauvegarde est faite toute seule avant toute migration.
- `app/` : le métier (routes `/api/*`, gabarit unique `fuellog.html`, JS par page).
- `design-encre/` : le design Encre 1.3, copié tel quel depuis le hub.
- `passerelle_auth.py` : copié tel quel depuis le kit de la passerelle.
- Commandes : `python manage.py sauvegarder`, `python manage.py comptes`.
- Les données sont rangées par `compte_id`. Le compte n° 1 garde les données
  d'avant la passerelle : il revient à `FUELLOG_COMPTE_PRINCIPAL` (e-mail) ou, à
  défaut, au premier administrateur qui ouvre le site.
- Toute requête qui modifie (`POST`, `PUT`, `PATCH`, `DELETE` sur `/api/*`) doit
  porter l'en-tête `X-FuelLog: 1` (déjà fait par `apiCall` dans `api.js`).
- Aucun chemin machine, aucun MCP, aucune notification, aucun service worker
  aujourd'hui. Seul chemin public à déclarer dans le hub : `/sante`.
- Ne jamais supprimer ni réécrire de données sans l'accord de Noë ; sauvegarder
  la base avant toute migration.

## Design

1. Le design est **Encre 1.3**, copié sans modification dans `design-encre/`
   (`encre.css`, `encre.js`, `polices.css`, `icones.svg`, polices). Pour le mettre
   à jour, recopier le dossier du hub, ne jamais l'éditer ici. Ce qui est propre
   à FuelLog va dans `app/static/css/fuellog.css`.
2. **Aucun effet verre** : ni `backdrop-filter`, ni flou, ni barre transparente.
3. `<head>` dans cet ordre (voir `app/templates/_head.html`, repris du hub) :
   script d'apparence (localStorage « encre-apparence », pose toujours
   `data-theme`), `polices.css`, `encre.css`, feuille du site, `encre.js` en
   `defer`. `<html data-accent-defaut="lavande">` : lavande par défaut, pas de
   thème vert. Menu latéral sur ordinateur, barre d'onglets flottante (`.tabbar`)
   sur téléphone, feuille « Plus », recherche rapide (Ctrl K).
4. Toutes les couleurs passent par les jetons de `:root` d'`encre.css` (graphiques
   et carte : `jeton('--accent')` dans `api.js`). Jamais d'`alert()`,
   `confirm()` ni `prompt()` : `Encre.confirmer`, `Encre.demander`, `Encre.toast`.
5. Chaque lien CSS/JS porte `?v=<empreinte>`, calculée au démarrage à partir du
   contenu des fichiers (`panel/__init__.py`). Cache long seulement avec la bonne
   empreinte, sinon `Cache-Control: no-cache`.
6. Vérifier chaque écran sur téléphone (390 px) et sur ordinateur, en clair et en sombre.

## Connexion : passerelle Authentik (super-nono.cc)

Ce site est publié derrière la passerelle de Noë (Authentik). Règles à respecter :

- **Pas de page de connexion, pas de mot de passe, pas de Cloudflare Access** dans
  l'app. Authentik connecte les personnes avant qu'elles n'arrivent ici.
- L'identité se lit **uniquement** avec `passerelle_auth.py` / `passerelle-auth.ts`
  (copié tel quel dans le projet, ne pas le réécrire) : `utilisateur()` /
  `lireUtilisateur()`. Ne jamais lire `X-Authentik-*` directement : ils ne valent
  que si `X-Passerelle-Cle` correspond à `PASSERELLE_CLE`.
- Une personne est identifiée par son **e-mail** (`X-Authentik-Email`), en minuscules.
  Admin = groupe « authentik Admins » (`u.admin`).
- Pages : `@connexion_requise` ou `@admin_requis`. API appelées aussi par des
  machines : `@personne_ou_machine`. Appels de machines seulement : `@machine_requise`.
- Tout ce qui est appelé par une machine (autre site sur l'IP locale, Home
  Assistant, webhook) arrive **sans** Authentik : vérifier un jeton
  (`SERVICE_JETONS`, `Authorization: Bearer`) ou une signature HMAC
  (`signature_valide`). Jamais de chemin public qui modifie des données sans vérification.
- **MCP (connecteur Claude)** : le site est son propre guichet OAuth (modèle
  RecipeLog), voir `passerelle/docs/mcp-oauth.md`. Rien à créer dans Authentik.
  - Flask : `brancher_mcp(app, nom="…")` puis `@mcp_requis` sur `/api/mcp`.
    TypeScript : `guichetMcp(req, "…")` en tête du routeur, `accesMcp(req)` dans `/api/mcp`.
    Ne pas réécrire l'OAuth, ne pas inventer de clé dans l'URL ni d'en-tête.
  - Serveur MCP sur `/api/mcp` uniquement. Chemins publics dans le hub :
    `/api/mcp$`, `/api/mcp/oauth/inscription`, `/api/mcp/oauth/jeton`,
    `/.well-known/oauth-protected-resource`, `/.well-known/oauth-authorization-server`.
    `/api/mcp/oauth/autoriser` et `/deconnecter` restent derrière Authentik.
  - `.env` : `PASSERELLE_URL_SITE=https://<site>.super-nono.cc`,
    `PASSERELLE_MCP_SECRET` (facultatif : vide = clé tirée de `PASSERELLE_CLE` et de l'adresse du site ; ne le demande pas à Noë), `PASSERELLE_MCP_POUR`
    (`admins` par défaut, `tous` ou un groupe), `PASSERELLE_MCP_FICHIER` (dossier sauvegardé).
  - Bouton « Déconnecter Claude » dans l'admin : `POST /api/mcp/oauth/deconnecter`.
  - Dans Claude : adresse `https://<site>.super-nono.cc/api/mcp`, Client ID et secret vides.
- **Comptes** : un compte local par e-mail, créé à la première visite (modèle :
  `exemple_comptes.py` du kit). Rôles et suspension dans le site ; qui peut
  **entrer** se règle dans le hub (« Réservé à certains groupes »), pas dans l'app.
- **Pages ouvertes à tous** (ex. salon de jeu par QR code, WebSocket) : chemins
  publics déclarés dans le hub, aucune lecture d'identité Authentik dessus,
  actions limitées, jamais d'action d'admin.
- **Appli sur l'écran d'accueil** : `/manifest.webmanifest`, icônes dans `/icones/`,
  `/apple-touch-icon.png` à la racine, entrée « Ajouter à l'écran d'accueil » dans
  Réglages. Le hub laisse toujours passer ces chemins sans connexion (le téléphone
  les lit sans cookie) : ne les déplace pas, sinon le raccourci prend l'icône de la
  page de connexion.
- Lien « Se déconnecter » : `/outpost.goauthentik.io/sign_out`.
  Lien « Mon compte » : `https://auth.super-nono.cc/if/user/`.
- Tout nouveau chemin public doit être ajouté dans le hub (Sites → le site →
  Chemins ouverts sans connexion) et signalé à Noë.
- Notifications : via BotPanel (`POST {BOTPANEL_URL}/api/notify`, adresse locale), jamais Discord en direct.
- Dev local : `PASSERELLE_CLE` vide + `PASSERELLE_DEV_EMAIL=...` (+ `PASSERELLE_DEV_ADMIN=1`).
- Variables `.env` : `PASSERELLE_CLE`, `SERVICE_JETONS` (format `nom:jeton,nom2:jeton2`, jetons d'au moins 24 caractères).

Guides complets : `passerelle/docs/brancher-un-projet.md` et `passerelle/docs/mcp-oauth.md` du dépôt SuperNon0/site.
