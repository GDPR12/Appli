"""Code du notebook ``CDP_11`` (heuristique, VND, recentrage, tassements), repris tel quel.

Ce module contient les fonctions du notebook sans modification de leur algorithme (cellules 4 à 45, hors affichages et
graphiques) : règles IATA et partition par DAT, **obligations de regroupement** (chaque priorité et chaque DAT tiennent
sur le nombre minimal de palettes que justifie une règle supérieure : masse, volume, encombrement au sol ou colis
incompatibles deux à deux ; jamais relâchées après un échec), heuristique à six essais par blocs obligatoires, contact latéral
entre colis, replacement plus bas, recentrage, tassement en trois dimensions, translation collective des empilements
puis reprise individuelle, vérification des appuis, transferts entre palettes, reconstruction de deux palettes en une,
contrôle indépendant et boucle VND. Les coordonnées sont celles du notebook : mètres, origine au
centre de chaque palette, centre des colis ; ``L`` (axe x) = 2,74 m, ``W`` (axe y) = 2,24 m. Les colis IATA à accès
imposé (les catégories ``A`` et ``B`` n'en ont pas) touchent une face de largeur, x = ±L/2, pendant la construction ;
``A`` (armes) et ``B`` (pièces de sécurité d'armes) restent incompatibles entre elles.

Quatre accroches ``HOOKS`` marquées « [APPLICATION] » permettent à l'application d'ajouter ses propres règles (lourd sur
léger, fragiles, munitions, gabarit de la palette 8, classes absentes du tableau) ; elles sont inactives tant que
``HOOKS`` est vide, et le module se comporte alors exactement comme le notebook. Les variables
``regrouper_par_destination``, ``regrouper_par_priorite``, ``regrouper_par_DAT``, ``support_minimal`` et ``marge_hauteur``
sont celles de la cellule 2 du notebook. L'enchaînement des phases et les
conversions vers les structures de l'application sont plus bas, dans la partie « Adaptation ».
"""

# ruff: noqa
from copy import deepcopy
from itertools import combinations, permutations
from math import isfinite
from numbers import Real
from time import perf_counter

# Notebook CDP_11, cellule 2 : réglages (modifiés pour chaque calcul par ``notebook_cdp.Contexte``)
regrouper_par_destination = True  # True : une seule destination par palette ; False : mélange autorisé.
regrouper_par_priorite = True     # True : regrouper obligatoirement chaque priorité.
regrouper_par_DAT = True          # True : regrouper obligatoirement chaque DAT renseigné.
# Chaque option est indépendante. False supprime la règle correspondante.
# Physique et IATA > destination exclusive > priorité > DAT > critères de qualité.
# Une séparation doit être justifiée par une règle supérieure, jamais par le score.
# Si destination activée, la chaîne vide constitue une destination à part entière.
support_minimal = 0.80      # fraction minimale de base soutenue
marge_hauteur = 0.05        # mètres : écart maximal de base du cinquième essai


class _Accroches:
    """Règles supplémentaires de l'application (None : comportement exact du notebook)."""
    incompatibles = None    # (a, b) -> bool, a et b étant des colis (dict) ou des classes : à ne jamais mêler
    regles = None           # (objets, palette) -> bool : règles de chargement supplémentaires


HOOKS = _Accroches()


# ======================================================================================================
# Notebook CDP_11, cellule 3 : Imports et déroulement du programme
# ======================================================================================================

# 03. Imports et déroulement du programme
# Rôle : Ordre : heuristique → VND → tassement 3D et recentrage. Exécuter les cellules dans l’ordre.

from itertools import combinations, permutations
from math import isfinite
from numbers import Real
from time import perf_counter


# ======================================================================================================
# Notebook CDP_11, cellule 4 : Règles et accès IATA
# ======================================================================================================

# 04. Règles et accès IATA
# Rôle : Définit les incompatibilités et les conditions d’accès latéral utilisées pendant le placement.
#Les catégories IATA "A" correspondent à "WEAPONS" et "B" correspondent à "WEAPONRY SECURITY PARTS".

INCOMPATIBILITES_IATA = {
    frozenset(("A", "B")),
    frozenset(("1", "2.1")), frozenset(("1", "2.2")),
    frozenset(("1", "2.3")), frozenset(("1", "3")),
    frozenset(("1", "4.1")), frozenset(("1", "4.2")),
    frozenset(("1", "4.3")), frozenset(("1", "5.1")),
    frozenset(("1", "5.2")), frozenset(("1", "8")),
    frozenset(("1", "9")), frozenset(("2.1", "9")),
    frozenset(("3", "5.1")), frozenset(("3", "9")),
    frozenset(("4.1", "9")), frozenset(("4.2", "5.1")),
    frozenset(("4.3", "8")), frozenset(("5.1", "9")),
}
CLASSES_IATA = {"A", "B", "1", "2.1", "2.2", "2.3", "3", "4.1", "4.2",
                "4.3", "5.1", "5.2", "8", "9"}

def classe_iata(objet):
    valeur = objet.get('iata', 0)
    if valeur in (0, None, '', '0'):
        return 0
    if isinstance(valeur, Real) and not isinstance(valeur, bool):
        return str(int(valeur)) if float(valeur).is_integer() else str(valeur)
    return str(valeur).strip().replace(',', '.')

def necessite_acces_iata(objet):
    """A/B portent seulement une incompatibilité, sans accès latéral imposé."""
    return classe_iata(objet) not in (0, 'A', 'B')


def classes_iata_incompatibles(a, b):
    # [APPLICATION] séparation supplémentaire (classes absentes du tableau du notebook)
    if HOOKS.incompatibles is not None and HOOKS.incompatibles(a, b):
        return True
    a, b = classe_iata(a) if isinstance(a, dict) else a, classe_iata(b) if isinstance(b, dict) else b
    return bool(a and b and a != b and frozenset((a, b)) in INCOMPATIBILITES_IATA)

def nombre_incompatibilites_iata(objet):
    classe = classe_iata(objet)
    return sum(classe in paire for paire in INCOMPATIBILITES_IATA) if classe else 0

def bornes_colis_place(objet, axe):
    dimension = {'x': 'l_place', 'y': 'w_place', 'z': 'h_place'}[axe]
    return objet[axe]-objet[dimension]/2, objet[axe]+objet[dimension]/2

def recouvrement_projection_iata(a, b, axe, precision=1e-8):
    amin, amax = bornes_colis_place(a, axe)
    bmin, bmax = bornes_colis_place(b, axe)
    return min(amax, bmax)-max(amin, bmin) > precision

def cotes_accessibles_iata(objet, objets, precision=1e-8):
    """Accès par les faces de largeur : x = -L/2 ou +L/2 (regard selon x)."""
    if not necessite_acces_iata(objet):
        return ()
    gauche, droite = True, True
    face_gauche, face_droite = bornes_colis_place(objet, 'x')
    for autre in objets:
        if autre is objet:
            continue
        # Un obstacle masque l’accès selon x seulement si ses projections y et z
        # recouvrent le colis. Deux colis côte à côte selon y restent accessibles.
        if not (recouvrement_projection_iata(objet, autre, 'y', precision) and
                recouvrement_projection_iata(objet, autre, 'z', precision)):
            continue
        autre_gauche, autre_droite = bornes_colis_place(autre, 'x')
        if autre_gauche < face_gauche-precision:
            gauche = False
        if autre_droite > face_droite+precision:
            droite = False
    return tuple(cote for cote, libre in (('x− (face de largeur)', gauche), ('x+ (face de largeur)', droite)) if libre)

def chargement_iata_valide(objets, precision=1e-8):
    """Incompatibilités et accès IATA ; destination unique seulement si activée."""
    if regrouper_par_destination and len({o.get('destination', '') for o in objets}) > 1:
        return False
    for rang, premier in enumerate(objets):
        for second in objets[rang+1:]:
            if classes_iata_incompatibles(premier, second):
                return False
    return all(not necessite_acces_iata(objet) or cotes_accessibles_iata(objet, objets, precision)
               for objet in objets)

def attribuer_cotes_iata(objets, precision=1e-8):
    """Mémorise un côté accessible pour les sorties."""
    for objet in objets:
        if not necessite_acces_iata(objet):
            objet.pop('acces_iata', None)
            continue
        cotes = cotes_accessibles_iata(objet, objets, precision)
        if not cotes:
            return False
        # Parmi les côtés visibles, choisir celui vers lequel le colis se trouve.
        # Éviter le biais x− dû à l'ordre de la liste quand les deux côtés sont libres.
        objet['acces_iata'] = min(cotes, key=lambda cote: objet['x'] if cote.startswith('x−') else -objet['x'])
    return True


# ======================================================================================================
# Notebook CDP_11, cellule 5 : Vérification des entrées
# ======================================================================================================

# 05. Vérification des entrées
# Rôle : Refuse les dimensions, identifiants ou paramètres invalides avant le calcul.

def valider_donnees(colis, palettes, temps_limite):
    if any(type(c.get('priorite', 1)) is not int or c.get('priorite', 1) not in (1, 2, 3, 4) for c in colis):
        raise ValueError('Chaque priorite doit être un entier : 1, 2, 3 ou 4.')
    if any(not isinstance(c.get('destination', ''), str) for c in colis):
        raise ValueError('Chaque destination doit être une chaîne de caractères.')
    for nom, valeur in (('regrouper_par_destination', regrouper_par_destination),
                        ('regrouper_par_priorite', regrouper_par_priorite),
                        ('regrouper_par_DAT', regrouper_par_DAT)):
        if not isinstance(valeur, bool):
            raise ValueError(f'{nom} doit être True ou False.')
    if any(not isinstance(c.get('DAT', ''), str) for c in colis):
        raise ValueError('DAT doit être une chaîne de caractères (vide si absent).')
    if not isinstance(support_minimal, Real) or isinstance(support_minimal, bool) or not isfinite(support_minimal) or not 0 < support_minimal <= 1:
        raise ValueError('support_minimal doit appartenir à ]0, 1].')
    if not isinstance(marge_hauteur, Real) or isinstance(marge_hauteur, bool) or not isfinite(marge_hauteur) or marge_hauteur < 0:
        raise ValueError('marge_hauteur doit être positive ou nulle, en mètres.')
    for objets, champs in ((colis, ('m', 'l', 'w', 'h')),
                           (palettes, ('M', 'L', 'W', 'H'))):
        ids = []
        for objet in objets:
            if 'id' not in objet:
                raise ValueError('Chaque colis et palette doit avoir un id.')
            ids.append(objet['id'])
            for champ in champs:
                valeur = objet.get(champ)
                if (not isinstance(valeur, Real) or isinstance(valeur, bool)
                        or not isfinite(valeur) or valeur <= 0):
                    raise ValueError(f"{objet['id']} : {champ} doit être un nombre positif fini.")
        if len(set(ids)) != len(ids):
            raise ValueError('Les identifiants doivent être uniques dans chaque liste.')
    if any(c.get('r') not in (0, 1) for c in colis):
        raise ValueError('Chaque colis doit avoir r = 0 ou r = 1.')
    classes_inconnues = sorted({classe_iata(c) for c in colis
                                if classe_iata(c) not in ({0} | CLASSES_IATA)})
    if classes_inconnues:
        raise ValueError(f'Classes IATA inconnues : {classes_inconnues}.')
    if not isinstance(temps_limite, Real) or not isfinite(temps_limite) or temps_limite <= 0:
        raise ValueError('temps_limite doit être un nombre positif fini de secondes.')

def resultat_sans_solution(statut):
    return {'statut': statut, 'optimal': False, 'nombre_palettes': None, 'palettes': []}

def partition_DAT(reference, regroupement=None):
    """Groupes de construction : destination, priorité, DAT puis compatibilité IATA.

    Coloration gloutonne des classes les plus contraintes d'abord.
    Les classes sans conflit partagent un groupe. Le nombre minimal de
    groupes n'est pas garanti pour un graphe quelconque.
    Chaque proposition reste soumise aux obligations calculées sur toutes les entrées.
    """
    actif = regrouper_par_DAT if regroupement is None else regroupement
    par_dat = {}
    affectations = {}
    for objet in reference:
        dat = objet.get('DAT', '')
        if not actif or not dat:
            affectations[objet['id']] = ('colis', objet['id'])
        else:
            par_dat.setdefault((dat, objet.get('destination', '') if regrouper_par_destination else '',
                               objet.get('priorite', 1) if regrouper_par_priorite else 0), []).append(objet)
    for (dat, destination, priorite), objets in par_dat.items():
        classes = {classe_iata(o) for o in objets}
        ordre = sorted(classes, key=lambda c: (
            -sum(classes_iata_incompatibles(c, autre) for autre in classes), str(c)))
        groupes, couleurs = [], {}
        for classe in ordre:
            numero = next((i for i, groupe in enumerate(groupes)
                           if all(not classes_iata_incompatibles(classe, autre)
                                  for autre in groupe)), len(groupes))
            if numero == len(groupes):
                groupes.append([])
            groupes[numero].append(classe)
            couleurs[classe] = numero
        for objet in objets:
            affectations[objet['id']] = ('DAT', dat, couleurs[classe_iata(objet)], destination, priorite)
    return affectations


def groupes_DAT(objets, reference=None, regroupement=None):
    """Conserve l'ordre de placement, avec une partition issue de toutes les entrées."""
    affectations = partition_DAT(objets if reference is None else reference, regroupement)
    groupes = {}
    for objet in objets:
        groupes.setdefault(affectations[objet['id']], []).append(objet)
    return list(groupes.values())


class PlacementIntrouvable(RuntimeError):
    pass


# Les trois options ne sont jamais relâchées à la suite d'un échec de recherche.
# Les bornes dépendent uniquement des entrées, jamais du chargement obtenu.
from functools import lru_cache

def contraintes_regroupement(reference, palettes):
    """Figer les données pour réutiliser les mêmes obligations pendant la recherche."""
    lignes = tuple((o['id'], o.get('destination', '') if regrouper_par_destination else None,
                    o.get('priorite', 1) if regrouper_par_priorite else None,
                    o.get('DAT', '') if regrouper_par_DAT else '', classe_iata(o), o['m'],
                    o['l'], o['w'], o['h'], o['r']) for o in reference)
    capacites = tuple((p['M'], p['L'], p['W'], p['H']) for p in palettes)
    return _obligations(lignes, capacites, frozenset(INCOMPATIBILITES_IATA))


@lru_cache(maxsize=16)
def _obligations(lignes, capacites, incompatibilites):
    """Plafond strict par groupe, égal à une borne inférieure démontrable.

    Par défaut un groupe tient sur une seule palette. Une séparation est
    admissible seulement si une règle supérieure impose plusieurs palettes.
    Si la borne est insuffisante, signaler un échec plutôt que la relever
    à partir d'une solution heuristique. Une borne ne prouve pas la faisabilité.
    """
    from math import ceil
    if not lignes or not capacites:
        return ()
    masse_max, longueur, largeur, hauteur = map(max, zip(*capacites))
    volume_max = max(l*w*h for _, l, w, h in capacites)
    infos = {o[0]:o for o in lignes}
    formes = {}
    for ident, dest, priorite, dat, danger, m, l, w, h, r in lignes:
        choix = ((l,w,h),(w,l,h)) if r == 1 else permutations((l,w,h))
        formes[ident] = {d for d in choix if all(v <= lim+1e-8 for v,lim in
                          zip(d,(longueur,largeur,hauteur)))}
    conflits = {i:set() for i in infos}
    motifs = {}
    for a,b in combinations(infos,2):
        motif = None
        if frozenset((infos[a][4],infos[b][4])) in incompatibilites:
            motif = 'IATA'
        elif infos[a][5]+infos[b][5] > masse_max+1e-6:
            motif = 'masse'
        elif formes[a] and formes[b] and not any(
                any(x+y <= lim+1e-6 for x,y,lim in zip(da,db,(longueur,largeur,hauteur)))
                for da in formes[a] for db in formes[b]):
            motif = 'dimensions'
        if motif:
            conflits[a].add(b)
            conflits[b].add(a)
            motifs[frozenset((a,b))] = motif

    def borne(ids):
        masse = sum(infos[i][5] for i in ids)
        volume = sum(infos[i][6]*infos[i][7]*infos[i][8] for i in ids)
        limites = [(1,'groupe indivisible'), (ceil(masse/(masse_max+1e-6)),'masse'),
                   (ceil(volume/(volume_max+1e-6)),'volume')]
        # Les colis plus hauts que la moitié du plafond ne peuvent se superposer.
        aire = sum(min(l*w for l,w,h in formes[i]) for i in ids
                   if formes[i] and min(d[2] for d in formes[i]) > hauteur/2+1e-6)
        limites.append((ceil(aire/(longueur*largeur+1e-6)), 'encombrement au sol'))
        # Une clique de k colis incompatibles deux à deux nécessite k palettes.
        # On ne prend jamais le nombre de couleurs d'un tri glouton pour une preuve.
        ordre = sorted(ids, key=lambda i:(-len(conflits[i] & ids), str(i)))
        for premier in ordre:
            clique = [premier]
            possibles = conflits[premier] & ids
            for i in ordre:
                if i in possibles:
                    clique.append(i)
                    possibles = possibles & conflits[i]
            if len(clique)>1:
                raisons = sorted({motifs[frozenset(p)] for p in combinations(clique,2)})
                limites.append((len(clique), ' + '.join(raisons)))
        return max(limites, key=lambda t:t[0])

    priorites, dats, sous_dats = {}, {}, {}
    for ident,dest,pr,dat,*_ in lignes:
        if pr is not None:
            priorites.setdefault((dest,pr),set()).add(ident)
        if dat:
            dats.setdefault((dest,dat),set()).add(ident)
            sous_dats.setdefault((dest,pr,dat),set()).add(ident)
    obligations = []
    solidaires = {}
    def ajouter(nom, ids, limite, raison):
        if len(ids)>1:
            obligations.append((nom,frozenset(ids),limite,raison))
    for (dest,pr),ids in priorites.items():
        limite,raison = borne(ids)
        ajouter(f'Priorité {pr} ({dest or "sans destination"})',ids,limite,raison)
        if limite == 1:
            for i in ids:
                solidaires[i] = ids
    for (dest,dat),ids in dats.items():
        # Si un DAT traverse des priorités indivisibles, les colis solidaires
        # de ces priorités doivent eux aussi tenir ensemble pour réunir le DAT.
        etendu = set().union(*(solidaires.get(i,{i}) for i in ids))
        limite,raison = borne(ids)
        imposee,motif = borne(etendu)
        if imposee > limite:
            limite,raison = imposee,'priorité supérieure et ' + motif
        ajouter(f'DAT {dat} ({dest or "sans destination"})',ids,limite,raison)
    for (dest,pr,dat),ids in sous_dats.items():
        if len(ids)<len(dats[dest,dat]):
            ajouter(f'DAT {dat}, priorité {pr}',ids,*borne(ids))
    return tuple(obligations)


def repartition_autorisee(charges, obligations):
    """Filtre rapide avant un transfert ou un échange sur une copie."""
    affectations = {o['id']:c['id'] for c in charges for o in c['colis']}
    return all(len({affectations[i] for i in ids if i in affectations}) <= limite
               for _,ids,limite,_ in obligations)


def blocs_indivisibles(ordre, obligations):
    """Réunir transitivement les colis devant impérativement rester ensemble."""
    blocs = {o['id']:{o['id']} for o in ordre}
    for _,ids,limite,_ in obligations:
        if limite != 1:
            continue
        union = set().union(*(blocs[i] for i in ids))
        for i in union:
            blocs[i] = union
    groupes = {}
    for o in ordre:
        groupes.setdefault(frozenset(blocs[o['id']]),[]).append(o)
    return list(groupes.values())


# ======================================================================================================
# Notebook CDP_11, cellule 6 : Classement des chargements complets
# ======================================================================================================

# 06. Classement des chargements complets
# Rôle : Comparer les palettes, les regroupements, les hauteurs et le sol occupé.
# Le contact latéral départage ensuite les essais avant le centrage des masses.

def nombre_palettes_A(charges):
    """Préférence de regroupement A, jamais une contrainte imposant une seule palette."""
    return sum(any(classe_iata(o)=='A' for o in charge['colis']) for charge in charges)


