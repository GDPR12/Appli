"""Parité avec le notebook CDP_11 : on exécute les cellules du vrai notebook (``tests/reference/CDP_11.ipynb``) et on compare
son résultat à celui de l'application, avec les paramètres par défaut (ceux de la cellule 2).

Le notebook étant déterministe tant que sa VND s'arrête d'elle-même (« aucune amélioration dans les recherches
effectuées ») et non au bout du budget, la comparaison est exacte, coordonnées comprises.
"""

import copy
import json
from pathlib import Path

import pytest

from palettiseur import api, import_cargo, notebook_cdp, optimisation as opt
from palettiseur.indicateurs import indicateurs_etat
from palettiseur.iata import regles
from palettiseur.modeles import Colis, Parametres
from palettiseur.ressources import chemin_donnees
from palettiseur.verification import verifier

R = regles()
NOTEBOOK = Path(__file__).parent / "reference" / "CDP_11.ipynb"


@pytest.fixture(scope="module")
def nb():
    """Espace de noms où les cellules 2 à 45 du notebook ont été exécutées (données de la cellule 2 comprises)."""
    cellules = ["".join(c["source"]) for c in json.load(open(NOTEBOOK, encoding="utf-8"))["cells"]]
    ns = {}
    for i in range(1, 45):          # la cellule 1 installe Plotly, les cellules 46 à 50 affichent et lancent le calcul
        exec(compile(cellules[i], f"cellule {i + 1}", "exec"), ns)
    return ns


def lot_cdp():
    ex = api.exemple("cdp")
    return [Colis.depuis_dict(c) for c in ex["colis"]], Parametres.depuis_dict(ex["parametres"])


def contexte(lot, params):
    a_placer, _ = opt._preparer(lot, params)
    return notebook_cdp.Contexte(a_placer, params, R)


def instantane(res):
    """Palettes d'un résultat du notebook : (id de palette, [(colis, x, y, z, l, w, h)])."""
    return [(c["id"], [(o["id"], o["x"], o["y"], o["z"], o["l_place"], o["w_place"], o["h_place"]) for o in c["colis"]])
            for c in res["palettes"]]


def heuristique_app(ctx):
    with ctx.actif():
        return notebook_cdp.choisir_heuristique(ctx.colis_nb, ctx.palettes_nb)


# --------------------------------------------------------------------------- les entrées sont celles de la cellule 2

def test_parametres_par_defaut_sont_ceux_de_la_cellule_2(nb):
    p = Parametres()
    assert p.regrouper_par_dat is nb["regrouper_par_DAT"] and p.temps_limite == nb["temps_limite"] == 240
    assert p.regrouper_par_destination is nb["regrouper_par_destination"] and p.regrouper_par_priorite is nb["regrouper_par_priorite"]
    assert p.support_minimal == nb["support_minimal"] and p.marge_hauteur / 100 == pytest.approx(nb["marge_hauteur"])
    # aucune règle ajoutée par l'application : ni couloir ni lourd sur léger
    assert (p.reduction_couloir, p.facteur_masse) == (0, 0)
    assert p.emplacements_libres() == list(range(1, 10))


def test_palettes_de_l_application_sont_celles_de_la_cellule_2(nb):
    """7 emplacements en soute de 4 536 kg puis 2 sur la rampe de 3 000 kg, tous de 2,74 x 2,24 x 2,54 m."""
    lot, p = lot_cdp()
    ctx = contexte(lot, p)
    assert ctx.palettes_nb[:9] == nb["palettes"]
    assert [pal["M"] for pal in nb["palettes"]] == [4536] * 7 + [3000] * 2
    assert [ctx.zone_de[pal["id"]] for pal in nb["palettes"]] == ["soute"] * 7 + ["rampe"] * 2


