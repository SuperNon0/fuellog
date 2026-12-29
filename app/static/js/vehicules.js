/* FuelLog : véhicules et types d'entretien, partagés par les écrans et par Paramètres. */
let vehicules = [];
let currentVehicleId = null;
let entretienTypes = [];

function lireVehiculeMemo() { try { return parseInt(localStorage.getItem('fuellog_vehicule')) || null; } catch (e) { return null; } }
function memoVehicule(id) { try { if (id) localStorage.setItem('fuellog_vehicule', id); else localStorage.removeItem('fuellog_vehicule'); } catch (e) { /* stockage indisponible */ } }
currentVehicleId = lireVehiculeMemo();

async function loadVehicules() { return poserVehicules(await getVehicules()); }
function poserVehicules(liste) {
  vehicules = liste;
  if (!currentVehicleId || !vehicules.some(v => v.id === currentVehicleId)) {
    currentVehicleId = vehicules.length ? vehicules[0].id : null;
    memoVehicule(currentVehicleId);
  }
  return vehicules;
}

async function loadTypes() {
  entretienTypes = await getTypes();
  return entretienTypes;
}
