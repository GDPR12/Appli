"""Plusieurs avions : estimation du nombre d'avions, répartition du fret par priorité, ajout de colis sans recalcul.

La méthode du notebook CDP_9 confectionne les palettes d'un avion. Quand une cargo list ne tient pas dans un seul
avion, l'application :

1. **estime** le nombre d'avions par un calcul sommaire (une dizaine de secondes) : le volume total, les destinations
   (une seule par palette) et une construction rapide des palettes par le moteur de l'application ;
2. **répartit** le fret entre les avions par priorité : AOG (1), puis immédiat (2), urgent (3) et routine (4). Pour
   chaque avion sauf le dernier, une construction rapide dans l'ordre des priorités désigne les colis qui remplissent
   ses emplacements libres ; un DAT ou une destination peut ainsi être coupé entre deux avions, la priorité passant
   avant ;
3. **confectionne** les palettes de chaque avion avec la méthode du notebook (budget ``temps_limite`` par avion). Les
   palettes qui n'ont pas trouvé d'emplacement passent à l'avion suivant ; après le dernier, elles forment
   l'**excédent**, pour lequel l'interface propose un avion de plus.

Les colis ajoutés après un calcul se placent là où ils tiennent, sans refaire le calcul : d'abord sur les palettes
existantes (avion 1 d'abord), puis sur une nouvelle palette d'un emplacement libre ; s'il faut un avion de plus,
l'interface propose de relancer l'optimisation. Un colis sans destination peut rejoindre une palette de n'importe
quelle destination. Parmi les palettes existantes d'un avion, on préfère, comme le notebook, celles qui portent déjà sa
priorité puis son DAT, puis la position qui monte le moins la palette.

Ils peuvent aussi être placés **en optimisant** sans toucher aux palettes déjà calculées : la méthode du notebook
confectionne pour eux de nouvelles palettes sur les emplacements restés libres (``placer_en_optimisant``).
"""

from __future__ import annotations

import math
import random
from dataclasses import replace

from .geometrie import orientations
from .iata import ReglesSeparation, regles as regles_par_defaut
from .modeles import Colis, Palette, Parametres, Placement, Resultat
from .optimisation import (TOL, _Boite, _Chargement, _Compteur, _candidats, _classes_compatibles, _construire,
                           _placement_heuristique, _position_valide, _preparer, _tripal_occupee,
                           _type_requis, optimiser, strategies_deterministes)

# Réglages propres à chaque avion (pop-up des avions) ; les autres paramètres sont communs à tous les avions.
CHAMPS_AVION = ("passagers", "masse_passager", "masse_bagages", "emplacements_indisponibles", "gabarit_actif",
                "gabarit_vide", "gabarit_zone_basse", "gabarit_hauteur", "masse_max_soute", "masse_max_rampe",
                "hauteur_max", "hauteur_max_rampe", "positions_soute", "positions_rampe", "palettes_identiques",
                "emplacements_modifies")
DUREE_ESTIMATION = 10.0          # s : calcul sommaire du nombre d'avions
REMPLISSAGE_ESTIME = 0.85        # part du volume d'une palette qu'on peut espérer remplir (borne de l'estimation)
MOTIF_EXCEDENT = "excédent : aucun emplacement libre dans les avions prévus (un avion de plus est nécessaire)"


def reglages_avion(params: Parametres) -> dict:
    """Réglages d'avion par défaut, tirés des paramètres courants."""
    d = params.vers_dict()
    return {k: d[k] for k in CHAMPS_AVION}


def parametres_avion(params: Parametres, reglages: dict | None) -> Parametres:
    """Paramètres d'un avion : les paramètres communs, avec ses réglages propres."""
    d = params.vers_dict()
    d.update({k: v for k, v in (reglages or {}).items() if k in CHAMPS_AVION})
    p = Parametres.depuis_dict(d)
    p.moteur = params.moteur
    return p


# --------------------------------------------------------------------------------------------- estimation

