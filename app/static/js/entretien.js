/* FuelLog : carnet d'entretien. */
let entretiens = [];
let editEntretienId = null;

async function initEntretien(arrivee = false) {
  try { if (!entretienTypes.length) await loadTypes(); } catch (e) { /* liste vide */ }
  try { entretiens = await getEntretiens(currentVehicleId); } catch (e) {
    $id('entretien-total').textContent = '';
    $id('entretien-list').innerHTML = `<p class="statut err">${escapeHtml(e.message)}</p>`;
    return;
  }
  renderEntretiens();
  if (arrivee) [$id('entretien-list'), $id('rappels-liste')].filter(e => e.offsetParent).forEach(e => Encre.animerEntree(e));
  if (!$id('e-tab-pneus').hidden) renderPneus();
}

function renderEntretiens() {
  const el = $id('entretien-list');
  const total = entretiens.reduce((s, e) => s + (e.cout || 0), 0);
  $id('entretien-total').textContent = `${entretiens.length} intervention${entretiens.length > 1 ? 's' : ''} · ${euros(total)}`;

  if (!entretiens.length) {
    el.innerHTML = `<div class="vide">${ic('wrench')}<b>Aucun entretien enregistré</b><span>Ajoute ta première intervention : vidange, pneus, contrôle technique…</span></div>`;
    return;
  }

  el.innerHTML = entretiens.map(e => {
    const fichiers = (e.fichiers || []).map(f => {
      const url = '/uploads/' + encodeURIComponent(f.filename);
      const image = f.mimetype && f.mimetype.startsWith('image/');
      return `<div class="fl-fic">
        <a href="${url}" target="_blank" rel="noopener" aria-label="Ouvrir la pièce jointe">${image ? `<img src="${url}?mini=1" alt="" loading="lazy">` : `${ic('file', 's22')}<span>PDF</span>`}</a>
        <button type="button" class="fl-fic-x" data-suppr-fichier="${f.id}" aria-label="Retirer cette pièce jointe">${ic('x', 's16')}</button>
      </div>`;
    }).join('');
    return `<article class="carte fl-ent" data-entretien="${e.id}">
      <div class="fl-ent-h">
        <div class="tx"><b>${escapeHtml(e.categorie || 'Entretien')}</b><span>${fd(e.date)}${e.km != null ? ' · ' + nf(e.km) + ' km' : ''}</span></div>
        <span class="fl-ent-cout">${(e.cout || 0) > 0 ? euros(e.cout) : ''}</span>
      </div>
      ${e.commentaire ? `<p class="fl-ent-com">${escapeHtml(e.commentaire)}</p>` : ''}
      ${fichiers ? `<div class="fl-fics">${fichiers}</div>` : ''}
      <div class="ligne">
        <button type="button" class="btn sm" data-modif-entretien="${e.id}">${ic('edit', 's16')}Modifier</button>
        <button type="button" class="btn sm gh dn" data-suppr-entretien="${e.id}">${ic('trash', 's16')}Supprimer</button>
      </div>
    </article>`;
  }).join('');
}

function remplirCategories(choisie) {
  const sel = $id('ent-categorie');
  const noms = entretienTypes.map(t => t.nom);
  if (choisie && !noms.includes(choisie)) noms.push(choisie);
  if (!noms.length) noms.push('Entretien');
  sel.innerHTML = noms.map(c => `<option${c === choisie ? ' selected' : ''}>${escapeHtml(c)}</option>`).join('');
}

function ouvrirEntretien(id) {
  const e = id ? entretiens.find(x => x.id === id) : null;
  editEntretienId = e ? e.id : null;
  ouvrirFeuille('tpl-entretien', e ? "Modifier l'entretien" : 'Nouvel entretien', { surFermer: () => { editEntretienId = null; } });
  if (e) {
    $id('ent-date').value = e.date;
    $id('ent-km').value = e.km ?? '';
    $id('ent-cout').value = e.cout > 0 ? e.cout : '';
    $id('ent-commentaire').value = e.commentaire || '';
  } else {
    $id('ent-date').value = aujourdhui();
    const km = dernierKm();
    $id('ent-km').value = km ?? '';
  }
  remplirCategories(e ? e.categorie || '' : '');
  $id('ent-save-btn').addEventListener('click', (ev) => Encre.occupe(ev.currentTarget, validerEntretien));
}

async function validerEntretien() {
  const date = $id('ent-date').value;
  if (!date) { toast('Renseigne la date.', true); return; }
  const km = $id('ent-km').value !== '' ? parseInt($id('ent-km').value) : null;
  const categorie = $id('ent-categorie').value;
  const cout = parseFloat($id('ent-cout').value) || 0;
  const commentaire = $id('ent-commentaire').value.trim();
  const files = $id('ent-files-input').files;
  try {
    let id = editEntretienId;
    if (id) {
      await updateEntretien(id, { date, km, categorie, commentaire, cout });
    } else {
      const r = await addEntretien({ date, km, categorie, commentaire, cout, vehicule_id: currentVehicleId });
      id = editEntretienId = r.id;   // si l'envoi d'une facture rate, réessayer ne crée pas un doublon
    }
    const { refuses } = files && files.length ? await uploadEntretienFichiers(id, files) : { refuses: [] };
    await fermerFeuille();
    await initEntretien();
    if (refuses.length) toast(`Entretien enregistré, mais pas ${refuses.join(', ')} : seulement des photos JPG ou PNG, et des PDF.`, true);
    else toast('Entretien enregistré');
  } catch (e) {
    toast(e.message || "L'enregistrement a échoué.", true);
  }
}

async function supprimerEntretien(id) {
  const ok = await Encre.confirmer('Ses pièces jointes seront supprimées aussi.', { titre: 'Supprimer cet entretien ?', ok: 'Supprimer', danger: true });
  if (!ok) return;
  await deleteEntretien(id);
  const carte = document.querySelector(`[data-entretien="${id}"]`);
  if (window.Anim && carte) await Anim.retirer(carte);
  await initEntretien();
  toast('Entretien supprimé');
}

async function supprimerFichier(fid) {
  const ok = await Encre.confirmer('Le fichier sera effacé du carnet.', { titre: 'Retirer cette pièce jointe ?', ok: 'Retirer', danger: true });
  if (!ok) return;
  await deleteEntretienFichier(fid);
  await initEntretien();
  toast('Pièce jointe retirée');
}

function exporterCarnetPDF() {
  if (!entretiens.length) { toast('Aucun entretien à exporter.', true); return; }
  toast('Préparation du PDF…');
  const q = currentVehicleId ? '?vehicule=' + currentVehicleId : '';
  window.open('/api/entretiens/export/pdf' + q, '_blank', 'noopener');
}

function brancherEntretien() {
  $id('btn-nouvel-entretien').addEventListener('click', () => ouvrirEntretien(null));
  $id('btn-export-pdf').addEventListener('click', exporterCarnetPDF);
  $id('entretien-list').addEventListener('click', (e) => {
    const m = e.target.closest('[data-modif-entretien]');
    const s = e.target.closest('[data-suppr-entretien]');
    const f = e.target.closest('[data-suppr-fichier]');
    if (m) ouvrirEntretien(Number(m.dataset.modifEntretien));
    else if (s) supprimerEntretien(Number(s.dataset.supprEntretien));
    else if (f) supprimerFichier(Number(f.dataset.supprFichier));
  });
}
