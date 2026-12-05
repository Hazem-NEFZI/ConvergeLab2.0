# ConvergeLab : rapport court

*Un flux de reprise expérimental, guidé par la signature d'échec, pour les
calculs éléments finis non linéaires qui échouent.* Il ne s'agit pas d'une
nouvelle méthode scientifique : l'outil applique des idées connues (sélection
d'algorithme à partir de caractéristiques, plus proches voisins avec abstention,
reprises successives sous budget) à la reprise de calculs non linéaires, avec
des garde-fous d'ingénierie. Voir `docs/research_note.md`.

## 0. Point de départ

Les calculs éléments finis non linéaires (contact, frottement, grandes
déformations, matériaux quasi incompressibles) n'aboutissent pas toujours, et
chaque échec coûte du temps d'ingénieur. Ce projet teste, sur un banc public et
entièrement généré, une idée simple : lire la signature de l'échec dans les
journaux pour choisir une reprise purement numérique. **Aucun modèle ni aucune
donnée industriels n'ont été utilisés, et rien ici ne montre que l'outil
aiderait sur des modèles industriels réels.**

## 1. Logiciel qui fonctionne (testé)

* Bibliothèque Python (licence BSD-3-Clause), indépendante du solveur grâce à un
  contrat d'adaptateur. **Un seul adaptateur réel : CalculiX ccx 2.21.** Il
  exécute le solveur, analyse les journaux (`.sta`, `.cvg`, sortie standard,
  `.dat`), déclare ses capacités et reprend depuis la fin d'un pas
  (`*RESTART`). Pour les solveurs inconnus : un format d'import JSON/CSV
  documenté (`convergelab-log-v1`, analyse seule) et un modèle d'adaptateur.
  Aucune compatibilité n'est revendiquée sans tests réels.
* Signature d'échec : 27 caractéristiques documentées (formule, unité, source,
  raison d'absence) et une catégorie fondée sur les indices :
  infrastructure, solveur non linéaire, entrée invalide, instabilité physique
  *suspectée*, inconnue.
* 7 actions **numériques** exécutables. Les actions qui modifient la physique
  (frottement, pénalité de contact, matériau, stabilisation, passage en
  dynamique, etc.) sont seulement prévisualisées, pour décision manuelle. Une
  empreinte vérifie que la physique reste inchangée.
* Répertoires d'exécution neufs et en lecture seule après exécution ; l'entrée
  d'origine n'est jamais modifiée. Budget par cas (tentatives, temps CPU, limite
  par tentative).
* États de vérification séparés : processus terminé, solveur convergé,
  vérification réussie, vérification échouée, « convergé, vérification
  incomplète ». Ce dernier n'est jamais compté comme une reprise.
* Politiques A (séquence fixe), B (règles) et C (classement par plus proches
  voisins avec abstention, expérimental). Base SQLite locale, ligne de
  commande en mode recommandation (aucune exécution sans `--execute`) et
  tableau de bord HTML statique.
* Tests : `python -m pytest -q` → **101 réussis**, dont 8 tests d'intégration
  avec le vrai `ccx` 2.21.

## 2. Expériences réellement exécutées

* **Étape 1 (contrôles du solveur).** L'exemple officiel CalculiX `contact1`
  est reproduit (écart maximal 1,7e-16). La compression homogène d'un bloc sans
  frottement correspond à la solution analytique Néo-Hooke à 3,3e-6 près. Le
  contrôle de l'anneau n'est qu'un contrôle de plausibilité.
* **Banc d'essai.** 168 cas générés (96 blocs, 72 anneaux, compression contre
  un plateau rigide, contact par pénalité, frottement de Coulomb, matériau
  *illustratif*), en 16 groupes de modèles de base. Chaque cas est lancé tel
  quel. Chacune des 7 actions est ensuite exécutée sur chaque cas à reprendre,
  depuis le même état initial. Deux références raffinées sont calculées par cas.
  Au total, 892 calculs CalculiX et 2,9 heures CPU.
* **Comparaison des politiques.** Mêmes cas, même budget. Validation croisée
  groupée par modèle de base (4 plis). C est réglé sur les groupes
  d'entraînement uniquement, puis figé (empreinte) avant le test. S'y ajoutent
  des ablations, un ordre aléatoire et un oracle (borne supérieure),
  des intervalles bootstrap par grappes et des balayages de budget.
* **Vérification en direct.** La politique B a été rejouée en direct, avec de
  vrais calculs CalculiX, sur 13 cas : 8 tirés au hasard et les 5 cas
  récupérables. La séquence d'actions et l'état final sont identiques à
  celles du rejeu hors ligne dans 13 cas sur 13.