def dispersion_regroupements(charges, options=None):
    """Nombre de palettes supplémentaires occupées par chaque catégorie.

    Compté séparément par destination uniquement si sa séparation est activée.
    Exemple : une priorité sur trois palettes contribue 2, sur une palette contribue 0.
    Le DAT est un critère distinct, toujours comparé après celui de priorité.
    """
    options = options if options is not None else {
        'destination': regrouper_par_destination, 'priorite': regrouper_par_priorite,
        'DAT': regrouper_par_DAT}
    priorites, dats = {}, {}
    for index, charge in enumerate(charges):
        for objet in charge['colis']:
            destination = objet.get('destination', '') if options['destination'] else ''
            priorites.setdefault((destination, objet.get('priorite', 1)), set()).add(index)
            dat = objet.get('DAT', '')
            if dat:
                dats.setdefault((destination, dat), set()).add(index)
    return (sum(len(p)-1 for p in priorites.values()) if options['priorite'] else 0,
            sum(len(p)-1 for p in dats.values()) if options['DAT'] else 0)


def cle_regroupements(charges):
    """Départage des affectations déjà conformes aux obligations de regroupement."""
    charges = [c for c in charges if c['colis']]
    return (len(charges), *dispersion_regroupements(charges), nombre_palettes_A(charges))


def cle_heuristique_complete(resultat):
    """Même sélection pour tous les essais et les deux stratégies DAT."""
    charges=resultat['palettes']
    hauteur=max((c['hauteur_utilisee'] for c in charges),default=0.0)
    surface=sum(heuristique_aire_union([(*heuristique_bornes(o,'x'), *heuristique_bornes(o,'y'))
                 for o in c['colis'] if heuristique_bornes(o,'z')[0]<=1e-7]) for c in charges)
    return (*cle_regroupements(charges),round(hauteur,6),
            -round(surface,6),round(resultat['somme_hauteurs'],6),
            -round(contact_lateral_total(charges), 8),
            sum(abs(c['centre_masse_x'])+abs(c['centre_masse_y']) for c in charges))


# ======================================================================================================
# Notebook CDP_11, cellule 7 : Orientations autorisées dans l’heuristique
# ======================================================================================================

# 07. Orientations autorisées dans l’heuristique
# Rôle : Énumère les rotations possibles selon r, sans modifier les dimensions originales.

def heuristique_orientations(objet):
    dimensions = (objet['l'], objet['w'], objet['h'])
    choix = ((dimensions[0], dimensions[1], dimensions[2]),
             (dimensions[1], dimensions[0], dimensions[2])) if objet['r'] == 1 else permutations(dimensions)
    return list(dict.fromkeys(choix))


# ======================================================================================================
# Notebook CDP_11, cellule 8 : Limites géométriques des colis
# ======================================================================================================

# 08. Limites géométriques des colis
# Rôle : Convertit un centre et des dimensions en bornes sur un axe.

def heuristique_bornes(objet, axe):
    taille = {'x': 'l_place', 'y': 'w_place', 'z': 'h_place'}[axe]
    return objet[axe]-objet[taille]/2, objet[axe]+objet[taille]/2


# ======================================================================================================
# Notebook CDP_11, cellule 9 : Recouvrement entre deux colis
# ======================================================================================================

# 09. Recouvrement entre deux colis
# Rôle : Mesure leur intersection sur un axe pour les tests de collision et de support.

def heuristique_recouvrement(a, b, axe):
    amin, amax = heuristique_bornes(a, axe)
    bmin, bmax = heuristique_bornes(b, axe)
    return max(0.0, min(amax, bmax)-max(amin, bmin))


# ======================================================================================================
# Notebook CDP_11, cellule 10 : Union des surfaces de support
# ======================================================================================================

# 10. Union des surfaces de support
# Rôle : Additionne les zones couvertes sans compter deux fois leurs intersections.

def heuristique_aire_union(rectangles):
    if not rectangles:
        return 0.0
    xs = sorted({x for rectangle in rectangles for x in rectangle[:2]})
    aire = 0.0
    for gauche, droite in zip(xs, xs[1:]):
        intervalles = sorted((y0, y1) for x0, x1, y0, y1 in rectangles
                              if x0 < droite-1e-9 and x1 > gauche+1e-9)
        if not intervalles:
            continue
        bas, haut = intervalles[0]
        longueur = 0.0
        for y0, y1 in intervalles[1:]:
            if y0 <= haut:
                haut = max(haut, y1)
            else:
                longueur += haut-bas
                bas, haut = y0, y1
        longueur += haut-bas
        aire += (droite-gauche)*longueur
    return aire


# ======================================================================================================
# Notebook CDP_11, cellule 11 : Support des colis dans l’heuristique
# ======================================================================================================

# 11. Support des colis dans l’heuristique
# Rôle : Calcule la fraction de base soutenue à partir de l’union des surfaces de contact.

def heuristique_taux_support(candidat, places):
    bas = heuristique_bornes(candidat, 'z')[0]
    if bas <= 1e-7:
        return 1.0
    rectangles = []
    xmin, xmax = heuristique_bornes(candidat, 'x')
    ymin, ymax = heuristique_bornes(candidat, 'y')
    for support in places:
        if abs(heuristique_bornes(support, 'z')[1]-bas) > 1e-7:
            continue
        sx0, sx1 = heuristique_bornes(support, 'x')
        sy0, sy1 = heuristique_bornes(support, 'y')
        rectangle = (max(xmin, sx0), min(xmax, sx1),
                     max(ymin, sy0), min(ymax, sy1))
        if rectangle[1] > rectangle[0]+1e-9 and rectangle[3] > rectangle[2]+1e-9:
            rectangles.append(rectangle)
    return min(1.0, heuristique_aire_union(rectangles)/(candidat['l_place']*candidat['w_place']))


# ======================================================================================================
# Notebook CDP_11, cellule 12 : Validation d’un placement heuristique
# ======================================================================================================

# 12. Validation d’un placement heuristique
# Rôle : Filtre masse, limites, chevauchements, support et règles IATA avant le classement des candidats.

def heuristique_placement_valide(candidat, places, palette):
    if sum(o['m'] for o in places)+candidat['m'] > palette['M']+1e-8:
        return False, 0.0
    if (heuristique_bornes(candidat, 'x')[0] < -palette['L']/2-1e-8 or
            heuristique_bornes(candidat, 'x')[1] > palette['L']/2+1e-8 or
            heuristique_bornes(candidat, 'y')[0] < -palette['W']/2-1e-8 or
            heuristique_bornes(candidat, 'y')[1] > palette['W']/2+1e-8 or
            heuristique_bornes(candidat, 'z')[0] < -1e-8 or
            heuristique_bornes(candidat, 'z')[1] > palette['H']+1e-8):
        return False, 0.0
    for autre in places:
        if all(heuristique_recouvrement(candidat, autre, axe) > 1e-8 for axe in ('x', 'y', 'z')):
            return False, 0.0
    support = heuristique_taux_support(candidat, places)
    if support < support_minimal-1e-8:
        return False, support
    if necessite_acces_iata(candidat):
        # Un accès à gauche exige le contact avec x−, et inversement.
        # Cette obligation ne s'applique qu'à la construction heuristique.
        x0,x1 = heuristique_bornes(candidat,'x')
        cotes = cotes_accessibles_iata(candidat,places+[candidat])
        gauche = abs(x0+palette['L']/2)<=1e-7 and any(c.startswith('x−') for c in cotes)
        droite = abs(x1-palette['L']/2)<=1e-7 and any(c.startswith('x+') for c in cotes)
        if not (gauche or droite):
            return False,support
    # [APPLICATION] règles supplémentaires, évaluées seulement si le notebook accepte le placement
    valide = chargement_iata_valide(places+[candidat])
    if valide and HOOKS.regles is not None:
        valide = HOOKS.regles(places+[candidat], palette)
    return valide, support


# ======================================================================================================
# Notebook CDP_11, cellule 13 : Positions candidates de l’heuristique
# ======================================================================================================

# 13. Positions candidates de l’heuristique
# Rôle : Génère les coins, alignements et appuis qui seront testés pour chaque colis.

def heuristique_positions_candidates(l, w, h, places, palette):
    # Ensemble réduit de points physiques : coins du plateau, faces au sol
    # et points d'appui sur le dessus. On évite le produit de toutes les
    # coordonnées x, y et z, beaucoup trop coûteux.
    x_bords = {-palette['L']/2+l/2, 0.0, palette['L']/2-l/2}
    y_bords = {-palette['W']/2+w/2, 0.0, palette['W']/2-w/2}
    candidats = {(x, y, h/2) for x in x_bords for y in y_bords}
    for place in places:
        px0, px1 = heuristique_bornes(place, 'x')
        py0, py1 = heuristique_bornes(place, 'y')
        # Compléter les deux faces de largeur avec les alignements en y.
        # Cela permet d'essayer côte à côte des colis aux deux extrémités x,
        # au lieu de ne proposer que les trois ancrages initiaux du plateau.
        for xb in (-palette['L']/2+l/2, palette['L']/2-l/2):
            candidats.update((xb,y,h/2) for y in
                (py0-w/2,py0+w/2,place['y'],py1-w/2,py1+w/2)
                if abs(y)+w/2 <= palette['W']/2+1e-8)
        # Alignements contre chacune des quatre faces au niveau du sol.
        for x in (px0-l/2, px1+l/2):
            candidats.update((x, y, h/2) for y in (py0+w/2, place['y'], py1-w/2))
        for y in (py0-w/2, py1+w/2):
            candidats.update((x, y, h/2) for x in (px0+l/2, place['x'], px1-l/2))
        z = heuristique_bornes(place, 'z')[1]+h/2
        # Neuf alignements utiles au-dessus du support.
        xs_dessus = (px0+l/2, place['x'], px1-l/2)
        ys_dessus = (py0+w/2, place['y'], py1-w/2)
        candidats.update((x, y, z) for x in xs_dessus for y in ys_dessus)
    return sorted(candidats, key=lambda xyz: (xyz[2], abs(xyz[0])+abs(xyz[1])))


def heuristique_positions_iata_extremites(l, w, h, places, palette):
    """IATA : proposer uniquement les deux faces de largeur, x = ±L/2.

    La face extérieure du colis touche le bord ; son centre reste à une
    demi-longueur du bord. Le validateur vérifie ensuite l'accès du même côté.
    Les autres phases peuvent déplacer le colis tant qu'il reste accessible.
    """
    xs = (-palette['L']/2+l/2, palette['L']/2-l/2)
    ys = {-palette['W']/2+w/2, 0.0, palette['W']/2-w/2}
    bases = {0.0}
    for autre in places:
        y0,y1 = heuristique_bornes(autre,'y')
        ys.update((y0-w/2,y0+w/2,autre['y'],y1-w/2,y1+w/2))
        bases.add(heuristique_bornes(autre,'z')[1])
    return sorted({(x,y,base+h/2) for x in xs for y in ys for base in bases
                   if abs(x)+l/2 <= palette['L']/2+1e-8
                   and abs(y)+w/2 <= palette['W']/2+1e-8
                   and base+h <= palette['H']+1e-8},
                  key=lambda pos:(pos[2],abs(pos[0])+abs(pos[1]),pos))


def verifier_iata_aux_extremites(charges, palettes):
    """Assertion de construction uniquement, avant VND et recentrage."""
    capacites = {p['id']:p for p in palettes}
    for charge in charges:
        palette = capacites[charge['id']]
        for objet in charge['colis']:
            if not necessite_acces_iata(objet):continue
            x0,x1 = heuristique_bornes(objet,'x')
            cotes = cotes_accessibles_iata(objet,charge['colis'])
            gauche = abs(x0+palette['L']/2)<=1e-7 and any(c.startswith('x−') for c in cotes)
            droite = abs(x1-palette['L']/2)<=1e-7 and any(c.startswith('x+') for c in cotes)
            if not (gauche or droite):
                raise ValueError(f"Colis IATA {objet['id']} : absence de contact avec une face accessible.")
    return True


def positions_schema_120_80(l, w, h, palette):
    """Module de cinq bases : trois 80×120 et deux 120×80, soit 240×200 cm.

    Module centré sur le plateau ; si nécessaire, tourner tout le module.
    Les positions sont seulement proposées, jamais exemptées des contraintes.
    """
    tourne = False
    if palette['L']>=2.4-1e-8 and palette['W']>=2.0-1e-8:
        pass
    elif palette['L']>=2.0-1e-8 and palette['W']>=2.4-1e-8:
        tourne = True
    else:
        return []
    cases=[(-.8,-.4,.8,1.2),(0.,-.4,.8,1.2),(.8,-.4,.8,1.2),
           (-.6,.6,1.2,.8),(.6,.6,1.2,.8)]
    if tourne:
        cases=[(y,x,dy,dx) for x,y,dx,dy in cases]
    return [(x,y,h/2) for x,y,dx,dy in cases
            if abs(l-dx)<=1e-8 and abs(w-dy)<=1e-8 and h<=palette['H']+1e-8]


# ======================================================================================================
# Notebook CDP_11, cellule 14 : Départage des positions autorisées après application des regroupements
# ======================================================================================================

# 14. Départage des positions autorisées après application des regroupements
# Rôle : Les IATA restent obligatoirement sur une face accessible durant l'heuristique.

def surface_contact_lateral(candidat, places, tolerance=1e-8):
    """Aire commune des faces verticales réellement jointives, en m².

    Le contact sur x vaut la largeur commune sur y multipliée par la hauteur
    commune. Sur y, on utilise la longueur commune sur x. Les coins, les arêtes,
    le sol, le dessus des supports et les bords du plateau ne rapportent rien.
    Les colis ont déjà passé les contrôles de collision et d’appui.
    """
    aire = 0.0
    x0, x1 = heuristique_bornes(candidat, 'x')
    y0, y1 = heuristique_bornes(candidat, 'y')
    z0, z1 = heuristique_bornes(candidat, 'z')
    for voisin in places:
        bas, haut = heuristique_bornes(voisin, 'z')
        dz = min(z1, haut) - max(z0, bas)
        if dz <= tolerance:
            continue
        gauche, droite = heuristique_bornes(voisin, 'x')
        avant, arriere = heuristique_bornes(voisin, 'y')
        if abs(x1-gauche) <= tolerance or abs(x0-droite) <= tolerance:
            aire += dz * max(0.0, min(y1, arriere) - max(y0, avant))
        elif abs(y1-avant) <= tolerance or abs(y0-arriere) <= tolerance:
            aire += dz * max(0.0, min(x1, droite) - max(x0, gauche))
    return aire


def contact_lateral_total(charges):
    """Compter chaque paire une seule fois dans chaque palette."""
    return sum(surface_contact_lateral(o, charge['colis'][:i])
               for charge in charges for i, o in enumerate(charge['colis']))


def heuristique_score_position(candidat, places, palette, nouvelle, support):
    tous=places+[candidat]
    hauteur=max(heuristique_bornes(o,'z')[1] for o in tous)
    distance_iata=0.0
    if necessite_acces_iata(candidat):
        x0,x1=heuristique_bornes(candidat,'x')
        cotes=cotes_accessibles_iata(candidat,tous)
        distance_iata=min((x0+palette['L']/2 if cote.startswith('x−')
            else palette['L']/2-x1 for cote in cotes),default=float('inf'))
    def surface_sol(objets):
        return heuristique_aire_union([(*heuristique_bornes(o,'x'),*heuristique_bornes(o,'y'))
            for o in objets if heuristique_bornes(o,'z')[0]<=1e-7])
    gain=(surface_sol(tous)-surface_sol(places))/(palette['L']*palette['W'])
    masse=sum(o['m'] for o in tous)
    cx=sum(o['m']*o['x'] for o in tous)/masse
    cy=sum(o['m']*o['y'] for o in tous)/masse
    # Un A rejoint de préférence les A déjà placés. B et les catégories
    # ordinaires n'ont aucune préférence de regroupement particulière.
    nouvelle_palette_A = int(classe_iata(candidat)=='A' and
                              not any(classe_iata(o)=='A' for o in places))
    # Le filtrage obligatoire intervient avant ce départage des positions permises.
    nouvelle_priorite = int(regrouper_par_priorite and not any(o.get('priorite', 1)==candidat.get('priorite', 1) for o in places))
    dat = candidat.get('DAT', '')
    nouveau_dat = int(regrouper_par_DAT and bool(dat) and not any(o.get('DAT', '')==dat for o in places))
    # Après la hauteur, maximiser la surface de contact avant de départager
    # les positions par l’occupation du sol, l’appui puis le centrage.
    contact = surface_contact_lateral(candidat, places)
    return (int(nouvelle),nouvelle_priorite,nouveau_dat,nouvelle_palette_A,round(distance_iata,8),
            round(heuristique_bornes(candidat,'z')[0],8),round(hauteur,8),
            -round(contact,8),-round(gain,8),-support,abs(cx)/palette['L']+abs(cy)/palette['W'],
            abs(candidat['x'])+abs(candidat['y']))


# ======================================================================================================
# Notebook CDP_11, cellule 15 : Construction du chargement heuristique
# ======================================================================================================

# 15. Construction du chargement heuristique
# Rôle : Essaie les ordres de colis et conserve le meilleur placement selon les priorités existantes.