def test_colis_de_l_application_sont_ceux_de_la_cellule_2(nb):
    lot, p = lot_cdp()
    ctx = contexte(lot, p)
    assert len(ctx.colis_nb) == len(nb["colis"]) == 54
    for a, b in zip(ctx.colis_nb, nb["colis"]):
        cles = ("id", "m", "l", "w", "h", "r", "DAT", "priorite", "destination")
        assert tuple(a[k] for k in cles) == tuple(b[k] for k in cles)
        assert nb["classe_iata"](a) == nb["classe_iata"](b)


# --------------------------------------------------------------------------- heuristique : même résultat sur les 54 colis

@pytest.fixture(scope="module")
def heuristiques(nb):
    """Heuristique du notebook, de l'application sur les colis du notebook, et de l'application sur l'import Excel."""
    lot, p = lot_cdp()
    res_nb = nb["choisir_heuristique"](nb["colis"], nb["palettes"])
    res_app = heuristique_app(contexte(lot, p))
    return res_nb, res_app


def test_heuristique_identique_au_notebook(heuristiques):
    res_nb, res_app = heuristiques
    essais = lambda r: [(e["ordre"], e["plateformes"], e.get("palettes"), e.get("hauteur"), e.get("echec_colis"), e["positions"])
                        for e in r["heuristique"]["essais"]]
    assert essais(res_app) == essais(res_nb)
    # CDP_11 : priorité et DAT sont des obligations ; les essais 5 et 6 échouent faute de pouvoir les respecter
    assert [(e["ordre"], e.get("palettes"), round(e.get("hauteur", 0), 2), e.get("echec_colis"), e["positions"])
            for e in res_nb["heuristique"]["essais"]] == [
        (1, 2, 2.84, None, 56933), (2, 2, 3.34, None, 54056), (3, 2, 3.37, None, 55538), (4, 2, 4.03, None, 53004),
        (5, None, 0, "5980", 43716), (6, None, 0, "6167", 15332)]
    assert res_app["heuristique"]["ordre_retenu"] == res_nb["heuristique"]["ordre_retenu"] == 1
    strategies = lambda r: [(s["strategie"], s["reussie"], s.get("palettes"), s.get("dispersion_DAT"), s.get("positions"))
                            for s in r["heuristique"]["strategies"]]
    assert strategies(res_app) == strategies(res_nb)
    assert [s["strategie"] for s in res_nb["heuristique"]["strategies"]] == ["blocs_obligatoires", "ordre_individuel_controle"]
    assert res_app["heuristique"]["strategie"] == res_nb["heuristique"]["strategie"] == "ordre_individuel_controle"
    assert res_app["heuristique"]["positions_testees"] == res_nb["heuristique"]["positions_testees"]
    assert instantane(res_app) == instantane(res_nb)         # chaque colis exactement à la même position
    assert len(res_nb["palettes"]) == 2 and sum(len(c["colis"]) for c in res_nb["palettes"]) == 54
    assert res_app["apres_placement_iata"]["nombre_palettes"] == res_nb["apres_placement_iata"]["nombre_palettes"]


def test_import_excel_avec_matieres_donne_le_meme_placement_que_le_notebook(nb, heuristiques):
    """Le manifeste Excel porte des matières d'emballage (carton, fibre, bois…) : elles ne doivent rien changer."""
    res_nb, _ = heuristiques
    lu = import_cargo.lire_fichier(chemin_donnees("exemple_cargo.xlsx"))
    lot = [Colis.depuis_dict(c) for c in lu["colis"]]
    assert {c.emballage for c in lot} >= {"carton", "fibre", "bois"}
    # une seule ligne du manifeste n'a pas de mesures (colis 5725) : le notebook utilise celles de CDP_11 ; le manifeste
    # ne porte ni la priorité ni le caractère gerbable : on reprend ceux du notebook (priorité 1, r = 1).
    for c in lot:
        if c.numero == "5725":
            c.masse, c.hauteur = 20, 20
        c.priorite, c.non_gerbable = 1, True
    res_app = heuristique_app(contexte(lot, Parametres()))
    assert instantane(res_app) == instantane(res_nb)


# --------------------------------------------------------------------------- fonctions du notebook reprises à l'identique

