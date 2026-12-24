#!/usr/bin/env bash
#
# ============================================================================
#  FuelLog : passer l'installation actuelle au panel de la Passerelle.
#
#  À lancer UNE fois, en root, dans le conteneur de FuelLog :
#      BRANCHE=panel-passerelle bash passer-au-panel.sh son.email@exemple.fr
#  (l'e-mail est celui d'Authentik : ce compte garde toutes les données d'aujourd'hui)
#
#  Marche depuis l'ancienne version (mot de passe ou Cloudflare) comme depuis
#  celle du 4/12. Relançable sans risque.
#
#  1. vérifie tout avant de toucher à quoi que ce soit ;
#  2. garde la base, les factures, le .env et l'unité systemd dans
#     /root/fuellog-avant-panel-<date>/ ;
#  3. prend la branche et installe les dépendances ;
#  4. complète le .env (anciens réglages mis en commentaire, rien n'est effacé) ;
#  5. redémarre et vérifie que le site répond, protégé, avec toutes ses données.
#  Au moindre échec, tout est remis comme avant.
#
#  Revenir en arrière plus tard, à la main :
#      bash /root/fuellog-avant-panel-<date>/passer-au-panel.sh --revenir /root/fuellog-avant-panel-<date>
# ============================================================================
set -Eeuo pipefail

APP=/opt/fuellog
COMPTE=fuellog
SERVICE=fuellog
PORT=8000                       # le même que dans passerelle.json
UNITE=/etc/systemd/system/$SERVICE.service
URL_SITE=https://fuellog.super-nono.cc
BRANCHE=${BRANCHE:-main}
ANCIENS_REGLAGES="CF_ACCESS_TEAM_DOMAIN CF_ACCESS_AUD CF_VERIFY_JWT ALLOW_LOCAL_LOGIN ADMIN_PASSWORD
                  ALLOWED_EMAILS SESSION_COOKIE_SECURE BRAND_PREFIX BRAND_SUFFIX BRAND_BADGE"
TABLES="vehicules types_entretien pleins entretiens entretien_fichiers favoris"

SAUVE=""        # dossier de sauvegarde
ETAPE="vérifications"
TOUCHE=0        # 1 : l'installation a commencé à changer, un échec doit tout remettre

log()  { echo -e "\033[1;36m[panel]\033[0m $*"; }
ok()   { echo -e "\033[1;32m[ok]\033[0m $*"; }
fail() { echo -e "\033[1;31m[erreur]\033[0m $*" >&2; exit 1; }

# Le dossier est au compte fuellog : git le refuse à root sans cette ligne.
depot() { git -c safe.directory="$APP" -C "$APP" "$@"; }

# La dernière valeur de CLE= dans le .env, sans guillemets.
lire_env() {
    { grep -E "^$1=" "$APP/.env" || true; } | tail -n1 | cut -d= -f2- | tr -d '\r' | sed -E "s/^[\"'](.*)[\"']\$/\1/"
}

