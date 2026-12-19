"""Obligations de regroupement (``contraintes_regroupement`` du notebook ``CDP_11``) pour toute l'application.

Depuis CDP_11, la priorité et le DAT sont des **obligations**, jamais relâchées après un échec : chaque groupe (une
priorité d'une destination, un DAT d'une destination, un DAT d'une priorité) tient sur au plus ``limite`` palettes,
``limite`` étant une borne inférieure démontrable du nombre de palettes nécessaires (1 par défaut : groupe
indivisible ; plus si la masse, le volume, l'encombrement au sol ou des colis incompatibles deux à deux l'imposent).

Les bornes sont calculées par le code même du notebook (``notebook_cdp._obligations``), sur les colis convertis comme
le fait ``notebook_cdp.Contexte``. Ce module sert au moteur de relais, aux ajouts après un calcul (sans recalcul ou en
optimisant) et à la vérification du plan, qui signale en erreur tout groupe réparti sur trop de palettes.
"""

from __future__ import annotations

from dataclasses import dataclass

from .iata import classe_notebook
from .modeles import Colis, Parametres


@dataclass(frozen=True)
class Obligation:
    nom: str                  # « DAT 2401 (sans destination) », « Priorité 1 (FMCI) »…
    colis: frozenset          # ``id()`` des colis du groupe
    limite: int               # nombre maximal de palettes
    raison: str               # motif de la limite (« groupe indivisible », « masse », « IATA »…)


def _identifiants(colis: list[Colis]) -> list[str]:
    """Identifiants du notebook : les numéros, rendus uniques comme dans ``notebook_cdp.Contexte``."""
    ids, vus = [], set()
    for i, c in enumerate(colis):
        ident = c.numero if c.numero and c.numero not in vus else f"{c.numero or 'colis'}#{i + 1}"
        vus.add(ident)
        ids.append(ident)
    return ids


def capacites(params: Parametres, colis: list[Colis] = ()) -> tuple:
    """Capacités (M, L, W, H) des palettes, dans le repère du notebook : celles des emplacements libres de l'avion (la
    palette de base s'il n'y en a aucun), plus les formats BIPAL ou TRIPAL qu'exigent certains colis."""
    from .optimisation import _type_requis
    types = [params.type_emplacement(n) for n in params.emplacements_libres()] or [params.types_palettes()[0]]
    for c in colis:
        t = _type_requis(c, params.types_palettes())
        if t is not None and t.positions > 1 and t not in types:
            types.append(t)
    transpose = params.axe_cotes == "y"
    return tuple((t.masse_max, *(((t.longueur, t.largeur) if transpose else (t.largeur, t.longueur))), t.hauteur_max)
                 for t in types)


def obligations(colis: list[Colis], params: Parametres, capacites_palettes: tuple | None = None) -> list[Obligation]:
    """Obligations de regroupement de ``colis`` (la référence : tous les colis du chargement), avec les réglages de
    regroupement de ``params``. ``capacites_palettes`` : en centimètres et kilogrammes, par défaut ``capacites(params)``."""
    from . import notebook_cdp
    colis = list(colis)
    if not colis:
        return []
    transpose = params.axe_cotes == "y"
    caps = capacites_palettes if capacites_palettes is not None else capacites(params, colis)
    ids = _identifiants(colis)
    lignes = []
    for ident, c in zip(ids, colis):
        l, w = (c.largeur, c.longueur) if transpose else (c.longueur, c.largeur)
        objet = {"iata": classe_notebook(c.classe)}
        lignes.append((ident, c.destination if params.regrouper_par_destination else None,
                       int(c.priorite) if params.regrouper_par_priorite else None,
                       c.dat if params.regrouper_par_dat else "", notebook_cdp.classe_iata(objet), c.masse,
                       l / 100, w / 100, c.hauteur / 100, 1 if c.non_gerbable else 0))
    caps_m = tuple((m, L / 100, W / 100, H / 100) for m, L, W, H in caps)
    par_ident = dict(zip(ids, colis))
    return [Obligation(nom, frozenset(id(par_ident[i]) for i in membres), limite, raison)
            for nom, membres, limite, raison in notebook_cdp._obligations(
                tuple(lignes), caps_m, frozenset(notebook_cdp.INCOMPATIBILITES_IATA))]


def depassements(obligs: list[Obligation], affectation: dict) -> list[tuple[Obligation, list]]:
    """Groupes répartis sur plus de palettes que leur limite. ``affectation`` : ``id(colis)`` -> clé de palette.
    Retourne ``[(obligation, clés des palettes)]``."""
    sortie = []
    for o in obligs:
        palettes = {affectation[i] for i in o.colis if i in affectation}
        if len(palettes) > o.limite:
            sortie.append((o, sorted(palettes, key=str)))
    return sortie


def palettes_permises(obligs: list[Obligation], colis: Colis, affectation: dict):
    """Où un colis peut aller sans qu'un groupe dépasse sa limite, les autres colis restant où ils sont.

    Retourne ``(permises, nouvelle, motif)`` : ``permises`` est l'ensemble des clés de palettes autorisées (``None`` :
    toutes), ``nouvelle`` dit si une nouvelle palette est permise, ``motif`` explique la restriction."""
    permises, motifs = None, []
    for o in obligs:
        if id(colis) not in o.colis:
            continue
        deja = {affectation[i] for i in o.colis if i != id(colis) and i in affectation}
        if len(deja) >= o.limite:
            permises = deja if permises is None else permises & deja
            motifs.append(f"{o.nom} déjà sur {len(deja)} palette(s), maximum {o.limite} ({o.raison})")
    return permises, permises is None, "; ".join(motifs) or None


def libelle(o: Obligation, palettes) -> str:
    """Texte d'un dépassement, pour la vérification et les motifs de non-placement."""
    return (f"{o.nom} : réparti sur {len(palettes)} palettes ({', '.join(map(str, palettes))}), maximum autorisé "
            f"{o.limite} ({o.raison}). Le regroupement par priorité et par DAT est obligatoire (CDP_11).")
