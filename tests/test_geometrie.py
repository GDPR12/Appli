from palettiseur.geometrie import (aire_recouvrement, cotes_bord, cotes_visibles, en_contact, orientations,
                                   plafond_charge, se_chevauchent, supports, taux_support, tient_dans)
import pytest

from palettiseur.modeles import Colis, Parametres, Placement


def colis(**kw):
    base = dict(numero="X", longueur=80, largeur=60, hauteur=50, masse=10)
    base.update(kw)
    return Colis(**base)


def test_orientations_non_gerbable_debout():
    """CDP_8, r = 1 (case « Non gerbable » cochée) : le colis garde sa hauteur, seules la longueur et la largeur
    s'échangent."""
    assert orientations(colis(non_gerbable=True)) == [(80, 60, 50), (60, 80, 50)]


def test_orientations_gerbable_six_faces():
    """CDP_8, r = 0 (par défaut) : les six permutations des dimensions, dans l'ordre du notebook."""
    assert orientations(colis()) == [(80, 60, 50), (60, 80, 50), (80, 50, 60), (50, 80, 60), (60, 50, 80), (50, 60, 80)]


def test_orientations_carre_sans_doublon():
    assert orientations(colis(longueur=50, largeur=50, hauteur=70, non_gerbable=True)) == [(50, 50, 70)]
    assert orientations(colis(longueur=50, largeur=50, hauteur=70)) == [(50, 50, 70), (50, 70, 50), (70, 50, 50)]


def test_chevauchement_et_contact():
    a = Placement(colis(), 0, 0, 0, 80, 60, 50)
    b = Placement(colis(numero="Y"), 80, 0, 0, 80, 60, 50)   # contact latéral en x
    c = Placement(colis(numero="Z"), 40, 0, 0, 80, 60, 50)   # chevauche a
    d = Placement(colis(numero="W"), 0, 0, 50, 80, 60, 50)   # posé sur a
    assert not se_chevauchent(a, b) and en_contact(a, b)
    assert se_chevauchent(a, c)
    assert not se_chevauchent(a, d) and en_contact(a, d)
    assert aire_recouvrement(a, d) == 80 * 60
    assert sorted(q.colis.numero for q, _ in supports(d, [a, b, c])) == ["X", "Z"]  # c chevauche aussi l'empreinte de d
    assert taux_support(d, [a]) == 1.0
    assert taux_support(a, []) == 1.0  # au sol


def test_un_recouvrement_infime_n_est_pas_un_appui():
    """Le tassement s'arrête à ~5 micromètres d'un colis : ce n'est pas une surface de contact."""
    haut = Placement(colis(numero="H", masse=179), 0, 0, 50, 80, 60, 50)
    leger = Placement(colis(numero="L", masse=17), 80 - 4.6e-4, 0, 0, 40, 60, 50)     # dépasse de 4,6 µm sous le colis haut
    assert aire_recouvrement(haut, leger) == 0.0
    assert supports(haut, [leger]) == []
    vrai = Placement(colis(numero="V", masse=17), 70, 0, 0, 40, 60, 50)              # 10 cm de recouvrement
    assert aire_recouvrement(haut, vrai) == 10 * 60


def test_taux_support_partiel():
    a = Placement(colis(), 0, 0, 0, 80, 60, 50)
    e = Placement(colis(numero="E"), 40, 0, 50, 80, 60, 50)  # moitié en porte-à-faux
    assert abs(taux_support(e, [a]) - 0.5) < 1e-9


def test_tient_dans():
    assert tient_dans(colis(longueur=300, largeur=60, hauteur=50), 246, 448, 254)
    assert not tient_dans(colis(longueur=300, largeur=60, hauteur=50), 246, 224, 254)
    # un colis non gerbable de 210 cm de haut ne peut pas être couché : il doit tenir debout
    assert tient_dans(colis(longueur=60, largeur=60, hauteur=210, non_gerbable=True), 246, 224, 254)
    assert not tient_dans(colis(longueur=60, largeur=60, hauteur=210, non_gerbable=True), 246, 224, 200)
    # gerbable (par défaut, CDP_8 r = 0) : il peut être couché et tient alors sous 200 cm
    assert tient_dans(colis(longueur=60, largeur=60, hauteur=210), 246, 224, 200)
    # 274 cm de large dépassent la largeur utile de 246 cm
    assert not tient_dans(colis(longueur=270, largeur=60, hauteur=50), 246, 224, 254)


def pl(axe, s, t, z, ds, dt, dz, numero="X", **kw):
    """Placement dont ``s`` / ``ds`` sont la position et la taille sur l'axe des côtés, ``t`` / ``dt`` sur l'autre axe."""
    c = colis(numero=numero, **kw)
    return Placement(c, s, t, z, ds, dt, dz) if axe == "x" else Placement(c, t, s, z, dt, ds, dz)


