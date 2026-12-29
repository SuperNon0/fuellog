/* FuelLog : les calculs sur les pleins, partagés par les écrans. */

/* La vraie consommation, de plein à plein. Les mêmes règles que metier.trajets() côté serveur : entre deux
   pleins complets, ce qu'on a remis (les ajouts et le plein qui remplit) est ce que la voiture a bu. Le
   résultat est rangé sur le plein qui ferme le trajet : { id: { km, litres, total, conso, cout } }.
   `liste` : les pleins d'un seul véhicule, dans l'ordre donné par le serveur. */
const ECART_KM = 5;       // au-delà, il manque un plein : pas de résultat plutôt qu'un résultat faux
function trajets(liste) {
  const sortie = {};
  let t = null;
  for (const p of liste) {
    const litres = p.litres || 0;
    if (t) {
      t.ok = t.ok && p.kmDepart != null && t.fin != null && Math.abs(p.kmDepart - t.fin) <= ECART_KM && litres > 0;
      t.litres += litres;
      t.total += p.total || 0;
    }
    if (estUnPlein(p)) {
      const km = t && t.ok ? p.kmDepart - t.debut : 0;
      if (km > 0) sortie[p.id] = { km, litres: t.litres, total: t.total, conso: t.litres / km * 100, cout: t.total ? t.total / km * 100 : null };
      t = { debut: p.kmDepart, ok: p.kmDepart != null, litres: 0, total: 0, fin: p.kmTotal };
    } else if (t) t.fin = p.kmTotal;
  }
  return sortie;
}
/* Les trajets d'une période, et leurs moyennes : tous les litres sur tous les kilomètres. */
const trajetsDe = (liste) => liste.filter(p => faits[p.id]).map(p => ({ p, ...faits[p.id] }));
function moyennes(liste) {
  const l = trajetsDe(liste), km = l.reduce((s, t) => s + t.km, 0);
  return km ? { km, conso: l.reduce((s, t) => s + t.litres, 0) / km * 100, cout: l.reduce((s, t) => s + t.total, 0) / km * 100 } : { km: 0, conso: null, cout: null };
}
const consoMoyenne = () => moyennes(data).conso;

/* « Ta voiture boit plus que d'habitude » : les trois derniers trajets au-dessus de l'habitude, chacun. */
function anomalie(liste) {
  const l = trajetsDe(liste), avant = l.slice(0, -3), derniers = l.slice(-3);
  if (avant.length < 6) return null;
  const moy = (x) => x.reduce((s, t) => s + t.litres, 0) / x.reduce((s, t) => s + t.km, 0) * 100;
  const habitude = moy(avant), maintenant = moy(derniers);
  return derniers.every(t => t.conso > habitude * 1.1) ? { id: derniers[2].p.id, habitude, maintenant, pct: Math.round((maintenant / habitude - 1) * 100) } : null;
}

function fd(d) { const [y, m, j] = d.split('-'); return `${j}/${m}/${y}`; }
function labelType(t) { return t === 'SP95' ? 'SP95/E10' : t; }
function kmParcourus(p) { return (p.kmTotal != null && p.kmDepart != null) ? p.kmTotal - p.kmDepart : null; }
function estUnPlein(p) { return p.estPlein !== 0; }
function precision(p) {
  if (p.kmTotal == null || p.estimRestante == null || !p.estimPlein || !p.kmDepart) return null;
  const k = kmParcourus(p); if (!k || k <= 0) return null;
  return (k + p.estimRestante) / p.estimPlein;
}
// Précision : 100 % = exact. À 5 points près = fiable, à 15 points près = correct, au-delà = à surveiller,
// que la voiture annonce trop (moins de 100 %) ou pas assez (plus de 100 %).
function precClass(pct) { const ecart = Math.abs(100 - pct); return ecart <= 5 ? 'ok' : ecart <= 15 ? 'moyen' : 'bas'; }
// Autonomie réelle observée du plein : distance parcourue + ce que l'ODB annonçait comme restant
function autonomieReelle(p) { const k = kmParcourus(p); if (k == null || k <= 0 || p.estimRestante == null) return null; return k + p.estimRestante; }
function litresPlein(p) { if (p.litres > 0) return p.litres; if (p.total > 0 && p.prixL > 0) return p.total / p.prixL; return null; }
function autonomie(p, cm) { const l = litresPlein(p); if (!l || !cm) return null; return l / cm * 100; }
function joursMoyen(arr) { if (arr.length < 2) return null; const sorted = [...arr].sort((a, b) => new Date(a.date) - new Date(b.date)); let total = 0, n = 0; for (let i = 1; i < sorted.length; i++) { const d = (new Date(sorted[i].date) - new Date(sorted[i - 1].date)) / 86400000; if (d > 0) { total += d; n++; } } return n > 0 ? Math.round(total / n) : null; }
function coutAnnuelProjecte(arr) { if (arr.length < 2) return null; const sorted = [...arr].sort((a, b) => new Date(a.date) - new Date(b.date)); const nbJours = (new Date(sorted[sorted.length - 1].date) - new Date(sorted[0].date)) / 86400000; if (nbJours < 14) return null; const dep = arr.reduce((s, p) => s + p.total, 0); return Math.round(dep / nbJours * 365); }
// Nombre de mois couverts par les données (du 1er au dernier plein, inclus).
function moisSpan(arr) { if (!arr || !arr.length) return 0; const ds = arr.map(p => new Date(p.date)).filter(d => !isNaN(d)); if (!ds.length) return 0; const min = new Date(Math.min(...ds)), max = new Date(Math.max(...ds)); return (max.getFullYear() - min.getFullYear()) * 12 + (max.getMonth() - min.getMonth()) + 1; }
