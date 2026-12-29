/* FuelLog : les écrans Historique et Statistiques, et le démarrage. */
let data = [];           // les pleins du véhicule affiché
let faits = {};          // leurs trajets (calculs.js), refaits à chaque lecture
function poserPleins(liste) { data = liste; faits = trajets(liste); }
let openId = null, editId = null;

// ---- NAVIGATION (une ancre par écran ; le hub dessine la barre et allume le menu) ----
const PAGES = ['historique', 'stats', 'stations', 'entretien', 'estimation', 'precision'];
// Anciennes adresses #reglages/… : la section d'aujourd'hui dans Paramètres.
const ANCIENS_REGLAGES = { installer: 'ecran-accueil' };
function pageCourante() { const p = decodeURIComponent(location.hash.slice(1)).split('/')[0]; return PAGES.includes(p) ? p : 'historique'; }
/* Une adresse sans écran connu montre l'historique ; une ancienne adresse de réglages va vers Paramètres. */
function corrigerAdresse() {
  const [page, sous = ''] = decodeURIComponent(location.hash.slice(1)).split('/');
  if (page === 'reglages') { location.replace('/parametres' + (sous ? '#' + (ANCIENS_REGLAGES[sous] || sous) : '')); return; }
  if (!PAGES.includes(page)) { history.replaceState(history.state, '', '#historique'); Encre.nav.marquer(); }
}
function montrerPage() {
  const page = pageCourante();
  const arrivee = document.querySelector('.page.on')?.dataset.page !== page;
  document.querySelectorAll('.page').forEach(s => s.classList.toggle('on', s.dataset.page === page));
  // Les listes arrivent en cascade quand on entre dans l'écran, jamais quand il se met à jour tout seul.
  if (arrivee && page === 'historique') Encre.animerEntree($id('histo-rows'));
  if (page === 'stats') renderStats();
  if (page === 'estimation') initEstimation();
  if (page === 'precision') renderPrecision(data, arrivee);
  if (page === 'stations') initStations();
  if (page === 'entretien') initEntretien(arrivee);
}
function changementAdresse() {
  corrigerAdresse();
  const avant = document.querySelector('.page.on');
  montrerPage();
  if (!avant || avant.dataset.page !== pageCourante()) scrollTo({ top: 0 });
}

// ---- VÉHICULE AFFICHÉ ----
function renderVehiculeSelect() {
  $id('vehicule-select').innerHTML = vehicules.map(v => `<option value="${v.id}"${v.id === currentVehicleId ? ' selected' : ''}>${escapeHtml(v.nom)}</option>`).join('');
}
async function switchVehicle(id) {
  const avant = currentVehicleId;
  currentVehicleId = parseInt(id);
  try { await loadData(); } catch (e) {      // pas de réseau : on reste sur le véhicule d'avant, ses chiffres avec
    currentVehicleId = avant;
    renderVehiculeSelect();
    if (pageCourante() === 'estimation') initEstimation();
    throw e;
  }
  memoVehicule(currentVehicleId);
  renderVehiculeSelect();
  Encre.animerEntree($id('histo-rows'));
  if (pageCourante() === 'entretien') initEntretien();
  toast('Véhicule : ' + (vehicules.find(v => v.id === currentVehicleId)?.nom || ''));
}

// ---- DONNÉES ----
let chargeLe = 0;
async function loadData() {
  const [p, r] = await Promise.all([getPleins(currentVehicleId), getRappels()]);
  poserPleins(p);
  rappels = r;
  chargeLe = Date.now();
  refreshAll();
}

/* De retour sur FuelLog après un moment (appli rouverte, autre appareil, Claude) : on relit sans bruit,
   et l'écran ne bouge que si quelque chose a changé. Jamais pendant une saisie. */
