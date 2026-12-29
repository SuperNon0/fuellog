/* FuelLog : stations proches (prix officiels + OpenStreetMap), carte et favoris. */
let stationsData = [];
let stationsFavoris = [];
let stationsIci = [];              // autour de la personne, pendant qu'elle saisit un plein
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
  const sous = [vueFavoris ? escapeHtml(s.adresse || '') : `${s.precise ? '' : 'environ '}${nf(s.dist, 1)} km`, maj ? 'prix mis à jour ' + escapeHtml(ilYA(maj)) : '']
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
      ${prix ? `<button type="button" class="btn xs" data-st="simuler">${ic('calc', 's16')}Simuler</button>` : ''}
      ${vueFavoris ? `<button type="button" class="btn xs" data-st="renommer">${ic('edit', 's16')}Renommer</button>` : `<button type="button" class="btn xs" data-st="placer">${ic('pin', 's16')}Placer</button>`}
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
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© Contributeurs OpenStreetMap', maxZoom: 19 }).addTo(stationsMap);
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
function trouverStation(id) { return [stationsIci, stationsData, stationsFavoris].flatMap(l => l).find(s => s.id === id); }

function openWazeStation(s) {
  if (!s.lat || !s.lng) { toast('Cette station n’a pas de position : touche « Placer » d’abord.', true); return; }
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

/* Placer une station au bon endroit : en y étant, ou d'un appui sur la carte. Gardé pour ce compte. */
function ouvrirPlacer(id) {
  const s = trouverStation(id);
  if (!s) return;
  const f = ouvrirFeuille('tpl-placer', s.nom);
  $id('btn-placer-officielle').hidden = s.source !== 'moi';
  $id('btn-placer-ici').addEventListener('click', (e) => Encre.occupe(e.currentTarget, async () => {
    const p = await maPlace();
    if (p.precision > 150) { toast(`Ta position n’est connue qu’à ${nf(p.precision)} m près. Mets-toi à ciel ouvert, puis réessaie.`, true); return; }
    await f.fermer();
    await deplacer(s, p.lat, p.lng);
  }));
  $id('btn-placer-carte').addEventListener('click', async () => { await f.fermer(); viser(s); });
  $id('btn-placer-officielle').addEventListener('click', (e) => Encre.occupe(e.currentTarget, async () => { await f.fermer(); await deplacer(s, null, null); }));
}
async function deplacer(s, lat, lng) {
  const avant = s.source === 'moi' ? [s.lat, s.lng] : [null, null];
  await setPosition(s.id, lat, lng);
  await relireStations();
  Encre.toast(lat == null ? 'Position d’origine remise' : 'Station placée : c’est retenu', { annuler: async () => { await setPosition(s.id, ...avant); await relireStations(); } });
}
/* Mêmes stations, positions à jour : la carte ne bouge pas. */
async function relireStations() {
  if (!stationsLoaded) return;
  stationsData = (await getStations(userLat, userLng)).stations;
  rafraichirStations();
}
let visee = null;
function viser(s) {
  if (!stationsMap) { toast('La carte n’est pas chargée.', true); return; }
  finirVisee();
  if (s.lat) stationsMap.setView([s.lat, s.lng], 17);
  stationsMap.closePopup();
  $id('visee-nom').textContent = s.nom;
  $id('stations-visee').hidden = false;
  // Après le retour de la page à sa place, que fait la feuille en se fermant.
  setTimeout(() => $id('stations-visee').scrollIntoView({ behavior: 'smooth', block: 'center' }), 350);
  visee = (e) => { finirVisee(); deplacer(s, e.latlng.lat, e.latlng.lng).catch((err) => toast(err.message, true)); };
  stationsMap.once('click', visee);
}
function finirVisee() {
  if (visee && stationsMap) stationsMap.off('click', visee);
  visee = null;
  $id('stations-visee').hidden = true;
}

/* ---- « Ça vaut le détour ? » : le même plein, comparé d'une station à l'autre. */
const ROUTE = 1.3;            // la route est plus longue que le vol d'oiseau
function comparer(s, litres, avecTrajet) {
  const conso = consoMoyenne() || 6.5;
  const vues = new Map([s, ...stationsData, ...stationsFavoris].map(x => [x.id, trouverStation(x.id) || x]));
  const lignes = [...vues.values()].filter(x => x.prix && x.prix[stationsFilter]).map(x => {
    const km = avecTrajet && x.lat ? 2 * ROUTE * distanceKm(userLat, userLng, x.lat, x.lng) : 0;
    const prix = x.prix[stationsFilter];
    return { s: x, prix, km, trajet: km * conso / 100 * prix, total: litres * prix + km * conso / 100 * prix };
  }).sort((a, b) => a.total - b.total);
  const choisie = lignes.find(l => l.s.id === s.id);
  return { choisie, lignes: [choisie, ...lignes.filter(l => l !== choisie).slice(0, 6)].sort((a, b) => a.total - b.total) };
}
function ouvrirSimulation(id) {
  const s = trouverStation(id);
  if (!s) return;
  ouvrirFeuille('tpl-simuler', 'Simuler un plein');
  const { litresMoy } = estimAverages(), peutRouler = userLat != null && s.lat != null;
  $id('sim-litres').value = Math.round(litresMoy || 40);
  $id('sim-trajet').checked = peutRouler;
  $id('sim-trajet-boite').hidden = !peutRouler;
  const calculer = () => {
    const litres = parseFloat($id('sim-litres').value) || 0;
    if (litres <= 0) { $id('sim-bilan').textContent = 'Combien de litres veux-tu mettre ?'; $id('sim-lignes').innerHTML = ''; return; }
    const { choisie, lignes } = comparer(s, litres, $id('sim-trajet').checked);
    const mieux = lignes[0], ecart = choisie.total - mieux.total;
    $id('sim-bilan').innerHTML = mieux === choisie ? (lignes.length > 1 ? `<b>${escapeHtml(s.nom)}</b> est le meilleur choix : ${euros(lignes[1].total - choisie.total)} de moins que la suivante.` : `${nf(litres, litres % 1 ? 1 : 0)} L ici : <b>${euros(choisie.total)}</b>`)
      : `<b>${escapeHtml(mieux.s.nom)}</b> te coûterait <b>${euros(ecart)}</b> de moins${ecart < 1 ? ' : ça ne vaut pas le détour.' : '.'}`;
    $id('sim-lignes').innerHTML = lignes.map(l => `<div class="li${l === choisie ? ' on' : ''}">
      <span class="tx">${escapeHtml(l.s.nom)}<small>${nf(l.prix, 3)} €/L${l.km ? ` · ${nf(l.km, 1)} km aller-retour, ${euros(l.trajet)}` : ''}</small></span>
      <span class="v fl-sim-v"><b>${euros(l.total)}</b>${l === choisie ? '<span>choisie</span>' : `<span>${l.total >= choisie.total ? '+' : '−'}${euros(Math.abs(l.total - choisie.total))}</span>`}</span></div>`).join('');
  };
  $id('sim-litres').addEventListener('input', calculer);
  $id('sim-trajet').addEventListener('change', calculer);
  calculer();
}

/* ---- Mes stations : un seul nom par station dans l'historique. */
async function renderMesStations(arrivee = false) {
  const liste = $id('noms-liste'), props = $id('noms-propositions');
  let r;
  try { r = await getNomsStations(); } catch (e) { liste.innerHTML = `<p class="statut err">${escapeHtml(e.message)}</p>`; return; }
  const refuses = memoire.lire('noms_refuses', []);
  const aProposer = r.propositions.filter(p => !refuses.includes(p.join('|')));
  props.innerHTML = aProposer.map(p => `<div class="carte fl-avis" data-noms="${escapeHtml(JSON.stringify(p))}">
      <span class="li-ic">${ic('pin')}</span>
      <div class="tx"><b>La même station ?</b><span>${p.map(escapeHtml).join(' · ')}</span></div>
      <div class="ligne"><button type="button" class="btn sm" data-noms-oui>Regrouper</button><button type="button" class="btn sm gh" data-noms-non>Non</button></div>
    </div>`).join('');
  $id('noms-vide').hidden = !!r.noms.length;
  liste.hidden = !r.noms.length;
  liste.innerHTML = r.noms.map(n => `<div class="li">
      <span class="tx">${escapeHtml(n.nom)}<small>${n.visites} passage${n.visites > 1 ? 's' : ''} · dernier ${ilYA(n.derniere + 'T12:00')}${n.total ? ' · ' + euros(n.total) : ''}</small></span>
      <span class="v">${n.prix_moyen ? nf(n.prix_moyen, 3) + ' €/L' : ''}</span>
      <button type="button" class="btn ico sm gh" data-nom-changer="${escapeHtml(n.nom)}" aria-label="Changer le nom">${ic('edit', 's18')}</button>
    </div>`).join('');
  if (arrivee) { Encre.animerEntree(props); Encre.animerEntree(liste); }
}
async function donnerNom(noms, propose, titre) {
  const vers = (await Encre.demander(titre, { label: 'Nom de la station', valeur: propose, ok: 'Enregistrer' }) || '').trim();
  if (!vers || (noms.length === 1 && vers === noms[0])) return;
  const { avant } = await regrouperNoms(noms, vers);
  await Promise.all([renderMesStations(), loadData()]);
  Encre.toast(`${avant.length} plein${avant.length > 1 ? 's' : ''} : « ${vers} »`, { annuler: async () => { await remettreNoms(avant); await Promise.all([renderMesStations(), loadData()]); } });
}

async function refreshAndRenderFavoris() {
  renderFavorisTab();
  Encre.animerEntree($id('favoris-stations-list'));
  await rafraichirPrixFavoris();
  renderFavorisTab();
}

/* Menu « Station » du formulaire de plein : autour de soi, favoris, proches, puis les noms déjà utilisés. */
function updateStationDropdown() {
  const sel = $id('f-station-select');
  if (!sel) return;
  const choisie = sel.value, vues = new Set(), noms = new Set();
  const groupe = (titre, liste) => {
    const options = liste.filter(s => !vues.has(s.id)).map(s => {
      vues.add(s.id); noms.add(s.nom);
      return `<option value="${escapeHtml(s.id)}">${escapeHtml(s.nom + (s.dist != null ? ` (${nf(s.dist, 1)} km)` : ''))}</option>`;
    }).join('');
    return options && `<optgroup label="${titre}">${options}</optgroup>`;
  };
  let html = '<option value="">Choisir une station</option>' + groupe('Autour de toi', stationsIci) + groupe('Mes favoris', stationsFavoris)
    + groupe('Stations proches', stationsData.slice(0, 8));
  const compte = {};
  data.forEach(p => { if (p.station && !noms.has(p.station)) compte[p.station] = (compte[p.station] || 0) + 1; });
  const connus = Object.keys(compte).sort((a, b) => compte[b] - compte[a]).slice(0, 12);
  if (connus.length) html += `<optgroup label="Déjà utilisées">${connus.map(n => `<option value="nom:${escapeHtml(n)}">${escapeHtml(n)}</option>`).join('')}</optgroup>`;
  html += '<optgroup label="Autre"><option value="autre">Saisir à la main…</option></optgroup>';
  sel.innerHTML = html;
  if (choisie && [...sel.options].some(o => o.value === choisie)) { sel.value = choisie; if (saisie && !saisie.prix) proposerPrix(); }
}

function brancherStations() {
  const page = document.querySelector('.page[data-page="stations"]');
  // Proches / Favoris
  page.querySelectorAll('[data-stations]').forEach(b => b.addEventListener('click', () => {
    const vue = b.dataset.stations;
    page.querySelectorAll('[data-stations]').forEach(x => x.classList.toggle('on', x === b));
    $id('s-tab-proches').hidden = vue !== 'proches';
    $id('s-tab-favoris').hidden = vue !== 'favoris';
    $id('s-tab-noms').hidden = vue !== 'noms';
    if (vue === 'favoris') refreshAndRenderFavoris();
    if (vue === 'noms') renderMesStations(true);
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
  $id('btn-visee-annuler').addEventListener('click', finirVisee);
  $id('s-tab-noms').addEventListener('click', async (e) => {
    const carte = e.target.closest('[data-noms]'), changer = e.target.closest('[data-nom-changer]');
    if (changer) { donnerNom([changer.dataset.nomChanger], changer.dataset.nomChanger, 'Changer le nom'); return; }
    if (!carte) return;
    const noms = JSON.parse(carte.dataset.noms);
    if (e.target.closest('[data-noms-oui]')) donnerNom(noms, noms[0], 'Un seul nom pour cette station');
    else if (e.target.closest('[data-noms-non]')) {
      memoire.ecrire('noms_refuses', [...memoire.lire('noms_refuses', []), noms.join('|')]);
      if (window.Anim) await Anim.retirer(carte);
      renderMesStations();
    }
  });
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
    else if (quoi === 'placer') ouvrirPlacer(id);
    else if (quoi === 'simuler') ouvrirSimulation(id);
  });
  initMapResize();
}
