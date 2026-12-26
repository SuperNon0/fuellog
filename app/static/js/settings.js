/* =========================================================================
   FuelLog : ses sections dans la page Paramètres commune.

   /parametres est dessinée par le hub (Apparence, Mon compte, Mes données,
   Claude, Mise à jour…). FuelLog y ajoute les siennes, déclarées dans
   panel/passerelle.py et dessinées ici avec Commun.section(id, dessiner) :
   saisie, vehicules, types, exports. Tout est propre à chaque compte et
   s'enregistre dès que ça change. Seul script de cette page avec api.js et
   vehicules.js : rien ici ne dépend des écrans (app.js…).
   ========================================================================= */
const bulleAide = (t, d) => `<button type="button" class="q" data-t="${escapeHtml(t)}" data-d="${escapeHtml(d)}" aria-label="Aide">?</button>`;

/* Remplit une section ; en cas de panne, une phrase à la place d'un écran vide. */
function sectionFuelLog(id, dessiner) {
  Commun.section(id, async (el) => {
    el.innerHTML = '<div class="sk ln"></div><div class="sk ln t"></div>';
    try { await dessiner(el); } catch (e) { el.innerHTML = `<p class="statut err">${escapeHtml(e.message)}</p>`; }
  });
}

// ---- SAISIE D'UN PLEIN ----
sectionFuelLog('saisie', async (el) => {
  el.innerHTML = `<div class="reg-sec"><div class="lbl-mono">Carburant proposé</div>
    <div class="seg fl-seg-carbu" role="group" aria-label="Carburant proposé">
      ${CONTEXTE.carburants.map(c => `<button type="button" data-v="${c}">${c}</button>`).join('')}
    </div></div>`;
  const allumer = (v) => el.querySelectorAll('[data-v]').forEach(b => {
    b.classList.toggle('on', b.dataset.v === v);
    b.setAttribute('aria-pressed', b.dataset.v === v);
  });
  allumer(CONTEXTE.carburant);
  el.addEventListener('click', async (e) => {
    const b = e.target.closest('[data-v]');
    if (!b || b.dataset.v === CONTEXTE.carburant) return;
    allumer(b.dataset.v);
    try {
      const r = await saveReglages({ carburant: b.dataset.v });
      if (r.error) throw new Error(r.error);
      CONTEXTE.carburant = b.dataset.v;
      toast('Enregistré');
    } catch (err) { allumer(CONTEXTE.carburant); toast(err.message, true); }
  });
});

// ---- MES VÉHICULES ----
let editVehiculeId = null;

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
  renderVehicules();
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
  renderVehicules();
  toast('Véhicule supprimé');
}

sectionFuelLog('vehicules', async (el) => {
  await loadVehicules();
  el.innerHTML = `<div class="liste-r" id="param-vehicules"></div>
    <div class="ligne fl-sous"><button type="button" class="btn pri" data-nouveau-vehicule>${ic('plus', 's18')}Ajouter un véhicule</button></div>`;
  renderVehicules();
  el.addEventListener('click', (e) => {
    const m = e.target.closest('[data-modif-vehicule]');
    const s = e.target.closest('[data-suppr-vehicule]');
    if (e.target.closest('[data-nouveau-vehicule]')) ouvrirVehicule(null);
    else if (m) ouvrirVehicule(Number(m.dataset.modifVehicule));
    else if (s) supprimerVehicule(Number(s.dataset.supprVehicule));
  });
});

// ---- TYPES D'ENTRETIEN ----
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
  renderTypes();
  toast('Type ajouté');
}

async function supprimerType(id) {
  const t = entretienTypes.find(x => x.id === id);
  await deleteType(id);
  await loadTypes();
  renderTypes();
  if (t) Encre.toast(`« ${t.nom} » retiré`, { annuler: async () => { await addType(t.nom); await loadTypes(); renderTypes(); } });
}