async function relireAuRetour() {
  if (document.hidden || feuilleActive() || Date.now() - chargeLe < 60000) return;
  chargeLe = Date.now();
  const vehicule = currentVehicleId;
  try {
    const [v, p, r] = await Promise.all([getVehicules(), getPleins(vehicule), getRappels()]);
    if (feuilleActive() || vehicule !== currentVehicleId) return;
    if (JSON.stringify(v) !== JSON.stringify(vehicules)) {
      poserVehicules(v);
      renderVehiculeSelect();
      if (currentVehicleId !== vehicule) { await loadData(); return; }
    }
    if (JSON.stringify([p, r]) !== JSON.stringify([data, rappels])) { poserPleins(p); rappels = r; refreshAll(); }
    if (pageCourante() === 'entretien') initEntretien();
  } catch (e) { /* pas de réseau : ce qui est affiché reste */ }
}

function refreshAll() {
  renderHistorique();
  updateMiniStats();
  updateBadge();
  renderRappels();
  const page = pageCourante();
  if (page === 'stats') renderStats();
  if (page === 'precision') renderPrecision(data);
  if (page === 'estimation') initEstimation();
}

// ---- HISTORIQUE (page d'accueil) ----
function tagCarbu(type) { return `<span class="fl-tag t-${escapeHtml(type)}">${escapeHtml(labelType(type))}</span>`; }

function carteAttente(p) {
  const estP = estUnPlein(p);
  const case_ = (k, v) => `<div><span class="lbl-mono">${k}</span><b>${v}</b></div>`;
  return `<div class="carte fl-attente">
    <div class="fl-attente-h">
      <span class="fl-point" aria-hidden="true"></span>
      <div class="fl-attente-t">
        <b>${fd(p.date)} ${tagCarbu(p.type)}${estP ? '' : ' <span class="fl-tag ajout">Ajout</span>'}</b>
        <small>${estP ? 'Plein' : 'Ajout'} en cours : il se fermera avec le compteur de ton prochain plein</small>
      </div>
    </div>
    <div class="fl-attente-d">
      ${case_('Départ', p.kmDepart ? nf(p.kmDepart) + ' km' : '—')}
      ${case_('ODB', p.estimPlein ? nf(p.estimPlein) + ' km' : '—')}
      ${case_('Payé', p.total ? euros(p.total) : '—')}
      ${case_('Station', escapeHtml(p.station || '—'))}
    </div>
    <div class="ligne">
      <button type="button" class="btn prg sm" data-phase2="${p.id}">${ic('check', 's18')}Compléter la phase 2</button>
      <button type="button" class="btn sm gh" data-edit-plein="${p.id}">${ic('edit', 's18')}Modifier</button>
      <button type="button" class="btn ico sm gh dn" data-suppr-plein="${p.id}" aria-label="Supprimer">${ic('trash', 's18')}</button>
    </div>
  </div>`;
}

