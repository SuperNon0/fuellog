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
#  Au moindre échec, tout est remis comme avant, puis vérifié. Si la console se ferme,
#  le passage continue : le résultat est dans /root/fuellog-avant-panel-<date>/journal.txt.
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
JOURNAL=""      # tout ce qui se passe à partir de la sauvegarde
ETAPE="vérifications"
AVANT=""        # le nombre de lignes de chaque table, avant
TOUCHE=0        # 0 : rien n'a changé ; 1 : FuelLog est arrêté ; 2 : le code a changé ; 3 : retour demandé à la main
DEMARRE=0       # 1 : la nouvelle version a tourné, elle a pu écrire dans la base

# Écrit à l'écran et, dès qu'il existe, dans le journal. Une console fermée n'arrête rien.
dire() {
    if [[ -n $JOURNAL ]]; then echo -e "$*" || true; fi
    { echo -e "$*" >&3; } 2>/dev/null || true
}
log()  { dire "\033[1;36m[panel]\033[0m $*"; }
ok()   { dire "\033[1;32m[ok]\033[0m $*"; }
fail() { dire "\033[1;31m[erreur]\033[0m $*"; exit 1; }
exec 3>&1

# À partir d'ici, tout va dans le journal ; fermer la console n'interrompt plus le passage.
ouvrir_journal() {
    JOURNAL=$1
    trap '' HUP PIPE
    exec >>"$JOURNAL" 2>&1
    echo "--- $(date '+%Y-%m-%d %H:%M:%S')"
}

# Le dossier est au compte fuellog : git le refuse à root sans cette ligne.
depot() { git -c safe.directory="$APP" -C "$APP" "$@"; }

# La dernière valeur de CLE= dans le .env, sans guillemets.
lire_env() {
    { grep -E "^$1=" "$APP/.env" || true; } | tail -n1 | cut -d= -f2- | tr -d '\r' | sed -E "s/^[\"'](.*)[\"']\$/\1/"
}

