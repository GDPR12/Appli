"""Moteur du notebook (``notebook_cdp.py``, CDP_11) : parité avec le notebook, regroupements obligatoires par priorité et
par DAT, catégories A et B, règles de l'application branchées sur le code du notebook, repli vers le moteur de
l'application."""

import random

import pytest

from conftest import REGLES_PROJET
from palettiseur import api, notebook_cdp, optimisation as opt
from palettiseur import dat
from palettiseur.geometrie import cotes_visibles
from palettiseur.iata import classe as classe_de, classe_application, classe_notebook, regles
from palettiseur.modeles import Colis, Parametres
from palettiseur.verification import verifier

R = regles()


def lot_cdp():
    """Les 54 colis du notebook CDP_7 (exemple « CDP »), avec ses paramètres."""
    ex = api.exemple("cdp")
    return [Colis.depuis_dict(c) for c in ex["colis"]], Parametres.depuis_dict(ex["parametres"])


def erreurs(res):
    return [m for m in verifier(res) if m.niveau == "erreur"]


# --------------------------------------------------------------------------- parité avec le notebook

def test_exemple_cdp_est_celui_du_notebook():
    lot, p = lot_cdp()
    assert len(lot) == 54 and sum(c.masse for c in lot) == 2290
    assert lot[0].numero == "0836" and lot[0].dat == "DAT12301531890" and lot[0].classe == "9"
    classes = {}
    for c in lot:
        classes[c.classe] = classes.get(c.classe, 0) + 1
    assert classes == {"": 25, "ARME": 14, "SECU": 10, "3": 3, "9": 1, "2.2": 1}
    assert len({c.dat for c in lot}) == 27
    assert p.moteur == "notebook" and p.reduction_couloir == 0 and p.support_minimal == 0.8
    assert p.regrouper_par_dat and p.marge_hauteur == 5 and not p.gabarit_actif


def test_pipeline_complet_sur_l_exemple_du_notebook():
    """Exécution complète avec un budget VND réduit : trois états, quatre phases, contrôles indépendants réussis."""
    lot, p = lot_cdp()
    p.temps_limite = 8
    res = opt.optimiser(lot, p)
    assert res.moteur == "notebook" and not res.non_places
    assert [e.cle for e in res.etapes] == ["apres_iata", "heuristique", "apres_vnd", "apres_recentrage", "finale"]
    assert [j["phase"] for j in res.journal] == [1, 2, 3, 4]
    assert [j["titre"] for j in res.journal][:2] == ["Placement heuristique", "VND (reconstruction, transferts, replacements, échanges)"]
    assert erreurs(res) == []
    n = [len(e.palettes) for e in res.etapes[1:]]
    assert n[0] == 2 and n[1] <= n[0] and n[2] == n[1] == n[3]            # la VND ne dégrade pas le nombre de palettes
    assert "essai 1" in res.journal[0]["texte"] and "Essai retenu : 1" in res.journal[0]["texte"]      # contact latéral
    assert "regroupements obligatoires (jamais relâchés) : priorité et DAT" in res.journal[0]["texte"]
    # regroupements obligatoires respectés : aucun groupe sur plus de palettes que sa limite
    assert not [m for m in verifier(res) if m.code == "regroupement"]


# --------------------------------------------------------------------------- catégories A et B, DAT

def test_conversions_de_classes():
    assert [classe_notebook(c) for c in ("", "ARME", "SECU", "9L", "3")] == [0, "A", "B", "9", "3"]
    assert [classe_application(v) for v in (0, "A", "B", "3", None)] == ["", "ARME", "SECU", "3", ""]


def test_armes_et_pieces_de_securite_n_ont_pas_d_acces_impose():
    """CDP_7 : les catégories A et B n'ont plus d'accès latéral imposé ; seule leur incompatibilité mutuelle demeure."""
    assert not classe_de("ARME").visible and not classe_de("SECU").visible and not classe_de("ARME").iata
    assert classe_de("3").visible and classe_de("3").iata and not classe_de("").visible
    rng = random.Random(3)
    lot = [Colis(f"C{i}", rng.randint(30, 80), rng.randint(30, 70), rng.randint(20, 50), rng.randint(5, 60),
                 classe=rng.choice(["", "ARME", "ARME", "SECU"])) for i in range(30)]
    for moteur in ("heuristique", "notebook"):
        res = opt.optimiser(lot, Parametres(moteur=moteur, temps_limite=2, regrouper_par_dat=False))
        assert not res.non_places and erreurs(res) == []
        # l'arme et sa pièce de sécurité ne partagent jamais une palette
        for pal in res.palettes:
            assert not {"ARME", "SECU"} <= {pl.colis.classe for pl in pal.placements}


