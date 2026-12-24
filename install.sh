#!/usr/bin/env bash
#
# FuelLog (autonome) — installation dans un conteneur LXC / une VM (Debian/Ubuntu).
# À lancer EN ROOT dans le conteneur :
#
#   bash <(curl -fsSL https://raw.githubusercontent.com/SuperNon0/fuellog/main/install.sh)
#
# Options (variables d'environnement, toutes optionnelles) :
#   BRANCH=main                  branche à installer
#   PASSERELLE_CLE=...           clé de la Passerelle (la ligne du même nom de son .env ; sinon à coller dans .env)
#   EMAIL=...                    ton e-mail Authentik (le compte principal de FuelLog)
#   REPO_URL=...                 dépôt (défaut : SuperNon0/fuellog)
#
# FuelLog est déjà installé ? Utilise plutôt deploy/passer-au-panel.sh : il garde tout et sait revenir en arrière.
#
set -euo pipefail

APP_DIR="/opt/fuellog"
APP_USER="fuellog"
SERVICE="fuellog"
BRANCH="${BRANCH:-main}"
PORT=8000                       # le même que dans passerelle.json
REPO_URL="${REPO_URL:-https://github.com/SuperNon0/fuellog.git}"

GN=$'\033[1;92m'; YW=$'\033[33m'; RD=$'\033[01;31m'; CL=$'\033[m'
log()  { echo -e " ${YW}➤${CL} $1"; }
ok()   { echo -e " ${GN}✓${CL} $1"; }
die()  { echo -e " ${RD}✗${CL} $1" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "À lancer en root (ou via sudo)."

if [ -d "${APP_DIR}/.git" ] && [ ! -f "${APP_DIR}/passerelle.json" ]; then
  die "FuelLog est déjà installé dans une version d'avant le panel : lance deploy/passer-au-panel.sh."
fi

log "[1/6] Dépendances système"
apt-get update -y -qq
apt-get install -y -qq --no-install-recommends python3 python3-venv python3-pip git ca-certificates curl sudo >/dev/null

log "[2/6] Utilisateur système '${APP_USER}'"
id "${APP_USER}" >/dev/null 2>&1 || useradd --system --shell /usr/sbin/nologin --home "${APP_DIR}" "${APP_USER}"

log "[3/6] Code source (${REPO_URL} @ ${BRANCH})"
if [ -d "${APP_DIR}/.git" ]; then
  git -C "${APP_DIR}" fetch origin "${BRANCH}" -q
  git -C "${APP_DIR}" checkout -q -B "${BRANCH}" FETCH_HEAD
else
  git clone --depth 1 -b "${BRANCH}" "${REPO_URL}" "${APP_DIR}" -q
fi
mkdir -p "${APP_DIR}/data"

log "[4/6] Environnement Python"
python3 -m venv "${APP_DIR}/.venv"
"${APP_DIR}/.venv/bin/pip" install -q --upgrade pip
"${APP_DIR}/.venv/bin/pip" install -q -r "${APP_DIR}/requirements.txt"

log "[5/6] Configuration (.env)"
# La connexion passe par la passerelle Authentik de super-nono.cc : pas de mot de passe ici.
if [ ! -f "${APP_DIR}/.env" ]; then
  KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
  cat > "${APP_DIR}/.env" <<EOF
SECRET_KEY=${KEY}
DATABASE_PATH=${APP_DIR}/data/fuellog.db
# Clé de la Passerelle : une seule ligne (ne la partage jamais).
PASSERELLE_CLE=${PASSERELLE_CLE:-}
PASSERELLE_URL_SITE=https://fuellog.super-nono.cc
FUELLOG_COMPTE_PRINCIPAL=${EMAIL:-}
EOF
  ok ".env créé"
fi

chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}"
chmod 640 "${APP_DIR}/.env"

log "[6/6] Service systemd"
sed "s|__PORT__|${PORT}|" "${APP_DIR}/deploy/fuellog.service" > "/etc/systemd/system/${SERVICE}.service"
systemctl daemon-reload
systemctl enable "${SERVICE}" >/dev/null 2>&1 || true
systemctl restart "${SERVICE}"

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
echo ""
echo "════════════════════════════════════════════════════════════════"
ok "FuelLog installé et démarré sur http://${IP}:${PORT}"
echo "════════════════════════════════════════════════════════════════"
echo " Étapes suivantes :"
echo "  1. Colle la clé de la Passerelle dans ${APP_DIR}/.env (PASSERELLE_CLE=…, une seule ligne)"
echo "     et ton e-mail (FUELLOG_COMPTE_PRINCIPAL=…), puis : systemctl restart ${SERVICE}"
echo "  2. Hub → Sites : ajoute « fuellog », ${IP}, port ${PORT}, type « Avec un agent »."
echo "  3. Hub → Sites → FuelLog → « Brancher l'agent » : dossier ${APP_DIR}, branche ${BRANCH}."
echo "  4. Pare-feu Proxmox du conteneur : le port ${PORT} seulement depuis la Passerelle."
echo "  5. Ouvre https://fuellog.super-nono.cc."
echo ""
echo " Utile :  journalctl -u ${SERVICE} -f   ·   sauvegarde : sudo -u ${APP_USER} ${APP_DIR}/.venv/bin/python ${APP_DIR}/manage.py sauvegarder"
