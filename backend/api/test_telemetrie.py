import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from api.telemetrie import ADRESSE, enregistrer
from mesures.models import Mesure, ReleveESP32
from missions.models import Robot


class TelemetrieTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(get_user_model()(is_superuser=True))
        self.etat = {
            "etat": "ESP32 connecte", "distance_cm": 35.2, "capteur_connecte": True,
            "humidite_sol": 50, "humidite_brute": 2150, "etat_humidite": "Humidite moderee",
            "recommandation": "Pas d'irrigation necessaire", "mouvement": "S",
            "pilote_auto": False, "vitesse": 170, "evitement": "conduite",
        }

    def lire(self, etat):
        with patch("api.telemetrie.HTTPConnection") as connexion:
            reponse = connexion.return_value.getresponse.return_value
            reponse.status = 200
            reponse.read.return_value = json.dumps(etat).encode()
            retour = self.client.get("/api/pilotage/")
            connexion.return_value.request.assert_called_once_with(
                "GET", "/status", headers={"Cache-Control": "no-store"}
            )
            return retour

    def test_collecte_sans_mission_et_dedoublonnage(self):
        self.assertEqual(self.lire(self.etat).data, self.etat)
        releve = ReleveESP32.objects.get()
        enregistrer(self.etat, releve.date_heure)
        self.assertEqual(ReleveESP32.objects.count(), 1)
        self.assertFalse(Mesure.objects.exists())
        robot = Robot.objects.get(adresse_ip=ADRESSE)
        self.assertEqual(robot.derniere_connexion, releve.date_heure)
        self.assertEqual(robot.etat_connexion, "connecte")
        self.assertEqual(self.client.get("/api/telemetrie/").data["releves"][0]["donnees"], self.etat)

    def test_capteur_absent_et_valeurs_nulles(self):
        self.etat.update(capteur_connecte=False, humidite_sol=None, humidite_brute=0, distance_cm=None)
        self.assertEqual(self.lire(self.etat).status_code, 200)
        self.assertEqual(ReleveESP32.objects.get().donnees, self.etat)

    def test_reponse_incomplete_ou_invalide(self):
        self.assertEqual(self.lire({"etat": "OK"}).data, {"etat": "OK"})
        self.assertEqual(self.lire({"etat": "OK", "vitesse": 12}).status_code, 502)
        self.assertEqual(self.lire(dict(self.etat, humidite_sol=101)).status_code, 502)
        self.assertFalse(ReleveESP32.objects.exists())

    def test_historique_expire_pagine_et_protege(self):
        robot = Robot.objects.create(nom="Terrain", adresse_ip=ADRESSE)
        debut = timezone.now() - timedelta(minutes=3)
        for index in range(31):
            enregistrer(self.etat, debut + timedelta(seconds=index * 2))
        self.assertEqual(Robot.objects.count(), 1)
        self.assertEqual(robot.releves_esp32.count(), 31)
        page = self.client.get("/api/telemetrie/").data
        self.assertFalse(page["en_ligne"])
        self.assertEqual(len(page["releves"]), 30)
        suite = self.client.get("/api/telemetrie/", {"avant": page["avant"]}).data
        self.assertEqual(len(suite["releves"]), 1)
        self.assertIsNone(suite["avant"])
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/telemetrie/").status_code, 403)
