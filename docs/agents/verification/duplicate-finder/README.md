# Détecteur de doublons en lecture seule

Sur Linux, exécuter `python3 -B main.py /chemin/du/dossier`. Le résultat JSON est écrit sur la sortie standard et contient les groupes de doublons et les erreurs rencontrées. Les chemins des fichiers sont relatifs au dossier examiné. Le code de sortie est 0 si le parcours se termine sans erreur, 1 si le résultat est incomplet, et 2 si les arguments sont invalides.

Le parcours regroupe les fichiers réguliers par taille. Il lit ensuite par blocs de 1 Mio les fichiers des groupes de taille d’au moins deux et compare les SHA-256 du contenu. Deux chemins physiques distincts vers le même inode sont comptés comme deux chemins. Les liens symboliques et fichiers spéciaux sont ignorés. Sur un répertoire modifié pendant le parcours, refaire la mesure sur une copie stable.

Contrôle indépendant depuis ce dossier avec `python3 -B -m unittest discover -s tests -v`.
