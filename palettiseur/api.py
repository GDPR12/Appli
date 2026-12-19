"""Fonctions de haut niveau appelées par le serveur (ou par un script)."""

from __future__ import annotations

import base64
import csv
import binascii
import json
import threading
import time
import traceback
import uuid

from . import avion, fichiers, flotte, import_cargo
from .emballages import emballages
from .coloriage import heat_map
from .geometrie import cotes_bord, cotes_visibles
from .lecteur_xlsx import ErreurXlsx
from .iata import classe as classe_de, description_classes, regles
from .indicateurs import indicateurs_etat, indicateurs_palette
from .modeles import Colis, Parametres, Resultat
from .optimisation import optimiser
from .ressources import chemin_donnees
from .verification import verifier


def configuration() -> dict:
    """Données statiques pour l'interface : classes, règles, paramètres par défaut."""
    r = regles()
    return {
        "classes": description_classes(),
        "incompatibilites": r.matrice(),
        "parametres": Parametres().vers_dict(),
        "versions_avion": [{"passagers_max": p, "palettes": n} for p, n in avion.VERSIONS],
        "exemples": EXEMPLES,
        "emballages": emballages().description(),
        "memo": memo(),
    }


def memo() -> dict:
    """Mémos du bouton « Mémo » : le tableau IATA 9.3.A appliqué par le calcul (``data/iata_9_3_A.json``) et les codes
    OACI des aéroports (``data/codes_oaci.json``)."""
    with open(chemin_donnees("iata_9_3_A.json"), encoding="utf-8") as f:
        iata = json.load(f)
    with open(chemin_donnees("codes_oaci.json"), encoding="utf-8") as f:
        oaci = json.load(f)
    return {"iata": {"colonnes": iata["colonnes"], "incompatibilites": iata["incompatibilites"]},
            "oaci": {"metropole": oaci["metropole"], "hors_metropole": oaci["hors_metropole"]}}


EXEMPLES = [
    {"cle": "cargo", "titre": "CARGO – manifeste Excel (54 colis)",
     "description": "Le manifeste CARGO.xlsx importé : numéros de série, 14 armes, 10 pièces de sécurité, 5 matières "
                    "dangereuses (classes 9, 3 et 2.2)."},
    {"cle": "cdp", "titre": "CDP – 54 colis du notebook",
     "description": "Les 54 colis de la cellule 2 du notebook (numéros à 4 chiffres, DAT, catégories A et B) avec ses "
                    "paramètres (CDP_11), sans le gabarit de la palette 8."},
    {"cle": "iata", "titre": "Mixte – matières dangereuses, armement et BIPAL",
     "description": "Liste variée : classes IATA incompatibles, armement, fragiles et un colis de 3 m."},
]


def colis_depuis_liste(liste: list[dict]) -> list[Colis]:
    """Convertit la liste JSON de l'interface en colis, en développant les quantités."""
    colis: list[Colis] = []
    for d in liste:
        quantite = int(float(d.get("quantite", 1) or 1))
        base = Colis.depuis_dict(d)
        if quantite <= 1:
            colis.append(base)
        else:
            for k in range(1, quantite + 1):
                copie = Colis.depuis_dict(d)
                copie.numero = f"{base.numero}-{k}"
                colis.append(copie)
    return colis


def _palettes_dict(palettes, params: Parametres) -> list[dict]:
    res = []
    for pal in palettes:
        d = pal.vers_dict(*params.plateau_physique(pal.type))
        d["gabarit"] = next((g for g in (params.gabarit(n) for n in pal.emplacements) if g), None)   # palette 8 (rampe)
        for placement, dict_placement in zip(pal.placements, d["placements"]):
            if classe_de(placement.colis.classe).visible:
                # côtés d'où l'étiquette est visible, et bord contre lequel le colis est posé (sur l'axe des côtés)
                axe = pal.type.axe_cotes
                dict_placement["acces_iata"] = list(cotes_visibles(placement, pal.placements, axe))
                dict_placement["bord_iata"] = list(cotes_bord(placement, pal.type.etendue_cotes, params.jeu_contact, axe))
        d["indicateurs"] = indicateurs_palette(pal)
        res.append(d)
    return res


