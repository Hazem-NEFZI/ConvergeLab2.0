# ConvergeLab en 90 secondes

*Texte à lire à voix haute, environ 90 secondes.*

Les calculs éléments finis non linéaires n'aboutissent pas toujours : contact,
frottement et grandes déformations font parfois échouer le solveur, et chaque
échec coûte du temps d'ingénieur. ConvergeLab est un outil open source et local
pour tester une idée sur ce problème. Il ne s'agit pas d'une nouvelle méthode.

Quand un calcul non linéaire s'arrête, ses journaux laissent une signature :
le résidu diminuait-il encore, le contact oscillait-il ? L'outil la lit et
propose une reprise purement numérique, physique gelée : ni frottement, ni
matériau, ni charge, ni tolérances ne changent. Chaque essai tourne dans un
nouveau répertoire, avec un budget par cas.

Et un calcul convergé n'est pas forcément juste : l'outil vérifie l'équilibre,
une référence raffinée, la validité des éléments et le contact.

Sur 168 cas CalculiX en 2D, 78 étaient à reprendre et seuls 5 étaient
récupérables. Une deuxième expérience, protocole écrit à l'avance, ajoutait des
réglages numériques mal choisis : 43 cas récupérables. Résultat identique dans
les deux : la séquence fixe, les règles et l'historique récupèrent autant que
l'oracle, parce qu'une seule action d'incrémentation prudente suffit. L'approche
expérimentale ne fait donc pas mieux. Ce qui compte ici, c'est de savoir quand
s'arrêter, et la vérification : 9 calculs convergés sur 99 ont été rejetés.

Pour savoir si cela vaut quelque chose sur de vrais calculs industriels, il
faudrait le solveur utilisé, la définition et la fréquence des échecs, la
séquence de chargement, les journaux disponibles, les réglages modifiables, les
critères d'acceptation et le budget de calcul.
