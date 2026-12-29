-- Tables métier FuelLog (surcouche). Exécuté en plus du schéma de la base.
-- Cloisonnement par utilisateur : colonne `compte_id` (compte effectif =
-- current_compte()["id"]). La base sait réattribuer ces lignes (voir set_email).

CREATE TABLE IF NOT EXISTS vehicules (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    compte_id       INTEGER NOT NULL,
    nom             TEXT NOT NULL,
    marque          TEXT DEFAULT '',
    modele          TEXT DEFAULT '',
    immatriculation TEXT DEFAULT '',
    annee           INTEGER,
    created_at      TEXT
);

CREATE TABLE IF NOT EXISTS pleins (
    id            INTEGER PRIMARY KEY,
    compte_id     INTEGER NOT NULL,
    vehicule_id   INTEGER,
    date          TEXT NOT NULL,
    type          TEXT NOT NULL,
    kmDepart      INTEGER,
    kmTotal       INTEGER,
    estimPlein    REAL,
    estimRestante REAL,
    total         REAL DEFAULT 0,
    litres        REAL DEFAULT 0,
    prixL         REAL DEFAULT 0,
    station       TEXT DEFAULT '',
    estPlein      INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS entretiens (
    id            INTEGER PRIMARY KEY,
    compte_id     INTEGER NOT NULL,
    vehicule_id   INTEGER,
    date          TEXT NOT NULL,
    km            INTEGER,
    categorie     TEXT,
    commentaire   TEXT DEFAULT '',
    cout          REAL DEFAULT 0,
    created_at    TEXT
);

CREATE TABLE IF NOT EXISTS entretien_fichiers (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    entretien_id  INTEGER NOT NULL,
    filename      TEXT NOT NULL,
    original_name TEXT,
    mimetype      TEXT,
    FOREIGN KEY(entretien_id) REFERENCES entretiens(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS types_entretien (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    compte_id INTEGER NOT NULL,
    nom       TEXT NOT NULL,
    UNIQUE(compte_id, nom)
);

CREATE TABLE IF NOT EXISTS favoris (
    id        TEXT NOT NULL,
    compte_id INTEGER NOT NULL,
    nom       TEXT NOT NULL,
    adresse   TEXT,
    lat       REAL,
    lng       REAL,
    ville     TEXT,
    prix_json TEXT DEFAULT '{}',
    PRIMARY KEY (compte_id, id)
);

-- Vrai nom et position des stations, trouvés sur OpenStreetMap et gardés pour ne pas
-- les redemander à chaque visite. nom vide = cherchée, sans correspondance.
CREATE TABLE IF NOT EXISTS stations_osm (
    id     TEXT PRIMARY KEY,
    nom    TEXT NOT NULL DEFAULT '',
    lat    REAL,
    lng    REAL,
    vu_le  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Vraies positions et noms de toutes les stations de France (OpenStreetMap et État, rapprochés par
-- leur numéro officiel). Refait chaque semaine depuis data.gouv.fr : rien n'y est saisi à la main.
CREATE TABLE IF NOT EXISTS stations_ref (
    id     TEXT PRIMARY KEY,
    nom    TEXT NOT NULL DEFAULT '',
    lat    REAL NOT NULL,
    lng    REAL NOT NULL
);

-- Position corrigée par la personne (« Je suis à cette station ») : elle passe avant toutes les autres.
CREATE TABLE IF NOT EXISTS stations_places (
    compte_id INTEGER NOT NULL,
    id        TEXT NOT NULL,
    lat       REAL NOT NULL,
    lng       REAL NOT NULL,
    le        TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (compte_id, id)
);

-- Clé de chaque saisie envoyée : un plein renvoyé après une coupure de réseau n'est pas compté deux fois.
CREATE TABLE IF NOT EXISTS envois (
    compte_id INTEGER NOT NULL,
    cle       TEXT NOT NULL,
    plein_id  INTEGER NOT NULL,
    le        TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (compte_id, cle)
);

-- Rappels d'un véhicule : à une date, à un kilométrage, ou les deux (le premier atteint compte).
-- tous_les_mois / tous_les_km : l'intervalle avant le suivant ; vides, le rappel ne sert qu'une fois.
CREATE TABLE IF NOT EXISTS rappels (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    compte_id     INTEGER NOT NULL,
    vehicule_id   INTEGER,
    nom           TEXT NOT NULL,
    date_prevue   TEXT,
    km_prevu      INTEGER,
    tous_les_mois INTEGER,
    tous_les_km   INTEGER,
    fait_le       TEXT,
    fait_km       INTEGER,
    actif         INTEGER NOT NULL DEFAULT 1,
    cree_le       TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS pneus (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    compte_id   INTEGER NOT NULL,
    vehicule_id INTEGER,
    position    TEXT NOT NULL,
    marque      TEXT NOT NULL DEFAULT '',
    pose_le     TEXT NOT NULL,
    pose_km     INTEGER NOT NULL,
    cout        REAL NOT NULL DEFAULT 0,
    retire_le   TEXT,
    retire_km   INTEGER
);
