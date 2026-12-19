/* ===================== Palettisation A400M – logique de l'interface ===================== */
import { Vue3D, couleurPoids } from './vue3d.js';
import { initialiserSeparateurs } from './separateurs.js';
import { dessinerPlanSoute, emplacementsPlan } from './plan_soute.js';

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

const etat = {
  config: null,          // classes, incompatibilités, paramètres par défaut…
  classes: {},           // code -> {libelle, couleur, iata}
  colis: [],             // liste saisie
  parametres: {},
  resultat: null,        // plan calculé de l'avion affiché (etat.avions[etat.avionCourant])
  avions: [],            // plans calculés de chaque avion (« Avion 1 », « Avion 2 »…)
  avionCourant: 0,
  indexColis: {},        // numéro de colis -> {avion, palette} dans la solution finale
  paletteCourante: 'ensemble',
  etape: 'finale',       // étape du pipeline affichée : 'heuristique', 'apres_vnd' ou 'finale'
  mode: 'categories',
  selection: null,       // {numero, palette, groupe} : colis sélectionné (palette null s'il n'est pas placé)
  edition: null,         // index du colis en cours de modification
  perime: false,         // la liste ou les paramètres ont changé depuis le dernier calcul
};
let brouillonIndispo = new Set();   // emplacements déclarés indisponibles dans la boîte de dialogue des paramètres
let brouillonModifies = {};         // emplacements aux caractéristiques propres : numéro -> {masse_max, largeur, longueur, hauteur_max}
const PARAMETRES_OBSOLETES = ['derogation_couloir', 'duree_recherche', 'emballages_ecrasables', 'charge_max_carton',
  'iata_au_bord', 'tare_palette', 'capacite_avion', 'graine', 'moteur'];

let vue = null;
const PRIORITES = { 1: 'AOG', 2: 'Immédiat', 3: 'Urgent', 4: 'Routine' };
const PRIORITES_COURTES = { 1: 'AOG', 2: 'Imm.', 3: 'Urg.', 4: 'Rout.' };
const BOOLEENS = ['fragile', 'non_gerbable', 'munition'];
// Champs qui changent le placement : modifiés après un calcul, le colis quitte sa palette (recalculée seule sans lui)
// et rejoint les colis non placés.
const CHAMPS_PLACEMENT = ['longueur', 'largeur', 'hauteur', 'masse', 'classe', 'fragile', 'non_gerbable', 'munition',
  'priorite', 'destination', 'dat', 'quantite'];
const CHAMPS_INFO = ['commentaire', 'emballage', 'reference'];

