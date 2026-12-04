let data = [];
let openId = null, editId = null;
const CONTEXTE = JSON.parse(document.getElementById('fl-contexte').textContent);

// ---- UTILITAIRES ----
function fd(d) { const [y, m, j] = d.split('-'); return `${j}/${m}/${y}`; }
function labelType(t) { return t === 'SP95' ? 'SP95/E10' : t; }
function kmParcourus(p) { return (p.kmTotal != null && p.kmDepart != null) ? p.kmTotal - p.kmDepart : null; }
function estUnPlein(p) { return p.estPlein !== 0; }
function precision(p) {
  if (p.kmTotal == null || p.estimRestante == null || !p.estimPlein || !p.kmDepart) return null;
  const k = kmParcourus(p); if (!k || k <= 0) return null;
  return (k + p.estimRestante) / p.estimPlein;
}
// Précision : 95 % et plus = fiable, 85 % et plus = correct, en dessous = à surveiller.
function precClass(pct) { return pct >= 95 ? 'ok' : pct >= 85 ? 'moyen' : 'bas'; }
// Conso / coût au 100 : uniquement pour un vrai plein (un ajout partiel fausserait le calcul)
function conso(p) { if (!estUnPlein(p)) return null; if (!p.litres || p.litres <= 0) return null; const km = kmParcourus(p); if (!km || km <= 0) return null; return (p.litres / km) * 100; }
function coutKm(p) { if (!estUnPlein(p)) return null; const km = kmParcourus(p); if (!km || km <= 0 || !p.total) return null; return (p.total / km) * 100; }
// Autonomie réelle observée du plein : distance parcourue + ce que l'ODB annonçait comme restant
function autonomieReelle(p) { const k = kmParcourus(p); if (k == null || k <= 0 || p.estimRestante == null) return null; return k + p.estimRestante; }
function litresPlein(p) { if (p.litres > 0) return p.litres; if (p.total > 0 && p.prixL > 0) return p.total / p.prixL; return null; }
function consoMoyenne() { const vals = data.filter(p => p.kmTotal !== null).map(p => conso(p)).filter(v => v != null); return vals.length ? vals.reduce((a, b) => a + b, 0) / vals.length : null; }
function autonomie(p) { const l = litresPlein(p); const cm = consoMoyenne(); if (!l || !cm) return null; return l / cm * 100; }
function joursMoyen(arr) { if (arr.length < 2) return null; const sorted = [...arr].sort((a, b) => new Date(a.date) - new Date(b.date)); let total = 0, n = 0; for (let i = 1; i < sorted.length; i++) { const d = (new Date(sorted[i].date) - new Date(sorted[i - 1].date)) / 86400000; if (d > 0) { total += d; n++; } } return n > 0 ? Math.round(total / n) : null; }
function coutAnnuelProjecte(arr) { if (arr.length < 2) return null; const sorted = [...arr].sort((a, b) => new Date(a.date) - new Date(b.date)); const nbJours = (new Date(sorted[sorted.length - 1].date) - new Date(sorted[0].date)) / 86400000; if (nbJours < 14) return null; const dep = arr.reduce((s, p) => s + p.total, 0); return Math.round(dep / nbJours * 365); }
// Nombre de mois couverts par les données (du 1er au dernier plein, inclus).
function moisSpan(arr) { if (!arr || !arr.length) return 0; const ds = arr.map(p => new Date(p.date)).filter(d => !isNaN(d)); if (!ds.length) return 0; const min = new Date(Math.min(...ds)), max = new Date(Math.max(...ds)); return (max.getFullYear() - min.getFullYear()) * 12 + (max.getMonth() - min.getMonth()) + 1; }
const nf = (n, d = 0) => Number(n).toLocaleString('fr-FR', { minimumFractionDigits: d, maximumFractionDigits: d });
const euros = (n) => nf(n, 2) + ' €';

