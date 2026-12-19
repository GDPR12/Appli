"""Fret qui ne tient pas sur les emplacements libres de l'avion."""

from palettiseur.modeles import Colis, Parametres
from palettiseur.optimisation import optimiser
from palettiseur.verification import verifier


def erreurs(res, code=None):
    return [m for m in verifier(res) if m.niveau == "erreur" and (code is None or m.code == code)]


def test_trop_de_colis_pour_les_emplacements_libres_est_une_erreur_et_non_un_silence():
    """Un seul emplacement libre (le 9), deux palettes de fret : la palette en trop n'a pas d'emplacement et la vérification
    le dit ; le fret n'est pas réparti entre plusieurs avions."""
    lot = [Colis(f"l{i}", 120, 80, 100, 200) for i in range(40)]
    # sans regroupement obligatoire par priorité (les 40 colis seraient limités à la borne de masse : voir test_cdp11)
    res = optimiser(lot, Parametres(temps_limite=3, emplacements_indisponibles=[1, 2, 3, 4, 5, 6, 7, 8],
                                    regrouper_par_priorite=False))
    assert not res.non_places and len(res.palettes) >= 2
    assert sum(1 for p in res.palettes if p.emplacements) == 1
    msgs = erreurs(res, "positions")
    assert len(msgs) == 1 and "emplacements nécessaires" in msgs[0].message


def test_une_palette_sans_emplacement_prend_la_place_d_une_autre_qui_peut_aller_sur_la_8():
    """La palette 8 a un gabarit : la palette qui le viole ne peut aller que sur la 9. Si la 9 est prise par une palette qui
    respecte le gabarit, les deux échangent leurs emplacements au lieu de laisser une palette sans emplacement."""
    from palettiseur import avion
    from palettiseur.modeles import Palette, Placement

    p = Parametres(emplacements_indisponibles=[1, 2, 3, 4, 5, 6, 7])
    t = p.type_emplacement(9)
    ok = Palette(1, t)
    ok.emplacements = [9]
    ok.placements = [Placement(Colis("bas", 60, 40, 30, 20), 10, 130, 0, 60, 40, 30)]          # y = 130 : hors gabarit
    avant = Palette(2, t)
    avant.placements = [Placement(Colis("avant", 60, 40, 30, 20), 10, 10, 0, 60, 40, 30)]      # dans les 32 cm vides
    avion.attribuer_emplacements([ok, avant], p)
    assert avant.emplacements == [9] and ok.emplacements == [8]
    assert ok.zone == avant.zone == "rampe"