@pytest.mark.parametrize("axe", ["x", "y"])
def test_cotes_visibles_regle_du_notebook(axe):
    """Un autre colis ne masque un côté que si les projections se chevauchent sur l'autre axe ET en z et qu'il dépasse
    sur l'axe des côtés (``cotes_accessibles_iata`` du notebook, qui travaille sur l'axe y)."""
    a = pl(axe, 100, 0, 0, 50, 50, 50, "A")                                  # côtés 100-150, autre axe 0-50
    v = lambda *autres: cotes_visibles(a, [a, *autres], axe)
    assert v() == ("gauche", "droite")
    cote_gauche = pl(axe, 0, 10, 0, 100, 30, 50, "B")                        # 0-100 : dépasse côté gauche
    cote_droit = pl(axe, 150, 10, 0, 96, 30, 50, "C")                        # 150-246 : dépasse côté droit
    assert v(cote_gauche) == ("droite",)
    assert v(cote_droit) == ("gauche",)
    assert v(cote_gauche, cote_droit) == ()
    # côte à côte sur l'autre axe (simple contact) ou à un autre niveau en z : aucun masquage
    assert v(pl(axe, 0, 50, 0, 246, 50, 50, "D")) == ("gauche", "droite")
    assert v(pl(axe, 0, 0, 50, 246, 50, 50, "E")) == ("gauche", "droite")
    # même étendue sur l'axe des côtés : ne dépasse d'aucun côté
    assert v(pl(axe, 100, 10, 0, 50, 30, 50, "F")) == ("gauche", "droite")
    # un colis qui dépasse d'un seul côté ne masque que ce côté-là
    assert v(pl(axe, 100, 10, 0, 120, 30, 50, "G")) == ("gauche",)
    # un dépassement inférieur à la tolérance n'est pas un masquage
    assert v(pl(axe, 100 - 1e-7, 10, 0, 50, 30, 50, "H")) == ("gauche", "droite")


def test_l_axe_des_cotes_change_la_visibilite():
    """Deux colis qui se masquent sur l'axe y ne se masquent pas sur l'axe x, et inversement."""
    a = Placement(colis(numero="A"), 100, 0, 0, 50, 50, 50)
    b = Placement(colis(numero="B"), 0, 10, 0, 100, 30, 50)       # à gauche de a (x plus petit), recouvre a en y
    assert cotes_visibles(a, [a, b], "x") == ("droite",)
    assert cotes_visibles(a, [a, b], "y") == ("gauche", "droite")


@pytest.mark.parametrize("axe", ["x", "y"])
def test_cotes_bord(axe):
    assert cotes_bord(pl(axe, 0, 30, 0, 50, 50, 50), 246, 0.5, axe) == ("gauche",)
    assert cotes_bord(pl(axe, 196, 30, 0, 50, 50, 50), 246, 0.5, axe) == ("droite",)
    assert cotes_bord(pl(axe, 0, 0, 0, 246, 50, 50), 246, 0.5, axe) == ("gauche", "droite")
    assert cotes_bord(pl(axe, 20, 30, 0, 50, 50, 50), 246, 0.5, axe) == ()


def test_plafond_charge_fragile_et_masse():
    """Rien sur un colis fragile ; « lourd sur léger » seulement si ``facteur_masse`` > 0 (désactivé par défaut)."""
    assert plafond_charge(colis(masse=100), Parametres()) == float("inf")                  # le notebook n'a pas cette règle
    assert plafond_charge(colis(masse=100), Parametres(facteur_masse=1)) == 100
    assert plafond_charge(colis(masse=100), Parametres(facteur_masse=1.5)) == 150
    assert plafond_charge(colis(masse=100, fragile=True), Parametres(facteur_masse=1)) == 0
    assert plafond_charge(colis(masse=100, fragile=True), Parametres()) == 0


@pytest.mark.parametrize("matiere", ["", "carton", "fibre", "bois", "metal"])
def test_la_matiere_de_l_emballage_n_intervient_pas(matiere):
    """La matière n'est qu'une information : même charge admissible pour toutes, comme dans le notebook."""
    assert plafond_charge(colis(masse=100, emballage=matiere), Parametres(facteur_masse=1)) == 100
    assert plafond_charge(colis(masse=100, emballage=matiere), Parametres()) == float("inf")


def test_dimensions_utiles_par_defaut_comme_le_notebook():
    """Cellule 2 du notebook : 2,74 x 2,24 x 2,54 m, aucun couloir, aucune tare."""
    p = Parametres()
    t = {t.code: t for t in p.types_palettes()}
    assert (t["10K"].largeur, t["10K"].longueur, t["10K"].hauteur_max, t["10K"].masse_max) == (274, 224, 254, 4536)
    assert (t["BIPAL"].largeur, t["BIPAL"].longueur) == (274, 448) and t["TRIPAL"].longueur == 672
    r = p.type_rampe()
    assert (r.largeur, r.longueur, r.hauteur_max, r.masse_max) == (274, 224, 254, 3000)
    assert (p.reduction_couloir, p.facteur_masse) == (0, 0)
    assert not {"tare_palette", "iata_au_bord", "capacite_avion", "graine", "moteur"} & set(p.vers_dict())   # plus des paramètres


