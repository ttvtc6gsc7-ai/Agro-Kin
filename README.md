# RoboAgri-Kin

Application Django de supervision d’un robot agricole, avec le nouveau front-end HTML/CSS/JavaScript intégré : parcelles, cultures, zones, préparation de missions, mesures, irrigations, incidents et rapports.

## Démarrage (Windows PowerShell)

Depuis le dossier `backend`, pour une première installation :

```powershell
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe manage.py migrate
.\venv\Scripts\python.exe manage.py creer_groupes
.\venv\Scripts\python.exe manage.py creer_compte operateur --password "VotreMotDePasse" --role Operateur
```

Démarrage habituel, toujours depuis `backend` :

```powershell
.\venv\Scripts\python.exe manage.py runserver
```

Ouvrir http://127.0.0.1:8000/ puis « Découvrir l’application ». Utiliser un compte du groupe `Operateur`, `Administrateur` ou un superutilisateur pour la supervision. L’accueil est public ; les écrans de supervision demandent une connexion.

Créer un administrateur avec `venv\Scripts\python.exe manage.py createsuperuser`. L’administration `/admin/` permet notamment de configurer les robots, seuils et étalonnages.

## Données et connexion

Le navigateur utilise la session Django et le CSRF ; HTTP Basic et JWT ne sont pas activés. Le frontend et l’API partagent la même origine. Les bibliothèques et images sont locales.

`GET /api/supervision/` fournit les données réelles. Les formulaires écrivent dans `/api/cultures/`, `/api/parcelles/`, `/api/zones/` et `/api/missions/`. La création d’une mission accepte `robot`, `date_mission` et une liste `zones` ordonnée ; la mission et ses étapes sont enregistrées ensemble, sans envoi automatique au robot.

Les robots utilisent `X-Robot-Id` et `X-Robot-Token` sur les routes `/api/robot/`. Pour la V4 en point d’accès Wi-Fi, Django ouvre la connexion vers la carte. La dernière réception valide horodate sa présence en base.

## Documentation et sauvegarde

- Après connexion, le menu « Documentation » ouvre les guides [Backend](documentation/backend/index.html), [Base de données](documentation/base-de-donnees.html) et [Frontend](documentation/frontend.html) à `/documentation/`.
- Les guides partagent `documentation/guides.css` et `documentation/guides.js`. Pour actualiser le code intégré, voir les [instructions de génération](documentation/backend/README.md).
- Description de l’interface : `frontend/README.md`.
- Ancien front-end : `documentation/archives/frontend-avant-integration.zip`.
- Guides de la maquette fournie : `documentation/frontend/` (documents historiques).
- Le dossier original `Explication Backend/` est conservé.

## Contrôles

Depuis `backend` :

```powershell
.\venv\Scripts\python.exe manage.py test
.\venv\Scripts\python.exe manage.py check
.\venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```

Les réglages actuels sont destinés au développement local. Les seuils, étalonnages, autorisations et envois restent disponibles via l’administration ou l’API métier existante. La nouvelle interface prépare les missions et consulte les opérations.

## Pilotage Wi-Fi de l’ESP32

Après la mise à jour, lancez `python manage.py migrate` dans `backend`. Avec `python manage.py runserver`, Django lit automatiquement `http://192.168.4.1/status` toutes les deux secondes, même navigateur fermé. Avec un autre serveur WSGI ou ASGI, lancez une seule instance de `python manage.py collecter_esp32` en parallèle. Le PC qui exécute Django doit être connecté au Wi-Fi du robot.

Le premier relevé complet associe la carte au robot portant cette adresse IP ou crée sa fiche. Les 11 champs communs, la version si disponible, les diagnostics supplémentaires de la V4 et l’heure de réception sont conservés dans `ReleveESP32`. Le pourcentage d’humidité provient de la carte. Les relevés sont consultables dans Mesures et Historique, par pages de 30, indépendamment des mesures par zone et par mission. Après six secondes sans nouveau relevé, le dernier état est indiqué hors ligne. À deux secondes par relevé, une journée de connexion continue représente environ 43 200 entrées.

Connectez le poste Django au Wi-Fi RoboAgri-Kin et ouvrez Pilotage du robot et autres avec un compte Operateur ou Administrateur. Vérifiez la connexion, puis maintenez une direction (souris, tactile ou touche Entrée/Espace sur le bouton). Relâcher demande l’arrêt. La cible est la carte du réseau local à 192.168.4.1, indépendamment du robot sélectionné dans la surveillance.

La carte fournit `GET /status` et `GET /cmd?move=F|B|L|R|S`. Le sketch ESP32 du projet se trouve dans [robot/RoboAgri_V4](robot/RoboAgri_V4/RoboAgri_V4.ino). Le [guide terrain V4](robot/README.md) décrit le téléversement, le contrôle de la liaison et les mesures par étape de mission.
