/* FuelLog : stations proches (prix officiels + OpenStreetMap), carte et favoris. */
let stationsData = [];
let stationsFavoris = [];
let stationsVisible = 5;
let stationsFilter = 'E10';
let stationsSort = 'distance';
let stationsLoaded = false;
let stationsMap = null;
let stationsMarkers = {};
let userLat = null, userLng = null;

const CARBUS = ['E10', 'SP95', 'SP98', 'Diesel', 'E85'];

async function loadFavoris() {
  try {
    const dbFavs = await getFavoris();
    // Garde les prix déjà connus (liste proche ou mémoire).
    stationsFavoris = dbFavs.map(f => {
      const live = stationsData.find(d => d.id === f.id);
      const mem = stationsFavoris.find(x => x.id === f.id);
      return { ...f, prix: (live && live.prix) || (mem && mem.prix) || f.prix || {} };
    });
  } catch (e) { /* on garde ceux déjà connus */ }
  updateStationDropdown();
}

async function initStations() {
  await loadFavoris();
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
  } catch (err) { etatStations('erreur', 'La recherche a échoué. Vérifie ta connexion.'); }
}

async function loadStations(lat, lng) {
  userLat = lat; userLng = lng;
  try {
    const res = await getStations(lat, lng);
    if (res.error) { etatStations('erreur', 'Les prix ne répondent pas : ' + res.error); return; }
    stationsData = res.stations || [];
    stationsLoaded = true;
    stationsVisible = 5;
    etatStations('ok');
    renderStationsList();
    renderStationsMap(lat, lng);
    updateStationDropdown();
  } catch (e) {
    etatStations('erreur', 'Impossible de charger les stations. Vérifie ta connexion.');
  }
}

// ---- LISTES ----
function prixTags(prix) {
  return CARBUS.filter(k => prix && prix[k]).map(k => `<span class="fl-tag t-${k}">${k} ${nf(prix[k], 3)}</span>`).join('');
}

function carteStation(s, { meilleur = false, favori = false, vueFavoris = false } = {}) {
  const prix = s.prix ? s.prix[stationsFilter] : null;
  const sous = vueFavoris
    ? escapeHtml(s.adresse || '')
    : [`${nf(s.dist, 1)} km`, s.maj && s.maj !== 'N/A' ? 'mis à jour ' + escapeHtml(s.maj) : '', s.source === 'osm' ? 'OpenStreetMap' : 'prix officiels'].filter(Boolean).join(' · ');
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

function renderStationsList() {
  const list = $id('stations-list');
  const plus = $id('btn-voir-plus-s');
  const triees = stationsTriees();
  if (!triees.length) {
    list.innerHTML = `<div class="vide">${ic('fuel')}<b>Aucune station trouvée</b><span>Essaie une autre ville.</span></div>`;
    plus.hidden = true;
    return;
  }
  const moinsChere = [...stationsData].filter(s => s.prix[stationsFilter]).sort((a, b) => a.prix[stationsFilter] - b.prix[stationsFilter])[0];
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
    if (live && live.prix) s.prix = live.prix;
    return carteStation(s, { favori: true, vueFavoris: true });
  }).join('');
}

