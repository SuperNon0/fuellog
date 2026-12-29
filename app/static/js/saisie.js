/* FuelLog : un plein en une seule saisie, à la pompe.
   Le compteur ferme le plein d'avant et ouvre le nouveau. La station et son prix se trouvent tout seuls.
   Sans réseau, le plein reste dans l'appareil et part dès que FuelLog répond. */

// ---- LE FORMULAIRE ----
let saisie = null;       // { cle, prix: { v, maj } proposé par la station, place: ma position }
const TRIO = ['f-total', 'f-litres', 'f-prixL'];

function dernierKm() {
  const envois = lireEnvois().filter(e => e.vehicule_id === currentVehicleId).map(e => e.compteur || 0);
  const connus = data.flatMap(p => [p.kmDepart || 0, p.kmTotal || 0]);
  return Math.max(0, ...envois, ...connus) || null;
}
/* Le plein que cette saisie va fermer (le dernier en cours, à cette date ou avant). */
const pleinOuvert = (date) => data.filter(p => p.kmTotal === null && p.date <= date).pop();

/* reprise : une saisie refusée ou gardée sans réseau, à corriger. */
function openSaisie(reprise = null) {
  const f = ouvrirFeuille('tpl-saisie', reprise ? 'Corriger ce plein' : 'Nouveau plein', { surFermer: () => { saisie = null; } });
  saisie = { cle: reprise?.cle || nouvelleCle(), prix: null, place: null };
  $id('f-date').value = aujourdhui();
  const carb = CONTEXTE.carburant === 'E10' ? 'SP95' : CONTEXTE.carburant;
  if ([...$id('f-type').options].some(o => o.value === carb)) $id('f-type').value = carb;
  const km = dernierKm();
  $id('f-compteur').placeholder = km ? 'Dernier : ' + nf(km) : 'Ex. : 146716';
  $id('f-restante-boite').hidden = !km;
  updateStationDropdown();
  TRIO.forEach(id => { $id(id).dataset.auto = '1'; $id(id).addEventListener('input', () => { $id(id).dataset.auto = $id(id).value ? '' : '1'; calculerTrio(); }); });
  $id('f-type').addEventListener('change', proposerPrix);
  $id('f-station-select').addEventListener('change', () => { choisirStation(); if ($id('f-station-select').value === 'autre') $id('f-station-manual-input').focus(); });
  $id('f-ici').addEventListener('click', (e) => {
    const b = e.target.closest('[data-ici]');
    if (b) { $id('f-station-select').value = b.dataset.ici; choisirStation(); }
  });
  $id('btn-enregistrer-plein').addEventListener('click', (e) => Encre.occupe(e.currentTarget, enregistrerPlein));
  if (reprise) { remplirSaisie(reprise); return; }
  rafraichirPrixFavoris();      // les prix du jour arrivent pendant qu'on remplit
  chercherIci(f);
}

function remplirSaisie(p) {
  const mettre = (id, v) => { $id(id).value = v || ''; if (TRIO.includes(id) && v) $id(id).dataset.auto = ''; };
  mettre('f-date', p.date); mettre('f-type', p.type); mettre('f-compteur', p.compteur); mettre('f-estim', p.estimPlein);
  $id('f-restante').value = p.autonomieRestante ?? '';
  mettre('f-total', p.total); mettre('f-litres', p.litres); mettre('f-prixL', p.prixL);
  $id('f-est-plein').checked = !!p.estPlein;
  if (p.station) {
    const sel = $id('f-station-select');
    sel.value = p.station_id || 'nom:' + p.station;
    if (!sel.value) { sel.value = 'autre'; $id('f-station-manual-input').value = p.station; }
    $id('f-station-manual').hidden = sel.value !== 'autre';
  }
}

/* Total, litres, prix au litre : dès que deux sont connus, le troisième se calcule. Ce que la personne
   écrit passe toujours avant ce que FuelLog propose. */
function calculerTrio() {
  const lire = (id) => parseFloat($id(id).value) || 0, ecrit = TRIO.filter(id => !$id(id).dataset.auto && lire(id) > 0);
  const poser = (id, v) => { $id(id).value = v; };
  const auto = TRIO.filter(id => $id(id).dataset.auto);
  if (!auto.length) return;
  if (auto.includes('f-prixL')) poser('f-prixL', ecrit.length === 2 ? (lire('f-total') / lire('f-litres')).toFixed(3) : saisie.prix ? saisie.prix.v.toFixed(3) : '');
  const prix = lire('f-prixL');
  if (auto.includes('f-litres')) poser('f-litres', prix && ecrit.includes('f-total') ? (lire('f-total') / prix).toFixed(2) : '');
  if (auto.includes('f-total')) poser('f-total', prix && ecrit.includes('f-litres') ? (lire('f-litres') * prix).toFixed(2) : '');
  const dEux = auto.includes('f-prixL') && ecrit.length < 2 && saisie.prix;
  $id('f-prix-src').textContent = dEux ? dateDuPrix(saisie.prix.maj) : '';
}
const dateDuPrix = (maj) => maj ? 'Prix de la station, ' + ilYA(maj) : 'Dernier prix connu de la station';