def construire_placement_heuristique(colis, palettes, utiliser_groupes_dat=None):
    """Construit plusieurs placements par points extrêmes et conserve le meilleur.

    Cinq essais usuels, plus un sixième essai 120×80 si applicable.
    Hiérarchie : physique/IATA, destination, priorité, DAT, palettes ouvertes, regroupement A, IATA extérieurs, base la plus
    basse, hauteur de la palette, emboîtement, surface au sol, appuis et centrage.
    Construction IATA : contact obligatoire avec sa face de largeur accessible.
    """
    from copy import deepcopy

    utiliser_groupes_dat = regrouper_par_DAT if utiliser_groupes_dat is None else utiliser_groupes_dat
    obligations = contraintes_regroupement(colis, palettes)
    par_colis = {o['id']:[(ids,limite) for _,ids,limite,_ in obligations if o['id'] in ids]
                 for o in colis}
    orientations = heuristique_orientations

    bornes = heuristique_bornes

    recouvrement = heuristique_recouvrement

    aire_union = heuristique_aire_union

    taux_support = heuristique_taux_support

    placement_valide = heuristique_placement_valide

    positions_candidates = heuristique_positions_candidates

    score_position = heuristique_score_position

    maxima = {cle: max(c[cle] if cle == 'm' else c['l']*c['w']*c['h'] if cle == 'volume'
                       else max(c['l'], c['w'], c['h']) for c in colis)
              for cle in ('m', 'volume', 'dimension')}
    def difficulte(c):
        volume = c['l']*c['w']*c['h']
        surface = max(c['l']*c['w'], c['l']*c['h'], c['w']*c['h'])
        surface_palette = min(p['L']*p['W'] for p in palettes)
        return (4*volume/maxima['volume'] + 3*surface/surface_palette +
                2*c['m']/maxima['m'] + max(c['l'], c['w'], c['h'])/maxima['dimension'])

    def priorite_iata(c):
        # IATA à accès imposé, puis A pour anticiper leur regroupement, puis tous les autres.
        # B reçoit exactement la même priorité qu’un colis ordinaire.
        return (2 if necessite_acces_iata(c) else 1 if classe_iata(c)=='A' else 0,
                nombre_incompatibilites_iata(c) if necessite_acces_iata(c) else 0,
                c.get('destination', '') if regrouper_par_destination else '',
                -c.get('priorite', 1) if regrouper_par_priorite else 0)

    ordres = [
        # Avec r=0, on privilégie l'orientation basse offrant la plus grande base.
        sorted(colis, key=lambda c: (*priorite_iata(c),
               max(l*w for l, w, h in orientations(c)), c['m']), reverse=True),
        sorted(colis, key=lambda c: (*priorite_iata(c), difficulte(c)), reverse=True),
        sorted(colis, key=lambda c: (*priorite_iata(c), c['l']*c['w']*c['h']), reverse=True),
        sorted(colis, key=lambda c: (*priorite_iata(c), c['m']), reverse=True),
    ]
    # Cinquième essai : couches partielles de hauteurs proches, sans imposer
    # une couche uniforme à toute la palette. Les IATA restent prioritaires.
    def groupe_hauteur(objet):
        hauteur = min(h for l, w, h in orientations(objet))
        return round(hauteur/max(marge_hauteur, 0.01))
    ordres.append(sorted(colis, key=lambda c: (
        *priorite_iata(c), -groupe_hauteur(c),
        max(l*w for l, w, h in orientations(c)), c['m']), reverse=True))

    def compatible_schema(objet):
        return any(positions_schema_120_80(l,w,h,p)
                   for l,w,h in orientations(objet) for p in palettes)
    schema_actif = any(compatible_schema(o) for o in colis)
    if schema_actif:
        # Priorités IATA et A conservées ; les bases standard sont traitées
        # ensemble, avec les plus hauts colis en premier pour cet essai seulement.
        ordres.append(sorted(colis,key=lambda c:(*priorite_iata(c),compatible_schema(c),
            c['h'],c['m']),reverse=True))

    def potentiel_plateforme(candidat, places, palette, restants):
        # Petit regard en avance : essayer de poser jusqu'à trois grands colis
        # restants sur le niveau créé, simultanément, sans chevauchement.
        # Les appuis doivent être exactement coplanaires ; la marge n'autorise
        # jamais de faux contacts entre des faces à des hauteurs différentes.
        niveau = bornes(candidat, 'z')[1]
        simulation = places+[candidat]
        prochains = sorted(restants, key=lambda o: max(
            l*w for l, w, h in orientations(o)), reverse=True)[:3]
        nombre, surface = 0, 0.0
        for futur in prochains:
            retenu = None
            for l, w, h in orientations(futur):
                for x, y, z in (heuristique_positions_iata_extremites if necessite_acces_iata(futur) else positions_candidates)(l, w, h, simulation, palette):
                    if abs(z-h/2-niveau) > 1e-7:
                        continue
                    proposition = dict(id=futur['id'], DAT=futur.get('DAT', ''), priorite=futur.get('priorite', 1), destination=futur.get('destination', ''), m=futur['m'], iata=classe_iata(futur),
                        x=x, y=y, z=z, l_place=l, w_place=w, h_place=h)
                    valide, _ = placement_valide(proposition, simulation, palette)
                    if valide:
                        retenu = proposition
                        break
                if retenu is not None:
                    break
            if retenu is not None:
                simulation.append(retenu)
                nombre += 1
                surface += retenu['l_place']*retenu['w_place']
        return nombre, surface

    meilleurs, essais = None, []
    debut = perf_counter()
    for numero, ordre in enumerate(ordres, 1):
        charges = []
        positions_testees = 0
        echec = None
        instantane_iata = []
        ids_iata = {o['id'] for o in colis if necessite_acces_iata(o)}
        def placer_sequence(sequence, charges, indice_force=None, capture=None):
            nonlocal positions_testees
            echec = None
            for rang_objet, objet in enumerate(sequence):
                meilleur = None
                meilleur_sol = None
                candidats_valides = []
                # Les palettes déjà ouvertes sont testées, puis une seule nouvelle palette.
                indices = list(range(len(charges)))
                if len(charges) < len(palettes):
                    indices.append(len(charges))
                if indice_force is not None:
                    indices = [indice_force]
                # Au plafond autorisé, seules les palettes du groupe restent candidates.
                # Cette règle vaut aussi lors de l'essai dans l'ordre individuel.
                for ids,limite in par_colis[objet['id']]:
                    utilisees = {k for k,c in enumerate(charges) if any(o['id'] in ids for o in c['colis'])}
                    if len(utilisees) >= limite:
                        indices = [k for k in indices if k in utilisees]
                for p in indices:
                    palette = palettes[p]
                    places = charges[p]['colis'] if p < len(charges) else []
                    if regrouper_par_destination and places and places[0].get('destination', '') != objet.get('destination', ''):
                        continue
                    for l, w, h in orientations(objet):
                        generateur = heuristique_positions_iata_extremites if necessite_acces_iata(objet) else positions_candidates
                        positions = generateur(l,w,h,places,palette)
                        schema = positions_schema_120_80(l,w,h,palette) if numero==6 else []
                        if schema:
                            positions = sorted(set(positions)|set(schema),key=lambda xyz:(xyz[2],abs(xyz[0])+abs(xyz[1]),xyz))
                        for x, y, z in positions:
                            positions_testees += 1
                            candidat = {'id': objet['id'], 'DAT': objet.get('DAT', ''), 'priorite': objet.get('priorite', 1), 'destination': objet.get('destination', ''), 'm': objet['m'], 'iata': classe_iata(objet),
                                         'x': x, 'y': y, 'z': z,
                                         'l_place': l, 'w_place': w, 'h_place': h}
                            valide, support = placement_valide(candidat, places, palette)
                            if not valide:
                                continue
                            score = score_position(candidat, places, palette, p == len(charges), support)
                            if numero==6:
                                # Essai structuré : à palette, regroupement A, accès et
                                # niveau identiques, préférer les cases du module.
                                # Sinon, les positions ordinaires restent disponibles.
                                hors_schema = int(not any(abs(x-a)<1e-8 and abs(y-b)<1e-8 and abs(z-d)<1e-8 for a,b,d in schema))
                                score = score[:6]+(hors_schema,)+score[6:]
                            choix = (score, p, candidat)
                            if z-h/2 <= 1e-7 and (meilleur_sol is None or score < meilleur_sol[0]):
                                meilleur_sol = choix
                            if numero == 5:
                                candidats_valides.append(choix)
                            if meilleur is None or choix[0] < meilleur[0]:
                                meilleur = choix
                if numero == 5 and candidats_valides:
                    # Garder les préférences palettes, priorité, DAT, A et bord IATA,
                    # puis borner la base à minimum + marge. Seul ce cinquième essai
                    # peut préférer une base légèrement plus haute.
                    priorite = min(choix[0][:5] for choix in candidats_valides)
                    groupe = [choix for choix in candidats_valides if choix[0][:5] == priorite]
                    base_min = min(bornes(choix[2], 'z')[0] for choix in groupe)
                    proches = [choix for choix in groupe
                               if bornes(choix[2], 'z')[0] <= base_min+marge_hauteur+1e-8]
                    # Regard en avance borné : diversifier les hauteurs avant de
                    # compléter jusqu'à huit candidats pour limiter le surcoût.
                    proches.sort(key=lambda choix: choix[0])
                    selection, niveaux = [], set()
                    for choix in proches:
                        cle = (choix[1], round(bornes(choix[2], 'z')[0], 7),
                               round(choix[2]['h_place'], 7))
                        if cle not in niveaux and len(selection) < 8:
                            selection.append(choix)
                            niveaux.add(cle)
                    for choix in proches:
                        if len(selection) >= 8:
                            break
                        if not any(choix is retenu for retenu in selection):
                            selection.append(choix)
                    meilleur = min(selection, key=lambda choix: (
                        tuple(-v for v in potentiel_plateforme(
                            choix[2], charges[choix[1]]['colis'] if choix[1] < len(charges) else [],
                            palettes[choix[1]], sequence[rang_objet+1:])),
                        choix[0]))
                if meilleur is None:
                    echec = objet['id']
                    break
                score_retenu, p, candidat = meilleur
                # Conserver une explication factuelle, y compris si l'essai 5
                # privilégie une plateforme. Le contact reste une préférence géométrique.
                if candidat['z']-candidat['h_place']/2 > 1e-7:
                    raison = 'aucune_position_au_sol_valide_proposee'
                    if meilleur_sol is not None:
                        noms = ('nouvelle_palette','regroupement_priorite','regroupement_DAT','regroupement_A','distance_face_accessible',
                                'hauteur_base','hauteur_palette','contact_lateral','surface_sol',
                                'appui','centre_masse','distance_centre')
                        if numero==6:
                            noms=noms[:6]+('schema_120_80',)+noms[6:]
                        rang = next((i for i,(a,b) in enumerate(zip(score_retenu,meilleur_sol[0])) if a!=b),None)
                        raison = ('plateforme_essai_5' if score_retenu>meilleur_sol[0] else
                                  noms[rang] if rang is not None and rang<len(noms) else 'departage_secondaire')
                    candidat['_diagnostic_empilement'] = dict(id=candidat['id'],raison=raison,
                        score_retenu=score_retenu, score_sol=meilleur_sol[0] if meilleur_sol else None,
                        position_sol={k:meilleur_sol[2][k] for k in ('x','y','z')} if meilleur_sol else None,
                        palette_sol=palettes[meilleur_sol[1]]['id'] if meilleur_sol else None)
                if p == len(charges):
                    charges.append({'id': palettes[p]['id'], 'colis': []})
                charges[p]['colis'].append(candidat)
                attribuer_cotes_iata(charges[p]['colis'])
                # Capturer l'état réellement atteint, pas un filtrage du résultat final.
                # Les simulations DAT non retenues ne doivent pas fournir la vue.
                if capture is not None and not capture and ids_iata and necessite_acces_iata(objet):
                    presents = {o['id'] for charge in charges for o in charge['colis']}
                    if ids_iata <= presents:
                        capture.append(deepcopy(charges))
            return echec

        if not utiliser_groupes_dat:
            echec = placer_sequence(ordre, charges, capture=instantane_iata)
        else:
            # Chaque groupe est essayé en entier sur une copie de chaque palette.
            # Un essai incomplet est abandonné : aucun sous-groupe compatible n'est engagé partiellement.
            for groupe_dat in blocs_indivisibles(ordre, obligations):
                meilleur_groupe = None
                indices = list(range(len(charges)))
                if len(charges) < len(palettes):
                    indices.append(len(charges))
                for p in indices:
                    simulation = deepcopy(charges)
                    capture = []
                    if placer_sequence(groupe_dat, simulation, p, capture=capture) is not None:
                        continue
                    objets = simulation[p]['colis']
                    hauteur = max(bornes(o, 'z')[1] for o in objets)
                    surface = aire_union([(*bornes(o, 'x'), *bornes(o, 'y'))
                        for o in objets if bornes(o, 'z')[0] <= 1e-7])
                    cle_groupe = (*cle_regroupements(simulation), hauteur,
                                  -round(contact_lateral_total(simulation), 8), -surface, p)
                    if meilleur_groupe is None or cle_groupe < meilleur_groupe[0]:
                        meilleur_groupe = (cle_groupe, simulation, capture)
                if meilleur_groupe is None:
                    echec = groupe_dat[0]['id']
                    break
                charges = meilleur_groupe[1]
                if meilleur_groupe[2]:
                    instantane_iata = meilleur_groupe[2]
        if echec is not None:
            essais.append({'ordre': numero, 'plateformes': numero == 5, 'schema_120_80': numero == 6, 'echec_colis': echec, 'positions': positions_testees})
            continue
        verifier_iata_aux_extremites(charges,palettes)
        for charge in charges:
            objets = charge['colis']
            masse = sum(o['m'] for o in objets)
            charge.update(masse_totale=masse,
                          hauteur_utilisee=max(bornes(o, 'z')[1] for o in objets),
                          centre_masse_x=sum(o['m']*o['x'] for o in objets)/masse,
                          centre_masse_y=sum(o['m']*o['y'] for o in objets)/masse)
        resultat = {'statut': 'heuristique', 'optimal': False, 'optimal_nombre': False,
                    'optimal_hauteur': False, 'nombre_palettes': len(charges),
                    'palettes': charges, 'somme_hauteurs': sum(c['hauteur_utilisee'] for c in charges)}
        resultat['diagnostic_empilements'] = [dict(o['_diagnostic_empilement'])
            for charge in charges for o in charge['colis'] if '_diagnostic_empilement' in o]
        vue_iata = {'palettes': instantane_iata[0] if instantane_iata else [],
                    'nombre_palettes': len(instantane_iata[0]) if instantane_iata else 0,
                    'etat_partiel': True, 'sans_iata': not ids_iata,
                    'ids_couleurs': sorted(str(o['id']) for o in colis)}
        actualiser_chargement(vue_iata, palettes)
        resultat['apres_placement_iata'] = vue_iata
        resultat['ids_couleurs'] = vue_iata['ids_couleurs']
        surface_utilisee = sum(aire_union([(*bornes(o, 'x'), *bornes(o, 'y'))
            for o in charge['colis'] if bornes(o, 'z')[0] <= 1e-7]) for charge in charges)
        hauteur_globale = max(c['hauteur_utilisee'] for c in charges)
        if not repartition_autorisee(charges, obligations):
            continue
        cle = cle_heuristique_complete(resultat)
        essais.append({'ordre': numero, 'plateformes': numero == 5, 'schema_120_80': numero == 6, 'palettes': len(charges),
                       'hauteur': resultat['somme_hauteurs'], 'positions': positions_testees})
        if meilleurs is None or cle < meilleurs[0]:
            meilleurs = (cle, deepcopy(resultat), numero)
    if meilleurs is None:
        raise PlacementIntrouvable("Aucun placement conforme trouvé. Aucun regroupement relâché. "
                                   "La recherche ne prouve pas l’impossibilité du chargement.")
    resultat = meilleurs[1]
    resultat['heuristique'] = {'strategie': 'blocs_obligatoires' if utiliser_groupes_dat else 'ordre_individuel_controle', 'ordre_retenu': meilleurs[2], 'duree': perf_counter()-debut, 'essais': essais,
                                'positions_testees': sum(e['positions'] for e in essais)}
    return resultat


# ======================================================================================================
# Notebook CDP_11, cellule 16 : Comparaison des stratégies de placement
# ======================================================================================================

# 16. Comparaison des stratégies de placement
# Rôle : Comparer deux ordres de construction sous les mêmes contraintes obligatoires.

def choisir_heuristique(colis,palettes):
    debut=perf_counter()
    # L'ordre de construction change, les options de la cellule 02 restent inchangées.
    strategies=[True,False] if regrouper_par_DAT or regrouper_par_priorite else [False]
    bilans=[]
    meilleur=None
    for grouper in strategies:
        nom='blocs_obligatoires' if grouper else 'ordre_individuel_controle'
        depart=perf_counter()
        try:
            candidat=construire_placement_heuristique(colis,palettes,utiliser_groupes_dat=grouper)
        except PlacementIntrouvable as erreur:
            # Un groupe trop grand peut échouer alors que le mode individuel réussit.
            bilans.append({'strategie':nom,'reussie':False,'raison':str(erreur),
                           'duree':perf_counter()-depart})
            continue
        controle=controler_chargement_independant(candidat,colis,palettes)
        if not controle['valide']:
            bilans.append({'strategie':nom,'reussie':False,'raison':'; '.join(controle['erreurs']),
                           'duree':perf_counter()-depart})
            continue
        cle=cle_heuristique_complete(candidat)
        bilans.append({'strategie':nom,'reussie':True,'palettes':cle[0],
                       'dispersion_priorites':cle[1],'dispersion_DAT':cle[2],
                       'palettes_A':cle[3],'hauteur_maximale':cle[4],'duree':perf_counter()-depart,
                       'positions':candidat['heuristique']['positions_testees'],
                       'essais':candidat['heuristique']['essais']})
        if meilleur is None or cle<meilleur[0]:
            meilleur=(cle,candidat)
    if meilleur is None:
        raise PlacementIntrouvable('Aucune stratégie de placement réussie : '+
                           '; '.join(b['strategie']+' : '+b['raison'] for b in bilans))
    resultat=meilleur[1]
    resultat['heuristique']['strategies']=bilans
    resultat['heuristique']['duree']=perf_counter()-debut
    resultat['heuristique']['positions_testees']=sum(b.get('positions',0) for b in bilans)
    return resultat


# ======================================================================================================
# Notebook CDP_11, cellule 17 : Orientations permises pour le replacement
# ======================================================================================================

# 17. Orientations permises pour le replacement
# Rôle : Respecte r et les dimensions originales du colis.

def abaissement_orientations(objet, donnees):
    original = donnees.get(objet['id'])
    if original is None:
        # Sans donnée r, conserver l'orientation plutôt qu'autoriser une rotation inconnue.
        return [(objet['l_place'], objet['w_place'], objet['h_place'])]
    l, w, h = original['l'], original['w'], original['h']
    choix = [(l, w, h), (w, l, h)] if original['r'] == 1 else permutations((l, w, h))
    return sorted(set(choix), key=lambda d: (d[2], -d[0]*d[1], d[0], d[1]))


# ======================================================================================================
# Notebook CDP_11, cellule 18 : Emplacements latéraux pour le replacement
# ======================================================================================================

# 18. Emplacements latéraux pour le replacement
# Rôle : Combine les alignements avec les bords et les faces des colis.

def abaissement_positions_xy(l, w, objets, palette, ancien, precision):
    # Toutes les combinaisons des alignements avec les bords et faces :
    # elles permettent de rejoindre les emplacements au sol et les appuis voisins.
    xs = {-palette['L']/2+l/2, palette['L']/2-l/2, 0.0, ancien['x']}
    ys = {-palette['W']/2+w/2, palette['W']/2-w/2, 0.0, ancien['y']}
    for autre in objets:
        for face in bornes_colis_place(autre, 'x'):
            xs.update((face-l/2, face+l/2))
        for face in bornes_colis_place(autre, 'y'):
            ys.update((face-w/2, face+w/2))
    xs = sorted(x for x in xs if -palette['L']/2-precision <= x-l/2
                and x+l/2 <= palette['L']/2+precision)
    ys = sorted(y for y in ys if -palette['W']/2-precision <= y-w/2
                and y+w/2 <= palette['W']/2+precision)
    # Favoriser les petits déplacements entre emplacements d'égale hauteur.
    return sorted(((x, y) for x in xs for y in ys),
                  key=lambda xy: (abs(xy[0]-ancien['x'])+abs(xy[1]-ancien['y']), xy))


# ======================================================================================================
# Notebook CDP_11, cellule 19 : Comparaison des replacements
# ======================================================================================================

# 19. Comparaison des replacements
# Rôle : Classe les solutions par hauteur, surface utilisée et sommets des colis.

def abaissement_qualite(objets, palette, precision):
    # Objectifs lexicographiques : hauteur, occupation du sol, sommets.
    sommets = tuple(sorted((round(o['z']+o['h_place']/2, 7)
                            for o in objets), reverse=True))
    bases = [o for o in objets if o['z']-o['h_place']/2 <= precision]
    surface = aire_union_rectangles([(*bornes_colis_place(o, 'x'),
                                      *bornes_colis_place(o, 'y')) for o in bases])
    return (sommets[0] if sommets else 0.0, -round(surface,7), sommets)


# ======================================================================================================
# Notebook CDP_11, cellule 20 : Translation du tas vers le centre
# ======================================================================================================

# 20. Translation du tas vers le centre
# Rôle : Déplace tout le chargement d’une palette ensemble pour conserver les contacts entre colis.

def recentrer_tas_rigidement(resultat, palettes):
    """Translate chaque tas vers le centre sans changer ses contacts."""
    caracteristiques = {palette['id']: palette for palette in palettes}
    for charge in resultat.get('palettes', []):
        objets = charge['colis']
        if not objets:
            continue
        palette = caracteristiques[charge['id']]
        masse = sum(objet['m'] for objet in objets)
        centre_x = sum(objet['m']*objet['x'] for objet in objets)/masse
        centre_y = sum(objet['m']*objet['y'] for objet in objets)/masse
        gauche = max(-palette['L']/2-objet['x']+objet['l_place']/2 for objet in objets)
        droite = min(palette['L']/2-objet['x']-objet['l_place']/2 for objet in objets)
        bas = max(-palette['W']/2-objet['y']+objet['w_place']/2 for objet in objets)
        haut = min(palette['W']/2-objet['y']-objet['w_place']/2 for objet in objets)
        translation_x = min(max(-centre_x, gauche), droite)
        translation_y = min(max(-centre_y, bas), haut)
        for objet in objets:
            objet['x'] += translation_x
            objet['y'] += translation_y
        charge['centre_masse_x'] = centre_x + translation_x
        charge['centre_masse_y'] = centre_y + translation_y
    return resultat


# ======================================================================================================
# Notebook CDP_11, cellule 21 : Surface d’une union de rectangles
# ======================================================================================================

# 21. Surface d’une union de rectangles
# Rôle : Calcule une aire réelle de contact ou d’occupation, sans double comptage.