// ---- CARTE ----
function renderStationsMap(lat, lng) {
  if (stationsMap) { stationsMap.remove(); stationsMap = null; }
  stationsMarkers = {};
  const c = { acc: jeton('--accent'), ok: jeton('--ok'), muted: jeton('--muted'), prog: jeton('--prog'), bord: jeton('--bg') };
  stationsMap = L.map('stations-map', { zoomControl: true }).setView([lat, lng], 13);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap', maxZoom: 19 }).addTo(stationsMap);
  L.circleMarker([lat, lng], { radius: 9, fillColor: c.prog, color: c.bord, weight: 2, fillOpacity: 1 }).addTo(stationsMap).bindPopup('<div class="fl-pop"><b>Ta position</b></div>');

  const moinsChere = [...stationsData].filter(s => s.prix[stationsFilter]).sort((a, b) => a.prix[stationsFilter] - b.prix[stationsFilter])[0];
  stationsData.forEach(s => {
    if (!s.lat || !s.lng) return;
    const fav = stationsFavoris.some(f => f.id === s.id);
    const meilleur = moinsChere && s.id === moinsChere.id;
    const marker = L.circleMarker([s.lat, s.lng], {
      radius: meilleur ? 10 : 8, fillColor: meilleur ? c.ok : fav ? c.acc : c.muted, color: c.bord, weight: 2, fillOpacity: 1,
    }).addTo(stationsMap);
    marker.bindPopup(() => `<div class="fl-pop">
      <b>${escapeHtml(s.nom)}</b><span>${escapeHtml(s.adresse || '')}</span>
      <div class="fl-station-tags">${prixTags(s.prix) || '<span class="muted">Prix non disponible</span>'}</div>
      <div class="ligne" data-station="${escapeHtml(s.id)}">
        <button type="button" class="btn xs" data-st="waze">${ic('compass', 's16')}Waze</button>
        <button type="button" class="btn xs" data-st="copier">${ic('copy', 's16')}Adresse</button>
        <button type="button" class="btn ico xs gh fl-etoile${stationsFavoris.some(f => f.id === s.id) ? ' on' : ''}" data-st="favori" aria-label="Favori">${ic(stationsFavoris.some(f => f.id === s.id) ? 'staron' : 'star', 's16')}</button>
      </div>
    </div>`, { maxWidth: 240, className: 'fl-popup' });
    stationsMarkers[s.id] = marker;
    marker.on('popupopen', () => { const card = $id('s-card-' + s.id); if (card) card.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); });
  });
  setTimeout(() => { if (stationsMap) stationsMap.invalidateSize(); }, 300);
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
}

function rafraichirStations() {
  if (stationsLoaded) renderStationsList();
  renderFavorisTab();
  updateStationDropdown();
  if (stationsMap && userLat != null) renderStationsMap(userLat, userLng);
}

async function addFavoriById(e) {
  e.preventDefault();
  const input = $id('fav-id-input');
  const id = input.value.trim();
  if (!id) { toast('Entre le numéro de la station.', true); return; }
  if (stationsFavoris.some(f => f.id === id)) { toast('Elle est déjà dans tes favoris.'); return; }
  try {
    const res = await getStationById(id);
    if (!res.station) { toast(res.error || 'Station introuvable.', true); return; }
    await addFavori(res.station);
    stationsFavoris.push(res.station);
    input.value = '';
    toast('Station ajoutée aux favoris');
    renderFavorisTab();
    updateStationDropdown();
  } catch (err) { toast('La recherche a échoué.', true); }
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
  try {
    const maj = await refreshFavorisPrix();
    if (Array.isArray(maj)) { stationsFavoris = maj; renderFavorisTab(); updateStationDropdown(); }
  } catch (e) { /* on garde les prix en mémoire */ }
}

// Menu déroulant « Station » du formulaire de plein.
function updateStationDropdown() {
  const sel = $id('f-station-select');
  if (!sel) return;
  const option = (s, texte) => `<option value="${escapeHtml(s.id)}" data-nom="${escapeHtml(s.nom)}" data-prix="${escapeHtml(JSON.stringify(s.prix || {}))}" data-maj="${escapeHtml(s.maj || '')}">${escapeHtml(texte)}</option>`;
  let html = '<option value="">Choisir une station</option>';
  if (stationsFavoris.length) html += `<optgroup label="Mes favoris">${stationsFavoris.map(s => option(s, s.nom + (s.dist ? ` (${nf(s.dist, 1)} km)` : ''))).join('')}</optgroup>`;
  if (stationsData.length) html += `<optgroup label="Stations proches">${stationsData.slice(0, 8).map(s => option(s, `${s.nom} (${nf(s.dist, 1)} km)`)).join('')}</optgroup>`;
  html += '<optgroup label="Autre"><option value="autre">Saisir à la main…</option></optgroup>';
  sel.innerHTML = html;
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
  // Carburant affiché : les deux groupes de puces restent d'accord.
  page.addEventListener('click', (e) => {
    const chip = e.target.closest('[data-carbu]');
    if (!chip) return;
    stationsFilter = chip.dataset.carbu;
    page.querySelectorAll('[data-carbu]').forEach(x => x.classList.toggle('on', x.dataset.carbu === stationsFilter));
    if (stationsLoaded) { renderStationsList(); if (stationsMap) renderStationsMap(userLat, userLng); }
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