def estimer(colis: list[Colis], params: Parametres, regles: ReglesSeparation | None = None,
            duree: float = DUREE_ESTIMATION) -> dict:
    """Nombre d'avions estimé : construction rapide des palettes (moteur de l'application, ``duree`` s au plus) et
    borne par le volume de chaque destination. Les avions ont les réglages de ``params``."""
    regles = regles or regles_par_defaut()
    a_placer, non_places = _preparer(colis, params)
    emplacements = max(1, len(params.emplacements_libres()))
    t = params.types_palettes()[0]
    volume_palette = t.largeur * t.longueur * t.hauteur_max
    par_destination: dict[str, float] = {}
    for c, _ in a_placer:
        cle = c.destination if params.regrouper_par_destination else ""
        par_destination[cle] = par_destination.get(cle, 0.0) + c.volume
    borne_volume = sum(math.ceil(v / (REMPLISSAGE_ESTIME * volume_palette)) for v in par_destination.values())
    positions = 0
    if a_placer:
        sans_avion = replace(params, emplacements_indisponibles=[])
        chs, echecs, _ = _placement_heuristique(a_placer, sans_avion, regles, duree, random.Random(0))
        positions = sum(ch.type.positions for ch in chs)
    necessaires = max(positions, borne_volume)
    avions = max(1, math.ceil(necessaires / emplacements))
    destinations = sorted({c.destination for c, _ in a_placer})
    return {
        "avions": avions, "positions": positions, "borne_volume": borne_volume, "emplacements_par_avion": emplacements,
        "volume_m3": round(sum(c.volume for c, _ in a_placer) / 1e6, 2),
        "masse": round(sum(c.masse for c, _ in a_placer), 1), "colis": len(a_placer),
        "destinations": destinations, "non_palettisables": len(non_places),
        "texte": (f"{len(a_placer)} colis, {sum(c.volume for c, _ in a_placer) / 1e6:.1f} m³, "
                  f"{len(destinations)} destination(s) : environ {necessaires} emplacement(s) de palette pour "
                  f"{emplacements} libre(s) par avion, soit {avions} avion(s). Estimation sommaire : le calcul "
                  "complet peut en demander moins."),
    }


# --------------------------------------------------------------------------------------------- répartition

def _ordre_priorites(colis: list[Colis], params: Parametres) -> list[Colis]:
    """Priorité d'abord (AOG en premier), puis destination et DAT pour garder les groupes ensemble."""
    return sorted(colis, key=lambda c: (c.priorite, c.destination if params.regrouper_par_destination else "", c.dat))


def selection_avion(restants: list[Colis], params: Parametres, regles: ReglesSeparation) -> tuple[list, list]:
    """Colis qui remplissent les emplacements libres d'un avion, dans l'ordre des priorités : construction rapide
    (première stratégie du moteur de l'application, colis pris par priorité), palettes retenues dans leur ordre
    d'ouverture tant qu'il reste des emplacements. Retourne ``(selection, reste)``."""
    a_placer, _ = _preparer(restants, params)
    if not a_placer:
        return [], list(restants)
    rang = {id(c): i for i, c in enumerate(_ordre_priorites([c for c, _ in a_placer], params))}
    ordre = sorted(a_placer, key=lambda item: (rang[id(item[0])], -item[1].positions, -item[0].volume))
    chs, _ = _construire(ordre, params, regles, strategies_deterministes()[0], _Compteur())
    libres, pris, gardes = len(params.emplacements_libres()), 0, set()
    for ch in chs:
        if pris + ch.type.positions > libres:
            break
        pris += ch.type.positions
        gardes.update(id(b.colis) for b in ch.boites)
    # La priorité passe avant le remplissage : si un colis d'une priorité reste à terre, aucun colis moins prioritaire
    # ne part dans cet avion (il comblait seulement un vide de palette).
    laisses = [c for c, _ in a_placer if id(c) not in gardes]
    if laisses:
        seuil = min(c.priorite for c in laisses)
        priorite = {id(c): c.priorite for c, _ in a_placer}
        gardes = {i for i in gardes if priorite[i] <= seuil}
    return [c for c in restants if id(c) in gardes], [c for c in restants if id(c) not in gardes]


def _sans_emplacement(palette: Palette) -> bool:
    return len(palette.emplacements) < palette.type.positions


