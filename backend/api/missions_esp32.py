"""Échanges de mission sur le point d’accès local de la V4 et de la V5."""
from urllib.parse import urlencode
from uuid import uuid4

from django.db import transaction
from django.utils import timezone

from incidents.services import enregistrer_incident
from irrigation.services import analyser_mesure_pour_irrigation
from mesures.models import Mesure
from missions.models import EtapeMission, Mission
from missions.services import ErreurMission, enregistrer_accuse_reception, terminer_mission
from .telemetrie import ADRESSE, VERSION_V5, VERSIONS_MISSIONS, ErreurCarte, lire_carte, verrou


def version_robot(robot):
    if robot.adresse_ip == ADRESSE:
        dernier = robot.releves_esp32.first()
        if dernier:
            return dernier.donnees.get("version")
    return None


def contexte(etape):
    if not etape:
        return dict(mission=0, etape=0, zone=0, parcelle=0, culture=0, seuil_x100=-1)
    zone = etape.zone
    seuil = zone.seuils.filter(actif=True).first()
    return dict(mission=etape.mission_id, etape=etape.pk, zone=zone.pk,
                parcelle=zone.parcelle_id, culture=zone.culture_id,
                seuil_x100=int(seuil.valeur_min * 100) if seuil else -1)


def prochaine_etape(mission):
    return (mission.etapes.exclude(statut=EtapeMission.Statut.TERMINEE)
            .select_related("zone__parcelle", "zone__culture").first())


def correspond(etat, version, attendu):
    return etat.get("version") == version and all(etat.get(k) == v for k, v in attendu.items())


def transmettre(version, attendu):
    etat = lire_carte("/mission?" + urlencode(attendu), "POST")
    if not correspond(etat, version, attendu):
        raise ErreurCarte("L’ESP32 n’a pas confirmé la mission ou la zone demandée.")
    return etat


def synchroniser_contexte(etat):
    """Restaure les identifiants après redémarrage, uniquement à l'arrêt."""
    missions = Mission.objects.filter(robot__adresse_ip=ADRESSE)
    mission = missions.filter(statut=Mission.Statut.EN_COURS).first()
    if not mission and missions.filter(statut=Mission.Statut.PLANIFIEE,
                                       etat_transmission=Mission.EtatTransmission.ENVOYEE).exists():
        return etat
    etape = prochaine_etape(mission) if mission else None
    attendu = contexte(etape)
    if not correspond(etat, VERSION_V5, attendu):
        if etat["consigne"] != "S":
            return dict(etat, contexte_confirme=False)
        try:
            etat = transmettre(VERSION_V5, attendu)
        except ErreurCarte:
            # Conserver le diagnostic de la carte même si la zone reste à confirmer.
            return dict(etat, contexte_confirme=False)
    if etape:
        zone = etape.zone
        etat.update(contexte_confirme=True, nom_zone=zone.nom, nom_parcelle=zone.parcelle.nom,
                    nom_culture=zone.culture.nom, ordre=etape.ordre)
    return etat


def actualiser_apres_mesure():
    with verrou:
        etat = lire_carte()
        if etat.get("version") == VERSION_V5:
            synchroniser_contexte(etat)


def accuser_mission(mission, version):
    with verrou:
        attendu = contexte(prochaine_etape(mission)) if version == VERSION_V5 else {"mission": mission.pk}
        transmettre(version, attendu)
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
    version = version_robot(etape.mission.robot)
    if version not in VERSIONS_MISSIONS:
        raise ErreurMission("Cette opération requiert une carte V4 ou V5 associée à la mission.")
    attendu = contexte(etape) if version == VERSION_V5 else {"mission": etape.mission_id}
    with verrou:
        transmettre(version, attendu)
        etat = lire_carte(f"/mesure?mission={etape.mission_id}&etape={etape.pk}", "POST")
    if (not correspond(etat, version, attendu) or etat.get("etape") != etape.pk
            or etat.get("mouvement") != "S" or etat.get("pilote_auto")
            or etat.get("consigne", "S") != "S"):
        raise ErreurCarte("La carte n’a pas confirmé une mesure à l’arrêt pour cette zone.")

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
        if version == VERSION_V5 and contexte(etape) != attendu:
            raise ErreurMission("Le contexte de la zone a changé. Reprenez la mesure.")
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
        if version == VERSION_V5:
            transaction.on_commit(actualiser_apres_mesure, robust=True)
        return mesure
