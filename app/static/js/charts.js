/* FuelLog : graphiques (Chart.js), couleurs lues dans les jetons du thème. */
const graphes = {};      // un graphique par <canvas>, par identifiant

/* Dessine (ou redessine) un graphique. config null : rien à montrer, son cadre se cache. Le mouvement
   d'arrivée est celui du hub ; Chart.js, lui, n'anime rien. */
let tourGraphe = 0;
async function graphe(id, config) {
  const cadre = $id(id).closest('.fl-graphe');
  const tour = cadre.dataset.tour = String(++tourGraphe);
  if (!config) {
    if (graphes[id]) { graphes[id].destroy(); delete graphes[id]; }
    cadre.hidden = true;
    return;
  }
  try { await chargerScript(CONTEXTE.vendor.chart); } catch (e) { cadre.hidden = true; toast(e.message, true); return; }
  if (cadre.dataset.tour !== tour) return;          // un dessin plus récent est déjà demandé
  if (graphes[id]) graphes[id].destroy();
  cadre.hidden = false;
  graphes[id] = new Chart($id(id), config());
}

function couleurs() {
  return {
    acc: jeton('--accent'), ok: jeton('--ok'), prog: jeton('--prog'), warn: jeton('--warn'), danger: jeton('--danger'),
    ligne: jeton('--line'), texte: jeton('--muted'), mono: jeton('--f-mono') || 'monospace',
  };
}

function baseOptions(extra = {}) {
  const c = couleurs();
  const tf = { family: c.mono, size: 10 };
  const y = { ticks: { color: c.texte, font: tf }, grid: { color: c.ligne }, border: { color: c.ligne } };
  return {
    responsive: true, maintainAspectRatio: true, animation: false, locale: 'fr-FR',
    plugins: { legend: { display: false }, tooltip: extra.tooltip || {} },
    scales: { x: { ticks: { color: c.texte, font: tf, maxRotation: 0, autoSkipPadding: 8 }, grid: { display: false }, border: { color: c.ligne } }, y: { ...y, ...(extra.y || {}) } },
  };
}
function barres(couleur) { return { backgroundColor: avecAlpha(couleur, .72), hoverBackgroundColor: couleur, borderRadius: 4, maxBarThickness: 28 }; }
function courbe(couleur) { return { borderColor: couleur, backgroundColor: avecAlpha(couleur, .1), pointBackgroundColor: couleur, tension: .3, pointRadius: 3, fill: true, spanGaps: true }; }
const bulle = (fmt) => ({ callbacks: { label: (c) => fmt(c) } });

function renderChartDepense(liste) {
  if (!liste.length) return graphe('cD', null);
  const c = couleurs();
  return graphe('cD', () => ({ type: 'bar', data: { labels: liste.map(p => fd(p.date)), datasets: [{ data: liste.map(p => p.total || 0), ...barres(c.acc) }] },
    options: baseOptions({ tooltip: bulle(x => euros(x.parsed.y)) }) }));
}

function renderChartPrix(liste) {
  if (!liste.some(p => p.prixL > 0)) return graphe('cP', null);
  const c = couleurs();
  return graphe('cP', () => ({ type: 'line', data: { labels: liste.map(p => fd(p.date)), datasets: [{ data: liste.map(p => p.prixL > 0 ? p.prixL : null), ...courbe(c.prog) }] },
    options: baseOptions({ tooltip: bulle(x => x.parsed.y ? nf(x.parsed.y, 3) + ' €/L' : '—') }) }));
}

function renderChartKm(complets) {
  if (!complets.length) return graphe('cK', null);
  const c = couleurs();
  return graphe('cK', () => ({ type: 'bar', data: { labels: complets.map(p => fd(p.date)), datasets: [{ data: complets.map(p => kmParcourus(p)), ...barres(c.prog) }] },
    options: baseOptions({ tooltip: bulle(x => nf(x.parsed.y) + ' km') }) }));
}

