"""Contrôle indépendant d'un plan de palettisation.

Ce module ne dépend pas de l'heuristique : il relit chaque palette et
vérifie toutes les règles du projet. Il produit des *erreurs* (règle absolue
violée) et des *avertissements* (règle de préférence non respectée ou point
d'attention pour le mécanicien navigant).
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from itertools import combinations

from . import avion
from .dat import partition as dat_partition
from .geometrie import cotes_visibles, en_contact, fautes_munitions, orientations, se_chevauchent, supports, taux_support
from .iata import ReglesSeparation, classe as classe_de, regles as regles_par_defaut
from .modeles import Palette, Parametres, Resultat


@dataclass
class Message:
    niveau: str            # "erreur" ou "avertissement"
    code: str
    message: str
    palette: int | None = None
    colis: list[str] | None = None

    def vers_dict(self) -> dict:
        return asdict(self)


def verifier_palette(pal: Palette, params: Parametres, regles: ReglesSeparation) -> list[Message]:
    msgs: list[Message] = []
    L, W, H = pal.type.largeur, pal.type.longueur, pal.type.hauteur_max
    jeu = params.jeu_contact
    n = pal.numero
    pls = pal.placements

    if pal.masse > pal.type.masse_max + 1e-6:
        msgs.append(Message("erreur", "masse", f"Palette {n} : masse nette {pal.masse:g} kg > maximum "
                            f"{pal.type.masse_max:g} kg.", n))
    for p in pls:
        c = p.colis
        # Orientation autorisée
        if not any(abs(p.dx - o[0]) < 1e-6 and abs(p.dy - o[1]) < 1e-6 and abs(p.dz - o[2]) < 1e-6
                   for o in orientations(c)):
            msgs.append(Message("erreur", "orientation", f"Colis {c.numero} : orientation non autorisée "
                                f"(colis non gerbable : la hauteur saisie doit rester verticale).", n, [c.numero]))
        # Dans le volume
        if p.x < -jeu or p.y < -jeu or p.z < -jeu or p.x2 > L + jeu or p.y2 > W + jeu or p.z2 > H + jeu:
            msgs.append(Message("erreur", "volume", f"Colis {c.numero} dépasse du volume de la palette {n}.",
                                n, [c.numero]))
        # Support
        ts = taux_support(p, pls, jeu)
        if ts < params.support_minimal - 1e-6:
            msgs.append(Message("erreur", "support", f"Colis {c.numero} : seulement {ts:.0%} de sa base est "
                                f"soutenue (minimum {params.support_minimal:.0%}).", n, [c.numero]))
        # Charge admissible des porteurs : lourd sur léger (si demandé), fragile
        for q, _ in supports(p, pls):
            if c.masse > params.plafond_relatif(q.colis.masse) + 1e-6:
                msgs.append(Message("erreur", "lourd_sur_leger", f"Colis {c.numero} ({c.masse:g} kg) est posé "
                                    f"sur le colis {q.colis.numero} plus léger ({q.colis.masse:g} kg).",
                                    n, [c.numero, q.colis.numero]))
            if q.colis.fragile:
                msgs.append(Message("erreur", "fragile", f"Colis {c.numero} est posé sur le colis fragile "
                                    f"{q.colis.numero}.", n, [c.numero, q.colis.numero]))
        # Colis à étiquette (classes IATA, armes A, pièces de sécurité B) : visible depuis un côté (règle du notebook
        # sur l'axe des côtés).
        if classe_de(c.classe).visible:
            axe = pal.type.axe_cotes
            visibles = cotes_visibles(p, pls, axe)
            if not visibles:
                msgs.append(Message("erreur", "iata_acces", f"Colis {c.numero} (étiquette {c.classe}) est masqué des "
                                    "deux côtés par d'autres colis : étiquette non visible.", n, [c.numero]))
        # Colis isolé : aucun contact avec les autres colis (le projet l'interdit)
        if len(pls) > 1 and not any(en_contact(p, q, jeu) for q in pls if q is not p):
            msgs.append(Message("avertissement", "isole", f"Colis {c.numero} isolé : il ne touche aucun autre colis "
                                f"de la palette {n}.", n, [c.numero]))
        # Fragile au sommet (sangles)
        if c.fragile and abs(p.z2 - pal.hauteur) <= jeu and len(pls) > 1:
            msgs.append(Message("avertissement", "fragile_sommet", f"Colis fragile {c.numero} au sommet de la "
                                "palette : risque d'écrasement par les sangles / le filet.", n, [c.numero]))
    # Munitions : chargées en dernier, au sol ou sur des munitions, rien d'autre au-dessus, accessibles par un côté
    if any(p.colis.munition for p in pls):
        for i, motif in fautes_munitions([(p.x, p.y, p.z, p.x2, p.y2, p.z2, p.colis.munition) for p in pls], 1e-3):
            c = pls[i].colis
            texte = ("repose sur un colis qui n'est pas une munition" if motif == "appui"
                     else "a au-dessus d'elle un colis qui n'est pas une munition")
            msgs.append(Message("erreur", "munition", f"Munition {c.numero} {texte} : sa colonne doit rester libre pour "
                                "les munitions, chargées en dernier.", n, [c.numero]))
        for p in pls:
            if p.colis.munition and not cotes_visibles(p, pls, pal.type.axe_cotes):
                msgs.append(Message("erreur", "munition", f"Munition {p.colis.numero} masquée des deux côtés : elle doit "
                                    "rester accessible par un côté de la palette.", n, [p.colis.numero]))
    # TRIPAL : rien d'autre que l'objet qui l'exige
    if pal.type.code == "TRIPAL" and len(pls) > 1:
        msgs.append(Message("erreur", "tripal", f"Palette {n} (TRIPAL) : {len(pls)} colis, alors qu'une TRIPAL ne porte que "
                            "l'objet qui l'exige.", n, [p.colis.numero for p in pls]))
    # Destination : une seule par palette (CDP_9, si le regroupement par destination est activé). Un colis sans
    # destination (ajouté sans recalcul) ne compte pas.
    destinations = sorted({p.colis.destination for p in pls if p.colis.destination})
    if params.regrouper_par_destination and len(destinations) > 1:
        msgs.append(Message("erreur", "destination", f"Palette {n} : plusieurs destinations "
                            f"({', '.join(destinations)}) sur une même palette.", n))
    # Chevauchements
    for p, q in combinations(pls, 2):
        if se_chevauchent(p, q):
            msgs.append(Message("erreur", "chevauchement", f"Les colis {p.colis.numero} et {q.colis.numero} "
                                f"se chevauchent.", n, [p.colis.numero, q.colis.numero]))
    # Séparation IATA / armement
    notes: dict[str, list[str]] = {}
    for p, q in combinations(pls, 2):
        motif = regles.motif_incompatibilite(p.colis.classe, q.colis.classe)
        if motif:
            msgs.append(Message("erreur", "iata", f"Colis {p.colis.numero} et {q.colis.numero} : {motif}",
                                n, [p.colis.numero, q.colis.numero]))
        else:
            avert = regles.avertissement(p.colis.classe, q.colis.classe)
            if avert:
                liste = notes.setdefault(avert, [])
                for num in (p.colis.numero, q.colis.numero):
                    if num not in liste:
                        liste.append(num)
    for avert, numeros in notes.items():
        msgs.append(Message("avertissement", "iata_note", f"Palette {n}, colis {', '.join(numeros)} : {avert}",
                            n, numeros))
    # Gabarit de la palette 8 (rampe) : vide à l'avant, puis zone basse de hauteur limitée
    for numero in pal.emplacements:
        g = params.gabarit(numero)
        if not g:
            continue
        for p in pls:
            if p.y < g["vide"] - jeu:
                msgs.append(Message("erreur", "gabarit", f"Colis {p.colis.numero} : posé dans les {g['vide']:g} premiers cm "
                                    f"à l'avant de la palette {n} (emplacement {numero}), qui doivent rester vides.", n,
                                    [p.colis.numero]))
            elif p.y < g["vide"] + g["zone_basse"] - jeu and p.z2 > g["hauteur"] + jeu:
                msgs.append(Message("erreur", "gabarit", f"Colis {p.colis.numero} : sommet à {p.z2:g} cm, au-dessus de la limite "
                                    f"de {g['hauteur']:g} cm entre {g['vide']:g} et {g['vide'] + g['zone_basse']:g} cm de "
                                    f"l'avant de la palette {n} (emplacement {numero}).", n, [p.colis.numero]))
    # Répartition du poids sur la surface (préférence)
    if pls and pal.taux_occupation_sol() < 0.5 and pal.hauteur > 0 and len(pls) > 2:
        msgs.append(Message("avertissement", "surface", f"Palette {n} : seulement {pal.taux_occupation_sol():.0%} "
                            "de la surface est utilisée au sol ; le poids est peu réparti.", n))
    return msgs


def _verifier_dat(resultat: Resultat, params: Parametres, regles: ReglesSeparation) -> list[Message]:
    """Regroupement par DAT (notebook CDP_9) : préférence, signalée quand un groupe est réparti sur plusieurs palettes."""
    if not params.regrouper_par_dat:
        return []
    placements = [(pal.numero, pl.colis) for pal in resultat.palettes for pl in pal.placements]
    cles = dat_partition([c for _, c in placements], regles, True, params.regrouper_par_destination,
                         params.regrouper_par_priorite)
    destinations: dict[tuple, dict[int, list[str]]] = {}
    for numero, c in placements:
        cle = cles[id(c)]
        if cle[0] == "DAT":
            destinations.setdefault(cle, {}).setdefault(numero, []).append(c.numero)
    msgs = []
    for cle, par_palette in destinations.items():
        if len(par_palette) > 1:
            colis = [numero for liste in par_palette.values() for numero in liste]
            msgs.append(Message("avertissement", "dat_reparti",
                                f"DAT {cle[1]} : réparti sur les palettes {', '.join(map(str, sorted(par_palette)))}. Le "
                                "regroupement par DAT est une préférence (CDP_9) : le nombre de palettes et la priorité "
                                "passent avant.", None, colis))
    return msgs


def verifier(resultat: Resultat, regles: ReglesSeparation | None = None) -> list[Message]:
    regles = regles or regles_par_defaut()
    params = resultat.parametres
    msgs: list[Message] = []
    for pal in resultat.palettes:
        msgs.extend(verifier_palette(pal, params, regles))
    for c, motif in resultat.non_places:
        msgs.append(Message("erreur", "non_place", f"Colis {c.numero} non palettisé : {motif}.", None, [c.numero]))
    msgs.extend(_verifier_dat(resultat, params, regles))

    # Contraintes de l'avion
    bilan = avion.bilan(resultat)
    if bilan["positions_utilisees"] > bilan["positions_disponibles"]:
        msgs.append(Message("erreur", "positions", f"{bilan['positions_utilisees']} emplacements nécessaires pour "
                            f"{bilan['positions_disponibles']} libres (passagers : {params.passagers}, emplacements "
                            f"déclarés indisponibles : {len(params.emplacements_marques())})."))
    elif any(p.emplacements for p in resultat.palettes):
        # Emplacements attribués, mais pas à toutes les palettes : le moteur de relais n'utilise pas l'emplacement du
        # gabarit (palette 8) alors que le compte d'emplacements libres le suppose utilisable.
        for pal in resultat.palettes:
            if len(pal.emplacements) < pal.type.positions:
                libres = [n for n in params.emplacements_libres() if not any(n in q.emplacements for q in resultat.palettes)]
                gabarit = [n for n in libres if params.gabarit(n)]
                if gabarit:
                    msgs.append(Message("erreur", "positions", f"Palette {pal.numero} sans emplacement attribué : l'emplacement "
                                        f"{gabarit[0]} reste libre, mais le calcul n'a pas pu y répartir le chargement en "
                                        "respectant le gabarit de la palette 8 (le moteur de relais ne l'applique pas du tout). "
                                        "Retirez des colis, ou décochez le gabarit si la consigne ne s'applique pas.", pal.numero))
                else:
                    msgs.append(Message("erreur", "positions", f"Palette {pal.numero} sans emplacement attribué.", pal.numero))
    # Palettes contenant des classes à séparer entre elles dans l'avion (information mécanicien navigant)
    for a, b in combinations(resultat.palettes, 2):
        paires = [f"{ca} / {cb}" for ca in sorted(a.classes) for cb in sorted(b.classes)
                  if regles.motif_incompatibilite(ca, cb)]
        if paires:
            msgs.append(Message("avertissement", "avion_separation",
                                f"Palettes {a.numero} et {b.numero} : à ne pas charger côte à côte dans l'avion "
                                f"(étiquettes {', '.join(paires)}).", None))
    # Dédoublonnage
    vus, uniques = set(), []
    for m in msgs:
        cle = (m.niveau, m.code, m.message)
        if cle not in vus:
            vus.add(cle)
            uniques.append(m)
    uniques.sort(key=lambda m: (0 if m.niveau == "erreur" else 1, m.palette or 0))
    return uniques
