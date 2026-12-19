"""Colis non placés après un calcul : « Placer en optimisant » sans toucher aux palettes déjà calculées, et retrait des
colis replacés de la liste des non placés.

Les nouveaux colis ont ici une autre priorité que ceux déjà placés : depuis CDP_11, une même priorité doit tenir sur le
nombre minimal de palettes démontrable, si bien qu'un colis de la priorité des palettes existantes ne peut pas ouvrir
une nouvelle palette (voir ``test_cdp11.py``)."""

import time

from palettiseur import api, flotte
from palettiseur.modeles import Colis, Palette, Parametres, Placement, Resultat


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


def instantane(palettes):
    return [(p.numero, list(p.emplacements), [(q.colis.numero, q.x, q.y, q.z, q.dx, q.dy, q.dz) for q in p.placements])
            for p in palettes]


def avion_dict(params, palettes, non_places=()):
    """Résultat d'un avion tel que l'interface le renvoie au serveur."""
    d = api.resultat_vers_dict(Resultat(palettes, list(non_places), params))
    d["nom"], d["reglages"] = "Avion 1", flotte.reglages_avion(params)
    return d


def test_nouvelles_palettes_sur_les_emplacements_libres_sans_toucher_aux_autres():
    p = Parametres(temps_limite=2)
    palettes = [palette(1, 1, [colis("A1"), colis("A2")], p), palette(2, 2, [colis("B1", priorite=3)], p)]
    avant = instantane(palettes)
    nouveaux = [colis(f"N{k}", 100, 80, 60, 50, priorite=2) for k in range(1, 6)]
    bilan = flotte.placer_en_optimisant([(p, palettes)], nouveaux)
    assert instantane(palettes[:2]) == avant                       # palettes déjà calculées inchangées
    nouvelles = palettes[2:]
    assert nouvelles and [q.numero for q in nouvelles] == list(range(3, 3 + len(nouvelles)))
    pris = [n for q in palettes for n in q.emplacements]
    assert len(pris) == len(set(pris)) and not {1, 2} & {n for q in nouvelles for n in q.emplacements}
    assert sorted(c.numero for c, _, _ in bilan["nouvelles_palettes"]) == [f"N{k}" for k in range(1, 6)]
    assert bilan["non_places"] == [] and bilan["palettes"] == {0: [q.numero for q in nouvelles]}
    res = api.resultat_vers_dict(Resultat(palettes, [], p))
    assert [m for m in res["verification"] if m["niveau"] == "erreur"] == []


def test_sans_emplacement_libre_les_colis_restent_non_places():
    p = Parametres(temps_limite=1, emplacements_indisponibles=[3, 4, 5, 6, 7, 8, 9])
    palettes = [palette(1, 1, [colis("A1")], p), palette(2, 2, [colis("B1")], p)]
    avant = instantane(palettes)
    bilan = flotte.placer_en_optimisant([(p, palettes)], [colis("N1", priorite=2)])
    assert instantane(palettes) == avant and bilan["nouvelles_palettes"] == []
    assert [(c.numero, motif) for c, motif, _ in bilan["non_places"]] == [("N1", flotte.MOTIF_SANS_EMPLACEMENT)]


def test_les_sieges_des_passagers_restent_reserves():
    # 60 passagers : quatre emplacements au plus ; les premiers emplacements libres vont aux sièges.
    p = Parametres(temps_limite=1, passagers=60)
    sieges = set(p.emplacements_passagers())
    assert sieges
    libre = next(n for n in p.emplacements_libres())
    palettes = [palette(1, libre, [colis("A1")], p)]
    flotte.placer_en_optimisant([(p, palettes)], [colis(f"N{k}", 120, 100, 100, 200, priorite=2) for k in range(1, 9)])
    occupes = [n for q in palettes for n in q.emplacements]
    assert not sieges & set(occupes) and len(occupes) == len(set(occupes))
    assert set(occupes) <= set(p.emplacements_libres())


def test_avion_plein_les_colis_passent_a_l_avion_suivant():
    p1 = Parametres(temps_limite=1, emplacements_indisponibles=[2, 3, 4, 5, 6, 7, 8, 9])
    p2 = Parametres(temps_limite=1, emplacements_indisponibles=[3, 4, 5, 6, 7, 8, 9])
    avion1 = [palette(1, 1, [colis("A1")], p1)]
    avion2 = [palette(1, 1, [colis("B1")], p2)]
    bilan = flotte.placer_en_optimisant([(p1, avion1), (p2, avion2)], [colis("N1", priorite=2), colis("N2", priorite=2)])
    assert len(avion1) == 1 and len(avion2) == 2 and avion2[1].emplacements == [2]
    assert {(c.numero, k) for c, k, _ in bilan["nouvelles_palettes"]} == {("N1", 1), ("N2", 1)}


def test_api_placer_en_optimisant_et_calcul_en_arriere_plan():
    p = Parametres(temps_limite=1)
    a1 = colis("A1")
    avions = [avion_dict(p, [palette(1, 1, [a1], p)], [(colis("V1", 400, 300, 300, 50), "trop grand")])]
    liste = [dict(numero="N", longueur=80, largeur=60, hauteur=50, masse=30, quantite=2, priorite=2)]
    dem = api.demarrer_placement_optimise(avions, liste)
    for _ in range(200):
        etat = api.etat_optimisation(dem["id"])
        if etat["etat"] != "en_cours":
            break
        time.sleep(0.1)
    assert etat["etat"] == "termine", etat.get("erreur")
    rep = etat["resultat"]
    a = rep["avions"][0]
    assert rep["ajout"]["places"] == 2 and rep["ajout"]["nouvelles_palettes"] == 1 and rep["ajout"]["non_places"] == 0
    assert [q["colis"]["numero"] for q in a["palettes"][0]["placements"]] == ["A1"]
    assert sorted(q["colis"]["numero"] for q in a["palettes"][1]["placements"]) == ["N-1", "N-2"]
    assert [n["colis"]["numero"] for n in a["non_places"]] == ["V1"]       # les autres non placés restent
    assert a["journal"][-1]["titre"] == "Colis placés en optimisant" and "n'ont pas changé" in a["journal"][-1]["texte"]
    assert a["nom"] == "Avion 1" and a["etapes"] == []


def test_un_colis_replace_quitte_la_liste_des_non_places():
    """« Placer sans recalcul » sur un colis resté non placé : il ne figure plus deux fois."""
    p = Parametres()
    avions = [avion_dict(p, [palette(1, 1, [colis("A1")], p)], [(colis("N1"), "ajouté après le calcul")])]
    rep = api.ajouter_colis(avions, [colis("N1").vers_dict()])
    a = rep["avions"][0]
    assert a["non_places"] == [] and rep["ajout"]["places"] == 1
    assert sorted(q["colis"]["numero"] for q in a["palettes"][0]["placements"]) == ["A1", "N1"]
