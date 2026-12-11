"""Relais HTTP vers le point d'accès ESP32 du robot agricole."""
from http.client import HTTPConnection, HTTPException

from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from .permissions import IsOperatorOrAdmin
from .telemetrie import ADRESSE, ErreurCarte, collecter


@api_view(["GET", "POST"])
@permission_classes([IsOperatorOrAdmin])
def pilotage(request):
    if request.method in ("GET", "HEAD"):
        try:
            return Response(collecter(), headers={"Cache-Control": "no-store"})
        except ErreurCarte as exc:
            return Response({"detail": str(exc)}, status=502)

    code = request.data.get("move") if isinstance(request.data, dict) else None
    if code not in ("F", "B", "L", "R", "S"):
        return Response({"detail": "Direction inconnue."}, status=400)
    chemin = f"/cmd?move={code}"

    carte = HTTPConnection(ADRESSE, timeout=1.5)
    try:
        carte.request("GET", chemin, headers={"Cache-Control": "no-store"})
        reponse = carte.getresponse()
        if not 200 <= reponse.status < 300:
            raise ValueError("Réponse refusée")
        return Response(status=204)
    except (OSError, HTTPException, ValueError):
        return Response({"detail": "Aucune confirmation de l’ESP32. Vérifiez le Wi-Fi du poste serveur."}, status=502)
    finally:
        carte.close()