/* Les douze chiffres d'un plein : écrits quand on déplie sa ligne, pas avant (des centaines de lignes restent légères). */
function detailPlein(p) {
  const km = kmParcourus(p), pr = precision(p), pct = pr ? Math.round(pr * 100) : null;
  const t = faits[p.id], c = t ? t.conso : null, ck = t ? t.cout : null, au = autonomie(p, consoMoyenne()), ar = autonomieReelle(p);
  const ligne = (k, v) => `<div><span class="lbl-mono">${k}</span><b>${v}</b></div>`;
  return `<div class="fl-grille">
      ${ligne('Km de départ', p.kmDepart ? nf(p.kmDepart) : '—')}
      ${ligne('Km total', p.kmTotal ? nf(p.kmTotal) : '—')}
      ${ligne('Km parcourus', km ? nf(km) + ' km' : '—')}
      ${ligne('ODB annoncé', p.estimPlein ? nf(p.estimPlein) + ' km' : '—')}
      ${ligne('ODB restant', p.estimRestante != null ? nf(p.estimRestante) + ' km' : '—')}
      ${ligne('Précision ODB', pct !== null ? `<span class="fl-prec ${precClass(pct)}">${pct} %</span>` : '—')}
      ${ligne('Litres', p.litres > 0 ? nf(p.litres, 2) + ' L' : '—')}
      ${ligne('Prix au litre', p.prixL > 0 ? nf(p.prixL, 3) + ' €' : '—')}
      ${ligne('Consommation ' + aide('Consommation', t ? `Depuis ton plein complet d'avant : ${nf(t.litres, 2)} L remis pour ${nf(t.km)} km. Les ajouts entre les deux comptent.` : 'Elle se mesure entre deux pleins complets qui se suivent. Ici, il manque un plein, des litres ou un kilométrage.'), c !== null ? nf(c, 1) + ' L/100' : '—')}
      ${ligne('Coût aux 100 km', ck !== null ? euros(ck) : '—')}
      ${ligne('Autonomie estimée', au !== null ? nf(au) + ' km' : '—')}
      ${ligne('Autonomie réelle', ar !== null ? nf(ar) + ' km' : '—')}
    </div>
    <div class="ligne">
      <button type="button" class="btn sm" data-edit-plein="${p.id}">${ic('edit', 's16')}Modifier</button>
      <button type="button" class="btn sm gh dn" data-suppr-plein="${p.id}">${ic('trash', 's16')}Supprimer</button>
    </div>`;
}
function remplirDetail(details) {
  const boite = details.querySelector('.fl-detail');
  const p = boite && !boite.childElementCount && data.find(x => x.id === Number(details.dataset.plein));
  if (p) boite.innerHTML = detailPlein(p);
}

function renderHistorique() {
  // Une carte par entrée en attente de phase 2 (plein OU ajout), la plus ancienne d'abord : c'est la première à compléter.
  renderAnomalie();
  $id('phase1-liste').innerHTML = data.filter(p => p.kmTotal === null).map(carteAttente).join('');

  // Entrées complètes (plein ou ajout), de la plus récente à la plus ancienne
  const complets = [...data.filter(p => p.kmTotal !== null)].reverse();
  const liste = $id('histo-rows');
  $id('btn-tout-effacer').hidden = !data.length;
  if (!complets.length) {
    liste.classList.remove('liste-r');
    liste.innerHTML = `<div class="vide">${ic('fuel')}<b>Aucun plein complet pour l'instant</b><span>Au plein suivant, le compteur fermera celui-ci tout seul.</span><button type="button" class="btn sm pri" data-action="nouveau-plein">${ic('plus', 's16')}Nouveau plein</button></div>`;
    return;
  }
  liste.classList.add('liste-r');
  liste.innerHTML = complets.map(p => {
    const km = kmParcourus(p), pr = precision(p), pct = pr ? Math.round(pr * 100) : null;
    return `<details class="fl-plein" data-plein="${p.id}">
      <summary class="li">
        <span class="tx"><span class="fl-plein-t">${fd(p.date)} ${tagCarbu(p.type)}${!estUnPlein(p) ? '<span class="fl-tag ajout">Ajout</span>' : ''}</span>
          <small>${km ? nf(km) + ' km' : '—'}${pct !== null ? ` · <span class="fl-prec ${precClass(pct)}">${pct} %</span>` : ''}${p.station ? ' · ' + escapeHtml(p.station) : ''}</small></span>
        <span class="v">${p.total ? euros(p.total) : '—'}</span>${ic('chevd', 's18 muted fl-chev')}
      </summary>
      <div class="fl-detail"></div>
    </details>`;
  }).join('');
}

/* La voiture boit plus que d'habitude : une carte, jusqu'à ce qu'on dise « Vu » (elle revient si ça dure). */
function renderAnomalie() {
  const boite = $id('anomalie'), a = anomalie(data);
  if (!a || memoire.lire('anomalie_vue') === a.id) { boite.innerHTML = ''; return; }
  boite.innerHTML = `<div class="carte fl-avis alerte">
    <span class="li-ic">${ic('alert')}</span>
    <div class="tx"><b>Ta voiture boit plus que d'habitude ${aide('Que vérifier ?', 'La pression des pneus, le filtre à air, un frein qui frotte, un coffre chargé ou des barres de toit. Le froid et les petits trajets font aussi monter la consommation.')}</b>
      <span>${nf(a.maintenant, 1)} L/100 sur tes 3 derniers pleins, au lieu de ${nf(a.habitude, 1)} (+${a.pct} %)</span></div>
    <button type="button" class="btn sm" data-anomalie-vue="${a.id}">Vu</button>
  </div>`;
}

