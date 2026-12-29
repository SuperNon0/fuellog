/* FuelLog : ce qui est à faire sur la voiture (rappels) et ses pneus. */
let rappels = [];        // de tous les véhicules, tels que le serveur les a rangés
const rappelsDuVehicule = () => rappels.filter(r => r.vehicule_id === currentVehicleId);

/* Le tour du mois, et ce qui revient moins souvent. */
const TOUR_DU_MOIS = ['Pression des pneus', "Niveau d'huile", 'Lave-glace', 'Liquide de refroidissement', 'Feux et clignotants'];
const MODELES = [
  { nom: 'Contrôle technique', tous_les_mois: 24 },
  { nom: 'Vidange', tous_les_mois: 24, tous_les_km: 20000 },
  { nom: 'Assurance', tous_les_mois: 12 },
  { nom: 'Changer les pneus de place', tous_les_km: 10000 },
  { nom: "Filtre à air et filtre d'habitacle", tous_les_mois: 24, tous_les_km: 30000 },
  { nom: 'Révision', tous_les_mois: 12, tous_les_km: 20000 },
];

// ---- AFFICHER ----
function quandRappel(r) {
  const l = [];
  if (r.date_prevue) l.push(`${jourLong(r.date_prevue)}, ${dansNJours(r.reste_jours)}`);
  if (r.km_prevu != null) l.push(`à ${nf(r.km_prevu)} km${r.reste_km == null ? '' : r.reste_km <= 0 ? ', dépassé' : `, reste ${nf(r.reste_km)} km`}${!r.date_prevue && r.reste_km > 0 && r.vers ? ' (vers ' + new Date(r.vers + 'T12:00').toLocaleDateString('fr-FR', { month: 'long', year: 'numeric' }) + ')' : ''}`);
  return l.join(' · ');
}
function revientRappel(r) {
  const l = [];
  if (r.tous_les_mois) l.push(r.tous_les_mois === 1 ? 'tous les mois' : r.tous_les_mois === 12 ? 'tous les ans' : r.tous_les_mois % 12 ? `tous les ${r.tous_les_mois} mois` : `tous les ${r.tous_les_mois / 12} ans`);
  if (r.tous_les_km) l.push(`tous les ${nf(r.tous_les_km)} km`);
  return l.join(' ou ');
}
function ligneRappel(r) {
  return `<div class="li fl-rappel" data-rappel="${r.id}">
    <span class="li-ic fl-etat ${r.etat}">${ic(r.etat === 'ok' ? 'clock' : 'bell')}</span>
    <button type="button" class="tx" data-rappel-modifier>${escapeHtml(r.nom)}<small>${quandRappel(r)}</small>${revientRappel(r) ? `<small>${revientRappel(r)}</small>` : ''}</button>
    <button type="button" class="btn sm${r.etat === 'ok' ? ' gh' : ''}" data-rappel-fait>${ic('check', 's16')}Fait</button>
  </div>`;
}

let pastilleRappels = 0;
function renderRappels() {
  const l = rappelsDuVehicule(), dus = l.filter(r => r.etat === 'passe'), bientot = l.filter(r => r.etat === 'bientot');
  // Accueil : seulement ce qui presse.
  $id('rappels-dus').innerHTML = dus.length + bientot.length ? `<div class="sec-h"><h2 class="sec-t">À faire sur la voiture</h2></div><div class="liste-r fl-dus">${[...dus, ...bientot].map(ligneRappel).join('')}</div>` : '';
  if (dus.length !== pastilleRappels) Commun.pastille('entretien', pastilleRappels = dus.length);
  const groupe = (titre, liste) => liste.length ? `<div class="sec-h"><h2 class="sec-t">${titre}</h2></div><div class="liste-r">${liste.map(ligneRappel).join('')}</div>` : '';
  $id('rappels-liste').innerHTML = l.length ? groupe('À faire maintenant', dus) + groupe('Bientôt', bientot) + groupe('Plus tard', l.filter(r => r.etat === 'ok'))
    : `<div class="vide">${ic('bell')}<b>Aucun rappel</b><span>Pression des pneus le 1er du mois, contrôle technique, vidange…</span><button type="button" class="btn sm pri" data-rappels-modeles>${ic('plus', 's16')}Choisir mes rappels</button></div>`;
}
async function relireRappels() { rappels = await getRappels(); renderRappels(); }

