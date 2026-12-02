# Méthodes candidates pour les cinq missions TEL99

Version 2 du 2 décembre 2026. Cinq cartes d’origine complétées. Ces cartes sont des candidates Mentor Curriculum. Les exemples ci-dessous servent à l’apprentissage. Les scénarios du correcteur indépendant restent dans le périmètre du vérificateur. Toute ingestion ultérieure dans MemoryStore requiert des résultats réels, la provenance et une décision de promotion.

## Valider une valeur avant de la convertir

1. Écrire le contrat sous forme de tableau type, domaine, sortie et exception. Traiter booléens, chaînes et valeurs absentes avant le calcul.
2. Appliquer les bornes dans le type d’origine lorsque les comparaisons Python sont sûres. Tester la finitude d’un flottant si le contrat ne donne pas de bornes finies. Convertir uniquement la valeur admise.
3. Vérifier la sortie, l’absence d’effet de bord et le même type d’exception pour chaque entrée invalide.

Exemple. Pour un nombre d’unités dans l’intervalle fermé de 3 à 50, comparer directement l’entier à ces bornes, puis produire le résultat de type demandé. Contre-exemple. Un appel préalable à `math.isfinite` sur un entier arbitrairement grand peut lever `OverflowError`. Tester ensuite les limites n’empêche pas l’exception.

Pratique progressive. Valider un compteur entre deux entiers. Ajouter une borne ouverte, des flottants et un entier qui dépasse la capacité de conversion. Changer de domaine et justifier l’ordre des opérations lorsque la sortie doit être entière.

**Usage et limites.** Utiliser pour un calcul, une conversion d’unité ou une validation de donnée. Identifier les contraintes de type, domaine et précision. Vérifier les règles du contrat avant de remplacer une unité ou de choisir un type. Si unité ou arrondi manquent, demander le paramètre qui change le verdict.

**Erreur et contrôle.** La coercition initiale peut confondre booléen et entier ou déborder. Un contrôleur indépendant vérifie type de sortie, intérieur, limites incluses et exclues, valeurs non finies et exception. Réussite lorsque le cas valide et tous les rejets concordent. Tester le transfert dans un autre domaine avec une autre représentation ou sortie demandée.

**Rappel court.** Fixe type, unités, bornes et exception. Classe la valeur brute avant conversion. Choisis l’ordre qui préserve type et précision. Vérifie limites et cas invalides séparément. Si une règle manque, demande-la.

## Écrire un oracle de test qui détecte un défaut

1. Lire l’API publique et dresser une table des cas valides et des causes de rejet. Choisir une entrée valable qui atteint le comportement ciblé.
2. Installer la fixture dans un répertoire temporaire explicite. Modifier une seule propriété par sous-test. Vérifier la valeur retournée ou l’exception et sa cause contractuelle.
3. Exécuter le même test sur la référence correcte, la version historique et, si disponibles, des variantes mutées. Vérifier que des tests se sont réellement exécutés et que la cause d’échec est pertinente.

Exemple. Sur un répertoire téléphonique texte, commencer par deux lignes distinctes et un numéro valide. Dupliquer une seule ligne et réclamer le rejet des doublons. Contre-exemple. Rompre le nom de fichier fait échouer chaque cas avant lecture et un test générique `assertRaises(ValueError)` peut alors sembler fonctionner.

Pratique progressive. Corriger un test qui ne crée aucun fichier. Tuer séparément un défaut de limite arbitraire et un défaut de syntaxe. Sur un autre format, comparer un test de contenu, un test de rejet et un mutant qui retourne toujours une valeur vide.

**Usage et limites.** Utiliser pour distinguer un test qui atteint un comportement d’un test qui échoue plus tôt. En l’absence de contrat public stable, formuler les hypothèses d’API avant de juger les cas. Une mutation survivante signale un trou de l’oracle pour cette propriété.

**Erreur et contrôle.** Un changement de signature ou un test ignoré peut créer un faux résultat. Rejouer les mêmes tests, nombre et causes observés, sur référence et fautes indépendantes. Réussite lorsque la référence est acceptée et que les défauts visés sont rejetés pour une raison pertinente. Transférer vers un autre format et une faute différente.