def reattribuer_par_priorite(palettes: list[Palette], params: Parametres) -> None:
    """Quand des palettes simples restent sans emplacement, les emplacements vont d'abord aux palettes les plus
    prioritaires (priorité la plus urgente qu'elles portent, puis priorité moyenne), si leur chargement y tient
    (charge, dimensions, gabarit de la palette 8). Les palettes restées sans emplacement sont les moins prioritaires."""
    from .avion import _tient_sur
    simples = [pal for pal in palettes if pal.type.positions == 1 and pal.placements]
    if not any(not pal.emplacements for pal in simples):
        return
    libres = sorted({n for pal in simples for n in pal.emplacements})
    def cle(pal):
        priorites = [q.colis.priorite for q in pal.placements]
        return (min(priorites), sum(priorites) / len(priorites))
    ancien = {id(pal): list(pal.emplacements) for pal in simples}
    for pal in simples:
        pal.emplacements = []
    for pal in sorted(simples, key=cle):
        # l'emplacement qu'elle avait d'abord, sinon le premier où elle tient
        candidats = [n for n in ancien[id(pal)] if n in libres] + libres
        n = next((n for n in candidats if _tient_sur(pal, n, params)), None)
        if n is not None:
            libres.remove(n)
            pal.emplacements = [n]
            pal.type, pal.zone = params.type_emplacement(n), params.zone_emplacement(n)


def optimiser_flotte(colis: list[Colis], params: Parametres, avions: list[dict] | None = None,
                     regles: ReglesSeparation | None = None, progression=None) -> dict:
    """Répartit le fret entre les avions par priorité et confectionne les palettes de chacun (méthode du notebook).

    ``avions`` : réglages propres de chaque avion (voir ``CHAMPS_AVION``), un avion par défaut. Retourne
    ``{"avions": [{"nom", "reglages", "resultat"}], "excedent": [colis], "journal": [texte]}`` ; l'excédent rassemble
    les colis des palettes restées sans emplacement après le dernier avion."""
    regles = regles or regles_par_defaut()
    avions = avions or [{}]
    restants = _ordre_priorites(list(colis), params)
    sortie, journal = [], []
    for k, reglages in enumerate(avions):
        if k > 0 and not restants:
            texte = (f"{len(avions) - k} avion(s) prévu(s) en plus n'ont pas servi : tout le fret tient dans "
                     f"{k} avion(s).")
            sortie[0]["resultat"].journal.append({"phase": 5, "titre": "Répartition entre les avions", "duree": 0.0,
                                                   "texte": texte, "ignoree": False})
            journal.append(texte)
            break
        p = parametres_avion(params, reglages)
        dernier = k == len(avions) - 1
        lot, restants = (restants, []) if dernier else selection_avion(restants, p, regles)
        suivi = None
        if progression is not None:
            def suivi(phase, budget=None, k=k):
                progression(phase, budget, k + 1, len(avions))
        resultat = optimiser(lot, p, regles, progression=suivi)
        reattribuer_par_priorite(resultat.palettes, p)
        reportes = [pal for pal in resultat.palettes if _sans_emplacement(pal)]
        if reportes:
            for pal in reportes:
                resultat.palettes.remove(pal)
            for i, pal in enumerate(resultat.palettes, start=1):
                pal.numero = i
            colis_reportes = [pl.colis for pal in reportes for pl in pal.placements]
            restants = _ordre_priorites(colis_reportes + restants, params)
            if dernier:   # affichés comme non placés tant qu'aucun avion de plus ne les prend
                resultat.non_places.extend((c, MOTIF_EXCEDENT) for c in colis_reportes)
            texte = (f"{len(colis_reportes)} colis de {len(reportes)} palette(s) sans emplacement : "
                     + ("excédent, un avion de plus est nécessaire." if dernier else "reportés sur l'avion suivant."))
            resultat.journal.append({"phase": 5, "titre": "Répartition entre les avions", "duree": 0.0, "texte": texte,
                                     "ignoree": False})
            journal.append(f"Avion {k + 1} : {texte}")
        sortie.append({"nom": reglages.get("nom") or f"Avion {k + 1}", "reglages": reglages_avion(p),
                       "resultat": resultat})
    return {"avions": sortie, "excedent": restants, "journal": journal}


# --------------------------------------------------------------------------------------------- ajout sans recalcul

def _type_palette(code: str, emplacements: list[int], params: Parametres):
    if code == "10K" and emplacements:
        return params.type_emplacement(emplacements[0])
    return next((t for t in params.types_palettes() if t.code == code), params.types_palettes()[0])