def aire_union_rectangles(rectangles):
    """Mesure les appuis et l'occupation du sol sans double comptage."""
    xs = sorted({x for rectangle in rectangles for x in rectangle[:2]})
    aire = 0.0
    for gauche, droite in zip(xs, xs[1:]):
        intervalles = sorted((y0, y1) for x0, x1, y0, y1 in rectangles
                             if x0 < droite and x1 > gauche)
        if not intervalles:
            continue
        bas, haut = intervalles[0]
        longueur = 0.0
        for y0, y1 in intervalles[1:]:
            if y0 <= haut:
                haut = max(haut, y1)
            else:
                longueur += haut-bas
                bas, haut = y0, y1
        aire += (droite-gauche)*(longueur+haut-bas)
    return aire


# ======================================================================================================
# Notebook CDP_11, cellule 22 : Intersection des colis placés
# ======================================================================================================

# 22. Intersection des colis placés
# Rôle : Mesure le recouvrement sur un axe pour les contrôles internes de déplacement.

def recouvrement_place(a, b, axe):
    amin, amax = bornes_colis_place(a, axe)
    bmin, bmax = bornes_colis_place(b, axe)
    return max(0.0, min(amax, bmax)-max(amin, bmin))


# ======================================================================================================
# Notebook CDP_11, cellule 23 : Validation interne des déplacements
# ======================================================================================================

# 23. Validation interne des déplacements
# Rôle : Vérifie les mouvements proposés ; le contrôle indépendant reste une vérification séparée.

def chargement_physique_valide(objets, palette, tolerance=1e-7):
    """Vérifie tous les colis : limites, collisions, appuis au seuil configuré et IATA."""
    if sum(o['m'] for o in objets) > palette['M']+tolerance:
        return False
    for objet in objets:
        for axe, mini, maxi in (('x', -palette['L']/2, palette['L']/2),
                                ('y', -palette['W']/2, palette['W']/2),
                                ('z', 0.0, palette['H'])):
            bas, haut = bornes_colis_place(objet, axe)
            if bas < mini-tolerance or haut > maxi+tolerance:
                return False
    for premier, second in combinations(objets, 2):
        if all(recouvrement_place(premier, second, axe) > tolerance
               for axe in ('x', 'y', 'z')):
            return False
    for objet in objets:
        bas = bornes_colis_place(objet, 'z')[0]
        if bas <= tolerance:
            continue
        rectangles = []
        x0, x1 = bornes_colis_place(objet, 'x')
        y0, y1 = bornes_colis_place(objet, 'y')
        for support in objets:
            if support is objet or abs(bornes_colis_place(support, 'z')[1]-bas) > tolerance:
                continue
            sx0, sx1 = bornes_colis_place(support, 'x')
            sy0, sy1 = bornes_colis_place(support, 'y')
            rectangle = (max(x0, sx0), min(x1, sx1), max(y0, sy0), min(y1, sy1))
            if rectangle[1] > rectangle[0] and rectangle[3] > rectangle[2]:
                rectangles.append(rectangle)
        if aire_union_rectangles(rectangles)+1e-8 < support_minimal*objet['l_place']*objet['w_place']:
            return False
    # [APPLICATION] règles supplémentaires, évaluées seulement si le notebook accepte le chargement
    if not chargement_iata_valide(objets, tolerance):
        return False
    return HOOKS.regles is None or HOOKS.regles(objets, palette)


# ======================================================================================================
# Notebook CDP_11, cellule 24 : Calcul des indicateurs de qualité
# ======================================================================================================

# 24. Calcul des indicateurs de qualité
# Rôle : Mesure hauteurs, compacité, remplissage volumique et décalage du centre de masse.

def calculer_indicateurs(resultat, palettes):
    """Mesures descriptives, sans effet sur le placement ou ses priorités.

    Compacité = volume des colis / volume de leur boîte englobante.
    Remplissage = volume des colis / (L * W * H) de la palette.
    Centre de masse : cargaison seule, mesuré depuis le centre du plateau.
    """
    caracteristiques = {p['id']: p for p in palettes}
    mesures = []
    for charge in resultat.get('palettes', []):
        objets = charge['colis']
        if not objets:
            continue
        p = caracteristiques[charge['id']]
        volume = sum(o['l_place']*o['w_place']*o['h_place'] for o in objets)
        enveloppe = 1.0
        for axe in ('x', 'y', 'z'):
            mini = min(bornes_colis_place(o, axe)[0] for o in objets)
            maxi = max(bornes_colis_place(o, axe)[1] for o in objets)
            enveloppe *= maxi-mini
        masse = sum(o['m'] for o in objets)
        cx = sum(o['m']*o['x'] for o in objets)/masse
        cy = sum(o['m']*o['y'] for o in objets)/masse
        mesures.append({
            'palette': charge['id'],
            'destination': ', '.join(d or '(non renseignée)' for d in sorted({o.get('destination', '') for o in objets})),
            'destinations': sorted({o.get('destination', '') for o in objets}),
            'priorites': sorted({o.get('priorite',1) for o in objets}),
            'hauteur': max(bornes_colis_place(o, 'z')[1] for o in objets),
            'compacite': volume/enveloppe if enveloppe > 0 else 0.0,
            'remplissage_volumique': volume/(p['L']*p['W']*p['H']),
            'volume_colis': volume, 'volume_enveloppe': enveloppe,
            'centre_masse_x': cx, 'centre_masse_y': cy,
            'decalage_horizontal': (cx*cx+cy*cy)**0.5})
    return {
        'nombre_palettes': len(mesures),
        'hauteur_maximale': max((m['hauteur'] for m in mesures), default=0.0),
        'somme_hauteurs': sum(m['hauteur'] for m in mesures),
        'palettes': mesures}


# ======================================================================================================
# Notebook CDP_11, cellule 26 : Actualisation des mesures du chargement
# ======================================================================================================

# 26. Actualisation des mesures du chargement
# Rôle : Met à jour masses, hauteurs, surfaces et centres après un déplacement.

def actualiser_chargement(resultat, palettes):
    """Actualise les hauteurs, surfaces occupées et centres après déplacement."""
    caracteristiques = {p['id']: p for p in palettes}
    for charge in resultat.get('palettes', []):
        objets = charge['colis']
        palette = caracteristiques[charge['id']]
        masse = sum(o['m'] for o in objets)
        charge['masse_totale'] = masse
        charge['hauteur_utilisee'] = max((o['z']+o['h_place']/2 for o in objets), default=0.0)
        charge['centre_masse_x'] = sum(o['m']*o['x'] for o in objets)/masse if masse else 0.0
        charge['centre_masse_y'] = sum(o['m']*o['y'] for o in objets)/masse if masse else 0.0
        charge['surface_sol'] = aire_union_rectangles([
            (*bornes_colis_place(o, 'x'), *bornes_colis_place(o, 'y'))
            for o in objets if bornes_colis_place(o, 'z')[0] <= 1e-7])
        charge['taux_surface_sol'] = charge['surface_sol']/(palette['L']*palette['W'])
        attribuer_cotes_iata(objets)
    resultat['somme_hauteurs'] = sum(p['hauteur_utilisee'] for p in resultat.get('palettes', []))
    resultat['hauteur_globale'] = max((p['hauteur_utilisee']
                                     for p in resultat.get('palettes', [])), default=0.0)
    resultat['indicateurs'] = calculer_indicateurs(resultat, palettes)
    return resultat


# ======================================================================================================
# Notebook CDP_11, cellule 27 : Recherche de replacements plus bas
# ======================================================================================================

# 27. Recherche de replacements plus bas
# Rôle : Compare les positions et orientations sur chaque palette ; respecte les appuis, les règles IATA et le budget.

def tasser_colis_verticalement(resultat, palettes, precision=1e-7,
                                donnees_colis=None, temps_limite=None, partager_budget=True):
    """Replace les colis plus bas, avec changement possible de x/y et orientation.

    Recherche de dispositions finales, pas d'une trajectoire de manutention.
    Les affectations restent fixes. On compare la hauteur de la palette, la
    surface au sol et les sommets triés. Le premier placement valide ne suffit plus.
    """
    debut = perf_counter()
    actualiser_chargement(resultat, palettes)
    hauteur_avant = resultat['hauteur_globale']
    somme_avant = resultat['somme_hauteurs']
    donnees = {o['id']: o for o in (donnees_colis or [])}
    caracteristiques = {p['id']: p for p in palettes}
    mouvements = essais = passages = supports_bloquants = 0
    comparaisons_valides = 0
    bilans_avant = {c['id']: (c['hauteur_utilisee'], c['surface_sol'])
                   for c in resultat.get('palettes', [])}
    deplacement = lateral = 0.0
    modifies = set()
    limite_atteinte = False
    recherches_interrompues = 0

    def expire():
        return temps_limite is not None and perf_counter()-debut >= temps_limite

    def orientations(objet):
        return abaissement_orientations(objet, donnees)

    def positions_xy(l, w, objets, palette, ancien):
        return abaissement_positions_xy(l, w, objets, palette, ancien, precision)

    def qualite(objets, palette):
        return abaissement_qualite(objets, palette, precision)

    for charge in resultat.get('palettes', []):
        objets, palette = charge['colis'], caracteristiques[charge['id']]
        # Plusieurs passages permettent de retirer un support après les colis
        # qu'il portait. Nombre borné pour garder une recherche légère.
        for passage in range(max(1, len(objets)**2)):
            mouvement_passage = False
            for objet in sorted(objets, key=lambda o: (-o['z']-o['h_place']/2, o['id'])):
                if expire():
                    limite_atteinte = True
                    break
                ancien = dict(objet)
                bas, sommet = bornes_colis_place(objet, 'z')
                # Même au sol, une rotation r=0 peut abaisser un colis haut.
                fin_colis = (perf_counter()+max(0.0, temps_limite-(perf_counter()-debut))/
                             max(1, len(objets))) if temps_limite is not None and partager_budget else float('inf')
                restants = [o for o in objets if o is not objet]
                # Le retrait ne doit pas laisser d'autres colis sans appui.
                if not chargement_physique_valide(restants, palette, precision):
                    supports_bloquants += 1
                    continue
                niveaux = sorted({0.0} | {bornes_colis_place(o, 'z')[1] for o in restants
                                         if bornes_colis_place(o, 'z')[1] <= bas+precision})
                choix = None
                qualite_depart = qualite(objets, palette)
                meilleure_qualite = qualite_depart
                grilles = {}
                for niveau in niveaux:
                    for l, w, h in orientations(objet):
                        if niveau+h > sommet+precision:
                            continue
                        if (l, w) not in grilles:
                            grilles[l, w] = positions_xy(l, w, restants, palette, ancien)
                        for x, y in grilles[l, w]:
                            if expire() or perf_counter() >= fin_colis:
                                limite_atteinte = expire()
                                break
                            essais += 1
                            candidat = dict(ancien, x=x, y=y, z=niveau+h/2,
                                            l_place=l, w_place=w, h_place=h)
                            # Filtre rapide avant la validation complète des appuis/IATA.
                            if any(all(recouvrement_place(candidat, autre, axe) > precision
                                       for axe in ('x', 'y', 'z')) for autre in restants):
                                continue
                            evaluation = qualite(restants+[candidat], palette)
                            # Il faut améliorer un objectif réel, pas seulement déplacer
                            # des colis horizontalement ; cela évite les cycles.
                            if evaluation[:3] >= qualite_depart[:3] or evaluation >= meilleure_qualite:
                                continue
                            if chargement_physique_valide(restants+[candidat], palette, precision):
                                comparaisons_valides += 1
                                choix = candidat
                                meilleure_qualite = evaluation
                        if limite_atteinte or perf_counter() >= fin_colis:
                            break
                    if limite_atteinte or perf_counter() >= fin_colis:
                        break
                if perf_counter() >= fin_colis and not limite_atteinte:
                    recherches_interrompues += 1
                if choix is not None:
                    objet.update(choix)
                    deplacement += bas-bornes_colis_place(objet, 'z')[0]
                    lateral += ((objet['x']-ancien['x'])**2+(objet['y']-ancien['y'])**2)**0.5
                    mouvements += 1
                    modifies.add(objet['id'])
                    mouvement_passage = True
                if limite_atteinte or mouvement_passage:
                    # Après un mouvement, recalculer immédiatement les colis les plus hauts.
                    break
            passages += 1
            if limite_atteinte or not mouvement_passage:
                break
        if limite_atteinte:
            break
    actualiser_chargement(resultat, palettes)
    resultat['tassement_vertical'] = {
        'duree': perf_counter()-debut, 'deplacement_total': deplacement,
        'deplacement_lateral': lateral, 'emplacements_testes': essais,
        'colis_deplaces': len(modifies), 'supports_bloquants': supports_bloquants,
        'limite_atteinte': limite_atteinte,
        'recherches_interrompues': recherches_interrompues,
        'ameliorations_comparees': comparaisons_valides,
        'bilans_palettes': [
            {'palette': c['id'], 'hauteur_avant': bilans_avant[c['id']][0],
             'hauteur_apres': c['hauteur_utilisee'],
             'surface_avant': bilans_avant[c['id']][1], 'surface_apres': c['surface_sol']}
            for c in resultat.get('palettes', [])],
        'mouvements': mouvements, 'nombre_passages': passages,
        'hauteur_avant': hauteur_avant, 'hauteur_apres': resultat['hauteur_globale'],
        'gain_somme_hauteurs': somme_avant-resultat['somme_hauteurs']}
    return resultat


# ======================================================================================================
# Notebook CDP_11, cellule 28 : Tassement en trois dimensions vers le centre
# ======================================================================================================

# 28. Tassement en trois dimensions vers le centre
# Rôle : Replacer les colis périphériques à l'intérieur, sans augmenter la hauteur.

def surfaces_appui_empilees(objets):
    """Aire réellement soutenue de chaque base hors sol, union sans doublons.

    Ce critère géométrique ne modélise ni résistance ni équilibre mécanique.
    Le contact avec le plateau est exclu : seuls les empilements sont comparés.
    """
    return {o['id']: o['l_place']*o['w_place']*heuristique_taux_support(o,objets)
            for o in objets if bornes_colis_place(o,'z')[0] > 1e-7}


def tasser_colis_vers_centre(resultat, palettes, pas=0.01, precision=0.001, nombre_passages_max=4):
    """Replacement individuel en x/y/z, sur la même palette, sans rotation.

    Priorités : proximité du centre horizontal, qualité d'appui, puis base basse.
    Les niveaux possibles sont le sol et les dessus des colis, y compris plus
    hauts que la position initiale. La hauteur de la palette ne peut jamais
    augmenter. Toutes les contraintes physiques et IATA restent obligatoires.
    Recherche de dispositions finales, pas de trajectoires de manutention.
    Quatre passes par défaut ; un seul passage lors de la reprise après déplacement collectif.
    Aucun optimum exhaustif n'est annoncé.
    """
    correspondance={p['id']:p for p in palettes}
    def hauteur(objets):
        return max((o['z']+o['h_place']/2 for o in objets),default=0.0)
    def dispersion():
        objets=[o for c in resultat.get('palettes',[]) for o in c['colis']]
        masse=sum(o['m'] for o in objets)
        return (sum(o['m']*(o['x']**2+o['y']**2) for o in objets)/masse)**.5 if masse else 0.0
    rayon_avant=dispersion()
    hauteurs_avant={c['id']:hauteur(c['colis']) for c in resultat.get('palettes',[])}
    avant=sum(sum(surfaces_appui_empilees(c['colis']).values()) for c in resultat.get('palettes',[]))
    mouvements=passages=montees=descentes=essais=0
    distance=vertical=0.0
    for charge in resultat.get('palettes',[]):
        objets,palette=charge['colis'],correspondance[charge['id']]
        for passage in range(nombre_passages_max):
            changements=0
            # Examiner d'abord les colis périphériques, puis les plus hauts.
            ordre=sorted(objets,key=lambda o:(-(o['x']**2+o['y']**2),-o['z'],str(o['id'])))
            for objet in ordre:
                depart=(objet['x'],objet['y'],objet['z'])
                l,w,h=objet['l_place'],objet['w_place'],objet['h_place']
                restants=[o for o in objets if o is not objet]
                plafond=hauteur(objets)
                base_initiale=depart[2]-h/2
                def cle(x,y,z,appui):
                    return (round(x*x+y*y,9),-round(appui,8),round(z-h/2,8))
                meilleure=cle(*depart,heuristique_taux_support(objet,restants))
                retenu=depart
                # Positions d'alignement au sol et sur les supports. Les IATA
                # n'ont plus ici l'obligation de toucher une extrémité.
                candidats=set(heuristique_positions_candidates(l,w,h,restants,palette))
                niveaux={0.0,base_initiale}|{o['z']+o['h_place']/2 for o in restants}
                for base in niveaux:
                    candidats.update((x,y,base+h/2) for x,y in
                        ((0.0,0.0),(depart[0],0.0),(0.0,depart[1]),(depart[0],depart[1])))
                # Préserver aussi les alignements horizontaux au niveau actuel.
                for autre in restants:
                    x0,x1=bornes_colis_place(autre,'x')
                    y0,y1=bornes_colis_place(autre,'y')
                    candidats.update((x,y,depart[2])
                        for x in (x0-l/2,x0+l/2,autre['x'],x1-l/2,x1+l/2)
                        for y in (y0-w/2,y0+w/2,autre['y'],y1-w/2,y1+w/2))
                for x,y,z in sorted(candidats,key=lambda xyz:(xyz[0]**2+xyz[1]**2,xyz[2],xyz)):
                    rayon=round(x*x+y*y,9)
                    if rayon>meilleure[0]:break
                    if z+h/2>plafond+1e-8 or z-h/2 < -1e-8:continue
                    if abs(x)+l/2>palette['L']/2+1e-8 or abs(y)+w/2>palette['W']/2+1e-8:continue
                    essais+=1
                    objet.update(x=x,y=y,z=z)
                    if any(all(recouvrement_place(objet,a,axe)>1e-7 for axe in ('x','y','z')) for a in restants):continue
                    appui=heuristique_taux_support(objet,restants)
                    if appui<support_minimal-1e-8:continue
                    evaluation=cle(x,y,z,appui)
                    if evaluation>=meilleure:continue
                    # Recalcul de tous les appuis : le colis déplacé pouvait
                    # soutenir des voisins. Leur validité doit être préservée.
                    if not chargement_physique_valide(objets,palette):continue
                    meilleure,retenu=evaluation,(x,y,z)
                objet.update(x=retenu[0],y=retenu[1],z=retenu[2])
                delta=sum((a-b)**2 for a,b in zip(retenu,depart))**.5
                if delta>1e-8:
                    changements+=1;mouvements+=1;distance+=delta
                    dz=retenu[2]-depart[2]
                    montees+=int(dz>1e-7);descentes+=int(dz < -1e-7)
                    vertical+=abs(dz)
            passages+=1
            if not changements:break
    recentrer_tas_rigidement(resultat,palettes)
    actualiser_chargement(resultat,palettes)
    apres=sum(sum(surfaces_appui_empilees(c['colis']).values()) for c in resultat.get('palettes',[]))
    bilans=[dict(palette=c['id'],avant=hauteurs_avant[c['id']],apres=hauteur(c['colis']))
            for c in resultat.get('palettes',[])]
    if any(b['apres']>b['avant']+1e-7 for b in bilans):
        raise ValueError('Le tassement ne doit pas augmenter la hauteur des palettes.')
    resultat['tassement_local']=dict(deplacement_total=distance,nombre_passages=passages,
        precision=precision,mouvements=mouvements,surface_appui_avant=avant,surface_appui_apres=apres,
        montees=montees,descentes=descentes,deplacement_vertical=vertical,positions_testees=essais,
        rayon_moyen_quadratique_avant=rayon_avant,rayon_moyen_quadratique_apres=dispersion(),
        hauteurs_palettes=bilans)
    return resultat


# ======================================================================================================
# Notebook CDP_11, cellule 29 : Contrôle final des surfaces d'appui, colis par colis
# ======================================================================================================

# 29. Contrôle final des surfaces d'appui, colis par colis
# Rôle : Mesure indépendante et recherche de gains horizontaux encore possibles.