// ---- PASTILLE « EN ATTENTE » ----
let pastilleAffichee = 0;
function updateBadge() {
  const n = data.filter(p => p.kmTotal === null).length;
  if (n !== pastilleAffichee) Commun.pastille('historique', pastilleAffichee = n);
}

// ---- PHASE 2 ----
function ouvrirPhase2(id) {
  const p = data.find(x => x.id === id); if (!p) return;
  openId = id;
  ouvrirFeuille('tpl-p2', 'Compléter la phase 2', { surFermer: () => { openId = null; } });
  $id('modal-sub').innerHTML = `Plein du <b>${fd(p.date)}</b> · départ <b>${nf(p.kmDepart)} km</b>` + (p.estimPlein ? ` · ODB <b>${p.estimPlein} km</b>` : '');
  $id('btn-valider-p2').addEventListener('click', (e) => Encre.occupe(e.currentTarget, validerPhase2));
}
async function validerPhase2() {
  if (!openId) return;
  const id = openId;
  const kmTotal = parseInt($id('m-km-total').value);
  const estimRestante = parseFloat($id('m-estim-restante').value);
  if (isNaN(kmTotal) || kmTotal <= 0) { toast('Renseigne le kilométrage total.', true); return; }
  if (isNaN(estimRestante)) { toast("Renseigne l'autonomie restante.", true); return; }
  const p = data.find(x => x.id === id);
  if (kmTotal <= p.kmDepart) { toast('Le km total doit dépasser le km de départ.', true); return; }
  const { suivants } = await completePhase2(id, kmTotal, estimRestante);
  await fermerFeuille();
  await loadData();
  toast('Phase 2 complétée' + (suivants ? ` : le plein suivant repart de ${nf(kmTotal)} km` : ''));
}

// ---- MODIFIER ----
function ouvrirEdit(id) {
  const p = data.find(x => x.id === id); if (!p) return;
  editId = id;
  ouvrirFeuille('tpl-edit', 'Modifier ce plein', { surFermer: () => { editId = null; } });
  $id('e-date').value = p.date;
  // Un carburant absent de la liste (E10 repris d'une sauvegarde…) y est ajouté, pour ne pas être changé sans le dire.
  if (p.type && ![...$id('e-type').options].some(o => o.value === p.type)) $id('e-type').add(new Option(labelType(p.type), p.type));
  $id('e-type').value = p.type || 'SP95';
  $id('e-km-depart').value = p.kmDepart ?? '';
  $id('e-km-total').value = p.kmTotal ?? '';
  $id('e-estim-plein').value = p.estimPlein ?? '';
  $id('e-estim-restante').value = p.estimRestante ?? '';
  $id('e-total').value = p.total ?? '';
  $id('e-litres').value = p.litres > 0 ? p.litres : '';
  $id('e-prixL').value = p.prixL > 0 ? p.prixL : '';
  $id('e-station').value = p.station ?? '';
  $id('e-est-plein').checked = estUnPlein(p);
  $id('btn-repasser-p1').hidden = p.kmTotal === null;
  $id('btn-repasser-p1').addEventListener('click', (e) => Encre.occupe(e.currentTarget, repasserPhase1));
  $id('btn-valider-edit').addEventListener('click', (e) => Encre.occupe(e.currentTarget, validerEdit));
}
async function repasserPhase1() {
  if (!editId) return;
  const p = data.find(x => x.id === editId); if (!p) return;
  await updatePlein(editId, { ...p, kmTotal: null, estimRestante: null });
  await fermerFeuille();
  await loadData(); toast('Repassé en phase 1');
}
async function validerEdit() {
  if (!editId) return;
  const id = editId;
  const val = (k) => $id(k).value;
  const date = val('e-date');
  if (!date) { toast('Renseigne la date.', true); return; }
  const plein = {
    date, type: val('e-type'),
    kmDepart: parseInt(val('e-km-depart')) || null,
    kmTotal: val('e-km-total') !== '' ? parseInt(val('e-km-total')) : null,
    estimPlein: val('e-estim-plein') !== '' ? parseFloat(val('e-estim-plein')) : null,
    estimRestante: val('e-estim-restante') !== '' ? parseFloat(val('e-estim-restante')) : null,
    // Un autre nom : ce n'est plus forcément la même station officielle.
    station_id: val('e-station').trim() === (data.find(x => x.id === id)?.station || '') ? data.find(x => x.id === id).station_id : null,
    total: parseFloat(val('e-total')) || 0, litres: parseFloat(val('e-litres')) || 0,
    prixL: parseFloat(val('e-prixL')) || 0, station: val('e-station').trim(),
    estPlein: $id('e-est-plein').checked ? 1 : 0,
  };
  if (plein.kmTotal !== null && plein.kmTotal <= (plein.kmDepart || 0)) { toast('Le km total doit dépasser le km de départ.', true); return; }
  await updatePlein(id, plein);
  await fermerFeuille();
  await loadData(); toast('Plein modifié');
}

