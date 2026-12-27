/* FuelLog : stations proches (prix officiels + OpenStreetMap), carte et favoris. */
let stationsData = [];
let stationsFavoris = [];
let stationsVisible = 5;
let stationsFilter = CONTEXTE.carburant;
let stationsSort = 'distance';
let stationsLoaded = false;
let stationsMap = null;
let stationsCalque = null, maPosition = null;
let stationsMarkers = {};
let userLat = null, userLng = null;

const CARBUS = ['E10', 'SP95', 'SP98', 'Diesel', 'E85'];

/* Favoris avec les prix du jour (le serveur les garde dix minutes). En panne : ceux déjà connus restent. */
async function rafraichirPrixFavoris() {
  if (!stationsFavoris.length) return;
  try { stationsFavoris = await refreshFavorisPrix(); } catch (e) { return; }
  updateStationDropdown();
}

function initStations() {
  if (stationsLoaded) { if (stationsMap) setTimeout(() => stationsMap.invalidateSize(), 50); return; }
  geolocateStations();
}

// ---- ÉTATS D'AFFICHAGE ----
function etatStations(etat, message) {
  $id('stations-loading').hidden = etat !== 'chargement';
  $id('stations-content').hidden = etat !== 'ok';
  const err = $id('stations-error');
  err.hidden = etat !== 'erreur';
  if (etat === 'erreur') err.innerHTML = `${ic('alert', 's18')}<span>${escapeHtml(message)}</span>`;
}

function geolocateStations() {
  etatStations('chargement');
  if (!navigator.geolocation) { etatStations('erreur', 'La position n’est pas disponible sur cet appareil. Cherche une ville.'); return; }
  navigator.geolocation.getCurrentPosition(
    pos => loadStations(pos.coords.latitude, pos.coords.longitude),
    () => etatStations('erreur', 'Position refusée. Cherche une ville ou un code postal ci-dessus.'),
    { timeout: 10000, maximumAge: 60000 }
  );
}

async function searchStationsByCity(e) {
  if (e) e.preventDefault();
  const ville = $id('stations-search').value.trim();
  if (!ville) return;
  etatStations('chargement');
  try {
    const r = await fetch(`https://nominatim.openstreetmap.org/search?q=${encodeURIComponent(ville)}&format=json&limit=1&countrycodes=fr`);
    const geo = await r.json();
    if (!geo.length) { etatStations('erreur', 'Ville introuvable. Essaie avec le code postal.'); return; }
    await loadStations(parseFloat(geo[0].lat), parseFloat(geo[0].lon));
  } catch (err) { etatStations('erreur', 'La recherche de la ville a échoué. Vérifie ton réseau, puis réessaie.'); }
}

let rechercheStations = 0;
async function loadStations(lat, lng) {
  const moi = ++rechercheStations;
  let res;
  try { res = await getStations(lat, lng); } catch (e) {
    if (moi === rechercheStations) etatStations('erreur', e.message);
    return;
  }
  if (moi !== rechercheStations) return;           // une autre recherche est partie entre-temps
  userLat = lat; userLng = lng;
  stationsData = res.stations;
  stationsLoaded = true;
  stationsVisible = 5;
  etatStations('ok');
  renderStationsList();
  Encre.animerEntree($id('stations-list'));
  updateStationDropdown();
  renderStationsMap();
  if (!res.noms_a_chercher) return;
  // Les prix sont là ; les vrais noms, plus lents à trouver, arrivent ensuite sans déranger.
  try { res = await getStations(lat, lng, true); } catch (e) { return; }
  if (moi !== rechercheStations) return;
  stationsData = res.stations;
  renderStationsList();
  updateStationDropdown();
  poserStations();
}

// ---- LISTES ----
function prixTags(prix) {
  return CARBUS.filter(k => prix && prix[k]).map(k => `<span class="fl-tag t-${k}">${k} ${nf(prix[k], 3)}</span>`).join('');
}