def mesurer_appuis_independants(objets, palette):
    """Recalcule l'union des rectangles de contact, sans le helper du tassement."""
    mesures = {}
    for o in objets:
        x0,x1=o['x']-o['l_place']/2,o['x']+o['l_place']/2
        y0,y1=o['y']-o['w_place']/2,o['y']+o['w_place']/2
        bas=o['z']-o['h_place']/2
        base=o['l_place']*o['w_place']
        rectangles=[]
        if abs(bas)<=1e-7:
            rectangles=[(max(x0,-palette['L']/2),min(x1,palette['L']/2),
                         max(y0,-palette['W']/2),min(y1,palette['W']/2))]
        else:
            for a in objets:
                if a['id']==o['id'] or abs(a['z']+a['h_place']/2-bas)>1e-7:continue
                rectangles.append((max(x0,a['x']-a['l_place']/2),min(x1,a['x']+a['l_place']/2),
                    max(y0,a['y']-a['w_place']/2),min(y1,a['y']+a['w_place']/2)))
        rectangles=[r for r in rectangles if r[1]>r[0] and r[3]>r[2]]
        bornes=sorted({x for a,b,_,_ in rectangles for x in (a,b)})
        aire=0.0
        for gauche,droite in zip(bornes,bornes[1:]):
            intervalles=sorted((c,d) for a,b,c,d in rectangles if a<droite and b>gauche)
            longueur=0.0; fin=None
            for a,b in intervalles:
                longueur+=max(0.0,b-max(a,fin if fin is not None else a))
                fin=max(fin,b) if fin is not None else b
            aire+=(droite-gauche)*longueur
        mesures[o['id']]={'surface':min(base,aire),'base':base,
                          'taux':min(1.0,aire/base),'au_sol':abs(bas)<=1e-7}
    return mesures


def verifier_maximisation_appuis(resultat, palettes, donnees_colis):
    """Vérification sans mutation, z/orientation/affectation fixes.

    100 % constitue une borne maximale prouvée pour la base actuelle. Pour les
    appuis partiels, on teste les alignements de faces en x/y sur toute la
    palette. L'absence de gain ne prouve pas un optimum continu ou collectif.
    Tout gain doit conserver les autres appuis et toutes les règles.
    """
    from copy import deepcopy
    debut=perf_counter(); lignes=[]
    capacites={p['id']:p for p in palettes}
    for charge in resultat.get('palettes',[]):
        palette=capacites[charge['id']]; objets=charge['colis']
        mesures=mesurer_appuis_independants(objets,palette)
        for objet in objets:
            actuel=mesures[objet['id']]
            ligne=dict(id=objet['id'],palette=charge['id'],**actuel,
                       statut='appui_complet',surface_possible=actuel['surface'],positions=0)
            if actuel['taux']>=1-1e-8:
                lignes.append(ligne);continue
            ligne['statut']='aucun_gain_trouve'
            simulation=deepcopy(resultat)
            simcharge=next(c for c in simulation['palettes'] if c['id']==charge['id'])
            cible=next(o for o in simcharge['colis'] if o['id']==objet['id'])
            xs={objet['x'],0.0,-palette['L']/2+objet['l_place']/2,palette['L']/2-objet['l_place']/2}
            ys={objet['y'],0.0,-palette['W']/2+objet['w_place']/2,palette['W']/2-objet['w_place']/2}
            for autre in objets:
                if autre is objet:continue
                for axe,dim,coords in (('x','l_place',xs),('y','w_place',ys)):
                    for face in (autre[axe]-autre[dim]/2,autre[axe]+autre[dim]/2):
                        coords.update((face-objet[dim]/2,face+objet[dim]/2))
            xs=sorted(x for x in xs if abs(x)+objet['l_place']/2<=palette['L']/2+1e-8)
            ys=sorted(y for y in ys if abs(y)+objet['w_place']/2<=palette['W']/2+1e-8)
            for x in xs:
                for y in ys:
                    ligne['positions']+=1
                    cible.update(x=x,y=y)
                    nouveaux=mesurer_appuis_independants(simcharge['colis'],palette)
                    aire=nouveaux[objet['id']]['surface']
                    if aire<=ligne['surface_possible']+1e-8:continue
                    if any(nouveaux[k]['surface']<v['surface']-1e-8 for k,v in mesures.items()):continue
                    if not chargement_physique_valide(simcharge['colis'],palette):continue
                    if not controler_chargement_independant(simulation,donnees_colis,palettes)['valide']:continue
                    ligne.update(statut='amelioration_possible',surface_possible=aire,
                                 position_possible={'x':x,'y':y})
            lignes.append(ligne)
    return {'duree':perf_counter()-debut,'colis':lignes,
            'complets':sum(l['statut']=='appui_complet' for l in lignes),
            'sans_gain_trouve':sum(l['statut']=='aucun_gain_trouve' for l in lignes),
            'ameliorables':sum(l['statut']=='amelioration_possible' for l in lignes),
            'portee':'Déplacements individuels horizontaux, orientation et hauteur fixes.'}


# ======================================================================================================
# Notebook CDP_11, cellule 30 : Groupes d’appui et translations candidates
# ======================================================================================================

# 30. Groupes d’appui et translations candidates
# Rôle : Détecter les piles liées par leurs appuis et proposer des translations horizontales vers le centre.

# Les groupes sont des composantes du graphe d'appui, sans relier tous les colis au sol.
def groupes_lies_par_appuis(objets, precision=1e-7):
    """Inclure tous les supports et tous les colis portés, y compris les ponts.

    Un contact latéral seul ne crée pas de lien. Le plateau n'est pas un nœud :
    deux piles au sol peuvent ainsi être translatées indépendamment.
    """
    liens={o['id']:set() for o in objets}
    for a,b in combinations(objets,2):
        contact_vertical=(abs(a['z']+a['h_place']/2-(b['z']-b['h_place']/2))<=precision or
                          abs(b['z']+b['h_place']/2-(a['z']-a['h_place']/2))<=precision)
        if contact_vertical and all(recouvrement_place(a,b,axe)>precision for axe in ('x','y')):
            liens[a['id']].add(b['id']);liens[b['id']].add(a['id'])
    visites=set();groupes=[]
    for objet in objets:
        ident=objet['id']
        if ident in visites:continue
        groupe=set();pile=[ident]
        while pile:
            courant=pile.pop()
            if courant in groupe:continue
            groupe.add(courant);pile.extend(liens[courant]-groupe)
        visites.update(groupe)
        if len(groupe)>1:groupes.append(groupe)
    return groupes


def translations_candidates_empilement(groupe, autres, palette):
    """Positions finales vers le centre : axes seuls, diagonales et contacts.

    Pas de grille millimétrique ni de recherche de trajectoire de manutention.
    Au plus 24 valeurs par axe : centre visé, déplacement nul et alignements
    avec les voisins. L'échantillonnage limite le calcul sans preuve d'optimum.
    """
    masse=sum(o['m'] for o in groupe)
    cx=sum(o['m']*o['x'] for o in groupe)/masse
    cy=sum(o['m']*o['y'] for o in groupe)/masse
    axes=[]
    for axe,dim,taille,centre in (('x','l_place',palette['L'],cx),('y','w_place',palette['W'],cy)):
        mini=max(-taille/2-o[axe]+o[dim]/2 for o in groupe)
        maxi=min(taille/2-o[axe]-o[dim]/2 for o in groupe)
        cible=min(max(-centre,mini),maxi)
        bas,haut=sorted((0.0,cible))
        valeurs={0.0,cible}
        for a in groupe:
            for b in autres:
                # Seuls les colis au même niveau peuvent bloquer une translation.
                if recouvrement_place(a,b,'z')<=1e-7:continue
                for face_a in (a[axe]-a[dim]/2,a[axe]+a[dim]/2):
                    for face_b in (b[axe]-b[dim]/2,b[axe]+b[dim]/2):
                        delta=face_b-face_a
                        if bas-1e-8<=delta<=haut+1e-8 and mini-1e-8<=delta<=maxi+1e-8:
                            valeurs.add(min(max(delta,bas),haut))
        valeurs=sorted(valeurs)
        if len(valeurs)>24:
            # Répartir les essais sur toute la course, en gardant ses extrémités.
            valeurs=[valeurs[round(i*(len(valeurs)-1)/23)] for i in range(24)]
        axes.append(valeurs)
    avant=cx*cx+cy*cy
    candidats=[(dx,dy) for dx in axes[0] for dy in axes[1]
               if (cx+dx)**2+(cy+dy)**2 < avant-1e-10]
    return sorted(candidats,key=lambda d:((cx+d[0])**2+(cy+d[1])**2,d))


# ======================================================================================================
# Notebook CDP_11, cellule 31 : Translation collective des empilements
# ======================================================================================================

# 31. Translation collective des empilements
# Rôle : Déplacer chaque groupe sans dégrader les appuis, avec contrôle indépendant avant acceptation.

def tasser_empilements_vers_centre(resultat, palettes, donnees_colis, nombre_passages_max=2):
    """Déplacer des piles rigides en x/y, sur leur palette, sans rotation ni changement de z.

    Les appuis ne doivent diminuer pour aucun colis. Les contraintes de toute
    la palette puis le contrôle indépendant du chargement complet sont vérifiés.
    Une translation n'est retenue que si elle rapproche le centre de masse du
    groupe du centre du plateau (donc diminue sa dispersion horizontale pondérée).
    """
    from copy import deepcopy
    debut=perf_counter()
    initial=controler_chargement_independant(resultat,donnees_colis,palettes)
    if not initial['valide']:
        raise ValueError('Entrée du tassement collectif invalide : '+'; '.join(initial['erreurs']))
    capacites={p['id']:p for p in palettes}
    bilan=dict(mouvements=0,colis_deplaces=0,groupes_testes=0,positions_testees=0,
               nombre_passages=0,deplacement_cumule=0.0,rejets_controle=0,historique=[])
    deplaces=set();changements=0
    for _ in range(nombre_passages_max):
        changements=0
        for pid in [c['id'] for c in resultat.get('palettes',[])]:
            palette=capacites[pid]
            charge=next(c for c in resultat['palettes'] if c['id']==pid)
            groupes=groupes_lies_par_appuis(charge['colis'])
            def rayon(ids):
                g=[o for o in charge['colis'] if o['id'] in ids];m=sum(o['m'] for o in g)
                return (sum(o['m']*o['x'] for o in g)/m)**2+(sum(o['m']*o['y'] for o in g)/m)**2
            groupes.sort(key=rayon,reverse=True)
            traites=set()
            for anciens_ids in groupes:
                charge=next(c for c in resultat['palettes'] if c['id']==pid)
                # Refaire le graphe : un déplacement précédent peut créer de nouveaux appuis.
                ids=next((g for g in groupes_lies_par_appuis(charge['colis']) if g & anciens_ids),set())
                if not ids or ids & traites:continue
                traites.update(ids);bilan['groupes_testes']+=1
                groupe=[o for o in charge['colis'] if o['id'] in ids]
                autres=[o for o in charge['colis'] if o['id'] not in ids]
                appuis_avant=mesurer_appuis_independants(charge['colis'],palette)
                for dx,dy in translations_candidates_empilement(groupe,autres,palette):
                    bilan['positions_testees']+=1
                    objets=[dict(o,x=o['x']+dx,y=o['y']+dy) if o['id'] in ids else dict(o)
                            for o in charge['colis']]
                    if not chargement_physique_valide(objets,palette):continue
                    appuis_apres=mesurer_appuis_independants(objets,palette)
                    if any(appuis_apres[k]['surface']<v['surface']-1e-8 for k,v in appuis_avant.items()):continue
                    proposition=deepcopy(resultat)
                    next(c for c in proposition['palettes'] if c['id']==pid)['colis']=objets
                    actualiser_chargement(proposition,palettes)
                    controle=controler_chargement_independant(proposition,donnees_colis,palettes)
                    if not controle['valide']:
                        bilan['rejets_controle']+=1
                        continue
                    resultat.clear();resultat.update(proposition)
                    changements+=1;bilan['mouvements']+=1
                    deplaces.update(ids)
                    bilan['deplacement_cumule']+=(dx*dx+dy*dy)**.5
                    bilan['historique'].append(dict(palette=pid,colis=sorted(ids,key=str),dx=dx,dy=dy))
                    break  # Première position valide : la plus centrale parmi celles testées.
        bilan['nombre_passages']+=1
        if not changements:break
    bilan['colis_deplaces']=len(deplaces)
    bilan['duree']=perf_counter()-debut
    bilan['limite_passages_atteinte']=bool(changements and bilan['nombre_passages']>=nombre_passages_max)
    resultat['tassement_collectif']=bilan
    return resultat


# ======================================================================================================
# Notebook CDP_11, cellule 32 : Reprise individuelle après les translations
# ======================================================================================================

# 32. Reprise individuelle après les translations
# Rôle : Effectuer un passage individuel supplémentaire en conservant les compteurs du premier tassement.

def reprendre_tassement_individuel(resultat, palettes):
    """Un seul passage après les translations collectives ; conserver le bilan initial."""
    from copy import deepcopy
    avant=deepcopy(resultat.get('tassement_local',{}))
    tasser_colis_vers_centre(resultat,palettes,nombre_passages_max=1)
    apres=resultat['tassement_local']
    for cle in ('deplacement_total','nombre_passages','mouvements','montees','descentes',
                'deplacement_vertical','positions_testees'):
        apres[cle]=avant.get(cle,0)+apres.get(cle,0)
    for cle in ('surface_appui_avant','rayon_moyen_quadratique_avant'):
        if cle in avant:apres[cle]=avant[cle]
    hauteurs={b['palette']:b['avant'] for b in avant.get('hauteurs_palettes',[])}
    for b in apres.get('hauteurs_palettes',[]):
        b['avant']=hauteurs.get(b['palette'],b['avant'])
    apres['reprise_apres_collectif']=True
    return resultat


# ======================================================================================================
# Notebook CDP_11, cellule 33 : Bornes géométriques utilisées par la fusion
# ======================================================================================================

# 33. Bornes géométriques utilisées par la fusion
# Rôle : Détermine les faces de chaque colis selon x, y ou z.

def fusion_limites(objet, axe):
    longueur = {'x': 'l_place', 'y': 'w_place', 'z': 'h_place'}[axe]
    return objet[axe]-objet[longueur]/2, objet[axe]+objet[longueur]/2


# ======================================================================================================
# Notebook CDP_11, cellule 34 : Intersections utilisées par la fusion
# ======================================================================================================

# 34. Intersections utilisées par la fusion
# Rôle : Mesure les recouvrements nécessaires aux contrôles de collision et d’appui.

def fusion_recouvrement(a, b, axe):
    amin, amax = fusion_limites(a, axe)
    bmin, bmax = fusion_limites(b, axe)
    return max(0.0, min(amax, bmax)-max(amin, bmin))


# ======================================================================================================
# Notebook CDP_11, cellule 35 : Validation interne d’un transfert
# ======================================================================================================

# 35. Validation interne d’un transfert
# Rôle : Vérifie que les palettes source et receveuse restent physiquement valides et compatibles IATA.

def fusion_valide(objets, palette, precision):
    if sum(objet['m'] for objet in objets) > palette['M']+precision:
        return False
    if sum(objet['l_place']*objet['w_place']*objet['h_place'] for objet in objets) > (
            palette['L']*palette['W']*palette['H']+precision):
        return False
    for objet in objets:
        xmin, xmax = fusion_limites(objet, 'x')
        ymin, ymax = fusion_limites(objet, 'y')
        zmin, zmax = fusion_limites(objet, 'z')
        if (xmin < -palette['L']/2-precision or xmax > palette['L']/2+precision or
                ymin < -palette['W']/2-precision or ymax > palette['W']/2+precision or
                zmin < -precision or zmax > palette['H']+precision):
            return False
    for index, premier in enumerate(objets):
        for second in objets[index+1:]:
            if all(fusion_recouvrement(premier, second, axe) > precision for axe in ('x','y','z')):
                return False
    for objet in objets:
        bas = fusion_limites(objet, 'z')[0]
        if bas <= precision:
            continue
        aire = sum(fusion_recouvrement(objet, support, 'x')*fusion_recouvrement(objet, support, 'y')
                   for support in objets if support is not objet and
                   abs(fusion_limites(support, 'z')[1]-bas) <= precision)
        if aire+precision < support_minimal*objet['l_place']*objet['w_place']:
            return False
    # [APPLICATION] règles supplémentaires, évaluées seulement si le notebook accepte le chargement
    if not chargement_iata_valide(objets, precision):
        return False
    return HOOKS.regles is None or HOOKS.regles(objets, palette)


# ======================================================================================================
# Notebook CDP_11, cellule 36 : Positions candidates pour les transferts
# ======================================================================================================

# 36. Positions candidates pour les transferts
# Rôle : Cherche des emplacements près des bords, des colis voisins et sur leurs faces supérieures.

def fusion_positions(objet, places, palette):
    # Points physiques seulement : coins du plateau, faces voisines et dessus.
    l, w, h = objet['l_place'], objet['w_place'], objet['h_place']
    xs = (-palette['L']/2+l/2, 0.0, palette['L']/2-l/2)
    ys = (-palette['W']/2+w/2, 0.0, palette['W']/2-w/2)
    candidats = {(x, y, h/2) for x in xs for y in ys}
    for place in places:
        px0, px1 = fusion_limites(place, 'x')
        py0, py1 = fusion_limites(place, 'y')
        for x in (px0-l/2, px1+l/2):
            candidats.update((x, y, h/2) for y in (py0+w/2, place['y'], py1-w/2))
        for y in (py0-w/2, py1+w/2):
            candidats.update((x, y, h/2) for x in (px0+l/2, place['x'], px1-l/2))
        z = fusion_limites(place, 'z')[1]+h/2
        candidats.update((x, y, z)
                          for x in (px0+l/2, place['x'], px1-l/2)
                          for y in (py0+w/2, place['y'], py1-w/2))
    return sorted(candidats, key=lambda xyz: (xyz[2], abs(xyz[0])+abs(xyz[1])))


# ======================================================================================================
# Notebook CDP_11, cellule 37 : Volume chargé sur une palette
# ======================================================================================================

# 37. Volume chargé sur une palette
# Rôle : Additionne le volume des colis afin de comparer l’occupation des palettes.

def fusion_volume(charge):
    return sum(c['l_place']*c['w_place']*c['h_place'] for c in charge['colis'])


# ======================================================================================================
# Notebook CDP_11, cellule 38 : Mesures après un transfert
# ======================================================================================================

# 38. Mesures après un transfert
# Rôle : Actualise la masse, la hauteur et le centre de masse de la palette modifiée.

def fusion_mettre_a_jour(charge):
    objets = charge['colis']
    if not objets:
        charge['masse_totale'] = 0
        charge['hauteur_utilisee'] = 0
        return
    masse = sum(c['m'] for c in objets)
    charge['masse_totale'] = masse
    charge['hauteur_utilisee'] = max(fusion_limites(c, 'z')[1] for c in objets)
    charge['centre_masse_x'] = sum(c['m']*c['x'] for c in objets)/masse
    charge['centre_masse_y'] = sum(c['m']*c['y'] for c in objets)/masse


# ======================================================================================================
# Notebook CDP_11, cellule 39 : Identification des palettes équivalentes
# ======================================================================================================

# 39. Identification des palettes équivalentes
# Rôle : Conserve une numérotation cohérente des palettes aux caractéristiques identiques.

def normaliser_palettes_identiques(resultat, palettes):
    """Renomme les palettes identiques utilisées dans leur ordre initial."""
    groupes = {}
    indices = {palette['id']: rang for rang, palette in enumerate(palettes)}
    for palette in palettes:
        signature = tuple(palette[cle] for cle in ('M', 'L', 'W', 'H'))
        groupes.setdefault(signature, []).append(palette['id'])
    for ids in groupes.values():
        charges = [charge for charge in resultat['palettes'] if charge['id'] in ids]
        charges.sort(key=lambda charge: indices[charge['id']])
        for charge, nouvel_id in zip(charges, ids):
            charge['id'] = nouvel_id
    return resultat


# ======================================================================================================
# Notebook CDP_11, cellule 40 : Recherche de transferts entre palettes
# ======================================================================================================