// ---- NAVIGATION (#page ou #reglages/panneau) ----
const PAGES = ['historique', 'stats', 'stations', 'entretien', 'estimation', 'precision', 'reglages'];
function pageCourante() { const p = decodeURIComponent(location.hash.slice(1)).split('/')[0]; return PAGES.includes(p) ? p : 'historique'; }
function montrerPage() {
  const page = pageCourante();
  document.querySelectorAll('.page').forEach(s => s.classList.toggle('on', s.dataset.page === page));
  $id('fl-veh').hidden = page === 'reglages';
  Encre.nav.marquer(page);
  if (page === 'stats') renderStats();
  if (page === 'estimation') initEstimation();
  if (page === 'precision') renderPrecision(data);
  if (page === 'stations') initStations();
  if (page === 'entretien') initEntretien();
  if (page === 'reglages') montrerReglage();
}
function changementAdresse() {
  const avant = document.querySelector('.page.on');
  montrerPage();
  if (!avant || avant.dataset.page !== pageCourante()) scrollTo({ top: 0 });
}

// ---- DONNÉES ----
async function loadData() {
  data = await getPleins(currentVehicleId);
  refreshAll();
}

function refreshAll() {
  renderHistorique();
  updateMiniStats();
  updateBadge();
  const page = pageCourante();
  if (page === 'stats') renderStats();
  if (page === 'precision') renderPrecision(data);
  if (page === 'estimation') initEstimation();
}

// ---- HISTORIQUE (page d'accueil) ----
function tagCarbu(type) { return `<span class="fl-tag t-${escapeHtml(type)}">${escapeHtml(labelType(type))}</span>`; }

function renderHistorique() {
  // Bandeau phase 1 : toute entrée en attente de phase 2 (plein OU ajout)
  const enAttente = data.filter(p => p.kmTotal === null);
  const banner = $id('phase1-banner');
  if (enAttente.length) {
    const p = enAttente[enAttente.length - 1];
    banner.hidden = false;
    $id('phase1-date').textContent = fd(p.date);
    $id('phase1-type').className = 'fl-tag t-' + p.type;
    $id('phase1-type').textContent = labelType(p.type);
    const estP = estUnPlein(p);
    $id('phase1-ajout').hidden = estP;
    $id('phase1-sub').textContent = (estP ? 'Plein' : 'Ajout') + ' en attente : la phase 2 est à compléter au prochain plein';
    $id('phase1-km').textContent = p.kmDepart ? nf(p.kmDepart) + ' km' : '—';
    $id('phase1-odb').textContent = p.estimPlein ? p.estimPlein + ' km' : '—';
    $id('phase1-total').textContent = p.total ? euros(p.total) : '—';
    $id('phase1-station').textContent = p.station || '—';
    $id('btn-phase1-p2').onclick = () => ouvrirPhase2(p.id);
    $id('btn-phase1-edit').onclick = () => ouvrirEdit(p.id);
  } else {
    banner.hidden = true;
  }

  // Entrées complètes (plein ou ajout), de la plus récente à la plus ancienne
  const complets = [...data.filter(p => p.kmTotal !== null)].reverse();
  const liste = $id('histo-rows');
  $id('btn-tout-effacer').hidden = !data.length;
  if (!complets.length) {
    liste.classList.remove('liste-r');
    liste.innerHTML = `<div class="vide">${ic('fuel')}<b>Aucun plein complet pour l'instant</b><span>Enregistre un plein, puis complète sa phase 2 au plein suivant.</span><button type="button" class="btn sm pri" data-action="nouveau-plein">${ic('plus', 's16')}Nouveau plein</button></div>`;
    return;
  }
  liste.classList.add('liste-r');
  liste.innerHTML = complets.map(p => {
    const km = kmParcourus(p);
    const pr = precision(p);
    const pct = pr ? Math.round(pr * 100) : null;
    const c = conso(p), ck = coutKm(p), au = autonomie(p), ar = autonomieReelle(p);
    const ligne = (k, v) => `<div><span class="lbl-mono">${k}</span><b>${v}</b></div>`;
    return `<details class="fl-plein">
      <summary class="li">
        <span class="tx"><span class="fl-plein-t">${fd(p.date)} ${tagCarbu(p.type)}${!estUnPlein(p) ? '<span class="fl-tag ajout">Ajout</span>' : ''}</span>
          <small>${km ? nf(km) + ' km' : '—'}${pct !== null ? ` · <span class="fl-prec ${precClass(pct)}">${pct} %</span>` : ''}${p.station ? ' · ' + escapeHtml(p.station) : ''}</small></span>
        <span class="v">${p.total ? euros(p.total) : '—'}</span>${ic('chevd', 's18 muted fl-chev')}
      </summary>
      <div class="fl-detail">
        <div class="fl-grille">
          ${ligne('Km de départ', p.kmDepart ? nf(p.kmDepart) : '—')}
          ${ligne('Km total', p.kmTotal ? nf(p.kmTotal) : '—')}
          ${ligne('Km parcourus', km ? nf(km) + ' km' : '—')}
          ${ligne('ODB annoncé', p.estimPlein ? p.estimPlein + ' km' : '—')}
          ${ligne('ODB restant', p.estimRestante != null ? p.estimRestante + ' km' : '—')}
          ${ligne('Précision ODB', pct !== null ? `<span class="fl-prec ${precClass(pct)}">${pct} %</span>` : '—')}
          ${ligne('Litres', p.litres > 0 ? nf(p.litres, 2) + ' L' : '—')}
          ${ligne('Prix au litre', p.prixL > 0 ? nf(p.prixL, 3) + ' €' : '—')}
          ${ligne('Consommation', c !== null ? nf(c, 1) + ' L/100' : '—')}
          ${ligne('Coût aux 100 km', ck !== null ? euros(ck) : '—')}
          ${ligne('Autonomie estimée', au !== null ? nf(Math.round(au)) + ' km' : '—')}
          ${ligne('Autonomie réelle', ar !== null ? nf(ar) + ' km' : '—')}
        </div>
        <div class="ligne">
          <button type="button" class="btn sm" data-edit-plein="${p.id}">${ic('edit', 's16')}Modifier</button>
          <button type="button" class="btn sm gh dn" data-suppr-plein="${p.id}">${ic('trash', 's16')}Supprimer</button>
        </div>
      </div>
    </details>`;
  }).join('');
}