function carteStation(s, { meilleur = false, favori = false, vueFavoris = false } = {}) {
  const prix = s.prix ? s.prix[stationsFilter] : null;
  const maj = prix && s.maj && s.maj[stationsFilter];
  const sous = [vueFavoris ? escapeHtml(s.adresse || '') : nf(s.dist, 1) + ' km', maj ? 'prix mis à jour ' + escapeHtml(ilYA(maj)) : '']
    .filter(Boolean).join(' · ');
  return `<article class="carte fl-station${favori ? ' fav' : ''}" id="${vueFavoris ? 'f' : 's'}-card-${escapeHtml(s.id)}">
    <div class="fl-station-h">
      <div class="tx"><b>${escapeHtml(s.nom)}${meilleur && prix ? ' <span class="fl-tag meilleur">Moins cher</span>' : ''}</b><span>${sous}</span></div>
      <div class="fl-station-prix"><b>${prix ? nf(prix, 3) : '—'}</b><span>€/L ${stationsFilter}</span></div>
      <span data-station="${escapeHtml(s.id)}"><button type="button" class="btn ico gh fl-etoile${favori ? ' on' : ''}" data-st="favori" aria-pressed="${favori}" aria-label="${favori ? 'Retirer des favoris' : 'Ajouter aux favoris'}">${ic(favori ? 'staron' : 'star', 's18')}</button></span>
    </div>
    ${s.prix && Object.keys(s.prix).length ? `<div class="fl-station-tags">${prixTags(s.prix)}</div>` : ''}
    <div class="ligne fl-station-act" data-station="${escapeHtml(s.id)}">
      ${vueFavoris ? '' : `<button type="button" class="btn xs" data-st="voir">${ic('map', 's16')}Carte</button>`}
      <button type="button" class="btn xs" data-st="waze">${ic('compass', 's16')}Waze</button>
      <button type="button" class="btn xs" data-st="copier">${ic('copy', 's16')}Adresse</button>
      ${vueFavoris ? `<button type="button" class="btn xs" data-st="renommer">${ic('edit', 's16')}Renommer</button>` : `<button type="button" class="btn xs" data-st="gps">${ic('pin', 's16')}GPS</button>`}
    </div>
  </article>`;
}

function stationsTriees() {
  return stationsSort === 'price'
    ? [...stationsData].sort((a, b) => (a.prix[stationsFilter] || 999) - (b.prix[stationsFilter] || 999))
    : [...stationsData].sort((a, b) => a.dist - b.dist);
}

function stationMoinsChere() {
  return stationsData.reduce((m, s) => (s.prix[stationsFilter] && (!m || s.prix[stationsFilter] < m.prix[stationsFilter]) ? s : m), null);
}

function renderStationsList() {
  const list = $id('stations-list');
  const plus = $id('btn-voir-plus-s');
  const triees = stationsTriees();
  if (!triees.length) {
    list.innerHTML = `<div class="vide">${ic('fuel')}<b>Aucune station trouvée</b><span>Essaie une autre ville.</span></div>`;
    plus.hidden = true;
    return;
  }
  const moinsChere = stationMoinsChere();
  list.innerHTML = triees.slice(0, stationsVisible).map(s => carteStation(s, {
    meilleur: moinsChere && s.id === moinsChere.id,
    favori: stationsFavoris.some(f => f.id === s.id),
  })).join('');
  const reste = triees.length - stationsVisible;
  plus.hidden = reste <= 0;
  if (reste > 0) plus.textContent = `Voir ${Math.min(5, reste)} de plus (${reste} restante${reste > 1 ? 's' : ''})`;
}

function renderFavorisTab() {
  const list = $id('favoris-stations-list');
  const vide = $id('favoris-stations-empty');
  vide.hidden = !!stationsFavoris.length;
  list.innerHTML = stationsFavoris.map(s => {
    const live = stationsData.find(d => d.id === s.id);
    if (live) { s.prix = live.prix; s.maj = live.maj; }
    return carteStation(s, { favori: true, vueFavoris: true });
  }).join('');
}

// ---- CARTE ----
/* La carte n'est faite qu'une fois. Ensuite, on déplace la vue et on change les points : ni le zoom ni les
   images déjà reçues ne se perdent quand on change de carburant, de favori ou de thème. */
