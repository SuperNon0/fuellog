# CLAUDE.md : FuelLog

FuelLog suit les pleins de carburant, la consommation, les stations et le carnet
d'entretien. Flask + SQLite, servi par gunicorn (port 8000) dans un LXC Proxmox, publié sur
https://fuellog.super-nono.cc derrière la passerelle Authentik de Noë. C'est un site du
**panel de la Passerelle** : la connexion, la barre, les Paramètres, le logo et les mises à
jour viennent du hub. Tous les textes de l'interface et les réponses sont en **français simple**.

## Repères

- `passerelle_kit.py` et `passerelle_auth.py` (racine) : le kit, copié tel quel depuis le hub.
  **Ne jamais les modifier** : l'agent les remplace à chaque mise à jour.
- `panel/` : la fondation (création de l'app, base, comptes).
  - `panel/passerelle.py` : ce que FuelLog déclare au kit (6 menus, 4 sections de
    Paramètres, Mes données, outils Claude). `le_kit()` rend le kit.
  - `panel/comptes.py` : compte local par e-mail, créé à la première visite, lu par
    `kit.utilisateur()` ; décorateur `@compte_requis` (pages et API).
  - `panel/db.py` : `sauvegarder()` copie la base dans `data/sauvegardes/`.
    Une sauvegarde est faite toute seule avant toute nouvelle table, avant tout import et avant
    « Tout effacer » ou la suppression d'un véhicule.
- `app/` : le métier.
  - `metier.py` : base, calculs et contrôle des valeurs reçues (`plein_valide`…), partagés entre
    les écrans et Claude. Une valeur refusée lève `Refus` : sa phrase part telle quelle, en 400.
    `plein_a_la_pompe()` : une saisie ferme le plein d'avant et ouvre le nouveau. `trajets()` : la
    consommation, de plein complet à plein complet, rangée sur le plein qui ferme le trajet ; la même
    règle est dans `calculs.js` (un test compare les deux). Une donnée manque : pas de résultat.
  - `stations.py` : les prix viennent toujours de l'État (gardés 10 min). La place et le nom viennent, dans
    l'ordre : de la personne (`stations_places`, son favori ou son dernier plein), du fichier « Stations-service »
    de data.gouv.fr (`stations_ref`, relu chaque semaine, licence ODbL), d'OpenStreetMap (`stations_osm`), de l'État.
    `station_ici()` : `sure` seulement si une seule station est possible.
  - `noms_stations.py` : un seul nom par station (proposer, réunir après une copie de la base, annuler).
  - `rappels.py` : rappels (date, kilométrage, retour) et pneus. Aucune notification Discord : Noë a dit non.
  - `carnet_pdf.py` : le carnet d'entretien et le dossier de vente en PDF (jamais les dépenses de carburant).
  - `routes.py` (`/`, `/parametres`, `/api/*`), `donnees.py` (export, import),
    `outils.py` (outils Claude : lire et ajouter, **jamais supprimer**, décidé avec Noë).
  - `templates/fuellog.html` : tous les écrans, un par ancre. `static/js/` : `api.js` et
    `vehicules.js` servent aux deux pages, `settings.js` seulement à `/parametres`. `saisie.js` : le
    formulaire de plein et les pleins gardés sans réseau (la `cle` évite qu'un plein compte deux fois).
- `nouveautes.json` : la version. Chaque envoi la monte (+0.0.1 pour une correction) ;
  1.0.0 quand Noë valide. `docs/IDEES.md` : les idées pour plus tard.
- Commandes : `python manage.py sauvegarder`, `python manage.py comptes`,
  `python -m pytest tests -q`.
- `gunicorn.conf.py` (lu tout seul) : quatre demandes à la fois par processus.
- La page `/` part avec ses données (`CONTEXTE.depart`) : aucun appel au démarrage. Un gros script
  (graphiques, carte) se charge par `chargerScript()`, dans l'écran qui s'en sert.
- Un appel refusé lève `ErreurApi` dans la page : ne jamais tester `r.error`.
- Les données sont rangées par `compte_id`. Le compte n° 1 garde les données
  d'avant la passerelle : il revient toujours à `FUELLOG_COMPTE_PRINCIPAL` (e-mail) ou, à
  défaut, au premier administrateur qui ouvre le site.
- Toute requête qui modifie (`POST`, `PUT`, `PATCH`, `DELETE` sur `/api/*`) doit
  porter l'en-tête `X-FuelLog: 1` (déjà fait par `apiCall` dans `api.js`). Seules les
  adresses du kit y échappent (`/api/commun/`, `/api/mcp`) : il les contrôle lui-même.
- Garder `Referrer-Policy: strict-origin-when-cross-origin`, sinon la carte reste vide.
  Pas de `X-Frame-Options` : la passerelle le règle.
- Le nom d'un fichier reçu ne sert jamais de chemin (`uploads/` : noms tirés par FuelLog).
- Aucune notification aujourd'hui.
- Ne jamais supprimer ni réécrire de données sans l'accord de Noë ; sauvegarder
  la base avant toute migration. Une table ou une colonne qui ne sert plus reste là.

## Barre, Paramètres et style : ceux du hub

1. Chaque page charge `/commun/v1/commun.css` et `/commun/v1/commun.js` (`_head.html`), puis
   `fuellog.css` et les scripts de FuelLog. Plus de `design-encre/`, plus de copie du style.
2. **La barre est dessinée par le hub** à partir de `kit.menu(...)`. Ne jamais en remettre une
   dans la page. Le nombre de pleins en attente : `updateBadge()` dans `app.js`.
   Pas de `data-page` sur `<body>` de la page principale : c'est l'ancre qui dit l'écran.
3. **« Nouveau plein » est le geste principal** : à un appui sur chaque écran (`.fl-veh`).
4. `/parametres` est la page commune. Un réglage de FuelLog est une section
   `libre=True, admin=False`, dessinée par `Commun.section(id, …)` dans `settings.js`.
   Ils sont propres à chaque compte : jamais en `Reglage`, qui vaut pour tout le site.
5. `fuellog.css` : seulement des classes `fl-…`, aucun élément commun ni jeton redéfini.
   Toutes les couleurs passent par les jetons (`jeton('--accent')` dans `api.js` pour les
   graphiques et la carte). Aucun vert, aucun flou, aucun effet verre.
6. Les pages prennent toute la largeur (Noë a un écran de 2560 px).
7. **Toute explication va dans une bulle « ? »** (`q(...)` dans `_macros.html`), jamais en
   texte sous un élément.
   Animations : seulement celles du hub (`Anim.…`, `Encre.animerEntree`, `data-anim`), derrière
   `window.Anim &&`. Ni `@keyframes`, ni animation de Chart.js. Il en manque une : la demander au Hub.
8. Jamais d'`alert()`, `confirm()` ni `prompt()` : `Encre.confirmer`, `Encre.demander`,
   `Encre.toast`.
9. Les icônes propres à FuelLog sont dans `_icones.html` (et la liste `ICONES_FUELLOG` de
   `api.js`) ; les autres viennent de `/commun/v1/icones.svg`.
10. Chaque lien vers un fichier de FuelLog porte `?v=<empreinte>` (`panel/__init__.py`).
11. Vérifier chaque écran sur téléphone (390 px) et sur ordinateur, en clair et en sombre.

## Connexion : passerelle Authentik (super-nono.cc)

Ce site est publié derrière la passerelle de Noë (Authentik). Règles à respecter :

- **Pas de page de connexion, pas de mot de passe, pas de Cloudflare Access** dans
  l'app. Authentik connecte les personnes avant qu'elles n'arrivent ici.
- L'identité se lit **uniquement** par le kit : `kit.utilisateur()`, `kit.est_admin()`
  (ici, `compte_courant()` dans `panel/comptes.py`). Ne jamais lire `X-Authentik-*` directement : ils ne valent
  que si `X-Passerelle-Cle` correspond à `PASSERELLE_CLE`.
- Une personne est identifiée par son **e-mail** (`X-Authentik-Email`), en minuscules.
  Admin = groupe « authentik Admins » (`u.admin`).
- Pages et API de FuelLog : `@compte_requis`.
- Tout ce qui est appelé par une machine (autre site sur l'IP locale, Home
  Assistant, webhook) arrive **sans** Authentik : vérifier un jeton
  (`SERVICE_JETONS`, `Authorization: Bearer`) ou une signature HMAC
  (`signature_valide`). Jamais de chemin public qui modifie des données sans vérification.
- **Claude (MCP)** : entièrement fait par le kit, sur `/api/mcp`, avec son guichet OAuth. Un
  outil se déclare avec `@kit.outil` dans `app/outils.py`. Ne pas réécrire l'OAuth, ne pas
  inventer de clé dans l'URL ni d'en-tête. Adresse : `https://fuellog.super-nono.cc/api/mcp`,
  Client ID et secret vides. « Déconnecter Claude » est dans Paramètres → Claude.
- **Comptes** : un compte local par e-mail, créé à la première visite. Rôles et suspension dans le site ; qui peut
  **entrer** se règle dans le hub (« Réservé à certains groupes »), pas dans l'app.
- **Pages ouvertes à tous** (ex. salon de jeu par QR code, WebSocket) : chemins
  publics déclarés dans le hub, aucune lecture d'identité Authentik dessus,
  actions limitées, jamais d'action d'admin.
- **Adresses sans connexion** (`/sante`, `/statut`, manifeste, icônes) : données par le kit.
  Les images de `app/static/icones/` sont le secours : le vrai logo vient du hub.
- Tout nouveau chemin public doit être ajouté dans le hub (Sites → le site →
  Chemins ouverts sans connexion) et signalé à Noë.
- Notifications : via BotPanel (`POST {BOTPANEL_URL}/api/notify`, adresse locale), jamais Discord en direct.
- Dev local : `PASSERELLE_CLE` vide + `PASSERELLE_DEV_EMAIL=...` (+ `PASSERELLE_DEV_ADMIN=1`).
- Variables `.env` : `PASSERELLE_CLE`, `SERVICE_JETONS` (format `nom:jeton,nom2:jeton2`, jetons d'au moins 24 caractères).

Guides complets, dépôt SuperNon0/site : `passerelle/kits/python/LISEZMOI.md`,
`passerelle/docs/barre-commune.md`, `passerelle/charte/CHARTE.md`.
