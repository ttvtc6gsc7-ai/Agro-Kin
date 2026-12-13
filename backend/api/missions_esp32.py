"""Échange de mission sur le Wi-Fi de la V4, à l'initiative de Django."""
from uuid import uuid4

from django.db import transaction
from django.utils import timezone

from incidents.services import enregistrer_incident
from irrigation.services import analyser_mesure_pour_irrigation
from mesures.models import Mesure
from missions.models import EtapeMission, Mission
from missions.services import ErreurMission, enregistrer_accuse_reception, terminer_mission
from .telemetrie import ADRESSE, ErreurCarte, lire_carte


def est_robot_v4(robot):
    if robot.adresse_ip != ADRESSE:
        return False
    dernier = robot.releves_esp32.first()
    return dernier is not None and dernier.donnees.get("version") == "RoboAgri-V4"


def transmettre(mission):
    etat = lire_carte(f"/mission?mission={mission.pk}", "POST")
    if etat.get("version") != "RoboAgri-V4" or etat.get("mission") != mission.pk:
        raise ErreurCarte("L’ESP32 n’a pas confirmé cette mission.")


def accuser_mission_v4(mission):
    transmettre(mission)
    with transaction.atomic():
        mission = Mission.objects.select_for_update().get(pk=mission.pk)
        if mission.statut == Mission.Statut.EN_COURS:
            return mission
        return enregistrer_accuse_reception(mission=mission)


def verifier_etape(etape):
    mission = etape.mission
    if mission.statut != Mission.Statut.EN_COURS:
        raise ErreurMission("Envoyez d’abord la mission et attendez sa confirmation.")
    prochaine = mission.etapes.exclude(statut=EtapeMission.Statut.TERMINEE).first()
    if prochaine != etape:
        raise ErreurMission("Relevez les étapes dans l’ordre du parcours.")


def relever_etape(etape):
    existante = etape.mesures.filter(est_valide=True).first()
    if existante:
        return existante
    verifier_etape(etape)
    if not est_robot_v4(etape.mission.robot):
        raise ErreurMission("Cette opération nécessite la carte V4 associée à la mission.")
    # Réarme aussi le contexte après un redémarrage de la carte, sans mouvement.
    transmettre(etape.mission)
    etat = lire_carte(f"/mesure?mission={etape.mission_id}&etape={etape.pk}", "POST")
    if (etat.get("version") != "RoboAgri-V4" or etat.get("etape") != etape.pk
            or etat.get("mission") != etape.mission_id or etat.get("mouvement") != "S"
            or etat.get("pilote_auto")):
        raise ErreurCarte("La carte n’a pas confirmé une mesure à l’arrêt pour cette étape.")

    with transaction.atomic():
        # Première instruction SQL en écriture, y compris pour SQLite : deux
        # requêtes simultanées ne peuvent pas valider la même étape deux fois.
        EtapeMission.objects.filter(pk=etape.pk, statut=EtapeMission.Statut.PLANIFIEE).update(
            statut=EtapeMission.Statut.EN_COURS, date_debut=timezone.now())
        etape = EtapeMission.objects.select_for_update().select_related("mission").get(pk=etape.pk)
        existante = etape.mesures.filter(est_valide=True).first()
        if existante:
            return existante
        verifier_etape(etape)
        valide = etat["capteur_connecte"]
        mesure = Mesure.objects.create(
            mission=etape.mission, zone_id=etape.zone_id, etape=etape, robot_id=etape.mission.robot_id,
            valeur_brute=etat["humidite_brute"], humidite=etat["humidite_sol"],
            est_valide=valide, message_id=uuid4(), date_heure=timezone.now(),
            statut=Mesure.Statut.VALIDE if valide else Mesure.Statut.INVALIDE,
            motif_invalidation="" if valide else etat["etat_humidite"],
        )
        if not valide:
            enregistrer_incident(type_incident="mesure_invalide", description=mesure.motif_invalidation,
                                 mission=etape.mission, robot=mesure.robot, mesure=mesure)
            return mesure

        analyser_mesure_pour_irrigation(mesure=mesure)
        etape.statut = EtapeMission.Statut.TERMINEE
        etape.date_fin = mesure.date_heure
        etape.save(update_fields=["statut", "date_fin"])
        if not etape.mission.etapes.exclude(statut=EtapeMission.Statut.TERMINEE).exists():
            terminer_mission(mission=etape.mission)
        return mesure