def test_les_colis_iata_touchent_une_extremite_de_l_axe_x():
    """CDP_7 : pendant l'heuristique, un colis IATA à accès imposé est collé à l'une des deux faces x = ±L/2."""
    lot = [Colis(f"i{i}", 60, 40, 40, 30, classe="3") for i in range(3)] + [Colis(f"o{i}", 50, 40, 30, 20) for i in range(6)]
    p = Parametres(temps_limite=1, gabarit_actif=False)
    a_placer, _ = opt._preparer(lot, p)
    ctx = notebook_cdp.Contexte(a_placer, p, R)
    with ctx.actif():
        res = notebook_cdp.choisir_heuristique(ctx.colis_nb, ctx.palettes_nb)
        assert notebook_cdp.verifier_iata_aux_extremites(res["palettes"], ctx.palettes_nb) is True
        for charge in res["palettes"]:
            palette = next(q for q in ctx.palettes_nb if q["id"] == charge["id"])
            for o in charge["colis"]:
                if o["iata"] == "3":
                    assert min(abs(o["x"] - o["l_place"] / 2 + palette["L"] / 2),
                               abs(o["x"] + o["l_place"] / 2 - palette["L"] / 2)) < 1e-6


def test_obligations_de_l_application_sont_celles_du_notebook():
    """``dat.obligations`` (moteur de relais, ajouts, vérification) calcule les mêmes groupes et les mêmes limites que
    ``contraintes_regroupement`` du notebook, sur les colis convertis par ``Contexte``."""
    lot, p = lot_cdp()
    a_placer, _ = opt._preparer(lot, p)
    ctx = notebook_cdp.Contexte(a_placer, p, R, extras=False)
    with ctx.actif():
        du_notebook = notebook_cdp.contraintes_regroupement(ctx.colis_nb, ctx.palettes_nb)
    numero = {id(c): ident for ident, c in ctx.par_id.items()}
    miennes = dat.obligations(lot, p)
    assert [(o.nom, frozenset(numero[i] for i in o.colis), o.limite, o.raison) for o in miennes] == list(du_notebook)
    assert ("Priorité 1 (sans destination)", 2, "IATA") in [(o.nom, o.limite, o.raison) for o in miennes]
    assert any(o.limite == 1 and o.raison == "groupe indivisible" for o in miennes)
    # options désactivées : plus aucune obligation
    sans = Parametres.depuis_dict(dict(p.vers_dict(), regrouper_par_priorite=False, regrouper_par_dat=False))
    assert dat.obligations(lot, sans) == []


def test_un_dat_compatible_reste_sur_une_palette():
    """Trois DAT de quatre colis : chaque DAT doit tenir sur une seule palette."""
    lot = []
    for d in range(3):
        for k in range(4):
            lot.append(Colis(f"D{d}-{k}", 60, 40, 40, 80, dat=f"DAT{d}"))
    res = opt.optimiser(lot, Parametres(temps_limite=3))
    assert res.moteur == "notebook" and erreurs(res) == []
    par_dat = {}
    for pal in res.palettes:
        for pl in pal.placements:
            par_dat.setdefault(pl.colis.dat, set()).add(pal.numero)
    assert all(len(v) == 1 for v in par_dat.values())
    assert not [m for m in verifier(res) if m.code == "regroupement"]


def test_un_dat_conflictuel_est_divise_en_groupes_compatibles():
    lot = [Colis("a1", 50, 40, 30, 20, classe="ARME", dat="X"), Colis("a2", 50, 40, 30, 20, classe="ARME", dat="X"),
           Colis("s1", 50, 40, 30, 20, classe="SECU", dat="X"), Colis("o1", 50, 40, 30, 20, dat="X")]
    res = opt.optimiser(lot, Parametres(temps_limite=3))
    assert res.moteur == "notebook" and erreurs(res) == []
    assert len(res.palettes) == 2                                              # armes d'un côté, pièce de sécurité de l'autre
    assert "1 DAT séparés" in res.journal[0]["texte"]
    assert "DAT X (sans destination) sur 2 palettes (IATA)" in res.journal[0]["texte"]          # séparation imposée
    assert not [m for m in verifier(res) if m.code == "regroupement"]          # limite de 2 palettes respectée