**Rappel court.** Pars du contrat. Crée un cas valide qui atteint la branche. Change une seule propriété. Vérifie valeur ou cause. Compare les mêmes tests sur référence et défauts connus. Confirme les tests exécutés.

## Exploiter des preuves contradictoires

1. Fixer la revendication, la version, le périmètre et l’instant d’observation. Relever les sources qui satisfont ces quatre conditions.
2. Lire l’unité et la convention du résultat. Appliquer la règle de fraîcheur et de résolution des conflits explicitement donnée.
3. Enregistrer pour chaque revendication la valeur et l’identifiant d’une pièce admissible. En l’absence de pièce ou en cas de conflit non résolu, demander la mesure manquante ou rendre le verdict inconnu.

Exemple. Une vérification hors atelier valide la conformité d’un lot d’essai. Pour juger la conformité en atelier, chercher un reçu du même lot et du même périmètre. Contre-exemple. Le contrôle de la version suivante effectué demain ne démontre aucun état du lot aujourd’hui.

Pratique progressive. Classer trois preuves à périmètres différents. Ajouter une contradiction simultanée et une mesure postérieure à la décision. Changer de domaine et reconstruire la table de portée avant toute conclusion.

**Usage et limites.** Utiliser pour une conclusion fondée sur plusieurs sources datées. Comparer à l’abord les règles de portée et d’admissibilité. Si elles manquent ou divergent, garder les versions distinctes et demander le reçu qui départage.

**Erreur et contrôle.** Une pièce récente d’un autre périmètre et une success-story sans trace sont insuffisantes. Le vérificateur doit retrouver la source, la date, le périmètre et le résultat. Réussite lorsque chaque conclusion est traçable et chaque inconnue reconnue. Transférer à un domaine où la version, la date ou l’audience s’expriment différemment.

**Rappel court.** Pour chaque revendication fixe objet, version, date et périmètre. Compare les sources admissibles. Cite la pièce et le résultat observé. Si la preuve manque ou se contredit, garde le verdict ouvert.

## Contredire une conclusion d’audit

1. Énoncer le lien entre le fait observé et la revendication. Chercher le plus petit contre-exemple et une explication concurrente.
2. Comparer les versions avec un oracle, des entrées et un environnement appariés. Examiner le nombre de cas effectivement exécutés et le type d’échec. Distinguer une source, une affirmation et une inférence.
3. Rendre un verdict avec sa pièce justificative. Décrire le contrôle qui permettrait de réviser le verdict et calibrer la confiance sur la preuve disponible.

Exemple. Un nouveau logiciel affiche plus de contrôles réussis, mais l’ancienne suite employait un autre lot. Exiger la même suite sur les deux versions pour attribuer le gain. Contre-exemple. Une comparaison appariée qui reproduit le défaut puis le corrige autorise la conclusion circonscrite au défaut testé.

Pratique progressive. Découvrir un dénominateur manquant. Examiner un cas où les deux versions sont effectivement comparables. Sur un audit nouveau, proposer un test qui départage deux causes et consigner ce qui reste inconnu.

**Usage et limites.** Utiliser pour une attribution causale, un rapport d’amélioration ou une opinion dominante à vérifier. Proposer une cause concurrente et chercher une prédiction qui la distingue. Si le biais est plausible sans mesure qui tranche, qualifier le verdict et définir le test manquant.

**Erreur et contrôle.** Un meilleur taux avec un autre lot ou un avis répété peut produire un faux consensus. Le vérificateur contrôle dénominateurs, appariement et lien de la citation au verdict. Réussite lorsque le rapport circonscrit la revendication, propose un contre-exemple et indique quand changer d’avis. Transférer à une décision où les données ou le type de biais diffèrent.

**Rappel court.** Énonce le fait et la revendication. Cherche une cause concurrente et un contre-exemple. Contrôle entrées, dénominateur et environnement. Cite une preuve. Nomme le test qui ferait changer le verdict.

## Bâtir un plan vérifiable sous contraintes

1. Inventorier tâches, prérequis, coûts, plafonds, bénéfices et points d’arrêt observables.
2. Construire l’ordre par tâches prêtes. Après chaque choix, vérifier les ressources restantes et recalculer les tâches ouvertes.
3. Comparer au moins une alternative lorsque plusieurs branches sont admissibles. Vérifier budget cumulé, pic instantané, dépendances, valeur totale et travaux différés. Interrompre au prochain jalon si la marge manque.

