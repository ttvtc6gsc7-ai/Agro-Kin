# Documentation RoboAgri Kin

Dans l’application, ouvrir **Documentation** après connexion. Le sommaire donne accès aux trois guides. Les pages de supervision proposent aussi **Comprendre cet écran** en pied de page.

- [Backend](index.html) suit quatre échanges entre Django, la carte ESP32, le navigateur et SQLite. Il inclut les déclarations des modèles et un explorateur des sources.
- [Base de données](../base-de-donnees.html) explique les relations entre les 13 tables métier et propose un simulateur de la sonde V5.
- [Frontend](../frontend.html) présente les écrans, la navigation, le chargement des données et les commandes.

Les exemples sont locaux. Le choix d’un scénario ou d’une valeur brute ne contacte jamais la carte. Le bouton **Imprimer** permet d’enregistrer un guide en PDF.

## Ouverture hors ligne

Ouvrir `documentation/backend/index.html` dans le projet. Conserver les chemins relatifs vers les deux autres guides, `documentation/guides.css`, `documentation/guides.js` et `frontend/vendor/` pour les icônes. Le fichier `backend/guides.css` dans ce dossier de documentation importe la feuille commune en lecture locale. Django sert directement la feuille commune à `/documentation/guides.css`.

## Actualisation

Modifier le texte et les dessins du Backend dans `template.html`. Depuis la racine du projet, lancer avec Python 3.10 ou ultérieur :

```powershell
python documentation/backend/build.py
python documentation/backend/verify.py
```

Le générateur remplace `index.html`. Il lit les sources Python du projet, ses modèles et ses gabarits, sans ouvrir la base SQLite. Après un changement de modèle, actualiser aussi le dictionnaire dans `documentation/base-de-donnees.html`. Le contrôle vérifie les liens internes, les fiches, les ressources statiques et les cibles d’aide des écrans.

Le guide contient une copie des sources au moment de la génération. La clé Django est masquée. Examiner le contenu avant tout partage externe. Le bilan de novembre dans `verification.html` et le PDF historique n’attestent pas du fonctionnement actuel du robot.