# 40. Recherche de transferts entre palettes
# Rôle : Répartit le temps entre les paires et construit une proposition de fusion pour la VND.

def fusionner_palettes(resultat, palettes, temps_limite, precision=1e-6, donnees_colis=None):
    """Transfère les colis sans dépasser le budget de temps indiqué."""
    from copy import deepcopy
    reference_dat = (donnees_colis if donnees_colis is not None else
                     [dict(o,l=o['l_place'],w=o['w_place'],h=o['h_place'],r=o.get('r',0))
                      for charge in resultat["palettes"] for o in charge["colis"]])
    obligations = contraintes_regroupement(reference_dat, palettes)
    debut_fusion = perf_counter()
    temps_limite = max(0.0, float(temps_limite))

    caracteristiques = {palette['id']: palette for palette in palettes}
    compteurs = {'paires_testees': 0, 'fusions_reussies': 0,
                 'colis_transferes': 0, 'emplacements_testes': 0,
                 'paires_planifiees': 0, 'tours_complets': 0,
                 'limite_secondes': temps_limite, 'limite_atteinte': False,
                 'methode': 'transferts partiels conservés, placement glouton'}

    def temps_ecoule():
        depasse = perf_counter()-debut_fusion >= temps_limite
        compteurs['limite_atteinte'] |= depasse
        return depasse

    limites = fusion_limites

    recouvrement = fusion_recouvrement

    def valide(objets, palette):
        return fusion_valide(objets, palette, precision)

    positions = fusion_positions

    volume = fusion_volume

    def occupation(charge):
        # Comparaison lexicographique, sans score pondéré : volume puis masse.
        palette = caracteristiques[charge['id']]
        taux_volume = volume(charge)/(palette['L']*palette['W']*palette['H'])
        taux_masse = charge['masse_totale']/palette['M']
        return taux_volume, taux_masse

    def repartir_paire(premiere, seconde):
        # La plus remplie reçoit ; la moins remplie est celle que l'on tente de vider.
        return ((premiere, seconde) if occupation(premiere) >= occupation(seconde)
                else (seconde, premiere))

    mettre_a_jour = fusion_mettre_a_jour

    def essayer_transferts(receveuse, source, fin_paire, regroupement_seul=False):
        palette_receveuse = caracteristiques[receveuse['id']]
        palette_source = caracteristiques[source['id']]
        transferts = 0
        def budget_paire_ecoule():
            return temps_ecoule() or perf_counter() >= fin_paire
        while not budget_paire_ecoule():
            mouvement = False
            # Les plus grands colis sont tentés d'abord. Un nouveau passage
            # permet de retirer un colis bas après ceux qu'il soutenait.
            objets = sorted(source['colis'],
                            key=lambda c: (c['l_place']*c['w_place']*c['h_place'],
                                           limites(c, 'z')[0]), reverse=True)
            # Essayer les blocs entiers, puis les transferts plus fins seulement
            # si l'affectation complète reste conforme après le déplacement.
            groupes = [[o for o in objets if o['id'] in ids] for _,ids,limite,_ in obligations
                       if limite == 1 and any(o['id'] in ids for o in objets)]
            groupes += groupes_DAT(objets, reference_dat) + [[o] for o in objets]
            deja_vus = set()
            for groupe in groupes:
                if budget_paire_ecoule():
                    return transferts
                ids = frozenset(o['id'] for o in groupe)
                if ids in deja_vus:
                    continue
                deja_vus.add(ids)
                if obligations:
                    essai = [dict(c, colis=(receveuse['colis']+groupe if c is receveuse else
                                  [o for o in source['colis'] if o['id'] not in ids] if c is source else c['colis']))
                             for c in resultat['palettes']]
                    if not repartition_autorisee(essai, obligations):
                        continue
                if not ids <= {c['id'] for c in source['colis']}:
                    continue
                restants = [c for c in source['colis'] if c['id'] not in ids]
                if regrouper_par_destination and receveuse['colis'] and any(o.get('destination', '') != receveuse['colis'][0].get('destination', '') for o in groupe):
                    continue
                # Retirer tout le groupe ne doit pas priver les autres colis d'appui.
                if not valide(restants, palette_source):
                    continue
                if receveuse['masse_totale']+sum(o['m'] for o in groupe) > palette_receveuse['M']+precision:
                    continue
                # Transaction : seules les simulations complètes sont conservées.
                # Placer les supports bas avant les colis qui pouvaient reposer dessus.
                simulation = deepcopy(receveuse['colis'])
                ordre_groupe = sorted(groupe, key=lambda c: (
                    limites(c, 'z')[0], -c['l_place']*c['w_place']))
                complet = True
                for original in ordre_groupe:
                    retenu = None
                    for x, y, z in positions(original, simulation, palette_receveuse):
                        if budget_paire_ecoule():
                            return transferts
                        candidat = deepcopy(original)
                        candidat.update(x=x, y=y, z=z)
                        compteurs['emplacements_testes'] += 1
                        if valide(simulation+[candidat], palette_receveuse):
                            retenu = candidat
                            break
                    if retenu is None:
                        complet = False
                        break
                    simulation.append(retenu)
                if not complet:
                    continue
                # Autoriser les transferts partiels seulement s'ils ne dégradent
                # ni le nombre de palettes, ni la priorité, ni le DAT, ni les A.
                avant = cle_regroupements(resultat['palettes'])
                essais = [dict(c, colis=simulation if c is receveuse else restants if c is source else c['colis'])
                          for c in resultat['palettes']]
                if not repartition_autorisee(essais, obligations):
                    continue
                apres = cle_regroupements(essais)
                if apres > avant or (regroupement_seul and apres >= avant):
                    continue
                receveuse['colis'] = simulation
                source['colis'] = restants
                attribuer_cotes_iata(receveuse['colis'], precision)
                attribuer_cotes_iata(source['colis'], precision)
                mettre_a_jour(receveuse)
                mettre_a_jour(source)
                compteurs['colis_transferes'] += len(groupe)
                transferts += len(groupe)
                mouvement = True
                break  # Recalculer les groupes après chaque transfert accepté.
            if not mouvement:
                return transferts
        return transferts

    # À chaque tour, le temps restant est partagé entre toutes les paires.
    # Aucune paire n'accapare donc le budget au détriment des suivantes.
    while len(resultat['palettes']) > 1 and not temps_ecoule():
        charges = resultat['palettes']
        paires = [(a,b) for a,b in combinations(charges, 2)
                  if a['colis'] and b['colis'] and (not regrouper_par_destination or
                      a['colis'][0].get('destination', '')==b['colis'][0].get('destination', ''))]
        # Priorité absolue à la source la moins remplie ; à source comparable,
        # la receveuse la plus remplie est traitée d'abord. Les autres paires
        # restent présentes plus loin dans ce même tour.
        paires.sort(key=lambda pair: (occupation(repartir_paire(*pair)[1]),
                                       tuple(-x for x in occupation(repartir_paire(*pair)[0]))))
        compteurs['paires_planifiees'] += len(paires)
        progression = False
        for rang, (premiere, seconde) in enumerate(paires):
            if temps_ecoule():
                break
            paires_restantes = len(paires)-rang
            temps_restant = max(0.0, temps_limite-(perf_counter()-debut_fusion))
            fin_paire = perf_counter()+temps_restant/paires_restantes
            # Le plus grand volume de colis détermine la receveuse.
            # En cas d'égalité, l'ordre des palettes tranche.
            destination, source = repartir_paire(premiere, seconde)
            compteurs['paires_testees'] += 1
            deplaces = essayer_transferts(destination, source, fin_paire)
            # La direction inverse est utile pour rassembler une priorité/DAT.
            # Elle exige un gain strict pour éviter les allers-retours inutiles.
            if source['colis'] and destination['colis']:
                deplaces += essayer_transferts(source, destination, fin_paire, regroupement_seul=True)
            progression |= deplaces > 0
        vides = [charge for charge in charges if not charge['colis']]
        for charge in vides:
            charges.remove(charge)
        compteurs['fusions_reussies'] += len(vides)
        if compteurs['paires_testees'] >= compteurs['paires_planifiees']:
            compteurs['tours_complets'] += 1
        if not progression:
            break

    compteurs['duree'] = perf_counter()-debut_fusion
    resultat['fusion_palettes'] = compteurs
    resultat['nombre_palettes'] = len(resultat['palettes'])
    resultat['somme_hauteurs'] = sum(p['hauteur_utilisee'] for p in resultat['palettes'])
    if compteurs['colis_transferes']:
        # Les hauteurs seront actualisées après les tassements et le recentrage.
        resultat['optimal_hauteur'] = False
        if compteurs['fusions_reussies']:
            resultat['optimal_nombre'] = resultat['nombre_palettes'] == 1
        resultat['optimal'] = False
    return resultat


# ======================================================================================================
# Notebook CDP_11, cellule 41 : Contrôle indépendant du chargement
# ======================================================================================================

# 41. Contrôle indépendant du chargement
# Rôle : Recalcule les contraintes depuis les entrées et les coordonnées, indépendamment des méthodes de placement.

def controler_chargement_independant(resultat, colis, palettes, tolerance=1e-6, *, instantane_iata=False):
    from collections import Counter
    debut = perf_counter()
    erreurs = []
    entrees = {c['id']: c for c in colis}
    # L'instantané intermédiaire contient tous les IATA à accès imposé
    # et éventuellement des colis ordinaires de leurs blocs.
    plateaux = {p['id']: p for p in palettes}
    vus, palettes_vues = [], []
    mesures = []

    def classe(v):
        if v in (None, '', 0, '0'):
            return 0
        texte = str(v).strip().replace(',', '.')
        try:
            nombre = float(texte)
            return str(int(nombre)) if nombre.is_integer() else texte
        except ValueError:
            return texte

    def union(rectangles):
        # Intégration par bandes disjointes, indépendante des calculs de placement.
        bornes = sorted({v for r in rectangles for v in r[:2]})
        total = 0.0
        for a, b in zip(bornes, bornes[1:]):
            segments = sorted((r[2], r[3]) for r in rectangles if r[0] < b and r[1] > a)
            fin = None
            longueur = 0.0
            for bas, haut in segments:
                longueur += max(0.0, haut-max(bas, fin if fin is not None else bas))
                fin = haut if fin is None else max(fin, haut)
            total += (b-a)*longueur
        return total

    for charge in resultat.get('palettes', []):
        pid = charge.get('id')
        palettes_vues.append(pid)
        if pid not in plateaux:
            erreurs.append(f"Palette inconnue : {pid}.")
            vus.extend(o.get('id') for o in charge.get('colis', []))
            continue
        p = plateaux[pid]
        destinations_entrees = {entrees[o['id']].get('destination', '')
                                for o in charge.get('colis', []) if o.get('id') in entrees}
        if regrouper_par_destination and len(destinations_entrees) > 1:
            erreurs.append(f"Palette {pid} : plusieurs destinations incompatibles sur une même palette.")
        geometries = []
        masse = 0.0
        for objet in charge.get('colis', []):
            ident = objet.get('id')
            vus.append(ident)
            if ident not in entrees:
                erreurs.append(f"Colis inconnu : {ident}.")
                continue
            original = entrees[ident]
            masse += original['m']
            champs = ('x', 'y', 'z', 'l_place', 'w_place', 'h_place', 'm')
            if any(not isinstance(objet.get(k), Real) or isinstance(objet.get(k), bool)
                   or not isfinite(objet[k]) for k in champs):
                erreurs.append(f"Colis {ident} : coordonnées/dimensions/masse invalides.")
                continue
            dims = tuple(objet[k] for k in ('l_place', 'w_place', 'h_place'))
            l, w, h = original['l'], original['w'], original['h']
            orientations = [(l,w,h),(w,l,h)] if original['r'] == 1 else list(permutations((l,w,h)))
            if not any(all(abs(x-y) <= tolerance for x,y in zip(dims,d)) for d in orientations):
                erreurs.append(f"Colis {ident} : dimensions ou orientation interdites par r={original['r']}.")
            if type(objet.get('priorite', 1)) is not int or objet.get('priorite', 1) not in (1,2,3,4) or objet.get('priorite', 1) != original.get('priorite', 1):
                erreurs.append(f"Colis {ident} : priorité invalide ou différente de l'entrée.")
            if not isinstance(objet.get('destination', ''), str) or objet.get('destination', '') != original.get('destination', ''):
                erreurs.append(f"Colis {ident} : destination différente de l'entrée.")
            if objet.get('DAT', '') != original.get('DAT', ''):
                erreurs.append(f"Colis {ident} : DAT différent de l'entrée.")
            if abs(objet['m']-original['m']) > tolerance:
                erreurs.append(f"Colis {ident} : masse différente de l'entrée.")
            if classe(objet.get('iata', 0)) != classe(original.get('iata', 0)):
                erreurs.append(f"Colis {ident} : classe IATA différente de l'entrée.")
            bornes = tuple((objet[axe]-taille/2, objet[axe]+taille/2)
                           for axe, taille in zip(('x','y','z'), dims))
            limites = ((-p['L']/2,p['L']/2),(-p['W']/2,p['W']/2),(0,p['H']))
            for axe, (bas,haut), (mini,maxi) in zip('xyz', bornes, limites):
                if bas < mini-tolerance or haut > maxi+tolerance:
                    erreurs.append(f"Colis {ident}, palette {pid} : dépassement en {axe}, [{bas:.6f}, {haut:.6f}].")
            geometries.append((ident, bornes, dims, classe(original.get('iata',0))))
        if masse > p['M']+tolerance:
            erreurs.append(f"Palette {pid} : surcharge de {masse-p['M']:.6f} kg.")
        for i, (ident, bornes, dims, danger) in enumerate(geometries):
            rects = []
            gauche = droite = True
            for j, (autre, autres_bornes, _, autre_danger) in enumerate(geometries):
                if i == j:
                    continue
                chev = [min(a[1],b[1])-max(a[0],b[0]) for a,b in zip(bornes,autres_bornes)]
                if j > i:
                    if all(v > tolerance for v in chev):
                        erreurs.append(f"Palette {pid} : collision entre {ident} et {autre}.")
                    if danger and autre_danger and frozenset((danger,autre_danger)) in INCOMPATIBILITES_IATA:
                        erreurs.append(f"Palette {pid} : colis {ident}/{autre} incompatibles IATA.")
                # Contrôle indépendant de l'accès par les faces x = +/- L/2.
                if chev[1] > tolerance and chev[2] > tolerance:
                    if autres_bornes[0][0] < bornes[0][0]-tolerance:
                        gauche = False
                    if autres_bornes[0][1] > bornes[0][1]+tolerance:
                        droite = False
                if abs(autres_bornes[2][1]-bornes[2][0]) <= tolerance and chev[0] > 0 and chev[1] > 0:
                    rects.append((max(bornes[0][0],autres_bornes[0][0]),
                                  min(bornes[0][1],autres_bornes[0][1]),
                                  max(bornes[1][0],autres_bornes[1][0]),
                                  min(bornes[1][1],autres_bornes[1][1])))
            if dims[0] > 0 and dims[1] > 0 and bornes[2][0] > tolerance:
                taux = union(rects)/(dims[0]*dims[1])
                if taux < support_minimal-1e-7:
                    erreurs.append(f"Colis {ident} : support {100*taux:.4f} %, minimum {100*support_minimal:g} %.")
            # Catégories artificielles : incompatibilités maintenues, aucun accès imposé.
            if danger not in (0,'A','B') and not (gauche or droite):
                erreurs.append(f"Colis {ident} : aucun accès IATA libre par les faces de largeur (x−/x+).")
        hauteur = max((g[1][2][1] for g in geometries), default=0.0)
        surface = union([(*g[1][0],*g[1][1]) for g in geometries if g[1][2][0] <= tolerance])
        mesures.append({'id':pid,'masse':masse,'hauteur':hauteur,'surface_sol':surface,
                        'taux_surface_sol':surface/(p['L']*p['W'])})
        for champ, attendu in (('masse_totale',masse),('hauteur_utilisee',hauteur),
                               ('surface_sol',surface),('taux_surface_sol',surface/(p['L']*p['W']))):
            if champ in charge and (not isinstance(charge[champ], Real) or
                                    not isfinite(charge[champ]) or abs(charge[champ]-attendu)>1e-5):
                erreurs.append(f"Palette {pid} : indicateur {champ} incohérent, attendu {attendu:.6f}.")
    # Reconstituer les affectations depuis les identifiants, sans utiliser
    # les groupes du constructeur, son filtre de transfert ou le score VND.
    positions = {}
    for charge in resultat.get('palettes', []):
        for objet in charge.get('colis', []):
            positions.setdefault(objet.get('id'),set()).add(charge.get('id'))
    separations = []
    for nom,ids,limite,motif in contraintes_regroupement(colis, palettes):
        occupees = set().union(*(positions.get(i,set()) for i in ids))
        if len(occupees) > limite:
            erreurs.append(f"{nom} sur {len(occupees)} palettes, maximum autorisé {limite} ({motif}).")
        elif len(occupees)>1:
            separations.append(dict(groupe=nom, palettes=sorted(occupees,key=str), motif=motif))
    comptes = Counter(vus)
    for i,original in entrees.items():
        if instantane_iata and i not in positions and classe(original.get('iata',0)) in (0,'A','B'):
            continue
        if comptes[i]!=1:
            erreurs.append(f"Colis {i} : {comptes[i]} occurrence(s), attendu 1.")
    erreurs.extend(f"Palette {i} répétée." for i, n in Counter(palettes_vues).items() if n>1)
    for champ, attendu in (('nombre_palettes',len(palettes_vues)),
                           ('somme_hauteurs',sum(m['hauteur'] for m in mesures)),
                           ('hauteur_globale',max((m['hauteur'] for m in mesures),default=0.0))):
        if champ in resultat and (not isinstance(resultat[champ], Real) or
                                 not isfinite(resultat[champ]) or abs(resultat[champ]-attendu)>1e-5):
            erreurs.append(f"Indicateur {champ} incohérent, attendu {attendu}.")
    return {'valide':not erreurs, 'erreurs':erreurs, 'mesures':mesures, 'separations_imposees':separations,
            'duree':perf_counter()-debut}


# ======================================================================================================
# Notebook CDP_11, cellule 42 : Hiérarchie commune de la VND
# ======================================================================================================

# 42. Hiérarchie commune de la VND
# Rôle : Définit le score lexicographique utilisé pour accepter ou rejeter une proposition.

def score_vnd(resultat, palettes):
    """Plus petit = meilleur : palettes, dispersion priorité, dispersion DAT,
    regroupement A, concentration, hauteur maximale, somme des hauteurs,
    contact latéral, surface au sol et sommets.
    Le score ne peut lever aucune obligation physique, IATA, de destination, priorité ou DAT.
    """
    indicateurs = calculer_indicateurs(resultat, palettes)
    charges = resultat.get('palettes', [])
    sommets = tuple(sorted((round(o['z']+o['h_place']/2, 6)
                           for p in charges for o in p['colis']), reverse=True))
    surface = sum(p.get('surface_sol', 0.0) for p in charges)
    # Même occupation que l'ancienne fusion : volume relatif, puis masse relative.
    # Trier du moins rempli au plus rempli valorise chaque transfert partiel
    # vers une palette déjà plus remplie, sans attendre qu'une palette soit vide.
    capacites = {p['id']: p for p in palettes}
    concentration = tuple(sorted((
        round(sum(o['l_place']*o['w_place']*o['h_place'] for o in charge['colis'])/
              (capacites[charge['id']]['L']*capacites[charge['id']]['W']*capacites[charge['id']]['H']), 8),
        round(sum(o['m'] for o in charge['colis'])/capacites[charge['id']]['M'], 8)
    ) for charge in charges if charge['colis']))
    # 8e critère : à regroupements, concentration et hauteurs identiques,
    # préférer davantage de contact latéral. Une face commune compte une fois.
    # Le signe négatif permet de maximiser cette aire avec un score à minimiser.
    contact = contact_lateral_total(charges)
    return (*cle_regroupements(charges), concentration,
            round(indicateurs['hauteur_maximale'], 6),
            round(indicateurs['somme_hauteurs'], 6),
            -round(contact, 8), -round(surface, 6),
            sommets)