def test_les_phases_deterministes_sont_les_memes_que_celles_du_notebook(nb, heuristiques):
    """Recentrage, tassement 3D, translation des empilements, reprise, vérification des appuis, indicateurs, score de la VND
    et contrôle indépendant, appliqués au même état."""
    res_nb, _ = heuristiques
    nb["actualiser_chargement"](res_nb, nb["palettes"])
    mien = copy.deepcopy(res_nb)
    with contexte(*lot_cdp()).actif():                       # mêmes réglages globaux que le notebook
        nb["recentrer_tas_rigidement"](res_nb, nb["palettes"])
        notebook_cdp.recentrer_tas_rigidement(mien, nb["palettes"])
        assert instantane(mien) == instantane(res_nb)
        nb["tasser_colis_vers_centre"](res_nb, nb["palettes"])            # tassement en trois dimensions
        notebook_cdp.tasser_colis_vers_centre(mien, nb["palettes"])
        assert instantane(mien) == instantane(res_nb)
        nb["tasser_empilements_vers_centre"](res_nb, nb["palettes"], nb["colis"])     # translation collective
        notebook_cdp.tasser_empilements_vers_centre(mien, nb["palettes"], nb["colis"])
        assert instantane(mien) == instantane(res_nb)
        assert mien["tassement_collectif"]["historique"] == res_nb["tassement_collectif"]["historique"]
        nb["reprendre_tassement_individuel"](res_nb, nb["palettes"])                   # reprise individuelle
        notebook_cdp.reprendre_tassement_individuel(mien, nb["palettes"])
        assert instantane(mien) == instantane(res_nb)
        assert notebook_cdp.contact_lateral_total(mien["palettes"]) == nb["contact_lateral_total"](res_nb["palettes"])
        assert notebook_cdp.verifier_maximisation_appuis(mien, nb["palettes"], nb["colis"])["colis"] == \
            nb["verifier_maximisation_appuis"](res_nb, nb["palettes"], nb["colis"])["colis"]
        assert notebook_cdp.calculer_indicateurs(mien, nb["palettes"]) == nb["calculer_indicateurs"](res_nb, nb["palettes"])
        assert notebook_cdp.score_vnd(mien, nb["palettes"]) == nb["score_vnd"](res_nb, nb["palettes"])
        colis = nb["colis"]
        assert notebook_cdp.controler_chargement_independant(mien, colis, nb["palettes"])["erreurs"] == \
            nb["controler_chargement_independant"](res_nb, colis, nb["palettes"])["erreurs"] == []


# --------------------------------------------------------------------------- pipeline complet

@pytest.fixture(scope="module")
def pipeline(nb):
    """Les 30 premiers colis : la VND converge d'elle-même (sans toucher au budget), le résultat est déterministe."""
    lot, p = lot_cdp()
    sous = lot[:30]
    ids = {c.numero for c in sous}
    res_nb = nb["optimiser_palettes"]([c for c in nb["colis"] if c["id"] in ids], nb["palettes"], temps_limite=120)
    ctx = contexte(sous, p)
    sortie = ctx.executer(120)
    return res_nb, sortie, ctx, sous, p


def test_pipeline_complet_identique_au_notebook(pipeline):
    """Heuristique, VND, recentrage et tassement : les trois états ont les mêmes coordonnées que ceux du notebook."""
    res_nb, sortie, ctx, *_ = pipeline
    assert res_nb["vnd"]["arret"] == sortie["resultat"]["vnd"]["arret"] == "aucune amélioration dans les recherches effectuées"
    assert list(sortie["etapes"]) == ["apres_iata", "heuristique", "apres_vnd", "apres_recentrage", "finale"]
    for etat in ("apres_iata", "heuristique", "apres_vnd", "apres_recentrage"):
        assert instantane(sortie["etapes"][etat]) == instantane(res_nb["etapes_visualisation"][etat]), etat
    assert instantane(sortie["resultat"]) == instantane(res_nb)
    assert sortie["resultat"]["nombre_palettes"] == res_nb["nombre_palettes"]
    assert [c["phase"] for c in sortie["controles"]] == [c["phase"] for c in res_nb["controles_independants"]]
    assert all(c["valide"] for c in sortie["controles"]) and all(c["valide"] for c in res_nb["controles_independants"])
    assert {"tassement_collectif"} <= {c["phase"] for c in sortie["controles"]}
    assert len(sortie["resultat"]["vnd"]["historique"]) == len(res_nb["vnd"]["historique"]) >= 1     # la VND a bien amélioré


