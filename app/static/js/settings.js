/* FuelLog : véhicules, types d'entretien et page Réglages. */
let vehicules = [];
let currentVehicleId = null;
let entretienTypes = [];
let editVehiculeId = null;

function lireVehiculeMemo() { try { return parseInt(localStorage.getItem('fuellog_vehicule')) || null; } catch (e) { return null; } }
function memoVehicule(id) { try { if (id) localStorage.setItem('fuellog_vehicule', id); else localStorage.removeItem('fuellog_vehicule'); } catch (e) { /* stockage indisponible */ } }
currentVehicleId = lireVehiculeMemo();

// ---- VÉHICULES ----
async function loadVehicules() {
  vehicules = await getVehicules();
  if (!currentVehicleId || !vehicules.some(v => v.id === currentVehicleId)) {
    currentVehicleId = vehicules.length ? vehicules[0].id : null;
    memoVehicule(currentVehicleId);
  }
  renderVehiculeSelect();
  renderVehicules();
}

function renderVehiculeSelect() {
  const sel = $id('vehicule-select');
  if (!sel) return;
  sel.innerHTML = vehicules.map(v => `<option value="${v.id}"${v.id === currentVehicleId ? ' selected' : ''}>${escapeHtml(v.nom)}</option>`).join('');
}

async function switchVehicle(id) {
  currentVehicleId = parseInt(id);
  memoVehicule(currentVehicleId);
  renderVehicules();
  await loadData();
  if (pageCourante() === 'entretien') initEntretien();
  toast('Véhicule : ' + (vehicules.find(v => v.id === currentVehicleId)?.nom || ''));
}

function renderVehicules() {
  const vl = $id('param-vehicules');
  if (!vl) return;
  if (!vehicules.length) { vl.innerHTML = `<div class="vide">${ic('car')}<b>Aucun véhicule</b><span>Ajoute ta première voiture.</span></div>`; return; }
  vl.innerHTML = vehicules.map(v => {
    const sub = [[v.marque, v.modele].filter(Boolean).join(' '), v.immatriculation, v.annee].filter(Boolean).join(' · ');
    return `<div class="li">
      <span class="li-ic${v.id === currentVehicleId ? ' acc' : ''}">${ic('car')}</span>
      <span class="tx">${escapeHtml(v.nom)}${v.id === currentVehicleId ? ' <span class="fl-tag acc">affiché</span>' : ''}<small>${escapeHtml(sub || 'Aucun détail')}</small></span>
      <button type="button" class="btn ico gh" data-modif-vehicule="${v.id}" aria-label="Modifier ${escapeHtml(v.nom)}">${ic('edit', 's18')}</button>
      <button type="button" class="btn ico gh dn" data-suppr-vehicule="${v.id}" aria-label="Supprimer ${escapeHtml(v.nom)}">${ic('trash', 's18')}</button>
    </div>`;
  }).join('');
}

function ouvrirVehicule(id) {
  const v = id ? vehicules.find(x => x.id === id) : null;
  editVehiculeId = v ? v.id : null;
  ouvrirFeuille('tpl-vehicule', v ? 'Modifier le véhicule' : 'Nouveau véhicule', { surFermer: () => { editVehiculeId = null; } });
  if (v) {
    $id('veh-nom').value = v.nom || '';
    $id('veh-marque').value = v.marque || '';
    $id('veh-modele').value = v.modele || '';
    $id('veh-immat').value = v.immatriculation || '';
    $id('veh-annee').value = v.annee || '';
  }
  $id('btn-valider-vehicule').addEventListener('click', (e) => Encre.occupe(e.currentTarget, validerVehicule));
}

async function validerVehicule() {
  const nom = $id('veh-nom').value.trim();
  if (!nom) { toast('Donne un nom au véhicule.', true); return; }
  const v = {
    nom,
    marque: $id('veh-marque').value.trim(),
    modele: $id('veh-modele').value.trim(),
    immatriculation: $id('veh-immat').value.trim(),
    annee: parseInt($id('veh-annee').value) || null,
  };
  if (editVehiculeId) {
    const r = await updateVehicule(editVehiculeId, v);
    if (r && r.error) { toast(r.error, true); return; }
  } else {
    const r = await addVehicule(v);
    if (r && r.error) { toast(r.error, true); return; }
    currentVehicleId = r.id;
    memoVehicule(currentVehicleId);
  }
  await fermerFeuille();
  await loadVehicules();
  await loadData();
  toast('Véhicule enregistré');
}