def test_un_dat_trop_lourd_pour_une_palette_peut_en_occuper_deux():
    """CDP_11 : un DAT trop lourd pour une palette a une limite de deux palettes (masse) ; le notebook le répartit sans
    rien relâcher et la vérification ne signale rien. Sans le regroupement, aucune limite."""
    lot = [Colis(f"g{i}", 100, 80, 60, 1000, dat="GROS") for i in range(5)]      # 5 t : plus d'une palette
    p = Parametres(temps_limite=3)
    assert [(o.nom, o.limite, o.raison) for o in dat.obligations(lot, p) if o.nom.startswith("DAT")] == [
        ("DAT GROS (sans destination)", 2, "masse")]
    res = opt.optimiser(lot, p)
    assert res.moteur == "notebook" and not res.non_places and erreurs(res) == []
    assert len(res.palettes) == 2 and "DAT GROS (sans destination) sur 2 palettes (masse)" in res.journal[0]["texte"]


def test_la_verification_signale_un_groupe_reparti_en_erreur():
    """Un DAT qui tient sur une palette (limite 1) mais réparti sur deux est une erreur du plan."""
    from palettiseur.modeles import Palette, Placement, Resultat
    p = Parametres()
    t = p.types_palettes()[0]
    a, b = Colis("a", 50, 40, 30, 20, dat="D"), Colis("b", 50, 40, 30, 20, dat="D")
    res = Resultat([Palette(1, t, [Placement(a, 0, 0, 0, 50, 40, 30)], "soute", [1]),
                    Palette(2, t, [Placement(b, 0, 0, 0, 50, 40, 30)], "soute", [2])], [], p)
    messages = [m for m in verifier(res) if m.code == "regroupement"]
    assert [m.niveau for m in messages] == ["erreur", "erreur"]            # le DAT et la priorité (même groupe)
    assert any("DAT D (sans destination) : réparti sur 2 palettes (1, 2), maximum autorisé 1 (groupe indivisible)"
               in m.message for m in messages)
    assert sorted(messages[0].colis) == ["a", "b"]
    p2 = Parametres(regrouper_par_dat=False, regrouper_par_priorite=False)
    assert not [m for m in verifier(Resultat(res.palettes, [], p2)) if m.code == "regroupement"]


# --------------------------------------------------------------------------- règles de l'application, repli

def test_les_accroches_ne_restent_pas_branchees():
    lot = [Colis(f"c{i}", 60, 40, 40, 30) for i in range(6)]
    opt.optimiser(lot, Parametres(temps_limite=2))
    assert notebook_cdp.HOOKS.regles is None and notebook_cdp.HOOKS.incompatibles is None
    assert notebook_cdp.support_minimal == 0.80 and notebook_cdp.regrouper_par_DAT is True and notebook_cdp.marge_hauteur == 0.05


@pytest.mark.parametrize("axe", ["x", "y"])
def test_le_notebook_applique_les_regles_de_l_application(axe):
    """Couloir, lourd sur léger, fragile, armes et visibilité des colis IATA, sur l'axe des côtés choisi."""
    rng = random.Random(4)
    lot = [Colis(f"C{i}", rng.randint(30, 90), rng.randint(30, 70), rng.randint(20, 60), rng.randint(5, 150),
                 emballage=rng.choice(["", "bois", "carton"]), classe=rng.choice(["", "", "", "3", "9", "ARME", "SECU"]),
                 fragile=rng.random() < 0.05) for i in range(26)]
    prm = Parametres(temps_limite=4, axe_cotes=axe, regrouper_par_dat=False, **REGLES_PROJET)
    res = opt.optimiser(lot, prm)
    assert res.moteur == "notebook" and not res.non_places and erreurs(res) == []
    for pal in res.palettes:
        for p in pal.placements:
            if classe_de(p.colis.classe).visible:         # classes IATA, armes et pièces de sécurité : visibles
                assert cotes_visibles(p, pal.placements, axe), p.colis.numero


def test_le_notebook_cede_la_place_au_moteur_de_l_application():
    """Le notebook ne connaît pas la BIPAL : un colis de 3 m fait passer le calcul sur le moteur de l'application."""
    lot = [Colis("long", 320, 80, 60, 400), Colis("petit", 50, 50, 50, 30)]
    res = opt.optimiser(lot, Parametres(temps_limite=0.5))
    assert res.moteur == "heuristique" and res.palettes[0].type.code == "BIPAL" and not res.non_places
    assert "Moteur du notebook indisponible" in res.journal[0]["texte"] and "BIPAL" in res.journal[0]["texte"]
    assert [e.cle for e in res.etapes] == ["heuristique", "apres_vnd", "finale"]