// ---- LA STATION ----
/* Le formulaire groupe SP95 et E10 : d'abord celui choisi dans Paramètres, puis l'autre. */
function clesPrix(type) { return type === 'SP95' ? (CONTEXTE.carburant === 'SP95' ? ['SP95', 'E10'] : ['E10', 'SP95']) : [type]; }

function stationChoisie() {
  const v = $id('f-station-select').value;
  if (v === 'autre') return { nom: $id('f-station-manual-input').value.trim(), id: null };
  if (v.startsWith('nom:')) return { nom: v.slice(4), id: data.find(p => p.station === v.slice(4) && p.station_id)?.station_id || null };
  const s = v && trouverStation(v);
  return s ? { nom: s.nom, id: s.id, station: s } : { nom: '', id: null };
}
function choisirStation() {
  $id('f-station-manual').hidden = $id('f-station-select').value !== 'autre';
  $id('f-ici').querySelectorAll('[data-ici]').forEach(b => b.classList.toggle('on', b.dataset.ici === $id('f-station-select').value));
  proposerPrix();
  // Station choisie à la main, tout près : on peut retenir sa vraie place d'un appui.
  const { station: s } = stationChoisie(), moi = saisie.place;
  const loin = s && s.lat && moi && moi.precision <= 100 ? distanceKm(moi.lat, moi.lng, s.lat, s.lng) * 1000 : 0;
  $id('f-placer-boite').hidden = !(loin > 120 && loin < 2500);
  $id('f-placer').checked = false;
}
function proposerPrix() {
  const { station: s } = stationChoisie(), cle = s && clesPrix($id('f-type').value).find(k => s.prix && s.prix[k] > 0);
  saisie.prix = cle ? { v: Number(s.prix[cle]), maj: s.maj && s.maj[cle] } : null;
  calculerTrio();
}

/* Où suis-je ? Une seule station possible : elle se choisit seule, avec son prix. Sinon, les plus proches en un appui. */
async function chercherIci(f) {
  const boite = $id('f-ici');
  if (!navigator.onLine || !navigator.geolocation) return;
  boite.innerHTML = `<span class="petit muted">Recherche de ta station…</span>`;
  let r;
  try {
    const place = await maPlace();
    if (f.ferme || !saisie) return;
    saisie.place = place;
    r = await getStationIci(place.lat, place.lng, place.precision);
  } catch (e) { if (!f.ferme) boite.innerHTML = ''; return; }        // sans position ni réseau, la liste suffit
  if (f.ferme || !saisie) return;
  stationsIci = r.stations;
  updateStationDropdown();
  const sel = $id('f-station-select');
  if (r.sure && !sel.value) {
    boite.innerHTML = `<span class="fl-tag acc">${ic('pin', 's16')}Tu es ici</span><span class="petit muted">Station trouvée toute seule ${aide('Ta station', 'FuelLog a reconnu la station où tu es, avec son prix du jour. Tu peux en choisir une autre dans la liste.')}</span>`;
    sel.value = r.stations[0].id;
  } else {
    boite.innerHTML = r.stations.length ? `<div class="chips">${r.stations.map(s => `<button type="button" class="chip" data-ici="${escapeHtml(s.id)}">${escapeHtml(s.nom)} · ${s.m < 1000 ? nf(Math.round(s.m / 10) * 10) + ' m' : nf(s.m / 1000, 1) + ' km'}</button>`).join('')}</div>` : '';
  }
  if (sel.value) choisirStation();
}

// ---- ENREGISTRER ----
const nouvelleCle = () => Array.from(crypto.getRandomValues(new Uint8Array(12)), n => n.toString(16).padStart(2, '0')).join('');

async function enregistrerPlein() {
  const nb = (id) => { const v = parseFloat($id(id).value); return isNaN(v) ? null : v; };
  const date = $id('f-date').value, compteur = nb('f-compteur'), ouvert = pleinOuvert(date);
  if (!date) { toast('Renseigne la date.', true); return; }
  if (compteur === null && !dernierKm()) { toast('Renseigne le compteur : c’est ton premier plein.', true); return; }
  if (compteur !== null && ouvert && compteur <= (ouvert.kmDepart || 0)) { toast(`Le compteur doit dépasser ${nf(ouvert.kmDepart)} km, celui du plein d’avant.`, true); return; }
  const s = stationChoisie(), place = $id('f-placer').checked && !$id('f-placer-boite').hidden ? saisie.place : null;
  const p = {
    cle: saisie.cle, vehicule_id: currentVehicleId, date, type: $id('f-type').value, compteur, autonomieRestante: nb('f-restante'),
    estimPlein: nb('f-estim'), total: nb('f-total') || 0, litres: nb('f-litres') || 0, prixL: nb('f-prixL') || 0,
    station: s.nom, station_id: s.id, estPlein: $id('f-est-plein').checked ? 1 : 0,
  };
  let r;
  // Des pleins attendent déjà d'être envoyés : celui-ci passe derrière eux, dans l'ordre.
  if (lireEnvois().some(e => e.cle !== p.cle)) { garderEnvoi(p); await fermerFeuille(); await envoyerAttente(true); return; }
  try { r = await pleinALaPompe(p); } catch (e) {
    if (!e.reseau || !garderEnvoi(p)) throw e;
    await fermerFeuille();
    renderEnvois();
    toast('Pas de réseau : ton plein est gardé ici, il partira tout seul.');
    return;
  }
  oublierEnvoi(p.cle);
  if (place) setPosition(s.id, place.lat, place.lng).then(() => { stationsLoaded = false; }, () => {});
  await fermerFeuille();
  renderEnvois();
  await loadData();
  toast(messagePlein(p, r, ouvert));
}
function messagePlein(p, r, ouvert) {
  if (!p.estPlein) return 'Ajout enregistré';
  const t = faits[r.id];
  if (t) return `Plein enregistré : ${nf(t.conso, 1)} L/100 km depuis le dernier`;
  return ouvert && !r.ferme ? 'Plein enregistré. Celui d’avant attend encore son compteur.' : 'Plein enregistré';
}