async function supprimerVehicule(id) {
  if (vehicules.length <= 1) { toast('Tu dois garder au moins un véhicule.', true); return; }
  const v = vehicules.find(x => x.id === id);
  const ok = await Encre.confirmer(`Ses pleins et ses entretiens seront rattachés à un autre véhicule : rien n'est perdu.`,
    { titre: `Supprimer « ${v ? v.nom : ''} » ?`, ok: 'Supprimer', danger: true });
  if (!ok) return;
  const r = await deleteVehicule(id);
  if (r && r.error) { toast(r.error, true); return; }
  if (currentVehicleId === id) { currentVehicleId = null; memoVehicule(null); }
  await loadVehicules();
  await loadData();
  toast('Véhicule supprimé');
}

// ---- TYPES D'ENTRETIEN ----
async function loadTypes() {
  entretienTypes = await getTypes();
  renderTypes();
  return entretienTypes;
}

function renderTypes() {
  const tl = $id('param-types');
  if (!tl) return;
  tl.innerHTML = entretienTypes.map(t => `<span class="chip on fl-type">${escapeHtml(t.nom)}<button type="button" data-suppr-type="${t.id}" aria-label="Retirer ${escapeHtml(t.nom)}">${ic('x', 's16')}</button></span>`).join('')
    || '<span class="muted">Aucun type. Ajoute-en un.</span>';
}

async function ajouterType(e) {
  e.preventDefault();
  const input = $id('param-type-input');
  const nom = input.value.trim();
  if (!nom) return;
  const r = await addType(nom);
  if (r && r.error) { toast(r.error, true); return; }
  input.value = '';
  await loadTypes();
  toast('Type ajouté');
}

async function supprimerType(id) {
  const t = entretienTypes.find(x => x.id === id);
  await deleteType(id);
  await loadTypes();
  if (t) Encre.toast(`« ${t.nom} » retiré`, { annuler: async () => { await addType(t.nom); await loadTypes(); } });
}

// ---- DONNÉES ----
function exporterCSV(type) {
  const q = currentVehicleId ? '?vehicule=' + currentVehicleId : '';
  location.href = `/api/donnees/csv/${type}${q}`;
  toast('Téléchargement du fichier CSV…');
}

function exporterBackup() {
  location.href = '/api/donnees/backup';
  toast('Téléchargement de la sauvegarde…');
}

async function declencherImport() {
  const ok = await Encre.confirmer('Toutes tes données actuelles (véhicules, pleins, entretiens, favoris) seront remplacées par celles du fichier.',
    { titre: 'Restaurer une sauvegarde ?', ok: 'Choisir le fichier', danger: true });
  if (ok) $id('import-file-input').click();
}

async function importerBackup(input) {
  const file = input.files[0];
  input.value = '';
  if (!file) return;
  toast('Lecture du fichier…');
  let obj;
  try { obj = JSON.parse(await file.text()); } catch (e) { toast('Ce fichier n’est pas une sauvegarde FuelLog lisible.', true); return; }
  const r = await importBackup(obj);
  if (r && r.error) { toast(r.error, true); return; }
  currentVehicleId = null; memoVehicule(null);
  await loadVehicules();
  await loadTypes();
  await loadData();
  toast(`Restauré : ${r.vehicules} véhicule(s), ${r.pleins} plein(s)`);
}