def test_conversion_des_coordonnees_selon_l_axe_des_cotes():
    lot, _ = lot_cdp()
    px, py = Parametres(axe_cotes="x"), Parametres(axe_cotes="y")
    ctx_x = notebook_cdp.Contexte([(c, px.types_palettes()[0]) for c in lot], px, R)
    ctx_y = notebook_cdp.Contexte([(c, py.types_palettes()[0]) for c in lot], py, R)
    assert ctx_x.palettes_nb[0]["L"] == pytest.approx(2.74) and ctx_x.palettes_nb[0]["W"] == pytest.approx(2.24)
    assert ctx_y.palettes_nb[0]["L"] == pytest.approx(2.24) and ctx_y.palettes_nb[0]["W"] == pytest.approx(2.74)
    brut = {"palettes": [{"id": 1, "colis": [
        {"id": "0836", "m": 15, "iata": "9", "x": 0.4, "y": -0.3, "z": 0.075, "l_place": 0.45, "w_place": 0.3, "h_place": 0.15}]}]}
    b = ctx_y.vers_chargements(brut)[0].boites[0]
    assert (round(b.x1, 6), round(b.y1, 6), round(b.dx, 6), round(b.dy, 6)) == (92, 129.5, 30, 45)
    b = ctx_x.vers_chargements(brut)[0].boites[0]
    assert (round(b.x1, 6), round(b.y1, 6), round(b.dx, 6), round(b.dy, 6)) == (137 + 40 - 22.5, 112 - 30 - 15, 45, 30)


def test_palettes_aux_caracteristiques_differentes_dans_le_notebook():
    """Palettes non identiques : chaque emplacement donne au notebook ses propres M, L, W, H ; les autres gardent
    celles de leur zone, et chaque palette du résultat porte le numéro de l'emplacement dont elle a les caractéristiques."""
    lot = [Colis(f"c{i}", 100, 100, 100, 400) for i in range(7)]
    # Sans le regroupement obligatoire par priorité : les 7 colis (2,8 t) formeraient un groupe limité à une palette,
    # impossible à tenir quand l'emplacement 1 ne porte que 800 kg (le notebook ne trouve alors aucun placement conforme).
    p = Parametres(temps_limite=1, palettes_identiques=False, regrouper_par_priorite=False,
                   emplacements_modifies={1: {"masse_max": 800}, 3: {"masse_max": 500, "hauteur_max": 150}, 8: {"masse_max": 600}})
    ctx = notebook_cdp.Contexte(opt._preparer(lot, p)[0], p, R)
    assert [(q["M"], q["H"]) for q in ctx.palettes_nb[:9]] == [
        (800, 2.54), (4536, 2.54), (500, 1.5)] + [(4536, 2.54)] * 4 + [(600, 2.54), (3000, 2.54)]
    assert [ctx.slot_de[k] for k in range(1, 10)] == list(range(1, 10)) and ctx.zone_de[8] == "rampe"
    res = opt.optimiser(lot, p)
    assert res.moteur == "notebook" and not res.non_places and erreurs(res) == []
    for pal in res.palettes:
        assert pal.emplacements and pal.type.masse_max == p.type_emplacement(pal.emplacements[0]).masse_max
        assert pal.masse <= pal.type.masse_max
    assert len({n for pal in res.palettes for n in pal.emplacements}) == len(res.palettes)     # un emplacement par palette
    # emplacement indisponible : les numéros des palettes suivantes sautent ce numéro
    p2 = Parametres(temps_limite=1, emplacements_indisponibles=[1, 2])
    res = opt.optimiser(lot[:3], p2)
    assert [pal.emplacements for pal in res.palettes][0] == [3]


def test_le_notebook_s_execute_sans_accroche_par_defaut():
    """Sans règle du projet, aucune accroche n'est branchée : le code du notebook s'exécute seul (même vitesse)."""
    lot = [Colis(f"c{i}", 60, 40, 40, 30) for i in range(6)]
    for kw, attendu in (({"gabarit_actif": False}, False), ({"gabarit_actif": False, "facteur_masse": 1}, True), ({}, True)):
        p = Parametres(temps_limite=1, **kw)
        ctx = notebook_cdp.Contexte(opt._preparer(lot, p)[0], p, R)
        with ctx.actif():
            assert (notebook_cdp.HOOKS.regles is not None) is attendu
    lot[0].fragile = True
    p = Parametres(temps_limite=1, gabarit_actif=False)
    with notebook_cdp.Contexte(opt._preparer(lot, p)[0], p, R).actif():
        assert notebook_cdp.HOOKS.regles is not None                   # un colis fragile exige la règle
