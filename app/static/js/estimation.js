/* FuelLog : estimation d'un trajet d'après les moyennes réelles. */
function estimAverages() {
  const complets = data.filter(p => p.kmTotal !== null);
  const consoVals = complets.map(p => conso(p)).filter(v => v !== null);
  const consoMoy = consoVals.length ? consoVals.reduce((a, b) => a + b, 0) / consoVals.length : null;
  const avecP = data.filter(p => p.prixL > 0);
  const prixMoy = avecP.length ? avecP.reduce((s, p) => s + p.prixL, 0) / avecP.length : null;
  const avecL = data.filter(p => p.litres > 0 && estUnPlein(p));
  const litresMoy = avecL.length ? avecL.reduce((s, p) => s + p.litres, 0) / avecL.length : null;
  return { consoMoy, prixMoy, litresMoy };
}

let estimationBranchee = false;
function initEstimation() {
  const sel = $id('estim-vehicule');
  sel.innerHTML = vehicules.map(v => `<option value="${v.id}"${v.id === currentVehicleId ? ' selected' : ''}>${escapeHtml(v.nom)}</option>`).join('');
  if (!estimationBranchee) {
    estimationBranchee = true;
    sel.addEventListener('change', (e) => switchVehicle(e.target.value).then(() => { renderVehiculeSelect(); }));
    $id('estim-km').addEventListener('input', calculerEstimation);
  }
  const { consoMoy, prixMoy } = estimAverages();
  $id('estim-conso-moy').textContent = consoMoy != null ? nf(consoMoy, 1) + ' L/100 km' : '—';
  $id('estim-prix-moy').textContent = prixMoy != null ? nf(prixMoy, 3) + ' €/L' : '—';
  calculerEstimation();
}

function calculerEstimation() {
  const { consoMoy, prixMoy, litresMoy } = estimAverages();
  const res = $id('estim-results');
  const warn = $id('estim-warn');
  if (consoMoy == null || prixMoy == null) {
    res.hidden = true;
    warn.hidden = false;
    warn.textContent = "Pas encore assez de données pour ce véhicule. Ajoute des pleins avec les litres et le prix au litre, puis complète leur phase 2.";
    return;
  }
  warn.hidden = true;
  const km = parseFloat($id('estim-km').value);
  if (!km || km <= 0) { res.hidden = true; return; }
  res.hidden = false;
  const litres = (km / 100) * consoMoy;
  $id('estim-litres').textContent = nf(litres, 1) + ' L';
  $id('estim-cout').textContent = nf(litres * prixMoy, 2);
  const pleins = litresMoy ? litres / litresMoy : null;
  $id('estim-pleins').textContent = pleins ? (pleins < 1 ? nf(pleins, 1) : nf(Math.round(pleins))) : '—';
}
