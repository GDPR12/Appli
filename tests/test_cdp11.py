"""Nouveautés de CDP_11 et de cette version : regroupements obligatoires par priorité et par DAT partout dans
l'application (jamais relâchés), retrait d'un colis supprimé ou modifié après un calcul (sa palette seule est
recalculée, les autres ne changent pas)."""

import copy
import json
import time

from palettiseur import api, dat, flotte, optimisation as opt
from palettiseur.iata import regles
from palettiseur.modeles import Colis, Palette, Parametres, Placement
from palettiseur.verification import verifier

R = regles()


def erreurs(res):
    return [m for m in verifier(res) if m.niveau == "erreur"]


def palette(numero, emplacement, colis_et_positions, params):
    t = params.type_emplacement(emplacement)
    pal = Palette(numero, t, [], params.zone_emplacement(emplacement), [emplacement])
    for c, (x, y, z) in colis_et_positions:
        pal.placements.append(Placement(c, x, y, z, c.longueur, c.largeur, c.hauteur))
    return pal


# --------------------------------------------------------------------------- moteur : rien n'est relâché

def test_sans_placement_conforme_rien_n_est_relache():
    """Huit colis non gerbables et fragiles (rien dessus), un seul DAT : la borne démontrable est d'une palette, mais
    seuls quatre tiennent au sol. Le notebook ne trouve aucun placement conforme ; l'application ne relâche pas le
    regroupement : le moteur de relais applique les mêmes obligations et laisse quatre colis non placés, avec le motif."""
    lot = [Colis(f"F{i}", 100, 100, 50, 20, fragile=True, non_gerbable=True, dat="DF") for i in range(8)]
    p = Parametres(temps_limite=2)
    assert [(o.nom, o.limite) for o in dat.obligations(lot, p)] == [("Priorité 4 (sans destination)", 1),
                                                                     ("DAT DF (sans destination)", 1)]
    res = opt.optimiser(lot, p)
    texte = res.journal[0]["texte"]
    assert "aucun placement conforme" in texte and "rien n'est relâché" in texte and res.moteur == "heuristique"
    assert len(res.palettes) == 1 and len(res.palettes[0].placements) == 4
    assert len(res.non_places) == 4 and all(m.startswith(opt.MOTIF_REGROUPEMENT) for _, m in res.non_places)
    assert "DAT DF (sans destination) déjà sur 1 palette(s), maximum 1" in res.non_places[0][1]
    assert not [m for m in verifier(res) if m.code == "regroupement"]
    assert {m.code for m in erreurs(res)} == {"non_place"}


def test_le_moteur_de_relais_applique_les_obligations():
    """BIPAL (hors notebook) : le moteur de relais garde chaque DAT sur sa limite de palettes."""
    lot = [Colis("long", 300, 80, 60, 100, dat="L")] + [Colis(f"d{i}", 60, 40, 40, 30, dat=f"D{i % 3}") for i in range(9)]
    res = opt.optimiser(lot, Parametres(temps_limite=1))
    assert res.moteur == "heuristique" and "Regroupements obligatoires (CDP_11)" in res.journal[0]["texte"]
    assert not [m for m in verifier(res) if m.code == "regroupement"]
    par_dat = {}
    for pal in res.palettes:
        for pl in pal.placements:
            par_dat.setdefault(pl.colis.dat, set()).add(pal.numero)
    assert all(len(v) == 1 for v in par_dat.values())


# --------------------------------------------------------------------------- répartition entre avions

def test_un_dat_indivisible_n_est_pas_coupe_entre_deux_avions():
    """Un seul emplacement libre : le gros colis prioritaire y va ; X1 tiendrait à côté de lui mais pas X2, du même DAT.
    Le DAT (limite d'une palette) part entier dans l'avion suivant au lieu d'être coupé."""
    p = Parametres(emplacements_indisponibles=list(range(2, 10)))
    gros = Colis("gros", 224, 200, 250, 100, priorite=1, non_gerbable=True)
    x1 = Colis("X1", 70, 70, 70, 10, priorite=2, dat="X", non_gerbable=True)
    x2 = Colis("X2", 100, 100, 100, 10, priorite=2, dat="X", non_gerbable=True)
    selection, reste = flotte.selection_avion([gros, x1, x2], p, R)
    assert [c.numero for c in selection] == ["gros"] and [c.numero for c in reste] == ["X1", "X2"]


# --------------------------------------------------------------------------- ajout sans recalcul

