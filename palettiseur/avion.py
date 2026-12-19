"""Configuration de l'A400M : emplacements de palettes et passagers.

Table « Version A400M » (versions cargo & pax) affichée à l'ETAA :
54 passagers et 9 palettes, 64 et 7, 74 et 6, 84 et 5, 94 et 4, 104 et 3,
116 et 2. Au-delà de 54 passagers (sièges latéraux), des bancs centraux
remplacent des emplacements de palettes.
"""

from __future__ import annotations

from .modeles import Parametres, Resultat

VERSIONS = [
    (54, 9), (64, 7), (74, 6), (84, 5), (94, 4), (104, 3), (116, 2),
]


def limite_passagers(passagers: int, total: int = 9) -> int:
    """Nombre maximal d'emplacements de palettes avec ce nombre de passagers (table des versions de l'A400M)."""
    for pax_max, palettes in VERSIONS:
        if passagers <= pax_max:
            return min(total, palettes)
    return 0


def positions_disponibles(passagers: int, params: Parametres | None = None) -> int:
    """Nombre d'emplacements de palettes utilisables : ni déclarés indisponibles, ni pris par les sièges."""
    if params is None:
        return limite_passagers(passagers)
    return len(params.emplacements_libres())


def attribuer_emplacements(palettes: list, params: Parametres, sans_gabarit: bool = False) -> None:
    """Affecte aux palettes qui n'ont pas encore d'emplacement les emplacements libres de leur zone, dans l'ordre
    (soute d'abord, de l'avant vers l'arrière). Le moteur du notebook donne déjà à chaque palette l'emplacement dont il
    a utilisé les caractéristiques. Une palette en trop (plus de palettes que d'emplacements libres) n'en a pas.
    ``sans_gabarit`` : le moteur de relais, qui ne respecte pas le gabarit de la palette 8, n'utilise pas cet emplacement."""
    pris = {n for pal in palettes for n in pal.emplacements}
    libres = {zone: [n for n in (params.emplacements_libres_sans_gabarit(zone) if sans_gabarit else params.emplacements_libres(zone))
                     if n not in pris] for zone in ("soute", "rampe")}
    for pal in palettes:
        if pal.emplacements:
            continue
        if pal.type.positions == 1:
            # Premier emplacement libre de sa zone où son chargement tient : avec des palettes aux caractéristiques
            # propres, un emplacement plus faible (charge, hauteur, emprise) est laissé à une palette qui y tient.
            n = next((n for n in libres[pal.zone] if _tient_sur(pal, n, params)), None)
            if n is not None:
                libres[pal.zone].remove(n)
                _poser(pal, n, params)
            continue
        for _ in range(pal.type.positions):
            if libres[pal.zone]:
                pal.emplacements.append(libres[pal.zone].pop(0))
    # Une palette restée sans emplacement (le moteur ne connaît pas les emplacements de la rampe comme des palettes à part
    # entière) prend un emplacement libre de l'autre zone, gabarit compris, si son chargement y tient.
    occupes = {n for pal in palettes for n in pal.emplacements}
    autres = [n for n in params.emplacements_libres() if n not in occupes]
    for pal in palettes:
        if pal.emplacements or pal.type.positions != 1:
            continue
        for n in autres:
            if _tient_sur(pal, n, params):
                autres.remove(n)
                _poser(pal, n, params)
                break
        else:
            # Aucun emplacement libre ne lui convient (celui de la palette 8, par exemple, à cause du gabarit) : elle prend
            # la place d'une autre palette, qui passe sur l'emplacement libre où elle tient.
            for autre in palettes:
                if autre is pal or len(autre.emplacements) != 1 or autre.type.positions != 1 or not _tient_sur(pal, autre.emplacements[0], params):
                    continue
                libre = next((n for n in autres if _tient_sur(autre, n, params)), None)
                if libre is not None:
                    autres.remove(libre)
                    _poser(pal, autre.emplacements[0], params)
                    _poser(autre, libre, params)
                    break