// ---- PASTILLE « EN ATTENTE » ----
function updateBadge() {
  const n = data.filter(p => p.kmTotal === null).length;
  const pastille = $id('tab-attente');
  pastille.hidden = !n; pastille.textContent = n;
  document.querySelectorAll('.fl-n-attente').forEach(el => { el.hidden = !n; el.textContent = n; });
}

// ---- KM AUTO ----
function dernierKm() { const last = data.length ? data[data.length - 1] : null; return last ? (last.kmTotal ?? last.kmDepart) : null; }
function refreshKmNotice() {
  const notice = $id('km-notice'); if (!notice) return;
  const km = dernierKm();
  if (km) { notice.hidden = false; $id('km-notice-val').textContent = nf(km); $id('km-manual').hidden = true; }
  else { notice.hidden = true; $id('km-manual').hidden = false; }
}

// ---- NOUVEAU PLEIN ----
function openSaisie() {
  ouvrirFeuille('tpl-saisie', 'Nouveau plein');
  $id('f-date').value = new Date().toISOString().split('T')[0];
  const carb = CONTEXTE.carburant === 'E10' || CONTEXTE.carburant === 'SP95' ? 'SP95' : CONTEXTE.carburant;
  if ([...$id('f-type').options].some(o => o.value === carb)) $id('f-type').value = carb;
  refreshKmNotice();
  updateStationDropdown();
  $id('f-type').addEventListener('change', onFuelChange);
  $id('f-station-select').addEventListener('change', (e) => onStationSelect(e.target));
  $id('btn-prix-ok').addEventListener('click', confirmerPrix);
  $id('btn-prix-non').addEventListener('click', refuserPrix);
  $id('btn-enregistrer-plein').addEventListener('click', (e) => Encre.occupe(e.currentTarget, ajouterPhase1));
}