def test_ajout_sans_recalcul_respecte_le_dat():
    """Le DAT D est déjà sur la palette 1 (limite 1 : sa masse tient sur une palette) : un colis du DAT D y va s'il y
    tient, même si la palette 2 est plus basse ; sinon (charge maximale atteinte) il reste non placé, avec le motif, au
    lieu d'ouvrir une palette ou d'aller sur la palette 2."""
    p = Parametres(regrouper_par_priorite=False)

    def plan():
        a = Colis("a", 100, 100, 100, 4000, dat="D")
        f = Colis("f", 60, 40, 40, 300, dat="Z")
        return palette(1, 1, [(a, (0, 0, 0)), (f, (100, 0, 0))], p)

    avions = [(p, [plan(), palette(2, 2, [(Colis("b", 60, 40, 20, 10, dat="E"), (0, 0, 0))], p)])]
    petit = Colis("n1", 60, 40, 20, 10, dat="D")
    lourd = Colis("n2", 60, 40, 20, 400, dat="D")                        # 4 710 kg sur la palette 1 : trop
    autre = Colis("n3", 60, 40, 20, 10, dat="F")
    assert [o.limite for o in dat.obligations([pl.colis for pl in avions[0][1][0].placements] + [petit, lourd], p)
            if o.nom.startswith("DAT D")] == [1]
    bilan = flotte.ajouter_sans_recalcul(avions, [petit, lourd, autre], R)
    assert [(c.numero, k, n) for c, k, n in bilan["places"]] == [("n1", 0, 1), ("n3", 0, 2)]
    assert [c.numero for c, _ in bilan["non_places"]] == ["n2"]
    motif = bilan["non_places"][0][1]
    assert motif.startswith(opt.MOTIF_REGROUPEMENT) and "DAT D (sans destination) déjà sur 1 palette(s), maximum 1" in motif
    assert not bilan["nouvelles_palettes"] and not bilan["excedent"]
    # sans le regroupement par DAT, le colis lourd ouvre une nouvelle palette
    p2 = Parametres(regrouper_par_priorite=False, regrouper_par_dat=False)
    bilan2 = flotte.ajouter_sans_recalcul([(p2, [plan()])], [Colis("n2", 60, 40, 20, 400, dat="D")], R)
    assert not bilan2["places"] and [(c.numero, n) for c, _, n in bilan2["nouvelles_palettes"]] == [("n2", 2)]


def test_placement_optimise_respecte_le_dat():
    """Un colis dont le DAT occupe déjà sa limite de palettes ne va pas sur une nouvelle palette ; les autres colis
    sont placés sur de nouvelles palettes, la palette existante ne change pas."""
    p = Parametres(regrouper_par_priorite=False, temps_limite=2)
    a = Colis("a", 60, 40, 40, 20, dat="D")
    p1 = palette(1, 1, [(a, (0, 0, 0))], p)
    avant = [(pl.colis.numero, pl.x, pl.y, pl.z) for pl in p1.placements]
    avions = [(p, [p1])]
    nouveaux = [Colis("n1", 60, 40, 40, 20, dat="D"), Colis("g1", 60, 40, 40, 20, dat="G"),
                Colis("g2", 60, 40, 40, 20, dat="G")]
    bilan = flotte.placer_en_optimisant(avions, nouveaux, R)
    assert [c.numero for c, _, _ in bilan["non_places"]] == ["n1"]
    assert "nouvelle palette est interdite" in bilan["non_places"][0][1]
    assert sorted(c.numero for c, _, _ in bilan["nouvelles_palettes"]) == ["g1", "g2"]
    assert bilan["palettes"] == {0: [2]}                                     # un DAT, une palette
    assert [(pl.colis.numero, pl.x, pl.y, pl.z) for pl in avions[0][1][0].placements] == avant


# --------------------------------------------------------------------------- retrait d'un colis après un calcul

def plan_deux_palettes():
    """Deux DAT lourds : 4,2 t chacun, une palette par DAT."""
    colis = [dict(numero=f"A{i}", longueur=100, largeur=80, hauteur=60, masse=1400, dat="A") for i in range(3)]
    colis += [dict(numero=f"B{i}", longueur=100, largeur=80, hauteur=60, masse=1400, dat="B") for i in range(3)]
    return api.lancer_flotte(colis, {"temps_limite": 2}, [{}])["avions"]