async function renderStationsMap() {
  try {
    poserFeuilleCarte();
    await chargerScript(CONTEXTE.vendor.leaflet);
  } catch (e) { toast(e.message, true); return; }
  if (!stationsMap) {
    stationsMap = L.map('stations-map', { zoomControl: true });
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap', maxZoom: 19 }).addTo(stationsMap);
    stationsCalque = L.layerGroup().addTo(stationsMap);
    maPosition = L.circleMarker([userLat, userLng], { radius: 9, weight: 2, fillOpacity: 1 }).addTo(stationsMap)
      .bindPopup('<div class="fl-pop"><b>Point de recherche</b></div>');
  }
  stationsMap.setView([userLat, userLng], 13);
  maPosition.setLatLng([userLat, userLng]);
  poserStations();
  setTimeout(() => stationsMap.invalidateSize(), 300);
}
/* Le style de la carte passe avant celui de FuelLog, qui le met aux couleurs du thème. */
function poserFeuilleCarte() {
  if ($id('fl-leaflet')) return;
  const lien = Object.assign(document.createElement('link'), { id: 'fl-leaflet', rel: 'stylesheet', href: CONTEXTE.vendor.leaflet_css });
  document.head.insertBefore(lien, document.querySelector('link[href*="fuellog.css"]'));
}

function bulleStation(id) {
  const s = trouverStation(id), fav = stationsFavoris.some(f => f.id === id);
  return `<div class="fl-pop">
    <b>${escapeHtml(s.nom)}</b><span>${escapeHtml(s.adresse || '')}</span>
    <div class="fl-station-tags">${prixTags(s.prix) || '<span class="muted">Prix non disponible</span>'}</div>
    <div class="ligne" data-station="${escapeHtml(s.id)}">
      <button type="button" class="btn xs" data-st="waze">${ic('compass', 's16')}Waze</button>
      <button type="button" class="btn xs" data-st="copier">${ic('copy', 's16')}Adresse</button>
      <button type="button" class="btn ico xs gh fl-etoile${fav ? ' on' : ''}" data-st="favori" aria-pressed="${fav}" aria-label="${fav ? 'Retirer des favoris' : 'Ajouter aux favoris'}">${ic(fav ? 'staron' : 'star', 's16')}</button>
    </div>
  </div>`;
}

/* Un point par station ; ceux qui y sont déjà bougent, les autres arrivent ou partent. */
function poserStations() {
  if (!stationsMap) return;
  const ici = stationsData.filter(s => s.lat && s.lng), ids = new Set(ici.map(s => s.id));
  Object.keys(stationsMarkers).filter(id => !ids.has(id)).forEach(id => { stationsMarkers[id].remove(); delete stationsMarkers[id]; });
  ici.forEach(s => {
    if (stationsMarkers[s.id]) { stationsMarkers[s.id].setLatLng([s.lat, s.lng]); return; }
    const m = stationsMarkers[s.id] = L.circleMarker([s.lat, s.lng], { weight: 2, fillOpacity: 1 }).addTo(stationsCalque);
    m.bindPopup(() => bulleStation(s.id), { maxWidth: 240, className: 'fl-popup' });
    m.on('popupopen', () => { const card = $id('s-card-' + s.id); if (card) card.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); });
  });
  colorierCarte();
}
function colorierCarte() {
  if (!stationsMap) return;
  const c = { acc: jeton('--accent'), ok: jeton('--ok'), muted: jeton('--muted'), prog: jeton('--prog'), bord: jeton('--bg') };
  maPosition.setStyle({ fillColor: c.prog, color: c.bord });
  const moinsChere = stationMoinsChere(), favoris = new Set(stationsFavoris.map(f => f.id));
  Object.entries(stationsMarkers).forEach(([id, m]) => {
    const meilleur = !!moinsChere && id === moinsChere.id;
    m.setStyle({ fillColor: meilleur ? c.ok : favoris.has(id) ? c.acc : c.muted, color: c.bord });
    m.setRadius(meilleur ? 10 : 8);
    if (meilleur) m.bringToFront();
    if (m.isPopupOpen()) m.getPopup().update();
  });
}

function flyToStation(id) {
  const s = stationsData.find(x => x.id === id);
  if (!s || !stationsMap) return;
  $id('stations-map').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  setTimeout(() => {
    stationsMap.flyTo([s.lat, s.lng], 16, { duration: .8 });
    const m = stationsMarkers[id];
    if (m) setTimeout(() => m.openPopup(), 900);
  }, 300);
}