// ---- SÉLECTION STATION ----
// Carburant du plein → clés de prix à tenter (le formulaire groupe SP95/E10).
function fuelPriceKeys(fType) { return fType === 'SP95' ? ['E10', 'SP95'] : [fType]; }
function onStationSelect(sel) {
  const opt = sel.options[sel.selectedIndex];
  const manualField = $id('f-station-manual');
  const prixConfirm = $id('prix-confirm');
  if (sel.value === 'autre') { manualField.hidden = false; prixConfirm.hidden = true; $id('f-station-manual-input').focus(); return; }
  manualField.hidden = true;
  let prix = null;
  if (sel.value && opt.dataset.prix) {
    let map = {};
    try { map = JSON.parse(opt.dataset.prix); } catch (e) { map = {}; }
    if (typeof map === 'number') { prix = map; }
    else if (map && typeof map === 'object') {
      for (const k of fuelPriceKeys($id('f-type').value)) { if (map[k] > 0) { prix = map[k]; break; } }
      if (prix === null) { const first = Object.values(map).find(v => v > 0); if (first) prix = first; }
    }
  }
  if (prix) {
    $id('f-prixL').value = Number(prix).toFixed(3);
    $id('prix-confirm-val').textContent = nf(prix, 3) + ' €/L';
    $id('prix-confirm-val').dataset.v = prix;
    $id('prix-confirm-maj').textContent = 'Prix de la station · ' + (opt.dataset.maj || 'date inconnue');
    prixConfirm.hidden = false;
  } else { prixConfirm.hidden = true; }
}
function onFuelChange() {
  const sel = $id('f-station-select');
  if (sel && sel.value && sel.value !== 'autre') onStationSelect(sel);
}
function confirmerPrix() {
  const val = parseFloat($id('prix-confirm-val').dataset.v);
  $id('f-prixL').value = val.toFixed(3);
  $id('prix-confirm').hidden = true;
  toast('Prix appliqué : ' + nf(val, 3) + ' €/L');
}
function refuserPrix() {
  $id('prix-confirm').hidden = true;
  $id('f-prixL').value = '';
  $id('f-prixL').focus();
}

// ---- PHASE 1 ----
async function ajouterPhase1() {
  const date = $id('f-date').value;
  const type = $id('f-type').value;
  const estim = parseFloat($id('f-estim').value) || null;
  const total = parseFloat($id('f-total').value) || 0;
  const litres = parseFloat($id('f-litres').value) || 0;
  const prixL = parseFloat($id('f-prixL').value) || 0;
  if (!date) { toast('Renseigne la date.', true); return; }
  const sel = $id('f-station-select');
  let station = '';
  if (sel.value === 'autre') station = $id('f-station-manual-input').value.trim();
  else if (sel.value) station = sel.options[sel.selectedIndex].dataset.nom || '';
  let kmDepart = dernierKm();
  if (kmDepart === null) {
    kmDepart = parseInt($id('f-km-depart').value);
    if (isNaN(kmDepart)) { toast('Renseigne le kilométrage de départ.', true); return; }
  }
  const estPlein = $id('f-est-plein').checked ? 1 : 0;
  const r = await addPlein({ date, type, kmDepart, kmTotal: null, estimPlein: estim, estimRestante: null, total, litres, prixL, station, vehicule_id: currentVehicleId, estPlein });
  if (r && r.error) { toast(r.error, true); return; }
  await fermerFeuille();
  await loadData();
  toast(estPlein ? 'Plein enregistré : phase 2 au prochain plein' : 'Ajout enregistré');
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
  await completePhase2(id, kmTotal, estimRestante);
  await fermerFeuille();
  await loadData();
  toast('Phase 2 complétée');
}