def palettes_depuis_dicts(palettes: list[dict], params: Parametres) -> list[Palette]:
    """Palettes d'un résultat renvoyé à l'interface, reconstruites pour être modifiées."""
    res = []
    for d in palettes:
        emplacements = [int(n) for n in d.get("emplacements") or []]
        t = _type_palette(d.get("type", "10K"), emplacements, params)
        pal = Palette(int(d.get("numero", len(res) + 1)), t, [], d.get("zone", "soute"), emplacements)
        for q in d.get("placements", []):
            pal.placements.append(Placement(Colis.depuis_dict(q["colis"]), float(q["x"]), float(q["y"]), float(q["z"]),
                                            float(q["dx"]), float(q["dy"]), float(q["dz"]), int(q.get("orientation", 0))))
        res.append(pal)
    return res


def _destinations_compatibles(ch: _Chargement, colis: Colis, params: Parametres) -> bool:
    """Une seule destination par palette (si le regroupement par destination est activé). Pour un ajout sans recalcul,
    une destination non renseignée ne compte pas : un colis sans destination rejoint n'importe quelle palette."""
    if not params.regrouper_par_destination:
        return True
    return len({b.colis.destination for b in ch.boites if b.colis.destination} | ({colis.destination} - {""})) <= 1


def _position_libre(ch: _Chargement, colis: Colis, params: Parametres, regles: ReglesSeparation,
                    gabarit: dict | None):
    """Position la plus basse, puis la plus proche du centre, où le colis respecte toutes les règles (gabarit de la
    palette 8 compris) ; ``None`` sinon."""
    t = ch.type
    if ch.masse + colis.masse > t.masse_max + TOL or not _classes_compatibles(ch, colis, regles) \
            or _tripal_occupee(ch) or not _destinations_compatibles(ch, colis, params):
        return None
    meilleur = None
    for oi, (dx, dy, dz) in enumerate(orientations(colis)):
        if dx > t.largeur + TOL or dy > t.longueur + TOL or dz > t.hauteur_max + TOL:
            continue
        for x, y, z in _candidats(ch.boites, t.largeur, t.longueur, dx, dy):
            if gabarit and (y < gabarit["vide"] - TOL or
                            (y < gabarit["vide"] + gabarit["zone_basse"] - TOL and z + dz > gabarit["hauteur"] + TOL)):
                continue
            if _position_valide(ch, colis, x, y, z, dx, dy, dz, params):
                cle = (round(z, 4), abs(x + dx / 2 - t.largeur / 2) + abs(y + dy / 2 - t.longueur / 2))
                if meilleur is None or cle < meilleur[0]:
                    meilleur = (cle, _Boite(colis, x, y, z, dx, dy, dz, oi))
    return meilleur[1] if meilleur else None


