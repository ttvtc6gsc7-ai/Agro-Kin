from threading import Thread

from django.contrib.staticfiles.management.commands.runserver import Command as StaticRunserver

from api.telemetrie import collecter_en_continu


class Command(StaticRunserver):
    def on_bind(self, server_port):
        super().on_bind(server_port)
        # Uniquement dans le processus qui a ouvert le port, après l'autorechargement.
        Thread(target=collecter_en_continu, name="collecte-esp32", daemon=True).start()
