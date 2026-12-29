/* FuelLog : précision de l'ordinateur de bord (ODB). */
function getPrecisionData(liste) {
  return liste.filter(p => p.kmTotal !== null).map(p => ({ p, v: precision(p) })).filter(x => x.v && x.v > 0 && x.v < 3);
}

/* arrivee : on vient d'ouvrir l'écran ; l'anneau se remplit depuis zéro. */
function renderPrecision(liste, arrivee = false) {
  const precData = getPrecisionData(liste);
  const cercle = $id('gauge-circle');
  cercle.classList.remove('ok', 'moyen', 'bas');
  if (arrivee) {
    cercle.style.strokeDashoffset = 233;
    cercle.getBoundingClientRect();        // l'écran était caché : sans cette lecture, le navigateur saute le départ
    Encre.animerEntree($id('prec-cartes'));
    Encre.animerEntree($id('prec-table'));
  }
  if (!precData.length) {
    $id('gauge-pct').textContent = '—';
    cercle.style.strokeDashoffset = 233;
    $id('prec-desc').textContent = "L'analyse arrive dès qu'un plein est fermé par le suivant.";
    $id('prec-table').innerHTML = `<div class="vide">${ic('target')}<b>Pas encore de données</b><span>Il faut l'autonomie après le plein, puis celle d'avant le suivant.</span></div>`;
    renderChartPrecision([]);
    return;
  }
  const vals = precData.map(x => Math.round(x.v * 100));
  const moy = Math.round(vals.reduce((a, b) => a + b, 0) / vals.length);
  const min = Math.min(...vals), max = Math.max(...vals);
  $id('gauge-pct').textContent = moy + ' %';
  cercle.style.strokeDashoffset = 233 - (233 * Math.min(moy, 100) / 100);
  cercle.classList.add(precClass(moy));
  const ecart = Math.abs(100 - moy);
  const avis = `Ton ODB est <b>${ecart <= 5 ? 'très fiable' : ecart <= 15 ? 'assez précis' : 'peu fiable'}</b>`
    + (ecart <= 1 ? '.' : moy > 100 ? ' et plutôt prudent : tu roules un peu plus loin que ce qu’il annonce.' : ' et plutôt optimiste : tu roules un peu moins loin que ce qu’il annonce.');
  $id('prec-desc').innerHTML = `${precData.length} plein${precData.length > 1 ? 's' : ''} · moyenne <b>${moy} %</b> · min <b>${min} %</b> · max <b>${max} %</b><br>${avis}`;
  renderChartPrecision(precData);
  $id('prec-table').innerHTML = [...precData].reverse().map(({ p, v }) => {
    const pct = Math.round(v * 100);
    return `<div class="li">
      <span class="tx">${fd(p.date)}<small>${nf(p.kmDepart)} → ${nf(p.kmTotal)} km · ${nf(kmParcourus(p))} km parcourus · ODB ${p.estimPlein} km, reste ${p.estimRestante} km</small></span>
      <span class="v"><span class="fl-prec ${precClass(pct)}">${pct} %</span></span>
    </div>`;
  }).join('');
}