base() { local b; b=$(lire_env DATABASE_PATH); b=${b:-$APP/data/fuellog.db}; [[ $b == /* ]] || b=$APP/$b; echo "$b"; }

copier_base() {     # copie cohérente, même si un -wal traîne
    python3 - "$1" "$2" <<'PY'
import sqlite3, sys
s = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
d = sqlite3.connect(sys.argv[2])
s.backup(d)
assert d.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "base abîmée"
d.close()
PY
}

compter() {         # « pleins=47 vehicules=2 … », pour comparer avant et après
    python3 - "$1" $TABLES <<'PY'
import sqlite3, sys
db = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
la = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
print(" ".join(f"{t}={db.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]}" for t in sys.argv[2:] if t in la))
PY
}

repond() {          # repond <chemin> <code attendu>
    local i
    for i in $(seq 1 "${ESSAIS:-30}"); do
        if [[ $(curl -s -o /dev/null --max-time 3 -w '%{http_code}' "http://127.0.0.1:$PORT$1" || true) == "$2" ]]; then return 0; fi
        sleep 1
    done
    return 1
}

vivant() {          # n'importe quelle réponse : l'ancienne version n'a pas toujours /sante
    curl -s -o /dev/null --max-time 5 --retry "${ESSAIS:-30}" --retry-delay 1 --retry-connrefused "http://127.0.0.1:$PORT/"
}

dependances() { runuser -u "$COMPTE" -- "$APP/.venv/bin/pip" install --quiet --disable-pip-version-check -r "$APP/requirements.txt"; }

# ---------------------------------------------------------------- tout remettre
# remettre <dossier> <oui|non : remettre aussi la base>
remettre() {
    local d=$1 avec_base=$2 commit branche b
    commit=$(cat "$d/commit")
    branche=$(cat "$d/branche")
    systemctl stop "$SERVICE" || true
    if [[ -n $branche ]]; then depot checkout --quiet --force -B "$branche" "$commit"; else depot checkout --quiet --force --detach "$commit"; fi
    [[ ! -s $d/modifications.diff ]] || depot apply --whitespace=nowarn "$d/modifications.diff" \
        || echo "  Tes retouches du code sont dans $d/modifications.diff (à remettre à la main)." >&2
    [[ ! -f $d/hors-git.tar ]] || tar -xf "$d/hors-git.tar" -C "$APP"
    cp -p "$d/env" "$APP/.env"
    cp -p "$d/fuellog.service" "$UNITE"
    systemctl daemon-reload || true
    if [[ $avec_base == oui && -f $d/fuellog.db ]]; then
        b=$(base)
        # La base de l'essai raté est gardée à côté, au cas où.
        [[ ! -f $b ]] || copier_base "$b" "$d/base-apres-echec.db" || cp "$b" "$d/base-apres-echec.db"
        rm -f "$b-wal" "$b-shm" "$b-journal"
        cp "$d/fuellog.db" "$b"
        mkdir -p "$(dirname "$b")/uploads"
        [[ ! -d $d/uploads ]] || cp -an "$d/uploads/." "$(dirname "$b")/uploads/" 2>/dev/null || true
        chown -R "$COMPTE:$COMPTE" "$(dirname "$b")"
    fi
    chown -R "$COMPTE:$COMPTE" "$APP"
    dependances || echo "  Les dépendances n'ont pas pu être revues ; celles en place servent." >&2
    systemctl restart "$SERVICE"
}

fin() {
    local code=$?
    trap - EXIT INT TERM HUP
    [[ $code -ne 0 ]] || exit 0
    [[ $TOUCHE -eq 1 ]] || { echo "  Rien n'a été changé." >&2; exit "$code"; }
    echo -e "\033[1;31m[erreur]\033[0m Problème à l'étape « $ETAPE ». Je remets tout comme avant…" >&2
    if (remettre "$SAUVE" oui) && vivant; then
        echo "  FuelLog remarche comme avant. Sauvegarde gardée dans $SAUVE." >&2
    else
        echo "  Le retour n'est pas complet. Tout est dans $SAUVE ; regarde : journalctl -u $SERVICE -n 50" >&2
    fi
    exit "$code"
}
trap fin EXIT
trap 'exit 130' INT TERM HUP

main() {
[[ $EUID -eq 0 ]] || fail "Lance ce script en root."
for outil in git curl python3 systemctl runuser; do command -v $outil >/dev/null || fail "$outil manque : apt-get install -y git curl python3"; done
[[ -d $APP/.git ]] || fail "$APP n'est pas le dépôt git de FuelLog."
[[ -f $APP/.env ]] || fail "$APP/.env introuvable."
[[ -x $APP/.venv/bin/pip ]] || fail "$APP/.venv introuvable."
[[ -f $UNITE ]] || fail "$UNITE introuvable."
id "$COMPTE" &>/dev/null || fail "Le compte « $COMPTE » n'existe pas."

# ---------------------------------------------------------------- retour demandé à la main
if [[ ${1:-} == --revenir ]]; then
    local d=${2:-}
    [[ -f $d/commit && -f $d/env && -f $d/fuellog.service ]] || fail "Donne le dossier de sauvegarde : --revenir /root/fuellog-avant-panel-<date>"
    log "Retour à la version d'avant (tes données d'aujourd'hui restent)…"
    remettre "$d" non
    vivant || fail "FuelLog ne répond pas : journalctl -u $SERVICE -n 50"
    ok "FuelLog est revenu à la version d'avant, avec les données d'aujourd'hui."
    echo "  La base du jour du passage est gardée : $d/fuellog.db"
    return 0
fi

# ---------------------------------------------------------------- 1. vérifier
local email port cle avant apres date b
email=$(printf '%s' "${1:-}" | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]')
[[ $email =~ ^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]+$ ]] || fail "Donne ton e-mail Authentik : BRANCHE=$BRANCHE bash passer-au-panel.sh ton.email@exemple.fr"

port=$( { systemctl cat "$SERVICE" 2>/dev/null || cat "$UNITE"; } | grep -E '^ExecStart=.' | tail -n1 \
        | grep -oE -- '(-b|--bind)[ =][^ ]*:[0-9]+' | grep -oE '[0-9]+$' || true)
[[ -n $port ]] || fail "Je ne trouve pas le port de FuelLog dans $UNITE."
[[ $port == "$PORT" ]] || fail "FuelLog écoute sur le port $port, mais passerelle.json attend $PORT. Dis-le à Claude avant de continuer."

b=$(base)
[[ -f $b ]] || fail "Base introuvable : $b"

cle=$(lire_env PASSERELLE_CLE)
cle=${cle:-${PASSERELLE_CLE:-}}
if [[ -z $cle ]] && { : </dev/tty; } 2>/dev/null; then
    echo "La clé est la ligne PASSERELLE_CLE= du .env de la Passerelle. Elle ne s'affichera pas."
    read -rsp "Colle-la ici, puis Entrée : " cle </dev/tty || true
    echo
fi
cle=$(printf '%s' "$cle" | tr -d "[:space:]\"'")
cle=${cle#PASSERELLE_CLE=}
[[ -n $cle ]] || fail "Sans la clé de la Passerelle, personne ne pourrait entrer."
[[ $cle =~ ^[A-Za-z0-9._~+/=-]{16,}$ ]] || fail "Cette clé est trop courte ou contient un signe inattendu : recopie-la en entier."

log "Je regarde la branche $BRANCHE…"
local peu=()
[[ $(depot rev-parse --is-shallow-repository) == false ]] || peu=(--depth 1)
depot fetch --quiet "${peu[@]}" origin "+refs/heads/$BRANCHE:refs/remotes/origin/$BRANCHE" \
    || fail "La branche $BRANCHE ne se télécharge pas."
depot cat-file -e "origin/$BRANCHE:passerelle.json" 2>/dev/null || fail "La branche $BRANCHE n'est pas encore au modèle du panel."
chown -R "$COMPTE:$COMPTE" "$APP/.git"      # rien à root dans le dépôt, même si on s'arrête là

# ---------------------------------------------------------------- 2. garder
ETAPE="sauvegarde"
date=$(date +%Y%m%d-%H%M%S)
SAUVE=/root/fuellog-avant-panel-$date
install -d -m 700 "$SAUVE"
depot rev-parse HEAD > "$SAUVE/commit"
depot symbolic-ref --quiet --short HEAD > "$SAUVE/branche" || true
depot update-ref "refs/avant-panel/$date" HEAD          # git ne jettera jamais cette version
depot diff --binary HEAD > "$SAUVE/modifications.diff"
if [[ -n $(depot ls-files --others --exclude-standard) ]]; then
    depot ls-files --others --exclude-standard -z | tar -cf "$SAUVE/hors-git.tar" -C "$APP" --null -T -
fi
cp -p "$APP/.env" "$SAUVE/env"
cp -p "$UNITE" "$SAUVE/fuellog.service"

TOUCHE=1
log "J'arrête FuelLog le temps du passage…"
systemctl stop "$SERVICE"
copier_base "$b" "$SAUVE/fuellog.db"
[[ ! -d $(dirname "$b")/uploads ]] || cp -a "$(dirname "$b")/uploads" "$SAUVE/uploads"
avant=$(compter "$SAUVE/fuellog.db")
ok "Sauvegarde faite dans $SAUVE ($avant)."

# ---------------------------------------------------------------- 3. le code
ETAPE="nouvelle version"
log "Je prends la branche $BRANCHE…"
depot checkout --quiet --force -B "$BRANCHE" "origin/$BRANCHE"
cp "$APP/deploy/passer-au-panel.sh" "$SAUVE/passer-au-panel.sh"
chown -R "$COMPTE:$COMPTE" "$APP"
ETAPE="dépendances"
dependances

# ---------------------------------------------------------------- 4. le .env
ETAPE="réglages (.env)"
# La clé passe par l'environnement, jamais par la ligne de commande (visible de tous dans ps).
CLE_SITE=$cle python3 - "$APP/.env" "$email" "$URL_SITE" $ANCIENS_REGLAGES <<'PY'
import os, sys
chemin, email, url, *anciens = sys.argv[1:]
veut = {"PASSERELLE_CLE": os.environ["CLE_SITE"], "PASSERELLE_URL_SITE": url, "FUELLOG_COMPTE_PRINCIPAL": email}
lignes, vus = [], set()
for ligne in open(chemin, encoding="utf-8").read().splitlines():
    nom = ligne.split("=", 1)[0].strip() if "=" in ligne and not ligne.lstrip().startswith("#") else ""
    if nom in anciens or nom in vus:
        ligne = f"# (ancien, plus utilisé) {ligne}"
    elif nom in veut:
        vus.add(nom)
        ligne = f"{nom}={veut[nom]}"
    lignes.append(ligne)
lignes += [f"{n}={v}" for n, v in veut.items() if n not in vus]
with open(chemin, "w", encoding="utf-8") as f:      # même fichier : ses droits ne changent pas
    f.write("\n".join(lignes) + "\n")
PY
chown "$COMPTE:$COMPTE" "$APP/.env"
chmod 640 "$APP/.env"

# ---------------------------------------------------------------- 5. redémarrer, vérifier
ETAPE="redémarrage"
log "Je redémarre FuelLog…"
systemctl restart "$SERVICE"
repond /sante 200 || fail "Le site ne répond pas sur /sante."
[[ $(curl -s --max-time 5 "http://127.0.0.1:$PORT/sante") == ok* ]] || fail "/sante ne dit pas ok."
ETAPE="vérification de la protection"
repond / 401 || fail "Le site s'ouvre sans passer par la Passerelle."
ETAPE="vérification des données"
apres=$(compter "$b")
[[ $apres == "$avant" ]] || fail "Le compte n'y est pas : avant $avant, après $apres."

ok "FuelLog est prêt pour le panel (branche $BRANCHE). Données : $apres."
echo
echo "La suite, dans le hub : Sites → FuelLog, puis ouvrir $URL_SITE."
echo "Pour revenir à la version d'avant, à la main :"
echo "  bash $SAUVE/passer-au-panel.sh --revenir $SAUVE"
}

main "$@"
