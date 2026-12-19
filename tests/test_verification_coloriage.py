import pytest

from palettiseur import avion
from palettiseur.coloriage import heat_map
from palettiseur.geometrie import en_contact
from palettiseur.modeles import Colis, Palette, Parametres, Placement, Resultat
from palettiseur.optimisation import optimiser
from palettiseur.verification import verifier


def palette_vide(axe="y", **params):
    return Palette(1, Parametres(axe_cotes=axe, **params).types_palettes()[0])


def pl(axe, colis, s, t, z, ds, dt, dz):
    """Placement : ``s`` / ``ds`` sur l'axe des côtés, ``t`` / ``dt`` sur l'autre axe horizontal."""
    return Placement(colis, s, t, z, ds, dt, dz) if axe == "x" else Placement(colis, t, s, z, dt, ds, dz)


def palette_manuelle():
    pal = palette_vide()
    pal.placements = [
        Placement(Colis("A", 100, 100, 50, 200), 0, 0, 0, 100, 100, 50),
        Placement(Colis("B", 100, 100, 50, 300), 0, 0, 50, 100, 100, 50),      # plus lourd sur plus léger
        Placement(Colis("C", 50, 50, 50, 10, classe="3"), 100, 100, 0, 50, 50, 50),  # visible, mais loin du bord
        Placement(Colis("D", 50, 50, 50, 10, classe="5.1"), 150, 100, 0, 50, 50, 50),  # incompatible avec C
        Placement(Colis("E", 50, 50, 50, 10), 120, 0, 60, 50, 50, 50),   # flotte (support 0 %)
    ]
    return pal


def messages(pal, **params):
    return verifier(Resultat([pal], [], Parametres(**params)))


def test_verification_detecte_les_violations():
    pal = palette_manuelle()
    res = Resultat([pal], [], Parametres(facteur_masse=1))
    codes = {m.code for m in verifier(res)}
    assert {"lourd_sur_leger", "iata", "support"} <= codes
    # règles du notebook seules (réglages par défaut) : pas de « lourd sur léger »
    codes = {m.code for m in verifier(Resultat([pal], [], Parametres()))}
    assert {"iata", "support"} <= codes and "lourd_sur_leger" not in codes
    assert "iata_acces" not in codes        # C et D ne sont masqués d'aucun côté


@pytest.mark.parametrize("axe", ["x", "y"])
def test_verification_colis_iata_masque_des_deux_cotes(axe):
    """Les côtés sont les extrémités de l'axe choisi (y comme le notebook, ou x) : un colis qui dépasse d'un côté et un
    autre de l'autre côté masquent l'étiquette."""
    pal = palette_vide(axe)
    m = Colis("M", 50, 50, 50, 10, classe="3")
    pal.placements = [
        pl(axe, m, 100, 0, 0, 50, 50, 50),                                      # colis dangereux
        pl(axe, Colis("P", 100, 30, 50, 10), 0, 10, 0, 100, 30, 50),            # avant lui sur l'axe des côtés
        pl(axe, Colis("Q", 46, 30, 50, 10), 150, 10, 0, 46, 30, 50),            # après lui
    ]
    msgs = [x for x in messages(pal, axe_cotes=axe) if x.code == "iata_acces"]
    assert len(msgs) == 1 and msgs[0].niveau == "erreur" and msgs[0].colis == ["M"]
    # sans Q, le colis reste visible de l'autre côté : plus d'erreur
    pal.placements.pop()
    assert not [x for x in messages(pal, axe_cotes=axe) if x.code == "iata_acces"]


@pytest.mark.parametrize("axe", ["x", "y"])
def test_un_colis_iata_n_a_pas_a_etre_sur_le_bord(axe):
    """Règle du notebook : le colis dangereux doit rester visible depuis un côté, pas forcément contre le bord."""
    pal = palette_vide(axe)
    pal.placements = [pl(axe, Colis("M", 50, 50, 50, 10, classe="3"), 100, 0, 0, 50, 50, 50)]
    assert not [x for x in messages(pal, axe_cotes=axe) if x.code in ("iata_bord", "iata_acces")]
    assert not hasattr(Parametres(), "iata_au_bord")


@pytest.mark.parametrize("matiere", ["carton", "fibre", "bois"])
def test_la_matiere_de_l_emballage_ne_declenche_aucune_erreur(matiere):
    """Un colis lourd sur un carton n'est pas une anomalie : la matière n'est prise en compte nulle part."""
    pal = palette_vide()
    pal.placements = [Placement(Colis("K", 100, 100, 50, 200, emballage=matiere), 0, 0, 0, 100, 100, 50),
                      Placement(Colis("L", 100, 100, 50, 150), 0, 0, 50, 100, 100, 50)]
    assert not [m for m in messages(pal) if m.niveau == "erreur"]
    assert not [m for m in messages(pal) if m.code == "carton"]


