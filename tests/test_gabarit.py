"""Gabarit de la palette 8 (premier emplacement de la rampe), d'après le croquis du projet : 32 cm vides à l'avant (côté
y = 0), puis 90 cm où la hauteur des colis est limitée à 69 cm, puis toute la hauteur de la palette."""

import pytest

from palettiseur import api, avion, notebook_cdp, optimisation as opt
from palettiseur.iata import regles
from palettiseur.modeles import Colis, Palette, Parametres, Placement, Resultat
from palettiseur.optimisation import optimiser
from palettiseur.verification import verifier

R = regles()
SOUTE_FERMEE = [1, 2, 3, 4, 5, 6, 7]                  # seule la rampe est disponible : la palette 8 est la première utilisée


def lot(n=14):
    """Colis de hauteurs variées : certains dépassent 69 cm et ne peuvent donc pas tenir à l'avant de la palette 8. Ils sont
    non gerbables (restent debout) pour que la hauteur saisie soit celle de la palette."""
    hauteurs = [30, 45, 60, 75, 100, 40]
    return [Colis(f"g{i}", 70 - 10 * (i % 3), 40, hauteurs[i % len(hauteurs)], 40, non_gerbable=True) for i in range(n)]


def erreurs(res, code=None):
    return [m for m in verifier(res) if m.niveau == "erreur" and (code is None or m.code == code)]


def test_parametres_du_gabarit():
    p = Parametres()
    assert (p.gabarit_actif, p.gabarit_vide, p.gabarit_zone_basse, p.gabarit_hauteur) == (True, 32, 90, 69)
    assert p.gabarit(8) == {"vide": 32, "zone_basse": 90, "hauteur": 69}
    assert p.gabarit(7) is None and p.gabarit(9) is None and p.gabarit(1) is None       # la palette 8 seulement
    assert Parametres(gabarit_actif=False).gabarit(8) is None
    assert Parametres(positions_soute=5).gabarit(6) and Parametres(positions_soute=5).gabarit(8) is None
    assert Parametres(positions_rampe=0).gabarit(8) is None
    assert p.emplacements_libres_sans_gabarit() == [1, 2, 3, 4, 5, 6, 7, 9]
    d = Parametres.depuis_dict({"gabarit_vide": "40", "gabarit_zone_basse": 50, "gabarit_hauteur": "55,5"}).gabarit(8)
    assert d == {"vide": 40, "zone_basse": 50, "hauteur": 55.5}
    assert Parametres.depuis_dict(Parametres(gabarit_vide=10).vers_dict()).gabarit_vide == 10


@pytest.mark.parametrize("axe", ["x", "y"])
def test_le_moteur_respecte_le_gabarit(axe):
    p = Parametres(temps_limite=3, axe_cotes=axe, emplacements_indisponibles=SOUTE_FERMEE)
    res = optimiser(lot(), p)
    assert res.moteur == "notebook" and not res.non_places and erreurs(res) == []
    pal = res.palettes[0]
    assert pal.emplacements == [8] and pal.zone == "rampe"
    zone_basse = [q for q in pal.placements if q.y < 32 + 90 - 1e-6]
    assert zone_basse and all(q.y >= 32 - 1e-6 for q in pal.placements)             # rien dans les 32 premiers cm
    assert all(q.z2 <= 69 + 1e-6 for q in zone_basse)                                 # 69 cm au plus sur les 90 cm suivants
    assert max(q.z2 for q in pal.placements) > 69                                     # au-delà, la hauteur est libre


def test_les_etapes_intermediaires_respectent_aussi_le_gabarit():
    """Heuristique, VND, recentrage et tassement : chaque état affiché respecte le gabarit (le recentrage du notebook
    déplace le tas d'un bloc : il est borné par l'application)."""
    p = Parametres(temps_limite=3, emplacements_indisponibles=SOUTE_FERMEE)
    res = optimiser(lot(), p)
    for etape in res.etapes:
        if not etape.palettes:
            continue
        pseudo = Resultat(etape.palettes, [], p)
        assert erreurs(pseudo, "gabarit") == [], etape.cle


def test_sans_gabarit_les_colis_peuvent_etre_a_l_avant():
    """Contre-épreuve : le gabarit est bien la cause du vide, la case décochée rend l'avant utilisable."""
    p = Parametres(temps_limite=3, emplacements_indisponibles=SOUTE_FERMEE, gabarit_actif=False)
    res = optimiser(lot(), p)
    assert res.moteur == "notebook" and erreurs(res) == []
    assert min(q.y for q in res.palettes[0].placements) < 32 - 1e-6


def test_la_palette_8_n_est_pas_interchangeable_avec_la_9():
    """Les palettes 8 et 9 ont les mêmes caractéristiques : le notebook les croit identiques, le gabarit les distingue."""
    p = Parametres(temps_limite=1, emplacements_indisponibles=SOUTE_FERMEE)
    ctx = notebook_cdp.Contexte(opt._preparer(lot(), p)[0], p, R)
    assert {ctx.slot_de[i] for i in ctx.gabarit_ids} == {8} and ctx.gabarit == (0.32, 0.90, 0.69)
    sortie = ctx.executer(3)
    # deux emplacements de rampe, des caractéristiques identiques : seule la palette 8 porte le gabarit
    assert [ctx.slot_de[c["id"]] for c in sortie["resultat"]["palettes"]][0] == 8
    assert not [m for m in erreurs(Resultat(opt._vers_palettes(ctx.vers_chargements(sortie["resultat"])), [], p))]


def test_la_verification_signale_une_violation_du_gabarit():
    p = Parametres()
    t = p.type_emplacement(8)
    pal = Palette(1, t)
    pal.emplacements = [8]
    pal.placements = [
        Placement(Colis("avant", 60, 40, 30, 20), 10, 10, 0, 60, 40, 30),         # dans les 32 cm vides
        Placement(Colis("haut", 60, 40, 80, 20), 100, 50, 0, 60, 40, 80),         # y = 50 : zone basse, sommet à 80 cm
        Placement(Colis("bas", 60, 40, 60, 20), 100, 100, 0, 60, 40, 60),         # y = 100 : zone basse, 60 cm : permis
        Placement(Colis("loin", 60, 40, 100, 20), 10, 130, 0, 60, 40, 100),       # y = 130 > 122 : toute la hauteur
    ]
    msgs = erreurs(Resultat([pal], [], p), "gabarit")
    assert sorted(m.colis[0] for m in msgs) == ["avant", "haut"]
    assert erreurs(Resultat([pal], [], Parametres(gabarit_actif=False)), "gabarit") == []
    pal.emplacements = [9]                                                          # sur la palette 9, aucun gabarit
    assert erreurs(Resultat([pal], [], p), "gabarit") == []


def test_plan_et_donnees_de_l_interface():
    p = Parametres()
    marques = {e["numero"]: e["gabarit"] for e in avion.plan_soute(p)}
    assert [n for n, g in marques.items() if g] == [8]
    assert not any(e["gabarit"] for e in avion.plan_soute(Parametres(gabarit_actif=False)))
    d = api.lancer_optimisation(api.exemple("iata")["colis"][:6],
                                {"temps_limite": 2, "emplacements_indisponibles": SOUTE_FERMEE})
    assert d["palettes"][0]["gabarit"] == {"vide": 32, "zone_basse": 90, "hauteur": 69}
    d = api.lancer_optimisation(api.exemple("iata")["colis"][:6], {"temps_limite": 2})
    assert d["palettes"][0]["gabarit"] is None                                      # une palette de soute n'en a pas