class _Avion:
    """Un avion d'un résultat, avec ses palettes sous la forme utilisée par les moteurs."""

    def __init__(self, params: Parametres, palettes: list[Palette]) -> None:
        self.params = params
        self.palettes = palettes
        self.chargements = []
        for pal in palettes:
            ch = _Chargement(pal.type, pal.zone, [_Boite(q.colis, q.x, q.y, q.z, q.dx, q.dy, q.dz, q.orientation)
                                                  for q in pal.placements], pal.emplacements[0] if pal.emplacements else 0)
            self.chargements.append((ch, pal))

    def gabarit(self, pal: Palette) -> dict | None:
        return next((g for g in (self.params.gabarit(n) for n in pal.emplacements) if g), None)

    def libres(self) -> list[int]:
        pris = {n for pal in self.palettes for n in pal.emplacements}
        return [n for n in self.params.emplacements_libres() if n not in pris]

    def ajouter_sur_existante(self, colis: Colis, regles: ReglesSeparation) -> Palette | None:
        """Meilleure palette existante (avec emplacement) où le colis tient : d'abord celles qui portent déjà sa priorité
        puis son DAT (si ces regroupements sont activés, comme dans le notebook), puis la moins haute après l'ajout, puis
        la position la plus basse et la plus centrée."""
        p = self.params
        meilleur = None
        for ch, pal in self.chargements:
            if not pal.emplacements:
                continue                                    # palette d'excédent : pas tant qu'il reste de la place
            boite = _position_libre(ch, colis, p, regles, self.gabarit(pal))
            if boite is None:
                continue
            priorite_absente = p.regrouper_par_priorite and colis.priorite not in {b.colis.priorite for b in ch.boites}
            dat_absent = p.regrouper_par_dat and bool(colis.dat) and colis.dat not in {b.colis.dat for b in ch.boites}
            hauteur = max([b.z2 for b in ch.boites] + [boite.z2])
            centre = abs(boite.x1 + boite.dx / 2 - ch.type.largeur / 2) + abs(boite.y1 + boite.dy / 2 - ch.type.longueur / 2)
            cle = (priorite_absente, dat_absent, round(hauteur, 4), round(boite.z1, 4), centre)
            if meilleur is None or cle < meilleur[0]:
                meilleur = (cle, ch, pal, boite)
        if meilleur is None:
            return None
        _, ch, pal, boite = meilleur
        ch.boites.append(boite)
        pal.placements.append(Placement(colis, boite.x1, boite.y1, boite.z1, boite.dx, boite.dy, boite.dz,
                                        boite.orientation))
        return pal

    def destination_presente(self, colis: Colis) -> bool:
        """Une palette existante (avec emplacement) peut-elle recevoir la destination du colis ?"""
        return any(_destinations_compatibles(ch, colis, self.params) for ch, pal in self.chargements if pal.emplacements)

    def ouvrir(self, colis: Colis, regles: ReglesSeparation, sans_emplacement: bool = False) -> Palette | None:
        """Nouvelle palette sur un emplacement libre (ou sans emplacement : excédent) avec le colis."""
        p = self.params
        requis = _type_requis(colis, p.types_palettes())
        if requis is None:
            return None
        libres = self.libres()
        if sans_emplacement:
            choix = [(requis, "soute", [])]
        elif requis.positions > 1:
            soute = [n for n in libres if p.zone_emplacement(n) == "soute"]
            choix = [(requis, "soute", soute[:requis.positions])] if len(soute) >= requis.positions else []
        else:
            choix = [(p.type_emplacement(n), p.zone_emplacement(n), [n]) for n in libres]
        for t, zone, emplacements in choix:
            pal = Palette(len(self.palettes) + 1, t, [], zone, emplacements)
            ch = _Chargement(t, zone, [], emplacements[0] if emplacements else 0)
            boite = _position_libre(ch, colis, p, regles, self.gabarit(pal))
            if boite is None:
                continue
            ch.boites.append(boite)
            pal.placements.append(Placement(colis, boite.x1, boite.y1, boite.z1, boite.dx, boite.dy, boite.dz,
                                            boite.orientation))
            self.palettes.append(pal)
            self.chargements.append((ch, pal))
            return pal
        return None


def ajouter_sans_recalcul(avions: list[tuple[Parametres, list[Palette]]], nouveaux: list[Colis],
                          regles: ReglesSeparation | None = None) -> dict:
    """Place les nouveaux colis sans refaire le calcul : sur une palette existante (avion 1 d'abord), sinon sur une
    nouvelle palette d'un emplacement libre, sinon sur une palette sans emplacement du dernier avion (il faut alors un
    avion de plus : ``nouvel_avion`` est vrai). Modifie les palettes en place ; retourne le bilan de l'ajout."""
    regles = regles or regles_par_defaut()
    flotte = [_Avion(p, palettes) for p, palettes in avions]
    bilan = {"places": [], "nouvelles_palettes": [], "excedent": [], "non_places": [], "motifs": {}}
    for colis in nouveaux:
        erreurs = colis.valider()
        if erreurs:
            bilan["non_places"].append((colis, "saisie invalide : " + ", ".join(erreurs)))
            continue
        if _type_requis(colis, flotte[0].params.types_palettes()) is None:
            bilan["non_places"].append((colis, "trop grand ou trop lourd pour une palette, même une TRIPAL : à charger "
                                               "en vrac"))
            continue
        fait = False
        for k, a in enumerate(flotte):
            pal = a.ajouter_sur_existante(colis, regles)
            if pal is not None:
                bilan["places"].append((colis, k, pal.numero))
                fait = True
                break
        if not fait:
            # Pourquoi aucune palette existante ne convient : expliqué à l'utilisateur.
            if not any(a.destination_presente(colis) for a in flotte):
                bilan["motifs"][colis.numero] = (f"aucune palette existante ne va à {colis.destination} "
                                                 "(une seule destination par palette)")
            else:
                bilan["motifs"][colis.numero] = ("pas de place sur les palettes existantes (hauteur, masse, appui, "
                                                 "séparation IATA ou munitions)")
            for k, a in enumerate(flotte):
                pal = a.ouvrir(colis, regles)
                if pal is not None:
                    bilan["nouvelles_palettes"].append((colis, k, pal.numero))
                    fait = True
                    break
        if not fait:
            dernier = flotte[-1]
            pal = next((q for ch, q in dernier.chargements if not q.emplacements and
                        _ajouter_excedent(ch, q, colis, dernier, regles)), None)
            if pal is None:
                pal = dernier.ouvrir(colis, regles, sans_emplacement=True)
            if pal is not None:
                bilan["excedent"].append((colis, len(flotte) - 1, pal.numero))
            else:
                bilan["non_places"].append((colis, "aucune position valide, même sur une palette vide"))
    bilan["nouvel_avion"] = bool(bilan["excedent"])
    return bilan


