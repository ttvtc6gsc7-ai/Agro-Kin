import json
from datetime import timedelta
from functools import partial
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from api.telemetrie import constater_deconnexion, enregistrer
from incidents.models import Incident
from irrigation.models import RecommandationIrrigation
from mesures.models import Mesure, ReleveESP32
from missions.models import Mission, Robot
from parcelles.models import Culture, Parcelle, Seuil, Zone


class CarteDeTest(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/status":
            self.repondre(self.server.etat)
        elif self.path.startswith("/cmd?move="):
            if self.headers.get("X-RoboAgri-Client") != "Django":
                return self.send_error(403)
            self.server.ordres.append(self.path)
            self.repondre({})
        else:
            self.send_error(404)

    def do_POST(self):
        if self.headers.get("X-RoboAgri-Client") != "Django":
            return self.send_error(403)
        chemin = urlsplit(self.path)
        args = parse_qs(chemin.query)
        if chemin.path == "/mission":
            self.server.etat.update({cle: int(valeur[0]) for cle, valeur in args.items()})
            self.repondre(self.server.etat)
        elif chemin.path == "/mesure" and self.server.etat["mission"] == int(args["mission"][0]):
            mesure = dict(self.server.etat, etape=int(args["etape"][0]))
            mesure.update(getattr(self.server, "erreur_mesure", {}))
            self.repondre(mesure)
        else:
            self.send_error(409)

    def repondre(self, etat):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(etat).encode())