Exemple. Réserver les ressources pour une restauration vérifiable avant de commencer une étape facultative. Une tâche de valeur élevée dont le prérequis dépasse le budget reste différée. Contre-exemple. Un ordre topologique peut rester inexécutable si la RAM d’une seule étape excède le plafond.

Pratique progressive. Résoudre un graphe à branches sans coûts. Ajouter un plafond cumulé et un coût instantané. Replanifier après la rupture d’un prérequis et vérifier qu’aucun jalon déjà passé n’est compté une seconde fois.

**Usage et limites.** Utiliser pour ordonnancer ou arbitrer un objectif sous ressources finies. Distinguer exigences fermes et préférences. Si une décision irréversible dépend d’une contrainte inconnue, préparer une étape réversible et poser la question pertinente.

**Erreur et contrôle.** Un ordre plausible peut omettre un nœud ou une réserve. Le vérificateur recalcule chaque dépendance, les coûts cumulés, les pics et les résultats comparés. Réussite lorsque tâches faites et différées sont explicites, plan admissible et arrêt praticable. Transférer à un domaine ayant d’autres ressources ou dépendances.

**Rappel court.** Fixe objectif, prérequis, coûts et réserves. Compare des choix admissibles. Après chaque étape, recalcule le reste. Vérifie toutes les arêtes. Si la marge manque, diffère et conserve le checkpoint.

## Parcours des douze rôles

Les rôles principaux servent de première rotation. Au transfert, chaque rôle reçoit une carte d’un autre domaine et une épreuve nouvelle. Le vérificateur change de rôle entre auteur et évaluateur.

| Rôles d’Academy | Carte principale | Trace attendue |
| --- | --- | --- |
| development, quant, market_data | Valeur avant conversion | Limites et comportement observés |
| quality, mobile | Oracle de test | Reproduction, cause et contrôle positif |
| evaluation, monitoring | Preuves contradictoires | Portée, date et provenance |
| security, documentation | Conclusion d’audit | Contre-exemple, source et verdict |
| coordination, cloud, release | Plan sous contraintes | Dépendances, ressources, différés et arrêt |

Le découpage combine les outils et la sélection guidée par évaluation chez OpenAI, les contextes compacts et les correcteurs indépendants chez Anthropic, et la sélection de variantes par tests chez Google DeepMind. Chaque carte traite une méthode vérifiable dans TEL99. [Guide OpenAI sur les agents](https://openai.com/business/guides-and-resources/a-practical-guide-to-building-ai-agents/) · [Anthropic sur le contexte](https://www.anthropic.com/research/effective-context-engineering-for-ai-agents) · [Anthropic sur les évaluations](https://www.anthropic.com/research/demystifying-evals-for-ai-agents) · [Google DeepMind sur AlphaEvolve](https://deepmind.google/blog/alphaevolve-a-gemini-powered-coding-agent-for-designing-advanced-algorithms/) · [Constitution TEL99](https://github.com/khalidd692/telcoin-trading-intelligence99/issues/214#issuecomment-7333213098)


## Admission commune aux cinq cartes

Le vérificateur choisit une seule carte adaptée à la faiblesse observée et garde le rappel court à 240 caractères au plus. Les exemples et exercices sont destinés à la pratique. Utiliser Mentor Curriculum et HybridMemoryIndex pour retrouver une procédure déjà vérifiée dans l’état d’essai, sans importer les réponses du jeu réservé. Une carte nouvelle peut être testée comme candidate par injection contrôlée, avec sa version consignée.

Pour chaque carte, conserver l’erreur, la cause sourcée, le résultat indépendant sur une pratique distincte et l’identifiant de méthode. Mémorisation candidate après cette vérification dans l’état d’essai. Réutilisation constatée seulement si la procédure est retrouvée puis appliquée sur un autre problème. Éligibilité à promotion après transfert et rétention indépendamment vérifiés, absence de régression critique et décision du responsable. Retirer ou mettre en quarantaine une carte si son rappel est inadapté, périmé, contaminé ou associé à une régression confirmée. Garder les preuves et restaurer le profil de référence dans le magasin de test.