def test_dimensions_utiles_selon_l_axe_des_cotes():
    """Un couloir de 14 cm de chaque côté réduit l'axe des côtés : x (CDP_7, faces de 2,24 m) par défaut, ou y."""
    t = {t.code: t for t in Parametres(reduction_couloir=14).types_palettes()}
    assert (t["10K"].largeur, t["10K"].longueur, t["10K"].axe_cotes) == (246, 224, "x")
    assert t["BIPAL"].longueur == 448 and t["10K"].etendue_cotes == 246
    t = {t.code: t for t in Parametres(axe_cotes="y", reduction_couloir=14).types_palettes()}
    assert (t["10K"].largeur, t["10K"].longueur, t["10K"].etendue_cotes) == (274, 196, 196)
    assert (t["BIPAL"].largeur, t["BIPAL"].longueur) == (274, 420)         # le couloir n'est laissé qu'aux deux extrémités
    assert t["TRIPAL"].longueur == 644
    r = Parametres(reduction_couloir=14).type_rampe()
    assert (r.largeur, r.longueur) == (246, 224)                           # la rampe aussi a son couloir
    # projets enregistrés avec l'ancienne dérogation : pas de couloir
    assert Parametres.depuis_dict({"reduction_couloir": 14, "derogation_couloir": True}).reduction_couloir == 0


def test_emplacements_soute_et_rampe():
    """7 emplacements en soute (1 à 7) et 2 sur la rampe (8 et 9), déclarables indisponibles."""
    p = Parametres()
    assert p.numeros_emplacements("soute") == [1, 2, 3, 4, 5, 6, 7] and p.numeros_emplacements("rampe") == [8, 9]
    assert p.emplacements_libres() == list(range(1, 10)) and (p.places_soute, p.places_rampe) == (7, 2)
    p = Parametres.depuis_dict({"emplacements_indisponibles": [2, "9"]})
    assert p.emplacements_libres() == [1, 3, 4, 5, 6, 7, 8] and (p.places_soute, p.places_rampe) == (6, 1)
    assert Parametres.depuis_dict({"emplacements_indisponibles": "1, 8"}).emplacements_libres() == [2, 3, 4, 5, 6, 7, 9]
    # caractéristiques différentes : 4 536 kg en soute, 3 000 kg sur la rampe
    assert (Parametres().types_palettes()[0].masse_max, Parametres().type_rampe().masse_max) == (4536, 3000)
    # les sièges des passagers prennent les emplacements de l'avant (version à 64 passagers : 7 palettes au plus)
    p = Parametres(passagers=64)
    assert p.emplacements_passagers() == [1, 2] and p.emplacements_libres() == [3, 4, 5, 6, 7, 8, 9]
    assert Parametres(passagers=64, emplacements_indisponibles=[1]).emplacements_passagers() == [2]
    assert Parametres(passagers=200).emplacements_libres() == []



def test_palettes_identiques_ou_non():
    """Cochée (défaut) : toutes les palettes d'une zone sont identiques. Décochée : seuls les emplacements modifiés
    changent, les autres gardent les caractéristiques d'origine de leur zone, rampe comprise."""
    modifs = {"2": {"masse_max": 3000, "largeur": 250, "longueur": 200, "hauteur_max": 200}, "8": {"masse_max": 2500}}
    p = Parametres.depuis_dict({"emplacements_modifies": modifs})              # « palettes identiques » : modifications ignorées
    assert p.palettes_identiques and p.modifications_emplacement(2) is None
    assert p.type_emplacement(2) == p.types_palettes()[0] and p.type_emplacement(8) == p.type_rampe()
    p = Parametres.depuis_dict({"palettes_identiques": False, "emplacements_modifies": modifs})
    t2, t1, t8, t9 = (p.type_emplacement(n) for n in (2, 1, 8, 9))
    assert (t2.largeur, t2.longueur, t2.hauteur_max, t2.masse_max) == (250, 200, 200, 3000)
    assert t1 == p.types_palettes()[0] and (t1.largeur, t1.masse_max) == (274, 4536)          # non modifié : origine
    assert t8.masse_max == 2500 and (t8.largeur, t8.longueur, t8.hauteur_max) == (274, 224, 254)  # seule la charge change
    assert t9 == p.type_rampe() and t9.masse_max == 3000
    # le couloir s'applique aux dimensions saisies d'un emplacement modifié
    p = Parametres(reduction_couloir=14, palettes_identiques=False, emplacements_modifies={2: {"longueur": 200}})
    assert (p.type_emplacement(2).largeur, p.type_emplacement(2).longueur) == (246, 200)
    assert p.plateau_physique(p.type_emplacement(2)) == (274, 200)
    # clés de JSON (texte), valeurs en texte, numéros inconnus ou valeurs invalides : ignorés sans erreur
    p = Parametres.depuis_dict({"palettes_identiques": False, "emplacements_modifies": {"3": {"masse_max": "3 500"}, "99": {"masse_max": 1}, "x": {}}})
    assert p.type_emplacement(3).masse_max == 4536 and p.emplacements_modifies_normalises() == {}
    assert Parametres.depuis_dict({"palettes_identiques": False, "emplacements_modifies": {"3": {"masse_max": "3500,5"}}}).type_emplacement(3).masse_max == 3500.5