class IntegrationV4Tests(TestCase):
    def setUp(self):
        self.carte = HTTPServer(("127.0.0.1", 0), CarteDeTest)
        self.carte.etat = {
            "version": "RoboAgri-V4", "etat": "ESP32 connecte", "distance_cm": None,
            "capteur_connecte": True, "humidite_sol": 10, "humidite_brute": 2830,
            "etat_humidite": "Sol sec", "recommandation": "Irrigation recommandee",
            "mouvement": "S", "vitesse": 0, "pilote_auto": False, "evitement": "conduite",
            "brut_min": 2829, "brut_max": 2831, "adc_sec": 3000, "adc_humide": 1300,
            "mission": 0, "etape": 0, "demarrage": 123, "obstacles": 0,
        }
        self.carte.ordres = []
        fil = Thread(target=self.carte.serve_forever, daemon=True)
        fil.start()
        self.addCleanup(self.carte.server_close)
        self.addCleanup(self.carte.shutdown)
        for module in ("telemetrie", "pilotage"):
            connexion = partial(HTTPConnection, "127.0.0.1", self.carte.server_port)
            remplacement = patch(f"api.{module}.HTTPConnection", side_effect=lambda adresse, timeout: connexion(timeout=timeout))
            remplacement.start()
            self.addCleanup(remplacement.stop)
        self.client = APIClient()
        self.utilisateur = get_user_model().objects.create(username="terrain", is_superuser=True)
        self.client.force_authenticate(self.utilisateur)
        self.assertEqual(self.client.get("/api/pilotage/").status_code, 200)
        self.robot = Robot.objects.get()
        self.mission = Mission.objects.create(robot=self.robot, createur=self.utilisateur, date_mission=timezone.now())
        parcelle = Parcelle.objects.create(nom="Champ", superficie=1)
        culture = Culture.objects.create(nom="Mais")
        self.etapes = []
        for ordre in range(1, 5):
            zone = Zone.objects.create(nom=f"Zone {ordre}", culture=culture, parcelle=parcelle)
            Seuil.objects.create(zone=zone, valeur_min=20, valeur_max=80, duree_max_arrosage=10)
            self.etapes.append(self.mission.etapes.create(ordre=ordre, zone=zone))

    def envoyer(self):
        return self.client.post(f"/api/missions/{self.mission.pk}/envoyer/")

    def relever(self, index):
        return self.client.post(f"/api/etapes/{self.etapes[index].pk}/relever/")

    def test_mission_mesures_irrigation_et_historique(self):
        self.assertEqual(ReleveESP32.objects.get().donnees, self.carte.etat)
        self.assertEqual(self.envoyer().data["statut"], "en_cours")
        self.assertEqual(self.relever(1).status_code, 409)
        self.carte.etat.update(capteur_connecte=False, humidite_sol=None, etat_humidite="Signal sature (4095)",
                              humidite_brute=4095, brut_min=4095, brut_max=4095)
        self.assertFalse(self.relever(0).data["est_valide"])
        self.assertFalse(RecommandationIrrigation.objects.exists())
        self.carte.etat.update(capteur_connecte=True, humidite_sol=0, etat_humidite="Sol sec",
                              humidite_brute=3000, brut_min=2999, brut_max=3001)
        for i in range(4):
            reponse = self.relever(i)
            self.assertEqual(reponse.data["humidite"], "0.00")
            self.assertEqual(reponse.data["zone"], self.etapes[i].zone_id)
            self.assertEqual(self.relever(i).data["id"], reponse.data["id"])
        self.assertEqual(Mesure.objects.count(), 5)
        self.assertEqual(RecommandationIrrigation.objects.count(), 4)
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.statut, Mission.Statut.TERMINEE)
        reco = RecommandationIrrigation.objects.first()
        operation = self.client.post(f"/api/recommandations/{reco.pk}/autoriser/", {"duree_max": 8}, format="json")
        self.assertEqual(operation.status_code, 201)
        self.assertEqual(self.client.post(f"/api/irrigations/{operation.data['id']}/envoyer/").status_code, 409)

    def test_erreurs_et_incidents(self):
        self.carte.etat["version"] = "RoboAgri-V3"
        self.assertEqual(self.envoyer().status_code, 502)
        self.carte.etat["version"] = "RoboAgri-V4"
        self.assertEqual(self.envoyer().status_code, 200)
        self.carte.etat["mouvement"] = "F"
        self.assertEqual(self.relever(0).status_code, 502)
        self.assertFalse(Mesure.objects.exists())
        self.carte.etat.update(mouvement="S", obstacles=1)
        debut = timezone.now()
        for secondes in (2, 4):
            enregistrer(self.carte.etat, debut + timedelta(seconds=secondes))
        self.assertEqual(Incident.objects.filter(type_incident="obstacle", mission=self.mission).count(), 1)
        Robot.objects.update(derniere_connexion=debut - timedelta(seconds=15))
        constater_deconnexion()
        constater_deconnexion()
        self.assertEqual(Incident.objects.filter(type_incident="communication", mission=self.mission).count(), 1)
        self.carte.etat["humidite_sol"] = 90
        self.assertEqual(self.client.get("/api/pilotage/").status_code, 502)

    def test_commandes_et_permissions(self):
        for ordre in "FBLRSA":
            self.assertEqual(self.client.post("/api/pilotage/", {"move": ordre}, format="json").status_code, 204)
        self.assertEqual(self.carte.ordres, [f"/cmd?move={x}" for x in "FBLRSA"])
        self.client.force_authenticate(None)
        self.assertEqual(self.relever(0).status_code, 403)

    def passer_en_v5(self):
        self.carte.etat.update(
            version="RoboAgri-V5", zone=0, parcelle=0, culture=0, seuil_x100=-1,
            source="-", consigne="S", motif="demarrage", dernier_arret="aucun",
            gauche_cm=None, droite_cm=None, choix=0, amplitude=1, reprises=0, blocages=0,
            arrets_securite=0, uptime_ms=2000, stations_wifi=1, memoire_libre=170000,
            batterie_pct=None, temperature_c=None, gps=None, pompe=False,
        )
        ReleveESP32.objects.all().delete()
        self.assertEqual(self.client.get("/api/pilotage/").status_code, 200)

    def test_v5_parcours_et_reprise_apres_redemarrage(self):
        self.passer_en_v5()
        self.assertEqual(self.envoyer().data["statut"], "en_cours")
        etat = self.carte.etat
        self.assertEqual(etat["seuil_x100"], 2000)
        etat.update(mission=0, etape=0, zone=0, parcelle=0, culture=0, seuil_x100=-1, demarrage=432)
        direct = self.client.get("/api/pilotage/").data
        self.assertEqual(direct["nom_parcelle"], "Champ")
        self.assertEqual(direct["nom_zone"], "Zone 1")
        self.assertEqual(direct["nom_culture"], "Mais")
        self.assertEqual(direct["mission"], self.mission.pk)
        self.assertIsNone(direct["batterie_pct"])
        self.assertEqual(self.client.post("/api/pilotage/", {"move": "A"}, format="json").status_code, 204)
        for index, etape in enumerate(self.etapes):
            self.assertEqual(etat["zone"], etape.zone_id)
            with self.captureOnCommitCallbacks(execute=True):
                self.assertTrue(self.relever(index).data["est_valide"])
        self.assertEqual(etat["mission"], 0)
        self.assertEqual(etat["parcelle"], 0)
        self.assertEqual(Mesure.objects.count(), 4)

    def test_v5_rejet_mauvaise_zone_et_anomalies(self):
        self.passer_en_v5()
        self.envoyer()
        self.carte.erreur_mesure = {"zone": self.etapes[1].zone_id}
        self.assertEqual(self.relever(0).status_code, 502)
        self.assertFalse(Mesure.objects.exists())
        for cle, invalide in (("choix", 8), ("droite_cm", -1), ("culture", False), ("pompe", True)):
            with patch.dict(self.carte.etat, {cle: invalide}):
                self.assertEqual(self.client.get("/api/pilotage/").status_code, 502)
        self.carte.etat.update(arrets_securite=1, dernier_arret="commande_expiree", blocages=0)
        for decalage in (2, 4):
            enregistrer(self.carte.etat, timezone.now() + timedelta(seconds=decalage))
        self.assertEqual(Incident.objects.filter(type_incident="arret_securite", mission=self.mission).count(), 1)