def _etat_dict(palettes, resultat: Resultat) -> dict:
    """Palettes, vérification et bilan d'un état du pipeline (mêmes règles que la solution finale)."""
    etat = Resultat(palettes, resultat.non_places, resultat.parametres)
    return {"palettes": _palettes_dict(palettes, resultat.parametres),
            "verification": [m.vers_dict() for m in verifier(etat)], "bilan": avion.bilan(etat),
            "indicateurs": indicateurs_etat(palettes)}


def resultat_vers_dict(resultat: Resultat) -> dict:
    params = resultat.parametres
    finale = _etat_dict(resultat.palettes, resultat)
    etapes = []
    for e in resultat.etapes:
        item = {"cle": e.cle, "titre": e.titre, "description": e.description,
                "nombre_palettes": len(e.palettes), "positions": sum(p.type.positions for p in e.palettes),
                "somme_hauteurs": round(sum(p.hauteur for p in e.palettes), 1)}
        if e.cle != "finale":
            item.update(_etat_dict(e.palettes, resultat))
        else:
            item["indicateurs"] = finale["indicateurs"]
        etapes.append(item)
    return {
        "statut": resultat.statut,
        "moteur": resultat.moteur,
        "duree": round(resultat.duree, 2),
        "iterations": resultat.iterations,
        "parametres": params.vers_dict(),
        "palettes": finale["palettes"],
        "non_places": [{"colis": c.vers_dict(), "motif": m} for c, m in resultat.non_places],
        "verification": finale["verification"],
        "bilan": finale["bilan"],
        "indicateurs": finale["indicateurs"],
        "heat_map": heat_map(resultat.palettes),
        "etapes": etapes,
        "journal": resultat.journal,
    }


def lancer_optimisation(liste_colis: list[dict], parametres: dict | None, progression=None) -> dict:
    params = Parametres.depuis_dict(parametres)
    colis = colis_depuis_liste(liste_colis)
    return resultat_vers_dict(optimiser(colis, params, progression=progression))


def _avion_vers_dict(avion_: dict) -> dict:
    d = resultat_vers_dict(avion_["resultat"])
    d["nom"], d["reglages"] = avion_["nom"], avion_["reglages"]
    return d


def lancer_flotte(liste_colis: list[dict], parametres: dict | None, avions: list[dict] | None = None,
                  progression=None) -> dict:
    """Calcul sur un ou plusieurs avions (réglages propres de chacun dans ``avions``) : ``{"avions": [résultat de
    chaque avion, avec "nom" et "reglages"], "excedent": [colis sans place], "journal": [texte]}``."""
    params = Parametres.depuis_dict(parametres)
    colis = colis_depuis_liste(liste_colis)
    sortie = flotte.optimiser_flotte(colis, params, avions or [{}], progression=progression)
    return {"avions": [_avion_vers_dict(a) for a in sortie["avions"]],
            "excedent": [c.vers_dict() for c in sortie["excedent"]], "journal": sortie["journal"]}


def estimer_avions(liste_colis: list[dict], parametres: dict | None) -> dict:
    """Calcul sommaire du nombre d'avions (volume, destinations, construction rapide) et réglages par défaut."""
    params = Parametres.depuis_dict(parametres)
    estimation = flotte.estimer(colis_depuis_liste(liste_colis), params)
    estimation["reglages"] = flotte.reglages_avion(params)
    return estimation


def _etats_avions(avions: list[dict]) -> list[tuple[Parametres, list]]:
    """Paramètres et palettes de chaque avion d'un résultat renvoyé par l'interface."""
    etats = []
    for a in avions:
        params = Parametres.depuis_dict(a.get("parametres"))
        etats.append((params, flotte.palettes_depuis_dicts(a.get("palettes", []), params)))
    return etats


