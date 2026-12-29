/* FuelLog : appels à l'API et petits outils partagés (feuilles, messages, couleurs). */
const CONTEXTE = JSON.parse(document.getElementById('fl-contexte').textContent);
const API_PLEINS = '/api/pleins';
const API_FAVORIS = '/api/favoris';
const API_STATIONS = '/api/stations';

class ErreurApi extends Error {}

/* Envoie une demande et lit la réponse. Un échec devient une phrase claire (ErreurApi). La connexion
   expirée est reconnue par le hub, qui montre son bandeau « Se reconnecter » : la page n'est jamais
   rechargée toute seule, pour ne pas perdre un formulaire en cours. */
async function envoyer(url, options) {
  const connexion = async () => {
    const { expiree } = await Commun.connexion.verifier();
    if (expiree) throw new ErreurApi('Ta connexion a expiré : reconnecte-toi.');
  };
  let res;
  try { res = await fetch(url, options); } catch (e) {
    await connexion();
    throw new ErreurApi('FuelLog ne répond pas. Vérifie ton réseau, puis réessaie.');
  }
  let data = null;
  try { data = await res.json(); } catch (e) { data = null; }
  if (res.status === 401 || (res.redirected && !data)) await connexion();
  if (!res.ok || data === null) throw new ErreurApi((data && (data.erreur || data.error)) || `FuelLog a répondu une erreur (${res.status}).`);
  return data;
}