// ---- AJOUTER, MODIFIER ----
function premierDuMois() { const d = new Date(); return `${d.getMonth() === 11 ? d.getFullYear() + 1 : d.getFullYear()}-${String((d.getMonth() + 1) % 12 + 1).padStart(2, '0')}-01`; }

function ouvrirModeles() {
  const f = ouvrirFeuille('tpl-modeles', 'Ajouter un rappel');
  $id('tour-liste').innerHTML = TOUR_DU_MOIS.map((n, i) => `<label class="fl-coche"><input type="checkbox" class="sw" value="${escapeHtml(n)}"${i < 3 ? ' checked' : ''}><span>${escapeHtml(n)}</span></label>`).join('');
  const deja = rappelsDuVehicule().map(r => r.nom);
  $id('modeles-liste').innerHTML = MODELES.map((m, i) => `<button type="button" class="li" data-modele="${i}"><span class="tx">${escapeHtml(m.nom)}<small>${revientRappel(m)}${deja.includes(m.nom) ? ' · déjà dans ta liste' : ''}</small></span>${ic('chev', 's18 muted')}</button>`).join('')
    + `<button type="button" class="li" data-modele="libre"><span class="tx">Autre chose<small>à une date, ou à un kilométrage</small></span>${ic('chev', 's18 muted')}</button>`;
  $id('btn-tour').addEventListener('click', (e) => Encre.occupe(e.currentTarget, async () => {
    const choisis = [...$id('tour-liste').querySelectorAll(':checked')].map((c, i) => (i ? c.value[0].toLowerCase() + c.value.slice(1) : c.value));
    if (!choisis.length) { toast('Coche au moins une vérification.', true); return; }
    await addRappel({ vehicule_id: currentVehicleId, nom: choisis.join(', '), date_prevue: premierDuMois(), tous_les_mois: 1 });
    await f.fermer();
    await relireRappels();
    toast('C’est noté : le 1er de chaque mois');
  }));
  $id('modeles-liste').addEventListener('click', (e) => {
    const b = e.target.closest('[data-modele]');
    if (b) f.fermer().then(() => ouvrirRappel(null, MODELES[b.dataset.modele] || {}));
  });
}