# ======================================================================================================
# Notebook CDP_11, cellule 43 : Reconstruction complète de deux palettes en une
# ======================================================================================================

# 43. Reconstruction complète de deux palettes en une
# Rôle : Autoriser des déplacements intermédiaires sans exiger leur amélioration immédiate.

def reconstruire_paire_palettes(resultat, colis, palettes, temps_limite):
    """Essais gloutons multiples sur copie : tout le contenu des deux palettes
    est replacé depuis zéro. Seul un chargement complet et valide est proposé.
    Aucun groupe DAT n'est scindé, puisque les deux charges entières fusionnent.
    Les IATA gardent leur accès obligatoire, mais sans obligation de bord en VND.
    Le temps partagé entre les paires fait partie du budget commun de la VND.
    """
    from copy import deepcopy
    debut=perf_counter(); fin=debut+max(0.0,temps_limite)
    donnees={o['id']:o for o in colis}
    capacites={p['id']:p for p in palettes}
    charges=resultat.get('palettes',[])
    bilan={'paires_testees':0,'essais':0,'positions':0,'reussie':False}
    def volume(charge):
        return sum(o['l_place']*o['w_place']*o['h_place'] for o in charge['colis'])
    paires=list(combinations(range(len(charges)),2))
    paires.sort(key=lambda ij:(min(volume(charges[ij[0]]),volume(charges[ij[1]])),
                              -max(volume(charges[ij[0]]),volume(charges[ij[1]])),ij))
    for rang,(ia,ib) in enumerate(paires):
        if perf_counter()>=fin:break
        fin_paire=perf_counter()+max(0.0,fin-perf_counter())/max(1,len(paires)-rang)
        bilan['paires_testees']+=1
        originaux=[donnees[o['id']] for c in (charges[ia],charges[ib]) for o in c['colis']]
        # Refus immédiats, indépendants du choix géométrique.
        if regrouper_par_destination and len({o.get('destination', '') for o in originaux}) > 1:
            continue
        if any(classes_iata_incompatibles(a,b) for a,b in combinations(originaux,2)):
            continue
        masse=sum(o['m'] for o in originaux)
        volume_total=sum(o['l']*o['w']*o['h'] for o in originaux)
        cibles=[];signatures=set()
        for index in (ia,ib):
            plateau=capacites[charges[index]['id']]
            signature=tuple(plateau[k] for k in ('L','W','H','M'))
            if signature not in signatures and masse<=plateau['M']+1e-8 and volume_total<=plateau['L']*plateau['W']*plateau['H']+1e-8:
                cibles.append(plateau);signatures.add(signature)
        orientations={o['id']:heuristique_orientations(o) for o in originaux}
        ordres=[];vus=set()
        # Les premiers essais explorent des empilements compacts, puis le sol.
        for cle in (lambda o:min(h for l,w,h in orientations[o['id']]),
                    lambda o:-min(h for l,w,h in orientations[o['id']]),
                    lambda o:-o['l']*o['w']*o['h'],
                    lambda o:-max(l*w for l,w,h in orientations[o['id']])):
            ordre=sorted(originaux,key=lambda o:(not necessite_acces_iata(o),cle(o),str(o['id'])))
            signature=tuple(o['id'] for o in ordre)
            if signature not in vus:ordres.append(ordre);vus.add(signature)
        essais=[(cible,ordre,mode,sx,sy) for cible in cibles for ordre in ordres
                for mode in ('empiler','sol') for sx,sy in ((-1,-1),(1,-1),(-1,1),(1,1))]
        for numero,(cible,ordre,mode,sx,sy) in enumerate(essais):
            if perf_counter()>=fin_paire:break
            fin_essai=perf_counter()+max(0.0,fin_paire-perf_counter())/max(1,len(essais)-numero)
            bilan['essais']+=1
            places=[];abandon=False
            for original in ordre:
                meilleur=None
                for l,w,h in orientations[original['id']]:
                    if perf_counter()>=fin_essai:abandon=True;break
                    for x,y,z in heuristique_positions_candidates(l,w,h,places,cible):
                        if perf_counter()>=fin_essai:abandon=True;break
                        if abs(x)+l/2>cible['L']/2+1e-8 or abs(y)+w/2>cible['W']/2+1e-8 or z+h/2>cible['H']+1e-8:
                            continue
                        bilan['positions']+=1
                        objet=dict(id=original['id'],m=original['m'],DAT=original.get('DAT',''),
                            priorite=original.get('priorite',1),destination=original.get('destination',''),
                            iata=classe_iata(original),x=x,y=y,z=z,l_place=l,w_place=w,h_place=h)
                        if any(all(recouvrement_place(objet,a,axe)>1e-7 for axe in ('x','y','z')) for a in places):continue
                        if not chargement_physique_valide(places+[objet],cible):continue
                        base=z-h/2
                        hauteur=max([z+h/2]+[a['z']+a['h_place']/2 for a in places])
                        distance_coin=(x+cible['L']/2-l/2 if sx<0 else cible['L']/2-x-l/2)+(y+cible['W']/2-w/2 if sy<0 else cible['W']/2-y-w/2)
                        # Empiler peut temporairement augmenter la hauteur : le
                        # gain recherché est la suppression complète d'une palette.
                        score=((int(base<=1e-7),hauteur,base) if mode=='empiler' else (base,hauteur))+(distance_coin,x*sx,y*sy)
                        if meilleur is None or score<meilleur[0]:meilleur=(score,objet)
                    if abandon:break
                if abandon or meilleur is None:
                    abandon=True;break
                places.append(meilleur[1])
            if abandon:continue
            proposition=deepcopy(resultat)
            proposition['palettes']=[c for c in proposition['palettes'] if c['id'] not in (charges[ia]['id'],charges[ib]['id'])]
            attribuer_cotes_iata(places)
            proposition['palettes'].append({'id':cible['id'],'colis':places})
            proposition['nombre_palettes']=len(proposition['palettes'])
            normaliser_palettes_identiques(proposition,palettes)
            actualiser_chargement(proposition,palettes)
            # La validation porte sur le chargement entier et les entrées initiales.
            controle=controler_chargement_independant(proposition,colis,palettes)
            if not controle['valide']:continue
            bilan.update(reussie=True,duree=perf_counter()-debut,
                palettes_sources=[charges[ia]['id'],charges[ib]['id']],colis_replaces=len(places))
            proposition['reconstruction_palettes']=bilan
            resultat.clear();resultat.update(proposition)
            return resultat
    bilan['duree']=perf_counter()-debut
    resultat['reconstruction_palettes']=bilan
    return resultat


# ======================================================================================================
# Notebook CDP_11, cellule 44 : Boucle VND et budget commun
# ======================================================================================================

# 44. Boucle VND et budget commun
# Rôle : Essaie reconstruction, fusion, replacement puis échange ; toute amélioration validée relance le premier voisinage.

def ameliorer_vnd(resultat, colis, palettes, temps_limite, afficher_logs=False):
    """VND bornée : chaque amélioration strictement valide relance la reconstruction.

    Les propositions sont isolées sur une copie. La fusion et le replacement
    utilisent leurs recherches existantes ; l'échange teste les emplacements
    de deux colis, en conservant leurs orientations et les niveaux d'appui.
    Une fin de recherche bornée ne prouve pas un optimum local exhaustif.
    """
    from copy import deepcopy
    debut = perf_counter()
    fin = debut+temps_limite
    obligations = contraintes_regroupement(colis, palettes)
    courant = deepcopy(resultat)
    actualiser_chargement(courant, palettes)
    initial = controler_chargement_independant(courant, colis, palettes)
    if not initial['valide']:
        raise ValueError("Entrée VND invalide : " + "; ".join(initial['erreurs']))
    noms = ('reconstruction', 'fusion', 'replacement', 'echange')
    statistiques = {nom: {'appels':0, 'secondes':0.0, 'candidats':0,
                          'acceptations':0, 'rejets_controle':0, 'rejets_objectif':0} for nom in noms}
    historique = []
    anomalies = []
    controles_secondes = initial['duree']
    score_initial = score_vnd(courant, palettes)
    k = 0
    approfondissement = False
    recherche_elargie = False
    while (k < len(noms) or approfondissement) and perf_counter() < fin:
        if k == len(noms):
            # Tous les voisinages ont eu leur tour. Consacrer le reliquat aux
            # placements tronqués par le petit quota par colis, sans le réimposer.
            k = noms.index('replacement')
            approfondissement = False
            recherche_elargie = True
        nom = noms[k]
        stats = statistiques[nom]
        stats['appels'] += 1
        depart = perf_counter()
        # Réserver du temps aux voisins suivants, notamment les échanges.
        budget = max(0.0, (fin-depart)/(1 if recherche_elargie else len(noms)-k))
        fin_voisin = min(fin, depart+budget)
        ancien_score = score_vnd(courant, palettes)
        accepte = None
        proposition = deepcopy(courant)

        def examiner(candidate):
            nonlocal controles_secondes
            if not repartition_autorisee(candidate['palettes'], obligations):
                return None
            actualiser_chargement(candidate, palettes)
            evaluation = score_vnd(candidate, palettes)
            if evaluation >= ancien_score:
                stats['rejets_objectif'] += 1
                return None
            controle = controler_chargement_independant(candidate, colis, palettes)
            controles_secondes += controle['duree']
            if not controle['valide']:
                stats['rejets_controle'] += 1
                anomalies.append({'voisinage':nom, 'erreurs':controle['erreurs']})
                return None
            return evaluation

        if nom == 'reconstruction':
            reconstruire_paire_palettes(proposition,colis,palettes,budget)
            stats['candidats'] += proposition.get('reconstruction_palettes',{}).get('positions',0)
            evaluation = examiner(proposition)
            if evaluation is not None:
                accepte = (proposition,evaluation)
        elif nom == 'fusion':
            fusionner_palettes(proposition, palettes, budget, donnees_colis=colis)
            normaliser_palettes_identiques(proposition, palettes)
            stats['candidats'] += proposition.get('fusion_palettes', {}).get('emplacements_testes', 0)
            evaluation = examiner(proposition)
            if evaluation is not None:
                accepte = (proposition, evaluation)
        elif nom == 'replacement':
            tasser_colis_verticalement(proposition, palettes, donnees_colis=colis,
                                       temps_limite=budget, partager_budget=not recherche_elargie)
            approfondissement |= (not recherche_elargie and
                proposition.get('tassement_vertical', {}).get('recherches_interrompues', 0) > 0)
            stats['candidats'] += proposition.get('tassement_vertical', {}).get('emplacements_testes', 0)
            evaluation = examiner(proposition)
            if evaluation is not None:
                accepte = (proposition, evaluation)
        else:
            # Échange simultané : les deux colis sont retirés puis replacés
            # avant tout contrôle, pour ne pas rejeter un retrait temporaire.
            positions = [(p, i) for p, charge in enumerate(courant['palettes'])
                         for i in range(len(charge['colis']))]
            positions.sort(key=lambda pi: -(
                courant['palettes'][pi[0]]['colis'][pi[1]]['z'] +
                courant['palettes'][pi[0]]['colis'][pi[1]]['h_place']/2))
            for (pa, ia), (pb, ib) in combinations(positions, 2):
                if perf_counter() >= fin_voisin:
                    break
                stats['candidats'] += 1
                proposition = deepcopy(courant)
                a = proposition['palettes'][pa]['colis'][ia]
                b = proposition['palettes'][pb]['colis'][ib]
                if regrouper_par_destination and pa != pb and a.get('destination', '') != b.get('destination', ''):
                    continue
                ax, ay, az = a['x'], a['y'], a['z']-a['h_place']/2
                bx, by, bz = b['x'], b['y'], b['z']-b['h_place']/2
                a.update(x=bx, y=by, z=bz+a['h_place']/2)
                b.update(x=ax, y=ay, z=az+b['h_place']/2)
                proposition['palettes'][pa]['colis'][ia] = b
                proposition['palettes'][pb]['colis'][ib] = a
                if pa != pb and not repartition_autorisee(proposition['palettes'], obligations):
                    continue
                # Vérifier les limites, masses et appuis des palettes touchées.
                valides = True
                for index in {pa, pb}:
                    charge = proposition['palettes'][index]
                    plateau = next(p for p in palettes if p['id'] == charge['id'])
                    if not chargement_physique_valide(charge['colis'], plateau):
                        valides = False
                        break
                if not valides:
                    continue
                evaluation = examiner(proposition)
                if evaluation is not None:
                    accepte = (proposition, evaluation)
                    break
        stats['secondes'] += perf_counter()-depart
        if accepte is not None:
            courant, nouveau_score = accepte
            stats['acceptations'] += 1
            historique.append({'voisinage':nom, 'avant':ancien_score,
                               'apres':nouveau_score, 'temps_ecoule':perf_counter()-debut,
                               'transferts':deepcopy(courant.get('fusion_palettes', {})) if nom == 'fusion' else {}})
            if afficher_logs:
                print("VND :", nom, "accepté ; retour à la reconstruction.")
            k = 0
            recherche_elargie = False
        else:
            k += 1
    courant['vnd'] = {
        'duree':perf_counter()-debut, 'limite_secondes':temps_limite,
        'limite_atteinte':perf_counter() >= fin,
        'arret': 'budget atteint' if perf_counter() >= fin else 'aucune amélioration dans les recherches effectuées',
        'voisinages':statistiques, 'historique':historique, 'anomalies':anomalies,
        'controles_secondes':controles_secondes,
        'score_initial':score_initial, 'score_final':score_vnd(courant, palettes)}
    resultat.clear()
    resultat.update(courant)
    return resultat


# ======================================================================================================
# Notebook CDP_11, cellule 45 : Enchaînement complet et sauvegardes
# ======================================================================================================

# 45. Enchaînement complet et sauvegardes
# Rôle : Pilote heuristique, VND, recentrage et tassement ; contrôle chaque phase et restaure la dernière solution valide en cas d’erreur.

def optimiser_palettes(colis, palettes, temps_limite=60, afficher_logs=False):
    from copy import deepcopy
    debut_global = perf_counter()
    valider_donnees(colis, palettes, temps_limite)
    if colis and not palettes:
        return resultat_sans_solution('infeasible')
    try:
        resultat = (choisir_heuristique(colis, palettes) if colis else
                    {'palettes':[], 'nombre_palettes':0, 'heuristique':{'duree':0,'positions_testees':0}})
    except PlacementIntrouvable as erreur:
        return dict(resultat_sans_solution('aucun_placement_conforme_trouve'),
                    placement_valide=False, raison=str(erreur))
    actualiser_chargement(resultat, palettes)
    temps = {'heuristique':resultat['heuristique']['duree']}
    controles = []
    def verifier(nom):
        bilan = controler_chargement_independant(resultat, colis, palettes)
        bilan['phase'] = nom
        controles.append(bilan)
        return bilan
    if 'apres_placement_iata' in resultat:
        partiel = controler_chargement_independant(resultat['apres_placement_iata'], colis, palettes,
                                                   instantane_iata=True)
        controles.append(dict(partiel, phase='placement_iata'))
        if not partiel['valide']:
            raise ValueError("Instantané IATA refusé. " + " ".join(partiel['erreurs']))
    bilan = verifier('heuristique')
    if not bilan['valide']:
        raise ValueError("Heuristique refusée par le contrôle indépendant :\n" +
                         "\n".join(bilan['erreurs']))
    vue_iata = resultat.pop('apres_placement_iata', {'palettes':[], 'nombre_palettes':0})
    etapes = {'apres_iata':vue_iata, 'heuristique':deepcopy(resultat)}

    def executer(nom, fonction):
        nonlocal resultat
        sauvegarde = deepcopy(resultat)
        debut = perf_counter()
        fonction()
        temps[nom] = perf_counter()-debut
        # Recalcul des indicateurs de présentation ; la validation géométrique
        # indépendante recalcule elle-même ses mesures à partir des entrées.
        actualiser_chargement(resultat, palettes)
        bilan = verifier(nom)
        if not bilan['valide']:
            resultat = sauvegarde
            bilan['restauration'] = True
        if afficher_logs:
            print(nom, ':', 'validé' if bilan['valide'] else 'rejeté, sauvegarde restaurée')
        return bilan

    executer('vnd', lambda: ameliorer_vnd(resultat, colis, palettes,
                                         temps_limite, afficher_logs))
    etapes['apres_vnd'] = deepcopy(resultat)
    executer('recentrage', lambda: recentrer_tas_rigidement(resultat, palettes))
    etapes['apres_recentrage'] = deepcopy(resultat)
    executer('tassement_3d', lambda: tasser_colis_vers_centre(resultat, palettes))
    executer('tassement_collectif', lambda: tasser_empilements_vers_centre(resultat, palettes, colis))
    if resultat.get('tassement_collectif',{}).get('mouvements',0):
        executer('reprise_tassement', lambda: reprendre_tassement_individuel(resultat, palettes))
    resultat['verification_appuis'] = verifier_maximisation_appuis(resultat, palettes, colis)
    temps['verification_appuis'] = resultat['verification_appuis']['duree']
    resultat['regrouper_par_destination'] = regrouper_par_destination
    resultat['regrouper_par_priorite'] = regrouper_par_priorite
    resultat['regrouper_par_DAT'] = regrouper_par_DAT
    resultat['options_regroupement'] = {
        'destination': regrouper_par_destination, 'priorite': regrouper_par_priorite,
        'DAT': regrouper_par_DAT}
    bilan = verifier('final')
    if not bilan['valide']:
        raise ValueError("Chargement final refusé. " + " ".join(bilan['erreurs']))
    resultat['separations_imposees'] = bilan['separations_imposees']
    # Conserver aussi l'indicateur historique des DAT séparés pour incompatibilité.
    resultat['dat_separes_incompatibilite'] = {
        dat:len({c['id'] for c in resultat['palettes'] for o in c['colis'] if o.get('DAT')==dat})
        for dat in {o.get('DAT','') for o in colis} if regrouper_par_DAT and dat
        and any(classes_iata_incompatibles(a,b) for a,b in combinations(
                [o for o in colis if o.get('DAT')==dat],2))}
    resultat['statut'] = 'placement_valide'
    resultat['placement_valide'] = True
    # Borne évidente : une palette par destination si activée, sinon une au total.
    # Sinon, aucun minimum du nombre de palettes n'est annoncé prouvé.
    borne_palettes = (len({o.get('destination','') for o in colis}) if regrouper_par_destination else int(bool(colis)))
    resultat['optimal_nombre'] = resultat['nombre_palettes'] == borne_palettes
    resultat['optimal_hauteur'] = False
    resultat['optimal'] = False
    resultat['mode_finalisation'] = 'vnd_puis_tassement_3d'
    resultat['controles_independants'] = controles
    temps['controles'] = sum(c['duree'] for c in controles)
    temps['total'] = perf_counter()-debut_global
    resultat['temps_calcul'] = temps
    etapes['finale'] = deepcopy(resultat)
    resultat['etapes_visualisation'] = etapes
    return resultat


# ======================================================================================================
# Adaptation à l'application (ne fait pas partie du notebook)
# ======================================================================================================
#
# Le notebook travaille en mètres, avec l'origine au centre de chaque palette et le centre des colis, et ne connaît que
# des palettes 10k. L'application travaille en centimètres avec le coin minimal des colis. Cette partie convertit
# d'un repère à l'autre, enchaîne les phases dans l'ordre de ``optimiser_palettes`` (cellule 45 : heuristique par blocs obligatoires, VND,
# recentrage, tassement 3D, translation collective des empilements puis reprise individuelle, vérification des appuis, avec contrôle indépendant après chaque phase et restauration de la
# dernière solution valide) et branche les règles propres à l'application sur les accroches ``HOOKS`` : colis lourd sur
# léger, fragiles et gabarit de la palette 8 (rampe).

import threading
from contextlib import contextmanager

LIMITE_COLIS = 150          # au-delà, le code du notebook (non optimisé) est trop lent : l'application prend le relais
_VERROU = threading.Lock()  # ``HOOKS`` et les réglages sont globaux au module : un seul calcul à la fois


def _niveau(z: float) -> int:
    return round(z * 1e6)


from .iata import classe_application, classe_notebook   # noqa: E402


