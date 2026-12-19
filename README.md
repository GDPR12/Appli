# Palettisation A400M – confection des palettes 10k

Application Windows (Python + interface web locale) qui aide les agents du transit aérien de l'ETAA à
**confectionner les palettes 10k d'un A400M** : saisie des colis, répartition automatique sur le minimum de
palettes en respectant les contraintes du projet, visualisation 3D interactive, fiches palette imprimables.

Le moteur de calcul est celui du **notebook `CDP_11`**, dont le code est repris tel quel : heuristique à six essais qui
favorise le **contact latéral** entre colis, **VND** (reconstruction de deux palettes en une, transferts entre palettes,
replacements plus bas, échanges), recentrage, tassement en trois dimensions, **translation des empilements** vers le centre
et vérification des appuis, avec un contrôle indépendant après chaque phase. **Les paramètres par défaut sont ceux de la cellule 2 du notebook** (regroupement
par destination, par priorité puis par DAT, budget de 240 s, appui minimal de 80 %, marge de hauteur de 5 cm, 7 emplacements en soute de 4 536 kg et 2 sur la
rampe de 3 000 kg, tous de 2,74 × 2,24 × 2,54 m) : avec eux, l'application donne **le même résultat que le notebook**, ce
que des tests vérifient en exécutant le notebook lui-même (voir [Parité avec le notebook](#parité-avec-le-notebook)). Les
règles propres au projet sont des options en plus (couloir de 14 cm, colis lourd jamais sur un colis plus léger, fragiles) ;
seul le **gabarit de la palette 8** (consigne du croquis du projet, voir [Gabarit de la palette 8](#gabarit-de-la-palette-8)) est
actif par défaut, et il ne concerne que cet emplacement de la rampe.
**La méthode d'optimisation est celle du notebook, exécutée à la lettre** : ce n'est pas un paramètre. La **matière d'emballage** n'intervient pas dans le placement, comme dans le notebook. Comme dans CDP_11,
une palette ne porte qu'**une destination**, et le regroupement par **priorité** (AOG, Immédiat, Urgent, Routine) et par
**DAT** est une **obligation, jamais relâchée** : chaque priorité et chaque DAT tiennent sur le nombre minimal de palettes
que justifie une règle supérieure (masse, volume, encombrement au sol, colis incompatibles deux à deux), dans le calcul
comme dans les ajouts, et la vérification signale toute infraction en erreur (voir [Regroupements obligatoires](#regroupements-obligatoires)) ; les armes et pièces de sécurité sont les catégories **A** et **B** du
notebook (jamais sur la même palette, armes groupées de préférence). Chaque colis peut être **non gerbable** (il reste
debout) ou une **munition** (au sol, chargée en dernier). Une **cargo list modifiée ou brute** (`.xlsx` ou `.ods`) s'importe
directement et ses colis se corrigent dans une fenêtre avant validation. Si le fret ne tient pas dans un avion, il est
réparti sur **plusieurs avions** selon les priorités. Les colis ajoutés après un calcul se rangent en bas de la liste,
avec les **non placés** : on choisit de refaire le calcul, de les placer sans recalcul (sur les palettes existantes
d'abord) ou de leur **confectionner de nouvelles palettes optimisées sans toucher aux palettes déjà calculées**. Un colis
**supprimé** de la liste après un calcul disparaît aussi du chargement ; un colis **modifié** quitte sa palette et rejoint
les non placés. Dans les deux cas, seule sa palette est recalculée, sans lui ; les autres ne changent pas. Un clic
sur un colis de la liste le met en **surbrillance dans la vue 3D**. Le bouton **Mémo** rappelle le tableau de séparation des IATA et les codes OACI des
aéroports.

![Vue d'ensemble](docs/captures/vue_ensemble.png)

## Sommaire

1. [Fonctionnalités](#fonctionnalités)
2. [Installation et lancement](#installation-et-lancement)
3. [Utilisation](#utilisation)
4. [Règles et contraintes prises en compte](#règles-et-contraintes-prises-en-compte)
5. [Gabarit de la palette 8](#gabarit-de-la-palette-8)
6. [Plusieurs avions et ajout sans recalcul](#plusieurs-avions-et-ajout-sans-recalcul)
7. [Regroupements obligatoires](#regroupements-obligatoires)
8. [Mémo](#mémo)
9. [Le pipeline du notebook CDP_11](#le-pipeline-du-notebook-cdp_11)
10. [Correspondance avec le notebook CDP_11](#correspondance-avec-le-notebook-cdp_11)
11. [Architecture du code](#architecture-du-code)
12. [Tests](#tests)
13. [Limites et pistes d'amélioration](#limites-et-pistes-damélioration)

---

## Fonctionnalités

| Demande | Réalisation |
|---|---|
| Saisie simple d'un colis | Formulaire : numéro, longueur / largeur / hauteur (cm), masse (kg), menu déroulant **Colis spécial** (classes IATA : explosifs, carburant, gaz, comburants, corrosifs, radioactifs… + armement ; « Neutre » par défaut), **emballage** (information seulement), quantité, **priorité** (AOG, Immédiat, Urgent, Routine ; Routine par défaut), **destination**, cases **Fragile**, **Non gerbable** et **Munition**, DAT, commentaire libre. Choisir une classe IATA coche « Non gerbable », choisir 1.4S coche « Munition » (modifiables). |
| Colis non gerbable | Case **Non gerbable** (`r` du notebook CDP_11) : décochée (par défaut, `r = 0`), le colis peut être posé sur n'importe laquelle de ses six faces ; cochée (`r = 1`), il reste debout et ne tourne qu'à plat. Les colis IATA sont non gerbables par défaut à l'import. |
| Priorité et destination | **Priorité** 1 à 4 (AOG, Immédiat, Urgent, Routine) et **destination** (colonne `Arrival`) de CDP_11 : une seule destination par palette (`regrouper_par_destination`, règle stricte), puis regroupement obligatoire par priorité et par DAT. Les priorités décident aussi de la répartition entre avions. |
| Munitions | Case **Munition** (cochée d'office pour la classe 1.4S) : les munitions sont chargées en dernier, donc posées **au sol**, visibles depuis un côté de la palette comme une étiquette IATA, et **seules d'autres munitions** peuvent aller sur elles ; leur colonne reste libre. Une munition peut aller sur n'importe quelle palette. |
| TRIPAL | Une TRIPAL ne porte que son objet : aucun autre colis dessus (la BIPAL est inchangée). |
| Liste modifiable | Après un import (ou une saisie), chaque colis se **corrige directement dans la liste** : numéro, quantité, longueur, largeur, hauteur, masse, classe, fragile, non gerbable, munition, priorité, destination et DAT sont des cases éditables. Entrée valide et passe au colis suivant, Échap annule ; une valeur refusée (négative, numéro déjà pris…) est expliquée et l'ancienne est conservée. Le bouton ✎ ouvre le formulaire pour le commentaire et l'emballage. Après un calcul, la liste et le chargement restent d'accord : un colis supprimé (🗑) ou dont une caractéristique de placement change quitte sa palette, recalculée seule (voir [Supprimer ou modifier un colis après un calcul](#supprimer-ou-modifier-un-colis-après-un-calcul)) ; un nouveau numéro, un commentaire ou un emballage sont reportés tels quels. |
| Panneaux redimensionnables | Des **séparateurs** se glissent à la souris (ou aux flèches du clavier) entre la colonne des colis, la vue 3D et la colonne des résultats, entre le formulaire et la liste, et entre les cartes de la colonne de droite. Double-clic : taille d'origine. Les tailles sont mémorisées. |
| Qualité de chaque palette | Les indicateurs de la visualisation du notebook (cellules 22 et 23) : **hauteur**, **compacité** (volume des colis / boîte englobante), **remplissage volumique** (volume des colis / volume de la palette), **centre de masse** x et y et **décalage horizontal** depuis le centre du plateau, auxquels s'ajoutent la charge et la surface couverte au sol. Une seule carte, **en bas de la colonne de droite** (une colonne par palette), pour chaque étape du calcul, avec la comparaison heuristique / après la VND / solution finale. La carte « Palette » ne répète pas ces valeurs. |
| Colonne de droite | **En haut**, les informations sur les colis (colis sélectionné, palette) ; **en bas**, l'optimisation : bilan, vérification, journal de calcul et qualité des palettes. Quand une seule palette est affichée, la carte « Palette » donne **son contenu** (du bas vers le haut : numéro, dimensions posées, masse, priorité, destination, manutention, altitude) ; un clic sur une ligne sélectionne le colis. La colonne de gauche ne change pas. |
| Gabarit de la palette 8 | Consigne du croquis « Gabarit rampe 8e palette » : **32 cm vides à l'avant**, puis **90 cm où les colis ne dépassent pas 69 cm**, puis toute la hauteur (254 cm). Les quatre valeurs et la case d'activation sont dans les paramètres ; le gabarit est dessiné sur le plan de la soute, en 3D (volumes rouge et orange) et sur la fiche palette, et la vérification signale toute violation. Voir [Gabarit de la palette 8](#gabarit-de-la-palette-8). |
| Emplacements de l'avion | **7 emplacements en soute** (4 536 kg) et **2 sur la rampe** (3 000 kg), de caractéristiques différentes (charge, dimensions, hauteur), saisissables séparément. Un **plan de la soute** (paramètres et bilan) montre les emplacements libres, ceux déclarés indisponibles (un clic), ceux pris par les sièges des passagers et, après le calcul, la palette qui occupe chacun. |
| Palettes identiques ou non | Case **Palettes identiques** (cochée par défaut) : tous les emplacements d'une zone ont les mêmes caractéristiques. Décochée, on coche les emplacements à modifier (soute ou rampe) et on saisit leur charge et leurs dimensions L / W / H ; les emplacements non modifiés conservent les caractéristiques d'origine de leur zone. Le plan marque les emplacements modifiés (≠) et le notebook reçoit les caractéristiques propres de chacun. |
| Import d'une cargo list | Menu **Importer…** : *Cargo list modifiée* (format `CARGO.xlsx`), *Cargo list brute* (convertie en cargo list modifiée puis traitée de la même façon) ou *Liste CSV ou projet JSON*. Classeurs `.xlsx` et `.ods`. Une **fenêtre liste tous les colis avec toutes leurs caractéristiques, modifiables** (classe, emballage, fragile, non gerbable, munition, priorité, destination, DAT, commentaire, dimensions, masse, quantité), avec une ligne « Pour tous les colis » (priorité, destination) ; on valide ensuite (*Remplacer la liste*, *Ajouter à la liste* ou *Placer sans recalcul*). Voir [Import d'une cargo list](#import-dune-cargo-list). |
| Import des listes MEAT / SILRIA | Import CSV (séparateur `;` `,` ou tabulation, noms de colonnes reconnus automatiquement) et JSON ; export CSV de la liste. |
| Répartition des colis | Pipeline de CDP_11 : six essais d'heuristique, VND, recentrage, tassement 3D, translation des empilements, vérification des appuis (voir [Le pipeline](#le-pipeline-du-notebook-cdp_9)). Le code du notebook est exécuté tel quel, sans choix de méthode dans les paramètres ; il est plus lent. Seuls les colis qu'il ne sait pas traiter (BIPAL / TRIPAL, plus de 150 colis) passent par un moteur de relais de l'application, ce que le journal indique. Aucun solveur : SCIP a été retiré, comme dans le notebook. |
| Colis lourd jamais sur colis léger | Règle du projet, **désactivée par défaut** (le notebook ne l'a pas) : avec « Facteur masse dessus / dessous » = 1, un colis ne repose que sur des colis au moins aussi lourds que lui. |
| Colis incompatibles | Tableau IATA 9.3.A (éditable dans `data/iata_9_3_A.json`) + séparation arme / pièce de sécurité : jamais sur la même palette ; avertissement « à ne pas charger côte à côte » entre palettes pour le mécanicien navigant. |
| Colis à étiquette | Règle de CDP_11 (`cotes_accessibles_iata`) : un colis IATA reste **visible depuis l'un des deux côtés** (les extrémités de l'axe x, les faces de 2,24 m) ; un autre colis ne le masque que si leurs projections se chevauchent sur l'autre axe et en z et qu'il le dépasse de ce côté. Pendant la construction de l'heuristique, un colis IATA **touche une de ces deux faces** (`verifier_iata_aux_extremites`) ; la VND et les tassements peuvent ensuite le déplacer tant qu'il reste visible. Les armes (catégorie **A**) et les pièces de sécurité (catégorie **B**) n'ont **plus d'accès imposé** depuis CDP_7 : seule demeure leur incompatibilité mutuelle. Il n'y a pas d'option « IATA sur le bord ». Contour rouge en 3D, côté d'accès dans le détail du colis. |
| Regroupements | Ordre de CDP_11 : physique et IATA, puis **destination** (une seule par palette, règle stricte), puis **priorité**, puis **DAT** (colonne « Cargo Nat Ref 1 »). Priorité et DAT sont des **obligations, jamais relâchées** : chaque groupe tient sur une palette, ou sur le nombre minimal de palettes qu'une règle supérieure impose de façon démontrable (voir [Regroupements obligatoires](#regroupements-obligatoires)). La vérification signale en **erreur** un groupe réparti sur trop de palettes. Options `regrouper_par_destination`, `regrouper_par_priorite` et `regrouper_par_DAT` du notebook, cochées par défaut. |
| Matière d'emballage | Lue dans le manifeste et affichée (liste, détail du colis, fiche palette, exports), mais **sans effet sur le placement** : le notebook ne la connaît pas (voir [Emballages](#emballages)). |
| Colis fragile | Seule option conservée : rien ne repose sur un colis fragile (case décochée par défaut : sans colis fragile, le résultat reste celui du notebook). |
| Colis plus grands qu'une palette | Création automatique d'une **BIPAL** (2 palettes accouplées, 2,74 × 4,48 m) ou d'une **TRIPAL** (réservée à cet objet seul) ; au-delà, le colis est signalé « à charger en vrac ». |
| Plusieurs avions | Avant le calcul, une **estimation sommaire** (10 s au plus : volume total, destinations, construction rapide) propose un nombre d'avions ; une fenêtre montre chaque avion avec les caractéristiques par défaut, modifiables (emplacements indisponibles sur le plan, passagers, charges, hauteurs, gabarit). L'**avion 1 emporte d'abord les colis AOG**, puis Immédiat, Urgent et Routine. Onglets **Avion 1, Avion 2…** au-dessus des onglets des palettes. S'il reste du fret, un **avion supplémentaire** est proposé avec ses caractéristiques. Voir [Plusieurs avions](#plusieurs-avions-et-ajout-sans-recalcul). |
| Colis non placés | Après un calcul, un colis saisi au formulaire (touche Entrée) rejoint les **non placés**, **en bas de la liste**, sous une ligne qui les sépare des colis placés. En tête de ce groupe, trois choix : **↻ Refaire le calcul** (tout est recalculé), **⤓ Placer sans recalcul** (ci-dessous) et **⚙ Optimiser sans toucher aux palettes calculées** : la méthode du notebook confectionne de nouvelles palettes pour ces colis, sur les emplacements restés libres, et les palettes déjà calculées ne bougent pas. Voir [Colis non placés](#colis-non-placés). |
| Ajout sans recalcul | Bouton **Placer sans recalcul** (formulaire, fenêtre d'import et groupe des non placés) : les nouveaux colis se placent **d'abord sur les palettes existantes**, là où ils tiennent, sans refaire l'optimisation ; un colis sans destination va sur n'importe quelle palette. Une nouvelle palette n'est ouverte que si aucune palette existante ne convient, et la notification dit pourquoi. S'il faut un avion de plus, l'application propose de relancer l'optimisation. |
| Mémo | Bouton **📋 Mémo** en haut de l'application : tableau 9.3.A de séparation des IATA (celui que le calcul applique) et codes OACI des aéroports, en métropole et hors métropole, avec une recherche. Les codes OACI sont aussi proposés dans les champs *Destination*. |
| Visualisation 3D | Three.js, rotation / zoom / déplacement à la souris, **clic sur un colis** (dans la vue 3D, ou n'importe où sur sa ligne de la liste, cases à saisir comprises) → **surbrillance** (colis jaune et opaque, cadre visible à travers les autres colis, autres colis estompés ; toutes les unités d'une ligne de quantité > 1), numéro, dimensions, masse, orientation posée, position, colis porteurs et portés, taux de support. Vue d'ensemble ou palette par palette, vue de dessus, transparence. |
| Visualisation en couleur | Une seule : mode **Catégories**, colis ordinaires en gris, une couleur par classe de colis spécial (légende). Les deux modes de coloriage de carte ont été retirés. |
| Heat map | Mode **Heat map poids** : couleur du colis proportionnelle à sa masse (échelle commune à toutes les palettes). |
| Comparer les étapes du calcul | Comme les visualisations du notebook : un sélecteur d'**étape** affiche en 3D les colis IATA placés (vue partielle), le placement heuristique complet, l'état après la VND, après le recentrage et la solution finale. |
| Journal de calcul | Durée, palettes et somme des hauteurs de chaque phase (heuristique, VND, recentrage, tassement 3D et empilements), avec le détail : les six essais, les voisinages de la VND (appels, améliorations, rejets), les translations d'empilements, le contact latéral, les contrôles indépendants. Un clic sur une phase affiche l'état correspondant. |
| Exemple du notebook | Menu **Exemples…** → « CDP – 54 colis du notebook » : les colis et les paramètres de CDP_11 (numéros à 4 chiffres, DAT, priorité 1, `r = 1`, catégories A et B, palettes 7 + 2 de 2,54 m de haut ; sans le gabarit de la palette 8, qui n'est pas dans le notebook) ; « CARGO » (le manifeste Excel avec les règles de l'application) ou un jeu mixte avec matières dangereuses, armement et BIPAL. |
| Budget de calcul | **Un seul paramètre de temps**, `temps_limite` (240 s par défaut, comme le notebook) : chaque phase de recherche peut utiliser tout le budget. Le calcul tourne en arrière-plan ; l'interface montre la phase en cours et la part du budget consommée. |
| Autres éléments issus des documents | Palette de 274 × 224 cm (couloir de 14 cm de chaque côté de l'axe des côtés en option, soit 246 × 224 cm utiles), emplacements selon le nombre de passagers (table « Version A400M »), masse du fret et des passagers (90 kg + bagages 40 kg), fiche palette imprimable avec plan de dessus, vérification indépendante du plan (erreurs / avertissements cliquables), enregistrement du projet. |

![Sélection d'un colis](docs/captures/palette_selection.png)

## Installation et lancement

### Sur Windows, depuis les sources

1. Installer **Python 3.10 ou plus récent** depuis <https://www.python.org> (cocher *Add python.exe to PATH*).
2. Double-cliquer sur **`lancer.bat`** : il crée un environnement virtuel, installe `pywebview` et ouvre l'application dans une fenêtre native (WebView2 / Edge, présent sur Windows 10 et 11).

   En ligne de commande :

   ```bat
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   .venv\Scripts\python main.py
   ```

Options : `python main.py --navigateur` ouvre l'interface dans le navigateur par défaut ; `--port 8765` fixe le port ; `--serveur` démarre seulement le serveur local.

### Exécutable Windows autonome

Double-cliquer sur **`build_windows.bat`** (ou `python -m PyInstaller PaletteA400M.spec`). L'exécutable et ses ressources sont produits dans `dist\PaletteA400M\` ; copier ce dossier complet sur le poste cible et lancer `PaletteA400M.exe`. Aucune connexion internet n'est nécessaire (Three.js est embarqué dans `ui/vendor/`).

## Utilisation

1. **Saisir les colis** dans le formulaire de gauche (ou *Exemples…*, ou *Importer…* : cargo list modifiée, cargo list brute, liste CSV ou projet JSON). Après un import, la fenêtre des colis permet de tout corriger avant de valider. La liste est conservée automatiquement d'une session à l'autre.
2. **Corriger la liste** si besoin : les cases de la liste (en bas à gauche) se modifient directement. Les séparateurs entre les panneaux se déplacent pour agrandir la liste ou la vue 3D.
3. **Paramètres** (⚙), regroupés comme le notebook : *Calcul · cellule 2* (budget `temps_limite`, une destination par palette, regroupement par priorité et par DAT, support minimal, marge de hauteur du 5e essai), *Emplacements de palettes* (plan de la soute cliquable, case « Palettes identiques », charge et dimensions L / W / H de la soute et de la rampe, emplacements aux caractéristiques propres), *Gabarit de la palette 8* (case d'activation, vide à l'avant, longueur de la zone basse, hauteur limite), *Règles du projet* (couloir, axe des côtés, facteur masse, BIPAL / TRIPAL, tolérance de contact ; le bouton « Appliquer les règles du projet » règle le couloir à 14 cm et le facteur masse à 1) et *Avion* (passagers et masses). « Rétablir les valeurs du notebook » revient à la cellule 2.
4. **Confectionner les palettes** : l'estimation sommaire (10 s au plus) propose un nombre d'avions, dont on vérifie les caractéristiques dans la fenêtre *Avions* ; puis une fenêtre d'avancement indique l'avion et la phase en cours (la VND montre le budget consommé), puis le plan apparaît en 3D. Onglets : *Avion 1, Avion 2…* s'il y a plusieurs avions, puis vue d'ensemble / palette par palette. Boutons de mode : *Catégories* et *Heat map poids*. Barre **Étape du calcul** : *1 – IATA placés (partiel)*, *2 – Heuristique complète*, *3 – Après la VND*, *4 – Après le recentrage*, *5 – Solution finale*. La carte **Qualité des palettes**, en bas de la colonne de droite, suit l'étape affichée.
5. **Cliquer sur un colis** (dans la vue 3D, dans la liste, dans le contenu de la palette ou dans un message de vérification) pour ses détails : il passe en surbrillance dans la vue 3D. Depuis la liste, un clic dans n'importe quelle case suffit, la case reste en saisie ; l'application passe à l'avion du colis. Échap retire la sélection (dans une case, un premier Échap annule la saisie).
6. **Colis ajoutés après le calcul** : ils rejoignent les non placés, en bas de la liste ; choisir en tête du groupe *Refaire le calcul*, *Placer sans recalcul* ou *Optimiser sans toucher aux palettes calculées*. *Placer sans recalcul* existe aussi dans le formulaire et dans la fenêtre d'import.
7. **Mémo** (📋) : tableau de séparation des IATA et codes OACI, à tout moment.
8. **Exports** : *Plan CSV* (une ligne par colis avec avion, palette et position), *Plan JSON*, *Fiche palette* (imprimable, avec plan de dessus et zone de signatures), *Enregistrer* (projet JSON rechargeable). Les fichiers sont écrits dans le dossier `exports/`.

| Étape 1 – placement heuristique | Journal de calcul |
|---|---|
| ![Étape heuristique](docs/captures/etape_heuristique.png) | ![Journal](docs/captures/journal.png) |

| Heat map de masse | Fiche palette |
|---|---|
| ![Heat map](docs/captures/heat_map.png) | ![Fiche palette](docs/captures/fiche_palette.png) |

| Qualité des palettes (bas de la colonne de droite) | Liste de colis modifiable |
|---|---|
| ![Qualité](docs/captures/qualite.png) | ![Liste modifiable](docs/captures/liste_modifiable.png) |

![Clic sur une ligne de la liste : surbrillance dans la vue 3D](docs/captures/surbrillance_liste.png)

![Emplacements de palettes](docs/captures/plan_soute.png)

Format CSV d'import (l'ordre des colonnes est libre, les alias usuels `poids`, `long`, `larg`, `haut`, `ref`, `sscc`, `type`… sont reconnus) :

```csv
numero;longueur;largeur;hauteur;masse;classe;fragile;emballage;reference;commentaire;priorite;destination;non_gerbable;munition
C-001;80;60;50;120;;non;bois;;Caisse outillage;4;GOOY;non;non
JER-01;47;35;35;22;3;non;plastique;;Jerrican carburant;AOG;GOOY;oui;non
```

Priorité : `1` à `4` ou `AOG`, `Immédiat`, `Urgent`, `Routine` (Routine si absente). Codes d'emballage (information seulement) : `carton`, `fibre`, `bois`, `metal`, `plastique`, `composite`, `palette` ; vide = non précisé. L'ancienne colonne `renversable` est ignorée si elle figure dans un fichier.

Codes de classe : `1`, `1.4S`, `2.1`, `2.2`, `2.3`, `3`, `4.1`, `4.2`, `4.3`, `5.1`, `5.2`, `6.1`, `6.2`, `7`, `8`, `9` (séparée comme les piles au lithium, comme dans le notebook), `9L` (ancien code, équivalent à `9`), `ARME`, `SECU` ; vide = colis ordinaire (« Neutre »).

## Import d'une cargo list

Le menu **Importer…** propose la **cargo list modifiée** (ci-dessous), la **cargo list brute** (convertie d'abord, voir
[plus bas](#cargo-list-brute)) et la liste CSV ou le projet JSON. Les classeurs `.xlsx` et `.ods` (LibreOffice) sont lus.

### Cargo list modifiée

Le fichier est au même format que `CARGO.xlsx` (exemple fourni : `data/exemple_cargo.xlsx`, disponible aussi dans *Exemples… → Manifeste CARGO*). Les colonnes sont retrouvées **par leur en-tête**, quel que soit leur ordre ; seule la colonne du numéro de série doit rester la dernière.

| Donnée de l'application | Colonne du manifeste | Règle |
|---|---|---|
| Numéro du colis | dernière colonne (`Cargo Nat Ref 2`) | **4 derniers chiffres** du numéro de série ; le numéro complet est conservé dans « N° de série ». Deux séries qui finissent pareil donnent `0836` puis `0836-2` (avertissement). |
| Dimensions, masse | `Length (cm)`, `Width (cm)`, `Height (cm)`, `Weight (Kg)` | Une ligne sans dimensions est ignorée et signalée. Une masse nulle devient 0,1 kg avec un avertissement (sur l'exemple : colis 5725). |
| DAT | `Cargo Nat Ref 1` | **Chaîne complète**, sans troncature : regroupement obligatoire par DAT (CDP_11). |
| Destination | `Arrival` | Une seule destination par palette. |
| Priorité | `Priority` (si la colonne existe) | AOG, Immédiat, Urgent, Routine ou 1 à 4 ; **Routine** sinon, à corriger dans la fenêtre d'import. |
| Quantité | `Quantity` | N colis identiques (numéros `0836-1`, `0836-2`…). |
| Non gerbable, munition | – | Colis IATA **non gerbables** par défaut ; classe **1.4S** = **munition**. Modifiables dans la fenêtre. |
| Classe | `Class/Div` | Classe IATA lue telle quelle. Si elle est vide, la désignation (`Proper Shipping Name`) décide : **`SECU`** pour les pièces de sécurité d'armes (`SECURITY PARTS`, `WEAPONRY SECURITY`, « pièce de sécurité »…) et **`ARME`** pour les armes (`WEAPONS`, `WEAPONRY`, « arme », « armement »…). Les pièces de sécurité sont testées d'abord : « WEAPONRY SECURITY PARTS » n'est jamais prise pour une arme. Les mots-clés sont dans `data/import_cargo.json`. |
| Emballage | `Type of Packing` | `Box, Cardboard` → carton, `Box, Fibreboard` → fibre, `Box, Wood` → bois, etc. (`data/emballages.json`). Conservé à titre d'information : **ne change pas le placement**. |
| Fragile | – | Jamais déduit : à cocher dans la liste. |
| Température | – | **Ignorée**. |
| Commentaire | `UN/ID No`, désignation, `Sub Haz`, type d'emballage | Pour retrouver le colis ; le risque subsidiaire n'est pas utilisé pour les règles de séparation (classe principale seule, comme dans le notebook). |

Une fenêtre s'affiche avant l'import : résumé (colis lus, armes, pièces de sécurité, colis IATA, munitions, destinations, DAT, avertissements), puis **tous les colis dans un tableau modifiable** (chaque caractéristique, avec suppression d'une ligne et une ligne « Pour tous les colis » pour la priorité et la destination). Une valeur refusée est signalée et bloque la validation. On choisit ensuite *Remplacer la liste*, *Ajouter à la liste* ou *Placer sans recalcul* (si un chargement est déjà calculé). L'exemple fourni donne 54 colis, dont 14 armes, 10 pièces de sécurité et 5 colis IATA (classes 9, 3 et 2.2).

![Import d'une cargo list modifiée](docs/captures/import_excel.png)

Le lecteur `.xlsx` n'a besoin d'aucune bibliothèque : il ouvre l'archive et lit le XML avec la bibliothèque standard (taille limitée, entités XML refusées). L'ancien format `.xls` n'est pas lu (message explicite) : enregistrez le fichier en `.xlsx`. Un fichier ouvert dans Excel peut être refusé par le navigateur : fermez-le ou importez une copie. Attention aux numéros de série de 18 chiffres : si Excel les a enregistrés comme des nombres, leurs derniers chiffres peuvent déjà être arrondis dans le fichier ; l'application le signale, enregistrez alors la colonne au format texte. Après l'import, les colis se corrigent dans la liste avant le calcul (une ligne sans mesures, comme le colis 5725 de l'exemple, y est complétée à la main).

### Cargo list brute

En-tête d'une cargo list brute : `ATR #`, `Departure`, `Arrival`, `Quantity`, `Outer Packing`, `Description of Contents`,
`Weight (Kg)`, `Length (cm)`, `Width (cm)`, `Height (cm)`, `Cargo Nat Ref 1`, `Cargo Nat Ref 2`, `Sensitive Item`,
`Beneficiary`, `Credit Code`. Elle est reconnue à l'absence de colonne `Class/Div` et convertie en cargo list modifiée
(même lecture ensuite) :

| Cargo list brute | Cargo list modifiée |
|---|---|
| `Outer Packing` | `Type of Packing` (emballage) |
| `Description of Contents` | `Proper Shipping Name` (désignation : mots-clés ARME / SECU) |
| `Arrival` | `Arrival` (destination) |
| `Quantity`, `Weight (Kg)`, dimensions, `Cargo Nat Ref 1` et `2`, `ATR #`, `Departure` | mêmes colonnes |
| `Sensitive Item`, `Beneficiary`, `Credit Code` | ignorées |
| – | colonnes IATA vides : classe **Neutre** par défaut, à renseigner dans la fenêtre d'import |

La conversion sert seulement à la lecture : aucun fichier modifié n'est écrit.

![Import d'une cargo list brute](docs/captures/import_brut.png)

## Emballages

Chaque colis porte une matière d'emballage (`carton`, `fibre`, `bois`, `metal`, `plastique`, `composite`, `palette`), déduite de la colonne `Type of Packing` du manifeste ou choisie à la main. **Elle ne sert qu'à l'information** (liste, détail du colis, fiche palette, exports) : l'application ne place pas les colis selon leur matière et ne protège pas les cartons, car le code du notebook ne le fait pas. Une version précédente de l'application interdisait de poser quoi que ce soit sur un carton ou une fibre ; cette règle, qui écartait le résultat de celui du notebook (et coûtait une palette sur le manifeste d'exemple), est supprimée, avec ses paramètres (« Matières à ne pas écraser », « Charge maximale sur ces matières ») et l'erreur de vérification correspondante. Un test vérifie que le placement du manifeste d'exemple, avec ses 10 colis en carton, 18 en fibre et 13 en bois, est identique à celui du notebook.

La case **Fragile** reste disponible (rien ne repose sur un colis fragile) ; elle n'est jamais cochée par l'import.

## Règles et contraintes prises en compte

Repère d'une palette, celui du notebook : X = 274 cm (`L`), Y = 224 cm (`W` ; 448 cm pour une BIPAL, 672 cm pour une TRIPAL), Z vertical. **L'axe Y est l'axe avant-arrière de l'avion** (le côté y = 0 est l'avant, celui du gabarit de la palette 8). **Les côtés sont les deux extrémités de l'axe des côtés**, l'axe X par défaut depuis CDP_7 : le notebook y vérifie que les colis dangereux restent visibles (faces de largeur, `x−` et `x+`) et les colle à ces faces pendant la construction, et c'est là que l'application peut laisser **un couloir** (option « Couloir à laisser, par côté » : 14 cm dans le projet, soit une zone utile de 246 × 224 cm ; **0 par défaut**, soit 274 × 224 cm comme le notebook). Le paramètre « Côtés du couloir et des colis IATA » permet de prendre l'axe Y à la place (zone utile 274 × 196 cm avec 14 cm) : le problème est alors transposé avant d'être donné au notebook. Pour une BIPAL ou une TRIPAL, le couloir n'est laissé qu'aux deux extrémités de l'ensemble. Unités : cm et kg, coin minimal de chaque colis.

**Règles du notebook** (toujours actives) : dimensions et charge de la palette, aucun chevauchement, appui d'au moins 80 % de la base, séparation IATA, visibilité depuis un côté, une destination par palette, regroupement obligatoire par priorité et par DAT. **Règles du projet** (options, désactivées par défaut, donc sans effet sur la parité) : couloir, colis lourd jamais sur un colis plus léger, rien sur un colis fragile. Le bouton « Appliquer les règles du projet » des paramètres active le couloir de 14 cm et le facteur masse 1. Ne sont plus des paramètres : la méthode d'optimisation, le bord des colis IATA, la masse à vide d'une palette et la capacité indicative de l'avion.

**Contraintes absolues** (erreur si violée ; contrôlées après chaque phase qui déplace des colis, puis par la vérification indépendante)

- Le colis reste dans le volume utile de la palette (274 × 224 × 254 cm par défaut, comme les palettes du notebook ; 246 × 224 cm avec un couloir de 14 cm). Un colis qui ne tient pas passe tourné, ou sur une BIPAL ou une TRIPAL s'il ne tient pas autrement.
- Aucun chevauchement entre colis.
- Chaque colis repose sur le sol ou sur d'autres colis sur **au moins 80 %** de sa base (`support_minimal`, paramètre).
- *Option du projet* : **jamais un colis lourd sur un colis plus léger** : masse du colis ≤ facteur × masse de chaque colis porteur (facteur 1,0 ; 0 = règle désactivée, valeur par défaut).
- Rien ne repose sur un colis **fragile** (aucun colis ne l'est par défaut).
- Un colis **non gerbable** garde sa hauteur à la verticale (rotation à plat seulement) ; un colis gerbable (par défaut) peut être posé sur n'importe quelle face.
- **Une seule destination par palette** (option cochée par défaut, `regrouper_par_destination`).
- **Munitions** : au sol, visibles depuis un côté, et seules d'autres munitions au-dessus d'elles.
- **TRIPAL** : un seul colis, l'objet qui l'a rendue nécessaire.
- **Séparation IATA** (tableau 9.3.A, mêmes 18 paires que le notebook) et **armement** (arme ≠ pièce de sécurité) : jamais sur la même palette.
- **Visibilité IATA** : chaque colis dangereux (classes IATA ; pas les catégories A et B) reste visible depuis le côté gauche ou le côté droit. Un autre colis le masque d'un côté s'il le dépasse de ce côté sur l'axe des côtés et que leurs projections se chevauchent sur l'autre axe et en z.
- **Gabarit de la palette 8** : rien dans les 32 premiers cm à l'avant, au plus 69 cm de haut sur les 90 cm suivants (paramétrable, voir ci-dessous).
- Charge maximale : 4 536 kg en soute et 3 000 kg sur la rampe (`M` de la cellule 2)  ; BIPAL = 2 ×, TRIPAL = 3 ×. Avec « Palettes identiques » décochée, chaque emplacement modifié a sa propre charge et ses propres dimensions.
- **Emplacements** : 7 en soute (n° 1 à 7) puis 2 sur la rampe (n° 8 et 9). Les palettes occupent d'abord les emplacements libres de la soute, de l'avant vers l'arrière, puis ceux de la rampe. Un emplacement déclaré indisponible n'est pas utilisé. Le nombre de passagers limite le total (54 pax → 9, 64 → 7, 74 → 6, 84 → 5, 94 → 4, 104 → 3, 116 → 2) et les sièges prennent les emplacements libres de l'avant (hypothèse d'implantation, à corriger à la main avec le plan). S'il faut plus de palettes que d'emplacements libres, le calcul aboutit quand même et la vérification signale le manque.

**Préférences** (objectifs et avertissements)

- Minimiser le nombre d'emplacements puis de palettes (objectif principal), puis le nombre de palettes d'armes, la somme des hauteurs, puis recentrer le chargement.
- Munitions placées en dernier, sur un bord.
- Base la plus basse, surface couverte au sol, bandes libres préservées, tas compact (score de CDP_11), poids réparti sur la surface.
- Colis dangereux placés en premier (les plus incompatibles d'abord), collés à l'une des deux faces des côtés pendant la construction (CDP_11) ; armes regroupées de préférence sur le moins de palettes possible (critère de classement de CDP_11).
- Aucun colis isolé : un colis touche toujours un autre colis de sa palette (les tassements refusent un déplacement qui en isolerait un, la vérification émet un avertissement sinon).
- Palettes de rampe (3 t) : elles ne sont ouvertes qu'après celles de la soute.
- Palettes contenant des classes incompatibles entre elles : avertissement « ne pas charger côte à côte » (le positionnement dans l'avion reste hors périmètre, comme le précise le projet).

## Gabarit de la palette 8

La palette 8 est le premier emplacement de la rampe. Les consignes viennent d'un croquis à la main, « Gabarit rampe 8e palette » :
une vue de profil de la palette, de l'avant de l'avion (à gauche) vers l'arrière, sur 2,24 m, avec trois cotes : **32 cm « vide »**
à l'avant, **90 cm** en dessous d'une limite de **69 cm**, et **2,54 m** de hauteur totale. L'application les traduit ainsi :

| Zone, comptée depuis l'avant de la palette (y = 0) | Règle |
|---|---|
| 0 à 32 cm | aucun colis (zone vide) |
| 32 à 122 cm | sommet des colis à 69 cm au plus |
| 122 à 224 cm | toute la hauteur de la palette (254 cm) |

Les quatre valeurs (32, 90, 69 cm) et la case d'activation sont dans les paramètres (*Gabarit de la palette 8*). Le gabarit ne vaut que
pour l'emplacement n° 8 (premier de la rampe) : la palette 9 et celles de la soute n'en ont pas. Il est respecté par le moteur du
notebook à chaque phase (heuristique, VND, recentrage, tassement 3D : les accroches `[APPLICATION]` refusent un placement qui le
violerait, et le recentrage rigide du notebook, qui déplacerait le tas sans contrôle, est borné par l'application), contrôlé par la
vérification indépendante (erreur « gabarit ») et dessiné : marque sur le plan de la soute, volumes rouge (vide) et orange (zone
basse) en 3D, ligne dans la carte Palette et zones colorées sur la fiche palette. Les palettes 8 et 9 ayant les mêmes caractéristiques,
le notebook les croirait interchangeables : l'application les distingue pour que le gabarit reste sur la palette 8.

![Gabarit de la palette 8](docs/captures/gabarit_palette_8.png)

**Interprétation à confirmer.** Le croquis ne donne pas toutes les cotes :
- l'orientation (l'avant est supposé du côté y = 0 de la palette) ;
- la **pente** dessinée sur la zone basse : sa longueur n'est pas cotée, elle est modélisée par un **palier** (69 cm sur 90 cm) ; si la pente se prolonge plus loin, il suffit d'allonger la « zone basse » dans les paramètres ;
- la largeur du gabarit, supposée égale à celle de la palette (pas de rétrécissement sur les côtés).

Le **moteur de relais** (BIPAL / TRIPAL, plus de 150 colis) ne sait pas appliquer ce gabarit : il n'utilise jamais l'emplacement 8 tant
que le gabarit est actif, et le journal le signale ; avec ce moteur, la rampe n'offre donc qu'un emplacement (le 9).

## Plusieurs avions et ajout sans recalcul

**Estimation.** « Confectionner les palettes » lance d'abord un calcul sommaire (10 s au plus) : construction rapide des
palettes avec le moteur de l'application et borne par le volume de chaque destination (85 % du volume d'une palette). Le
plus grand des deux, rapporté aux emplacements libres d'un avion, donne le nombre d'avions proposé, même si le calcul complet
en demande parfois moins.

**Fenêtre *Avions*.** Un avion par carte, avec les caractéristiques par défaut (celles des paramètres) : plan de la soute
cliquable (emplacements indisponibles), passagers, charges et hauteurs de la soute et de la rampe, gabarit de la palette 8.
Le nombre d'avions se change en haut de la fenêtre.

**Répartition.** Les colis sont pris dans l'ordre des priorités (AOG, Immédiat, Urgent, Routine), puis par destination et
par DAT. Pour chaque avion sauf le dernier, une construction rapide, qui applique les regroupements obligatoires, retient
les palettes qui remplissent ses emplacements libres ; si un colis d'une priorité reste à terre, aucun colis moins
prioritaire ne part dans cet avion, et un groupe indivisible (un DAT qui tient sur une palette, par exemple) n'est jamais
coupé entre deux avions. Le notebook calcule ensuite les palettes de l'avion. Si des palettes restent sans emplacement, les
emplacements vont aux palettes les plus prioritaires et les autres colis passent à l'avion suivant, comme les colis que le
moteur de relais n'a pas pu placer sans enfreindre un regroupement. Une priorité trop grosse pour un avion, ou une
destination, peuvent être partagées entre deux avions. Les avions prévus en trop ne sont pas calculés (le journal le dit).

**Avion supplémentaire.** S'il reste du fret après le dernier avion, ces colis sont affichés comme non placés et une fenêtre
propose un avion de plus, avec les caractéristiques de base, modifiables. *Laisser ces colis à terre* garde le résultat
tel quel.

**Ajout sans recalcul.** *Placer sans recalcul* (formulaire, fenêtre d'import ou groupe des non placés) place les colis
sans toucher au reste du chargement, **d'abord sur une palette existante** (avion 1 en premier). Parmi les palettes d'un
avion où le colis tient, l'ordre est celui du notebook : celles qui portent déjà sa priorité, puis son DAT, puis celle qui
reste la moins haute, à la position la plus basse et la plus centrée. Les **regroupements obligatoires** s'appliquent, calculés
sur tous les colis des avions et les nouveaux : si la priorité ou le DAT du colis occupe déjà son nombre maximal de
palettes, il ne peut aller que sur l'une d'elles, et s'il n'y tient pas, il reste non placé, avec la raison. Un colis **sans destination** peut rejoindre une
palette de n'importe quelle destination ; un colis d'une autre destination ne la rejoint pas tant que « Une seule
destination par palette » est cochée. Ce n'est que si aucune palette existante ne convient que le colis part sur une
nouvelle palette d'un emplacement libre, et la notification en donne la raison (destination absente des palettes, ou pas
de place). En dernier recours, il va sur une palette sans emplacement du dernier avion, et l'application propose de
relancer l'optimisation complète.

| Fenêtre *Avions* (estimation et caractéristiques) | Deux avions, contenu de la palette à droite |
|---|---|
| ![Fenêtre Avions](docs/captures/avions.png) | ![Plusieurs avions](docs/captures/plusieurs_avions.png) |

### Colis non placés

Après un calcul, un colis saisi dans le formulaire et validé (bouton ou touche Entrée) n'est pas traité tout de suite : il
rejoint les **non placés**, en bas de la liste, sous une ligne rouge qui les sépare des colis placés (la liste défile
jusqu'à lui). Les colis restés sans place au calcul (trop grands, excédent) y sont aussi ; leur raison s'affiche au survol
de « non placé » et dans le détail du colis. En tête du groupe, trois choix :

| Choix | Ce qui se passe |
|---|---|
| **↻ Refaire le calcul** | Calcul complet avec tous les colis de la liste, comme « Confectionner les palettes » : toutes les palettes peuvent changer. |
| **⤓ Placer sans recalcul** | Les colis se placent là où ils tiennent, d'abord sur les palettes existantes (voir *Ajout sans recalcul* ci-dessus), sans calcul. |
| **⚙ Optimiser sans toucher aux palettes calculées** | La méthode du notebook (CDP_11, même pipeline et même budget) confectionne de **nouvelles palettes** pour ces colis seulement, sur les emplacements restés libres : ceux des palettes existantes et les sièges des passagers sont réservés. Les palettes déjà calculées ne changent pas, ni colis ajouté, ni colis déplacé. Avion 1 d'abord ; s'il n'a plus d'emplacement, l'avion suivant ; sans emplacement libre nulle part, les colis restent non placés et il faut refaire le calcul ou ajouter un avion. Un colis dont la priorité ou le DAT occupe déjà son nombre maximal de palettes ne peut pas ouvrir de nouvelle palette : il reste non placé (*Placer sans recalcul* peut le mettre sur une palette de son groupe). |

![Colis non placés en bas de la liste](docs/captures/liste_non_places.png)

### Supprimer ou modifier un colis après un calcul

La liste et le chargement calculé restent d'accord :

| Action dans la liste | Ce qui se passe |
|---|---|
| **🗑 Supprimer** un colis placé | Il disparaît de la liste **et du chargement** : la palette qui le portait est **confectionnée de nouveau, seule, sans lui**, par la méthode du notebook, sur le même emplacement (mêmes charge, dimensions et gabarit). Les autres palettes ne changent pas. Une palette vidée disparaît (les autres gardent leur numéro). |
| **Modifier** une caractéristique de placement (dimensions, masse, classe, fragile, non gerbable, munition, priorité, destination, DAT, quantité), dans la liste ou par ✎ | Le colis **quitte sa palette**, recalculée seule sans lui comme ci-dessus, et rejoint les **non placés** en bas de la liste, avec ses nouvelles valeurs et les trois mêmes choix que les colis ajoutés après le calcul. |
| Modifier le numéro, le commentaire, l'emballage ou la référence | Reporté tel quel dans le chargement, sans recalcul. |

Le recalcul de la palette se fait en arrière-plan, avec l'avancement affiché sur la vue 3D ; plusieurs modifications à la
suite sont traitées l'une après l'autre. Si le notebook ne rend pas une palette unique valide (cas rare, ou BIPAL / TRIPAL
qu'il ne connaît pas), la palette garde sa disposition, sans le colis, et le journal le dit ; la vérification signale alors
tout appui devenu insuffisant. Le journal de l'avion indique les colis retirés et le sort de chaque palette.

![Colis modifié après le calcul : retiré de sa palette, parmi les non placés](docs/captures/colis_modifie.png)

## Regroupements obligatoires

Depuis CDP_11, les options « Regrouper obligatoirement par priorité » et « Regrouper obligatoirement par DAT » (cellule 2 :
`regrouper_par_priorite`, `regrouper_par_DAT`) sont des **obligations** et ne sont **jamais relâchées** après un échec
(`contraintes_regroupement`, cellule 5). Les groupes sont : chaque priorité d'une destination, chaque DAT renseigné d'une
destination (étendu aux colis de priorités indivisibles qu'il traverse) et chaque DAT d'une priorité. Chaque groupe a une
**limite** de palettes, égale à une borne inférieure démontrable : 1 par défaut (« groupe indivisible »), davantage
seulement si la **masse**, le **volume**, l'**encombrement au sol** (colis plus hauts que la moitié de la hauteur utile)
ou une **clique de colis incompatibles deux à deux** (IATA, masse, dimensions) l'imposent. Un groupe ne peut jamais
occuper plus de palettes que sa limite.

| Où | Ce qui est appliqué |
|---|---|
| Calcul (notebook) | Heuristique par blocs indivisibles puis colis par colis contrôlés, transferts et échanges de la VND filtrés, contrôle indépendant après chaque phase. Le journal liste les groupes répartis parce qu'une règle supérieure l'impose. |
| Aucun placement conforme | Le notebook rend « aucun placement conforme trouvé » ; **rien n'est relâché** : le moteur de relais de l'application calcule avec les mêmes obligations et laisse non placés les colis qu'il ne peut pas placer sans les enfreindre, avec la raison (groupe, nombre de palettes, limite). Il ne pose une palette que sur un emplacement dont elle respecte la charge, la hauteur et l'emprise (palettes aux caractéristiques propres comprises). |
| Moteur de relais (BIPAL, TRIPAL, plus de 150 colis) | Un colis ne va que sur une palette où aucun de ses groupes ne dépasse sa limite ; transferts filtrés de même. |
| Plusieurs avions | Un groupe indivisible n'est jamais coupé entre deux avions ; chaque avion a ses propres obligations (celles du notebook, calculées sur ses colis). |
| Ajouts après un calcul | *Placer sans recalcul* et *Optimiser sans toucher aux palettes calculées* calculent les obligations sur tous les colis des avions et les nouveaux (voir plus haut). |
| Vérification | Un groupe sur plus de palettes que sa limite est une **erreur** (« DAT … : réparti sur 2 palettes (1, 2), maximum autorisé 1 (groupe indivisible) »). |

La borne ne prouve pas que le chargement est faisable : le notebook le dit lui-même (« la recherche ne prouve pas
l'impossibilité du chargement »). Quand tous les colis ont la même priorité et la même destination, la priorité forme un
seul groupe dont la limite vient souvent de la masse ou du volume ; si la géométrie demande davantage de palettes, aucun
placement n'est conforme et des colis restent non placés. Exemple : 9 colis de 1 000 kg de même priorité ont pour limite
⌈9 000 / 4 536⌉ = 2 palettes, mais une palette n'en porte que 4 ; le 9e reste non placé. Décocher « Regrouper obligatoirement par priorité » (ou par DAT)
supprime l'obligation correspondante ; les bornes sont calculées par le code même du notebook (`dat.py` les reprend pour
le moteur de relais, les ajouts et la vérification).

## Mémo

Le bouton **📋 Mémo**, dans la barre du haut, ouvre deux pages :

- **Séparation des IATA** : le tableau 9.3.A (séparation entre colis, 9.3.2), tel que le calcul l'applique (il est lu dans
  `data/iata_9_3_A.json`). Une croix interdit de charger les deux étiquettes l'une contre l'autre : l'application ne les
  met jamais sur la même palette. Entre deux colis de classe 1 : voir 9.3.2.2.5. Colonne 9 : voir 9.3.2.1.3.
- **Codes OACI** : les 16 aéroports de métropole et les 31 hors métropole des affiches, avec une recherche par nom ou par
  code (sans tenir compte des accents). Sur l'affiche, le code de H5 (OJPH) est barré et corrigé à la main en **OJHF** :
  c'est OJHF qui est retenu. La liste est dans `data/codes_oaci.json`, modifiable ; les champs *Destination* proposent ces
  codes, et le détail d'une palette affiche le nom de l'aéroport à côté du code.

| Séparation des IATA | Codes OACI |
|---|---|
| ![Mémo, séparation des IATA](docs/captures/memo.png) | ![Mémo, codes OACI](docs/captures/memo_oaci.png) |

## Le pipeline du notebook CDP_11

Même enchaînement que `optimiser_palettes` du notebook `CDP_11` (cellule 45). Le journal de calcul de l'interface rend compte de chaque phase.

| Phase | Ce qui se passe | Code du notebook |
|---|---|---|
| **1. Placement heuristique** | **Six essais** de construction par points extrêmes : grande base, difficulté, volume, masse, un essai de **plateformes** (couches partielles de hauteurs proches, regard en avance sur trois colis, marge de hauteur de 5 cm) puis, quand la palette le permet, un essai sur le **module 120 × 80** (trois bases 80 × 120 et deux 120 × 80). Les colis à étiquette passent d'abord et touchent une face de largeur. Les obligations de regroupement (`contraintes_regroupement`) filtrent les palettes candidates : deux stratégies sont essayées, **blocs obligatoires** (les groupes indivisibles placés ensemble) puis **ordre individuel contrôlé** (colis par colis, chaque répartition vérifiée), et la meilleure est gardée ; si aucune ne réussit, le notebook rend « aucun placement conforme trouvé », sans rien relâcher. À hauteur égale, chaque colis prend la position qui a le plus de **contact latéral** avec ses voisins (faces verticales jointives), avant la surface au sol, l'appui et le centrage. Le meilleur essai est conservé selon : nombre de palettes, palettes d'armes, hauteur globale, surface au sol, somme des hauteurs, contact latéral, centrage. | `construire_placement_heuristique`, `choisir_heuristique`, `surface_contact_lateral` |
| **2. VND** | *Variable Neighborhood Descent* pendant le budget indiqué : **reconstruction** de deux palettes en une (essais gloutons sur copie), **transferts** entre palettes (contrôlés par les obligations de regroupement), **replacements** plus bas (autre position, autre orientation) puis **échanges** de deux colis. Une amélioration acceptée relance les voisinages. Le score est lexicographique : nombre de palettes, palettes d'armes, concentration du chargement, hauteur maximale, somme des hauteurs, contact latéral, surface au sol. Chaque proposition passe par le contrôle indépendant avant d'être acceptée. | `ameliorer_vnd`, `reconstruire_paire_palettes`, `fusionner_palettes`, `tasser_colis_verticalement` |
| **3. Recentrage** | Translation rigide de chaque tas vers le centre de la palette, sans changer ses contacts. | `recentrer_tas_rigidement` |
| **4. Tassement 3D et empilements** | Chaque colis glisse vers le centre selon x, y et z, au millimètre, tant que le chargement reste valide ; la hauteur d'une palette n'augmente jamais ; le tas est recentré à la fin. Puis les **empilements** (colis liés par leurs appuis) sont translatés d'un bloc vers le centre, sans rotation ni changement de hauteur, à condition qu'aucun appui ne diminue et que le contrôle indépendant l'accepte ; s'il y a eu une translation, un passage individuel supplémentaire suit. Enfin le notebook **vérifie les appuis** colis par colis (surface portée maximale, déplacements horizontaux individuels). | `tasser_colis_vers_centre`, `tasser_empilements_vers_centre`, `reprendre_tassement_individuel`, `verifier_maximisation_appuis` |

Après l'heuristique et après chaque phase, le **contrôle indépendant** (`controler_chargement_independant`) recalcule les contraintes depuis les entrées : masses, limites, collisions, orientations, appui minimal, accès des colis à étiquette, incompatibilités, obligations de regroupement (un groupe sur plus de palettes que sa limite est une erreur ; les séparations imposées sont listées). Si une phase échoue au contrôle, la dernière solution valide est restaurée. La VND compare les solutions par concentration avant la hauteur : une amélioration acceptée peut donc augmenter la hauteur. Les recherches sont bornées et ne garantissent pas un optimum global.

Étapes affichables dans la vue 3D : `apres_iata` (colis IATA seuls, vue partielle), `heuristique` (fin de la phase 1), `apres_vnd`, `apres_recentrage` et `finale`. Le tableau de qualité donne les mêmes indicateurs pour chacune ; la compacité y est la « Compacité pavé » du notebook.

**Exemple du notebook (54 colis, 2 290 kg, 27 DAT)** : *Exemples… → CDP* charge les colis et les paramètres de la cellule 2 de CDP_11 (274 × 224 cm sans couloir, appui minimal de 80 %, sans gabarit ni règle propre à l'application) ; le budget de temps réglé n'est pas modifié. Valeurs relevées en exécutant le notebook : la priorité 1 (les 54 colis) a une limite de 2 palettes (colis incompatibles), les DAT de 1 ou 2 ; avec la stratégie retenue (ordre individuel contrôlé), les quatre premiers essais donnent 2 palettes (2,84 / 3,34 / 3,37 / 4,03 m de hauteurs cumulées), les essais 5 (plateformes) et 6 (module 120 × 80) échouent faute de respecter les obligations, l'essai 1 (grande base) est retenu, soit **2 palettes dès l'heuristique**, de 30 et 24 colis. Le moteur de l'application retrouve exactement les six essais et les mêmes positions ; la VND dépend du budget de temps, donc du matériel. Avec le budget par défaut (240 s), compter une trentaine de secondes d'heuristique, jusqu'à 4 minutes de VND (elle s'arrête avant si plus rien ne s'améliore), puis les tassements et la vérification des appuis (de l'ordre de 10 s).

## Correspondance avec le notebook CDP_11

| Notebook `CDP_11` | Application |
|---|---|
| Cellule 2 : `regrouper_par_destination`, `regrouper_par_priorite`, `regrouper_par_DAT`, `temps_limite`, `support_minimal`, `marge_hauteur` | Paramètres *Calcul · cellule 2* : « Une seule destination par palette », « Regrouper obligatoirement par priorité », « Regrouper obligatoirement par DAT », « Budget de calcul » (240 s), « Support minimal » (80 %), « Marge de hauteur du 5e essai » (5 cm). Ce sont les valeurs par défaut. |
| Cellule 2 : `palettes` (`M`, `L`, `W`, `H`, 7 de 4 536 kg et 2 de 3 000 kg) | Paramètres *Emplacements de palettes* : 7 emplacements de soute et 2 de rampe, chacun libre ou indisponible (plan de la soute), avec la charge `M` et les dimensions `L`, `W`, `H` de chaque zone, ou de chaque emplacement si « Palettes identiques » est décochée (le notebook accepte des palettes différentes) |
| Cellule 2 : `colis` | `data/exemple_cdp.json` (*Exemples… → CDP*) |
| Cellule 2, données `(id, masse, longueur, largeur, hauteur, r, IATA, DAT, priorité, destination)` | `Colis` : `numero` (4 derniers chiffres de « Cargo Nat Ref 2 »), `dat` (« Cargo Nat Ref 1 » complet), `classe`, `priorite` (1 à 4), `destination` ; `r = 1` si « Non gerbable » est cochée, `r = 0` sinon |
| Cellule 4 : catégories `A` (WEAPONS) et `B` (WEAPONRY SECURITY PARTS), accès IATA sur les faces x | classes `ARME` et `SECU` (`iata.classe_notebook`) : incompatibles entre elles, sans accès imposé ; colis IATA collés aux faces x pendant la construction |
| Cellules 4 et 5 : règles IATA, `partition_DAT`, `contraintes_regroupement`, `repartition_autorisee`, `blocs_indivisibles` | `palettiseur/notebook_cdp.py` (code repris tel quel) ; `geometrie.cotes_visibles` ; `dat.obligations` (mêmes bornes, calculées par le code du notebook) pour le moteur de relais, les ajouts et la vérification |
| Cellules 6 à 16 : classement, heuristique à six essais, stratégies « blocs obligatoires » et « ordre individuel contrôlé » | `notebook_cdp.construire_placement_heuristique`, `choisir_heuristique` |
| Cellule 14 : contact latéral (`surface_contact_lateral`, `contact_lateral_total`) | `notebook_cdp` (inchangé) ; total affiché dans le journal de calcul |
| Cellules 17 à 19, 27 : replacement plus bas | `notebook_cdp.tasser_colis_verticalement` |
| Cellules 20 et 28 : recentrage, tassement 3D | `notebook_cdp.recentrer_tas_rigidement`, `tasser_colis_vers_centre` (inchangés) |
| Cellule 29 : vérification des appuis | `notebook_cdp.verifier_maximisation_appuis` |
| Cellules 30 à 32 : groupes d'appui, translation collective des empilements, reprise individuelle | `notebook_cdp.groupes_lies_par_appuis`, `tasser_empilements_vers_centre`, `reprendre_tassement_individuel` (inchangés) |
| Cellules 33 à 40 : transferts entre palettes | `notebook_cdp.fusionner_palettes` |
| Cellule 41 : contrôle indépendant | `notebook_cdp.controler_chargement_independant` |
| Cellules 42 à 44 : score, reconstruction de deux palettes en une, VND | `notebook_cdp.score_vnd`, `reconstruire_paire_palettes`, `ameliorer_vnd` |
| Cellule 45 : `optimiser_palettes` | `notebook_cdp.Contexte.executer` (mêmes contrôles et restaurations), puis `optimisation._optimiser_notebook` pour le journal |
| Cellules 24 et 25 : `calculer_indicateurs`, `afficher_indicateurs` | `indicateurs.py` et tableau « Qualité des palettes » : hauteur, compacité, remplissage volumique, centre de masse, décalage horizontal (mêmes définitions, testées contre `calculer_indicateurs`) |
| Cellules 46 à 50 : bilan et graphiques | journal de calcul, vue 3D, étapes `apres_iata` / `heuristique` / `apres_vnd` / `apres_recentrage` / `finale` |

**Différences et ajouts**

- Unités et repère : le notebook travaille en mètres avec l'origine au centre de la palette et le centre des colis ; l'application en cm avec le coin minimal (conversions dans `notebook_cdp`). Les axes sont les mêmes (x = 274 cm, y = 224 cm) et les côtés d'accès sont les extrémités de l'axe x ; le couloir de 14 cm est une option de l'application. L'axe y est possible : le problème est alors transposé avant d'être donné au notebook.
- **Accroches** : quatre points du code du notebook, marqués « [APPLICATION] », laissent l'application ajouter ses règles (gabarit de la palette 8, lourd sur léger, fragile, classes absentes du tableau 9.3.A). Elles ne sont branchées que si une de ces règles est active ; sans elles (gabarit décoché, aucune option), le code du notebook s'exécute exactement comme dans le notebook. Un test compare l'arbre syntaxique de chaque cellule reprise à celui du notebook. L'absence de colis isolé n'est pas garantie par ce moteur (la vérification la signale).
- **Gabarit de la palette 8** : ajout de l'application (croquis du projet), absent du notebook ; il remplace aussi le recentrage rigide du notebook par une version bornée sur cette seule palette.
- **Catégories A et B** : depuis CDP_7, plus d'accessibilité latérale imposée ; seules leur incompatibilité mutuelle et la préférence de regroupement des armes demeurent.
- **Munitions, TRIPAL exclusive, plusieurs avions, ajout sans recalcul** : ajouts de l'application, absents du notebook. Les munitions passent par les accroches (au sol, rien d'autre au-dessus, visibles d'un côté) ; la répartition entre avions appelle le notebook une fois par avion.
- **Regroupement impossible** : dans CDP_11, priorité et DAT sont des obligations, jamais relâchées. Si le notebook ne trouve aucun placement conforme, le moteur de relais calcule avec les mêmes obligations et laisse non placés les colis qu'il ne peut pas placer sans les enfreindre ; le journal et le motif de chaque colis le disent. Une cargo list dont tous les colis ont la même priorité et la même destination peut ainsi laisser des colis à terre (voir [Regroupements obligatoires](#regroupements-obligatoires)) : décocher le regroupement obligatoire par priorité lève cette obligation.
- **Relais pour ce que le notebook ne traite pas** : le notebook ne connaît ni la BIPAL ni la TRIPAL, et son code n'est pas optimisé (au-delà de 150 colis, trop lent). Dans ces cas seulement, ou si le notebook échoue, un moteur de relais de l'application calcule (placement multi-départ, fusion, tassement vertical, recentrage, tassement horizontal ; avec les regroupements obligatoires, sans gabarit de la palette 8 ni caractéristiques propres à chaque emplacement) et le journal le dit. Il n'y a plus de choix de méthode dans les paramètres.
- **Un seul budget de temps**, comme le notebook : `temps_limite` (240 s) = « Budget de calcul ». C'est le budget de la VND ; l'heuristique, les contrôles, le recentrage, le tassement 3D et la vérification des appuis n'en ont pas besoin et s'y ajoutent. Le moteur de relais utilise le même paramètre : chacune de ses phases de recherche peut en utiliser la totalité (et s'arrête avant si plus rien ne s'améliore).
- SCIP est retiré, comme dans le notebook : plus de moteur exact, plus de dépendance `pyscipopt`.
- Le support minimal passe de 90 % à 80 % (`support_minimal` du notebook).
- Règles de l'application absentes du notebook (toutes optionnelles, sauf le gabarit de la palette 8, les classes IATA supplémentaires et les formats BIPAL / TRIPAL, qui ne servent que si le notebook ne sait pas traiter le colis) : colis lourd/léger, fragile, couloir, classes IATA supplémentaires (1.4S, 6.x, 7), BIPAL/TRIPAL. La matière d'emballage n'est plus une règle.
- La rampe a ses propres dimensions et sa propre charge ; sa forme oblique n'est pas modélisée, hormis le gabarit de la palette 8 (palier à 69 cm).
- Les paramètres enregistrés par une version précédente du navigateur sont ignorés (nouvelle clé de stockage), pour repartir des valeurs de la cellule 2 ; les paramètres retirés qu'un ancien projet enregistré contiendrait sont ignorés.
- Le **sens des côtés** a changé avec CDP_7 : l'axe x (274 cm) est maintenant celui des côtés par défaut. Un projet enregistré avec l'axe y garde son choix.

## Parité avec le notebook

Le fichier `tests/reference/CDP_11.ipynb` est le notebook ; `tests/test_parite_notebook.py` en **exécute les cellules 2 à 45** et compare ce qu'il calcule à ce que calcule l'application avec ses paramètres par défaut :

- les entrées : paramètres, 9 palettes (7 × 4 536 kg et 2 × 3 000 kg) et 54 colis sont ceux de la cellule 2 ;
- **le code lui-même** : l'arbre syntaxique de chaque cellule reprise (3 à 45, hors affichage) est identique à celui du notebook, aux quatre accroches `[APPLICATION]` près ;
- l'heuristique sur les 54 colis : mêmes six essais (palettes, hauteurs, positions testées), même essai retenu (le 1er), **chaque colis exactement à la même position** ;
- le même placement quand les colis viennent de l'import du manifeste Excel, avec ses 10 cartons, 18 fibres et 13 bois : la matière ne change rien ;
- le recentrage, le tassement 3D, la translation des empilements, la reprise individuelle, le contact latéral, la vérification des appuis, `calculer_indicateurs`, `score_vnd` et le contrôle indépendant, appliqués au même état ;
- le pipeline complet (heuristique, VND, recentrage, tassements) sur 30 colis, dont la VND s'arrête d'elle-même : les états `apres_iata`, `heuristique`, `apres_vnd`, `apres_recentrage` et `finale` ont les mêmes coordonnées que ceux du notebook ;
- les indicateurs de qualité affichés par l'application : mêmes valeurs que `calculer_indicateurs` ;
- une contre-épreuve : activer le couloir ou « lourd jamais sur léger » écarte le résultat de celui du notebook, d'où leur désactivation par défaut.

La VND s'arrête au bout du budget quand le problème est grand (54 colis) : son résultat dépend alors du temps et du matériel, aussi bien dans le notebook que dans l'application, et seul le nombre de palettes final peut être comparé.

## Architecture du code

```
main.py                     point d'entrée (fenêtre pywebview ou navigateur)
lancer.bat / build_windows.bat / PaletteA400M.spec   lancement et packaging Windows
palettiseur/
  modeles.py                Colis, TypePalette, Placement, Palette, Parametres, Etape, Resultat
  iata.py                   classes de colis spéciaux, couleurs, règles de séparation
  geometrie.py              orientations, chevauchement, support, contacts
  optimisation.py           exécution du notebook, journal, et moteur de relais (placement multi-départ, fusion, tassements)
  dat.py                    obligations de regroupement par priorité et DAT (relais, ajouts, vérification)
  verification.py           contrôle indépendant du plan (erreurs / avertissements)
  coloriage.py              bornes de la heat map
  avion.py                  emplacements libres, plan de la soute, attribution des palettes aux emplacements, bilan de masse
  indicateurs.py            indicateurs de qualité d'une palette (cellules 24 et 25 du notebook)
  notebook_cdp.py           code du notebook CDP_11 repris tel quel, accroches et conversion vers l'application (gabarit compris)
  flotte.py                 plusieurs avions : estimation, répartition par priorité, avion supplémentaire, ajout sans recalcul,
                            placement optimisé des non placés sans toucher aux palettes calculées
  fichiers.py               import CSV / JSON, exports
  import_cargo.py           lecture des cargo lists modifiée et brute (colonnes, classes, numéro de série, emballage, destination)
  lecteur_xlsx.py           lecteur .xlsx et .ods sans dépendance (zip + XML)
  emballages.py             matières d'emballage (information)
  api.py                    fonctions appelées par le serveur (exemples, sérialisation, calcul en arrière-plan)
  serveur.py                serveur HTTP local (fichiers statiques + API JSON)
data/iata_9_3_A.json        tableau IATA 9.3.A éditable (appliqué par le calcul et affiché dans le mémo)
data/codes_oaci.json        codes OACI des aéroports du mémo et des suggestions de destination (éditable)
data/exemple_cdp.json       les 54 colis du notebook (dont 5 dangereux) et leurs paramètres
data/exemple_cargo.xlsx     manifeste Excel d'exemple (54 colis dont 14 armes et 10 pièces de sécurité)
data/import_cargo.json      mots-clés armes / pièces de sécurité de l'import Excel (éditable)
data/emballages.json        matières d'emballage et mots-clés du manifeste (éditable)
ui/                         interface : index.html, style.css, app.js, vue3d.js (Three.js embarqué), separateurs.js (panneaux
                            redimensionnables), plan_soute.js (plan de la soute)
tests/                      tests pytest (dont parcours complet de l'interface dans Chromium)
tests/reference/CDP_11.ipynb le notebook de référence, exécuté par les tests de parité
docs/captures/              captures d'écran
```

L'interface est une page web servie sur `127.0.0.1` uniquement ; rien ne sort du poste. Le cœur n'utilise que la bibliothèque standard de Python.

## Tests

```bash
pip install pytest            # + playwright pour les tests d'interface, openpyxl pour comparer le lecteur .xlsx (ignorés sinon)
python -m pytest tests -q
```

Les tests couvrent la géométrie, le tableau IATA, chaque phase du pipeline (validité d'un chargement, visibilité IATA, fusion, tassement vertical et horizontal, recentrage, zones), l'heuristique sur des listes aléatoires (aucune erreur de vérification, y compris pour chaque état intermédiaire, avec et sans les règles du projet), la **parité avec le notebook** (voir [ci-dessus](#parité-avec-le-notebook) : le notebook est exécuté et comparé position par position), les regroupements obligatoires (bornes identiques à celles du notebook, DAT conflictuels, DAT trop lourd, aucun relâchement, vérification en erreur), les catégories A et B, le gabarit de la palette 8 (moteur, vérification, plan, 3D), les deux axes des côtés, la visibilité des colis dangereux à chaque étape, le couloir, la matière d'emballage sans effet, les emplacements, le plan de la soute et les palettes aux caractéristiques propres, les indicateurs de qualité, l'absence de colis isolé, le lecteur `.xlsx` (comparé à openpyxl) et `.ods`, l'import des cargo lists modifiée et brute, les nouveautés de CDP_8 (priorités, destinations, colis non gerbables, munitions, TRIPAL exclusive, répartition sur plusieurs avions, avion supplémentaire, ajout sans recalcul : `tests/test_cdp8.py`), l'ajout sans recalcul sur les palettes existantes d'abord et le mémo (`tests/test_cdp9.py`), le placement optimisé des colis non placés sans toucher aux palettes calculées (`tests/test_non_places.py`), les obligations dans le moteur de relais, la répartition entre avions et les ajouts, et le retrait d'un colis supprimé ou modifié avec le recalcul de sa seule palette (`tests/test_cdp11.py`), la vérification, la heat map, l'import/export, le calcul en arrière-plan, le moteur de relais et l'interface dans Chromium (parcours complet avec import Excel, import brut modifiable, plusieurs avions et ajout sans recalcul, mémo, surbrillance depuis la liste et groupe des non placés, suppression et modification d'un colis après un calcul, liste modifiable, séparateurs, plan de la soute, palettes identiques ou non, ordre de la colonne de droite, avancement du calcul). Compter une quinzaine de minutes pour toute la suite : le notebook n'est pas optimisé (une trentaine de secondes pour l'heuristique des 54 colis, exécutée plusieurs fois) et le parcours d'interface calcule plusieurs plans. Pour régénérer les captures : `PALETTISEUR_CAPTURES=docs/captures python -m pytest tests/test_interface.py`.

## Limites et pistes d'amélioration

- Les colis sont modélisés comme des pavés (comme les données MEAT / SILRIA) ; les formes réelles (pneus, hélices) ne sont pas traitées.
- La forme oblique des emplacements de rampe n'est pas modélisée (seulement des dimensions, une hauteur et une charge propres à la rampe) ; le gabarit de la palette 8 est un palier (32 cm vides, 69 cm sur 90 cm) tiré d'un croquis sans toutes les cotes, à confirmer.
- Le moteur de relais (BIPAL / TRIPAL, plus de 150 colis) ignore le gabarit de la palette 8 et n'utilise pas cet emplacement.
- Plusieurs avions : l'estimation est sommaire ; chaque avion dispose du budget de calcul complet, le temps total croît donc avec le nombre d'avions ; si le notebook doit reporter des palettes, la priorité stricte entre avions est respectée palette par palette, pas colis par colis (un colis Routine peut combler une palette de l'avion 1).
- L'ajout sans recalcul cherche seulement une place libre sur les palettes existantes, sans déplacer les colis déjà placés : le chargement obtenu est moins compact qu'un nouveau calcul. Un colis d'une autre destination ouvre une nouvelle palette tant que « Une seule destination par palette » est cochée.
- « Optimiser sans toucher aux palettes calculées » ne remplit pas les palettes existantes : même pour un seul petit colis, il ouvre une nouvelle palette (c'est le rôle de « Placer sans recalcul » de compléter les palettes existantes). Il lui faut un emplacement libre.
- Le positionnement des munitions « sur un bord accessible » est contrôlé par la visibilité depuis un côté, comme les colis IATA ; leur ordre réel de chargement reste celui du mécanicien navigant.
- Les sièges des passagers sont supposés prendre les emplacements de l'avant de la soute ; le plan permet de corriger cette hypothèse en déclarant des emplacements indisponibles.
- Le plan de la soute est schématique : il numérote les emplacements dans l'ordre où les palettes les occupent, sans position exacte dans l'avion (« le positionnement reste hors périmètre »).
- La règle de masse est appliquée entre un colis et ses porteurs directs, pas sur la charge cumulée d'une pile.
- La résistance mécanique des colis, la stabilité dynamique en vol et l'arrimage (sangles, filet) ne sont pas calculés.
- Le moteur du notebook n'est pas optimisé : une trentaine de secondes pour l'heuristique de 54 colis, plus le budget de la VND (240 s par défaut, à réduire dans les paramètres pour un essai rapide) ; le calcul ne peut pas être interrompu en cours de route ; au-delà de 150 colis, ou avec des BIPAL / TRIPAL, le moteur de relais de l'application prend la main.
- Les échanges de la VND sont des essais bornés par le budget : le résultat dépend du temps accordé et du matériel, pas seulement des données.
- Pistes : charge cumulée par colis, priorisation CSOA des UAT, déplacement manuel d'un colis dans la vue 3D, lecture directe des exports MEAT / SILRIA, groupes de compatibilité des explosifs (9.3.2.2.5), accélérer le code du notebook.

## Licence des composants tiers

Three.js (`ui/vendor/`) est distribué sous licence MIT (`ui/vendor/LICENSE-three.txt`).