function apiCall(method, url, body) {
  return envoyer(url, {
    method,
    headers: { 'X-FuelLog': '1', ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
}

/* Un appel raté que personne n'a rattrapé se dit quand même : jamais d'échec silencieux. */
addEventListener('unhandledrejection', (e) => {
  if (e.reason instanceof ErreurApi) { e.preventDefault(); toast(e.reason.message, true); }
});

// Pleins
async function getPleins(vehiculeId) { return apiCall('GET', vehiculeId ? `${API_PLEINS}?vehicule=${vehiculeId}` : API_PLEINS); }
async function addPlein(p) { return apiCall('POST', API_PLEINS, p); }
async function updatePlein(id, p) { return apiCall('PUT', `${API_PLEINS}/${id}`, p); }
async function completePhase2(id, kmTotal, estimRestante) { return apiCall('PATCH', `${API_PLEINS}/${id}`, { kmTotal, estimRestante }); }
async function deletePlein(id) { return apiCall('DELETE', `${API_PLEINS}/${id}`); }
async function deleteAllPleins(vehiculeId) { return apiCall('DELETE', vehiculeId ? `${API_PLEINS}?vehicule=${vehiculeId}` : API_PLEINS); }

// Favoris
async function refreshFavorisPrix() { return apiCall('GET', `${API_FAVORIS}/refresh-prix`); }
async function addFavori(f) { return apiCall('POST', API_FAVORIS, f); }
async function renameFavori(id, nom) { return apiCall('PATCH', `${API_FAVORIS}/${id}`, { nom }); }
async function deleteFavori(id) { return apiCall('DELETE', `${API_FAVORIS}/${id}`); }

// Stations
async function getStations(lat, lng, avecNoms = false) { return apiCall('GET', `${API_STATIONS}?lat=${lat}&lng=${lng}${avecNoms ? '&noms=1' : ''}`); }
async function getStationById(id) { return apiCall('GET', `${API_STATIONS}/by-id/${encodeURIComponent(id)}`); }

// Entretiens
const API_ENTRETIENS = '/api/entretiens';
async function getEntretiens(vehiculeId) { return apiCall('GET', vehiculeId ? `${API_ENTRETIENS}?vehicule=${vehiculeId}` : API_ENTRETIENS); }
async function addEntretien(e) { return apiCall('POST', API_ENTRETIENS, e); }
async function updateEntretien(id, e) { return apiCall('PUT', `${API_ENTRETIENS}/${id}`, e); }
async function deleteEntretien(id) { return apiCall('DELETE', `${API_ENTRETIENS}/${id}`); }
async function deleteEntretienFichier(fid) { return apiCall('DELETE', `${API_ENTRETIENS}/fichiers/${fid}`); }
async function uploadEntretienFichiers(id, files) {
  const fd = new FormData();
  for (const f of files) fd.append('fichiers', f);
  return envoyer(`${API_ENTRETIENS}/${id}/fichiers`, { method: 'POST', body: fd, headers: { 'X-FuelLog': '1' } });
}

// Véhicules
const API_VEHICULES = '/api/vehicules';
async function getVehicules() { return apiCall('GET', API_VEHICULES); }
async function addVehicule(v) { return apiCall('POST', API_VEHICULES, v); }
async function updateVehicule(id, v) { return apiCall('PUT', `${API_VEHICULES}/${id}`, v); }
async function deleteVehicule(id) { return apiCall('DELETE', `${API_VEHICULES}/${id}`); }

// Types d'entretien
const API_TYPES = '/api/types';
async function getTypes() { return apiCall('GET', API_TYPES); }
async function addType(nom) { return apiCall('POST', API_TYPES, { nom }); }
async function deleteType(id) { return apiCall('DELETE', `${API_TYPES}/${id}`); }

// Réglages, données
async function saveReglages(r) { return apiCall('PUT', '/api/reglages', r); }
async function importBackup(backupObj) { return apiCall('POST', '/api/donnees/import', backupObj); }

/* ------------------------------------------------------------ outils d'affichage */
function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
/* Icône : celles de FuelLog sont dans la page (_icones.html), les autres viennent du hub (Encre.ic). */
const ICONES_FUELLOG = ['fuel', 'car', 'calc', 'target', 'pin', 'map', 'file', 'euro'];
function ic(nom, classe = '') {
  if (!ICONES_FUELLOG.includes(nom)) return Encre.ic(nom, classe);
  return `<svg class="i${classe ? ' ' + classe : ''}" aria-hidden="true"><use href="#i-${nom}"/></svg>`;
}

/* Messages (Encre) : remplace l'ancien toast maison. */
function toast(msg, err = false) {
  if (!window.Encre) return;
  if (err) Encre.toastErr(msg); else Encre.toast(msg);
}

/* Une seule feuille de formulaire à la fois, faite d'un <template>. */
let feuilleOuverte = null;
function ouvrirFeuille(tplId, titre, options = {}) {
  if (feuilleActive()) feuilleOuverte.fermer();
  const tpl = document.getElementById(tplId);
  feuilleOuverte = Encre.feuille({ titre: escapeHtml(titre), html: tpl.innerHTML, ...options });
  return feuilleOuverte;
}
function fermerFeuille() {
  const f = feuilleOuverte;
  feuilleOuverte = null;
  return f && !f.ferme ? f.fermer() : Promise.resolve();
}
const feuilleActive = () => !!feuilleOuverte && !feuilleOuverte.ferme;
const $id = (id) => document.getElementById(id);

/* Nombres à la française. Un format se fabrique une fois et resert : c'est ce qui coûte cher. */
const FORMATS = {};
const nf = (n, d = 0) => (FORMATS[d] ||= new Intl.NumberFormat('fr-FR', { minimumFractionDigits: d, maximumFractionDigits: d })).format(n);
const euros = (n) => nf(n, 2) + ' €';

/* Un gros script (graphiques, carte) n'est chargé que par l'écran qui s'en sert, une seule fois. */
const scriptsCharges = {};
function chargerScript(src) {
  return scriptsCharges[src] ||= new Promise((ok, non) => {
    const s = document.createElement('script');
    s.src = src;
    s.onload = ok;
    s.onerror = () => { delete scriptsCharges[src]; s.remove(); non(new ErreurApi('Une partie de la page n’a pas pu se charger. Vérifie ton réseau, puis réessaie.')); };
    document.head.append(s);
  });
}
/* La date du jour, à l'heure de l'appareil (toISOString donnerait la veille après minuit). */
function aujourdhui() { const d = new Date(); return [d.getFullYear(), d.getMonth() + 1, d.getDate()].map(n => String(n).padStart(2, '0')).join('-'); }
/* « aujourd'hui », « hier », « il y a 4 jours », puis la date. */
function ilYA(quand) {
  const d = new Date(quand);
  if (isNaN(d)) return 'date inconnue';
  const jours = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 86400000);
  return jours <= 0 ? "aujourd'hui" : jours === 1 ? 'hier' : jours < 31 ? `il y a ${jours} jours` : 'le ' + d.toLocaleDateString('fr-FR');
}

/* Couleurs des graphiques et de la carte : lues dans les jetons de encre.css. */
function jeton(nom) { return getComputedStyle(document.documentElement).getPropertyValue(nom).trim(); }
function avecAlpha(couleur, a) {
  const m = /^#([0-9a-f]{6})$/i.exec(couleur);
  if (!m) return couleur;
  const n = parseInt(m[1], 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
}
