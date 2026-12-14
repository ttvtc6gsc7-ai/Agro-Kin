"""Lecture du serveur HTTP de RoboAgri.ino et conservation du dernier état connu."""
import json
import logging
import math
import time
from datetime import timedelta
from http.client import HTTPConnection, HTTPException
from threading import Lock

from django.db import DatabaseError, close_old_connections, transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from incidents.services import enregistrer_incident
from mesures.models import ReleveESP32
from missions.models import Mission, Robot
from .permissions import IsOperatorOrAdmin


ADRESSE = "192.168.4.1"
VERSION_V5 = "RoboAgri-V5"
VERSIONS_MISSIONS = ("RoboAgri-V4", VERSION_V5)
INTERVALLE = 2
EXPIRATION = timedelta(seconds=3 * INTERVALLE)
verrou = Lock()
logger = logging.getLogger(__name__)


class ErreurCarte(Exception):
    pass


def valider_v5(donnees, etat):
    for cle, minimum, maximum in (
        ("zone", 0, 2147483647), ("parcelle", 0, 2147483647), ("culture", 0, 2147483647),
        ("seuil_x100", -1, 10000), ("amplitude", 1, 3), ("choix", -1, 1),
        ("stations_wifi", 0, 255), ("memoire_libre", 0, 0xFFFFFFFF),
        ("uptime_ms", 0, 0xFFFFFFFF), ("arrets_securite", 0, 0xFFFFFFFF),
        ("reprises", 0, 0xFFFFFFFF), ("blocages", 0, 0xFFFFFFFF),
    ):
        valeur = donnees.get(cle)
        if type(valeur) is not int or not minimum <= valeur <= maximum:
            raise ValueError
        etat[cle] = valeur
    ids = [etat[cle] for cle in ("mission", "etape", "parcelle", "zone", "culture")]
    if (any(ids) and not all(ids)) or (not any(ids) and etat["seuil_x100"] != -1):
        raise ValueError
    for cle in ("gauche_cm", "droite_cm"):
        valeur = donnees[cle]
        if valeur is not None and (type(valeur) not in (int, float) or not 0 <= valeur <= 430):
            raise ValueError
        etat[cle] = valeur
    for cle, valeurs in (("source", ("W", "U", "-")), ("consigne", tuple("FBLRS")),
                         ("mouvement", tuple("FBLRS")),
                         ("evitement", ("conduite", "freinage", "pivot", "observation", "verification", "bloque"))):
        if donnees.get(cle) not in valeurs:
            raise ValueError
        etat[cle] = donnees[cle]
    for cle in ("motif", "dernier_arret"):
        if not isinstance(donnees.get(cle), str) or not 1 <= len(donnees[cle]) <= 64:
            raise ValueError
        etat[cle] = donnees[cle]
    if (etat["mouvement"] == "S") != (etat["vitesse"] == 0):
        raise ValueError
    if etat["consigne"] == "S" and (etat["pilote_auto"] or etat["mouvement"] != "S"):
        raise ValueError
    # Le montage actuel ne comporte aucun de ces modules.
    for cle in ("batterie_pct", "temperature_c", "gps"):
        if donnees[cle] is not None:
            raise ValueError
        etat[cle] = None
    if donnees["pompe"] is not False:
        raise ValueError
    etat["pompe"] = False