def test_indicateurs_de_qualite_identiques_a_ceux_du_notebook(pipeline):
    """Hauteur, compacité, remplissage volumique, centre de masse et décalage : mêmes valeurs que ``calculer_indicateurs``."""
    res_nb, sortie, ctx, *_ = pipeline
    attendu = res_nb["indicateurs"]
    palettes = opt._vers_palettes(ctx.vers_chargements(sortie["resultat"]))
    mesure = indicateurs_etat(palettes)
    assert mesure["nombre_palettes"] == attendu["nombre_palettes"]
    assert mesure["hauteur_maximale"] == pytest.approx(attendu["hauteur_maximale"], abs=1e-9)
    assert mesure["somme_hauteurs"] == pytest.approx(attendu["somme_hauteurs"], abs=1e-9)
    for m, a, charge in zip(mesure["palettes"], attendu["palettes"], res_nb["palettes"]):
        for cle in ("hauteur", "compacite", "remplissage_volumique", "volume_colis", "volume_enveloppe",
                    "centre_masse_x", "centre_masse_y", "decalage_horizontal"):
            assert m[cle] == pytest.approx(a[cle], abs=1e-9, rel=1e-9), (m["palette"], cle)
        assert m["surface_sol"] == pytest.approx(charge["surface_sol"], abs=1e-9)
        assert m["taux_surface_sol"] == pytest.approx(charge["taux_surface_sol"], abs=1e-9)


def test_api_donne_les_memes_indicateurs(pipeline):
    """Le résultat renvoyé à l'interface contient ces indicateurs, pour chaque palette et chaque étape."""
    res_nb, sortie, ctx, sous, p = pipeline
    p2 = copy.copy(p)
    p2.temps_limite = 120
    d = api.resultat_vers_dict(opt.optimiser(sous, p2))
    assert d["moteur"] == "notebook" and not [m for m in d["verification"] if m["niveau"] == "erreur"]
    attendu = res_nb["indicateurs"]
    assert d["indicateurs"]["nombre_palettes"] == attendu["nombre_palettes"]
    assert d["indicateurs"]["hauteur_maximale"] == pytest.approx(attendu["hauteur_maximale"], abs=1e-6)
    assert [e["cle"] for e in d["etapes"]] == ["apres_iata", "heuristique", "apres_vnd", "apres_recentrage", "finale"]
    assert all("indicateurs" in e for e in d["etapes"])
    for pal, m in zip(d["palettes"], d["indicateurs"]["palettes"]):
        assert pal["indicateurs"] == m and {"compacite", "remplissage_volumique", "decalage_horizontal"} <= set(m)
        assert pal["emplacements"] and pal["zone"] == "soute"


@pytest.mark.parametrize("regle", [dict(facteur_masse=1), dict(reduction_couloir=14)], ids=["lourd_sur_leger", "couloir"])
def test_les_regles_du_projet_s_ecartent_du_notebook_quand_on_les_active(nb, regle):
    """Contre-épreuve : les règles ajoutées par l'application changent le résultat, d'où leur désactivation par défaut."""
    lot, _ = lot_cdp()
    sous = lot[:30]
    ids = {c.numero for c in sous}
    ref = nb["choisir_heuristique"]([c for c in nb["colis"] if c["id"] in ids], nb["palettes"])
    assert instantane(heuristique_app(contexte(sous, Parametres(**regle)))) != instantane(ref)
    assert instantane(heuristique_app(contexte(sous, Parametres()))) == instantane(ref)