// ---- MODIFIER ----
function ouvrirEdit(id) {
  const p = data.find(x => x.id === id); if (!p) return;
  editId = id;
  ouvrirFeuille('tpl-edit', 'Modifier ce plein', { surFermer: () => { editId = null; } });
  $id('e-date').value = p.date;
  $id('e-type').value = p.type;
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
    total: parseFloat(val('e-total')) || 0, litres: parseFloat(val('e-litres')) || 0,
    prixL: parseFloat(val('e-prixL')) || 0, station: val('e-station').trim(),
    estPlein: $id('e-est-plein').checked ? 1 : 0,
  };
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
  await loadData();
  // « Annuler » pendant 5 secondes : on le recrée tel quel.
  Encre.toast('Plein supprimé', { annuler: async () => { await addPlein({ ...p }); await loadData(); } });
}
async function clearAll() {
  const v = vehicules.find(x => x.id === currentVehicleId);
  const ok = await Encre.confirmer(`Tous les pleins de « ${v ? v.nom : 'ce véhicule'} » seront effacés. Pense à télécharger une sauvegarde avant (Réglages → Mes données).`,
    { ok: 'Tout effacer', danger: true, titre: "Effacer l'historique ?" });
  if (!ok) return;
  await deleteAllPleins(currentVehicleId); await loadData(); toast('Historique effacé');
}

// ---- MINI STATS ----
function updateMiniStats() {
  const dep = data.reduce((s, p) => s + p.total, 0);
  $id('h-total').textContent = euros(dep);
  const complets = data.filter(p => p.kmTotal !== null);
  const avecPrix = data.filter(p => p.prixL > 0);
  $id('s-prixL').textContent = avecPrix.length ? nf(avecPrix[avecPrix.length - 1].prixL, 3) : '—';
  // Moyennes « par plein » : on ne compte que les vrais pleins (pas les ajouts)
  const pleins = data.filter(estUnPlein);
  const avecKm = complets.filter(p => kmParcourus(p) != null && estUnPlein(p));
  $id('s-km-moy').textContent = avecKm.length ? nf(Math.round(avecKm.reduce((s, p) => s + kmParcourus(p), 0) / avecKm.length)) : '—';
  $id('s-dep-moy').textContent = pleins.length ? nf(pleins.reduce((s, p) => s + p.total, 0) / pleins.length, 2) : '—';
  const precVals = complets.map(p => precision(p)).filter(v => v && v > 0 && v < 3);
  $id('s-prec').textContent = precVals.length ? Math.round(precVals.reduce((a, b) => a + b, 0) / precVals.length * 100) + ' %' : '—';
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
  const consoVals = complets.filter(p => conso(p) !== null).map(p => conso(p));
  const coutVals = complets.filter(p => coutKm(p) !== null).map(p => coutKm(p));
  $id('st-conso').textContent = consoVals.length ? nf(consoVals.reduce((a, b) => a + b, 0) / consoVals.length, 1) : '—';
  $id('st-cout').textContent = coutVals.length ? nf(coutVals.reduce((a, b) => a + b, 0) / coutVals.length, 2) : '—';
  $id('st-jours').textContent = joursMoyen(fdata.filter(estUnPlein)) || '—';
  const proj = coutAnnuelProjecte(fdata);
  $id('st-proj').textContent = proj ? nf(proj) : '—';
  const nbMois = moisSpan(fdata);
  $id('st-dep-mois').textContent = nbMois ? nf(dep / nbMois, 2) : '—';
  $id('st-km-mois').textContent = (nbMois && kmTot > 0) ? nf(Math.round(kmTot / nbMois)) : '—';
  renderChartDepense(fdata); renderChartPrix(fdata); renderChartKm(complets); renderChartConso(complets); renderChartMensuel(fdata);
}