// ---- SANS RÉSEAU : LES PLEINS À ENVOYER ----
const lireEnvois = () => { const l = memoire.lire('envois', []); return Array.isArray(l) ? l : []; };
const ecrireEnvois = (l) => memoire.ecrire('envois', l);
function garderEnvoi(p) {
  const l = lireEnvois(), i = l.findIndex(e => e.cle === p.cle);
  if (i >= 0) l[i] = p; else l.push(p);
  return ecrireEnvois(l);
}
const oublierEnvoi = (cle) => ecrireEnvois(lireEnvois().filter(e => e.cle !== cle));

let envoiEnCours = false;
/* Envoie les pleins gardés, du plus ancien au plus récent. Le numéro (cle) évite d'en compter un deux fois. */
async function envoyerAttente(demande = false) {
  renderEnvois();
  if (envoiEnCours || !lireEnvois().length) return;
  envoiEnCours = true;
  let partis = 0;
  try {
    for (const p of lireEnvois()) {
      if (p.refus && !demande) break;                 // les suivants attendent : l'ordre des compteurs compte
      try { await pleinALaPompe(p); } catch (e) {
        if (!e.reseau) garderEnvoi({ ...p, refus: e.message });
        if (demande || !e.reseau) toast(e.reseau ? 'FuelLog ne répond pas encore : ton plein reste gardé ici.' : e.message, true);
        break;
      }
      oublierEnvoi(p.cle);
      partis += 1;
    }
  } finally { envoiEnCours = false; renderEnvois(); }
  if (partis) { await loadData(); toast(partis > 1 ? `${partis} pleins envoyés` : 'Plein envoyé'); }
}

function renderEnvois() {
  const l = lireEnvois();
  $id('envois-liste').innerHTML = !l.length ? '' : `<div class="carte fl-avis">
    <span class="li-ic">${ic('upload')}</span>
    <div class="tx"><b>${l.length > 1 ? `${l.length} pleins à envoyer` : 'Un plein à envoyer'} ${aide('À envoyer', 'Enregistré sans réseau, il est gardé dans cet appareil. Il part tout seul dès que FuelLog répond.')}</b>
      ${l.map(p => `<span class="fl-envoi" data-envoi="${escapeHtml(p.cle)}"><span>${fd(p.date)}${p.total ? ' · ' + euros(p.total) : ''}${p.station ? ' · ' + escapeHtml(p.station) : ''}${p.refus ? `<b class="fl-prec bas"> ${escapeHtml(p.refus)}</b>` : ''}</span>
        <button type="button" class="btn ico xs gh" data-envoi-modifier aria-label="Modifier">${ic('edit', 's16')}</button><button type="button" class="btn ico xs gh dn" data-envoi-jeter aria-label="Supprimer">${ic('trash', 's16')}</button></span>`).join('')}</div>
    <button type="button" class="btn sm" data-envoyer>Envoyer</button>
  </div>`;
}
function brancherEnvois() {
  addEventListener('online', () => envoyerAttente());
  document.addEventListener('visibilitychange', () => { if (!document.hidden) envoyerAttente(); });
  $id('envois-liste').addEventListener('click', async (e) => {
    const envoyer = e.target.closest('[data-envoyer]'), ligne = e.target.closest('[data-envoi]');
    if (envoyer) { Encre.occupe(envoyer, () => envoyerAttente(true)); return; }
    const p = ligne && lireEnvois().find(x => x.cle === ligne.dataset.envoi);
    if (!p) return;
    if (e.target.closest('[data-envoi-modifier]')) {
      if (p.vehicule_id !== currentVehicleId && vehicules.some(v => v.id === p.vehicule_id)) await switchVehicle(p.vehicule_id);
      openSaisie(p);
    } else if (e.target.closest('[data-envoi-jeter]')
      && await Encre.confirmer('Il n’a pas encore été envoyé : il sera perdu.', { titre: 'Supprimer ce plein ?', ok: 'Supprimer', danger: true })) { oublierEnvoi(p.cle); renderEnvois(); }
  });
}