def valider_etat(donnees):
    if not isinstance(donnees, dict):
        raise ValueError
    textes = ("etat", "etat_humidite", "recommandation", "mouvement", "evitement")
    if any(not isinstance(donnees.get(k), str) or not donnees[k].strip() for k in textes):
        raise ValueError
    if any(type(donnees.get(k)) is not bool for k in ("capteur_connecte", "pilote_auto")):
        raise ValueError
    for cle, maximum in (("humidite_brute", 4095), ("vitesse", 255)):
        if type(donnees.get(cle)) is not int or not 0 <= donnees[cle] <= maximum:
            raise ValueError
    humidite = donnees["humidite_sol"]
    if donnees["capteur_connecte"]:
        if type(humidite) is not int or not 0 <= humidite <= 100:
            raise ValueError
    elif humidite is not None:
        raise ValueError
    distance = donnees["distance_cm"]
    if distance is not None and (type(distance) not in (int, float) or not 0 <= distance < math.inf):
        raise ValueError
    etat = {k: donnees[k] for k in (*textes, "capteur_connecte", "pilote_auto", "humidite_brute",
                                    "humidite_sol", "vitesse", "distance_cm")}
    if "version" in donnees:
        version = donnees["version"]
        if not isinstance(version, str) or not 1 <= len(version) <= 64:
            raise ValueError
        etat["version"] = version
    if etat.get("version") in VERSIONS_MISSIONS:
        for cle in ("brut_min", "brut_max", "adc_sec", "adc_humide", "mission", "etape"):
            maximum = 2147483647 if cle in ("mission", "etape") else 4095
            if type(donnees.get(cle)) is not int or not 0 <= donnees[cle] <= maximum:
                raise ValueError
            etat[cle] = donnees[cle]
        for cle in ("obstacles", "demarrage"):
            if type(donnees.get(cle)) is not int or not 0 <= donnees[cle] <= 0xFFFFFFFF:
                raise ValueError
            etat[cle] = donnees[cle]
        if not (etat["brut_min"] <= etat["humidite_brute"] <= etat["brut_max"]
                and etat["adc_humide"] < etat["adc_sec"]):
            raise ValueError
        if etat["capteur_connecte"]:
            plage = etat["adc_sec"] - etat["adc_humide"]
            brut = etat["humidite_brute"]
            if (not etat["adc_humide"] <= brut <= etat["adc_sec"]
                    or humidite != ((etat["adc_sec"] - brut) * 100 + plage // 2) // plage):
                raise ValueError
    if etat.get("version") == VERSION_V5:
        valider_v5(donnees, etat)
    return etat


def lire_carte(chemin="/status", methode="GET"):
    carte = HTTPConnection(ADRESSE, timeout=1.5)
    try:
        entetes = {"Cache-Control": "no-store"}
        if methode == "POST":
            entetes["X-RoboAgri-Client"] = "Django"
        carte.request(methode, chemin, headers=entetes)
        reponse = carte.getresponse()
        if not 200 <= reponse.status < 300:
            raise ErreurCarte(f"Requête {chemin.split('?')[0]} refusée par l’ESP32 (HTTP {reponse.status}).")
        corps = reponse.read(4097)
        if len(corps) > 4096:
            raise ValueError
        donnees = json.loads(corps)
        # Les anciennes cartes ne déclarent que leur état de liaison.
        if (isinstance(donnees, dict) and set(donnees) == {"etat"}
                and isinstance(donnees["etat"], str) and donnees["etat"].strip()):
            return donnees
        return valider_etat(donnees)
    except (OSError, HTTPException) as exc:
        raise ErreurCarte("ESP32 injoignable. Vérifiez le Wi-Fi du poste serveur.") from exc
    except (KeyError, ValueError, RecursionError) as exc:
        raise ErreurCarte("Réponse de l’ESP32 incomplète ou illisible.") from exc
    finally:
        carte.close()


@transaction.atomic
def enregistrer(donnees, maintenant):
    robots = Robot.objects.filter(adresse_ip=ADRESSE)
    try:
        robot = robots.get()
    except Robot.DoesNotExist:
        robot, _ = Robot.objects.get_or_create(
            nom=f"ESP32 · {ADRESSE}", adresse_ip=ADRESSE, defaults={"jeton_hash": "!"}
        )
    except Robot.MultipleObjectsReturned as exc:
        raise ErreurCarte("Plusieurs robots partagent l’adresse de l’ESP32.") from exc
    periode = int(maintenant.timestamp()) // INTERVALLE
    releve, cree = ReleveESP32.objects.get_or_create(
        periode=periode, defaults={"robot": robot, "date_heure": maintenant, "donnees": donnees}
    )
    if cree:
        Robot.objects.filter(pk=robot.pk).update(
            etat_connexion=Robot.EtatConnexion.CONNECTE, derniere_connexion=maintenant
        )
        if donnees.get("version") in VERSIONS_MISSIONS:
            precedent = robot.releves_esp32.filter(periode__lt=periode).first()
            avant = precedent.donnees if precedent else {}
            meme_session = (avant.get("demarrage") == donnees["demarrage"]
                            and avant.get("mission") == donnees["mission"])
            difference = donnees["obstacles"] - (avant.get("obstacles", 0) if meme_session else 0)
            mission = None
            if donnees["mission"]:
                mission = robot.missions.filter(pk=donnees["mission"], statut=Mission.Statut.EN_COURS).first()
            if difference > 0:
                enregistrer_incident(type_incident="obstacle", robot=robot, mission=mission,
                                     description=f"Obstacle détecté par le robot ({difference} détection(s)).")
            if donnees.get("version") == VERSION_V5:
                precedent_arrets = avant.get("arrets_securite", 0) if avant.get("demarrage") == donnees["demarrage"] else 0
                if donnees["arrets_securite"] > precedent_arrets:
                    enregistrer_incident(type_incident="arret_securite", robot=robot, mission=mission,
                                         description=f"Arrêt de sécurité ESP32. Dernier motif : {donnees['dernier_arret']}.")
    return releve


def collecter():
    with verrou:
        donnees = lire_carte()
        if donnees.get("version") == VERSION_V5:
            from .missions_esp32 import synchroniser_contexte
            donnees = synchroniser_contexte(donnees)
        if len(donnees) > 1:
            enregistrer(donnees, timezone.now())
        return donnees


@transaction.atomic
def constater_deconnexion():
    robots = Robot.objects.filter(
        Exists(ReleveESP32.objects.filter(robot_id=OuterRef("pk"))),
        adresse_ip=ADRESSE, etat_connexion=Robot.EtatConnexion.CONNECTE,
        derniere_connexion__lt=timezone.now() - EXPIRATION,
    )
    for robot in robots:
        if robots.filter(pk=robot.pk).update(etat_connexion=Robot.EtatConnexion.DECONNECTE):
            mission = robot.missions.filter(statut=Mission.Statut.EN_COURS).first()
            if mission:
                enregistrer_incident(type_incident="communication", description="Liaison Wi-Fi perdue pendant la mission.",
                                     robot=robot, mission=mission)


def collecter_en_continu():
    dernier_probleme = None
    while True:
        debut = time.monotonic()
        close_old_connections()
        try:
            try:
                donnees = collecter()
                if len(donnees) == 1:
                    raise ErreurCarte("La carte fournit uniquement son état de liaison.")
                dernier_probleme = None
            except ErreurCarte as exc:
                if str(exc) != dernier_probleme:
                    dernier_probleme = str(exc)
                    logger.warning("%s", exc)
                constater_deconnexion()
        except DatabaseError:
            logger.exception("Impossible d’enregistrer la télémétrie ESP32.")
        finally:
            close_old_connections()
        time.sleep(max(0, INTERVALLE - (time.monotonic() - debut)))


@api_view(["GET"])
@permission_classes([IsOperatorOrAdmin])
def telemetrie(request):
    releves = ReleveESP32.objects.all()
    avant = request.query_params.get("avant")
    if avant is not None:
        if not avant.isascii() or not avant.isdigit() or len(avant) > 18:
            return Response({"detail": "Curseur invalide."}, status=400)
        releves = releves.filter(periode__lt=int(avant))
    taille = 1 if request.query_params.get("dernier") == "1" else 30
    lignes = list(releves.values("periode", "robot_id", "date_heure", "donnees")[:taille + 1])
    return Response({
        "en_ligne": bool(lignes and timezone.now() - lignes[0]["date_heure"] < EXPIRATION),
        "releves": lignes[:taille],
        "avant": lignes[taille - 1]["periode"] if len(lignes) > taille else None,
    }, headers={"Cache-Control": "no-store"})