def _avions_completes(avions: list[dict], etats: list, numeros: set[str], non_places: dict[int, list],
                      journal: dict[int, dict]) -> list[dict]:
    """Résultats mis à jour après un ajout : palettes complétées, colis ``numeros`` retirés des anciens non placés
    (ils viennent d'être replacés), nouveaux non placés et entrée de journal de chaque avion, étape finale recalculée."""
    sortie = []
    for k, (a, (params, palettes)) in enumerate(zip(avions, etats)):
        anciens = [(Colis.depuis_dict(n["colis"]), n["motif"]) for n in a.get("non_places", [])
                   if n["colis"].get("numero") not in numeros]
        entrees = list(a.get("journal", [])) + ([journal[k]] if k in journal else [])
        res = Resultat(palettes, anciens + non_places.get(k, []), params, a.get("duree", 0.0), a.get("iterations", 0),
                       a.get("moteur", "notebook"), a.get("statut", "ok"), [], entrees)
        d = resultat_vers_dict(res)
        etapes = [e for e in a.get("etapes", []) if e.get("cle") != "finale"]
        finale = next((e for e in a.get("etapes", []) if e.get("cle") == "finale"), None)
        if finale is not None:
            etapes.append(dict(finale, nombre_palettes=len(palettes), indicateurs=d["indicateurs"],
                               positions=sum(p.type.positions for p in palettes),
                               somme_hauteurs=round(sum(p.hauteur for p in palettes), 1)))
        d["etapes"] = etapes
        d["nom"], d["reglages"] = a.get("nom", f"Avion {k + 1}"), a.get("reglages") or flotte.reglages_avion(params)
        sortie.append(d)
    return sortie


def ajouter_colis(avions: list[dict], liste_colis: list[dict]) -> dict:
    """Ajoute des colis à un résultat sans refaire le calcul. ``avions`` : les résultats de chaque avion tels que
    l'interface les a reçus. Retourne les résultats mis à jour et le bilan de l'ajout (``nouvel_avion`` : il faudrait
    un avion de plus, l'interface propose alors de relancer l'optimisation). Des colis déjà dans la liste (non placés
    par le calcul) peuvent être envoyés : ils quittent alors la liste des non placés de leur avion."""
    if not avions:
        raise ValueError("aucun calcul à compléter : confectionnez d'abord les palettes")
    nouveaux = colis_depuis_liste(liste_colis)
    etats = _etats_avions(avions)
    bilan = flotte.ajouter_sans_recalcul(etats, nouveaux)
    journal = {}
    for k in range(len(avions)):
        ajoutes = [c.numero for c, j, _ in bilan["places"] + bilan["nouvelles_palettes"] + bilan["excedent"] if j == k]
        if ajoutes:
            journal[k] = {"phase": 6, "titre": "Colis ajoutés sans recalcul", "duree": 0.0, "ignoree": False,
                          "texte": f"{len(ajoutes)} colis ajouté(s) là où ils tiennent : {', '.join(ajoutes)}."}
    sortie = _avions_completes(avions, etats, {c.numero for c in nouveaux}, {len(avions) - 1: bilan["non_places"]},
                               journal)
    resume = {"places": len(bilan["places"]), "nouvelles_palettes": len(bilan["nouvelles_palettes"]),
              "excedent": len(bilan["excedent"]), "non_places": len(bilan["non_places"]),
              "nouvel_avion": bilan["nouvel_avion"],
              "detail": [{"colis": c.numero, "avion": j + 1, "palette": n, "mode": mode,
                          "motif": bilan["motifs"].get(c.numero, "")}
                         for mode in ("places", "nouvelles_palettes", "excedent") for c, j, n in bilan[mode]]}
    return {"avions": sortie, "ajout": resume}