function initMapResize() {
  const poignee = $id('map-resize-handle');
  const carte = $id('stations-map');
  let y0, h0;
  const bouger = (e) => {
    e.preventDefault();
    const y = e.touches ? e.touches[0].clientY : e.clientY;
    carte.style.height = Math.max(150, Math.min(650, h0 + (y - y0))) + 'px';
    if (stationsMap) stationsMap.invalidateSize();
  };
  const finir = () => {
    removeEventListener('mousemove', bouger); removeEventListener('mouseup', finir);
    removeEventListener('touchmove', bouger); removeEventListener('touchend', finir);
    poignee.classList.remove('on');
  };
  const commencer = (e) => {
    y0 = e.touches ? e.touches[0].clientY : e.clientY;
    h0 = carte.offsetHeight;
    poignee.classList.add('on');
    addEventListener('mousemove', bouger); addEventListener('mouseup', finir);
    addEventListener('touchmove', bouger, { passive: false }); addEventListener('touchend', finir);
  };
  poignee.addEventListener('mousedown', commencer);
  poignee.addEventListener('touchstart', commencer, { passive: true });
}

// ---- ACTIONS ----
function trouverStation(id) { return stationsData.find(s => s.id === id) || stationsFavoris.find(s => s.id === id); }

function openWazeStation(s) {
  if (!s.lat || !s.lng) { toast('Coordonnées GPS manquantes : touche « GPS » d’abord.', true); return; }
  const mobile = /iPhone|iPad|Android/i.test(navigator.userAgent);
  window.open(mobile ? `waze://ul?ll=${s.lat},${s.lng}&navigate=yes&zoom=17` : `https://waze.com/ul?ll=${s.lat},${s.lng}&navigate=yes`, '_blank', 'noopener');
}

async function copyStationAdresse(s, btn) {
  if (!s.adresse) { toast('Adresse non disponible.', true); return; }
  await Encre.copier(s.adresse, btn);
  toast('Adresse copiée');
}

async function toggleStationFav(id) {
  const s = trouverStation(id);
  if (!s) return;
  const i = stationsFavoris.findIndex(f => f.id === id);
  if (i >= 0) {
    await deleteFavori(id);
    const retire = stationsFavoris.splice(i, 1)[0];
    Encre.toast('Retiré des favoris', { annuler: async () => { await addFavori(retire); stationsFavoris.push(retire); rafraichirStations(); } });
  } else {
    await addFavori(s);
    stationsFavoris.push(s);
    toast('Ajouté aux favoris');
  }
  rafraichirStations();
  // La nouvelle étoile, celle qu'on voit : dans la bulle de la carte ou dans la liste.
  const etoile = i < 0 && [...document.querySelectorAll('.fl-etoile.on')].find(b => b.offsetParent && b.closest('[data-station]').dataset.station === id);
  if (etoile && window.Anim) { Anim.gonfler(etoile.querySelector('svg')); Anim.eclater(etoile); }
}

function rafraichirStations() {
  if (stationsLoaded) renderStationsList();
  renderFavorisTab();
  updateStationDropdown();
  poserStations();
}

async function addFavoriById(e) {
  e.preventDefault();
  const input = $id('fav-id-input');
  const id = input.value.trim();
  if (!id) { toast('Entre le numéro de la station.', true); return; }
  if (stationsFavoris.some(f => f.id === id)) { toast('Elle est déjà dans tes favoris.'); return; }
  try {
    const res = await getStationById(id);
    if (!res.station) { toast('Station introuvable.', true); return; }
    await addFavori(res.station);
    stationsFavoris.push(res.station);
    input.value = '';
    toast('Station ajoutée aux favoris');
    renderFavorisTab();
    updateStationDropdown();
  } catch (err) { toast(err.message, true); }
}

async function renommerFavori(id) {
  const fav = stationsFavoris.find(f => f.id === id);
  if (!fav) return;
  const nom = await Encre.demander('Renommer la station', { label: 'Nom affiché', valeur: fav.nom, ok: 'Renommer' });
  if (!nom || !nom.trim() || nom.trim() === fav.nom) return;
  await renameFavori(id, nom.trim());
  fav.nom = nom.trim();
  toast('Nom mis à jour');
  renderFavorisTab();
  updateStationDropdown();
}

async function fixGPS(id, btn) {
  const s = stationsData.find(x => x.id === id);
  if (!s) return;
  const essais = [[s.nom, s.adresse, s.ville].filter(Boolean).join(', '), [s.nom, s.ville].filter(Boolean).join(' ')];
  let trouve = null;
  for (const q of essais) {
    if (!q.trim()) continue;
    const r = await fetch(`https://nominatim.openstreetmap.org/search?q=${encodeURIComponent(q)}&format=json&limit=1&countrycodes=fr`);
    const res = await r.json();
    if (res.length) { trouve = res[0]; break; }
  }
  if (!trouve) { toast('Position GPS introuvable pour cette station.', true); return; }
  s.lat = parseFloat(trouve.lat); s.lng = parseFloat(trouve.lon);
  const fav = stationsFavoris.find(f => f.id === id);
  if (fav) { fav.lat = s.lat; fav.lng = s.lng; }
  toast('Position GPS corrigée');
  rafraichirStations();
}