/* La dernière fois que c'est noté dans le carnet : le prochain rappel part de là. */
function depuisCarnet(nom) {
  const mot = nom.toLowerCase().split(/[ ']/)[0];
  return entretiens.filter(e => (e.categorie + ' ' + (e.commentaire || '')).toLowerCase().includes(mot)).sort((a, b) => b.date.localeCompare(a.date))[0];
}
function dansMois(date, n) {
  const [y, m, j] = date.split('-').map(Number), d = new Date(y, m - 1 + n, 1), fin = new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(Math.min(j, fin)).padStart(2, '0')}`;
}
function ouvrirRappel(id, modele = {}) {
  const r = id ? rappels.find(x => x.id === id) : { ...modele };
  if (!r) return;
  if (!id && r.nom) {
    const e = depuisCarnet(r.nom);
    if (e && r.tous_les_mois) r.date_prevue = dansMois(e.date, r.tous_les_mois);
    if (e && e.km && r.tous_les_km) r.km_prevu = e.km + r.tous_les_km;
  }
  const f = ouvrirFeuille('tpl-rappel', id ? 'Modifier le rappel' : r.nom || 'Nouveau rappel');
  const champs = { 'r-nom': 'nom', 'r-date': 'date_prevue', 'r-km': 'km_prevu', 'r-mois': 'tous_les_mois', 'r-tous-km': 'tous_les_km' };
  Object.entries(champs).forEach(([k, c]) => { $id(k).value = r[c] ?? ''; });
  if (dernierKm()) $id('r-km').placeholder = 'Maintenant : ' + nf(dernierKm());
  $id('btn-rappel-supprimer').hidden = !id;
  $id('btn-rappel-supprimer').addEventListener('click', async () => {
    await f.fermer();
    await deleteRappel(id);
    await relireRappels();
    Encre.toast('Rappel supprimé', { annuler: async () => { await addRappel(r); await relireRappels(); } });
  });
  $id('btn-rappel-ok').addEventListener('click', (e) => Encre.occupe(e.currentTarget, async () => {
    const envoi = { vehicule_id: currentVehicleId };
    Object.entries(champs).forEach(([k, c]) => { const v = $id(k).value.trim(); envoi[c] = v === '' ? null : ['nom', 'date_prevue'].includes(c) ? v : Number(v); });
    if (id) await updateRappel(id, envoi); else await addRappel(envoi);
    await f.fermer();
    await relireRappels();
    toast(id ? 'Rappel modifié' : 'Rappel ajouté');
  }));
}

// ---- C'EST FAIT ----
async function marquerFait(id, le = null, km = null, apres = null) {
  const r = await rappelFait(id, le, km);
  const ligne = [...document.querySelectorAll(`[data-rappel="${id}"]`)].find(x => x.offsetParent);
  if (window.Anim && ligne) await Anim.retirer(ligne);
  await relireRappels();
  const suite = [r.date_prevue && jourLong(r.date_prevue), r.km_prevu && nf(r.km_prevu) + ' km'].filter(Boolean).join(' ou ');
  Encre.toast('C’est fait' + (suite ? `. Prochain : ${suite}` : ''), { annuler: async () => { await rappelPasFait(id, r.avant); if (apres) await apres(); await relireRappels(); } });
}
function rappelTermine(id) {
  const r = rappels.find(x => x.id === id);
  if (!r) return;
  // Une petite vérification du mois : un appui suffit. Le reste mérite sa ligne au carnet.
  if (r.tous_les_mois && r.tous_les_mois <= 3 && !r.km_prevu) return marquerFait(id);
  const f = ouvrirFeuille('tpl-fait', r.nom + ' : c’est fait');
  $id('fait-date').value = aujourdhui();
  $id('fait-km').value = dernierKm() ?? '';
  const montrer = () => { $id('fait-cout-boite').hidden = !$id('fait-carnet').checked; };
  $id('fait-carnet').addEventListener('change', montrer);
  montrer();
  $id('btn-fait').addEventListener('click', (e) => Encre.occupe(e.currentTarget, async () => {
    const le = $id('fait-date').value || aujourdhui(), km = parseInt($id('fait-km').value) || null;
    let apres = null;
    if ($id('fait-carnet').checked) {
      const mot = r.nom.toLowerCase().split(/[ ']/)[0], type = entretienTypes.find(t => t.nom.toLowerCase().includes(mot));
      const e2 = await addEntretien({ date: le, km, categorie: type ? type.nom : r.nom, commentaire: type ? '' : r.nom, cout: parseFloat($id('fait-cout').value) || 0, vehicule_id: r.vehicule_id });
      apres = async () => { await deleteEntretien(e2.id); if (pageCourante() === 'entretien') await initEntretien(); };
    }
    await f.fermer();
    await marquerFait(id, le, km, apres);
    if (apres && pageCourante() === 'entretien') await initEntretien();
  }));
}

// ---- PNEUS ----
let pneus = [];
async function renderPneus(arrivee = false) {
  const el = $id('pneus-liste');
  try { pneus = await getPneus(currentVehicleId); } catch (e) { el.innerHTML = `<p class="statut err">${escapeHtml(e.message)}</p>`; return; }
  el.innerHTML = pneus.length ? pneus.map(p => {
    const retires = p.retire_km != null;
    return `<article class="carte fl-ent" data-pneus="${p.id}">
      <div class="fl-ent-h"><div class="tx"><b>${escapeHtml(p.position === 'Les quatre' ? 'Les quatre pneus' : 'Pneus ' + p.position.toLowerCase())}${p.marque ? ' · ' + escapeHtml(p.marque) : ''}</b>
        <span>posés le ${fd(p.pose_le)} à ${nf(p.pose_km)} km${retires ? `, retirés le ${fd(p.retire_le)}` : ''}</span></div>
        <span class="fl-ent-cout">${p.km != null ? nf(p.km) + ' km' : ''}</span></div>
      <div class="ligne"><button type="button" class="btn sm" data-pneus-modifier>${ic('edit', 's16')}Modifier</button>
        ${retires ? '' : `<button type="button" class="btn sm" data-pneus-retirer>${ic('undo', 's16')}Retirés</button>`}
        <button type="button" class="btn sm gh dn" data-pneus-supprimer>${ic('trash', 's16')}Supprimer</button></div>
    </article>`;
  }).join('') : `<div class="vide">${ic('car')}<b>Aucun pneu noté</b><span>Note leur pose : FuelLog compte leurs kilomètres.</span></div>`;
  if (arrivee) Encre.animerEntree(el);
}
/* retirer : la même fiche, avec la date et le kilométrage de dépose déjà proposés. */
function ouvrirPneus(id, retirer = false) {
  const p = id ? pneus.find(x => x.id === id) : { position: 'Avant', pose_le: aujourdhui(), pose_km: dernierKm() };
  if (!p) return;
  const f = ouvrirFeuille('tpl-pneus', id ? (retirer ? 'Pneus retirés' : 'Modifier les pneus') : 'Noter des pneus');
  const champs = ['position', 'marque', 'pose_le', 'pose_km', 'cout', 'retire_le', 'retire_km'];
  const valeurs = retirer ? { ...p, retire_le: aujourdhui(), retire_km: dernierKm() } : p;
  champs.forEach(c => { $id('p-' + c).value = valeurs[c] || ''; });
  $id('p-depose').hidden = !id || (!retirer && p.retire_km == null);
  $id('btn-pneus-ok').addEventListener('click', (e) => Encre.occupe(e.currentTarget, async () => {
    const envoi = { vehicule_id: currentVehicleId };
    champs.forEach(c => { const v = $id('p-' + c).value.trim(); envoi[c] = v === '' ? null : ['pose_km', 'retire_km', 'cout'].includes(c) ? Number(v) : v; });
    if (id) await updatePneus(id, envoi); else await addPneus(envoi);
    await f.fermer();
    await renderPneus();
    toast('Pneus enregistrés');
  }));
}
async function supprimerPneus(id) {
  const p = pneus.find(x => x.id === id);
  await deletePneus(id);
  const carte = document.querySelector(`[data-pneus="${id}"]`);
  if (window.Anim && carte) await Anim.retirer(carte);
  await renderPneus();
  Encre.toast('Pneus supprimés', { annuler: async () => { await addPneus(p); await renderPneus(); } });
}

// ---- DOSSIER DE VENTE ----
function ouvrirDossier() {
  const f = ouvrirFeuille('tpl-dossier', 'Dossier de vente');
  $id('btn-dossier').addEventListener('click', () => {
    window.open(`/api/dossier-vente/pdf?vehicule=${currentVehicleId}${$id('dossier-factures').checked ? '&factures=1' : ''}`, '_blank', 'noopener');
    f.fermer();
  });
}

function brancherRappels() {
  const page = document.querySelector('.page[data-page="entretien"]');
  page.querySelectorAll('[data-entretien-vue]').forEach(b => b.addEventListener('click', () => {
    const vue = b.dataset.entretienVue;
    page.querySelectorAll('[data-entretien-vue]').forEach(x => x.classList.toggle('on', x === b));
    ['rappels', 'carnet', 'pneus'].forEach(v => { $id('e-tab-' + v).hidden = v !== vue; });
    if (vue === 'rappels') Encre.animerEntree($id('rappels-liste'));
    if (vue === 'carnet') Encre.animerEntree($id('entretien-list'));
    if (vue === 'pneus') renderPneus(true);
  }));
  document.addEventListener('click', (e) => {
    if (e.target.closest('[data-rappels-modeles]')) { ouvrirModeles(); return; }
    const ligne = e.target.closest('[data-rappel]');
    if (!ligne) return;
    const id = Number(ligne.dataset.rappel), fini = e.target.closest('[data-rappel-fait]');
    if (fini) Encre.occupe(fini, async () => rappelTermine(id));
    else if (e.target.closest('[data-rappel-modifier]')) ouvrirRappel(id);
  });
  $id('btn-noter-pneus').addEventListener('click', () => ouvrirPneus(null));
  $id('btn-dossier-vente').addEventListener('click', ouvrirDossier);
  $id('pneus-liste').addEventListener('click', (e) => {
    const carte = e.target.closest('[data-pneus]');
    if (!carte) return;
    const id = Number(carte.dataset.pneus);
    if (e.target.closest('[data-pneus-modifier]')) ouvrirPneus(id);
    else if (e.target.closest('[data-pneus-retirer]')) ouvrirPneus(id, true);
    else if (e.target.closest('[data-pneus-supprimer]')) supprimerPneus(id);
  });
}