def placer_en_optimisant(avions: list[dict], liste_colis: list[dict], progression=None) -> dict:
    """Place des colis sur de nouvelles palettes confectionnées par la méthode du notebook, sur les emplacements libres
    des avions calculés ; les palettes déjà calculées ne changent pas. Même réponse que ``ajouter_colis``."""
    if not avions:
        raise ValueError("aucun calcul à compléter : confectionnez d'abord les palettes")
    nouveaux = colis_depuis_liste(liste_colis)
    etats = _etats_avions(avions)
    bilan = flotte.placer_en_optimisant(etats, nouveaux, progression=progression)
    non_places: dict[int, list] = {}
    for c, motif, k in bilan["non_places"]:
        non_places.setdefault(k, []).append((c, motif))
    journal = {}
    for k, numeros in bilan["palettes"].items():
        n = sum(1 for _, j, _ in bilan["nouvelles_palettes"] if j == k)
        if numeros:
            journal[k] = {"phase": 6, "titre": "Colis placés en optimisant", "duree": round(bilan["duree"], 2),
                          "ignoree": False,
                          "texte": (f"{n} colis sur {len(numeros)} nouvelle(s) palette(s) "
                                    f"({', '.join(f'P{x}' for x in numeros)}), confectionnée(s) par la méthode du "
                                    "notebook sur les emplacements libres ; les palettes déjà calculées n'ont pas "
                                    "changé.")}
    sortie = _avions_completes(avions, etats, {c.numero for c in nouveaux}, non_places, journal)
    resume = {"places": len(bilan["nouvelles_palettes"]),
              "nouvelles_palettes": sum(len(v) for v in bilan["palettes"].values()),
              "excedent": 0, "non_places": len(bilan["non_places"]), "nouvel_avion": False,
              "duree": round(bilan["duree"], 2),
              "detail": [{"colis": c.numero, "avion": j + 1, "palette": n, "mode": "nouvelles_palettes", "motif": ""}
                         for c, j, n in bilan["nouvelles_palettes"]]
                        + [{"colis": c.numero, "avion": k + 1, "palette": None, "mode": "non_places", "motif": motif}
                           for c, motif, k in bilan["non_places"]]}
    return {"avions": sortie, "ajout": resume}


MOTIF_MODIFIE = ("caractéristiques modifiées après le calcul : retiré de sa palette, à replacer (choix en tête des "
                 "colis non placés)")


def retirer_colis(avions: list[dict], numeros: list[str], a_replacer: list[dict] | None = None,
                  progression=None) -> dict:
    """Retire des colis (numéros d'unités) d'un résultat : chaque palette qui les portait est confectionnée de nouveau,
    seule, sans eux, par la méthode du notebook ; les autres palettes ne changent pas. Les colis retirés quittent aussi
    les non placés. ``a_replacer`` : colis modifiés (unités, avec leurs nouvelles caractéristiques) à remettre parmi les
    non placés de l'avion où ils étaient, avec le motif ``MOTIF_MODIFIE``. Retourne les résultats mis à jour et le bilan
    du retrait."""
    if not avions:
        raise ValueError("aucun calcul à modifier")
    numeros = {str(n) for n in numeros}
    etats = _etats_avions(avions)
    bilan = flotte.retirer_colis(etats, numeros, progression=progression)
    avion_de = {n: k for n, k, _ in bilan["retires"]}
    for k, a in enumerate(avions):
        for n in a.get("non_places", []):
            avion_de.setdefault(n["colis"].get("numero"), k)
    modifies = colis_depuis_liste(a_replacer or [])
    non_places: dict[int, list] = {}
    for c in modifies:
        base = c.numero.rsplit("-", 1)[0]
        k = avion_de.get(c.numero, next((j for n, j in avion_de.items() if n.rsplit("-", 1)[0] == base),
                                        len(avions) - 1))
        non_places.setdefault(k, []).append((c, MOTIF_MODIFIE))
    journal = {}
    modes = {"recalculee": "confectionnée de nouveau, seule, par la méthode du notebook",
             "retrait": "disposition gardée (le recalcul de la palette seule n'a pas abouti)", "vide": "vide, retirée"}
    for k in range(len(avions)):
        retires = sorted({n for n, j, _ in bilan["retires"] if j == k})
        if retires:
            palettes = "; ".join(f"palette {num} {modes[mode]}" for j, num, mode in bilan["palettes"] if j == k)
            journal[k] = {"phase": 6, "titre": "Colis retirés après le calcul", "duree": round(bilan["duree"], 2),
                          "ignoree": False,
                          "texte": f"{len(retires)} colis retiré(s) : {', '.join(retires)} ; {palettes}. Les autres "
                                   "palettes n'ont pas changé."}
    sortie = _avions_completes(avions, etats, numeros | {c.numero for c in modifies}, non_places, journal)
    resume = {"retires": len(bilan["retires"]), "duree": round(bilan["duree"], 2), "a_replacer": len(modifies),
              "palettes": [{"avion": k + 1, "palette": num, "mode": mode} for k, num, mode in bilan["palettes"]]}
    return {"avions": sortie, "retrait": resume}