# --------------------------------------------------------------------------- un seul budget de temps

def test_un_seul_parametre_de_temps(nb):
    """``temps_limite`` est l'unique budget (celui de la VND du notebook) ; plus de budget propre au moteur rapide."""
    assert "duree_recherche" not in Parametres().vers_dict()
    assert Parametres.depuis_dict({"duree_recherche": 3}).temps_limite == 240
    lot, p = lot_cdp()
    p.temps_limite = 3
    res = opt.optimiser(lot[:12], p)
    assert res.moteur == "notebook" and "budget 3 s" in res.journal[1]["texte"]
    # moteur rapide : chaque phase de recherche peut utiliser tout le budget, jamais davantage
    p = Parametres(moteur="heuristique", temps_limite=0.5)
    res = opt.optimiser(lot[:12], p)
    assert res.moteur == "heuristique" and res.duree < 3 * 0.5 + 3
    assert [m for m in verifier(res) if m.niveau == "erreur"] == []


# --------------------------------------------------------------------------- le module reprend le code du notebook tel quel

# Les quatre lignes ajoutées par l'application (accroches « [APPLICATION] ») : texte du module -> texte du notebook.
ACCROCHES = {
    4: ("    # [APPLICATION] séparation supplémentaire (classes absentes du tableau du notebook)\n"
        "    if HOOKS.incompatibles is not None and HOOKS.incompatibles(a, b):\n        return True\n", ""),
    12: ("    # [APPLICATION] règles supplémentaires, évaluées seulement si le notebook accepte le placement\n"
         "    valide = chargement_iata_valide(places+[candidat])\n    if valide and HOOKS.regles is not None:\n"
         "        valide = HOOKS.regles(places+[candidat], palette)\n    return valide, support\n",
         "    return chargement_iata_valide(places+[candidat]), support\n"),
    23: ("    # [APPLICATION] règles supplémentaires, évaluées seulement si le notebook accepte le chargement\n"
         "    if not chargement_iata_valide(objets, tolerance):\n        return False\n"
         "    return HOOKS.regles is None or HOOKS.regles(objets, palette)\n", "    return chargement_iata_valide(objets, tolerance)\n"),
    35: ("    # [APPLICATION] règles supplémentaires, évaluées seulement si le notebook accepte le chargement\n"
         "    if not chargement_iata_valide(objets, precision):\n        return False\n"
         "    return HOOKS.regles is None or HOOKS.regles(objets, palette)\n", "    return chargement_iata_valide(objets, precision)\n"),
}


def test_le_module_reprend_les_cellules_du_notebook_sans_modification():
    """Chaque cellule de code du notebook (3 à 45, hors affichage) se retrouve dans ``notebook_cdp.py`` avec exactement le
    même arbre syntaxique, aux quatre accroches « [APPLICATION] » près."""
    import ast
    import re

    cellules = ["".join(c["source"]) for c in json.load(open(NOTEBOOK, encoding="utf-8"))["cells"]]
    source = Path(notebook_cdp.__file__).read_text(encoding="utf-8")
    source = source[:source.index("# Adaptation à l'application")]
    morceaux = re.split(r"\n# =+\n# Notebook CDP_11, cellule (\d+) : [^\n]*\n# =+\n", source)
    assert len(morceaux) % 2 == 1
    du_module = {int(morceaux[i]): morceaux[i + 1] for i in range(1, len(morceaux), 2)}
    assert sorted(du_module) == [n for n in range(3, 46) if n != 25]            # la cellule 25 ne fait qu'afficher
    for numero, texte in du_module.items():
        if numero in ACCROCHES:
            avec, sans = ACCROCHES[numero]
            assert texte.count(avec) == 1, numero
            texte = texte.replace(avec, sans)
        assert ast.dump(ast.parse(texte)) == ast.dump(ast.parse(cellules[numero - 1])), f"cellule {numero}"