def test_verification_colis_isole_en_avertissement():
    pal = palette_vide()
    pal.placements = [Placement(Colis("A", 50, 50, 50, 10), 0, 0, 0, 50, 50, 50),
                      Placement(Colis("B", 50, 50, 50, 10), 50, 0, 0, 50, 50, 50),          # touche A
                      Placement(Colis("C", 50, 50, 50, 10), 150, 140, 0, 50, 50, 50)]       # seul à l'écart
    msgs = [m for m in messages(pal) if m.code == "isole"]
    assert [m.colis for m in msgs] == [["C"]] and msgs[0].niveau == "avertissement"


def test_verification_plan_valide_sans_erreur():
    colis = [Colis(f"c{i}", 60, 40, 40, 50) for i in range(12)]
    res = optimiser(colis, Parametres(moteur="heuristique", temps_limite=0.3))
    assert [m for m in verifier(res) if m.niveau == "erreur"] == []


def test_heat_map_donne_les_bornes_de_masse():
    pal = Palette(1, Parametres().types_palettes()[0])
    pal.placements = [Placement(Colis("A", 10, 10, 10, 5), 0, 0, 0, 10, 10, 10), Placement(Colis("B", 10, 10, 10, 40), 10, 0, 0, 10, 10, 10)]
    assert heat_map([pal]) == {"min": 5, "max": 40}
    assert heat_map([]) == {"min": 0, "max": 0}


def test_positions_selon_passagers():
    assert avion.limite_passagers(0) == 9
    assert avion.limite_passagers(54) == 9
    assert avion.limite_passagers(55) == 7
    assert avion.limite_passagers(100) == 3
    assert avion.limite_passagers(116) == 2
    assert avion.limite_passagers(117) == 0
    assert avion.positions_disponibles(64, Parametres(passagers=64)) == 7
    assert avion.positions_disponibles(0, Parametres(emplacements_indisponibles=[4, 5])) == 7


def test_plan_de_la_soute_et_emplacements_des_palettes():
    # sans regroupement obligatoire par priorité : trois colis de 2 x 2 m ne tiennent pas sur une palette, mais rien ne
    # le démontre (borne d'une palette) ; ce test porte sur les emplacements
    p = Parametres(moteur="heuristique", temps_limite=0.3, emplacements_indisponibles=[1, 9], regrouper_par_priorite=False)
    res = optimiser([Colis(f"c{i}", 200, 200, 120, 300) for i in range(3)], p)
    assert len(res.palettes) >= 2
    # les palettes prennent les emplacements libres de la soute dans l'ordre : le 1 est indisponible, on commence au 2
    assert [pal.emplacements for pal in res.palettes[:2]] == [[2], [3]]
    plan = avion.plan_soute(p, res.palettes)
    assert [e["etat"] for e in plan] == ["indisponible"] + ["libre"] * 7 + ["indisponible"]
    assert [e["zone"] for e in plan] == ["soute"] * 7 + ["rampe"] * 2
    assert [e["masse_max"] for e in plan] == [4536] * 7 + [3000] * 2
    assert plan[1]["palette"] == 1 and plan[0]["palette"] is None
    b = avion.bilan(res)
    assert b["positions_disponibles"] == 7 and len(b["plan_soute"]) == 9


def test_trop_de_palettes_pour_les_emplacements_libres_est_signale():
    """Peu d'emplacements libres : le calcul aboutit quand même, et la vérification signale le manque."""
    p = Parametres(moteur="heuristique", temps_limite=0.3, emplacements_indisponibles=list(range(2, 10)))
    res = optimiser([Colis(f"c{i}", 200, 200, 120, 300) for i in range(4)], p)
    assert len(res.palettes) >= 2
    assert any(m.code == "positions" for m in verifier(res))
    assert sum(1 for pal in res.palettes if pal.emplacements) == 1


def test_bilan_masses():
    """Plus de masse à vide ni de capacité de l'avion : fret et passagers seulement."""
    p = Parametres(passagers=10, moteur="heuristique", temps_limite=0.2)
    res = optimiser([Colis("a", 50, 50, 50, 100)], p)
    b = avion.bilan(res)
    assert b["masse_fret"] == 100 and b["masse_passagers"] == 10 * 130
    assert b["positions_disponibles"] == 9
    assert not {"masse_palettes", "masse_totale_brute", "capacite_avion"} & set(b)
