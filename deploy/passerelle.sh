#!/usr/bin/env bash
#
# FuelLog : passage à la passerelle Authentik et au design Encre 1.3.
# À lancer EN ROOT dans le conteneur FuelLog, une fois le nouveau code récupéré :
#
#   bash deploy/passerelle.sh ton.email@exemple.fr
#
# Ce que fait le script (relançable sans risque) :
#   1. sauvegarde la base et le .env ;
#   2. installe les dépendances Python ;
#   3. complète le .env (sans doublon) et met en commentaire les anciens réglages
#      Cloudflare / mot de passe (rien n'est effacé) ;
#   4. demande la clé de la passerelle si elle manque (hub → Brancher un projet) ;
#   5. redémarre le service et vérifie /sante.
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/fuellog}"
APP_USER="${APP_USER:-fuellog}"
SERVICE="${SERVICE:-fuellog}"
EMAIL="$(printf '%s' "${1:-}" | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]')"

GN=$'\033[1;92m'; YW=$'\033[33m'; RD=$'\033[01;31m'; CL=$'\033[m'
log()  { echo -e " ${YW}➤${CL} $1"; }
ok()   { echo -e " ${GN}✓${CL} $1"; }
die()  { echo -e " ${RD}✗${CL} $1" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "À lancer en root (ou avec sudo)."
[[ "$EMAIL" == *@*.* ]] || die "Donne ton e-mail Authentik : bash deploy/passerelle.sh ton.email@exemple.fr"
[ -f "$APP_DIR/.env" ] || die "$APP_DIR/.env introuvable."
ENV="$APP_DIR/.env"
QUAND="$(date +%Y%m%d-%H%M%S)"

# --- 1. Sauvegardes -----------------------------------------------------------
log "[1/4] Sauvegarde de la base et du .env"
DB="$(grep -E '^DATABASE_PATH=' "$ENV" | tail -n1 | cut -d= -f2- || true)"
DB="${DB:-$APP_DIR/data/fuellog.db}"
if [ -f "$DB" ]; then
  mkdir -p "$(dirname "$DB")/sauvegardes"
  CIBLE="$(dirname "$DB")/sauvegardes/fuellog-avant-maj-$QUAND.db"
  python3 -c "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close(); s.close()" "$DB" "$CIBLE"
  chown -R "$APP_USER:$APP_USER" "$(dirname "$DB")/sauvegardes" 2>/dev/null || true
  ok "Base copiée dans $CIBLE"
else
  ok "Pas encore de base ($DB) : rien à sauvegarder"
fi
cp -p "$ENV" "$ENV.avant-passerelle-$QUAND"
ok ".env copié dans $ENV.avant-passerelle-$QUAND"

# --- 2. Dépendances -----------------------------------------------------------
log "[2/4] Dépendances Python"
sudo -u "$APP_USER" "$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"
ok "Dépendances à jour"

# --- 3. .env ------------------------------------------------------------------
log "[3/4] Réglages (.env)"
# Remplace la ligne CLE=… (ou l'ajoute si elle manque), sans doublon.
regler() {
  local cle="$1" val="$2"
  if grep -qE "^${cle}=" "$ENV"; then
    python3 - "$ENV" "$cle" "$val" <<'PY'
import sys
chemin, cle, val = sys.argv[1:]
lignes = open(chemin, encoding="utf-8").read().splitlines()
vu, sortie = False, []
for l in lignes:
    if l.startswith(cle + "="):
        if vu:
            continue          # doublon : retiré
        l, vu = f"{cle}={val}", True
    sortie.append(l)
open(chemin, "w", encoding="utf-8").write("\n".join(sortie) + "\n")
PY
  else
    printf '%s=%s\n' "$cle" "$val" >> "$ENV"
  fi
}
# Ajoute CLE= seulement si elle manque (ne touche jamais une valeur déjà mise).
ajouter_si_absent() { grep -qE "^$1=" "$ENV" || printf '%s=%s\n' "$1" "$2" >> "$ENV"; }

[ -z "$(tail -c1 "$ENV")" ] || echo >> "$ENV"
regler FUELLOG_COMPTE_PRINCIPAL "$EMAIL"
regler PASSERELLE_URL_SITE "https://fuellog.super-nono.cc"
ajouter_si_absent PASSERELLE_CLE ""
ajouter_si_absent SERVICE_JETONS ""
for ancien in CF_ACCESS_TEAM_DOMAIN CF_ACCESS_AUD CF_VERIFY_JWT ALLOW_LOCAL_LOGIN ADMIN_PASSWORD \
              ALLOWED_EMAILS SESSION_COOKIE_SECURE BRAND_PREFIX BRAND_SUFFIX BRAND_BADGE; do
  sed -i "s/^${ancien}=/# (ancien, plus utilisé) ${ancien}=/" "$ENV"
done
chown "$APP_USER:$APP_USER" "$ENV"; chmod 640 "$ENV"
ok "FUELLOG_COMPTE_PRINCIPAL=$EMAIL, PASSERELLE_URL_SITE réglé, anciens réglages mis en commentaire"
CLE="$(grep -E '^PASSERELLE_CLE=' "$ENV" | tail -n1 | cut -d= -f2-)"
if [ -z "$CLE" ] && [ -t 0 ]; then
  echo "   Clé de la passerelle : hub → Brancher un projet → PASSERELLE_CLE."
  read -rsp "   Colle-la ici puis Entrée (Entrée seule = plus tard) : " CLE || true; echo
  CLE="$(printf '%s' "$CLE" | tr -d '[:space:]')"
  if [ -n "$CLE" ]; then regler PASSERELLE_CLE "$CLE"; ok "Clé de la passerelle enregistrée"; fi
fi

# --- 4. Redémarrage -----------------------------------------------------------
log "[4/4] Redémarrage de $SERVICE"
chown -R "$APP_USER:$APP_USER" "$APP_DIR"
systemctl restart "$SERVICE"
PORT="$(grep -oE -- '-b [0-9.]+:[0-9]+' "/etc/systemd/system/$SERVICE.service" 2>/dev/null | grep -oE '[0-9]+$' || echo 8000)"
for _ in $(seq 1 15); do
  [ "$(curl -s --max-time 2 "http://127.0.0.1:$PORT/sante" || true)" = "ok" ] && break
  sleep 1
done
if [ "$(curl -s --max-time 2 "http://127.0.0.1:$PORT/sante" || true)" = "ok" ]; then
  ok "FuelLog répond sur le port $PORT (/sante = ok)"
else
  die "FuelLog ne répond pas : journalctl -u $SERVICE -n 50"
fi

echo ""
echo "════════════════════════════════════════════════════════════════"
if [ -z "$CLE" ]; then
  echo -e " ${RD}Il manque la clé de la passerelle.${CL} Tant qu'elle est vide, FuelLog refuse tout le monde."
  echo "   1. Copie la clé depuis le hub, puis :  nano $ENV   (PASSERELLE_CLE=…, une seule ligne)"
  echo "   2. systemctl restart $SERVICE"
else
  ok "Clé de la passerelle présente."
fi
echo " Ensuite : site « fuellog » dans le hub (chemin public /sante), pare-feu Proxmox,"
echo " verifier-site.sh depuis la passerelle, puis ménage chez Cloudflare (voir la PR)."
echo "════════════════════════════════════════════════════════════════"
