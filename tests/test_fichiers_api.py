import json

from palettiseur import api, fichiers
from palettiseur.modeles import Colis


def test_csv_aller_retour():
    colis = [Colis("A-1", 80, 60, 50, 120.5, classe="3", commentaire="jerricans ; x", fragile=True, emballage="carton", reference="1234-5678", dat="DAT123")]
    texte = fichiers.ecrire_csv(colis)
    lus, avert = fichiers.lire_csv(texte)
    assert avert == []
    assert lus[0] == colis[0]


def test_csv_separateur_virgule_et_alias():
    texte = "Référence,Long,Larg,Haut,Poids,Type\nX1,80,60,50,\"12,5\",1\nX2,0,60,50,10,\n"
    lus, avert = fichiers.lire_csv(texte)
    assert len(lus) == 1 and lus[0].masse == 12.5 and lus[0].classe == "1"
    assert len(avert) == 1  # ligne X2 invalide


def test_csv_colonnes_manquantes():
    lus, avert = fichiers.lire_csv("a;b\n1;2\n")
    assert lus == [] and "introuvables" in avert[0]


def test_import_json_projet():
    rep = api.importer_texte(json.dumps({"colis": [{"numero": "J", "longueur": 10, "largeur": 10, "hauteur": 10, "masse": 1}],
                                         "parametres": {"passagers": 12}}))
    assert rep["colis"][0]["numero"] == "J" and rep["parametres"]["passagers"] == 12


def test_quantite_developpee_et_resultat_json():
    liste = [{"numero": "Q", "longueur": 40, "largeur": 40, "hauteur": 40, "masse": 10, "quantite": 3}]
    colis = api.colis_depuis_liste(liste)
    assert [c.numero for c in colis] == ["Q-1", "Q-2", "Q-3"]
    res = api.lancer_optimisation(liste, {"temps_limite": 0.3})
    json.dumps(res)  # sérialisable
    assert res["bilan"]["colis_places"] == 3
    assert "carte_tous" not in res["palettes"][0] and "couleurs_carte" not in res
    assert res["heat_map"] == {"min": 10, "max": 10}


def test_configuration():
    cfg = api.configuration()
    assert any(c["code"] == "3" for c in cfg["classes"])
    assert "1" in cfg["incompatibilites"]["3"]
    assert cfg["parametres"]["largeur_palette"] == 274
    assert cfg["parametres"]["longueur_palette"] == 224
    # valeurs par défaut = cellule 2 du notebook ; règles du projet désactivées
    p = cfg["parametres"]
    assert (p["temps_limite"], p["support_minimal"], p["marge_hauteur"], p["regrouper_par_dat"]) == (240, 0.8, 5, True)
    assert (p["masse_max_soute"], p["masse_max_rampe"], p["hauteur_max"]) == (4536, 3000, 254)
    assert (p["positions_soute"], p["positions_rampe"], p["emplacements_indisponibles"]) == (7, 2, [])
    assert (p["reduction_couloir"], p["facteur_masse"], p["palettes_identiques"], p["emplacements_modifies"]) == (0, 0, True, {})
    # retirés : méthode d'optimisation, IATA au bord, capacité de l'avion, masse à vide, ancien budget, matière, graine
    assert not {"moteur", "iata_au_bord", "capacite_avion", "tare_palette", "graine", "duree_recherche", "derogation_couloir",
                "emballages_ecrasables", "charge_max_carton"} & set(p)
    assert {"carton", "fibre", "bois"} <= {e["code"] for e in cfg["emballages"]}
    assert [e["cle"] for e in cfg["exemples"]] == ["cargo", "cdp", "iata"]
    assert "moteurs" not in cfg and "couleurs_carte" not in cfg                    # une seule méthode : celle du notebook
    assert cfg["parametres"]["support_minimal"] == 0.8
    assert cfg["parametres"]["regrouper_par_dat"] is True and cfg["parametres"]["marge_hauteur"] == 5
    assert cfg["parametres"]["temps_limite"] == 240
    # catégories A et B de CDP_7 : plus d'accès imposé, seulement l'incompatibilité entre elles
    assert next(c for c in cfg["classes"] if c["code"] == "ARME")["visible"] is False
    assert next(c for c in cfg["classes"] if c["code"] == "ARME")["iata"] is False
    assert next(c for c in cfg["classes"] if c["code"] == "3")["visible"] is True
    # gabarit de la palette 8 (croquis) : 32 cm vides, puis 90 cm limités à 69 cm
    assert (p["gabarit_actif"], p["gabarit_vide"], p["gabarit_zone_basse"], p["gabarit_hauteur"]) == (True, 32, 90, 69)
    assert p["axe_cotes"] == "x"
