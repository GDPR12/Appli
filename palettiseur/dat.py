"""Groupes de construction par destination, priorité et DAT (``partition_DAT`` du notebook ``CDP_9``).

Les colis d'un même DAT, de même destination et de même priorité (quand ces regroupements sont activés) forment un
groupe, divisé en sous-groupes compatibles si leurs classes sont incompatibles, par une coloration gloutonne du graphe
d'incompatibilité (classes les plus contraintes d'abord). Depuis CDP_8 ces groupes sont des préférences, pas des
contraintes : un DAT peut être réparti sur plusieurs palettes. Ce module sert à la vérification du plan.
"""

from __future__ import annotations

from collections import defaultdict

from .iata import ReglesSeparation, classe_notebook


def partition(colis, regles: ReglesSeparation, regrouper: bool = True, destination: bool = True,
              priorite: bool = True) -> dict[int, tuple]:
    """Clé de groupe de chaque colis (par ``id()`` de l'objet) : ``('colis', numero)`` pour un colis indépendant,
    ``('DAT', dat, numero_de_sous_groupe, destination, priorite)`` sinon (destination et priorité neutralisées, ``''``
    et ``0``, si leur regroupement est désactivé)."""
    cles: dict[int, tuple] = {}
    par_dat: dict[tuple, list] = defaultdict(list)
    for c in colis:
        if not regrouper or not c.dat:
            cles[id(c)] = ("colis", c.numero)
        else:
            par_dat[(c.dat, c.destination if destination else "", c.priorite if priorite else 0)].append(c)
    for (dat, dest, prio), objets in par_dat.items():
        codes = {c.classe for c in objets}

        def incompatibles(a: str, b: str) -> bool:
            return bool(a and b and a != b and not regles.compatibles(a, b))

        # même ordre que le notebook : le plus d'incompatibilités d'abord, puis la classe du notebook en texte
        ordre = sorted(codes, key=lambda c: (-sum(incompatibles(c, autre) for autre in codes), str(classe_notebook(c))))
        groupes: list[list[str]] = []
        couleurs: dict[str, int] = {}
        for code in ordre:
            numero = next((i for i, g in enumerate(groupes) if all(not incompatibles(code, autre) for autre in g)),
                          len(groupes))
            if numero == len(groupes):
                groupes.append([])
            groupes[numero].append(code)
            couleurs[code] = numero
        for c in objets:
            cles[id(c)] = ("DAT", dat, couleurs[c.classe], dest, prio)
    return cles
