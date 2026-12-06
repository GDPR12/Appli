"""Tableurs d'essai de data/tableurs_test/ (format CARGO.xlsx) et cas où le fret ne tient pas sur les emplacements libres."""

import pytest

from palettiseur import import_cargo
from palettiseur.modeles import Colis, Parametres
from palettiseur.optimisation import optimiser
from palettiseur.ressources import chemin_donnees
from palettiseur.verification import verifier

FICHIERS = {
    "01_avion_plein_IATA_varies.xlsx": 111,
    "02_colis_hors_format.xlsx": 35,
    "03_palette_8_petit_lot.xlsx": 17,
    "04_palette_8_apres_soute_pleine.xlsx": 77,
    "05_trop_de_colis_pour_un_avion.xlsx": 148,
}


def lire(nom):
    return import_cargo.lire_fichier(chemin_donnees("tableurs_test") / nom)


def erreurs(res, code=None):
    return [m for m in verifier(res) if m.niveau == "erreur" and (code is None or m.code == code)]


@pytest.mark.parametrize("nom,nombre", FICHIERS.items())
def test_les_tableurs_d_essai_s_importent(nom, nombre):
    lu = lire(nom)
    assert len(lu["colis"]) == nombre and lu["resume"]["lignes_ignorees"] == 0 and not lu["avertissements"]
    assert len({c["numero"] for c in lu["colis"]}) == nombre                   # numéros de série (texte, 18 chiffres) lus en entier
    assert all(len(c["reference"]) == 18 for c in lu["colis"])


def test_le_tableur_des_classes_contient_les_paires_a_separer():
    classes = {c["classe"] for c in lire("01_avion_plein_IATA_varies.xlsx")["colis"]}
    assert {"1", "1.4S", "2.1", "3", "4.3", "5.1", "8", "9", "ARME", "SECU"} <= classes


def test_le_tableur_hors_format_depasse_la_palette():
    palette = Parametres().type_emplacement(1)
    hors = [c for c in lire("02_colis_hors_format.xlsx")["colis"]
            if max(c["longueur"], c["largeur"]) > max(palette.longueur, palette.largeur) or c["hauteur"] > palette.hauteur_max]
    assert len(hors) >= 9


def test_le_petit_lot_remplit_la_palette_8_dans_le_gabarit():
    """Avec 116 passagers il ne reste que les palettes 8 et 9 : le calcul commence par la 8, qui respecte son gabarit."""
    lot = [Colis.depuis_dict(c) for c in lire("03_palette_8_petit_lot.xlsx")["colis"]]
    res = optimiser(lot, Parametres(temps_limite=5, passagers=116))
    assert not res.non_places and erreurs(res) == []
    pal8 = [p for p in res.palettes if p.emplacements == [8]]
    assert len(pal8) == 1 and len(pal8[0].placements) >= 3
    assert all(q.y >= 32 - 1e-6 for q in pal8[0].placements)
    assert all(q.z2 <= 69 + 1e-6 for q in pal8[0].placements if q.y < 122 - 1e-6)


def test_trop_de_colis_pour_les_emplacements_libres_est_une_erreur_et_non_un_silence():
    """Un seul emplacement libre (le 9), deux palettes de fret : la palette en trop n'a pas d'emplacement et la vérification
    le dit ; le fret n'est pas réparti entre plusieurs avions."""
    lot = [Colis(f"l{i}", 120, 80, 100, 200) for i in range(40)]
    res = optimiser(lot, Parametres(temps_limite=3, emplacements_indisponibles=[1, 2, 3, 4, 5, 6, 7, 8]))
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
