# Utiliser RoboAgri V4 sur le terrain

1. Dans l’IDE Arduino, ouvrir `RoboAgri_V4/RoboAgri_V4.ino`, choisir **ESP32 Dev Module**, le port série de la carte et le paquet de cartes **esp32 2.0.17**. Téléverser. Le moniteur série à **115200 bauds** indique la version, l’adresse Wi-Fi et les lectures de la sonde.
2. Connecter le PC qui héberge Django au réseau **RoboAgri-Kin** avec le mot de passe déjà utilisé par la V3. Ouvrir `http://192.168.4.1/status` sur ce PC. Vérifier que `version` vaut `RoboAgri-V4`.
3. Depuis `backend`, exécuter `python manage.py migrate` puis `python manage.py runserver`. Si ce serveur est déjà lancé, le laisser tourner. Ouvrir l’application à `http://127.0.0.1:8000/` et se connecter avec un compte opérateur. La collecte interroge la carte toutes les deux secondes. Avec un déploiement WSGI/ASGI, lancer séparément une instance de `python manage.py collecter_esp32`.
4. Dans **Mesures**, vérifier que l’heure avance et que la valeur brute réagit lorsque la sonde passe d’un milieu sec à un milieu humide. L’historique détaillé est disponible à `/api/telemetrie/?dernier=1`. Un diagnostic de saturation ou de valeur hors étalonnage laisse le pourcentage à `null`. Un vrai 0 % est conservé. Les bornes reprises de la V3 sont 3000 à sec et 1300 en milieu humide.

## Réaliser une mission de mesures

Les boutons POST de l’API navigable Django permettent les actions suivantes avec la session opérateur. Les adresses sont relatives au serveur Django.

1. Dans l’application, créer une mission pour le robot à **192.168.4.1**, avec au moins quatre étapes. Configurer un seuil actif par zone si une recommandation d’irrigation est attendue.
2. Ouvrir `/api/missions/<id>/envoyer/`, puis cliquer sur **POST**. Django passe la mission en cours après confirmation de son identifiant par la carte. En cas de perte de liaison, rétablir le Wi-Fi et répéter l’envoi. La réponse contient les identifiants des étapes et des zones dans l’ordre du parcours.
3. Piloter le robot jusqu’à la zone indiquée, l’arrêter et mettre la sonde en contact avec le sol. Ouvrir `/api/etapes/<id>/relever/` pour cette étape et cliquer sur **POST**. Ce clic confirme la position sur le terrain. La carte prend neuf lectures et transmet leur médiane. Django conserve la valeur brute, le pourcentage étalonné par la carte, le robot, la mission, l’étape, la zone et l’heure de réception.
4. Vérifier `est_valide` dans le résultat. Si la lecture est invalide, son diagnostic est conservé avec un incident. Corriger la prise de mesure puis recommencer sur la même étape. Une étape validée renvoie sa mesure existante au prochain clic. Après la dernière mesure valide, la mission passe à **terminée**.

La carte ne fournit ni localisation de zone ni mesure de température. La V4 reprend les sorties des moteurs, de l’ultrason, du buzzer et de la sonde sur GPIO34. Une humidité inférieure au seuil de zone entraîne une recommandation. L’API refuse l’envoi d’une commande d’arrosage à cette V4 puisque le brochage ne déclare aucune pompe.

Les commandes de direction du frontend conservent leur fonctionnement. L’API de pilotage accepte également `{"move":"A"}` sur la V4 pour l’évitement automatique. Comme une direction manuelle, cet ordre doit être renouvelé avant **1,5 seconde**. L’ordre `S` arrête la conduite. Une détection d’obstacle est comptée sur la carte et enregistrée par Django au prochain relevé disponible. Une interruption de liaison pendant une mission laisse une trace dans les incidents. Pendant une coupure Wi-Fi, le serveur conserve les mesures déjà reçues et la collecte reprend à la reconnexion.