def demarrer_retrait(avions: list[dict], numeros: list[str], a_replacer: list[dict] | None = None) -> dict:
    """Lance ``retirer_colis`` dans un fil, comme un calcul ; ``etat_optimisation`` donne l'avancement."""
    if not avions:
        raise ValueError("aucun calcul à modifier")
    budget = Parametres.depuis_dict(avions[0].get("parametres")).temps_limite
    return _demarrer(budget, len(avions), lambda progression: retirer_colis(avions, numeros, a_replacer, progression))


# ---------------------------------------------------------------------------
# Calcul en arrière-plan : le calcul peut durer plusieurs minutes (budget de 240 s par défaut), on le lance dans un
# fil et l'interface interroge son avancement.
# ---------------------------------------------------------------------------

LIBELLES_PHASES = {
    "preparation": "Préparation des colis",
    "heuristique": "Phase 1 – placement heuristique",
    "vnd": "Phase 2 – VND (reconstruction, transferts, replacements, échanges)",
    "recentrage": "Phase 3 – recentrage",
    "tassement_horizontal": "Phase 4 – tassement horizontal",
    "tassement_3d": "Phase 4 – tassement 3D",
    "tassement_collectif": "Phase 4 – translation des empilements",
    "reprise_tassement": "Phase 4 – reprise du tassement",
    "verification_appuis": "Phase 4 – vérification des appuis",
    "resultat": "Mise en forme du résultat",
}
_TRAVAUX: dict[str, dict] = {}
_VERROU_TRAVAUX = threading.Lock()


def demarrer_optimisation(liste_colis: list[dict], parametres: dict | None, avions: list[dict] | None = None) -> dict:
    """Lance le calcul dans un fil et retourne ``{"id", "budget"}`` ; ``etat_optimisation`` donne l'avancement. Avec
    ``avions`` (réglages de chaque avion), le calcul porte sur plusieurs avions (``lancer_flotte``)."""
    params = Parametres.depuis_dict(parametres)
    if avions is not None:
        return _demarrer(params.temps_limite, len(avions) or 1,
                         lambda progression: lancer_flotte(liste_colis, parametres, avions, progression))
    return _demarrer(params.temps_limite, 1, lambda progression: lancer_optimisation(liste_colis, parametres, progression))


def demarrer_placement_optimise(avions: list[dict], liste_colis: list[dict]) -> dict:
    """Lance ``placer_en_optimisant`` dans un fil, comme un calcul ; ``etat_optimisation`` donne l'avancement."""
    if not avions:
        raise ValueError("aucun calcul à compléter : confectionnez d'abord les palettes")
    budget = Parametres.depuis_dict(avions[0].get("parametres")).temps_limite
    return _demarrer(budget, len(avions), lambda progression: placer_en_optimisant(avions, liste_colis, progression))


def _demarrer(budget: float, nombre_avions: int, calcul) -> dict:
    """Exécute ``calcul(progression)`` dans un fil ; un seul calcul à la fois."""
    with _VERROU_TRAVAUX:
        if any(t["etat"] == "en_cours" for t in _TRAVAUX.values()):
            raise ValueError("un calcul est déjà en cours : attendez sa fin")
        for ancien in sorted(_TRAVAUX, key=lambda k: _TRAVAUX[k]["debut"])[:-2]:
            del _TRAVAUX[ancien]                       # on ne garde que les derniers calculs
        identifiant = uuid.uuid4().hex[:12]
        maintenant = time.time()
        travail = {"id": identifiant, "etat": "en_cours", "phase": "preparation", "debut": maintenant,
                   "debut_phase": maintenant, "budget_phase": None, "budget": budget,
                   "avion": 1, "avions": nombre_avions}
        _TRAVAUX[identifiant] = travail

    def progression(phase: str, budget: float | None = None, avion_: int | None = None, avions_: int | None = None) -> None:
        travail.update(phase=phase, debut_phase=time.time(), budget_phase=budget)
        if avion_ is not None:
            travail.update(avion=avion_, avions=avions_)

    def executer() -> None:
        try:
            travail["resultat"] = calcul(progression)
            travail["etat"] = "termine"
        except Exception as erreur:  # noqa: BLE001 - l'erreur est rendue à l'interface
            traceback.print_exc()
            travail["erreur"] = f"{type(erreur).__name__} : {erreur}"
            travail["etat"] = "erreur"
        finally:
            travail["fin"] = time.time()

    threading.Thread(target=executer, name=f"calcul-{identifiant}", daemon=True).start()
    return {"id": identifiant, "budget": budget}


