"""Relais HTTP vers le point d'accès ESP32 du robot agricole."""
from http.client import HTTPConnection, HTTPException

from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from .permissions import IsOperatorOrAdmin
from .telemetrie import ADRESSE, VERSIONS_MISSIONS, ErreurCarte, collecter, lire_carte


@api_view(["GET", "POST"])
@permission_classes([IsOperatorOrAdmin])
def pilotage(request):
    if request.method in ("GET", "HEAD"):
        try:
            return Response(collecter(), headers={"Cache-Control": "no-store"})
        except ErreurCarte as exc:
            return Response({"detail": str(exc)}, status=502)

    code = request.data.get("move") if isinstance(request.data, dict) else None
    if code not in ("F", "B", "L", "R", "S", "A"):
        return Response({"detail": "Direction inconnue."}, status=400)
    chemin = f"/cmd?move={code}"

    carte = HTTPConnection(ADRESSE, timeout=1.5)
    try:
        if code == "A" and lire_carte().get("version") not in VERSIONS_MISSIONS:
            return Response({"detail": "Le pilotage automatique temporisé nécessite la V4 ou la V5."}, status=409)
        carte.request("GET", chemin, headers={"Cache-Control": "no-store", "X-RoboAgri-Client": "Django"})
        reponse = carte.getresponse()
        if reponse.status == 409:
            return Response({"detail": "Arrêt de sécurité. Vérifiez le robot, puis envoyez S pour réarmer."}, status=409)
        if not 200 <= reponse.status < 300:
            raise ValueError("Réponse refusée")
        return Response(status=204)
    except (OSError, HTTPException, ValueError, ErreurCarte):
        return Response({"detail": "Aucune confirmation de l’ESP32. Vérifiez le Wi-Fi du poste serveur."}, status=502)
    finally:
        carte.close()