// ---- SUPPRIMER ----
async function supprimerPlein(id) {
  const p = data.find(x => x.id === id); if (!p) return;
  const ok = await Encre.confirmer(`Le plein du ${fd(p.date)} sera supprimé.`, { ok: 'Supprimer', danger: true, titre: 'Supprimer ce plein ?' });
  if (!ok) return;
  await deletePlein(id);
  const ligne = document.querySelector(`[data-plein="${id}"]`);
  if (window.Anim && ligne) await Anim.retirer(ligne);
  await loadData();
  // « Annuler » pendant 5 secondes : on le recrée tel quel.
  Encre.toast('Plein supprimé', { annuler: async () => { await addPlein({ ...p }); await loadData(); } });
}
async function clearAll() {
  const v = vehicules.find(x => x.id === currentVehicleId);
  const ok = await Encre.confirmer(`Tous les pleins de « ${v ? v.nom : 'ce véhicule'} » seront effacés. Une copie de la base est gardée sur le serveur avant.`,
    { ok: 'Tout effacer', danger: true, titre: "Effacer l'historique ?" });
  if (!ok) return;
  await deleteAllPleins(currentVehicleId); await loadData(); toast('Historique effacé');
}

// ---- MINI STATS ----
function updateMiniStats() {
  const dep = data.reduce((s, p) => s + p.total, 0);
  $id('h-total').textContent = euros(dep);
}

// ---- STATS ----
function populateYearFilter() {
  const sel = $id('stats-year');
  const annees = [...new Set(data.map(p => p.date.slice(0, 4)))].sort().reverse();
  const prev = sel.value;
  sel.innerHTML = '<option value="all">Toutes les années</option>' + annees.map(a => `<option value="${a}">${a}</option>`).join('');
  if (prev && [...sel.options].some(o => o.value === prev)) sel.value = prev;
}
function renderStats() {
  populateYearFilter();
  const annee = $id('stats-year').value;
  const fdata = (annee && annee !== 'all') ? data.filter(p => p.date.slice(0, 4) === annee) : data;
  const complets = fdata.filter(p => p.kmTotal !== null);
  const dep = fdata.reduce((s, p) => s + p.total, 0);
  const totL = fdata.filter(p => p.litres > 0).reduce((s, p) => s + p.litres, 0);
  const avecP = fdata.filter(p => p.prixL > 0); const pMoy = avecP.length ? avecP.reduce((s, p) => s + p.prixL, 0) / avecP.length : 0;
  const kmTot = complets.filter(p => kmParcourus(p) != null).reduce((s, p) => s + kmParcourus(p), 0);
  $id('st-total').textContent = nf(dep, 2);
  $id('st-litres').textContent = totL > 0 ? nf(totL, 1) : '—';
  $id('st-prixmoy').textContent = pMoy > 0 ? nf(pMoy, 3) : '—';
  $id('st-km').textContent = kmTot > 0 ? nf(kmTot) : '—';
  const moy = moyennes(fdata);
  $id('st-conso').textContent = moy.conso ? nf(moy.conso, 1) : '—';
  $id('st-cout').textContent = moy.cout ? nf(moy.cout, 2) : '—';
  $id('st-jours').textContent = joursMoyen(fdata.filter(estUnPlein)) || '—';
  const proj = coutAnnuelProjecte(fdata);
  $id('st-proj').textContent = proj ? nf(proj) : '—';
  const nbMois = moisSpan(fdata);
  $id('st-dep-mois').textContent = nbMois ? nf(dep / nbMois, 2) : '—';
  $id('st-km-mois').textContent = (nbMois && kmTot > 0) ? nf(Math.round(kmTot / nbMois)) : '—';
  // Par plein : les ajouts ne comptent pas dans les moyennes.
  const pleins = fdata.filter(estUnPlein), avecKm = complets.filter(p => kmParcourus(p) != null && estUnPlein(p));
  $id('s-prixL').textContent = avecP.length ? nf(avecP[avecP.length - 1].prixL, 3) : '—';
  $id('s-km-moy').textContent = avecKm.length ? nf(avecKm.reduce((s, p) => s + kmParcourus(p), 0) / avecKm.length) : '—';
  $id('s-dep-moy').textContent = pleins.length ? nf(pleins.reduce((s, p) => s + p.total, 0) / pleins.length, 2) : '—';
  const precVals = complets.map(precision).filter(v => v && v > 0 && v < 3);
  $id('s-prec').textContent = precVals.length ? Math.round(precVals.reduce((a, b) => a + b, 0) / precVals.length * 100) + ' %' : '—';
  renderChartDepense(fdata); renderChartPrix(fdata); renderChartKm(complets); renderChartConso(fdata); renderChartMensuel(fdata);
}