// ---- ACTIONS (délégation) ----
function brancherActions() {
  document.addEventListener('click', (e) => {
    const t = e.target.closest('[data-action], [data-edit-plein], [data-suppr-plein]');
    if (!t) return;
    if (t.dataset.action === 'nouveau-plein') { e.preventDefault(); Encre.Couches.fermerTout().then(openSaisie); }
    else if (t.dataset.editPlein) ouvrirEdit(Number(t.dataset.editPlein));
    else if (t.dataset.supprPlein) supprimerPlein(Number(t.dataset.supprPlein));
  });
  $id('btn-tout-effacer').addEventListener('click', clearAll);
  $id('stats-year').addEventListener('change', renderStats);
  $id('vehicule-select').addEventListener('change', (e) => switchVehicle(e.target.value));
  // Les graphiques et la carte reprennent les couleurs du thème quand il change.
  document.addEventListener('encre:apparence', () => {
    majFavicon();
    if (pageCourante() === 'stats') renderStats();
    if (pageCourante() === 'precision') renderPrecision(data);
    if (stationsMap && userLat != null) renderStationsMap(userLat, userLng);
  });
  matchMedia('(prefers-color-scheme: light)').addEventListener('change', () => setTimeout(() => document.dispatchEvent(new CustomEvent('encre:apparence')), 50));
}

function brancherRecherche() {
  Encre.recherche.raccourcis = [
    { titre: 'Nouveau plein', icone: 'plus', mots: 'ajouter essence carburant', action: openSaisie },
    { titre: 'Historique', sous: 'Pleins complets et en attente', icone: 'clock', href: '#historique' },
    { titre: 'Statistiques', sous: 'Dépenses, consommation, graphiques', icone: 'chart', mots: 'stats conso', href: '#stats' },
    { titre: 'Stations', sous: 'Prix autour de toi, favoris', icone: 'fuel', mots: 'prix carte', href: '#stations' },
    { titre: "Carnet d'entretien", sous: 'Interventions, factures, PDF', icone: 'wrench', mots: 'entretien garage', href: '#entretien' },
    { titre: 'Estimation de trajet', icone: 'calc', mots: 'trajet calcul', href: '#estimation' },
    { titre: 'Précision ODB', sous: "Fiabilité de l'ordinateur de bord", icone: 'target', mots: 'autonomie', href: '#precision' },
    { titre: 'Apparence', sous: 'Couleur, thème', icone: 'palette', mots: 'couleur theme sombre clair', href: '#reglages/apparence' },
    { titre: 'Mes véhicules', icone: 'car', mots: 'voiture', href: '#reglages/vehicules' },
    { titre: 'Mes données', sous: 'Export CSV, sauvegarde', icone: 'layers', mots: 'export csv sauvegarde restaurer', href: '#reglages/donnees' },
    { titre: 'Réglages', icone: 'gear', href: '#reglages' },
  ];
}

// ---- ICÔNE DE L'ONGLET : suit la couleur d'accent ----
function majFavicon() {
  const lien = document.querySelector('link[rel="icon"]');
  const logo = document.querySelector('.fl-logo');
  if (!lien || !logo) return;
  const acc = jeton('--accent'), fond = jeton('--bg');
  const copie = logo.cloneNode(true);
  copie.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
  copie.querySelector('.fl-logo-fond').setAttribute('fill', fond);
  copie.querySelectorAll('[fill="currentColor"]').forEach(el => el.setAttribute('fill', acc));
  copie.querySelectorAll('[stroke="currentColor"]').forEach(el => el.setAttribute('stroke', acc));
  copie.querySelector('.fl-logo-goutte').setAttribute('fill-opacity', '.6');
  lien.type = 'image/svg+xml';
  lien.href = 'data:image/svg+xml,' + encodeURIComponent(copie.outerHTML);
}

// ---- DÉMARRAGE ----
async function initApp() {
  brancherActions();
  brancherRecherche();
  brancherReglages();
  brancherStations();
  brancherEntretien();
  addEventListener('hashchange', changementAdresse);
  montrerPage();
  majFavicon();
  try {
    await loadVehicules();
    await loadTypes();
    try { await loadFavoris(); } catch (e) { /* les favoris ne sont pas indispensables */ }
    await loadData();
  } catch (e) {
    toast('Impossible de charger tes données. Vérifie ta connexion puis recharge la page.', true);
  }
}
document.addEventListener('DOMContentLoaded', initApp);
