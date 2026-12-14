"""Nouveautés de CDP_9 côté serveur : ajout sans recalcul sur les palettes existantes d'abord, mémo (séparation des IATA
et codes OACI). Le moteur CDP_9 lui-même est comparé au notebook dans ``test_parite_notebook.py``."""

from palettiseur import api, flotte
from palettiseur.modeles import Colis, Palette, Parametres, Placement, Resultat
from palettiseur.verification import verifier


def colis(numero, longueur=60, largeur=40, hauteur=40, masse=20, **autres):
    return Colis(numero=numero, longueur=longueur, largeur=largeur, hauteur=hauteur, masse=masse, **autres)


def palette(numero, emplacement, contenu, params):
    """Palette posée sur un emplacement, ses colis au sol en ligne le long de x."""
    pal = Palette(numero, params.type_emplacement(emplacement), [], params.zone_emplacement(emplacement), [emplacement])
    x = 0.0
    for c in contenu:
        pal.placements.append(Placement(c, x, 0.0, 0.0, c.longueur, c.largeur, c.hauteur, 0))
        x += c.longueur
    return pal


def ajouter(palettes, nouveaux, params):
    bilan = flotte.ajouter_sans_recalcul([(params, palettes)], nouveaux)
    return bilan, {c.numero: (n, mode) for mode in ("places", "nouvelles_palettes", "excedent") for c, _, n in bilan[mode]}


def test_un_colis_sans_destination_va_sur_une_palette_existante():
    """Le cas signalé : un colis saisi sans destination partait sur une nouvelle palette."""
    p = Parametres()
    palettes = [palette(1, 1, [colis("A1", destination="DIAP"), colis("A2", destination="DIAP")], p)]
    bilan, ou = ajouter(palettes, [colis("N1", longueur=40, largeur=30, hauteur=30, masse=10)], p)
    assert ou == {"N1": (1, "places")} and len(palettes) == 1 and not bilan["motifs"]
    res = Resultat(palettes, [], p)
    assert [m for m in verifier(res) if m.code == "destination"] == []


def test_une_autre_destination_ouvre_une_palette_et_dit_pourquoi():
    p = Parametres()
    palettes = [palette(1, 1, [colis("A1", destination="DIAP")], p)]
    bilan, ou = ajouter(palettes, [colis("N1", destination="HDAM")], p)
    assert ou == {"N1": (2, "nouvelles_palettes")}
    assert "HDAM" in bilan["motifs"]["N1"] and "une seule destination" in bilan["motifs"]["N1"]
    # Sans la règle « une seule destination par palette », il rejoint la palette existante.
    p2 = Parametres(regrouper_par_destination=False)
    palettes = [palette(1, 1, [colis("A1", destination="DIAP")], p2)]
    _, ou = ajouter(palettes, [colis("N1", destination="HDAM")], p2)
    assert ou == {"N1": (1, "places")}


def test_palette_pleine_puis_nouvelle_palette_avec_le_motif():
    p = Parametres()
    t = p.type_emplacement(1)
    plein = colis("A1", longueur=t.largeur, largeur=t.longueur, hauteur=t.hauteur_max, masse=100)
    palettes = [palette(1, 1, [plein], p)]
    bilan, ou = ajouter(palettes, [colis("N1")], p)
    assert ou == {"N1": (2, "nouvelles_palettes")} and "pas de place" in bilan["motifs"]["N1"]


def test_la_palette_qui_a_deja_sa_priorite_puis_son_dat_est_preferee():
    p = Parametres()
    palettes = [palette(1, 1, [colis("A1", priorite=1, dat="D1")], p),
                palette(2, 2, [colis("B1", priorite=4, dat="D2")], p),
                palette(3, 3, [colis("C1", priorite=4, dat="D3")], p)]
    _, ou = ajouter(palettes, [colis("N1", priorite=4, dat="D3"), colis("N2", priorite=1, dat="D9"),
                               colis("N3", priorite=4, dat="D2")], p)
    assert ou == {"N1": (3, "places"), "N2": (1, "places"), "N3": (2, "places")}


def test_a_regroupement_egal_la_palette_la_moins_haute_est_preferee():
    p = Parametres()
    palettes = [palette(1, 1, [colis("A1", hauteur=120)], p), palette(2, 2, [colis("B1", hauteur=40)], p)]
    _, ou = ajouter(palettes, [colis("N1", hauteur=30)], p)
    assert ou == {"N1": (2, "places")}


def test_api_donne_le_motif_de_chaque_nouvelle_palette():
    p = Parametres()
    pal = palette(1, 1, [colis("A1", destination="DIAP")], p)
    avion = api.resultat_vers_dict(Resultat([pal], [], p))
    rep = api.ajouter_colis([avion], [{"numero": "N1", "longueur": 40, "largeur": 30, "hauteur": 30, "masse": 5},
                                      {"numero": "N2", "longueur": 40, "largeur": 30, "hauteur": 30, "masse": 5,
                                       "destination": "HDAM"}])
    detail = {d["colis"]: d for d in rep["ajout"]["detail"]}
    assert detail["N1"]["mode"] == "places" and detail["N1"]["motif"] == ""
    assert detail["N2"]["mode"] == "nouvelles_palettes" and "HDAM" in detail["N2"]["motif"]


def test_verification_ignore_une_destination_non_renseignee():
    p = Parametres()
    sans = Resultat([palette(1, 1, [colis("A1", destination="DIAP"), colis("A2")], p)], [], p)
    assert [m for m in verifier(sans) if m.code == "destination"] == []
    deux = Resultat([palette(1, 1, [colis("A1", destination="DIAP"), colis("A2", destination="HDAM")], p)], [], p)
    assert [m.niveau for m in verifier(deux) if m.code == "destination"] == ["erreur"]


def test_memo_codes_oaci_et_tableau_iata():
    memo = api.configuration()["memo"]
    oaci = memo["oaci"]
    assert len(oaci["metropole"]) == 16 and len(oaci["hors_metropole"]) == 31
    codes = {a["nom"]: a["code"] for a in oaci["metropole"] + oaci["hors_metropole"]}
    assert codes["Évreux"] == "LFOE" and codes["Djibouti"] == "HDAM" and codes["Abidjan"] == "DIAP"
    assert codes["H5"] == "OJHF"                      # corrigé à la main sur l'affiche (OJPH barré)
    assert len(set(codes.values())) == len(codes) == 47
    iata = memo["iata"]
    assert iata["colonnes"] == ["1", "2.1", "2.2/2.3", "3", "4.1", "4.2", "4.3", "5.1", "5.2", "8", "9"]
    assert sorted(iata["incompatibilites"]["9"]) == ["1", "2.1", "3", "4.1", "5.1"]       # 9.3.2.1.3
    assert sorted(iata["incompatibilites"]["4.3"]) == ["1", "8"]
    # tableau symétrique, comme le tableau imprimé
    for a, liste in iata["incompatibilites"].items():
        for b in liste:
            assert a in iata["incompatibilites"][b], (a, b)