def _poser(pal, numero: int, params: Parametres) -> None:
    """Place la palette sur l'emplacement et prend ses caractéristiques et sa zone."""
    pal.emplacements = [numero]
    pal.type, pal.zone = params.type_emplacement(numero), params.zone_emplacement(numero)


def violations_gabarit(placements: list, gabarit: dict, jeu: float = 1e-6) -> list:
    """Placements qui ne respectent pas le gabarit d'un emplacement : ``(placement, "vide" ou "hauteur")``. Les
    coordonnées sont celles de l'application : y = 0 est l'avant de la palette."""
    fautes = []
    for p in placements:
        if p.y < gabarit["vide"] - jeu:
            fautes.append((p, "vide"))
        elif p.y < gabarit["vide"] + gabarit["zone_basse"] - jeu and p.z2 > gabarit["hauteur"] + jeu:
            fautes.append((p, "hauteur"))
    return fautes


def _tient_sur(pal, numero: int, params: Parametres, jeu: float = 1e-6) -> bool:
    """Le chargement de la palette respecte la charge, la hauteur, l'emprise et le gabarit de l'emplacement."""
    t = params.type_emplacement(numero)
    if pal.masse > t.masse_max + jeu or pal.hauteur > t.hauteur_max + jeu:
        return False
    if any(p.x2 > t.largeur + jeu or p.y2 > t.longueur + jeu for p in pal.placements):
        return False
    g = params.gabarit(numero)
    return not (g and violations_gabarit(pal.placements, g))


def plan_soute(params: Parametres, palettes: list | None = None) -> list[dict]:
    """Les emplacements de l'avion avec leur état : ``libre`` (utilisable), ``indisponible`` (déclaré à la main),
    ``passagers`` (pris par les sièges) et, après un calcul, la palette qui l'occupe. ``modifie`` : l'emplacement a ses
    propres caractéristiques (palettes non identiques)."""
    marques, sieges = params.emplacements_marques(), set(params.emplacements_passagers())
    occupe = {n: pal for pal in (palettes or []) for n in pal.emplacements}
    plan = []
    for n in params.numeros_emplacements():
        t = params.type_emplacement(n)
        etat = "indisponible" if n in marques else "passagers" if n in sieges else "libre"
        pal = occupe.get(n)
        plan.append({"numero": n, "zone": params.zone_emplacement(n), "etat": etat, "masse_max": t.masse_max,
                     "largeur": t.largeur, "longueur": t.longueur, "hauteur_max": t.hauteur_max,
                     "modifie": params.modifications_emplacement(n) is not None, "gabarit": params.gabarit(n) is not None,
                     "palette": pal.numero if pal else None, "masse": round(pal.masse, 1) if pal else None})
    return plan


def bilan(resultat: Resultat) -> dict:
    params = resultat.parametres
    palettes = resultat.palettes
    masse_fret = sum(p.masse for p in palettes)
    masse_pax = params.passagers * (params.masse_passager + params.masse_bagages)
    return {
        "passagers": params.passagers,
        "positions_disponibles": positions_disponibles(params.passagers, params),
        "plan_soute": plan_soute(params, palettes),
        "positions_utilisees": resultat.positions_utilisees,
        "nombre_palettes": len(palettes),
        "palettes_soute": sum(1 for p in palettes if p.zone == "soute"),
        "palettes_rampe": sum(1 for p in palettes if p.zone == "rampe"),
        "masse_fret": round(masse_fret, 1),
        "masse_passagers": round(masse_pax, 1),
        "colis_places": sum(len(p.placements) for p in palettes),
        "colis_non_places": len(resultat.non_places),
        "somme_hauteurs": round(resultat.somme_hauteurs, 1),
        "hauteur_globale": round(max((p.hauteur for p in palettes), default=0.0), 1),
    }