async function refreshAndRenderFavoris() {
  renderFavorisTab();
  Encre.animerEntree($id('favoris-stations-list'));
  await rafraichirPrixFavoris();
  renderFavorisTab();
}

// Menu déroulant « Station » du formulaire de plein.
function updateStationDropdown() {
  const sel = $id('f-station-select');
  if (!sel) return;
  const choisie = sel.value;
  const option = (s, texte) => `<option value="${escapeHtml(s.id)}" data-nom="${escapeHtml(s.nom)}" data-prix="${escapeHtml(JSON.stringify(s.prix || {}))}" data-maj="${escapeHtml(JSON.stringify(s.maj || {}))}">${escapeHtml(texte)}</option>`;
  let html = '<option value="">Choisir une station</option>';
  if (stationsFavoris.length) html += `<optgroup label="Mes favoris">${stationsFavoris.map(s => option(s, s.nom + (s.dist ? ` (${nf(s.dist, 1)} km)` : ''))).join('')}</optgroup>`;
  if (stationsData.length) html += `<optgroup label="Stations proches">${stationsData.slice(0, 8).map(s => option(s, `${s.nom} (${nf(s.dist, 1)} km)`)).join('')}</optgroup>`;
  html += '<optgroup label="Autre"><option value="autre">Saisir à la main…</option></optgroup>';
  sel.innerHTML = html;
  if (choisie && [...sel.options].some(o => o.value === choisie)) sel.value = choisie;
}

function brancherStations() {
  const page = document.querySelector('.page[data-page="stations"]');
  // Proches / Favoris
  page.querySelectorAll('[data-stations]').forEach(b => b.addEventListener('click', () => {
    const vue = b.dataset.stations;
    page.querySelectorAll('[data-stations]').forEach(x => x.classList.toggle('on', x === b));
    $id('s-tab-proches').hidden = vue !== 'proches';
    $id('s-tab-favoris').hidden = vue !== 'favoris';
    if (vue === 'favoris') refreshAndRenderFavoris();
    if (vue === 'proches' && stationsMap) setTimeout(() => stationsMap.invalidateSize(), 100);
  }));
  const allumerCarburant = () => page.querySelectorAll('[data-carbu]').forEach(x => x.classList.toggle('on', x.dataset.carbu === stationsFilter));
  allumerCarburant();
  // Carburant affiché : les deux groupes de puces restent d'accord.
  page.addEventListener('click', (e) => {
    const chip = e.target.closest('[data-carbu]');
    if (!chip) return;
    stationsFilter = chip.dataset.carbu;
    allumerCarburant();
    if (stationsLoaded) { renderStationsList(); colorierCarte(); }
    renderFavorisTab();
  });
  page.querySelectorAll('[data-tri]').forEach(b => b.addEventListener('click', () => {
    stationsSort = b.dataset.tri;
    page.querySelectorAll('[data-tri]').forEach(x => x.classList.toggle('on', x === b));
    if (stationsLoaded) renderStationsList();
  }));
  $id('form-stations').addEventListener('submit', searchStationsByCity);
  $id('btn-me-localiser').addEventListener('click', geolocateStations);
  $id('btn-voir-plus-s').addEventListener('click', () => { stationsVisible += 5; renderStationsList(); });
  $id('form-fav-id').addEventListener('submit', addFavoriById);
  // Boutons des cartes et des bulles de la carte.
  page.addEventListener('click', (e) => {
    const b = e.target.closest('[data-st]');
    if (!b) return;
    const id = b.closest('[data-station]').dataset.station;
    const s = trouverStation(id);
    if (!s) return;
    const quoi = b.dataset.st;
    if (quoi === 'voir') flyToStation(id);
    else if (quoi === 'waze') openWazeStation(s);
    else if (quoi === 'copier') copyStationAdresse(s, b);
    else if (quoi === 'favori') Encre.occupe(b, () => toggleStationFav(id));
    else if (quoi === 'renommer') renommerFavori(id);
    else if (quoi === 'gps') Encre.occupe(b, () => fixGPS(id, b).catch(() => toast('La recherche GPS a échoué.', true)));
  });
  initMapResize();
}