def test_retirer_un_colis_recalcule_sa_palette_seule():
    avions = plan_deux_palettes()
    pals = avions[0]["palettes"]
    assert len(pals) == 2 and not avions[0]["non_places"]
    pa = next(q for q in pals if q["placements"][0]["colis"]["dat"] == "A")
    pb = next(q for q in pals if q is not pa)
    rep = api.retirer_colis(copy.deepcopy(avions), ["A1"])
    apres = rep["avions"][0]
    assert rep["retrait"]["retires"] == 1
    assert rep["retrait"]["palettes"] == [{"avion": 1, "palette": pa["numero"], "mode": "recalculee"}]
    nouvelle_a = next(q for q in apres["palettes"] if q["numero"] == pa["numero"])
    assert sorted(q["colis"]["numero"] for q in nouvelle_a["placements"]) == ["A0", "A2"]
    assert nouvelle_a["emplacements"] == pa["emplacements"]
    # l'autre palette n'a pas changé du tout
    assert json.dumps(next(q for q in apres["palettes"] if q["numero"] == pb["numero"]), sort_keys=True) == \
        json.dumps(pb, sort_keys=True)
    assert not [m for m in apres["verification"] if m["niveau"] == "erreur"]
    assert "palette" in apres["journal"][-1]["texte"] and "Les autres palettes n'ont pas changé" in apres["journal"][-1]["texte"]


def test_retirer_tous_les_colis_d_une_palette_la_supprime():
    avions = plan_deux_palettes()
    pb = next(q for q in avions[0]["palettes"] if q["placements"][0]["colis"]["dat"] == "B")
    rep = api.retirer_colis(avions, ["B0", "B1", "B2"])
    assert rep["retrait"]["palettes"] == [{"avion": 1, "palette": pb["numero"], "mode": "vide"}]
    assert [q["numero"] for q in rep["avions"][0]["palettes"]] == [n for n in (1, 2) if n != pb["numero"]]


def test_colis_modifie_retire_et_remis_parmi_les_non_places():
    """Un colis modifié quitte sa palette et rejoint les non placés de son avion, avec ses nouvelles valeurs et le motif ;
    l'ancien motif d'un colis non placé est remplacé."""
    avions = plan_deux_palettes()
    modifie = dict(numero="A1", longueur=100, largeur=80, hauteur=60, masse=900, dat="A")
    rep = api.retirer_colis(avions, ["A1"], [modifie])
    apres = rep["avions"][0]
    assert [(n["colis"]["numero"], n["colis"]["masse"], n["motif"]) for n in apres["non_places"]] == [
        ("A1", 900, api.MOTIF_MODIFIE)]
    assert not any(q["colis"]["numero"] == "A1" for pal in apres["palettes"] for q in pal["placements"])
    # il peut ensuite être replacé sans recalcul, sur la palette de son DAT (limite 1)
    ajout = api.ajouter_colis(rep["avions"], [modifie])
    pal_a = next(q for q in ajout["avions"][0]["palettes"] if any(x["colis"]["dat"] == "A" for x in q["placements"]))
    assert ajout["ajout"]["places"] == 1 and any(x["colis"]["numero"] == "A1" for x in pal_a["placements"])
    assert not ajout["avions"][0]["non_places"]


def test_retrait_en_arriere_plan():
    avions = plan_deux_palettes()
    dem = api.demarrer_retrait(avions, ["B2"])
    for _ in range(600):
        e = api.etat_optimisation(dem["id"])
        if e["etat"] != "en_cours":
            break
        time.sleep(0.1)
    assert e["etat"] == "termine", e.get("erreur")
    assert e["resultat"]["retrait"]["retires"] == 1
    assert sum(len(p["placements"]) for p in e["resultat"]["avions"][0]["palettes"]) == 5


def test_le_moteur_de_relais_respecte_les_caracteristiques_propres_des_emplacements():
    """Quand le notebook ne trouve aucun placement conforme, le moteur de relais prend le relais : une palette ne va que
    sur un emplacement dont elle respecte la charge (ici l'emplacement 1, réglé à 900 kg, reste libre)."""
    p = Parametres(temps_limite=1, palettes_identiques=False, emplacements_modifies={"1": {"masse_max": 900}})
    res = opt.optimiser([Colis(f"A-{i + 1}", 100, 100, 100, 400) for i in range(12)], p)
    assert all(pal.masse <= p.type_emplacement(pal.emplacements[0]).masse_max for pal in res.palettes)
    assert 1 not in [n for pal in res.palettes for n in pal.emplacements] and not res.non_places
    assert erreurs(res) == []