def etat_optimisation(identifiant: str) -> dict:
    """Avancement d'un calcul : ``etat`` (``en_cours``, ``termine`` ou ``erreur``), phase en cours, temps écoulé et, une
    fois terminé, le ``resultat`` ou l'``erreur``."""
    travail = _TRAVAUX.get(identifiant)
    if travail is None:
        raise ValueError("calcul inconnu (le serveur a peut-être été relancé)")
    maintenant = travail.get("fin") or time.time()
    reponse = {"id": identifiant, "etat": travail["etat"], "phase": travail["phase"],
               "libelle": LIBELLES_PHASES.get(travail["phase"], travail["phase"]),
               "ecoule": round(maintenant - travail["debut"], 1),
               "ecoule_phase": round(maintenant - travail["debut_phase"], 1),
               "budget_phase": travail["budget_phase"], "budget": travail["budget"],
               "avion": travail.get("avion", 1), "avions": travail.get("avions", 1)}
    if travail["etat"] == "termine":
        reponse["resultat"] = travail["resultat"]
    elif travail["etat"] == "erreur":
        reponse["erreur"] = travail["erreur"]
    return reponse


def importer_texte(texte: str) -> dict:
    """Importe une liste de colis depuis un CSV ou un JSON (projet enregistré)."""
    texte_strip = texte.strip()
    if texte_strip.startswith("PK") or "\x00" in texte[:2000]:
        raise ValueError("ce fichier est binaire (classeur Excel ?) : enregistrez-le au format .xlsx "
                         "et utilisez « Importer… », qui lit les .xlsx, les .csv et les projets .json")
    if texte_strip.startswith("{") or texte_strip.startswith("["):
        import json
        try:
            data = json.loads(texte_strip)
        except ValueError:
            raise ValueError("fichier JSON invalide : ce n'est pas un projet enregistré par l'application") from None
        if isinstance(data, dict):
            liste = data.get("colis", [])
            parametres = data.get("parametres")
        else:
            liste, parametres = data, None
        colis = [Colis.depuis_dict(d) for d in liste]
        avert = []
        valides = []
        for c in colis:
            e = c.valider()
            if e:
                avert.append(f"colis {c.numero!r} ignoré : {', '.join(e)}")
            else:
                valides.append(c)
        return {"colis": [c.vers_dict() for c in valides], "avertissements": avert, "parametres": parametres}
    try:
        colis, avert = fichiers.lire_csv(texte)
    except csv.Error:
        raise ValueError("fichier illisible : ce n'est ni un CSV ni un projet JSON valide") from None
    return {"colis": [c.vers_dict() for c in colis], "avertissements": avert, "parametres": None}