* **Expérience 2 (rapportée séparément).** Conçue après l'expérience 1 pour
  tester l'hypothèse là où elle a un sens : des échecs dus aux **réglages
  numériques soumis**, sur des modèles dont la réponse est vérifiable. Le
  protocole, la règle de décision et l'empreinte du code des politiques ont été
  écrits **avant** tout calcul (`docs/experiment2_protocol.md`).
  * 61 modèles (ceux de l'expérience 1 qui ont une référence fiable) ×
    5 réglages soumis plausibles = 305 cas, soit 731 calculs CalculiX.
  * Les 5 réglages : incrément égal au pas entier, incrément minimal trop
    grand, trop peu d'incréments autorisés, contrôles de Newton serrés,
    incréments fixes grossiers.
  * La vérification en direct concorde avec le rejeu hors ligne dans 43 cas
    sur 43.
* **Sensibilité aux tolérances.** Toutes les simulations enregistrées ont été
  revérifiées avec des tolérances multipliées par 0,5 et par 2, sans nouveau
  calcul et sans changer les tolérances retenues.

## 3. Résultats mesurés

* Telles que soumises, 99 simulations sur 168 convergent. Mais **9 de ces 99
  sont rejetées par la vérification** : 2 avec des éléments retournés
  (det F < 0), d'autres avec des écarts d'effort de 2 à 16 %. 18 autres ne
  peuvent pas être vérifiées. Les échecs se concentrent sur les blocs avec
  frottement : 62 échecs sur 72.
* Sur les 78 cas à reprendre, **seuls 5 peuvent être récupérés avec une
  solution vérifiée** par l'une des 7 actions.

| politique | reprises vérifiées | CPU total (s) |
|---|---|---|
| A séquence fixe | 5 / 78 | 1376 |
| B règles | 5 / 78 | 1310 |
| C classement par historique | 5 / 78 | 1376 |
| C, abstention vers revue manuelle | 1 / 78 | 3 |
| ordre aléatoire (moyenne de 20) | 5 / 78 | 1773 |
| oracle (connaît les résultats) | 5 / 78 | 14 |

* **La politique expérimentale C ne fait pas mieux que la séquence fixe.** A, B
  et C atteignent toutes les 5 reprises de l'oracle : ce banc ne permet pas de
  les départager. L'hypothèse (le classement guidé par la signature augmente le
  nombre de reprises vérifiées à budget fixé) n'est **ni confirmée ni
  réfutée**.
* C s'abstient presque toujours : pour la plupart des cas, aucune action n'a
  réussi chez ses voisins. Elle revient alors à A, ce qui est le comportement
  prévu, sans gain.
* B consomme 4,8 % de CPU en moins que A. L'intervalle de confiance de la
  différence par cas, [-2,4 ; +0,8] s, contient zéro : aucune différence
  démontrée.
* Le vrai levier est **le moment de s'arrêter** : A dépense 1362 de ses 1376 s
  CPU sur des cas irrécupérables. Envoyer les abstentions de C en revue
  manuelle coûte 3 s au lieu de 1376, mais perd 4 reprises sur 5.
* **La vérification change la réponse** : avec A, dans 7 cas, le premier essai
  convergé a été rejeté par la vérification ; sans elle, il aurait été compté
  comme une reprise.

**Expérience 2 (réglages numériques soumis, 305 cas).** 48 cas sont à reprendre
et 43 sont récupérables. `inc_conservative`, la première action de la séquence
fixe, les récupère tous les 43.

Les 5 autres cas sont un seul modèle dont la référence raffinée elle-même
viole le seuil de validité des éléments (det F = 0,153 < 0,2). C'est un problème
de maillage pour l'ingénieur, pas de solveur.

| politique | reprises vérifiées | CPU total (s) |
|---|---|---|
| A séquence fixe | 43 / 48 | 140 |
| B règles | 43 / 48 | 175 |
| C classement par historique | 43 / 48 | 140 |
| oracle | 43 / 48 | 108 |

* Critère principal, fixé à l'avance : la différence C - A est de 0 reprise,
  intervalle [0 ; 0]. L'hypothèse **n'est pas démontrée**.
* **B coûte mesurablement plus cher que A** : +0,7 s CPU par cas, intervalle
  [+0,4 ; +1,0], soit +25 %. Sa règle « incrément sous le minimum » propose
  d'abord une action deux fois plus coûteuse. C coûte autant que A.