// ---- ACTIONS (délégation) ----
function brancherActions() {
  document.addEventListener('click', (e) => {
    const t = e.target.closest('[data-action], [data-phase2], [data-edit-plein], [data-suppr-plein], [data-anomalie-vue], .fl-plein > summary');
    if (!t) return;
    if (t.dataset.action === 'nouveau-plein') { e.preventDefault(); Encre.Couches.fermerTout().then(openSaisie); }
    else if (t.dataset.anomalieVue) { memoire.ecrire('anomalie_vue', Number(t.dataset.anomalieVue)); renderAnomalie(); }
    else if (t.localName === 'summary') remplirDetail(t.parentElement);
    else if (t.dataset.phase2) ouvrirPhase2(Number(t.dataset.phase2));
    else if (t.dataset.editPlein) ouvrirEdit(Number(t.dataset.editPlein));
    else if (t.dataset.supprPlein) supprimerPlein(Number(t.dataset.supprPlein));
  });
  $id('btn-tout-effacer').addEventListener('click', clearAll);
  $id('stats-year').addEventListener('change', renderStats);
  $id('btn-annee').addEventListener('click', ouvrirAnnee);
  $id('vehicule-select').addEventListener('change', (e) => switchVehicle(e.target.value));
  document.addEventListener('visibilitychange', relireAuRetour);
  // Les graphiques et la carte reprennent les couleurs du thème quand il change.
  document.addEventListener('encre:apparence', () => {
    if (pageCourante() === 'stats') renderStats();
    if (pageCourante() === 'precision') renderPrecision(data);
    colorierCarte();
  });
  matchMedia('(prefers-color-scheme: light)').addEventListener('change', () => setTimeout(() => document.dispatchEvent(new CustomEvent('encre:apparence')), 50));
}

// ---- DÉMARRAGE ----
/* Les données de départ sont dans la page (CONTEXTE.depart) : l'écran s'affiche complet, sans rien demander. */
function initApp() {
  const { vehicules: liste, types, favoris, pleins, rappels: rappelsDepart } = CONTEXTE.depart;
  poserVehicules(liste);
  entretienTypes = types;
  stationsFavoris = favoris;
  poserPleins(pleins.filter(p => p.vehicule_id === currentVehicleId));
  rappels = rappelsDepart;
  chargeLe = Date.now();
  brancherActions();
  brancherStations();
  brancherEntretien();
  brancherRappels();
  brancherEnvois();
  renderVehiculeSelect();
  addEventListener('hashchange', changementAdresse);
  corrigerAdresse();
  renderHistorique();
  updateMiniStats();
  updateBadge();
  renderRappels();
  montrerPage();
  envoyerAttente();
}
document.addEventListener('DOMContentLoaded', initApp);