_recentrer_notebook = recentrer_tas_rigidement     # le recentrage du notebook, avant tout remplacement par ``Contexte.actif``


class Contexte:
    """Problème de l'application mis dans la forme attendue par le notebook, et conversions dans les deux sens."""

    def __init__(self, a_placer, params, regles, extras=True):
        """``extras`` : ajouter des palettes de soute fictives (sans emplacement) pour que le notebook ne manque jamais de
        palettes quand le fret dépasse l'avion ; l'application essaie d'abord sans, pour que les palettes réelles (celle
        du gabarit comprise) soient utilisées avant toute palette fictive."""
        from .geometrie import plafond_charge
        self.params, self.regles = params, regles
        # Le notebook voit les côtés (accès IATA, couloir) sur son axe x, celui de 2,74 m : le problème est transposé
        # (x et y échangés) si l'application place les côtés sur son axe y.
        self.transpose = params.axe_cotes == "y"
        self.base = params.types_palettes()[0]
        self.colis = [c for c, _ in a_placer]
        # Identifiants du notebook : les numéros de colis (texte), rendus uniques si besoin.
        self.ids, vus = [], set()
        for i, c in enumerate(self.colis):
            ident = c.numero if c.numero and c.numero not in vus else f"{c.numero or 'colis'}#{i + 1}"
            vus.add(ident)
            self.ids.append(ident)
        self.par_id = dict(zip(self.ids, self.colis))
        self.id_de = {id(c): ident for ident, c in zip(self.ids, self.colis)}
        self.plafond = {i: plafond_charge(c, params) for i, c in self.par_id.items()}
        # Les règles optionnelles de l'application (lourd sur léger, fragile) ne sont branchées que si elles servent : sans
        # elles, le code du notebook s'exécute sans aucune accroche.
        self.regles_actives = params.facteur_masse > 0 or any(c.fragile for c in self.colis)
        self.colis_nb = []
        for ident, c in self.par_id.items():
            l, w = (c.largeur, c.longueur) if self.transpose else (c.longueur, c.largeur)
            # r = 1 (hauteur verticale conservée) pour un colis non gerbable, r = 0 (six orientations) sinon.
            self.colis_nb.append({"id": ident, "m": c.masse, "l": l / 100, "w": w / 100, "h": c.hauteur / 100,
                                  "r": 1 if c.non_gerbable else 0, "iata": classe_notebook(c.classe), "DAT": c.dat,
                                  "priorite": int(c.priorite), "destination": c.destination})
        # Munitions : au sol ou sur des munitions, rien d'autre au-dessus, accessibles par un côté (règle de l'application).
        self.munitions = {ident for ident, c in self.par_id.items() if c.munition}
        # Palettes : les emplacements libres de l'avion, dans l'ordre (soute puis rampe), avec les caractéristiques de
        # chacun (celles de sa zone, ou ses caractéristiques propres si les palettes ne sont pas identiques), puis des
        # palettes de soute supplémentaires pour ne jamais manquer d'emplacement (l'application signale le dépassement).
        self.palettes_nb, self.type_de, self.zone_de, self.slot_de = [], {}, {}, {}
        emplacements = [(n, params.zone_emplacement(n), params.type_emplacement(n)) for n in params.emplacements_libres()]
        if extras:
            emplacements += [(0, "soute", self.base)] * max(0, len(self.colis) - len(emplacements))
        for k, (numero, zone, t) in enumerate(emplacements):
            L, W = (t.longueur, t.largeur) if self.transpose else (t.largeur, t.longueur)
            self.palettes_nb.append({"id": k + 1, "M": t.masse_max, "L": L / 100, "W": W / 100, "H": t.hauteur_max / 100})
            self.type_de[k + 1], self.zone_de[k + 1], self.slot_de[k + 1] = t, zone, numero
        # Gabarit de la palette 8 (rampe), en mètres : vide à l'avant, puis zone basse de hauteur limitée.
        self.gabarit_ids, self.gabarit = set(), None
        for identifiant, numero in self.slot_de.items():
            g = params.gabarit(numero)
            if g:
                self.gabarit_ids.add(identifiant)
                self.gabarit = (g["vide"] / 100, g["zone_basse"] / 100, g["hauteur"] / 100)
        self.regles_actives = self.regles_actives or bool(self.gabarit_ids) or bool(self.munitions)

    # ------------------------------------------------------------------ éligibilité
    @staticmethod
    def eligible(a_placer, params) -> str | None:
        """None si le code du notebook peut traiter le problème, sinon la raison."""
        if any(t.positions > 1 for _, t in a_placer):
            return "des colis exigent une BIPAL ou une TRIPAL, formats que le notebook ne connaît pas"
        if len(a_placer) > LIMITE_COLIS:
            return f"plus de {LIMITE_COLIS} colis : le code du notebook serait trop lent"
        return None

    # ------------------------------------------------------------------ règles de l'application
    def _gabarit_viole(self, objets, palette) -> bool:
        """Gabarit de la palette 8 : rien dans les ``vide`` premiers mètres à partir de l'avant, puis, sur la longueur de la
        zone basse, aucun colis dont le sommet dépasse la hauteur limite. L'avant est le côté y = 0 de l'application."""
        vide, longueur_basse, hauteur_basse = self.gabarit
        axe, dimension, taille = ("x", "l_place", palette["L"]) if self.transpose else ("y", "w_place", palette["W"])
        for o in objets:
            debut = o[axe] - o[dimension] / 2 + taille / 2          # distance de la face avant du colis à l'avant
            if debut < vide - 1e-7:
                return True
            if debut < vide + longueur_basse - 1e-7 and o["z"] + o["h_place"] / 2 > hauteur_basse + 1e-7:
                return True
        return False

    def _munitions_violees(self, objets) -> bool:
        """Munitions (repère du notebook : centres, mètres) : chacune repose sur le plateau ou sur des munitions, aucun
        autre colis n'est au-dessus d'elle, et elle reste accessible par une face de largeur (x = ±L/2, les côtés),
        selon la même règle de masquage que ``cotes_accessibles_iata`` (cellule 4)."""
        from .geometrie import fautes_munitions
        if not any(o["id"] in self.munitions for o in objets):
            return False
        boites = [(o["x"] - o["l_place"] / 2, o["y"] - o["w_place"] / 2, o["z"] - o["h_place"] / 2,
                   o["x"] + o["l_place"] / 2, o["y"] + o["w_place"] / 2, o["z"] + o["h_place"] / 2,
                   o["id"] in self.munitions) for o in objets]
        if fautes_munitions(boites, 1e-8):
            return True
        for i, (x1, y1, z1, x2, y2, z2, munition) in enumerate(boites):
            if not munition:
                continue
            gauche = droite = True
            for j, (a1, b1, c1, a2, b2, c2, _) in enumerate(boites):
                if j != i and min(y2, b2) - max(y1, b1) > 1e-8 and min(z2, c2) - max(z1, c1) > 1e-8:
                    gauche = gauche and not a1 < x1 - 1e-8
                    droite = droite and not a2 > x2 + 1e-8
            if not (gauche or droite):
                return True
        return False

    def _regles(self, objets, palette) -> bool:
        """Règles de l'application ajoutées à celles du notebook : gabarit de la palette 8, munitions et charge
        admissible des porteurs (lourd sur léger, fragile)."""
        if self.gabarit_ids and palette["id"] in self.gabarit_ids and self._gabarit_viole(objets, palette):
            return False
        if self.munitions and self._munitions_violees(objets):
            return False
        niveaux: dict[int, list] = {}
        for o in objets:
            niveaux.setdefault(_niveau(o["z"] + o["h_place"] / 2), []).append(o)
        for o in objets:
            bas = o["z"] - o["h_place"] / 2
            if bas <= 1e-6:
                continue
            k = _niveau(bas)
            x0, x1 = o["x"] - o["l_place"] / 2, o["x"] + o["l_place"] / 2
            y0, y1 = o["y"] - o["w_place"] / 2, o["y"] + o["w_place"] / 2
            for kk in (k - 1, k, k + 1):
                for s in niveaux.get(kk, ()):
                    if s is o:
                        continue
                    if min(x1, s["x"] + s["l_place"] / 2) - max(x0, s["x"] - s["l_place"] / 2) > 1e-7 and \
                            min(y1, s["y"] + s["w_place"] / 2) - max(y0, s["y"] - s["w_place"] / 2) > 1e-7:
                        if o["m"] > self.plafond[s["id"]] + 1e-6:
                            return False
        return True

    def _classe(self, x) -> str:
        """Classe de l'application d'un colis du notebook (dict) ou d'une classe du notebook."""
        if isinstance(x, dict):
            colis = self.par_id.get(x.get("id"))
            return colis.classe if colis is not None else classe_application(x.get("iata"))
        return classe_application(x)

    def _incompatibles(self, a, b) -> bool:
        ca, cb = self._classe(a), self._classe(b)
        return bool(ca and cb and not self.regles.compatibles(ca, cb))

    @contextmanager
    def actif(self):
        """Branche les réglages et les règles de l'application sur le code du notebook pendant un calcul (un seul à
        la fois)."""
        global regrouper_par_destination, regrouper_par_priorite, regrouper_par_DAT, support_minimal, marge_hauteur
        global normaliser_palettes_identiques, recentrer_tas_rigidement
        with _VERROU:
            ancien = (regrouper_par_destination, regrouper_par_priorite, regrouper_par_DAT, support_minimal, marge_hauteur)
            ancienne_normalisation, ancien_recentrage = normaliser_palettes_identiques, recentrer_tas_rigidement
            if self.gabarit_ids:
                recentrer_tas_rigidement = self._recentrer        # appelé aussi par ``tasser_colis_vers_centre``
            if self.gabarit_ids:
                # Le notebook renomme les palettes de mêmes caractéristiques : la palette au gabarit n'est pas
                # interchangeable avec la palette 9, de mêmes dimensions et de même charge.
                def normaliser(resultat, palettes, ids=self.gabarit_ids, origine=ancienne_normalisation):
                    return origine(resultat, [dict(p, M=p["M"] - 1e-9) if p["id"] in ids else p for p in palettes])
                normaliser_palettes_identiques = normaliser
            regrouper_par_destination = bool(self.params.regrouper_par_destination)
            regrouper_par_priorite = bool(self.params.regrouper_par_priorite)
            regrouper_par_DAT = bool(self.params.regrouper_par_dat)
            support_minimal = float(self.params.support_minimal)
            marge_hauteur = max(0.0, float(self.params.marge_hauteur)) / 100
            HOOKS.regles = self._regles if self.regles_actives else None
            HOOKS.incompatibles = self._incompatibles
            try:
                yield self
            finally:
                HOOKS.regles = HOOKS.incompatibles = None
                regrouper_par_destination, regrouper_par_priorite, regrouper_par_DAT, support_minimal, marge_hauteur = ancien
                normaliser_palettes_identiques, recentrer_tas_rigidement = ancienne_normalisation, ancien_recentrage

    def _recentrer(self, resultat, palettes):
        """``recentrer_tas_rigidement`` (cellule 20) ; pour la palette au gabarit, la translation vers l'avant est bornée
        pour que le tas ne rentre ni dans le vide ni dans la zone basse (le recentrage ne passe pas par la validation)."""
        if not self.gabarit_ids:
            return _recentrer_notebook(resultat, palettes)
        vide, longueur_basse, hauteur_basse = self.gabarit
        axe, dimension = ("x", "l_place") if self.transpose else ("y", "w_place")
        caracteristiques = {palette["id"]: palette for palette in palettes}
        for charge in resultat.get("palettes", []):
            objets = charge["colis"]
            if not objets:
                continue
            palette = caracteristiques[charge["id"]]
            masse = sum(objet["m"] for objet in objets)
            centre_x = sum(objet["m"] * objet["x"] for objet in objets) / masse
            centre_y = sum(objet["m"] * objet["y"] for objet in objets) / masse
            gauche = max(-palette["L"] / 2 - objet["x"] + objet["l_place"] / 2 for objet in objets)
            droite = min(palette["L"] / 2 - objet["x"] - objet["l_place"] / 2 for objet in objets)
            bas = max(-palette["W"] / 2 - objet["y"] + objet["w_place"] / 2 for objet in objets)
            haut = min(palette["W"] / 2 - objet["y"] - objet["w_place"] / 2 for objet in objets)
            if charge["id"] in self.gabarit_ids:
                taille = palette["L"] if self.transpose else palette["W"]
                avance = min(objet[axe] - objet[dimension] / 2 + taille / 2
                             - (vide + (longueur_basse if objet["z"] + objet["h_place"] / 2 > hauteur_basse + 1e-7 else 0.0))
                             for objet in objets)
                if self.transpose:
                    gauche = max(gauche, -max(0.0, avance))
                else:
                    bas = max(bas, -max(0.0, avance))
            translation_x = min(max(-centre_x, gauche), droite)
            translation_y = min(max(-centre_y, bas), haut)
            for objet in objets:
                objet["x"] += translation_x
                objet["y"] += translation_y
            charge["centre_masse_x"] = centre_x + translation_x
            charge["centre_masse_y"] = centre_y + translation_y
        return resultat

    # ------------------------------------------------------------------ conversions
    def vers_chargements(self, resultat):
        """Résultat du notebook -> chargements de l'application (cm, coin minimal)."""
        from .geometrie import orientations as orientations_colis
        from .optimisation import _Boite, _Chargement
        chs = []
        for charge in resultat["palettes"]:
            t = self.type_de[charge["id"]]
            ch = _Chargement(t, self.zone_de[charge["id"]], None, self.slot_de.get(charge["id"], 0))
            for o in charge["colis"]:
                c = self.par_id[o["id"]]
                lx, ly = o["l_place"] * 100, o["w_place"] * 100
                if self.transpose:
                    dx, dy = ly, lx
                    x1, y1 = o["y"] * 100 + t.largeur / 2 - dx / 2, o["x"] * 100 + t.longueur / 2 - dy / 2
                else:
                    dx, dy = lx, ly
                    x1, y1 = o["x"] * 100 + t.largeur / 2 - dx / 2, o["y"] * 100 + t.longueur / 2 - dy / 2
                dz = o["h_place"] * 100
                oi = next((k for k, (a, b, h) in enumerate(orientations_colis(c)) if abs(dx - a) < 1e-6
                           and abs(dy - b) < 1e-6 and abs(dz - h) < 1e-6), 0)
                ch.boites.append(_Boite(c, x1, y1, o["z"] * 100 - dz / 2, dx, dy, dz, oi))
            chs.append(ch)
        return chs

    # ------------------------------------------------------------------ phases (ordre de ``optimiser_palettes``)
    def executer(self, temps_limite, afficher_logs=False, progression=None):
        """``optimiser_palettes`` (cellule 45) : heuristique, VND, recentrage, tassement 3D, translation collective des
        empilements, reprise individuelle (si une translation a eu lieu), vérification des appuis.

        Chaque phase est suivie du contrôle indépendant du notebook ; si une phase échoue au contrôle, la dernière
        solution valide est restaurée. Lève ``PlacementIntrouvable`` (un ``RuntimeError``) si aucun placement conforme
        aux obligations de regroupement n'est trouvé (le notebook rend alors « aucun_placement_conforme_trouve » ; aucun
        regroupement n'est relâché) et ``ValueError`` si l'instantané IATA, l'heuristique ou le chargement final est
        refusé par le contrôle. Retourne un dictionnaire : ``resultat`` (format du notebook),
        ``etapes`` (états ``apres_iata``, ``heuristique``, ``apres_vnd``, ``apres_recentrage``, ``finale``), ``temps``,
        ``controles``. ``temps_limite`` est le budget commun de la VND, comme dans le notebook. ``progression(phase,
        budget)`` est appelée au début de chaque phase (``heuristique``, ``vnd``, ``recentrage``, ``tassement_3d``,
        ``tassement_collectif``, ``reprise_tassement``, ``verification_appuis``).
        """
        debut_global = perf_counter()
        palettes, colis = self.palettes_nb, self.colis_nb
        signaler = progression or (lambda phase, budget=None: None)
        with self.actif():
            signaler("heuristique", None)
            etat = {"resultat": choisir_heuristique(colis, palettes)}
            actualiser_chargement(etat["resultat"], palettes)
            temps = {"heuristique": etat["resultat"]["heuristique"]["duree"]}
            controles = []

            def verifier(nom):
                bilan = controler_chargement_independant(etat["resultat"], colis, palettes)
                bilan["phase"] = nom
                controles.append(bilan)
                return bilan

            if "apres_placement_iata" in etat["resultat"]:
                partiel = controler_chargement_independant(etat["resultat"]["apres_placement_iata"], colis, palettes,
                                                           instantane_iata=True)
                controles.append(dict(partiel, phase="placement_iata"))
                if not partiel["valide"]:
                    raise ValueError("Instantané IATA refusé. " + " ".join(partiel["erreurs"][:3]))
            bilan = verifier("heuristique")
            if not bilan["valide"]:
                raise ValueError("Heuristique refusée par le contrôle indépendant : " + " ; ".join(bilan["erreurs"][:3]))
            vue_iata = etat["resultat"].pop("apres_placement_iata", {"palettes": [], "nombre_palettes": 0})
            etapes = {"apres_iata": vue_iata, "heuristique": deepcopy(etat["resultat"])}

            def executer_phase(nom, fonction):
                sauvegarde = deepcopy(etat["resultat"])
                debut = perf_counter()
                fonction()
                temps[nom] = perf_counter() - debut
                actualiser_chargement(etat["resultat"], palettes)
                bilan = verifier(nom)
                if not bilan["valide"]:
                    etat["resultat"] = sauvegarde
                    bilan["restauration"] = True
                return bilan

            signaler("vnd", temps_limite)
            executer_phase("vnd", lambda: ameliorer_vnd(etat["resultat"], colis, palettes, temps_limite, afficher_logs))
            etapes["apres_vnd"] = deepcopy(etat["resultat"])
            signaler("recentrage", None)
            executer_phase("recentrage", lambda: recentrer_tas_rigidement(etat["resultat"], palettes))
            etapes["apres_recentrage"] = deepcopy(etat["resultat"])
            signaler("tassement_3d", None)
            executer_phase("tassement_3d", lambda: tasser_colis_vers_centre(etat["resultat"], palettes))
            signaler("tassement_collectif", None)
            executer_phase("tassement_collectif",
                           lambda: tasser_empilements_vers_centre(etat["resultat"], palettes, colis))
            if etat["resultat"].get("tassement_collectif", {}).get("mouvements", 0):
                signaler("reprise_tassement", None)
                executer_phase("reprise_tassement", lambda: reprendre_tassement_individuel(etat["resultat"], palettes))
            signaler("verification_appuis", None)
            resultat = etat["resultat"]
            resultat["verification_appuis"] = verifier_maximisation_appuis(resultat, palettes, colis)
            temps["verification_appuis"] = resultat["verification_appuis"]["duree"]
            resultat["regrouper_par_destination"] = regrouper_par_destination
            resultat["regrouper_par_priorite"] = regrouper_par_priorite
            resultat["regrouper_par_DAT"] = regrouper_par_DAT
            resultat["options_regroupement"] = {
                "destination": regrouper_par_destination, "priorite": regrouper_par_priorite, "DAT": regrouper_par_DAT}
            bilan = verifier("final")
            if not bilan["valide"]:
                raise ValueError("Chargement final refusé. " + " ".join(bilan["erreurs"][:3]))
            resultat["separations_imposees"] = bilan["separations_imposees"]
            # Conserver aussi l'indicateur historique des DAT séparés pour incompatibilité.
            resultat["dat_separes_incompatibilite"] = {
                dat: len({c["id"] for c in resultat["palettes"] for o in c["colis"] if o.get("DAT") == dat})
                for dat in {o.get("DAT", "") for o in colis} if regrouper_par_DAT and dat
                and any(classes_iata_incompatibles(a, b) for a, b in combinations(
                    [o for o in colis if o.get("DAT") == dat], 2))}
            temps["controles"] = sum(c["duree"] for c in controles)
            temps["total"] = perf_counter() - debut_global
            etapes["finale"] = deepcopy(resultat)
        return {"resultat": resultat, "etapes": etapes, "temps": temps, "controles": controles}
