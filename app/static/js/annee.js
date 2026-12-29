/* FuelLog : « Ton année », le bilan d'une année et son image à partager. */
const PARIS_MARSEILLE = 775;

function bilanAnnee(annee, entretiensTous) {
  const l = data.filter(p => p.date.startsWith(annee));
  if (!l.length) return null;
  const somme = (x, f) => x.reduce((s, p) => s + (f(p) || 0), 0);
  const km = somme(l, kmParcourus), depense = somme(l, p => p.total), moy = moyennes(l);
  const avant = moyennes(data.filter(p => p.date.startsWith(String(annee - 1)))).conso;
  const prix = l.filter(p => p.prixL > 0).sort((a, b) => a.prixL - b.prixL);
  const visites = {}, parMois = {};
  l.forEach(p => { if (p.station) visites[p.station] = (visites[p.station] || 0) + 1; const m = p.date.slice(5, 7); parMois[m] = (parMois[m] || 0) + (p.total || 0); });
  const [station, passages] = Object.entries(visites).sort((a, b) => b[1] - a[1])[0] || [];
  const long = trajetsDe(l).sort((a, b) => b.km - a.km)[0];
  const [mois, cher] = Object.entries(parMois).sort((a, b) => b[1] - a[1])[0];
  const entretien = somme(entretiensTous.filter(e => e.date.startsWith(annee)), e => e.cout);
  const faitsMarquants = [
    ['map', 'Kilomètres', nf(km), km >= PARIS_MARSEILLE ? `${nf(km / PARIS_MARSEILLE)} fois Paris-Marseille` : 'parcourus'],
    ['euro', 'Carburant', euros(depense), `${l.length} passages à la pompe`],
    moy.conso && ['fuel', 'Consommation', nf(moy.conso, 1) + ' L/100', avant ? (Math.abs(moy.conso - avant) < .05 ? `comme en ${annee - 1}` : `${nf(Math.abs(moy.conso - avant), 1)} L de ${moy.conso < avant ? 'moins' : 'plus'} qu’en ${annee - 1}`) : 'mesurée de plein à plein'],
    long && ['target', 'Plus long trajet sur un plein', nf(long.km) + ' km', 'jusqu’au ' + fd(long.p.date)],
    prix.length && ['staron', 'Litre le moins cher', nf(prix[0].prixL, 3) + ' €', [prix[0].station, fd(prix[0].date)].filter(Boolean).join(', ')],
    prix.length > 1 && ['chart', 'Litre le plus cher', nf(prix[prix.length - 1].prixL, 3) + ' €', [prix[prix.length - 1].station, fd(prix[prix.length - 1].date)].filter(Boolean).join(', ')],
    station && ['pin', 'Ta station', station, `${passages} passage${passages > 1 ? 's' : ''}`],
    ['cal', 'Mois le plus cher', new Date(annee, mois - 1, 15).toLocaleDateString('fr-FR', { month: 'long' }), euros(cher)],
    entretien > 0 && ['wrench', 'Entretien', euros(entretien), 'dans l’année'],
  ];
  return { annee, vehicule: vehicules.find(v => v.id === currentVehicleId)?.nom || '', faits: faitsMarquants.filter(Boolean) };
}

async function ouvrirAnnee() {
  if (!data.length) { toast('Le bilan arrive avec tes premiers pleins.', true); return; }
  let tous = [];
  try { tous = await getEntretiens(currentVehicleId); } catch (e) { /* le bilan se fait sans l'entretien */ }
  ouvrirFeuille('tpl-annee', 'Ton année', { large: true });
  const sel = $id('annee-choix'), annees = [...new Set(data.map(p => p.date.slice(0, 4)))].sort().reverse();
  sel.innerHTML = annees.map(a => `<option>${a}</option>`).join('');
  if (annees.includes($id('stats-year').value)) sel.value = $id('stats-year').value;
  let bilan;
  const montrer = () => {
    bilan = bilanAnnee(Number(sel.value), tous);
    $id('annee-tuiles').innerHTML = bilan.faits.map(([i, k, v, s]) => `<div class="tuile"><div class="k">${ic(i, 's16')}${escapeHtml(k)}</div><div class="v fl-annee-v">${escapeHtml(v)}</div><div class="s">${escapeHtml(s)}</div></div>`).join('');
    Encre.animerEntree($id('annee-tuiles'));
  };
  sel.addEventListener('change', montrer);
  $id('btn-annee-image').addEventListener('click', (e) => Encre.occupe(e.currentTarget, () => partagerAnnee(bilan)));
  montrer();
}

/* L'image, aux couleurs du thème : partagée par le téléphone, sinon enregistrée. */
async function partagerAnnee(b) {
  const L = 1080, marge = 72, haut = 210, toile = document.createElement('canvas'), c = toile.getContext('2d');
  const ligne = Math.min(150, Math.floor(1010 / b.faits.length));
  toile.width = L;
  toile.height = haut + 90 + ligne * b.faits.length + 90;
  const titre = jeton('--f-title') || 'serif', corps = jeton('--f-body') || 'sans-serif';
  await document.fonts.ready;
  const ecrire = (t, x, y, police, couleur, droite = false, maxi = 0) => {
    c.font = police; c.fillStyle = couleur; c.textAlign = droite ? 'right' : 'left';
    if (maxi) while (c.measureText(t).width > maxi && t.length > 4) t = t.slice(0, -2).trimEnd() + '…';
    c.fillText(t, x, y);
  };
  c.fillStyle = jeton('--bg'); c.fillRect(0, 0, L, toile.height);
  c.fillStyle = jeton('--accent'); c.fillRect(marge, marge, 96, 8);
  ecrire(`Mon année ${b.annee}`, marge, marge + 100, `400 80px ${titre}`, jeton('--text'));
  ecrire(b.vehicule, marge, marge + 156, `400 34px ${corps}`, jeton('--muted'), false, L - 2 * marge);
  b.faits.forEach(([, k, v, s], i) => {
    const y = haut + 90 + i * ligne;
    c.fillStyle = jeton('--line'); c.fillRect(marge, y - 6, L - 2 * marge, 2);
    c.font = `400 48px ${titre}`;
    const place = L - 2 * marge - Math.min(480, c.measureText(v).width) - 30;
    ecrire(k, marge, y + ligne * .42, `500 34px ${corps}`, jeton('--text'), false, place);
    ecrire(s, marge, y + ligne * .74, `400 27px ${corps}`, jeton('--muted'), false, place);
    ecrire(v, L - marge, y + ligne * .6, `400 48px ${titre}`, jeton('--accent'), true, 480);
  });
  ecrire('FuelLog', L - marge, toile.height - 48, `400 30px ${titre}`, jeton('--muted'), true);
  const image = await new Promise(ok => toile.toBlob(ok, 'image/png'));
  const fichier = new File([image], `mon-annee-${b.annee}.png`, { type: 'image/png' });
  if (matchMedia('(pointer: coarse)').matches && navigator.canShare && navigator.canShare({ files: [fichier] })) {
    try { await navigator.share({ files: [fichier] }); return; } catch (e) { if (e.name === 'AbortError') return; }
  }
  const lien = Object.assign(document.createElement('a'), { href: URL.createObjectURL(image), download: fichier.name });
  lien.click();
  setTimeout(() => URL.revokeObjectURL(lien.href), 10000);
  toast('Image enregistrée');
}