sectionFuelLog('types', async (el) => {
  await loadTypes();
  el.innerHTML = `<div class="chips fl-chips-l" id="param-types"></div>
    <form class="ligne fl-cherche fl-sous">
      <input class="input" type="text" id="param-type-input" placeholder="Ex. : Vidange, Distribution…" aria-label="Nouveau type d'entretien">
      <button type="submit" class="btn">${ic('plus', 's18')}Ajouter</button>
    </form>`;
  renderTypes();
  el.querySelector('form').addEventListener('submit', ajouterType);
  el.addEventListener('click', (e) => {
    const s = e.target.closest('[data-suppr-type]');
    if (s) supprimerType(Number(s.dataset.supprType));
  });
});

// ---- EXPORTS ----
/* Les admins ont « Mes données » pour tout remettre ; les autres personnes le font ici, dans leur compte. */
sectionFuelLog('exports', async (el) => {
  if (!vehicules.length) await loadVehicules();
  const ligne = (titre, aide, bouton) => `<div class="reg-l"><div class="tx"><b>${titre} ${bulleAide(titre, aide)}</b></div>${bouton}</div>`;
  const lien = (attribut) => `<a class="btn sm" download ${attribut}>${ic('download', 's16')}Télécharger</a>`;
  el.innerHTML = `<div class="reg-sec fl-exp-veh"><label class="lbl" for="exp-vehicule">Véhicule</label>
      <select class="select" id="exp-vehicule">${vehicules.map(v => `<option value="${v.id}"${v.id === currentVehicleId ? ' selected' : ''}>${escapeHtml(v.nom)}</option>`).join('')}</select></div>
    ${ligne('Pleins en CSV', 'Un tableau avec tous les pleins du véhicule choisi.', lien('data-csv="pleins"'))}
    ${ligne('Entretiens en CSV', 'Un tableau avec toutes les interventions du véhicule choisi.', lien('data-csv="entretiens"'))}
    ${ligne('Tout mon FuelLog', 'Un seul fichier avec tous tes véhicules, pleins, entretiens, favoris et factures.', lien('href="/api/donnees/backup"'))}
    ${CONTEXTE.admin ? '' : ligne('Restaurer', 'Remplace toutes tes données par celles d’un fichier « Tout mon FuelLog ». Un aperçu s’affiche avant.', `<button type="button" class="btn sm dn" data-restaurer>${ic('upload', 's16')}Choisir…</button>`)}`;
  const choix = $id('exp-vehicule');
  const viser = () => el.querySelectorAll('[data-csv]').forEach(a => {
    a.href = `/api/donnees/csv/${a.dataset.csv}?vehicule=${choix.value}`;
  });
  viser();
  choix.addEventListener('change', viser);
  const restaurer = el.querySelector('[data-restaurer]');
  if (restaurer) restaurer.addEventListener('click', choisirSauvegarde);
});

function choisirSauvegarde() {
  const entree = document.createElement('input');
  entree.type = 'file';
  entree.accept = 'application/json,.json';
  entree.addEventListener('change', () => restaurerSauvegarde(entree.files[0]));
  entree.click();
}

async function restaurerSauvegarde(fichier) {
  if (!fichier) return;
  let donnees;
  try { donnees = JSON.parse(await fichier.text()); } catch (e) { toast('Ce fichier n’est pas une sauvegarde FuelLog lisible.', true); return; }
  try {
    const apercu = await importBackup({ donnees, confirmer: false });
    if (apercu.error) throw new Error(apercu.error);
    const ok = await Encre.confirmer(apercu.message, { titre: 'Restaurer', ok: 'Restaurer', danger: true, detail: 'Une sauvegarde de l’état actuel est faite d’abord.' });
    if (!ok) return;
    const r = await importBackup({ donnees, confirmer: true });
    if (r.error) throw new Error(r.error);
    toast(r.message);
    memoVehicule(null);
    setTimeout(() => location.reload(), 1500);
  } catch (e) { toast(e.message, true); }
}
