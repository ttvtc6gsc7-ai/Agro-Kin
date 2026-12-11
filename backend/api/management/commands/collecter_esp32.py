from django.core.management.base import BaseCommand

from api.telemetrie import collecter_en_continu


class Command(BaseCommand):
    help = "Collecte les relevés ESP32 pour un serveur autre que runserver."

    def handle(self, *args, **options):
        collecter_en_continu()