MOTIF_SANS_EMPLACEMENT = ("plus d'emplacement libre pour une nouvelle palette : refaites le calcul complet ou ajoutez "
                          "un avion")


def placer_en_optimisant(avions: list[tuple[Parametres, list[Palette]]], nouveaux: list[Colis],
                         regles: ReglesSeparation | None = None, progression=None) -> dict:
    """Place des colis sur de **nouvelles** palettes confectionnées par la méthode du notebook, sur les emplacements
    restés libres ; les palettes déjà calculées ne changent pas (ni colis ajouté, ni colis déplacé).

    Avion 1 d'abord : les emplacements des palettes existantes et les sièges des passagers sont réservés, la sélection
    par priorité désigne les colis qui remplissent les emplacements libres, le reste passe à l'avion suivant. Les
    palettes sans emplacement après le dernier avion restent non placées (``MOTIF_SANS_EMPLACEMENT``). Modifie les
    listes de palettes en place ; retourne ``{"nouvelles_palettes": [(colis, k, numero)], "non_places": [(colis,
    motif, k)], "duree": s, "palettes": {k: [numéros]}}``."""
    regles = regles or regles_par_defaut()
    bilan = {"nouvelles_palettes": [], "non_places": [], "duree": 0.0, "palettes": {}}
    if not avions:
        return bilan
    restants = _ordre_priorites(list(nouveaux), avions[0][0])
    for k, (params, palettes) in enumerate(avions):
        if not restants:
            break
        pris = {n for pal in palettes for n in pal.emplacements}
        if not [n for n in params.emplacements_libres() if n not in pris]:
            continue
        # Emplacements des palettes existantes et sièges réservés : seuls les emplacements libres restent.
        reserves = params.emplacements_marques() | pris | set(params.emplacements_passagers())
        p = replace(params, emplacements_indisponibles=sorted(reserves))
        dernier = k == len(avions) - 1
        lot, restants = (restants, []) if dernier else selection_avion(restants, p, regles)
        if not lot:
            continue
        suivi = None
        if progression is not None:
            def suivi(phase, budget=None, k=k):
                progression(phase, budget, k + 1, len(avions))
        resultat = optimiser(lot, p, regles, progression=suivi)
        bilan["duree"] += resultat.duree
        reattribuer_par_priorite(resultat.palettes, p)
        reportes = [pal for pal in resultat.palettes if _sans_emplacement(pal)]
        premier = max((pal.numero for pal in palettes), default=0) + 1
        gardees = [pal for pal in resultat.palettes if not _sans_emplacement(pal)]
        for i, pal in enumerate(gardees, start=premier):
            pal.numero = i
            bilan["nouvelles_palettes"].extend((pl.colis, k, pal.numero) for pl in pal.placements)
        palettes.extend(gardees)
        bilan["palettes"][k] = [pal.numero for pal in gardees]
        bilan["non_places"].extend((c, motif, k) for c, motif in resultat.non_places)
        restants = _ordre_priorites([pl.colis for pal in reportes for pl in pal.placements] + restants, params)
    bilan["non_places"].extend((c, MOTIF_SANS_EMPLACEMENT, len(avions) - 1) for c in restants)
    return bilan


def _ajouter_excedent(ch: _Chargement, pal: Palette, colis: Colis, avion: _Avion, regles: ReglesSeparation) -> bool:
    boite = _position_libre(ch, colis, avion.params, regles, None)
    if boite is None:
        return False
    ch.boites.append(boite)
    pal.placements.append(Placement(colis, boite.x1, boite.y1, boite.z1, boite.dx, boite.dy, boite.dz, boite.orientation))
    return True


def resultat_avion(params: Parametres, palettes: list[Palette], non_places=None, **autres) -> Resultat:
    return Resultat(palettes, non_places or [], params, **autres)