// ---- MISE À JOUR (admin) ----
async function mettreAJour() {
  const ok = await Encre.confirmer("FuelLog va récupérer la dernière version puis redémarrer. La page se recharge toute seule après 30 secondes environ.",
    { titre: 'Mettre à jour FuelLog ?', ok: 'Mettre à jour' });
  if (!ok) return;
  const log = $id('maj-log');
  const r = await apiCall('POST', '/api/maj');
  const bloc = (titre, x) => x ? `$ ${titre} (code ${x.code})\n${(x.out || '') + (x.err || '')}`.trim() : '';
  log.hidden = false;
  log.textContent = [bloc('git fetch', r.fetch), bloc('git reset', r.reset), bloc('pip install', r.pip)].filter(Boolean).join('\n\n') || (r.error || '');
  if (!r.ok) { toast(r.error || 'La mise à jour a échoué : regarde le journal.', true); return; }
  toast(r.reloaded ? 'Mise à jour faite : rechargement dans 30 secondes' : 'Mise à jour faite : redémarre le service pour la prendre en compte');
  if (r.reloaded) setTimeout(() => location.reload(), 30000);
}

// ---- PAGE RÉGLAGES (#reglages ou #reglages/<panneau>) ----
function montrerReglage() {
  const reg = $id('reglages');
  if (!reg) return;
  const panneaux = [...reg.querySelectorAll('.reg-panneau')].map(s => s.dataset.panneau);
  const sous = decodeURIComponent(location.hash.slice(1)).split('/')[1] || '';
  const choisi = panneaux.includes(sous) ? sous : null;
  reg.classList.toggle('detail', !!choisi);
  const montre = choisi || panneaux[0];
  reg.querySelectorAll('.reg-panneau').forEach(s => { s.hidden = s.dataset.panneau !== montre; });
  reg.querySelectorAll('[data-reg]').forEach(a => a.classList.toggle('on', a.dataset.reg === montre));
  if (choisi) scrollTo({ top: 0 });
}

function brancherReglages() {
  const reg = $id('reglages');
  // Carburant proposé à la saisie : enregistré dès qu'on le touche.
  $id('reg-carburant').addEventListener('click', async (e) => {
    const b = e.target.closest('button[data-v]');
    if (!b || b.classList.contains('on')) return;
    const avant = reg.querySelector('#reg-carburant .on');
    reg.querySelectorAll('#reg-carburant button').forEach(x => x.classList.toggle('on', x === b));
    const r = await saveReglages({ carburant: b.dataset.v });
    if (r && r.error) {
      reg.querySelectorAll('#reg-carburant button').forEach(x => x.classList.toggle('on', x === avant));
      toast(r.error, true); return;
    }
    CONTEXTE.carburant = b.dataset.v;
    toast('Carburant proposé : ' + b.dataset.v);
  });

  $id('btn-nouveau-vehicule').addEventListener('click', () => ouvrirVehicule(null));
  $id('param-vehicules').addEventListener('click', (e) => {
    const m = e.target.closest('[data-modif-vehicule]');
    const s = e.target.closest('[data-suppr-vehicule]');
    if (m) ouvrirVehicule(Number(m.dataset.modifVehicule));
    if (s) supprimerVehicule(Number(s.dataset.supprVehicule));
  });

  $id('form-type').addEventListener('submit', ajouterType);
  $id('param-types').addEventListener('click', (e) => {
    const s = e.target.closest('[data-suppr-type]');
    if (s) supprimerType(Number(s.dataset.supprType));
  });

  reg.querySelectorAll('[data-export-csv]').forEach(b => b.addEventListener('click', () => exporterCSV(b.dataset.exportCsv)));
  $id('btn-backup').addEventListener('click', exporterBackup);
  $id('btn-restaurer').addEventListener('click', declencherImport);
  $id('import-file-input').addEventListener('change', (e) => importerBackup(e.target));

  const maj = $id('maj-btn');
  if (maj) maj.addEventListener('click', () => Encre.occupe(maj, mettreAJour));

  // Retour à la liste sur téléphone.
  reg.querySelector('.reg-retour').addEventListener('click', (e) => { e.preventDefault(); location.hash = '#reglages'; });

  // Installation sur l'écran d'accueil (Android / Chrome).
  let invite = null;
  const bouton = $id('installer-pwa');
  addEventListener('beforeinstallprompt', (e) => { e.preventDefault(); invite = e; bouton.hidden = false; });
  bouton.addEventListener('click', async () => { if (!invite) return; invite.prompt(); await invite.userChoice; invite = null; bouton.hidden = true; });
}