* Même un choix parfait de l'action (l'oracle) n'économiserait que 23 % du
  calcul de A.

**Sensibilité aux tolérances.** Le nombre de résultats « convergés mais faux »
dépend fortement des tolérances. Dans l'expérience 1, il va de 6 à 18 sur 99 ;
dans l'expérience 2, de 2 à 33 sur 261. La conclusion sur les politiques ne
change pas : A, B et C restent à égalité, ou B a une reprise de moins.

**En une phrase.** Dans les deux expériences, les politiques guidées par la
signature n'ont jamais récupéré plus de cas que la séquence fixe : une seule
action d'incrémentation prudente récupérait tout ce qui était récupérable. Ce
qui a montré sa valeur ici, c'est la **vérification**, qui rejette les résultats
convergés mais faux, et la décision **d'arrêter**.

## 4. Hypothèses non vérifiées

* Que les signatures d'échec observées sur ce banc 2D (blocs et anneaux en
  caoutchouc illustratif comprimés contre un plateau, contact par pénalité,
  frottement de Coulomb) ressemblent à celles de modèles industriels réels.
  Ceux-ci comportent souvent des matériaux composites, de la géométrie 3D, des
  pré-charges, plusieurs zones de contact et des chargements en plusieurs
  étapes. Rien de cela n'est modélisé.
* Qu'un classement fondé sur l'historique (politique C) gagnerait à disposer de
  beaucoup plus de cas d'échec comparables. C'est plausible, mais non montré ici.
* Que les actions numériques disponibles dans un solveur industriel (reprise
  depuis un point de reprise, contrôles d'incrément, stabilisation autorisée ou
  non) correspondent à celles de l'adaptateur CalculiX. Chaque solveur expose
  des diagnostics et des possibilités de reprise différents.
* Une signature numérique n'est pas la preuve d'une cause physique : la
  catégorie « instabilité physique suspectée » reste une suspicion.

## 5. Ce qu'il faudrait pour l'essayer sur de vrais calculs industriels

1. Quel solveur, quelle version, et quels diagnostics sont accessibles (fichier
   d'état, historique des itérations, messages) ?
2. Qu'est-ce qui compte comme un échec : arrêts du solveur seulement, ou aussi
   dépassements de temps, plantages, résultats convergés mais rejetés ? Avec
   quelle fréquence chacun se produit-il ?
3. Quelle est la séquence de chargement exacte des cas qui échouent ?
4. Quels journaux et quels points de reprise (fichiers de restart) sont
   conservés pour les calculs en échec ?
5. Quels réglages numériques peuvent être modifiés pendant une reprise, et
   lesquels sont figés par la méthode ou par la validation ?
6. Qu'est-ce qui définit une solution reprise acceptable (contrôles,
   tolérances) ?
7. Quel budget de calcul est acceptable pour une reprise, par cas et au total ?

Avec ces éléments, la première étape serait d'écrire (ou de compléter)
l'adaptateur pour le solveur concerné, de vérifier les analyseurs de journaux
sur de vrais fichiers, puis de rejouer les échecs archivés en mode
recommandation seule (aucune exécution), avant toute exécution réelle.

## 6. Limites

* Modèles 2D en déformation plane avec des matériaux illustratifs : ce ne
  sont pas des modèles industriels et aucune donnée industrielle n'a été
  utilisée.
* Avec seulement 5 cas récupérables, l'expérience 1 n'a pratiquement aucune
  puissance statistique sur le nombre de reprises. L'expérience 2 en a
  davantage (43 cas), mais elle a été conçue après l'expérience 1, est dominée
  par les anneaux (260 cas sur 305) et ne contient que 8 groupes avec des cas à
  reprendre.
* Les seuils des règles de B ont été fixés après 6 calculs d'étalonnage et un
  essai sur 4 cas ; ces 4 cas font partie du banc (déclaré dans
  `docs/experiment_protocol.md`).
* Les tolérances de vérification sont des choix pour ce banc, pas des seuils
  universels ; 3 des 9 rejets de l'expérience 1 sont proches d'une tolérance
  (voir l'analyse de sensibilité).
* Le coût est mesuré en temps CPU d'un calcul mono-thread ; la comparaison
  rejoue des résultats stockés (vérifiée en direct sur 13 + 43 cas).
* Reprise depuis un point de reprise : CalculiX 2.21 plante quand le calcul
  d'origine demandait la sortie d'énergie `ELSE`. L'adaptateur refuse alors la
  reprise, et le banc utilise des calculs complets.
* Une signature numérique n'est pas une preuve de cause physique.
