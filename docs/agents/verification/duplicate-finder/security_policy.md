# Politique de lecture du détecteur

Exécuter sur Linux avec `/proc` et un compte aux droits de lecture nécessaires. Le parcours refuse les liens symboliques. Le hachage ouvre le descripteur Linux d’un fichier régulier déjà contrôlé, avec accès en lecture seule. Les lectures peuvent actualiser les métadonnées d’accès selon le montage. Utiliser un montage en lecture seule si leur préservation est nécessaire.

Le rapport contient les noms de fichiers et leurs empreintes. Garder la sortie dans le périmètre autorisé. L’outil ne dispose d’aucun accès réseau. Une erreur de lecture ou un changement détecté pendant le hachage produit un résultat incomplet.