def importer_cargo(nom: str, contenu_base64: str, format: str = "auto") -> dict:
    """Importe une cargo list (.xlsx ou .ods) envoyée par l'interface (contenu encodé en base64). ``format`` :
    ``"modifiee"``, ``"brute"`` (convertie en modifiée avant lecture) ou ``"auto"``."""
    if not str(nom).lower().endswith((".xlsx", ".xlsm", ".ods")):
        raise ValueError("format non pris en charge : choisissez un classeur Excel .xlsx ou LibreOffice .ods "
                         "(Fichier > Enregistrer sous > Classeur Excel)")
    try:
        contenu = base64.b64decode(contenu_base64, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("fichier illisible (encodage invalide)") from None
    try:
        resultat = import_cargo.lire_manifeste(contenu, format if format in ("modifiee", "brute") else "auto")
    except ErreurXlsx as e:
        raise ValueError(str(e)) from None
    resultat["parametres"] = None
    return resultat


def exemple(nom: str = "iata") -> dict:
    """Jeu de colis d'exemple : ``{"titre", "description", "colis", "parametres", "avertissements"}``."""
    if nom == "cargo":
        lu = import_cargo.lire_fichier(chemin_donnees("exemple_cargo.xlsx"))
        return {"titre": EXEMPLES[0]["titre"], "description": EXEMPLES[0]["description"], "colis": lu["colis"],
                "parametres": None, "avertissements": lu["avertissements"], "resume": lu["resume"]}
    if nom == "cdp":
        with open(chemin_donnees("exemple_cdp.json"), encoding="utf-8") as f:
            data = json.load(f)
        return {"titre": EXEMPLES[1]["titre"], "description": EXEMPLES[1]["description"], "colis": data["colis"],
                "parametres": data.get("parametres"), "avertissements": []}
    return {"titre": EXEMPLES[2]["titre"], "description": EXEMPLES[2]["description"],
            "colis": _exemple_iata(), "parametres": None, "avertissements": []}


def _exemple_iata() -> list[dict]:
    """Liste variée (21 lignes) : colis ordinaires, matières dangereuses, armement, fragiles, un colis de 3 m."""
    base = [
        dict(numero="C-001", longueur=80, largeur=60, hauteur=50, masse=120, emballage="bois", commentaire="Caisse outillage"),
        dict(numero="C-002", longueur=70, largeur=50, hauteur=40, masse=90, emballage="bois"),
        dict(numero="C-003", longueur=120, largeur=80, hauteur=60, masse=250, emballage="metal", commentaire="Groupe électrogène"),
        dict(numero="C-004", longueur=50, largeur=40, hauteur=30, masse=60, emballage="carton"),
        dict(numero="C-005", longueur=100, largeur=70, hauteur=50, masse=180, emballage="bois"),
        dict(numero="C-006", longueur=60, largeur=50, hauteur=40, masse=75, emballage="carton"),
        dict(numero="C-007", longueur=130, largeur=90, hauteur=70, masse=300, emballage="bois", commentaire="Caisse pièces moteur"),
        dict(numero="C-008", longueur=40, largeur=35, hauteur=30, masse=45, emballage="carton"),
        dict(numero="C-009", longueur=60, largeur=40, hauteur=40, masse=55, emballage="carton", quantite=6),
        dict(numero="C-010", longueur=110, largeur=45, hauteur=45, masse=35, emballage="carton", quantite=4),
        dict(numero="C-011", longueur=80, largeur=60, hauteur=45, masse=140, emballage="bois", quantite=3),
        dict(numero="JER-01", longueur=47, largeur=35, hauteur=35, masse=22, classe="3", emballage="plastique", commentaire="Jerricans carburant", quantite=6),
        dict(numero="MUN-01", longueur=60, largeur=40, hauteur=35, masse=55, classe="1.4S", emballage="metal", commentaire="Munitions 5,56 (1.4S)", quantite=4),
        dict(numero="EXP-01", longueur=90, largeur=50, hauteur=40, masse=80, classe="1", emballage="bois", commentaire="Explosifs de démolition"),
        dict(numero="OXY-01", longueur=30, largeur=30, hauteur=140, masse=70, classe="2.2", emballage="metal", commentaire="Bouteilles d'oxygène"),
        dict(numero="BAT-01", longueur=60, largeur=40, hauteur=30, masse=48, classe="9", emballage="composite", commentaire="Batteries lithium", quantite=2),
        dict(numero="ACD-01", longueur=50, largeur=50, hauteur=60, masse=90, classe="8", emballage="plastique", commentaire="Acide (corrosif)"),
        dict(numero="ARM-01", longueur=120, largeur=40, hauteur=30, masse=60, classe="ARME", emballage="metal", commentaire="Caisse d'armes"),
        dict(numero="ARM-02", longueur=40, largeur=30, hauteur=20, masse=12, classe="SECU", emballage="metal", commentaire="Culasses (pièces de sécurité)"),
        dict(numero="MED-01", longueur=60, largeur=40, hauteur=40, masse=18, emballage="carton", commentaire="Matériel médical", fragile=True, quantite=2),
        dict(numero="LONG-01", longueur=310, largeur=60, hauteur=50, masse=420, emballage="bois", commentaire="Mât d'antenne (BIPAL)"),
    ]
    for d in base:
        d.setdefault("quantite", 1)
        d.setdefault("fragile", False)
        d.setdefault("classe", "")
        d.setdefault("commentaire", "")
        # mêmes valeurs par défaut que l'import : colis IATA debout, 1.4S = munitions, priorité routine
        d.setdefault("non_gerbable", classe_de(d["classe"]).iata)
        d.setdefault("munition", d["classe"] == "1.4S")
        d.setdefault("priorite", 4)
        d.setdefault("destination", "")
    return base