function renderChartConso(complets) {
  const avecConso = complets.filter(p => conso(p) !== null);
  if (!avecConso.length) return graphe('cL', null);
  const c = couleurs();
  const vals = avecConso.map(p => Math.round(conso(p) * 10) / 10);
  const moy = Math.round(vals.reduce((a, b) => a + b, 0) / vals.length * 10) / 10;
  return graphe('cL', () => ({ type: 'line', data: { labels: avecConso.map(p => fd(p.date)), datasets: [
    { data: vals, ...courbe(c.acc), pointRadius: 4, pointBackgroundColor: vals.map(v => v > moy * 1.15 ? c.danger : v < moy * .85 ? c.ok : c.acc) },
    { data: Array(vals.length).fill(moy), borderColor: c.texte, borderDash: [6, 4], borderWidth: 1.5, pointRadius: 0, fill: false },
  ] }, options: baseOptions({ tooltip: bulle(x => x.datasetIndex === 0 ? nf(x.parsed.y, 1) + ' L/100 km' : 'Moyenne ' + nf(moy, 1) + ' L/100 km') }) }));
}

function renderChartMensuel(liste) {
  const c = couleurs();
  const parMois = {};
  liste.forEach(p => { const m = p.date.substring(0, 7); parMois[m] = (parMois[m] || 0) + (p.total || 0); });
  const presents = Object.keys(parMois).sort();
  const noms = ['janv.', 'févr.', 'mars', 'avr.', 'mai', 'juin', 'juil.', 'août', 'sept.', 'oct.', 'nov.', 'déc.'];
  if (!presents.length) return graphe('cM', null);
  // Tous les mois du 1er plein au dernier (ou au mois en cours de la même année) : les mois sans plein valent 0.
  const now = new Date();
  const cle = now.getFullYear() + '-' + String(now.getMonth() + 1).padStart(2, '0');
  let derniere = presents[presents.length - 1];
  if (cle > derniere && derniere.slice(0, 4) === cle.slice(0, 4)) derniere = cle;
  const cles = [];
  let [y, mo] = presents[0].split('-').map(Number);
  const [ly, lm] = derniere.split('-').map(Number);
  while (y < ly || (y === ly && mo <= lm)) { cles.push(y + '-' + String(mo).padStart(2, '0')); mo++; if (mo > 12) { mo = 1; y++; } }
  const labels = cles.map(k => { const [yy, mm] = k.split('-'); return noms[parseInt(mm) - 1] + ' ' + yy.substring(2); });
  return graphe('cM', () => ({ type: 'bar', data: { labels, datasets: [{ data: cles.map(k => Math.round((parMois[k] || 0) * 100) / 100), ...barres(c.acc) }] },
    options: baseOptions({ tooltip: bulle(x => euros(x.parsed.y)) }) }));
}

function renderChartPrecision(precData) {
  if (!precData.length) return graphe('cPrec', null);
  const c = couleurs();
  const vals = precData.map(x => Math.round(x.v * 100));
  const max = Math.max(...vals);
  const teinte = (v) => ({ ok: c.ok, moyen: c.warn, bas: c.danger })[precClass(v)];
  return graphe('cPrec', () => ({ type: 'bar', data: { labels: precData.map(x => fd(x.p.date)), datasets: [
    { data: vals, backgroundColor: vals.map(v => avecAlpha(teinte(v), .72)), hoverBackgroundColor: vals.map(teinte), borderRadius: 4, maxBarThickness: 28 },
    { type: 'line', data: Array(vals.length).fill(100), borderColor: c.texte, borderDash: [6, 4], borderWidth: 1.5, pointRadius: 0, fill: false },
  ] }, options: baseOptions({ tooltip: bulle(x => x.parsed.y + ' %'), y: { min: 0, max: Math.max(120, Math.ceil((max + 5) / 20) * 20), ticks: { stepSize: 20, color: c.texte, font: { family: c.mono, size: 10 }, callback: v => v + ' %' } } }) }));
}
