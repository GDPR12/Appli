"""Nouveautés de CDP_8 côté serveur : priorité, destination, colis non gerbables, munitions, TRIPAL exclusive, cargo list
brute (et .ods), plusieurs avions et ajout de colis sans recalcul."""

import io
import zipfile

import pytest

from palettiseur import api, fichiers, flotte
from palettiseur.geometrie import fautes_munitions
from palettiseur.import_cargo import lire_manifeste
from palettiseur.lecteur_xlsx import lire_classeur
from palettiseur.modeles import Colis, Palette, Parametres, Placement, Resultat, priorite_valide
from palettiseur.optimisation import optimiser
from palettiseur.verification import verifier

ENTETE_BRUTE = ['ATR #', 'Departure', 'Arrival', 'Quantity', 'Outer Packing', 'Description of Contents', 'Weight (Kg)',
                'Length (cm)', 'Width (cm)', 'Height (cm)', 'Cargo Nat Ref 1', 'Cargo Nat Ref 2', 'Sensitive Item',
                'Beneficiary', 'Credit Code']
LIGNES_BRUTES = [
    ['FRA 1', 'LFOJ', 'GOOY', 2, 'Box, Wood', 'PIECES DETACHEES', 20, 60, 40, 30, 'DAT1', 'SN0001', 'N', 'X', 'Y'],
    ['FRA 1', 'LFOJ', 'DIAP', 1, 'Carton', 'FUSIL HK416 ARME', 15, 120, 30, 20, 'DAT2', 'SN0002', 'N', 'X', 'Y'],
]
SOUTE_FERMEE = [1, 2, 3, 4, 5, 6, 7]


def erreurs(res, code=None):
    return [m for m in verifier(res) if m.niveau == "erreur" and (code is None or m.code == code)]


# --------------------------------------------------------------------------------------------- caractéristiques

def test_priorites_et_valeurs_par_defaut():
    assert [priorite_valide(v) for v in ("AOG", "immédiat", "Urgent", "routine", 2, "3", None, "?")] == [1, 2, 3, 4, 2, 3, 4, 4]
    c = Colis.depuis_dict({"numero": "A", "longueur": 10, "largeur": 10, "hauteur": 10, "masse": 1})
    assert (c.priorite, c.destination, c.non_gerbable, c.munition) == (4, "", False, False)
    p = Parametres()
    assert p.regrouper_par_destination and p.regrouper_par_priorite and p.regrouper_par_dat


def test_csv_garde_les_nouvelles_caracteristiques():
    c = Colis("A", 50, 40, 30, 10, priorite=1, destination="GOOY", non_gerbable=True, munition=True)
    relus, avert = fichiers.lire_csv(fichiers.ecrire_csv([c]))
    assert avert == [] and len(relus) == 1
    r = relus[0]
    assert (r.priorite, r.destination, r.non_gerbable, r.munition) == (1, "GOOY", True, True)


# --------------------------------------------------------------------------------------------- cargo list brute et .ods