base() { local b; b=$(lire_env DATABASE_PATH); b=${b:-$APP/data/fuellog.db}; [[ $b == /* ]] || b=$APP/$b; echo "$b"; }

compter() {         # « pleins=47 vehicules=2 … », pour comparer avant et après
    python3 - "$1" $TABLES <<'PY'
import sqlite3, sys
db = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
la = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
print(" ".join(f"{t}={db.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]}" for t in sys.argv[2:] if t in la))
PY
}

# copier_base <de> <vers> : la copie ne prend son nom qu'une fois complète et contrôlée.
copier_base() {
    local n
    rm -f "$2.partiel" || return 1
    python3 - "$1" "$2.partiel" <<'PY' || { rm -f "$2.partiel"; return 1; }
import os, sqlite3, sys
s = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
d = sqlite3.connect(sys.argv[2])
s.backup(d)
if d.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
    sys.exit("copie de la base abîmée")
d.close()
f = os.open(sys.argv[2], os.O_RDONLY)
os.fsync(f)
PY
    n=$(compter "$1") && [[ -n $n && $(compter "$2.partiel") == "$n" ]] || { rm -f "$2.partiel"; return 1; }
    mv -f "$2.partiel" "$2"
}

remplacer() { cp -p "$1" "$2.partiel" && mv -f "$2.partiel" "$2"; }       # jamais un fichier à moitié écrit

reponse() { curl -s -o /dev/null --max-time 5 -w '%{http_code}' "http://127.0.0.1:$PORT$1" || true; }

repond() {          # repond <chemin> <code attendu>
    local _
    for _ in $(seq 1 "${ESSAIS:-30}"); do
        [[ $(reponse "$1") != "$2" ]] || return 0
        sleep 1
    done
    return 1
}

dependances() { runuser -u "$COMPTE" -- "$APP/.venv/bin/pip" install --quiet --disable-pip-version-check -r "$APP/requirements.txt"; }

place_libre() {     # avant d'arrêter quoi que ce soit : de quoi copier, installer et revenir
    local b=$1 d base_ko=0 factures_ko=0 racine app
    base_ko=$(du -ck "$b"* | tail -n1 | cut -f1)
    d=$(dirname "$b")/uploads
    [[ ! -d $d ]] || factures_ko=$(du -sk "$d" | cut -f1)
    racine=$((base_ko + factures_ko + 51200))           # /root : la sauvegarde, et 50 Mo de marge
    app=$((base_ko * 2 + 204800))                       # /opt : les copies de la base, et 200 Mo de marge
    if [[ $(stat -c %d /root) == "$(stat -c %d "$APP")" ]]; then racine=$((racine + app)); app=$racine; fi
    [[ $(df --output=avail -k /root | tail -n1) -ge $racine ]] || fail "Pas assez de place dans /root : il faut $((racine / 1024)) Mo libres."
    [[ $(df --output=avail -k "$APP" | tail -n1) -ge $app ]] || fail "Pas assez de place dans $APP : il faut $((app / 1024)) Mo libres."
}

# ---------------------------------------------------------------- tout remettre
# Ces fonctions sont appelées dans un « if » : bash n'y arrête rien tout seul, chaque étape
# qui compte dit donc elle-même qu'elle a raté.
remettre_code() {   # remettre_code <dossier>
    local d=$1 commit branche
    commit=$(cat "$d/commit") || return 1
    branche=$(cat "$d/branche")
    rm -f "$APP/.git/index.lock"                        # laissé par un git coupé en route
    if [[ -n $branche ]]; then depot checkout --quiet --force -B "$branche" "$commit"; else depot checkout --quiet --force --detach "$commit"; fi
    if [[ $(depot rev-parse HEAD) != "$commit" ]] || ! depot diff --quiet "$commit"; then
        echo "git n'a pas pu revenir : je remets la copie du code."
        tar -xf "$d/code.tar" -C "$APP" || return 1
        if [[ -n $branche ]]; then
            depot update-ref "refs/heads/$branche" "$commit" && depot symbolic-ref HEAD "refs/heads/$branche" || return 1
        else
            depot update-ref --no-deref HEAD "$commit" || return 1
        fi
        depot reset --quiet || return 1
    fi
    [[ $(depot rev-parse HEAD) == "$commit" ]] && depot diff --quiet "$commit" || return 1
    [[ ! -f $d/hors-git.tar ]] || tar -xf "$d/hors-git.tar" -C "$APP" || return 1
    [[ ! -s $d/modifications.diff ]] || depot apply --whitespace=nowarn "$d/modifications.diff" \
        || dire "  Tes retouches du code sont dans $d/modifications.diff (à remettre à la main)."
}

remettre_base() {   # remettre_base <dossier> <nombre de lignes attendu>
    local d=$1 b vieux s
    b=$(base)
    [[ -f $d/fuellog.db ]] || return 1
    copier_base "$d/fuellog.db" "$b.retour" && [[ $(compter "$b.retour") == "$2" ]] || return 1
    # La base de l'essai raté est mise de côté, jamais effacée. Renommer ne demande aucune place.
    vieux=$b.essai-rate-$(date +%Y%m%d-%H%M%S)
    for s in "" -wal -shm -journal; do [[ ! -e $b$s ]] || mv "$b$s" "$vieux$s" || return 1; done
    mv "$b.retour" "$b" || return 1
    if [[ -d $d/uploads ]]; then
        mkdir -p "$(dirname "$b")/uploads"
        cp -an "$d/uploads/." "$(dirname "$b")/uploads/"
    fi
    [[ $(compter "$b") == "$2" ]]
}

# remettre <dossier> <oui|non : la base aussi> : 0 seulement si tout est vraiment revenu.
remettre() {
    local d=$1 rate=0
    systemctl stop "$SERVICE"
    remettre_code "$d" || { rate=1; dire "  Le code d'avant n'est pas revenu."; }
    remplacer "$d/env" "$APP/.env" || { rate=1; dire "  Le .env d'avant n'est pas revenu."; }
    remplacer "$d/fuellog.service" "$UNITE" || { rate=1; dire "  L'unité systemd d'avant n'est pas revenue."; }
    systemctl daemon-reload
    if [[ $2 == oui ]]; then
        remettre_base "$d" "$AVANT" || { rate=1; dire "  La base n'a pas été remise ; la bonne copie est $d/fuellog.db"; }
    fi
    chown -R "$COMPTE:$COMPTE" "$APP" "$(dirname "$(base)")" || rate=1
    dependances || dire "  Les dépendances n'ont pas pu être revues ; celles en place servent."
    systemctl restart "$SERVICE" || rate=1
    return $rate
}

marche_comme_avant() {      # la même réponse qu'avant le passage, et pas seulement « ça répond »
    repond / "$(cat "$1/reponse")" || { dire "  FuelLog ne répond pas comme avant."; return 1; }
}

fin() {
    local code=$? bien=1 commande
    set +e
    trap - EXIT ERR
    [[ $code -ne 0 ]] || exit 0
    trap '' HUP INT TERM PIPE
    case $TOUCHE in
    0)  dire "  Rien n'a été changé."
        exit "$code" ;;
    1)  dire "\033[1;31m[erreur]\033[0m Problème à l'étape « $ETAPE ». Je redémarre FuelLog, resté tel quel…"
        systemctl restart "$SERVICE" || bien=0
        [[ $bien -eq 0 ]] || marche_comme_avant "$SAUVE" || bien=0 ;;
    2)  dire "\033[1;31m[erreur]\033[0m Problème à l'étape « $ETAPE ». Je remets tout comme avant…"
        if [[ $DEMARRE -eq 1 ]]; then remettre "$SAUVE" oui || bien=0; else remettre "$SAUVE" non || bien=0; fi
        marche_comme_avant "$SAUVE" || bien=0
        [[ $(compter "$(base)") == "$AVANT" ]] || { bien=0; dire "  La base n'a pas le même nombre de lignes qu'avant."; } ;;
    3)  dire "\033[1;31m[erreur]\033[0m Le retour n'est pas allé au bout. Je redémarre FuelLog…"
        systemctl restart "$SERVICE"
        bien=0 ;;
    esac
    if [[ $bien -eq 1 ]]; then
        dire "  Vérifié : FuelLog marche comme avant, avec toutes ses données. Détails : $JOURNAL"
    else
        commande="bash $SAUVE/passer-au-panel.sh --revenir $SAUVE"
        dire "\033[1;31m  FuelLog n'est PAS revenu complètement comme avant.\033[0m Ne supprime rien dans $SAUVE."
        dire "  À relancer : $commande"
        dire "  Détails : $JOURNAL et journalctl -u $SERVICE -n 50"
    fi
    exit "$code"
}
trap fin EXIT
trap 'exit 130' INT TERM HUP

main() {
[[ $EUID -eq 0 ]] || fail "Lance ce script en root."
for outil in git curl python3 systemctl runuser flock; do command -v $outil >/dev/null || fail "$outil manque : apt-get install -y git curl python3 util-linux"; done
[[ -d $APP/.git ]] || fail "$APP n'est pas le dépôt git de FuelLog."
[[ -f $APP/.env ]] || fail "$APP/.env introuvable."
[[ -x $APP/.venv/bin/pip ]] || fail "$APP/.venv introuvable."
[[ -f $UNITE ]] || fail "$UNITE introuvable."
id "$COMPTE" &>/dev/null || fail "Le compte « $COMPTE » n'existe pas."
exec 9>/run/fuellog-passer-au-panel.lock
flock -n 9 || fail "Un passage est déjà en cours : suis-le avec tail -f /root/fuellog-avant-panel-*/journal.txt"

# ---------------------------------------------------------------- retour demandé à la main
if [[ ${1:-} == --revenir ]]; then
    local d=${2:-}
    [[ -f $d/commit && -f $d/env && -f $d/fuellog.service ]] || fail "Donne le dossier de sauvegarde : --revenir /root/fuellog-avant-panel-<date>"
    [[ -f $d/code.tar && -f $d/reponse ]] || fail "$d est incomplet : je ne touche à rien."
    SAUVE=$d
    ETAPE="retour à la version d'avant"
    log "Retour à la version d'avant (tes données d'aujourd'hui restent)…"
    dire "  Si la console se ferme, ça continue. Le résultat sera dans $d/journal.txt"
    ouvrir_journal "$d/journal.txt"
    TOUCHE=3
    remettre "$d" non && marche_comme_avant "$d" || exit 1
    ok "FuelLog est revenu à la version d'avant, avec les données d'aujourd'hui."
    dire "  La base du jour du passage est gardée : $d/fuellog.db"
    return 0
fi

# ---------------------------------------------------------------- 1. vérifier
local email port cle apres date b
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

place_libre "$b"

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
depot archive --format=tar -o "$SAUVE/code.tar" HEAD    # si git ne pouvait plus revenir tout seul
[[ ! -f ${BASH_SOURCE[0]} ]] || cp "${BASH_SOURCE[0]}" "$SAUVE/passer-au-panel.sh"
reponse / > "$SAUVE/reponse"
[[ $(cat "$SAUVE/reponse") != 000 ]] || fail "FuelLog ne répond pas déjà maintenant : regarde journalctl -u $SERVICE -n 50 avant de continuer."

dire "  Si la console se ferme, le passage continue. Le résultat sera dans $SAUVE/journal.txt"
ouvrir_journal "$SAUVE/journal.txt"
TOUCHE=1
log "J'arrête FuelLog le temps du passage…"
systemctl stop "$SERVICE"
copier_base "$b" "$SAUVE/fuellog.db" || fail "La base n'a pas pu être copiée (plus de place ?)."
[[ ! -d $(dirname "$b")/uploads ]] || cp -a "$(dirname "$b")/uploads" "$SAUVE/uploads"
AVANT=$(compter "$SAUVE/fuellog.db")
ok "Sauvegarde faite dans $SAUVE ($AVANT)."

# ---------------------------------------------------------------- 3. le code
ETAPE="nouvelle version"
TOUCHE=2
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
DEMARRE=1
systemctl restart "$SERVICE"
repond /sante 200 || fail "Le site ne répond pas sur /sante."
[[ $(curl -s --max-time 5 "http://127.0.0.1:$PORT/sante") == ok* ]] || fail "/sante ne dit pas ok."
ETAPE="vérification de la protection"
repond / 401 || fail "Le site s'ouvre sans passer par la Passerelle."
ETAPE="vérification des données"
apres=$(compter "$b")
[[ $apres == "$AVANT" ]] || fail "Le compte n'y est pas : avant $AVANT, après $apres."

ok "FuelLog est prêt pour le panel (branche $BRANCHE). Données : $apres."
dire ""
dire "La suite, dans le hub : Sites → FuelLog, puis ouvrir $URL_SITE."
dire "Pour revenir à la version d'avant, à la main :"
dire "  bash $SAUVE/passer-au-panel.sh --revenir $SAUVE"
}

main "$@"