// ---------------------------------------------------------------- utilitaires
function notifier(message, erreur = false, html = false) {
  const n = $('#notification');
  if (html) n.innerHTML = message; else n.textContent = message;
  n.className = 'notification' + (erreur ? ' erreur' : '');
  n.hidden = false;
  clearTimeout(notifier._t);
  notifier._t = setTimeout(() => { n.hidden = true; }, erreur ? 9000 : 6000);
}
function echapper(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function nombre(v, dec = 0) {
  return Number(v).toLocaleString('fr-FR', { maximumFractionDigits: dec, minimumFractionDigits: 0 });
}
async function api(route, corps) {
  const rep = await fetch(route, corps === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corps),
  });
  const data = await rep.json();
  if (!rep.ok || data.erreur) throw new Error(data.erreur || `Erreur HTTP ${rep.status}`);
  return data;
}
function sauvegarderLocal() {
  try {
    localStorage.setItem('palettiseur.colis', JSON.stringify(etat.colis));
    localStorage.setItem('palettiseur.parametres.v5', JSON.stringify(etat.parametres));
  } catch (e) { /* stockage indisponible : on ignore */ }
}
function chargerLocal() {
  try {
    const c = localStorage.getItem('palettiseur.colis');
    if (c) etat.colis = JSON.parse(c).map(({ renversable, ...reste }) => reste);
    const p = localStorage.getItem('palettiseur.parametres.v5');
    if (p) etat.parametres = { ...etat.parametres, ...JSON.parse(p) };
    for (const k of PARAMETRES_OBSOLETES) delete etat.parametres[k];
  } catch (e) { /* ignore */ }
}
/** Données de l'étape affichée : palettes, vérification et bilan de cette étape, reste du résultat commun. */
function donnees() {
  const res = etat.resultat;
  if (!res) return null;
  if (etat.etape === 'finale') return res;
  const e = (res.etapes || []).find((x) => x.cle === etat.etape);
  return e && e.palettes ? { ...res, palettes: e.palettes, verification: e.verification, bilan: e.bilan, indicateurs: e.indicateurs } : res;
}
function chipClasse(code) {
  const cl = etat.classes[code];
  if (!code || !cl) return '<span class="chip" title="Colis ordinaire"><span class="puce" style="background:' + (etat.classes['']?.couleur || '#b8c2cc') + '"></span></span>';
  return `<span class="chip" title="${echapper(cl.libelle)}"><span class="puce" style="background:${cl.couleur}"></span>${echapper(code)}</span>`;
}
function libelleEmballage(code) {
  const e = (etat.config.emballages || []).find((x) => x.code === (code || ''));
  return e ? e.libelle : (code || 'Non précisée');
}
function libelleEmballageCourt(code) {
  return code ? libelleEmballage(code).replace(/ \(.*$/, '') : '—';
}
function libelleClasse(code) {
  const cl = etat.classes[code];
  return cl ? cl.libelle : (code || 'Neutre (colis ordinaire)');
}
function libellePriorite(p) { return PRIORITES[p] || PRIORITES[4]; }
/** Caractéristiques de manutention d'un colis, en clair. */
function manutention(c) {
  return [c.fragile ? 'fragile' : '', c.non_gerbable ? 'non gerbable' : '', c.munition ? 'munition' : ''].filter(Boolean);
}
/** Nom de l'avion affiché, ou chaîne vide s'il n'y en a qu'un. */
function prefixeAvion(k = etat.avionCourant) {
  return etat.avions.length > 1 ? `${etat.avions[k]?.nom || `Avion ${k + 1}`} · ` : '';
}

// ---------------------------------------------------------------- formulaire colis
function numeroSuivant() {
  let n = etat.colis.length + 1;
  const existants = new Set(etat.colis.map((c) => c.numero));
  while (existants.has(`C-${String(n).padStart(3, '0')}`)) n++;
  return `C-${String(n).padStart(3, '0')}`;
}
function reinitialiserFormulaire() {
  etat.edition = null;
  $('#titre-formulaire').textContent = 'Nouveau colis';
  $('#btn-ajouter').textContent = '＋ Ajouter le colis';
  $('#btn-annuler-edition').hidden = true;
  $('#formulaire-colis').reset();
  $('#f-numero').value = numeroSuivant();
  $('#f-quantite').value = 1;
  $('#f-dat').value = '';
  $('#f-emballage').value = '';
  $('#f-priorite').value = '4';
  $('#erreur-formulaire').hidden = true;
  majAideClasse();
  majBoutonsDirects();
}
function lireFormulaire() {
  const c = {
    numero: $('#f-numero').value.trim(),
    longueur: parseFloat($('#f-longueur').value),
    largeur: parseFloat($('#f-largeur').value),
    hauteur: parseFloat($('#f-hauteur').value),
    masse: parseFloat($('#f-masse').value),
    fragile: $('#f-fragile').checked,
    emballage: $('#f-emballage').value,
    classe: $('#f-classe').value,
    commentaire: $('#f-commentaire').value.trim(),
    dat: $('#f-dat').value.trim(),
    reference: etat.edition !== null ? (etat.colis[etat.edition].reference || '') : '',
    quantite: Math.max(1, parseInt($('#f-quantite').value || '1', 10)),
    priorite: parseInt($('#f-priorite').value, 10) || 4,
    destination: $('#f-destination').value.trim(),
    non_gerbable: $('#f-non-gerbable').checked,
    munition: $('#f-munition').checked,
  };
  const erreurs = [];
  if (!c.numero) erreurs.push('le numéro est obligatoire');
  for (const [k, lib] of [['longueur', 'la longueur'], ['largeur', 'la largeur'], ['hauteur', 'la hauteur'], ['masse', 'la masse']]) {
    if (!(c[k] > 0)) erreurs.push(`${lib} doit être un nombre positif`);
  }
  const doublon = etat.colis.findIndex((x, i) => x.numero === c.numero && i !== etat.edition);
  if (doublon >= 0) erreurs.push(`le numéro « ${c.numero} » existe déjà`);
  return { colis: c, erreurs };
}
function remplirFormulaire(c) {
  $('#f-numero').value = c.numero;
  $('#f-longueur').value = c.longueur;
  $('#f-largeur').value = c.largeur;
  $('#f-hauteur').value = c.hauteur;
  $('#f-masse').value = c.masse;
  $('#f-emballage').value = c.emballage || '';
  $('#f-fragile').checked = !!c.fragile;
  $('#f-classe').value = c.classe || '';
  $('#f-commentaire').value = c.commentaire || '';
  $('#f-dat').value = c.dat || '';
  $('#f-quantite').value = c.quantite || 1;
  $('#f-priorite').value = String(c.priorite || 4);
  $('#f-destination').value = c.destination || '';
  $('#f-non-gerbable').checked = !!c.non_gerbable;
  $('#f-munition').checked = !!c.munition;
  majAideClasse();
}
/** Choix d'une classe dans le formulaire : un colis IATA est non gerbable et un 1.4S est une munition (modifiable). */
function surChangementClasse() {
  const code = $('#f-classe').value;
  if (etat.classes[code]?.iata) $('#f-non-gerbable').checked = true;
  if (code === '1.4S') $('#f-munition').checked = true;
  majAideClasse();
}
function majAideClasse() {
  const code = $('#f-classe').value;
  const cl = etat.classes[code];
  const aide = $('#aide-classe');
  if (!code || !cl) { aide.textContent = 'Colis ordinaire : aucune contrainte de séparation.'; return; }
  const incomp = (etat.config.incompatibilites[code] || []);
  let txt = cl.description ? cl.description + ' ' : '';
  if (cl.iata) txt += 'Étiquette IATA : le colis reste visible depuis au moins un des deux côtés de la palette. ';
  txt += incomp.length ? `Jamais sur la même palette que : ${incomp.join(', ')}.` : 'Compatible avec toutes les autres classes.';
  aide.textContent = txt;
}
function surSoumission(e) {
  e.preventDefault();
  const { colis, erreurs } = lireFormulaire();
  const zoneErreur = $('#erreur-formulaire');
  if (erreurs.length) { zoneErreur.textContent = 'Corrigez : ' + erreurs.join(' ; ') + '.'; zoneErreur.hidden = false; return; }
  const ajout = etat.edition === null;
  const indice = ajout ? etat.colis.length : etat.edition;
  const ancien = ajout ? null : { ...etat.colis[indice] };
  if (ajout) etat.colis.push(colis); else etat.colis[indice] = colis;
  sauvegarderLocal();
  // Après un calcul, la liste et le chargement restent d'accord : un colis ajouté rejoint les non placés, en bas de la
  // liste, avec les trois façons de les placer ; un colis modifié quitte sa palette (recalculée seule) et les rejoint.
  const calcule = etat.avions.length > 0;
  if (!calcule) marquerPerime();
  else if (!ajout) apresModification(indice, ancien);
  afficherListe();
  if (calcule && ajout) signalerLigne(indice);
  reinitialiserFormulaire();
  $('#f-longueur').focus();
}
/** « Placer sans recalcul » du formulaire : le colis rejoint la liste et le chargement déjà calculé. */
async function surAjoutDirect() {
  const { colis, erreurs } = lireFormulaire();
  const zoneErreur = $('#erreur-formulaire');
  if (erreurs.length) { zoneErreur.textContent = 'Corrigez : ' + erreurs.join(' ; ') + '.'; zoneErreur.hidden = false; return; }
  if (await placerSansRecalcul([colis])) { reinitialiserFormulaire(); $('#f-longueur').focus(); }
}
function majBoutonsDirects() {
  const possible = etat.avions.length > 0 && etat.edition === null;
  $('#btn-ajouter-direct').hidden = !possible;
}

// ---------------------------------------------------------------- liste des colis
function palettesDuColis(c) {
  if (!etat.resultat) return [];
  const nums = c.quantite > 1 ? Array.from({ length: c.quantite }, (_, k) => `${c.numero}-${k + 1}`) : [c.numero];
  const plusieurs = etat.avions.length > 1;
  return nums.map((n) => {
    const i = etat.indexColis[n];
    return i ? (plusieurs ? `A${i.avion + 1}·P${i.palette}` : `P${i.palette}`) : '—';
  });
}
function optionsPriorite(courante, courtes = false) {
  const libelles = courtes ? PRIORITES_COURTES : PRIORITES;
  return Object.keys(PRIORITES).map((k) => `<option value="${k}"${Number(k) === Number(courante || 4) ? ' selected' : ''} title="${PRIORITES[k]}">${libelles[k]}</option>`).join('');
}
function optionsClasse(courante) {
  return etat.config.classes.map((cl) => `<option value="${echapper(cl.code)}"${cl.code === (courante || '') ? ' selected' : ''}>${echapper(cl.code || 'Neutre')}</option>`).join('');
}
function couleurClasse(code) {
  return etat.classes[code]?.couleur || etat.classes['']?.couleur || '#b8c2cc';
}
function majTotaux() {
  let masse = 0, volume = 0, nb = 0;
  for (const c of etat.colis) {
    const q = c.quantite || 1;
    masse += c.masse * q; volume += c.longueur * c.largeur * c.hauteur * q / 1e6; nb += q;
  }
  $('#compteur-colis').textContent = nb;
  $('#liste-vide').hidden = etat.colis.length > 0;
  $('#masse-totale').textContent = `${nombre(masse, 1)} kg`;
  $('#volume-total').textContent = `${nombre(volume, 2)} m³`;
}
function marquerPerime() {
  if (!etat.resultat) return;
  etat.perime = true;
  $('#bilan-perime').hidden = false;
}
/** Le colis d'une ligne est-il dans le chargement calculé (sur une palette ou parmi les non placés d'un avion) ? */
function dansLeChargement(c) {
  const unites = new Set(unitesDeLigne(c));
  return [...unites].some((n) => etat.indexColis[n])
    || etat.avions.some((a) => (a.non_places || []).some((x) => unites.has(x.colis.numero)));
}
/** Une ligne vient d'être modifiée après un calcul (``ancien`` : ses valeurs d'avant). Si un champ qui change le
 *  placement a changé, ses unités quittent leur palette, recalculée seule sans elles, et le colis rejoint les non
 *  placés ; sinon (numéro, commentaire…), le chargement est seulement mis à jour. */
function apresModification(i, ancien) {
  const c = etat.colis[i];
  const change = CHAMPS_PLACEMENT.some((ch) => (ancien[ch] ?? valeurDefaut(ch)) !== (c[ch] ?? valeurDefaut(ch)));
  if (change && dansLeChargement(ancien)) {
    retirerDuChargement(unitesDeLigne(ancien), unitesDeLigne(c).map((n) => ({ ...c, numero: n, quantite: 1 })),
      `Colis ${c.numero} modifié`);
  } else if (!change) {
    synchroniserInfos(ancien, c);
  }
}
/** Numéro, commentaire, emballage ou référence changés : mêmes valeurs dans le chargement, sans recalcul. */
function synchroniserInfos(ancien, c) {
  const anciennes = unitesDeLigne(ancien), nouvelles = unitesDeLigne(c);
  const correspondance = Object.fromEntries(anciennes.map((n, k) => [n, nouvelles[k] ?? n]));
  let touche = false;
  for (const a of etat.avions) {
    const colisDuChargement = [...a.palettes.flatMap((pal) => pal.placements.map((p) => p.colis)), ...(a.non_places || []).map((x) => x.colis)];
    for (const x of colisDuChargement) {
      if (!(x.numero in correspondance)) continue;
      x.numero = correspondance[x.numero];
      for (const ch of CHAMPS_INFO) x[ch] = c[ch] ?? '';
      touche = true;
    }
  }
  if (!touche) return;
  indexerColis();
  if (etat.selection && correspondance[etat.selection.numero]) etat.selection = null;
  afficherVue();
}
/** Retraits après un calcul, l'un après l'autre (chacun part du chargement laissé par le précédent). */
let fileRetraits = Promise.resolve();
let titreAvancement = '';
function retirerDuChargement(numeros, aReplacer, titre) {
  fileRetraits = fileRetraits.then(() => executerRetrait(numeros, aReplacer, titre));
  return fileRetraits;
}
/** Retire des unités du chargement : chaque palette qui les portait est confectionnée de nouveau, seule, sans elles
 *  (méthode du notebook, en arrière-plan) ; les autres palettes ne changent pas. ``aReplacer`` : unités modifiées,
 *  remises parmi les non placés. */
async function executerRetrait(numeros, aReplacer, titre) {
  if (!etat.avions.length) return;
  const boutons = ['#btn-optimiser', '#btn-ajouter-direct'].map((s) => $(s)).filter(Boolean).concat($$('[data-non-places]'));
  boutons.forEach((b) => { b.disabled = true; });
  $('#chargement').hidden = false;
  decalageAvions = 0;
  titreAvancement = `${titre} : recalcul de sa palette · `;
  afficherAvancement({ libelle: 'Préparation', phase: 'preparation', ecoule: 0, ecoule_phase: 0, budget: etat.parametres.temps_limite });
  try {
    const dem = await api('/api/retirer_demarrer', { avions: etat.avions, numeros, a_replacer: aReplacer });
    const rep = await attendreCalcul(dem.id);
    const perime = etat.perime;
    garderFocusListe(() => installerAvions(rep.avions, etat.avionCourant));
    etat.perime = perime;
    $('#bilan-perime').hidden = !perime;
    const r = rep.retrait;
    const modes = { recalculee: 'recalculée seule', retrait: 'disposition gardée, sans lui', vide: 'vide, retirée' };
    const pals = r.palettes.map((x) => `${etat.avions.length > 1 ? `A${x.avion}·` : ''}P${x.palette} ${modes[x.mode]}`);
    notifier(`${titre} : retiré du chargement` + (pals.length ? ` (${pals.join(', ')})` : '')
      + (aReplacer.length ? ', à replacer en bas de la liste' : '') + '. Les autres palettes n\'ont pas changé.');
  } catch (e) {
    notifier(`${titre} : retrait impossible (${e.message}).`, true);
  } finally {
    titreAvancement = '';
    $('#chargement').hidden = true;
    boutons.forEach((b) => { b.disabled = false; });
    majBoutonsDirects();
  }
}
/** Redessine sans faire perdre la case de la liste en cours de saisie. */
function garderFocusListe(redessiner) {
  const actif = document.activeElement;
  const tr = actif?.closest?.('#table-colis tr.ligne-colis');
  const champ = actif?.dataset?.champ;
  redessiner();
  if (tr && champ && !document.body.contains(actif)) {
    $(`#table-colis tr.ligne-colis[data-index="${tr.dataset.index}"] [data-champ="${champ}"]`)?.focus();
  }
}
/** Unités d'une ligne de la liste (une ligne de quantité 3 « A » donne A-1, A-2 et A-3, comme pour le calcul). */
function unitesDeLigne(c) {
  const q = c.quantite || 1;
  return q > 1 ? Array.from({ length: q }, (_, k) => `${c.numero}-${k + 1}`) : [c.numero];
}
/** Ligne de la liste qui porte ce numéro de colis (ou d'unité), -1 sinon. */
function indexLigne(numero) {
  if (numero === null || numero === undefined) return -1;
  const exact = etat.colis.findIndex((c) => c.numero === numero);
  return exact >= 0 ? exact : etat.colis.findIndex((c) => unitesDeLigne(c).includes(numero));
}
/** Raison donnée par le dernier calcul pour chaque colis non placé. */
function motifsNonPlaces() {
  const m = {};
  for (const a of etat.avions) for (const n of a.non_places || []) m[n.colis.numero] = n.motif;
  return m;
}
/** Unités pas encore placées (colis ajoutés ou modifiés après le calcul, ou restés sans place), une par colis, prêtes à envoyer. */
function unitesNonPlacees() {
  const res = [];
  for (const c of etat.colis) for (const n of unitesDeLigne(c)) if (!etat.indexColis[n]) res.push({ ...c, numero: n, quantite: 1 });
  return res;
}
function afficherListe() {
  const corps = $('#table-colis tbody');
  corps.innerHTML = '';
  const choisie = etat.selection ? indexLigne(etat.selection.numero) : -1;
  const motifs = etat.avions.length ? motifsNonPlaces() : {};
  const lignes = etat.colis.map((c, i) => ({ c, i, pals: palettesDuColis(c) }));
  // Après un calcul, les colis non placés (ou en partie) vont en bas, sous une ligne qui les sépare des colis placés.
  const nonPlaces = etat.avions.length ? lignes.filter((l) => l.pals.includes('—')) : [];
  const places = nonPlaces.length ? lignes.filter((l) => !l.pals.includes('—')) : lignes;
  for (const l of places) corps.appendChild(ligneColis(l, choisie, motifs));
  if (nonPlaces.length) {
    corps.appendChild(enteteNonPlaces(nonPlaces));
    for (const l of nonPlaces) corps.appendChild(ligneColis(l, choisie, motifs));
  }
  majTotaux();
}
/** En-tête du groupe des non placés : nombre de colis et les trois façons de les placer. */
function enteteNonPlaces(lignes) {
  const unites = lignes.reduce((s, l) => s + l.pals.filter((p) => p === '—').length, 0);
  const tr = document.createElement('tr');
  tr.className = 'entete-non-places';
  tr.innerHTML = `<td colspan="15"><div class="non-places-tete">
    <span class="titre-non-places"><strong>Non placés : ${unites} colis</strong> · ajoutés ou modifiés après le calcul, ou restés sans place</span>
    <span class="actions-non-places">
      <button type="button" class="secondaire petit" data-non-places="recalculer" title="Refaire tout le calcul avec tous les colis de la liste : les palettes peuvent toutes changer">↻ Refaire le calcul</button>
      <button type="button" class="secondaire petit" data-non-places="sans-recalcul" title="Placer ces colis là où ils tiennent, sans calcul : d'abord sur les palettes existantes, puis sur une nouvelle palette d'un emplacement libre">⤓ Placer sans recalcul</button>
      <button type="button" class="secondaire petit" data-non-places="optimiser" title="Confectionner pour ces colis de nouvelles palettes optimisées (méthode du notebook) sur les emplacements libres : les palettes déjà calculées ne changent pas">⚙ Optimiser sans toucher aux palettes calculées</button>
    </span></div></td>`;
  return tr;
}
function ligneColis({ c, i, pals }, choisie, motifs) {
    const q = c.quantite || 1;
    const tr = document.createElement('tr');
    const nonPlace = etat.avions.length > 0 && pals.includes('—');
    tr.className = 'ligne-colis' + (nonPlace ? ' non-place' : '') + (i === choisie ? ' selectionnee' : '');
    tr.dataset.index = i;
    const motif = unitesDeLigne(c).map((n) => motifs[n]).find(Boolean)
      || 'pas encore placé : ajouté après le calcul (choix en tête des colis non placés)';
    const palTxt = pals.length ? [...new Set(pals)].map((p) => (p === '—' ? `<span class="danger" title="${echapper(motif)}">non placé</span>` : p)).join(', ') : '';
    const info = [c.commentaire, c.emballage ? `emballage : ${libelleEmballage(c.emballage)}` : '', c.reference ? `n° de série ${c.reference}` : ''].filter(Boolean).join(' · ');
    const nb = (champ, valeur, pas, min, titre) => `<td class="c-nb"><input class="edit" type="number" data-champ="${champ}" value="${valeur}" step="${pas}" min="${min}" aria-label="${titre}" title="${titre}"></td>`;
    tr.innerHTML = `
      <td class="c-num"><span class="puce" style="background:${couleurClasse(c.classe)}" title="${echapper(libelleClasse(c.classe))}"></span><input class="edit" type="text" data-champ="numero" value="${echapper(c.numero)}" aria-label="Numéro" title="${echapper(info || 'Numéro du colis')}"></td>
      <td class="c-qte"><input class="edit" type="number" data-champ="quantite" value="${q}" step="1" min="1" aria-label="Quantité" title="Quantité"></td>
      ${nb('longueur', c.longueur, 0.5, 0.1, 'Longueur (cm)')}${nb('largeur', c.largeur, 0.5, 0.1, 'Largeur (cm)')}${nb('hauteur', c.hauteur, 0.5, 0.1, 'Hauteur (cm)')}${nb('masse', c.masse, 0.1, 0.1, 'Masse (kg)')}
      <td class="c-classe"><select class="edit" data-champ="classe" aria-label="Classe" title="${echapper(libelleClasse(c.classe))}">${optionsClasse(c.classe)}</select></td>
      <td class="c-case"><input type="checkbox" data-champ="fragile" aria-label="Fragile" title="Fragile : rien dessus"${c.fragile ? ' checked' : ''}></td>
      <td class="c-case"><input type="checkbox" data-champ="non_gerbable" aria-label="Non gerbable" title="Non gerbable : le colis reste debout"${c.non_gerbable ? ' checked' : ''}></td>
      <td class="c-case"><input type="checkbox" data-champ="munition" aria-label="Munition" title="Munition : chargée en dernier, au sol sur un bord"${c.munition ? ' checked' : ''}></td>
      <td class="c-prio"><select class="edit" data-champ="priorite" aria-label="Priorité" title="${libellePriorite(c.priorite)}">${optionsPriorite(c.priorite, true)}</select></td>
      <td class="c-dest"><input class="edit" type="text" data-champ="destination" list="liste-oaci" value="${echapper(c.destination || '')}" placeholder="—" aria-label="Destination" title="${echapper(c.destination ? libelleDestination(c.destination) : 'Destination')}"></td>
      <td class="c-dat"><input class="edit" type="text" data-champ="dat" value="${echapper(c.dat || '')}" placeholder="—" aria-label="DAT" title="DAT"></td>
      <td class="c-palette">${palTxt}</td>
      <td class="actions-ligne"><button class="lien" data-action="editer" title="Modifier tous les champs (commentaire, emballage…)">✎</button><button class="lien danger" data-action="supprimer" title="Supprimer">🗑</button></td>`;
    return tr;
}
/** Met en évidence la ligne du colis sélectionné, sans redessiner la liste (la case en cours de saisie garde le focus). */
function marquerSelectionListe(defiler = false) {
  const i = etat.selection ? indexLigne(etat.selection.numero) : -1;
  for (const tr of $$('#table-colis tr.ligne-colis')) tr.classList.toggle('selectionnee', Number(tr.dataset.index) === i);
  if (defiler && i >= 0) $(`#table-colis tr.ligne-colis[data-index="${i}"]`)?.scrollIntoView({ block: 'nearest' });
}
/** Fait défiler la liste jusqu'à une ligne et la fait clignoter (colis qui vient d'être ajouté). */
function signalerLigne(i) {
  const tr = $(`#table-colis tr.ligne-colis[data-index="${i}"]`);
  if (!tr) return;
  tr.scrollIntoView({ block: 'nearest' });
  tr.classList.add('nouvelle');
  setTimeout(() => tr.classList.remove('nouvelle'), 2400);
}
function valeurDefaut(champ) {
  if (champ === 'quantite') return 1;
  if (champ === 'priorite') return 4;
  return BOOLEENS.includes(champ) ? false : '';
}
function erreurListe(message) {
  const z = $('#erreur-liste');
  z.textContent = message || '';
  z.hidden = !message;
  clearTimeout(erreurListe._t);
  if (message) erreurListe._t = setTimeout(() => { z.hidden = true; }, 6000);
}
/** Vérifie la valeur saisie dans une case de la liste ; retourne la valeur à enregistrer ou lève une erreur lisible. */
function valeurChamp(champ, el, i, liste = etat.colis) {
  const brut = el.type === 'checkbox' ? el.checked : el.value.trim();
  if (BOOLEENS.includes(champ)) return !!brut;
  if (['classe', 'dat', 'destination', 'emballage', 'commentaire'].includes(champ)) return String(brut);
  if (champ === 'priorite') return parseInt(brut, 10) || 4;
  if (champ === 'numero') {
    if (!brut) throw new Error('le numéro est obligatoire');
    if (liste.some((x, k) => k !== i && x.numero === brut)) throw new Error(`le numéro « ${brut} » existe déjà`);
    return brut;
  }
  const v = parseFloat(String(brut).replace(',', '.'));
  const noms = { longueur: 'la longueur', largeur: 'la largeur', hauteur: 'la hauteur', masse: 'la masse', quantite: 'la quantité' };
  if (!(v > 0)) throw new Error(`${noms[champ]} doit être un nombre positif`);
  if (champ === 'quantite') {
    if (!Number.isInteger(v)) throw new Error('la quantité doit être un nombre entier');
    return v;
  }
  return v;
}
function surModifListe(e) {
  const el = e.target.closest('[data-champ]');
  const tr = e.target.closest('tr.ligne-colis');
  if (!el || !tr) return;
  const i = parseInt(tr.dataset.index, 10);
  const champ = el.dataset.champ;
  const c = etat.colis[i];
  try {
    const valeur = valeurChamp(champ, el, i);
    if (valeur === (c[champ] ?? valeurDefaut(champ))) { erreurListe(''); return; }
    const ancienNumero = c.numero;
    const ancien = { ...c };
    c[champ] = valeur;
    erreurListe('');
    if (champ === 'classe') {
      const puce = tr.querySelector('.puce');
      puce.style.background = couleurClasse(valeur); puce.title = libelleClasse(valeur);
      el.title = libelleClasse(valeur);
    }
    if (champ === 'priorite') el.title = libellePriorite(valeur);
    if (champ === 'numero' && etat.selection && indexLigne(etat.selection.numero) === -1 && ancienNumero !== valeur) {
      etat.selection = null; vue.selectionner(null); afficherInfoColis(null);
    }
    if (etat.edition === i) remplirFormulaire(c);
    sauvegarderLocal(); majTotaux();
    if (etat.avions.length) apresModification(i, ancien); else marquerPerime();
  } catch (erreur) {
    // valeur refusée : on remet l'ancienne et on le signale un instant
    const ancien = el.type === 'checkbox' ? !el.checked : (c[champ] ?? '');
    if (el.type === 'checkbox') el.checked = ancien; else el.value = ancien;
    el.classList.add('invalide');
    setTimeout(() => el.classList.remove('invalide'), 1600);
    erreurListe(`Colis ${c.numero} : ${erreur.message}.`);
  }
}
function surToucheListe(e) {
  const el = e.target.closest('input.edit');
  const tr = e.target.closest('tr.ligne-colis');
  if (!el || !tr) return;
  if (e.key === 'Enter') {
    e.preventDefault();
    let voisine = tr;
    do { voisine = e.shiftKey ? voisine.previousElementSibling : voisine.nextElementSibling; } while (voisine && !voisine.classList.contains('ligne-colis'));
    const suivante = voisine?.querySelector(`[data-champ="${el.dataset.champ}"]`);
    el.blur();                                  // valide la case (événement change), puis passe au colis suivant
    if (suivante) { suivante.focus(); suivante.select?.(); }
  } else if (e.key === 'Escape') {
    e.stopPropagation();
    const c = etat.colis[parseInt(tr.dataset.index, 10)];
    el.value = c[el.dataset.champ] ?? valeurDefaut(el.dataset.champ);
    el.blur();
  }
}
function surClicListe(e) {
  const choix = e.target.closest('[data-non-places]');
  if (choix) { actionNonPlaces(choix.dataset.nonPlaces); return; }
  const tr = e.target.closest('tr.ligne-colis');
  if (!tr) return;
  const i = parseInt(tr.dataset.index, 10);
  const action = e.target.dataset.action;
  if (action === 'supprimer') {
    const [c] = etat.colis.splice(i, 1);
    if (etat.edition === i) reinitialiserFormulaire();
    else if (etat.edition !== null && etat.edition > i) etat.edition -= 1;
    if (etat.selection && unitesDeLigne(c).includes(etat.selection.numero)) {
      etat.selection = null; vue.selectionner(null); afficherInfoColis(null);
    }
    sauvegarderLocal(); afficherListe();
    // Après un calcul, le colis quitte aussi le chargement : sa palette est recalculée seule, les autres ne changent pas.
    if (etat.avions.length && dansLeChargement(c)) retirerDuChargement(unitesDeLigne(c), [], `Colis ${c.numero} supprimé`);
    else if (!etat.avions.length) marquerPerime();
    return;
  }
  if (action === 'editer') {
    etat.edition = i;
    majBoutonsDirects();
    remplirFormulaire(etat.colis[i]);
    $('#titre-formulaire').textContent = `Modifier le colis ${etat.colis[i].numero}`;
    $('#btn-ajouter').textContent = '✔ Enregistrer les modifications';
    $('#btn-annuler-edition').hidden = false;
    $('#f-longueur').focus();
    return;
  }
  // Clic n'importe où sur la ligne, cases à saisir comprises : le colis est mis en surbrillance dans la vue 3D.
  selectionnerLigne(i);
}
/** Une case de la liste prend le focus (clic, Tab, Entrée) : son colis est mis en surbrillance dans la vue 3D. */
function surFocusListe(e) {
  const tr = e.target.closest('tr.ligne-colis');
  if (tr && e.target.closest('input, select')) selectionnerLigne(parseInt(tr.dataset.index, 10));
}
/** Sélectionne le colis d'une ligne de la liste : surbrillance dans la vue 3D (toutes ses unités placées sur la palette
 *  affichée), fiche du colis à droite. La liste n'est pas redessinée : la case cliquée garde le focus. */
function selectionnerLigne(i) {
  const c = etat.colis[i];
  if (!c) return;
  if (etat.selection && indexLigne(etat.selection.numero) === i) return;      // déjà sélectionné
  const placees = unitesDeLigne(c).filter((n) => etat.indexColis[n]);
  if (!placees.length) {                       // pas (encore) placé : rien à montrer dans la vue 3D
    etat.selection = { numero: unitesDeLigne(c)[0], palette: null, groupe: [] };
    vue.selectionner(null);
    afficherInfoNonPlace(c);
    marquerSelectionListe();
    return;
  }
  const actif = document.activeElement;
  if (etat.resultat && etat.etape !== 'finale') changerEtape('finale');
  selectionnerColis(placees[0], null, true, placees);
  // Si la liste a été redessinée (changement d'avion), la même case reprend le focus.
  if (actif?.dataset?.champ && !document.body.contains(actif)) {
    $(`#table-colis tr.ligne-colis[data-index="${i}"] [data-champ="${actif.dataset.champ}"]`)?.focus();
  }
}
/** Fiche d'un colis non placé (à droite) : ses caractéristiques et la raison. */
function afficherInfoNonPlace(c) {
  const motifs = motifsNonPlaces();
  const motif = unitesDeLigne(c).map((n) => motifs[n]).find(Boolean)
    || (etat.avions.length ? 'ajouté après le calcul : choisissez comment le placer en tête des colis non placés' : 'aucun calcul pour l\'instant');
  $('#contenu-colis').innerHTML = `<div class="fiche-info"><dl>
    <dt>Numéro</dt><dd><strong>${echapper(c.numero)}</strong>${(c.quantite || 1) > 1 ? ` × ${c.quantite}` : ''} · <span class="danger">non placé</span></dd>
    <dt>Dimensions</dt><dd>${nombre(c.longueur, 1)} × ${nombre(c.largeur, 1)} × ${nombre(c.hauteur, 1)} cm</dd>
    <dt>Masse</dt><dd>${nombre(c.masse, 1)} kg</dd>
    <dt>Classe</dt><dd>${chipClasse(c.classe)} ${echapper(libelleClasse(c.classe))}</dd>
    <dt>Raison</dt><dd>${echapper(motif)}</dd>
  </dl></div>`;
}
/** Les trois choix en tête des colis non placés. */
async function actionNonPlaces(action) {
  if (action === 'recalculer') { await optimiser(); return; }
  const unites = unitesNonPlacees();
  if (!unites.length) { notifier('Tous les colis de la liste sont placés.'); return; }
  if (action === 'sans-recalcul') await placerSansRecalcul(unites, true);
  else if (action === 'optimiser') await placerEnOptimisant(unites);
}

// ---------------------------------------------------------------- paramètres
function ouvrirParametres() {
  const form = $('#form-parametres');
  for (const el of form.querySelectorAll('[data-param]')) {
    const k = el.dataset.param; const v = etat.parametres[k];
    if (el.type === 'checkbox') el.checked = !!v;
    else if (el.dataset.pourcent) el.value = Math.round(v * 100);
    else el.value = v;
  }
  brouillonIndispo = new Set((etat.parametres.emplacements_indisponibles || []).map(Number));
  brouillonModifies = JSON.parse(JSON.stringify(etat.parametres.emplacements_modifies || {}));
  majAidePassagers();
  majAideLargeurUtile();
  majZoneModifiees();
  majPlanParametres();
  $('#dlg-parametres').showModal();
}
function lireParametres() {
  const p = { ...etat.parametres };
  for (const el of $('#form-parametres').querySelectorAll('[data-param]')) {
    const k = el.dataset.param;
    if (el.type === 'checkbox') p[k] = el.checked;
    else if (el.tagName === 'SELECT' || el.type === 'text') p[k] = el.value.trim();
    else if (el.dataset.pourcent) p[k] = parseFloat(el.value) / 100;
    else p[k] = parseFloat(el.value);
  }
  p.emplacements_indisponibles = [...brouillonIndispo].sort((a, b) => a - b);
  p.emplacements_modifies = brouillonModifies;
  return p;
}
function majAideLargeurUtile() {
  const val = (k) => parseFloat($(`[data-param=${k}]`).value) || 0;
  const axe = $('[data-param=axe_cotes]').value === 'x' ? 'x' : 'y';
  const couloir = val('reduction_couloir');
  const r = 2 * couloir;
  const ux = val('largeur_palette') - (axe === 'x' ? r : 0), uy = val('longueur_palette') - (axe === 'y' ? r : 0);
  $('#aide-largeur-utile').textContent = couloir > 0
    ? `Zone utile d'une palette de soute : ${nombre(ux)} × ${nombre(uy)} cm (x × y) : couloir de ${nombre(couloir)} cm de chaque côté, sur l'axe ${axe}.`
    : `Zone utile d'une palette de soute : ${nombre(ux)} × ${nombre(uy)} cm (x × y), sans couloir (comme le notebook).`;
}
function majAidePassagers() {
  const pax = parseInt($('[data-param=passagers]').value || '0', 10);
  let positions = 0;
  for (const v of etat.config.versions_avion) { if (pax <= v.passagers_max) { positions = v.palettes; break; } }
  $('#aide-passagers').textContent = pax > 116 ? 'Plus de 116 passagers : aucun emplacement de palette (version tout passagers).'
    : `Version A400M : ${positions} emplacement(s) de palette au plus pour ${pax} passager(s) ; les sièges prennent les emplacements de l'avant.`;
}
/** Caractéristiques de la zone d'un emplacement, d'après les champs de la boîte de dialogue. */
function valeursZone(numero) {
  const v = (k) => parseFloat($(`[data-param=${k}]`).value) || 0;
  return numero > (etat.parametres.positions_soute || 7)
    ? { masse_max: v('masse_max_rampe'), largeur: v('largeur_rampe'), longueur: v('longueur_rampe'), hauteur_max: v('hauteur_max_rampe') }
    : { masse_max: v('masse_max_soute'), largeur: v('largeur_palette'), longueur: v('longueur_palette'), hauteur_max: v('hauteur_max') };
}
/** Plan de la soute dans la boîte de dialogue : reflète les valeurs en cours de saisie. */
function majPlanParametres() {
  const p = lireParametres();
  const emps = emplacementsPlan(p, etat.config.versions_avion);
  dessinerPlanSoute($('#plan-parametres'), emps, { surClic: basculerEmplacement });
  const libres = emps.filter((e) => e.etat === 'libre');
  const nS = libres.filter((e) => e.zone === 'soute').length, nR = libres.filter((e) => e.zone === 'rampe').length;
  const indispo = emps.filter((e) => e.etat === 'indisponible').length, sieges = emps.filter((e) => e.etat === 'passagers').length;
  const modifies = emps.filter((e) => e.modifie).length;
  $('#aide-plan').textContent = `${libres.length} emplacement(s) libre(s) : ${nS} en soute et ${nR} sur la rampe.`
    + (indispo ? ` ${indispo} indisponible(s).` : '') + (sieges ? ` ${sieges} pris par les sièges des passagers.` : '')
    + (modifies ? ` ${modifies} emplacement(s) aux caractéristiques propres (≠).` : '');
}
function basculerEmplacement(e) {
  if (e.etat === 'passagers') { notifier('Cet emplacement est pris par les sièges : réduisez le nombre de passagers pour le libérer.'); return; }
  if (brouillonIndispo.has(e.numero)) brouillonIndispo.delete(e.numero); else brouillonIndispo.add(e.numero);
  majPlanParametres();
}
/** « Palettes identiques » : décochée, on choisit les emplacements dont on modifie les caractéristiques. */
function majZoneModifiees() {
  const identiques = $('#case-identiques').checked;
  const zone = $('#zone-modifiees');
  zone.hidden = identiques;
  if (identiques) return;
  const total = (etat.parametres.positions_soute || 7) + (etat.parametres.positions_rampe || 2);
  $('#choix-emplacements').innerHTML = Array.from({ length: total }, (_, k) => k + 1).map((n) => {
    const rampe = n > (etat.parametres.positions_soute || 7);
    return `<label class="case choix${rampe ? ' rampe' : ''}" title="Emplacement ${n} (${rampe ? 'rampe' : 'soute'})"><input type="checkbox" data-emplacement="${n}"${brouillonModifies[n] ? ' checked' : ''}> ${n}</label>`;
  }).join('');
  const modifies = Object.keys(brouillonModifies).map(Number).sort((a, b) => a - b);
  const champ = (n, cle, lib, v) => `<label>${lib}<input type="number" step="any" min="0" data-slot="${n}" data-champ-slot="${cle}" value="${v ?? ''}"></label>`;
  $('#champs-emplacements').innerHTML = modifies.length ? modifies.map((n) => {
    const m = brouillonModifies[n];
    return `<div class="ligne-emplacement"><strong>Emplacement ${n}</strong>
      ${champ(n, 'masse_max', 'Charge max (kg)', m.masse_max)}${champ(n, 'largeur', 'L (cm)', m.largeur)}${champ(n, 'longueur', 'W (cm)', m.longueur)}${champ(n, 'hauteur_max', 'H (cm)', m.hauteur_max)}</div>`;
  }).join('') : '<p class="aide">Aucun emplacement modifié : tous gardent les caractéristiques de leur zone.</p>';
}
function surChoixEmplacement(e) {
  const n = e.target.dataset.emplacement;
  if (!n) return;
  if (e.target.checked) brouillonModifies[n] = valeursZone(Number(n)); else delete brouillonModifies[n];
  majZoneModifiees();
  majPlanParametres();
}
function surChampEmplacement(e) {
  const n = e.target.dataset.slot, cle = e.target.dataset.champSlot;
  if (!n || !cle || !brouillonModifies[n]) return;
  brouillonModifies[n][cle] = parseFloat(e.target.value);
  if (Number.isNaN(brouillonModifies[n][cle])) delete brouillonModifies[n][cle];
}
function appliquerReglesProjet() {
  const champ = (k) => $(`[data-param=${k}]`);
  champ('reduction_couloir').value = 14;
  champ('facteur_masse').value = 1;
  majAideLargeurUtile();
}

// ---------------------------------------------------------------- optimisation
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
function duree(s) {
  s = Math.max(0, Math.round(s));
  return s >= 60 ? `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, '0')} s` : `${s} s`;
}
let decalageAvions = 0;   // numéro du premier avion du calcul en cours, moins un (avions supplémentaires)
function afficherAvancement(e) {
  const barre = $('#chargement-barre');
  const phase = $('#chargement-phase');
  const temps = $('#chargement-temps');
  const total = (e.avions || 1) + decalageAvions;
  const avion = total > 1 ? `Avion ${(e.avion || 1) + decalageAvions} sur ${total} · ` : '';
  phase.innerHTML = `<strong>${echapper(titreAvancement + avion + e.libelle)}</strong>`;
  if (e.phase === 'vnd' && e.budget_phase) {
    const part = Math.min(1, e.ecoule_phase / e.budget_phase);
    barre.className = ''; barre.style.width = `${Math.round(part * 100)}%`;
    temps.textContent = `VND : ${duree(e.ecoule_phase)} sur ${duree(e.budget_phase)} de budget (elle s'arrête avant si plus rien ne s'améliore) · temps total ${duree(e.ecoule)}`;
  } else {
    barre.className = 'indeterminee'; barre.style.width = '';
    temps.textContent = `Temps écoulé : ${duree(e.ecoule)} · budget de la VND : ${duree(e.budget)}`;
  }
}
/** Interroge le serveur jusqu'à la fin du calcul, en affichant la phase en cours. */
async function attendreCalcul(id) {
  let echecs = 0;
  for (;;) {
    await pause(500);
    let e;
    try { e = await api(`/api/optimiser_etat?id=${encodeURIComponent(id)}`); echecs = 0; } catch (erreur) {
      if (++echecs >= 4) throw erreur;
      continue;
    }
    if (e.etat === 'termine') return e.resultat;
    if (e.etat === 'erreur') throw new Error(e.erreur);
    afficherAvancement(e);
  }
}
/** Calcul sommaire du nombre d'avions (10 s au plus), avec le compteur de temps affiché sur la vue 3D. */
async function estimerAvions(colis) {
  const debut = Date.now();
  const tic = () => afficherAvancement({ libelle: 'Estimation sommaire du nombre d\'avions (10 s au plus)', phase: 'estimation',
    ecoule: (Date.now() - debut) / 1000, budget: etat.parametres.temps_limite });
  tic();
  const minuteur = setInterval(tic, 500);
  try { return await api('/api/estimer_avions', { colis, parametres: etat.parametres }); } finally { clearInterval(minuteur); }
}
/** Lance le calcul sur les avions donnés et attend son résultat ({avions, excedent, journal}). */
async function calculerAvions(colis, avions) {
  afficherAvancement({ libelle: 'Préparation des colis', phase: 'preparation', ecoule: 0, ecoule_phase: 0, budget: etat.parametres.temps_limite, avions: avions.length });
  const dem = await api('/api/optimiser_demarrer', { colis, parametres: etat.parametres, avions });
  return attendreCalcul(dem.id);
}
function indexerColis() {
  etat.indexColis = {};
  etat.avions.forEach((a, k) => {
    for (const pal of a.palettes) for (const p of pal.placements) etat.indexColis[p.colis.numero] = { avion: k, palette: pal.numero };
  });
}
/** Installe les plans calculés et rafraîchit tout l'affichage. */
function installerAvions(avions, avionCourant = 0) {
  etat.avions = avions;
  etat.avionCourant = Math.max(0, Math.min(avionCourant, avions.length - 1));
  etat.resultat = avions[etat.avionCourant] || null;
  indexerColis();
  etat.selection = null;
  etat.etape = 'finale';
  etat.paletteCourante = etat.resultat && etat.resultat.palettes.length === 1 ? 1 : 'ensemble';
  afficherTout();
}
function afficherTout() {
  afficherAvions(); afficherEtapes(); afficherJournal(); afficherOnglets(); afficherVue(); afficherBilan();
  afficherQualite(); afficherMessages(); afficherListe(); afficherInfoColis(null); majBoutonsDirects();
}
function changerAvion(k) {
  if (k === etat.avionCourant || !etat.avions[k]) return;
  etat.avionCourant = k;
  etat.resultat = etat.avions[k];
  etat.selection = null;
  etat.etape = 'finale';
  etat.paletteCourante = etat.resultat.palettes.length === 1 ? 1 : 'ensemble';
  afficherTout();
}
function resumeCalcul() {
  const pal = etat.avions.reduce((s, a) => s + a.palettes.length, 0);
  const places = etat.avions.reduce((s, a) => s + a.bilan.colis_places, 0);
  const non = etat.avions.reduce((s, a) => s + a.non_places.length, 0);
  const err = etat.avions.reduce((s, a) => s + a.verification.filter((m) => m.niveau === 'erreur').length, 0);
  const duree_ = etat.avions.reduce((s, a) => s + (a.duree || 0), 0);
  return { texte: `${etat.avions.length > 1 ? `${etat.avions.length} avions, ` : ''}${pal} palette(s), ${places} colis placés`
    + (non ? `, ${non} non placé(s)` : '') + ` · calcul en ${duree(duree_)}` + (err ? ` · ${err} erreur(s) à corriger` : ''), err };
}
async function optimiser() {
  if (!etat.colis.length) { notifier('Ajoutez d\'abord des colis.', true); return; }
  $('#btn-optimiser').disabled = true;
  $('#chargement').hidden = false;
  try {
    decalageAvions = 0;
    const estimation = await estimerAvions(etat.colis);
    $('#chargement').hidden = true;
    const avions = await demanderAvions({ estimation, nombre: estimation.avions });
    if (!avions) return;
    $('#chargement').hidden = false;
    const res = await calculerAvions(etat.colis, avions);
    etat.perime = false;
    $('#bilan-perime').hidden = true;
    installerAvions(res.avions.map((a, k) => ({ ...a, nom: a.nom || `Avion ${k + 1}` })));
    const r = resumeCalcul();
    notifier(r.texte, r.err > 0);
    if (res.excedent && res.excedent.length) {
      $('#chargement').hidden = true;
      await proposerAvionsSupplementaires(res.excedent);
    }
  } catch (e) {
    notifier('Échec du calcul : ' + e.message, true);
  } finally {
    $('#chargement').hidden = true;
    $('#btn-optimiser').disabled = false;
    decalageAvions = 0;
  }
}
/** Colis restés sans place après le dernier avion : on propose d'autres avions (caractéristiques par défaut, modifiables). */
async function proposerAvionsSupplementaires(excedent) {
  let reste = excedent;
  while (reste.length) {
    $('#chargement').hidden = false;
    const estimation = await estimerAvions(reste);
    $('#chargement').hidden = true;
    const n = etat.avions.length;
    const avions = await demanderAvions({ estimation, nombre: estimation.avions, excedent: reste.length, premier: n + 1 });
    if (!avions) {
      notifier(`${reste.length} colis restent à terre (non placés, dans l'${etat.avions[n - 1].nom}) : aucun avion de plus.`, true);
      return;
    }
    $('#chargement').hidden = false;
    decalageAvions = n;
    const res = await calculerAvions(reste, avions);
    // Les colis repris ne sont plus « non placés » dans l'avion précédent.
    const repris = new Set(reste.map((c) => c.numero));
    const precedent = etat.avions[n - 1];
    precedent.non_places = precedent.non_places.filter((x) => !repris.has(x.colis.numero));
    precedent.verification = precedent.verification.filter((m) => !(m.code === 'non_place' && m.colis && repris.has(m.colis[0])));
    precedent.bilan = { ...precedent.bilan, colis_non_places: precedent.non_places.length };
    const nouveaux = res.avions.map((a, k) => ({ ...a, nom: `Avion ${n + k + 1}` }));
    installerAvions(etat.avions.concat(nouveaux), n);
    const r = resumeCalcul();
    notifier(r.texte, r.err > 0);
    reste = res.excedent || [];
  }
}

// ---------------------------------------------------------------- avions : estimation et caractéristiques
let brouillonAvions = [];      // réglages de chaque avion en cours de saisie
let reglagesDefaut = null;     // réglages par défaut (paramètres courants), renvoyés par l'estimation
let finDialogueAvions = null;  // fonction qui rend la réponse de la boîte de dialogue
const copie = (o) => JSON.parse(JSON.stringify(o));
/** Ouvre la boîte de dialogue des avions ; rend la liste des réglages, ou null si l'utilisateur annule. */
function demanderAvions({ estimation, nombre = 1, excedent = 0, premier = 1 }) {
  reglagesDefaut = estimation.reglages;
  brouillonAvions = Array.from({ length: Math.max(1, nombre) }, () => copie(reglagesDefaut));
  const dlg = $('#dlg-avions');
  dlg.dataset.premier = premier;
  $('#titre-avions').textContent = excedent ? 'Avion supplémentaire' : 'Avions';
  const dest = estimation.destinations.filter(Boolean);
  $('#estimation-avions').innerHTML = (excedent
    ? `<strong>${excedent} colis</strong> n'ont pas trouvé de place dans les ${premier - 1} avion(s) calculé(s). Un avion de plus est créé avec les caractéristiques de base : modifiez-les si besoin.<br>`
    : '')
    + `<strong>Nombre d'avions estimé : ${estimation.avions}.</strong> ${echapper(estimation.texte)}`
    + (dest.length ? `<br><span class="aide">Destinations : ${dest.map(echapper).join(', ')}.</span>` : '');
  $('#nb-avions').value = brouillonAvions.length;
  $('#btn-avions-ok').textContent = excedent ? '▶ Calculer cet avion' : '▶ Lancer le calcul';
  $('#btn-avions-annuler').textContent = excedent ? 'Laisser ces colis à terre' : 'Annuler';
  afficherCartesAvions();
  dlg.showModal();
  return new Promise((resolve) => { finDialogueAvions = resolve; });
}
function fermerDialogueAvions(reponse) {
  const fin = finDialogueAvions;
  finDialogueAvions = null;
  $('#dlg-avions').close();
  if (fin) fin(reponse);
}
function afficherCartesAvions() {
  const premier = parseInt($('#dlg-avions').dataset.premier || '1', 10);
  const zone = $('#liste-avions');
  const champ = (k, cle, lib, titre = '') => `<label${titre ? ` title="${echapper(titre)}"` : ''}>${lib}<input type="number" step="any" min="0" data-avion="${k}" data-reglage="${cle}" value="${brouillonAvions[k][cle] ?? ''}"></label>`;
  zone.innerHTML = brouillonAvions.map((r, k) => `<section class="carte-avion">
      <h3>Avion ${premier + k}</h3>
      <div class="plan-conteneur" data-plan-avion="${k}"></div>
      <p class="aide" data-aide-avion="${k}"></p>
      <div class="grille-reglages">
        ${champ(k, 'passagers', 'Passagers')}
        ${champ(k, 'masse_max_soute', 'Charge max soute (kg)')}
        ${champ(k, 'masse_max_rampe', 'Charge max rampe (kg)')}
        ${champ(k, 'hauteur_max', 'Hauteur max soute (cm)')}
        ${champ(k, 'hauteur_max_rampe', 'Hauteur max rampe (cm)')}
      </div>
      <div class="grille-reglages gabarit">
        <label class="case" title="Gabarit de la palette 8 (rampe) : avant vide, puis hauteur limitée"><input type="checkbox" data-avion="${k}" data-reglage="gabarit_actif"${r.gabarit_actif ? ' checked' : ''}> Gabarit de la palette 8</label>
        ${champ(k, 'gabarit_vide', 'Vide à l\'avant (cm)')}
        ${champ(k, 'gabarit_zone_basse', 'Zone basse (cm)')}
        ${champ(k, 'gabarit_hauteur', 'Hauteur max (cm)')}
      </div>
    </section>`).join('');
  brouillonAvions.forEach((_, k) => majPlanAvion(k));
}
function majPlanAvion(k) {
  const p = { ...etat.parametres, ...brouillonAvions[k] };
  const emps = emplacementsPlan(p, etat.config.versions_avion);
  dessinerPlanSoute($(`[data-plan-avion="${k}"]`), emps, {
    titre: `Emplacements de l'avion ${k + 1}`,
    surClic: (e) => {
      if (e.etat === 'passagers') { notifier('Cet emplacement est pris par les sièges : réduisez le nombre de passagers pour le libérer.'); return; }
      const indispo = new Set((brouillonAvions[k].emplacements_indisponibles || []).map(Number));
      if (indispo.has(e.numero)) indispo.delete(e.numero); else indispo.add(e.numero);
      brouillonAvions[k].emplacements_indisponibles = [...indispo].sort((a, b) => a - b);
      majPlanAvion(k);
    },
  });
  const libres = emps.filter((e) => e.etat === 'libre').length;
  $(`[data-aide-avion="${k}"]`).textContent = `${libres} emplacement(s) libre(s). Cliquez sur un emplacement pour le déclarer indisponible (ou le libérer).`;
}
function surReglageAvion(e) {
  const el = e.target.closest('[data-reglage]');
  if (!el) return;
  const k = parseInt(el.dataset.avion, 10), cle = el.dataset.reglage;
  if (el.type === 'checkbox') brouillonAvions[k][cle] = el.checked;
  else {
    const v = parseFloat(el.value);
    if (Number.isFinite(v) && v >= 0) brouillonAvions[k][cle] = cle === 'passagers' ? Math.round(v) : v;
  }
  majPlanAvion(k);
}
function surNombreAvions() {
  const n = Math.max(1, Math.min(12, parseInt($('#nb-avions').value || '1', 10) || 1));
  if (n === brouillonAvions.length) return;     // rien à redessiner (sinon le clic qui a déclenché l'événement serait perdu)
  while (brouillonAvions.length < n) brouillonAvions.push(copie(reglagesDefaut));
  brouillonAvions.length = n;
  afficherCartesAvions();
}

// ---------------------------------------------------------------- affichage du résultat
function palettesAffichees() {
  const d = donnees();
  if (!d) return [];
  if (etat.paletteCourante === 'ensemble') return d.palettes;
  return d.palettes.filter((p) => p.numero === etat.paletteCourante);
}
function afficherEtapes() {
  const zone = $('#barre-etapes');
  const res = etat.resultat;
  zone.innerHTML = '';
  zone.hidden = !res || !(res.etapes && res.etapes.length > 1);
  if (zone.hidden) return;
  zone.insertAdjacentHTML('beforeend', '<span class="lib">Étape du calcul :</span>');
  for (const e of res.etapes) {
    const b = document.createElement('button');
    b.className = 'etape' + (e.cle === etat.etape ? ' actif' : '');
    b.title = e.description;
    b.innerHTML = `${echapper(e.titre)}<small>${e.nombre_palettes} pal. · ${nombre(e.somme_hauteurs)} cm</small>`;
    b.addEventListener('click', () => changerEtape(e.cle));
    zone.appendChild(b);
  }
}
function changerEtape(cle) {
  etat.etape = cle;
  const d = donnees();
  if (etat.paletteCourante !== 'ensemble' && !d.palettes.some((p) => p.numero === etat.paletteCourante)) etat.paletteCourante = 'ensemble';
  etat.selection = null;
  afficherEtapes(); afficherOnglets(); afficherVue(); afficherBilan(); afficherQualite(); afficherMessages(); afficherInfoColis(null);
}
function afficherJournal() {
  const res = etat.resultat;
  const carte = $('#carte-journal');
  const ol = $('#liste-journal');
  ol.innerHTML = '';
  carte.hidden = !res || !(res.journal && res.journal.length);
  $('#separateur-journal').hidden = carte.hidden;
  if (carte.hidden) return;
  const cibles = { 1: 'heuristique', 2: 'apres_vnd', 3: 'apres_recentrage', 4: 'finale' };
  for (const j of res.journal) {
    const li = document.createElement('li');
    li.className = j.ignoree ? 'ignoree' : '';
    const bilan = j.palettes !== undefined ? `<span class="bilan">${j.palettes} pal. · ${nombre(j.hauteurs)} cm</span>` : '';
    li.innerHTML = `<div class="tete"><strong>Phase ${j.phase} — ${echapper(j.titre)}</strong><span class="duree">${j.duree.toFixed(2)} s</span></div>
      ${bilan}<div class="texte">${echapper(j.texte)}</div>`;
    const cle = cibles[j.phase];
    if (cle && !j.ignoree && (res.etapes || []).some((e) => e.cle === cle)) {
      li.style.cursor = 'pointer';
      li.title = 'Afficher cet état dans la vue 3D';
      li.addEventListener('click', () => changerEtape(cle));
    }
    ol.appendChild(li);
  }
}
function afficherAvions() {
  const zone = $('#onglets-avions');
  zone.innerHTML = '';
  zone.hidden = etat.avions.length < 2;
  if (zone.hidden) return;
  etat.avions.forEach((a, k) => {
    const b = document.createElement('button');
    b.className = 'onglet onglet-avion' + (k === etat.avionCourant ? ' actif' : '');
    b.dataset.avion = k;
    const prios = [...new Set(a.palettes.flatMap((p) => p.placements.map((q) => q.colis.priorite || 4)))].sort();
    b.title = `Priorités embarquées : ${prios.map(libellePriorite).join(', ') || 'aucune'}`;
    b.innerHTML = `✈ ${echapper(a.nom || `Avion ${k + 1}`)} <span class="type">${a.palettes.length} pal. · ${a.bilan.colis_places} colis${a.non_places.length ? ` · <span class="danger">${a.non_places.length} non placé(s)</span>` : ''}</span>`;
    b.addEventListener('click', () => changerAvion(k));
    zone.appendChild(b);
  });
}
function afficherOnglets() {
  const zone = $('#onglets');
  zone.innerHTML = '';
  const res = donnees();
  if (!res) return;
  const items = [{ id: 'ensemble', txt: `Vue d'ensemble <span class="type">${res.palettes.length} palette(s)</span>` }];
  for (const p of res.palettes) {
    items.push({ id: p.numero, txt: `Palette ${p.numero} <span class="type ${p.zone === 'rampe' ? 'rampe' : ''}">${p.type}${p.zone === 'rampe' ? ' · rampe' : ''}</span>` });
  }
  for (const it of items) {
    const b = document.createElement('button');
    b.className = 'onglet' + (String(etat.paletteCourante) === String(it.id) ? ' actif' : '');
    b.dataset.palette = it.id;
    b.innerHTML = it.txt;
    b.addEventListener('click', () => { etat.paletteCourante = it.id === 'ensemble' ? 'ensemble' : parseInt(it.id, 10); afficherOnglets(); afficherVue(); surlignerQualite(); });
    zone.appendChild(b);
  }
}
function afficherVue() {
  const res = donnees();
  $('#message-vue').hidden = !!(res && res.palettes.length);
  if (!res) return;
  vue.afficherPalettes(palettesAffichees(), {
    classes: etat.classes, heat: res.heat_map,
    largeurPhysique: res.parametres.largeur_palette,
  });
  vue.setMode(etat.mode);
  if (etat.selection) vue.selectionner(etat.selection.numero, etat.selection.palette, false, etat.selection.groupe || []);
  afficherLegende();
  afficherInfoPalette(etat.paletteCourante === 'ensemble' ? null : etat.paletteCourante);
}
function afficherLegende() {
  const zone = $('#legende');
  const res = donnees();
  if (!res) { zone.innerHTML = ''; return; }
  const pals = palettesAffichees();
  if (etat.mode === 'poids') {
    const { min, max } = res.heat_map;
    const stops = [0, 0.25, 0.5, 0.75, 1].map((t) => couleurPoids(t)).join(',');
    zone.innerHTML = `<span class="item"><strong>Heat map de masse</strong></span><span class="item">${nombre(min)} kg</span>
      <span class="degrade" style="background:linear-gradient(90deg,${stops})"></span><span class="item">${nombre(max)} kg</span>
      <span class="item aide">Couleur proportionnelle à la masse du colis (échelle commune à toutes les palettes).</span>`;
    return;
  }
  const present = new Set();
  for (const p of pals) for (const pl of p.placements) present.add(pl.colis.classe || '');
  const items = [...present].sort().map((code) => {
    const cl = etat.classes[code] || { libelle: code, couleur: '#ff00ff' };
    return `<span class="item"><span class="puce" style="background:${cl.couleur}"></span>${echapper(code ? `${code} – ${cl.libelle}` : 'Colis ordinaire')}</span>`;
  });
  zone.innerHTML = `<span class="item"><strong>Catégories</strong></span>` + items.join('');
}
function afficherBilan() {
  const res = donnees();
  const b = res.bilan;
  const zone = $('#grille-bilan');
  const ligne = (cle, valeur, classe = '') => `<div class="cle">${cle}</div><div class="valeur ${classe}">${valeur}</div>`;
  const posOk = b.positions_utilisees <= b.positions_disponibles;
  zone.innerHTML = [
    ligne('Palettes', `${b.nombre_palettes} <span class="aide">(${b.palettes_soute} soute, ${b.palettes_rampe} rampe)</span>`),
    ligne('Emplacements', `${b.positions_utilisees} / ${b.positions_disponibles}`, posOk ? 'bon' : 'mauvais'),
    ligne('Colis placés', `${b.colis_places}${b.colis_non_places ? ` <span class="mauvais">(+${b.colis_non_places} non placés)</span>` : ''}`, b.colis_non_places ? 'mauvais' : 'bon'),
    ligne('Fret (net)', `${nombre(b.masse_fret)} kg`),
    ligne(`Passagers (${b.passagers})`, `${nombre(b.masse_passagers)} kg`),
    ligne('Hauteur globale', `${nombre(b.hauteur_globale)} cm`),
    ligne('Somme des hauteurs', `${nombre(b.somme_hauteurs)} cm`),
    ligne('Calcul', `${res.moteur === 'notebook' ? `${res.iterations} essais d'heuristique` : `${res.iterations} constructions`} · ${duree(res.duree)} · ${res.moteur === 'notebook' ? 'code du notebook CDP_11' : 'moteur de relais (hors notebook)'}`),
  ].join('');
  if (etat.avions.length > 1) {
    const total = (f) => etat.avions.reduce((s, a) => s + f(a), 0);
    zone.insertAdjacentHTML('afterbegin', ligne('Avion affiché', `${echapper(etat.resultat.nom)} sur ${etat.avions.length}`)
      + ligne('Tous les avions', `${total((a) => a.palettes.length)} pal. · ${total((a) => a.bilan.colis_places)} colis · ${nombre(total((a) => a.bilan.masse_fret))} kg`));
  }
  $('#boutons-export').hidden = false;
  $('#info-export').hidden = true;
  const plan = $('#plan-bilan');
  plan.hidden = false;
  dessinerPlanSoute(plan, b.plan_soute, {
    titre: 'Occupation des emplacements de l\'avion', compact: true,
    surClic: (e) => { if (e.palette) { etat.paletteCourante = e.palette; afficherOnglets(); afficherVue(); surlignerQualite(); } },
  });
}
const formatSigne = (v, dec = 3) => `${v >= 0 ? '+' : '−'}${Math.abs(v).toLocaleString('fr-FR', { minimumFractionDigits: dec, maximumFractionDigits: dec })}`;
const formatM = (v, dec = 3) => v.toLocaleString('fr-FR', { minimumFractionDigits: dec, maximumFractionDigits: dec });
const formatPct = (v) => (100 * v).toLocaleString('fr-FR', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
/** Qualité des palettes de l'étape affichée (carte en bas de la colonne de droite) : les indicateurs de la
 *  visualisation du notebook, une colonne par palette. */
function afficherQualite() {
  const carte = $('#carte-qualite');
  const sep = $('#separateur-qualite');
  const res = donnees();
  const visible = !!(res && res.palettes.length && res.indicateurs);
  carte.hidden = sep.hidden = !visible;
  if (!visible) return;
  const ind = res.indicateurs;
  const etape = (etat.resultat.etapes || []).find((e) => e.cle === etat.etape);
  $('#qualite-etape').textContent = etape ? `· ${etape.titre}` : '';
  $('#qualite-resume').textContent = `Palettes : ${ind.nombre_palettes} | Hauteur maximale : ${formatM(ind.hauteur_maximale)} m | Somme des hauteurs : ${formatM(ind.somme_hauteurs)} m`;
  const mesures = ind.palettes.map((m) => ({ m, pal: res.palettes.find((p) => p.numero === m.palette) }));
  const barre = (v) => `<span class="mini-barre"><i style="width:${Math.min(100, 100 * v)}%"></i></span>`;
  const lignes = [
    ['Emplacement', ({ pal }) => (pal && pal.emplacements.length ? pal.emplacements.join(', ') : '—')],
    ['Colis', ({ m }) => m.nombre_colis],
    ['Masse (kg)', ({ m }) => `${nombre(m.masse, 1)}${barre(m.taux_masse)}`, 'sur la charge maximale de la palette'],
    ['Hauteur (m)', ({ m }) => formatM(m.hauteur)],
    ['Compacité pavé (%)', ({ m }) => `${formatPct(m.compacite)}${barre(m.compacite)}`, 'volume des colis / volume du plus petit pavé qui les englobe (mesure descriptive)'],
    ['Remplissage volumique (%)', ({ m }) => `${formatPct(m.remplissage_volumique)}${barre(m.remplissage_volumique)}`, 'volume des colis / volume total disponible de la palette'],
    ['Surface au sol (%)', ({ m }) => `${formatPct(m.taux_surface_sol)}${barre(m.taux_surface_sol)}`, 'surface réellement couverte au sol, en part du plateau'],
    ['Centre de masse x (m)', ({ m }) => formatSigne(m.centre_masse_x), 'depuis le centre du plateau'],
    ['Centre de masse y (m)', ({ m }) => formatSigne(m.centre_masse_y), 'depuis le centre du plateau'],
    ['Décalage horizontal (m)', ({ m }) => formatM(m.decalage_horizontal), 'distance entre le centre de masse et le centre du plateau (0 = centré)'],
  ];
  $('#table-qualite thead').innerHTML = `<tr><th></th>${mesures.map(({ m }) => `<th data-palette="${m.palette}" title="Afficher la palette ${m.palette}">P${m.palette}</th>`).join('')}</tr>`;
  $('#table-qualite tbody').innerHTML = lignes.map(([lib, fn, aide]) => `<tr><th scope="row"${aide ? ` title="${echapper(aide)}"` : ''}>${echapper(lib)}</th>${mesures.map((x) => `<td data-palette="${x.m.palette}">${fn(x)}</td>`).join('')}</tr>`).join('');
  // Comparaison des états du calcul (heuristique, après la VND, solution finale)
  const etapes = (etat.resultat.etapes || []).filter((e) => e.indicateurs);
  const zone = $('#qualite-etapes');
  if (etapes.length < 2) { zone.innerHTML = ''; } else {
    zone.innerHTML = `<table><thead><tr><th>État</th><th>Pal.</th><th>Haut. max (m)</th><th>Σ hauteurs (m)</th><th>Remplis. moyen (%)</th></tr></thead><tbody>`
      + etapes.map((e) => `<tr class="${e.cle === etat.etape ? 'actif' : ''}" data-etape="${e.cle}" style="cursor:pointer" title="Afficher cet état"><td title="${echapper(e.titre)}">${{ heuristique: 'Heuristique', apres_vnd: 'Après la VND', finale: 'Finale' }[e.cle] || echapper(e.titre)}</td><td>${e.indicateurs.nombre_palettes}</td><td>${formatM(e.indicateurs.hauteur_maximale)}</td><td>${formatM(e.indicateurs.somme_hauteurs)}</td><td>${formatPct(e.indicateurs.remplissage_moyen)}</td></tr>`).join('')
      + '</tbody></table>';
    zone.querySelectorAll('tr[data-etape]').forEach((tr) => tr.addEventListener('click', () => changerEtape(tr.dataset.etape)));
  }
  surlignerQualite();
}
function surlignerQualite() {
  $$('#table-qualite [data-palette]').forEach((c) => c.classList.toggle('selectionnee', String(c.dataset.palette) === String(etat.paletteCourante)));
}
function afficherInfoPalette(numero) {
  const zone = $('#contenu-palette');
  const res = donnees();
  $('#titre-palette-info').textContent = `${prefixeAvion()}Palette`;
  if (!res || numero === null) {
    if (res && res.palettes.length) {
      zone.innerHTML = `<p class="aide">Vue d'ensemble : ${res.palettes.length} palette(s) alignées dans l'ordre de confection (l'ordre réel dans l'avion est décidé par le mécanicien navigant). Cliquez sur un onglet pour le détail d'une palette.</p>`;
    } else zone.innerHTML = '<p class="vide">Sélectionnez une palette dans les onglets.</p>';
    return;
  }
  const p = res.palettes.find((x) => x.numero === numero);
  if (!p) return;
  $('#titre-palette-info').textContent = `${prefixeAvion()}Palette ${p.numero}`;
  const tauxMasse = p.masse / p.masse_max;
  const destinations = [...new Set(p.placements.map((q) => q.colis.destination || ''))];
  const prios = [...new Set(p.placements.map((q) => q.colis.priorite || 4))].sort();
  const munitions = p.placements.filter((q) => q.colis.munition).length;
  const tri = [...p.placements].sort((a, b) => a.z - b.z || a.y - b.y || a.x - b.x);
  const lignes = tri.map((q) => {
    const c = q.colis;
    const sel = etat.selection && etat.selection.numero === c.numero ? ' class="selectionnee"' : '';
    return `<tr data-colis="${echapper(c.numero)}"${sel} title="${echapper([c.commentaire, ...manutention(c)].filter(Boolean).join(' · ') || 'Afficher ce colis')}">
      <td><span class="puce" style="background:${couleurClasse(c.classe)}" title="${echapper(libelleClasse(c.classe))}"></span>${echapper(c.numero)}${c.classe ? ` <small>${echapper(c.classe)}</small>` : ''}</td><td>${nombre(q.dx)}×${nombre(q.dy)}×${nombre(q.dz)}</td>
      <td class="nb">${nombre(c.masse, 1)}</td><td>${PRIORITES_COURTES[c.priorite || 4]}</td><td>${echapper(c.destination || '—')}</td>
      <td>${[c.fragile ? 'Fr' : '', c.non_gerbable ? 'NG' : '', c.munition ? 'Mun' : ''].filter(Boolean).join(' ')}</td><td class="nb">${nombre(q.z)}</td></tr>`;
  }).join('');
  const chips = p.classes.length ? p.classes.map(chipClasse).join(' ') : '<span class="aide">aucune matière dangereuse</span>';
  zone.innerHTML = `<div class="fiche-info"><dl>
    <dt>Type</dt><dd>${echapper(p.libelle_type)} · ${p.zone === 'rampe' ? '<span class="chip">rampe</span>' : 'soute'}${p.emplacements.length ? ` · emplacement ${p.emplacements.join(', ')}` : ' · <span class="danger">sans emplacement libre</span>'}</dd>
    <dt>Dimensions utiles</dt><dd>${nombre(p.largeur)} × ${nombre(p.longueur)} × ${nombre(p.hauteur_max)} cm${p.marge_x || p.marge_y ? ` <span class="aide">(plateau ${nombre(p.largeur_physique)} × ${nombre(p.longueur_physique)} cm, couloir de ${nombre(p.axe_cotes === 'x' ? p.marge_x : p.marge_y, 1)} cm de chaque côté, sur l'axe ${p.axe_cotes})</span>` : ''}</dd>
    <dt>Charge</dt><dd>${nombre(p.masse, 1)} / ${nombre(p.masse_max)} kg<div class="barre-jauge"><span class="${tauxMasse > 1 ? 'mauvais' : ''}" style="width:${Math.min(100, tauxMasse * 100)}%"></span></div></dd>
    <dt>Colis</dt><dd>${p.nombre_colis}</dd>
    ${p.gabarit ? `<dt>Gabarit (palette 8)</dt><dd>avant vide sur ${nombre(p.gabarit.vide)} cm, puis ${nombre(p.gabarit.hauteur)} cm de haut au plus sur ${nombre(p.gabarit.zone_basse)} cm</dd>` : ''}
    <dt>Classes présentes</dt><dd class="chips">${chips}</dd>
    <dt>Destination</dt><dd>${destinations.map((d) => echapper(d ? libelleDestination(d) : 'non renseignée')).join(', ')}</dd>
    <dt>Priorités</dt><dd>${prios.map(libellePriorite).join(', ')}${munitions ? ` · <strong>${munitions} munition(s)</strong>` : ''}</dd>
  </dl></div>
  <h3 class="titre-contenu">Contenu, du bas vers le haut</h3>
  <div class="table-defilante contenu-palette"><table id="table-contenu-palette">
    <thead><tr><th>N°</th><th title="Dimensions posées X × Y × Z (cm)">Posé (cm)</th><th>kg</th><th>Prio.</th><th>Dest.</th><th title="Fr : fragile · NG : non gerbable · Mun : munition">Manut.</th><th title="Altitude de la base (cm)">z</th></tr></thead>
    <tbody>${lignes}</tbody></table></div>`;
}
function voisins(placement, palette) {
  const dessous = [], dessus = [];
  const jeu = etat.resultat.parametres.jeu_contact || 0.5;
  const rec = (a, b) => Math.max(0, Math.min(a.x + a.dx, b.x + b.dx) - Math.max(a.x, b.x)) * Math.max(0, Math.min(a.y + a.dy, b.y + b.dy) - Math.max(a.y, b.y));
  let aire = 0;
  for (const q of palette.placements) {
    if (q === placement) continue;
    const a = rec(placement, q);
    if (a <= 0) continue;
    if (Math.abs(q.z + q.dz - placement.z) <= jeu) { dessous.push(q.colis.numero); aire += a; }
    if (Math.abs(placement.z + placement.dz - q.z) <= jeu) dessus.push(q.colis.numero);
  }
  const support = placement.z <= jeu ? 1 : aire / (placement.dx * placement.dy);
  return { dessous, dessus, support };
}
function afficherInfoColis(placement, palette) {
  const zone = $('#contenu-colis');
  if (!placement) { zone.innerHTML = '<p class="vide">Cliquez sur un colis dans la vue 3D ou dans la liste.</p>'; return; }
  const c = placement.colis;
  const v = voisins(placement, palette);
  const orientationTxt = (placement.dx === c.longueur && placement.dy === c.largeur && placement.dz === c.hauteur) ? 'sens de base'
    : Math.abs(placement.dz - c.hauteur) < 1e-6 ? 'tourné à plat (hauteur conservée)' : 'couché sur une autre face (hauteur changée)';
  const L = palette.largeur;
  const acces = placement.acces_iata || [];
  const bord = placement.bord_iata || [];
  const avecCouloir = (palette.marge_x || 0) > 0 || (palette.marge_y || 0) > 0;
  const nomCote = avecCouloir ? { gauche: 'couloir gauche', droite: 'couloir droit' } : { gauche: 'côté gauche', droite: 'côté droit' };
  const iataTxt = (c.classe && etat.classes[c.classe]?.iata)
    ? ((acces.length ? ` · <span style="color:var(--ok)">étiquette visible depuis le ${acces.map((a) => nomCote[a] || a).join(' et le ')}</span>` : ' · <span style="color:var(--danger)">étiquette masquée des deux côtés</span>')
      + (bord.length ? ` · posé contre le bord (${bord.map((a) => nomCote[a] || a).join(' et ')})` : ''))
    : '';
  zone.innerHTML = `<div class="fiche-info"><dl>
    <dt>Numéro</dt><dd><strong>${echapper(c.numero)}</strong> · ${echapper(prefixeAvion())}palette ${palette.numero}</dd>
    <dt>Dimensions saisies</dt><dd>${nombre(c.longueur, 1)} × ${nombre(c.largeur, 1)} × ${nombre(c.hauteur, 1)} cm</dd>
    <dt>Posé (X × Y × Z)</dt><dd>${nombre(placement.dx, 1)} × ${nombre(placement.dy, 1)} × ${nombre(placement.dz, 1)} cm · ${orientationTxt}</dd>
    <dt>Masse</dt><dd>${nombre(c.masse, 1)} kg</dd>
    <dt>Classe</dt><dd>${chipClasse(c.classe)} ${echapper(libelleClasse(c.classe))}${iataTxt}</dd>
    <dt>Emballage</dt><dd>${echapper(libelleEmballage(c.emballage))}</dd>
    <dt>Manutention</dt><dd>${manutention(c).length ? `<strong>${manutention(c).join(' · ')}</strong>` : 'gerbable, peut être couché'}</dd>
    <dt>Priorité</dt><dd>${libellePriorite(c.priorite)} · destination ${echapper(c.destination || 'non renseignée')}</dd>
    ${c.reference ? `<dt>N° de série</dt><dd>${echapper(c.reference)}</dd>` : ''}
    ${c.dat ? `<dt>DAT</dt><dd>${echapper(c.dat)}</dd>` : ''}
    <dt>Position</dt><dd>x = ${nombre(placement.x, 1)}, y = ${nombre(placement.y, 1)}, z = ${nombre(placement.z, 1)} cm (coin) · sommet à ${nombre(placement.z + placement.dz, 1)} cm</dd>
    <dt>Repose sur</dt><dd>${placement.z <= 0.5 ? 'la palette' : (v.dessous.length ? v.dessous.join(', ') : '—')} · support ${Math.round(v.support * 100)} %</dd>
    <dt>Porte</dt><dd>${v.dessus.length ? v.dessus.join(', ') : 'rien'}</dd>
    ${c.commentaire ? `<dt>Commentaire</dt><dd>${echapper(c.commentaire)}</dd>` : ''}
  </dl></div>`;
}
function selectionnerColis(numero, palette = null, depuisListe = false, groupe = []) {
  const ou = etat.indexColis[numero];
  if (palette === null && ou && ou.avion !== etat.avionCourant) changerAvion(ou.avion);
  const res = donnees();
  if (!res) return;
  let cible = null;
  for (const pal of res.palettes) for (const p of pal.placements) {
    if (p.colis.numero === numero && (palette === null || pal.numero === palette)) { cible = { p, pal }; break; }
  }
  if (!cible) { notifier(`Le colis ${numero} n'est pas placé sur une palette.`, true); return; }
  etat.selection = { numero, palette: cible.pal.numero, groupe };
  // Si la palette affichée ne contient pas le colis, on bascule sur sa palette.
  if (etat.paletteCourante !== 'ensemble' && etat.paletteCourante !== cible.pal.numero) {
    etat.paletteCourante = cible.pal.numero;
    afficherOnglets(); afficherVue();
  }
  vue.selectionner(numero, cible.pal.numero, false, groupe);
  afficherInfoColis(cible.p, cible.pal);
  afficherInfoPalette(cible.pal.numero);
  if (depuisListe) marquerSelectionListe(true);
}
function afficherMessages() {
  const res = donnees();
  const ul = $('#liste-messages');
  ul.innerHTML = '';
  const msgs = res ? res.verification : [];
  $('#compteur-messages').textContent = msgs.length;
  if (!msgs.length) { ul.innerHTML = '<li class="vide">Aucune anomalie : toutes les règles sont respectées.</li>'; return; }
  for (const m of msgs) {
    const li = document.createElement('li');
    li.className = m.niveau + (m.colis && m.colis.length ? ' cliquable' : '');
    li.innerHTML = `<strong>${m.niveau === 'erreur' ? 'Erreur' : 'Attention'}</strong> · ${echapper(m.message)}`;
    if (m.colis && m.colis.length) li.addEventListener('click', () => (m.palette ? selectionnerColis(m.colis[0], m.palette, true) : selectionnerColis(m.colis[0], null, true)));
    ul.appendChild(li);
  }
}

// ---------------------------------------------------------------- import / export
function lireOctets(fichier) {
  // FileReader plutôt que Blob.arrayBuffer() : fonctionne dans tous les navigateurs et fenêtres intégrées.
  return new Promise((resolve, reject) => {
    const lecteur = new FileReader();
    lecteur.onload = () => resolve(lecteur.result);
    lecteur.onerror = () => reject(new Error(`le fichier « ${fichier.name} » n'a pas pu être lu`
      + ' (est-il ouvert dans Excel ? fermez-le ou faites-en une copie, puis réessayez)'));
    lecteur.readAsArrayBuffer(fichier);
  });
}
function decoderTexte(octets) {
  // CSV enregistrés par Excel en français : souvent en Windows-1252, pas en UTF-8.
  try { return new TextDecoder('utf-8', { fatal: true }).decode(octets); } catch (e) { return new TextDecoder('windows-1252').decode(octets); }
}
/** Point d'entrée unique : le format (classeur, CSV, JSON) est reconnu à l'extension puis au contenu ; pour une cargo
 *  list, `formatImport` dit si elle est modifiée ou brute (menu « Importer… »). */
let formatImport = 'auto';
async function importerFichier(fichier) {
  try {
    const octets = await lireOctets(fichier);
    const entete = new Uint8Array(octets.slice(0, 4));
    const estZip = entete[0] === 0x50 && entete[1] === 0x4b;                                  // « PK » : classeur .xlsx ou .ods
    const estOle = entete[0] === 0xd0 && entete[1] === 0xcf && entete[2] === 0x11 && entete[3] === 0xe0;   // ancien .xls
    if (estOle || /\.(xls|numbers)$/i.test(fichier.name)) {
      notifier(`« ${fichier.name} » n'est pas au format .xlsx ni .ods. Dans Excel : Fichier > Enregistrer sous > Classeur Excel (*.xlsx), puis réimportez-le.`, true);
      return;
    }
    if (estZip || /\.(xlsx|xlsm|ods)$/i.test(fichier.name)) await importerExcel(fichier, octets);
    else await importerTexte(fichier, decoderTexte(octets));
  } catch (e) { notifier('Import impossible : ' + e.message, true); }
}
async function importerTexte(fichier, texte) {
  const rep = await api('/api/importer', { texte });
  if (!rep.colis.length) { notifier('Aucun colis lisible dans ce fichier. ' + (rep.avertissements[0] || ''), true); return; }
  if (!rep.parametres) {        // liste CSV : même boîte de dialogue que les cargo lists
    const avert = rep.avertissements.length ? `<ul class="avertissements-import">${rep.avertissements.map((a) => `<li>${echapper(a)}</li>`).join('')}</ul>` : '';
    ouvrirImport(fichier.name, rep.colis.map((c) => ({ ...c, quantite: 1 })), `<p><strong>${echapper(fichier.name)}</strong> · liste CSV · ${rep.colis.length} colis lus</p>${avert}`);
    return;
  }
  // projet enregistré (JSON) : colis et paramètres
  const remplacer = etat.colis.length === 0 || confirm(`Remplacer les ${etat.colis.length} colis actuels par les ${rep.colis.length} colis importés ?\n(Annuler = les ajouter à la suite)`);
  const existants = new Set(remplacer ? [] : etat.colis.map((c) => c.numero));
  const nouveaux = rep.colis.map((c) => ({ ...c, quantite: 1 })).filter((c) => !existants.has(c.numero));
  etat.colis = remplacer ? nouveaux : etat.colis.concat(nouveaux);
  // projet enregistré par une version précédente : l'ancienne dérogation au couloir devient « pas de couloir »
  const anciens = { ...rep.parametres };
  if (anciens.derogation_couloir) anciens.reduction_couloir = 0;
  for (const k of PARAMETRES_OBSOLETES) delete anciens[k];
  etat.parametres = { ...etat.parametres, ...anciens };
  sauvegarderLocal(); marquerPerime(); afficherListe();
  notifier(`${nouveaux.length} colis importés depuis ${fichier.name}` + (rep.avertissements.length ? ` (${rep.avertissements.length} ligne(s) ignorée(s))` : ''));
}
function versBase64(tampon) {
  const octets = new Uint8Array(tampon);
  let bin = '';
  for (let i = 0; i < octets.length; i += 0x8000) bin += String.fromCharCode.apply(null, octets.subarray(i, i + 0x8000));
  return btoa(bin);
}
let importEnAttente = null;   // {nom, colis} en attente de validation dans la boîte de dialogue
async function importerExcel(fichier, octets) {
  const format = formatImport;
  formatImport = 'auto';
  try {
    const nom = /\.(xlsx|xlsm|ods)$/i.test(fichier.name) ? fichier.name : `${fichier.name}.xlsx`;   // reconnu au contenu : on le dit au serveur
    const rep = await api('/api/importer_cargo', { nom, contenu: versBase64(octets), format });
    if (!rep.colis.length) { notifier('Aucun colis lisible dans ce fichier. ' + (rep.avertissements[0] || ''), true); return; }
    const r = rep.resume;
    const pastille = (n, lib) => `<li><strong>${n}</strong> ${lib}</li>`;
    const dest = (r.destinations || []).filter(Boolean);
    const resume = `<p><strong>${echapper(fichier.name)}</strong> · ${r.format === 'brute' ? 'cargo list <strong>brute</strong>, convertie en cargo list modifiée' : 'cargo list modifiée'} · feuille « ${echapper(r.feuille)} » · numéro = 4 derniers chiffres de la colonne « ${echapper(r.colonne_serie)} »</p>
      <ul class="resume-import">
        ${pastille(r.colis, 'colis lus')}
        ${r.armes ? pastille(r.armes, 'armes (ARME)') : ''}
        ${r.pieces_securite ? pastille(r.pieces_securite, 'pièces de sécurité d\'armes (SECU)') : ''}
        ${r.dangereux ? pastille(r.dangereux, 'colis IATA (non gerbables par défaut)') : ''}
        ${r.munitions ? pastille(r.munitions, 'munitions (classe 1.4S)') : ''}
        ${dest.length ? pastille(dest.length, `destination(s) : ${dest.map(echapper).join(', ')}`) : ''}
        ${r.dat ? pastille(r.dat, 'DAT différents') : ''}
      </ul>
      ${rep.avertissements.length ? `<p class="aide"><strong>À vérifier</strong></p><ul class="avertissements-import">${rep.avertissements.map((a) => `<li>${echapper(a)}</li>`).join('')}</ul>` : ''}
      <p class="aide">Chaque case est modifiable : corrigez les colis avant de valider. ${r.format === 'brute' ? 'La classe IATA reste à renseigner à la main (Neutre par défaut). ' : ''}Priorité Routine par défaut. Le caractère fragile n'est pas déduit du fichier.</p>`;
    ouvrirImport(fichier.name, rep.colis.map((c) => ({ ...c, quantite: Math.max(1, parseInt(c.quantite, 10) || 1) })), resume);
  } catch (e) { notifier('Import impossible : ' + e.message, true); }
}
/** Boîte de dialogue d'import : résumé, puis tous les colis avec leurs caractéristiques modifiables. */
function ouvrirImport(nom, colis, resumeHtml) {
  importEnAttente = { nom, colis };
  $('#contenu-import').innerHTML = resumeHtml + `<div class="pour-tous">Pour tous les colis :
      <label>Priorité<select id="tous-priorite"><option value="">—</option>${optionsPriorite(0)}</select></label>
      <label>Destination<input type="text" id="tous-destination" list="liste-oaci" placeholder="—"></label>
      <button type="button" class="secondaire petit" id="btn-tous-appliquer">Appliquer</button></div>`;
  $('#tous-priorite').value = '';
  $('#btn-tous-appliquer').addEventListener('click', () => {
    const prio = $('#tous-priorite').value, dest = $('#tous-destination').value.trim();
    for (const c of importEnAttente.colis) { if (prio) c.priorite = parseInt(prio, 10); if (dest) c.destination = dest; }
    afficherTableImport();
  });
  $('#titre-import').textContent = /\.(csv|txt)$/i.test(nom) ? 'Liste importée' : 'Cargo list importée';
  $('#btn-import-ajouter').hidden = etat.colis.length === 0;
  $('#btn-import-direct').hidden = etat.avions.length === 0;
  $('#erreur-import').hidden = true;
  afficherTableImport();
  $('#dlg-import').showModal();
}
function afficherTableImport() {
  const liste = importEnAttente.colis;
  $('#table-import thead').innerHTML = `<tr><th>N°</th><th title="Quantité : autant de colis identiques">Qté</th><th title="Longueur (cm)">L</th><th title="Largeur (cm)">l</th><th title="Hauteur (cm)">h</th><th title="Masse (kg)">kg</th>
    <th>Classe IATA</th><th>Emballage</th><th title="Fragile : rien dessus">Fr.</th><th title="Non gerbable : le colis reste debout">Non gerb.</th><th>Munition</th>
    <th>Priorité</th><th>Destination</th><th>DAT</th><th>Commentaire</th><th></th></tr>`;
  const optionsEmb = (courant) => (etat.config.emballages || []).map((e) => `<option value="${echapper(e.code)}"${e.code === (courant || '') ? ' selected' : ''}>${echapper(e.code ? libelleEmballageCourt(e.code) : '—')}</option>`).join('');
  const nb = (i, champ, v, pas) => `<td><input class="edit nb" type="number" data-i="${i}" data-champ="${champ}" value="${v}" step="${pas}" min="0"></td>`;
  const cb = (i, champ, v) => `<td class="c-case"><input type="checkbox" data-i="${i}" data-champ="${champ}"${v ? ' checked' : ''}></td>`;
  const tx = (i, champ, v, cls = '', liste = '') => `<td${cls ? ` class="${cls}"` : ''}><input class="edit" type="text" data-i="${i}" data-champ="${champ}"${liste ? ` list="${liste}"` : ''} value="${echapper(v || '')}"></td>`;
  $('#table-import tbody').innerHTML = liste.map((c, i) => `<tr>
      ${tx(i, 'numero', c.numero, 'c-num')}${nb(i, 'quantite', c.quantite || 1, 1)}${nb(i, 'longueur', c.longueur, 0.5)}${nb(i, 'largeur', c.largeur, 0.5)}${nb(i, 'hauteur', c.hauteur, 0.5)}${nb(i, 'masse', c.masse, 0.1)}
      <td><select class="edit" data-i="${i}" data-champ="classe">${etat.config.classes.map((cl) => `<option value="${echapper(cl.code)}"${cl.code === (c.classe || '') ? ' selected' : ''}>${echapper(cl.code || 'Neutre')}</option>`).join('')}</select></td>
      <td><select class="edit" data-i="${i}" data-champ="emballage">${optionsEmb(c.emballage)}</select></td>
      ${cb(i, 'fragile', c.fragile)}${cb(i, 'non_gerbable', c.non_gerbable)}${cb(i, 'munition', c.munition)}
      <td><select class="edit" data-i="${i}" data-champ="priorite">${optionsPriorite(c.priorite)}</select></td>
      ${tx(i, 'destination', c.destination, '', 'liste-oaci')}${tx(i, 'dat', c.dat, 'c-dat')}${tx(i, 'commentaire', c.commentaire, 'c-commentaire')}
      <td><button type="button" class="lien danger" data-supprimer="${i}" title="Retirer ce colis de l'import">🗑</button></td></tr>`).join('');
  const total = liste.reduce((s, c) => s + (c.quantite || 1), 0);
  $('#compte-import').textContent = total === liste.length ? `${liste.length} colis` : `${liste.length} lignes, ${total} colis`;
}
function surModifImport(e) {
  const el = e.target.closest('[data-champ]');
  if (!el || el.dataset.i === undefined) return;
  const i = parseInt(el.dataset.i, 10), champ = el.dataset.champ;
  const c = importEnAttente.colis[i];
  try {
    c[champ] = valeurChamp(champ, el, i, importEnAttente.colis);
    if (champ === 'classe') {       // même règle que l'import : IATA non gerbable, 1.4S munition
      if (etat.classes[c.classe]?.iata) { c.non_gerbable = true; el.closest('tr').querySelector('[data-champ="non_gerbable"]').checked = true; }
      if (c.classe === '1.4S') { c.munition = true; el.closest('tr').querySelector('[data-champ="munition"]').checked = true; }
    }
    el.classList.remove('invalide');
    $('#erreur-import').hidden = true;
  } catch (erreur) {
    el.classList.add('invalide');
    $('#erreur-import').textContent = `Colis ${c.numero} : ${erreur.message}.`;
    $('#erreur-import').hidden = false;
  }
}
function surClicImport(e) {
  const b = e.target.closest('[data-supprimer]');
  if (!b) return;
  importEnAttente.colis.splice(parseInt(b.dataset.supprimer, 10), 1);
  afficherTableImport();
}
/** Contrôle la liste avant validation : dimensions et masse positives, numéros uniques. */
function erreursImport(liste) {
  const vus = new Set();
  for (const c of liste) {
    if (!c.numero) return 'un colis n\'a pas de numéro';
    if (vus.has(c.numero)) return `le numéro « ${c.numero} » est en double`;
    vus.add(c.numero);
    for (const k of ['longueur', 'largeur', 'hauteur', 'masse']) if (!(c[k] > 0)) return `colis ${c.numero} : ${k} doit être un nombre positif`;
    if (!(Number.isInteger(c.quantite || 1) && (c.quantite || 1) >= 1)) return `colis ${c.numero} : la quantité doit être un entier positif`;
  }
  return '';
}
async function validerImportExcel(mode) {
  const att = importEnAttente;
  if (!att) { $('#dlg-import').close(); return; }
  if ($('#table-import .invalide')) { $('#erreur-import').hidden = false; return; }
  const erreur = erreursImport(att.colis);
  if (erreur) { $('#erreur-import').textContent = `Corrigez : ${erreur}.`; $('#erreur-import').hidden = false; return; }
  $('#dlg-import').close();
  importEnAttente = null;
  const remplacer = mode === 'remplacer';
  const existants = new Set(remplacer ? [] : etat.colis.map((c) => c.numero));
  const nouveaux = att.colis.filter((c) => !existants.has(c.numero));
  const ignores = att.colis.length - nouveaux.length;
  if (mode === 'direct') {
    if (await placerSansRecalcul(nouveaux)) notifier(`${nouveaux.length} colis de ${att.nom} ajoutés sans recalcul` + (ignores ? ` (${ignores} déjà présents, ignorés)` : '') + '.');
    return;
  }
  etat.colis = remplacer ? nouveaux : etat.colis.concat(nouveaux);
  sauvegarderLocal(); marquerPerime(); afficherListe(); reinitialiserFormulaire();
  notifier(`${nouveaux.length} colis importés depuis ${att.nom}` + (ignores ? ` (${ignores} déjà présents, ignorés)` : '') + '. Cliquez sur « Confectionner les palettes ».');
}

// ---------------------------------------------------------------- ajout de colis sans recalcul
/** Ajoute des colis à la liste et les place dans le chargement déjà calculé, sans refaire l'optimisation. Rend vrai si
 *  l'ajout a eu lieu. S'il faut un avion de plus, propose de relancer l'optimisation. */
async function placerSansRecalcul(nouveaux, dejaDansLaListe = false) {
  if (!etat.avions.length) { notifier('Aucun chargement calculé : confectionnez d\'abord les palettes.', true); return false; }
  if (!nouveaux.length) return false;
  const existants = new Set(etat.colis.map((c) => c.numero));
  const doublon = dejaDansLaListe ? null : nouveaux.find((c) => existants.has(c.numero));
  if (doublon) { notifier(`Le numéro « ${doublon.numero} » existe déjà dans la liste.`, true); return false; }
  try {
    const rep = await api('/api/ajouter_colis', { avions: etat.avions, colis: nouveaux });
    const perime = etat.perime;
    if (!dejaDansLaListe) etat.colis = etat.colis.concat(nouveaux);
    sauvegarderLocal();
    installerAvions(rep.avions, etat.avionCourant);
    etat.perime = perime;
    $('#bilan-perime').hidden = !perime;
    const a = rep.ajout;
    const morceaux = [a.places ? `${a.places} sur des palettes existantes` : '', a.nouvelles_palettes ? `${a.nouvelles_palettes} sur de nouvelles palettes` : '',
      a.excedent ? `${a.excedent} sur une palette sans emplacement` : '', a.non_places ? `${a.non_places} impossible(s) à palettiser` : ''].filter(Boolean);
    // Pour chaque colis qui n'a pas trouvé de place sur une palette existante : la raison.
    const raisons = (a.detail || []).filter((d) => d.mode !== 'places' && d.motif).map((d) => `${echapper(d.colis)} : ${echapper(d.motif)}`);
    notifier(`Colis ajoutés sans recalcul : ${morceaux.join(', ')}.` + (raisons.length ? `<br>${raisons.join('<br>')}` : ''),
      a.excedent > 0 || a.non_places > 0, raisons.length > 0);
    if (a.nouvel_avion && confirm(`${a.excedent} colis n'ont pas de place dans les avions calculés : il faudrait un avion de plus.\nRelancer l'optimisation complète ?`)) {
      setTimeout(optimiser, 0);
    }
    return true;
  } catch (e) {
    notifier('Ajout impossible : ' + e.message, true);
    return false;
  }
}
/** Colis non placés : nouvelles palettes confectionnées par la méthode du notebook sur les emplacements libres, en
 *  arrière-plan comme un calcul complet ; les palettes déjà calculées ne changent pas. */
async function placerEnOptimisant(unites) {
  if (!etat.avions.length || !unites.length) return false;
  $('#btn-optimiser').disabled = true;
  $$('[data-non-places]').forEach((b) => { b.disabled = true; });
  $('#chargement').hidden = false;
  decalageAvions = 0;
  afficherAvancement({ libelle: 'Préparation des colis', phase: 'preparation', ecoule: 0, ecoule_phase: 0, budget: etat.parametres.temps_limite });
  try {
    const dem = await api('/api/placer_optimise_demarrer', { avions: etat.avions, colis: unites });
    const rep = await attendreCalcul(dem.id);
    const perime = etat.perime;
    installerAvions(rep.avions, etat.avionCourant);
    etat.perime = perime;
    $('#bilan-perime').hidden = !perime;
    const a = rep.ajout;
    const raisons = (a.detail || []).filter((d) => d.motif).map((d) => `${echapper(d.colis)} : ${echapper(d.motif)}`);
    notifier(`Placement optimisé : ${a.places} colis sur ${a.nouvelles_palettes} nouvelle(s) palette(s), palettes déjà calculées inchangées`
      + (a.non_places ? `, ${a.non_places} colis non placé(s)` : '') + '.' + (raisons.length ? `<br>${raisons.join('<br>')}` : ''),
      a.non_places > 0, true);
    return true;
  } catch (e) {
    notifier('Placement impossible : ' + e.message, true);
    return false;
  } finally {
    $('#chargement').hidden = true;
    $('#btn-optimiser').disabled = false;
    $$('[data-non-places]').forEach((b) => { b.disabled = false; });
  }
}
async function exporter(format, extra = {}) {
  try {
    const rep = await api('/api/exporter', { format, colis: etat.colis, parametres: etat.parametres, ...extra });
    $('#info-export').hidden = false;
    $('#info-export').innerHTML = `Fichier enregistré : <a href="${rep.url}" download>${echapper(rep.nom)}</a><br><span class="aide">${echapper(rep.chemin)}</span>`;
    notifier(`Fichier enregistré : ${rep.chemin} — <a href="${rep.url}" download>télécharger</a>`, false, true);
  } catch (e) { notifier('Export impossible : ' + e.message, true); }
}
/** Plan de chargement CSV : tous les avions (l'étape affichée pour l'avion courant, la solution finale des autres). */
function planCsv() {
  const lignes = [['avion', 'palette', 'type_palette', 'zone', 'numero_colis', 'classe', 'masse_kg', 'x_cm', 'y_cm', 'z_cm', 'dim_x_cm', 'dim_y_cm', 'dim_z_cm', 'emballage', 'fragile', 'non_gerbable', 'munition', 'priorite', 'destination', 'reference', 'dat', 'commentaire']];
  const oui = (v) => (v ? 'oui' : 'non');
  const fin = (c) => [oui(c.fragile), oui(c.non_gerbable), oui(c.munition), libellePriorite(c.priorite), c.destination || '', c.reference || '', c.dat || ''];
  etat.avions.forEach((a, k) => {
    const res = k === etat.avionCourant ? donnees() : a;
    const nom = a.nom || `Avion ${k + 1}`;
    for (const pal of res.palettes) {
      const tri = [...pal.placements].sort((x, y) => x.z - y.z || x.y - y.y || x.x - y.x);
      for (const p of tri) lignes.push([nom, pal.numero, pal.type, pal.zone, p.colis.numero, p.colis.classe, p.colis.masse, p.x, p.y, p.z, p.dx, p.dy, p.dz, p.colis.emballage || '', ...fin(p.colis), p.colis.commentaire]);
    }
    for (const n of res.non_places) lignes.push([nom, '', '', 'NON PLACÉ', n.colis.numero, n.colis.classe, n.colis.masse, '', '', '', n.colis.longueur, n.colis.largeur, n.colis.hauteur, n.colis.emballage || '', ...fin(n.colis), n.motif]);
  });
  return lignes.map((l) => l.map((v) => `"${String(v ?? '').replace(/"/g, '""')}"`).join(';')).join('\n');
}

// ---------------------------------------------------------------- fiche palette
function plan2D(p) {
  // Vue de dessus SVG : rectangles des colis (les plus hauts par-dessus), numéro au centre, couloirs en gris.
  const physX = p.largeur_physique || p.largeur, physY = p.longueur_physique || p.longueur;
  const W = 360, ech = W / physX, H = physY * ech;
  const dx = (p.marge_x || 0) * ech, dy = (p.marge_y || 0) * ech;
  const tri = [...p.placements].sort((a, b) => (a.z + a.dz) - (b.z + b.dz));
  const rects = tri.map((pl) => {
    const coul = etat.classes[pl.colis.classe]?.couleur || etat.classes['']?.couleur || '#b8c2cc';
    const x = dx + pl.x * ech, y = H - dy - (pl.y + pl.dy) * ech;
    return `<rect x="${x}" y="${y}" width="${pl.dx * ech}" height="${pl.dy * ech}" fill="${coul}" stroke="#1f2937" stroke-width="1"/>
      <text x="${x + pl.dx * ech / 2}" y="${y + pl.dy * ech / 2 + 4}" font-size="10" text-anchor="middle" font-family="Arial">${echapper(pl.colis.numero)}</text>`;
  }).join('');
  const nom = (dy > 0 || dx > 0) ? 'COULOIR' : 'CÔTÉ';
  const bandes = p.axe_cotes === 'x'
    ? `<rect x="0" y="0" width="${dx}" height="${H}" fill="#9aa3ad"/><rect x="${W - dx}" y="0" width="${dx}" height="${H}" fill="#9aa3ad"/>
       <text transform="translate(-6 ${H / 2}) rotate(-90)" font-size="9" text-anchor="middle" font-family="Arial">${nom} GAUCHE (x = 0)</text>
       <text transform="translate(${W + 12} ${H / 2}) rotate(90)" font-size="9" text-anchor="middle" font-family="Arial">${nom} DROIT (x maximal)</text>`
    : `<rect x="0" y="0" width="${W}" height="${dy}" fill="#9aa3ad"/><rect x="0" y="${H - dy}" width="${W}" height="${dy}" fill="#9aa3ad"/>
       <text x="${W / 2}" y="${H + 9}" font-size="9" text-anchor="middle" font-family="Arial">${nom} GAUCHE (y = 0)</text>
       <text x="${W / 2}" y="-3" font-size="9" text-anchor="middle" font-family="Arial">${nom} DROIT (y maximal)</text>`;
  // Gabarit de la palette 8 : l'avant est le bas du plan (y = 0) ; vide en rouge, zone basse en orange
  let gabarit = '';
  if (p.gabarit) {
    const g = p.gabarit, yAvant = H - dy;
    const vide = g.vide * ech, basse = g.zone_basse * ech;
    gabarit = `<rect x="${dx}" y="${yAvant - vide}" width="${W - 2 * dx}" height="${vide}" fill="rgba(220,38,38,.28)" stroke="#dc2626" stroke-dasharray="4 3"/>
      <rect x="${dx}" y="${yAvant - vide - basse}" width="${W - 2 * dx}" height="${basse}" fill="rgba(245,158,11,.25)" stroke="#f59e0b" stroke-dasharray="4 3"/>
      <text x="${W / 2}" y="${yAvant - vide / 2 + 3}" font-size="9" text-anchor="middle" font-family="Arial" fill="#991b1b">AVANT · VIDE ${nombre(g.vide)} cm</text>
      <text x="${W / 2}" y="${yAvant - vide - basse / 2 + 3}" font-size="9" text-anchor="middle" font-family="Arial" fill="#92400e">hauteur ≤ ${nombre(g.hauteur)} cm sur ${nombre(g.zone_basse)} cm</text>`;
  }
  return `<svg class="plan-2d" width="${W + 40}" height="${H + 20}" viewBox="-20 -10 ${W + 40} ${H + 20}" xmlns="http://www.w3.org/2000/svg">
    <rect x="0" y="0" width="${W}" height="${H}" fill="#eef1f5" stroke="#14213d" stroke-width="2"/>${bandes}${gabarit}${rects}
  </svg>`;
}
function ouvrirFiche() {
  const res = donnees();
  if (!res) return;
  const pals = etat.paletteCourante === 'ensemble' ? res.palettes : res.palettes.filter((p) => p.numero === etat.paletteCourante);
  const date = new Date().toLocaleString('fr-FR');
  const html = pals.map((p) => {
    const tri = [...p.placements].sort((a, b) => a.z - b.z || a.y - b.y || a.x - b.x);
    const lignes = tri.map((pl) => `<tr><td>${echapper(pl.colis.numero)}</td><td>${nombre(pl.colis.longueur, 1)} × ${nombre(pl.colis.largeur, 1)} × ${nombre(pl.colis.hauteur, 1)}</td>
      <td>${nombre(pl.colis.masse, 1)}</td><td>${pl.colis.classe ? `<span class="danger">${echapper(pl.colis.classe)}</span> ${echapper(libelleClasse(pl.colis.classe))}` : '—'}</td>
      <td>${echapper(libelleEmballage(pl.colis.emballage))}${manutention(pl.colis).length ? ` · <strong>${manutention(pl.colis).join(' · ')}</strong>` : ''}</td>
      <td>${libellePriorite(pl.colis.priorite)}${pl.colis.destination ? ` · ${echapper(pl.colis.destination)}` : ''}</td>
      <td>${nombre(pl.dx)} × ${nombre(pl.dy)} × ${nombre(pl.dz)}</td><td>${nombre(pl.x)} ; ${nombre(pl.y)} ; ${nombre(pl.z)}</td><td>${echapper(pl.colis.commentaire || '')}</td></tr>`).join('');
    const avert = res.verification.filter((m) => m.palette === p.numero).map((m) => `<div class="avert">${m.niveau === 'erreur' ? '<strong>Erreur</strong>' : 'Attention'} : ${echapper(m.message)}</div>`).join('');
    const iata = p.classes.filter((c) => etat.classes[c]?.iata);
    return `<div class="page-fiche">
      <div class="entete-fiche"><div><h1>${echapper(prefixeAvion())}Fiche palette n° ${p.numero}</h1><div>${echapper(p.libelle_type)} · ${p.zone === 'rampe' ? 'RAMPE' : 'soute'} · établie le ${date}</div></div>
      <div style="text-align:right"><strong>Palettisation A400M</strong><br>ETAA – transit aérien</div></div>
      <div class="resume-fiche">
        <div><div class="cle">Masse nette (kg)</div><div class="valeur">${nombre(p.masse, 1)}</div></div>
        <div><div class="cle">Charge maximale (kg)</div><div class="valeur">${nombre(p.masse_max)}</div></div>
        <div><div class="cle">Hauteur (cm)</div><div class="valeur">${nombre(p.hauteur, 1)}</div></div>
        <div><div class="cle">Colis</div><div class="valeur">${p.nombre_colis}</div></div>
        <div><div class="cle">Compacité pavé (%)</div><div class="valeur">${formatPct(p.indicateurs.compacite)}</div></div>
        <div><div class="cle">Remplissage volumique (%)</div><div class="valeur">${formatPct(p.indicateurs.remplissage_volumique)}</div></div>
        <div><div class="cle">Décalage du centre de masse (m)</div><div class="valeur">${formatM(p.indicateurs.decalage_horizontal)}</div></div>
        <div><div class="cle">Emplacement(s)</div><div class="valeur">${p.emplacements.length ? p.emplacements.join(', ') : '—'}</div></div>
      </div>
      <p><strong>Matières dangereuses :</strong> ${iata.length ? iata.map((c) => `${echapper(c)} (${echapper(libelleClasse(c))})`).join(', ') + ' — étiquette visible depuis un côté' : 'aucune'}${p.classes.some((c) => ['ARME', 'SECU'].includes(c)) ? ' · <strong>armement</strong>' : ''}</p>
      ${plan2D(p)}
      <table><thead><tr><th>N° colis</th><th>Dimensions L × l × h (cm)</th><th>kg</th><th>Classe</th><th>Emballage · manutention</th><th>Priorité · destination</th><th>Posé X × Y × Z (cm)</th><th>Position x ; y ; z (cm)</th><th>Commentaire</th></tr></thead><tbody>${lignes}</tbody></table>
      ${avert}
      <div class="signature"><div>Confectionnée par (nom, grade)</div><div>Contrôlée par (nom, grade) – signature</div></div>
    </div>`;
  }).join('<hr style="page-break-after:always;border:none">');
  $('#contenu-fiche').innerHTML = html;
  $('#dlg-fiche').showModal();
}

// ---------------------------------------------------------------- mémo
// Libellés des lignes et colonnes du tableau 9.3.A, comme sur le tableau imprimé.
const MEMO_COLONNES_IATA = { '1': '1 excl. 1.4S', '2.2/2.3': '2.2, 2.3', '9': '9 voir 9.3.2.1.3' };
const MEMO_LIGNES_IATA = { '1': '1 excluant 1.4S', '2.2/2.3': '2.2, 2.3', '9': '9 voir 9.3.2.1.3' };
function aeroports() {
  const o = etat.config?.memo?.oaci || {};
  return [...(o.metropole || []), ...(o.hors_metropole || [])];
}
/** « DIAP · Abidjan » si le code OACI est connu, sinon le texte saisi. */
function libelleDestination(code) {
  const a = aeroports().find((x) => x.code === String(code).trim().toUpperCase());
  return a ? `${a.code} · ${a.nom}` : code;
}
function sansAccents(s) {
  return String(s).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
}
function afficherMemoIata() {
  const m = etat.config.memo.iata;
  const cols = m.colonnes;
  const tete = cols.map((c) => `<th scope="col">${echapper(MEMO_COLONNES_IATA[c] || c)}</th>`).join('');
  const lignes = cols.map((r) => `<tr><th scope="row">${echapper(MEMO_LIGNES_IATA[r] || r)}</th>${cols.map((c) => {
    if (r === '1' && c === '1') return '<td class="voir">Voir 9.3.2.2.5</td>';
    const x = (m.incompatibilites[r] || []).includes(c);
    return `<td class="${x ? 'x' : 'libre'}" title="${echapper(`${MEMO_LIGNES_IATA[r] || r} et ${MEMO_COLONNES_IATA[c] || c} : ${x ? 'séparation exigée' : 'pas de séparation'}`)}">${x ? '×' : '—'}</td>`;
  }).join('')}</tr>`).join('');
  $('#memo-iata').innerHTML = `<h3>Tableau 9.3.A · Séparation entre colis (9.3.2)</h3>
    <div class="table-defilante"><table class="memo-iata"><thead><tr><th scope="col">Étiquette de danger</th>${tete}</tr></thead><tbody>${lignes}</tbody></table></div>
    <ul class="memo-notes">
      <li><b>×</b> : les colis portant ces deux étiquettes ne doivent pas être chargés l'un contre l'autre. L'application ne les met jamais sur la même palette.</li>
      <li><b>—</b> : pas de séparation exigée.</li>
      <li>Les explosifs 1.4S ne sont pas dans le tableau : aucune séparation exigée.</li>
      <li>Règle du projet, hors tableau : une arme et sa pièce de sécurité voyagent sur des palettes différentes.</li>
    </ul>
    <p class="aide">Ce tableau est celui que le calcul applique (fichier data/iata_9_3_A.json).</p>`;
}
function afficherMemoOaci() {
  const o = etat.config.memo.oaci;
  const filtre = sansAccents($('#memo-recherche').value.trim());
  const table = (titre, liste) => {
    const vus = liste.filter((a) => !filtre || sansAccents(a.nom).includes(filtre) || sansAccents(a.code).includes(filtre));
    return `<div><h3>${titre} <small>${vus.length} / ${liste.length}</small></h3><table class="memo-table-oaci"><thead><tr><th>Aéroport</th><th>Code OACI</th></tr></thead>
      <tbody>${vus.map((a) => `<tr><td>${echapper(a.nom)}</td><td class="code">${echapper(a.code)}</td></tr>`).join('') || '<tr><td colspan="2" class="aide">Aucun résultat</td></tr>'}</tbody></table></div>`;
  };
  $('#memo-oaci-tables').innerHTML = table('En métropole', o.metropole) + table('Hors métropole', o.hors_metropole);
}
function pageMemo(page) {
  for (const b of document.querySelectorAll('#dlg-memo [data-memo]')) {
    b.classList.toggle('actif', b.dataset.memo === page);
    b.setAttribute('aria-selected', b.dataset.memo === page);
  }
  $('#memo-iata').hidden = page !== 'iata';
  $('#memo-oaci').hidden = page !== 'oaci';
}
function ouvrirMemo(page = 'iata') {
  afficherMemoIata();
  afficherMemoOaci();
  pageMemo(page);
  $('#dlg-memo').showModal();
}

// ---------------------------------------------------------------- initialisation
async function initialiser() {
  etat.config = await api('/api/config');
  for (const c of etat.config.classes) etat.classes[c.code] = c;
  etat.parametres = { ...etat.config.parametres };
  chargerLocal();
  // Menu déroulant des classes
  const sel = $('#f-classe');
  for (const c of etat.config.classes) {
    const o = document.createElement('option');
    o.value = c.code; o.textContent = c.libelle;
    sel.appendChild(o);
  }
  // Suggestions de destination : les codes OACI du mémo
  $('#liste-oaci').innerHTML = aeroports().map((a) => `<option value="${echapper(a.code)}">${echapper(a.nom)}</option>`).join('');
  const selEmb = $('#f-emballage');
  for (const e of etat.config.emballages) {
    const o = document.createElement('option');
    o.value = e.code; o.textContent = e.libelle;
    selEmb.appendChild(o);
  }

  vue = new Vue3D($('#vue3d'), {
    surSelection: (placement, palette) => {
      if (placement) selectionnerColis(placement.colis.numero, palette.numero, true);
      else { etat.selection = null; afficherInfoColis(null); marquerSelectionListe(); afficherInfoPalette(etat.paletteCourante === 'ensemble' ? null : etat.paletteCourante); }
    },
    surSurvol: (info) => {
      let bulle = $('#vue3d .info-bulle');
      if (!info) { if (bulle) bulle.remove(); return; }
      if (!bulle) { bulle = document.createElement('div'); bulle.className = 'info-bulle'; $('#vue3d').appendChild(bulle); }
      const r = $('#vue3d').getBoundingClientRect();
      bulle.style.left = `${info.x - r.left}px`; bulle.style.top = `${info.y - r.top}px`;
      const c = info.placement.colis;
      bulle.textContent = `${c.numero} · ${nombre(c.masse, 1)} kg · ${nombre(info.placement.dx)}×${nombre(info.placement.dy)}×${nombre(info.placement.dz)} cm${c.classe ? ' · ' + c.classe : ''}`;
    },
  });

  initialiserSeparateurs();

  // Formulaire
  reinitialiserFormulaire();
  afficherListe();
  $('#formulaire-colis').addEventListener('submit', surSoumission);
  $('#btn-annuler-edition').addEventListener('click', reinitialiserFormulaire);
  $('#f-classe').addEventListener('change', surChangementClasse);
  $('#btn-ajouter-direct').addEventListener('click', surAjoutDirect);
  $('#table-colis').addEventListener('click', surClicListe);
  $('#table-colis').addEventListener('focusin', surFocusListe);
  // Largeur visible de la liste : l'en-tête des non placés y reste lisible même quand le tableau défile en largeur.
  const defilante = $('#table-colis').closest('.table-defilante');
  new ResizeObserver(() => defilante.style.setProperty('--largeur-liste', `${defilante.clientWidth}px`)).observe(defilante);
  $('#table-colis').addEventListener('change', surModifListe);
  $('#table-colis').addEventListener('keydown', surToucheListe);
  $('#btn-vider').addEventListener('click', () => {
    if (!etat.colis.length || confirm('Supprimer tous les colis de la liste ?')) {
      etat.colis = []; etat.resultat = null; etat.avions = []; etat.avionCourant = 0; etat.indexColis = {}; etat.selection = null;
      sauvegarderLocal(); afficherListe(); afficherOnglets(); afficherAvions(); majBoutonsDirects();
      $('#message-vue').hidden = false; vue.vider(); vue.demanderRendu(); afficherMessages(); $('#grille-bilan').innerHTML = '<p class="vide">Lancez un calcul pour obtenir le bilan.</p>'; $('#boutons-export').hidden = true;
      afficherInfoColis(null); afficherInfoPalette(null); $('#legende').innerHTML = ''; afficherEtapes(); afficherJournal(); reinitialiserFormulaire();
      afficherQualite(); $('#plan-bilan').hidden = true; $('#bilan-perime').hidden = true; etat.perime = false;
    }
  });
  const selExemple = $('#sel-exemple');
  for (const ex of etat.config.exemples) {
    const o = document.createElement('option');
    o.value = ex.cle; o.textContent = ex.titre; o.title = ex.description;
    selExemple.appendChild(o);
  }
  selExemple.addEventListener('change', async () => {
    const nom = selExemple.value;
    selExemple.value = '';
    if (!nom) return;
    if (etat.colis.length && !confirm('Remplacer la liste actuelle par cet exemple ?')) return;
    const rep = await api('/api/exemple?nom=' + encodeURIComponent(nom));
    const garde = { temps_limite: etat.parametres.temps_limite };
    etat.parametres = { ...etat.config.parametres, ...garde, ...(rep.parametres || {}) };
    etat.colis = rep.colis; sauvegarderLocal(); marquerPerime(); afficherListe(); reinitialiserFormulaire();
    notifier(`${rep.titre} : ${rep.colis.length} ligne(s) chargée(s)` + (rep.parametres ? ' avec les paramètres du notebook' : '')
      + ((rep.avertissements || []).length ? ` — ${rep.avertissements[0]}` : '') + '. Cliquez sur « Confectionner les palettes ».');
  });
  $('#btn-import-remplacer').addEventListener('click', () => validerImportExcel('remplacer'));
  $('#btn-import-ajouter').addEventListener('click', () => validerImportExcel('ajouter'));
  $('#btn-import-direct').addEventListener('click', () => validerImportExcel('direct'));
  $('#btn-import-annuler').addEventListener('click', () => { importEnAttente = null; $('#dlg-import').close(); });
  $('#table-import').addEventListener('change', surModifImport);
  $('#table-import').addEventListener('click', surClicImport);
  // Menu « Importer… » : cargo list modifiée, cargo list brute, ou liste CSV / projet JSON
  const menuImport = $('#menu-import');
  const basculerMenu = (ouvert) => { menuImport.hidden = !ouvert; $('#btn-importer').setAttribute('aria-expanded', String(ouvert)); };
  $('#btn-importer').addEventListener('click', (e) => { e.stopPropagation(); basculerMenu(menuImport.hidden); });
  menuImport.addEventListener('click', (e) => {
    const b = e.target.closest('[data-format]');
    if (!b) return;
    formatImport = b.dataset.format === 'texte' ? 'auto' : b.dataset.format;
    $('#fichier-import').accept = b.dataset.format === 'texte' ? '.csv,.txt,.json' : '.xlsx,.xlsm,.ods';
    basculerMenu(false);
    $('#fichier-import').click();
  });
  document.addEventListener('click', (e) => { if (!e.target.closest('.menu-import')) basculerMenu(false); });
  // Avions
  $('#btn-avions-ok').addEventListener('click', () => fermerDialogueAvions(copie(brouillonAvions)));
  $('#btn-avions-annuler').addEventListener('click', () => fermerDialogueAvions(null));
  $('#dlg-avions').addEventListener('close', () => { if (finDialogueAvions) fermerDialogueAvions(null); });
  $('#nb-avions').addEventListener('change', surNombreAvions);
  $('#liste-avions').addEventListener('change', surReglageAvion);
  // Contenu de la palette (colonne de droite) : un clic sur une ligne sélectionne le colis
  $('#contenu-palette').addEventListener('click', (e) => {
    const tr = e.target.closest('tr[data-colis]');
    if (tr && etat.paletteCourante !== 'ensemble') selectionnerColis(tr.dataset.colis, etat.paletteCourante, true);
  });
  $('#fichier-import').addEventListener('change', (e) => {
    if (e.target.files[0]) importerFichier(e.target.files[0]);
    e.target.value = '';
    e.target.accept = '.xlsx,.xlsm,.ods,.csv,.txt,.json';
  });
  $('#btn-enregistrer').addEventListener('click', () => exporter('projet'));
  $('#btn-exporter-colis').addEventListener('click', () => exporter('colis_csv'));
  $('#btn-optimiser').addEventListener('click', optimiser);
  $('#table-qualite').addEventListener('click', (e) => {
    const c = e.target.closest('[data-palette]');
    if (!c) return;
    etat.paletteCourante = parseInt(c.dataset.palette, 10);
    afficherOnglets(); afficherVue(); surlignerQualite();
  });
  $('#btn-plan-csv').addEventListener('click', () => exporter('plan_csv', { contenu: planCsv() }));
  $('#btn-plan-json').addEventListener('click', () => exporter('plan_json', { resultat: etat.avions.length > 1 ? { avions: etat.avions } : etat.resultat }));
  $('#btn-fiche').addEventListener('click', ouvrirFiche);
  $('#btn-fiche-fermer').addEventListener('click', () => $('#dlg-fiche').close());
  $('#btn-fiche-imprimer').addEventListener('click', () => window.print());

  // Paramètres
  $('#btn-parametres').addEventListener('click', ouvrirParametres);
  $('#btn-memo').addEventListener('click', () => ouvrirMemo());
  $('#btn-memo-fermer').addEventListener('click', () => $('#dlg-memo').close());
  for (const b of document.querySelectorAll('#dlg-memo [data-memo]')) b.addEventListener('click', () => pageMemo(b.dataset.memo));
  $('#memo-recherche').addEventListener('input', afficherMemoOaci);
  $('#btn-params-annuler').addEventListener('click', () => $('#dlg-parametres').close());
  $('#btn-params-defaut').addEventListener('click', () => { etat.parametres = { ...etat.config.parametres }; ouvrirParametres(); });
  $('#btn-regles-projet').addEventListener('click', appliquerReglesProjet);
  $('#form-parametres').addEventListener('input', () => { majAidePassagers(); majAideLargeurUtile(); majPlanParametres(); });
  $('#case-identiques').addEventListener('change', () => { majZoneModifiees(); majPlanParametres(); });
  $('#choix-emplacements').addEventListener('change', surChoixEmplacement);
  $('#champs-emplacements').addEventListener('input', surChampEmplacement);
  $('#form-parametres').addEventListener('submit', (e) => {
    e.preventDefault();
    etat.parametres = lireParametres();
    sauvegarderLocal();
    marquerPerime();
    majAideClasse();
    $('#dlg-parametres').close();
    notifier('Paramètres enregistrés. Relancez le calcul pour les appliquer.');
  });

  // Vue 3D
  $$('button.mode').forEach((b) => b.addEventListener('click', () => {
    $$('button.mode').forEach((x) => x.classList.toggle('actif', x === b));
    etat.mode = b.dataset.mode; vue.setMode(etat.mode); afficherLegende();
  }));
  $('#opt-etiquettes').addEventListener('change', (e) => vue.setEtiquettes(e.target.checked));
  $('#opt-opacite').addEventListener('input', (e) => vue.setOpacite(parseInt(e.target.value, 10) / 100));
  $('#btn-camera').addEventListener('click', () => vue.recadrer(false));
  $('#btn-dessus').addEventListener('click', () => vue.recadrer(true));
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { etat.selection = null; vue.selectionner(null); afficherInfoColis(null); marquerSelectionListe(); }
  });

  // Accès pour les tests automatisés
  window.palettiseur = { etat, optimiser, selectionnerColis, selectionnerLigne, changerAvion, placerSansRecalcul, placerEnOptimisant,
    unitesNonPlacees, ouvrirMemo, vue: () => vue };
}

initialiser().catch((e) => { console.error(e); notifier('Initialisation impossible : ' + e.message, true); });