def classeur_brut(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(ENTETE_BRUTE)
    for ligne in LIGNES_BRUTES:
        ws.append(ligne)
    chemin = tmp_path / "brute.xlsx"
    wb.save(chemin)
    return chemin.read_bytes()


def test_cargo_list_brute_convertie(tmp_path):
    lu = lire_manifeste(classeur_brut(tmp_path), "brute")
    assert lu["resume"]["format"] == "brute" and lu["resume"]["destinations"] == ["DIAP", "GOOY"]
    a, b = lu["colis"]
    assert (a["destination"], a["quantite"], a["priorite"], a["classe"], a["emballage"]) == ("GOOY", 2, 4, "", "bois")
    assert a["dat"] == "DAT1" and "PIECES DETACHEES" in a["commentaire"]
    assert b["classe"] == "ARME"                                     # mots-clés ARME / SECU, comme la liste modifiée
    assert lire_manifeste(classeur_brut(tmp_path))["resume"]["format"] == "brute"      # reconnue d'office


def test_lecture_ods():
    """Classeur OpenDocument minimal (content.xml) : cellules répétées et texte."""
    contenu = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">
<office:body><office:spreadsheet><table:table table:name="Feuil1">
<table:table-row><table:table-cell office:value-type="string"><text:p>Arrival</text:p></table:table-cell>
<table:table-cell office:value-type="float" office:value="12.5"><text:p>12,5</text:p></table:table-cell></table:table-row>
<table:table-row><table:table-cell table:number-columns-repeated="2" office:value-type="string"><text:p>x</text:p></table:table-cell></table:table-row>
</table:table></office:spreadsheet></office:body></office:document-content>"""
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
        z.writestr("content.xml", contenu)
    feuilles = lire_classeur(tampon.getvalue())
    assert feuilles["Feuil1"][0][:2] == ["Arrival", 12.5] and feuilles["Feuil1"][1][:2] == ["x", "x"]


# --------------------------------------------------------------------------------------------- munitions, TRIPAL, destination

def test_fautes_munitions():
    sol = (0, 0, 0, 10, 10, 10, True)
    assert fautes_munitions([sol, (0, 0, 10, 10, 10, 20, True)]) == []                 # munition sur munition
    assert fautes_munitions([sol, (0, 0, 10, 10, 10, 20, False)]) == [(0, "dessus")]   # rien d'autre au-dessus
    assert fautes_munitions([(0, 0, 0, 10, 10, 10, False), (0, 0, 10, 10, 10, 20, True)]) == [(1, "appui")]


def _palette(placements, params, type_=None):
    t = type_ or params.types_palettes()[0]
    return Palette(1, t, placements, "soute", [1])


def test_verification_munition_tripal_destination():
    p = Parametres()
    mun = Colis("M", 40, 40, 40, 10, munition=True)
    autre = Colis("A", 40, 40, 40, 10)
    res = Resultat([_palette([Placement(mun, 0, 0, 0, 40, 40, 40), Placement(autre, 0, 0, 40, 40, 40, 40)], p)], [], p)
    assert erreurs(res, "munition")
    tripal = next(t for t in Parametres(autoriser_tripal=True).types_palettes() if t.positions == 3)
    deux = [Placement(Colis("T1", 600, 100, 50, 50), 0, 0, 0, 100, 600, 50), Placement(Colis("T2", 40, 40, 40, 5), 150, 0, 0, 40, 40, 40)]
    res = Resultat([Palette(1, tripal, deux, "soute", [1, 2, 3])], [], p)
    assert erreurs(res, "tripal")
    g, d = Colis("G", 40, 40, 40, 10, destination="GOOY"), Colis("D", 40, 40, 40, 10, destination="DIAP")
    res = Resultat([_palette([Placement(g, 0, 0, 0, 40, 40, 40), Placement(d, 100, 0, 0, 40, 40, 40)], p)], [], p)
    assert erreurs(res, "destination")


def test_le_calcul_respecte_munitions_et_destinations():
    colis = [Colis(f"m{i}", 50, 40, 30, 20, munition=True, destination="GOOY") for i in range(3)]
    colis += [Colis(f"c{i}", 60, 50, 40, 30, destination="GOOY" if i % 2 else "DIAP") for i in range(10)]
    res = optimiser(colis, Parametres(temps_limite=1))
    assert not res.non_places and erreurs(res) == []
    for pal in res.palettes:
        assert len({q.colis.destination for q in pal.placements}) == 1          # une destination par palette


# --------------------------------------------------------------------------------------------- plusieurs avions

def gros_colis():
    """Six colis de 2 x 2 m : deux par palette, soit trois palettes ; priorités AOG, urgent et routine."""
    return [Colis(f"G{i}", 200, 200, 120, 300, priorite=p, destination="GOOY") for i, p in enumerate([1, 4, 3, 1, 4, 3])]


def params_avion():
    return Parametres(temps_limite=1, emplacements_indisponibles=SOUTE_FERMEE, gabarit_actif=False)


def test_estimation_du_nombre_d_avions():
    est = flotte.estimer(gros_colis(), params_avion(), duree=5)
    assert est["avions"] == 2 and est["emplacements_par_avion"] == 2 and est["destinations"] == ["GOOY"]
    assert "avion" in est["texte"]


def test_repartition_par_priorite_entre_deux_avions():
    sortie = flotte.optimiser_flotte(gros_colis(), params_avion(), [{}, {}])
    assert sortie["excedent"] == [] and len(sortie["avions"]) == 2
    prio = [sorted(q.colis.priorite for pal in a["resultat"].palettes for q in pal.placements) for a in sortie["avions"]]
    assert prio == [[1, 1, 3, 3], [4, 4]]                                           # AOG et urgent d'abord
    for a in sortie["avions"]:
        assert erreurs(a["resultat"]) == []


def test_excedent_et_avion_inutile():
    sortie = flotte.optimiser_flotte(gros_colis(), params_avion(), [{}])
    assert sorted(c.priorite for c in sortie["excedent"]) == [4, 4]                  # les moins prioritaires restent
    assert [m for _, m in sortie["avions"][0]["resultat"].non_places] == [flotte.MOTIF_EXCEDENT] * 2
    petit = [Colis("P", 50, 50, 50, 10)]
    sortie = flotte.optimiser_flotte(petit, params_avion(), [{}, {}])
    assert len(sortie["avions"]) == 1 and "n'ont pas servi" in sortie["journal"][0]


def test_ajout_sans_recalcul():
    res = api.lancer_flotte([c.vers_dict() for c in gros_colis()[:4]], params_avion().vers_dict(), [{}])
    avant = [len(p["placements"]) for p in res["avions"][0]["palettes"]]
    # un petit colis tient sur une palette existante
    rep = api.ajouter_colis(res["avions"], [{"numero": "N1", "longueur": 30, "largeur": 20, "hauteur": 20, "masse": 5,
                                             "destination": "GOOY"}])
    assert rep["ajout"]["places"] == 1 and not rep["ajout"]["nouvel_avion"]
    assert sum(len(p["placements"]) for p in rep["avions"][0]["palettes"]) == sum(avant) + 1
    # deux gros colis de plus : plus d'emplacement libre, il faudrait un avion de plus
    rep = api.ajouter_colis(rep["avions"], [{"numero": f"X{i}", "longueur": 200, "largeur": 200, "hauteur": 200,
                                             "masse": 300, "destination": "GOOY"} for i in range(2)])
    assert rep["ajout"]["nouvel_avion"] and rep["ajout"]["excedent"] >= 1
